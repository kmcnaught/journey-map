#!/usr/bin/env python3
"""Build an interactive journey map from journey.json + data/stations.json.

Pipeline stage 3: resolve each leg's waypoints to coordinates, classify every
point (overnight / interchange / pass-through), and emit a self-contained
Leaflet HTML page with several OpenStreetMap "skins" to choose from.

Usage: python3 pipeline/build.py [journey.json] [output/journey-map.html]
"""
import json, sys, os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, "journey.json")
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(ROOT, "output", "journey-map.html")

HTML_TEMPLATE = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Journey Map</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<style>
  :root{ --rail:#c2255c; --ferry:#1971c2; --bus:#f08c00; --ink:#1a1a2e; }
  html,body{margin:0;height:100%;font-family:-apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,Helvetica,Arial,sans-serif;}
  #map{position:absolute;inset:0;background:#aadaff;}
  .panel{position:absolute;z-index:1000;background:rgba(255,255,255,.94);
    box-shadow:0 2px 14px rgba(0,0,0,.25);border-radius:12px;backdrop-filter:blur(3px);}
  #title{top:14px;left:14px;padding:12px 16px;max-width:min(60vw,440px);}
  #title h1{margin:0;font-size:19px;letter-spacing:.2px;color:var(--ink);}
  #title p{margin:3px 0 0;font-size:12.5px;color:#555;}
  #legend{bottom:18px;left:14px;padding:10px 13px;font-size:12.5px;color:#333;line-height:1.7;}
  #legend b{display:block;margin-bottom:4px;font-size:11px;text-transform:uppercase;letter-spacing:.6px;color:#888;}
  .sw{display:inline-block;width:22px;height:0;border-top-width:4px;border-top-style:solid;
    vertical-align:middle;margin-right:7px;border-radius:2px;}
  .dot{display:inline-block;width:13px;height:13px;border-radius:50%;vertical-align:middle;margin-right:7px;border:2px solid #fff;box-shadow:0 0 0 1px #999;}
  #itin{top:14px;right:14px;width:290px;max-height:calc(100vh - 28px);overflow:auto;padding:4px 0;}
  #itin h2{margin:0;padding:11px 16px 8px;font-size:12px;text-transform:uppercase;letter-spacing:.7px;color:#888;
    position:sticky;top:0;background:rgba(255,255,255,.96);}
  .leg{padding:7px 16px;border-top:1px solid #eee;font-size:13px;cursor:pointer;display:flex;gap:9px;align-items:flex-start;}
  .leg:hover{background:#f4f6ff;}
  .leg .ic{font-size:15px;line-height:1.3;flex:0 0 auto;}
  .leg .tx{flex:1;}
  .leg .tx .nm{color:var(--ink);font-weight:600;}
  .leg .tx .op{color:#888;font-size:11.5px;}
  .nightbadge{display:inline-block;margin-top:3px;font-size:11px;color:#8a6d00;background:#fff3bf;border:1px solid #ffe066;
    border-radius:20px;padding:1px 8px;}
  .pin{filter:drop-shadow(0 2px 2px rgba(0,0,0,.4));}
  .pin svg{display:block;}
  .pinsw{display:inline-block;width:14px;height:14px;margin-right:7px;vertical-align:middle;border-radius:2px;
    background:radial-gradient(circle at 50% 50%, #fff 0 3px, #1e6fd9 3px);}
  .leaflet-tooltip.lbl{background:rgba(26,26,46,.86);color:#fff;border:0;border-radius:5px;font-weight:600;
    font-size:11.5px;padding:2px 7px;box-shadow:0 1px 4px rgba(0,0,0,.3);}
  .leaflet-tooltip.lbl::before{display:none;}
  @media(max-width:760px){ #itin{display:none;} #title{max-width:70vw;} }
</style>
</head>
<body>
<div id="map"></div>
<div id="title" class="panel"><h1 id="t"></h1><p id="s"></p></div>
<div id="legend" class="panel">
  <b>Transport</b>
  <div><span class="sw" style="border-top-color:var(--rail)"></span>Train</div>
  <div><span class="sw" style="border-top-color:var(--ferry);border-top-style:dashed"></span>Ferry</div>
  <div><span class="sw" style="border-top-color:var(--bus);border-top-style:dashed"></span>Bus</div>
  <b style="margin-top:8px">Stops</b>
  <div><span class="pinsw"></span>Overnight</div>
</div>
<div id="itin" class="panel"><h2>Itinerary</h2><div id="legs"></div></div>
<script>
const DATA = /*__DATA__*/;
const COL = {rail:"#c2255c", ferry:"#1971c2", bus:"#f08c00"};
const ICON = {rail:"\u{1F686}", ferry:"⛴", bus:"\u{1F68C}"};

const map = L.map("map", {zoomControl:true, scrollWheelZoom:true});

// A pane so the route line slips UNDER the place-name labels. The pins live
// in the default markerPane (600), above both route and labels.
//   base tiles (200) < route (overlayPane 400) < labels (450) < pins (600)
map.createPane("labels"); map.getPane("labels").style.zIndex = 450;
map.getPane("labels").style.pointerEvents = "none";

const EB = "https://server.arcgisonline.com/ArcGIS/rest/services/";
const T = (u) => u + "/MapServer/tile/{z}/{y}/{x}";
const REF_LIGHT = EB + "Canvas/World_Light_Gray_Reference" ;  // transparent labels
// Esri basemaps ship as a label-free base + a transparent reference layer, so
// we can drop the reference into the "labels" pane above the route. `mnz` is
// the base's max native zoom (tiles upscale beyond it rather than vanishing).
function esri(baseUrl, refUrl, attr, mnz){
  return L.layerGroup([
    L.tileLayer(T(baseUrl), {maxZoom:19, maxNativeZoom:mnz, attribution:attr}),
    L.tileLayer(T(refUrl),  {maxZoom:19, maxNativeZoom:16, pane:"labels"}),
  ]);
}
// --- Skins (all keyless). "OpenTopo" is the default. The "names on top" group
// splits base + labels so the route threads under the place names; the baked
// skins (OpenTopo / NatGeo / OSM) carry labels in the tile, so the route sits
// on top of the names there. ---
const skins = {
  "OpenTopo":       L.tileLayer("https://{s}.tile.opentopomap.org/{z}/{x}/{y}.png",
     {subdomains:"abc", maxZoom:17, attribution:'&copy; OpenStreetMap, SRTM | OpenTopoMap'}),
  "Light":          esri(EB+"Canvas/World_Light_Gray_Base", EB+"Canvas/World_Light_Gray_Reference", "Tiles &copy; Esri", 16),
  "Terrain":        esri(EB+"World_Terrain_Base", REF_LIGHT, "Tiles &copy; Esri", 13),
  "Shaded relief":  esri(EB+"World_Shaded_Relief", REF_LIGHT, "Tiles &copy; Esri", 13),
  "Ocean":          esri(EB+"Ocean/World_Ocean_Base", EB+"Ocean/World_Ocean_Reference", "Tiles &copy; Esri", 13),
  "Dark":           esri(EB+"Canvas/World_Dark_Gray_Base", EB+"Canvas/World_Dark_Gray_Reference", "Tiles &copy; Esri", 16),
  "Satellite":      esri(EB+"World_Imagery", EB+"Reference/World_Boundaries_and_Places", "Imagery &copy; Esri", 18),
  "National Geographic": L.tileLayer(T(EB+"NatGeo_World_Map"), {maxZoom:19, maxNativeZoom:16, attribution:'Tiles &copy; Esri, National Geographic'}),
  "OSM Standard":   L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png",
     {maxZoom:19, attribution:'&copy; OpenStreetMap contributors'}),
};
skins["OpenTopo"].addTo(map);
L.control.layers(skins, null, {position:"bottomright", collapsed:false}).addTo(map);

// --- Route lines (white casing + colored line; ferry/bus dashed) ---
const allPts = [];
DATA.legs.forEach(leg=>{
  const c = COL[leg.mode];
  const dash = leg.mode==="rail" ? null : "2,9";
  L.polyline(leg.path, {color:"#fff", weight:7, opacity:.85, lineCap:"round", lineJoin:"round"}).addTo(map);
  const line = L.polyline(leg.path, {color:c, weight:4, opacity:.95, dashArray:dash,
      lineCap:"round", lineJoin:"round"}).addTo(map);
  line.bindPopup(`<b>${leg.name}</b><br><span style="color:#888">${ICON[leg.mode]} ${leg.operator}</span><br>${leg.note}`);
  leg.path.forEach(p=>allPts.push(p));
});

// --- Markers: overnight stops only, drawn as blue square pins ---
const PIN = L.divIcon({className:"pin", iconSize:[26,34], iconAnchor:[13,31],
  popupAnchor:[0,-28], tooltipAnchor:[0,-28],
  html:`<svg width="26" height="34" viewBox="0 0 26 34" xmlns="http://www.w3.org/2000/svg">
    <path d="M3 3H23V22H16L13 31L10 22H3Z" fill="#1e6fd9" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/>
    <circle cx="13" cy="12.5" r="4.4" fill="#fff"/></svg>`});
DATA.markers.filter(m=>m.kind==="overnight").forEach(m=>{
  L.marker([m.lat,m.lon], {icon:PIN}).addTo(map)
    .bindTooltip(m.name, {className:"lbl", direction:"top"})
    .bindPopup(`<b>${m.name}</b><br>Overnight stop #${m.night}`);
});

map.fitBounds(L.latLngBounds(allPts), {padding:[60,60]});

// --- Title + itinerary panel ---
document.getElementById("t").textContent = DATA.title;
document.getElementById("s").textContent = DATA.subtitle;
const nightOf = {}; DATA.nights.forEach((n,i)=>nightOf[n]=i+1);
const legsEl = document.getElementById("legs");
DATA.legs.forEach(leg=>{
  const end = leg.waypoints[leg.waypoints.length-1];
  const night = nightOf[end];
  const d = document.createElement("div");
  d.className="leg";
  d.innerHTML = `<div class="ic">${ICON[leg.mode]}</div><div class="tx">
     <div class="nm">${leg.name}</div><div class="op">${leg.operator}</div>
     ${night?`<div class="nightbadge">\u{1F319} Night ${night}: ${end}</div>`:""}</div>`;
  d.onclick=()=>map.fitBounds(L.latLngBounds(leg.path), {padding:[80,80]});
  legsEl.appendChild(d);
});
</script>
</body>
</html>
"""

spec = json.load(open(SPEC))
stations = json.load(open(os.path.join(ROOT, "data", "stations.json")))

def coord(name):
    s = stations.get(name)
    if not s:
        raise SystemExit(f"Missing coordinates for '{name}' — add it to data/stations.json")
    return [s["lat"], s["lon"]]

overnights = {n: i + 1 for i, n in enumerate(spec["overnights"])}

# Real per-hop geometry (from Overpass), if the routing stage has run.
routes_path = os.path.join(ROOT, "data", "routes.json")
routes = json.load(open(routes_path)) if os.path.exists(routes_path) else {}

def hop_geom(a, b):
    """Polyline for one hop a->b: real track if available, else straight."""
    if f"{a}|{b}" in routes:
        return [list(p) for p in routes[f"{a}|{b}"]]
    if f"{b}|{a}" in routes:
        return [list(p) for p in reversed(routes[f"{b}|{a}"])]
    return [coord(a), coord(b)]

def leg_path(wps):
    path = []
    for a, b in zip(wps, wps[1:]):
        seg = hop_geom(a, b)
        path += seg if not path else seg[1:]  # avoid duplicating shared node
    return path

# Resolve legs to coordinate paths; collect every distinct point and its role.
legs_out = []
points = {}   # name -> {lat,lon, roles:set}
for leg in spec["legs"]:
    path = leg_path(leg["waypoints"])
    legs_out.append({
        "mode": leg["mode"], "name": leg["name"], "operator": leg.get("operator", ""),
        "note": leg.get("note", ""), "path": path, "waypoints": leg["waypoints"],
    })
    for idx, w in enumerate(leg["waypoints"]):
        p = points.setdefault(w, {"name": w, "lat": coord(w)[0], "lon": coord(w)[1], "roles": set()})
        is_end = idx in (0, len(leg["waypoints"]) - 1)
        p["roles"].add("endpoint" if is_end else "pass")

# Classify: overnight > interchange (endpoint of >1 leg, or ferry/bus hub) > endpoint > pass
def classify(name, p):
    if name in overnights:
        return "overnight"
    if "endpoint" in p["roles"]:
        return "interchange"
    return "pass"

markers = []
for name, p in points.items():
    kind = classify(name, p)
    markers.append({
        "name": name, "lat": p["lat"], "lon": p["lon"], "kind": kind,
        "night": overnights.get(name, 0),
    })
# draw order: pass dots first, then interchanges, then overnights on top
order = {"pass": 0, "interchange": 1, "overnight": 2}
markers.sort(key=lambda m: order[m["kind"]])

data = {"title": spec["title"], "subtitle": spec.get("subtitle", ""),
        "legs": legs_out, "markers": markers, "nights": spec["overnights"]}

html = HTML_TEMPLATE.replace("/*__DATA__*/", json.dumps(data))
os.makedirs(os.path.dirname(OUT), exist_ok=True)
open(OUT, "w").write(html)
print(f"wrote {OUT}  ({len(legs_out)} legs, {len(markers)} points, {len(overnights)} overnights)")
