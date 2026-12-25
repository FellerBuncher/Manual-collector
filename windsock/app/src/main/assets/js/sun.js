// Where the sun stands, and when it passes the heights that matter to pilots.
const rad = Math.PI / 180, MIN = 60000;

/** Azimuth (from north) and altitude in degrees. Good to about 0.1 degree, refraction not included. */
export function sunAt(ms, lat, lon) {
  const n = ms / 86400000 + 2440587.5 - 2451545;
  const g = (357.529 + 0.98560028 * n) * rad;
  const L = 280.459 + 0.98564736 * n;
  const l = (L + 1.915 * Math.sin(g) + 0.02 * Math.sin(2 * g)) * rad;
  const e = (23.439 - 0.00000036 * n) * rad;
  const ra = Math.atan2(Math.cos(e) * Math.sin(l), Math.cos(l)), dec = Math.asin(Math.sin(e) * Math.sin(l));
  const ha = ((18.697374558 + 24.06570982441908 * n) % 24 * 15 + lon) * rad - ra;
  const alt = Math.asin(Math.sin(lat * rad) * Math.sin(dec) + Math.cos(lat * rad) * Math.cos(dec) * Math.cos(ha));
  const az = Math.atan2(-Math.sin(ha), Math.tan(dec) * Math.cos(lat * rad) - Math.sin(lat * rad) * Math.cos(ha));
  return { az: (az / rad + 360) % 360, alt: alt / rad };
}

function crossings(start, lat, lon, height) {
  const f = t => sunAt(t, lat, lon).alt - height, step = 10 * MIN;
  let up = null, down = null;
  for (let t = start; t < start + 1440 * MIN; t += step) {
    const rising = f(t + step) > f(t);
    if (f(t) * f(t + step) > 0 || (rising ? up : down) !== null) continue;
    let a = t, b = t + step;
    for (let i = 0; i < 12; i++) { const m = (a + b) / 2; if (f(a) * f(m) <= 0) b = m; else a = m; }
    if (rising) up = a; else down = a;
  }
  return { up, down };
}

/** Times (ms, or null when it does not happen) for the local day that contains `ms`. */
export function sunDay(ms, lat, lon, offsetSeconds) {
  const start = Math.floor((ms + offsetSeconds * 1000) / 86400000) * 86400000 - offsetSeconds * 1000;
  const rise = crossings(start, lat, lon, -0.833), civil = crossings(start, lat, lon, -6), gold = crossings(start, lat, lon, 6);
  return { dawn: civil.up, sunrise: rise.up, goldenEnd: gold.up, goldenStart: gold.down, sunset: rise.down, dusk: civil.down };
}

/** Is this moment night? "civil": the EU, UK and US drone rules. "udp": sunset + 15 minutes, as in the Netherlands. */
export function isNight(ms, lat, lon, kind) {
  if (kind === "udp") {
    const up = t => sunAt(t, lat, lon).alt > -0.833;
    return !up(ms) && !up(ms - 15 * MIN) && !up(ms + 15 * MIN);
  }
  return sunAt(ms, lat, lon).alt < -6;
}
