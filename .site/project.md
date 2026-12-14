---
schemaVersion: 1
slug: rva-burlesque-calendar
title: "RVA Burlesque Calendar"
tagline: "Automated Richmond, VA burlesque show aggregator with ICS and RSS feeds."
why: "Local burlesque shows in Richmond get announced across scattered venue pages and Instagram posts. I built an automated scraper pipeline that aggregates upcoming shows into one filterable calendar with subscribable ICS and RSS feeds."
kind: data
tags: ["rva", "calendar", "scraper", "python"]
launched: 2026-05-26
links:
  play: https://seanperkins.github.io/rva-burlesque-calendar/
  repo: https://github.com/seanperkins/rva-burlesque-calendar
facts:
  platform: ["web", "ICS", "RSS"]
  tech: ["Python", "agent-browser", "Leaflet", "GitHub Pages"]
  builtWith: "Python and vanilla JS, written with Claude Code"
---

- Scrapes Richmond venue listings on a schedule and merges confirmed, tentative, and TBA shows into one static JSON feed.
- Runs on a shared self-healing calendar core: a failed source falls back to its last good shows, and `health.json` reports every source.
- Generates subscribable `calendar.ics` and `feed.xml` feeds alongside a filterable list, calendar, and venue map.
- Part of the [RVA Indie Arts Hub](https://seanperkins.github.io/rva-arts-hub/); zero-build static frontend on GitHub Pages.
