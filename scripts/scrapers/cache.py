"""Scraper cache, backed by the core, at ``.cache/scraper_cache.json``."""

from calendar_config import CONFIG

from rva_calendar_core.cache import (
    DEFAULT_TTL_HOURS, ScraperCache, configure_default_cache, get_cache, read_json,
)

__all__ = ["SOURCE_TTLS", "ScraperCache", "get_cache"]

SOURCE_TTLS = {"default": DEFAULT_TTL_HOURS} | {
    source["id"]: source.get("cacheTtlHours", DEFAULT_TTL_HOURS)
    for source in read_json(CONFIG.sources_path, [])
}

# Without this the core would cache relative to the current directory.
configure_default_cache(CONFIG.cache_dir / "scraper_cache.json", SOURCE_TTLS)
