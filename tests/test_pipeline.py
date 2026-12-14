import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from calendar_config import CONFIG
from rva_calendar_core import (
    build_source_allowed_domains, render_outputs, run_pipeline, validate_events,
)

from scrapers import ScraperCache, merge_events, scrape_sources

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
SOURCES = [
    {"id": "gallery5", "url": "https://gallery5arts.org/calendar", "allowedDomains": ["eventbrite.com"]},
]


def event(**changes):
    row = {
        "source": "gallery5",
        "sourceUrl": "https://gallery5arts.org/calendar",
        "title": "Burlesque Night",
        "date": "2026-12-19",
        "startTime": "20:00",
        "location": "Gallery5",
        "address": "200 W Marshall St, Richmond, VA 23220",
        "url": "https://www.eventbrite.com/e/1",
        "status": "confirmed",
    }
    row.update(changes)
    return row


class LiveDataTests(unittest.TestCase):
    def test_only_the_shortener_row_is_quarantined(self):
        sources = json.loads(CONFIG.sources_path.read_text(encoding="utf-8"))
        events = json.loads((CONFIG.data_dir / "events.json").read_text(encoding="utf-8"))["events"]
        result = validate_events(
            events, "burlesque", source_allowed_domains=build_source_allowed_domains(sources))
        self.assertTrue(result.ok, result.errors)
        unexpected = [
            row for row in result.quarantined
            if "tinyurl.com/sadqueer" not in row["event"].get("url", "")
        ]
        self.assertEqual(unexpected, [])

    def test_shortener_is_quarantined_and_ticket_hosts_pass(self):
        result = validate_events(
            [event(), event(title="Also ticketed"), event(url="https://tinyurl.com/x")],
            "burlesque", source_allowed_domains=build_source_allowed_domains(SOURCES))
        self.assertEqual(len(result.events), 2)
        self.assertEqual([row["event"]["url"] for row in result.quarantined], ["https://tinyurl.com/x"])


class MergeTests(unittest.TestCase):
    def test_upcoming_rows_of_covered_sources_are_replaced(self):
        existing = [
            event(title="Ended", date="2026-11-21"),
            event(title="Stale upcoming"),
            event(title="Cancelled by venue", source="ember", location="Ember"),
            event(title="Untouched", source="outrva", location="Elsewhere"),
        ]
        merged = merge_events(
            existing, [event(title="Fresh", date="2026-12-20")],
            covered_sources={"gallery5", "ember"}, now_utc=NOW)
        self.assertEqual([row["title"] for row in merged], ["Ended", "Untouched", "Fresh"])

    def test_confirmed_show_replaces_that_months_tentative_row(self):
        existing = [event(title="Guess", status="tentative", tentative=True, date="2026-12-26")]
        merged = merge_events(existing, [event(title="Announced")], now_utc=NOW)
        self.assertEqual([row["title"] for row in merged], ["Announced"])

    def test_failed_source_is_not_covered(self):
        def fail(source):
            raise RuntimeError("blocked")

        with tempfile.TemporaryDirectory() as directory:
            cache = ScraperCache(Path(directory) / "scraper_cache.json")
            with patch("scrapers.get_cache", return_value=cache):
                events, covered = scrape_sources(sources=["gallery5"], scrape=fail)
        self.assertEqual((events, covered), ([], set()))


class LegacyCacheTests(unittest.TestCase):
    def test_naive_timestamps_are_richmond_local_time(self):
        legacy = {"gallery5": {
            "source": "gallery5", "events": [event()], "scraped_at": "2026-09-11T08:57:15.421785",
            "etag": "abc", "last_modified": None, "url": "https://gallery5arts.org/calendar",
        }}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "scraper_cache.json"
            path.write_text(json.dumps(legacy), encoding="utf-8")
            entry = ScraperCache(path).cache["gallery5"]
        self.assertEqual(entry.scraped_at, "2026-09-11T12:57:15Z")
        self.assertEqual(entry.last_good_events, legacy["gallery5"]["events"])
        self.assertEqual(entry.etag, "abc")


class FeedTests(unittest.TestCase):
    def test_feeds_are_idempotent_and_escape_hostile_text(self):
        data = {"lastUpdated": "2026-12-14T12:00:00Z", "events": [event(
            title="<script>alert(1)</script>\r\nBEGIN:VEVENT",
            description="]]><img src=x onerror=alert(1)> " + "long " * 40,
        )]}
        first = render_outputs(CONFIG, data)[0]
        self.assertEqual(render_outputs(CONFIG, data)[0], first)

        ics = first["calendar.ics"]
        lines = ics.split("\r\n")
        self.assertNotIn("\n", "".join(lines))
        self.assertNotIn("\r", "".join(lines))
        self.assertTrue(all(len(line.encode("utf-8")) <= 75 for line in lines))
        self.assertEqual(lines.count("BEGIN:VEVENT"), 1)
        self.assertIn("UID:2026-12-19-2000-gallery5@rvaburlesque", lines)

        feed = first["feed.xml"]
        self.assertNotIn("<script>", feed)
        self.assertNotIn("<img", feed)
        self.assertIn(">2026-12-19-2000-gallery5@rvaburlesque</guid>", feed)


class RegressionGuardTests(unittest.TestCase):
    def run_with(self, previous, scraped):
        with tempfile.TemporaryDirectory() as directory:
            config = replace(CONFIG, root=Path(directory))
            config.data_dir.mkdir(parents=True)
            events_path = config.data_dir / "events.json"
            events_path.write_text(json.dumps({"events": previous}), encoding="utf-8")
            before = events_path.read_bytes()
            result = run_pipeline(config, SOURCES, lambda source: scraped, now_utc=NOW)
            return result, events_path.read_bytes() != before

    def test_losing_most_active_events_writes_nothing(self):
        previous = [event(title=str(day), date=f"2026-12-{day}") for day in (20, 21, 22, 23)]
        result, changed = self.run_with(previous, previous[:1])
        self.assertFalse(result.ok)
        self.assertFalse(changed)

    def test_expired_history_does_not_block(self):
        previous = [event(title=str(day), date=f"2026-05-{day}") for day in (20, 21, 22, 23)]
        result, changed = self.run_with(previous, [event()])
        self.assertTrue(result.ok, result.errors)
        self.assertTrue(changed)


class SiteSafetyTests(unittest.TestCase):
    app = (ROOT / "site" / "app.js").read_text(encoding="utf-8")
    page = (ROOT / "site" / "index.html").read_text(encoding="utf-8")

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_app_js_parses(self):
        subprocess.run(["node", "--check", str(ROOT / "site" / "app.js")], check=True)

    def test_no_html_string_sinks_or_inline_handlers(self):
        for text in (self.app, self.page):
            self.assertNotRegex(text, r"innerHTML|outerHTML|insertAdjacentHTML|\son\w+=\"|window\.open")

    def test_event_urls_only_reach_links_through_safe_href(self):
        self.assertNotRegex(self.app, r"\.href\s*=\s*(event|ev|e)\.|href:\s*(event|ev|e)\.")
        self.assertIn('parsed.protocol === "http:" || parsed.protocol === "https:"', self.app)

    def test_new_tab_links_set_rel(self):
        for text in (self.app, self.page):
            self.assertEqual(text.count("_blank"), text.count("noopener noreferrer"))

    def test_hub_cross_link(self):
        self.assertIn('href="https://seanperkins.github.io/rva-arts-hub/"', self.page)


if __name__ == "__main__":
    unittest.main()
