#!/usr/bin/env python3
"""Offline tests for the read-only GitOps adapter."""

from __future__ import annotations

import json
import unittest

import gitops_readonly_adapter as uut


def _record(**overrides):
    base = {
        "schema": uut.SCHEMA,
        "expected_revision": "main",
        "observed_revision": "main",
        "workload_before_sync": "Synced",
        "workload_before_health": "Healthy",
        "platform_available": True,
        "platform_revision_matches": True,
        "workload_after_sync": "Synced",
        "workload_after_health": "Healthy",
        "observed_revision_digest": "a" * 64,
    }
    base.update(overrides)
    return base


class GitOpsAdapterTests(unittest.TestCase):
    def test_valid_record_passes_all(self):
        result = uut.observation(_record())
        self.assertTrue(all(x["outcome"] == "Passed" for x in result["assertions"]))
        self.assertEqual(len(result["assertions"]), 3)

    def test_workload_before_failure(self):
        record = _record(workload_before_sync="OutOfSync", workload_before_health="Degraded")
        by_id = {x["id"]: x for x in uut.observation(record)["assertions"]}
        self.assertEqual(by_id["workload_before"]["outcome"], "Failed")
        self.assertEqual(by_id["workload_after"]["outcome"], "Passed")
        self.assertEqual(by_id["platform_condition"]["outcome"], "Passed")

    def test_platform_failure(self):
        record = _record(platform_available=False, platform_revision_matches=False, observed_revision="other")
        by_id = {x["id"]: x for x in uut.observation(record)["assertions"]}
        self.assertEqual(by_id["platform_condition"]["outcome"], "Failed")

    def test_adapter_reads_bound_input(self):
        operator = {"inputs": [{"path": "gitops.json"}]}
        snapshot = {"gitops.json": json.dumps(_record()).encode()}
        hooks = uut.adapter()
        result = hooks["observe"](None, operator, snapshot)
        self.assertTrue(all(x["outcome"] == "Passed" for x in result["assertions"]))

    def test_diagnostic_summary(self):
        diag = uut.diagnostic_summary(_record())
        self.assertEqual(diag["schema"], "gitops-readonly-diagnostics-v1")
        self.assertTrue(diag["revision_matches"])

    def test_invalid_schema_rejected(self):
        with self.assertRaisesRegex(ValueError, "keys mismatch"):
            uut.validate_record({"schema": uut.SCHEMA})
