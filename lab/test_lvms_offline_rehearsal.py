#!/usr/bin/env python3
"""Offline behavioral rehearsal for the LVMS cleanup path.

Every test uses recorded fixtures and injected command runners; no cloud,
SSH, cluster, or host operation is performed.
"""
from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import lvms_offline_rehearsal as uut


def _with_owned(rv=uut.FAKE_RV, uid=uut.FAKE_UID, name=uut.FAKE_NAME):
    return uut.make_cluster(uid=uid, rv=rv, name=name, with_owned=True)


def _initial():
    return uut.make_initial_spec()


class PreviewApplyBehaviorTests(unittest.TestCase):
    def test_harmless_rv_churn_tolerated(self):
        preview_cluster = _with_owned(rv="100")
        current = copy.deepcopy(preview_cluster)
        current["metadata"]["resourceVersion"] = "101"
        patch = uut.build_stable_patch(
            preview_cluster, _initial(), uut._owned_class()
        )
        fresh = uut.preview_matches_current(
            patch, current, _initial(), uut._owned_class()
        )
        result = uut.apply_stable_patch(current, fresh, _initial(), uut._owned_class())
        self.assertEqual(result["spec"], _initial())
        self.assertNotEqual(
            result["metadata"]["resourceVersion"],
            current["metadata"]["resourceVersion"],
        )

    def test_changed_uid_rejected(self):
        cluster = _with_owned()
        patch = uut.build_stable_patch(cluster, _initial(), uut._owned_class())
        current = copy.deepcopy(cluster)
        current["metadata"]["uid"] = "different-uid-0000"
        with self.assertRaisesRegex(ValueError, "UID/name/spec/class"):
            uut.preview_matches_current(
                patch, current, _initial(), uut._owned_class()
            )

    def test_changed_name_rejected(self):
        cluster = _with_owned()
        patch = uut.build_stable_patch(cluster, _initial(), uut._owned_class())
        current = copy.deepcopy(cluster)
        current["metadata"]["name"] = "other-name"
        with self.assertRaisesRegex(ValueError, "UID/name/spec/class"):
            uut.preview_matches_current(
                patch, current, _initial(), uut._owned_class()
            )

    def test_changed_spec_rejected(self):
        cluster = _with_owned()
        patch = uut.build_stable_patch(cluster, _initial(), uut._owned_class())
        current = copy.deepcopy(cluster)
        current["spec"]["storage"]["deviceClasses"][0]["fstype"] = "ext4"
        with self.assertRaisesRegex(ValueError, "UID/name/spec/class"):
            uut.preview_matches_current(
                patch, current, _initial(), uut._owned_class()
            )

    def test_changed_owned_class_rejected(self):
        cluster = _with_owned()
        patch = uut.build_stable_patch(cluster, _initial(), uut._owned_class())
        current = copy.deepcopy(cluster)
        current["spec"]["storage"]["deviceClasses"][-1]["deviceSelector"]["paths"] = [
            "/dev/sneaky"
        ]
        with self.assertRaisesRegex(ValueError, "UID/name/spec/class"):
            uut.preview_matches_current(
                patch, current, _initial(), uut._owned_class()
            )

    def test_correct_removal_restores_original(self):
        cluster = _with_owned(rv="42")
        patch = uut.build_stable_patch(cluster, _initial(), uut._owned_class())
        result = uut.apply_stable_patch(
            cluster, patch, _initial(), uut._owned_class()
        )
        self.assertEqual(result["spec"], _initial())
        self.assertEqual(result["metadata"]["uid"], uut.FAKE_UID)
        self.assertEqual(result["metadata"]["name"], uut.FAKE_NAME)

    def test_stable_patch_shape(self):
        patch = uut.build_stable_patch(
            _with_owned(), _initial(), uut._owned_class()
        )
        self.assertEqual(patch[0]["path"], "/metadata/uid")
        self.assertEqual(patch[1]["path"], "/metadata/name")
        self.assertEqual(patch[2]["path"], "/spec")
        self.assertTrue(patch[3]["path"].startswith("/spec/storage/deviceClasses/"))
        self.assertEqual(len(patch), 4)

    def test_mocked_server_dry_run(self):
        cluster = _with_owned()
        patch = uut.build_stable_patch(cluster, _initial(), uut._owned_class())
        expected_spec = _initial()
        dry = {
            "metadata": {
                "uid": cluster["metadata"]["uid"],
                "name": cluster["metadata"]["name"],
            },
            "spec": expected_spec,
        }
        recorded = {}

        def fake_run(command, timeout):
            recorded["command"] = command
            recorded["timeout"] = timeout
            return {
                "exit": 0,
                "stdout": json.dumps(dry),
                "stderr": "",
            }

        preview = uut.stable_patch_preview(patch, fake_run)
        self.assertEqual(preview["exit"], 0)
        self.assertEqual(preview["dry_run_object"], dry)
        self.assertIn("--dry-run=server", recorded["command"])
        self.assertEqual(recorded["timeout"], 90)

    def test_mocked_server_dry_run_mismatch_rejected(self):
        cluster = _with_owned()
        patch = uut.build_stable_patch(cluster, _initial(), uut._owned_class())
        dry = {
            "metadata": {"uid": "wrong-uid", "name": cluster["metadata"]["name"]},
            "spec": _initial(),
        }

        def fake_run(command, timeout):
            return {"exit": 0, "stdout": json.dumps(dry), "stderr": ""}

        with self.assertRaisesRegex(ValueError, "UID"):
            uut.stable_patch_preview(patch, fake_run)
    def test_mocked_server_dry_run_refused(self):
        cluster = _with_owned()
        patch = uut.build_stable_patch(cluster, _initial(), uut._owned_class())

        def fake_run(command, timeout):
            return {"exit": 2, "stdout": "", "stderr": "refused"}

        with self.assertRaisesRegex(ValueError, "refused the stable patch"):
            uut.stable_patch_preview(patch, fake_run)

    def test_mocked_server_dry_run_malformed_json(self):
        cluster = _with_owned()
        patch = uut.build_stable_patch(cluster, _initial(), uut._owned_class())

        def fake_run(command, timeout):
            return {"exit": 0, "stdout": "{not-json", "stderr": ""}

        with self.assertRaisesRegex(ValueError, "malformed JSON"):
            uut.stable_patch_preview(patch, fake_run)

    def test_extra_patch_operation_rejected(self):
        cluster = _with_owned()
        patch = uut.build_stable_patch(cluster, _initial(), uut._owned_class())
        patch.append({"op": "remove", "path": "/spec/storage/deviceClasses/0"})
        with self.assertRaisesRegex(ValueError, "lacks UID/name/spec/remove guards"):
            uut.validate_stable_patch_shape(patch)

    def test_non_remove_patch_operation_rejected(self):
        cluster = _with_owned()
        patch = uut.build_stable_patch(cluster, _initial(), uut._owned_class())
        patch[3] = {"op": "replace", "path": patch[3]["path"], "value": {}}
        with self.assertRaisesRegex(ValueError, "lacks UID/name/spec/remove guards"):
            uut.validate_stable_patch_shape(patch)


class HistoricalJoinTests(unittest.TestCase):
    def _chain(self):
        return {
            "original_receipt_sha": "a" * 64,
            "admission_sha": "b" * 64,
            "window_sha": "c" * 64,
            "prestart_sha": "d" * 64,
            "boot_sha": "e" * 64,
            "prior_host_raw_sha": "f" * 64,
            "window_prior_raw_sha": "f" * 64,
            "prestart_capture_sha": "d" * 64,
            "rebind_prestart_sha": "d" * 64,
            "boot_result_sha": "e" * 64,
            "rebind_boot_sha": "e" * 64,
            "prestart_window_sha": "c" * 64,
        }

    def test_correct_historical_join(self):
        self.assertTrue(uut.validate_historical_join(self._chain()))

    def test_fabricated_epoch_rejected(self):
        chain = self._chain()
        chain["window_prior_raw_sha"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "prior raw"):
            uut.validate_historical_join(chain)

    def test_prestart_mismatch_rejected(self):
        chain = self._chain()
        chain["rebind_prestart_sha"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "prestart"):
            uut.validate_historical_join(chain)

    def test_window_prestart_link_broken(self):
        chain = self._chain()
        chain["prestart_window_sha"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "window-to-prestart"):
            uut.validate_historical_join(chain)

    def test_missing_required_join_rejected(self):
        chain = self._chain()
        del chain["admission_sha"]
        with self.assertRaisesRegex(ValueError, "admission_sha"):
            uut.validate_historical_join(chain)


class ParkingFailurePathTests(unittest.TestCase):
    def test_parking_preview_and_apply(self):
        state = {
            "guests_running": False,
            "timer_remaining_seconds": 3600,
            "intent_exists": False,
            "run": "lvms-full-20261116-policy1",
        }
        preview = uut.parking_preview(state)
        result = uut.parking_apply(preview, state)
        self.assertEqual(preview["park_preview"], "ok")
        self.assertTrue(result["parked"])

    def test_parking_blocked_when_guests_running(self):
        state = {
            "guests_running": True,
            "timer_remaining_seconds": 3600,
            "intent_exists": False,
        }
        with self.assertRaisesRegex(ValueError, "guests"):
            uut.parking_preview(state)

    def test_parking_blocked_timer_insufficient(self):
        state = {
            "guests_running": False,
            "timer_remaining_seconds": 100,
            "intent_exists": False,
        }
        with self.assertRaisesRegex(ValueError, "timer"):
            uut.parking_preview(state)

    def test_parking_blocked_intent_collision(self):
        state = {
            "guests_running": False,
            "timer_remaining_seconds": 3600,
            "intent_exists": True,
        }
        with self.assertRaisesRegex(ValueError, "intent"):
            uut.parking_preview(state)

    def test_failure_path_classification(self):
        reasons = [
            "resource_breach",
            "timer_exhausted",
            "certificate_expired",
            "cni_not_ready",
        ]
        for reason in reasons:
            result = uut.failure_path_for_breach(reason)
            self.assertEqual(result["assessment"], "Blocked")
            self.assertEqual(result["retry_requires"], "new_window")
        with self.assertRaises(ValueError):
            uut.failure_path_for_breach("unknown")


class AttemptConfigTests(unittest.TestCase):
    def _write(self, root: Path, name: str, value) -> dict[str, str]:
        raw = value if isinstance(value, bytes) else json.dumps(value).encode()
        path = root / name
        path.write_bytes(raw)
        return {
            "relative_path": name,
            "sha256": uut.sha(raw),
            "schema": "rehearsal-fixture",
            "role": name,
        }

    def _config(self, root: Path):
        return {
            "schema": "lvms-attempt-v1",
            "mode": "offline_rehearsal",
            "identity": {
                "run_id": "lvms-full-20261116-policy1",
                "window_id": "offline-rehearsal-01",
                "attempt_id": "offline-rehearsal-01-attempt-1",
            },
            "controller": {
                "release_manifest": self._write(root, "release.json", {"files": {}}),
                "entrypoints": {
                    "cleanup": self._write(root, "cleanup.py", b"# cleanup\n"),
                    "park": self._write(root, "park.py", b"# park\n"),
                },
            },
            "inputs": {
                "plan": self._write(root, "plan.json", {"run": "test"}),
                "historical_graph": self._write(root, "history.json", {"chain": []}),
                "baseline": {
                    "result": self._write(root, "baseline.json", {"state": "off"}),
                    "raw": self._write(root, "baseline-raw.json", {"guests": "off"}),
                },
                "authorization_receipts": [
                    self._write(root, "authorization.json", {"scope": "offline"})
                ],
            },
            "limits": {
                "schedule": self._write(root, "schedule.json", {"clock": "virtual"}),
                "operation_timeouts_and_reserves": self._write(
                    root, "limits.json", {"parking_reserve_seconds": 1800}
                ),
            },
        }

    def test_immutable_attempt_config_passes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = self._config(root)
            summary = uut.validate_attempt_config(config, root)
            self.assertEqual(summary["attempt_id"], config["identity"]["attempt_id"])
            self.assertEqual(summary["reference_count"], 10)

    def test_live_mode_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = self._config(root)
            config["mode"] = "live"
            with self.assertRaisesRegex(ValueError, "live"):
                uut.validate_attempt_config(config, root)

    def test_hash_drift_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = self._config(root)
            (root / "plan.json").write_bytes(json.dumps({"run": "changed"}).encode())
            with self.assertRaisesRegex(ValueError, "hash mismatch"):
                uut.validate_attempt_config(config, root)

    def test_path_escape_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = self._config(root)
            config["inputs"]["plan"]["relative_path"] = "../escape.json"
            with self.assertRaisesRegex(ValueError, "escapes"):
                uut.validate_attempt_config(config, root)


if __name__ == "__main__":
    unittest.main()
