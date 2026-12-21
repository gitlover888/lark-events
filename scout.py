"""
The scout: finds where a city's events are listed, on its own.

For each city in cities/ it:
1. Finds the city on the map (OpenStreetMap) and the towns around it.
2. Asks OpenStreetMap for every nearby place that hosts things and has a
   website: theaters, bars, breweries, libraries, colleges, museums,
   venues, bookstores, rec centers, city hall...
3. Visits each website (and its events or calendar pages) and detects
   event listings in standard formats (see formats.py).
4. Keeps the ones that really list upcoming events nearby, in
   data/<city>/sources.json. The collector reads that list every night.

Nothing here is written for a particular city or website.

Run it from this folder:
    python scout.py           scout cities that are new or weren't scouted this week
    python scout.py --force   scout every city now
"""

import argparse
import json
import os
import re
import sys
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

from common import (DATA_DIR, FetchError, base_domain, city_context, distance_km, fetch, fetch_json, load_cities,
                    read_json, save_safely, site_of, slugify, warn)
from formats import SourceFailed, banned, detect, read_source

NOMINATIM = "https://nominatim.openstreetmap.org/search"
# Free public servers for OpenStreetMap searches. They get busy, so we try each and retry.
OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter",
            "https://maps.mail.ru/osm/tools/overpass/api/interpreter", "https://overpass.kumi.systems/api/interpreter"]
TIMEAPI = "https://timeapi.io/api/timezone/coordinate?latitude={lat}&longitude={lon}"
BRAVE = "https://api.search.brave.com/res/v1/web/search"

# Kinds of places that host things people go to. (OpenStreetMap's own words.)
PLACE_KINDS = {
    "amenity": "theatre|arts_centre|cinema|nightclub|bar|pub|biergarten|restaurant|cafe|library|community_centre|events_venue|"
               "music_venue|social_centre|university|college|townhall|conference_centre|exhibition_centre|"
               "planetarium|studio|concert_hall",
    "leisure": "sports_centre|stadium|dance|bowling_alley|escape_game|amusement_arcade|park|garden|nature_reserve|"
               "ice_rink|miniature_golf|trampoline_park|water_park",
    "tourism": "museum|gallery|attraction|zoo|theme_park|aquarium",
    "craft": "brewery|winery|distillery",
    "shop": "books|music|games|art|craft|comics|wine",
    "club": None,  # any kind of club
}

# Searches to run if a search key is set up (optional, finds groups and listings that aren't on the map).
SEARCHES = ["{city} events calendar", "things to do this weekend in {city}", "{city} live music calendar",
            "{city} open mic", "{city} run club", "{city} trivia night", "{city} library events",
            "{city} community events", "{city} meetup groups", "{city} festivals"]

OVERPASS_WAIT = 30      # seconds to wait before asking the map servers again
WORKERS = 12            # websites checked at the same time (all different sites)
LINKS_PER_SITE = 4      # events/calendar pages to look at on each site
CANDIDATES_PER_SITE = 6
KEEP_PER_SITE = 2
SKIP_DEAD_DAYS = 30     # sites with nothing last time get skipped for this long
TIME_BUDGET_MIN = float(os.environ.get("SCOUT_MINUTES", "35"))
# Bump this when the detector learns new formats, so sites that had nothing get checked again.
SCOUT_VERSION = 2
TYPE_RANK = {"tribe": 0, "localist": 0, "ical": 1, "squarespace": 2, "jsonld": 3}


# ---------------------------------------------------------------------------
# The map
# ---------------------------------------------------------------------------

def overpass(query: str, rounds: int = 3) -> list[dict]:
    """Search OpenStreetMap. Tries every server, waits, and tries again if they're all busy."""
    body = urllib.parse.urlencode({"data": query}).encode()
    last_err = None
    for attempt in range(rounds):
        for endpoint in OVERPASS:
            try:
                _, _, text = fetch(endpoint, data=body, check_robots=False, timeout=200)
                data = json.loads(text)
                if "elements" in data:
                    return data["elements"]
                last_err = data.get("remark", "no results")
            except (FetchError, json.JSONDecodeError) as err:
                last_err = f"{endpoint.split('/')[2]}: {str(err)[:80]}"
        if attempt + 1 < rounds:
            time.sleep(OVERPASS_WAIT * (attempt + 1))
    raise FetchError(f"map search failed (servers busy?): {last_err}")


def find_place(city: dict) -> dict:
    """Where the city is, the towns around it, and its time zone."""
    if city.get("lat") is not None and city.get("lon") is not None:
        lat, lon = float(city["lat"]), float(city["lon"])  # an area given as a point on the map
    else:
        results = fetch_json(f"{NOMINATIM}?" + urllib.parse.urlencode({"q": city["name"], "format": "json", "limit": 1}),
                             check_robots=False)
        if not results:
            raise FetchError(f"couldn't find {city['name']!r} on the map")
        lat, lon = float(results[0]["lat"]), float(results[0]["lon"])
    r = int(float(city.get("radiusKm", 40)) * 1000)
    places = [e for e in overpass(
        f'[out:json][timeout:90];node(around:{r},{lat},{lon})["place"~"^(city|town|village|suburb|hamlet|neighbourhood)$"]["name"];out body;')
        if e.get("tags", {}).get("name")]
    towns = sorted({e["tags"]["name"] for e in places})
    # Real towns with their map points, to label each place with the town it's in.
    town_points = sorted({(e["tags"]["name"], round(e["lat"], 4), round(e["lon"], 4)) for e in places
                          if e["tags"].get("place") in ("city", "town", "village") and "lat" in e})
    tz = city.get("timezone")
    if not tz:
        try:
            tz = fetch_json(TIMEAPI.format(lat=lat, lon=lon), check_robots=False).get("timeZone")
        except FetchError:
            tz = None
    if not tz:
        warn(f"Couldn't work out {city['name']}'s time zone. Add \"timezone\" to its city file.")
        tz = "UTC"
    return {"name": city["name"], "lat": lat, "lon": lon, "town": city["name"].split(",")[0].strip(),
            "towns": towns, "townPoints": [list(p) for p in town_points], "timezone": tz, "foundAt": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def clean_site_url(url: str) -> str | None:
    url = url.strip().split(";")[0].strip()
    if not url:
        return None
    if not url.startswith("http"):
        url = "https://" + url.lstrip("/")
    if banned(url):
        return None
    return url


def find_websites(ctx: dict) -> list[dict]:
    """Every nearby place on the map that hosts things and has a website, one per site."""
    r = int(ctx["radiusKm"] * 1000)
    around = f"(around:{r},{ctx['lat']},{ctx['lon']})"
    has_site = '[~"^(website|contact:website|url)$"~"."]'
    parts = []
    for key, values in PLACE_KINDS.items():
        kind = f'["{key}"]' if values is None else f'["{key}"~"^({values})$"]'
        parts.append(f"nwr{around}{kind}{has_site};")
    elements = overpass(f"[out:json][timeout:180];({''.join(parts)});out tags center;")
    sites: dict[str, dict] = {}
    for e in elements:
        tags = e.get("tags", {})
        url = clean_site_url(tags.get("website") or tags.get("contact:website") or tags.get("url") or "")
        if not url:
            continue
        kind = next((f"{k}={tags[k]}" for k in PLACE_KINDS if k in tags), "")
        site = site_of(url)
        if site not in sites:
            point = e.get("center") or e
            sites[site] = {"site": site, "url": url, "name": tags.get("name", site), "kind": kind,
                           "town": tags.get("addr:city", ""), "lat": point.get("lat"), "lon": point.get("lon")}
    return list(sites.values())


def search_websites(city: dict) -> list[dict]:
    """Optional: web search for listings that aren't on the map. Needs a BRAVE_API_KEY."""
    key = os.environ.get("BRAVE_API_KEY")
    if not key:
        return []
    found: dict[str, dict] = {}
    for q in SEARCHES:
        query = q.format(city=city["name"])
        try:
            data = fetch_json(f"{BRAVE}?" + urllib.parse.urlencode({"q": query, "count": 20}), check_robots=False,
                              headers={"X-Subscription-Token": key})
        except FetchError as err:
            warn(f"search failed: {err}")
            break
        for r in (data.get("web") or {}).get("results", []):
            url = clean_site_url(r.get("url", ""))
            if url and site_of(url) not in found:
                found[site_of(url)] = {"site": site_of(url), "url": url, "name": r.get("title", "")[:80],
                                       "kind": "search", "town": ""}
        time.sleep(1.1)  # free plan: about one search a second
    return list(found.values())


def nearest_town(lat, lon, ctx: dict) -> str:
    """The town a place is in, from its point on the map."""
    if lat is None or lon is None or not ctx.get("townPoints"):
        return ""
    name, tlat, tlon = min(ctx["townPoints"], key=lambda p: distance_km(lat, lon, p[1], p[2]))
    return name


def same_key(e: dict) -> str:
    return re.sub(r"[^a-z0-9]", "", e.get("title", "").lower()) + "|" + e.get("date", "") + "|" + e.get("start", "")


# ---------------------------------------------------------------------------
# Checking one website
# ---------------------------------------------------------------------------

def source_key(cand: dict, site: str) -> str:
    where = site if site_of(cand["url"]) == site or cand["type"] in ("tribe", "localist") else site_of(cand["url"]) + urllib.parse.urlsplit(cand["url"]).path
    return slugify(f"{where}-{cand['type']}")[:60]


def check_site(place: dict, ctx: dict) -> dict:
    """Visit one website and find which of its pages list upcoming events."""
    result = {"site": place["site"], "name": place["name"], "sources": [], "note": ""}
    try:
        final, _, page = fetch(place["url"], accept="text/html,*/*", timeout=15)
    except FetchError as err:
        result["note"] = f"homepage: {err}"
        return result
    cands, links = detect(final, page)
    for link in links[:LINKS_PER_SITE]:
        try:
            f2, _, p2 = fetch(link, accept="text/html,*/*", timeout=15)
        except FetchError:
            continue
        if base_domain(f2) != base_domain(final):
            continue  # the link sent us to a different website
        more, _ = detect(f2, p2)
        cands += more
    seen, unique = set(), []
    for c in sorted(cands, key=lambda c: TYPE_RANK.get(c["type"], 9)):
        k = (c["type"], c["url"].rstrip("/"))
        if k not in seen:
            seen.add(k)
            unique.append(c)

    area = place.get("town") if place.get("town") in ctx.get("towns", []) else nearest_town(place.get("lat"), place.get("lon"), ctx)
    working, errors = [], []
    for c in unique[:CANDIDATES_PER_SITE]:
        src = {"key": source_key(c, place["site"]), "name": place["name"], "type": c["type"], "url": c["url"],
               "site": place["site"], "kind": place.get("kind", "")}
        if area:
            src["area"] = area
        if place.get("kind") == "search":
            src["strict"] = True  # found by web search: only keep events we know are nearby
        try:
            events = read_source(src, ctx)
        except SourceFailed as err:
            errors.append(f"{c['type']}: {str(err)[:60]}")
            continue
        if events:
            working.append((TYPE_RANK.get(c["type"], 9), -len(events), src | {"found": len(events)}, {same_key(e) for e in events}))
    working.sort(key=lambda w: (w[0], w[1]))
    covered: set = set()
    keys = set()
    for _, _, src, ids in working:
        if len(result["sources"]) >= KEEP_PER_SITE:
            break
        if covered and len(ids - covered) < max(1, len(ids) // 4):
            continue  # mostly the same events as a feed we already kept
        covered |= ids
        while src["key"] in keys:
            src["key"] += "-2"
        keys.add(src["key"])
        result["sources"].append(src)
    if not result["sources"]:
        if errors:
            result["note"] = "failed: " + "; ".join(errors)[:160]
        else:
            result["note"] = "no upcoming events found" if unique else "no event listings found"
    return result


# ---------------------------------------------------------------------------
# Scouting a city
# ---------------------------------------------------------------------------

def scout_city(city: dict) -> dict:
    folder = DATA_DIR / city["slug"]
    place = read_json(folder / "place.json", None)
    if not place or place.get("name") != city["name"] or "townPoints" not in place:
        print(f"Finding {city['name']} on the map...", flush=True)
        place = find_place(city)
        save_safely(folder / "place.json", place)
    ctx = city_context(city, place)

    print(f"Looking for places with websites within {ctx['radiusKm']:g} km...", flush=True)
    try:
        sites = find_websites(ctx)
        save_safely(folder / "places.json", sites)
    except FetchError as err:
        sites = read_json(folder / "places.json", [])
        if not sites:
            raise
        warn(f"{err}. Using the list of places from last time ({len(sites)}).")
    for s in search_websites(city):
        sites.append(s) if all(s["site"] != x["site"] for x in sites) else None
    print(f"  {len(sites)} websites to check", flush=True)

    checked = read_json(folder / "checked.json", {})
    today = datetime.now(timezone.utc).date()
    def recently_dead(site):
        c = checked.get(site)
        return (c and not c.get("found") and c.get("v") == SCOUT_VERSION
                and (today - datetime.fromisoformat(c["at"]).date()).days < SKIP_DEAD_DAYS)
    old_sources = read_json(folder / "sources.json", {}).get("sources", [])
    keep_sites = {s["site"] for s in old_sources}
    todo = [s for s in sites if not recently_dead(s["site"]) or s["site"] in keep_sites]
    # Places that had events last time go first.
    todo.sort(key=lambda s: (s["site"] not in keep_sites, s["site"]))
    print(f"  {len(todo)} to visit ({len(sites) - len(todo)} had nothing recently)", flush=True)

    deadline = time.time() + TIME_BUDGET_MIN * 60
    found: list[dict] = []
    visited = set()
    with ThreadPoolExecutor(WORKERS) as pool:
        futures = {}
        for s in todo:
            futures[pool.submit(lambda s=s: check_site(s, ctx) if time.time() < deadline else None)] = s
        for fut in as_completed(futures):
            s = futures[fut]
            try:
                res = fut.result()
            except Exception as err:  # one broken site shouldn't stop the scout
                res = {"site": s["site"], "sources": [], "note": f"error: {err}"}
            if res is None:
                continue  # out of time; it'll be checked next time
            visited.add(s["site"])
            checked[s["site"]] = {"at": today.isoformat(), "found": sum(x["found"] for x in res["sources"]),
                                  "note": res.get("note", ""), "v": SCOUT_VERSION}
            found += res["sources"]
            if res["sources"]:
                print(f"  + {s['name']} ({s['site']}): " + ", ".join(f"{x['type']} {x['found']}" for x in res["sources"]), flush=True)

    # Sites we ran out of time for keep their old sources until next time. So do sites
    # that had a calendar before but showed nothing this time (often just down for a
    # day): their calendar is kept until it's missed 3 scouts in a row.
    found_sites = {f["site"] for f in found}
    for src in old_sources:
        if any(src["key"] == f["key"] for f in found):
            continue
        if src["site"] not in visited:
            found.append(src)
        elif src["site"] not in found_sites and src.get("missedScouts", 0) < 2:
            found.append({**src, "missedScouts": src.get("missedScouts", 0) + 1})
    keys = set()
    for src in found:
        while src["key"] in keys:
            src["key"] += "-2"
        keys.add(src["key"])
    found.sort(key=lambda s: -s.get("found", 0))
    save_safely(folder / "checked.json", checked)
    summary = {
        "city": city["name"],
        "note": "Found by scout.py. Rebuilt every week. To add a source by hand, put it in cities/<city>.json under \"extra\".",
        "scoutedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "sitesOnMap": len(sites),
        "sitesVisited": len(visited),
        "sources": found,
    }
    save_safely(folder / "sources.json", summary)
    print(f"{city['name']}: {len(found)} sources from {len(visited)} sites visited.", flush=True)
    return summary


def is_stale(city: dict, days: float) -> bool:
    info = read_json(DATA_DIR / city["slug"] / "sources.json", {})
    when = info.get("scoutedAt")
    if not when or info.get("city") != city["name"]:
        return True
    age = datetime.now(timezone.utc) - datetime.fromisoformat(when)
    return age.total_seconds() > days * 86400


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Find where each city's events are listed.")
    parser.add_argument("--force", action="store_true", help="scout every city now")
    parser.add_argument("--stale-days", type=float, default=7, help="re-scout cities older than this")
    args = parser.parse_args(argv)
    ok = True
    for city in load_cities():
        if not args.force and not is_stale(city, args.stale_days):
            print(f"{city['name']}: scouted recently, skipping.")
            continue
        try:
            scout_city(city)
        except FetchError as err:
            warn(f"{city['name']}: scout failed: {err}")
            ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
