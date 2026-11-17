"""Real-history tests for Window07's explicitly unqualified closure facts."""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest


HERE = Path(__file__).resolve().parent
WORKSPACE = HERE.parents[2]
PRIVATE = WORKSPACE / 'lab/private/lvms-full-20261116-policy1'
COMBINED = PRIVATE / 'closed-window07-combined'
CLIENT = PRIVATE
INPUTS = HERE / 'lvms-policy-run-20261116/closed-window07-inputs-v1.json'
INPUTS_SHA = 'e69c594d0fdfbdb071267469a0f9fefbf6b068bfd0652c8d8ec37e72c1c59f6b'
HOST_INVENTORY = HERE / 'lvms-policy-run-20261116/closed-host-input-inventory-v1.json'
HOST_INVENTORY_SHA = '5bb8b7e05836b6097933c7aad32a45a54d6fdc030b287ccc314640e4ee83b970'
EVENT_INVENTORY = HERE / 'lvms-policy-run-20261116/host-only-event-inputs-v1.json'
EVENT_INVENTORY_SHA = '0a8176b7bd46246d4502a90aa2bc2e546eec8a3b7745e27d460acc551aa2a9fc'
HOST_SOURCE_SHA = '302cbf414ecd0f7a4874bd046065045d82313368f07d226c1727908beaedfbbf'


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def copy_ref(ref, source_root, destination_root):
    source = source_root / ref['path']
    target = destination_root / ref['path']
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)


class ClosedUnqualifiedEpoch07Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.host = load_module('epoch07_real_closed_host_epochs', HERE / 'lvms_closed_host_epochs.py')
        sys.modules['lvms_closed_host_epochs'] = cls.host
        sys.path.insert(0, str(HERE))
        try:
            cls.epoch07 = load_module('closed_unqualified_epoch07_under_test',
                                      HERE / 'lvms_closed_unqualified_epoch07.py')
        finally:
            sys.path.pop(0)
        cls.inputs = json.loads(INPUTS.read_bytes())
        cls.host_facts = cls.host.validate_closed_host_chain(
            HOST_INVENTORY,
            inventory_sha256=HOST_INVENTORY_SHA,
            archive_root=COMBINED,
            client_root=CLIENT,
        )
        last = cls.host_facts['closed_epochs'][-1]
        cls.host_only_events = cls.host.validate_host_only_interventions(
            EVENT_INVENTORY,
            inventory_sha256=EVENT_INVENTORY_SHA,
            client_root=CLIENT,
            guest_epoch_boot_id=last['host_boot_id'],
            guest_epoch_deadline=last['deadline'],
            guest_epoch_stop_result_sha256=last['stop_sha256'],
            expected_terminal_boot_id='f72cd037-e08d-4cc2-8449-d96c450f39e4',
        )

    def call(self, *, inventory_path=INPUTS, inventory_sha=INPUTS_SHA,
             archive_root=COMBINED, client_root=CLIENT, prior=None, events=None):
        return self.epoch07.validate_closed_unqualified_epoch07(
            inventory_path,
            inventory_sha256=inventory_sha,
            archive_root=archive_root,
            client_root=client_root,
            prior_host_epoch=copy.deepcopy(prior or self.host_facts['closed_epochs'][-1]),
            host_only_events=copy.deepcopy(events or self.host_only_events),
        )

    def test_actual_history_returns_json_safe_unqualified_facts_only(self):
        self.assertEqual(sha((HERE / 'lvms_closed_host_epochs.py').read_bytes()), HOST_SOURCE_SHA)
        result = self.call()
        self.assertEqual(json.loads(json.dumps(result)), result)
        self.assertEqual(result['manifested_files_rechecked'], 190)
        self.assertIs(result['archive_bytes_rechecked'], False)
        self.assertIs(result['runtime_qualified'], False)
        self.assertIs(result['new_data_proof'], False)
        self.assertIs(result['cleanup_applied'], False)
        self.assertIn('no Window07 HA/runtime/data pass', result['scope'])

    def test_rejects_wrong_inventory_pin(self):
        with self.assertRaisesRegex(ValueError, 'inventory differs from caller pin'):
            self.call(inventory_sha='0' * 64)

    def test_rejects_prior_guest_stop_boot_file_inode_pool_uuid_and_vm_definition_splices(self):
        mutations = (
            ('prior stop', lambda x: x.__setitem__('stop_sha256', '0' * 64)),
            ('prior boot', lambda x: x.__setitem__('host_boot_id', '00000000-0000-0000-0000-000000000000')),
            ('file inode', lambda x: next(iter(x['files'].values())).__setitem__('inode', 1)),
            ('pool UUID', lambda x: x['pools']['vol-0feed281b9c216829'].__setitem__(
                'filesystem_uuid', '00000000-0000-0000-0000-000000000000')),
            ('VM definitions', lambda x: next(iter(x['domains'].values())).__setitem__('xml_sha256', '0' * 64)),
        )
        for label, mutate in mutations:
            altered = copy.deepcopy(self.host_facts['closed_epochs'][-1])
            mutate(altered)
            with self.subTest(label=label), self.assertRaises(ValueError):
                self.call(prior=altered)

    def test_rejects_omitted_reordered_and_spliced_host_only_history(self):
        originals = copy.deepcopy(self.host_only_events)
        variants = []
        omitted = copy.deepcopy(originals)
        omitted['events'] = omitted['events'][:1]
        variants.append(('omitted event', omitted))
        reordered = copy.deepcopy(originals)
        reordered['events'].reverse()
        variants.append(('reordered events', reordered))
        splice_boot = copy.deepcopy(originals)
        splice_boot['events'][0]['host_boot_id'] = 'deadbeef-dead-beef-dead-beefdeadbeef'
        variants.append(('spliced boot', splice_boot))
        splice_terminal = copy.deepcopy(originals)
        splice_terminal['last_host_boot_id'] = 'deadbeef-dead-beef-dead-beefdeadbeef'
        variants.append(('spliced terminal', splice_terminal))
        for label, altered in variants:
            with self.subTest(label=label), self.assertRaises(ValueError):
                self.call(events=altered)

    def temp_fixture(self, root):
        """Copy only manifest-listed archive bytes and declared client inputs."""
        archive_root = root / 'archive'
        client_root = root / 'client'
        inventory_path = root / 'closed-window07-inputs-v1.json'
        value = json.loads(INPUTS.read_bytes())
        manifest_ref = value['inputs']['archive_manifest']
        manifest = json.loads((CLIENT / manifest_ref['path']).read_bytes())
        for relative in manifest['files_sha256']:
            source = COMBINED / relative
            target = archive_root / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
        for role, ref in value['inputs'].items():
            if ref['origin'] == 'combined_archive':
                copy_ref(ref, COMBINED, archive_root)
            else:
                copy_ref(ref, CLIENT, client_root)
        inventory_path.write_text(json.dumps(value, sort_keys=True, indent=2) + '\n')
        return inventory_path, archive_root, client_root, value

    def test_referenced_window07_raw_source_and_copy_receipt_tampering_is_rejected(self):
        roles = ('stop_raw', 'ha_source_manifest', 'copy_receipt')
        for role in roles:
            with self.subTest(role=role), tempfile.TemporaryDirectory(prefix='epoch07-tamper-') as temp:
                root = Path(temp)
                inventory_path, archive_root, client_root, value = self.temp_fixture(root)
                ref = value['inputs'][role]
                base = archive_root if ref['origin'] == 'combined_archive' else client_root
                target = base / ref['path']
                target.write_bytes(target.read_bytes() + b'\n')
                with self.assertRaisesRegex(ValueError, 'input hash changed'):
                    self.call(inventory_path=inventory_path, archive_root=archive_root,
                              client_root=client_root)

    def test_rejects_unmanifested_apply_intent_under_window07(self):
        with tempfile.TemporaryDirectory(prefix='epoch07-extra-') as temp:
            root = Path(temp)
            inventory_path, archive_root, client_root, _ = self.temp_fixture(root)
            extra = archive_root / 'case-window-07/cleanup07-execution/cleanup-apply-intent.json'
            extra.write_text('{"apply": true}\n')
            with self.assertRaisesRegex(ValueError, 'extra evidence or a cleanup preview/apply artifact'):
                self.call(inventory_path=inventory_path, archive_root=archive_root,
                          client_root=client_root)

    def test_rebinding_changed_hold_input_still_fails_literal_manifest_pin(self):
        with tempfile.TemporaryDirectory(prefix='epoch07-rebound-') as temp:
            root = Path(temp)
            inventory_path, archive_root, client_root, value = self.temp_fixture(root)
            role = 'coordinator_result'
            ref = value['inputs'][role]
            changed = json.loads((archive_root / ref['path']).read_bytes())
            changed['assessment'] = 'Observed'
            changed['receipts'] = [{'synthetic': True}]
            raw = json.dumps(changed, sort_keys=True).encode() + b'\n'
            target = archive_root / ref['path']
            target.write_bytes(raw)
            ref['sha256'] = sha(raw)
            inventory_path.write_text(json.dumps(value, sort_keys=True, indent=2) + '\n')
            with self.assertRaisesRegex(ValueError, 'manifested file changed'):
                self.call(inventory_path=inventory_path, inventory_sha=sha(inventory_path.read_bytes()),
                          archive_root=archive_root, client_root=client_root)


if __name__ == '__main__':
    unittest.main()
