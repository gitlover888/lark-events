# lark-events

The event engine for Lark. Give it any place, and it finds what's happening
there on its own, then keeps the list fresh every night. Nothing in the code
is written for one city or one website.

This repo is public on purpose: it only holds public event listings and the
code that gathers them. The app itself stays in the private `something-to-do`
repo.

> Working on Lark with two AI assistants: read [COLLAB.md](COLLAB.md) first.

## How it works

1. **Find the place.** It looks up the city on OpenStreetMap (a free map of
   the whole world) and lists the towns around it.
2. **Find the spots.** It asks OpenStreetMap for every nearby place that hosts
   things and has a website: theaters, bars, breweries, libraries, colleges,
   museums, venues, bookstores, rec centers, city hall, clubs.
3. **Check each website.** It visits the site and its events or calendar pages
   and looks for event listings in the standard formats most sites use behind
   the scenes:
   - calendar files (`.ics`), including Google Calendar embeds and repeating events
   - hidden event tags that sites add for Google (schema.org `Event`)
   - common calendar plugins (The Events Calendar, Localist, Squarespace)
   - venue pages on ticket sites that carry the same hidden tags
4. **Keep what works.** Sites that really list upcoming events nearby are saved
   as sources. That's the **scout** (`scout.py`). It runs about once a week per
   city, and skips sites that had nothing for 30 days.
5. **Collect every night.** The **collector** (`collect.py`) reads every saved
   source, drops past, far-away, cancelled, online-only and duplicate events,
   and saves the rest.

Lark never collects from Eventbrite, Facebook, Instagram or other sites that
don't allow it.

## What's here

| File | What it does |
|---|---|
| `cities/*.json` | One file per place Lark covers. Only `"name"` is required, like `"Austin, TX"`. Optional: `"radiusKm"` (default 40), `"timezone"`, `"default": true` for the city the app shows, `"extra"` for sources you add by hand, or `"lat"`/`"lon"` instead of a name. |
| `scout.py` | Finds each city's event sources (steps 1 to 4). |
| `collect.py` | Reads every source and saves the events (step 5). |
| `formats.py` | Readers for each event format, plus the detector that spots them on any page. |
| `common.py` | Shared tools: polite downloading (respects robots.txt), dates, text, the app's event shape. |
| `test_lark.py` | Automatic checks with a fake internet. They run before every nightly run. |
| `data/<city>/events.json` | That city's upcoming events. |
| `data/<city>/sources.json` | What the scout found: each source, its type and how many events it had. |
| `data/<city>/run-log.json` | One entry per night: how many events, which sources failed and why. |
| `data/<city>/checked.json` | Every website the scout visited and what it found, so dead ones get skipped. |
| `data/<city>/place.json` | Where the city is, its towns and its time zone. |
| `events.json`, `run-log.json` | Copies for the default city. This is the file the app downloads. |
| `.github/workflows/collect.yml` | The nightly schedule that runs it all on GitHub for free. |

## Common jobs

- **Run it now:** Actions tab > "Collect events" > "Run workflow". Tick "Scout every city again" to re-scout right away.
- **Add a city:** make `cities/<name>.json` with `{"name": "Asheville, NC"}`. The next run scouts it.
- **Run it on your laptop:** `python scout.py --force` then `python collect.py`.
- **Run the checks:** `python -m unittest test_lark.py`
- **See what it found:** `data/<city>/sources.json`. **See what broke:** `data/<city>/run-log.json`.

## Optional boosts (free keys, added as GitHub secrets)

- `TICKETMASTER_KEY`: adds every Ticketmaster event near each city. Free key at developer.ticketmaster.com.
- `BRAVE_API_KEY`: the scout also web-searches each city ("open mic", "run club", "trivia night"...) to find listings that aren't on the map.

To add one: repo Settings > Secrets and variables > Actions > New repository secret.

## If nightly runs stop

GitHub turns off scheduled runs in a public repo after 60 days with no
activity. The nightly save counts as activity, so this should keep itself
going. If it ever stops, the Actions tab shows an "Enable workflow" button.

## AI picks (the "friend who knows the town" part)

`ai_picks.py` runs once a week. An AI searches the web for the best things to do in each
city over the next two weeks: open mics, run clubs, trivia, live music, free events,
beginner classes, holiday events. Then the engine opens **every pick's own page** and
throws it out unless the page shows the event's name and its date (or weekday, for weekly
things). That stops made-up and old events. Kept picks are saved in `data/<city>/picks.json`;
the collector adds them to the feed with `"pick": true`. Weekly picks repeat for two weeks,
and on holidays they're marked "unconfirmed".

- Needs a GitHub secret named `ANTHROPIC_API_KEY`. Without it, this step does nothing.
- Cost: roughly $1-2 a week per city (change the model with `LARK_AI_MODEL`).
- To search now: Actions > Collect events > Run workflow > tick "Run the AI picks search now".
- It never uses Eventbrite, Facebook, Instagram, Ticketmaster or other sites Lark doesn't collect from.
