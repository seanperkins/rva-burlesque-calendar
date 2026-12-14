#!/usr/bin/env python3
"""Generate site/data/feed.xml (RSS 2.0) from site/data/events.json."""

import _core_bootstrap  # noqa: F401

import sys

from calendar_config import CONFIG
from rva_calendar_core.cli import main

if __name__ == "__main__":
    sys.exit(main(["rss", *sys.argv[1:]], config=CONFIG))
