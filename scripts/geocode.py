#!/usr/bin/env python3
"""Geocode new venue addresses into site/data/venues.json."""

import _core_bootstrap  # noqa: F401

import sys

from calendar_config import CONFIG
from rva_calendar_core.cli import main

if __name__ == "__main__":
    sys.exit(main(["geocode", *sys.argv[1:]], config=CONFIG))
