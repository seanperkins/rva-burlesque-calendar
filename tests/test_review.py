import copy
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import review

from reviewing.assessment import candidate_pairs, review_event, review_pair, validate_response
from reviewing.evidence import canonical_url, evidence_for, load_evidence


EVENT = {
    "source": "gallery5", "sourceUrl": "https://gallery5arts.org/calendar",
    "title": "Example Burlesque", "date": "2026-09-19", "startTime": "21:00",
    "location": "Gallery5", "address": "200 W Marshall St, Richmond",
    "status": "tentative", "dateTBA": False,
    "description": "An extracted description is not source evidence.",
}
CAPTURE = {
    "url": "https://gallery5arts.org/calendar/", "title": "Calendar",
    "capturedAt": "2026-09-17T00:00:00Z",
    "text": "Example Burlesque. September 19, 2026, at Gallery5, Richmond. Show 9pm.",
}


def answer(selected, options, confidence=1.0):
    return {"type": "choice", "choice": selected, "confidence": confidence,
            "probabilities": {option: float(option == selected) for option in options}}


def response():
    return {"model": "test-model", "usage": {"input_tokens": 10, "output_tokens": 5},
            "answers": {
                "relevance": answer("in_scope", ["in_scope", "out_of_scope", "uncertain"]),
                "date": answer("supported", ["supported", "contradicted", "unknown"]),
                "venue": answer("supported", ["supported", "contradicted", "unknown"]),
                "status": answer("announced", ["announced", "cancelled", "postponed", "unknown"]),
            }}


class RecordedClient:
    """Only the remote judgment is substituted; review policy runs unchanged."""
    def __init__(self, payload):
        self.payload = payload

    def evaluate(self, state, kind):
        return copy.deepcopy(self.payload)


class ReviewPolicyTests(unittest.TestCase):
    def test_supported_review_never_promotes_or_rewrites_input(self):
        event = copy.deepcopy(EVENT)
        before = copy.deepcopy(event)
        result = review_event(event, [CAPTURE], RecordedClient(response()))
        self.assertFalse(result["needsReview"])
        self.assertEqual(event, before)
        self.assertEqual(result["event"]["status"], "tentative")

    def test_uncertain_and_conflicting_fields_are_visible_for_review(self):
        payload = response()
        payload["answers"]["date"] = answer("contradicted", ["supported", "contradicted", "unknown"])
        payload["answers"]["venue"] = answer("supported", ["supported", "contradicted", "unknown"], .2)
        result = review_event(EVENT, [CAPTURE], RecordedClient(payload))
        self.assertTrue(result["needsReview"])
        self.assertEqual({f["field"] for f in result["findings"]}, {"date", "venue"})
        self.assertEqual(result["review"]["answers"]["date"]["choice"], "contradicted")

    def test_missing_source_cannot_be_confirmed_from_extracted_description(self):
        result = review_event(EVENT, [], RecordedClient(response()))
        self.assertTrue(result["needsReview"])
        self.assertIsNone(result["review"])
        self.assertEqual(result["findings"][0]["code"], "missing_evidence")

    def test_malformed_remote_result_cannot_be_treated_as_supported(self):
        payload = response()
        payload["answers"]["date"]["confidence"] = float("nan")
        with self.assertRaises(ValueError):
            validate_response(payload, "event")
        result = review_event(EVENT, [CAPTURE], RecordedClient(payload))
        self.assertTrue(result["needsReview"])
        self.assertIsNone(result["review"])

    def test_pair_generation_keeps_conflicting_venues_but_skips_distinct_dates(self):
        same_day = {**EVENT, "source": "other", "location": "A different venue", "title": "Student Showcase"}
        another_day = {**EVENT, "date": "2026-09-20"}
        undated = {**EVENT, "date": None, "dateTBA": True}
        pairs = candidate_pairs([EVENT, same_day, another_day, undated])
        self.assertIn((0, 1), pairs)
        self.assertNotIn((0, 2), pairs)
        self.assertIn((0, 3), pairs)

    def test_duplicate_is_reported_without_merging_events(self):
        other = {**EVENT, "title": "Example Burlesque Show"}
        before = copy.deepcopy([EVENT, other])
        payload = {"model": "test-model", "usage": {"input_tokens": 5, "output_tokens": 2},
                   "answers": {"duplicate": answer("same", ["same", "different", "uncertain"])}}
        result = review_pair(EVENT, other, [CAPTURE], [CAPTURE], RecordedClient(payload))
        self.assertTrue(result["needsReview"])
        self.assertEqual(result["review"]["answers"]["duplicate"]["choice"], "same")
        self.assertEqual([EVENT, other], before)


    def test_shared_page_is_not_double_counted_against_pair_evidence_limit(self):
        capture = {**CAPTURE, "text": CAPTURE["text"] + "\nOther public listings." * 1800}
        payload = {"model": "test-model", "usage": {"input_tokens": 5, "output_tokens": 2},
                   "answers": {"duplicate": answer("same", ["same", "different", "uncertain"])}}
        result = review_pair(EVENT, EVENT, [capture], [capture], RecordedClient(payload))
        self.assertEqual([finding["code"] for finding in result["findings"]], ["same"])

    def test_failed_secondary_source_does_not_discard_valid_primary_evidence(self):
        failed = {**CAPTURE, "url": "https://example.org/unavailable", "error": "blocked"}
        result = review_event(EVENT, [CAPTURE, failed], RecordedClient(response()))
        self.assertEqual((result["review"] or {}).get("answers", {}).get("date", {}).get("choice"), "supported")
        self.assertTrue(result["needsReview"])
        self.assertIn("unavailable_source", [finding["code"] for finding in result["findings"]])


class EvidenceTests(unittest.TestCase):
    def test_url_matching_preserves_event_identifying_query_parameters(self):
        self.assertEqual(canonical_url("https://example.org/events/#top"), "https://example.org/events")
        self.assertNotEqual(canonical_url("https://example.org/event?id=1"), canonical_url("https://example.org/event?id=2"))
        matches = evidence_for(EVENT, [CAPTURE, {**CAPTURE, "url": "https://unrelated.org/"}], {})
        self.assertEqual([c["url"] for c in matches], [CAPTURE["url"]])

    def test_generated_calendar_json_is_not_accepted_as_source_capture(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "not-evidence.json"
            path.write_text(json.dumps([EVENT]))
            with self.assertRaises(ValueError):
                load_evidence([path])


class CommandTests(unittest.TestCase):
    def test_unavailable_evidence_returns_incomplete_report_without_touching_feeds(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "scripts").mkdir()
            (root / "scripts/sources.json").write_text(json.dumps([{
                "id": "gallery5", "url": CAPTURE["url"],
            }]))
            events_path = root / "events.json"
            events_path.write_text(json.dumps({"events": [{**EVENT, "date": "2999-09-19"}]}))
            capture_path = root / "evidence.json"
            capture_path.write_text("[]")
            feed_path = root / "calendar.ics"
            feed_path.write_text("unchanged feed")
            before = {path: path.read_bytes() for path in (events_path, capture_path, feed_path)}
            args = SimpleNamespace(events=events_path, sources="gallery5", limit=20,
                                   max_pairs=20, max_pages=20, evidence=[capture_path], env_file=None)
            with patch.object(review, "PROJECT", root), \
                    patch.dict("os.environ", {"TYPESAFE_API_KEY": "test-not-a-real-key"}), \
                    contextlib.redirect_stdout(io.StringIO()) as output:
                status = review.run(args)
            reports = list((root / ".cache/reviews").glob("*/report.json"))
            result = json.loads(reports[0].read_text())
            self.assertEqual(status, 1)
            self.assertEqual(result["status"], "incomplete")
            self.assertEqual(result["coverage"]["unverifiedJudgments"], 1)
            self.assertTrue(result["events"][0]["needsReview"])
            self.assertEqual({path: path.read_bytes() for path in before}, before)
            self.assertNotIn("test-not-a-real-key", output.getvalue())
            self.assertNotIn("test-not-a-real-key", reports[0].read_text())


if __name__ == "__main__":
    unittest.main()
