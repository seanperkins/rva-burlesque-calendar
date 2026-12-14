#!/usr/bin/env python3
"""RVA Burlesque - scrape orchestrator.

Calls each source listed in scripts/sources.json via Claude + agent-browser,
merges the results into the current site/data/events.json (promoting
tentative entries when a scraped event covers the same source + month),
and publishes atomically under PipelineLock.

Usage:
    python3 scrape.py                    # normal run with caching
    python3 scrape.py --force            # ignore cache
    python3 scrape.py --stats            # show cache stats
    python3 scrape.py --clear-cache      # clear all cached source data (locked)
    python3 scrape.py -o path/events.json
    python3 scrape.py -s gallery5,ember  # only specific sources
"""

import _core_bootstrap  # noqa: F401

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

from calendar_config import CONFIG
from rva_calendar_core import (
    build_source_allowed_domains, clear_cache, render_outputs, run_pipeline, validate_events,
)
from rva_calendar_core.cache import (
    DEFAULT_TTL_HOURS, ScraperCache, atomic_write_batch, dump_json, load_uid_registry,
    prune_uid_registry, read_json,
)
from rva_calendar_core.geocode import Geocoder, compute_venues
from rva_calendar_core.health import build_health, last_success_at, load_health, source_health
from rva_calendar_core.lock import PipelineLock

from scrapers import merge_events, scrape_sources_detailed, summarize_merge
from scrapers.claude_scraper import driver

DEFAULT_DATA_FILE = CONFIG.data_dir / "events.json"


def _parse_sources(raw: str | None) -> list[str] | None:
    if raw is None:
        return None
    selected = [s.strip() for s in raw.split(",") if s.strip()]
    if not selected:
        raise ValueError("--sources requires at least one source id")
    return selected


def main(argv=None, *, config=None, scrape=None, now_utc=None, geocoder=None) -> int:
    parser = argparse.ArgumentParser(description="Scrape RVA burlesque events")
    parser.add_argument("--force", action="store_true", help="Force refresh, ignore cache")
    parser.add_argument("--stats", action="store_true", help="Show cache statistics")
    parser.add_argument("--clear-cache", action="store_true", help="Clear all cached data")
    parser.add_argument("--output", "-o", type=str, help="Output file path (default: site/data/events.json)")
    parser.add_argument("--sources", "-s", type=str, help="Comma-separated list of source IDs to scrape")
    parser.add_argument("--no-merge", action="store_true", help="Write scraped events only (skip merge with existing)")
    parser.add_argument(
        "--merge-from",
        type=str,
        help="Existing events file to merge into (default: site/data/events.json, even when -o differs)",
    )
    parser.add_argument("--allow-regression", action="store_true",
                        help="Allow an active-event count drop over 50%%")
    args = parser.parse_args(argv)

    cfg = config or CONFIG
    live_events_path = (cfg.data_dir / "events.json").resolve()

    all_sources = read_json(cfg.sources_path, [])
    if not isinstance(all_sources, list):
        print(f"ERROR: {cfg.sources_path} is not a JSON list of sources", file=sys.stderr)
        return 1
    ttls = {s["id"]: s.get("cacheTtlHours", DEFAULT_TTL_HOURS) for s in all_sources}

    if args.stats:
        cache = ScraperCache(cfg.cache_dir / "scraper_cache.json", ttls=ttls)
        stats = cache.get_stats()
        print("Cache Statistics:")
        print(f"  Total sources cached: {stats['total_sources']}")
        for source, info in stats.get("sources", {}).items():
            status = "EXPIRED" if info["expired"] else "valid"
            print(f"  - {source}: {info['event_count']} events, {info['age_minutes']} min old ({status})")
        return 0

    if args.clear_cache:
        clear_cache(cfg)
        print("Cache cleared")
        return 0

    try:
        selected = _parse_sources(args.sources)
        if selected is not None:
            unknown = sorted(set(selected) - {s["id"] for s in all_sources})
            if unknown:
                raise ValueError(f"unknown source id(s): {', '.join(unknown)}")
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    output_path = Path(args.output).resolve() if args.output else live_events_path
    targets_live = output_path == live_events_path
    scraper = scrape or driver.scrape
    now = now_utc or datetime.now(timezone.utc)
    geo = Geocoder() if geocoder is None else geocoder

    if targets_live and not args.no_merge and not args.merge_from:
        result = run_pipeline(
            cfg,
            all_sources,
            scraper,
            now_utc=now,
            geocoder=geo,
            force=args.force,
            allow_regression=args.allow_regression,
            only_sources=selected,
        )
        for entry in result.sources:
            detail = f" ({entry['error']})" if entry.get("error") else ""
            print(f"  [{entry['id']}] {entry['status']}: {entry['eventCount']} events{detail}")
        if not result.ok:
            print(f"ERROR: not writing: {'; '.join(result.errors)}", file=sys.stderr)
            return 1
        print(f"Wrote {len(result.events)} events to {output_path}")
        return 0

    with PipelineLock(cfg.cache_dir / "pipeline.lock") as lock:
        live_existing = read_json(live_events_path, {}).get("events", [])
        health_path = cfg.data_dir / "health.json"
        prior_health = load_health(health_path)
        cache = ScraperCache(cfg.cache_dir / "scraper_cache.json", ttls=ttls, autosave=False)
        scraped, covered, outcomes = scrape_sources_detailed(
            force_refresh=args.force,
            sources=selected,
            scrape=scraper,
            config=cfg,
            cache=cache,
            now_utc=now,
            prior_events=live_existing if targets_live else None,
            prior_health=prior_health if targets_live else None,
        )

        domains = build_source_allowed_domains(all_sources)
        if args.no_merge:
            merged = scraped
            existing_for_guard = live_existing if targets_live else None
        else:
            merge_path = Path(args.merge_from) if args.merge_from else live_events_path
            existing = read_json(merge_path, {}).get("events", [])
            merged = merge_events(
                existing, scraped, covered, now_utc=now, source_allowed_domains=domains
            )
            existing_for_guard = live_existing if targets_live else existing
        result = validate_events(
            merged,
            cfg.profile,
            previous_events=existing_for_guard,
            allow_empty=True,
            allow_regression=args.allow_regression,
            source_allowed_domains=domains,
            now_utc=now,
            compare_projected=True,
        )
        if not result.ok:
            print(f"ERROR: not writing: {'; '.join(result.errors)}", file=sys.stderr)
            return 1
        for row in result.quarantined:
            print(f"Quarantined: {'; '.join(row['errors'])}", file=sys.stderr)
        merged = result.events

        if not args.no_merge:
            diff = summarize_merge(existing, merged)
            print(
                f"\nMerge: before={diff['before_count']} after={diff['after_count']} "
                f"added={diff['added']} removed={diff['removed']}"
            )

        payload = {
            "lastUpdated": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "events": merged,
        }
        batch: dict[Path, str] = {
            output_path: dump_json(payload),
            cache.path: cache.dumps(),
        }
        if targets_live:
            registry_path = cfg.cache_dir / "uid_registry.json"
            outputs, registry = render_outputs(cfg, payload, load_uid_registry(registry_path), now)
            for name, text in outputs.items():
                batch[cfg.data_dir / name] = text
            batch[registry_path] = dump_json(prune_uid_registry(registry, now), sort_keys=True)
            prior_by_id = {
                e["id"]: e for e in (prior_health or {}).get("sources", [])
                if isinstance(e, dict) and "id" in e
            }
            entries = []
            for src in all_sources:
                sid = src["id"]
                count = sum(1 for e in merged if e["source"] == sid)
                if sid in outcomes:
                    st, recorded, err, quarantined = outcomes[sid]
                    ts = recorded or last_success_at(prior_health, sid)
                    entries.append(source_health(sid, st, count, ts, err, quarantined))
                else:
                    prev = prior_by_id.get(sid)
                    entry = cache.cache.get(sid)
                    ts = (prev and prev.get("lastSuccessAt")) or (entry and entry.last_good_at)
                    st = (prev and prev.get("status")) or ("ok" if count else "empty")
                    entries.append(source_health(
                        sid, st, count, ts,
                        prev and prev.get("error"),
                        (prev and prev.get("quarantined")) or 0,
                    ))
            health = build_health(entries, now, prior_health)
            if read_json(health_path) != health:
                batch[health_path] = dump_json(health)
            if geo:
                venues_path = cfg.data_dir / "venues.json"
                venues, venues_changed = compute_venues(merged, venues_path, geo)
                if venues_changed:
                    batch[venues_path] = dump_json(venues, sort_keys=True)
        lock.run_fenced(lambda: atomic_write_batch(batch))

    print(f"Wrote {len(merged)} events to {output_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
