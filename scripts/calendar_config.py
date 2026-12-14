"""Everything about this calendar that the shared core needs to know."""

import _core_bootstrap  # noqa: F401

from pathlib import Path

from rva_calendar_core import VerticalConfig
from rva_calendar_core.merge import BURLESQUE_VENUE_ALIASES

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SITE_URL = "https://seanperkins.github.io/rva-burlesque-calendar/"

CONFIG = VerticalConfig(
    profile="burlesque",
    root=PROJECT_ROOT,
    uid_domain="rvaburlesque",
    prodid="-//RVA Burlesque//Calendar//EN",
    calendar_name="RVA Burlesque",
    calendar_description=(
        "Burlesque shows in Richmond, VA. Confirmed dates only; tentative "
        "[TBD] dates are kept out of the feed until firmed up."),
    site_url=SITE_URL,
    feed_url=SITE_URL + "data/feed.xml",
    rss_file="feed.xml",
    future_only=False,
    venue_aliases=BURLESQUE_VENUE_ALIASES,
)
