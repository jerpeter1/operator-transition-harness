#!/usr/bin/env python3
"""Summarize HTTP samples over the validated GITOPS-02 or GITOPS-03 interval.

The interval is derived from the selected case evidence, never user-supplied.
This reports sampled requests and unknown gaps only: availability is not graded
and this tool cannot establish the original continuous GITOPS-01 case.
"""
import argparse
import datetime as dt
import importlib.util
import json
import math
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load_module(name, filename):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


HTTP = _load_module("transition_http_summarizer", "summarize-transition-http.py")
GITOPS02 = _load_module("gitops_02_evaluator", "check-gitops-02-drift.py")
GITOPS03 = _load_module("gitops_03_evaluator", "check-gitops-ha.py")


def _timestamp(value, label):
    if not isinstance(value, str):
        raise ValueError(f"{label} must be a timestamp")
    parsed = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() != dt.timedelta(0):
        raise ValueError(f"{label} must include UTC timezone")
    return parsed.astimezone(dt.timezone.utc)


def _validate_case(case, evidence, contract):
    if case == "GITOPS-02":
        result = GITOPS02.evaluate(evidence, contract)
        if (result.get("case") != case or result.get("status") != "Observed"
                or result.get("outcome") != "AutomatedDriftRestored"
                or result.get("blockers")):
            raise ValueError("case evidence did not pass the GITOPS-02 evaluator")
        start = evidence["events"]["drift_patch_receipt"]["started_utc"]
        end = evidence["restored"]["application_captured_utc"]
        pre = evidence["pre"]["captured_utc"]
        post = evidence["restored"]["application_captured_utc"]
        label = "controlled drift patch start through restored Application capture"
    elif case == "GITOPS-03":
        result = GITOPS03.evaluate(evidence)
        if (result.get("case") != case or result.get("status") != "Observed expected HA behavior"
                or result.get("failures")):
            raise ValueError("case evidence did not pass the GITOPS-03 evaluator")
        start = evidence["patch_started_utc"]
        end = evidence["capture_finished_utc"]
        pre = evidence["patch_finished_utc"]
        post = evidence["capture_finished_utc"]
        label = "HA patch start through final evidence capture"
    else:
        raise ValueError("case must be GITOPS-02 or GITOPS-03")
    first, last = _timestamp(start, "case interval start"), _timestamp(end, "case interval end")
    if last <= first:
        raise ValueError("case interval must have positive duration")
    if case == "GITOPS-02" and _timestamp(pre, "pre capture") > first:
        raise ValueError("GITOPS-02 pre capture must precede the patch boundary")
    if _timestamp(post, "post capture") != last:
        raise ValueError("case post-capture boundary does not match the validated interval")
    return first, last, label, result


def _validate_probe(rows, contract):
    if (not rows or rows[0].get("type") != "start" or rows[-1].get("type") != "summary"
            or sum(row.get("type") == "start" for row in rows) != 1
            or sum(row.get("type") == "summary" for row in rows) != 1
            or any(row.get("type") != "sample" for row in rows[1:-1])):
        raise ValueError("probe must contain one start, ordered samples, and one final summary")
    start, summary = rows[0], rows[-1]
    if (start.get("interval_seconds") != contract.get("probe_interval_seconds")
            or start.get("timeout_seconds") != contract.get("probe_timeout_seconds")
            or start.get("expected_status") != 200
            or start.get("expected_body_sha256") != contract.get("expected_body_sha256")):
        raise ValueError("probe settings differ from the pinned 1s/5s/status/body contract")
    started = _timestamp(start.get("started_utc"), "probe.started_utc")
    finished = _timestamp(summary.get("finished_utc"), "probe summary.finished_utc")
    duration = start.get("duration_seconds")
    if type(duration) not in (int, float) or not math.isfinite(duration) or duration <= 0:
        raise ValueError("probe duration must be positive and finite")
    # Reuse the existing strict JSONL validator for record ordering, sample
    # sequence/timing, unique slots, and summary request counts.
    validated = HTTP.summarize(rows, contract, started.isoformat(), finished.isoformat())
    if (type(summary.get("missed_schedule_slots")) is not int
            or summary["missed_schedule_slots"] < 0):
        raise ValueError("probe missed_schedule_slots must be a nonnegative integer")
    if (type(summary.get("interrupted")) is not bool
            or type(summary.get("observation_complete")) is not bool):
        raise ValueError("probe completion flags must be booleans")
    model = start.get("model")
    reported_missed_indices = None
    if model == "fixed-cadence-bounded":
        considered = summary.get("considered_slots")
        missed_indices = summary.get("missed_slot_indices")
        if (type(considered) is not int or not isinstance(missed_indices, list)
                or any(type(slot) is not int for slot in missed_indices)
                or missed_indices != sorted(set(missed_indices))
                or any(slot < 0 or slot >= considered for slot in missed_indices)):
            raise ValueError("fixed-cadence probe has invalid explicit missed slots")
        sample_slots = [sample.get("scheduled_slot") for sample in rows[1:-1]]
        if any(type(slot) is not int or slot < 0 or slot >= considered for slot in sample_slots):
            raise ValueError("fixed-cadence sample has invalid scheduled slot")
        if len(sample_slots) != len(set(sample_slots)):
            raise ValueError("fixed-cadence probe has duplicate actual slots")
        observed_considered = {slot for slot in sample_slots if slot < considered}
        expected_missed = set(range(considered)) - observed_considered
        if set(missed_indices) != expected_missed:
            raise ValueError("fixed-cadence explicit missed slots contradict sample count")
        if summary["missed_schedule_slots"] != len(missed_indices):
            raise ValueError("fixed-cadence missed count contradicts explicit missed slots")
        reported_missed_indices = missed_indices
    else:
        slots = [math.floor(sample["start_offset_seconds"] / contract["probe_interval_seconds"])
                 for sample in rows[1:-1]]
        internally_skipped = sum(max(0, current - previous - 1)
                                 for previous, current in zip(slots, slots[1:]))
        if internally_skipped != summary["missed_schedule_slots"]:
            raise ValueError("probe missed_schedule_slots contradicts recorded scheduled slots")
    if rows[1:-1] and _timestamp(rows[-2]["finished_utc"], "last sample.finished_utc") > finished:
        raise ValueError("probe summary finished before the final sample")
    return start, summary, rows[1:-1], started, finished, validated


def _expected_slots(first, last, probe_start, interval):
    first_index = math.ceil((first - probe_start).total_seconds() / interval - 1e-9)
    last_index = math.ceil((last - probe_start).total_seconds() / interval - 1e-9)
    return range(first_index, last_index)


def summarize(case, evidence, case_contract, http_contract, rows):
    first, last, interval_label, validation = _validate_case(case, evidence, case_contract)
    start, summary, samples, probe_start, probe_finish, _ = _validate_probe(rows, http_contract)
    interval = http_contract["probe_interval_seconds"]
    timeout = http_contract["probe_timeout_seconds"]
    expected_body = http_contract["expected_body_sha256"]
    duration = float(start["duration_seconds"])
    spans = probe_start <= first and probe_finish >= last
    expected = list(_expected_slots(first, last, probe_start, interval))
    expected_set = set(expected)
    in_case = []
    start_overlap = []
    end_overlap = []
    for sample in samples:
        offset = sample["start_offset_seconds"]
        sample_start = _timestamp(sample["started_utc"], "sample.started_utc")
        sample_end = _timestamp(sample["finished_utc"], "sample.finished_utc")
        if first <= sample_start < last:
            in_case.append((sample, math.floor(offset / interval)))
        if sample_start < first <= sample_end:
            start_overlap.append(sample)
        if sample_start < last <= sample_end:
            end_overlap.append(sample)

    observed_slots = {slot for sample, slot in in_case if slot in expected_set}
    missing_slots = expected_set - observed_slots
    unobserved_slots = {
        slot for slot in missing_slots
        if probe_start + dt.timedelta(seconds=slot * interval) < probe_start
        or probe_start + dt.timedelta(seconds=slot * interval) >= probe_finish
    }
    failures, mismatches, windows = 0, 0, []
    active = None
    previous_failed_slot = None
    start_offsets_within_slot = []
    for sample, slot in in_case:
        good = (sample.get("http_status") == 200
                and sample.get("body_sha256") == expected_body
                and sample.get("error") is None)
        mismatch = sample.get("http_status") == 200 and sample.get("body_sha256") != expected_body
        mismatches += int(mismatch)
        within_slot = sample["start_offset_seconds"] - slot * interval
        start_offsets_within_slot.append(within_slot)
        if not good:
            failures += 1
            if active is None or previous_failed_slot is None or slot - previous_failed_slot > 1:
                active = {"first_failed_sample": sample["started_utc"],
                          "last_failed_sample": sample["started_utc"], "samples": 0}
                windows.append(active)
            active["last_failed_sample"] = sample["started_utc"]
            active["samples"] += 1
            previous_failed_slot = slot
        else:
            active = None
            previous_failed_slot = None

    observed_seconds = max(0.0, (probe_finish - probe_start).total_seconds())
    source_samples = len(samples)
    source_failed = sum(not sample["ok"] for sample in samples)
    source_mismatches = sum(sample["http_status"] == 200 and
                            sample["body_sha256"] != expected_body for sample in samples)
    slots_complete = spans and not missing_slots
    result = {
        "case": case,
        "case_evidence_status": validation.get("status"),
        "case_interval": {
            "start_utc": first.isoformat().replace("+00:00", "Z"),
            "end_utc": last.isoformat().replace("+00:00", "Z"),
            "definition": interval_label,
            "duration_seconds": (last - first).total_seconds(),
        },
        "probe_span": {
            "started_utc": probe_start.isoformat().replace("+00:00", "Z"),
            "finished_utc": probe_finish.isoformat().replace("+00:00", "Z"),
            "requested_duration_seconds": duration,
            "observed_duration_seconds": observed_seconds,
            "interrupted": summary.get("interrupted"),
            "observation_complete": summary.get("observation_complete"),
            "spans_entire_case_interval": spans,
            "requested_window_complete": (summary.get("interrupted") is False
                                          and summary.get("observation_complete") is True
                                          and observed_seconds >= duration - 0.01),
        },
        "sampling": {
            "interval_seconds": interval,
            "timeout_seconds": timeout,
            "expected_http_status": 200,
            "expected_body_sha256": expected_body,
            "expected_slots_in_case_interval": len(expected),
            "slots_with_request_started_in_interval": len(observed_slots),
            "missing_scheduled_slots": len(missing_slots),
            "missing_slots_outside_observed_probe_span": len(unobserved_slots),
            "missing_slots_inside_observed_probe_span": len(missing_slots - unobserved_slots),
            "requests_starting_in_case_interval": len(in_case),
            "requests_overlapping_start_boundary": len(start_overlap),
            "requests_overlapping_end_boundary": len(end_overlap),
            "max_sample_start_offset_within_slot_seconds": max(start_offsets_within_slot, default=None),
        },
        "case_requests": {
            "failed_requests": failures,
            "content_mismatches": mismatches,
            "failure_sample_windows": windows,
        },
        "source_probe_totals": {
            "samples": source_samples,
            "failed_requests": source_failed,
            "content_mismatches": source_mismatches,
            "successful_requests": source_samples - source_failed,
            "reported_missed_schedule_slots": summary.get("missed_schedule_slots"),
            "requested_window_complete": (summary.get("interrupted") is False
                                          and summary.get("observation_complete") is True
                                          and observed_seconds >= duration - 0.01),
        },
        "coverage": "Complete scheduled sampling" if slots_complete else "Incomplete or outside probe span",
        "availability_verdict": "Not graded",
        "overall_gitops_01_verdict": "Not established",
        "scope": ("Per-case HTTP samples over the complete evaluator-defined interval only. "
                  "Missing/late slots and boundary gaps are unknown availability; sample windows "
                  "are not continuous outage durations. The broader probe result is retained above. "
                  "This report does not pass or replace the original continuous GITOPS-01 case."),
    }
    if start.get("model") == "fixed-cadence-bounded":
        result["source_probe_totals"]["reported_missed_slot_indices"] = summary["missed_slot_indices"]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=("GITOPS-02", "GITOPS-03"), required=True)
    parser.add_argument("--evidence", required=True, type=Path,
                        help="raw case evidence JSON evaluated by the existing case checker")
    parser.add_argument("--probe", required=True, type=Path, help="private probe-http JSONL")
    parser.add_argument("--contract", type=Path, default=HERE / "gitops-02-contract.json",
                        help="GITOPS-02 case contract; ignored for GITOPS-03")
    parser.add_argument("--http-contract", type=Path, default=HERE / "gitops-01-contract.json")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    try:
        evidence = json.loads(args.evidence.read_text())
        case_contract = json.loads(args.contract.read_text()) if args.case == "GITOPS-02" else {}
        http_contract = json.loads(args.http_contract.read_text())
        rows = [json.loads(line) for line in args.probe.read_text().splitlines()]
        if not all(isinstance(row, dict) for row in rows):
            raise ValueError("probe records must be JSON objects")
        result = summarize(args.case, evidence, case_contract, http_contract, rows)
        descriptor = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w") as handle:
            json.dump(result, handle, indent=2)
            handle.write("\n")
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        parser.exit(2, f"Cannot summarize per-case HTTP evidence: {exc}\n")
    print(json.dumps(result, indent=2))
    return 0 if result["coverage"] == "Complete scheduled sampling" else 1


if __name__ == "__main__":
    raise SystemExit(main())
