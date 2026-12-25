// Official drone zones. Reads both European exchange formats: ED-269 (older) and ED-318 (GeoJSON).
import { distance, inRing, nearestOnLine } from "./geo.js";

const text = v => Array.isArray(v) ? text((v.find(x => /^en/i.test(x?.lang || x?.language || "")) || v[0])) : v && typeof v === "object" ? text(v.text ?? "") : String(v ?? "");
const flip = ring => ring.map(c => [c[1], c[0]]);
const metres = (v, uom) => v == null || v === "" || !isFinite(v) ? null : /^f/i.test(uom || "") ? v * 0.3048 : Number(v);

function restriction(v) {
  v = String(v || "").toUpperCase().replace(/[^A-Z]/g, "");
  if (v.startsWith("PROHIB")) return "prohibited";
  if (v.startsWith("REQ")) return "permission";
  if (v.startsWith("COND")) return "conditional";
  if (v.startsWith("NOREST")) return "free";
  return "unknown";
}

function volume(circle, rings, lower, lowerRef, upper, upperRef, uom) {
  return { circle, rings, lower: metres(lower, uom) ?? 0, lowerRef: lowerRef || "AGL", upper: metres(upper, uom), upperRef: upperRef || "AGL" };
}

function volumes269(list) {
  return list.map(g => {
    const p = g.horizontalProjection || {}, circle = p.type === "Circle";
    return volume(circle ? { at: [p.center[1], p.center[0]], radius: Number(p.radius) } : null, circle ? [] : (p.coordinates || []).map(flip),
      g.lowerLimit, g.lowerVerticalReference, g.upperLimit, g.upperVerticalReference, g.uomDimensions);
  });
}

function volumes318(g, layer) {
  if (!g) return [];
  layer = g.layer || layer || {};
  const make = (circle, rings) => volume(circle, rings, layer.lower, layer.lowerReference, layer.upper, layer.upperReference, layer.uom);
  if (g.type === "GeometryCollection") return g.geometries.flatMap(x => volumes318(x, layer));
  if (g.type === "MultiPolygon") return g.coordinates.map(rings => make(null, rings.map(flip)));
  if (g.type === "Polygon") return [make(null, g.coordinates.map(flip))];
  const radius = Number(g.extent?.radius ?? g.radius);
  if (g.type === "Point" && radius > 0) return [make({ at: [g.coordinates[1], g.coordinates[0]], radius }, [])];
  return [];
}

/** Turns a zone file into a flat list. Throws when it is not a zone file, so that this never passes for "no zones". */
export function parseZones(json) {
  if (!Array.isArray(json?.features) || !json.features.length) throw new Error("This is not a drone zone file");
  let skipped = 0;
  const zones = json.features.map(f => {
    const p = f.properties || f;
    const parts = Array.isArray(f.geometry) ? volumes269(f.geometry) : volumes318(f.geometry);
    if (!parts.length) skipped++;
    return {
      id: text(p.identifier), name: text(p.name) || text(p.identifier) || "Unnamed zone",
      kind: restriction(p.restriction ?? p.type), message: text(p.message), conditions: text(p.restrictionConditions),
      periods: (p.applicability || p.limitedApplicability || []).filter(a => a?.startDateTime || a?.endDateTime), parts,
    };
  });
  if (skipped > zones.length / 10) throw new Error("The drone zone file has a format this app cannot read");
  return Object.assign(zones, { skipped });
}

const active = (zone, now) => !zone.periods.length || zone.periods.some(a =>
  !(Date.parse(a.startDateTime) > now) && !(Date.parse(a.endDateTime) < now));

function covers(part, p) {
  if (part.circle) return distance(p, part.circle.at) <= part.circle.radius;
  return part.rings.length > 0 && inRing(p, part.rings[0]) && !part.rings.slice(1).some(hole => inRing(p, hole));
}

export function edgeDistance(part, p) {
  if (part.circle) return Math.max(0, distance(p, part.circle.at) - part.circle.radius);
  return covers(part, p) ? 0 : part.rings.length ? nearestOnLine(p, part.rings[0]).d : Infinity;
}

/**
 * Works out an ED-318 condition such as "(UAS_CATEGORY=[SPECIFIC,CERTIFIED] AND AUTHORIZED)" for given facts.
 * Throws on anything it does not know.
 */
export function condition(source, facts) {
  const t = source.match(/[()=,[\]]|[A-Z0-9_]+/gi) || [];
  if (t.join("") !== source.replace(/\s+/g, "")) throw new Error("Unknown condition");
  let i = 0;
  const any = () => { let v = all(); while (t[i] === "OR") { i++; const w = all(); v = v || w; } return v; };
  const all = () => { let v = one(); while (t[i] === "AND") { i++; const w = one(); v = v && w; } return v; };
  const one = () => {
    const name = t[i++];
    if (name === "NOT") return !one();
    if (name === "(") { const v = any(); if (t[i++] !== ")") throw new Error("Unknown condition"); return v; }
    if (!(name in facts)) throw new Error("Unknown condition");
    if (t[i] !== "=") return facts[name] === true;
    i++;
    const values = [];
    if (t[i] === "[") { do values.push(t[++i]); while (t[++i] === ","); if (t[i++] !== "]") throw new Error("Unknown condition"); } else values.push(t[i++]);
    return values.includes(facts[name]);
  };
  const v = any();
  if (i !== t.length) throw new Error("Unknown condition");
  return v;
}

/**
 * What a zone means for this pilot in the open category: "forbidden", "permission", "height" (with a maximum),
 * "conditions" or "free". Most Dutch zones are typed CONDITIONAL while their condition rules out the open category.
 */
export function effect(zone, pilot) {
  if (zone.kind === "free") return { effect: "free" };
  // The Dutch low-flying routes give their real rule in words, for A1 and A2 only.
  const low = zone.message.match(/A1\/2 are allowed up to a max height of (\d+) ?m/i);
  if (low && pilot.sub) return pilot.sub === "A3" ? { effect: "forbidden" } : { effect: "height", max: Number(low[1]) };
  if (zone.kind === "prohibited" || zone.kind === "unknown") return { effect: "forbidden" };
  if (zone.kind === "permission") return { effect: "permission" };
  if (!zone.conditions) return { effect: "conditions" };
  const facts = AUTHORIZED => ({ AUTHORIZED, UAS_CATEGORY: "OPEN", UAS_CLASS: pilot.cls === "none" ? "" : pilot.cls });
  try {
    if (condition(zone.conditions, facts(false))) return { effect: "conditions" };
    return { effect: condition(zone.conditions, facts(true)) ? "permission" : "forbidden" };
  } catch {
    return { effect: /^[A-Z_\s()=[\],]+$/.test(zone.conditions) ? "forbidden" : "conditions" }; // code we cannot read, or plain words
  }
}

export const EFFECTS = { forbidden: "No-fly zone", permission: "Permission needed", height: "Height limit", conditions: "Zone with conditions", free: "No restriction" };
export const zoneText = zone => zone.message || (/[=[]/.test(zone.conditions) ? "" : zone.conditions);

/** Zones over a point that matter below `ceiling` metres, strictest first. `floor` > 0: free below that height. */
export function zonesAt(zones, p, pilot, now = Date.now(), ceiling = 120) {
  const order = ["forbidden", "permission", "height", "conditions", "free"], found = [];
  for (const zone of zones) {
    if (!active(zone, now)) continue;
    const hit = zone.parts.filter(part => covers(part, p) && (part.lowerRef !== "AGL" || part.lower < ceiling));
    if (!hit.length) continue;
    const low = hit.reduce((a, b) => b.lower < a.lower ? b : a);
    found.push({ zone, ...effect(zone, pilot), floor: Math.max(0, low.lower), floorRef: low.lowerRef });
  }
  return found.sort((a, b) => a.floor - b.floor || order.indexOf(a.effect) - order.indexOf(b.effect));
}

export function zonesNear(zones, p, radius, now = Date.now()) {
  return zones.filter(z => active(z, now) && z.parts.some(part => edgeDistance(part, p) < radius));
}

/** Finds the zone file on the ministry's page: its address changes with every edition. */
export function findZoneLink(html, base, hosts = [new URL(base).hostname]) {
  const links = [...html.matchAll(/<a\b[^>]*href="([^"]+)"[^>]*>([\s\S]*?)<\/a>/gi)]
    .map(m => ({ url: m[1].replace(/&amp;/g, "&"), label: m[2].replace(/<[^>]+>/g, " ") }))
    .map(l => { try { return { ...l, url: new URL(l.url, base) }; } catch { return null; } })
    .filter(l => l && l.url.protocol === "https:" && hosts.includes(l.url.hostname));
  const file = links.find(l => /\.(geo)?json$/i.test(l.url.pathname));
  const page = links.find(l => /json/i.test(l.label + l.url.pathname));
  return (file || page)?.url.href || null;
}
