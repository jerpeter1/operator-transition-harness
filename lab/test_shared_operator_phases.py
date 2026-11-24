import unittest
from dataclasses import replace
from unittest.mock import Mock

import shared_operator_phases as phases


class Backend:
    mode = "offline"
    source_sha256 = "a" * 64

    def __init__(self):
        self.now = 0
        self.calls = []
        self.override = {}

    def execute(self, phase, ctx):
        self.calls.append((phase, ctx))
        if phase in self.override:
            return self.override[phase](ctx)
        if phase == "export_evidence":
            return phases.Evidence("b" * 64)
        if phase == "safe_stop":
            return phases.SafetyReceipt(ctx.plan.attempt_id, ctx.plan.target, ctx.plan.disposition, "c" * 64)
        return "Passed"


class SharedPhaseTests(unittest.TestCase):
    def setUp(self):
        self.backend = Backend()
        self.plan = phases.Plan("offline", "attempt-001", "test-target", "a" * 64, "d" * 64,
                                ("VIRT-01",), "stop", 30, 8, 10)

    def execute(self, **kwargs):
        return phases.execute(self.plan, self.backend, clock=lambda: self.backend.now,
                              wall_clock=lambda: 100, **kwargs)

    def test_cannot_start_live_with_missing_wrong_or_short_grant(self):
        self.plan = replace(self.plan, mode="live")
        self.backend.mode = "live"
        with self.assertRaisesRegex(ValueError, "trusted approval consumer"):
            self.execute()
        for grant in (None, phases.Approval("0" * 64, self.plan.attempt_id, 200),
                      phases.Approval(self.plan.digest, "another-attempt", 200),
                      phases.Approval(self.plan.digest, self.plan.attempt_id, 129),
                      phases.Approval(self.plan.digest, self.plan.attempt_id, float("inf"))):
            with self.subTest(grant=grant), self.assertRaisesRegex(ValueError, "does not bind"):
                self.execute(consume_approval=lambda plan, now: grant)
        self.assertEqual(self.backend.calls, [])

    def test_approval_consumer_admits_exact_live_plan_only_once(self):
        self.plan = replace(self.plan, mode="live")
        self.backend.mode = "live"
        consumer = Mock(side_effect=[phases.Approval(self.plan.digest, self.plan.attempt_id, 130), None])
        self.assertEqual(self.execute(consume_approval=consumer)["overall"], "Passed")
        consumer.assert_called_once_with(self.plan, 100)
        self.backend.calls.clear()
        with self.assertRaises(ValueError):
            self.execute(consume_approval=consumer)
        self.assertEqual(self.backend.calls, [])

    def test_scope_and_source_mismatch_do_not_dispatch_or_consume(self):
        self.plan = replace(self.plan, backend_sha256="e" * 64)
        consumer = Mock()
        with self.assertRaisesRegex(ValueError, "backend mode or source"):
            self.execute(consume_approval=consumer)
        consumer.assert_not_called()
        self.assertEqual(self.backend.calls, [])
        self.assertNotEqual(self.plan.digest, replace(self.plan, target="other").digest)
        self.assertNotEqual(self.plan.digest, replace(self.plan, cases=("VIRT-02",)).digest)
        self.assertNotEqual(self.plan.digest, replace(self.plan, disposition="park").digest)

    def test_normal_deadline_reserve_skips_export_but_still_dispatches_stop(self):
        def advance(ctx):
            self.backend.now = ctx.deadline
            return "Passed"
        for phase in ("setup", "start_probes", "checkpoint"):
            self.backend.override[phase] = advance
        result = self.execute()
        calls = dict(self.backend.calls)
        self.assertEqual(calls["checkpoint"].timeout_seconds, 4)
        self.assertNotIn("transition", calls)
        self.assertNotIn("export_evidence", calls)
        self.assertEqual(calls["safe_stop"].deadline, 28)
        self.assertEqual(result["overall"], "Blocked")
        self.assertEqual(result["evidence_outcome"], "Not run")
        self.assertEqual(result["safety_outcome"], "Passed")

    def test_late_operation_return_is_failure_and_unwinds(self):
        def late(ctx):
            self.backend.now = ctx.deadline + 1
            return "Passed"
        self.backend.override["setup"] = late
        result = self.execute()
        self.assertEqual(result["errors"], {"setup": "TimeoutError"})
        self.assertEqual(result["overall"], "Failed")
        self.assertEqual([phase for phase, _ in self.backend.calls],
                         ["setup", "diagnose", "export_evidence", "safe_stop", "cleanup"])

    def test_export_failure_blocks_success_but_never_blocks_stop(self):
        self.backend.override["export_evidence"] = lambda ctx: "Passed"  # malformed: receipt required
        result = self.execute()
        self.assertEqual(result["overall"], "Blocked")
        self.assertEqual(result["observation_verdict"], "Passed")
        self.assertIsNone(result["evidence"])
        self.assertEqual(result["safety_outcome"], "Passed")

    def test_wrong_stop_or_park_receipt_cannot_allow_cleanup(self):
        self.backend.override["safe_stop"] = lambda ctx: phases.SafetyReceipt(
            self.plan.attempt_id, self.plan.target, "park", "c" * 64)
        self.backend.override["assert_after"] = lambda ctx: "Failed"
        result = self.execute()
        self.assertEqual(result["operation_verdict"], "Failed")
        self.assertEqual(result["safety_outcome"], "Failed")
        self.assertEqual(result["cleanup_outcome"], "Not run")
        self.assertNotIn("cleanup", dict(self.backend.calls))

    def test_scope_valid_park_preserves_state_without_cleanup(self):
        self.plan = replace(self.plan, disposition="park")
        result = self.execute()
        self.assertEqual(result["safety"]["disposition"], "park")
        self.assertEqual(result["overall"], "Passed")
        self.assertNotIn("cleanup", dict(self.backend.calls))

    def test_approval_alias_source_stays_python39_compatible(self):
        from pathlib import Path
        source = Path(phases.__file__).read_text(encoding="utf-8")
        self.assertIn("ConsumeApproval = Callable[[Plan, float], Optional[Approval]]", source)
        self.assertNotIn("ConsumeApproval = Callable[[Plan, float], Approval | None]", source)
