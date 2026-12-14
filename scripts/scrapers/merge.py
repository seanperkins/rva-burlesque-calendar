"""Burlesque "promote when found" merge, backed by the core."""

from datetime import datetime, timezone
from typing import Iterable

from calendar_config import CONFIG

from rva_calendar_core.merge import dedup_key, tentative_promote


def merge_events(
    existing: list,
    scraped: list,
    covered_sources: set | None = None,
    now_utc: datetime | None = None,
    *,
    source_allowed_domains: dict | None = None,
) -> list:
    """Replace upcoming rows of covered sources with ``scraped``; keep history.

    ``covered_sources`` defaults to the sources present in ``scraped``. Name a
    source explicitly to clear its upcoming rows after a clean empty scrape.
    """
    return tentative_promote(
        existing, scraped, now_utc=now_utc or datetime.now(timezone.utc),
        covered_sources=covered_sources, venue_aliases=CONFIG.venue_aliases,
        source_allowed_domains=source_allowed_domains)


def summarize_merge(before: Iterable[dict], after: Iterable[dict]) -> dict:
    before_list = list(before)
    after_list = list(after)
    before_keys = {dedup_key(e, CONFIG.venue_aliases) for e in before_list}
    after_keys = {dedup_key(e, CONFIG.venue_aliases) for e in after_list}
    return {
        "before_count": len(before_list),
        "after_count": len(after_list),
        "added": len(after_keys - before_keys),
        "removed": len(before_keys - after_keys),
    }
