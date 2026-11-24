import json
import unittest
from pathlib import Path

import operator_lifecycle_evidence as evidence
import storage_readonly_adapter as storage
import virtualization_readonly_adapter as virtualization

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures/shared-operator-lifecycle"


def fixture(operator):
    return json.loads((FIXTURES / f"{operator}-phases.json").read_text())


def receipts(operator, payload):
    case_id = {"virtualization": "VIRT-01", "local_storage": "LSTR-01"}[operator]
    parts = ("setup", "start_probes", "checkpoint", "assert_after", "restart_compare")
    return [{"case_id": case_id, "attempt_id": "attempt-001", "target": "fixture", "phase": phase,
             "sample_tick": i * 10, "body": payload[phase]}
            for i, phase in enumerate(parts, 1) if phase in payload]


def bound(operator, payload):
    rows = receipts(operator, payload)
    case = evidence.CaseEvidence(rows[0]["case_id"], "attempt-001", "fixture")
    for row in rows:
        case.add(row["phase"], row)
    return case


def outcomes(adapter, record):
    return {a["id"]: a["outcome"] for a in adapter.observation(record)["assertions"]}


class CaseEvidenceTests(unittest.TestCase):
    def test_reject_misbound_replayed_and_regressive_phase_receipts(self):
        rows = receipts("virtualization", fixture("virtualization"))
        case = evidence.CaseEvidence("VIRT-01", "attempt-001", "fixture")
        with self.assertRaisesRegex(evidence.EvidenceUnavailable, "scope mismatch"):
            case.add("setup", {**rows[0], "attempt_id": "another-attempt"})
        case.add("setup", rows[0])
        with self.assertRaisesRegex(evidence.EvidenceUnavailable, "out of order"):
            case.add("setup", rows[0])
        with self.assertRaisesRegex(evidence.EvidenceUnavailable, "ticks do not increase"):
            case.add("start_probes", {**rows[1], "sample_tick": rows[0]["sample_tick"]})

    def test_virt_restarts_role_and_data_evaluated_not_copied(self):
        x = fixture("virtualization")
        post = x["assert_after"]
        post["restart_count"] += 1
        post["boot_id"] = "different-boot"
        post["probe"]["prefix_sha256"] = "f" * 64
        post["hco"]["roles"]["api"] = False
        found = outcomes(virtualization, evidence.virtualization(bound("virtualization", x)))
        for name in ("vm_restart_accounting", "vm_data_integrity", "hco_role_readiness"):
            self.assertEqual(found[name], "Failed")
        self.assertEqual(found["vm_identity"], "Passed")

    def test_virt_checkpoint_cannot_be_reused_as_post_probe(self):
        x = fixture("virtualization")
        x["assert_after"]["probe"] = x["checkpoint"]["probe"]
        with self.assertRaisesRegex(evidence.EvidenceUnavailable, "post progress"):
            evidence.virtualization(bound("virtualization", x))

    def test_virt_missing_required_role_is_unavailable(self):
        x = fixture("virtualization")
        del x["assert_after"]["hco"]["roles"]["controller"]
        with self.assertRaisesRegex(evidence.EvidenceUnavailable, "role observations missing"):
            evidence.virtualization(bound("virtualization", x))

    def test_local_disallowed_device_rejected_in_policy(self):
        x = fixture("local_storage")
        for disk in [x["setup"]["lvms_disks"][0], x["setup"]["existing_disk_id"], x["setup"]["excluded_disks"][0]]:
            x["setup"]["allocated_disks"]["fixture-1"] = disk
            with self.subTest(disk=disk), self.assertRaisesRegex(evidence.EvidenceUnavailable, "overlaps"):
                evidence.local_disk_policy(x["setup"])

    def test_local_report_fails_replaced_path_and_unallocated_observed_disk(self):
        x = fixture("local_storage")
        post = x["assert_after"]
        post["path"] += "-replaced"
        post["discovered"]["fixture-1"]["disk_id"] = x["setup"]["lvms_disks"][0]
        found = outcomes(storage, evidence.local_storage(bound("local_storage", x)))
        self.assertEqual(found["disk_ownership_disjoint"], "Failed")
        self.assertEqual(found["volume_node_affinity"], "Failed")

    def test_local_cannot_infer_restart_from_baseline(self):
        x = fixture("local_storage")
        del x["restart_compare"]
        with self.assertRaisesRegex(evidence.EvidenceUnavailable, "phase receipt missing"):
            evidence.local_storage(bound("local_storage", x))
        x = fixture("local_storage")
        x["restart_compare"]["intervention_tick"] = 39
        with self.assertRaisesRegex(evidence.EvidenceUnavailable, "separate restart"):
            evidence.local_storage(bound("local_storage", x))

    def test_sriov_inventory_alone_and_incorrect_peer_binding_not_qualified(self):
        x = json.loads((FIXTURES / "sr-iov-preflight.json").read_text())
        kwargs = {"attempt_id": "attempt-001", "target": "fixture"}
        x.update(kwargs)
        evidence.sr_iov_preflight(x, **kwargs)
        for changes in ({"vf_available": 0}, {"peer_fixture": ""}, {"peer_probe_sha256": None}, {"target": "other"}):
            with self.subTest(changes=changes), self.assertRaises(evidence.EvidenceUnavailable):
                evidence.sr_iov_preflight({**x, **changes}, **kwargs)
