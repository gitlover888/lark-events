"""
The Lark collector. Runs every night on GitHub.

For each city in cities/ it reads every source the scout found
(data/<city>/sources.json), plus any you added by hand ("extra" in the
city file), and saves the upcoming events to data/<city>/events.json.
The default city is also copied to events.json at the top of the repo,
which is the file the app downloads.

Run it yourself from this folder:
    python collect.py

Safety rules:
- If a source fails (site down, no internet, weird reply), the events we
  already had from it are kept and marked "unconfirmed". A bad run can't
  erase anything.
- Files are written to a temporary copy first, then swapped in.
"""

import os
import re
import shutil
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta

from common import (DATA_DIR, DAYS_AHEAD, ROOT, FetchError, city_context, load_cities, local_now, read_json,
                    save_safely, warn)
from ai_picks import add_picks, pick_events, recheck_picks
from formats import SourceFailed, read_source

WORKERS = 8
KEEP_RUNS = 60
TYPE_RANK = {"manual": 0, "ticketmaster": 1, "tribe": 2, "localist": 2, "ical": 3, "squarespace": 4, "jsonld": 5}


# Places whose events are almost always free to walk into. If a price isn't
# listed, their events are marked "Likely free".
FREE_KINDS = ("amenity=library", "leisure=park", "amenity=community_centre", "amenity=townhall",
              "leisure=nature_reserve", "leisure=garden", "amenity=social_centre")


NOT_PRICE_FREE = re.compile(r"\b(gluten|dairy|sugar|smoke|tax|alcohol|nut|fragrance|hands|stress|care)[- ]?free\b"
                            r"|\bfree (parking|wifi|wi-fi|refills?|shipping)\b", re.I)


def likely_free(events: list[dict], source: dict) -> list[dict]:
    """Fill in "Free" when the price is unknown but it clearly is: "free" in the
    name, or it's at a library, park or community center ("Likely free")."""
    out = []
    for e in events:
        if e.get("cost") in ("?", "", None):
            title = e.get("title", "")
            if re.search(r"\bfree\b", title, re.I) and not NOT_PRICE_FREE.search(title):
                e = {**e, "cost": "Free"}
            elif source.get("kind") in FREE_KINDS:
                e = {**e, "cost": "Likely free"}
        out.append(e)
    return out


def sources_for(city: dict) -> list[dict]:
    """Hand-added sources first (they win when two list the same event), then the scout's."""
    extra = [{**s, "type": s.get("type", "ical"), "manual": True} for s in city.get("extra", []) if s.get("enabled", True)]
    found = read_json(DATA_DIR / city["slug"] / "sources.json", {}).get("sources", [])
    found = sorted(found, key=lambda s: (TYPE_RANK.get(s.get("type"), 9), -s.get("found", 0)))
    tm = [{"key": "ticketmaster", "name": "Ticketmaster", "type": "ticketmaster"}] if os.environ.get("TICKETMASTER_KEY") else []
    seen, out = set(), []
    for s in extra + tm + found:
        if s["key"] not in seen:
            seen.add(s["key"])
            out.append(s)
    return out


# Calendar items that aren't things to go do: closures, deadlines, school admin.
NOT_AN_EVENT = re.compile(
    r"\b(closed|closure|closing early|no school|no classes|deadline|last day (to|for|of classes)|classes (begin|end|resume)"
    r"|final exams?|exam (period|week)|reading days?|payment due|office hours|holiday hours|registration (opens|closes)"
    r"|add/drop|drop/add|grades due|early dismissal|teacher workday|birthday|(winter|spring|fall|thanksgiving|summer) break)\b"
    r"|\((online|virtual|zoom)\)|\b(webinar|livestream only|online only)\b"
    # away games: "... at Methodist University", "... at Duke"
    r"|\b(vs\.?|at)\s+(no\.\s*\d+\s+)?[A-Z][\w.&' -]*\b(University|College|State|Univ)\b(?!.*\b(home|here)\b)", re.I)
AWAY_GAME = re.compile(r"\bat\s+(no\.\s*\d+\s+)?[A-Z][\w.&' -]*\b(University|College|State|Univ)\b")


def same_key(event: dict) -> str:
    """Two events count as the same if name, date, start time AND place match (loosely).
    Place matters: trivia at two different bars at 7pm is two events."""
    title = re.sub(r"[^a-z0-9]", "", event.get("title", "").lower())
    place = "" if (event.get("place") or "?") == "?" else re.sub(r"[^a-z0-9]", "", event["place"].lower())[:12]
    return f"{title}|{event.get('date', '')}|{event.get('start', '')}|{place}"


def in_window(event: dict, today: date) -> bool:
    last_day = event.get("endDate") or event["date"]
    return last_day >= today.isoformat() and event["date"] <= (today + timedelta(days=DAYS_AHEAD)).isoformat()


def merge(results: dict, previous: dict, today: date, sources: list[dict], stamp: str):
    """Combine this run's results with what we had before.

    results:  {source key: list of events, or None if that source failed}
    previous: the old events.json contents
    Returns (events, source status). Every event gets firstSeen, lastChecked
    and status ("confirmed", or "unconfirmed" if its source failed this run).
    """
    old_events = previous.get("events", [])
    old_by_id = {e["id"]: e for e in old_events if "id" in e}
    old_status = previous.get("sources", {})
    chosen: dict[str, dict] = {}
    status = {}

    for source in sources:
        key = source["key"]
        fresh = results.get(key)
        before = old_status.get(key, {})
        had_old = any(e.get("from") == key for e in old_events)
        if fresh is None or (not fresh and had_old):
            events = [{**e, "status": "unconfirmed"} for e in old_events if e.get("from") == key]
            status[key] = {**before, "lastTry": stamp, "ok": False, "failsInARow": before.get("failsInARow", 0) + 1}
        else:
            events = [{**e, "firstSeen": old_by_id.get(e["id"], {}).get("firstSeen", stamp), "lastChecked": stamp,
                       "status": "confirmed"} for e in fresh]
            status[key] = {"lastTry": stamp, "lastSuccess": stamp, "ok": True, "found": len(fresh), "failsInARow": 0}
        for e in events:
            title = e.get("title", "")
            if re.search(r"\b(online|zoom|virtual|webinar)\b", e.get("place", ""), re.I):
                continue  # held online
            if not in_window(e, today) or NOT_AN_EVENT.search(title) and not (
                    re.search(r"\bvs\.?\s", title, re.I) and not AWAY_GAME.search(title)):
                continue
            k = same_key(e)
            if k not in chosen:  # earlier sources win
                chosen[k] = e

    events = sorted(chosen.values(), key=lambda e: (e["date"], e.get("start") or "99:99", e["title"]))
    return events, status


NOT_PUBLIC = re.compile(r"\b(students? only|for (current )?students|faculty|staff only|members only|employees|"
                        r"dissertation|thesis defen[cs]e|orientation|advising|registration deadline|board meeting)\b", re.I)


def october_kinds(events: list[dict]) -> tuple[int, int, list[str]]:
    """How many of the October list's kinds of things the feed has. (found, total, missing)"""
    bench = read_json(ROOT / "benchmark.json", {}).get("kinds", {})
    blob = " ".join(f"{e.get('title', '')} {e.get('kind', '')}".lower() for e in events)
    missing = [k for k, pattern in bench.items() if not re.search(pattern, blob)]
    return len(bench) - len(missing), len(bench), missing


def quality_report(events: list[dict], picks_file: dict, today: date, days: int = 14) -> dict:
    """How good is the feed, not just how big. Looks at the next two weeks."""
    end = (today + timedelta(days=days)).isoformat()
    soon = [e for e in events if today.isoformat() <= e["date"] < end]
    n = len(soon) or 1

    def pct(test):
        return round(100 * sum(1 for e in soon if test(e)) / n)

    def per_day(test):
        return round(sum(1 for e in soon if test(e)) / days, 1)
    cost = lambda e: (e.get("cost") or "?").strip().lower()
    confirmed = lambda e: e.get("status") != "unconfirmed"
    age = lambda e: (e.get("age") or "?").strip().lower()
    picks = [e for e in soon if e.get("pick")]
    checked = picks_file.get("found") or 0
    got, total, missing = october_kinds(soon)
    return {
        "days": days,
        "eventsPerDay": round(len(soon) / days, 1),
        "confirmedFreePerDay": per_day(lambda e: cost(e) == "free" and confirmed(e)),
        "likelyFreePerDay": per_day(lambda e: cost(e) == "likely free"),
        "freeTrialsPerDay": per_day(lambda e: cost(e) == "free trial"),
        "octoberKinds": f"{got} of {total}",
        "octoberKindsMissing": missing,
        "kindsOfThings": len({e.get("kind") for e in picks if e.get("kind")}),
        "categories": len({e.get("tag") for e in soon}),
        "places": len({(e.get("place") or "?").lower() for e in soon} - {"?"}),
        "pctKnownPrice": pct(lambda e: cost(e) not in ("?", "")),
        "pctKnownStartTime": pct(lambda e: bool(e.get("start"))),
        "pctKnownAge": pct(lambda e: age(e) != "?"),
        "pct21Plus": pct(lambda e: "21" in age(e)),
        "pctMaybeNotPublic": pct(lambda e: bool(NOT_PUBLIC.search(f"{e.get('title', '')} {e.get('note', '')}"))),
        "pctBeginnerFriendly": pct(lambda e: e.get("beginner") is True),
        "pctUnconfirmed": pct(lambda e: not confirmed(e)),
        "aiPicks": len(picks),
        "aiPickFailureRate": round(100 * len(picks_file.get("dropped", [])) / checked) if checked else None,
    }


def collect_city(city: dict) -> tuple[int, int]:
    """Returns (events saved, sources that failed)."""
    folder = DATA_DIR / city["slug"]
    place = read_json(folder / "place.json", None)
    if not place:
        from scout import find_place  # first run for this city: find it on the map
        place = find_place(city)
        save_safely(folder / "place.json", place)
    ctx = city_context(city, place)
    sources = sources_for(city)
    if not sources:
        warn(f"{city['name']}: no sources yet. Run scout.py first.")

    def read(src):
        try:
            return src["key"], likely_free(read_source(src, ctx), src), None
        except SourceFailed as err:
            return src["key"], None, str(err)
        except Exception as err:  # a bug with one source shouldn't stop the rest
            return src["key"], None, f"error: {err}"

    results, errors = {}, {}
    with ThreadPoolExecutor(WORKERS) as pool:
        for key, events, err in pool.map(read, sources):
            results[key] = events
            if err:
                errors[key] = err

    now = local_now(ctx["tz"])
    stamp = now.isoformat(timespec="seconds")
    previous = read_json(folder / "events.json", {})
    events, status = merge(results, previous, now.date(), sources, stamp)
    picks_file = read_json(folder / "picks.json", {})
    if picks_file.get("picks"):
        picks_file = recheck_picks(picks_file, now.date())
        save_safely(folder / "picks.json", picks_file)
    picks = pick_events(picks_file, now.date())
    if picks:
        events = add_picks(events, picks, stamp, previous.get("events", []))
    for key, found in results.items():
        if found == [] and not status[key]["ok"]:
            errors[key] = "found 0 events, kept the old ones"

    save_safely(folder / "events.json", {
        "note": "Written by collect.py every night. Don't edit by hand.",
        "city": city["name"],
        "updated": stamp,
        "sources": status,
        "events": events,
    })
    quality = quality_report(events, picks_file, now.date())
    save_safely(folder / "quality.json", {"at": stamp, **quality})
    log = read_json(folder / "run-log.json", [])
    entry = {"at": stamp, "saved": len(events), "sources": len(sources),
             "failed": {k: v for k, v in errors.items()}, "quality": quality}
    save_safely(folder / "run-log.json", ([entry] + (log if isinstance(log, list) else []))[:KEEP_RUNS])

    if city.get("default"):
        shutil.copyfile(folder / "events.json", ROOT / "events.json")
        shutil.copyfile(folder / "run-log.json", ROOT / "run-log.json")

    failed = [k for k, s in status.items() if not s["ok"]]
    print(f"{city['name']}: {len(events)} upcoming events from {len(sources) - len(failed)} of {len(sources)} sources.")
    for key in failed:
        if status[key].get("failsInARow", 0) >= 3:
            warn(f"{city['name']}: {key} has failed {status[key]['failsInARow']} runs in a row ({errors.get(key, '')}).")
    return len(events), len(failed)


def main() -> int:
    total_failed, total_sources = 0, 0
    for city in load_cities():
        try:
            _, failed = collect_city(city)
            total_failed += failed
        except FetchError as err:
            warn(f"{city['name']}: couldn't collect: {err}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
