// Asks the real services and shows what the app makes of their answers. Usage: node tests/live.mjs
import {execFileSync} from "node:child_process";
const J = "../app/src/main/assets/js/";
const osm=await import(J+"osm.js"),w=await import(J+"weather.js"),z=await import(J+"zones.js");
const get=u=>execFileSync("curl",["-sS","-m","60","-A","Windsock/1.0.0 (Android; +https://github.com/FellerBuncher/Windsock)","-w","\n%{http_code}",u],{maxBuffer:1e9}).toString();
const run=async(n,f)=>{try{console.log("==",n,await f())}catch(e){console.log("== FAIL",n,String(e.message).slice(0,300))}};
const J_=u=>{const t=get(u),i=t.lastIndexOf("\n");if(t.slice(i+1)!=="200")throw Error(t.slice(i+1)+" "+t.slice(0,200));return JSON.parse(t.slice(0,i))};
const [lat,lon]=[52.0907,5.1214];
await run("weather",()=>{const p=w.parseWeather(J_(w.weatherUrl(lat,lon)));return JSON.stringify(w.weatherAt(p.hours,Date.now()))});
await run("kp",()=>{const j=J_(w.kpUrl);console.log(JSON.stringify(j.slice(0,2)));return w.parseKp(j,Date.now())});
await run("place",()=>JSON.stringify(J_(`https://nominatim.openstreetmap.org/reverse?format=jsonv2&zoom=14&addressdetails=1&accept-language=en&lat=${lat}&lon=${lon}`).address));
await run("hazards",()=>{const t=Date.now(),j=J_(osm.OVERPASS[Number(process.argv[2] ?? 0)]+"?data="+encodeURIComponent(osm.hazardQuery(52.17,5.35)));const h=osm.parseHazards(j,[52.17,5.35]);return JSON.stringify({ms:Date.now()-t,n:j.elements.length,b:h.builtUp,nature:h.nature,h:h.hazards.map(x=>[x.id,x.name,Math.round(x.d),x.count])})});
await run("spots",()=>{const s=osm.parseSpots(J_(osm.OVERPASS[Number(process.argv[2] ?? 0)]+"?data="+encodeURIComponent(osm.spotQuery(lat,lon))),[lat,lon]);return s.length+" "+s.map(x=>x.type+":"+x.name).join(", ")});
await run("faa",()=>JSON.stringify(J_("https://services6.arcgis.com/ssFJjBXIUyZDrSYZ/arcgis/rest/services/FAA_UAS_FacilityMap_Data/FeatureServer/0/query?f=json&where=1%3D1&geometryType=esriGeometryPoint&inSR=4326&spatialRel=esriSpatialRelIntersects&returnGeometry=false&outFields=CEILING,APT1_ICAO,APT1_NAME&geometry=-73.80,40.66").features));
await run("zones",()=>{const b="https://www.luchtvaartindetoekomst.nl/onderwerpen/o/onbemande-luchtvaart";const u=z.findZoneLink(get(b),b,["www.luchtvaartindetoekomst.nl","www.nieuwsienw.nl"]);console.log(u);
 const j=J_(u);const zs=z.parseZones(j);const f=j.features[0];console.log(JSON.stringify(f).slice(0,1500));const c={};zs.forEach(x=>c[x.kind]=(c[x.kind]||0)+1);
 return JSON.stringify({n:zs.length,skipped:zs.skipped,c,refs:[...new Set(zs.flatMap(x=>x.parts.map(p=>p.lowerRef)))],periods:zs.filter(x=>x.periods.length).length,schiphol:z.zonesAt(zs,[52.31,4.76],{cls:"C0",sub:"A1"}).map(x=>[x.zone.name,x.effect,x.max,x.floor,x.floorRef]),heide:z.zonesAt(zs,[52.09,5.78],{cls:"C0",sub:"A1"}).map(x=>[x.zone.name,x.effect,x.max,x.floor])})});
