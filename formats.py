"""
Readers for the event formats websites use, plus a detector that looks at
any web page and says which of these formats it offers.

None of this is written for a particular website. These are the standard
formats that thousands of sites share:

- ical        calendar files (.ics), used by most calendar plugins and Google Calendar
- jsonld      hidden event tags (schema.org "Event") that sites put in their pages for Google
- tribe       The Events Calendar, the most common WordPress calendar plugin
- localist    Localist, used by many colleges and cities
- squarespace Squarespace event pages
- ticketmaster  Ticketmaster's free event search (only if a key is set up)
"""

import json
import os
import re
import urllib.parse
from datetime import date, datetime, timedelta

from common import (DAYS_AHEAD, FetchError, base_domain, clean_text, distance_km, fetch, fetch_json,
                    find_tag, local_now, make_event, parse_when, short_id, site_of, to_local)


class SourceFailed(Exception):
    pass


MAX_EVENTS_PER_SOURCE = 600


# ---------------------------------------------------------------------------
# Is this event near the city?
# ---------------------------------------------------------------------------

def is_nearby(ctx: dict, lat=None, lon=None, town: str = "") -> bool:
    """Keep events within the city's radius. If we only know the town name,
    check it's one of the towns around the city. If we know nothing, keep it:
    it came from a local place's own website."""
    try:
        if lat not in (None, "") and lon not in (None, ""):
            return distance_km(ctx["lat"], ctx["lon"], float(lat), float(lon)) <= ctx["radiusKm"] * 1.25
    except (TypeError, ValueError):
        pass
    town = (town or "").split(",")[0].strip()  # "Greensboro, NC" -> "Greensboro"
    if town and ctx.get("towns"):
        return town.lower() in {t.lower() for t in ctx["towns"]}
    # Nothing known about where it is. Keep it if it came from a local place's
    # own website; drop it if it came from a web search ("strict").
    return not ctx.get("strict")


STATES = ("Alabama|Alaska|Arizona|Arkansas|California|Colorado|Connecticut|Delaware|Florida|Georgia|Hawaii|Idaho|"
          "Illinois|Indiana|Iowa|Kansas|Kentucky|Louisiana|Maine|Maryland|Massachusetts|Michigan|Minnesota|Mississippi|"
          "Missouri|Montana|Nebraska|Nevada|New Hampshire|New Jersey|New Mexico|New York|North Carolina|North Dakota|Ohio|"
          "Oklahoma|Oregon|Pennsylvania|Rhode Island|South Carolina|South Dakota|Tennessee|Texas|Utah|Vermont|Virginia|"
          "Washington|West Virginia|Wisconsin|Wyoming|Ontario|Quebec|British Columbia")
CITY_STATE = re.compile(r"(?:^|,)\s*([A-Za-z][A-Za-z.' -]{1,40}?)\s*,\s*(?:[A-Z]\.\s?[A-Z]\.|[A-Z]{2}\b|" + STATES + r")", re.M)


def looks_far(text: str, ctx: dict) -> bool:
    """True if an address names a city ("Durham, N.C.") that isn't one of the
    towns around this city. False if it can't tell."""
    if not text or not ctx.get("towns") or town_from(text, ctx):
        return False
    towns = {t.lower() for t in ctx["towns"]}
    cities = [m.group(1).strip().split(",")[-1].strip() for m in CITY_STATE.finditer(text)]
    cities = [c for c in cities if c and not re.search(r"\d", c)]
    return bool(cities) and not any(c.lower() in towns for c in cities)


def town_from(text: str, ctx: dict) -> str:
    """Find a nearby town's name inside an address."""
    low = f" {text.lower()} "
    for t in sorted(ctx.get("towns", []), key=len, reverse=True):
        if re.search(rf"[\s,]{re.escape(t.lower())}[\s,]", low):
            return t
    return ""


def window(ctx: dict) -> tuple[date, date]:
    today = local_now(ctx["tz"]).date()
    return today, today + timedelta(days=DAYS_AHEAD)


def in_window(start: datetime, end: datetime | None, ctx: dict) -> bool:
    first, last = window(ctx)
    last_day = (end or start).date()
    return last_day >= first and start.date() <= last


# ---------------------------------------------------------------------------
# iCal (.ics) files, including repeating events
# ---------------------------------------------------------------------------

def unescape_ical(text: str) -> str:
    return (text.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",")
            .replace("\\;", ";").replace("\\\\", "\\"))


def split_ical(text: str) -> list[dict]:
    """Split a calendar file into raw events: {"SUMMARY": [(params, value)], ...}"""
    lines: list[str] = []
    for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line[:1] in (" ", "\t") and lines:
            lines[-1] += line[1:]
        else:
            lines.append(line)
    events, current = [], None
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
            current.setdefault(name.upper(), []).append((params, value))
    return events


def ical_time(value: str, params: str, tz):
    """iCal date/time -> (local datetime, all_day)."""
    value = value.strip()
    if "VALUE=DATE" in params.upper() and "T" not in value or re.fullmatch(r"\d{8}", value):
        return datetime.strptime(value[:8], "%Y%m%d"), True
    dt = datetime.strptime(value[:15], "%Y%m%dT%H%M%S")
    if value.endswith("Z"):
        from datetime import timezone as _tz
        return to_local(dt.replace(tzinfo=_tz.utc), tz), False
    m = re.search(r"TZID=\"?([^;:\"]+)", params)
    if m:
        try:
            from zoneinfo import ZoneInfo
            return to_local(dt.replace(tzinfo=ZoneInfo(m.group(1))), tz), False
        except Exception:
            pass  # unknown zone name: assume it's local time
    return dt, False


WEEKDAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}


def _nth_weekday_matches(d: date, ordinal: int, weekday: int) -> bool:
    if d.weekday() != weekday:
        return False
    if ordinal > 0:
        return (d.day - 1) // 7 + 1 == ordinal
    days_in_month = ((d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)).day
    return (days_in_month - d.day) // 7 + 1 == -ordinal


def expand_rrule(start: datetime, rule: str, exdates: set, first: date, last: date, limit: int = 400) -> list[datetime]:
    """Turn a repeating event into the dates it happens between `first` and `last`.

    Covers what calendars actually use: daily, weekly (on chosen weekdays),
    monthly (on a day of the month or "2nd Tuesday"), yearly, with
    INTERVAL, COUNT, UNTIL and skipped dates (EXDATE).
    """
    parts = dict(p.split("=", 1) for p in rule.split(";") if "=" in p)
    freq = parts.get("FREQ", "").upper()
    interval = max(1, int(parts.get("INTERVAL", "1") or 1))
    count = int(parts["COUNT"]) if parts.get("COUNT", "").isdigit() else None
    until = None
    if parts.get("UNTIL"):
        try:
            until = datetime.strptime(parts["UNTIL"][:8], "%Y%m%d").date()
        except ValueError:
            pass
    byday = []
    for item in filter(None, parts.get("BYDAY", "").split(",")):
        m = re.fullmatch(r"([+-]?\d*)([A-Z]{2})", item.strip().upper())
        if m and m.group(2) in WEEKDAYS:
            byday.append((int(m.group(1)) if m.group(1) not in ("", "+", "-") else 0, WEEKDAYS[m.group(2)]))
    bymonthday = [int(x) for x in parts.get("BYMONTHDAY", "").split(",") if re.fullmatch(r"-?\d+", x.strip())]
    if freq not in ("DAILY", "WEEKLY", "MONTHLY", "YEARLY"):
        return [start] if first <= start.date() <= last else []

    s = start.date()
    week0 = s - timedelta(days=s.weekday())
    end = min(last, until) if until else last
    out, seen, d = [], 0, s
    while d <= end and len(out) < limit:
        if freq == "DAILY":
            hit = (d - s).days % interval == 0
        elif freq == "WEEKLY":
            days = {wd for _, wd in byday} or {s.weekday()}
            hit = ((d - timedelta(days=d.weekday()) - week0).days // 7) % interval == 0 and d.weekday() in days
        elif freq == "MONTHLY":
            months = (d.year - s.year) * 12 + d.month - s.month
            if months % interval:
                hit = False
            elif bymonthday:
                dim = ((d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)).day
                hit = any(d.day == (md if md > 0 else dim + md + 1) for md in bymonthday)
            elif byday:
                hit = any(_nth_weekday_matches(d, n, wd) if n else d.weekday() == wd for n, wd in byday)
            else:
                hit = d.day == s.day
        else:  # YEARLY
            hit = (d.year - s.year) % interval == 0 and (d.month, d.day) == (s.month, s.day)
        if hit:
            seen += 1
            if count is not None and seen > count:
                break
            if d >= first and d not in exdates:
                out.append(datetime.combine(d, start.time()))
        d += timedelta(days=1)
    return out


def is_cancelled(status: str, title: str) -> bool:
    return "CANCEL" in (status or "").upper() or bool(re.match(r"\W*cancell?ed\b", title or "", re.I))


def read_ical(text: str, source: dict, ctx: dict) -> list[dict]:
    if "BEGIN:VCALENDAR" not in text[:2000]:
        raise SourceFailed("not a calendar file")
    first, last = window(ctx)
    raws = split_ical(text)
    get = lambda raw, key: unescape_ical(raw.get(key, [("", "")])[0][1]).strip()

    # Edited single dates of a repeating event replace that date.
    overridden = set()
    for raw in raws:
        if "RECURRENCE-ID" in raw:
            p, v = raw["RECURRENCE-ID"][0]
            try:
                overridden.add((get(raw, "UID"), ical_time(v, p, ctx["tz"])[0].date()))
            except ValueError:
                pass

    events = []
    for raw in raws:
        title = get(raw, "SUMMARY")
        if not title or "DTSTART" not in raw or is_cancelled(get(raw, "STATUS"), title):
            continue
        try:
            start, all_day = ical_time(raw["DTSTART"][0][1], raw["DTSTART"][0][0], ctx["tz"])
            end = ical_time(raw["DTEND"][0][1], raw["DTEND"][0][0], ctx["tz"])[0] if "DTEND" in raw else None
        except ValueError:
            continue
        uid_full = get(raw, "UID") or f"{title}-{start}"
        uid = re.sub(r"[^a-z0-9]+", "-", uid_full.split("@")[0].lower()).strip("-")[:60] or short_id(uid_full)
        description = get(raw, "DESCRIPTION")
        location = get(raw, "LOCATION")
        town = town_from(location, ctx)
        if looks_far(location, ctx):
            continue  # e.g. an away game in another city
        place_parts = []
        for part in (p.strip() for p in location.split(",")):
            if not part or (town and part.lower() == town.lower()):
                break
            place_parts.append(part)
        place = ", ".join(place_parts[:2])
        common_args = dict(place=place, area=town or source.get("area") or ctx["area"], note=description, link=get(raw, "URL"),
                           extra_text=get(raw, "CATEGORIES"))

        if "RRULE" in raw and "RECURRENCE-ID" not in raw:
            exdates = set()
            for p, v in raw.get("EXDATE", []):
                for one in v.split(","):
                    try:
                        exdates.add(ical_time(one, p, ctx["tz"])[0].date())
                    except ValueError:
                        pass
            length = (end - start) if end else None
            for when in expand_rrule(start, raw["RRULE"][0][1], exdates, first, last):
                if (uid_full, when.date()) in overridden:
                    continue
                events.append(make_event(source["key"], f"{uid}-{when:%Y%m%d}", title, when, all_day,
                                         when + length if length else None, **common_args))
        elif in_window(start, end, ctx):
            events.append(make_event(source["key"], uid, title, start, all_day, end, **common_args))
    return events


# ---------------------------------------------------------------------------
# Hidden event tags (schema.org JSON-LD)
# ---------------------------------------------------------------------------

LD_RE = re.compile(r"<script[^>]+type=[\"']application/ld\+json[\"'][^>]*>(.*?)</script>", re.S | re.I)
WALK_KEYS = ("@graph", "itemListElement", "item", "subEvent", "event", "events", "mainEntity", "hasPart")


def _types(obj) -> list[str]:
    t = obj.get("@type", [])
    return [x.split("/")[-1] for x in (t if isinstance(t, list) else [t]) if isinstance(x, str)]


def jsonld_events(page_html: str) -> list[dict]:
    """Every schema.org Event object hidden in a page."""
    found = []

    def walk(o, depth=0):
        if depth > 8:
            return
        if isinstance(o, list):
            for x in o:
                walk(x, depth + 1)
        elif isinstance(o, dict):
            if any(t.endswith("Event") or t == "Festival" for t in _types(o)) and o.get("startDate"):
                found.append(o)
            for k in WALK_KEYS:
                if k in o:
                    walk(o[k], depth + 1)

    for block in LD_RE.findall(page_html):
        block = block.strip().removeprefix("<!--").removesuffix("-->").strip()
        block = re.sub(r"^\s*//\s*<!\[CDATA\[|//\s*\]\]>\s*$", "", block)
        try:
            walk(json.loads(block, strict=False))
        except json.JSONDecodeError:
            try:  # some sites leave a trailing comma
                walk(json.loads(re.sub(r",\s*([}\]])", r"\1", block), strict=False))
            except json.JSONDecodeError:
                continue
    return found


def _first(x):
    return x[0] if isinstance(x, list) and x else x


def _ld_location(loc, ctx):
    """-> (place name, town, lat, lon, online_only)"""
    loc = _first(loc)
    if isinstance(loc, str):
        if looks_far(loc, ctx):
            return loc, loc.split(",")[0], None, None, False  # a town that isn't nearby: filtered out later
        return loc, town_from(loc, ctx), None, None, False
    if not isinstance(loc, dict):
        return "", "", None, None, False
    if "VirtualLocation" in _types(loc):
        return "", "", None, None, True
    addr = loc.get("address") or {}
    if isinstance(addr, list):
        addr = addr[0] if addr else {}
    if isinstance(addr, str):
        town = town_from(addr, ctx)
        street = addr
    else:
        town = clean_text(addr.get("addressLocality", "")).split(",")[0].strip()
        street = clean_text(addr.get("streetAddress", ""))
    geo = loc.get("geo") or {}
    name = clean_text(loc.get("name", "")) or street
    return name, town, geo.get("latitude"), geo.get("longitude"), False


def _ld_cost(offers, is_free) -> str:
    if is_free in (True, "true", "True"):
        return "Free"
    prices = []
    for o in offers if isinstance(offers, list) else [offers]:
        if isinstance(o, dict):
            for k in ("price", "lowPrice", "highPrice"):
                v = o.get(k)
                try:
                    if v not in (None, ""):
                        prices.append(float(str(v).replace("$", "").replace(",", "")))
                except ValueError:
                    pass
    if not prices:
        return ""
    lo, hi = min(prices), max(prices)
    if hi == 0:
        return "Free"
    fmt = lambda n: f"${n:g}"
    return fmt(lo) if lo == hi else f"{fmt(lo)}-{fmt(hi)}"


def read_jsonld(page_html: str, page_url: str, source: dict, ctx: dict) -> list[dict]:
    events = []
    for o in jsonld_events(page_html):
        status = str(o.get("eventStatus", ""))
        mode = str(o.get("eventAttendanceMode", ""))
        title = clean_text(o.get("name", ""))
        if not title or "Cancelled" in status or "Postponed" in status or is_cancelled("", title):
            continue
        if "Online" in mode and "Mixed" not in mode:
            continue  # online only: Lark is for going out
        start = parse_when(o.get("startDate"), ctx["tz"])
        if not start:
            continue
        end = parse_when(o.get("endDate"), ctx["tz"])
        place, town, lat, lon, online = _ld_location(o.get("location"), ctx)
        if online or not is_nearby(ctx, lat, lon, town):
            continue
        start_dt, all_day = start
        end_dt = end[0] if end else None
        if not in_window(start_dt, end_dt, ctx):
            continue
        link = o.get("url") if isinstance(o.get("url"), str) else page_url
        link = urllib.parse.urljoin(page_url, link)
        uid = short_id(link, o.get("startDate"), title)
        events.append(make_event(
            source["key"], uid, title, start_dt, all_day, end_dt, place=place,
            area=town or source.get("area") or ctx["area"], note=o.get("description", ""), link=link,
            cost=_ld_cost(o.get("offers"), o.get("isAccessibleForFree")),
            tag=find_tag(title, "", ",".join(_types(o)))))
    return events


# ---------------------------------------------------------------------------
# Calendar plugins with their own data feeds
# ---------------------------------------------------------------------------

def read_tribe(source: dict, ctx: dict) -> list[dict]:
    """The Events Calendar (WordPress). Its data feed also has prices and venues."""
    first, last = window(ctx)
    events, page, pages = [], 1, 1
    while page <= min(pages, 12):
        url = f"{source['url'].rstrip('/')}/wp-json/tribe/events/v1/events?" + urllib.parse.urlencode(
            {"start_date": str(first), "end_date": f"{last} 23:59:59", "per_page": 50, "page": page})
        try:
            data = fetch_json(url)
        except FetchError as err:
            if page == 1:
                raise SourceFailed(f"events feed: {err}") from err
            break
        pages = int(data.get("total_pages") or 1)
        for e in data.get("events", []):
            title = clean_text(e.get("title"))
            if not title or is_cancelled("", title):
                continue
            all_day = bool(e.get("all_day"))
            start = parse_when(e.get("start_date"), ctx["tz"])
            end = parse_when(e.get("end_date"), ctx["tz"])
            if not start:
                continue
            venue = e.get("venue") if isinstance(e.get("venue"), dict) else {}
            town = clean_text(venue.get("city", "")).split(",")[0].strip()
            if not is_nearby(ctx, venue.get("geo_lat"), venue.get("geo_lng"), town):
                continue
            cats = " ".join(c.get("name", "") for c in e.get("categories", []) if isinstance(c, dict))
            events.append(make_event(
                source["key"], str(e.get("id") or short_id(e.get("url"), e.get("start_date"))), title,
                start[0], all_day, end[0] if end else None, place=clean_text(venue.get("venue", "")),
                area=town or source.get("area") or ctx["area"], note=e.get("description", ""), link=e.get("url", ""),
                cost=clean_text(e.get("cost", "")) or "", extra_text=cats))
        page += 1
    return events


def read_localist(source: dict, ctx: dict) -> list[dict]:
    """Localist (many colleges and cities)."""
    events, page, pages = [], 1, 1
    while page <= min(pages, 10):
        url = f"{source['url'].rstrip('/')}/api/2/events?days={DAYS_AHEAD}&pp=100&page={page}"
        try:
            data = fetch_json(url)
        except FetchError as err:
            if page == 1:
                raise SourceFailed(f"events feed: {err}") from err
            break
        pages = int((data.get("page") or {}).get("total") or 1)
        for wrapper in data.get("events", []):
            e = wrapper.get("event", wrapper)
            title = clean_text(e.get("title"))
            if not title or e.get("experience") == "virtual" or is_cancelled(e.get("status", ""), title):
                continue
            geo = e.get("geo") or {}
            town = clean_text(geo.get("city", ""))
            if not is_nearby(ctx, geo.get("latitude"), geo.get("longitude"), town):
                continue
            types = " ".join(t.get("name", "") for t in (e.get("filters") or {}).get("event_types", []) if isinstance(t, dict))
            cost = "Free" if e.get("free") else clean_text(e.get("ticket_cost", ""))
            for inst in e.get("event_instances", []):
                i = inst.get("event_instance", inst)
                start = parse_when(i.get("start"), ctx["tz"])
                if not start:
                    continue
                all_day = bool(i.get("all_day")) or start[1]
                end = parse_when(i.get("end"), ctx["tz"])
                if not in_window(start[0], end[0] if end else None, ctx):
                    continue
                events.append(make_event(
                    source["key"], f"{e.get('id')}-{start[0]:%Y%m%d%H%M}", title, start[0], all_day,
                    end[0] if end else None, place=e.get("location_name") or e.get("address") or "",
                    area=town or source.get("area") or ctx["area"], note=e.get("description_text", ""),
                    link=e.get("localist_url") or e.get("url") or "", cost=cost or "", extra_text=types))
        page += 1
    return events


def read_squarespace(source: dict, ctx: dict) -> list[dict]:
    """Squarespace event pages have a hidden data version at ?format=json."""
    page_url = source["url"].split("?")[0]
    try:
        data = fetch_json(page_url + "?format=json")
    except FetchError as err:
        raise SourceFailed(str(err)) from err
    events = []
    for e in data.get("upcoming", []) or []:
        title = clean_text(e.get("title"))
        start = parse_when(e.get("startDate"), ctx["tz"])
        if not title or not start:
            continue
        end = parse_when(e.get("endDate"), ctx["tz"])
        loc = e.get("location") or {}
        address = f"{loc.get('addressLine1', '')}, {loc.get('addressLine2', '')}"
        town = town_from(address, ctx)
        if not is_nearby(ctx, loc.get("mapLat") or loc.get("markerLat"), loc.get("mapLng") or loc.get("markerLng"), town):
            continue
        if not in_window(start[0], end[0] if end else None, ctx):
            continue
        events.append(make_event(
            source["key"], str(e.get("id") or short_id(title, e.get("startDate"))), title, start[0], False,
            end[0] if end else None, place=loc.get("addressTitle") or loc.get("addressLine1") or "",
            area=town or source.get("area") or ctx["area"], note=e.get("excerpt") or e.get("body") or "",
            link=urllib.parse.urljoin(page_url, e.get("fullUrl") or "")))
    return events


def read_ticketmaster(source: dict, ctx: dict) -> list[dict]:
    """Ticketmaster's free Discovery API, searched by distance from the city.
    Only runs if a TICKETMASTER_KEY secret is set up on GitHub."""
    key = os.environ.get("TICKETMASTER_KEY")
    if not key:
        raise SourceFailed("no TICKETMASTER_KEY set up")
    first, last = window(ctx)
    radius_mi = max(1, round(ctx["radiusKm"] / 1.609))
    events = []
    for page in range(5):
        url = ("https://app.ticketmaster.com/discovery/v2/events.json?" + urllib.parse.urlencode({
            "apikey": key, "latlong": f"{ctx['lat']},{ctx['lon']}", "radius": radius_mi, "unit": "miles",
            "startDateTime": f"{first}T00:00:00Z", "endDateTime": f"{last}T23:59:59Z", "size": 200, "page": page,
            "sort": "date,asc"}))
        try:
            data = fetch_json(url, check_robots=False)
        except FetchError as err:
            if page == 0:
                raise SourceFailed(str(err)) from err
            break
        for e in (data.get("_embedded") or {}).get("events", []):
            dates = (e.get("dates") or {}).get("start") or {}
            if (e.get("dates") or {}).get("status", {}).get("code") in ("cancelled", "postponed"):
                continue
            if dates.get("dateTime"):
                start = parse_when(dates["dateTime"], ctx["tz"])
            elif dates.get("localDate"):
                start = parse_when(dates["localDate"] + ("T" + dates["localTime"] if dates.get("localTime") else ""), ctx["tz"])
            else:
                continue
            if not start:
                continue
            venue = ((e.get("_embedded") or {}).get("venues") or [{}])[0]
            loc = venue.get("location") or {}
            town = (venue.get("city") or {}).get("name", "")
            if not is_nearby(ctx, loc.get("latitude"), loc.get("longitude"), town):
                continue
            cls = " ".join(filter(None, [(c.get("segment") or {}).get("name", "") + " " + (c.get("genre") or {}).get("name", "")
                                          for c in e.get("classifications", [])]))
            prices = e.get("priceRanges") or []
            cost = ""
            if prices:
                lo, hi = min(p.get("min", 0) for p in prices), max(p.get("max", 0) for p in prices)
                cost = f"${lo:g}" if lo == hi else f"${lo:g}-${hi:g}"
            events.append(make_event(
                source["key"], e.get("id", short_id(e.get("url"))), e.get("name", ""), start[0], start[1],
                place=venue.get("name", ""), area=town or source.get("area") or ctx["area"], note=e.get("info") or e.get("pleaseNote") or "",
                link=e.get("url", ""), cost=cost, extra_text=cls))
        if page + 1 >= int((data.get("page") or {}).get("totalPages") or 1):
            break
    return events


# ---------------------------------------------------------------------------
# Reading any source
# ---------------------------------------------------------------------------

def read_ical_pages(source: dict, ctx: dict) -> list[dict]:
    """One calendar file, or several pages of one if the source has a "page"
    pattern like ".../page/{n}/?ical=1"."""
    events, ids = [], set()
    for n in range(1, 9 if source.get("page") else 2):
        url = source["url"] if n == 1 else source["page"].format(n=n)
        try:
            _, _, text = fetch(url, accept="text/calendar,*/*")
        except FetchError:
            if n == 1:
                raise
            break
        if n > 1 and "BEGIN:VCALENDAR" not in text[:2000]:
            break  # past the last page
        new = [e for e in read_ical(text, source, ctx) if e["id"] not in ids]
        ids.update(e["id"] for e in new)
        events += new
        if n > 1 and not new:
            break
    return events


def read_source(source: dict, ctx: dict) -> list[dict]:
    """Read one source of any type. Raises SourceFailed if it can't."""
    kind = source.get("type", "ical")
    if source.get("strict"):
        ctx = {**ctx, "strict": True}
    try:
        if kind == "ical":
            events = read_ical_pages(source, ctx)
        elif kind == "jsonld":
            final, _, text = fetch(source["url"], accept="text/html,*/*")
            events = read_jsonld(text, final, source, ctx)
        elif kind == "tribe":
            events = read_tribe(source, ctx)
        elif kind == "localist":
            events = read_localist(source, ctx)
        elif kind == "squarespace":
            events = read_squarespace(source, ctx)
        elif kind == "ticketmaster":
            events = read_ticketmaster(source, ctx)
        else:
            raise SourceFailed(f"unknown source type {kind!r}")
    except FetchError as err:
        raise SourceFailed(str(err)) from err
    return events[:MAX_EVENTS_PER_SOURCE]


# ---------------------------------------------------------------------------
# The detector: look at a page and find every event format it offers
# ---------------------------------------------------------------------------

HREF_RE = re.compile(r"<a\b[^>]*?href=[\"']([^\"'#][^\"']*)[\"'][^>]*>(.*?)</a>", re.S | re.I)
ICAL_HREF = re.compile(r"(\.ics(\?|$)|^webcal:|[?&](ical|ics)=1|/ical/?(\?|$)|outlook-ical|ical\.php|format=ical|/feed/ical|\.ical(\?|$)|ical_subscribe|icalendar\.aspx|/ics/|mec-ical-feed|ics_feed)", re.I)
EVENT_WORDS = re.compile(r"\b(events?|calendar|shows?|concerts?|what'?s[ -]?on|happenings|schedule|line-?up|upcoming|gigs|performances|programs|activities|live[ -]music|tickets)\b", re.I)
SKIP_LINK = re.compile(r"\.(jpg|jpeg|png|gif|pdf|zip|mp3|mp4|docx?)(\?|$)|^(mailto|tel|javascript):", re.I)
# Ticket sites whose venue pages carry hidden event tags.
TICKET_HOSTS = ("etix.com", "dice.fm", "seetickets.us", "ticketweb.com", "tixr.com", "showclix.com",
                "ticketleap.com", "simpletix.com", "thundertix.com", "purplepass.com", "universe.com", "bandsintown.com")
# Not used, on purpose (see PLAN rules): sites that forbid collecting, or social networks.
NEVER_HOSTS = ("facebook.com", "instagram.com", "fb.me", "fb.com", "x.com", "twitter.com", "tiktok.com", "ticketmaster.com",
               "livenation.com", "axs.com", "youtube.com", "youtu.be", "linkedin.com", "yelp.com", "maps.google.com",
               "goo.gl", "maps.app.goo.gl", "wa.me", "threads.net", "pinterest.com",
               "meetup.com", "nextdoor.com")
NEVER_WORDS = ("eventbrite.", "tripadvisor.", "google.com/maps")


def banned(url: str) -> bool:
    """Sites Lark doesn't collect from (see PLAN rules): ones that forbid it, and social networks."""
    host = site_of(url)
    low = url.lower()
    return any(host == d or host.endswith("." + d) for d in NEVER_HOSTS) or any(w in low for w in NEVER_WORDS)


def _gcal_ids(page_html: str) -> list[str]:
    ids = []
    for m in re.finditer(r"calendar\.google\.com/calendar/(?:u/\d+/)?embed\?([^\"'\s>]+)", page_html):
        q = urllib.parse.parse_qs(html_unescape(m.group(1)))
        ids += q.get("src", [])
    for m in re.finditer(r"calendar\.google\.com/calendar/ical/([^/\"']+)/public/", page_html):
        ids.append(urllib.parse.unquote(m.group(1)))
    for m in re.finditer(r"calendar\.google\.com/calendar/(?:u/\d+/?)?(?:r\?|\?)cid=([A-Za-z0-9_=%-]+)", page_html):
        try:
            import base64
            raw = urllib.parse.unquote(m.group(1))
            ids.append(base64.b64decode(raw + "=" * (-len(raw) % 4)).decode())
        except Exception:
            pass
    return list(dict.fromkeys(i for i in ids if "@" in i or "." in i))


def html_unescape(s: str) -> str:
    import html as _html
    return _html.unescape(s)


def detect(page_url: str, page_html: str) -> tuple[list[dict], list[str]]:
    """Look at one page. Returns (candidate sources, links worth checking next)."""
    cands: list[dict] = []
    origin = "{0.scheme}://{0.netloc}".format(urllib.parse.urlsplit(page_url))
    low = page_html.lower()

    if jsonld_events(page_html):
        cands.append({"type": "jsonld", "url": page_url})
    if "tribe-events" in low or "the-events-calendar" in low:
        cands.append({"type": "tribe", "url": origin})
    if "tribe-events" in low or "the-events-calendar" in low:
        cands.append({"type": "ical", "url": origin + "/?post_type=tribe_events&ical=1&eventDisplay=list"})
    if "sidearm" in low:  # college athletics sites
        cands.append({"type": "ical", "url": origin + "/calendar.ashx/calendar.ics"})
    if "modern-events-calendar" in low or "mec-events" in low:
        cands.append({"type": "ical", "url": origin + "/?mec-ical-feed=1"})
    if "/plugins/events-manager/" in low:
        cands.append({"type": "ical", "url": origin + "/events.ics"})
    if "ai1ec" in low:
        cands.append({"type": "ical", "url": origin + "/?plugin=all-in-one-event-calendar&controller=ai1ec_exporter_controller&action=export_events"})
    for name in re.findall(r"data-tockify-calendar=[\"']([\w-]+)", page_html):
        cands.append({"type": "ical", "url": f"https://tockify.com/api/feeds/ics/{name}"})
    if "trumba" in low:
        for name in re.findall(r"webName\s*:\s*[\"']([\w.-]+)[\"']", page_html):
            cands.append({"type": "ical", "url": f"https://www.trumba.com/calendars/{name}.ics"})
    if "localist" in low and ("/api/2/" in low or "localist.com" in low or "localist-widget" in low):
        cands.append({"type": "localist", "url": origin})
    if "squarespace" in low and ("eventlist" in low or "sqs-events" in low):
        cands.append({"type": "squarespace", "url": page_url})
    for gid in _gcal_ids(page_html):
        cands.append({"type": "ical", "url": f"https://calendar.google.com/calendar/ical/{urllib.parse.quote(gid, safe='')}/public/basic.ics"})
    for m in re.finditer(r"<link[^>]+type=[\"']text/calendar[\"'][^>]*href=[\"']([^\"']+)", page_html, re.I):
        cands.append({"type": "ical", "url": urllib.parse.urljoin(page_url, html_unescape(m.group(1)))})

    next_links: list[tuple[int, str]] = []
    for href, text in HREF_RE.findall(page_html):
        href = html_unescape(href.strip())
        if SKIP_LINK.search(href):
            continue
        url = urllib.parse.urljoin(page_url, href.replace("webcal://", "https://"))
        if not url.startswith("http") or banned(url):
            continue
        if ICAL_HREF.search(href):
            cands.append({"type": "ical", "url": url})
            continue
        host = site_of(url)
        if any(host == t or host.endswith("." + t) for t in TICKET_HOSTS):
            path = urllib.parse.urlsplit(url).path.lower()
            if re.search(r"/(v|venue|venues|o|org|organizer|organizers|e)/", path) or host.endswith("bandsintown.com"):
                cands.append({"type": "jsonld", "url": url})
            continue
        label = clean_text(text)
        if base_domain(url) == base_domain(page_url) and (EVENT_WORDS.search(label) or EVENT_WORDS.search(urllib.parse.urlsplit(url).path.replace("-", " ").replace("/", " "))):
            depth = urllib.parse.urlsplit(url).path.strip("/").count("/")
            score = depth * 2 + (0 if EVENT_WORDS.search(label) else 1) + (0 if site_of(url) == site_of(page_url) else 1)
            next_links.append((score, url.split("#")[0]))

    seen, unique = set(), []
    for c in cands:
        if c["url"] not in seen:
            seen.add(c["url"])
            unique.append(c)
    links = [u for _, u in sorted(set(next_links)) if u.rstrip("/") != page_url.rstrip("/")]
    return unique, list(dict.fromkeys(links))
