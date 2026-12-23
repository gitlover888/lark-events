"""
Checks for the scout and collector. No internet needed: the tests swap in
a small fake internet with made-up websites.

Run from this folder:
    python -m unittest test_lark.py

GitHub runs these before every nightly run. If one fails, that night's run
stops and the events from the night before stay up.
"""

import json
import shutil
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).parent))
import ai_picks  # noqa: E402
import collect  # noqa: E402
import common  # noqa: E402
import formats  # noqa: E402
import scout  # noqa: E402

TZ = ZoneInfo("America/New_York")
TODAY = common.local_now(TZ).date()
CTX = {"slug": "testville", "tz": TZ, "lat": 36.07, "lon": -79.79, "radiusKm": 40,
       "towns": ["Greensboro", "High Point", "Jamestown"], "area": "Greensboro"}
SRC = {"key": "test", "name": "Test"}


def day(n: int) -> date:
    return TODAY + timedelta(days=n)


def ical_day(n: int, time: str = "") -> str:
    return day(n).strftime("%Y%m%d") + (f"T{time}" if time else "")


class FakeWeb:
    """A pretend internet: {url: text} or {url: (status, text)}. Anything else is a 404."""

    def __init__(self, pages: dict):
        self.pages = pages
        self.asked: list[str] = []

    def __call__(self, url, timeout=None, data=None, accept="*/*", headers=None):
        self.asked.append(url)
        for key, value in self.pages.items():
            if url == key or (key.endswith("*") and url.startswith(key[:-1])):
                status, text = value if isinstance(value, tuple) else (200, value)
                return status, url, "text/html", text
        return 404, url, "text/html", "not found"


def use_web(pages: dict):
    web = FakeWeb(pages)
    common._robots.clear()
    return mock.patch.object(common, "_raw_get", web), web


# ---------------------------------------------------------------------------
# Calendar files
# ---------------------------------------------------------------------------

def calendar(*events: str) -> str:
    return "BEGIN:VCALENDAR\nVERSION:2.0\n" + "".join(events) + "END:VCALENDAR\n"


def vevent(**fields) -> str:
    lines = ["BEGIN:VEVENT"] + [f"{k.replace('_', '-').replace('--', ';')}:{v}" for k, v in fields.items()] + ["END:VEVENT"]
    return "\n".join(lines) + "\n"


class CalendarFiles(unittest.TestCase):
    def read(self, text):
        return formats.read_ical(text, SRC, CTX)

    def test_normal_event_with_place_price_and_town(self):
        text = calendar(
            "BEGIN:VEVENT\n"
            f"DTSTART;TZID=America/New_York:{ical_day(2, '193000')}\n"
            f"DTEND;TZID=America/New_York:{ical_day(2, '213000')}\n"
            "UID:111-222@example.edu\nSUMMARY:Jazz Night\n"
            "DESCRIPTION:Tickets $10 or $15 at the door. All ages welcome.\\n\\nAdd to calendar Google Calendar\n"
            "URL:https://example.edu/jazz\n"
            "LOCATION:Tew Recital Hall\\, 100 McIver St.\\, High Point\\, North Carolina\n"
            "CATEGORIES:Music Performance/Concert\nEND:VEVENT\n")
        jazz = self.read(text)[0]
        self.assertEqual((jazz["date"], jazz["start"], jazz["end"]), (day(2).isoformat(), "19:30", "21:30"))
        self.assertEqual((jazz["place"], jazz["area"]), ("Tew Recital Hall, 100 McIver St.", "High Point"))
        self.assertEqual((jazz["cost"], jazz["age"], jazz["tag"]), ("$10-$15", "All ages", "music"))
        self.assertNotIn("Add to calendar", jazz["note"])
        self.assertEqual(jazz["id"], "test-111-222")

    def test_world_time_becomes_local_time(self):
        # 00:00 UTC is 7 PM the day before in winter, 8 PM in summer.
        e = self.read(calendar(vevent(DTSTART=ical_day(3, "000000Z"), UID="z1", SUMMARY="Late Talk")))[0]
        self.assertEqual(e["date"], day(2).isoformat())
        self.assertIn(e["start"], ("19:00", "20:00"))

    def test_all_day_multi_day(self):
        e = self.read(calendar(vevent(DTSTART__VALUE_DATE=ical_day(1), DTEND__VALUE_DATE=ical_day(4), UID="f", SUMMARY="Art Fair",
                                      DESCRIPTION="Free and open to the public.")))[0]
        self.assertEqual((e["date"], e.get("endDate"), e["start"], e["cost"]), (day(1).isoformat(), day(3).isoformat(), "", "Free"))

    def test_cancelled_nameless_and_past_events_are_skipped(self):
        text = calendar(
            vevent(DTSTART=ical_day(1, "100000"), UID="a", SUMMARY="Poetry Reading", STATUS="CANCELLED"),
            vevent(DTSTART=ical_day(1, "100000"), UID="b", SUMMARY="CANCELED: Glee Club"),
            vevent(DTSTART=ical_day(1, "100000"), UID="c"),
            vevent(DTSTART=ical_day(-3, "100000"), UID="d", SUMMARY="Last Week"),
            vevent(DTSTART=ical_day(1, "100000"), UID="e", SUMMARY="Still On"))
        self.assertEqual([e["title"] for e in self.read(text)], ["Still On"])

    def test_weekly_repeating_event_with_a_skipped_and_an_edited_week(self):
        start = day(-14)
        text = calendar(
            vevent(DTSTART=start.strftime("%Y%m%dT183000"), RRULE="FREQ=WEEKLY", UID="run@club",
                   SUMMARY="Run Club", EXDATE=(start + timedelta(days=21)).strftime("%Y%m%dT183000")),
            vevent(DTSTART=(start + timedelta(days=28)).strftime("%Y%m%dT190000"), UID="run@club",
                   RECURRENCE_ID=(start + timedelta(days=28)).strftime("%Y%m%dT183000"), SUMMARY="Run Club (late start)"))
        events = self.read(text)
        dates = {e["date"]: e for e in events}
        self.assertNotIn((start + timedelta(days=21)).isoformat(), [e["date"] for e in events if e["title"] == "Run Club"])
        self.assertEqual(dates[(start + timedelta(days=28)).isoformat()]["title"], "Run Club (late start)")
        self.assertEqual(sum(1 for e in events if e["date"] == (start + timedelta(days=28)).isoformat()), 1)
        self.assertTrue(all(e["date"] >= TODAY.isoformat() for e in events))
        self.assertGreaterEqual(len(events), 7)  # about 8 weeks ahead, minus the skipped one

    def test_monthly_second_tuesday(self):
        hits = formats.expand_rrule(datetime(2026, 1, 13, 19), "FREQ=MONTHLY;BYDAY=2TU", set(), date(2026, 2, 1), date(2026, 4, 30))
        self.assertEqual([h.date() for h in hits], [date(2026, 2, 10), date(2026, 3, 10), date(2026, 4, 14)])

    def test_last_saturday_and_count(self):
        hits = formats.expand_rrule(datetime(2026, 1, 31, 10), "FREQ=MONTHLY;BYDAY=-1SA;COUNT=3", set(), date(2026, 1, 1), date(2026, 12, 31))
        self.assertEqual([h.date() for h in hits], [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 28)])

    def test_every_other_week_on_two_days_until(self):
        hits = formats.expand_rrule(datetime(2026, 3, 2, 9), "FREQ=WEEKLY;INTERVAL=2;BYDAY=MO,WE;UNTIL=20260320T000000Z",
                                    set(), date(2026, 3, 1), date(2026, 4, 30))
        self.assertEqual([h.day for h in hits], [2, 4, 16, 18])


# ---------------------------------------------------------------------------
# Hidden event tags
# ---------------------------------------------------------------------------

def page_with(*objects, raw: str = "") -> str:
    blocks = "".join(f'<script type="application/ld+json">{json.dumps(o)}</script>' for o in objects)
    return f"<html><head>{blocks}{raw}</head><body>hi</body></html>"


class HiddenEventTags(unittest.TestCase):
    def read(self, page, url="https://venue.example/events"):
        return formats.read_jsonld(page, url, SRC, CTX)

    def test_graph_and_list_formats(self):
        page = page_with(
            {"@context": "https://schema.org", "@graph": [
                {"@type": "MusicEvent", "name": "Band &amp; Friends", "startDate": f"{day(3)}T20:00:00-05:00",
                 "location": {"@type": "Place", "name": "The Hall", "address": {"addressLocality": "Greensboro"}},
                 "offers": {"price": "15.00"}, "url": "/e/band"}]},
            {"@type": "ItemList", "itemListElement": [
                {"@type": "ListItem", "item": {"@type": "Event", "name": "Trivia", "startDate": str(day(5)),
                                               "isAccessibleForFree": True}}]})
        events = self.read(page)
        band = next(e for e in events if e["title"] == "Band & Friends")
        self.assertEqual((band["start"], band["place"], band["cost"], band["tag"]), ("20:00", "The Hall", "$15", "music"))
        self.assertEqual(band["link"], "https://venue.example/e/band")
        trivia = next(e for e in events if e["title"] == "Trivia")
        self.assertEqual((trivia["start"], trivia["cost"]), ("", "Free"))

    def test_skips_cancelled_online_far_away_and_past(self):
        page = page_with([
            {"@type": "Event", "name": "Gone", "startDate": f"{day(2)}T19:00", "eventStatus": "https://schema.org/EventCancelled"},
            {"@type": "Event", "name": "Zoom Talk", "startDate": f"{day(2)}T19:00",
             "eventAttendanceMode": "https://schema.org/OnlineEventAttendanceMode"},
            {"@type": "Event", "name": "In Denver", "startDate": f"{day(2)}T19:00",
             "location": {"geo": {"latitude": 39.74, "longitude": -104.99}}},
            {"@type": "Event", "name": "In Charlotte", "startDate": f"{day(2)}T19:00",
             "location": {"address": {"addressLocality": "Charlotte"}}},
            {"@type": "Event", "name": "Last Month", "startDate": f"{day(-30)}T19:00"},
            {"@type": "Event", "name": "Nearby", "startDate": f"{day(2)}T19:00",
             "location": {"geo": {"latitude": 36.0, "longitude": -79.9}}}])
        self.assertEqual([e["title"] for e in self.read(page)], ["Nearby"])

    def test_sloppy_json_still_reads(self):
        raw = ('<script type="application/ld+json">{"@type":"ComedyEvent","name":"Open Mic",'
               f'"startDate":"{day(1)}T21:00:00Z",}}</script>')
        events = self.read(page_with(raw=raw))
        self.assertEqual((events[0]["title"], events[0]["tag"]), ("Open Mic", "comedy"))


# ---------------------------------------------------------------------------
# Calendar plugins
# ---------------------------------------------------------------------------

class CalendarPlugins(unittest.TestCase):
    def test_the_events_calendar(self):
        page1 = {"total_pages": 2, "events": [{"id": 7, "title": "Brewery Bingo", "start_date": f"{day(1)} 19:00:00",
                                                "end_date": f"{day(1)} 21:00:00", "all_day": False, "cost": "Free",
                                                "url": "https://brew.example/event/bingo", "description": "<p>Fun</p>",
                                                "venue": {"venue": "Taproom", "city": "Jamestown"},
                                                "categories": [{"name": "Games"}]}]}
        page2 = {"total_pages": 2, "events": [{"id": 8, "title": "Far Away Fest", "start_date": f"{day(2)} 12:00:00",
                                                "end_date": f"{day(2)} 18:00:00", "venue": {"city": "Atlanta", "geo_lat": 33.7, "geo_lng": -84.4}}]}
        patch, _ = use_web({
            "https://brew.example/wp-json/tribe/events/v1/events?start_date=*": (200, "x"),
        })
        pages = iter([json.dumps(page1), json.dumps(page2)])
        def fake(url, **kw):
            if "robots.txt" in url:
                return 404, url, "", ""
            return 200, url, "application/json", next(pages)
        with mock.patch.object(common, "_raw_get", fake):
            common._robots.clear()
            events = formats.read_tribe({"key": "brew", "url": "https://brew.example"}, CTX)
        self.assertEqual([(e["title"], e["area"], e["end"], e["cost"]) for e in events], [("Brewery Bingo", "Jamestown", "21:00", "Free")])

    def test_localist(self):
        data = {"page": {"total": 1}, "events": [{"event": {
            "id": 55, "title": "Planetarium Show", "location_name": "Science Hall", "description_text": "Stars.",
            "localist_url": "https://cal.example/event/55", "free": True, "geo": {"city": "Greensboro"},
            "event_instances": [{"event_instance": {"start": f"{day(4)}T18:00:00-05:00", "end": None}},
                                {"event_instance": {"start": f"{day(11)}T18:00:00-05:00"}}]}},
            {"event": {"id": 56, "title": "Webinar", "experience": "virtual",
                       "event_instances": [{"event_instance": {"start": f"{day(4)}T18:00:00-05:00"}}]}}]}
        patch, _ = use_web({"https://cal.example/api/2/events*": json.dumps(data)})
        with patch:
            events = formats.read_localist({"key": "cal", "url": "https://cal.example"}, CTX)
        self.assertEqual([(e["title"], e["date"], e["cost"]) for e in events],
                         [("Planetarium Show", day(4).isoformat(), "Free"), ("Planetarium Show", day(11).isoformat(), "Free")])

    def test_squarespace(self):
        ms = lambda d, h: int(datetime(d.year, d.month, d.day, h, tzinfo=TZ).timestamp() * 1000)
        data = {"upcoming": [{"id": "abc", "title": "Pottery Night", "startDate": ms(day(6), 18), "endDate": ms(day(6), 20),
                              "location": {"addressTitle": "Clay Studio", "addressLine2": "Greensboro, NC, 27401"},
                              "fullUrl": "/events/pottery"}]}
        patch, _ = use_web({"https://studio.example/events?format=json": json.dumps(data)})
        with patch:
            events = formats.read_squarespace({"key": "studio", "url": "https://studio.example/events"}, CTX)
        self.assertEqual((events[0]["title"], events[0]["start"], events[0]["end"], events[0]["place"], events[0]["link"]),
                         ("Pottery Night", "18:00", "20:00", "Clay Studio", "https://studio.example/events/pottery"))


# ---------------------------------------------------------------------------
# The detector
# ---------------------------------------------------------------------------

class Detector(unittest.TestCase):
    def test_finds_every_kind_of_listing_and_skips_banned_sites(self):
        page = (
            '<html><head><link rel="stylesheet" href="/wp-content/plugins/the-events-calendar/x.css"></head><body>'
            '<a href="/events/">Upcoming Events</a> <a href="/about">About us</a>'
            '<a href="webcal://club.example/cal.ics">Subscribe</a>'
            '<iframe src="https://calendar.google.com/calendar/embed?src=club%40gmail.com&amp;ctz=America/New_York"></iframe>'
            '<a href="https://www.etix.com/ticket/v/1234/the-club">Tickets</a>'
            '<a href="https://www.eventbrite.com/o/club-123">Eventbrite</a>'
            '<a href="https://www.facebook.com/club/events">Facebook</a>'
            '<a href="https://calendar.club.example/">Calendar</a></body></html>')
        cands, links = formats.detect("https://club.example/", page)
        kinds = {(c["type"], c["url"]) for c in cands}
        self.assertIn(("tribe", "https://club.example"), kinds)
        self.assertIn(("ical", "https://club.example/cal.ics"), kinds)
        self.assertIn(("ical", "https://calendar.google.com/calendar/ical/club%40gmail.com/public/basic.ics"), kinds)
        self.assertIn(("jsonld", "https://www.etix.com/ticket/v/1234/the-club"), kinds)
        self.assertFalse(any("eventbrite" in u or "facebook" in u for _, u in kinds))
        self.assertEqual(links[0], "https://club.example/events/")
        self.assertIn("https://calendar.club.example/", links)
        self.assertNotIn("https://club.example/about", links)


# ---------------------------------------------------------------------------
# The whole thing: scout a made-up city, then collect it
# ---------------------------------------------------------------------------

class WholeSystem(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "cities").mkdir()
        (self.tmp / "cities" / "testville.json").write_text(json.dumps({"name": "Testville, NC", "radiusKm": 30}))
        self.patches = [mock.patch.object(common, "CITIES_DIR", self.tmp / "cities"),
                        mock.patch.object(common, "DATA_DIR", self.tmp / "data"),
                        mock.patch.object(common, "ROOT", self.tmp),
                        mock.patch.object(scout, "DATA_DIR", self.tmp / "data"),
                        mock.patch.object(collect, "DATA_DIR", self.tmp / "data"),
                        mock.patch.object(collect, "ROOT", self.tmp)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        shutil.rmtree(self.tmp)

    def web(self):
        venues = {"elements": [
            {"tags": {"amenity": "bar", "name": "The Blind Tiger", "website": "https://tiger.example"}},
            {"tags": {"craft": "brewery", "name": "Hop Shop", "website": "hop.example"}},
            {"tags": {"amenity": "library", "name": "Main Library", "contact:website": "https://library.example/"}},
            {"tags": {"amenity": "pub", "name": "Second Tiger Entrance", "website": "https://www.tiger.example/"}},
            {"tags": {"amenity": "cinema", "name": "Social Only", "website": "https://facebook.com/socialonly"}},
        ]}
        towns = {"elements": [{"tags": {"name": "Testville"}}, {"tags": {"name": "Greensboro"}}]}
        tiger_events = page_with({"@type": "MusicEvent", "name": "Tiger Live", "startDate": f"{day(2)}T21:00:00-05:00",
                                  "location": {"name": "The Blind Tiger", "address": {"addressLocality": "Greensboro"}}})
        hop_ics = calendar(vevent(DTSTART=day(-7).strftime("%Y%m%dT190000"), RRULE="FREQ=WEEKLY", UID="trivia@hop",
                                  SUMMARY="Trivia Night", LOCATION="Hop Shop\\, 1 Main St\\, Greensboro"))
        pages = {
            "https://nominatim.openstreetmap.org/search*": json.dumps([{"lat": "36.07", "lon": "-79.79"}]),
            "https://timeapi.io/*": json.dumps({"timeZone": "America/New_York"}),
            "https://tiger.example": '<a href="/calendar">Calendar</a>',
            "https://tiger.example/calendar": tiger_events,
            "https://hop.example": '<a href="https://hop.example/trivia.ics">Add our calendar</a>',
            "https://hop.example/trivia.ics": hop_ics,
            "https://library.example/": "<p>Hours: 9 to 5</p>",
            "https://www.uncg.edu/*": (500, "down"),
        }
        web = FakeWeb(pages)

        def fake(url, timeout=None, data=None, accept="*/*", headers=None):
            if "overpass" in url:
                web.asked.append(url)
                asked_for_towns = b"place" in (data or b"")
                return 200, url, "application/json", json.dumps(towns if asked_for_towns else venues)
            return web(url, timeout, data, accept, headers)
        common._robots.clear()
        return mock.patch.object(common, "_raw_get", fake), web

    def test_scout_then_collect(self):
        patch, web = self.web()
        with patch:
            self.assertEqual(scout.main(["--force"]), 0)
            found = json.loads((self.tmp / "data" / "testville" / "sources.json").read_text())
            by_site = {s["site"]: s for s in found["sources"]}
            self.assertEqual(set(by_site), {"tiger.example", "hop.example"})
            self.assertEqual(by_site["tiger.example"]["type"], "jsonld")
            self.assertEqual(by_site["hop.example"]["type"], "ical")
            self.assertEqual(found["sitesVisited"], 3)  # tiger, hop, library (facebook skipped, tiger counted once)
            self.assertFalse(any("facebook" in u for u in web.asked))

            collect.main()
        out = json.loads((self.tmp / "events.json").read_text())
        titles = [e["title"] for e in out["events"]]
        self.assertIn("Tiger Live", titles)
        self.assertGreaterEqual(titles.count("Trivia Night"), 7)
        self.assertTrue(all(e["status"] == "confirmed" for e in out["events"]))
        self.assertTrue((self.tmp / "run-log.json").exists())

    def test_rescout_skips_dead_sites(self):
        patch, web = self.web()
        with patch:
            scout.main(["--force"])
        patch, web = self.web()
        with patch:
            scout.main(["--force"])
        self.assertNotIn("https://library.example/", web.asked)  # nothing there last time


# ---------------------------------------------------------------------------
# Merging runs
# ---------------------------------------------------------------------------

def ev(title, d, start="19:00", source="a"):
    return {"id": f"{source}-{title}-{d}", "title": title, "date": d, "start": start, "from": source}


class Merging(unittest.TestCase):
    SOURCES = [{"key": "a"}, {"key": "b"}]

    def test_failed_source_keeps_old_events_as_unconfirmed(self):
        prev = {"events": [ev("Old Show", day(2).isoformat())]}
        events, status = collect.merge({"a": None, "b": []}, prev, TODAY, self.SOURCES, "now")
        self.assertEqual([(e["title"], e["status"]) for e in events], [("Old Show", "unconfirmed")])
        self.assertEqual(status["a"]["failsInARow"], 1)

    def test_first_seen_survives_and_duplicates_merge(self):
        first, _ = collect.merge({"a": [ev("Show", day(2).isoformat())], "b": []}, {}, TODAY, self.SOURCES, "run1")
        second, _ = collect.merge({"a": [ev("Show", day(2).isoformat())], "b": [ev("SHOW!", day(2).isoformat(), source="b")]},
                                  {"events": first}, TODAY, self.SOURCES, "run2")
        self.assertEqual(len(second), 1)
        self.assertEqual((second[0]["firstSeen"], second[0]["lastChecked"], second[0]["from"]), ("run1", "run2", "a"))

    def test_closures_and_deadlines_are_not_events(self):
        found = [ev("Library Closed - Christmas", day(1).isoformat()), ev("Registration Deadline", day(1).isoformat()),
                 ev("Closing Reception: Spring Show", day(1).isoformat()), ev("Final Exams", day(2).isoformat())]
        events, _ = collect.merge({"a": found, "b": []}, {}, TODAY, self.SOURCES, "now")
        self.assertEqual([e["title"] for e in events], ["Closing Reception: Spring Show"])

    def test_online_birthdays_and_away_games_are_skipped(self):
        found = [ev("Reiki Meditation (online)", day(1).isoformat()), ev("Lisa's Birthday", day(1).isoformat()),
                 ev("Greensboro College At Methodist University", day(1).isoformat()),
                 ev("Women's Basketball vs Furman University", day(2).isoformat()),
                 ev("Live Music at The Blind Tiger", day(2).isoformat())]
        events, _ = collect.merge({"a": found, "b": []}, {}, TODAY, self.SOURCES, "now")
        self.assertEqual([e["title"] for e in events], ["Live Music at The Blind Tiger", "Women's Basketball vs Furman University"])

    def test_free_in_the_name_counts_but_not_gluten_free(self):
        evs = [dict(ev("Free Yoga in the Park", day(1).isoformat()), cost="?"),
               dict(ev("Gluten-Free Baking Class", day(1).isoformat()), cost="?")]
        self.assertEqual([e["cost"] for e in collect.likely_free(evs, {"kind": "amenity=bar"})], ["Free", "?"])

    def test_school_breaks_and_online_places_are_dropped(self):
        found = [ev("Winter Break", day(1).isoformat()), dict(ev("Parenting Talk", day(1).isoformat()), place="Online-Zoom"),
                 ev("Jazz Night", day(1).isoformat())]
        events, _ = collect.merge({"a": found, "b": []}, {}, TODAY, [{"key": "a"}, {"key": "b"}], "now")
        self.assertEqual([e["title"] for e in events], ["Jazz Night"])

    def test_library_and_park_events_without_a_price_are_likely_free(self):
        evs = [{"title": "Storytime", "cost": "?"}, {"title": "Book Sale", "cost": "$5"}]
        lib = collect.likely_free(evs, {"kind": "amenity=library"})
        self.assertEqual([e["cost"] for e in lib], ["Likely free", "$5"])
        bar = collect.likely_free(evs, {"kind": "amenity=bar"})
        self.assertEqual([e["cost"] for e in bar], ["?", "$5"])

    def test_past_and_far_events_dropped(self):
        found = [ev("Yesterday", day(-1).isoformat()), ev("Too Far", day(90).isoformat()), ev("Soon", day(1).isoformat())]
        events, _ = collect.merge({"a": found, "b": []}, {}, TODAY, self.SOURCES, "now")
        self.assertEqual([e["title"] for e in events], ["Soon"])


class SmallParts(unittest.TestCase):
    def test_busy_map_servers_are_retried(self):
        calls = []
        def fake(url, **kw):
            calls.append(url)
            if "robots" in url:
                return 404, url, "", ""
            if len(calls) < 3:
                return 429, url, "text/html", "<html>Too Many Requests</html>"
            return 200, url, "application/json", json.dumps({"elements": [{"tags": {"name": "X"}}]})
        with mock.patch.object(common, "_raw_get", fake), mock.patch.object(scout, "OVERPASS_WAIT", 0):
            self.assertEqual(scout.overpass("q"), [{"tags": {"name": "X"}}])


    def test_calendar_plugin_addresses_have_no_spaces(self):
        asked = []
        def fake(url, **kw):
            asked.append(url)
            return 200, url, "application/json", json.dumps({"total_pages": 1, "events": []})
        with mock.patch.object(common, "_raw_get", fake):
            common._robots.clear()
            formats.read_tribe({"key": "x", "url": "https://x.example/"}, CTX)
        self.assertTrue(asked and all(" " not in u for u in asked))

    def test_away_games_in_other_cities_are_dropped(self):
        text = calendar(
            vevent(DTSTART=ical_day(2, "190000"), UID="h", SUMMARY="vs. Elon", LOCATION="Greensboro\\, N.C."),
            vevent(DTSTART=ical_day(3, "190000"), UID="a", SUMMARY="at Duke", LOCATION="Durham\\, N.C."),
            vevent(DTSTART=ical_day(4, "190000"), UID="c", SUMMARY="Holiday Show", LOCATION="Corbett Sports Center"),
            vevent(DTSTART=ical_day(5, "190000"), UID="d", SUMMARY="Gala", LOCATION="1 Main St\\, High Point\\, NC 27260"))
        titles = [e["title"] for e in formats.read_ical(text, SRC, CTX)]
        self.assertEqual(titles, ["vs. Elon", "Holiday Show", "Gala"])

    def test_more_calendar_systems_are_spotted(self):
        page = ('<script src="https://x.sidearmsports.com/a.js"></script>'
                '<div data-tockify-calendar="gsojazz"></div>'
                '<a href="https://lib.libcal.com/ical_subscribe.php?src=p&cid=123">iCal</a>')
        urls = {c["url"] for c in formats.detect("https://goteam.example/", page)[0]}
        self.assertIn("https://goteam.example/calendar.ashx/calendar.ics", urls)
        self.assertIn("https://tockify.com/api/feeds/ics/gsojazz", urls)
        self.assertIn("https://lib.libcal.com/ical_subscribe.php?src=p&cid=123", urls)

    def test_nearest_town(self):
        ctx = {"townPoints": [["Greensboro", 36.07, -79.79], ["Elon", 36.10, -79.51]]}
        self.assertEqual(scout.nearest_town(36.09, -79.53, ctx), "Elon")
        self.assertEqual(scout.nearest_town(None, None, ctx), "")


class CityFiles(unittest.TestCase):
    def test_the_real_city_files_load(self):
        cities = common.load_cities()
        self.assertTrue(cities)
        self.assertEqual(sum(1 for c in cities if c.get("default")), 1)
        for c in cities:
            ZoneInfo(c.get("timezone", "UTC"))


class AIPicks(unittest.TestCase):
    """The AI's picks only count if their own page backs them up."""

    def page(self, html):
        return lambda url: html

    def test_good_dated_pick_is_kept(self):
        d = day(3)
        html = f"<h1>Jazz Night at The Quarter</h1><p>{d.strftime('%B')} {d.day}, 8pm</p>"
        pick = {"title": "Jazz Night", "date": d.isoformat(), "url": "https://quarter.example/events"}
        self.assertEqual(ai_picks.check_pick(pick, TODAY, self.page(html)), "")

    def test_made_up_or_wrong_picks_are_dropped(self):
        d = day(3)
        html = f"<h1>Jazz Night</h1><p>{d.strftime('%B')} {d.day}</p>"
        cases = {
            "event name isn't on the page": {"title": "Pottery Workshop", "date": d.isoformat()},
            "the date next to the event's name is a different date": {"title": "Jazz Night", "date": day(5).isoformat()},
            "date isn't in the next three weeks": {"title": "Jazz Night", "date": day(-2).isoformat()},
            "no date or weekday": {"title": "Jazz Night"},
            "page shows one date, not a weekly event": {"title": "Jazz Night", "weekday": "Tuesday"},
        }
        for reason, pick in cases.items():
            pick["url"] = "https://quarter.example/events"
            self.assertEqual(ai_picks.check_pick(pick, TODAY, self.page(html)), reason, pick)
        banned_pick = {"title": "Jazz Night", "date": d.isoformat(), "url": "https://www.eventbrite.com/e/1"}
        self.assertIn("doesn't collect", ai_picks.check_pick(banned_pick, TODAY, self.page(html)))

        def broken(url):
            raise common.FetchError("HTTP 404")
        dead = {"title": "Jazz Night", "date": d.isoformat(), "url": "https://quarter.example/gone"}
        self.assertIn("didn't load", ai_picks.check_pick(dead, TODAY, broken))

    def test_weekly_pick_checks_the_weekday(self):
        html = "<li>Tuesday 7:00 p.m. | Trivia @ Chandler's</li>"
        pick = {"title": "Trivia at Chandler's", "weekday": "Tuesdays", "url": "https://dt.example/weekly"}
        self.assertEqual(ai_picks.check_pick(pick, TODAY, self.page(html)), "")

    def test_weekly_picks_repeat_for_two_weeks(self):
        f = {"updated": TODAY.isoformat(), "picks": [
            {"title": "Run Club", "weekday": "Monday", "start": "6:00 pm", "place": "Hidden Gate", "cost": "Free",
             "url": "https://dt.example/weekly"},
            {"title": "NYE Show", "date": day(4).isoformat(), "start": "21:00", "url": "https://x.example/nye"}]}
        events = ai_picks.pick_events(f, TODAY)
        runs = [e for e in events if e["title"] == "Run Club"]
        self.assertEqual(len(runs), 2)
        self.assertTrue(all(date.fromisoformat(e["date"]).weekday() == 0 and e["pick"] for e in runs))
        self.assertEqual(runs[0]["start"], "06:00")
        self.assertEqual(len([e for e in events if e["title"] == "NYE Show"]), 1)
        old = {**f, "updated": day(-30).isoformat()}
        self.assertEqual(ai_picks.pick_events(old, TODAY), [])

    def test_variety_rule_caps_same_kind_per_day(self):
        u = "https://dt.example/weekly"
        f = {"updated": TODAY.isoformat(), "picks": [
            {"title": f"Trivia @ Bar {i}", "weekday": day(1).strftime("%A"), "start": "19:00", "url": u} for i in range(5)] + [
            {"title": "BJJ Trial Class", "kind": "bjj class", "date": day(1).isoformat(), "start": "18:00", "url": u,
             "trial": True, "beginner": True, "solo": True}]}
        events = [e for e in ai_picks.pick_events(f, TODAY) if e["date"] == day(1).isoformat()]
        trivia = [e for e in events if e["kind"] == "trivia"]
        self.assertEqual(len(trivia), 5)  # all stay in the feed...
        self.assertEqual(sum(1 for e in trivia if e["featured"]), 2)  # ...only 2 are featured
        bjj = [e for e in events if e["kind"] == "bjj class"][0]
        self.assertEqual(bjj["cost"], "Free trial")
        self.assertTrue(bjj["beginner"] and bjj["solo"] and bjj["trial"])

    def test_chatgpts_cancelled_pottery_case(self):
        """ChatGPT's test: an old cancelled pottery class plus an unrelated chess night on the
        requested date. The pottery pick must NOT pass."""
        d = day(3)
        html = (f"<div><h3>Wheel-Thrown Pottery Workshop</h3><p>October 28, 2024. CANCELLED.</p></div>"
                f"<div><h3>Chess Club</h3><p>{d.strftime('%B')} {d.day}, {d.year} at 7pm</p></div>")
        u = "https://studio.example/events"
        pottery = {"title": "Wheel-Thrown Pottery Workshop", "date": d.isoformat(), "url": u}
        self.assertNotEqual(ai_picks.check_pick(pottery, TODAY, self.page(html)), "")
        chess = {"title": "Chess Club", "date": d.isoformat(), "start": "19:00", "url": u}
        self.assertEqual(ai_picks.check_pick(chess, TODAY, self.page(html)), "")
        wrong_time = {**chess, "start": "10:00"}
        self.assertEqual(ai_picks.check_pick(wrong_time, TODAY, self.page(html)), "start time doesn't match the page")
        old_year = f"<h3>Chess Club</h3><p>{d.strftime('%B')} {d.day}, {d.year - 2}</p>"
        self.assertNotEqual(ai_picks.check_pick(chess, TODAY, self.page(old_year)), "")
        cancelled = f"<h3>Chess Club</h3><p>{d.strftime('%B')} {d.day}. Cancelled due to weather</p>"
        self.assertEqual(ai_picks.check_pick(chess, TODAY, self.page(cancelled)), "event is marked cancelled or postponed")

    def test_weekly_list_uses_the_heading_above(self):
        html = ("<h4>Monday</h4><li>7:00 p.m. | Trivia @ Joymongers</li>"
                "<h4>Tuesday</h4><li>7:00 p.m. | Trivia @ Chandler's</li><li>7:00 p.m. | Game Night @ George's Garage</li>")
        u = "https://dt.example/weekly"
        ok = {"title": "Game Night @ George's Garage", "weekday": "Tuesday", "start": "19:00", "url": u}
        self.assertEqual(ai_picks.check_pick(ok, TODAY, self.page(html)), "")
        wrong = {"title": "Trivia @ Joymongers", "weekday": "Tuesday", "url": u}
        self.assertEqual(ai_picks.check_pick(wrong, TODAY, self.page(html)), "weekday next to the event's name doesn't match")

    def test_real_downtown_page_layout(self):
        """The real page splits headings into bold pieces, and has an event named
        "International Saturdays" right after Friday's last event."""
        html = ("<h1><b>Mo</b><b>nday</b></h1><p>6:00 p.m. | Run Club @ Hidden Gate Brewing<br>7:00 p.m. | Trivia @ Boxcar</p>"
                "<h1><b>Fri</b><b>day</b></h1><p>10:00 p.m. | DJ Party @ Grey's Tavern</p>"
                "<h1><b>Saturday</b></h1><p>10:00 p.m. | International Saturdays @ Limelight</p>")
        u = "https://dt.example/weekly"
        for title, wd in [("Run Club @ Hidden Gate Brewing", "Monday"), ("DJ Party @ Grey's Tavern", "Friday")]:
            self.assertEqual(ai_picks.check_pick({"title": title, "weekday": wd, "url": u}, TODAY, self.page(html)), "", title)

    def test_chatgpt_round_two_cases(self):
        """Cases ChatGPT found that the first listing-level check still let through."""
        d = day(4)
        when = f"{d.strftime('%B')} {d.day}, {d.year}"
        u = "https://studio.example/events"
        # 1. page says 7:00 PM, pick says 7:45 PM
        page = f"<article><h3>Chess Club</h3><p>{when}, 7:00 PM</p></article>"
        pick = {"title": "Chess Club", "date": d.isoformat(), "start": "19:45", "url": u}
        self.assertEqual(ai_picks.check_pick(pick, TODAY, self.page(page)), "start time doesn't match the page")
        # 2. page publishes no time: the pick passes, but the guessed time is removed
        page = f"<article><h3>Chess Club</h3><p>{when}</p></article>"
        pick = {"title": "Chess Club", "date": d.isoformat(), "start": "19:00", "url": u}
        self.assertEqual(ai_picks.check_pick(pick, TODAY, self.page(page)), "")
        self.assertEqual(pick["start"], "")
        # 3. archived pottery workshop next to an upcoming chess event
        page = (f"<article><h3>Wheel-Thrown Pottery Workshop</h3><p>Archived</p></article>"
                f"<article><h3>Chess Club</h3><p>{when}</p></article>")
        pick = {"title": "Wheel-Thrown Pottery Workshop", "date": d.isoformat(), "url": u}
        self.assertNotEqual(ai_picks.check_pick(pick, TODAY, self.page(page)), "")
        # 4. "weekly" pick, but the page lists one specific Monday
        page = "<article><h3>Beginner Fencing</h3><p>Monday, January 11, 2027, 6:00 PM</p></article>"
        pick = {"title": "Beginner Fencing", "weekday": "Monday", "url": u}
        self.assertEqual(ai_picks.check_pick(pick, TODAY, self.page(page)), "page shows one date, not a weekly event")
        # 5. two pottery classes, same place and day, different times, stay two events
        a = {"title": "Pottery Class", "date": d.isoformat(), "place": "Clay Studio", "start": "10:00"}
        b = {**a, "start": "14:00"}
        self.assertNotEqual(ai_picks.event_key(a), ai_picks.event_key(b))
        self.assertEqual(len(ai_picks.add_picks([a], [{**b, "id": "p"}], "now")), 2)

    def test_date_badge_above_the_name_counts(self):
        d = day(4)
        page = f"<li><div>{d.strftime('%b')} {d.day}</div></li><li><h3>Chess Club</h3></li>"
        pick = {"title": "Chess Club", "date": d.isoformat(), "url": "https://x.example/e"}
        self.assertEqual(ai_picks.check_pick(pick, TODAY, self.page(page)), "")

    def test_light_show_stays_while_it_runs(self):
        f = {"updated": TODAY.isoformat(), "picks": [
            {"title": "Winter Lights", "date": day(-5).isoformat(), "endDate": day(10).isoformat(), "url": "https://x.example"}]}
        self.assertEqual(len(ai_picks.recheck_picks(f, TODAY, self.page(""))["picks"]), 1)
        self.assertEqual(len(ai_picks.pick_events(f, TODAY)), 1)

    def test_new_search_adds_to_old_picks(self):
        old = [{"title": "Run Club", "weekday": "Monday", "place": "Hidden Gate"},
               {"title": "Past Show", "date": day(-2).isoformat(), "place": "X"},
               {"title": "Pickleball Intro", "weekday": "Thursday", "place": "YMCA", "cost": "?"}]
        new = [{"title": "Pickleball Intro", "weekday": "Thursday", "place": "YMCA", "cost": "$15"},
               {"title": "Chess Night", "date": day(3).isoformat(), "place": "Cafe"}]
        out = ai_picks.merge_pick_lists(old, new, TODAY)
        self.assertEqual(sorted(p["title"] for p in out), ["Chess Night", "Pickleball Intro", "Run Club"])
        self.assertEqual([p for p in out if p["title"] == "Pickleball Intro"][0]["cost"], "$15")

    def test_search_jobs_and_budget(self):
        city = {"name": "Testville, NC", "towns": ["Northtown", "Southtown"], "interests": ["pottery", "chess"]}
        self.assertEqual(len(ai_picks.search_jobs(city)), 5)  # 2 interests + 3 towns
        calls = []

        def post(body, key):
            calls.append(1)
            return {"stop_reason": "end_turn", "content": [{"type": "text", "text": "[]"}],
                    "usage": {"server_tool_use": {"web_search_requests": 6}}}
        before = dict(ai_picks.USAGE)
        old_max = ai_picks.MAX_SEARCHES
        try:
            ai_picks.USAGE["searches"] = 0
            ai_picks.MAX_SEARCHES = 12
            ai_picks.find_picks(city, TODAY, "key", post=post, get_page=self.page(""))
        finally:
            ai_picks.MAX_SEARCHES = old_max
            ai_picks.USAGE.update(before)
        self.assertEqual(len(calls), 2)  # stopped once 12 searches were used

    def test_token_budget_logs_and_unverified_report(self):
        d = day(3)
        reply = {"stop_reason": "end_turn", "usage": {"input_tokens": 60_000, "output_tokens": 2_000,
                                                      "server_tool_use": {"web_search_requests": 2}},
                 "content": [
                     {"type": "server_tool_use", "name": "web_search", "input": {"query": "pottery class Testville"}},
                     {"type": "web_search_tool_result", "content": [{"type": "web_search_result", "url": "https://clay.example/classes"}]},
                     {"type": "server_tool_use", "name": "web_search", "input": {"query": "Clay Studio schedule December"}},
                     {"type": "text", "text": json.dumps([
                         {"title": "Wheel Pottery Intro", "date": d.isoformat(), "url": "https://clay.example/classes"},
                         {"title": "Made Up Gala", "date": d.isoformat(), "url": "https://clay.example/classes"}])}]}
        page = f"<article><h3>Wheel Pottery Intro</h3><p>{d.strftime('%B')} {d.day}</p></article>"
        saved = dict(ai_picks.USAGE), ai_picks.MAX_INPUT_TOKENS
        try:
            ai_picks.USAGE.update({"calls": 0, "searches": 0, "input_tokens": 0, "output_tokens": 0, "cost": 0.0})
            ai_picks.MAX_INPUT_TOKENS = 100_000  # second job would start at 60k, third is refused
            city = {"name": "Testville, NC", "interests": ["pottery", "chess", "poker"]}
            r = ai_picks.find_picks(city, TODAY, "k", post=lambda b, k: reply, get_page=self.page(page))
        finally:
            ai_picks.USAGE.update(saved[0])
            ai_picks.MAX_INPUT_TOKENS = saved[1]
        self.assertIn("input token budget", r["stoppedBy"])
        self.assertEqual(r["research"]["jobs"][0]["queries"], ["pottery class Testville", "Clay Studio schedule December"])
        self.assertEqual(r["research"]["jobs"][0]["resultUrls"], ["https://clay.example/classes"])
        self.assertEqual([p["title"] for p in r["picks"]], ["Wheel Pottery Intro"])
        self.assertEqual(r["unverified"][0]["title"], "Made Up Gala")
        self.assertIn("rejectedBecause", r["unverified"][0])
        # cost: Haiku 5.5, 60k tokens in (small-prompt rate), 2k out, 2 searches = 0.006 + 0.001 + 0.02
        self.assertAlmostEqual(r["research"]["jobs"][0]["requests"][0]["cost"], 0.027, places=3)

    def test_haiku_big_prompt_rate(self):
        self.assertAlmostEqual(ai_picks.request_cost("claude-haiku-5-5", 200_000, 10_000, 0), 0.1 + 0.025)
        self.assertAlmostEqual(ai_picks.request_cost("claude-sonnet-5-5", 1_000_000, 0, 1), 2.01)

    def test_date_range_pick(self):
        start, last = day(-10), day(12)
        html = (f"<h3>Winter Lights</h3><p>{start.strftime('%B')} {start.day}, {start.year} - "
                f"{last.strftime('%B')} {last.day}, {last.year}</p>")
        pick = {"title": "Winter Lights", "date": start.isoformat(), "endDate": last.isoformat(),
                "url": "https://science.example/lights"}
        self.assertEqual(ai_picks.check_pick(pick, TODAY, self.page(html)), "")

    def test_games_to_watch_are_skipped(self):
        d = day(3)
        reply = {"stop_reason": "end_turn", "content": [{"type": "text", "text": json.dumps([
            {"title": "Gargoyles vs. Admirals", "date": d.isoformat(), "doing": "watch", "url": "https://x.example/g"}])}]}
        r = ai_picks.find_picks({"name": "T", "interests": ["x"]}, TODAY, "k", post=lambda b, k: reply,
                                get_page=self.page(""))
        self.assertEqual(r["kept"], 0)
        self.assertEqual(r["dropped"][0]["why"], "a game to watch")

    def test_audit_patterns(self):
        """Patterns found in the hand audit of AI run 2 (see benchmark/verification-benchmark.json)."""
        d = day(9)  # some Tuesday-or-other; the page writes it day-first
        u = "https://x.example/e"
        page = f"<li>{d.strftime('%A')} {d.day} {d.strftime('%B')} {d.year}</li><li>DJ Logic and Shakedown The Pyrle</li>"
        self.assertEqual(ai_picks.check_pick({"title": "DJ Logic and Shakedown", "date": d.isoformat(), "url": u},
                                             TODAY, self.page(page)), "")
        # a matching phrase at a DIFFERENT venue must not count (the George's Garage case)
        page = "<li>Tuesday Trivia! hosted by Zero Dark Nerdy at George's Garage 7pm - 9pm</li>"
        pick = {"title": "Tuesday Trivia at SouthEnd Brewing", "weekday": "Tuesday", "place": "SouthEnd Brewing Co.",
                "url": "https://calendar.example/all"}
        self.assertEqual(ai_picks.check_pick(pick, TODAY, self.page(page)), "listing is at a different venue")
        # venue glued to the name, notes in brackets, weekday on the same line
        page = "<p>The Saturday Roasters: Saturdays 8:00 AM - Fleet Feet Clemmons with John</p>"
        pick = {"title": "Clemmons Run Club: The Saturday Roasters (social)", "weekday": "Saturday", "start": "08:00",
                "place": "Fleet Feet Clemmons", "url": "https://www.fleetfeet.com/clemmons"}
        self.assertEqual(ai_picks.check_pick(pick, TODAY, self.page(page)), "")
        # "1:30 - 3:30 pm" starts at 13:30
        self.assertIn((13, 30), ai_picks._times("mondays, 1:30 - 3:30 pm"))
        # a class series that starts next month isn't shown weekly this month
        page = "<li>Tuesday Beginner Watercolor with April. Tuesdays, January, 1:00 - 3:00 pm</li>"
        pick = {"title": "Beginner Watercolor", "weekday": "Tuesday", "url": u}
        self.assertEqual(ai_picks.check_pick(pick, date(2026, 12, 21), self.page(page)), "")
        self.assertEqual(pick["startsOn"], "2027-01-01")
        # monthly rule: "first Tuesday of the month"
        page = "<p>Evening Book Club. Day: first Tuesday of the month. Time: 6:30 pm</p>"
        pick = {"title": "Evening Book Club", "date": "2027-01-05", "start": "18:30", "url": u}
        self.assertEqual(ai_picks.check_pick(pick, date(2026, 12, 21), self.page(page)), "")
        # unsupported price is removed, not kept as a guess
        page = f"<li><h3>Chess Night</h3><p>{d.strftime('%B')} {d.day}</p></li>"
        pick = {"title": "Chess Night", "date": d.isoformat(), "cost": "$25", "url": u}
        self.assertEqual(ai_picks.check_pick(pick, TODAY, self.page(page)), "")
        self.assertEqual((pick["cost"], pick["unsupported"]), ("", ["cost"]))

    def test_free_trials_are_experiences(self):
        ok = {"title": "Free trial class", "place": "Konquer Thai Boxing", "trial": True, "url": "https://konquer-thaiboxing.com/"}
        self.assertEqual(ai_picks.check_experience(ok, self.page("Konquer Thai Boxing. Book free class today")), "")
        self.assertEqual(ai_picks.check_experience(ok, self.page("Konquer Thai Boxing. Memberships $150")),
                         "page doesn't offer a free trial")

    def test_bad_clock_times_are_rejected(self):
        self.assertEqual(ai_picks._clock("19:99"), "")
        self.assertEqual(ai_picks._clock("7:30 pm"), "07:30")

    def test_trivia_at_two_bars_stays_two_events(self):
        a = {"title": "Trivia Night", "date": "2027-01-05", "start": "19:00", "place": "Chandler's"}
        b = {**a, "place": "Grey's Tavern"}
        self.assertNotEqual(collect.same_key(a), collect.same_key(b))
        self.assertNotEqual(ai_picks.event_key(a), ai_picks.event_key(b))

    def test_meetup_and_nextdoor_are_blocked(self):
        self.assertTrue(formats.banned("https://www.meetup.com/some-group/events/1"))
        self.assertTrue(formats.banned("https://nextdoor.com/events/1"))

    def test_picks_are_rechecked_nightly(self):
        u = "https://dt.example/weekly"
        f = {"updated": TODAY.isoformat(), "picks": [
            {"title": "Game Night", "weekday": "Tuesday", "url": u},
            {"title": "Gone Thing", "weekday": "Tuesday", "url": u, "failedChecks": 2},
            {"title": "Old Show", "date": day(-1).isoformat(), "url": u}]}
        out = ai_picks.recheck_picks(f, TODAY, self.page("<h4>Tuesday</h4><li>Game Night @ George's</li>"))
        self.assertEqual([p["title"] for p in out["picks"]], ["Game Night"])
        self.assertEqual(out["picks"][0]["checked"], TODAY.isoformat())

    def test_quality_report(self):
        evs = [{"date": day(1).isoformat(), "title": "A", "cost": "Free", "start": "19:00", "place": "X", "tag": "music"},
               {"date": day(1).isoformat(), "title": "B", "cost": "?", "start": "", "place": "Y", "tag": "learn",
                "pick": True, "kind": "trivia", "beginner": True}]
        q = collect.quality_report(evs, {"found": 10, "dropped": [1, 2]}, TODAY)
        self.assertEqual((q["pctKnownPrice"], q["pctKnownStartTime"], q["kindsOfThings"], q["aiPickFailureRate"]), (50, 50, 1, 20))
        self.assertTrue(q["octoberKinds"].startswith("1 of"))  # "B" is trivia
        unconfirmed_free = [{**evs[0], "status": "unconfirmed"}]
        self.assertEqual(collect.quality_report(unconfirmed_free, {}, TODAY)["confirmedFreePerDay"], 0)

    def test_private_addresses_are_refused(self):
        for url in ("http://127.0.0.1/admin", "http://169.254.169.254/latest/meta-data/", "http://10.0.0.5/",
                    "file:///etc/passwd", "ftp://example.com/x"):
            with self.assertRaises(common.FetchError, msg=url):
                common.safe_destination(url)

    def test_picks_merge_without_duplicates(self):
        feed = [{"id": "a", "title": "Jazz Night", "date": day(1).isoformat(), "start": "20:00", "place": "The Quarter"}]
        picks = [{"id": "p1", "title": "Jazz Night", "date": day(1).isoformat(), "start": "", "pick": True,
                  "place": "The Quarter", "kind": "live jazz", "lastChecked": "2026-12-20"},
                 {"id": "p2", "title": "Run Club", "date": day(1).isoformat(), "start": "18:00", "pick": True}]
        out = ai_picks.add_picks(feed, picks, "now")
        self.assertEqual(len(out), 2)
        self.assertTrue(all(e.get("pick") for e in out))
        self.assertEqual([e for e in out if e["id"] == "a"][0]["kind"], "live jazz")  # the pick's details carry over to the calendar's copy

    def test_ai_reply_is_parsed_and_checked(self):
        d = day(2)
        reply = {"stop_reason": "end_turn", "content": [{"type": "text", "text": "Here you go:\n```json\n" + json.dumps([
            {"title": "Open Mic", "date": d.isoformat(), "url": "https://bar.example/mic", "place": "Bar"},
            {"title": "Fake Gala", "date": d.isoformat(), "url": "https://bar.example/mic"}]) + "\n```"}]}
        html = f"Open Mic every week. Next: {d.month}/{d.day}"
        result = ai_picks.find_picks({"name": "Testville"}, TODAY, "key", post=lambda body, key: reply,
                                     get_page=self.page(html))
        self.assertEqual([p["title"] for p in result["picks"]], ["Open Mic"])
        self.assertEqual(result["dropped"][0]["why"], "event name isn't on the page")



class FieldEvidence(unittest.TestCase):
    """ChatGPT's round-four false accepts (synthetic pages). Every field the pick claims has to
    come from that event's OWN record on the page, not from a neighbour or a coincidence."""

    U = "https://venue.example/events"

    def page(self, html):
        return lambda url: html

    def md(self, d):
        return f"{d.strftime('%B')} {d.day}"

    def test_date_is_not_borrowed_from_the_next_event(self):
        a, b = day(5), day(6)
        html = (f"<div class='list'><h3>Pottery Night</h3><p>Hands-on clay for beginners.</p>"
                f"<h3>Jazz Jam {self.md(b)}</h3><p>{self.md(b)}, 8pm</p></div>")
        self.assertNotEqual(ai_picks.check_pick({"title": "Pottery Night", "date": b.isoformat(), "url": self.U},
                                                TODAY, self.page(html)), "")
        cards = (f"<ul><li><h3>Pottery Night</h3><p>Clay for beginners</p></li>"
                 f"<li><h3>Jazz Jam</h3><p>{self.md(b)} 8pm</p></li></ul>")
        self.assertNotEqual(ai_picks.check_pick({"title": "Pottery Night", "date": b.isoformat(), "url": self.U},
                                                TODAY, self.page(cards)), "")

    def test_end_time_is_not_a_start_time(self):
        d = day(4)
        html = f"<li><h3>Swing Dance</h3><p>{self.md(d)}, 7:00 pm - 9:00 pm</p></li><li><h3>Other</h3></li>"
        self.assertEqual(ai_picks.check_pick({"title": "Swing Dance", "date": d.isoformat(), "start": "21:00",
                                              "url": self.U}, TODAY, self.page(html)), "start time doesn't match the page")
        pick = {"title": "Swing Dance", "date": d.isoformat(), "start": "19:00", "url": self.U}
        self.assertEqual(ai_picks.check_pick(pick, TODAY, self.page(html)), "")
        html = f"<li><h3>Swing Dance</h3><p>{self.md(d)}, runs until 9pm</p></li><li><h3>Other</h3></li>"
        pick = {"title": "Swing Dance", "date": d.isoformat(), "start": "21:00", "url": self.U}
        self.assertEqual(ai_picks.check_pick(pick, TODAY, self.page(html)), "")
        self.assertIn("start", pick.get("unsupported", []))

    def test_price_needs_a_price_not_a_day_number(self):
        d = date(TODAY.year, 12, 27) if TODAY <= date(TODAY.year, 12, 27) - timedelta(days=1) else day(6)
        html = f"<li><h3>Comedy Showcase</h3><p>{self.md(d)}, 8pm. Admission $50.</p></li><li><h3>Other</h3></li>"
        pick = {"title": "Comedy Showcase", "date": d.isoformat(), "cost": f"${d.day}", "url": self.U}
        self.assertEqual(ai_picks.check_pick(pick, TODAY, self.page(html)), "")
        self.assertEqual(pick["cost"], "")
        self.assertIn("cost", pick["unsupported"])
        pick = {"title": "Comedy Showcase", "date": d.isoformat(), "cost": "$50", "url": self.U}
        ai_picks.check_pick(pick, TODAY, self.page(html))
        self.assertEqual(pick["cost"], "$50")

    def test_free_parking_is_not_free_admission(self):
        d = day(5)
        html = f"<li><h3>Holiday Concert</h3><p>{self.md(d)} 7pm. Tickets $20. Free parking.</p></li><li><h3>x</h3></li>"
        pick = {"title": "Holiday Concert", "date": d.isoformat(), "cost": "Free", "url": self.U}
        self.assertEqual(ai_picks.check_pick(pick, TODAY, self.page(html)), "")
        self.assertEqual(pick["cost"], "")
        html = f"<li><h3>Holiday Concert</h3><p>{self.md(d)} 7pm. Free admission! $5 parking.</p></li><li><h3>x</h3></li>"
        pick = {"title": "Holiday Concert", "date": d.isoformat(), "cost": "Free", "url": self.U}
        ai_picks.check_pick(pick, TODAY, self.page(html))
        self.assertEqual(pick["cost"], "Free")

    def test_end_date_must_be_on_the_page(self):
        d = day(5)
        html = f"<li><h3>Winter Market</h3><p>{self.md(d)}, 10am</p></li><li><h3>x</h3></li>"
        pick = {"title": "Winter Market", "date": d.isoformat(), "endDate": day(9).isoformat(), "url": self.U}
        self.assertEqual(ai_picks.check_pick(pick, TODAY, self.page(html)), "")
        self.assertEqual(pick["endDate"], "")
        self.assertIn("endDate", pick["unsupported"])
        html = f"<li><h3>Winter Market</h3><p>{self.md(d)} - {self.md(day(9))}</p></li><li><h3>x</h3></li>"
        pick = {"title": "Winter Market", "date": d.isoformat(), "endDate": day(9).isoformat(), "url": self.U}
        ai_picks.check_pick(pick, TODAY, self.page(html))
        self.assertEqual(pick["endDate"], day(9).isoformat())

    def test_other_state_on_the_page_is_rejected(self):
        d = day(4)
        html = (f"<li><h3>Rock n Roll Poker</h3><p>{self.md(d)} 7pm, Carolina Ale House, "
                f"1450 Weston Rd, Weston, Florida 33326</p></li><li><h3>x</h3></li>")
        pick = {"title": "Rock n Roll Poker", "date": d.isoformat(), "place": "Carolina Ale House",
                "town": "Greensboro", "url": self.U}
        self.assertEqual(ai_picks.check_pick(pick, TODAY, self.page(html), area={"state": "NC"}),
                         "page puts it in another state")
        self.assertEqual(ai_picks.check_pick(dict(pick), TODAY, self.page(html.replace("Florida", "FL")), area={"state": "North Carolina"}),
                         "page puts it in another state")
        ok = html.replace("1450 Weston Rd, Weston, Florida 33326", "Greensboro, NC 27407")
        self.assertEqual(ai_picks.check_pick(dict(pick), TODAY, self.page(ok), area={"state": "NC"}), "")

    def test_paid_trial_is_not_a_free_trial(self):
        p = {"title": "Trial class", "place": "Iron Gym", "trial": True, "url": "https://irongym.example/"}
        self.assertEqual(ai_picks.check_experience(p, self.page("Iron Gym. Trial class: $25. Book now.")),
                         "page doesn't offer a free trial")
        self.assertEqual(ai_picks.check_experience(p, self.page("Iron Gym. Your first class is free!")), "")

    def test_cancelled_multi_day_event_is_rechecked_and_dropped(self):
        html = f"<li><h3>Winter Lights</h3><p>CANCELLED due to weather. {self.md(day(-3))} - {self.md(day(10))}</p></li><li>x</li>"
        f = {"updated": TODAY.isoformat(), "picks": [{"title": "Winter Lights", "date": day(-3).isoformat(),
                                                      "endDate": day(10).isoformat(), "url": self.U}]}
        self.assertEqual(ai_picks.recheck_picks(f, TODAY, self.page(html))["picks"], [])
        ok = html.replace("CANCELLED due to weather. ", "")
        kept = ai_picks.recheck_picks(f, TODAY, self.page(ok))["picks"]
        self.assertEqual((len(kept), kept[0]["failedChecks"]), (1, 0))

    def test_original_claims_are_kept_for_scoring(self):
        d = day(5)
        html = f"<li><h3>Winter Market</h3><p>{self.md(d)}</p></li><li><h3>x</h3></li>"
        reply = {"content": [{"type": "text", "text": json.dumps([{"title": "Winter Market", "date": d.isoformat(),
                 "start": "10:00", "cost": "$5", "url": self.U, "place": "Market Hall"}])}],
                 "usage": {"input_tokens": 10, "output_tokens": 10}, "stop_reason": "end_turn"}
        city = {"name": "Testville, NC", "slug": "t", "interests": ["markets"], "towns": []}
        ai_picks.USAGE.update(calls=0, searches=0, input_tokens=0, output_tokens=0, cost=0.0)
        r = ai_picks.find_picks(city, TODAY, "k", post=lambda *a, **k: reply, get_page=lambda u: html.replace("Winter Market", "Winter Market at Market Hall"))
        p = r["picks"][0]
        self.assertEqual((p["start"], p["cost"]), ("", ""))
        self.assertEqual(p["claimed"]["start"], "10:00")
        self.assertEqual(p["claimed"]["cost"], "$5")

    def test_structured_event_data_is_used_first(self):
        d = day(6)
        ld = {"@context": "https://schema.org", "@type": "Event", "name": "Open Mic Night",
              "startDate": f"{d.isoformat()}T19:30:00-05:00", "eventStatus": "https://schema.org/EventScheduled",
              "location": {"@type": "Place", "name": "Common Grounds",
                           "address": {"addressLocality": "Greensboro", "addressRegion": "NC"}},
              "offers": {"price": "5", "priceCurrency": "USD"}}
        html = f"<script type='application/ld+json'>{json.dumps(ld)}</script><h1>Open Mic Night</h1><p>Sign up at the door.</p>"
        pick = {"title": "Open Mic Night", "date": d.isoformat(), "start": "19:30", "cost": "$5",
                "place": "Common Grounds", "url": "https://cal.example/e/1"}
        self.assertEqual(ai_picks.check_pick(pick, TODAY, self.page(html)), "")
        self.assertEqual(pick.get("unsupported"), None)
        bad = dict(pick, start="21:00")
        self.assertEqual(ai_picks.check_pick(bad, TODAY, self.page(html)), "start time doesn't match the page")
        ld["eventStatus"] = "https://schema.org/EventCancelled"
        html2 = f"<script type='application/ld+json'>{json.dumps(ld)}</script><h1>Open Mic Night</h1>"
        self.assertEqual(ai_picks.check_pick(dict(pick), TODAY, self.page(html2)), "event is marked cancelled or postponed")


if __name__ == "__main__":
    unittest.main()
