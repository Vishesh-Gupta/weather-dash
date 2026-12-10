import { Chart } from '@tanstack/charts/react'
import { useQuery } from '@tanstack/react-query'
import { useMemo, useState } from 'react'

import type { Climate, ClimateYear } from '../api/client'
import { historyQuery } from '../api/queries'
import {
  climatePrecipitationChart,
  climateTemperatureChart,
  monthlyAnomalyChart,
} from '../charts/definitions'
import type { ChartPalette } from '../charts/palette'
import {
  MONTH_NAMES,
  STRIPE_COLORS,
  monthDate,
  monthsAgainstNormal,
  signedDegrees,
  stripeColor,
} from '../lib/climate'
import { formatDate, formatDayMonth, parseDate } from '../lib/time'
import type { Units } from '../lib/units'
import { ChartCard } from './ChartCard'
import { ErrorNotice, Loading } from './States'

const day = (iso: string) => formatDate(parseDate(iso))
const baselineLabel = (climate: Climate) =>
  climate.baseline
    ? `${climate.baseline.first_year}–${climate.baseline.last_year}`
    : 'all stored years'

/** Converts a temperature difference (no offset) to the viewer's units. */
const delta = (units: Units, celsius: number) => units.temp(celsius) - units.temp(0)

export function ClimateHeader({ climate, name }: { climate: Climate; name: string }) {
  const years =
    new Date(climate.last_date).getUTCFullYear() - new Date(climate.first_date).getUTCFullYear() + 1
  return (
    <header className="card climate-header">
      <h2>The climate of {name}</h2>
      <p className="caption">
        {years} {years === 1 ? 'year' : 'years'} of daily data, {day(climate.first_date)} to{' '}
        {day(climate.last_date)}, from the Open-Meteo archive (ERA5 reanalysis). Normals compare
        against {baselineLabel(climate)}.
      </p>
      {climate.backfilling ? (
        <p className="climate-backfill" role="status">
          Older years are still arriving, five at a time, back to{' '}
          {new Date(climate.history_since).getUTCFullYear()}. Figures fill in as they do.
        </p>
      ) : null}
    </header>
  )
}

function Record({ label, value, when }: { label: string; value: string; when: string }) {
  return (
    <div className="record">
      <div className="record-label">{label}</div>
      <div className="record-value">{value}</div>
      <div className="record-when">{when}</div>
    </div>
  )
}

export function ClimateRecords({ climate, units }: { climate: Climate; units: Units }) {
  const r = climate.records
  const temp = (v: number) => `${units.temp(v).toFixed(1)}${units.tempLabel}`
  const digits = units.system === 'metric' ? 1 : 2
  const spell = (s: NonNullable<typeof r.longest_dry_spell>) =>
    `${formatDayMonth(parseDate(s.start))} – ${day(s.end)}`
  return (
    <section className="card" aria-labelledby="records-heading">
      <h2 id="records-heading">All-time records</h2>
      <div className="records">
        {r.highest ? (
          <Record label="Hottest day" value={temp(r.highest.value)} when={day(r.highest.date)} />
        ) : null}
        {r.lowest ? (
          <Record label="Coldest night" value={temp(r.lowest.value)} when={day(r.lowest.date)} />
        ) : null}
        {r.wettest ? (
          <Record
            label="Wettest day"
            value={`${units.precip(r.wettest.value).toFixed(digits)} ${units.precipLabel}`}
            when={day(r.wettest.date)}
          />
        ) : null}
        {r.snowiest ? (
          <Record
            label="Snowiest day"
            // Snowfall is reported in centimetres: 1 cm = 10 mm.
            value={
              units.system === 'metric'
                ? `${r.snowiest.value.toFixed(1)} cm`
                : `${units.precip(r.snowiest.value * 10).toFixed(1)} in`
            }
            when={day(r.snowiest.date)}
          />
        ) : null}
        {r.windiest ? (
          <Record
            label="Strongest gust"
            value={`${Math.round(units.wind(r.windiest.value))} ${units.windLabel}`}
            when={day(r.windiest.date)}
          />
        ) : null}
        {r.longest_dry_spell ? (
          <Record
            label="Longest dry spell"
            value={`${r.longest_dry_spell.days} days`}
            when={spell(r.longest_dry_spell)}
          />
        ) : null}
        {r.longest_hot_spell ? (
          <Record
            label={`Longest run of ${Math.round(units.temp(30))}${units.tempLabel}+ days`}
            value={`${r.longest_hot_spell.days} days`}
            when={spell(r.longest_hot_spell)}
          />
        ) : null}
      </div>
    </section>
  )
}

export function WarmingStripes({ climate, units }: { climate: Climate; units: Units }) {
  const years = climate.years.filter((y) => y.anomaly != null)
  const [focused, setFocused] = useState<ClimateYear | null>(null)
  if (years.length < 2) return null
  const range = Math.max(...years.map((y) => Math.abs(y.anomaly!)), 0.5)
  const trend = climate.trend
  const describe = (y: ClimateYear) =>
    `${y.year}${y.complete ? '' : ' (so far)'}: ${signedDegrees(delta(units, y.anomaly!))} against ${baselineLabel(climate)}`
  const shown = focused ?? years.at(-1)!
  return (
    <section className="card" aria-labelledby="stripes-heading">
      <h2 id="stripes-heading">Year by year</h2>
      <p className="caption">
        Each stripe is a year&apos;s temperature against the {baselineLabel(climate)} average: blue
        cooler, red warmer.{' '}
        {trend ? (
          <strong>
            {trend.per_decade >= 0 ? 'Warming' : 'Cooling'} by{' '}
            {Math.abs(delta(units, trend.per_decade)).toFixed(2)}
            {units.tempLabel} per decade since {trend.first_year}.
          </strong>
        ) : (
          'A trend needs at least ten complete years.'
        )}
      </p>
      <div
        className="stripes"
        role="img"
        aria-label={`Warming stripes, ${years[0]!.year} to ${years.at(-1)!.year}. ${
          trend ? `Trend ${signedDegrees(delta(units, trend.per_decade), 2)} per decade.` : ''
        } The table below lists every year.`}
        onMouseLeave={() => setFocused(null)}
      >
        {years.map((y) => (
          <span
            key={y.year}
            className={y.complete ? 'stripe' : 'stripe is-partial'}
            style={{ background: stripeColor(y.anomaly!, range) }}
            title={describe(y)}
            onMouseEnter={() => setFocused(y)}
          />
        ))}
      </div>
      <div className="stripes-axis" aria-hidden="true">
        <span>{years[0]!.year}</span>
        <span className="stripes-focus">{describe(shown)}</span>
        <span>{years.at(-1)!.year}</span>
      </div>
      <div className="stripes-legend" aria-hidden="true">
        <span>{signedDegrees(-delta(units, range))}</span>
        <span className="stripes-legend-scale">
          {STRIPE_COLORS.map((c) => (
            <span key={c} style={{ background: c }} />
          ))}
        </span>
        <span>{signedDegrees(delta(units, range))}</span>
      </div>
      <details className="year-table">
        <summary>Every year</summary>
        <YearTable climate={climate} units={units} />
      </details>
    </section>
  )
}

function YearTable({ climate, units }: { climate: Climate; units: Units }) {
  const digits = units.system === 'metric' ? 0 : 1
  return (
    // Scrolls on its own, so it must be reachable from the keyboard.
    <div className="table-wrap" tabIndex={0} role="region" aria-label="Each year against normal">
      <table className="data">
        <caption className="visually-hidden">Each year against normal</caption>
        <thead>
          <tr>
            <th scope="col">Year</th>
            <th scope="col">Average ({units.tempLabel})</th>
            <th scope="col">Against normal</th>
            <th scope="col">Precipitation ({units.precipLabel})</th>
            <th scope="col">Days ≥ {Math.round(units.temp(30))}°</th>
            <th scope="col">Frost days</th>
          </tr>
        </thead>
        <tbody>
          {[...climate.years].reverse().map((y) => (
            <tr key={y.year}>
              <th scope="row">
                {y.year}
                {y.complete ? '' : ' (so far)'}
              </th>
              <td>{y.temp_mean == null ? '–' : units.temp(y.temp_mean).toFixed(1)}</td>
              <td>{y.anomaly == null ? '–' : signedDegrees(delta(units, y.anomaly))}</td>
              <td>
                {y.precipitation == null ? '–' : units.precip(y.precipitation).toFixed(digits)}
              </td>
              <td>{y.hot_days}</td>
              <td>{y.frost_days}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

export function MonthByMonth({
  climate,
  units,
  palette,
}: {
  climate: Climate
  units: Units
  palette: ChartPalette
}) {
  const baseline = baselineLabel(climate)
  const charts = useMemo(() => {
    const temps = climate.months.flatMap((m) =>
      m.temp_min == null || m.temp_max == null || m.temp_mean == null
        ? []
        : [
            {
              month: monthDate(m.month),
              low: units.temp(m.temp_min),
              high: units.temp(m.temp_max),
              mean: units.temp(m.temp_mean),
            },
          ],
    )
    const rain = climate.months.flatMap((m) =>
      m.precipitation == null
        ? []
        : [
            {
              month: monthDate(m.month),
              total: units.precip(m.precipitation),
              wetDays: m.wet_days,
            },
          ],
    )
    return {
      temperature:
        temps.length >= 2
          ? climateTemperatureChart(temps, { unit: units.tempLabel, palette, baseline })
          : null,
      rain: rain.length
        ? climatePrecipitationChart(rain, { unit: units.precipLabel, palette, baseline })
        : null,
    }
  }, [climate, units, palette, baseline])
  const temp = (v: number | null) => (v == null ? '–' : `${Math.round(units.temp(v))}°`)
  return (
    <ChartCard
      title="Month by month"
      description={`A typical year, ${baseline}: average daily high and low, and precipitation.`}
    >
      {charts.temperature ? (
        <Chart
          definition={charts.temperature}
          height={240}
          className="chart"
          ariaLabel={`Average high, mean and low temperature for each month, ${baseline}`}
        />
      ) : null}
      {charts.rain ? (
        <Chart
          definition={charts.rain}
          height={180}
          className="chart"
          ariaLabel={`Average precipitation for each month, ${baseline}`}
        />
      ) : null}
      <details className="year-table">
        <summary>Monthly normals and records</summary>
        <div
          className="table-wrap"
          tabIndex={0}
          role="region"
          aria-label="Monthly normals and records"
        >
          <table className="data">
            <caption className="visually-hidden">Monthly normals and records</caption>
            <thead>
              <tr>
                <th scope="col">Month</th>
                <th scope="col">High</th>
                <th scope="col">Low</th>
                <th scope="col">Precipitation ({units.precipLabel})</th>
                <th scope="col">Wet days</th>
                <th scope="col">Sunshine (h)</th>
                <th scope="col">Record high</th>
                <th scope="col">Record low</th>
              </tr>
            </thead>
            <tbody>
              {climate.months.map((m) => (
                <tr key={m.month}>
                  <th scope="row">{MONTH_NAMES[m.month - 1]}</th>
                  <td>{temp(m.temp_max)}</td>
                  <td>{temp(m.temp_min)}</td>
                  <td>
                    {m.precipitation == null
                      ? '–'
                      : units.precip(m.precipitation).toFixed(units.system === 'metric' ? 0 : 1)}
                  </td>
                  <td>{m.wet_days == null ? '–' : Math.round(m.wet_days)}</td>
                  <td>{m.sunshine_hours == null ? '–' : Math.round(m.sunshine_hours)}</td>
                  <td>
                    {m.record_high
                      ? `${temp(m.record_high.value)} (${m.record_high.date.slice(0, 4)})`
                      : '–'}
                  </td>
                  <td>
                    {m.record_low
                      ? `${temp(m.record_low.value)} (${m.record_low.date.slice(0, 4)})`
                      : '–'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </ChartCard>
  )
}

export function OnThisDay({
  climate,
  units,
  today,
}: {
  climate: Climate
  units: Units
  /** The location's date, YYYY-MM-DD. */
  today: string
}) {
  const past = climate.on_this_day.filter((d) => d.temp_max != null)
  if (past.length < 2) return null
  const warmest = past.reduce((a, b) => (b.temp_max! > a.temp_max! ? b : a))
  const coldest = past.reduce((a, b) => (b.temp_max! < a.temp_max! ? b : a))
  const rainy = climate.on_this_day.filter((d) => (d.precipitation ?? 0) >= 1).length
  const lo = Math.min(...past.map((d) => d.temp_min ?? d.temp_max!))
  const hi = Math.max(...past.map((d) => d.temp_max!))
  const span = hi - lo || 1
  const label = formatDayMonth(parseDate(today))
  const temp = (v: number) => `${Math.round(units.temp(v))}°`
  return (
    <section className="card" aria-labelledby="this-day-heading">
      <h2 id="this-day-heading">{label} in past years</h2>
      <p className="caption">
        Warmest {temp(warmest.temp_max!)} in {warmest.year}, coolest {temp(coldest.temp_max!)} in{' '}
        {coldest.year}. Rain or snow on {rainy} of {climate.on_this_day.length} years.
      </p>
      <ol className="this-day" aria-label={`Each year's high and low on ${label}`}>
        {past.map((d) => {
          const top = ((hi - d.temp_max!) / span) * 100
          const bottom = (((d.temp_min ?? d.temp_max!) - lo) / span) * 100
          return (
            <li
              key={d.year}
              className={
                d.year === warmest.year
                  ? 'is-warmest'
                  : d.year === coldest.year
                    ? 'is-coldest'
                    : undefined
              }
              title={`${d.year}: high ${temp(d.temp_max!)}${d.temp_min == null ? '' : `, low ${temp(d.temp_min)}`}${(d.precipitation ?? 0) >= 1 ? ', wet' : ''}`}
            >
              <span className="this-day-bar" style={{ top: `${top}%`, bottom: `${bottom}%` }} />
              {(d.precipitation ?? 0) >= 1 ? <span className="this-day-wet" /> : null}
              <span className="visually-hidden">
                {d.year}: high {temp(d.temp_max!)}
                {d.temp_min == null ? '' : `, low ${temp(d.temp_min)}`}
              </span>
            </li>
          )
        })}
      </ol>
      <div className="stripes-axis" aria-hidden="true">
        <span>{past[0]!.year}</span>
        <span>{past.at(-1)!.year}</span>
      </div>
    </section>
  )
}

export function YearInDetail({
  climate,
  locationId,
  units,
}: {
  climate: Climate
  locationId: number
  units: Units
}) {
  const years = climate.years.filter((y) => y.anomaly != null)
  const latestComplete = [...years].reverse().find((y) => y.complete) ?? years.at(-1)
  const [year, setYear] = useState(latestComplete?.year)
  const chosen = years.find((y) => y.year === year)
  const { data, isPending, error, refetch } = useQuery({
    ...historyQuery(locationId, `${year}-01-01`, `${year}-12-31`),
    enabled: year != null,
  })
  const months = useMemo(
    () => (data ? monthsAgainstNormal(data, climate.months) : []),
    [data, climate.months],
  )
  const chart = useMemo(() => {
    const rows = months.flatMap((m) =>
      m.anomaly == null ? [] : [{ month: monthDate(m.month), anomaly: delta(units, m.anomaly) }],
    )
    return rows.length
      ? monthlyAnomalyChart(rows, { warm: STRIPE_COLORS[12], cool: STRIPE_COLORS[3] })
      : null
  }, [months, units])
  if (!chosen) return null
  const totalRain =
    months.every((m) => m.precipitation != null) && months.length === 12
      ? months.reduce((sum, m) => sum + m.precipitation!, 0)
      : null
  const normalRain = climate.months.every((m) => m.precipitation != null)
    ? climate.months.reduce((sum, m) => sum + m.precipitation!, 0)
    : null
  return (
    <section className="card" aria-labelledby="year-heading">
      <div className="card-head">
        <h2 id="year-heading">A year against normal</h2>
        <label className="year-select">
          <span>Year</span>
          <select value={year} onChange={(e) => setYear(Number(e.target.value))}>
            {[...years].reverse().map((y) => (
              <option key={y.year} value={y.year}>
                {y.year}
                {y.complete ? '' : ' (so far)'}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="year-facts">
        <div>
          <div className="record-label">Temperature</div>
          <div className="record-value">{signedDegrees(delta(units, chosen.anomaly!))}</div>
          <div className="record-when">against {baselineLabel(climate)}</div>
        </div>
        {totalRain != null && normalRain ? (
          <div>
            <div className="record-label">Precipitation</div>
            <div className="record-value">{Math.round((totalRain / normalRain) * 100)}%</div>
            <div className="record-when">of normal</div>
          </div>
        ) : null}
        <div>
          <div className="record-label">Days ≥ {Math.round(units.temp(30))}°</div>
          <div className="record-value">{chosen.hot_days}</div>
        </div>
        <div>
          <div className="record-label">Frost days</div>
          <div className="record-value">{chosen.frost_days}</div>
        </div>
      </div>
      {isPending ? (
        <Loading height={220} />
      ) : error ? (
        <ErrorNotice error={error} onRetry={() => void refetch()} />
      ) : chart ? (
        <Chart
          definition={chart}
          height={220}
          className="chart"
          ariaLabel={`Each month of ${year} against its normal`}
        />
      ) : null}
    </section>
  )
}
