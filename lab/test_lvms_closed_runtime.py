"""Focused tests for the immutable historical Window06 runtime binder."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import lvms_closed_host_epochs
import lvms_closed_runtime


class ClosedRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        workspace = HERE.parents[2]
        cls.private = workspace / 'lab/private/lvms-full-20261116-policy1'
        cls.base = cls.private / 'closed-window06-combined'
        inventory = cls.private / 'cleanup-epoch-chain-input-inventory-v1.json'
        cls.host_chain = lvms_closed_host_epochs.validate_closed_host_chain(
            inventory, inventory_sha256=hashlib.sha256(inventory.read_bytes()).hexdigest(),
            archive_root=cls.base, client_root=cls.private)
        cls.host_epoch = cls.host_chain['closed_epochs'][-1]
        cls.plan = json.loads((cls.base / 'plan.json').read_bytes())
        cls.intent = json.loads((cls.base / 'lvms03-start-intent.json').read_bytes())
        source_dir = cls.base / 'case-window-06/cleanup-source-v1'
        v3_dir = cls.base / 'case-negative-window03-v3'
        sys.path.insert(0, str(v3_dir))
        manifest = json.loads((v3_dir / 'source-manifest.json').read_bytes())
        for relative in manifest['files_sha256']:
            sys.modules.pop(Path(relative).stem, None)
        import lvms03_supplemental_offline
        original = lvms03_supplemental_offline.load_original(v3_dir)
        spec = importlib.util.spec_from_file_location('actual_frozen_window06_parser',
            source_dir / 'lvms03_cleanup_successor_window06.py')
        parser = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(parser)
        cls.bridge = parser.validate_window04_bridge(cls.base, cls.plan, cls.intent, original)
        ha_dir = cls.base / 'case-window-06/ha-source-v1'
        ha_manifest = json.loads((ha_dir / 'source-manifest.json').read_bytes())
        cls.volume_identity = lvms_closed_runtime._load_frozen_module(
            ha_dir, ha_manifest, 'check_lvms_volume_identity')
        cls.guest_map = lvms_closed_runtime._module(
            source_dir / 'lvms_resume_guest_map.py', '_test_frozen_window06_guest_map')
        cls.raw = json.loads((cls.base / 'case-window-06' /
            lvms_closed_runtime.RAW_NAME).read_bytes())

    def validate(self, *, host_epoch=None, plan=None, intent=None, bridge=None, original=None):
        return lvms_closed_runtime.validate_window06_runtime(
            self.base, host_epoch or copy.deepcopy(self.host_epoch), original or {},
            plan or copy.deepcopy(self.plan), intent or copy.deepcopy(self.intent),
            bridge or copy.deepcopy(self.bridge))

    def test_actual_window06_positive(self):
        facts = self.validate()
        self.assertEqual(facts['assessment'], 'Historical Window06 runtime facts reproduced')
        self.assertEqual(set(facts['guest_storage']), {'master-0', 'master-1', 'master-2'})
        self.assertEqual(facts['scope'], 'Closed Window06 historical runtime only; current health and fresh-window evidence not evaluated')
        self.assertEqual(facts['input_sha256']['runtime_raw_sha256'], lvms_closed_runtime.RAW_SHA256)
        self.assertEqual(json.dumps(facts, sort_keys=True), json.dumps(self.validate(), sort_keys=True))

    def test_rejects_window04_primary_uid_splice(self):
        bridge = copy.deepcopy(self.bridge)
        bridge['node_uid'] = '00000000-0000-0000-0000-000000000000'
        with self.assertRaisesRegex(ValueError, 'Window04 primary node UID'):
            self.validate(bridge=bridge)

    def test_rejects_planned_dmi_uuid_change(self):
        plan = copy.deepcopy(self.plan)
        plan['nodes'][1]['uuid'] = '00000000-0000-0000-0000-000000000000'
        with self.assertRaisesRegex(ValueError, 'UUID|guest|DMI'):
            self.validate(plan=plan)

    def test_rejects_other_closed_host_boot_splice(self):
        epoch = copy.deepcopy(self.host_epoch)
        epoch['host_boot_id'] = '00000000-0000-0000-0000-000000000000'
        with self.assertRaisesRegex(ValueError, 'host boot'):
            self.validate(host_epoch=epoch)

    def test_frozen_guest_map_rejects_boot_dmi_and_csi_handle_mutations(self):
        plan = self.plan['nodes'][0]
        expected = [json.loads((self.base / 'primary-initial-volume-identity.json').read_bytes())
                    ['pv']['spec']['csi']['volumeHandle']]
        capture = copy.deepcopy(self.raw['host']['guest_raw']['master-0'])
        changed = copy.deepcopy(capture)
        changed['boot_id'] = '00000000-0000-0000-0000-000000000000'
        fact = self.guest_map.validate_guest_map(changed, plan, 0, expected)
        raw_node = next(n for n in self.raw['nodes'] if n['metadata']['name'] == 'master-0')
        receipt_guest = json.loads((self.base / 'case-window-06' /
            lvms_closed_runtime.RUNTIME_NAME).read_bytes())['guest_storage']['master-0']
        with self.assertRaisesRegex(ValueError, 'boot'):
            lvms_closed_runtime._verify_guest_node_binding(raw_node, plan, fact, receipt_guest)
        changed = copy.deepcopy(capture)
        changed['system_uuid'] = '00000000-0000-0000-0000-000000000000'
        with self.assertRaisesRegex(ValueError, 'UUID'):
            self.guest_map.validate_guest_map(changed, plan, 0, expected)
        with self.assertRaisesRegex(ValueError, 'thin volumes'):
            self.guest_map.validate_guest_map(capture, plan, 0, ['wrong-handle'])

    def test_primary_volume_evaluator_rejects_pv_uid_and_csi_handle_edits(self):
        contract = json.loads((self.base / 'primary-initial-volume-contract.json').read_bytes())
        before = json.loads((self.base / 'primary-initial-volume-identity.json').read_bytes())
        after = copy.deepcopy(self.raw['original_volume_capture'])
        after['pv']['metadata']['uid'] = 'edited-pv-uid'
        result = self.volume_identity.evaluate(contract, before, after)
        self.assertNotEqual(result['verdict'], 'Observed')
        after = copy.deepcopy(self.raw['original_volume_capture'])
        after['pv']['spec']['csi']['volumeHandle'] = 'edited-csi-handle'
        result = self.volume_identity.evaluate(contract, before, after)
        self.assertNotEqual(result['verdict'], 'Observed')

    def test_rejects_runtime_device_different_from_closed_stop(self):
        epoch = copy.deepcopy(self.host_epoch)
        path = next(p for p in epoch['files'] if p.endswith('master-1-lvms-data.qcow2'))
        epoch['files'][path]['device'] += 1
        with self.assertRaisesRegex(ValueError, 'host epoch|device rebind'):
            self.validate(host_epoch=epoch)


if __name__ == '__main__':
    unittest.main()
