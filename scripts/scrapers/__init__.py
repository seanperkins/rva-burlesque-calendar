"""RVA Burlesque scraper package: thin layer over ``rva_calendar_core``.

``scrape_sources()`` runs the sources in scripts/sources.json with per-source
caching, validation and last-good fallback.
"""

import _core_bootstrap  # noqa: F401

from datetime import datetime, timezone

from calendar_config import CONFIG

from rva_calendar_core import build_source_allowed_domains, validate_events
from rva_calendar_core.cache import ScraperCache, read_json, resolve_fallback
from rva_calendar_core.drivers.base import run_sources

from .cache import get_cache
from .claude_scraper import driver
from .merge import merge_events, summarize_merge

__all__ = [
    "get_cache",
    "ScraperCache",
    "merge_events",
    "summarize_merge",
    "run_all_scrapers",
    "scrape_sources",
]


def scrape_sources(
    force_refresh: bool = False,
    sources: list[str] | None = None,
    scrape=driver.scrape,
    *,
    config=CONFIG,
    cache: ScraperCache | None = None,
    now_utc: datetime | None = None,
) -> tuple[list[dict], set[str]]:
    """Return (events, covered source ids).

    A source is covered when its rows come from a successful scrape or a
    still-valid cache entry; a failed source only contributes last-good rows.
    """
    configs = read_json(config.sources_path, [])
    if sources is not None:
        selected = [s for s in sources if s]
        if not selected:
            raise ValueError("sources must not be empty")
        known_ids = {c["id"] for c in configs}
        unknown = sorted(set(selected) - known_ids)
        if unknown:
            raise ValueError(f"unknown source id(s): {', '.join(unknown)}")
        configs = [c for c in configs if c["id"] in selected]
    domains = build_source_allowed_domains(configs)
    active_cache = cache if cache is not None else get_cache()
    now = now_utc or datetime.now(timezone.utc)

    events: list[dict] = []
    covered: set[str] = set()
    needed = []
    for src in configs:
        # A forced run skips the entry but keeps it as the last-good fallback.
        entry = None if force_refresh else active_cache.get(src["id"], now)
        if entry:
            print(f"  [{src['id']}] cached ({len(entry.events)} events)")
            events.extend(entry.events)
            covered.add(src["id"])
        else:
            needed.append(src)

    urls = {c["id"]: c["url"] for c in needed}
    for run in run_sources(needed, scrape):
        error = run.error
        if error is None:
            result = validate_events(
                run.events, config.profile, source_allowed_domains=domains,
                allow_empty=True, now_utc=now)
            error = "; ".join(result.errors) or None
        if error is None:
            active_cache.set(run.source_id, result.events, url=urls[run.source_id], now_utc=now)
            print(f"  [{run.source_id}] {len(result.events)} events")
            events.extend(result.events)
            covered.add(run.source_id)
            continue
        print(f"  [{run.source_id}] failed: {error}")
        entry = active_cache.cache.get(run.source_id)
        if entry:
            events.extend(resolve_fallback(
                entry.last_good_events, entry.last_good_at, now)[1])
    return events, covered


def run_all_scrapers(
    force_refresh: bool = False,
    sources: list[str] | None = None,
) -> list[dict]:
    return scrape_sources(force_refresh, sources)[0]
