# lark-events

The event feed for Lark. Every night, GitHub runs the collector here, and it
saves a fresh `events.json`. The Lark app downloads that file each time it
opens, so new events show up without touching anything.

This repo is public on purpose: it only holds public event listings and the
code that gathers them. The app itself stays in the private `something-to-do`
repo.

## What's here

| File | What it does |
|---|---|
| `sources/greensboro.json` | Where to look for Greensboro-area events, plus the town names used to tell where an event is. One file per city. |
| `collect.py` | Downloads each source, turns events into the app's shape, drops past and duplicate events, saves `events.json`. |
| `test_collect.py` | Automatic checks for the collector, with fake calendars (no internet). They run before every nightly collection. |
| `events.json` | The events the app shows. Written by the collector, don't edit by hand. Each event has `firstSeen`, `lastChecked` and `status` (`confirmed` or `unconfirmed`). |
| `run-log.json` | One entry per run, newest first: which sources worked, how many events each found, and any errors. Keeps about two months. |
| `.github/workflows/collect.yml` | The nightly schedule that runs everything on GitHub for free. |

## Common jobs

- **Run it now:** Actions tab > "Collect events" > "Run workflow".
- **Run it on your laptop:** `python collect.py` from this folder.
- **Run the checks:** `python -m unittest test_collect.py`
- **Add a source:** copy a block in `sources/greensboro.json`, change the key, name and links, push. Calendar feeds (links with `?ical=1` or ending in `.ics`) work today. Leave out `"page"` if the feed is one file.
- **See what broke:** open `run-log.json`, or the yellow warnings on the latest run in the Actions tab.

## If nightly runs stop

GitHub turns off scheduled runs in a public repo after 60 days with no
activity. The nightly save counts as activity, so this should keep itself
going. If it ever stops, the Actions tab shows an "Enable workflow" button.
