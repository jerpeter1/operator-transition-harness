import copy
import datetime as dt
import importlib.util
import json
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("gitops_case_http", ROOT / "summarize-gitops-case-http.py")
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
HTTP_CONTRACT = json.loads((ROOT / "gitops-01-contract.json").read_text())
CASE02_CONTRACT = json.loads((ROOT / "gitops-02-contract.json").read_text())

def _load_test_fixture(filename, module_name):
    spec = importlib.util.spec_from_file_location(module_name, ROOT / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CASE02_FIXTURES = _load_test_fixture("test_check_gitops_02_drift.py", "case02_fixtures")
CASE03_FIXTURES = _load_test_fixture("test_check_gitops_ha.py", "case03_fixtures")


def probe(begin="2026-11-11T21:00:00Z", duration=60, *, omit=(), sample_seconds=0.7):
    base = dt.datetime.fromisoformat(begin.replace("Z", "+00:00"))
    start = {"type": "start", "started_utc": begin, "duration_seconds": duration,
             "interval_seconds": 1, "timeout_seconds": 5, "expected_status": 200,
             "expected_body_sha256": HTTP_CONTRACT["expected_body_sha256"]}
    rows = [start]
    sequence = 0
    missed = 0
    previous_slot = None
    for offset in range(duration):
        if offset in omit:
            continue
        when = base + dt.timedelta(seconds=offset)
        finish = when + dt.timedelta(seconds=sample_seconds)
        slot = offset
        if previous_slot is not None:
            missed += max(0, slot - previous_slot - 1)
        previous_slot = slot
        rows.append({"type": "sample", "sequence": sequence, "start_offset_seconds": offset,
                     "elapsed_seconds": sample_seconds, "started_utc": when.isoformat().replace("+00:00", "Z"),
                     "finished_utc": finish.isoformat().replace("+00:00", "Z"),
                     "http_status": 200, "body_sha256": HTTP_CONTRACT["expected_body_sha256"],
                     "ok": True, "error": None})
        sequence += 1
    rows.append({"type": "summary", "samples": sequence, "failed_samples": 0,
                 "successful_samples": sequence, "missed_schedule_slots": missed,
                 "interrupted": False, "observation_complete": True,
                 "finished_utc": (base + dt.timedelta(seconds=duration)).isoformat().replace("+00:00", "Z")})
    return rows


def fixed_probe(begin="2026-11-11T21:00:00Z", duration=60, *, omit=()):
    rows = probe(begin, duration, omit=omit)
    rows[0].update(model="fixed-cadence-bounded", max_in_flight=2)
    sequence = 0
    actual_slots = []
    for row in rows[1:-1]:
        slot = int(row["start_offset_seconds"])
        row["scheduled_slot"] = slot
        row["sequence"] = sequence
        sequence += 1
        actual_slots.append(slot)
    considered = duration
    missed = sorted(set(range(considered)) - set(actual_slots))
    rows[-1].update(model="fixed-cadence-bounded", max_in_flight=2,
                     considered_slots=considered, missed_slot_indices=missed,
                     samples=sequence, successful_samples=sequence,
                     missed_schedule_slots=len(missed))
    return rows


def case02_evidence():
    result = CASE02_FIXTURES.evidence()
    stamp = CASE02_FIXTURES.stamp
    result["events"]["drift_patch_receipt"]["started_utc"] = stamp(10.5)
    result["events"]["drift_patch_receipt"]["finished_utc"] = stamp(11)
    result["drift"]["captured_utc"] = stamp(15)
    result["restored"]["deployment_captured_utc"] = stamp(44)
    result["restored"]["application_captured_utc"] = stamp(44.5)
    return result


class PerCaseHTTPTests(unittest.TestCase):
    def evaluate(self, case, evidence, rows):
        contract = CASE02_CONTRACT if case == "GITOPS-02" else {}
        return MODULE.summarize(case, evidence, contract, HTTP_CONTRACT, rows)

    def test_good_defined_gitops02_interval_includes_both_boundary_overlaps(self):
        result = self.evaluate("GITOPS-02", case02_evidence(), probe())
        self.assertEqual(result["case_interval"]["start_utc"], "2026-11-11T21:00:10.500000Z")
        self.assertEqual(result["sampling"]["expected_slots_in_case_interval"], 34)
        self.assertEqual(result["sampling"]["requests_starting_in_case_interval"], 34)
        self.assertEqual(result["sampling"]["requests_overlapping_start_boundary"], 1)
        self.assertEqual(result["sampling"]["requests_overlapping_end_boundary"], 1)
        self.assertEqual(result["sampling"]["missing_scheduled_slots"], 0)
        self.assertEqual(result["coverage"], "Complete scheduled sampling")
        self.assertEqual(result["availability_verdict"], "Not graded")
        self.assertEqual(result["overall_gitops_01_verdict"], "Not established")

    def test_missing_middle_slot_is_reported_as_unknown_gap(self):
        rows = probe(omit={20})
        result = self.evaluate("GITOPS-02", case02_evidence(), rows)
        self.assertEqual(result["sampling"]["missing_scheduled_slots"], 1)
        self.assertEqual(result["sampling"]["missing_slots_inside_observed_probe_span"], 1)
        self.assertEqual(result["coverage"], "Incomplete or outside probe span")

    def test_probe_truncated_before_case_end_is_incomplete(self):
        rows = probe(duration=40)
        evidence = case02_evidence()
        evidence["restored"]["deployment_captured_utc"] = CASE02_FIXTURES.stamp(44)
        evidence["restored"]["application_captured_utc"] = CASE02_FIXTURES.stamp(44.5)
        result = self.evaluate("GITOPS-02", evidence, rows)
        self.assertFalse(result["probe_span"]["spans_entire_case_interval"])
        self.assertEqual(result["sampling"]["missing_slots_outside_observed_probe_span"], 5)
        self.assertEqual(result["coverage"], "Incomplete or outside probe span")

    def test_invalid_case_evidence_is_rejected_by_existing_evaluator(self):
        evidence = case02_evidence()
        evidence["events"]["interventions"] = ["manual restore"]
        with self.assertRaisesRegex(ValueError, "GITOPS-02 evaluator"):
            self.evaluate("GITOPS-02", evidence, probe())

        evidence = CASE03_FIXTURES.fixture()
        evidence["interventions"] = ["operator restart"]
        with self.assertRaisesRegex(ValueError, "GITOPS-03 evaluator"):
            self.evaluate("GITOPS-03", evidence, probe(begin="2026-11-11T21:59:50Z", duration=50))

    def test_gitops03_uses_patch_through_capture_boundaries(self):
        evidence = CASE03_FIXTURES.fixture()
        start = "2026-11-11T21:59:50Z"
        rows = probe(begin=start, duration=50)
        result = self.evaluate("GITOPS-03", evidence, rows)
        self.assertEqual(result["case_interval"]["start_utc"], "2026-11-11T22:00:00Z")
        self.assertEqual(result["case_interval"]["end_utc"], "2026-11-11T22:00:32Z")
        self.assertEqual(result["sampling"]["requests_starting_in_case_interval"], 32)
        self.assertEqual(result["coverage"], "Complete scheduled sampling")
        self.assertEqual(result["availability_verdict"], "Not graded")

    def test_source_probe_failures_are_retained_separately(self):
        rows = probe()
        rows[5].update(http_status=None, body_sha256=None, ok=False, error="request_failed")
        rows[-1].update(failed_samples=1, successful_samples=59)
        result = self.evaluate("GITOPS-02", case02_evidence(), rows)
        self.assertEqual(result["source_probe_totals"]["failed_requests"], 1)
        self.assertEqual(result["case_requests"]["failed_requests"], 0)
        self.assertEqual(result["source_probe_totals"]["samples"], 60)

    def test_fixed_cadence_consumer_accepts_and_counts_explicit_unknown_slot(self):
        rows = fixed_probe(omit={20})
        result = self.evaluate("GITOPS-02", case02_evidence(), rows)
        self.assertEqual(result["source_probe_totals"]["reported_missed_schedule_slots"], 1)
        self.assertEqual(result["source_probe_totals"]["reported_missed_slot_indices"], [20])
        self.assertEqual(result["sampling"]["missing_scheduled_slots"], 1)

    def test_fixed_cadence_consumer_rejects_inconsistent_explicit_miss_list(self):
        rows = fixed_probe()
        rows[-1]["missed_slot_indices"] = [20]
        rows[-1]["missed_schedule_slots"] = 1
        with self.assertRaisesRegex(ValueError, "partitioned|explicit missed|contradict"):
            MODULE._validate_probe(rows, HTTP_CONTRACT)


if __name__ == "__main__":
    unittest.main()
