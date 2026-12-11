from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import func, select

from src.data_collection import collector
from src.data_collection.open_meteo import OpenMeteoError, parse_daily
from src.data_collection.open_meteo import parse_forecast as parse_hourly
from src.data_collection.openweather import (
    OpenWeatherError,
    parse_air_quality,
    parse_alerts,
    parse_current,
    parse_forecast,
)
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
from src.utils.config import get_settings
from tests.conftest import load_fixture

NOW = datetime(2025, 10, 21, 14, 30, tzinfo=UTC)
SINCE = date(1991, 1, 1)


class StubWeatherClient:
    def __init__(self, fail_for: set[float] = frozenset()):
        self.fail_for = fail_for
        self.calls = 0

    def _check(self, lat):
        self.calls += 1
        if lat in self.fail_for:
            raise OpenWeatherError("boom")

    def current(self, lat, lon):
        self._check(lat)
        return parse_current(load_fixture("current.json"))

    def forecast(self, lat, lon):
        self._check(lat)
        return parse_forecast(load_fixture("forecast.json"))

    def air_quality(self, lat, lon):
        self._check(lat)
        return parse_air_quality(load_fixture("air_pollution.json"))

    def alerts(self, lat, lon):
        self._check(lat)
        return parse_alerts(load_fixture("one_call_alerts.json"))


class StubHistoryClient:
    """Stands in for OpenMeteoClient: history and the hourly forecast."""

    def __init__(self):
        self.requests: list[tuple[date, date]] = []

    def daily_history(self, lat, lon, start, end):
        self.requests.append((start, end))
        return parse_daily(load_fixture("open_meteo_daily.json"))

    def forecast(self, lat, lon):
        return parse_hourly(load_fixture("open_meteo_forecast.json"))


def recent(requests):
    """Requests for recent history, leaving out the chunks of older years."""
    return [r for r in requests if r[1] >= date(2025, 10, 20)]


def add_locations(*coords):
    with session_scope() as session:
        for i, (lat, lon) in enumerate(coords):
            repository.add_location(session, name=f"Place {i}", country="CA", lat=lat, lon=lon)


def count(model):
    with session_scope() as session:
        return session.scalar(select(func.count()).select_from(model))


def test_run_collection_stores_everything(app_db):
    add_locations((43.65, -79.38))
    history = StubHistoryClient()

    run = collector.run_collection(StubWeatherClient(), history, now=NOW)

    assert run.status == "success"
    assert run.locations_processed == 1
    assert run.finished_at is not None
    assert count(WeatherObservation) == 1
    assert count(ForecastEntry) == 3
    assert count(AirQualityReading) == 1
    assert count(DailyHistory) == 3
    assert count(HourlyForecast) == 48
    assert count(PrecipitationNowcast) == 8
    # First sync backfills five years from the start of the month; older years follow.
    assert history.requests[0] == (date(2020, 10, 1), date(2025, 10, 20))


def test_history_outage_keeps_current_data(app_db):
    add_locations((43.65, -79.38))

    class Down(StubHistoryClient):
        def daily_history(self, lat, lon, start, end):
            raise RuntimeError("Open-Meteo returned 429")

    run = collector.run_collection(StubWeatherClient(), Down(), now=NOW)

    assert run.status == "partial"
    assert "history" in run.errors
    assert count(WeatherObservation) == 1
    assert count(ForecastEntry) == 3
    assert count(DailyHistory) == 0
    with session_scope() as session:
        # Still due, so the next run tries again.
        assert collector.history_due(session.scalars(select(Location)).one(), NOW)


def test_repeated_runs_are_idempotent(app_db):
    add_locations((43.65, -79.38))
    weather, history = StubWeatherClient(), StubHistoryClient()

    collector.run_collection(weather, history, now=NOW)
    collector.run_collection(weather, history, now=NOW + timedelta(hours=1))

    # Same observation timestamp is not duplicated; each run keeps its forecast issue.
    assert count(WeatherObservation) == 1
    assert count(AirQualityReading) == 1
    assert count(ForecastEntry) == 6
    # Recent history is refreshed at most once a day (older chunks aside).
    assert len(recent(history.requests)) == 1
    assert count(CollectionRun) == 2


def test_history_refreshes_trailing_week_after_a_day(app_db):
    add_locations((43.65, -79.38))
    history = StubHistoryClient()
    collector.run_collection(StubWeatherClient(), history, now=NOW)
    collector.run_collection(StubWeatherClient(), history, now=NOW + timedelta(days=1))

    assert recent(history.requests)[1] == (date(2025, 10, 15), date(2025, 10, 21))
    assert count(DailyHistory) == 3


def test_one_failing_location_does_not_block_others(app_db):
    add_locations((43.65, -79.38), (10.0, 10.0))
    run = collector.run_collection(
        StubWeatherClient(fail_for={10.0}),
        StubHistoryClient(),
        now=NOW,
        kinds=collector.OPENWEATHER_KINDS,
    )

    assert run.status == "partial"
    assert run.locations_processed == 1
    assert "boom" in run.errors
    assert count(WeatherObservation) == 1


def test_all_failing_marks_run_failed(app_db):
    add_locations((10.0, 10.0))
    run = collector.run_collection(
        StubWeatherClient(fail_for={10.0}),
        StubHistoryClient(),
        now=NOW,
        kinds=collector.OPENWEATHER_KINDS,
    )
    assert run.status == "failed"
    assert run.locations_processed == 0


def test_inactive_locations_are_skipped(app_db):
    add_locations((43.65, -79.38))
    with session_scope() as session:
        loc = session.scalar(select(Location))
        repository.set_location_active(session, loc.id, False)

    weather = StubWeatherClient()
    run = collector.run_collection(weather, StubHistoryClient(), now=NOW)
    assert run.status == "success"
    assert run.locations_processed == 0
    assert weather.calls == 0


def test_history_upsert_overwrites_revised_values(app_db):
    add_locations((43.65, -79.38))
    with session_scope() as session:
        loc = session.scalar(select(Location))
        collector.sync_history(session, StubHistoryClient(), loc, NOW, SINCE)

    class RevisedHistory(StubHistoryClient):
        def daily_history(self, lat, lon, start, end):
            rows = super().daily_history(lat, lon, start, end)
            rows[2]["temp_max"] = 99.0
            return rows

    with session_scope() as session:
        loc = session.scalar(select(Location))
        collector.sync_history(session, RevisedHistory(), loc, NOW + timedelta(days=1), SINCE)

    with session_scope() as session:
        assert (
            session.scalar(
                select(DailyHistory.temp_max).where(DailyHistory.date == date(2025, 10, 19))
            )
            == 99.0
        )
    assert count(DailyHistory) == 3


def test_large_backfill_is_chunked(app_db):
    add_locations((43.65, -79.38))

    class FiveYears(StubHistoryClient):
        def daily_history(self, lat, lon, start, end):
            days = (end - start).days + 1
            return [{"date": start + timedelta(days=i), "temp_max": 1.0} for i in range(days)]

    with session_scope() as session:
        loc = session.scalar(select(Location))
        stored = collector.sync_history(session, FiveYears(), loc, NOW, SINCE)
    assert stored == count(DailyHistory) > 1800


def test_collection_without_locations(app_db):
    run = collector.run_collection(StubWeatherClient(), StubHistoryClient(), now=NOW)
    assert run.status == "success"
    assert run.locations_processed == 0


@pytest.mark.parametrize(
    "synced,expected",
    [(None, True), (NOW - timedelta(hours=23), False), (NOW - timedelta(hours=24), True)],
)
def test_history_due(synced, expected):
    assert collector.history_due(Location(history_backfilled_at=synced), NOW) is expected


def test_collection_records_location_utc_offset(app_db):
    add_locations((43.65, -79.38))
    collector.run_collection(StubWeatherClient(), StubHistoryClient(), now=NOW)
    with session_scope() as session:
        assert session.scalar(select(Location)).utc_offset_seconds == -14400


def test_run_collection_can_target_locations(app_db):
    add_locations((43.65, -79.38), (48.85, 2.35))
    with session_scope() as session:
        paris = session.scalar(select(Location).where(Location.lat == 48.85))
    weather = StubWeatherClient()
    run = collector.run_collection(weather, StubHistoryClient(), now=NOW, location_ids=[paris.id])
    assert run.locations_processed == 1
    assert weather.calls == 3


def test_runs_collect_only_requested_kinds(app_db):
    add_locations((43.65, -79.38))
    weather = StubWeatherClient()
    run = collector.run_collection(
        weather, StubHistoryClient(), now=NOW, kinds=frozenset({collector.Kind.CURRENT})
    )
    assert run.kinds == "current"
    assert weather.calls == 1
    assert count(WeatherObservation) == 1
    assert count(ForecastEntry) == 0
    assert count(AirQualityReading) == 0
    # History still syncs when due, whatever the kinds.
    assert count(DailyHistory) == 3


def test_full_runs_record_every_kind(app_db):
    run = collector.run_collection(StubWeatherClient(), StubHistoryClient(), now=NOW)
    assert run.kinds == "current,forecast,air_quality,hourly"


def test_hourly_forecast_keeps_only_the_latest_issue(app_db):
    add_locations((43.65, -79.38))
    history = StubHistoryClient()
    collector.run_collection(StubWeatherClient(), history, now=NOW)
    later = NOW + timedelta(minutes=15)
    collector.run_collection(
        StubWeatherClient(), history, now=later, kinds=frozenset({collector.Kind.HOURLY})
    )
    assert count(HourlyForecast) == 48
    assert count(PrecipitationNowcast) == 8
    with session_scope() as session:
        assert set(session.scalars(select(HourlyForecast.issued_at))) == {later}


def test_hourly_only_run_skips_openweather(app_db):
    add_locations((43.65, -79.38))
    weather = StubWeatherClient()
    run = collector.run_collection(
        weather, StubHistoryClient(), now=NOW, kinds=frozenset({collector.Kind.HOURLY})
    )
    assert run.status == "success"
    assert run.kinds == "hourly"
    assert weather.calls == 0
    assert count(HourlyForecast) == 48


def test_open_meteo_forecast_outage_keeps_openweather_data(app_db):
    add_locations((43.65, -79.38))

    class Down(StubHistoryClient):
        def forecast(self, lat, lon):
            raise RuntimeError("Open-Meteo returned 503")

    run = collector.run_collection(StubWeatherClient(), Down(), now=NOW)
    assert run.status == "partial"
    assert run.locations_processed == 1
    assert "hourly" in run.errors
    assert count(WeatherObservation) == 1
    assert count(DailyHistory) == 3


def test_hourly_runs_need_no_openweather_key(app_db, monkeypatch):
    monkeypatch.delenv("WEATHER_API_KEY", raising=False)
    add_locations((43.65, -79.38))
    run = collector.run_collection(
        open_meteo_client=StubHistoryClient(), now=NOW, kinds=frozenset({collector.Kind.HOURLY})
    )
    assert run.status == "success"
    assert count(HourlyForecast) == 48


def test_alerts_are_skipped_unless_enabled(app_db):
    add_locations((43.65, -79.38))
    run = collector.run_collection(StubWeatherClient(), StubHistoryClient(), now=NOW)
    assert "alerts" not in run.kinds
    assert count(WeatherAlert) == 0


def test_alerts_replace_previous_ones(app_db, monkeypatch):
    monkeypatch.setenv("ONE_CALL_ENABLED", "true")
    get_settings.cache_clear()
    add_locations((43.65, -79.38))
    alerts_only = frozenset({collector.Kind.ALERTS})
    collector.run_collection(StubWeatherClient(), StubHistoryClient(), now=NOW, kinds=alerts_only)
    run = collector.run_collection(
        StubWeatherClient(), StubHistoryClient(), now=NOW, kinds=alerts_only
    )
    assert run.status == "success"
    assert run.kinds == "alerts"
    assert count(WeatherAlert) == 2


def test_alert_failures_keep_other_data(app_db, monkeypatch):
    monkeypatch.setenv("ONE_CALL_ENABLED", "true")
    get_settings.cache_clear()
    add_locations((43.65, -79.38))

    class NoSubscription(StubWeatherClient):
        def alerts(self, lat, lon):
            raise OpenWeatherError("One Call API 3.0 isn't enabled for this key (401).")

    run = collector.run_collection(NoSubscription(), StubHistoryClient(), now=NOW)
    assert run.status == "partial"
    assert "alerts" in run.errors
    assert count(WeatherObservation) == 1


class EveryDay(StubHistoryClient):
    """Answers any range with one row per day, and records what was asked."""

    def daily_history(self, lat, lon, start, end):
        self.requests.append((start, end))
        days = (end - start).days + 1
        return [{"date": start + timedelta(days=i), "temp_max": 1.0} for i in range(days)]


def test_older_history_arrives_one_chunk_per_run(app_db):
    add_locations((43.65, -79.38), (10.0, 10.0))
    history = EveryDay()
    hourly = frozenset({collector.Kind.HOURLY})
    # First run: each location's latest five years, then one older chunk for the first.
    collector.run_collection(StubWeatherClient(), history, now=NOW, kinds=hourly)
    assert history.requests == [
        (date(2020, 10, 1), date(2025, 10, 20)),
        (date(2020, 10, 1), date(2025, 10, 20)),
        (date(2015, 10, 1), date(2020, 9, 30)),
    ]
    # Each later run fetches the next chunk back, until 1991 for every location.
    for minutes in range(5, 200, 5):
        collector.run_collection(
            StubWeatherClient(), history, now=NOW + timedelta(minutes=minutes), kinds=hourly
        )
    older = history.requests[2:]
    assert older[-1][0] == SINCE
    assert sum(start == SINCE for start, _ in older) == 2
    with session_scope() as session:
        first = session.scalar(select(func.min(DailyHistory.date)))
    assert first == SINCE


def test_usage_limits_pause_history_instead_of_failing(app_db):
    add_locations((43.65, -79.38))

    class Limited(StubHistoryClient):
        def daily_history(self, lat, lon, start, end):
            self.requests.append((start, end))
            raise OpenMeteoError(
                "Open-Meteo returned 429: Daily API request limit exceeded.", status=429
            )

    history = Limited()
    run = collector.run_collection(StubWeatherClient(), history, now=NOW)
    assert run.status == "success"
    assert len(history.requests) == 1
    with session_scope() as session:
        loc = session.scalar(select(Location))
        assert loc.history_paused_until == NOW + collector.DAILY_LIMIT_PAUSE
    # While paused, nothing is asked of Open-Meteo.
    collector.run_collection(StubWeatherClient(), history, now=NOW + timedelta(hours=1))
    assert len(history.requests) == 1
    collector.run_collection(StubWeatherClient(), history, now=NOW + timedelta(hours=7))
    assert len(history.requests) == 2


def test_older_window_stops_at_since():
    loc = Location(id=1)

    class Session:
        def __init__(self, first):
            self.first = first

        def execute(self, _):
            first = self.first

            class Row:
                def one(self):
                    return first, date(2025, 10, 20)

            return Row()

    assert collector.older_history_window(Session(date(2020, 10, 1)), loc, SINCE) == (
        date(2015, 10, 1),
        date(2020, 9, 30),
    )
    assert collector.older_history_window(Session(date(1993, 6, 1)), loc, SINCE) == (
        SINCE,
        date(1993, 5, 31),
    )
    assert collector.older_history_window(Session(SINCE), loc, SINCE) is None
    assert collector.older_history_window(Session(None), loc, SINCE) is None
