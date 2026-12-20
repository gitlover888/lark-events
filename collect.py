"""
The Lark event collector.

Downloads calendar feeds (iCal files), turns each event into the shape the
Lark app uses, and saves them to events.json. GitHub runs this every night
(see .github/workflows/collect.yml), and the app downloads events.json from
this repo each time it opens.

Run it yourself from this folder:

    python collect.py

What it reads and writes:
- sources/*.json   where to look, one file per city (you edit these)
- events.json      the events the app shows (written every run)
- run-log.json     one line per run: which sources worked, which failed

Safety rules:
- If a source fails (site down, no internet, weird reply), the events we
  already had from it are kept and marked "unconfirmed". A bad run can't
  erase anything.
- Files are written to a temporary copy first, then swapped in, so a crash
  halfway through can't leave a half-written file.

Uses only what comes with Python. No packages to install.
"""

import json
import os
import re
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------

# Where things are, based on where this file lives.
ROOT = Path(__file__).resolve().parent
SOURCES_DIR = ROOT / "sources"
OUT_FILE = ROOT / "events.json"
LOG_FILE = ROOT / "run-log.json"

# How far ahead to keep events.
DAYS_AHEAD = 60

# Seconds to wait between downloads, so we go easy on their servers.
PAUSE = 3

# Stop after this many pages per source, just in case.
MAX_PAGES = 8

# How many runs to keep in run-log.json (about two months of nightly runs).
KEEP_RUNS = 60

# What we tell websites we are.
USER_AGENT = "Lark-collector/0.2 (+https://github.com/gitlover888/lark-events)"


# ---------------------------------------------------------------------------
# The source list (sources/*.json)
# ---------------------------------------------------------------------------

def load_sources(folder: Path = SOURCES_DIR) -> list[dict]:
    """Read every city file in sources/ and return the sources that are turned on.

    Each source also gets its city's list of towns, used to tell which town
    an event is in.
    """
    sources: list[dict] = []
    seen: set[str] = set()
    for path in sorted(folder.glob("*.json")):
        city = json.loads(path.read_text(encoding="utf-8"))
        towns = city.get("towns", [])
        for s in city.get("sources", []):
            if not s.get("enabled", True):
                continue  # paused on purpose
            for field in ("key", "name", "first"):
                if not s.get(field):
                    raise ValueError(f'{path.name}: a source is missing "{field}"')
            if s["key"] in seen:
                raise ValueError(f'{path.name}: two sources use the key "{s["key"]}"')
            seen.add(s["key"])
            sources.append({**s, "area": s.get("area") or city.get("city", ""), "towns": towns})
    return sources


# ---------------------------------------------------------------------------
# Time helpers
# ---------------------------------------------------------------------------

def eastern_offset(utc: datetime) -> timedelta:
    """Hours behind world time (UTC) Greensboro is at that moment.

    Daylight saving runs from the 2nd Sunday of March at 2 AM
    to the 1st Sunday of November at 2 AM.
    """
    y = utc.year
    march1 = date(y, 3, 1)
    second_sun_march = march1 + timedelta(days=(6 - march1.weekday()) % 7 + 7)
    nov1 = date(y, 11, 1)
    first_sun_nov = nov1 + timedelta(days=(6 - nov1.weekday()) % 7)
    # 2 AM local = 7 AM UTC in March (still EST), 6 AM UTC in November (still EDT).
    dst_start = datetime(y, 3, second_sun_march.day, 7, tzinfo=timezone.utc)
    dst_end = datetime(y, 11, first_sun_nov.day, 6, tzinfo=timezone.utc)
    return timedelta(hours=-4) if dst_start <= utc < dst_end else timedelta(hours=-5)


def now_in_greensboro() -> datetime:
    utc = datetime.now(timezone.utc)
    return (utc + eastern_offset(utc)).replace(tzinfo=None)


def parse_ical_time(value: str, params: str):
    """Turn an iCal date/time into (date, "HH:MM" or "", is_all_day).

    Handles the three forms feeds use:
      20261109T193000   local time (with TZID=...)
      20261109T233000Z  world time (UTC), converted to Greensboro time
      20261109          all-day (VALUE=DATE)
    """
    value = value.strip()
    if "VALUE=DATE" in params.upper() and "T" not in value:
        return datetime.strptime(value[:8], "%Y%m%d").date(), "", True
    if value.endswith("Z"):
        utc = datetime.strptime(value[:15], "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)
        local = (utc + eastern_offset(utc)).replace(tzinfo=None)
    elif "T" in value:
        local = datetime.strptime(value[:15], "%Y%m%dT%H%M%S")
    else:
        return datetime.strptime(value[:8], "%Y%m%d").date(), "", True
    return local.date(), local.strftime("%H:%M"), False


# ---------------------------------------------------------------------------
# Reading an iCal file
# ---------------------------------------------------------------------------

def unescape(text: str) -> str:
    """iCal writes commas as "\\," and new lines as "\\n". Undo that."""
    return (
        text.replace("\\n", "\n").replace("\\N", "\n")
        .replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")
    )


def read_ical(text: str) -> list[dict]:
    """Split an iCal file into a list of raw events.

    Each raw event is a dict like {"SUMMARY": ("", "Percussion Ensemble"), ...}
    where the first part is the extra settings after ";" (e.g. TZID=...).
    """
    # Long lines are folded: a line starting with a space continues the one before.
    lines: list[str] = []
    for line in text.replace("\r\n", "\n").split("\n"):
        if line[:1] in (" ", "\t") and lines:
            lines[-1] += line[1:]
        else:
            lines.append(line)

    events = []
    current = None
    for line in lines:
        if line == "BEGIN:VEVENT":
            current = {}
        elif line == "END:VEVENT":
            if current is not None:
                events.append(current)
            current = None
        elif current is not None and ":" in line:
            head, value = line.split(":", 1)
            name, _, params = head.partition(";")
            current[name.upper()] = (params, value)
    return events


# ---------------------------------------------------------------------------
# Turning a raw event into the app's event shape
# ---------------------------------------------------------------------------

def clean_note(description: str) -> str:
    """Make the description short and readable."""
    text = description
    # The UNCG feeds tack on "Add to calendar / Google Calendar / ..." junk.
    text = re.split(r"Add to calendar", text, flags=re.I)[0]
    text = re.sub(r"<[^>]+>", " ", text)  # any leftover HTML tags
    text = re.sub(r"\s+", " ", text).strip(" @")
    if len(text) > 240:
        text = text[:240].rsplit(" ", 1)[0] + "..."
    return text


def find_cost(text: str) -> str:
    """Pull a price out of the description, if it's clearly written."""
    prices = re.findall(r"\$\s?(\d+(?:\.\d{2})?)", text)
    if prices:
        nums = sorted({float(p) for p in prices})
        fmt = lambda n: f"${n:g}"
        return fmt(nums[0]) if len(nums) == 1 else f"{fmt(nums[0])}-{fmt(nums[-1])}"
    free = r"\b(free admission|admission is free|free and open|free event|free of charge|free to attend|free to the public)\b"
    if re.search(free, text, re.I):
        return "Free"
    if re.search(r"\btickets?\b", text, re.I):
        return "Tickets, see link"
    return "?"


def find_age(text: str) -> str:
    """Pull an age limit out of the description, if it's clearly written."""
    # Only real ratings, because feeds glue words together ("PG-13Run Time").
    m = re.search(r"age rating:\s*(NC-17|PG-13|PG|G|R|TV-\w{1,2})", text, re.I)
    if m:
        return f"Rated {m.group(1)}"
    m = re.search(r"\b(?:ages?\s*)?(\d{1,2})\s*(?:\+|and (?:up|over|older))", text, re.I)
    if m and re.search(r"\bage", text, re.I):
        return f"{m.group(1)}+"
    if re.search(r"\ball ages\b", text, re.I):
        return "All ages"
    return "?"


def find_tag(title: str, categories: str) -> str:
    """Pick one of the app's tags (see TAGS in src/lib/theme.ts in the app)."""
    text = f"{categories} {title}".lower()
    rules = [
        ("music", r"music|concert|jazz|band|orchestra|choir|chorale|singer|ensemble|recital|symphon"),
        ("comedy", r"comedy|improv|stand-up"),
        ("theatre", r"theat|play\b|musical|dance|ballet|nutcracker|opera"),
        ("film", r"film|movie|screening|cinema"),
        ("festival", r"festival|fair\b|celebration"),
        ("sport", r"athletic|basketball|soccer|baseball|volleyball|tennis|game vs|spartans vs"),
        ("learn", r"lecture|talk|workshop|seminar|class|reading|panel|symposium|ceremony|commencement"),
        ("creative", r"art|exhibit|gallery|museum|showcase"),
        ("outdoors", r"garden|hike|outdoor|nature"),
    ]
    for tag, pattern in rules:
        if re.search(pattern, text):
            return tag
    return "explore"


def split_location(location: str, towns: list[str], default_area: str):
    """"Tew Recital Hall, 100 McIver St., Greensboro, North Carolina, ..." ->
    ("Tew Recital Hall, 100 McIver St.", "Greensboro")."""
    parts = [p.strip() for p in location.split(",") if p.strip()]
    area = default_area
    place_parts = []
    for p in parts:
        match = next((t for t in towns if t.lower() == p.lower()), None)
        if match:
            area = match
            break
        place_parts.append(p)
    return ", ".join(place_parts[:2]), area


def is_cancelled(raw: dict, title: str) -> bool:
    """True if the feed says the event is off."""
    status = raw.get("STATUS", ("", ""))[1].strip().upper()
    return status == "CANCELLED" or bool(re.match(r"\W*cancell?ed\b", title, re.I))


def to_app_event(raw: dict, source: dict, towns: list[str]):
    """Turn one raw iCal event into an app event. Returns None if it's unusable."""
    get = lambda key: unescape(raw.get(key, ("", ""))[1]).strip()

    title = get("SUMMARY")
    if not title or "DTSTART" not in raw:
        return None  # no name or no date: nothing we can show
    if is_cancelled(raw, title):
        return None  # called off: don't send anyone to it

    try:
        start_date, start_time, all_day = parse_ical_time(raw["DTSTART"][1], raw["DTSTART"][0])
        end_date, end_time = start_date, ""
        if "DTEND" in raw:
            end_date, end_time, _ = parse_ical_time(raw["DTEND"][1], raw["DTEND"][0])
            if all_day:
                end_date -= timedelta(days=1)  # all-day end dates point to the day after
    except ValueError:
        return None  # date we can't read

    description = get("DESCRIPTION")
    place, area = split_location(get("LOCATION"), towns, source["area"])

    # A stable id from the feed's own id, so plans you make in the app
    # still point at the same event after the next run.
    uid = get("UID") or f"{title}-{start_date}-{start_time}"
    uid_short = re.sub(r"[^a-z0-9]+", "-", uid.split("@")[0].lower()).strip("-")

    event = {
        "id": f"{source['key']}-{uid_short}",
        "title": title,
        "date": start_date.isoformat(),
        "start": start_time,
        "end": end_time if end_date == start_date else "",
        "place": place or "?",
        "area": area,
        "cost": find_cost(description),
        "age": find_age(description),
        "tag": find_tag(title, get("CATEGORIES")),
        "note": clean_note(description),
        "link": get("URL"),
        "from": source["key"],
    }
    if end_date > start_date:
        event["endDate"] = end_date.isoformat()
    return event


# ---------------------------------------------------------------------------
# Downloading
# ---------------------------------------------------------------------------

class SourceFailed(Exception):
    pass


def download(url: str) -> tuple[str, str]:
    """Returns (content type, text)."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.headers.get("Content-Type", ""), resp.read().decode("utf-8", errors="replace")


def collect_source(source: dict) -> list[dict]:
    """Download every page of one source. Raises SourceFailed if anything goes wrong.

    Sources with a "page" pattern are read page by page. Sources without one
    are a single calendar file.
    """
    towns = source.get("towns", [])
    events: list[dict] = []
    seen_ids: set[str] = set()
    for n in range(1, MAX_PAGES + 1):
        if n > 1 and not source.get("page"):
            break  # one file, no more pages
        url = source["first"] if n == 1 else source["page"].format(n=n)
        if n > 1:
            time.sleep(PAUSE)
        try:
            content_type, text = download(url)
        except Exception as err:  # no internet, timeout, site error...
            raise SourceFailed(f"page {n}: {err}") from err

        is_calendar = "BEGIN:VCALENDAR" in text[:500]
        if not is_calendar:
            if n == 1:
                raise SourceFailed(f"page 1 isn't a calendar (got {content_type or 'unknown'})")
            break  # past the last page, the site sends a normal web page

        new = 0
        for raw in read_ical(text):
            event = to_app_event(raw, source, towns)
            if event and event["id"] not in seen_ids:
                seen_ids.add(event["id"])
                events.append(event)
                new += 1
        if new == 0:
            break  # nothing new on this page, we've seen it all
    return events


# ---------------------------------------------------------------------------
# Duplicates, old events, merging
# ---------------------------------------------------------------------------

def same_key(event: dict) -> str:
    """Two events count as the same if name, date and start time match.
    Name is compared loosely: case and punctuation are ignored."""
    title = re.sub(r"[^a-z0-9]", "", event.get("title", "").lower())
    return f"{title}|{event.get('date', '')}|{event.get('start', '')}"


def in_window(event: dict, today: date) -> bool:
    last_day = event.get("endDate") or event["date"]
    return last_day >= today.isoformat() and event["date"] <= (today + timedelta(days=DAYS_AHEAD)).isoformat()


def merge(results: dict, previous: dict, today: date, sources: list[dict], stamp: str | None = None):
    """Combine this run's results with what we had before.

    results:  {source key: list of events, or None if that source failed}
    previous: the old events.json contents
    Returns (events, source status).

    Every event gets three extra fields:
      firstSeen    when the collector first found it
      lastChecked  the last run where its source still listed it
      status       "confirmed" (seen this run) or "unconfirmed" (its source
                   failed this run, so this is the copy from before)
    """
    old_events = previous.get("events", [])
    old_by_id = {e["id"]: e for e in old_events if "id" in e}
    old_status = previous.get("sources", {})
    stamp = stamp or now_in_greensboro().isoformat(timespec="seconds")

    chosen: dict[str, dict] = {}
    status = {}

    for source in sources:
        key = source["key"]
        fresh = results.get(key)
        before = old_status.get(key, {})
        had_old = any(e.get("from") == key for e in old_events)
        if fresh is None or (not fresh and had_old):
            # Failed, or suddenly empty: keep what we had from this source.
            events = [{**e, "status": "unconfirmed"} for e in old_events if e.get("from") == key]
            status[key] = {
                **before,
                "lastTry": stamp,
                "ok": False,
                "failsInARow": before.get("failsInARow", 0) + 1,
            }
        else:
            events = [
                {
                    **e,
                    "firstSeen": old_by_id.get(e["id"], {}).get("firstSeen", stamp),
                    "lastChecked": stamp,
                    "status": "confirmed",
                }
                for e in fresh
            ]
            status[key] = {"lastTry": stamp, "lastSuccess": stamp, "ok": True, "found": len(fresh), "failsInARow": 0}

        for e in events:
            if not in_window(e, today):
                continue  # already over, or too far ahead
            k = same_key(e)
            if k not in chosen:  # earlier sources win
                chosen[k] = e

    events = sorted(chosen.values(), key=lambda e: (e["date"], e.get("start") or "99:99", e["title"]))
    return events, status


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------

def read_json(path: Path, fallback):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return fallback


def save_safely(path: Path, data) -> None:
    """Write to a temporary file first, then swap it in all at once."""
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    json.loads(tmp.read_text(encoding="utf-8"))  # double-check it reads back
    os.replace(tmp, path)


def log_run(path: Path, entry: dict, keep: int = KEEP_RUNS) -> None:
    """Add this run to the top of run-log.json and drop the oldest past `keep`."""
    try:
        old = read_json(path, [])
    except json.JSONDecodeError:
        old = []
    if not isinstance(old, list):
        old = []
    save_safely(path, ([entry] + old)[:keep])


def warn(message: str) -> None:
    """Print a warning. On GitHub it also shows up as a yellow note on the run."""
    if os.environ.get("GITHUB_ACTIONS"):
        print(f"::warning::{message}")
    else:
        print(f"! {message}")


def main() -> int:
    sources = load_sources()

    try:
        previous = read_json(OUT_FILE, {})
    except json.JSONDecodeError:
        # The old file is broken. Keep a copy instead of silently replacing it.
        backup = OUT_FILE.with_suffix(".broken.json")
        OUT_FILE.replace(backup)
        warn(f"Old events file was unreadable. Saved a copy as {backup.name}")
        previous = {}

    results: dict = {}
    errors: dict = {}
    for i, source in enumerate(sources):
        if i:
            time.sleep(PAUSE)
        try:
            results[source["key"]] = collect_source(source)
            print(f"  {source['name']}: {len(results[source['key']])} events")
        except SourceFailed as err:
            results[source["key"]] = None
            errors[source["key"]] = str(err)
            warn(f"{source['name']} failed: {err}. Keeping its old events.")

    now = now_in_greensboro()
    stamp = now.isoformat(timespec="seconds")
    events, status = merge(results, previous, now.date(), sources, stamp)

    for key, found in results.items():
        if found == [] and not status[key]["ok"]:
            errors[key] = "found 0 events, kept the old ones"
            warn(f"{key} suddenly listed 0 events. Kept the old ones.")

    save_safely(OUT_FILE, {
        "note": "Written by collect.py every night. Don't edit by hand: change sources/ instead.",
        "updated": stamp,
        "sources": status,
        "events": events,
    })
    log_run(LOG_FILE, {
        "at": stamp,
        "saved": len(events),
        "sources": {
            key: {
                "ok": status[key]["ok"],
                "found": None if found is None else len(found),
                **({"error": errors[key]} if key in errors else {}),
            }
            for key, found in results.items()
        },
    })

    print(f"Saved {len(events)} upcoming events to {OUT_FILE.name}")
    for key, s in status.items():
        if s.get("failsInARow", 0) >= 2:
            warn(f"{key} has failed {s['failsInARow']} runs in a row. Check its link in sources/.")
    return 0 if all(s["ok"] for s in status.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
