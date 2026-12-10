// Helpers for the History page's climate views. Inputs are metric (°C, mm), as the API
// returns them; components convert to the viewer's units when displaying.

import type { ClimateMonth, DailyHistory } from '../api/client'

export const MONTH_NAMES = [
  'Jan',
  'Feb',
  'Mar',
  'Apr',
  'May',
  'Jun',
  'Jul',
  'Aug',
  'Sep',
  'Oct',
  'Nov',
  'Dec',
] as const

/** A month as a Date (mid-month, in a fixed leap year) for charts with a time x-axis. */
export const monthDate = (month: number) => new Date(Date.UTC(2000, month - 1, 15))

// The warming stripes palette (Ed Hawkins, #ShowYourStripes): cool blues to warm reds.
export const STRIPE_COLORS = [
  '#08306b',
  '#08519c',
  '#2171b5',
  '#4292c6',
  '#6baed6',
  '#9ecae1',
  '#c6dbef',
  '#deebf7',
  '#fee0d2',
  '#fcbba1',
  '#fc9272',
  '#fb6a4a',
  '#ef3b2c',
  '#cb181d',
  '#a50f15',
  '#67000d',
] as const

/**
 * The stripe colour for an anomaly, on a scale symmetric around zero that reaches
 * its deepest shade at ±`range`.
 */
export function stripeColor(anomaly: number, range: number): string {
  const half = STRIPE_COLORS.length / 2
  const step = Math.min(half - 1, Math.floor((Math.abs(anomaly) / (range || 1)) * half))
  return anomaly < 0 ? STRIPE_COLORS[half - 1 - step]! : STRIPE_COLORS[half + step]!
}

export interface MonthAgainstNormal {
  month: number
  /** Mean temperature that month, °C; null without enough days. */
  mean: number | null
  /** Departure from the month's normal mean, °C. */
  anomaly: number | null
  /** Total precipitation, mm; null without every day. */
  precipitation: number | null
  normalPrecipitation: number | null
  days: number
}

/** A year's months from its daily history, each against the climate normal. */
export function monthsAgainstNormal(
  days: readonly DailyHistory[],
  normals: readonly ClimateMonth[],
): MonthAgainstNormal[] {
  const byMonth = new Map<number, DailyHistory[]>()
  for (const day of days) {
    const month = Number(day.date.slice(5, 7))
    byMonth.set(month, [...(byMonth.get(month) ?? []), day])
  }
  return normals.flatMap((normal) => {
    const rows = byMonth.get(normal.month)
    if (!rows?.length) return []
    const temps = rows.flatMap((r) => (r.temp_mean == null ? [] : [r.temp_mean]))
    const rain = rows.flatMap((r) => (r.precipitation_sum == null ? [] : [r.precipitation_sum]))
    // At least three weeks of a month say something about it; fewer could mislead.
    const mean = temps.length >= 21 ? temps.reduce((a, b) => a + b, 0) / temps.length : null
    const complete = rows.length >= 28 && rain.length === rows.length
    return [
      {
        month: normal.month,
        mean,
        anomaly: mean != null && normal.temp_mean != null ? mean - normal.temp_mean : null,
        precipitation: complete ? rain.reduce((a, b) => a + b, 0) : null,
        normalPrecipitation: normal.precipitation,
        days: rows.length,
      },
    ]
  })
}

/** "+0.3°" / "−1.2°" for a temperature difference already in display units. */
export function signedDegrees(value: number, digits = 1): string {
  const rounded = value.toFixed(digits)
  if (Number(rounded) === 0) return `±${(0).toFixed(digits)}°`
  return `${value > 0 ? '+' : '−'}${Math.abs(value).toFixed(digits)}°`
}
