// Weather from Open-Meteo, and the calculations that pilots need. Speeds are in m/s, times in ms.
const HOURLY = "wind_speed_10m,wind_gusts_10m,wind_direction_10m,wind_speed_80m,wind_speed_120m,wind_direction_120m,temperature_2m,dew_point_2m,precipitation,precipitation_probability,visibility,weather_code";

export const weatherUrl = (lat, lon) => `https://api.open-meteo.com/v1/forecast?latitude=${lat.toFixed(2)}&longitude=${lon.toFixed(2)}`
  + `&hourly=${HOURLY}&wind_speed_unit=ms&timeformat=unixtime&timezone=auto&forecast_days=3`;

/** Rows per hour. A missing value stays null: it must never turn into a calm 0. */
export function parseWeather(json) {
  const h = json?.hourly;
  if (!h?.time?.length || !h.wind_speed_10m) throw new Error("The weather service sent no wind forecast");
  const at = (name, i) => h[name]?.[i] ?? null;
  return { offset: json.utc_offset_seconds || 0, hours: h.time.map((t, i) => ({
    time: t * 1000, wind: at("wind_speed_10m", i), gust: at("wind_gusts_10m", i), dir: at("wind_direction_10m", i),
    wind80: at("wind_speed_80m", i), wind120: at("wind_speed_120m", i), dir120: at("wind_direction_120m", i),
    temp: at("temperature_2m", i), dew: at("dew_point_2m", i), rain: at("precipitation", i), rainChance: at("precipitation_probability", i),
    visibility: at("visibility", i), code: at("weather_code", i) })) };
}

/** The forecast between two hours. Gusts and rain are totals of the hour before, so they take the coming value. */
export function weatherAt(hours, now) {
  const i = hours.findIndex((h, n) => h.time <= now && hours[n + 1]?.time > now);
  if (i < 0) return null;
  const a = hours[i], b = hours[i + 1], t = (now - a.time) / (b.time - a.time), out = { ...a, time: now };
  for (const k of ["wind", "wind80", "wind120", "temp", "dew", "visibility"]) if (a[k] != null && b[k] != null) out[k] = a[k] + (b[k] - a[k]) * t;
  for (const k of ["gust", "rain", "rainChance"]) out[k] = b[k] ?? a[k];
  if (a.gust != null && b.gust != null) out.gust = Math.max(a.gust, b.gust);
  if (t > 0.5) for (const k of ["dir", "dir120", "code"]) out[k] = b[k] ?? a[k];
  return out;
}

export const kpUrl = "https://services.swpc.noaa.gov/products/noaa-planetary-k-index-forecast.json";

/** The planetary K-index now. NOAA changed this file from rows to objects in 2026; both are read. */
export function parseKp(json, now) {
  const head = Array.isArray(json?.[0]) ? json[0].map(s => String(s).toLowerCase()) : null;
  const rows = head ? json.slice(1).map(r => Object.fromEntries(head.map((k, i) => [k, r[i]]))) : json;
  if (!Array.isArray(rows)) throw new Error("Unknown K-index format");
  const times = rows.map(r => ({ t: Date.parse(String(r.time_tag).trim().replace(" ", "T").replace(/Z?$/, "Z")), kp: Number(r.kp ?? r.Kp) }));
  const row = times.find(r => r.t <= now && now < r.t + 3 * 3600000);
  if (!row || !isFinite(row.kp)) throw new Error("No K-index for this moment");
  return row.kp;
}

export const UNITS = {
  ms: { label: "m/s", of: v => v }, kmh: { label: "km/h", of: v => v * 3.6 }, kn: { label: "knots", of: v => v * 1.94384 },
  mph: { label: "mph", of: v => v * 2.23694 }, bft: { label: "Bft", of: v => v == null ? null : Math.min(12, Math.round((v / 0.836) ** (2 / 3))) },
};
export const speed = (v, unit) => v == null ? "–" : String(Math.round(UNITS[unit].of(v)));
