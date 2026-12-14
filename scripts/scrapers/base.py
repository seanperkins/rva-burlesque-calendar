"""Scraper base classes and JSON-LD helpers from the core."""

from . import cache  # noqa: F401  (BaseScraper uses the configured default cache)

from rva_calendar_core.drivers.base import (
    BaseScraper, Event, FetchResult, JsonLdExtractor, extract_json_ld,
    find_events_in_json_ld, parse_json_ld_event,
)

__all__ = [
    "BaseScraper", "Event", "FetchResult", "JsonLdExtractor", "extract_json_ld",
    "find_events_in_json_ld", "parse_json_ld_event",
]
