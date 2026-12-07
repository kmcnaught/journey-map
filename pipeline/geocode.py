#!/usr/bin/env python3
"""Pipeline stage 1: resolve every waypoint name in journey.json to lat/lon.

Resolution order for each name:
  1. data/overrides.json          — hand-picked coords (wins over everything)
  2. the trainline-eu stations db — for named railway stations
  3. Nominatim (OpenStreetMap)    — for anything else (villages, piers, ...)

Writes data/stations.json in the shape build.py expects:
  { "<name>": {"name","lat","lon","source"}, ... }

Anything that falls through to Nominatim or fails to resolve is flagged so you
can pin it down in data/overrides.json and rerun.

Usage: python3 pipeline/geocode.py
"""
import csv, json, os, sys, time, math, hashlib, unicodedata
import urllib.request, urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CACHE = os.path.join(ROOT, "data", "cache")
os.makedirs(CACHE, exist_ok=True)

STATIONS_CSV_URL = "https://raw.githubusercontent.com/trainline-eu/stations/master/stations.csv"
CSV_PATH = os.path.join(CACHE, "stations.csv")

spec = json.load(open(os.path.join(ROOT, "journey.json")))
REGION = spec.get("region", "")              # optional hint appended to Nominatim queries
COUNTRY = spec.get("country", "GB").upper()  # restrict the station DB to this ISO country ("" = all)
overrides_path = os.path.join(ROOT, "data", "overrides.json")
overrides = json.load(open(overrides_path)) if os.path.exists(overrides_path) else {}

def norm(s):
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower().strip()

def ensure_csv():
    if os.path.exists(CSV_PATH):
        return
    print("  downloading stations database (one-off)…", flush=True)
    req = urllib.request.Request(STATIONS_CSV_URL, headers={"User-Agent": "journey-map/1.0"})
    with urllib.request.urlopen(req, timeout=120) as r, open(CSV_PATH, "wb") as f:
        f.write(r.read())

_rows = None
def csv_rows():
    global _rows
    if _rows is None:
        ensure_csv()
        _rows = []
        with open(CSV_PATH, encoding="utf-8") as f:
            for row in csv.DictReader(f, delimiter=";"):
                if not (row.get("latitude") and row.get("longitude")):
                    continue
                if COUNTRY and (row.get("country") or "").upper() != COUNTRY:
                    continue
                _rows.append(row)
    return _rows

def match_csv(name):
    nm = norm(name)
    rows = csv_rows()
    exact = [r for r in rows if norm(r["name"]) == nm]
    # Only accept the query as a substring of a station name (e.g. "Haymarket"
    # -> "Edinburgh Haymarket"). The reverse direction is unsafe: it would let a
    # short station name match any longer query ("Aÿ" inside "Haymarket").
    pool = exact or [r for r in rows if nm in norm(r["name"])]
    if not pool:
        return None
    pool.sort(key=lambda r: (norm(r["name"]) != nm, r.get("is_main_station") != "t", len(r["name"])))
    r = pool[0]
    return {"lat": round(float(r["latitude"]), 6), "lon": round(float(r["longitude"]), 6),
            "source": "rail:" + r["name"]}

def match_nominatim(name):
    q = name + (", " + REGION if REGION else "")
    cf = os.path.join(CACHE, "geo_" + hashlib.sha1(q.encode()).hexdigest()[:16] + ".json")
    if os.path.exists(cf):
        js = json.load(open(cf))
    else:
        url = "https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
            {"q": q, "format": "json", "limit": 1})
        req = urllib.request.Request(url, headers={"User-Agent": "journey-map/1.0 (route map builder)"})
        with urllib.request.urlopen(req, timeout=30) as r:
            js = json.loads(r.read().decode())
        json.dump(js, open(cf, "w"))
        time.sleep(1.1)  # Nominatim politeness: <= 1 req/s
    if not js:
        return None
    hit = js[0]
    return {"lat": round(float(hit["lat"]), 6), "lon": round(float(hit["lon"]), 6),
            "source": "osm:" + hit.get("display_name", "")[:60]}

def main():
    names = []
    for leg in spec["legs"]:
        for w in leg["waypoints"]:
            if w not in names:
                names.append(w)

    out, fuzzy, failed = {}, [], []
    for n in names:
        if n in overrides:
            o = overrides[n]
            out[n] = {"name": n, "lat": o["lat"], "lon": o["lon"], "source": o.get("source", "override")}
            continue
        m = match_csv(n)
        if m is None:
            m = match_nominatim(n)
            if m is not None:
                fuzzy.append(n)
        if m is None:
            failed.append(n)
            continue
        out[n] = {"name": n, **m}

    json.dump(out, open(os.path.join(ROOT, "data", "stations.json"), "w"), indent=1)
    print(f"resolved {len(out)}/{len(names)} waypoints "
          f"(overrides {sum(1 for n in names if n in overrides)}, "
          f"rail {sum(1 for v in out.values() if v['source'].startswith('rail:'))}, "
          f"osm {len(fuzzy)})")
    if fuzzy:
        print("  via Nominatim (double-check, add to data/overrides.json if wrong):")
        for n in fuzzy:
            print(f"    - {n}: {out[n]['lat']},{out[n]['lon']}  [{out[n]['source']}]")
    if failed:
        print("  UNRESOLVED — add these to data/overrides.json:", file=sys.stderr)
        for n in failed:
            print(f"    - {n}", file=sys.stderr)
        sys.exit(1)

if __name__ == "__main__":
    main()
