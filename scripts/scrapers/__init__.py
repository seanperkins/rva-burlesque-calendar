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
from rva_calendar_core.health import last_success_at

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
    "scrape_sources_detailed",
]


def _sanitize_error(run_error: str | None) -> str:
    if not run_error:
        return "validation failed"
    exc_name = run_error.split(":", 1)[0].strip()
    if exc_name and exc_name.isidentifier():
        return f"scrape failed ({exc_name})"
    return "scrape failed"


def scrape_sources_detailed(
    force_refresh: bool = False,
    sources: list[str] | None = None,
    scrape=driver.scrape,
    *,
    config=CONFIG,
    cache: ScraperCache | None = None,
    now_utc: datetime | None = None,
    prior_events: list[dict] | None = None,
    prior_health: dict | None = None,
) -> tuple[list[dict], set[str], dict[str, tuple]]:
    """Return (events, covered source ids, per-source outcome dict).

    Each outcome maps source_id -> (status, recorded_ts, sanitized_error, quarantined_count),
    matching ``rva_calendar_core.pipeline`` semantics independently of merged counts.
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
    outcomes: dict[str, tuple] = {}
    needed = []
    for src in configs:
        # A forced run skips the entry but keeps it as the last-good fallback.
        entry = None if force_refresh else active_cache.get(src["id"], now)
        if entry:
            print(f"  [{src['id']}] cached ({len(entry.events)} events)")
            events.extend(entry.events)
            covered.add(src["id"])
            outcomes[src["id"]] = ("ok" if entry.events else "empty", entry.scraped_at, None, 0)
        else:
            needed.append(src)

    urls = {c["id"]: c["url"] for c in needed}
    for run in run_sources(needed, scrape):
        error = run.error
        public_error = _sanitize_error(run.error) if run.error else None
        quarantined = 0
        if error is None:
            result = validate_events(
                run.events, config.profile, source_allowed_domains=domains,
                allow_empty=True, now_utc=now)
            quarantined = len(result.quarantined)
            if not result.ok:
                error = "; ".join(result.errors) or "validation failed"
                public_error = "validation failed"
        if error is None:
            active_cache.set(run.source_id, result.events, url=urls[run.source_id], now_utc=now)
            print(f"  [{run.source_id}] {len(result.events)} events")
            events.extend(result.events)
            covered.add(run.source_id)
            ts = active_cache.cache[run.source_id].scraped_at
            outcomes[run.source_id] = ("ok" if result.events else "empty", ts, None, quarantined)
            continue
        print(f"  [{run.source_id}] failed: {error}")
        entry = active_cache.cache.get(run.source_id)
        recorded = (entry and entry.last_good_at) or (
            last_success_at(prior_health, run.source_id) if prior_health else None
        )
        if entry:
            prior_rows = entry.last_good_events or []
        else:
            prior_rows = [r for r in (prior_events or []) if r.get("source") == run.source_id]
        fallback_status, fallback_rows = resolve_fallback(prior_rows, recorded, now)
        if fallback_rows:
            fallback_rows = validate_events(
                fallback_rows, config.profile, source_allowed_domains=domains,
                allow_empty=True, now_utc=now).events
            if not fallback_rows:
                fallback_status = "failed"
        events.extend(fallback_rows)
        outcomes[run.source_id] = (fallback_status, recorded, public_error, quarantined)
    return events, covered, outcomes


def scrape_sources(
    force_refresh: bool = False,
    sources: list[str] | None = None,
    scrape=driver.scrape,
    *,
    config=CONFIG,
    cache: ScraperCache | None = None,
    now_utc: datetime | None = None,
) -> tuple[list[dict], set[str]]:
    """Return (events, covered source ids)."""
    events, covered, _ = scrape_sources_detailed(
        force_refresh=force_refresh, sources=sources, scrape=scrape,
        config=config, cache=cache, now_utc=now_utc,
    )
    return events, covered


def run_all_scrapers(
    force_refresh: bool = False,
    sources: list[str] | None = None,
) -> list[dict]:
    return scrape_sources(force_refresh, sources)[0]
