// Rules below the national level, and what the pilot should have and think about.
// No service lists every bylaw, so this says what usually applies, who decides, and where to look it up.

import { EFFECTS, zoneText } from "./zones.js";

const find = (...words) => "https://duckduckgo.com/?q=" + encodeURIComponent(words.filter(Boolean).join(" "));
const WORDS = { NL: "drone vliegen regels", BE: "drone regels règles", DE: "Drohne fliegen erlaubt", AT: "Drohne fliegen erlaubt", FR: "drone arrêté municipal",
  ES: "dron ordenanza municipal", IT: "drone regolamento comunale", PT: "drone regulamento municipal", GB: "drone byelaws council", US: "drone ordinance park rules" };

const NATIONAL = {
  NL: [
    ["Natura 2000", "Flying over a Natura 2000 area normally needs a permit. Every area has its own plan, and the province decides. Gelderland adds a buffer of 100 m.", "https://www.luchtvaartindetoekomst.nl/onderwerpen/o/onbemande-luchtvaart/vliegen-boven-natura-2000-gebieden"],
    ["Staatsbosbeheer and Natuurmonumenten", "Both have their own drone rules for their land. A permit from the province does not replace their consent."],
    ["Industry and vital infrastructure", "Many ports, plants and other vital sites became no-fly zones in 2026. They are in the official zone file."],
  ],
  DE: [
    ["100 m from roads, railways and waterways", "Keep 100 m sideways from motorways, federal roads, railways and federal waterways. Closer is allowed only above 10 m distance and while you fly lower than you are far away."],
    ["Homes", "Flying over residential property generally needs the consent of the owner or occupant."],
    ["Nature reserves and hospitals", "Nature reserves need consent from the nature authority. Hospitals need consent within 100 m."],
  ],
  GB: [
    ["Council byelaws", "Many councils ban taking off or landing in their parks and on their beaches."],
    ["National Trust", "Its byelaws ban flying from its land without permission.", "https://www.nationaltrust.org.uk/who-we-are/about-us/flying-drones-at-our-places"],
    ["National parks", "The land is mostly private. Ask the owner before you take off, and read the park's drone page."],
  ],
  US: [
    ["State and city parks", "States, counties and cities set their own rules for taking off and landing. Many parks ban it or ask for a permit."],
    ["National parks and wilderness", "Taking off, landing or operating from national park land is prohibited."],
  ],
};

export function localRules({ country, place, around, zones, drone }) {
  const out = [], add = (title, text, url, action) => out.push({ title, text, url, action });
  const town = place?.town, region = place?.region;
  for (const f of zones || []) add(f.zone.name, `${EFFECTS[f.effect]}${f.floor > 0 ? ` from ${Math.round(f.floor)} m up` : ""}. ${zoneText(f.zone)}`.trim());
  for (const n of around?.nature || []) add(n.name, `${n.inside ? "You are inside this nature area." : "This nature area is within 500 m."} Look up its drone rules, and avoid the breeding season.`,
    find(n.name, WORDS[country] || "drone rules"), "Look up its rules");
  if (town) add(town, "The municipality can restrict taking off and landing on its land, and at events.", find(town, region, WORDS[country] || "drone rules"), `Search drone rules in ${town}`);
  add("The land you stand on", "Ask the owner or manager before you take off or land. This includes beaches, campsites, estates and museums.");
  for (const [title, text, url] of NATIONAL[country] || []) add(title, text, url, "Read more");
  if (["DE", "AT", "IT"].includes(country)) add("Insurance", "Liability insurance is required for every drone here, small ones included. Carry the proof.");
  return out;
}

export function pilotList({ rules, drone, pilot, weather, verdictIds = [], unitText }) {
  const have = [], consider = [], c = rules?.country, small = drone.grams < 250;
  const add = (list, id, title, text = "") => list.push({ id, title, text });
  add(have, "id", "Identity card or passport", "An inspector may ask for it.");
  if (c === "GB") {
    if (drone.grams >= 100) add(have, "cert", "Flyer ID");
    if (drone.grams >= 250 || (drone.grams >= 100 && drone.camera)) add(have, "op", "Operator ID, on the drone");
    if (/A2/.test(rules.category)) add(have, "a2", "A2 certificate of competency");
  } else if (c === "US") {
    add(have, "cert", pilot.purpose === "work" ? "Remote Pilot Certificate" : "Proof of the TRUST test");
    if (!small || pilot.purpose === "work") add(have, "op", "FAA registration, number on the drone");
    add(have, "laanc", "LAANC approval", "Only in controlled airspace.");
  } else if (c) {
    if (drone.cls !== "C0" && !(small && !/^C[1-4]/.test(drone.cls))) add(have, "cert", "A1/A3 pilot certificate");
    if (/A2/.test(rules.category)) add(have, "a2", "A2 certificate of competency");
    if (!small || drone.camera || /^C[1-4]/.test(drone.cls)) add(have, "op", "Operator number, on the drone" + (/^C[123]$/.test(drone.cls) ? " and in Remote ID" : ""));
  }
  add(have, "ins", "Proof of insurance", ["DE", "AT", "IT"].includes(c) ? "Required here for every drone." : "Check that it covers drones, and this country.");
  add(have, "land", "Permission for the take-off spot", "And any permit for the zone or nature area.");
  add(have, "bat", "Charged batteries, controller and phone");
  add(have, "prop", "Spare propellers and a clean lens");
  add(have, "card", "Memory card with free space");
  add(have, "pad", "Landing pad", "Keeps sand and grass out of the motors.");
  if (verdictIds.includes("night") && rules?.night === "light") add(have, "light", c === "US" ? "Anti-collision light" : "Green flashing light");
  add(have, "fire", "Fireproof bag for the batteries");

  if (rules) add(consider, "people", rules.peopleM ? `Room to stay ${rules.peopleM} m from other people` : "A route that avoids people", "People walk into the scene while you fly.");
  add(consider, "home", "Home point and return height", "Set the return height above the tallest tree or mast, but within the legal limit.");
  add(consider, "alt", `Height limit: ${rules?.height || "check locally"}`, "Counted from the ground below the drone, so watch out on slopes.");
  if (weather?.wind120 > weather?.wind * 1.4) add(consider, "up", "More wind higher up", unitText || "");
  if (weather?.temp < 10) add(consider, "cold", "Shorter flights in the cold", "Turn back at 40% battery.");
  add(consider, "bat30", "Turn back in time", "Head home at 30% battery, earlier against the wind.");
  add(consider, "privacy", "Privacy", "Tell people nearby what you film. Do not film into gardens or windows.");
  add(consider, "animals", "Animals", "Leave when birds or livestock react.");
  add(consider, "heli", "Low aircraft", "Descend at once when you hear a helicopter.");
  add(consider, "plan", "A plan for losing the signal", "Know where the drone returns to, and who to call. In Europe the emergency number is 112.");
  add(consider, "fit", "Yourself", "No alcohol or drugs, not tired, and nobody distracting you.");
  return { have, consider, takeoff: [
    { id: "t1", title: "Propellers undamaged and firmly on" }, { id: "t2", title: "Battery clicked in, gimbal cover off" },
    { id: "t3", title: "Firmware and geo-zone data up to date" }, { id: "t4", title: "Enough satellites, home point set" },
    { id: "t5", title: "Compass clear of cars, rebar and speakers" }, { id: "t6", title: "People and animals clear of the take-off spot" },
    { id: "t7", title: "Hover at 2 m, test the sticks, then go" }] };
}
