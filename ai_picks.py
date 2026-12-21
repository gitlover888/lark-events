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

Cost: estimated $1-2 a week per city with the default model. Each run records its real
usage (searches and tokens) in picks.json.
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
FEATURED_PER_KIND_PER_DAY = 2  # variety rule: in the "Picks" view, at most this many of one kind per day
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

# What the AI searches for: kinds of EXPERIENCES, one focused search job each (the way the
# October list was made: each interest searched on its own, places and weekly schedules
# included, follow-up searches on good finds). A city file can replace these with
# "interests" of its own (that's how a person's taste plugs in).
INTERESTS = [
    "improv, acting classes, theatre, comedy shows and open mics",
    "martial arts: jiu jitsu and other open mats, free trial classes at gyms",
    "group fitness: run clubs, parkrun, group workouts, races and competitions",
    "games: poker nights and bar leagues, chess, mahjong, board game and role-playing nights, trivia",
    "music: DJ nights, beat battles, producer meetups, jam sessions, small live shows",
    "making things: pottery, woodworking, welding, sewing, painting and art classes, makerspace workshops",
    "cooking and baking classes, food festivals and tastings",
    "tech: AI and coding meetups, hackathons, startup events",
    "talks: science, brain, psychology and tech lectures at colleges, museums and libraries",
    "outdoors: group hikes, guided walks, paddling, stargazing, cleanups",
    "style and self-expression: thrift and vintage pop-ups, art markets, flash tattoo days",
    "content creation: creator meetups, studio days, photography walks",
    "meeting people: social clubs, language exchanges, volunteer events, things easy to go to alone",
    "festivals, markets, seasonal and one-night-only events",
]
TOWN_JOB = "anything fun happening in {town}: its event calendars, downtown, library, parks, colleges, breweries and venues"
MAX_SEARCHES = int(os.environ.get("LARK_AI_MAX_SEARCHES", "140"))  # hard budget per city per run
# Token budget too: the run stops starting new AI requests once either total is reached. A request
# already in flight can finish, so the most it can go over is one request (at most 8,000 tokens out,
# and input bounded by SEARCHES_PER_CALL searches).
MAX_INPUT_TOKENS = int(os.environ.get("LARK_AI_MAX_INPUT_TOKENS", "2000000"))
MAX_OUTPUT_TOKENS = int(os.environ.get("LARK_AI_MAX_OUTPUT_TOKENS", "150000"))
# Dollars per million tokens (platform.claude.com pricing, Dec 2026). Haiku 5.5 charges a higher
# rate for any single request whose prompt is over 100,000 tokens.
PRICES = {
    "claude-haiku-5-5": {"over": 100_000, "in": 0.10, "out": 0.50, "in_big": 0.50, "out_big": 2.50},
    "claude-sonnet-5-5": {"over": None, "in": 2.0, "out": 10.0},
}
SEARCH_PRICE = 10 / 1000  # dollars per web search


class BudgetUsed(Exception):
    pass


def request_cost(model: str, tokens_in: int, tokens_out: int, searches: int) -> float:
    p = PRICES.get(model)
    if not p:
        return float("nan")
    big = p.get("over") and tokens_in > p["over"]
    rate_in, rate_out = (p["in_big"], p["out_big"]) if big else (p["in"], p["out"])
    return tokens_in / 1e6 * rate_in + tokens_out / 1e6 * rate_out + searches * SEARCH_PRICE

PROMPT = """You are the research engine for Lark, an app that gets people off their phones and out doing
real things with other people.

Area: {city} and towns within about 45 minutes ({towns}).
Dates: {start} to {end}.
Your job this time: {job}

How to search (like a local friend who knows where to look):
- Search each kind of thing and each town separately, with specific words
  ("jiu jitsu open mat Greensboro", "pottery class High Point").
- Look up PLACES, not just event listings: gyms, studios, makerspaces, bars, breweries, coffee
  shops, libraries, colleges, parks and clubs. Then search each promising place's own schedule
  or calendar for these dates.
- When you find something good, do a follow-up search to confirm its date, time, price and age rules.
- Include weekly recurring things (open mats, run clubs, open mics, poker nights) with their weekday.
- Go past the obvious first results.

Rules:
- Only things a person can show up to and DO at a set time (or a show they attend). Skip
  "places that are open", restaurants or bars without a specific event, and pro or college
  sports games (watching a game isn't what Lark is for).
- Every event needs a link to the page that lists it with its date or weekday: the venue's or
  organizer's own site if possible. Never use eventbrite, facebook, instagram, ticketmaster,
  x.com, tiktok, meetup or nextdoor links.
- Skip anything online-only, private, members-only, or for a school's own students.
- Don't guess. If you're not sure of the date, leave it out.
- Variety beats volume: the two or three best of each kind, not ten of the same.

Reply with only a JSON array, no other text. Each item:
{{"title": "...", "date": "YYYY-MM-DD" or "", "endDate": "YYYY-MM-DD" if it runs several days else "",
  "weekday": "Tuesday" or "", "start": "19:00" or "", "end": "21:00" or "",
  "place": "venue name", "town": "town", "cost": "Free" / "$10" / "" if unknown, "url": "https://...",
  "why": "one short line on why it's fun",
  "tag": one of music, comedy, theatre, film, festival, sport, learn, creative, outdoors, explore,
  "kind": "2-3 words for what you actually do, like 'bjj open mat', 'pottery class', 'group run'",
  "doing": "join" if you take part, "watch" if you're in the audience,
  "beginner": true/false/null (true only if the page says beginners or all levels are welcome),
  "solo": true/false/null (true if it's normal to come alone: classes, open mics, run clubs, meetups),
  "trial": true/false/null (true if the page offers a free first class or trial),
  "ages": "18+" / "21+" / "all ages" / "" if not stated}}
"""

STOP = {"with", "from", "the", "and", "night", "nights", "event", "events", "live", "free", "weekly", "every",
        "this", "that", "your", "greensboro", "annual", "presents", "featuring", "party", "show", "club", "special"}
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december"]


# ---------------------------------------------------------------------------
# Asking the AI
# ---------------------------------------------------------------------------

USAGE = {"calls": 0, "searches": 0, "input_tokens": 0, "output_tokens": 0, "cost": 0.0}  # what this run used


def over_budget() -> str:
    if USAGE["searches"] >= MAX_SEARCHES:
        return f"search budget ({MAX_SEARCHES})"
    if USAGE["input_tokens"] >= MAX_INPUT_TOKENS:
        return f"input token budget ({MAX_INPUT_TOKENS:,})"
    if USAGE["output_tokens"] >= MAX_OUTPUT_TOKENS:
        return f"output token budget ({MAX_OUTPUT_TOKENS:,})"
    return ""


def call_ai(prompt: str, api_key: str, post=None, log: dict | None = None) -> str:
    """Send one prompt with web search turned on. Returns the AI's text reply.
    If `log` is given, every search query, result link and request's usage is recorded in it.
    `post` is swapped out in tests."""
    post = post or _post
    log = log if log is not None else {}
    log.setdefault("queries", [])
    log.setdefault("resultUrls", [])
    log.setdefault("requests", [])
    messages = [{"role": "user", "content": prompt}]
    for _ in range(4):  # long searches can pause; we just let them continue
        why = over_budget()
        if why:
            raise BudgetUsed(why)
        reply = post({
            "model": MODEL,
            "max_tokens": 8000,
            "messages": messages,
            "tools": [{"type": "web_search_20250305", "name": "web_search", "max_uses": SEARCHES_PER_CALL}],
        }, api_key)
        u = reply.get("usage") or {}
        t_in = (u.get("input_tokens") or 0) + (u.get("cache_creation_input_tokens") or 0) + (u.get("cache_read_input_tokens") or 0)
        t_out = u.get("output_tokens") or 0
        n_search = (u.get("server_tool_use") or {}).get("web_search_requests", 0) or 0
        cost = request_cost(MODEL, t_in, t_out, n_search)
        USAGE["calls"] += 1
        USAGE["input_tokens"] += t_in
        USAGE["output_tokens"] += t_out
        USAGE["searches"] += n_search
        USAGE["cost"] = round(USAGE["cost"] + cost, 4)
        log["requests"].append({
            "inputTokens": t_in, "outputTokens": t_out, "searches": n_search, "cost": round(cost, 4),
            # the split, so cost can be reconciled with Anthropic's own usage page
            "uncachedInput": u.get("input_tokens") or 0,
            "cacheWrite": u.get("cache_creation_input_tokens") or 0,
            "cacheRead": u.get("cache_read_input_tokens") or 0,
            "stopReason": reply.get("stop_reason", "")})
        log.setdefault("searchResults", [])
        for b in reply.get("content", []):
            if b.get("type") == "server_tool_use" and b.get("name") == "web_search":
                log["queries"].append((b.get("input") or {}).get("query", ""))
            if b.get("type") == "web_search_tool_result":
                c = b.get("content")
                if isinstance(c, list):
                    urls = [r.get("url", "") for r in c if isinstance(r, dict) and r.get("url")]
                    log["resultUrls"] += urls
                    log["searchResults"].append({"ok": True, "results": len(urls)})
                else:  # an error result: such searches aren't billed
                    log["searchResults"].append({"ok": False, "error": (c or {}).get("error_code", "unknown")})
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
    # Inline tags (bold, links, spans) don't split words: <b>Mo</b><b>nday</b> is "monday".
    html = re.sub(r"(?i)</?(b|i|em|strong|span|a|u|small|sup|sub|font|mark|abbr)\b[^>]*>", "", html)
    # Mark where each listing starts (a heading, list item, card or table row), so an event's
    # date is looked for inside its own listing, not the one next to it.
    html = re.sub(r"(?i)<(h[1-6]|li|article|tr|dt)\b", BREAK + r"<\1", html)
    text = unescape(re.sub(r"<[^>]+>", " ", html))
    return re.sub(r"[ \t\r\n\f\v]+", " ", text).lower()


BREAK = "\x1e"  # marks the start of a listing in page_text()


def _listing(text: str, spot: int) -> tuple[int, int]:
    """Start and end of the listing that holds `spot`. On pages with no structure
    (no headings, list items or cards) it's the whole page."""
    if BREAK not in text:
        return 0, len(text)
    start = text.rfind(BREAK, 0, spot + 1)
    end = text.find(BREAK, spot + 1)
    return (start if start >= 0 else 0), (end if end >= 0 else len(text))


def _words(title: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9']{4,}", title.lower()) if w not in STOP]


_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
DATE_MENTION = re.compile(
    r"(?<![a-z0-9])" + _MON + r"\s+(\d{1,2})(?:st|nd|rd|th)?(?![0-9])(?:,?\s+(\d{4}))?"   # December 23, 2026
    r"|(?<![0-9/])(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?(?![0-9/])"                      # 12/23 or 12/23/2026
    r"|(\d{4})-(\d{2})-(\d{2})")                                                      # 2026-12-23
TIME_MENTION = re.compile(r"(?<![0-9:])(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)|(?<![0-9:])([01]?\d|2[0-3]):([0-5]\d)(?![0-9])")
CANCELLED = re.compile(r"\b(cancel+ed|postponed|rescheduled|archived?|past event|event has ended|has passed)\b")
NEAR = 160          # characters: how close the words of an event's name must sit to count as one listing
DATE_REACH = 700    # how far from the name we look for its date
WEEKDAY_REACH = 2500  # weekly lists often have the weekday as a heading above many lines


def _mentions(text: str):
    """Every date written on the page: (position, month, day, year or None)."""
    out = []
    for m in DATE_MENTION.finditer(text):
        try:
            if m.group(1):
                month = [x[:3] for x in MONTHS].index(m.group(1)[:3]) + 1
                out.append((m.start(), month, int(m.group(2)), int(m.group(3)) if m.group(3) else None))
            elif m.group(4):
                year = m.group(6)
                year = int(year) + (2000 if len(year) == 2 else 0) if year else None
                out.append((m.start(), int(m.group(4)), int(m.group(5)), year))
            else:
                out.append((m.start(), int(m.group(8)), int(m.group(9)), int(m.group(7))))
        except (ValueError, TypeError):
            continue
    return [x for x in out if 1 <= x[1] <= 12 and 1 <= x[2] <= 31]


def _name_spots(text: str, words: list[str]) -> list[int]:
    """Places on the page where the event's name appears as one phrase: its words in
    order, close together. If the page words it in another order, a tight window is
    used instead. Words scattered across nearby listings don't count."""
    uniq = list(dict.fromkeys(words))
    need = len(uniq) if len(uniq) <= 2 else max(2, round(len(uniq) * 0.6))
    span = sum(len(w) + 3 for w in uniq) + 25

    def spots_where(ok):
        out = []
        for m in re.finditer(re.escape(uniq[0]) if need == len(uniq) else "|".join(map(re.escape, uniq)), text):
            if ok(m.start()):
                out.append(m.start())
            if len(out) > 60:
                break
        return out

    def in_order(p):
        pos, hits = p, 0
        for w in uniq:
            i = text.find(w, pos, p + span)
            if i >= 0:
                hits, pos = hits + 1, i + len(w)
        return hits >= need

    def close_by(p):
        chunk = text[max(0, p - span // 2): p + span // 2]
        return sum(1 for w in uniq if w in chunk) >= need

    return spots_where(in_order) or spots_where(close_by)


WEEKDAY_RE = re.compile(r"\b(" + "|".join(WEEKDAYS) + r")s?\b")


def _weekday_for(text: str, spot: int) -> str:
    """The weekday a listing belongs to: one written right with the name ("every Tuesday"),
    or else the nearest weekday heading above it."""
    right_after = re.search(r"\b(?:every|each)\s+(" + "|".join(WEEKDAYS) + r")", text[spot: spot + 60])
    if right_after:
        return right_after.group(1)
    above = list(WEEKDAY_RE.finditer(text[max(0, spot - WEEKDAY_REACH): spot]))
    return above[-1].group(1) if above else ""


def _minute(m) -> int:
    return int(m.group(5)) if m.group(4) is not None else int(m.group(2) or 0)


def _hour(m) -> int:
    if m.group(4) is not None:
        return int(m.group(4))
    h = int(m.group(1)) % 12
    return h + 12 if m.group(3).startswith("p") else h


def check_pick(pick: dict, today: date, get_page=None) -> str:
    """Returns "" if the pick holds up, otherwise the reason it doesn't.

    The name, date (or weekday) and start time have to belong to the SAME listing on the
    page: the date closest to where the name appears must be the pick's date (and year,
    if the page gives one). Words scattered around the page don't count."""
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
        last = when
        if pick.get("endDate"):
            try:
                last = date.fromisoformat(pick["endDate"][:10])
            except ValueError:
                return "bad end date"
        if last < today or when > today + timedelta(days=KEEP_DAYS):
            return "date isn't in the next three weeks"
    elif weekday not in WEEKDAYS:
        return "no date or weekday"
    try:
        text = page_text(get_page(url))
    except FetchError as err:
        return f"page didn't load ({err})"
    except Exception as err:
        return f"page didn't load ({str(err)[:80]})"

    words = _words(pick["title"]) or re.findall(r"[a-z0-9']{3,}", pick["title"].lower())
    spots = _name_spots(text, words)
    if not spots:
        return "event name isn't on the page"
    dates = _mentions(text) if when else []
    reasons = set()
    for spot in spots:
        lo, hi = _listing(text, spot)
        date_pos = spot
        if when:
            own = [d for d in dates if lo <= d[0] < hi and abs(d[0] - spot) <= DATE_REACH]
            if not own and lo > 0:
                # Short blocks right above the name are often its date badge: "DEC 24" then "Chess Club".
                back = lo
                for _ in range(3):
                    prev = max(text.rfind(BREAK, 0, back), 0)
                    if lo - prev > 80:
                        break
                    back = prev
                    if back == 0:
                        break
                own = [d for d in dates if back <= d[0] < lo]
            if not own:
                reasons.add("no date in the event's own listing")
                continue
            date_pos, month, day, year = min(own, key=lambda d: abs(d[0] - spot))
            ok_days = {(when.month, when.day, when.year)} | ({(last.month, last.day, last.year)} if last != when else set())
            if not any((month, day) == (m, d) and (not year or year == y) for m, d, y in ok_days):
                reasons.add("the date next to the event's name is a different date")
                continue
        else:
            line = text[max(lo, spot - 40): min(hi, spot + 120)]
            if re.search(r"(?<![a-z0-9])" + _MON + r"\s+\d{1,2}(?![0-9])", line):
                reasons.add("page shows one date, not a weekly event")
                continue
            if _weekday_for(text, spot) != weekday:
                reasons.add("weekday next to the event's name doesn't match")
                continue
        listing_end = (date_pos + 90) if when else spot + NEAR
        lead = text[max(lo, spot - 25): spot].split(".")[-1]  # "CANCELLED: Chess Club", but not the listing before
        listing = lead + text[spot: min(hi, max(listing_end, spot + 40))]
        if CANCELLED.search(listing):
            reasons.add("event is marked cancelled or postponed")
            continue
        want = _clock(pick.get("start", ""))
        if want:
            name_end = spot + sum(len(w) + 3 for w in words) + 10
            times = list(TIME_MENTION.finditer(text, max(lo, spot - 40), min(hi, name_end + 60)))
            if not times:
                pick["start"] = ""  # the page doesn't publish a time; don't keep one the AI guessed
                pick["end"] = ""
            elif not any((_hour(m), _minute(m)) == (int(want[:2]), int(want[3:])) for m in times):
                reasons.add("start time doesn't match the page")
                continue
        return ""
    for r in ("event is marked cancelled or postponed", "the date next to the event's name is a different date",
              "page shows one date, not a weekly event", "start time doesn't match the page",
              "weekday next to the event's name doesn't match", "no date in the event's own listing"):
        if r in reasons:
            return r
    return "event name isn't on the page"


# ---------------------------------------------------------------------------
# Turning picks into events (collect.py calls this every night)
# ---------------------------------------------------------------------------

def _clock(value: str) -> str:
    m = re.match(r"^(\d{1,2}):(\d{2})", (value or "").strip())
    return f"{int(m.group(1)):02d}:{m.group(2)}" if m and int(m.group(1)) < 24 and int(m.group(2)) < 60 else ""


def kind_of(pick: dict) -> str:
    """What you actually do there ("trivia", "bjj class"). Falls back to the title
    without the venue: "Trivia @ Chandler's" -> "trivia"."""
    kind = (pick.get("kind") or "").strip().lower()
    if not kind:
        kind = re.split(r"\s+(?:@|at|w/|with)\s+", pick.get("title", ""), maxsplit=1, flags=re.I)[0].lower()
        kind = re.sub(r"\b(night|nights|weekly|the|sunday funday|taproom)\b|[^a-z ]", " ", kind)
    return re.sub(r"\s+", " ", kind).strip()[:40] or "other"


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
        last_day = date.fromisoformat(p["endDate"][:10]) if p.get("endDate") else None
        for d in days:
            if d < today and not (last_day and last_day >= today):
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
                "kind": kind_of(p),
                "doing": p.get("doing") or "",
                # when the pick was actually checked against its page (not tonight's run)
                "lastChecked": p.get("checked") or picks_file.get("updated", ""),
            }
            for f in ("beginner", "solo", "trial"):
                if p.get(f) is True:
                    event[f] = True
            if p.get("ages"):
                event["age"] = p["ages"]
            if p.get("trial") is True and event["cost"] in ("", "?"):
                event["cost"] = "Free trial"
            if p.get("endDate"):
                event["endDate"] = p["endDate"]
            if p.get("failedChecks"):
                event["status"] = "unconfirmed"
            if weekly:
                event["weekly"] = True
                if d.strftime("%m-%d") in HOLIDAYS:
                    event["status"] = "unconfirmed"
                    event["note"] += " Holiday: may be off, check first."
            out.append(event)
    return varied(out)


def varied(events: list[dict]) -> list[dict]:
    """Variety rule for recommendations. Every pick stays in the feed (someone who loves
    trivia can still find every trivia night), but only the first few of each kind per day
    are marked "featured", and the app's Picks view shows featured ones.
    One-time events beat weekly ones."""
    counts: dict = {}
    for e in sorted(events, key=lambda e: (bool(e.get("weekly")),)):
        k = (e["date"], e.get("kind", ""))
        counts[k] = counts.get(k, 0) + 1
        e["featured"] = counts[k] <= FEATURED_PER_KIND_PER_DAY
    return sorted(events, key=lambda e: (e["date"], e.get("start") or "99:99", e["title"]))


PICK_FIELDS = ("pick", "featured", "kind", "beginner", "solo", "trial", "weekly")


def event_key(e: dict, with_time: bool = True) -> str:
    """Same name, day, place and start time = same event. Two trivia nights at different
    bars, or two pottery classes at 10am and 2pm, stay separate."""
    def norm(x, n):
        return re.sub(r"[^a-z0-9]", "", (x or "").lower())[:n]
    place = "" if (e.get("place") or "?") == "?" else norm(e["place"], 12)
    start = e.get("start", "") if with_time else "*"
    return f"{norm(e.get('title'), 40)}|{e.get('date', '')}|{place}|{start}"


def add_picks(events: list[dict], picks: list[dict], stamp: str, previous: list[dict] | None = None) -> list[dict]:
    """Mix picks into the nightly feed. If a calendar already has the same event, keep the
    calendar's version (it's more exact) and copy the pick's details onto it."""
    first_seen = {e.get("id"): e.get("firstSeen") for e in (previous or []) if e.get("firstSeen")}
    by_key = {event_key(e): e for e in events}
    no_time = {}
    for e in events:
        no_time.setdefault(event_key(e, with_time=False), e)
    out = list(events)
    for p in picks:
        k = event_key(p)
        twin = by_key.get(k) or (None if p.get("start") else no_time.get(event_key(p, with_time=False)))
        if twin:
            for f in PICK_FIELDS:
                if p.get(f) is not None and twin.get(f) is None:
                    twin[f] = p[f]
            if not twin.get("note"):
                twin["note"] = p.get("note", "")
            continue
        p = {**p, "firstSeen": first_seen.get(p["id"], stamp), "status": p.get("status", "confirmed")}
        out.append(p)
        by_key[k] = p
    return sorted(out, key=lambda e: (e["date"], e.get("start") or "99:99", e["title"]))


def recheck_picks(picks_file: dict, today: date, get_page=None) -> dict:
    """Every night, check each pick against its page again (one download per page).
    Picks that still hold up get today's date as "checked". Ones that don't are kept
    but marked, and their events show as unconfirmed. After 3 failed nights they're dropped."""
    cache: dict = {}
    base = get_page or (lambda url: fetch(url, accept="text/html,*/*")[2])

    def cached(url):
        if url not in cache:
            try:
                cache[url] = ("ok", base(url))
            except Exception as err:
                cache[url] = ("err", err)
        kind, value = cache[url]
        if kind == "err":
            raise value
        return value

    kept = []
    for p in picks_file.get("picks", []):
        if p.get("date") and (p.get("endDate") or p["date"])[:10] < today.isoformat():
            continue  # already over
        if p.get("date") and p.get("endDate"):
            kept.append(p)  # multi-day things (a light show) aren't re-checked by date
            continue
        reason = check_pick(p, today, cached)
        if not reason:
            p = {**p, "checked": today.isoformat(), "failedChecks": 0}
            p.pop("lastProblem", None)
        else:
            p = {**p, "failedChecks": p.get("failedChecks", 0) + 1, "lastProblem": reason}
            if p["failedChecks"] >= 3:
                continue
        kept.append(p)
    return {**picks_file, "picks": kept}


# ---------------------------------------------------------------------------
# The weekly search
# ---------------------------------------------------------------------------

def search_jobs(city: dict) -> list[str]:
    """The list of focused search jobs for one city: each interest, then each nearby town."""
    jobs = list(city.get("interests") or INTERESTS)
    towns = [city["name"].split(",")[0]] + list(city.get("towns", []))
    return jobs + [TOWN_JOB.format(town=t) for t in towns]


PICK_KEYS = ("title", "date", "endDate", "weekday", "start", "end", "place", "town", "cost", "url", "why",
             "tag", "kind", "doing", "beginner", "solo", "trial", "ages")


def find_picks(city: dict, today: date, api_key: str, post=None, get_page=None) -> dict:
    """Runs every search job. Returns the picks file, plus two side reports kept OUT of the feed:
    "research" (every job's exact search queries, result links, usage and cost) and
    "unverified" (every candidate that failed the page check, with all its details and the reason)."""
    found, kept, dropped, unverified, seen, research = 0, [], [], [], set(), []
    end = today + timedelta(days=LOOK_AHEAD_DAYS)
    towns = ", ".join(city.get("towns", [])) or "nearby towns"
    stopped = ""
    for job in search_jobs(city):
        stopped = over_budget()
        if stopped:
            warn(f"{city['name']}: {stopped} used up; skipping the rest this run.")
            break
        log = {"job": job}
        research.append(log)
        prompt = PROMPT.format(city=city["name"], towns=towns, start=today.isoformat(), end=end.isoformat(), job=job)
        try:
            picks = parse_picks(call_ai(prompt, api_key, post, log))
        except BudgetUsed as err:
            stopped = str(err)
            warn(f"{city['name']}: {stopped} used up mid-job; stopping.")
            break
        except Exception as err:
            log["error"] = str(err)[:300]
            warn(f"{city['name']}: AI search failed: {err}")
            continue
        log["candidates"] = len(picks)
        log["kept"] = 0
        for p in picks:
            found += 1
            k = re.sub(r"[^a-z0-9]", "", p["title"].lower()) + (p.get("date") or p.get("weekday") or "").lower()
            if k in seen:
                log["duplicates"] = log.get("duplicates", 0) + 1
                continue
            seen.add(k)
            details = {f: p.get(f, "") for f in PICK_KEYS}
            if (p.get("doing") or "").lower() == "watch" and re.search(r"\b(vs\.?|game|match)\b", p["title"], re.I):
                reason = "a game to watch"
            else:
                reason = check_pick(p, today, get_page)
                details["start"], details["end"] = p.get("start", ""), p.get("end", "")  # check may clear a guessed time
            if reason:
                dropped.append({"title": p["title"][:100], "url": p.get("url", "")[:200], "why": reason, "job": job[:40]})
                unverified.append({**details, "rejectedBecause": reason, "job": job})
            else:
                log["kept"] += 1
                kept.append(details | {"checked": today.isoformat(), "job": job[:40]})
    places = sorted({(p.get("place") or "").strip() for p in kept} - {""})
    kinds = sorted({kind_of(p) for p in kept})
    return {"note": "Written by ai_picks.py. Every pick was checked against its own page.",
            "updated": today.isoformat(), "model": MODEL, "usage": dict(USAGE), "stoppedBy": stopped,
            "jobs": len(research), "found": found, "kept": len(kept), "kinds": len(kinds),
            "picks": kept, "dropped": dropped,
            "research": {"model": MODEL, "date": today.isoformat(), "usage": dict(USAGE), "stoppedBy": stopped,
                         "budgets": {"searches": MAX_SEARCHES, "inputTokens": MAX_INPUT_TOKENS,
                                     "outputTokens": MAX_OUTPUT_TOKENS},
                         "keptKinds": kinds, "keptPlaces": places, "jobs": research},
            "unverified": unverified}


def merge_pick_lists(old: list[dict], new: list[dict], today: date) -> list[dict]:
    """A new weekly search ADDS to the picks we already have: still-upcoming old picks stay
    (the nightly re-check retires them when their page stops backing them up). If the same
    event is in both, the new copy wins."""
    def key(p):
        return "|".join(re.sub(r"[^a-z0-9]", "", (p.get(f) or "").lower())[:30]
                        for f in ("title", "date", "weekday", "place"))
    out, seen = [], set()
    for p in new + old:
        last = (p.get("endDate") or p.get("date") or "")[:10]
        if last and last < today.isoformat():
            continue
        if key(p) in seen:
            continue
        seen.add(key(p))
        out.append(p)
    return out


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
        research, unverified = result.pop("research"), result.pop("unverified")
        stamp = today.isoformat()
        save_safely(folder / "ai-research-log.json", research)
        save_safely(folder / "ai-unverified.json", {
            "note": "Candidates the AI found that did NOT pass the page check. Not in the feed. For review only.",
            "date": stamp, "model": MODEL, "count": len(unverified), "candidates": unverified})
        result["newThisRun"] = result["kept"]
        result["picks"] = merge_pick_lists(old.get("picks", []), result["picks"], today)
        save_safely(folder / "picks.json", result)
        print(f"{city['name']}: AI found {result['found']}, {result['kept']} held up against their pages, "
              f"{result['kinds']} different kinds of things. Used {USAGE['searches']} web searches, "
              f"{USAGE['input_tokens']:,} tokens in, {USAGE['output_tokens']:,} out, about ${USAGE['cost']:.2f}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
