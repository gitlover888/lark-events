"""
Checks that the collector does what it promises. No internet needed.

Run from this folder:

    python -m unittest test_collect.py

GitHub runs these before every nightly collection. If one fails, that
night's run stops and the events from the night before stay up.
"""

import json
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
import collect  # noqa: E402

SOURCE = {"key": "test", "name": "Test", "area": "Greensboro"}
TOWNS = ["Greensboro", "High Point"]
TODAY = date(2026, 11, 8)
SOURCES = [{"key": "uncg"}, {"key": "uncg-uc"}]
RUN1 = "2026-11-08T04:00:00"
RUN2 = "2026-11-09T04:00:00"

FEED = """BEGIN:VCALENDAR
BEGIN:VEVENT
DTSTART;TZID=America/New_York:20261109T193000
DTEND;TZID=America/New_York:20261109T213000
UID:111-222@example.edu
SUMMARY:Jazz Night
DESCRIPTION:Tickets $10 or $15 at the door. All ages welcome.\\n\\nAdd to calendar Google Calendar
URL:https://example.edu/jazz
LOCATION:Tew Recital Hall\\, 100 McIver St.\\, High Point\\, North Carolina
CATEGORIES:Music Performance/Concert
END:VEVENT
BEGIN:VEVENT
DTSTART:20261110T000000Z
UID:333@example.edu
SUMMARY:Late Talk
END:VEVENT
BEGIN:VEVENT
DTSTART;VALUE=DATE:20261112
DTEND;VALUE=DATE:20261115
UID:444@example.edu
SUMMARY:Art Fair
DESCRIPTION:Free and open to the public.
END:VEVENT
BEGIN:VEVENT
DTSTART;TZID=America/New_York:20261112T100000
UID:555@example.edu
END:VEVENT
BEGIN:VEVENT
DTSTART;TZID=America/New_York:20261113T100000
UID:666@example.edu
SUMMARY:Poetry Reading
STATUS:CANCELLED
END:VEVENT
BEGIN:VEVENT
DTSTART;TZID=America/New_York:20261114T100000
UID:777@example.edu
SUMMARY:CANCELED: Glee Club
END:VEVENT
END:VCALENDAR
"""


def parse(feed=FEED):
    events = [collect.to_app_event(raw, SOURCE, TOWNS) for raw in collect.read_ical(feed)]
    return [e for e in events if e]


def ev(title, day, start="19:00", source="uncg"):
    return {"id": f"{source}-{title}-{day}", "title": title, "date": day, "start": start, "from": source}


class ReadingFeeds(unittest.TestCase):
    def test_reads_a_normal_event(self):
        jazz = parse()[0]
        self.assertEqual(jazz["title"], "Jazz Night")
        self.assertEqual((jazz["date"], jazz["start"], jazz["end"]), ("2026-11-09", "19:30", "21:30"))
        self.assertEqual(jazz["place"], "Tew Recital Hall, 100 McIver St.")
        self.assertEqual(jazz["area"], "High Point")
        self.assertEqual(jazz["cost"], "$10-$15")
        self.assertEqual(jazz["age"], "All ages")
        self.assertEqual(jazz["tag"], "music")
        self.assertEqual(jazz["link"], "https://example.edu/jazz")
        self.assertNotIn("Add to calendar", jazz["note"])

    def test_world_time_becomes_greensboro_time(self):
        # Midnight UTC on Nov 10 is 7 PM on Nov 9 in Greensboro (standard time).
        late = parse()[1]
        self.assertEqual((late["date"], late["start"]), ("2026-11-09", "19:00"))

    def test_missing_info_gets_question_marks(self):
        late = parse()[1]
        self.assertEqual(late["cost"], "?")
        self.assertEqual(late["age"], "?")
        self.assertEqual(late["place"], "?")
        self.assertEqual(late["end"], "")

    def test_all_day_multi_day_event(self):
        fair = parse()[2]
        self.assertEqual((fair["date"], fair["endDate"], fair["start"]), ("2026-11-12", "2026-11-14", ""))
        self.assertEqual(fair["cost"], "Free")

    def test_unusable_and_cancelled_events_are_skipped(self):
        # No name (555), cancelled by status (666), cancelled in the title (777).
        self.assertEqual([e["title"] for e in parse()], ["Jazz Night", "Late Talk", "Art Fair"])

    def test_glued_age_rating(self):
        self.assertEqual(collect.find_age("Age Rating: PG-13Run Time: 90 min"), "Rated PG-13")

    def test_daylight_saving(self):
        from datetime import datetime, timezone
        summer = datetime(2026, 7, 1, tzinfo=timezone.utc)
        winter = datetime(2026, 12, 1, tzinfo=timezone.utc)
        self.assertEqual(collect.eastern_offset(summer).total_seconds(), -4 * 3600)
        self.assertEqual(collect.eastern_offset(winter).total_seconds(), -5 * 3600)


class Downloading(unittest.TestCase):
    def test_single_file_source_reads_one_page(self):
        source = {"key": "one", "name": "One file", "first": "https://example.org/cal.ics", "area": "Greensboro", "towns": TOWNS}
        with mock.patch.object(collect, "download", return_value=("text/calendar", FEED)) as dl:
            events = collect.collect_source(source)
        self.assertEqual(dl.call_count, 1)
        self.assertEqual(len(events), 3)

    def test_paged_source_stops_at_the_last_page(self):
        source = {"key": "paged", "name": "Paged", "first": "https://example.org/p1", "page": "https://example.org/p{n}", "area": "Greensboro", "towns": TOWNS}
        replies = [("text/calendar", FEED), ("text/html", "<html>not found</html>")]
        with mock.patch.object(collect, "download", side_effect=replies), mock.patch.object(collect, "PAUSE", 0):
            events = collect.collect_source(source)
        self.assertEqual(len(events), 3)

    def test_web_page_instead_of_calendar_fails(self):
        source = {"key": "bad", "name": "Bad", "first": "https://example.org/", "area": "Greensboro"}
        with mock.patch.object(collect, "download", return_value=("text/html", "<html></html>")):
            with self.assertRaises(collect.SourceFailed):
                collect.collect_source(source)


class Merging(unittest.TestCase):
    def test_failed_source_keeps_old_events_as_unconfirmed(self):
        previous = {"events": [ev("Old Show", "2026-11-10")], "sources": {}}
        events, status = collect.merge({"uncg": None, "uncg-uc": []}, previous, TODAY, SOURCES, RUN1)
        self.assertEqual([e["title"] for e in events], ["Old Show"])
        self.assertEqual(events[0]["status"], "unconfirmed")
        self.assertFalse(status["uncg"]["ok"])
        self.assertEqual(status["uncg"]["failsInARow"], 1)

    def test_suddenly_empty_source_keeps_old_events(self):
        previous = {"events": [ev("Old Show", "2026-11-10")], "sources": {}}
        events, status = collect.merge({"uncg": [], "uncg-uc": []}, previous, TODAY, SOURCES, RUN1)
        self.assertEqual(len(events), 1)
        self.assertFalse(status["uncg"]["ok"])

    def test_successful_run_replaces_old_events(self):
        previous = {"events": [ev("Dropped Show", "2026-11-10")], "sources": {}}
        events, status = collect.merge({"uncg": [ev("New Show", "2026-11-11")], "uncg-uc": []}, previous, TODAY, SOURCES, RUN1)
        self.assertEqual([e["title"] for e in events], ["New Show"])
        self.assertTrue(status["uncg"]["ok"])

    def test_checked_fields_on_every_event(self):
        events, _ = collect.merge({"uncg": [ev("Show", "2026-11-11")], "uncg-uc": []}, {}, TODAY, SOURCES, RUN1)
        self.assertEqual(
            (events[0]["firstSeen"], events[0]["lastChecked"], events[0]["status"]),
            (RUN1, RUN1, "confirmed"),
        )

    def test_first_seen_is_kept_across_runs(self):
        first, _ = collect.merge({"uncg": [ev("Show", "2026-11-11")], "uncg-uc": []}, {}, TODAY, SOURCES, RUN1)
        second, _ = collect.merge({"uncg": [ev("Show", "2026-11-11")], "uncg-uc": []}, {"events": first}, TODAY, SOURCES, RUN2)
        self.assertEqual((second[0]["firstSeen"], second[0]["lastChecked"]), (RUN1, RUN2))

    def test_duplicates_across_sources_merge(self):
        main = [ev("Wind Ensemble", "2026-11-19")]
        uc = [ev("wind ensemble!", "2026-11-19", source="uncg-uc")]
        events, _ = collect.merge({"uncg": main, "uncg-uc": uc}, {}, TODAY, SOURCES, RUN1)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0]["from"], "uncg")  # the first source wins

    def test_same_show_twice_a_day_is_kept(self):
        shows = [ev("POTUS", "2026-11-21", "14:00"), ev("POTUS", "2026-11-21", "19:30")]
        events, _ = collect.merge({"uncg": shows, "uncg-uc": []}, {}, TODAY, SOURCES, RUN1)
        self.assertEqual(len(events), 2)

    def test_past_and_far_away_events_are_dropped(self):
        found = [ev("Yesterday", "2026-11-07"), ev("Next Year", "2027-06-01"), ev("Soon", "2026-11-09")]
        events, _ = collect.merge({"uncg": found, "uncg-uc": []}, {}, TODAY, SOURCES, RUN1)
        self.assertEqual([e["title"] for e in events], ["Soon"])


class SourceFiles(unittest.TestCase):
    def write(self, folder, name, data):
        (Path(folder) / name).write_text(json.dumps(data), encoding="utf-8")

    def test_the_real_source_files_load(self):
        sources = collect.load_sources()
        self.assertTrue(sources, "sources/ should have at least one source turned on")
        for s in sources:
            self.assertTrue(s["first"].startswith("https://"), s["key"])
            self.assertTrue(s["area"], s["key"])

    def test_paused_sources_are_skipped_and_towns_come_along(self):
        with tempfile.TemporaryDirectory() as folder:
            self.write(folder, "town.json", {"city": "Townville", "towns": ["Townville"], "sources": [
                {"key": "a", "name": "A", "first": "https://a.example"},
                {"key": "b", "name": "B", "first": "https://b.example", "enabled": False},
            ]})
            sources = collect.load_sources(Path(folder))
        self.assertEqual([s["key"] for s in sources], ["a"])
        self.assertEqual((sources[0]["area"], sources[0]["towns"]), ("Townville", ["Townville"]))

    def test_two_sources_with_the_same_key_is_an_error(self):
        with tempfile.TemporaryDirectory() as folder:
            self.write(folder, "one.json", {"sources": [{"key": "x", "name": "X", "first": "https://x.example"}]})
            self.write(folder, "two.json", {"sources": [{"key": "x", "name": "X2", "first": "https://x2.example"}]})
            with self.assertRaises(ValueError):
                collect.load_sources(Path(folder))


class RunLog(unittest.TestCase):
    def test_newest_run_first_and_old_ones_dropped(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "run-log.json"
            for i in range(5):
                collect.log_run(path, {"at": f"run {i}"}, keep=3)
            log = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual([r["at"] for r in log], ["run 4", "run 3", "run 2"])


if __name__ == "__main__":
    unittest.main()
