import copy
import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "lab/plan-gitops-01.py"
SPEC = importlib.util.spec_from_file_location("plan_gitops_01", SCRIPT)
planner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(planner)


def fixtures():
    inventory = {
        "observed_at": "2026-11-05T14:00:00Z",
        "memory": "MemTotal:       131072000 kB\nMemFree: 1000000 kB\n",
        "cpu_count": 16,
        "disk": {"free": 400 * 2**30},
        "sno_xml": {
            "exit_code": 0,
            "stdout": "<domain type='kvm'><name>sno-fixture</name><memory unit='KiB'>25165824</memory><vcpu>8</vcpu></domain>",
        },
        "domains": {"exit_code": 0, "stdout": "sno-fixture\n"},
        "autostop": {"exit_code": 0, "stdout": "active\n"},
        "haproxy_installed": {"exit_code": 1, "stdout": ""},
        "haproxy_active": {"exit_code": 1, "stdout": "inactive\n"},
    }
    plan = {
        "existing_sno": {"vcpus": 8, "memory_mib": 24576, "boot_disk_gib": 120},
        "added_nodes": [
            {"name": "master-1", "vcpus": 4, "memory_mib": 16384, "boot_disk_gib": 120},
            {"name": "master-2", "vcpus": 4, "memory_mib": 16384, "boot_disk_gib": 120},
        ],
        "planning_policy": {
            "host_memory_reserve_mib": 4096,
            "host_disk_free_reserve_gib": 40,
            "maximum_vcpu_ratio": 2,
        },
        "routing_required_ports": [6443, 80, 443, 22623],
    }
    contract = {
        "mode": "exploratory",
        "convergence_seconds": 1800,
        "convergence_clock_starts": "confirmed topology CLI invocation",
        "outage_limit_seconds": None,
    }
    return inventory, plan, contract


class GitOps01PlanningTests(unittest.TestCase):
    def test_arithmetic_fit_remains_blocked_without_authorization_or_runtime_qualification(self):
        inventory, plan, contract = fixtures()
        result = planner.assess(inventory, plan, contract)
        self.assertTrue(result["planning_checks"]["memory_planning_fit"])
        self.assertTrue(result["planning_checks"]["cpu_planning_fit"])
        self.assertTrue(result["planning_checks"]["new_disk_planning_fit"])
        self.assertEqual(result["status"], "Blocked")
        self.assertFalse(result["node_addition_ready"])
        self.assertFalse(result["topology_confirmation_ready"])
        self.assertEqual(result["transition_case_status"], "Not run")
        self.assertFalse(result["capacity"]["runtime_qualified"])
        self.assertTrue(any("HA routing" in item for item in result["blockers"]))
        self.assertTrue(any("out-of-band verified public-key pin" in item for item in result["blockers"]))
        self.assertTrue(any("separate explicit authorizations" in item for item in result["blockers"]))
        self.assertIsNone(result["contract"]["outage_limit_seconds"])

    def test_low_memory_disk_and_cpu_each_block_planning_fit(self):
        cases = (
            ("memory", lambda inv: inv.update(memory="MemTotal: 50000000 kB\n"), "memory_planning_fit"),
            ("disk", lambda inv: inv["disk"].update(free=100 * 2**30), "new_disk_planning_fit"),
            ("cpu", lambda inv: inv.update(cpu_count=4), "cpu_planning_fit"),
        )
        for label, mutate, check in cases:
            with self.subTest(label=label):
                inventory, plan, contract = fixtures()
                mutate(inventory)
                result = planner.assess(inventory, plan, contract)
                self.assertFalse(result["planning_checks"][check])
                self.assertEqual(result["status"], "Blocked")
                self.assertFalse(result["node_addition_ready"])

    def test_wrong_sno_capture_does_not_pass_identity_binding(self):
        inventory, plan, contract = fixtures()
        inventory["domains"]["stdout"] = "unrelated-cluster-master-0\n"
        result = planner.assess(inventory, plan, contract)
        self.assertFalse(result["planning_checks"]["existing_sno_binding"])
        self.assertFalse(result["planning_checks"]["no_added_domains"])
        self.assertEqual(result["status"], "Blocked")

    def test_duplicate_added_node_names_are_rejected(self):
        inventory, plan, contract = fixtures()
        plan["added_nodes"][1]["name"] = plan["added_nodes"][0]["name"]
        with self.assertRaisesRegex(ValueError, "distinct added nodes"):
            planner.assess(inventory, plan, contract)

    def test_failed_or_unknown_shell_capture_cannot_pass(self):
        inventory, plan, contract = fixtures()
        inventory["domains"]["exit_code"] = 1
        inventory["domains"]["stdout"] = "sno-fixture\n"
        inventory["autostop"]["exit_code"] = 1
        inventory["autostop"]["stdout"] = "active\n"
        inventory["haproxy_active"]["exit_code"] = 1
        inventory["haproxy_active"]["stdout"] = "active\n"
        result = planner.assess(inventory, plan, contract)
        self.assertFalse(result["planning_checks"]["no_added_domains"])
        self.assertFalse(result["planning_checks"]["autostop_preserved"])
        self.assertFalse(result["routing"]["haproxy_active"])

    def test_failed_sno_xml_and_malformed_host_or_plan_data_fail_closed(self):
        inventory, plan, contract = fixtures()
        inventory["sno_xml"]["exit_code"] = 1
        with self.assertRaisesRegex(ValueError, "SNO XML command failed"):
            planner.assess(inventory, plan, contract)
        inventory, plan, contract = fixtures()
        inventory["memory"] = "MemTotal: unknown kB\n"
        with self.assertRaisesRegex(ValueError, "MemTotal"):
            planner.assess(inventory, plan, contract)
        inventory, plan, contract = fixtures()
        inventory["cpu_count"] = 0
        with self.assertRaisesRegex(ValueError, "cpu_count"):
            planner.assess(inventory, plan, contract)

    def _write_cli_inputs(self, directory, inventory=None):
        inventory, plan, contract = fixtures() if inventory is None else inventory
        inventory_path = directory / "host.json"
        plan_path = directory / "plan.json"
        contract_path = directory / "contract.json"
        inventory_path.write_text(json.dumps(inventory))
        plan_path.write_text(json.dumps(plan))
        contract_path.write_text(json.dumps(contract))
        return inventory_path, plan_path, contract_path

    def test_cli_setup_failure_creates_no_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "assessment.json"
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--host-inventory", str(Path(tmp) / "missing.json"), "--plan", str(Path(tmp) / "missing-plan.json"), "--contract", str(Path(tmp) / "missing-contract.json"), "--output", str(output)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 1)
            self.assertFalse(output.exists())

    def test_cli_success_creates_restricted_blocked_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            inputs = self._write_cli_inputs(directory)
            output = directory / "assessment.json"
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--host-inventory", str(inputs[0]), "--plan", str(inputs[1]), "--contract", str(inputs[2]), "--output", str(output)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 2)
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)
            report = json.loads(output.read_text())
            self.assertEqual(report["status"], "Blocked")
            self.assertFalse(report["node_addition_ready"])

    def test_cli_never_overwrites_an_existing_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            inventory, plan, contract = self._write_cli_inputs(directory)
            output = directory / "assessment.json"
            output.write_text('{"preserve": true}\n')
            before = output.read_text()
            result = subprocess.run(
                [sys.executable, str(SCRIPT), "--host-inventory", str(inventory), "--plan", str(plan), "--contract", str(contract), "--output", str(output)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(result.returncode, 1)
            self.assertEqual(output.read_text(), before)


if __name__ == "__main__":
    unittest.main()
