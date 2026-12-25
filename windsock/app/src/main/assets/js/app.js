import { bearing, compass, distance, side } from "./geo.js";
import { sunAt, sunDay } from "./sun.js";
import { CLASSES, DRONES } from "./drones.js";
import { CHECKED, COUNTRIES, officialMap, ruleCountry, rulesFor } from "./rules.js";
import { localRules, pilotList } from "./local.js";
import { effect, EFFECTS, findZoneLink, parseZones, zonesAt, zonesNear, zoneText } from "./zones.js";
import { kpUrl, parseKp, parseWeather, speed, UNITS, weatherAt, weatherUrl } from "./weather.js";
import { hazardQuery, OVERPASS, parseHazards, parseSpots, spotQuery } from "./osm.js";
import { assess, bestWindow, howFar, windTip } from "./assess.js";

const $ = id => document.getElementById(id), native = window.Native;
// Map data is written by strangers: everything that goes into the page passes through esc().
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => `&#${c.charCodeAt(0)};`);
const store = { get(k, d) { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch { return d; } }, set(k, v) { localStorage.setItem(k, JSON.stringify(v)); } };

let settings = { drone: null, a2: false, purpose: "fun", unit: "ms", country: "auto", ...store.get("settings", {}) };
let mySpots = store.get("spots", []), tab = "now", point = null, gps = null, pinned = false, run = 0, loadedAt = 0, waiting = null;
// Every part is { state: "loading" | "ok" | "error", value, savedAt, error }.
let data = {}, gpsMarker = null, gpsArrow = null;
const value = k => data[k]?.state === "ok" ? data[k].value : null;
const drone = () => settings.drone || { name: "No drone chosen", cls: "none", grams: 900, camera: true, wind: 10 };

// ---- loading

/** Requests go through the app, which identifies itself, keeps answers for `ttl` seconds and falls back to an old answer. */
async function get(url, ttl, type = "json") {
  const r = await fetch(`/net?ttl=${ttl}&u=${encodeURIComponent(url)}`);
  if (!r.ok) throw new Error(r.status === 599 ? "No connection" : `The service answered ${r.status}`);
  return { body: await r[type](), savedAt: Number(r.headers.get("X-Saved-At")) || null };
}

async function overpass(query, ttl) {
  let last;
  for (const server of OVERPASS) {
    try {
      const r = await get(`${server}?data=${encodeURIComponent(query)}`, ttl);
      if (/error/i.test(r.body.remark || "")) throw new Error("The map service was too busy");
      return r;
    } catch (e) { last = e; }
  }
  throw last;
}

const loaders = {
  async place(p) {
    const r = await get(`https://nominatim.openstreetmap.org/reverse?format=jsonv2&zoom=14&addressdetails=1&accept-language=en&lat=${p.lat.toFixed(3)}&lon=${p.lon.toFixed(3)}`, 30 * 86400);
    const a = r.body.address || {};
    return { value: { code: (a.country_code || "").toUpperCase(), town: a.city || a.town || a.municipality || a.village || "", near: a.village || a.suburb || a.hamlet || a.town || a.city || "",
      region: a.state || a.province || "", country: a.country || "" }, savedAt: null };
  },
  async weather(p) { const r = await get(weatherUrl(p.lat, p.lon), 900); return { value: parseWeather(r.body), savedAt: r.savedAt }; },
  async kp() { const r = await get(kpUrl, 3600); return { value: parseKp(r.body, Date.now()), savedAt: r.savedAt }; },
  async around(p) { const r = await overpass(hazardQuery(p.lat, p.lon), 86400); return { value: parseHazards(r.body, [p.lat, p.lon]), savedAt: r.savedAt }; },
  async spots(p) { const r = await overpass(spotQuery(p.lat, p.lon), 7 * 86400); return { value: parseSpots(r.body, [p.lat, p.lon]), savedAt: r.savedAt }; },
};

const NL_PAGE = "https://www.luchtvaartindetoekomst.nl/onderwerpen/o/onbemande-luchtvaart";
const NL_HOSTS = ["www.luchtvaartindetoekomst.nl", "www.nieuwsienw.nl"]; // the page, and the ministry's file host
let dutchZones = null;
async function loadAirspace(p, country) {
  if (country === "NL") {
    if (!dutchZones || Date.now() - dutchZones.at > 12 * 3600000) {
      const page = await get(NL_PAGE, 86400, "text"), url = findZoneLink(page.body, NL_PAGE, NL_HOSTS);
      if (!url) throw new Error("The zone file was not found on the ministry's page");
      const file = await get(url, 86400);
      dutchZones = { zones: parseZones(file.body), at: Date.now(), savedAt: page.savedAt || file.savedAt };
    }
    return { value: { zones: dutchZones.zones }, savedAt: dutchZones.savedAt };
  }
  if (country === "US") {
    const r = await get("https://services6.arcgis.com/ssFJjBXIUyZDrSYZ/arcgis/rest/services/FAA_UAS_FacilityMap_Data/FeatureServer/0/query?f=json&where=1%3D1&geometryType=esriGeometryPoint&inSR=4326"
      + `&spatialRel=esriSpatialRelIntersects&returnGeometry=false&outFields=CEILING,APT1_ICAO,APT1_NAME&geometry=${p.lon.toFixed(4)},${p.lat.toFixed(4)}`, 86400);
    if (!Array.isArray(r.body.features)) throw new Error("The FAA map gave no answer");
    const cells = r.body.features.map(f => f.attributes).sort((a, b) => a.CEILING - b.CEILING);
    return { value: { ceiling: cells.length ? { feet: cells[0].CEILING, airport: cells[0].APT1_NAME || cells[0].APT1_ICAO || "airport" } : { feet: null } }, savedAt: r.savedAt };
  }
  throw new Error("This app has no zone data for this country");
}

function part(key, job, id) {
  data[key] = { state: "loading" };
  return job.then(r => ({ state: "ok", ...r }), e => ({ state: "error", error: e.message })).then(r => { if (id === run) { data[key] = r; render(); } });
}

const country = () => {
  if (settings.country !== "auto") return settings.country;
  const p = value("place");
  return p ? ruleCountry(p.code, point.lat, point.lon) : null;
};

const pilotFacts = () => ({ cls: drone().cls, sub: country() ? rulesFor(country(), drone(), settings)?.sub : null });

function load(p) {
  const id = ++run;
  point = p; loadedAt = Date.now(); data = {};
  for (const k of ["weather", "kp", "around"]) part(k, loaders[k](p), id);
  data.airspace = { state: "loading" };
  part("place", loaders.place(p), id).then(() => { if (id === run) part("airspace", loadAirspace(p, country()), id); });
  // The map service allows few requests at a time, so film spots wait for the hazards.
  data.spots = { state: "loading" };
  const near = () => { if (id === run) part("spots", loaders.spots(p), id); };
  const timer = setInterval(() => { if (id !== run) clearInterval(timer); else if (data.around.state !== "loading") { clearInterval(timer); near(); } }, 200);
  render(); drawPoint(true);
}

// ---- location

function onLocation(lat, lon, accuracy, altitude = null) {
  gps = { lat, lon, accuracy, altitude };
  clearTimeout(waiting);
  drawGps();
  if (pinned) return;
  const moved = point && distance([point.lat, point.lon], [lat, lon]) > 250 && Date.now() - loadedAt > 60000; // once a minute at most, for in the car
  if (!point || moved || point.accuracy > 200 && accuracy < 100) load(gps);
  else if (accuracy < point.accuracy && distance([point.lat, point.lon], [lat, lon]) < 250) { point = { ...point, accuracy }; render(); }
}
const locationProblem = text => { if (!point) { $("place-name").textContent = "No location"; $("place-sub").textContent = text; data = {}; render(); } };

function locate() {
  pinned = false;
  if (gps) load(gps);
  if (native) native.locate();
  else navigator.geolocation?.watchPosition(p => onLocation(p.coords.latitude, p.coords.longitude, p.coords.accuracy), () => locationProblem("Location is not available"));
  clearTimeout(waiting);
  waiting = setTimeout(() => locationProblem("Still searching. You can also tap the map."), 25000);
}

// ---- compass

// `turn` keeps counting past 360, so that the dial never spins the long way round.
let heading = null, turn = 0, roughCompass = false;
const facing = () => pinned ? null : heading; // someone looking at another place does not stand there

function onHeading(deg, rough) {
  turn += ((deg - turn) % 360 + 540) % 360 - 180;
  const first = heading === null || roughCompass !== rough;
  heading = deg; roughCompass = rough;
  if (first && point) render();
  turnAll();
}

/** Turns what is on screen without drawing it again: the compass reports several times a second. */
function turnAll() {
  const h = facing(), dial = document.querySelector(".turns");
  if (dial) dial.style.transform = `rotate(${h === null ? 0 : -turn}deg)`;
  document.querySelectorAll("[data-bearing]").forEach(e => { e.style.transform = `rotate(${Number(e.dataset.bearing) - (h === null ? 0 : turn)}deg)`; });
  const w = document.querySelector("[data-from]"), at = $("heading");
  if (w) w.textContent = h === null ? "" : `You face ${compass(h)}. The wind comes from ${side(Number(w.dataset.from), h)}.`;
  if (at) at.textContent = heading === null ? "no compass" : `${compass(heading)}, ${Math.round(heading) % 360}°`;
  if (gpsArrow) { gpsArrow.style.display = heading === null ? "none" : ""; gpsArrow.style.transform = `rotate(${turn}deg)`; }
}

// ---- results

const localTime = ms => ms == null ? "–" : new Date(ms + (value("weather")?.offset ?? -new Date().getTimezoneOffset() * 60) * 1000).toISOString().slice(11, 16);
const saved = k => data[k]?.savedAt ? ` Saved at ${localTime(data[k].savedAt)} on ${new Date(data[k].savedAt).toLocaleDateString()}, no connection since.` : "";

function result() {
  const now = Date.now(), w = value("weather"), rules = country() ? rulesFor(country(), drone(), settings, now) : null, air = value("airspace");
  const current = w ? weatherAt(w.hours, now) : null;
  const a = assess({ point, drone: drone(), rules, weather: current, kp: value("kp"), zones: air?.zones, ceiling: air?.ceiling, around: value("around"), unit: settings.unit, now });
  return { ...a, rules, current, now, busy: ["weather", "around", "place", "airspace"].some(k => data[k]?.state === "loading") };
}

function sock(dir, wind) {
  // Seen from above: the mouth faces the wind. Five full bands mean your drone's wind limit.
  const share = Math.min(1, wind / drone().wind), bands = Math.max(wind > 0.3 ? 1 : 0, Math.round(share * 5));
  let svg = "";
  for (let i = 0; i < 5; i++) {
    const y0 = 66 + i * 15, y1 = y0 + 15, w0 = 21 - i * 2.4, w1 = 21 - (i + 1) * 2.4;
    svg += `<path class="seg ${i < bands ? "sock-on" : "sock-off"}" d="M${100 - w0} ${y0}H${100 + w0}L${100 + w1} ${y1}H${100 - w1}Z"/>`;
  }
  const marks = Array.from({ length: 36 }, (_, i) => `<path class="dial" stroke-width="${i % 9 ? 1.5 : 3}" d="M100 14v${i % 9 ? 6 : 10}" transform="rotate(${i * 10} 100 100)"/>`).join("");
  return `<svg viewBox="0 0 200 200" role="img" aria-label="Wind from the ${compass(dir)}, blowing towards the ${compass(dir + 180)}">${facing() === null ? "" : `<path class="pole" d="M100 12l-7 -11h14z"/>`}<g class="turns" style="transform-origin:100px 100px">${marks}
    <text x="100" y="41">N</text><text x="166" y="105">E</text><text x="100" y="172">S</text><text x="34" y="105">W</text>
    <g class="sock" style="transform-origin:100px 100px;transform:rotate(${dir}deg)">${svg}<circle class="pole" cx="100" cy="64" r="4"/></g></g></svg>`;
}

function windChart(hours, now) {
  const list = hours.filter(h => h.time > now - 3600000).slice(0, 13), limit = drone().wind, top = Math.max(limit * 1.25, ...list.map(h => h.gust || 0)), W = 44, H = 120;
  const y = v => 14 + (1 - v / top) * H;
  const bars = list.map((h, i) => {
    const x = i * W + W / 2, by = y(h.wind ?? 0);
    return `<g data-hour="${h.time}"><rect class="hit" x="${i * W}" y="0" width="${W}" height="${H + 38}" rx="6"/>
      <path class="bar" d="M${x - 9} ${14 + H}V${Math.min(by + 4, 14 + H)}q0 -4 4 -4h10q4 0 4 4V${14 + H}Z"/>${h.gust == null ? "" : `<rect class="gust" x="${x - 11}" y="${y(h.gust) - 1.5}" width="22" height="3" rx="1.5"/>`}
      <text x="${x}" y="${H + 31}">${localTime(h.time).slice(0, 2)}</text></g>`;
  }).join("");
  return `<div class="chart"><svg width="${list.length * W}" height="${H + 40}" role="img" aria-label="Wind for the coming 12 hours">${bars}<path class="base" d="M0 ${14 + H}H${list.length * W}"/><path class="limit" d="M0 ${y(limit)}H${list.length * W}"/></svg></div>
    <p class="note">Orange is wind, the black mark is gusts, and the dashed line is your drone's limit. Tap an hour for details.</p><p id="hour" aria-live="polite"></p>`;
}

const span = ms => { const m = Math.round(ms / 60000); return m < 60 ? `${m} min` : `${Math.floor(m / 60)} h ${m % 60} min`; };

/** Sunrise, sunset and the hours in which you may fly. Calculated on the phone, so it needs no connection. */
function sunCard(now, rules, W) {
  const s = sunDay(now, point.lat, point.lon, W?.offset ?? -new Date().getTimezoneOffset() * 60), dutch = rules?.night === "forbidden";
  if (s.sunrise == null || s.sunset == null) return `<div class="card"><b>${sunAt(now, point.lat, point.lon).alt > -0.833 ? "The sun does not set today" : "The sun does not rise today"}</b></div>`;
  const left = now < s.sunrise ? `Sunrise in ${span(s.sunrise - now)}.` : now < s.sunset ? `${span(s.sunset - now)} of daylight left.` : "The sun has set.";
  const legal = !rules ? "" : dutch ? `You may fly from ${localTime(s.sunrise - 900000)} to ${localTime(s.sunset + 900000)}.`
    : s.dawn && s.dusk ? `Before ${localTime(s.dawn)} and after ${localTime(s.dusk)} it counts as night, and you need a light on the drone.` : "";
  return `<div class="card"><div class="facts sun"><div><span>Sunrise</span><b>${localTime(s.sunrise)}</b></div><div><span>Sunset</span><b>${localTime(s.sunset)}</b></div></div><p style="margin-top:8px">${left} ${legal}</p></div>`;
}

function renderNow() {
  if (!point) {
    $("now").innerHTML = `<div class="card"><h2>Where do you want to fly?</h2><p>Windsock uses your location to check rules, wind and hazards.</p><div class="acts"><button class="btn" data-act="locate">Use my location</button><button class="btn plain" data-act="map">Pick on the map</button></div></div>`;
    return;
  }
  const { findings, verdict, rules, current: w, now, busy } = result(), unit = UNITS[settings.unit].label, W = value("weather"), map = officialMap(country());
  let html = busy ? `<div class="verdict unknown" role="status"><b>Checking…</b><span>Wind, zones and hazards for this place.</span></div>`
    : `<div class="verdict ${verdict.level}" role="status"><b>${verdict.title}</b><span>${esc(findings[0].level === "ok" ? "Nothing found that stops you." : findings[0].title + ". " + findings[0].text)}</span></div>`;

  if (w && w.dir != null) {
    const row = (name, v, d) => v == null ? "" : `<tr><td>${name}</td><td>${speed(v, settings.unit)}</td><td>${d == null ? "" : compass(d)}</td></tr>`;
    html += `<div class="card"><div class="wind">${sock(w.dir, w.wind)}<div><div class="big">${speed(w.wind, settings.unit)} <small>${unit}</small></div><p>from the ${compass(w.dir)}</p>
      <table class="heights"><tr><th>Height</th><th>${unit}</th><th>From</th></tr>${row("120 m", w.wind120, w.dir120)}${row("80 m", w.wind80)}${row("10 m", w.wind, w.dir)}${row("Gusts", w.gust)}</table></div></div>
      <p data-from="${w.dir}"></p>${roughCompass && facing() !== null ? `<p class="note">The compass is not precise. Move the device in a figure of eight, away from metal.</p>` : ""}
      ${windTip(w) ? `<p style="margin-top:12px">${windTip(w)}</p>` : ""}${saved("weather") ? `<p class="note">${saved("weather")}</p>` : ""}</div>`;
  } else if (data.weather?.state === "error") html += `<div class="card"><b>No wind forecast</b><p class="note">${esc(data.weather.error)}.</p><button class="btn" data-act="reload">Try again</button></div>`;

  html += sunCard(now, rules, W);
  html += `<h2>What we checked</h2><ul class="rows">` + findings.map(f => `<li class="find ${f.level}"><span class="mark" aria-label="${{ stop: "Stop", warn: "Careful", ok: "Fine", unknown: "Not checked" }[f.level]}">${{ stop: "✕", warn: "!", ok: "✓", unknown: "?" }[f.level]}</span>
    <div><b>${esc(f.title)}</b><p>${esc(f.text)}</p>${/^zone/.test(f.id) ? `<button class="link" data-url="${esc(map.url)}">${esc(map.label)}</button>` : ""}${f.level === "unknown" && /^(around|wind)$/.test(f.id) ? `<button class="link" data-act="reload">Try again</button>` : ""}</div></li>`).join("") + `</ul>`;
  const old = ["airspace", "around"].map(saved).filter(Boolean)[0];
  if (old) html += `<p class="note">Zones or hazards:${esc(old)}</p>`;

  if (W && w) {
    const best = bestWindow(W.hours, now, drone().wind, rules, [point.lat, point.lon]), s = sunDay(now, point.lat, point.lon, W.offset), sun = sunAt(now, point.lat, point.lon), day = ms => localTime(ms);
    html += `<h2>Coming 12 hours</h2><div class="card"><p><b>${best ? `Best time: ${day(best.start)} to ${day(best.end)}` : "No good moment in the next 24 hours"}</b></p>${windChart(W.hours, now)}</div>
      <h2>Weather</h2><div class="card facts"><div><span>Golden hour</span><b>${s.goldenEnd && s.sunrise ? `until ${day(s.goldenEnd)}, ` : ""}${s.goldenStart ? `from ${day(s.goldenStart)}` : "all day"}</b></div>
      <div><span>Sun now</span><b>${sun.alt > 0 ? `${compass(sun.az)}, ${Math.round(sun.alt)}° high` : "below the horizon"}</b></div>
      <div><span>Temperature</span><b>${w.temp == null ? "–" : Math.round(w.temp) + " °C"}</b></div><div><span>Visibility</span><b>${w.visibility == null ? "–" : howFar(w.visibility)}</b></div>
      <div><span>Satellite reception</span><b>${value("kp") == null ? "not checked" : value("kp") >= 5 ? "disturbed" : "normal"}</b></div></div>`;
  }
  html += `<h2>Your position</h2><div class="card"><b>${point.lat.toFixed(5)}, ${point.lon.toFixed(5)}</b>${pinned || !gps ? "" : `<div class="facts" style="margin-top:12px"><div><span>GPS accuracy</span><b>${Math.round(gps.accuracy)} m</b></div><div><span>Above sea level</span><b>${gps.altitude == null ? "–" : Math.round(gps.altitude) + " m"}</b></div><div><span>You face</span><b id="heading"></b></div></div>`}<p class="note">Give this to the emergency services or a finder if you lose the drone.</p><button class="btn plain" data-act="share">Share position</button></div>
    <p class="note">Advice only, not a flight clearance. The pilot decides and stays responsible. Weather: <button class="link" data-url="https://open-meteo.com/">Open-Meteo.com</button> Map: <button class="link" data-url="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</button></p>`;
  $("now").innerHTML = html;
}

const links = r => r.url ? `<button class="link" data-url="${esc(r.url)}">${esc(r.action || "Read more")}</button>` : "";
const rows = list => `<ul class="rows">${list.map(r => `<li><b>${esc(r.title)}</b><p>${esc(r.text)}</p>${links(r)}</li>`).join("")}</ul>`;

function renderRules() {
  const c = country(), r = c && rulesFor(c, drone(), settings), place = value("place"), air = value("airspace");
  let html = "";
  if (!point) html = `<div class="card">Choose a place first, so that we know which rules apply.</div>`;
  else if (!r) html = data.place?.state === "loading" ? `<div class="card">Looking up the country…</div>`
    : `<div class="card"><h2>${place?.country ? `No rules for ${esc(place.country)} yet` : "Country unknown"}</h2><p>The app covers the EU, Iceland, Liechtenstein, Norway, Switzerland, the United Kingdom and the United States. Ask the local aviation authority, or choose the country yourself.</p><button class="btn" data-act="settings">Choose country</button></div>`;
  else html = `<h2>${esc(drone().name)} in ${/^(NL|GB|US)$/.test(c) ? "the " : ""}${esc(r.name)}</h2><div class="card"><b>${esc(r.category)}</b><p>${esc(r.summary)}</p>
      <div class="facts" style="margin-top:14px"><div><span>Highest</span><b>${r.height}</b></div><div><span>From people</span><b>${r.peopleM ? r.peopleM + " m" : "not over crowds"}</b></div><div><span>From built-up areas</span><b>${r.areasM ? r.areasM + " m" : "no set distance"}</b></div></div></div>
      <div class="acts" style="margin-bottom:12px"><button class="btn" data-url="${esc(r.map.url)}">${esc(r.map.label)}</button></div>`;
  if (point && (r || place)) {
    html += `<h2>Local rules${place?.town ? ` around ${esc(place.town)}` : ""}</h2>` + rows(localRules({ country: c, place, around: value("around"), zones: air?.zones ? zonesAt(air.zones, [point.lat, point.lon], pilotFacts()) : null, drone: drone() }))
      + (data.airspace?.state === "error" ? `<p class="note">Official zones not loaded: ${esc(data.airspace.error)}.</p>` : "") + (data.around?.state === "error" ? `<p class="note">Nature areas not checked: ${esc(data.around.error)}.</p>` : "");
  }
  if (r) html += `<h2>National rules</h2>` + rows(r.items) + `<p class="note">Rules last checked in ${CHECKED}. The authority's own text is what counts.</p>` + (r.source ? `<button class="link" data-url="${esc(r.source[1])}">${esc(r.source[0])}</button>` : "");
  $("rules").innerHTML = html;
}

const spotFlag = s => {
  const air = value("airspace"), zone = air?.zones && zonesAt(air.zones, s.at, pilotFacts()).find(f => f.floor === 0 && /forbidden|permission/.test(f.effect));
  const field = value("around")?.hazards.find(h => h.id === "airport" && h.at && distance(h.at, s.at) < 3000);
  return zone ? `In a restricted zone: ${zone.zone.name}` : field ? `Close to an airfield${field.name ? ": " + field.name : ""}` : "";
};

function lightTip(s) {
  const now = Date.now(), W = value("weather"), day = sunDay(now, s.at[0], s.at[1], W?.offset || 0);
  let t = day.goldenStart, end = day.sunset;
  if (end && end < now) { const next = sunDay(now + 86400000, s.at[0], s.at[1], W?.offset || 0); t = next.goldenStart; end = next.sunset; }
  if (!end) return "";
  const az = sunAt(end - 1800000, s.at[0], s.at[1]).az;
  return `Evening light from ${localTime(t ?? end - 3600000)}, sun in the ${compass(az)}. For a silhouette, film from the ${compass(az + 180)} side. For warm, lit detail, film from the ${compass(az)} side.`;
}

function renderSpots() {
  const list = value("spots"), state = data.spots?.state;
  const card = (s, i, mine) => { const flag = spotFlag(s), d = distance([point.lat, point.lon], s.at); return `<article class="card spot"><h3>${esc(s.name)}</h3><p class="meta"><svg class="to" data-bearing="${bearing([point.lat, point.lon], s.at).toFixed(1)}" viewBox="0 0 20 20" aria-hidden="true"><path d="M10 1l6 17l-6 -4l-6 4z"/></svg>${esc(s.label)}, ${howFar(d)} to the ${compass(bearing([point.lat, point.lon], s.at))}</p>
    ${flag ? `<p class="flag">${esc(flag)}</p>` : ""}<p>${esc(s.tip)}</p><p class="note">${lightTip(s)}</p>
    <div class="acts"><button class="link" data-check="${s.at}">Check this spot</button><button class="link" data-url="geo:${s.at}?q=${s.at}">Navigate</button><button class="link" data-url="https://commons.wikimedia.org/w/index.php?ns6=1&search=nearcoord:1km,${s.at}">Photos nearby</button>${mine ? `<button class="link" data-forget="${i}">Delete</button>` : ""}</div></article>`; };
  if (!point) { $("spots").innerHTML = `<div class="card">Choose a place first.</div>`; return; }
  const mine = mySpots.map((s, i) => ({ s, i })).filter(({ s }) => distance([point.lat, point.lon], s.at) < 50000);
  $("spots").innerHTML = `<h2>Your spots</h2>${mine.map(({ s, i }) => card(s, i, true)).join("") || `<p class="note">None within 50 km yet.</p>`}<button class="btn plain" data-act="save">Save this place</button>
    <h2>Within 10 km</h2>` + (state === "loading" ? `<div class="card">Looking for film spots…</div>` : state === "error" ? `<div class="card"><p>Film spots could not be loaded. ${esc(data.spots.error)}.</p><button class="btn" data-act="reload">Try again</button></div>`
      : !list?.length ? `<div class="card">No known spots here. Look for water, tree lines and patterns in fields on the map.</div>` : list.map(s => card(s)).join("") + `<p class="note">Check each spot before you fly: rules can differ from where you are now.</p>`);
}

const today = () => new Date().toDateString();
function renderList() {
  const r = point ? result() : null, w = r?.current, t = store.get("ticks", {}), ticks = t.day === today() ? t.ids : [];
  const lists = pilotList({ rules: r?.rules || null, drone: drone(), pilot: settings, weather: w, verdictIds: r?.findings.map(f => f.id), unitText: w ? `${speed(w.wind120, settings.unit)} ${UNITS[settings.unit].label} at 120 m, ${speed(w.wind, settings.unit)} near the ground.` : "" });
  const block = (title, l) => `<h2>${title}</h2><ul class="rows">${l.map(i => `<li><label class="tick"><input type="checkbox" data-tick="${i.id}" ${ticks.includes(i.id) ? "checked" : ""}><span><b>${esc(i.title)}</b>${i.text ? `<p>${esc(i.text)}</p>` : ""}</span></label></li>`).join("")}</ul>`;
  $("list").innerHTML = block("Have with you", lists.have) + block("Think about", lists.consider) + block("Before take-off", lists.takeoff) + `<button class="btn plain" data-act="untick">Start again</button><p class="note">Ticks clear every day.</p>`;
}

function render() {
  const d = drone(), p = value("place");
  $("drone").innerHTML = `${esc(d.name)}<small>${d.cls === "none" ? `no class, ${d.grams} g` : d.cls}</small>`;
  if (point) {
    $("place-name").textContent = p ? p.near || p.town || p.country : data.place?.state === "loading" ? "Checking this place…" : "Unnamed place";
    $("place-sub").textContent = `${pinned ? "Picked on the map" : `Within ${howFar(point.accuracy)}`}, checked ${new Date(loadedAt).toTimeString().slice(0, 5)}`;
  }
  // Leave the part that is being used alone: redrawing would lose the scroll position.
  ({ now: renderNow, rules: renderRules, spots: renderSpots, list: renderList, map() {} })[tab]();
  drawMap(); turnAll();
}

function show(t) {
  tab = t;
  document.querySelectorAll(".pane").forEach(e => e.classList.toggle("on", e.id === t));
  document.querySelectorAll("nav button").forEach(b => { b.classList.toggle("on", b.dataset.tab === t); b.setAttribute("aria-current", b.dataset.tab === t); });
  render(); map.invalidateSize();
}

// ---- map

const L = window.L, map = L.map("leaflet", { zoomControl: false }).setView([52.2, 5.3], 7);
map.attributionControl.setPrefix(false);
L.control.zoom({ position: "topright" }).addTo(map);
L.TileLayer.App = L.TileLayer.extend({ getTileUrl(c) { return `/net?ttl=604800&u=${encodeURIComponent(`https://tile.openstreetmap.org/${c.z}/${c.x}/${c.y}.png`)}`; } });
new L.TileLayer.App("", { maxZoom: 19, attribution: "© OpenStreetMap contributors" }).addTo(map);
const layers = { zones: L.layerGroup().addTo(map), hazards: L.layerGroup().addTo(map), spots: L.layerGroup().addTo(map), point: L.layerGroup().addTo(map), gps: L.layerGroup().addTo(map) };
const popup = (title, text) => { const e = document.createElement("div"), b = document.createElement("b"); b.textContent = title; e.append(b, text || ""); return e; };
const ZONE = { forbidden: "#c4161f", permission: "#c4161f", height: "#b27400", conditions: "#b27400", free: "#14693a" };
let drawn = {};

function drawGps() {
  if (!gps) return;
  if (!gpsMarker) {
    const icon = document.createElement("div");
    icon.innerHTML = `<svg viewBox="0 0 60 60"><path class="cone" d="M30 30L15 3Q30 -4 45 3Z"/><circle cx="30" cy="30" r="8"/></svg>`;
    gpsArrow = icon.querySelector(".cone");
    gpsMarker = L.marker([gps.lat, gps.lon], { icon: L.divIcon({ className: "me", html: icon, iconSize: [60, 60] }), interactive: false, keyboard: false }).addTo(layers.gps);
  }
  gpsMarker.setLatLng([gps.lat, gps.lon]);
  turnAll();
}
function drawPoint(move) {
  layers.point.clearLayers();
  const at = [point.lat, point.lon], r = country() && rulesFor(country(), drone(), settings);
  if (pinned) L.circleMarker(at, { radius: 9, color: "#fff", weight: 3, fillColor: "#10222d", fillOpacity: 1 }).addTo(layers.point);
  if (r?.areasM) L.circle(at, { radius: r.areasM, color: "#10222d", weight: 1.5, dashArray: "5 5", fill: false }).bindPopup(popup(`${r.areasM} m`, "Distance to keep from built-up areas.")).addTo(layers.point);
  if (move) map.setView(at, Math.max(map.getZoom(), 14));
}
function drawMap() {
  if (!point) return;
  const air = value("airspace"), around = value("around"), spots = value("spots");
  if (drawn.air !== air || drawn.at !== point) {
    layers.zones.clearLayers();
    for (const z of air?.zones ? zonesNear(air.zones, [point.lat, point.lon], 25000) : []) for (const p of z.parts) {
      const e = effect(z, pilotFacts());
      const style = { color: ZONE[e.effect], weight: 1.5, fillOpacity: p.lower > 0 ? 0.06 : 0.16, bubblingMouseEvents: true };
      const info = () => popup(z.name, `${EFFECTS[e.effect]}${e.max ? ` ${e.max} m` : ""}. ${p.lower > 0 ? `From ${Math.round(p.lower)} m ${p.lowerRef}. ` : ""}${zoneText(z)}`);
      (p.circle ? L.circle(p.circle.at, { ...style, radius: p.circle.radius }) : L.polygon(p.rings, style)).on("click", () => { zoneInfo = info(); }).addTo(layers.zones);
    }
    drawPoint(false);
  }
  if (drawn.around !== around) {
    layers.hazards.clearLayers();
    for (const h of around?.hazards || []) {
      for (const lines of h.shapes) for (const l of lines) {
        const pts = l.filter(Boolean);
        if (pts.length > 1 && /power|cable/.test(h.id)) L.polyline(pts, { color: "#c4161f", weight: 3, dashArray: "2 6" }).bindPopup(popup(h.label, h.advice)).addTo(layers.hazards);
        else if (pts.length && !/rail|road/.test(h.id)) L.circleMarker(pts[0], { radius: 8, color: "#c4161f", weight: 3, fillColor: "#fff", fillOpacity: 1 }).bindPopup(popup(h.count === 1 && h.name || h.label, h.advice)).addTo(layers.hazards);
      }
    }
  }
  if (drawn.spots !== spots || drawn.mine !== mySpots) {
    layers.spots.clearLayers();
    for (const s of [...(spots || []), ...mySpots]) L.circleMarker(s.at, { radius: 8, color: "#fff", weight: 2, fillColor: "#7a2f8f", fillOpacity: 1 }).bindPopup(popup(s.name, s.tip)).addTo(layers.spots);
  }
  drawn = { air, around, spots, at: point, mine: mySpots };
}
let zoneInfo = null;
map.on("click", e => {
  const box = zoneInfo || document.createElement("div"), b = document.createElement("button"), at = e.latlng.wrap();
  zoneInfo = null;
  b.className = "btn"; b.textContent = "Check this place";
  b.onclick = () => { map.closePopup(); pinned = true; load({ lat: at.lat, lon: at.lng, accuracy: 5 }); show("now"); };
  box.append(document.createElement("br"), b);
  L.popup().setLatLng(e.latlng).setContent(box).openOn(map);
});

// ---- settings

function openSettings() {
  const d = drone(), first = !settings.drone, u = settings.unit, opt = (v, label, sel) => `<option value="${v}" ${v === sel ? "selected" : ""}>${label}</option>`, version = native ? JSON.parse(native.info()).version : "test";
  $("settings").innerHTML = `<form method="dialog"><h2>${first ? "Which drone do you fly?" : "Drone and settings"}</h2>
    <label class="field">Fill in from a model<select id="s-model"><option value="">Choose…</option>${DRONES.map((x, i) => opt(i, x.name)).join("")}</select></label>
    <label class="field">Name<input id="s-name" maxlength="30" value="${first ? "" : esc(d.name)}" placeholder="My drone"></label>
    <label class="field">Class label<small>Printed on the drone. No label means "none", also for most older drones.</small><select id="s-cls">${CLASSES.map(c => opt(c, c === "none" ? "None" : c, d.cls)).join("")}</select></label>
    <div class="two"><label class="field">Take-off weight, g<input id="s-grams" type="number" inputmode="numeric" min="1" max="150000" required value="${first ? "" : d.grams}"></label>
    <label class="field">Wind limit, m/s<input id="s-wind" type="number" inputmode="decimal" min="1" max="40" step="0.1" required value="${first ? "" : d.wind}"></label></div>
    <label class="check"><input id="s-camera" type="checkbox" ${d.camera ? "checked" : ""}>It has a camera</label>
    <label class="check"><input id="s-a2" type="checkbox" ${settings.a2 ? "checked" : ""}>I hold the A2 certificate</label>
    <label class="field">Purpose<small>Changes the rules in the United States.</small><select id="s-purpose">${opt("fun", "Recreation", settings.purpose)}${opt("work", "Work", settings.purpose)}</select></label>
    <label class="field">Show wind in<select id="s-unit">${Object.entries(UNITS).map(([k, x]) => opt(k, x.label, u)).join("")}</select></label>
    <label class="field">Country<select id="s-country">${opt("auto", "From the location", settings.country)}${Object.entries(COUNTRIES).sort((a, b) => a[1].localeCompare(b[1])).map(([k, n]) => opt(k, n, settings.country)).join("")}</select></label>
    <div class="acts" style="margin-top:14px"><button class="btn" value="save">Save</button>${first ? "" : `<button class="btn plain" value="cancel" formnovalidate>Cancel</button>`}</div>
    <p class="note">Windsock ${esc(version)}. New versions install by themselves. <button type="button" class="link" data-act="update">Check for updates</button></p></form>`;
  $("s-model").onchange = e => { const m = DRONES[e.target.value]; if (m) { $("s-name").value = m.name; $("s-cls").value = m.cls; $("s-grams").value = m.grams; $("s-wind").value = m.wind; $("s-camera").checked = true; } };
  $("settings").returnValue = "";
  if (!$("settings").open) $("settings").showModal();
}
$("settings").addEventListener("close", () => {
  if ($("settings").returnValue !== "save") return;
  const before = settings.country;
  settings = { drone: { name: $("s-name").value.trim() || "My drone", cls: $("s-cls").value, grams: Number($("s-grams").value), wind: Number($("s-wind").value), camera: $("s-camera").checked },
    a2: $("s-a2").checked, purpose: $("s-purpose").value, unit: $("s-unit").value, country: $("s-country").value };
  store.set("settings", settings); drawn = {};
  if (point && before !== settings.country) load(point); else render();
});

// ---- buttons

const open = url => native ? native.open(url) : window.open(url, "_blank", "noopener");
const acts = {
  locate, map: () => show("map"), settings: openSettings, reload: () => load(point),
  share() { const t = `${point.lat.toFixed(5)}, ${point.lon.toFixed(5)} https://www.openstreetmap.org/?mlat=${point.lat.toFixed(5)}&mlon=${point.lon.toFixed(5)}#map=17/${point.lat.toFixed(5)}/${point.lon.toFixed(5)}`; native ? native.share(t) : navigator.clipboard?.writeText(t); },
  save() {
    const p = value("place"), box = $("settings");
    box.innerHTML = `<form method="dialog"><h2>Save this place</h2><label class="field">Name<input id="p-name" maxlength="60" value="${esc(p?.near || p?.town || "")}" required></label><label class="field">Notes<textarea id="p-note" rows="4" maxlength="500" placeholder="Best angle, parking, who to ask…"></textarea></label><div class="acts"><button class="btn" value="spot">Save</button><button class="btn plain" value="cancel" formnovalidate>Cancel</button></div></form>`;
    box.returnValue = ""; box.showModal();
    box.addEventListener("close", () => { if (box.returnValue !== "spot") return; mySpots = [...mySpots, { name: $("p-name").value.trim(), tip: $("p-note").value.trim(), label: "Your spot", at: [point.lat, point.lon] }]; store.set("spots", mySpots); render(); }, { once: true });
  },
  untick() { store.set("ticks", {}); render(); },
  update() { native?.checkUpdate(); },
  install() { native?.installUpdate(); },
};
document.addEventListener("click", e => {
  const b = e.target.closest("[data-url],[data-act],[data-check],[data-forget],[data-hour],[data-tab]");
  if (!b) return;
  const s = b.dataset;
  if (s.url) open(s.url);
  else if (s.act) acts[s.act]();
  else if (s.tab) show(s.tab);
  else if (s.check) { const [lat, lon] = s.check.split(",").map(Number); pinned = true; load({ lat, lon, accuracy: 5 }); show("now"); $("now").scrollTop = 0; }
  else if (s.forget) { mySpots = mySpots.filter((_, i) => i !== Number(s.forget)); store.set("spots", mySpots); render(); }
  else if (s.hour) {
    const h = value("weather")?.hours.find(x => x.time === Number(s.hour)), un = UNITS[settings.unit].label;
    if (!h) return;
    document.querySelectorAll(".chart g.on").forEach(g => g.classList.remove("on")); b.classList.add("on");
    $("hour").textContent = `${localTime(h.time)}: wind ${speed(h.wind, settings.unit)}, gusts ${speed(h.gust, settings.unit)}, at 120 m ${speed(h.wind120, settings.unit)} ${un}, from the ${h.dir == null ? "–" : compass(h.dir)}. Rain ${h.rainChance ?? "–"}%, ${h.temp == null ? "–" : Math.round(h.temp)} °C.`;
  }
});
document.addEventListener("change", e => {
  const id = e.target.dataset.tick;
  if (!id) return;
  const t = store.get("ticks", {}), ids = new Set(t.day === today() ? t.ids : []);
  e.target.checked ? ids.add(id) : ids.delete(id);
  store.set("ticks", { day: today(), ids: [...ids] });
});
$("drone").onclick = openSettings;
$("place").onclick = () => point ? load(point) : locate();
$("recentre").onclick = locate;

// Called by the Android side.
window.windsock = {
  onLocation, onHeading, onLocationProblem: locationProblem,
  onUpdate(state, version) {
    const bar = $("update");
    bar.hidden = !["ready", "none", "failed", "downloading"].includes(state);
    bar.innerHTML = state === "ready" ? `<span>Version ${esc(version)} is ready.</span><button data-act="install">Install</button>`
      : `<span>${{ none: "You have the newest version.", failed: "Could not check for updates.", downloading: `Downloading version ${esc(version)}…` }[state] || ""}</span>`;
    if (state === "none" || state === "failed") setTimeout(() => { bar.hidden = true; }, 4000);
  },
  onResume() { if (point && Date.now() - loadedAt > 10 * 60000) load(point); },
  back() { if ($("settings").open) { if (settings.drone) $("settings").close("cancel"); return true; } if (tab !== "now") { show("now"); return true; } return false; },
};
$("settings").addEventListener("cancel", e => { if (!settings.drone) e.preventDefault(); });
setInterval(() => { if (!document.hidden && point) Date.now() - loadedAt > 15 * 60000 ? load(point) : tab === "now" && !$("now").scrollTop && render(); }, 60000);
show("now"); locate();
if (!settings.drone) openSettings();
native?.ready();
