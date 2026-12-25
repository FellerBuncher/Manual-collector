// Runs the app's page in a browser with made-up answers from the services. Usage: node tests/ui.mjs [folder for screenshots]
import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import assert from "node:assert/strict";
import { createRequire } from "node:module";
const { chromium } = createRequire(import.meta.url)("playwright");

const root = new URL("../app/src/main/assets/", import.meta.url).pathname, shots = process.argv[2];
const types = { ".html": "text/html", ".js": "text/javascript", ".css": "text/css" };
const server = http.createServer((q, s) => {
  const f = path.join(root, new URL(q.url, "http://x").pathname.replace(/\/$/, "/index.html"));
  if (!f.startsWith(root) || !fs.existsSync(f)) { s.writeHead(404).end(); return; }
  s.writeHead(200, { "Content-Type": types[path.extname(f)] || "application/octet-stream" }).end(fs.readFileSync(f));
}).listen(0);
await new Promise(r => server.once("listening", r));

const AT = [52.0907, 5.1214], NOW = Date.UTC(2026, 5, 21, 12, 20), H = 3600;
const start = Date.UTC(2026, 5, 20, 22) / 1000, n = 72, series = f => Array.from({ length: n }, (_, i) => f(i));
const weather = gust => ({ utc_offset_seconds: 7200, hourly: { time: series(i => start + i * H), wind_speed_10m: series(i => 3 + 2 * Math.sin(i / 3)), wind_gusts_10m: series(i => gust + 2 * Math.sin(i / 3)),
  wind_direction_10m: series(() => 235), wind_speed_80m: series(() => 6), wind_speed_120m: series(() => 7), wind_direction_120m: series(() => 245), temperature_2m: series(() => 19), dew_point_2m: series(() => 9),
  precipitation: series(() => 0), precipitation_probability: series(() => 5), visibility: series(() => 24000), weather_code: series(() => 1) } });
const zone = (id, name, restriction, lon, lat, radius, lower = 0) => ({ identifier: id, name, restriction, message: "Ask the airspace manager.", geometry: [{ uomDimensions: "M", lowerLimit: lower, lowerVerticalReference: "AGL", upperLimit: 120, upperVerticalReference: "AGL", horizontalProjection: { type: "Circle", center: [lon, lat], radius } }] });
const hazards = { elements: [{ type: "area", id: 9, tags: { leisure: "nature_reserve", name: "River Reserve <img src=x onerror=window.hacked=1>" } }, { type: "count", tags: { ways: "20" } },
  { type: "way", id: 2, tags: { power: "line" }, geometry: [{ lat: 52.0915, lon: 5.11 }, { lat: 52.092, lon: 5.13 }] }, { type: "node", id: 3, lat: 52.1, lon: 5.13, tags: { amenity: "hospital", name: "City Hospital" } }] };
const spots = { elements: [{ type: "way", id: 1, center: { lat: 52.11, lon: 5.1 }, tags: { historic: "castle", name: "Old Castle", wikidata: "Q1" } }, { type: "node", id: 2, lat: 52.083, lon: 5.14, tags: { man_made: "windmill", name: "River Mill" } }] };

const browser = await chromium.launch();
async function app({ width = 412, height = 892, dark = false, drone = { name: "DJI Mini 4 Pro", cls: "C0", grams: 249, camera: true, wind: 10.7 }, gust = 5, fail = () => false, code = "nl", zones = [zone("X", "Far zone", "PROHIBITED", 6, 53, 100)], at = AT } = {}) {
  const context = await browser.newContext({ viewport: { width, height }, deviceScaleFactor: 1, colorScheme: dark ? "dark" : "light", geolocation: { latitude: at[0], longitude: at[1], accuracy: 8 }, permissions: ["geolocation"] });
  const page = await context.newPage(), errors = [];
  page.on("pageerror", e => errors.push(e.message)); page.on("console", m => m.type() === "error" && !/Failed to load resource/.test(m.text()) && errors.push(m.text()));
  await page.clock.install({ time: NOW });
  if (drone) await page.addInitScript(d => localStorage.setItem("settings", JSON.stringify({ drone: d })), drone);
  await page.route("**/net?**", r => {
    const u = new URL(r.request().url()).searchParams.get("u"), host = new URL(u).hostname, json = body => r.fulfill({ json: body });
    if (fail(host)) return r.fulfill({ status: 599 });
    if (host.startsWith("tile.")) return r.fulfill({ contentType: "image/svg+xml", body: `<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256"><rect width="256" height="256" fill="#dfe8d8" stroke="#c3cfba"/></svg>` });
    if (host.startsWith("nominatim")) return json({ address: { country_code: code, city: "Utrecht", suburb: "Oudwijk", state: "Utrecht", country: { nl: "Netherlands", br: "Brazil" }[code] } });
    if (host.startsWith("api.open-meteo")) return json(weather(gust));
    if (host.startsWith("services.swpc")) return json([{ time_tag: "2026-06-21T12:00:00", kp: 2 }]);
    if (host.includes("overpass")) return json(u.includes("viewpoint") ? spots : hazards);
    if (host.startsWith("www.luchtvaart")) return r.fulfill({ contentType: "text/html", body: `<a href="https://www.nieuwsienw.nl/api/file?a=1&amp;b=2">JSON-bestand</a>` });
    if (host === "www.nieuwsienw.nl") return json({ features: zones });
    throw new Error("Unexpected request: " + u);
  });
  await page.goto(`http://127.0.0.1:${server.address().port}/`);
  return { page, errors, context, verdict: async () => { await page.clock.runFor(3000); await page.waitForFunction(() => { const b = document.querySelector(".verdict b"); return b && b.textContent !== "Checking…"; }); return page.textContent(".verdict b"); },
    shot: async name => shots && page.screenshot({ path: `${shots}/${name}.png` }) };
}
const check = async (name, options, run) => { const a = await app(options); try { await run(a); assert.deepEqual(a.errors, []); console.log("ok  ", name); } catch (e) { await a.shot("failed"); console.error("FAIL", name); throw e; } finally { await a.context.close(); } };

await check("phone: all screens", {}, async ({ page, verdict, shot }) => {
  assert.equal(await verdict(), "Fly with care");
  await shot("phone-now");
  assert.match(await page.textContent("#now"), /Best time/); assert.match(await page.textContent("#now"), /Sunrise05:1\dSunset22:0\d.*You may fly from 05:0\d to 22:1\d/); await page.click(".chart g:nth-child(3)"); assert.match(await page.textContent("#hour"), /gusts/);
  await page.evaluate(() => { document.querySelector(".chart").scrollIntoView(); }); await shot("phone-chart");
  await page.click("[data-tab=rules]"); const rules = await page.textContent("#rules");
  assert.match(rules, /Local rules around Utrecht/); assert.match(rules, /Natura 2000/); assert.match(rules, /River Reserve/); await shot("phone-rules");
  await page.click("[data-tab=spots]"); await page.waitForSelector("text=Old Castle"); await shot("phone-film");
  await page.click("[data-tab=list]"); await page.check("[data-tick=op]"); assert.match(await page.textContent("#list"), /Operator number, on the drone/); await shot("phone-pilot");
  await page.click("[data-tab=map]"); await page.clock.runFor(1000); await shot("phone-map");
  assert.equal(await page.evaluate(() => window.hacked), undefined);
  for (const t of ["now", "rules", "spots", "list"]) { await page.click(`[data-tab=${t}]`); assert.ok(await page.evaluate(id => { const e = document.getElementById(id); return e.scrollWidth <= e.clientWidth; }, t), t + " is too wide"); }
});
await check("a spot can be checked and saved", {}, async ({ page, verdict }) => {
  await verdict(); await page.click("[data-tab=spots]"); await page.click("[data-act=save]"); await page.fill("#p-name", "Secret field"); await page.click("dialog [value=spot]"); await page.waitForSelector("#spots >> text=Secret field");
  await page.click("[data-check]"); await verdict(); assert.match(await page.textContent("#place-sub"), /Picked on the map/);
});
await check("GPS and compass", {}, async ({ page, verdict, shot }) => {
  await verdict(); assert.doesNotMatch(await page.textContent("#now"), /You face [NESW]/);
  const turn = () => page.evaluate(() => document.querySelector(".turns").style.transform);
  await page.evaluate(() => { windsock.onLocation(52.0907, 5.1214, 4, 12.4); windsock.onHeading(350, false); });
  assert.match(await page.textContent("#now"), /You face N\. The wind comes from behind, to your left/); assert.equal(await turn(), "rotate(10deg)");
  await page.evaluate(() => windsock.onHeading(325, true)); assert.equal(await turn(), "rotate(35deg)"); assert.match(await page.textContent("#now"), /figure of eight/); assert.equal(await page.textContent("#heading"), "NW, 325°");
  await page.evaluate(() => { windsock.onHeading(355, false); windsock.onHeading(5, false); }); assert.equal(await turn(), "rotate(-5deg)"); // past north the short way
  await page.evaluate(() => windsock.onHeading(300, false)); await page.clock.runFor(1000); await shot("phone-compass");
  await page.click("[data-tab=map]"); await page.clock.runFor(1000); await shot("phone-map");
  await page.click("[data-tab=spots]"); await page.click("[data-check]"); await verdict(); assert.doesNotMatch(await page.textContent("#now"), /You face [NESW]/); assert.equal(await turn(), "rotate(0deg)");
});
await check("no-fly zone", { zones: [zone("Z", "Airport zone", "PROHIBITED", AT[1], AT[0], 2000)] }, async ({ page, verdict, shot }) => { assert.equal(await verdict(), "Do not fly here now"); assert.match(await page.textContent(".verdict"), /No-fly zone/); await page.click("[data-tab=map]"); await page.clock.runFor(1000); await shot("phone-zone"); });
await check("too much wind", { gust: 14 }, async ({ page, verdict }) => { assert.equal(await verdict(), "Do not fly here now"); assert.match(await page.textContent(".verdict"), /Too much wind/); });
await check("heavy old drone in town", { drone: { name: "Phantom 4", cls: "none", grams: 1388, camera: true, wind: 10 } }, async ({ page, verdict }) => { assert.equal(await verdict(), "Do not fly here now"); assert.match(await page.textContent("#now"), /Too close to buildings/); });
await check("no connection", { fail: () => true }, async ({ page, verdict, shot }) => { assert.equal(await verdict(), "Not everything is checked"); assert.match(await page.textContent("#now"), /Sunrise/); await shot("phone-offline"); });
await check("zones fail", { fail: h => h.startsWith("www.luchtvaart") }, async ({ page, verdict }) => { await verdict(); assert.match(await page.textContent("#now"), /Airspace not checked/); });
await check("second map server", { fail: h => h === "overpass-api.de" }, async ({ page, verdict }) => { await verdict(); assert.match(await page.textContent("#now"), /Power line/); });
await check("country without rules", { code: "br", at: [-22.9, -43.2] }, async ({ page, verdict }) => { assert.equal(await verdict(), "Not everything is checked"); await page.click("[data-tab=rules]"); assert.match(await page.textContent("#rules"), /No rules for Brazil yet/); });
await check("first start", { drone: null }, async ({ page, verdict, shot }) => { await page.selectOption("#s-model", { label: "DJI Air 3S" }); assert.equal(await page.inputValue("#s-cls"), "C1"); await shot("phone-setup"); await page.click("dialog [value=save]"); await verdict(); assert.match(await page.textContent("#drone"), /DJI Air 3S/); });
await check("tablet", { width: 1280, height: 800 }, async ({ page, verdict, shot }) => { await verdict(); await page.clock.runFor(1000); assert.ok(await page.isVisible("#leaflet")); await shot("tablet"); });
await check("tablet, dark", { width: 1280, height: 800, dark: true }, async ({ page, verdict, shot }) => { await verdict(); await page.clock.runFor(1000); await shot("tablet-dark"); });
await browser.close(); server.close();
