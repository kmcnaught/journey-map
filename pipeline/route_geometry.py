#!/usr/bin/env python3
"""Pipeline stage 2.5: snap each leg to the REAL track/road geometry from OSM.

For every rail leg we fetch railway ways from Overpass (one query per leg,
covering a union of per-hop bounding boxes = a corridor along the route),
build a graph, snap each waypoint to the nearest rail node, and shortest-path
between consecutive waypoints. Bus legs are routed the same way over the road
network. Ferry legs stay as straight great-circle hops (handled by build.py).

Output: data/routes.json  ->  { "StationA|StationB": [[lat,lon], ...], ... }
Raw Overpass responses are cached under data/cache/ so reruns are instant and
don't re-hit the API.

Usage: python3 pipeline/route_geometry.py
"""
import json, os, sys, math, time, heapq, hashlib, urllib.request, urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "data", "cache")
os.makedirs(CACHE, exist_ok=True)

spec = json.load(open(os.path.join(ROOT, "journey.json")))
stations = json.load(open(os.path.join(ROOT, "data", "stations.json")))

ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
]

RAIL_FILTER = '["railway"~"^(rail|light_rail|narrow_gauge)$"]'
ROAD_FILTER = '["highway"~"^(motorway|trunk|primary|secondary|tertiary|unclassified|residential|motorway_link|trunk_link|primary_link)$"]'

def coord(name):
    s = stations[name]
    return (s["lat"], s["lon"])

def haversine(a, b):
    R = 6371000.0
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    d = math.sin((la2-la1)/2)**2 + math.cos(la1)*math.cos(la2)*math.sin((lo2-lo1)/2)**2
    return 2*R*math.asin(math.sqrt(d))

def bbox_for_pairs(pairs, pad):
    """Return a list of (S,W,N,E) bboxes, one per consecutive hop, padded."""
    boxes = []
    for a, b in pairs:
        s, n = sorted((a[0], b[0]))
        w, e = sorted((a[1], b[1]))
        boxes.append((s-pad, w-pad, n+pad, e+pad))
    return boxes

def overpass(query, cache_key):
    cf = os.path.join(CACHE, cache_key + ".json")
    if os.path.exists(cf):
        return json.load(open(cf))
    data = urllib.parse.urlencode({"data": query}).encode()
    last = None
    # several rounds over the endpoint list, so a transient 502 gets more chances
    for attempt in range(3):
        for ep in ENDPOINTS:
            try:
                req = urllib.request.Request(ep, data=data,
                    headers={"User-Agent": "journey-map/1.0 (personal route map)"})
                with urllib.request.urlopen(req, timeout=180) as r:
                    js = json.loads(r.read().decode())
                if not js.get("elements"):
                    # empty (overloaded mirror / silent timeout) — don't cache, try another
                    raise RuntimeError("empty result" + (" / remark: " + js["remark"] if js.get("remark") else ""))
                json.dump(js, open(cf, "w"))
                return js
            except Exception as e:
                last = e
                print(f"    overpass {ep} failed: {e}; trying next", file=sys.stderr, flush=True)
                time.sleep(4)
    raise RuntimeError(f"all overpass endpoints failed: {last}")

def build_graph(elements):
    nodes = {}
    for el in elements:
        if el["type"] == "node":
            nodes[el["id"]] = (el["lat"], el["lon"])
    adj = {}
    for el in elements:
        if el["type"] != "way":
            continue
        nd = [n for n in el.get("nodes", []) if n in nodes]
        for u, v in zip(nd, nd[1:]):
            w = haversine(nodes[u], nodes[v])
            adj.setdefault(u, []).append((v, w))
            adj.setdefault(v, []).append((u, w))
    return nodes, adj

def nearest_node(nodes, pt):
    best, bd = None, 1e18
    for nid, c in nodes.items():
        d = (c[0]-pt[0])**2 + (c[1]-pt[1])**2
        if d < bd:
            bd, best = d, nid
    return best, math.sqrt(bd)

def dijkstra(adj, src, dst):
    dist = {src: 0.0}
    prev = {}
    pq = [(0.0, src)]
    while pq:
        d, u = heapq.heappop(pq)
        if u == dst:
            break
        if d > dist.get(u, 1e18):
            continue
        for v, w in adj.get(u, ()):
            nd = d + w
            if nd < dist.get(v, 1e18):
                dist[v] = nd
                prev[v] = u
                heapq.heappush(pq, (nd, v))
    if dst not in prev and dst != src:
        return None
    path = [dst]
    while path[-1] != src:
        path.append(prev[path[-1]])
    path.reverse()
    return path

def route_hop_dedicated(a, b, wa, wb, mode):
    """Route a single hop with its own focused query — used when the shared
    per-leg graph leaves the two stations in disconnected components."""
    pad = 0.15 if mode == "rail" else 0.05
    s, n = sorted((a[0], b[0])); w, e = sorted((a[1], b[1]))
    filt = RAIL_FILTER if mode == "rail" else ROAD_FILTER
    query = (f"[out:json][timeout:180];way{filt}"
             f"({s-pad},{w-pad},{n+pad},{e+pad});(._;>;);out skel qt;")
    key = hashlib.sha1(f"hop|{mode}|{wa}|{wb}".encode()).hexdigest()[:16]
    try:
        js = overpass(query, key)
    except Exception as e:
        print(f"      dedicated fetch failed for {wa}->{wb}: {e}", file=sys.stderr, flush=True)
        return None
    nodes, adj = build_graph(js.get("elements", []))
    if not nodes:
        return None
    na, da = nearest_node(nodes, a); nb, db = nearest_node(nodes, b)
    if da > 0.08 or db > 0.08:
        return None
    path = dijkstra(adj, na, nb)
    if not path or len(path) < 2:
        return None
    return [list(a)] + [list(nodes[n]) for n in path] + [list(b)]

def route_leg(leg):
    mode = leg["mode"]
    wps = leg["waypoints"]
    pts = [coord(w) for w in wps]
    pairs = list(zip(pts, pts[1:]))
    pad = 0.12 if mode == "rail" else 0.03
    boxes = bbox_for_pairs(pairs, pad)
    filt = RAIL_FILTER if mode == "rail" else ROAD_FILTER
    body = "".join(f"way{filt}({s},{w},{n},{e});" for (s, w, n, e) in boxes)
    query = f"[out:json][timeout:180];({body});(._;>;);out skel qt;"
    key = hashlib.sha1((mode + "|" + "|".join(wps)).encode()).hexdigest()[:16]
    js = overpass(query, key)
    nodes, adj = build_graph(js.get("elements", []))
    print(f"    graph: {len(nodes)} nodes, {sum(len(v) for v in adj.values())//2} edges")

    out = {}
    snapped, fell_back = 0, 0
    for (a, b), wa, wb in zip(pairs, wps, wps[1:]):
        geom = None
        if nodes:
            na, da = nearest_node(nodes, a)
            nb, db = nearest_node(nodes, b)
            # reject if a station is absurdly far from any track (>8km) -> bad data
            if da < 0.08 and db < 0.08 and na is not None and nb is not None:
                path = dijkstra(adj, na, nb)
                if path and len(path) > 1:
                    line = [list(nodes[n]) for n in path]
                    # prepend/append true station coords so dots sit on stations
                    geom = [list(a)] + line + [list(b)]
        if geom is None:
            geom = route_hop_dedicated(a, b, wa, wb, mode)
        if geom is None:
            geom = [list(a), list(b)]
            fell_back += 1
        else:
            snapped += 1
        out[f"{wa}|{wb}"] = geom
    print(f"    hops: {snapped} snapped, {fell_back} straight-line fallback")
    return out

def main():
    routes = {}
    for i, leg in enumerate(spec["legs"], 1):
        if leg["mode"] == "ferry":
            print(f"[{i}/{len(spec['legs'])}] {leg['name']}  (ferry: straight hop)")
            continue
        print(f"[{i}/{len(spec['legs'])}] {leg['name']}  ({leg['mode']})")
        try:
            routes.update(route_leg(leg))
        except Exception as e:
            print(f"    LEG FAILED ({e}); leaving straight segments", file=sys.stderr)
        time.sleep(1.0)
    json.dump(routes, open(os.path.join(ROOT, "data", "routes.json"), "w"))
    print(f"\nwrote data/routes.json  ({len(routes)} hops)")

if __name__ == "__main__":
    main()
