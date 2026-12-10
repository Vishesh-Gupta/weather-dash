"""Builds the climate endpoint's answer from the database, with a small cache."""

from collections import OrderedDict
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from src.api.climate_summary import Climate, Day, summarize
from src.database.models import DailyHistory

_CACHE: OrderedDict[tuple, Climate | None] = OrderedDict()
_CACHE_SIZE = 64


def location_climate(session: Session, location_id: int, today: date) -> Climate | None:
    # Decades of days take a moment to summarize; the answer only changes when history
    # does (or the date moves on), so remember it until then.
    count, last = session.execute(
        select(func.count(), func.max(DailyHistory.date)).where(
            DailyHistory.location_id == location_id
        )
    ).one()
    key = (location_id, count, last, today)
    if key in _CACHE:
        _CACHE.move_to_end(key)
        return _CACHE[key]
    rows = session.execute(
        select(
            DailyHistory.date,
            DailyHistory.temp_max,
            DailyHistory.temp_min,
            DailyHistory.temp_mean,
            DailyHistory.precipitation_sum,
            DailyHistory.snowfall_sum,
            DailyHistory.wind_gusts_max,
            DailyHistory.sunshine_duration,
        )
        .where(DailyHistory.location_id == location_id)
        .order_by(DailyHistory.date)
    ).all()
    climate = summarize([Day(*row) for row in rows], today)
    _CACHE[key] = climate
    while len(_CACHE) > _CACHE_SIZE:
        _CACHE.popitem(last=False)
    return climate
