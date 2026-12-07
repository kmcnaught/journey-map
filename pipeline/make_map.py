#!/usr/bin/env python3
"""One-command pipeline: journey.json -> output/journey-map.html

Runs the three stages in order:
  1. geocode.py         resolve every waypoint to lat/lon
  2. route_geometry.py  snap each leg to real OSM rail/road geometry
  3. build.py           render the interactive Leaflet map

Usage: python3 pipeline/make_map.py
"""
import os, sys, subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
STAGES = [
    ("Geocoding waypoints", "geocode.py"),
    ("Fetching real track geometry (OSM)", "route_geometry.py"),
    ("Rendering map", "build.py"),
]

def main():
    for title, script in STAGES:
        print(f"\n=== {title} ===", flush=True)
        r = subprocess.run([sys.executable, "-u", os.path.join(HERE, script)])
        if r.returncode != 0:
            print(f"\nStage failed: {script} (exit {r.returncode}). Fix and rerun.", file=sys.stderr)
            sys.exit(r.returncode)
    print("\n✓ Done -> output/journey-map.html")

if __name__ == "__main__":
    main()
