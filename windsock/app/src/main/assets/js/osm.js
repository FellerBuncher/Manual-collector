// Surroundings and film spots from OpenStreetMap, through the Overpass service.
import { distance, nearestOnLine } from "./geo.js";

export const OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter"];

export function hazardQuery(lat, lon) {
  const p = `${lat.toFixed(4)},${lon.toFixed(4)}`, a = r => `(around:${r},${p})`;
  return `[out:json][timeout:30];is_in(${p})->.h;(area.h[aeroway~"^(aerodrome|heliport)$"];area.h[military];area.h[landuse~"^(military|residential|commercial|industrial|retail)$"];area.h[leisure=nature_reserve];area.h[boundary~"^(protected_area|national_park)$"];);out tags;`
    + `(nwr${a(500)}[leisure=nature_reserve];nwr${a(500)}[boundary~"^(protected_area|national_park)$"];nwr${a(150)}[landuse~"^(residential|commercial|industrial|retail)$"];);out tags;`
    + `way${a(150)}[building];out count;`
    + `(nwr${a(10000)}[aeroway~"^(aerodrome|heliport)$"];nwr${a(3000)}[aeroway=helipad];nwr${a(2000)}[landuse=military];nwr${a(2000)}[military];`
    + `way${a(1000)}[power~"^(line|minor_line)$"];way${a(1000)}[aerialway];nwr${a(1500)}[man_made~"^(mast|tower|chimney|communications_tower|crane)$"];`
    + `nwr${a(1500)}["generator:source"=wind];nwr${a(1000)}[amenity~"^(hospital|prison)$"];nwr${a(1000)}[power=plant];nwr${a(500)}[leisure=stadium];`
    + `nwr${a(300)}[amenity=school];way${a(300)}[railway=rail];way${a(300)}[highway~"^(motorway|trunk)$"];);out geom qt 600;`;
}

const KINDS = [
  ["airport", t => /^(aerodrome|heliport)$/.test(t.aeroway), "Airfield", "Expect low aircraft. Give way at once, and check the official map for its zone.", 5000],
  ["helipad", t => t.aeroway === "helipad", "Helipad", "Rescue helicopters come in low and without warning. Land when you hear one.", 1000],
  ["military", t => t.military || t.landuse === "military", "Military area", "Usually closed to drones, and filming may be an offence.", 500],
  ["prison", t => t.amenity === "prison", "Prison", "Usually closed to drones.", 500],
  ["power", t => /^(minor_)?line$/.test(t.power), "Power line", "Wires are nearly invisible on camera and can disturb the compass. Cross them only at a pylon, well above.", 200],
  ["cable", t => t.aerialway, "Aerial cable", "Cables are hard to see on camera and are missed by obstacle sensors.", 300],
  ["turbine", t => t["generator:source"] === "wind", "Wind turbine", "Blades reach well above 120 m, with strong turbulence downwind.", 500],
  ["mast", t => /^(mast|tower|chimney|communications_tower|crane)$/.test(t.man_made), "Tall structure", "Watch for guy wires. Transmitters can disturb your signal.", 200],
  ["plant", t => t.power === "plant", "Power plant", "Often a restricted zone.", 500],
  ["hospital", t => t.amenity === "hospital", "Hospital", "May have a helipad, with helicopters flying low.", 500],
  ["stadium", t => t.leisure === "stadium", "Stadium", "No flying over crowds. On event days the airspace may be closed.", 300],
  ["school", t => t.amenity === "school", "School", "Children and groups outside. Pick another moment.", 100],
  ["rail", t => t.railway === "rail", "Railway", "Do not fly over trains or live track.", 50],
  ["road", t => /^(motorway|trunk)$/.test(t.highway), "Main road", "Do not fly over traffic or distract drivers.", 50],
];

function shape(e) {
  const pts = g => (g || []).map(p => p && [p.lat, p.lon]);
  if (e.type === "node") return [[[e.lat, e.lon]]];
  if (e.type === "way") return [pts(e.geometry)];
  return (e.members || []).map(m => m.type === "node" ? [[m.lat, m.lon]] : pts(m.geometry)).filter(l => l.length);
}

/** Splits the server's answer into what you are inside of, whether it is built-up, and hazards by distance. */
export function parseHazards(json, p) {
  if (!Array.isArray(json?.elements) || /error/i.test(json.remark || "")) throw new Error("The map service did not finish");
  const count = json.elements.find(e => e.type === "count");
  if (!count) throw new Error("The map service sent an incomplete answer");
  const inside = new Map(), nature = new Map(), groups = new Map();
  let builtUp = Number(count.tags?.ways ?? count.tags?.total ?? 0) >= 4;
  for (const e of json.elements) {
    const t = e.tags || {};
    if (e.type === "count") continue;
    if (/^(residential|commercial|industrial|retail)$/.test(t.landuse)) builtUp = true;
    if (t.leisure === "nature_reserve" || /^(protected_area|national_park)$/.test(t.boundary)) {
      const name = t.name || "Nature reserve";
      if (e.type === "area" || !nature.has(name)) nature.set(name, e.type === "area");
      continue;
    }
    const kind = KINDS.find(k => k[1](t));
    if (!kind) continue;
    if (e.type === "area") { inside.set(kind[0], t.name || kind[2]); continue; }
    const lines = shape(e);
    let best = { d: Infinity };
    for (const l of lines) { const n = nearestOnLine(p, l); if (n.d < best.d) best = n; }
    if (!best.at) continue;
    const g = groups.get(kind[0]) || { id: kind[0], label: kind[2], advice: kind[3], near: kind[4], d: Infinity, count: 0, shapes: [] };
    g.count++; g.shapes.push(lines);
    if (best.d < g.d) Object.assign(g, { d: best.d, at: best.at, name: t.name || "" });
    groups.set(kind[0], g);
  }
  for (const [id, name] of inside) {
    const k = KINDS.find(x => x[0] === id);
    const g = groups.get(id) || { id, label: k[2], advice: k[3], near: k[4], count: 1, shapes: [], at: p };
    groups.set(id, { ...g, d: 0, name });
  }
  return { builtUp, nature: [...nature].map(([name, isInside]) => ({ name, inside: isInside })),
    hazards: [...groups.values()].sort((a, b) => a.d / a.near - b.d / b.near) };
}

// One box for all searches is much lighter for the server than a circle for each.
export const spotQuery = (lat, lon, r = 10000) => {
  const y = r / 111195, x = y / Math.max(0.05, Math.cos(lat * Math.PI / 180)), box = [lat - y, lon - x, lat + y, lon + x].map(v => v.toFixed(2));
  return `[out:json][timeout:30][bbox:${box}];(nwr[tourism=viewpoint];nwr[historic~"^(castle|ruins|fort|aqueduct)$"];nwr[man_made~"^(lighthouse|windmill|watermill)$"];`
    + `nwr[waterway=waterfall];nwr[natural~"^(beach|cliff|cape|peak|arch|dune)$"][name];nwr[man_made=bridge][wikidata];way[bridge][wikidata];);out tags center qt 500;`;
};

const SPOTS = {
  viewpoint: ["Viewpoint", 2, "Open low behind the railing or a foreground tree, then rise until the view opens up. People gather here, so take off a little way off."],
  castle: ["Castle or fort", 5, "Circle slowly at roof height with the towers against the sky, then end straight above for the ground plan."],
  ruins: ["Ruins", 4, "Low side light brings out the broken walls. Glide past at wall height and let gaps reveal what lies behind."],
  aqueduct: ["Aqueduct", 4, "Fly alongside so that the arches slide past each other. Do not fly through them."],
  lighthouse: ["Lighthouse", 5, "Start close to the tower and pull back over the coast. Just after sunset the lamp shows against a blue sky."],
  windmill: ["Windmill", 4, "Shoot at the height of the cap. Stay well clear of the sails: they can start turning."],
  watermill: ["Watermill", 3, "Follow the stream towards the mill, low and slow, with the wheel in frame."],
  waterfall: ["Waterfall", 5, "Tilt up slowly from the pool to the edge. Keep off the spray, and expect a weak GPS signal in a gorge."],
  beach: ["Beach", 3, "Point straight down to turn waves into lines. Launch from a mat: sand ruins motors."],
  cliff: ["Cliff", 4, "Fly along the face, not at it. Wind rolls over the edge, so leave extra room. Avoid nesting birds from spring to summer."],
  cape: ["Headland", 4, "Pull back from the tip over the water to show its shape. Save battery: the wind is stronger out there."],
  peak: ["Hill or summit", 2, "Rise from behind the ridge to reveal the far side. Height counts from the ground below the drone."],
  arch: ["Rock arch", 5, "Frame the sun through the arch from a distance instead of flying through it."],
  dune: ["Dunes", 3, "Early or late light draws the ridges. Many dunes are protected, so check before you launch."],
  bridge: ["Bridge", 3, "Shoot straight down for symmetry, or along the length at deck height, to the side. Never over traffic."],
};

export function parseSpots(json, p) {
  if (!Array.isArray(json?.elements) || /error/i.test(json.remark || "")) throw new Error("The map service did not finish");
  const all = [];
  for (const e of json.elements) {
    const t = e.tags || {}, at = e.center ? [e.center.lat, e.center.lon] : [e.lat, e.lon];
    if (!isFinite(at[0])) continue;
    const type = t.historic === "fort" ? "castle" : [t.historic, t.man_made, t.waterway, t.natural, t.tourism].find(v => SPOTS[v]) || (t.bridge ? "bridge" : null);
    if (!type) continue;
    const [label, weight, tip] = SPOTS[type], d = distance(p, at);
    if (d > 11000) continue;
    all.push({ type, label, tip, at, d, name: t.name || label, id: `${e.type}/${e.id}`,
      score: weight + (t.wikidata || t.wikipedia ? 3 : 0) + (t.name ? 1 : 0) - d / 4000 });
  }
  all.sort((a, b) => b.score - a.score);
  const kept = [], perType = {};
  for (const s of all) {
    if ((perType[s.type] || 0) >= 6 || kept.some(k => k.name === s.name && distance(k.at, s.at) < 400)) continue;
    perType[s.type] = (perType[s.type] || 0) + 1;
    if (kept.push(s) === 30) break;
  }
  return kept;
}
