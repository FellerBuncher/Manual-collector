import test from "node:test";
import assert from "node:assert/strict";
const J = "../app/src/main/assets/js/";
const { distance, bearing, compass, side, nearestOnLine, inRing } = await import(J + "geo.js");
const { sunAt, sunDay, isNight } = await import(J + "sun.js");
const { rulesFor, ruleCountry } = await import(J + "rules.js");
const { parseZones, zonesAt: at, findZoneLink, condition } = await import(J + "zones.js");
const { parseWeather, weatherAt, parseKp, speed } = await import(J + "weather.js");
const { parseHazards, parseSpots } = await import(J + "osm.js");
const { assess, bestWindow } = await import(J + "assess.js");

const A1 = { cls: "C0", sub: "A1" }, zonesAt = (z, p, pilot = A1) => at(z, p, pilot, NOON);
const mini = { cls: "C0", grams: 249, camera: true, wind: 10.7 }, old = { cls: "none", grams: 900, camera: true, wind: 10 };
const c2 = { cls: "C2", grams: 1063, camera: true, wind: 12 }, NOON = Date.UTC(2026, 5, 21, 11), HERE = [52.1, 5.1];

test("geometry", () => {
  assert.ok(Math.abs(distance([52, 5], [53, 5]) - 111195) < 100);
  assert.equal(Math.round(bearing([52, 5], [52, 6])), 90);
  assert.equal(compass(225), "SW"); assert.equal(compass(359), "N");
  assert.equal(side(270, 0), "your left"); assert.equal(side(10, 350), "ahead of you"); assert.equal(side(0, 180), "behind you"); assert.equal(side(45, 0), "ahead, to your right");
  const n = nearestOnLine([52, 5], [[52.001, 4.99], [52.001, 5.01]]);
  assert.ok(Math.abs(n.d - 111.2) < 1);
  assert.equal(nearestOnLine([52, 5], [null, null]).at, null);
  assert.ok(inRing([1, 1], [[0, 0], [0, 2], [2, 2], [2, 0]]));
});

test("sun: Amsterdam at midsummer and midwinter, and the polar day", () => {
  const near = (ms, h, m) => assert.ok(Math.abs(ms - (Math.floor(ms / 864e5) * 864e5 + (h * 60 + m) * 6e4)) < 3 * 6e4, new Date(ms).toISOString());
  const s = sunDay(NOON, 52.37, 4.9, 7200); near(s.sunrise, 3, 18); near(s.sunset, 20, 6);
  const w = sunDay(Date.UTC(2026, 11, 21, 12), 52.37, 4.9, 3600); near(w.sunrise, 7, 48); near(w.sunset, 15, 29);
  assert.ok(Math.abs(sunAt(Date.UTC(2026, 5, 21, 11, 42), 52.37, 4.9).az - 180) < 1);
  assert.equal(sunDay(NOON, 70, 20, 7200).sunset, null);
  assert.equal(isNight(w.sunset + 10 * 6e4, 52.37, 4.9, "udp"), false);
  assert.equal(isNight(w.sunset + 20 * 6e4, 52.37, 4.9, "udp"), true);
  assert.equal(isNight(w.sunset + 20 * 6e4, 52.37, 4.9, "civil"), false);
});

test("rules: Europe", () => {
  const eu = (d, a2 = false, c = "DE") => rulesFor(c, d, { a2 });
  assert.match(eu(mini).category, /A1/); assert.match(eu(old).category, /A3/); assert.equal(eu(old).areasM, 150);
  assert.match(eu(c2).category, /A3/); assert.match(eu(c2, true).category, /A2/); assert.equal(eu(c2, true).peopleM, 30);
  assert.match(eu({ ...old, cls: "UK1" }).category, /A3/);
  assert.match(eu({ ...old, grams: 30000 }).category, /Specific/);
  assert.equal(eu(mini, false, "NL").night, "forbidden"); assert.equal(eu(mini).night, "light");
});

test("rules: United Kingdom", () => {
  const uk = (d, a2 = false, now = NOON) => rulesFor("GB", d, { a2 }, now);
  const c1 = { ...old, cls: "C1" };
  assert.match(uk(c1).category, /A1/);
  assert.match(uk(c1, false, Date.UTC(2028, 0, 2)).category, /A3/);
  assert.match(uk({ ...old, cls: "UK1" }, false, Date.UTC(2028, 0, 2)).category, /A1/);
  assert.equal(uk(old, true).peopleM, 50); assert.equal(uk(old, true).areasM, 0); assert.equal(uk(old).areasM, 150);
});

test("rules only where they apply", () => {
  assert.equal(ruleCountry("nl", 52, 5), "NL"); assert.equal(ruleCountry("nl", 12.2, -68.3), null);
  assert.equal(ruleCountry("br", -10, -50), null); assert.equal(rulesFor("BR", mini, {}), null);
});

const ed269 = { features: [{ identifier: "A1", name: "Airport", restriction: "PROHIBITED", geometry: [{ uomDimensions: "M", lowerLimit: 0, lowerVerticalReference: "AGL", upperLimit: 120, upperVerticalReference: "AGL", horizontalProjection: { type: "Circle", center: [5.1, 52.1], radius: 1000 } }] }] };
const ed318 = (lower, restriction = "REQ_AUTHORIZATION") => ({ type: "FeatureCollection", features: [{ type: "Feature", properties: { identifier: "B", name: [{ text: "Zone B", lang: "nl-NL" }], type: restriction }, geometry: { type: "GeometryCollection", geometries: [{ type: "Polygon", coordinates: [[[5, 52], [5.2, 52], [5.2, 52.2], [5, 52.2], [5, 52]], [[5.05, 52.05], [5.07, 52.05], [5.07, 52.07], [5.05, 52.07], [5.05, 52.05]]], layer: { lower, lowerReference: "AGL", upper: 120, upperReference: "AGL", uom: "m" } }] } }] });

test("zones: both formats, circles, holes, heights and periods", () => {
  assert.equal(zonesAt(parseZones(ed269), HERE)[0].zone.kind, "prohibited");
  assert.equal(zonesAt(parseZones(ed269), [52.2, 5.1]).length, 0);
  const z = parseZones(ed318(0));
  assert.equal(z[0].name, "Zone B"); assert.equal(zonesAt(z, HERE)[0].zone.kind, "permission");
  assert.equal(zonesAt(z, [52.06, 5.06]).length, 0);
  assert.equal(zonesAt(parseZones(ed318(45)), HERE)[0].floor, 45);
  assert.equal(zonesAt(parseZones(ed318(300)), HERE).length, 0);
  const past = structuredClone(ed269); past.features[0].applicability = [{ startDateTime: "2020-01-01T00:00:00Z", endDateTime: "2020-02-01T00:00:00Z" }];
  assert.equal(zonesAt(parseZones(past), HERE).length, 0);
});

test("conditions as written in the Dutch file", () => {
  const spec = "(UAS_CATEGORY=[SPECIFIC,CERTIFIED] AND AUTHORIZED)", low = "(UAS_CATEGORY=[SPECIFIC,CERTIFIED] OR ((UAS_CATEGORY=OPEN) AND (UAS_CLASS=[C0,C1,C2])))";
  const f = (UAS_CLASS, AUTHORIZED = false) => ({ UAS_CATEGORY: "OPEN", UAS_CLASS, AUTHORIZED });
  assert.equal(condition(spec, f("C0", true)), false); assert.equal(condition(low, f("C1")), true); assert.equal(condition(low, f("C3")), false);
  assert.throws(() => condition("MOON=FULL", f("C0"))); assert.throws(() => condition("(AUTHORIZED", f("C0")));
  const zone = (type, restrictionConditions, message = "") => { const z = ed318(0, type); Object.assign(z.features[0].properties, { restrictionConditions, message: [{ text: "Nederlands", lang: "nl-NL" }, { text: message, lang: "en-GB" }] }); return (cls, sub) => zonesAt(parseZones(z), HERE, { cls, sub })[0]; };
  assert.equal(zone("CONDITIONAL", spec)("C0", "A1").effect, "forbidden");
  assert.equal(zone("CONDITIONAL", "(UAS_CATEGORY=[OPEN,SPECIFIC,CERTIFIED] AND AUTHORIZED)")("C0", "A1").effect, "permission");
  assert.equal(zone("CONDITIONAL", "MOON=FULL")("C0", "A1").effect, "forbidden");
  const route = zone("REQ_AUTHORIZATION", "AUTHORIZED", "OPEN A1/2 are allowed up to a max height of 30m above the ground; A3 not allowed");
  assert.equal(route("C0", "A1").max, 30); assert.equal(route("C2", "A3").effect, "forbidden"); assert.equal(route("C0", null).effect, "permission");
});

test("a wrong zone file is an error, never 'no zones'", () => {
  assert.throws(() => parseZones({})); assert.throws(() => parseZones({ features: [] }));
  assert.throws(() => parseZones({ features: [{ properties: {}, geometry: { type: "Mystery" } }] }));
});

test("finds the zone file on a page", () => {
  const base = "https://www.example.nl/a/b";
  assert.equal(findZoneLink('<a href="/x">Home</a><a class="d" href="/site/zones.json">Download</a>', base), "https://www.example.nl/site/zones.json");
  assert.equal(findZoneLink('<a href="/doc/zones">Download JSON-bestand</a>', base), "https://www.example.nl/doc/zones");
  assert.equal(findZoneLink('<a href="https://evil.test/z.json">json</a>', base), null);
  assert.equal(findZoneLink('<a href="https://files.example.nl/get?a=1&amp;b=2">JSON-bestand</a>', base, ["files.example.nl"]), "https://files.example.nl/get?a=1&b=2");
});

const hours = (n, f = () => ({})) => Array.from({ length: n }, (_, i) => ({ time: NOON + i * 36e5, wind: 3, gust: 5, dir: 225, wind80: 5, wind120: 6, dir120: 230, temp: 15, dew: 8, rain: 0, rainChance: 0, visibility: 20000, code: 1, ...f(i) }));

test("weather", () => {
  const w = parseWeather({ utc_offset_seconds: 7200, hourly: { time: [NOON / 1000, NOON / 1000 + 3600], wind_speed_10m: [2, 4], wind_gusts_10m: [5, 9], wind_direction_10m: [10, 20] } });
  const at = weatherAt(w.hours, NOON + 18e5);
  assert.equal(at.wind, 3); assert.equal(at.gust, 9); assert.equal(at.temp, null);
  assert.equal(weatherAt(w.hours, NOON + 1e9), null); assert.throws(() => parseWeather({}));
  assert.equal(speed(null, "ms"), "–"); assert.equal(speed(10, "kmh"), "36"); assert.equal(speed(9, "bft"), "5");
});

test("K-index in the old and the new format", () => {
  assert.equal(parseKp([["time_tag", "kp", "observed"], ["2026-06-21 09:00:00", "5.33", "estimated"]], NOON), 5.33);
  assert.equal(parseKp([{ time_tag: "2026-06-21T09:00:00", kp: 2 }], NOON), 2);
  assert.throws(() => parseKp([], NOON));
});

const osm = { elements: [{ type: "area", id: 1, tags: { leisure: "nature_reserve", name: "Forest" } }, { type: "count", tags: { ways: "0" } },
  { type: "way", id: 2, tags: { power: "line" }, geometry: [{ lat: 52.101, lon: 5.09 }, null, { lat: 52.101, lon: 5.095 }, { lat: 52.101, lon: 5.11 }] },
  { type: "node", id: 3, lat: 52.15, lon: 5.1, tags: { aeroway: "aerodrome", name: "Field" } }] };

test("surroundings", () => {
  const a = parseHazards(osm, HERE);
  assert.equal(a.builtUp, false); assert.deepEqual(a.nature, [{ name: "Forest", inside: true }]);
  assert.equal(Math.round(a.hazards.find(h => h.id === "power").d), 111);
  assert.throws(() => parseHazards({ elements: [], remark: "runtime error: timed out" }, HERE)); assert.throws(() => parseHazards({ elements: [] }, HERE));
  const s = parseSpots({ elements: [{ type: "way", id: 1, center: { lat: 52.11, lon: 5.1 }, tags: { historic: "castle", name: "Slot", wikidata: "Q1" } }, { type: "node", id: 2, lat: 52.1, lon: 5.1, tags: { tourism: "viewpoint" } }] }, HERE);
  assert.deepEqual(s.map(x => x.type), ["castle", "viewpoint"]);
});

const base = { point: { lat: 52.1, lon: 5.1, accuracy: 5 }, drone: mini, rules: rulesFor("NL", mini, {}), weather: hours(1)[0], kp: 2, now: NOON,
  zones: parseZones({ features: [{ ...ed269.features[0], geometry: [{ ...ed269.features[0].geometry[0], horizontalProjection: { type: "Circle", center: [6, 53], radius: 10 } }] }] }), around: { builtUp: false, nature: [], hazards: [] } };
const level = o => assess({ ...base, ...o }).verdict.level;

test("verdict", () => {
  assert.equal(level({}), "ok");
  assert.equal(level({ weather: { ...base.weather, gust: 12 } }), "stop");
  assert.equal(level({ weather: { ...base.weather, wind120: 13 } }), "warn");
  assert.equal(level({ weather: { ...base.weather, rain: 0.2 } }), "stop");
  assert.equal(level({ zones: parseZones(ed269) }), "stop"); assert.equal(level({ zones: parseZones(ed318(45)) }), "warn");
  assert.equal(level({ now: Date.UTC(2026, 5, 21, 23) }), "stop");
  assert.equal(level({ around: { ...base.around, builtUp: true } }), "ok");
  assert.equal(level({ drone: old, rules: rulesFor("NL", old, {}), around: { ...base.around, builtUp: true } }), "stop");
});

test("nothing unchecked ever counts as good", () => {
  for (const gap of [{ weather: null }, { zones: null }, { around: null }, { rules: null }, { weather: { ...base.weather, wind: null, gust: null } }]) assert.equal(level(gap), "unknown", JSON.stringify(gap));
});

test("best time to fly", () => {
  const w = bestWindow(hours(24, i => i < 2 || i > 5 ? { gust: 15 } : {}), NOON, 10.7, base.rules, HERE);
  assert.deepEqual([w.start, w.end], [NOON + 2 * 36e5, NOON + 6 * 36e5]);
  assert.equal(bestWindow(hours(24, () => ({ rain: 1 })), NOON, 10.7, base.rules, HERE), null);
});
