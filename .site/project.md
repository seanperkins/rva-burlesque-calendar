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
  tech: ["Python", "Playwright", "GitHub Pages"]
  builtWith: "Python and vanilla JS, written with Claude Code"
---

- Scrapes Richmond venue listings on a schedule and merges confirmed, tentative, and TBA shows into one static JSON feed.
- Generates subscribable `calendar.ics` and `feed.xml` feeds alongside a filterable web calendar and list view.
- Zero-build static frontend hosted directly on GitHub Pages.
