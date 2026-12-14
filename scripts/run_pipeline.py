#!/usr/bin/env python3
"""Scrape, merge, geocode and publish site/data in one locked, guarded run."""

import _core_bootstrap  # noqa: F401

import sys

from calendar_config import CONFIG
from rva_calendar_core.cli import main

from scrapers.claude_scraper import driver

if __name__ == "__main__":
    sys.exit(main(["run", *sys.argv[1:]], config=CONFIG, scrape=driver.scrape))
