#!/usr/bin/env python3
"""RVA Burlesque - scrape orchestrator.

Calls each source listed in scripts/sources.json via Claude + agent-browser,
merges the results into the current site/data/events.json (promoting
tentative entries when a scraped event covers the same source + month),
and writes the result. The scheduled job uses run_pipeline.py instead.

Usage:
    python3 scrape.py                    # normal run with caching
    python3 scrape.py --force            # ignore cache
    python3 scrape.py --stats            # show cache stats
    python3 scrape.py --clear-cache      # clear all cached source data
    python3 scrape.py -o path/events.json
    python3 scrape.py -s gallery5,ember  # only specific sources
"""

import _core_bootstrap  # noqa: F401

import argparse
import sys
from datetime import datetime, timezone
from pathlib import Path

from calendar_config import CONFIG
from rva_calendar_core import build_source_allowed_domains, validate_events
from rva_calendar_core.cache import atomic_write_json, read_json

from scrapers import get_cache, merge_events, scrape_sources, summarize_merge

DEFAULT_DATA_FILE = CONFIG.data_dir / "events.json"


def main():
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
    args = parser.parse_args()

    cache = get_cache()

    if args.stats:
        stats = cache.get_stats()
        print("Cache Statistics:")
        print(f"  Total sources cached: {stats['total_sources']}")
        for source, info in stats.get("sources", {}).items():
            status = "EXPIRED" if info["expired"] else "valid"
            print(f"  - {source}: {info['event_count']} events, {info['age_minutes']} min old ({status})")
        return 0

    if args.clear_cache:
        cache.invalidate_all()
        print("Cache cleared")
        return 0

    sources = [s.strip() for s in args.sources.split(",")] if args.sources else None
    scraped, covered = scrape_sources(force_refresh=args.force, sources=sources)

    output_path = Path(args.output) if args.output else DEFAULT_DATA_FILE

    if args.no_merge:
        merged = scraped
    else:
        # Merge against the live data file, not the output path, so writing to a
        # new file cannot turn a partial scrape into the whole calendar.
        merge_path = Path(args.merge_from) if args.merge_from else DEFAULT_DATA_FILE
        existing = read_json(merge_path, {}).get("events", [])
        merged = merge_events(existing, scraped, covered)
        result = validate_events(
            merged, CONFIG.profile, previous_events=existing, allow_empty=True,
            source_allowed_domains=build_source_allowed_domains(read_json(CONFIG.sources_path, [])))
        if not result.ok:
            print(f"ERROR: not writing: {'; '.join(result.errors)}", file=sys.stderr)
            return 1
        for row in result.quarantined:
            print(f"Quarantined: {'; '.join(row['errors'])}", file=sys.stderr)
        merged = result.events
        diff = summarize_merge(existing, merged)
        print(
            f"\nMerge: before={diff['before_count']} after={diff['after_count']} "
            f"added={diff['added']} removed={diff['removed']}"
        )

    atomic_write_json(output_path, {
        "lastUpdated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "events": merged,
    })
    print(f"Wrote {len(merged)} events to {output_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
