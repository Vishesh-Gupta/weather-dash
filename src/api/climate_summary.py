"""A location's climate from its stored daily history: what a typical month is like,
how each year compared with normal, the warming trend, records and this date in
past years.

The baseline is the WMO standard normal period 1991–2020 where those years are
stored, otherwise whatever complete years there are. Anomalies compare each day
with the baseline's average for that time of year, so a year still in progress
is judged fairly against the same part of other years.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from statistics import fmean

WET_DAY_MM = 1.0
HOT_DAY_C = 30.0
STANDARD_BASELINE = (1991, 2020)
# A year counts as complete with this many days of temperature data.
COMPLETE_YEAR_DAYS = 360
# Fewer standard-period years than this, and the baseline uses all complete years.
MIN_BASELINE_YEARS = 10
MIN_TREND_YEARS = 10
# Days either side of a calendar day averaged into its baseline normal.
SMOOTHING_DAYS = 7


@dataclass(frozen=True)
class Day:
    date: date
    temp_max: float | None
    temp_min: float | None
    temp_mean: float | None
    precipitation: float | None
    snowfall: float | None
    wind_gusts_max: float | None
    sunshine_seconds: float | None


@dataclass(frozen=True)
class Extreme:
    value: float
    date: date


@dataclass(frozen=True)
class Spell:
    days: int
    start: date
    end: date


@dataclass(frozen=True)
class Month:
    month: int
    temp_max: float | None
    temp_min: float | None
    temp_mean: float | None
    precipitation: float | None
    wet_days: float | None
    sunshine_hours: float | None
    record_high: Extreme | None
    record_low: Extreme | None


@dataclass(frozen=True)
class Year:
    year: int
    days: int
    complete: bool
    temp_mean: float | None
    anomaly: float | None
    precipitation: float | None
    hot_days: int
    frost_days: int


@dataclass(frozen=True)
class Trend:
    per_decade: float
    first_year: int
    last_year: int


@dataclass(frozen=True)
class Records:
    highest: Extreme | None
    lowest: Extreme | None
    wettest: Extreme | None
    snowiest: Extreme | None
    windiest: Extreme | None
    longest_dry_spell: Spell | None
    longest_hot_spell: Spell | None


@dataclass(frozen=True)
class PastDay:
    year: int
    temp_max: float | None
    temp_min: float | None
    precipitation: float | None


@dataclass(frozen=True)
class Climate:
    first_date: date
    last_date: date
    baseline: tuple[int, int] | None
    months: list[Month]
    years: list[Year]
    trend: Trend | None
    records: Records
    on_this_day: list[PastDay]


def _mean(values: Iterable[float | None]) -> float | None:
    present = [v for v in values if v is not None]
    return fmean(present) if present else None


def _day_of_year(d: date) -> int:
    # A leap year gives Feb 29 its own place; other dates line up across years.
    return d.replace(year=2000).timetuple().tm_yday


def _extreme(days: Iterable[Day], value, highest: bool = True) -> Extreme | None:
    """The highest (or lowest) value and its date; the first occurrence wins a tie."""
    best: tuple[float, date] | None = None
    for day in days:
        v = value(day)
        if v is not None and (best is None or (v > best[0] if highest else v < best[0])):
            best = (v, day.date)
    return Extreme(round(best[0], 2), best[1]) if best else None


def _longest_spell(days: Sequence[Day], test) -> Spell | None:
    """The longest run of consecutive days passing `test`; a missing day ends a run."""
    best: Spell | None = None
    start = end = None
    for day in days:
        if not test(day):
            start = None
            continue
        if start is None or day.date - end != timedelta(days=1):
            start = day.date
        end = day.date
        length = (end - start).days + 1
        if best is None or length > best.days:
            best = Spell(length, start, end)
    return best


def _years_by_number(days: Sequence[Day]) -> dict[int, list[Day]]:
    years: dict[int, list[Day]] = defaultdict(list)
    for day in days:
        years[day.date.year].append(day)
    return years


def _complete(days: Sequence[Day]) -> bool:
    return sum(d.temp_mean is not None for d in days) >= COMPLETE_YEAR_DAYS


def choose_baseline(years: dict[int, list[Day]]) -> tuple[int, int] | None:
    """1991–2020 when enough of it is stored, else every complete year."""
    complete = sorted(y for y, days in years.items() if _complete(days))
    standard = [y for y in complete if STANDARD_BASELINE[0] <= y <= STANDARD_BASELINE[1]]
    if len(standard) >= MIN_BASELINE_YEARS:
        return standard[0], standard[-1]
    if complete:
        return complete[0], complete[-1]
    return None


def daily_normals(days: Sequence[Day], baseline: tuple[int, int]) -> dict[int, float]:
    """Baseline mean temperature for each day of the year, smoothed over ±7 days."""
    by_day: dict[int, list[float]] = defaultdict(list)
    for day in days:
        if baseline[0] <= day.date.year <= baseline[1] and day.temp_mean is not None:
            by_day[_day_of_year(day.date)].append(day.temp_mean)
    sums = {d: (sum(v), len(v)) for d, v in by_day.items()}
    normals = {}
    for target in range(1, 367):
        total = count = 0.0
        for offset in range(-SMOOTHING_DAYS, SMOOTHING_DAYS + 1):
            s, n = sums.get((target - 1 + offset) % 366 + 1, (0.0, 0))
            total += s
            count += n
        if count:
            normals[target] = total / count
    return normals


def _monthly(days: Sequence[Day], baseline: tuple[int, int] | None) -> list[Month]:
    in_baseline = [d for d in days if baseline is None or baseline[0] <= d.date.year <= baseline[1]]
    # Monthly totals only from months with nearly every day present.
    months: dict[tuple[int, int], list[Day]] = defaultdict(list)
    for d in in_baseline:
        months[(d.date.year, d.date.month)].append(d)
    result = []
    for month in range(1, 13):
        daily = [d for d in in_baseline if d.date.month == month]
        full = [v for (_, m), v in months.items() if m == month and len(v) >= 28]
        rain = [v for v in full if all(d.precipitation is not None for d in v)]
        sun = [v for v in full if all(d.sunshine_seconds is not None for d in v)]
        everything = [d for d in days if d.date.month == month]
        result.append(
            Month(
                month=month,
                temp_max=_round(_mean(d.temp_max for d in daily)),
                temp_min=_round(_mean(d.temp_min for d in daily)),
                temp_mean=_round(_mean(d.temp_mean for d in daily)),
                precipitation=_round(_mean(sum(d.precipitation for d in v) for v in rain)),
                wet_days=_round(_mean(sum(d.precipitation >= WET_DAY_MM for d in v) for v in rain)),
                sunshine_hours=_round(
                    _mean(sum(d.sunshine_seconds for d in v) / 3600 for v in sun)
                ),
                record_high=_extreme(everything, lambda d: d.temp_max),
                record_low=_extreme(everything, lambda d: d.temp_min, highest=False),
            )
        )
    return result


def _round(value: float | None, digits: int = 2) -> float | None:
    return None if value is None else round(value, digits)


def _yearly(years: dict[int, list[Day]], normals: dict[int, float]) -> list[Year]:
    result = []
    for number in sorted(years):
        days = years[number]
        departures = [
            d.temp_mean - normals[_day_of_year(d.date)]
            for d in days
            if d.temp_mean is not None and _day_of_year(d.date) in normals
        ]
        complete = _complete(days)
        precipitation = [d.precipitation for d in days if d.precipitation is not None]
        result.append(
            Year(
                year=number,
                days=len(days),
                complete=complete,
                temp_mean=_round(_mean(d.temp_mean for d in days)),
                anomaly=_round(fmean(departures)) if departures else None,
                # A partial year's total would read as a dry year, so only complete ones.
                precipitation=_round(sum(precipitation)) if complete and precipitation else None,
                hot_days=sum(d.temp_max is not None and d.temp_max >= HOT_DAY_C for d in days),
                frost_days=sum(d.temp_min is not None and d.temp_min < 0 for d in days),
            )
        )
    return result


def warming_trend(years: Sequence[Year]) -> Trend | None:
    """Least-squares slope of complete years' anomalies, per decade."""
    points = [(y.year, y.anomaly) for y in years if y.complete and y.anomaly is not None]
    if len(points) < MIN_TREND_YEARS:
        return None
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    mx, my = fmean(xs), fmean(ys)
    slope = sum((x - mx) * (y - my) for x, y in points) / sum((x - mx) ** 2 for x in xs)
    return Trend(per_decade=round(slope * 10, 2), first_year=xs[0], last_year=xs[-1])


def _on_this_day(days: Sequence[Day], today: date) -> list[PastDay]:
    return [
        PastDay(d.date.year, d.temp_max, d.temp_min, d.precipitation)
        for d in days
        if (d.date.month, d.date.day) == (today.month, today.day) and d.date.year < today.year
    ]


def summarize(days: Sequence[Day], today: date) -> Climate | None:
    """The climate of the stored days (in date order); None when there are none."""
    if not days:
        return None
    years = _years_by_number(days)
    baseline = choose_baseline(years)
    normals = daily_normals(days, baseline) if baseline else {}
    yearly = _yearly(years, normals)
    return Climate(
        first_date=days[0].date,
        last_date=days[-1].date,
        baseline=baseline,
        months=_monthly(days, baseline),
        years=yearly,
        trend=warming_trend(yearly),
        records=Records(
            highest=_extreme(days, lambda d: d.temp_max),
            lowest=_extreme(days, lambda d: d.temp_min, highest=False),
            wettest=_extreme(days, lambda d: d.precipitation),
            snowiest=_extreme(days, lambda d: d.snowfall or None),
            windiest=_extreme(days, lambda d: d.wind_gusts_max),
            longest_dry_spell=_longest_spell(
                days, lambda d: d.precipitation is not None and d.precipitation < WET_DAY_MM
            ),
            longest_hot_spell=_longest_spell(
                days, lambda d: d.temp_max is not None and d.temp_max >= HOT_DAY_C
            ),
        ),
        on_this_day=_on_this_day(days, today),
    )
