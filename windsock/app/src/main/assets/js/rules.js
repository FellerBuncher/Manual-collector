// The rules for one drone in one country. Written in plain words; the linked authority has the last say.
export const CHECKED = "December 2026";

const EASA = "https://www.easa.europa.eu/en/domains/drones-air-mobility/operating-drone/open-category-low-risk-civil-drones";
const NAA = "https://www.easa.europa.eu/en/domains/civil-drones/naa";
const EU = {
  AT: "Austria", BE: "Belgium", BG: "Bulgaria", HR: "Croatia", CY: "Cyprus", CZ: "Czechia", DK: "Denmark", EE: "Estonia",
  FI: "Finland", FR: "France", DE: "Germany", GR: "Greece", HU: "Hungary", IS: "Iceland", IE: "Ireland", IT: "Italy",
  LV: "Latvia", LI: "Liechtenstein", LT: "Lithuania", LU: "Luxembourg", MT: "Malta", NL: "Netherlands", NO: "Norway",
  PL: "Poland", PT: "Portugal", RO: "Romania", SK: "Slovakia", SI: "Slovenia", ES: "Spain", SE: "Sweden", CH: "Switzerland",
};
export const COUNTRIES = { ...EU, GB: "United Kingdom", US: "United States" };

// Official "where may I fly" maps. Countries that are not listed get EASA's list of national authorities.
const MAPS = {
  NL: ["GoDrone map", "https://map.godrone.nl/"],
  DE: ["dipul map", "https://maptool-dipul.dfs.de/"],
  BE: ["Droneguide map", "https://map.droneguide.be/"],
  FR: ["Géoportail drone map", "https://www.geoportail.gouv.fr/donnees/restrictions-uas-categorie-ouverte-et-aeromodelisme"],
  ES: ["ENAIRE Drones map", "https://drones.enaire.es/"],
  IT: ["D-Flight map", "https://www.d-flight.it/"],
  AT: ["Dronespace map", "https://www.dronespace.at/"],
  DK: ["Dronezoner", "https://www.en.droneregler.dk/"],
  GB: ["CAA: where you can fly", "https://www.caa.co.uk/drones/open-category/getting-started-with-drones-and-model-aircraft/where-you-can-fly/"],
  US: ["FAA: where can I fly", "https://www.faa.gov/uas/getting_started/b4ufly"],
};

/** The country whose rules apply. Overseas parts of European countries often have rules of their own. */
export function ruleCountry(code, lat, lon) {
  code = (code || "").toUpperCase();
  if (EU[code] && !(lat > 27 && lat < 72 && lon > -32 && lon < 35)) return null;
  return COUNTRIES[code] ? code : null;
}

export function officialMap(country) {
  if (MAPS[country]) return { label: MAPS[country][0], url: MAPS[country][1], direct: true };
  return { label: "Find the national drone authority", url: NAA, direct: false };
}

const item = (title, text) => ({ title, text });

function european(country, drone, pilot) {
  const ukMark = drone.cls.startsWith("UK");
  const cls = ukMark ? "none" : drone.cls, small = drone.grams < 250;
  let sub, summary, peopleM = 0, areasM = 0;
  if (drone.grams >= 25000) {
    return { category: "Specific category", summary: "A drone of 25 kg or more may not fly in the open category. You need an authorisation.",
      peopleM: 150, areasM: 150, heightM: 120, height: "120 m", items: [] };
  }
  if (cls === "C0" || (cls === "none" && small)) {
    sub = "A1"; summary = "You may fly near people. Avoid flying over them, and never fly over a crowd.";
  } else if (cls === "C1") {
    sub = "A1"; summary = "You may fly near people, but plan so that you do not fly over anyone who is not involved. Never fly over a crowd.";
  } else if (cls === "C2" && pilot.a2) {
    sub = "A2"; peopleM = 30;
    summary = "Keep 30 m sideways from people who are not involved, or 5 m with low-speed mode on. Stay at least as far away as you fly high. Never fly over them.";
  } else {
    sub = "A3"; peopleM = 150; areasM = 150;
    summary = "Fly where no uninvolved people are present, and stay 150 m from homes, shops, industry and recreation areas.";
  }
  const items = [];
  if (sub === "A3" && cls === "C2") items.push(item("Closer with an A2 certificate", "A C2 drone may fly up to 30 m from people once you hold the A2 certificate of competency."));
  if (sub === "A3" && cls === "none") items.push(item("Why so strict", "Since 1 January 2024, a drone of 250 g or more without a C-class label is limited to subcategory A3."));
  if (ukMark) items.push(item("UK class mark", "The EU does not recognise UK class marks, so this drone counts as one without a label."));
  const tiny = cls === "C0" || (cls === "none" && small);
  items.push(item("Pilot certificate", tiny ? "None needed. Read the manual first."
    : sub === "A2" ? "The A1/A3 online certificate and the A2 certificate of competency." : "The A1/A3 online training and exam."));
  items.push(item("Operator registration", tiny && !drone.camera ? "Not needed below 250 g without a camera."
    : "Required" + (country === "NL" ? ", at the RDW" : "") + ". Put your operator number on the drone."));
  items.push(item("Remote ID", ["C1", "C2", "C3"].includes(cls)
    ? "Must be on, with your operator number entered. Keep the drone's geo-awareness data up to date."
    : "Not required for this drone in the open category, unless a local zone asks for it."));
  items.push(item("Age", cls === "none" && small ? "The EU sets no minimum age for this drone, but a country may."
    : (cls === "C0" ? "16 or older, unless the drone is a toy." : "16 or older.") + " Some countries allow younger pilots. They may also fly next to a supervisor who meets the requirements."));
  items.push(country === "NL"
    ? item("At night", "Not allowed in the open category in the Netherlands. Fly between 15 minutes before sunrise and 15 minutes after sunset.")
    : item("At night", "Allowed by EU rules with a green flashing light on the drone. Some countries or zones forbid it, so check locally."));
  items.push(item("Always", "Keep the drone in sight. Drop nothing. Stay away from emergency services at work."));
  items.push(item("Privacy", "Do not film people recognisably without a good reason. Privacy law (GDPR) applies to your footage."));
  items.push(item("Insurance", country === "NL" ? "Required from 20 kg. For lighter drones, check that your liability insurance covers drones."
    : "Most EU countries require third-party insurance. Check before you travel."));
  return { sub, category: `Open category, ${sub}`, summary, peopleM, areasM, heightM: 120, height: "120 m",
    night: country === "NL" ? "forbidden" : "light", nightKind: country === "NL" ? "udp" : "civil",
    items, source: ["EASA open category", EASA] };
}

function british(drone, pilot, now) {
  // EU labels count as their UK equivalent until the end of 2027.
  const euMark = /^C\d/.test(drone.cls), valid = !euMark || now < Date.UTC(2028, 0, 1);
  const n = drone.cls === "none" || !valid ? null : Number(drone.cls.slice(-1));
  const g = drone.grams;
  let category, summary, peopleM = 50, areasM = 150;
  if (g >= 25000) {
    return { category: "Specific category", summary: "A drone of 25 kg or more needs an authorisation from the CAA.",
      peopleM: 50, areasM: 150, heightM: 120, height: "120 m (400 ft)", items: [] };
  }
  if (n === 0 || n === 1 || (n === null && g < 250)) {
    category = "Open category, A1 (over people)"; peopleM = areasM = 0;
    summary = "You may fly closer than 50 m to people and over them. Never fly over a crowd.";
  } else if (n === 2 && pilot.a2) {
    category = "Open category, A2 (near people)"; peopleM = 30; areasM = 0;
    summary = "Keep 30 m from people who are not involved, or 5 m in low-speed mode. Never fly over them.";
  } else if (n === null && g < 2000 && pilot.a2) {
    category = "Open category, A2 (near people)"; areasM = 0;
    summary = "Keep 50 m from people who are not involved, and never fly over them.";
  } else {
    category = "Open category, A3 (far from people)";
    summary = "Keep 50 m from people, and 150 m from residential, recreational, commercial and industrial areas.";
  }
  const items = [
    item("Flyer ID", g < 100 ? "Not needed below 100 g." : "Required. Pass the free CAA theory test online."),
    item("Operator ID", g >= 250 || (g >= 100 && drone.camera) ? "Required. Label the drone with it." : "Not needed for this drone."),
    item("Remote ID", n >= 1 && n <= 3 ? "Must be on for this class since 1 January 2026."
      : "Not yet required for this drone. It is due to be extended to more drones from 1 January 2028."),
    item("Airports", "Most airfields have a flight restriction zone. You need permission before you fly in one."),
    item("At night", "Allowed with a green flashing light on the drone."),
    item("Always", "Keep the drone in sight. Respect people's privacy."),
  ];
  if (euMark && valid) items.push(item("EU label", "Counts as the matching UK class until 31 December 2027."));
  return { category, summary, peopleM, areasM, heightM: 120, height: "120 m (400 ft)", night: "light", nightKind: "civil", items,
    source: ["CAA Drone Code", "https://www.caa.co.uk/drones/open-category/drone-code/"] };
}

function american(drone, pilot) {
  const work = pilot.purpose === "work", heavy = drone.grams >= 250;
  const items = [
    item("Pilot", work ? "A Remote Pilot Certificate (Part 107)." : "Pass the free TRUST test and carry the proof."),
    item("Registration", heavy || work ? "Register with the FAA and mark the drone." : "Not needed below 250 g (0.55 lb) for recreation."),
    item("Remote ID", heavy || work ? "Required, unless you fly inside a recognised area (FRIA)." : "Not needed for an unregistered drone below 250 g."),
    item("Controlled airspace", "Around airports you need approval first, through LAANC or DroneZone."),
    item("At night", work ? "Use an anti-collision light that is visible for 3 miles." : "Follow the lighting rules of your community-based organisation."),
    item("National parks", "Taking off or landing is prohibited in nearly all US national parks."),
    item("Always", "Keep the drone in sight, give way to all other aircraft, and stay away from emergencies."),
  ];
  return { category: work ? "Part 107 (work)" : "Recreational flyer",
    summary: work ? "Do not fly over people or moving vehicles unless your drone and flight meet the over-people rules."
      : "Fly for fun only, follow a community-based organisation's safety guidelines, and do not fly over people.",
    peopleM: 0, areasM: 0, heightM: 120, height: "400 ft (120 m)", night: "light", nightKind: "civil", items,
    source: work ? ["FAA commercial operators", "https://www.faa.gov/uas/commercial_operators"] : ["FAA recreational flyers", "https://www.faa.gov/uas/recreational_flyers"] };
}

/** null when the app has no rules for this country. */
export function rulesFor(country, drone, pilot, now = Date.now()) {
  if (!COUNTRIES[country]) return null;
  const r = country === "GB" ? british(drone, pilot, now) : country === "US" ? american(drone, pilot) : european(country, drone, pilot);
  return { night: "light", nightKind: "civil", ...r, country, name: COUNTRIES[country], map: officialMap(country) };
}
