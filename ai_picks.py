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
import urllib.parse
import urllib.request
from datetime import date, timedelta
from html import unescape

from common import DATA_DIR, FetchError, fetch, load_cities, local_now, read_json, save_safely, warn
import evidence
from formats import banned

API_URL = "https://api.anthropic.com/v1/messages"
MODEL = os.environ.get("LARK_AI_MODEL", "claude-haiku-5-5")
SEARCHES_PER_CALL = 6
REFRESH_DAYS = 6          # search again once the picks are this old
LOOK_AHEAD_DAYS = 14      # what the AI is asked about
KEEP_DAYS = 21            # a dated pick further out than this is dropped
WEEKLY_SHOW_DAYS = 14     # weekly picks are shown this far ahead
VERIFIER_VERSION = "2026-12-21-records"  # bump when the page check changes; recorded with every run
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


def _words(title: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9']{4,}", title.lower()) if w not in STOP]


_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
DATE_MENTION = re.compile(
    r"(?<![a-z0-9])" + _MON + r"\s+(\d{1,2})(?:st|nd|rd|th)?(?![0-9])(?:,?\s+(\d{4}))?"   # December 23, 2026
    r"|(?<![0-9/])(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?(?![0-9/])"                      # 12/23 or 12/23/2026
    r"|(\d{4})-(\d{2})-(\d{2})"                                                      # 2026-12-23
    r"|(?<![0-9])(\d{1,2})(?:st|nd|rd|th)?\s+" + _MON.replace("(jan", "(?P<m2>jan") + r"(?![a-z])(?:,?\s+(\d{4}))?")  # 23 Dec 2026
TIME_MENTION = re.compile(r"(?<![0-9:])(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)|(?<![0-9:])([01]?\d|2[0-3]):([0-5]\d)(?![0-9])")
CANCELLED = re.compile(r"\b(cancel+ed|postponed|rescheduled)\b")
OVER = re.compile(r"\b(archived?|past event|event has ended|has passed)\b")  # only for one-time events
CLOSED = re.compile(r"\bclosed\b")
DATE_REACH = 700    # how far from the name we look for its date
WEEKDAY_REACH = 2500  # weekly lists often have the weekday as a heading above many lines
DETAIL_REACH = 1500  # on a page about this one event, its date can be further down ("Date and time")
ORDINAL = {"first": 1, "1st": 1, "second": 2, "2nd": 2, "third": 3, "3rd": 3, "fourth": 4, "4th": 4, "last": -1}
MONTHLY = re.compile(r"\b(first|1st|second|2nd|third|3rd|fourth|4th|last)\s+(" + "|".join(WEEKDAYS) +
                     r")s?\s+(?:of\s+)?(?:the|each|every)\s+month")
# Words too common to tell one place from another.
GENERIC_PLACE = {"brewing", "brewery", "company", "park", "library", "branch", "center", "centre", "club", "gallery",
                 "studio", "theatre", "theater", "school", "public", "county", "coffee", "house", "taphouse", "market",
                 "street", "road", "greensboro", "winston", "salem", "high", "point", "burlington", "jamestown", "north",
                 "carolina", "downtown", "lifelong", "learning", "community", "recreation", "arts", "visual", "bar",
                 "grill", "lounge", "shop", "bottle", "beer", "suite", "drive", "avenue", "family", "music", "events"}


def _place_words(place: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9']{3,}", (place or "").lower().split("(")[0])
            if w not in GENERIC_PLACE and w not in STOP and len(w) >= 4]


def clean_title(pick: dict) -> list[str]:
    """The words that name the EVENT itself. The AI often glues on the venue or organizer
    ("Open mat, Institute of Human Combat", "Trivia @ Chandler's") or extra notes in
    brackets ("Yokai Run Club (with Buffalo Creek Run Club)"); those aren't how the page
    names the event, so they're left out of the name match (the venue is checked separately)."""
    title = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", pick.get("title", ""))
    place = pick.get("place") or ""
    parts = re.split(r"\s+(?:@|at|w/|with)\s+|,\s+|\s+[-–:|]\s+", title, flags=re.I)
    pw = set(_place_words(place))
    kept_parts = [x for x in parts if not (pw and set(_words(x)) and set(_words(x)) <= pw | GENERIC_PLACE)]
    words = _words(" ".join(kept_parts) or title)
    words = [w for w in words if w not in pw] or words
    return words or re.findall(r"[a-z0-9']{3,}", title.lower())


def _name_spots(text: str, words: list[str]) -> list[int]:
    """Places on the page where the event's name appears as one phrase: its words in
    order, close together. If the page words it in another order, a tight window is
    used instead. Words scattered across nearby listings don't count."""
    uniq = list(dict.fromkeys(words))
    if not uniq:
        return []
    need = len(uniq) if len(uniq) <= 2 else max(2, round(len(uniq) * 0.6))
    span = sum(len(w) + 3 for w in uniq) + 25

    def spots_where(ok):
        out = []
        for m in re.finditer(re.escape(uniq[0]) if need == len(uniq) else "|".join(map(re.escape, uniq)), text):
            if ok(m.start()):
                out.append(m.start())
            if len(out) > 80:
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


def _phrase_end(text: str, spot: int, words: list[str]) -> int:
    """Where the event's name, found at `spot`, ends: after the last of its words close by."""
    end, pos = spot + len(words[0]), spot
    span = sum(len(w) + 3 for w in words) + 25
    for w in dict.fromkeys(words):
        i = text.find(w, pos, spot + span)
        if i >= 0:
            pos = end = max(end, i + len(w))
    return end


def _host_is_place(url: str, place: str) -> bool:
    """True when the page is the venue's own site (fiddlinfish.com for Fiddlin' Fish)."""
    host = re.sub(r"[^a-z0-9]", "", urllib.parse.urlsplit(url).hostname or "")
    words = _place_words(place)
    return bool(words) and all(w.replace("'", "")[:6] in host for w in words[:2])


WEEKDAY_RE = re.compile(r"\b(" + "|".join(WEEKDAYS) + r")s?\b")
ABBR = {"mon": "monday", "tue": "tuesday", "tues": "tuesday", "wed": "wednesday", "thu": "thursday", "thur": "thursday",
        "thurs": "thursday", "fri": "friday", "sat": "saturday", "sun": "sunday"}
# "Wed 23 Dec", "Sat, Jan 3": a short weekday counts only right next to a date.
WEEKDAY_SHORT = re.compile(r"\b(" + "|".join(sorted(ABBR, key=len, reverse=True)) + r")\.?,?\s+(?=\d|" + _MON + r"\s*\d)")


def weekdays_in(text: str) -> set[str]:
    return {m.group(1) for m in WEEKDAY_RE.finditer(text)} | {ABBR[m.group(1)] for m in WEEKDAY_SHORT.finditer(text)}


def _weekday_for(text: str, spot: int, name_len: int, own_len: int | None = None) -> str:
    """The weekday a listing belongs to: one in the event's own name ("The Saturday
    Roasters"), one written with it ("every Tuesday", "Run club: Saturdays 8 am"), or else
    the nearest weekday heading above it."""
    def within_listing(a, b):  # never read across into the next listing or heading
        chunk = text[a:b]
        cut = chunk.find(BREAK)
        return chunk if cut < 0 else chunk[:cut]
    own = WEEKDAY_RE.search(within_listing(spot, spot + (own_len or name_len)))
    if own:
        return own.group(1)
    after = within_listing(spot + name_len, spot + name_len + 30)
    # "The Saturday Roasters: Saturdays 8 am" yes; a schedule grid's next row ("open mat saturday 9am") no.
    same_line = re.match(r" *[:\-–|,] *(?:every|each|on)?\s*(" + "|".join(WEEKDAYS) + r")s?\b", after)
    if same_line:
        return same_line.group(1)
    every = re.search(r"\b(?:every|each)\s+(" + "|".join(WEEKDAYS) + r")", within_listing(spot, spot + name_len + 80))
    if every:
        return every.group(1)
    above = list(WEEKDAY_RE.finditer(text[max(0, spot - WEEKDAY_REACH): spot]))
    return above[-1].group(1) if above else ""


def _minute(m) -> int:
    return int(m.group(5)) if m.group(4) is not None else int(m.group(2) or 0)


def _hour(m) -> int:
    if m.group(4) is not None:
        return int(m.group(4))
    h = int(m.group(1)) % 12
    return h + 12 if m.group(3).startswith("p") else h


TIME_RANGE = re.compile(r"(?<![0-9:])(\d{1,2})(?::(\d{2}))?\s*(?:-|–|—|to)\s*(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)")


def _times(window: str) -> set[tuple[int, int]]:
    """Every start time written in a bit of text, as (hour, minute). In a range like
    "1:30 - 3:30 pm" the first time takes the second one's am/pm."""
    out = {(_hour(m), _minute(m)) for m in TIME_MENTION.finditer(window)}
    for m in TIME_RANGE.finditer(window):
        h = int(m.group(1)) % 12 + (12 if m.group(5).startswith("p") else 0)
        if m.group(5).startswith("p") and int(m.group(1)) > int(m.group(3)) and int(m.group(3)) != 12:
            h -= 12  # "11 - 1 pm" starts in the morning
        out.add((h, int(m.group(2) or 0)))
    return out


def _nth_weekday(d: date) -> tuple[int, bool]:
    """(which occurrence of its weekday in the month, is it the last one)."""
    return (d.day - 1) // 7 + 1, (d + timedelta(days=7)).month != d.month


def _page_title(html: str) -> str:
    bits = re.findall(r"(?is)<title[^>]*>(.*?)</title>|<h1[^>]*>(.*?)</h1>|property=[\"']og:title[\"'][^>]*content=[\"']([^\"']+)", html)
    return " ".join(x for b in bits for x in b).lower()


def _home_state(pick: dict, area: dict | None) -> str:
    """The state the city is in ("nc"), from the city file, or the pick's own town/place."""
    if area and area.get("state"):
        return evidence.state_code(area["state"])
    for f in ("town", "place"):
        m = re.search(r",\s*([A-Za-z]{2})\b\s*$", pick.get(f) or "")
        if m and evidence.state_code(m.group(1)):
            return m.group(1).lower()
    return ""


def area_of(city: dict) -> dict:
    m = re.search(r",\s*([A-Za-z .]+)$", city.get("name", ""))
    return {"state": evidence.state_code(m.group(1)) if m else "", "towns": [city.get("name", "").split(",")[0]] + list(city.get("towns", []))}


def check_pick(pick: dict, today: date, get_page=None, area: dict | None = None) -> str:
    """Returns "" if the pick holds up, otherwise the reason it doesn't.

    Every fact has to come from the event's OWN record on the page (see evidence.py):
    structured event data first, then the card, list item, table row or heading section
    that holds its name, plus a date-or-weekday group heading above it. A start time, end
    date, price or age that record doesn't show is removed from the pick rather than kept
    as a guess (the pick is changed in place; removed fields are in pick["unsupported"])."""
    get_page = get_page or (lambda url: fetch(url, accept="text/html,*/*")[2])
    url = (pick.get("url") or "").strip()
    if not re.match(r"https?://", url):
        return "no link"
    if banned(url):
        return "a site Lark doesn't collect from"
    weekday = (pick.get("weekday") or "").strip().lower().rstrip("s")
    when = last = None
    if pick.get("date"):
        try:
            when = last = date.fromisoformat(pick["date"][:10])
            if pick.get("endDate"):
                last = date.fromisoformat(pick["endDate"][:10])
        except ValueError:
            return "bad date"
        if last < today or when > today + timedelta(days=KEEP_DAYS):
            return "date isn't in the next three weeks"
    elif weekday not in WEEKDAYS:
        return "no date or weekday"
    try:
        html = get_page(url)
    except FetchError as err:
        return f"page didn't load ({err})"
    except Exception as err:
        return f"page didn't load ({str(err)[:80]})"
    doc = evidence.Doc(html)
    title = _page_title(html)
    home = _home_state(pick, area)
    host_is_place = _host_is_place(url, pick.get("place", ""))

    if when:
        verdict = _check_structured(pick, doc, when, last, home, host_is_place, today)
        if verdict is not None:
            return verdict
    first_reason, best = "", None
    for words in _name_options(pick, host_is_place):
        trial = dict(pick)
        reason = _check_with_name(trial, words, doc, title, url, host_is_place, when, last, weekday, today, home)
        if reason:
            first_reason = first_reason or reason
            continue
        if best is None or len(trial.get("unsupported") or []) < len(best.get("unsupported") or []):
            best = trial  # the way of naming it whose record backs up the most details
        if not trial.get("unsupported"):
            break
    if best is None:
        return first_reason
    pick.clear()
    pick.update(best)
    return ""


def _name_options(pick: dict, host_is_place: bool) -> list[list[str]]:
    """Ways the page might name the event, best first: the AI's title without the venue;
    on the venue's own site, the kind of thing ("trivia night"); and when the title
    contains the place, the place itself ("Piedmont Trail" for a hike named after it)."""
    options = [clean_title(pick)]
    # "Saturday No-Gi Open Mat" on a schedule grouped by day: there the weekday is the group, not the name
    wd = (pick.get("weekday") or "").strip().lower().rstrip("s")
    no_day = [w for w in options[0] if w.rstrip("s") != wd]
    if wd and no_day and no_day != options[0]:
        options.append(no_day)
    host = re.sub(r"[^a-z0-9]", "", urllib.parse.urlsplit(pick.get("url") or "").hostname or "")
    no_org = [w for w in options[0] if w.replace("'", "") not in host]  # "Fleet Feet Rock Runners" on fleetfeet.com
    if no_org and no_org != options[0]:
        options.append(no_org)
    if host_is_place and pick.get("kind"):
        options.append(_words(pick["kind"]))
    pw = _place_words(pick.get("place", ""))
    if pw and all(w in pick.get("title", "").lower() for w in pw):
        options.append(pw)
    out = []
    for o in options:
        if o and o not in out:
            out.append(o)
    return out


def _ages_shown(ages: str, text: str) -> bool:
    """An age rule the AI claims ("18+", "ages 8-12", "all ages") has to be written on the page."""
    ages = (ages or "").strip().lower()
    if not ages or ages == "?":
        return True
    nums = re.findall(r"\d+", ages)
    if nums:
        return all(re.search(r"(?<![0-9$])" + n + r"(?![0-9])", text) for n in nums)
    if "all ages" in ages or "everyone" in ages:
        return bool(re.search(r"all ages|all-ages|any age|ages welcome", text))
    return ages in text


def _apply(pick: dict, unsupported: list[str], fixed: dict | None = None) -> str:
    for f in unsupported:
        pick[f] = ""
    for f, v in (fixed or {}).items():
        pick[f] = v
    if unsupported:
        pick["unsupported"] = sorted(set(unsupported) | set(pick.get("unsupported") or []))
    return ""


def _check_structured(pick, doc, when, last, home, host_is_place, today):
    """Checks a dated pick against the page's structured event data, if the page has an entry
    for it. Returns "" (holds up), a reason, or None (no entry for this event: use the layout)."""
    words = clean_title(pick)
    for ev in evidence.structured_events(doc):
        if not _name_spots(ev["name"], words):
            continue
        start, end = ev["start"][:10], (ev["end"] or ev["start"])[:10]
        try:
            s_day, e_day = date.fromisoformat(start), date.fromisoformat(end)
        except ValueError:
            continue
        if not (s_day <= when <= e_day or s_day <= last <= e_day):
            continue  # another date of the same series; the layout may list ours
        if re.search(r"cancel|postpon|reschedul", ev["status"]):
            return "event is marked cancelled or postponed"
        region = evidence.state_code(ev["region"]) or next(iter(evidence.states_named(ev["address"])), "")
        if home and region and region != home:
            return "page puts it in another state"
        pw = _place_words(pick.get("place", ""))
        if pw and not host_is_place and not any(w in " ".join((ev["name"], ev["place"], ev["address"])) for w in pw):
            continue  # its data doesn't name our venue (often just a street address): let the layout decide
        unsupported, fixed = [], {}
        m = re.match(r"\d{4}-\d{2}-\d{2}[T ](\d{2}):(\d{2})", ev["start"])
        ld_time = (int(m.group(1)), int(m.group(2))) if m and (m.group(1), m.group(2)) != ("00", "00") else None
        want = _clock(pick.get("start", ""))
        cost = (pick.get("cost") or "").strip()
        if (want and not ld_time) or (cost and cost != "?" and not ev["prices"] and not ev["free"]):
            return None  # the data leaves out a detail the pick claims: check it all against the layout
        if want and (int(want[:2]), int(want[3:])) != ld_time:
            return "start time doesn't match the page"
        if pick.get("endDate"):
            if e_day != s_day and e_day >= today:
                fixed["endDate"] = e_day.isoformat()
            elif e_day.isoformat() != pick["endDate"][:10]:
                unsupported.append("endDate")
        if cost and cost != "?":
            nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", cost)]
            if "free" in cost.lower() and not nums:
                ok = ev["free"] or (ev["prices"] and max(ev["prices"]) == 0)
            else:
                ok = bool(nums) and any(abs(nums[0] - p) < 0.01 for p in ev["prices"])
            if not ok:
                unsupported.append("cost")
        if not _ages_shown(pick.get("ages", ""), doc.text):
            unsupported.append("ages")
        return _apply(pick, unsupported, fixed)
    return None


def _spans(text: str):
    """Every date written in the text: (start, end, month, day, year or None)."""
    out = []
    months = [x[:3] for x in MONTHS]
    for m in DATE_MENTION.finditer(text):
        try:
            if m.group(1):
                v = (months.index(m.group(1)[:3]) + 1, int(m.group(2)), int(m.group(3)) if m.group(3) else None)
            elif m.group(4):
                y = m.group(6)
                v = (int(m.group(4)), int(m.group(5)), int(y) + (2000 if len(y) == 2 else 0) if y else None)
            elif m.group(7):
                v = (int(m.group(8)), int(m.group(9)), int(m.group(7)))
            else:
                y = m.groups()[-1]
                v = (months.index(m.group("m2")[:3]) + 1, int(m.group(10)), int(y) if y else None)
        except (ValueError, TypeError, IndexError):
            continue
        if 1 <= v[0] <= 12 and 1 <= v[1] <= 31:
            out.append((m.start(), m.end()) + v)
    return out


def _as_date(month: int, day_: int, year, near: date):
    """A written month/day as a date, in the year that puts it closest to `near`."""
    years = [year] if year else [near.year - 1, near.year, near.year + 1]
    best = None
    for y in years:
        try:
            d = date(y, month, day_)
        except ValueError:
            continue
        if best is None or abs((d - near).days) < abs((best - near).days):
            best = d
    return best


RANGE_JOIN = re.compile(r"^\s*(?:-|–|—|to|through|thru|until|till)\s*$")


def _ranges(text: str, near: date) -> list[tuple[date, date]]:
    """Date ranges written in the text: "Dec 20 - Jan 3", "December 20-23", "through Jan 3"."""
    spans = _spans(text)
    out = []
    for a, b in zip(spans, spans[1:]):
        if RANGE_JOIN.match(text[a[1]:b[0]]):
            d1, d2 = _as_date(a[2], a[3], a[4] or b[4], near), _as_date(b[2], b[3], b[4], near)
            if d1 and d2:
                if d2 < d1:
                    d2 = _as_date(b[2], b[3], d1.year + 1, near) or d2
                out.append((d1, d2))
    for m in re.finditer(r"(?<![a-z0-9])" + _MON + r"\s+(\d{1,2})\s*(?:-|–|—)\s*(\d{1,2})(?![0-9:/])", text):
        mon = [x[:3] for x in MONTHS].index(m.group(1)[:3]) + 1
        d1, d2 = _as_date(mon, int(m.group(2)), None, near), _as_date(mon, int(m.group(3)), None, near)
        if d1 and d2 and d2 > d1:
            out.append((d1, d2))
    for m in re.finditer(r"\b(?:through|thru|until|till)\s+", text):
        nxt = [s for s in spans if s[0] == m.end()]
        if nxt:
            d2 = _as_date(nxt[0][2], nxt[0][3], nxt[0][4], near)
            if d2:
                out.append((date.min, d2))
    return out


TRACE = None  # set to a list to see why each spot on a page was turned down (debugging)


class _Reasons(set):
    spot = 0

    def add(self, r):
        if TRACE is not None:
            TRACE.append((self.spot, r))
        super().add(r)


def _check_with_name(pick, words, doc, title, url, host_is_place, when, last, weekday, today, home) -> str:
    text = doc.text
    spots = _name_spots(text, words)
    if not spots:
        return "event name isn't on the page"
    host = re.sub(r"[^a-z0-9]", "", urllib.parse.urlsplit(url).hostname or "")
    # Is the page about this one event? Judge by the event's own words, not the organizer's
    # ("Fleet Feet ..." on fleetfeet.com is every page of that site).
    own = [w for w in words if w.replace("'", "") not in host] or words
    detail_page = bool(own) and sum(1 for w in own if w in title) >= max(1, (len(own) + 1) // 2)
    place_words = _place_words(pick.get("place", ""))
    organizer_site = any(len(w) >= 5 and w in host for w in words)  # greensborochess.org for a chess night
    place_known = host_is_place or organizer_site or not place_words or any(w in title for w in place_words)
    name_len = sum(len(w) + 3 for w in words) + 10
    reasons = _Reasons()
    passes = []
    for spot in spots:
        reasons.spot = spot
        rec = evidence.record_for(doc, spot, _phrase_end(text, spot, words))
        page_wide = rec.kind == "page" or detail_page  # a page about this one event: the page is its record
        if page_wide:  # no layout to go by: stay close to the name
            lo = max(0, spot - (300 if detail_page else DATE_REACH))
            hi = min(len(text), spot + (DETAIL_REACH if detail_page else DATE_REACH))
        else:
            lo, hi = rec.start, rec.end
        body = text[lo:hi]
        head = None if page_wide else evidence.group_heading(doc, rec)
        head_text = text[head[0]:head[1]] if head else ""
        if not place_known:
            near = text[max(lo, spot - 220): min(hi, spot + 400)] if page_wide else body
            if not any(w in near for w in place_words):
                reasons.add("listing is at a different venue")
                continue
        date_pos = spot
        fixed, unsupported = {}, []
        if when:
            spans = [x for x in _spans(body)]
            if page_wide:
                spans = [x for x in spans if (abs(lo + x[0] - spot) <= DATE_REACH) and
                         (not detail_page or lo + x[0] >= spot - 300)]
            spans = [(lo + x[0],) + x[1:] for x in spans]
            head_spans = [(head[0] + x[0],) + x[1:] for x in _spans(head_text)] if head else []
            ranges = _ranges(body, when) + (_ranges(head_text, when) if head else [])

            def shown(d):
                return [x for x in spans + head_spans if (x[2], x[3]) == (d.month, d.day) and (not x[4] or x[4] == d.year)]
            start_hits = shown(when)
            covering = [r for r in ranges if r[0] <= when <= r[1]]
            end_hits = shown(last) if last != when else []
            if not (start_hits or covering or end_hits):
                rule = MONTHLY.search(body)
                if rule:
                    nth, is_last = _nth_weekday(when)
                    want_n = ORDINAL[rule.group(1)]
                    if rule.group(2) == WEEKDAYS[when.weekday()] and (want_n == nth or (want_n == -1 and is_last)):
                        start_hits = [(lo + rule.start(), 0, when.month, when.day, when.year)]
            if not (start_hits or covering or end_hits):
                reasons.add("the date next to the event's name is a different date" if spans or head_spans
                            else "no date in the event's own listing")
                continue
            hits = start_hits or end_hits
            if hits:
                date_pos = min(hits, key=lambda x: abs(x[0] - spot))[0]
            if last != when and not end_hits:
                ends = [r[1] for r in ranges if r[0] <= when <= r[1] and r[1] >= today and r[1] != date.max]
                if ends:
                    fixed["endDate"] = max(ends).isoformat()
                else:
                    unsupported.append("endDate")
            near_date = text[max(lo, date_pos - 60): min(hi + 80, date_pos + 80)]
            if CLOSED.search(near_date) and not re.search(r"\bopen\b", near_date):
                reasons.add("the venue is closed that day")
                continue
        else:
            line = text[max(lo, spot - 40): min(hi, spot + 120)]
            if re.search(r"(?<![a-z0-9])" + _MON + r"\s+\d{1,2}(?![0-9])", line) and not re.search(
                    r"\b(every|each|weekly)\b|" + WEEKDAY_RE.pattern.replace(r"s?\b", r"s\b"), line):
                reasons.add("page shows one date, not a weekly event")
                continue
            if page_wide:
                found = _weekday_for(text, spot, name_len, len(" ".join(words)) + 5)
            else:
                days_here = weekdays_in(body)
                if weekday in days_here:
                    found = weekday
                elif days_here:
                    found = _weekday_for(text, spot, name_len, len(" ".join(words)) + 5)
                    found = found if found in days_here else sorted(days_here)[0]
                else:
                    found = next(iter(weekdays_in(head_text)), "") if head else ""
                    if not found:
                        found = _weekday_for(text, spot, name_len, len(" ".join(words)) + 5) if rec.kind == "page" else ""
            if found != weekday:
                reasons.add("weekday next to the event's name doesn't match")
                continue
        # The bit of text that speaks for this event: its record, or (with no layout) the
        # stretch around its name and date.
        if page_wide or hi - lo > 1500:
            a = max(lo, min(spot, date_pos) - 40)
            b = min(hi, max(spot + name_len + 160, date_pos + 140))
            window = text[a:b]
        else:
            window = body
        lead = text[max(0, spot - 25): spot].split(".")[-1] if page_wide else ""
        if CANCELLED.search(lead + window) or (when and OVER.search(lead + window)):
            reasons.add("event is marked cancelled or postponed")
            continue
        named = evidence.states_named(window)
        if home and named and home not in named:
            reasons.add("page puts it in another state")
            continue
        starts = evidence.start_times(window)
        if not starts and not page_wide:
            pair = evidence.paired_row(doc, rec)
            if pair:
                window = window + " " + text[pair[0]:pair[1]]
                starts = evidence.start_times(window)
        want = _clock(pick.get("start", ""))
        if want:
            if not starts:
                unsupported += ["start", "end"]
            elif (int(want[:2]), int(want[3:])) not in starts:
                reasons.add("start time doesn't match the page")
                continue
        end = _clock(pick.get("end", ""))
        if end and "end" not in unsupported and (int(end[:2]), int(end[3:])) not in _times(window):
            unsupported.append("end")
        if not evidence.cost_supported(pick.get("cost", ""), window):
            unsupported.append("cost")
        if not _ages_shown(pick.get("ages", ""), window):
            unsupported.append("ages")
        if not when:
            # Copyright footers and "since 2013" say nothing about whether a schedule is current.
            years = [int(m.group(1)) for m in re.finditer(r"\b(20[0-9]{2})\b", text)
                     if not re.search(r"(©|\(c\)|copyright|since|est\.?|established|founded|opened)\W*$",
                                      text[max(0, m.start() - 16): m.start()])]
            if years and max(years) < today.year:
                fixed["freshness"] = f"page shows nothing newer than {max(years)}"
            months = {MONTHS.index(m) + 1 for m in re.findall(r"\b(" + "|".join(MONTHS) + r")\b", window)}
            if months and today.month not in months:
                ahead = sorted(((m - today.month) % 12, m) for m in months)[0][1]
                fixed["startsOn"] = date(today.year + (ahead < today.month), ahead, 1).isoformat()
        passes.append((len(set(unsupported)), unsupported, fixed))
        if not unsupported:
            break  # every field backed up: no better spot to find
    if passes:
        # Several spots on the page can name the event (a menu, a schedule, a footer); keep the
        # record that backs up the most of what the pick claims.
        _, unsupported, fixed = min(passes, key=lambda x: x[0])
        return _apply(pick, unsupported, fixed)
    for r in ("event is marked cancelled or postponed", "page puts it in another state", "the venue is closed that day",
              "the date next to the event's name is a different date", "page shows one date, not a weekly event",
              "start time doesn't match the page", "listing is at a different venue",
              "weekday next to the event's name doesn't match", "no date in the event's own listing"):
        if r in reasons:
            return r
    return "event name isn't on the page"


FREE_TRIAL = re.compile(r"(?<![a-z-])free (?:three[- ]day |3[- ]day |one[- ]week |first |intro |introductory |trial |drop[- ]in )?"
                        r"(?:trial|class|lesson|visit|week|session|try[- ]?out)"
                        r"|first (?:class|lesson|session|visit|week) (?:is |for )?free|book (?:your|a) free|try (?:a|your first|us) (?:class )?(?:for )?free")


def check_experience(pick: dict, get_page=None) -> str:
    """Bookable, undated experiences (a free first class at a gym) are kept apart from
    dated events. They need: the page loads, it's the venue's page or names the venue,
    and it plainly offers the free trial or class."""
    get_page = get_page or (lambda url: fetch(url, accept="text/html,*/*")[2])
    url = (pick.get("url") or "").strip()
    if not re.match(r"https?://", url) or banned(url):
        return "no usable link"
    try:
        html = get_page(url)
    except Exception as err:
        return f"page didn't load ({str(err)[:80]})"
    text = page_text(html)
    pw = _place_words(pick.get("place", ""))
    if pw and not (_host_is_place(url, pick.get("place", "")) or any(w in text for w in pw)):
        return "page isn't the venue's"
    offer = FREE_TRIAL.search(text)
    if pick.get("trial") is True and not offer:
        return "page doesn't offer a free trial"
    return ""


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
        starts = date.fromisoformat(p["startsOn"]) if p.get("startsOn") else None
        for d in days:
            if d < today and not (last_day and last_day >= today):
                continue
            if starts and d < starts:
                continue  # a class series that hasn't begun yet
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
            if d.strftime("%m-%d") in HOLIDAYS:  # calendars often repeat a listing right through a holiday
                event["status"] = "unconfirmed"
                event["note"] += " Holiday: may be off, check first."
            if p.get("freshness"):
                event["status"] = "unconfirmed"
                event["note"] += f" Its page may be out of date ({p['freshness']})."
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
    """Every night, check each pick against its page again (one download per page), multi-day
    ones included. Picks that still hold up get today's date as "checked". Ones that don't are
    kept but marked, and their events show as unconfirmed; after 3 failed nights they're dropped.
    One marked cancelled or postponed is dropped at once."""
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
        p = dict(p)
        reason = check_pick(p, today, cached, picks_file.get("area"))
        if not reason:
            p = {**p, "checked": today.isoformat(), "failedChecks": 0}
            p.pop("lastProblem", None)
        else:
            if reason == "event is marked cancelled or postponed":
                continue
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


CLAIM_KEYS = ("date", "endDate", "weekday", "start", "end", "cost", "ages", "place", "town")
PICK_KEYS = ("startsOn", "freshness", "unsupported", "title", "date", "endDate", "weekday", "start", "end", "place", "town", "cost", "url", "why",
             "tag", "kind", "doing", "beginner", "solo", "trial", "ages")


def find_picks(city: dict, today: date, api_key: str, post=None, get_page=None) -> dict:
    """Runs every search job. Returns the picks file, plus two side reports kept OUT of the feed:
    "research" (every job's exact search queries, result links, usage and cost) and
    "unverified" (every candidate that failed the page check, with all its details and the reason)."""
    found, kept, dropped, unverified, seen, research, experiences = 0, [], [], [], set(), [], []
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
            # What the AI said, before the page check removes or corrects anything: kept so each
            # detail's accuracy can be scored later (a blank in the app could be a removed guess).
            claimed = {f: p[f] for f in CLAIM_KEYS if p.get(f) not in (None, "")}
            if not p.get("date") and not p.get("weekday") and p.get("trial") is True:
                # A free first class you can book any day: an experience, not a dated event. Kept apart.
                reason = check_experience(p, get_page)
                if reason:
                    dropped.append({"title": p["title"][:100], "url": p.get("url", "")[:200], "why": reason, "job": job[:40]})
                    unverified.append({**{f: p.get(f, "") for f in PICK_KEYS}, "rejectedBecause": reason, "job": job})
                else:
                    experiences.append({f: p.get(f, "") for f in PICK_KEYS} | {"checked": today.isoformat(), "job": job[:40]})
                continue
            if (p.get("doing") or "").lower() == "watch" and re.search(r"\b(vs\.?|game|match)\b", p["title"], re.I):
                reason = "a game to watch"
            else:
                reason = check_pick(p, today, get_page, area_of(city))
                for f in ("start", "end", "endDate", "cost", "ages", "unsupported", "startsOn", "freshness"):
                    details[f] = p.get(f, "")  # the check removes or corrects fields the page doesn't back up
            if reason:
                dropped.append({"title": p["title"][:100], "url": p.get("url", "")[:200], "why": reason, "job": job[:40]})
                unverified.append({**details, "rejectedBecause": reason, "job": job, "claimed": claimed})
            else:
                log["kept"] += 1
                kept.append(details | {"checked": today.isoformat(), "job": job[:40], "claimed": claimed})
    places = sorted({(p.get("place") or "").strip() for p in kept} - {""})
    kinds = sorted({kind_of(p) for p in kept})
    return {"note": "Written by ai_picks.py. Every pick was checked against its own page.",
            "updated": today.isoformat(), "model": MODEL, "area": area_of(city),
            "verifier": VERIFIER_VERSION, "usage": dict(USAGE), "stoppedBy": stopped,
            "jobs": len(research), "found": found, "kept": len(kept), "kinds": len(kinds),
            "picks": kept, "dropped": dropped,
            "research": {"model": MODEL, "verifier": VERIFIER_VERSION, "date": today.isoformat(), "usage": dict(USAGE), "stoppedBy": stopped,
                         "budgets": {"searches": MAX_SEARCHES, "inputTokens": MAX_INPUT_TOKENS,
                                     "outputTokens": MAX_OUTPUT_TOKENS},
                         "keptKinds": kinds, "keptPlaces": places, "jobs": research},
            "unverified": unverified, "experiences": experiences}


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
        experiences = result.pop("experiences")
        save_safely(folder / "experiences.json", {
            "note": "Bookable experiences with no set date (free first classes, trials). Kept apart from dated events.",
            "date": today.isoformat(), "experiences": experiences})
        stamp = today.isoformat()
        save_safely(folder / "ai-research-log.json", research)
        save_safely(folder / "ai-unverified.json", {
            "note": "Candidates the AI found that did NOT pass the page check. Not in the feed. For review only.",
            "date": stamp, "model": MODEL, "verifier": VERIFIER_VERSION, "count": len(unverified), "candidates": unverified})
        result["newThisRun"] = result["kept"]
        result["picks"] = merge_pick_lists(old.get("picks", []), result["picks"], today)
        save_safely(folder / "picks.json", result)
        print(f"{city['name']}: AI found {result['found']}, {result['kept']} held up against their pages, "
              f"{result['kinds']} different kinds of things. Used {USAGE['searches']} web searches, "
              f"{USAGE['input_tokens']:,} tokens in, {USAGE['output_tokens']:,} out, about ${USAGE['cost']:.2f}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
