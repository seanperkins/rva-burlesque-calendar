#!/usr/bin/env python3
"""Validate an events file (default: site/data/events.json)."""

import _core_bootstrap  # noqa: F401

import sys

from calendar_config import CONFIG
from rva_calendar_core.cli import main

if __name__ == "__main__":
    args = sys.argv[1:] or [str(CONFIG.data_dir / "events.json")]
    sys.exit(main(["validate", *args], config=CONFIG))
