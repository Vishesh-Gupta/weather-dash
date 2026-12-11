import math
from datetime import date, timedelta

import pytest

from src.api.climate_summary import Day, Extreme, Spell, summarize

TODAY = date(2026, 10, 26)


def synthetic(
    first: date = date(1991, 1, 1),
    last: date = date(2026, 10, 25),
    warming_per_year: float = 0.03,
    **overrides,
) -> list[Day]:
    """Daily weather with a seasonal cycle and a steady warming trend."""
    days = []
    d = first
    while d <= last:
        season = -math.cos((d.timetuple().tm_yday - 15) / 365 * 2 * math.pi)
        mean = 9 + 13 * season + warming_per_year * (d.year - 1991)
        day = Day(
            date=d,
            temp_max=mean + 5,
            temp_min=mean - 5,
            temp_mean=mean,
            precipitation=3.0 if d.day % 4 == 0 else 0.0,
            snowfall=0.0,
            wind_gusts_max=12.0,
            sunshine_seconds=6 * 3600.0,
        )
        days.append(overrides.get(d, day))
        d += timedelta(days=1)
    return days


def test_baseline_is_the_standard_period_when_stored():
    climate = summarize(synthetic(), TODAY)
    assert climate.baseline == (1991, 2020)
    assert climate.first_date == date(1991, 1, 1)
    assert climate.last_date == date(2026, 10, 25)


def test_baseline_falls_back_to_complete_years():
    climate = summarize(synthetic(first=date(2021, 1, 1)), TODAY)
    # 2021–2025 are complete; 2026 is not.
    assert climate.baseline == (2021, 2025)


def test_trend_recovers_the_warming_rate():
    climate = summarize(synthetic(), TODAY)
    assert climate.trend.per_decade == pytest.approx(0.3, abs=0.01)
    assert (climate.trend.first_year, climate.trend.last_year) == (1991, 2025)
    # Too few complete years for a trend.
    assert summarize(synthetic(first=date(2018, 1, 1)), TODAY).trend is None


def test_years_compare_each_day_with_its_time_of_year():
    climate = summarize(synthetic(), TODAY)
    years = {y.year: y for y in climate.years}
    # The baseline's middle year sits near zero; later years run warmer by the trend.
    assert years[2005].anomaly == pytest.approx(-0.015, abs=0.02)
    assert years[2025].anomaly == pytest.approx(0.585, abs=0.02)
    # A year in progress gets a fair anomaly (same days of other years), but no total.
    assert years[2026].complete is False
    assert years[2026].anomaly == pytest.approx(0.615, abs=0.05)
    assert years[2026].precipitation is None
    assert years[2025].precipitation == pytest.approx(3.0 * 12 * 7, rel=0.05)


def test_months_average_the_baseline_and_keep_all_time_records():
    hot = date(2024, 7, 15)
    base = synthetic()
    record = {hot: Day(hot, 41.5, 25, 33, 0, 0, 12, 0)}
    climate = summarize([record.get(d.date, d) for d in base], TODAY)
    july = climate.months[6]
    assert july.month == 7
    assert july.temp_max == pytest.approx(22 + 5 + 0.03 * 14.5, abs=0.2)
    assert july.wet_days == pytest.approx(7, abs=1)
    assert july.sunshine_hours == pytest.approx(6 * 31, abs=1)
    # 2024 is outside the baseline, but records span every stored year.
    assert july.record_high == Extreme(41.5, hot)
    assert climate.records.highest == Extreme(41.5, hot)


def test_records_and_spells():
    days = synthetic(first=date(2020, 1, 1), last=date(2020, 12, 31))
    wet = {d.date: d for d in days}
    for i in range(10, 30):  # A dry spell: 20 days with no rain at all.
        dd = date(2020, 3, 1) + timedelta(days=i)
        wet[dd] = Day(dd, 10, 0, 5, 0.0, 0, 10, 0)
    wet[date(2020, 2, 3)] = Day(date(2020, 2, 3), -2, -9, -5, 40.0, 25.0, 31.0, 0)
    climate = summarize(sorted(wet.values(), key=lambda d: d.date), TODAY)
    assert climate.records.wettest == Extreme(40.0, date(2020, 2, 3))
    assert climate.records.snowiest == Extreme(25.0, date(2020, 2, 3))
    assert climate.records.windiest == Extreme(31.0, date(2020, 2, 3))
    spell = climate.records.longest_dry_spell
    # The synthetic data is dry three days in four, so the spell joins its neighbours.
    assert spell.days >= 20
    assert spell.start <= date(2020, 3, 11) and spell.end >= date(2020, 3, 30)
    assert climate.records.longest_hot_spell is None


def test_a_missing_day_breaks_a_spell():
    days = [
        Day(date(2020, 7, 1), 31, 20, 25, 0, 0, 5, 0),
        Day(date(2020, 7, 2), 32, 20, 25, 0, 0, 5, 0),
        # 3 July missing
        Day(date(2020, 7, 4), 33, 20, 25, 0, 0, 5, 0),
    ]
    assert summarize(days, TODAY).records.longest_hot_spell == Spell(
        2, date(2020, 7, 1), date(2020, 7, 2)
    )


def test_on_this_day_lists_earlier_years():
    climate = summarize(synthetic(), TODAY)
    past = climate.on_this_day
    assert [p.year for p in past] == list(range(1991, 2026))
    assert past[0].temp_max == pytest.approx(climate.years[0].temp_mean, abs=20)


def test_nothing_stored():
    assert summarize([], TODAY) is None
