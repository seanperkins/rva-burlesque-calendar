import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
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

    def test_ended_tentative_and_uncovered_fallback_survive(self):
        ended_tentative = event(title="Past Guess", status="tentative", tentative=True, date="2026-12-01")
        merged = merge_events([ended_tentative], [event(title="Announced")], now_utc=NOW)
        self.assertEqual([row["title"] for row in merged], ["Past Guess", "Announced"])

        upcoming_tentative = event(title="Future Guess", status="tentative", tentative=True, date="2026-12-26")
        fallback_merged = merge_events(
            [upcoming_tentative], [event(title="Cached Show")],
            covered_sources=set(), now_utc=NOW,
        )
        self.assertEqual([row["title"] for row in fallback_merged], ["Cached Show", "Future Guess"])

    def test_failed_source_is_not_covered(self):
        def fail(source):
            raise RuntimeError("blocked")

        with tempfile.TemporaryDirectory() as directory:
            cache = ScraperCache(Path(directory) / "scraper_cache.json")
            with patch("scrapers.get_cache", return_value=cache):
                events, covered = scrape_sources(sources=["gallery5"], scrape=fail)
        self.assertEqual((events, covered), ([], set()))

    def test_unknown_source_id_is_rejected(self):
        with self.assertRaises(ValueError):
            scrape_sources(sources=["does-not-exist"], scrape=lambda s: [])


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

    def test_blocked_page_preserves_active_show_while_clean_empty_covers(self):
        from rva_calendar_core.drivers.claude_browser import ClaudeBrowserDriver
        from scrapers.claude_scraper import driver as burlesque_driver

        ember_source = {"id": "ember", "url": "https://embermusichall.com/events", "allowedDomains": []}
        two_sources = [*SOURCES, ember_source]
        g5 = event(title="Gallery5 Show", date="2026-12-19")
        ember = event(
            source="ember", sourceUrl="https://embermusichall.com/events",
            title="Ember Show", date="2026-12-20", location="Ember",
            address="309 E Broad St, Richmond, VA 23219", url="https://embermusichall.com/e/1",
        )
        with tempfile.TemporaryDirectory() as directory:
            cfg = replace(CONFIG, root=Path(directory))
            cfg.data_dir.mkdir(parents=True)
            r1 = run_pipeline(
                cfg, two_sources,
                lambda s: [g5] if s["id"] == "gallery5" else [ember],
                now_utc=NOW, force=True,
            )
            self.assertTrue(r1.ok)

            def blocked_runner(argv, **_):
                if argv[0] == "agent-browser":
                    return subprocess.CompletedProcess(argv, 0, "", "")
                prompt = argv[argv.index("-p") + 1]
                if "gallery5arts.org" in prompt:
                    return subprocess.CompletedProcess(
                        argv, 0, '{"blocked": true, "reason": "bot check"}', "")
                return subprocess.CompletedProcess(argv, 0, json.dumps([ember]), "")

            d1 = ClaudeBrowserDriver(
                runner=blocked_runner, which=lambda _: None,
                prompt_template=burlesque_driver.prompt_template)
            r2 = run_pipeline(cfg, two_sources, d1.scrape, now_utc=NOW + timedelta(days=2), force=True)
            self.assertTrue(r2.ok)
            g5_health = next(s for s in r2.sources if s["id"] == "gallery5")
            self.assertEqual(g5_health["status"], "cached-fallback")
            self.assertEqual(sorted(e["title"] for e in r2.events), ["Ember Show", "Gallery5 Show"])

            def empty_runner(argv, **_):
                if argv[0] == "agent-browser":
                    return subprocess.CompletedProcess(argv, 0, "", "")
                prompt = argv[argv.index("-p") + 1]
                if "gallery5arts.org" in prompt:
                    return subprocess.CompletedProcess(argv, 0, "[]", "")
                return subprocess.CompletedProcess(argv, 0, json.dumps([ember]), "")

            d2 = ClaudeBrowserDriver(
                runner=empty_runner, which=lambda _: None,
                prompt_template=burlesque_driver.prompt_template)
            r3 = run_pipeline(cfg, two_sources, d2.scrape, now_utc=NOW + timedelta(days=3), force=True)
            self.assertTrue(r3.ok)
            g5_health3 = next(s for s in r3.sources if s["id"] == "gallery5")
            self.assertEqual(g5_health3["status"], "empty")
            self.assertEqual([e["title"] for e in r3.events], ["Ember Show"])

    def test_manual_scrape_unknown_id_live_guard_and_pipeline_lock(self):
        import scrape as scrape_mod
        from rva_calendar_core.lock import PipelineLock

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "site" / "data").mkdir(parents=True)
            (root / "scripts").mkdir(parents=True)
            (root / "scripts" / "sources.json").write_text(json.dumps(SOURCES), encoding="utf-8")
            cfg = replace(CONFIG, root=root)
            live = cfg.data_dir / "events.json"
            four = [event(title=f"Show {d}", date=f"2026-12-2{d}") for d in (0, 1, 2, 3)]
            live.write_text(json.dumps({"lastUpdated": "2026-12-14T12:00:00Z", "events": four}), encoding="utf-8")
            before = live.read_bytes()

            # Unknown source ID with --no-merge exits 1 and never touches live events.json
            rc = scrape_mod.main(
                ["-s", "does-not-exist", "--no-merge"], config=cfg, now_utc=NOW, geocoder=False,
                scrape=lambda s: [],
            )
            self.assertEqual(rc, 1)
            self.assertEqual(live.read_bytes(), before)

            # --no-merge targeting live events.json still enforces the active regression guard
            rc2 = scrape_mod.main(
                ["--no-merge"], config=cfg, now_utc=NOW, geocoder=False, scrape=lambda s: [four[0]],
            )
            self.assertEqual(rc2, 1)
            self.assertEqual(live.read_bytes(), before)

            # Manual scrape and --clear-cache cannot race a scheduled PipelineLock owner
            with PipelineLock(cfg.cache_dir / "pipeline.lock"):
                with self.assertRaises(RuntimeError):
                    scrape_mod.main(["--force"], config=cfg, now_utc=NOW, geocoder=False, scrape=lambda s: four)
                with self.assertRaises(RuntimeError):
                    scrape_mod.main(["--clear-cache"], config=cfg)

            # Default live manual scrape publishes events.json and calendar.ics together
            rc3 = scrape_mod.main(
                ["--force"], config=cfg, now_utc=NOW, geocoder=False, scrape=lambda s: four,
            )
            self.assertEqual(rc3, 0)
            self.assertTrue((cfg.data_dir / "calendar.ics").exists())
            self.assertIn("Show 1", (cfg.data_dir / "calendar.ics").read_text(encoding="utf-8"))

            # Successful --force --no-merge targeting live events.json also updates calendar.ics, feed.xml & health.json
            updated_four = [{**four[0], "title": "Second"}, *four[1:3]]
            rc4 = scrape_mod.main(
                ["--force", "--no-merge"], config=cfg, now_utc=NOW + timedelta(hours=1),
                geocoder=False, scrape=lambda s: updated_four,
            )
            self.assertEqual(rc4, 0)
            self.assertIn("Second", (cfg.data_dir / "calendar.ics").read_text(encoding="utf-8"))
            self.assertIn("Second", (cfg.data_dir / "feed.xml").read_text(encoding="utf-8"))
            self.assertNotIn("Show 0", (cfg.data_dir / "calendar.ics").read_text(encoding="utf-8"))
            health_after = json.loads((cfg.data_dir / "health.json").read_text(encoding="utf-8"))
            g5_after = next(s for s in health_after["sources"] if s["id"] == "gallery5")
            self.assertEqual(g5_after["eventCount"], 3)
            self.assertEqual(g5_after["lastSuccessAt"], (NOW + timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ"))

            # Symlink alias pointing to live events.json updates canonical events.json + feeds + health cleanly
            alias = root / "events-alias.json"
            alias.symlink_to(live)
            updated_two = [{**four[0], "title": "Aliased"}, four[1]]
            rc_alias = scrape_mod.main(
                ["--force", "--no-merge", "-o", str(alias)], config=cfg,
                now_utc=NOW + timedelta(hours=2), geocoder=False, scrape=lambda s: updated_two,
            )
            self.assertEqual(rc_alias, 0)
            self.assertTrue(alias.is_symlink())
            self.assertIn("Aliased", live.read_text(encoding="utf-8"))
            self.assertIn("Aliased", (cfg.data_dir / "calendar.ics").read_text(encoding="utf-8"))
            health_alias = json.loads((cfg.data_dir / "health.json").read_text(encoding="utf-8"))
            self.assertEqual(health_alias["sources"][0]["eventCount"], 2)

            # Parity check: --force --merge-from live reports actual scrape/fallback/quarantine outcomes,
            # matching scheduled run_pipeline even when historical ended rows remain in events.json.
            for mode in (["--force"], ["--force", "--merge-from", str(live)]):
                with self.subTest(mode=mode):
                    with tempfile.TemporaryDirectory() as td:
                        r2 = Path(td)
                        (r2 / "site" / "data").mkdir(parents=True)
                        (r2 / "scripts").mkdir(parents=True)
                        (r2 / "scripts" / "sources.json").write_text(json.dumps(SOURCES), encoding="utf-8")
                        c2 = replace(CONFIG, root=r2)
                        live2 = c2.data_dir / "events.json"
                        hist = [event(title="Ended Show", date="2026-11-01")]
                        args_mode = ["--force", "--merge-from", str(live2)] if "--merge-from" in mode else ["--force"]

                        # Case 1: RuntimeError with no cache -> status="failed", lastSuccessAt=None, eventCount=1
                        live2.write_text(json.dumps({"lastUpdated": "2026-11-01T12:00:00Z", "events": hist}), encoding="utf-8")
                        self.assertEqual(scrape_mod.main(
                            args_mode, config=c2, now_utc=NOW, geocoder=False,
                            scrape=lambda s: (_ for _ in ()).throw(RuntimeError("down")),
                        ), 0)
                        h_fail = json.loads((c2.data_dir / "health.json").read_text(encoding="utf-8"))["sources"][0]
                        self.assertEqual((h_fail["status"], h_fail["lastSuccessAt"], h_fail["eventCount"]), ("failed", None, 1))

                        # Case 2: Clean [] with historical row -> status="empty", eventCount=1
                        self.assertEqual(scrape_mod.main(
                            args_mode, config=c2, now_utc=NOW + timedelta(hours=1), geocoder=False,
                            scrape=lambda s: [],
                        ), 0)
                        h_empty = json.loads((c2.data_dir / "health.json").read_text(encoding="utf-8"))["sources"][0]
                        self.assertEqual((h_empty["status"], h_empty["eventCount"]), ("empty", 1))

                        # Case 3: 2 valid + 1 tinyurl shortener -> quarantined=1
                        mixed = [
                            event(title="Good 1", date="2026-12-20"),
                            event(title="Good 2", date="2026-12-21"),
                            event(title="Bad URL", date="2026-12-22", url="https://tinyurl.com/x"),
                        ]
                        self.assertEqual(scrape_mod.main(
                            args_mode, config=c2, now_utc=NOW + timedelta(hours=2), geocoder=False,
                            scrape=lambda s: mixed,
                        ), 0)
                        h_q = json.loads((c2.data_dir / "health.json").read_text(encoding="utf-8"))["sources"][0]
                        self.assertEqual((h_q["status"], h_q["quarantined"]), ("ok", 1))

                        # Case 4: Blocked page diagnostic marker & validation errors never leak into public health.json
                        from rva_calendar_core.drivers.claude_browser import ClaudeBrowserDriver
                        from scrapers.claude_scraper import driver as b_driver

                        def blocked_runner(argv, **_):
                            if argv[0] == "agent-browser":
                                return subprocess.CompletedProcess(argv, 0, "", "")
                            return subprocess.CompletedProcess(
                                argv, 0, '{"blocked": true, "reason": "LOCAL_DIAGNOSTIC_MARKER <script>x</script>"}', "")

                        blocked_driver = ClaudeBrowserDriver(
                            runner=blocked_runner, which=lambda _: None,
                            prompt_template=b_driver.prompt_template)
                        self.assertEqual(scrape_mod.main(
                            args_mode, config=c2, now_utc=NOW + timedelta(hours=3), geocoder=False,
                            scrape=blocked_driver.scrape,
                        ), 0)
                        health_text = (c2.data_dir / "health.json").read_text(encoding="utf-8")
                        self.assertNotIn("LOCAL_DIAGNOSTIC_MARKER", health_text)
                        self.assertNotIn("<script>", health_text)
                        h_blk = json.loads(health_text)["sources"][0]
                        self.assertEqual(h_blk["error"], "scrape failed (ScrapeError)")

                        # Validation error also stays sanitized
                        self.assertEqual(scrape_mod.main(
                            args_mode, config=c2, now_utc=NOW + timedelta(hours=4), geocoder=False,
                            scrape=lambda s: [event(title="SECRET_PAYLOAD_ROW", url="javascript:alert(1)")],
                        ), 0)
                        health_text2 = (c2.data_dir / "health.json").read_text(encoding="utf-8")
                        self.assertNotIn("SECRET_PAYLOAD_ROW", health_text2)
                        self.assertNotIn("javascript:", health_text2)
                        self.assertEqual(json.loads(health_text2)["sources"][0]["error"], "validation failed")

            # Case 5: Fresh checkout (no local cache) with committed health.json on both sides of 14-day cutoff
            for days_ago, expected_status in ((1, "cached-fallback"), (20, "failed")):
                for use_custom in (False, True):
                    with self.subTest(days_ago=days_ago, use_custom=use_custom):
                        with tempfile.TemporaryDirectory() as td:
                            r3 = Path(td)
                            (r3 / "site" / "data").mkdir(parents=True)
                            (r3 / "scripts").mkdir(parents=True)
                            (r3 / "scripts" / "sources.json").write_text(json.dumps(SOURCES), encoding="utf-8")
                            c3 = replace(CONFIG, root=r3)
                            live3 = c3.data_dir / "events.json"
                            live3.write_text(json.dumps({
                                "lastUpdated": "2026-12-13T12:00:00Z",
                                "events": [event(title="Active Show", date="2026-12-19")],
                            }), encoding="utf-8")
                            ts = (NOW - timedelta(days=days_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
                            (c3.data_dir / "health.json").write_text(json.dumps({
                                "lastUpdated": ts,
                                "sources": [{"id": "gallery5", "status": "ok", "eventCount": 1, "lastSuccessAt": ts}],
                            }), encoding="utf-8")
                            args3 = ["--force", "--merge-from", str(live3)] if use_custom else ["--force"]
                            self.assertEqual(scrape_mod.main(
                                args3, config=c3, now_utc=NOW, geocoder=False,
                                scrape=lambda s: (_ for _ in ()).throw(RuntimeError("down")),
                            ), 0)
                            h3 = json.loads((c3.data_dir / "health.json").read_text(encoding="utf-8"))["sources"][0]
                            self.assertEqual(h3["status"], expected_status)
                            self.assertEqual(h3["lastSuccessAt"], ts)

            # --stats uses configured source TTLs (e.g., 72h for gallery5, not default 168h)
            (root / "scripts" / "sources.json").write_text(
                json.dumps([{**SOURCES[0], "cacheTtlHours": 72}]), encoding="utf-8")
            old_ts = (datetime.now(timezone.utc) - timedelta(hours=96)).strftime("%Y-%m-%dT%H:%M:%SZ")
            cache_path = cfg.cache_dir / "scraper_cache.json"
            cache_obj = json.loads(cache_path.read_text(encoding="utf-8"))
            cache_obj["gallery5"]["scraped_at"] = old_ts
            cache_path.write_text(json.dumps(cache_obj), encoding="utf-8")
            import io
            from contextlib import redirect_stdout
            buf = io.StringIO()
            with redirect_stdout(buf):
                self.assertEqual(scrape_mod.main(["--stats"], config=cfg), 0)
            self.assertIn("EXPIRED", buf.getvalue())

    def test_targeted_refresh_does_not_resurrect_emptied_source(self):
        import scrape as scrape_mod

        ember_source = {"id": "ember", "url": "https://embermusichall.com/events", "allowedDomains": []}
        two_sources = [*SOURCES, ember_source]
        g5 = event(title="Gallery5 Show", date="2026-12-19")
        g5_2 = event(title="Gallery5 Show 2", date="2026-12-21")
        ember = event(
            source="ember", sourceUrl="https://embermusichall.com/events",
            title="Ember Show", date="2026-12-20", location="Ember",
            address="309 E Broad St, Richmond, VA 23219", url="https://embermusichall.com/e/1",
        )
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "site" / "data").mkdir(parents=True)
            (root / "scripts").mkdir(parents=True)
            (root / "scripts" / "sources.json").write_text(json.dumps(two_sources), encoding="utf-8")
            cfg = replace(CONFIG, root=root)
            self.assertEqual(scrape_mod.main(
                ["--force"], config=cfg, now_utc=NOW, geocoder=False,
                scrape=lambda s: [g5, g5_2] if s["id"] == "gallery5" else [ember],
            ), 0)
            self.assertEqual(scrape_mod.main(
                ["--force", "-s", "ember"], config=cfg, now_utc=NOW + timedelta(days=1),
                geocoder=False, scrape=lambda s: [],
            ), 0)
            self.assertEqual(scrape_mod.main(
                ["--force", "-s", "gallery5"], config=cfg, now_utc=NOW + timedelta(days=2),
                geocoder=False, scrape=lambda s: [g5, g5_2],
            ), 0)
            published = json.loads((cfg.data_dir / "events.json").read_text(encoding="utf-8"))["events"]
            self.assertEqual([e for e in published if e["source"] == "ember"], [])
            health = json.loads((cfg.data_dir / "health.json").read_text(encoding="utf-8"))
            ember_h = next(s for s in health["sources"] if s["id"] == "ember")
            self.assertEqual((ember_h["status"], ember_h["eventCount"]), ("empty", 0))

    def test_update_sh_rejected_overlap_does_not_close_browser(self):
        from rva_calendar_core.lock import PipelineLock
        import rva_calendar_core

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            shutil.copytree(ROOT / "scripts", root / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
            (root / "site" / "data").mkdir(parents=True)
            (root / "site" / "data" / "events.json").write_text(json.dumps({"events": []}), encoding="utf-8")
            stub_bin = root / "bin"
            stub_bin.mkdir()
            browser_log = root / "browser.log"
            stub_browser = stub_bin / "agent-browser"
            stub_browser.write_text(f"#!/bin/bash\necho \"$@\" >> {str(browser_log)!r}\n", encoding="utf-8")
            stub_browser.chmod(0o755)
            stub_notify = root / "scripts" / "notify.sh"
            stub_notify.write_text("notify() { :; }\nnotify_error() { :; }\n", encoding="utf-8")

            env = {
                **os.environ,
                "PATH": f"{stub_bin}:{os.environ.get('PATH', '')}",
                "RVA_CALENDAR_CORE_PATH": str(Path(rva_calendar_core.__file__).resolve().parents[1]),
            }
            with PipelineLock(root / ".cache" / "pipeline.lock"):
                proc = subprocess.run(
                    ["bash", str(root / "scripts" / "update.sh")],
                    cwd=root, env=env, capture_output=True, text=True, timeout=30,
                )
            self.assertNotEqual(proc.returncode, 0)
            self.assertFalse(browser_log.exists(), "rejected updater must not call agent-browser close")


class SiteSafetyTests(unittest.TestCase):
    app = (ROOT / "site" / "app.js").read_text(encoding="utf-8")
    page = (ROOT / "site" / "index.html").read_text(encoding="utf-8")

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_app_js_parses(self):
        subprocess.run(["node", "--check", str(ROOT / "site" / "app.js")], check=True)

    def test_no_html_string_sinks_or_inline_handlers(self):
        for text in (self.app, self.page):
            self.assertNotRegex(text, r"innerHTML|outerHTML|insertAdjacentHTML|\son\w+=\"|window\.open")

    @unittest.skipUnless(shutil.which("node"), "node is not installed")
    def test_external_link_and_card_exports_in_node(self):
        probe = r"""
const fs = require('fs');
const vm = require('vm');
const noop = () => {};
class FakeNode {
    constructor(tag) {
        this.tag = tag; this.children = []; this.className = '';
        this.style = {}; this.attrs = {}; this.value = 'all'; this.textContent = '';
        this.classList = { add: noop, remove: noop, toggle: noop, contains: () => false };
    }
    append(...nodes) { this.children.push(...nodes); }
    replaceChildren(...nodes) { this.children = nodes; }
    setAttribute(k, v) { this.attrs[k] = v; }
    addEventListener() {}
}
const ctx = {
    URL, URLSearchParams, Blob, TextEncoder, Intl, Date, console,
    document: {
        getElementById: () => new FakeNode('div'),
        createElement: tag => new FakeNode(tag),
        querySelectorAll: () => [],
        addEventListener: noop,
    },
    window: { location: { pathname: '/', origin: 'https://example.org' } },
    navigator: {},
    localStorage: { getItem: () => null, setItem: noop },
    fetch: () => new Promise(() => {}),
};
vm.runInNewContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
const rejected = ['javascript:alert(1)', 'data:text/html,x', '//evil.example/x', ''].map(u => {
    const n = ctx.externalLink(u, 'cls', 'Label');
    return { tag: n.tag, href: n.href ?? null };
});
const accepted = ['https://gallery5arts.org/show', 'http://example.com/a'].map(u => {
    const n = ctx.externalLink(u, 'cls', 'Label');
    return { tag: n.tag, href: n.href, target: n.target, rel: n.rel };
});
const overnight = {
    source: 'gallery5', title: 'é'.repeat(66) + '🎭',
    date: '2027-01-01', startTime: '23:00', endTime: '01:00',
    status: 'cancelled', location: 'Gallery5', address: '200 W Marshall St',
    url: 'https://gallery5arts.org/' + 'a'.repeat(90),
};
const badSameDayEnd = { ...overnight, endDate: '2027-01-01' };
const badDstGap = { ...overnight, status: 'confirmed', date: '2027-03-14', startTime: '02:30', endTime: '03:15' };
const sameDayNoEndTime = { ...overnight, status: 'confirmed', endDate: '2027-01-01', endTime: null };
const spring = { ...overnight, status: 'confirmed', date: '2027-03-14', startTime: '01:30', endTime: null };
const fall = { ...overnight, status: 'confirmed', date: '2027-11-07', startTime: '00:30', endTime: null };
const exactEnd = { ...overnight, status: 'confirmed', date: '2027-01-01', startTime: '20:00', endTime: null };
const multiDay = { ...overnight, status: 'confirmed', date: '2027-01-01', startTime: '10:00', endDate: '2027-01-02', endTime: null };
const ics = ctx.generateICS(overnight);
const gcal = ctx.getGoogleCalendarUrl(overnight);
const lines = ics.split('\r\n');
const maxOctets = Math.max(...lines.map(l => Buffer.byteLength(l, 'utf8')));
const hasLoneSurrogate = lines.some(l => /[\uD800-\uDBFF](?![\uDC00-\uDFFF])|(?<![\uD800-\uDBFF])[\uDC00-\uDFFF]/.test(l));
console.log(JSON.stringify({
    rejected, accepted, ics, gcal, maxOctets, hasLoneSurrogate,
    activeAt0015ET: ctx.isEventActive(overnight, Date.parse('2027-01-02T05:15:00Z')),
    endedAt0105ET: ctx.isEventActive(overnight, Date.parse('2027-01-02T06:05:00Z')),
    badSameDayActive: ctx.isEventActive(badSameDayEnd, Date.parse('2027-01-02T05:00:00Z')),
    badSameDayIcs: ctx.generateICS(badSameDayEnd),
    badDstGapActive: ctx.isEventActive(badDstGap, Date.parse('2027-01-01T00:00:00Z')),
    badDstGapGcal: ctx.getGoogleCalendarUrl(badDstGap),
    exactEndInclusive: ctx.isEventActive(exactEnd, Date.parse('2027-01-02T03:00:00Z')),
    springActiveAt0800Z: ctx.isEventActive(spring, Date.parse('2027-03-14T08:00:00Z')),
    fallEndedAt0645Z: ctx.isEventActive(fall, Date.parse('2027-11-07T06:45:00Z')),
    fallInclusiveAt0630Z: ctx.isEventActive(fall, Date.parse('2027-11-07T06:30:00Z')),
    icsSameDayNoEnd: ctx.generateICS(sameDayNoEndTime),
    gcalSameDayNoEnd: ctx.getGoogleCalendarUrl(sameDayNoEndTime),
    icsSpring: ctx.generateICS(spring),
    gcalSpring: ctx.getGoogleCalendarUrl(spring),
    icsFall: ctx.generateICS(fall),
    gcalFall: ctx.getGoogleCalendarUrl(fall),
    icsMultiDay: ctx.generateICS(multiDay),
}));
"""
        proc = subprocess.run(
            ["node", "-e", probe, str(ROOT / "site" / "app.js")],
            capture_output=True, text=True, check=True, timeout=30,
        )
        out = json.loads(proc.stdout)
        for item in out["rejected"]:
            self.assertEqual(item["tag"], "span")
            self.assertIsNone(item["href"])
        for item in out["accepted"]:
            self.assertEqual((item["tag"], item["target"], item["rel"]), ("a", "_blank", "noopener noreferrer"))
            self.assertTrue(item["href"].startswith(("http://", "https://")))
        self.assertIn("DTSTART:20270102T040000Z", out["ics"])
        self.assertIn("DTEND:20270102T060000Z", out["ics"])
        self.assertNotIn("TZID=", out["ics"])
        self.assertIn("STATUS:CANCELLED", out["ics"])
        self.assertIn("[CANCELLED]", out["ics"])
        self.assertIn("dates=20270102T040000Z%2F20270102T060000Z", out["gcal"])
        self.assertFalse(out["badSameDayActive"])
        self.assertEqual(out["badSameDayIcs"], "")
        self.assertFalse(out["badDstGapActive"])
        self.assertEqual(out["badDstGapGcal"], "")
        self.assertIn("DTEND:20270102T060000Z", out["icsSameDayNoEnd"])
        self.assertIn("dates=20270102T040000Z%2F20270102T060000Z", out["gcalSameDayNoEnd"])
        self.assertIn("DTSTART:20270314T063000Z", out["icsSpring"])
        self.assertIn("DTEND:20270314T083000Z", out["icsSpring"])
        self.assertIn("dates=20270314T063000Z%2F20270314T083000Z", out["gcalSpring"])
        self.assertIn("DTSTART:20271107T043000Z", out["icsFall"])
        self.assertIn("DTEND:20271107T063000Z", out["icsFall"])
        self.assertIn("dates=20271107T043000Z%2F20271107T063000Z", out["gcalFall"])
        self.assertIn("DTEND:20270103T045959Z", out["icsMultiDay"])
        self.assertLessEqual(out["maxOctets"], 75)
        self.assertFalse(out["hasLoneSurrogate"])
        self.assertTrue(out["activeAt0015ET"])
        self.assertFalse(out["endedAt0105ET"])
        self.assertTrue(out["exactEndInclusive"])
        self.assertTrue(out["springActiveAt0800Z"])
        self.assertFalse(out["fallEndedAt0645Z"])
        self.assertTrue(out["fallInclusiveAt0630Z"])

    def test_new_tab_links_set_rel(self):
        for text in (self.app, self.page):
            self.assertEqual(text.count("_blank"), text.count("noopener noreferrer"))

    def test_hub_cross_link(self):
        self.assertIn('class="hub-banner"', self.page)
        self.assertIn('href="https://rva-arts-hub.netlify.app/?scenes=burlesque"', self.page)

    def test_scraper_prompt_follows_ticket_links_for_prices(self):
        from scrapers.claude_scraper import PROMPT

        self.assertIn("ticket link", PROMPT.lower())
        self.assertIn("costvalue", PROMPT.lower())
        self.assertIn("do not mark the whole source as blocked", PROMPT.lower())

    def test_venue_sources_allow_ticketing_domains(self):
        sources = {
            s["id"]: set(s.get("allowedDomains") or [])
            for s in json.loads((ROOT / "scripts" / "sources.json").read_text(encoding="utf-8"))
        }
        self.assertIn("eventbrite.com", sources["gallery5"])
        self.assertIn("etix.com", sources["ember"])
        self.assertIn("buytickets.at", sources["basic-city"])
        self.assertIn("eventbrite.com", sources["crescent-collective"])
        self.assertIn("eventbrite.com", sources["reveler"])


if __name__ == "__main__":
    unittest.main()
