"""
Shared helpers for the Lark scout (scout.py) and collector (collect.py).

Nothing in here knows about any particular city or website. It's the
toolbox: downloading pages politely, reading dates, cleaning text, and
shaping events the way the Lark app expects them.

Uses only what comes with Python.
"""

import gzip
import hashlib
import html
import ipaddress
import json
import math
import os
import re
import socket
import threading
import urllib.error
import urllib.parse
import urllib.request
import urllib.robotparser
import zlib
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent
CITIES_DIR = ROOT / "cities"
DATA_DIR = ROOT / "data"

# What we tell websites we are. A real name and a link is polite crawling.
USER_AGENT = "Lark-events/0.3 (+https://github.com/gitlover888/lark-events; event listings)"
TIMEOUT = 20
MAX_BYTES = 4_000_000  # don't download anything bigger than this

# How far ahead to keep events.
DAYS_AHEAD = 60


# ---------------------------------------------------------------------------
# Downloading
# ---------------------------------------------------------------------------

class FetchError(Exception):
    pass


def safe_destination(url: str) -> None:
    """Only ordinary public web pages. Refuses other schemes and any address on a private,
    local or cloud-internal network (like 127.0.0.1 or 169.254.169.254), so a bad link from
    the AI or a website can't point the engine at the machine it runs on."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise FetchError("not a web page address")
    try:
        infos = socket.getaddrinfo(parts.hostname, parts.port or (443 if parts.scheme == "https" else 80))
    except (socket.gaierror, UnicodeError) as err:
        raise FetchError(f"can't find {parts.hostname}") from err
    for info in infos:
        if not ipaddress.ip_address(info[4][0].split("%")[0]).is_global:
            raise FetchError("points at a private or local network address")


class _SafeRedirects(urllib.request.HTTPRedirectHandler):
    """Every redirect gets the same check as the first address."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        safe_destination(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_opener = urllib.request.build_opener(_SafeRedirects)


def _raw_get(url: str, timeout: float = TIMEOUT, data: bytes | None = None, accept: str = "*/*",
             headers: dict | None = None):
    """One HTTP request. Returns (status, final url, content type, text).

    Tests replace this function with a fake internet.
    """
    headers = {"User-Agent": USER_AGENT, "Accept": accept, "Accept-Encoding": "gzip, deflate", **(headers or {})}
    safe_destination(url)
    req = urllib.request.Request(url, data=data, headers=headers)
    try:
        resp = _opener.open(req, timeout=timeout)
    except urllib.error.HTTPError as err:
        resp = err
    with resp:
        body = resp.read(MAX_BYTES + 1)
        encoding = (resp.headers.get("Content-Encoding") or "").lower()
        if encoding == "gzip":
            body = gzip.decompress(body)
        elif encoding == "deflate":
            body = zlib.decompress(body)
        ctype = resp.headers.get("Content-Type", "")
        m = re.search(r"charset=([\w-]+)", ctype)
        text = body[:MAX_BYTES].decode(m.group(1) if m else "utf-8", errors="replace")
        status = getattr(resp, "status", None) or resp.getcode()
        return status, resp.geturl() if hasattr(resp, "geturl") else url, ctype, text


_robots: dict = {}
_robots_lock = threading.Lock()


def robots_ok(url: str) -> bool:
    """Does the site's robots.txt allow us to read this page?
    If there's no robots.txt (or it can't be read), the answer is yes."""
    parts = urllib.parse.urlsplit(url)
    base = f"{parts.scheme}://{parts.netloc}"
    with _robots_lock:
        known = base in _robots
        rules = _robots.get(base)
    if not known:
        rules = None
        try:
            status, _, _, text = _raw_get(base + "/robots.txt", timeout=10)
            if status == 200 and text and "<html" not in text[:500].lower():
                rules = urllib.robotparser.RobotFileParser()
                rules.parse(text.splitlines())
        except Exception:
            rules = None
        with _robots_lock:
            _robots[base] = rules
    return True if rules is None else rules.can_fetch(USER_AGENT, url)


def fetch(url: str, *, data: bytes | None = None, accept: str = "*/*", check_robots: bool = True,
          timeout: float = TIMEOUT, headers: dict | None = None) -> tuple[str, str, str]:
    """Download a page. Returns (final url, content type, text). Raises FetchError."""
    if check_robots and not robots_ok(url):
        raise FetchError("robots.txt asks bots not to read this page")
    try:
        status, final, ctype, text = _raw_get(url, timeout=timeout, data=data, accept=accept, headers=headers)
    except Exception as err:  # no internet, timeout, bad certificate...
        raise FetchError(str(err)[:200]) from err
    if not 200 <= status < 300:
        raise FetchError(f"HTTP {status}")
    return final, ctype, text


def fetch_json(url: str, **kw):
    _, _, text = fetch(url, accept="application/json", **kw)
    try:
        return json.loads(text)
    except json.JSONDecodeError as err:
        raise FetchError("not JSON") from err


# ---------------------------------------------------------------------------
# Places and distance
# ---------------------------------------------------------------------------

def distance_km(lat1, lon1, lat2, lon2) -> float:
    """Straight-line distance between two points on Earth."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def site_of(url: str) -> str:
    """'https://www.example.com/events' -> 'example.com'"""
    host = urllib.parse.urlsplit(url).netloc.lower().split(":")[0]
    return host[4:] if host.startswith("www.") else host


def base_domain(url: str) -> str:
    """'calendar.uncg.edu' -> 'uncg.edu'. Close enough for deciding what's the same site."""
    parts = site_of(url).split(".")
    if len(parts) >= 3 and len(parts[-1]) == 2 and parts[-2] in ("co", "com", "org", "net", "ac", "gov", "edu"):
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


# ---------------------------------------------------------------------------
# Time
# ---------------------------------------------------------------------------

def local_now(tz: ZoneInfo) -> datetime:
    return datetime.now(timezone.utc).astimezone(tz).replace(tzinfo=None)


def to_local(dt: datetime, tz: ZoneInfo) -> datetime:
    """Aware times are converted to the city's clock. Plain times are left alone."""
    return dt.astimezone(tz).replace(tzinfo=None) if dt.tzinfo else dt


_DATE_ONLY = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_when(value, tz: ZoneInfo):
    """Read a date/time written by a website. Returns (datetime, all_day) or None.

    Handles 2026-12-21, 2026-12-21T19:30, 2026-12-21 19:30:00,
    2026-12-21T19:30:00-05:00, ...Z, -0500, and Unix times in milliseconds.
    """
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)):
        secs = value / 1000 if value > 10**11 else value
        return to_local(datetime.fromtimestamp(secs, timezone.utc), tz), False
    s = str(value).strip()
    if _DATE_ONLY.match(s):
        return datetime.strptime(s, "%Y-%m-%d"), True
    s = s.replace(" ", "T", 1) if re.match(r"^\d{4}-\d{2}-\d{2} \d", s) else s
    s = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", s)  # -0500 -> -05:00
    s = re.sub(r"\.\d+", "", s)  # drop fractions of a second
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
    return to_local(dt, tz), False


def hhmm(dt: datetime, all_day: bool) -> str:
    return "" if all_day else dt.strftime("%H:%M")


# ---------------------------------------------------------------------------
# Text
# ---------------------------------------------------------------------------

def clean_text(text) -> str:
    """Strip HTML, undo &amp; and friends, squash spaces."""
    if not text:
        return ""
    if not isinstance(text, str):
        text = str(text)
    text = re.sub(r"<(br|/p|/div|/li)[^>]*>", " ", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(html.unescape(text))
    return re.sub(r"\s+", " ", text).strip()


def clean_note(description) -> str:
    text = clean_text(description)
    text = re.split(r"Add to calendar", text, flags=re.I)[0].strip(" @")
    if len(text) > 240:
        text = text[:240].rsplit(" ", 1)[0] + "..."
    return text


def find_cost(text: str) -> str:
    """Pull a price out of text, if it's clearly written."""
    prices = re.findall(r"\$\s?(\d+(?:\.\d{2})?)", text or "")
    if prices:
        nums = sorted({float(p) for p in prices})
        fmt = lambda n: f"${n:g}"
        return fmt(nums[0]) if len(nums) == 1 else f"{fmt(nums[0])}-{fmt(nums[-1])}"
    free = r"\b(free admission|admission is free|free and open|free event|free of charge|free to attend|free to the public|no cover)\b"
    if re.search(free, text or "", re.I):
        return "Free"
    if re.search(r"\btickets?\b", text or "", re.I):
        return "Tickets, see link"
    return "?"


def find_age(text: str) -> str:
    text = text or ""
    m = re.search(r"age rating:\s*(NC-17|PG-13|PG|G|R|TV-\w{1,2})", text, re.I)
    if m:
        return f"Rated {m.group(1)}"
    m = re.search(r"\b(?:ages?\s*)?(\d{1,2})\s*(?:\+|and (?:up|over|older))", text, re.I)
    if m and re.search(r"\bage", text, re.I):
        return f"{m.group(1)}+"
    if re.search(r"\ball ages\b", text, re.I):
        return "All ages"
    return "?"


# schema.org event types -> the app's tags
TYPE_TAGS = {
    "MusicEvent": "music", "ComedyEvent": "comedy", "TheaterEvent": "theatre", "DanceEvent": "theatre",
    "ScreeningEvent": "film", "SportsEvent": "sport", "Festival": "festival", "EducationEvent": "learn",
    "LiteraryEvent": "learn", "ExhibitionEvent": "creative", "VisualArtsEvent": "creative",
    "ChildrensEvent": "explore", "FoodEvent": "explore", "SocialEvent": "explore",
}

TAG_RULES = [
    ("music", r"music|concert|jazz|band|orchestra|choir|chorale|singer|ensemble|recital|symphon|\bdj\b|karaoke|open mic|bluegrass|live music"),
    ("comedy", r"comedy|comedian|improv|stand-up|standup"),
    ("theatre", r"theat|\bplay\b|musical|dance|ballet|nutcracker|opera|drag"),
    ("film", r"film|movie|screening|cinema"),
    ("festival", r"festival|\bfair\b|celebration|parade|market"),
    ("sport", r"athletic|basketball|soccer|baseball|volleyball|tennis|hockey|football|\bvs\.?\b|race|5k|run club"),
    ("learn", r"lecture|talk|workshop|seminar|class|reading|panel|symposium|book club|author|storytime|trivia|discussion"),
    ("creative", r"\bart\b|arts|exhibit|gallery|museum|showcase|craft|paint"),
    ("outdoors", r"garden|hike|outdoor|nature|trail|park\b|kayak|bike"),
]


def find_tag(title: str, extra: str = "", schema_type: str = "") -> str:
    for t in re.split(r"[,\s]+", schema_type or ""):
        if t in TYPE_TAGS:
            return TYPE_TAGS[t]
    text = f"{extra} {title}".lower()
    for tag, pattern in TAG_RULES:
        if re.search(pattern, text):
            return tag
    return "explore"


def short_id(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:12]


# ---------------------------------------------------------------------------
# The app's event shape
# ---------------------------------------------------------------------------

def make_event(source_key: str, uid: str, title: str, start: datetime, all_day: bool,
               end: datetime | None = None, place: str = "", area: str = "", note: str = "",
               link: str = "", cost: str = "", age: str = "", tag: str = "", extra_text: str = "") -> dict:
    """Build one event the way the app reads it."""
    note = clean_note(note)
    blob = f"{title} {note} {extra_text}"
    event = {
        "id": f"{source_key}-{uid}",
        "title": clean_text(title)[:160],
        "date": start.date().isoformat(),
        "start": hhmm(start, all_day),
        "end": "",
        "place": clean_text(place)[:120] or "?",
        "area": area or "",
        "cost": cost or find_cost(blob),
        "age": age or find_age(blob),
        "tag": tag or find_tag(title, extra_text),
        "note": note,
        "link": link or "",
        "from": source_key,
    }
    if end:
        if end.date() == start.date() and not all_day and end > start:
            event["end"] = end.strftime("%H:%M")
        elif end.date() > start.date():
            last = end.date() - timedelta(days=1) if all_day and end.time() == datetime.min.time() else end.date()
            if last > start.date():
                event["endDate"] = last.isoformat()
    return event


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
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    json.loads(tmp.read_text(encoding="utf-8"))  # double-check it reads back
    os.replace(tmp, path)


def warn(message: str) -> None:
    """Print a warning. On GitHub it also shows up as a yellow note on the run."""
    print(f"::warning::{message}" if os.environ.get("GITHUB_ACTIONS") else f"! {message}", flush=True)


# ---------------------------------------------------------------------------
# Cities
# ---------------------------------------------------------------------------

def load_cities() -> list[dict]:
    """Every file in cities/. Each needs at least a "name", like "Greensboro, NC"."""
    cities = []
    for path in sorted(CITIES_DIR.glob("*.json")):
        c = json.loads(path.read_text(encoding="utf-8"))
        if not c.get("name"):
            raise ValueError(f'{path.name}: needs a "name"')
        c["slug"] = path.stem
        c.setdefault("radiusKm", 40)
        cities.append(c)
    if cities and not any(c.get("default") for c in cities):
        cities[0]["default"] = True
    return cities


def city_context(city: dict, place: dict) -> dict:
    """Everything a reader needs to know about the city it's collecting for."""
    return {
        "slug": city["slug"],
        "tz": ZoneInfo(city.get("timezone") or place.get("timezone") or "America/New_York"),
        "lat": place["lat"],
        "lon": place["lon"],
        "radiusKm": float(city.get("radiusKm", 40)),
        "towns": place.get("towns", []),
        "townPoints": place.get("townPoints", []),
        "area": place.get("town") or city["name"].split(",")[0],
    }
