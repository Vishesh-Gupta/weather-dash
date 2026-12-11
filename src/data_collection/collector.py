"""Collect weather data for every tracked location and store it."""

import logging
from datetime import UTC, date, datetime, timedelta
from enum import StrEnum

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from src.data_collection.open_meteo import OpenMeteoClient, OpenMeteoError
from src.data_collection.openweather import OpenWeatherClient
from src.database import repository
from src.database.models import (
    AirQualityReading,
    CollectionRun,
    DailyHistory,
    ForecastEntry,
    HourlyForecast,
    Location,
    PrecipitationNowcast,
    WeatherAlert,
    WeatherObservation,
)
from src.database.session import session_scope
from src.database.upsert import insert_ignore, upsert
from src.utils.config import get_settings

logger = logging.getLogger(__name__)

# The Open-Meteo archive lags by a few days and revises recent values, so each
# refresh re-fetches this many trailing days.
HISTORY_REFRESH_OVERLAP_DAYS = 7
HISTORY_REFRESH_INTERVAL = timedelta(hours=24)
# Older history arrives in chunks of this many years, one chunk per collection run
# across all locations: Open-Meteo counts every two weeks of data as an API call, so
# decades at once would spend much of a free day's allowance in minutes.
HISTORY_CHUNK_YEARS = 5
# How long to leave Open-Meteo alone after it says a usage limit is reached.
DAILY_LIMIT_PAUSE = timedelta(hours=6)
RATE_LIMIT_PAUSE = timedelta(hours=1)


class Kind(StrEnum):
    """Kinds of data the scheduler collects, each on its own interval."""

    CURRENT = "current"
    FORECAST = "forecast"
    AIR_QUALITY = "air_quality"
    # Hourly forecast and rain nowcast, from Open-Meteo rather than OpenWeather.
    HOURLY = "hourly"
    # Weather alerts, from OpenWeather's One Call API 3.0 (only when enabled).
    ALERTS = "alerts"


ALL_KINDS = frozenset(Kind)
OPENWEATHER_KINDS = frozenset({Kind.CURRENT, Kind.FORECAST, Kind.AIR_QUALITY})


def collect_current(
    session: Session, client: OpenWeatherClient, location: Location, collected_at: datetime
) -> int:
    current = client.current(location.lat, location.lon)
    if (offset := current.pop("utc_offset_seconds", None)) is not None:
        location.utc_offset_seconds = offset
    return insert_ignore(
        session,
        WeatherObservation,
        [{**current, "location_id": location.id, "collected_at": collected_at}],
        keys=["location_id", "observed_at"],
    )


def collect_forecast(
    session: Session, client: OpenWeatherClient, location: Location, issued_at: datetime
) -> int:
    rows = [
        {**entry, "location_id": location.id, "issued_at": issued_at}
        for entry in client.forecast(location.lat, location.lon)
    ]
    return insert_ignore(
        session, ForecastEntry, rows, keys=["location_id", "issued_at", "forecast_for"]
    )


def collect_air_quality(
    session: Session, client: OpenWeatherClient, location: Location, collected_at: datetime
) -> int:
    reading = client.air_quality(location.lat, location.lon)
    if not reading:
        return 0
    return insert_ignore(
        session,
        AirQualityReading,
        [{**reading, "location_id": location.id, "collected_at": collected_at}],
        keys=["location_id", "observed_at"],
    )


def collect_hourly(
    session: Session, client: OpenMeteoClient, location: Location, issued_at: datetime
) -> int:
    """Replace the location's hourly forecast and nowcast with the latest issue."""
    hours, quarters = client.forecast(location.lat, location.lon)
    for model, rows in ((HourlyForecast, hours), (PrecipitationNowcast, quarters)):
        session.execute(delete(model).where(model.location_id == location.id))
        if rows:
            session.execute(
                model.__table__.insert(),
                [{**row, "location_id": location.id, "issued_at": issued_at} for row in rows],
            )
    return len(hours)


def collect_alerts(
    session: Session, client: OpenWeatherClient, location: Location, collected_at: datetime
) -> int:
    """Replace the location's alerts with those currently in force."""
    alerts = client.alerts(location.lat, location.lon)
    session.execute(delete(WeatherAlert).where(WeatherAlert.location_id == location.id))
    if alerts:
        session.execute(
            WeatherAlert.__table__.insert(),
            [{**a, "location_id": location.id, "collected_at": collected_at} for a in alerts],
        )
    return len(alerts)


COLLECTORS = {
    Kind.CURRENT: collect_current,
    Kind.FORECAST: collect_forecast,
    Kind.AIR_QUALITY: collect_air_quality,
}


def collect_current_data(
    session: Session,
    client: OpenWeatherClient,
    location: Location,
    issued_at: datetime,
    kinds: frozenset[Kind] = ALL_KINDS,
) -> dict[str, int]:
    """Fetch the requested kinds of data for one location. Returns rows stored per kind."""
    return {
        kind.value: COLLECTORS[kind](session, client, location, issued_at)
        for kind in Kind
        if kind in kinds and kind in OPENWEATHER_KINDS
    }


def _years_before(day: date, years: int) -> date:
    try:
        return day.replace(year=day.year - years)
    except ValueError:  # Feb 29
        return day.replace(year=day.year - years, day=28)


def _stored_range(session: Session, location: Location) -> tuple[date | None, date | None]:
    return session.execute(
        select(func.min(DailyHistory.date), func.max(DailyHistory.date)).where(
            DailyHistory.location_id == location.id
        )
    ).one()


def history_window(
    session: Session, location: Location, today: date, since: date
) -> tuple[date, date]:
    """Recent dates to request: the latest few years the first time, then a short refresh.

    Years further back than the first chunk come later, from `older_history_window`.
    """
    end = today - timedelta(days=1)
    _, last_stored = _stored_range(session, location)
    if location.history_backfilled_at is None or last_stored is None:
        start = max(since, date(today.year - HISTORY_CHUNK_YEARS, today.month, 1))
    else:
        start = min(
            last_stored + timedelta(days=1), today - timedelta(days=HISTORY_REFRESH_OVERLAP_DAYS)
        )
    return start, end


def older_history_window(
    session: Session, location: Location, since: date
) -> tuple[date, date] | None:
    """The next chunk of older history still to fetch, back towards `since`; None when done."""
    first_stored, _ = _stored_range(session, location)
    if first_stored is None or first_stored <= since:
        return None
    end = first_stored - timedelta(days=1)
    return max(since, _years_before(first_stored, HISTORY_CHUNK_YEARS)), end


def history_due(location: Location, now: datetime) -> bool:
    synced = location.history_backfilled_at
    return synced is None or now - synced >= HISTORY_REFRESH_INTERVAL


def history_paused(location: Location, now: datetime) -> bool:
    return location.history_paused_until is not None and now < location.history_paused_until


def _store_history(
    session: Session, client: OpenMeteoClient, location: Location, start: date, end: date
) -> int:
    rows = [
        {**row, "location_id": location.id}
        for row in client.daily_history(location.lat, location.lon, start, end)
    ]
    return upsert(session, DailyHistory, rows, keys=["location_id", "date"])


def sync_history(
    session: Session,
    client: OpenMeteoClient,
    location: Location,
    now: datetime,
    since: date,
) -> int:
    start, end = history_window(session, location, now.date(), since)
    stored = _store_history(session, client, location, start, end)
    location.history_backfilled_at = now
    return stored


def extend_history(
    session: Session, client: OpenMeteoClient, location: Location, since: date
) -> int:
    """Fetch the next chunk of older history, if any. Returns the days stored."""
    window = older_history_window(session, location, since)
    if window is None:
        return 0
    return _store_history(session, client, location, *window)


def pause_history(session: Session, now: datetime, error: OpenMeteoError) -> datetime:
    """Open-Meteo's limits apply to this server as a whole, so every location waits."""
    pause = DAILY_LIMIT_PAUSE if "daily" in str(error).lower() else RATE_LIMIT_PAUSE
    until = now + pause
    session.execute(update(Location).values(history_paused_until=until))
    return until


def _rate_limited(error: Exception) -> bool:
    return isinstance(error, OpenMeteoError) and error.status == 429


def _extend_one(
    location_ids: list[int], client: OpenMeteoClient, now: datetime, since: date
) -> list[str] | None:
    """Fetch one chunk of older history for the first location still missing some.

    Returns errors to record, or None when there was nothing to do.
    """
    for location_id in location_ids:
        try:
            with session_scope() as session:
                location = session.get(Location, location_id)
                if history_paused(location, now) or location.history_backfilled_at is None:
                    continue
                if older_history_window(session, location, since) is None:
                    continue
                days = extend_history(session, client, location, since)
                logger.info("Older history for %s: %s days", location.display_name, days)
                return []
        except Exception as exc:
            if _rate_limited(exc):
                with session_scope() as session:
                    until = pause_history(session, now, exc)
                logger.warning("Open-Meteo usage limit reached; history waits until %s", until)
                return []
            logger.exception("Older history failed for location %s", location_id)
            return [f"location {location_id} older history: {exc}"]
    return None


def run_collection(
    weather_client: OpenWeatherClient | None = None,
    open_meteo_client: OpenMeteoClient | None = None,
    now: datetime | None = None,
    location_ids: list[int] | None = None,
    kinds: frozenset[Kind] = ALL_KINDS,
) -> CollectionRun:
    """Collect data for active locations, recording the outcome as a CollectionRun.

    `location_ids` limits the run to specific locations (e.g. one just added) and
    `kinds` to specific data. History is synced whenever it is due, in any run.

    Each location is committed separately so one failure does not discard the others,
    and its Open-Meteo data (hourly forecast, history) separately again: an outage of
    one service must not throw away what the other returned.
    """
    settings = get_settings()
    now = now or datetime.now(UTC)
    if not settings.one_call_enabled:
        kinds = kinds - {Kind.ALERTS}
    # Open-Meteo needs no key, so runs for its data alone work without one.
    if weather_client is None and kinds & (OPENWEATHER_KINDS | {Kind.ALERTS}):
        weather_client = OpenWeatherClient(settings)
    open_meteo_client = open_meteo_client or OpenMeteoClient(settings)

    with session_scope() as session:
        run = CollectionRun(started_at=now, kinds=",".join(k.value for k in Kind if k in kinds))
        session.add(run)
        session.flush()
        run_id = run.id
        active_ids = [loc.id for loc in repository.list_locations(session)]
        if location_ids is not None:
            wanted = set(location_ids)
            active_ids = [i for i in active_ids if i in wanted]
        location_ids = active_ids

    if not location_ids:
        logger.info("No tracked locations yet; add some from the dashboard")

    errors: list[str] = []
    processed = 0
    # Once Open-Meteo says a limit is reached, no more history this run.
    history_limited = False
    for location_id in location_ids:
        # A location counts as processed when any of its data was stored.
        attempted = failed = 0
        if kinds & OPENWEATHER_KINDS:
            attempted += 1
            try:
                with session_scope() as session:
                    location = session.get(Location, location_id)
                    counts = collect_current_data(session, weather_client, location, now, kinds)
                    logger.info("Collected %s: %s", location.display_name, counts)
            except Exception as exc:
                failed += 1
                logger.exception("Collection failed for location %s", location_id)
                errors.append(f"location {location_id}: {exc}")
        if Kind.HOURLY in kinds:
            attempted += 1
            try:
                with session_scope() as session:
                    location = session.get(Location, location_id)
                    hours = collect_hourly(session, open_meteo_client, location, now)
                    logger.info("Hourly forecast for %s: %s hours", location.display_name, hours)
            except Exception as exc:
                failed += 1
                logger.exception("Hourly forecast failed for location %s", location_id)
                errors.append(f"location {location_id} hourly: {exc}")
        if Kind.ALERTS in kinds:
            # A separate subscription, so its failures (say, not yet enabled) stay its own.
            attempted += 1
            try:
                with session_scope() as session:
                    location = session.get(Location, location_id)
                    alerts = collect_alerts(session, weather_client, location, now)
                    logger.info("Alerts for %s: %s", location.display_name, alerts)
            except Exception as exc:
                failed += 1
                logger.exception("Alerts failed for location %s", location_id)
                errors.append(f"location {location_id} alerts: {exc}")
        processed += failed < attempted or attempted == 0
        if history_limited:
            continue
        try:
            with session_scope() as session:
                location = session.get(Location, location_id)
                if history_due(location, now) and not history_paused(location, now):
                    days = sync_history(
                        session, open_meteo_client, location, now, settings.history_since
                    )
                    logger.info("History for %s: %s days", location.display_name, days)
        except Exception as exc:
            if _rate_limited(exc):
                history_limited = True
                with session_scope() as session:
                    until = pause_history(session, now, exc)
                logger.warning("Open-Meteo usage limit reached; history waits until %s", until)
                continue
            logger.exception("History sync failed for location %s", location_id)
            errors.append(f"location {location_id} history: {exc}")

    if not history_limited:
        extended = _extend_one(location_ids, open_meteo_client, now, settings.history_since)
        if extended is not None:
            errors.extend(extended)

    with session_scope() as session:
        run = session.get(CollectionRun, run_id)
        run.finished_at = datetime.now(UTC)
        run.locations_processed = processed
        run.errors = "\n".join(errors) or None
        if not errors:
            run.status = "success"
        elif processed:
            run.status = "partial"
        else:
            run.status = "failed"
        return run
