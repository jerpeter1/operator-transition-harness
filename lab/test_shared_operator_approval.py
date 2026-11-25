from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import shared_operator_approval as auth
import shared_operator_phases as phases


class SignedApprovalTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.ledger = self.root / "claims"
        self.ledger.mkdir(mode=0o700)
        self.plan = phases.Plan("live", "attempt-001", "fixture", "a" * 64, "b" * 64,
                                ("VIRT-01", "LSTR-01"), "stop", 60, 10, 15)
        self.signers = self.root / "allowed_signers"
        self.signers.write_bytes(b"fixture-public-key")
        self.signer = auth.Signer("approver@example.test", self.signers,
                                  hashlib.sha256(self.signers.read_bytes()).hexdigest())
        self.message = auth.approval_bytes(self.plan, principal=self.signer.principal, not_before=100, expires_at=250)
        self.approval = auth.SignedApproval(self.message, b"test-signature", self.signer, self.ledger, lambda: 110)

    def test_packet_contains_the_exact_bounded_plan(self):
        packet = json.loads(self.message)
        self.assertEqual(packet["plan_sha256"], self.plan.digest)
        self.assertEqual(packet["execution_plan"]["target"], "fixture")
        self.assertEqual(packet["execution_plan"]["cases"], list(self.plan.cases))
        self.assertEqual(packet["execution_plan"]["safety_reserve_seconds"], 15)

    def test_exact_grant_consumed_only_once_under_concurrency(self):
        # Threads exercise competing O_EXCL filesystem claims, not a Python lock.
        with patch.object(auth.Signer, "verify", return_value=True), ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.approval.consume(self.plan, 110), range(12)))
        self.assertEqual([v for v in results if v], [phases.Approval(self.plan.digest, self.plan.attempt_id, 250)])
        claims = list(self.ledger.iterdir())
        self.assertEqual(len(claims), 1)
        self.assertEqual(claims[0].read_text().strip(), hashlib.sha256(self.message).hexdigest())
        self.assertEqual(claims[0].stat().st_mode & 0o777, 0o600)

    def test_mismatched_and_expired_packets_do_not_consume(self):
        with patch.object(auth.Signer, "verify", return_value=True) as verify:
            for plan, now in ((replace(self.plan, target="replacement"), 110),
                              (replace(self.plan, disposition="park"), 110), (self.plan, 99), (self.plan, 191)):
                self.assertIsNone(self.approval.consume(plan, now))
            self.assertIsNone(replace(self.approval, message=b'\xff').consume(self.plan, 110))
            self.assertIsNone(replace(self.approval, message=self.message[:-1]).consume(self.plan, 110))
            verify.assert_not_called()
        self.assertEqual(list(self.ledger.iterdir()), [])

    def test_consumption_burns_attempt_identity_across_a_second_signed_plan(self):
        other = replace(self.plan, disposition="park")
        later = auth.approval_bytes(other, principal=self.signer.principal, not_before=100, expires_at=250)
        with patch.object(auth.Signer, "verify", return_value=True):
            self.assertIsNotNone(self.approval.consume(self.plan, 110))
            self.assertIsNone(replace(self.approval, message=later).consume(other, 110))

    def test_bad_signature_or_unprivate_ledger_cannot_authorize(self):
        with patch.object(auth.Signer, "verify", return_value=False):
            self.assertIsNone(self.approval.consume(self.plan, 110))
        self.ledger.chmod(0o755)
        with patch.object(auth.Signer, "verify", return_value=True):
            self.assertIsNone(self.approval.consume(self.plan, 110))
        self.assertEqual(list(self.ledger.iterdir()), [])

    def test_slow_signature_does_not_admit_a_window_past_its_expiry(self):
        slow = replace(self.approval, wall_clock=lambda: 191)
        with patch.object(auth.Signer, "verify", return_value=True):
            self.assertIsNone(slow.consume(self.plan, 110))
        self.assertEqual(list(self.ledger.iterdir()), [])

    def test_signature_port_reads_pinned_bytes_and_uses_bounded_argument_list(self):
        with patch.object(auth.subprocess, "run", return_value=Mock(returncode=0)) as verify:
            self.assertTrue(self.signer.verify(self.message, b"signed"))
            (argv,), kwargs = verify.call_args
            self.assertEqual(argv[:3], ["/usr/bin/ssh-keygen", "-Y", "verify"])
            self.assertIn(auth.NAMESPACE, argv)
            self.assertIn(self.signer.principal, argv)
            self.assertEqual(kwargs["input"], self.message)
            self.assertEqual(kwargs["timeout"], 5)
            self.signers.write_bytes(b"changed pin")
            self.assertFalse(self.signer.verify(self.message, b"signed"))
            verify.assert_called_once()

    def test_sequencer_never_reaches_setup_twice_with_same_signed_grant(self):
        backend = Mock(mode="live", source_sha256=self.plan.backend_sha256)
        backend.execute.side_effect = lambda phase, ctx: (
            phases.Evidence("c" * 64) if phase == "export_evidence" else
            phases.SafetyReceipt(self.plan.attempt_id, self.plan.target, "stop", "d" * 64) if phase == "safe_stop" else "Passed"
        )
        with patch.object(auth.Signer, "verify", return_value=True):
            result = phases.execute(self.plan, backend, consume_approval=self.approval.consume, wall_clock=lambda: 110)
            self.assertEqual(result["overall"], "Passed")
            backend.execute.reset_mock()
            with self.assertRaisesRegex(ValueError, "does not bind"):
                phases.execute(self.plan, backend, consume_approval=self.approval.consume, wall_clock=lambda: 110)
            backend.execute.assert_not_called()
