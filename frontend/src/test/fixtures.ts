import type {
  Climate,
  Alert,
  AirQuality,
  DailyHistory,
  Forecast,
  Hourly,
  Location,
  Observation,
  OverviewItem,
  Session,
} from '../api/client'

export const toronto: Location = {
  id: 1,
  name: 'Toronto',
  state: 'Ontario',
  country: 'CA',
  display_name: 'Toronto, Ontario, CA',
  lat: 43.6535,
  lon: -79.3839,
  utc_offset_seconds: -14400,
}

const hour = (n: number) => new Date(Date.UTC(2026, 9, 21, 14) + n * 3_600_000).toISOString()

export const observation = (n = 0, temp = 17): Observation => ({
  observed_at: hour(-n),
  temp,
  feels_like: temp - 1.5,
  temp_min: null,
  temp_max: null,
  pressure: 1015,
  humidity: 65,
  visibility: 10000,
  wind_speed: 4.5,
  wind_deg: 250,
  wind_gust: 8,
  clouds: 40,
  rain_1h: null,
  snow_1h: null,
  weather_main: 'Clouds',
  weather_description: 'scattered clouds',
  weather_icon: '03d',
  sunrise: '2026-10-21T11:24:00Z',
  sunset: '2026-10-21T22:15:00Z',
})

export const forecast: Forecast = {
  issued_at: hour(0),
  entries: Array.from({ length: 16 }, (_, i) => ({
    forecast_for: hour(3 * (i + 1)),
    temp: 10 + (i % 4),
    feels_like: 8 + (i % 4),
    humidity: 70,
    pressure: 1014,
    wind_speed: 5,
    wind_deg: 240,
    clouds: 50,
    pop: i === 5 ? 0.8 : 0.1,
    rain_3h: i === 5 ? 1.2 : null,
    snow_3h: null,
    weather_main: i === 5 ? 'Rain' : 'Clouds',
    weather_description: null,
    weather_icon: null,
  })),
}

// Toronto local time is UTC−4, so hour(0) is 10:00 local.
const uvAt = (n: number) => {
  const local = (10 + n) % 24
  return local >= 7 && local < 18 ? +(3.4 * Math.sin(((local - 7) / 11) * Math.PI)).toFixed(1) : 0
}

export const hourly: Hourly = {
  issued_at: hour(0),
  hours: Array.from({ length: 48 }, (_, i) => {
    const showery = i >= 2 && i <= 4
    const local = (10 + i) % 24
    return {
      forecast_for: hour(i),
      temp: 12 + (i % 6),
      feels_like: 10 + (i % 6),
      humidity: 65,
      pop: showery ? 0.7 : 0.05,
      precipitation: showery ? 0.8 : 0,
      rain: showery ? 0.8 : 0,
      snowfall: 0,
      weather_code: showery ? 61 : 2,
      clouds: showery ? 85 : 30,
      wind_speed: 4.5,
      wind_deg: 230,
      wind_gust: 9,
      uv_index: uvAt(i),
      is_day: local >= 7 && local < 18,
    }
  }),
  // From 14:30 (10:30 local): dry, then rain from 15:45.
  nowcast: [0, 0, 0, 0, 0, 0.1, 0.3, 0.2].map((mm, i) => ({
    forecast_for: new Date(Date.UTC(2026, 9, 21, 14, 30) + i * 15 * 60_000).toISOString(),
    precipitation: mm,
    snowfall: 0,
  })),
}

export const airQuality: AirQuality[] = Array.from({ length: 4 }, (_, i) => ({
  observed_at: hour(-3 * (3 - i)),
  aqi: 2,
  co: 210,
  no: 0.3,
  no2: 14,
  o3: 58,
  so2: 1.2,
  pm2_5: 6 + i,
  pm10: 10 + i,
  nh3: 0.9,
}))

export const history: DailyHistory[] = Array.from({ length: 400 }, (_, i) => {
  const date = new Date(Date.UTC(2025, 8, 16) + i * 86_400_000).toISOString().slice(0, 10)
  return {
    date,
    temp_max: 15 + (i % 10),
    temp_min: 5 + (i % 10),
    temp_mean: 10 + (i % 10),
    precipitation_sum: i % 5,
    rain_sum: i % 5,
    snowfall_sum: 0,
    wind_speed_max: 7,
    wind_gusts_max: 13,
    sunshine_duration: 25200,
  }
})

export const visitorSession: Session = {
  is_admin: false,
  auth_required: true,
  can_collect: true,
  alerts_enabled: true,
}
export const adminSession: Session = {
  is_admin: true,
  auth_required: true,
  can_collect: true,
  alerts_enabled: true,
}

export const overviewItem = (current: Observation | null = observation()): OverviewItem => ({
  location: toronto,
  current,
  air_quality: airQuality.at(-1) ?? null,
  today: { high: 19, low: 8 },
  normal: null,
  alerts: [],
})

export const windWarning: Alert = {
  sender: 'Environment and Climate Change Canada',
  event: 'Wind Warning',
  starts_at: hour(0),
  // 23:00 local.
  ends_at: hour(13),
  description: 'Strong winds that may cause damage are expected.\nGusts of 90 km/h.',
  tags: ['Wind'],
}

const mean = (month: number) => 8 - 12 * Math.cos(((month - 1) / 12) * 2 * Math.PI)

/** 25 years of climate, warming 0.3 °C a decade; 2026 still in progress. */
export const climate: Climate = {
  first_date: '2001-01-01',
  last_date: '2026-10-20',
  history_since: '1991-01-01',
  backfilling: true,
  baseline: { first_year: 2001, last_year: 2025 },
  months: Array.from({ length: 12 }, (_, i) => ({
    month: i + 1,
    temp_max: mean(i + 1) + 5,
    temp_min: mean(i + 1) - 5,
    temp_mean: mean(i + 1),
    precipitation: 60 + i,
    wet_days: 10,
    sunshine_hours: 150,
    record_high: { value: mean(i + 1) + 15, date: `2012-${String(i + 1).padStart(2, '0')}-10` },
    record_low: { value: mean(i + 1) - 15, date: `2004-${String(i + 1).padStart(2, '0')}-10` },
  })),
  years: Array.from({ length: 26 }, (_, i) => ({
    year: 2001 + i,
    days: i === 25 ? 293 : 365,
    complete: i !== 25,
    temp_mean: 8 + 0.03 * i,
    anomaly: 0.03 * (i - 12),
    precipitation: i === 25 ? null : 800,
    hot_days: i % 4,
    frost_days: 60 - i,
  })),
  trend: { per_decade: 0.3, first_year: 2001, last_year: 2025 },
  records: {
    highest: { value: 36.4, date: '2012-07-17' },
    lowest: { value: -24.1, date: '2004-01-15' },
    wettest: { value: 97.2, date: '2013-07-08' },
    snowiest: { value: 31.5, date: '2008-02-06' },
    windiest: { value: 27.3, date: '2019-04-10' },
    longest_dry_spell: { days: 24, start: '2012-06-20', end: '2012-07-13' },
    longest_hot_spell: { days: 5, start: '2018-06-29', end: '2018-07-03' },
  },
  on_this_day: Array.from({ length: 25 }, (_, i) => ({
    year: 2001 + i,
    temp_max: 12 + (i % 7),
    temp_min: 3 + (i % 5),
    precipitation: i % 3 === 0 ? 4 : 0,
  })),
}
