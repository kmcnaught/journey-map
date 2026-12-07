# journey-map

I made this to remember a summer of travelling — one long loop by train, ferry
and bus from Oxford up through Scotland, over to the Isle of Arran, and back. I
wanted a nice keepsake of the route rather than a list of tickets, so this draws
the whole journey on a map, following the real rail and road lines, with a pin
at every place I stayed the night.

![The summer loop](docs/example.png)

*Oxford → Edinburgh → the Highlands → Arran → Carlisle → home, by train, ferry
and bus. The blue pins mark where I stayed the night.*

## What it does

You describe a journey — where you went, how (train / ferry / bus), and where you
slept — and it produces a single web page with an interactive map of the route.
The line isn't drawn straight between towns; it actually follows the real train
tracks and roads, pulled live from OpenStreetMap. You can pan and zoom, switch
between map styles (plain, terrain, satellite, etc.), and click a leg to zoom to
it.

Everything is free and keyless — no accounts, no API keys, no paid services. It
uses public OpenStreetMap data and a public railway-station database.

## How to make one (note to future me)

The journey lives in one file, **`journey.json`**. It's just a list of legs —
each with how you travelled, which stations/stops the line goes through, and a
separate list of the places you stayed overnight. Open it and you'll see the
pattern; copy a leg and edit it.

Then run one command:

```bash
python3 pipeline/make_map.py
```

That does three things in order: looks up the coordinates of every place,
fetches the real track/road shape for each leg from OpenStreetMap, and builds
the map. The result is **`output/journey-map.html`** — just open it in a
browser. To view it you can run a little local server:

```bash
python3 -m http.server 8091 --directory .
# then open  http://localhost:8091/output/journey-map.html
```

### The easy way: let an LLM write the journey file

The fiddly part is figuring out which real stations a line passes through (so
the drawn route is right). That's what I built this for — you can point an AI
coding assistant (Claude Code, etc.) at this repo and just say:

> *"Make a map for Oxford to Edinburgh via York, then up to Aviemore, overnight
> there…"*

and it'll write `journey.json` for you and run the command. The file
**`AGENTS.md`** in this repo is written as instructions to that assistant — it
tells it how everything fits together, so you don't have to re-explain it.

## If a place comes out in the wrong spot

Most railway stations are found automatically. Ferry piers, tiny villages, or
any name that matches the wrong place can be fixed by hand in
**`data/overrides.json`** — add the correct latitude/longitude for that exact
name and run the command again. (That's how the Arran ferry terminals and
Edinburgh Waverley are pinned here.)

## Changing how it looks

All the map styling — the pins, the line colours, which map styles are offered,
the default style — lives in one big template string inside
`pipeline/build.py`. There are nine map styles built in; OpenTopo (the terrain
one) is the default.

## What's in the repo

```
journey.json            the journey (edit this)
data/overrides.json     manual coordinate fixes
pipeline/make_map.py    the one command that builds everything
pipeline/geocode.py       → looks up coordinates
pipeline/route_geometry.py → fetches the real track shapes from OpenStreetMap
pipeline/build.py          → renders the final map page
output/journey-map.html the finished map
AGENTS.md               instructions for an AI assistant to drive it
docs/example.png        the screenshot above
```

## A couple of things that might trip you up later

- The OpenStreetMap routing servers occasionally hiccup (you'll see a leg fall
  back to a straight line). Just run the command again — successful legs are
  cached, so it only retries the ones that failed.
- Overnight pins need to sit where one leg ends and the next begins. If you
  slept partway along a leg, split it into two legs at that stop.
