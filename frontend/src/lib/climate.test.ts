import { describe, expect, it } from 'vitest'

import type { ClimateMonth, DailyHistory } from '../api/client'
import { STRIPE_COLORS, monthsAgainstNormal, signedDegrees, stripeColor } from './climate'

describe('stripeColor', () => {
  it('runs from deep blue to deep red, symmetric around zero', () => {
    expect(stripeColor(-2, 2)).toBe(STRIPE_COLORS[0])
    expect(stripeColor(2, 2)).toBe(STRIPE_COLORS[15])
    expect(stripeColor(-0.01, 2)).toBe(STRIPE_COLORS[7])
    expect(stripeColor(0.01, 2)).toBe(STRIPE_COLORS[8])
    // Beyond the range stays at the deepest shade.
    expect(stripeColor(5, 2)).toBe(STRIPE_COLORS[15])
  })
})

describe('signedDegrees', () => {
  it('signs differences with a true minus', () => {
    expect(signedDegrees(0.34)).toBe('+0.3°')
    expect(signedDegrees(-1.25)).toBe('−1.3°')
    expect(signedDegrees(0.04)).toBe('±0.0°')
  })
})

describe('monthsAgainstNormal', () => {
  const normal = (month: number, mean: number, precipitation: number): ClimateMonth => ({
    month,
    temp_max: null,
    temp_min: null,
    temp_mean: mean,
    precipitation,
    wet_days: null,
    sunshine_hours: null,
    record_high: null,
    record_low: null,
  })
  const day = (date: string, mean: number, rain: number): DailyHistory => ({
    date,
    temp_max: null,
    temp_min: null,
    temp_mean: mean,
    precipitation_sum: rain,
    rain_sum: null,
    snowfall_sum: null,
    wind_speed_max: null,
    wind_gusts_max: null,
    sunshine_duration: null,
  })

  it('compares each month with its normal, leaving out thin or partial months', () => {
    const january = Array.from({ length: 31 }, (_, i) =>
      day(`2024-01-${String(i + 1).padStart(2, '0')}`, -2, 1),
    )
    const february = Array.from({ length: 10 }, (_, i) =>
      day(`2024-02-${String(i + 1).padStart(2, '0')}`, 5, 2),
    )
    const result = monthsAgainstNormal(
      [...january, ...february],
      [normal(1, -4, 60), normal(2, -3, 50), normal(3, 1, 55)],
    )
    expect(result).toHaveLength(2)
    expect(result[0]).toMatchObject({ month: 1, mean: -2, anomaly: 2, precipitation: 31 })
    expect(result[0]!.normalPrecipitation).toBe(60)
    // Ten days of February: too few for a mean or a total.
    expect(result[1]).toMatchObject({ month: 2, mean: null, anomaly: null, precipitation: null })
  })
})
