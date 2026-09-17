#!/usr/bin/env python3
"""Report-only TypeSafe review. Never invoke the scraper or write published data."""

import argparse
import json
import os
import shlex
import sys
import tempfile
from datetime import date, datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from reviewing.assessment import TypeSafeClient, candidate_pairs, review_event, review_pair
from reviewing.evidence import capture_pages, event_urls, evidence_for, load_evidence

PROJECT = Path(__file__).resolve().parent.parent


def api_key(env_file):
    value = os.environ.get("TYPESAFE_API_KEY", "").strip()
    if value:
        return value
    if env_file:
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("export "):
                line = line[7:].lstrip()
            name, separator, raw = line.partition("=")
            if separator and name.strip() == "TYPESAFE_API_KEY":
                try:
                    parts = shlex.split(raw, comments=True)
                except ValueError:
                    raise ValueError("Invalid quoting for TYPESAFE_API_KEY in env file") from None
                if len(parts) != 1:
                    raise ValueError("TYPESAFE_API_KEY must contain one nonempty value")
                value = parts[0].strip()
    if not value:
        raise ValueError("Set TYPESAFE_API_KEY or pass --env-file; never put the key on the command line")
    return value


def is_current(event, today):
    if event.get("dateTBA") or not event.get("date"):
        return True
    try:
        return date.fromisoformat(event["date"]) >= today
    except (ValueError, TypeError):
        return True  # Malformed dates need review, not silent exclusion.


def single_line(value):
    return " ".join("".join(c for c in str(value) if c.isprintable() or c.isspace()).split())


def arguments(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", help="Comma-separated source IDs; default: all sources with current events")
    parser.add_argument("--events", type=Path, default=PROJECT / "site/data/events.json",
                        help="Read-only event input (default: published events.json)")
    parser.add_argument("--evidence", type=Path, action="append",
                        help="Saved public-source capture JSON array; repeatable; disables browser capture")
    parser.add_argument("--env-file", type=Path, help="Read TYPESAFE_API_KEY from this file if absent from environment")
    parser.add_argument("--limit", type=int, default=20, help="Maximum events reviewed (default: 20)")
    parser.add_argument("--max-pairs", type=int, default=20, help="Maximum duplicate comparisons (default: 20; 0 disables)")
    parser.add_argument("--max-pages", type=int, default=20, help="Maximum public pages captured (default: 20)")
    args = parser.parse_args(argv)
    if args.limit < 1 or args.max_pairs < 0 or args.max_pages < 1:
        parser.error("--limit and --max-pages must be positive; --max-pairs must be nonnegative")
    return args


def run(args):
    data = json.loads(args.events.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("events"), list):
        raise ValueError("Event input must be an object containing an events array")
    events = data["events"]
    if any(not isinstance(e, dict) or not isinstance(e.get("title"), str)
           or not isinstance(e.get("source"), str) for e in events):
        raise ValueError("Each event must have string title and source fields")
    sources = json.loads((PROJECT / "scripts/sources.json").read_text(encoding="utf-8"))
    sources_by_id = {source["id"]: source for source in sources}
    requested = {s.strip() for s in args.sources.split(",") if s.strip()} if args.sources else None
    if args.sources is not None and not requested:
        raise ValueError("--sources must include at least one source ID")
    unknown = (requested or set()) - (set(sources_by_id) | {e["source"] for e in events})
    if unknown:
        raise ValueError("Unknown source IDs: " + ", ".join(sorted(unknown)))
    today = datetime.now(ZoneInfo("America/New_York")).date()
    eligible = [(index, event) for index, event in enumerate(events)
                if (requested is None or event["source"] in requested) and is_current(event, today)]
    eligible.sort(key=lambda item: (str(item[1].get("date") or "9999"), item[1]["title"], item[0]))
    selected = eligible[:args.limit]
    client = TypeSafeClient(api_key(args.env_file)) if selected else None
    candidates = [event for _, event in selected]
    urls = list(dict.fromkeys(url for event in candidates for url in event_urls(event, sources_by_id)))
    captures = load_evidence(args.evidence) if args.evidence else capture_pages(urls[:args.max_pages])

    report_root = PROJECT / ".cache/reviews"
    report_root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ-")
    directory = Path(tempfile.mkdtemp(prefix=stamp, dir=report_root))
    evidence_path = directory / "evidence.json"
    evidence_path.write_text(json.dumps(captures, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    matching = [evidence_for(event, captures, sources_by_id) for event in candidates]
    event_results = []
    for (index, event), evidence in zip(selected, matching):
        result = review_event(event, evidence, client)
        result["inputIndex"] = index
        event_results.append(result)
    all_pairs = candidate_pairs(candidates)
    pair_results = []
    for left, right in all_pairs[:args.max_pairs]:
        result = review_pair(candidates[left], candidates[right], matching[left], matching[right], client)
        result["inputIndices"] = [selected[left][0], selected[right][0]]
        pair_results.append(result)

    results = event_results + pair_results
    unverified = sum(result["review"] is None for result in results)
    source_errors = [{"url": capture.get("requestedUrl", capture.get("url", "")), "error": capture["error"]}
                     for capture in captures if capture.get("error")]
    incomplete = bool(unverified or source_errors)
    reviews = [result["review"] for result in results if result["review"] is not None]
    report = {
        "generatedAt": datetime.now(timezone.utc).isoformat(),
        "mode": "report-only", "status": "incomplete" if incomplete else "reviewed",
        "input": str(args.events.resolve()), "calendarDate": today.isoformat(),
        "policy": {"confidenceThreshold": 0.8, "automaticChanges": False,
                   "note": "Advisory judgments, not truth or publishing approval. Existing statuses are unchanged."},
        "coverage": {
            "eligibleEvents": len(eligible), "reviewedEvents": len(selected),
            "omittedEvents": max(0, len(eligible) - len(selected)),
            "candidatePairs": len(all_pairs), "reviewedPairs": len(pair_results),
            "omittedPairs": max(0, len(all_pairs) - len(pair_results)),
            "evidenceMode": "saved" if args.evidence else "browser",
            "requestedPages": len(urls),
            "omittedCapturePages": 0 if args.evidence else max(0, len(urls) - args.max_pages),
            "unverifiedJudgments": unverified,
        },
        "evidenceFile": str(evidence_path), "sourceErrors": source_errors,
        "models": sorted({review["model"] for review in reviews}),
        "usage": {name: sum(review.get("usage", {}).get(name, 0) for review in reviews)
                  for name in ("input_tokens", "output_tokens")},
        "events": event_results, "pairs": pair_results,
    }
    report_path = directory / "report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    flagged_events = sum(result["needsReview"] for result in event_results)
    flagged_pairs = sum(result["needsReview"] for result in pair_results)
    print(f"Report-only review: {len(selected)} events, {len(pair_results)} duplicate comparisons.")
    print(f"Needs human review: {flagged_events} events, {flagged_pairs} pairs. Unverified: {unverified}.")
    for result in event_results:
        if result["needsReview"]:
            fields = ", ".join(f"{finding['field']}: {finding['code']}" for finding in result["findings"])
            print(f"  {single_line(result['event']['title'])}: {single_line(fields)}")
    for result in pair_results:
        if result["needsReview"]:
            outcome = result["review"]["answers"]["duplicate"]["choice"] if result["review"] else "unverified"
            print(f"  Pair ({outcome}): {single_line(result['left']['title'])} / {single_line(result['right']['title'])}")
    for failure in source_errors:
        print(f"  Source unavailable: {single_line(failure['url'])}: {single_line(failure['error'])}")
    coverage = report["coverage"]
    print(f"Omitted by limits: {coverage['omittedEvents']} events, {coverage['omittedPairs']} pairs, "
          f"{coverage['omittedCapturePages']} source pages.")
    print(f"Report: {report_path}")
    print("Events, feeds, and publishing state were not changed.")
    return 1 if incomplete else 0


def main(argv=None):
    try:
        return run(arguments(argv))
    except (ValueError, OSError) as error:
        print(f"Review failed: {single_line(error)}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Review interrupted.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
