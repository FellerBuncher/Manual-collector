// Weighs everything the app knows into a list of findings and one verdict.
// Levels: stop, warn, ok, unknown. Something that could not be checked is never reported as fine.
import { compass } from "./geo.js";
import { isNight } from "./sun.js";
import { speed, UNITS } from "./weather.js";
import { EFFECTS, zonesAt, zoneText } from "./zones.js";

const km = d => d < 950 ? `${Math.max(10, Math.round(d / 10) * 10)} m` : `${(d / 1000).toFixed(1)} km`;
export const howFar = km;

export function windLevel(wind, gust, limit) {
  if (wind == null) return "unknown";
  const top = Math.max(wind, gust ?? wind);
  return top > limit ? "stop" : top > limit * 0.75 ? "warn" : "ok";
}

/** Why an hour is not good for flying, or null when it is. */
export function hourProblem(h, limit, rules, at) {
  const level = windLevel(h.wind, h.gust, limit);
  if (level === "unknown") return "no forecast";
  if (level !== "ok") return "wind";
  if (h.code >= 95) return "thunder";
  if (h.rain > 0 || h.rainChance >= 40) return "rain";
  if (h.visibility != null && h.visibility < 3000) return "poor visibility";
  if (isNight(h.time, at[0], at[1], rules?.nightKind || "civil")) return "dark";
  return null;
}

/** The first run of good hours from now on, at most 24 hours ahead. */
export function bestWindow(hours, now, limit, rules, at) {
  let start = null;
  for (const h of hours) {
    if (h.time <= now - 3600000 || h.time > now + 24 * 3600000) continue;
    const good = !hourProblem(h, limit, rules, at);
    if (good && start === null) start = Math.max(now, h.time);
    if (!good && start !== null) return { start, end: h.time };
  }
  return start === null ? null : { start, end: now + 24 * 3600000 };
}

export function assess({ point, drone, rules, weather, kp, zones, around, ceiling, unit = "ms", now = Date.now() }) {
  const out = [], add = (id, level, title, text) => out.push({ id, level, title, text });
  const u = v => `${speed(v, unit)} ${UNITS[unit].label}`;

  if (!weather) add("wind", "unknown", "Wind not checked", "No weather forecast. Measure the wind yourself before you fly.");
  else {
    const w = weather, level = windLevel(w.wind, w.gust, drone.wind), top = `Gusts ${u(w.gust)}, your drone's limit is ${u(drone.wind)}.`;
    if (level === "stop") add("wind", "stop", "Too much wind", top);
    else if (w.wind120 > drone.wind) add("wind", "warn", "Too much wind higher up", `At 120 m it blows ${u(w.wind120)}, over your drone's limit. Stay low.`);
    else if (level === "warn") add("wind", "warn", "Strong gusts", top);
    else if (level === "ok") add("wind", "ok", "Wind is fine", top);
    else add("wind", "unknown", "Wind not checked", "The forecast has no wind for this moment.");
    if (w.code >= 95) add("storm", "stop", "Thunderstorm", "Do not fly in or near a thunderstorm.");
    if (w.rain > 0) add("rain", "stop", "Rain or snow", "Most camera drones are not waterproof.");
    else if (w.rainChance >= 40) add("rain", "warn", "Rain is likely", `${Math.round(w.rainChance)}% chance within the hour.`);
    else if (w.rain == null) add("rain", "unknown", "Rain not checked", "Look at the sky and a rain radar.");
    else add("rain", "ok", "Dry", "No rain expected within the hour.");
    if (w.visibility != null && w.visibility < 1000) add("fog", "stop", "Fog", `Visibility ${km(w.visibility)}: you cannot keep the drone in sight.`);
    else if (w.visibility != null && w.visibility < 3000) add("fog", "warn", "Hazy", `Visibility ${km(w.visibility)}. Stay close.`);
    if (w.temp != null && w.temp <= 3 && w.dew != null && w.temp - w.dew < 2) add("ice", "warn", "Ice on the propellers", "Cold, moist air can freeze on the blades within minutes. Land when the motors sound different.");
    else if (w.temp != null && w.temp < 5) add("cold", "warn", "Cold battery", "Warm the battery to 20 °C first, and plan a shorter flight.");
    else if (w.temp > 38) add("heat", "warn", "Heat", "Most drones are rated to 40 °C. Keep it out of the sun between flights.");
  }

  if (!rules) add("rules", "unknown", "Rules not known here", "This app has no rules for this place. Ask the local aviation authority.");
  else if (isNight(now, point.lat, point.lon, rules.nightKind)) {
    if (rules.night === "forbidden") add("night", "stop", "It is night", `Flying in the dark is not allowed in the open category in the ${rules.name}.`);
    else add("night", "warn", "It is night", rules.country === "US" ? "You need anti-collision lighting." : "You need a green flashing light on the drone. Local rules may forbid night flights.");
  }

  let airspace = false;
  if (zones) {
    airspace = true;
    const found = zonesAt(zones, [point.lat, point.lon], { cls: drone.cls, sub: rules?.sub }, now, 120).filter(f => f.effect !== "free");
    const ground = found.filter(f => f.floor === 0), above = found.find(f => f.floor > 0);
    ground.forEach((g, i) => add(i ? `zone-${i}` : "zone", /forbidden|permission/.test(g.effect) ? "stop" : "warn",
      g.effect === "height" ? `Stay below ${g.max} m` : EFFECTS[g.effect], `${g.zone.name}. ${zoneText(g.zone)}`.trim()));
    if (above) add("zone-above", "warn", `Stay below ${Math.round(above.floor)} m`, `${above.zone.name} starts at ${Math.round(above.floor)} m ${above.floorRef === "AGL" ? "above the ground" : "above sea level"}.`);
    if (!found.length) add("zone", "ok", "No official drone zone here", "Temporary closures may be missing from the file. Check the official map too.");
  } else if (ceiling) {
    airspace = true;
    const c = ceiling.feet;
    if (c === null) add("zone", "ok", "Not in an FAA facility map grid", "Check temporary restrictions (TFRs) before you fly.");
    else add("zone", "stop", "Controlled airspace", c > 0 ? `Get LAANC approval first. Usually granted up to ${c} ft here (${ceiling.airport}).` : `No automatic approval here (${ceiling.airport}). Apply through DroneZone.`);
  } else add("zone", "unknown", "Airspace not checked", "The official drone zones for this place are not loaded. Open the official map.");

  if (!around) add("around", "unknown", "Surroundings not checked", "The map service could not be reached. Look around for wires, masts and aircraft.");
  else {
    if (around.nature.length) {
      const n = around.nature.find(x => x.inside);
      add("nature", "warn", n ? "Inside a nature area" : "Nature area close by", `${(n || around.nature[0]).name}. Drones are often banned or need a permit here.`);
    }
    if (rules?.areasM && around.builtUp) add("built", "stop", "Too close to buildings", `Your drone must stay ${rules.areasM} m from residential, commercial, industrial and recreation areas.`);
    for (const h of around.hazards) if (h.d <= h.near) {
      add(h.id, "warn", h.d < 5 ? `Inside: ${h.label.toLowerCase()}` : `${h.label} at ${km(h.d)}`, `${h.name ? h.name + ". " : ""}${h.advice}`);
    }
    if (!out.some(f => f.level === "warn" && around.hazards.some(h => h.id === f.id))) add("around", "ok", "No mapped hazards close by", "Trees, small wires and new cranes are not on the map.");
  }

  if (kp != null && kp >= 5) add("kp", "warn", `Geomagnetic storm, Kp ${Math.round(kp)}`, "GPS and compass can be less accurate. Watch for drifting.");
  if (point.accuracy > 200) add("gps", "warn", "Rough location", `Your position is only known to ${km(point.accuracy)}. Pick the exact place on the map.`);

  const order = { stop: 0, warn: 1, unknown: 2, ok: 3 };
  out.sort((a, b) => order[a.level] - order[b.level]);
  const has = l => out.some(f => f.level === l), warns = out.filter(f => f.level === "warn").length;
  const essential = out.some(f => f.level === "unknown" && ["wind", "around", "rules", "rain"].includes(f.id));
  const verdict = has("stop") ? { level: "stop", title: "Do not fly here now" }
    : essential ? { level: "unknown", title: "Not everything is checked" }
    : warns ? { level: "warn", title: "Fly with care" }
    : airspace ? { level: "ok", title: "Good to go" }
    : { level: "unknown", title: "Good conditions, airspace unchecked" };
  return { findings: out, verdict };
}

export function windTip(w) {
  if (w?.dir == null || w.wind < 2) return "";
  return `Fly out towards the ${compass(w.dir)} first, against the wind. It then pushes you home when the battery is low.`;
}
