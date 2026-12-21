"""
AI picks: the "friend who knows the town" part of Lark.

Once a week, for each city, an AI searches the web for the most fun things
happening over the next two weeks (open mics, run clubs, trivia, live music,
free events, beginner classes, holiday stuff...), the way the October list
was made. Then the engine checks every single pick against its own web page:

  - the page has to load (and allow bots),
  - it can't be a site Lark never collects from (Eventbrite, Facebook...),
  - the event's name has to be on the page,
  - the date (or, for weekly things, the weekday) has to be on the page,
  - the date has to be in the next three weeks.

Anything the page doesn't back up is thrown out. That's what stops made-up
or old events. Kept picks go in data/<city>/picks.json, and collect.py adds
them to the feed marked as picks.

Needs an ANTHROPIC_API_KEY secret on GitHub. Without one it does nothing.
Runs every night but only searches when the picks are a week old
(use --force to search now).

Cost: roughly $1-2 a week per city with the default model.
"""

import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from html import unescape

from common import DATA_DIR, FetchError, fetch, load_cities, local_now, read_json, save_safely, warn
from formats import banned

API_URL = "https://api.anthropic.com/v1/messages"
MODEL = os.environ.get("LARK_AI_MODEL", "claude-haiku-5-5")
SEARCHES_PER_CALL = 6
REFRESH_DAYS = 6          # search again once the picks are this old
LOOK_AHEAD_DAYS = 14      # what the AI is asked about
KEEP_DAYS = 21            # a dated pick further out than this is dropped
WEEKLY_SHOW_DAYS = 14     # weekly picks are shown this far ahead
HOLIDAYS = {"01-01", "07-04", "12-24", "12-25", "12-31"}  # weekly things are often off on these
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

# Each AI call covers two of these. They're written for any town, anywhere.
THEMES = [
    "the most fun, unusual or memorable things to do",
    "free events: festivals, concerts, markets, library, museum and park events",
    "open mics, comedy shows, improv, trivia nights, karaoke, music bingo",
    "live music at bars, breweries, coffee shops and small venues",
    "beginner classes and workshops anyone can drop into: pottery, cooking, dance, art, free trial classes",
    "weekly social things: run clubs, game nights, book clubs, meetups, pickup sports",
    "outdoor events: group hikes, bike rides, nature walks, outdoor festivals",
    "seasonal and holiday events, special one-night events, New Year's and other celebrations",
    "nightlife: DJ nights, dance parties, themed bar nights",
    "all-ages and family events, theatre, film screenings",
]

PROMPT = """You are helping Lark, an app that gets people off their phones and out doing things.

Find real events in or near {city} between {start} and {end} for this theme:
{themes}

Rules:
- Only things a person can show up to at a set time: no "places that are open", no restaurants or bars without a specific event.
- Every event needs a link to a real page that lists it with its date or weekday. Prefer the venue's or organizer's own site. Never use eventbrite, facebook, instagram, ticketmaster, x.com, tiktok, meetup or nextdoor links.
- Weekly events are fine (trivia every Tuesday): give the weekday instead of a date.
- Skip anything online-only, private, members-only, or for a school's own students.
- Don't guess. If you're not sure of the date, leave the event out.

Reply with only a JSON array, no other text. Each item:
{{"title": "...", "date": "YYYY-MM-DD" or "", "weekday": "Tuesday" or "", "start": "19:00" or "", "end": "21:00" or "",
  "place": "venue name", "town": "town", "cost": "Free" / "$10" / "" if unknown, "url": "https://...",
  "why": "one short line on why it's fun", "tag": one of music, comedy, theatre, film, festival, sport, learn, creative, outdoors, explore}}
"""

STOP = {"with", "from", "the", "and", "night", "nights", "event", "events", "live", "free", "weekly", "every",
        "this", "that", "your", "greensboro", "annual", "presents", "featuring", "party", "show", "club", "special"}
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december"]


# ---------------------------------------------------------------------------
# Asking the AI
# ---------------------------------------------------------------------------

def call_ai(prompt: str, api_key: str, post=None) -> str:
    """Send one prompt with web search turned on. Returns the AI's text reply.
    `post` is swapped out in tests."""
    post = post or _post
    messages = [{"role": "user", "content": prompt}]
    for _ in range(4):  # long searches can pause; we just let them continue
        reply = post({
            "model": MODEL,
            "max_tokens": 8000,
            "messages": messages,
            "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": SEARCHES_PER_CALL}],
        }, api_key)
        if reply.get("stop_reason") == "pause_turn":
            messages = messages[:1] + [{"role": "assistant", "content": reply["content"]}]
            continue
        return "\n".join(b.get("text", "") for b in reply.get("content", []) if b.get("type") == "text")
    return ""


def _post(body: dict, api_key: str) -> dict:
    req = urllib.request.Request(API_URL, data=json.dumps(body).encode(), headers={
        "x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=300) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as err:
        raise RuntimeError(f"AI request failed: HTTP {err.code} {err.read()[:300]!r}") from err


def parse_picks(text: str) -> list[dict]:
    """Pull the JSON list out of the AI's reply, even if it wrapped it in ``` or added words."""
    m = re.search(r"```(?:json)?\s*(\[.*?\])\s*```", text, re.S)
    raw = m.group(1) if m else text[text.find("["): text.rfind("]") + 1] if "[" in text else ""
    try:
        items = json.loads(raw)
    except json.JSONDecodeError:
        return []
    return [i for i in items if isinstance(i, dict) and i.get("title") and i.get("url")]


# ---------------------------------------------------------------------------
# Checking a pick against its page
# ---------------------------------------------------------------------------

def page_text(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", html)
    text = unescape(re.sub(r"<[^>]+>", " ", html))
    return re.sub(r"\s+", " ", text).lower()


def _words(title: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9']{4,}", title.lower()) if w not in STOP]


def _date_forms(d: date) -> list[str]:
    month = MONTHS[d.month - 1]
    day = str(d.day)
    return [f"{month} {day}", f"{month[:3]} {day}", f"{month[:3]}. {day}", f"{day} {month}",
            f"{d.month}/{d.day}", f"{d.month:02d}/{d.day:02d}", d.isoformat()]


def check_pick(pick: dict, today: date, get_page=None) -> str:
    """Returns "" if the pick holds up, otherwise the reason it doesn't."""
    get_page = get_page or (lambda url: fetch(url, accept="text/html,*/*")[2])
    url = (pick.get("url") or "").strip()
    if not re.match(r"https?://", url):
        return "no link"
    if banned(url):
        return "a site Lark doesn't collect from"
    weekday = (pick.get("weekday") or "").strip().lower().rstrip("s")
    when = None
    if pick.get("date"):
        try:
            when = date.fromisoformat(pick["date"][:10])
        except ValueError:
            return "bad date"
        if not today <= when <= today + timedelta(days=KEEP_DAYS):
            return "date isn't in the next three weeks"
    elif weekday not in WEEKDAYS:
        return "no date or weekday"
    try:
        text = page_text(get_page(url))
    except FetchError as err:
        return f"page didn't load ({err})"
    except Exception as err:
        return f"page didn't load ({str(err)[:80]})"
    words = _words(pick["title"])
    if words:
        found = sum(1 for w in words if w in text)
        if found < max(1, (len(words) + 1) // 2):
            return "event name isn't on the page"
    if when:
        if not any(re.search(r"(?<![0-9a-z])" + re.escape(f) + r"(?![0-9])", text) for f in _date_forms(when)):
            return "date isn't on the page"
    elif weekday not in text:
        return "weekday isn't on the page"
    return ""


# ---------------------------------------------------------------------------
# Turning picks into events (collect.py calls this every night)
# ---------------------------------------------------------------------------

def _clock(value: str) -> str:
    m = re.match(r"^(\d{1,2}):(\d{2})", (value or "").strip())
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m and int(m.group(1)) < 24 else ""


def pick_events(picks_file: dict, today: date) -> list[dict]:
    """Every kept pick as app events: dated picks once, weekly picks on each
    matching day for the next two weeks. All are marked "pick": true."""
    from common import find_cost, find_tag, short_id
    updated = (picks_file.get("updated") or "")[:10]
    if updated and date.fromisoformat(updated) < today - timedelta(days=KEEP_DAYS):
        return []  # picks are too old to trust (AI step stopped running)
    out = []
    for p in picks_file.get("picks", []):
        title = re.sub(r"\s+", " ", p.get("title", "")).strip()[:160]
        days = []
        if p.get("date"):
            days = [date.fromisoformat(p["date"][:10])]
        else:
            wd = (p.get("weekday") or "").lower().rstrip("s")
            if wd in WEEKDAYS:
                days = [today + timedelta(days=i) for i in range(WEEKLY_SHOW_DAYS)
                        if (today + timedelta(days=i)).weekday() == WEEKDAYS.index(wd)]
        for d in days:
            if d < today:
                continue
            weekly = not p.get("date")
            note = p.get("why", "")
            if weekly:
                note = (note + " " if note else "") + f"Every {p['weekday'].title().rstrip('s')}."
            event = {
                "id": "pick-" + short_id(title, d.isoformat(), p.get("start", "")),
                "title": title,
                "date": d.isoformat(),
                "start": _clock(p.get("start", "")),
                "end": _clock(p.get("end", "")),
                "place": (p.get("place") or "?")[:120],
                "area": p.get("town", ""),
                "cost": p.get("cost") or find_cost(f"{title} {note}"),
                "age": "?",
                "tag": p.get("tag") or find_tag(title, note),
                "note": note,
                "link": p["url"],
                "from": "ai-picks",
                "pick": True,
            }
            if p.get("endDate"):
                event["endDate"] = p["endDate"]
            if weekly:
                event["weekly"] = True
                if d.strftime("%m-%d") in HOLIDAYS:
                    event["status"] = "unconfirmed"
                    event["note"] += " Holiday: may be off, check first."
            out.append(event)
    return out


def add_picks(events: list[dict], picks: list[dict], stamp: str) -> list[dict]:
    """Mix picks into the nightly feed. If a calendar already has the same event,
    keep the calendar's version (it's more exact) and just mark it a pick."""
    def key(e):
        return re.sub(r"[^a-z0-9]", "", e.get("title", "").lower())[:24] + "|" + e.get("date", "")
    by_key = {key(e): e for e in events}
    out = list(events)
    for p in picks:
        k = key(p)
        if k in by_key:
            by_key[k]["pick"] = True
            continue
        p = {"firstSeen": stamp, "lastChecked": stamp, "status": "confirmed", **p}
        out.append(p)
        by_key[k] = p
    return sorted(out, key=lambda e: (e["date"], e.get("start") or "99:99", e["title"]))


# ---------------------------------------------------------------------------
# The weekly search
# ---------------------------------------------------------------------------

def find_picks(city: dict, today: date, api_key: str, post=None, get_page=None) -> dict:
    found, kept, dropped, seen = 0, [], [], set()
    end = today + timedelta(days=LOOK_AHEAD_DAYS)
    for i in range(0, len(THEMES), 2):
        prompt = PROMPT.format(city=city["name"], start=today.isoformat(), end=end.isoformat(),
                               themes="\n".join(f"- {t}" for t in THEMES[i:i + 2]))
        try:
            picks = parse_picks(call_ai(prompt, api_key, post))
        except Exception as err:
            warn(f"{city['name']}: AI search failed: {err}")
            continue
        for p in picks:
            found += 1
            k = re.sub(r"[^a-z0-9]", "", p["title"].lower()) + (p.get("date") or p.get("weekday") or "").lower()
            if k in seen:
                continue
            seen.add(k)
            reason = check_pick(p, today, get_page)
            if reason:
                dropped.append({"title": p["title"][:100], "url": p.get("url", "")[:200], "why": reason})
            else:
                kept.append({f: p.get(f, "") for f in
                             ("title", "date", "weekday", "start", "end", "place", "town", "cost", "url", "why", "tag")})
    return {"note": "Written by ai_picks.py once a week. Every pick was checked against its own page.",
            "updated": today.isoformat(), "model": MODEL, "found": found, "kept": len(kept),
            "picks": kept, "dropped": dropped}


def main() -> int:
    force = "--force" in sys.argv
    api_key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        print("No ANTHROPIC_API_KEY set, so no AI picks this run.")
        return 0
    from zoneinfo import ZoneInfo
    for city in load_cities():
        folder = DATA_DIR / city["slug"]
        old = read_json(folder / "picks.json", {})
        today = local_now(ZoneInfo(city.get("timezone") or "America/New_York")).date()
        last = old.get("updated", "")
        if not force and last and date.fromisoformat(last[:10]) > today - timedelta(days=REFRESH_DAYS):
            print(f"{city['name']}: picks are from {last}, next search in a few days.")
            continue
        result = find_picks(city, today, api_key)
        if result["kept"] == 0 and old.get("picks"):
            warn(f"{city['name']}: AI search kept 0 picks; keeping last week's.")
            continue
        save_safely(folder / "picks.json", result)
        print(f"{city['name']}: AI found {result['found']}, {result['kept']} held up against their pages.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
