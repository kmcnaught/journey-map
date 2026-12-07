# Instructions for an LLM: make a journey map

This repo turns a described multi-leg journey into an interactive map that
draws the route along the **real** rail/road geometry (from OpenStreetMap) and
drops a pin at each overnight stop.

**Your job is one thing: translate the user's journey description into
`journey.json`.** Everything after that is a deterministic script you just run.
The hard part — and the reason a human points *you* at this repo — is the
judgement in that translation:

- Resolve vague or riddling references to real places. ("the town with the
  famous fish ladder between Aviemore and Glasgow" → **Pitlochry**; "the
  northern Arran town with the distillery and youth hostel" → **Lochranza**.)
- For each leg, list the **real intermediate stations the line actually runs
  through**, in order. This is what makes the drawn route follow the true line
  rather than a straight chord. Think about which operator/route a sensible
  ticket would use (e.g. "Oxford to Edinburgh via York" is the CrossCountry
  route through Birmingham–Sheffield–York–Newcastle, *not* via London).
- Classify each leg's `mode` (`rail` / `ferry` / `bus`) and list the
  `overnights` in the order they happen.

## Steps

1. **Write `journey.json`** (schema below). Put real intermediate stops in each
   leg's `waypoints`. If you're unsure of a route, say so to the user rather
   than guessing wildly — the geometry is only as good as the stations you pick.
2. **Run the pipeline:** `python3 pipeline/make_map.py`
   This geocodes every waypoint, fetches real track geometry from OSM, and
   renders `output/journey-map.html`.
3. **Fix any unresolved places.** If geocoding prints "UNRESOLVED" or a
   Nominatim guess that looks wrong, add an entry to `data/overrides.json`
   (`"Exact Waypoint Name": {"lat":.., "lon":.., "source":"note"}`) and rerun.
   Use overrides for ferry terminals, piers, small villages, or any station
   name that matches the wrong place.
4. **Show the user.** Serve the `output/` folder over HTTP and open
   `journey-map.html` (e.g. a static server + a tunnel if they're remote).

## journey.json schema

```jsonc
{
  "title": "string — shown top-left",
  "subtitle": "string — optional",
  "country": "GB",                 // optional ISO-2; restricts the station DB to one country (default "GB", "" = all)
  "region": "United Kingdom",      // optional; appended to Nominatim lookups to disambiguate
  "overnights": ["Edinburgh", "Pitlochry", ...],  // waypoint names, in night order; each gets a pin
  "legs": [
    {
      "mode": "rail",              // "rail" | "ferry" | "bus"
      "name": "Oxford → Edinburgh (via York)",
      "operator": "CrossCountry",  // free text, shown in the itinerary + popups
      "note": "optional one-liner",
      "waypoints": ["Oxford", "Banbury", ... , "Edinburgh"]  // real stops in order
    }
  ]
}
```

Rules that matter:
- **Waypoint names** should be real station / place names so geocoding finds
  them. Names resolve via (1) `data/overrides.json`, (2) the trainline-eu
  railway-station database, (3) Nominatim. Station names usually just work.
- **`overnights`** must be names that also appear as waypoints. A stop with an
  overnight should sit at a leg boundary (end of one leg / start of the next) —
  split a leg in two if someone sleeps partway along it.
- **Ferry** legs are drawn as a straight dashed sea crossing (no OSM routing);
  just give the two terminal names. **Bus** legs snap to the road network.

## How the pieces fit (you rarely need to touch these)

- `pipeline/geocode.py` → `data/stations.json` (waypoint coords)
- `pipeline/route_geometry.py` → `data/routes.json` (real per-hop polylines
  from the Overpass API; cached under `data/cache/` so reruns are instant)
- `pipeline/build.py` → `output/journey-map.html` (self-contained Leaflet page;
  9 keyless map skins, route under the place-name labels on the Esri skins,
  blue square pins for overnights)

## Gotchas

- The public Overpass mirrors are sometimes flaky (502s). `make_map.py` retries
  across several mirrors and caches successes; if a leg falls back to straight
  segments, just run it again to fill the gaps.
- Changing a leg's waypoints invalidates that leg's geometry cache
  automatically (the cache key is the waypoint list).
- Keep overnight pins at leg boundaries, or they won't line up with a stop.
