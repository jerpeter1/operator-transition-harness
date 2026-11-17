import datetime as dt
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import lvms03_cleanup_successor as successor


def dump(path, value):
    raw = (json.dumps(value, sort_keys=True) + '\n').encode()
    path.write_bytes(raw)
    return hashlib.sha256(raw).hexdigest()


class CleanupSuccessorTests(unittest.TestCase):
    def fixture(self, root):
        window = root / 'case-window-04'
        window.mkdir()
        boot_id = 'fresh-host-boot-04'
        win = {'schema': successor.WINDOW_SCHEMA, 'run': successor.RUN,
               'window_id': successor.WINDOW_ID, 'instance_id': successor.INSTANCE_ID,
               'previous_host_boot_id': successor.OLD_BOOT_ID, 'host_boot_id': boot_id,
               'started_utc': '2000-01-01T00:00:00+00:00',
               'preparation_cutoff_utc': '2099-01-01T00:00:00+00:00',
               'deadline_utc': '2099-01-01T01:00:00+00:00'}
        win_hash = dump(window / 'window.json', win)
        boot = {'schema': 'lvms-ha-resume-boot-result-v1', 'run': successor.RUN,
                'old_guests_remain_off': True,
                'kubernetes_readiness_or_LVMS_verdict': 'not evaluated'}
        boot_hash = dump(window / 'ha-resume-boot-result.json', boot)
        now = dt.datetime.now(dt.timezone.utc).isoformat()
        archive_name = 'original-readonly.jsonl'
        archive_hash = dump(root / archive_name, {'records': 10524})
        workload_image = 'registry.access.redhat.com/ubi9/python-312@sha256:' + 'a' * 64
        files = {
            'platform-receipt.json': {'schema': 'lvms-platform-prerequisites-v1', 'run': successor.RUN,
                'expected_nodes': 3, 'snapshot_prerequisites_pass': True, 'failures': []},
            'runtime-receipt.json': {'assessment': 'Observed', 'current_node_boot_ids':
                {'master-0': 'a', 'master-1': 'b', 'master-2': 'c'}, 'node_boot_ids':
                {'master-0': 'a', 'master-1': 'b', 'master-2': 'c'},
                'observed_utc': now,
                'policy_sha256': successor.POLICY_SHA256,
                'operator': {'assessment': 'Operator snapshot qualified'},
                'operator_image': 'registry.redhat.io/lvms4/lvms-rhel9-operator@sha256:0207bd072068344d11ef68de053022d2c9e797b2dc74eedf8409adfc01757d39',
                'workload_image': workload_image,
                'workload_image_binding_sha256': 'b' * 64,
                'workload_actual_images': {'lvms-io': {'image_ids':
                    [workload_image]},
                    'lvms-reader': {'image_ids':
                    [workload_image]}},
                'guest_storage': {hostname: {'hostname': hostname,
                    'node_boot_id': boot, 'system_uuid': 'uuid-' + hostname,
                    'data_serial': 'lvms-' + hostname + '-data', 'root_disk_path': '/dev/sda',
                    'data_disk_path': '/dev/vda', 'labvg_pv': '/dev/vda', 'pv_count': 1,
                    'policy_sha256': successor.POLICY_SHA256}
                    for hostname, boot in (('master-0', 'a'), ('master-1', 'b'), ('master-2', 'c'))},
                'raw_filename': 'runtime-raw.json', 'raw_sha256': None,
                'original_volume_identity': {'schema': 'volume-identity-evaluation'}},
            'original-ro.json': {'schema': 'lvms-postcase-original-data-v1', 'run': successor.RUN,
                'assessment': 'Observed', 'observed_utc': now,
                'acknowledged_records': 10524, 'archived_records': 10524,
                'bad_sequences': [], 'missing_acknowledged_sequences': [],
                'archive_filename': archive_name, 'archive_sha256': archive_hash},
        }
        raw_hash = dump(window / 'runtime-raw.json', {'nodes': []})
        files['runtime-receipt.json']['raw_sha256'] = raw_hash
        binding_name = archive_name.removesuffix('.jsonl') + '.binding.json'
        dump(root / binding_name, {'archive_sha256': archive_hash, 'pod_uid': 'pod-uid',
            'readonly_mount': {'readonly': True, 'uid': 1000}})
        for idx in ('1', '2'):
            pvc_uid, pv_uid, handle = 'pvc-' + idx, 'pv-' + idx, 'handle-' + idx
            files.setdefault('added-ro.json', {'assessment': 'Observed', 'observed_utc': now, 'nodes': {}})
            files['added-ro.json']['nodes'][idx] = {'records': 30, 'data_sha256': 'c' * 64,
                'mount_before': {'ro': True, 'uid': 1000, 'dev': 1, 'ino': 2, 'size': 300, 'mtime_ns': 400},
                'mount_after': {'ro': True, 'uid': 1000, 'dev': 1, 'ino': 2, 'size': 300, 'mtime_ns': 400},
            'identity': {'verdict': 'Observed', 'contract': {'schema': 'lvms-volume-identity-contract-v1',
                    'initial_node': 'master-' + idx, 'pvc_name': 'probe-' + successor.RUN + '-p' + idx,
                    'pvc_namespace': 'operator-lab-lvms', 'storage_class_name': 'lvms-labvg'},
                    'after': {'volume_handle': handle, 'pvc_uid': pvc_uid, 'pv_uid': pv_uid,
                        'pod_node': 'master-' + idx, 'mount_paths': ['/data'], 'pod_ready': True}},
                'capture': {'pv': {'spec': {'csi': {'volumeHandle': handle}}}},
                'reader': {'spec': {'automountServiceAccountToken': False,
                    'securityContext': {'runAsNonRoot': True, 'seccompProfile': {'type': 'RuntimeDefault'}},
                    'containers': [{'image': workload_image,
                        'securityContext': {'allowPrivilegeEscalation': False,
                            'readOnlyRootFilesystem': True, 'runAsUser': 1000,
                            'capabilities': {'drop': ['ALL']}},
                        'volumeMounts': [{'mountPath': '/data', 'readOnly': True},
                                         {'mountPath': '/probe', 'readOnly': True}]}]},
                    'status': {'phase': 'Running', 'containerStatuses':
                        [{'ready': True, 'imageID': workload_image}]}}}
        for name, content in files.items():
            dump((root if name in ('platform-receipt.json', 'original-ro.json') else window) / name, content)
        proof = {'schema': successor.SCHEMA, 'run': successor.RUN,
            'observed_utc': dt.datetime.now(dt.timezone.utc).isoformat(), 'host_boot_id': boot_id,
            'window_sha256': win_hash, 'boot_result_sha256': boot_hash,
            'current_node_boot_ids': {'master-0': 'a', 'master-1': 'b', 'master-2': 'c'},
            'platform_receipt_filename': 'platform-receipt.json',
            'platform_receipt_sha256': successor.sha((root / 'platform-receipt.json').read_bytes()),
            'runtime_receipt_filename': 'runtime-receipt.json',
            'runtime_receipt_sha256': successor.sha((window / 'runtime-receipt.json').read_bytes()),
            'original_readonly_receipt_filename': 'original-ro.json',
            'original_readonly_receipt_sha256': successor.sha((root / 'original-ro.json').read_bytes()),
            'added_readonly_receipt_filename': 'added-ro.json',
            'added_readonly_receipt_sha256': successor.sha((window / 'added-ro.json').read_bytes())}
        receipt = root / 'continuity.json'
        dump(receipt, proof)
        return window, receipt, proof

    def test_accepts_fresh_window04_continuity_and_all_data_proofs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            window, receipt, proof = self.fixture(root)
            result = successor.validate_continuity(root, window, receipt,
                now=dt.datetime.now(dt.timezone.utc), current_boot_id=proof['host_boot_id'])
            self.assertEqual(result['window']['window_id'], successor.WINDOW_ID)

    def test_rejects_historical_boot_and_stale_proof(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            window, receipt, proof = self.fixture(root)
            proof['host_boot_id'] = successor.OLD_BOOT_ID
            dump(receipt, proof)
            with self.assertRaisesRegex(ValueError, 'Window04 identity'):
                successor.validate_continuity(root, window, receipt)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            window, receipt, proof = self.fixture(root)
            proof['observed_utc'] = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(seconds=301)).isoformat()
            dump(receipt, proof)
            with self.assertRaisesRegex(ValueError, 'stale'):
                successor.validate_continuity(root, window, receipt)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            window, receipt, proof = self.fixture(root)
            with self.assertRaisesRegex(ValueError, 'Current host boot differs'):
                successor.validate_continuity(root, window, receipt, current_boot_id='other-boot')

    def test_rejects_mismatched_window_hash_and_incomplete_added_receipt(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            window, receipt, proof = self.fixture(root)
            proof['window_sha256'] = '0' * 64
            dump(receipt, proof)
            with self.assertRaisesRegex(ValueError, 'Window04 receipt hash'):
                successor.validate_continuity(root, window, receipt)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            window, receipt, proof = self.fixture(root)
            added = json.loads((window / 'added-ro.json').read_text())
            added['nodes']['1']['mount_after']['ro'] = False
            added_hash = dump(window / 'added-ro.json', added)
            proof['added_readonly_receipt_sha256'] = added_hash
            dump(receipt, proof)
            with self.assertRaisesRegex(ValueError, 'Added-node read-only/identity evidence'):
                successor.validate_continuity(root, window, receipt)

    def test_pins_exact_staged_source_programs_to_window(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / 'cleanup-source-v1'
            source.mkdir()
            files = {}
            for name, body in (('lvms03_cleanup_successor.py', b'cleanup-source'),
                               ('lvms03_supplemental_offline.py', b'supplement-source'),
                               ('cleanup-coordinator4.py', b'coordinator-source'),
                               ('check-cleanup-live4.py', b'live-check-source')):
                (source / name).write_bytes(body)
                files[name] = successor.sha(body)
            manifest = source / 'source-manifest.json'
            dump(manifest, {'files_sha256': files})
            window = {'cleanup_source_dirname': 'cleanup-source-v1',
                'cleanup_source_manifest_sha256': successor.sha(manifest.read_bytes())}
            self.assertEqual(successor.validate_own_source_manifest(source, window)['files_sha256'], files)
            (source / 'lvms03_cleanup_successor.py').write_bytes(b'edited-after-window')
            with self.assertRaisesRegex(ValueError, 'source hash differs'):
                successor.validate_own_source_manifest(source, window)

    def test_checks_frozen_v3_manifest_before_any_import(self):
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / 'case-negative-window03-v3'
            source.mkdir()
            frozen = b'SOURCES = ("lvms_negative_case_window03_v3.py", "helper.py")\n'
            helper = b'VALUE = 1\n'
            (source / 'lvms_negative_case_window03_v3.py').write_bytes(frozen)
            (source / 'helper.py').write_bytes(helper)
            files = {'lvms_negative_case_window03_v3.py': successor.sha(frozen),
                     'helper.py': successor.sha(helper)}
            dump(source / 'source-manifest.json', {'files_sha256': files})
            self.assertEqual(successor.validate_frozen_v3_manifest(source)['files_sha256'], files)
            (source / 'helper.py').write_bytes(b'VALUE = 2\n')
            with self.assertRaisesRegex(ValueError, 'hash differs'):
                successor.validate_frozen_v3_manifest(source)

    def test_apply_requires_an_exact_preview_before_reading_live_state(self):
        with self.assertRaisesRegex(ValueError, 'requires --preview'):
            successor.cleanup_action('/absent', '/absent/case-window-04', '/absent/source',
                'continuity.json', 'supplemental.json', apply=True)

    def test_binds_window04_boot_preview_intent_and_guest_uuids(self):
        with tempfile.TemporaryDirectory() as temp:
            window_dir = Path(temp)
            window = {'schema': successor.WINDOW_SCHEMA, 'run': successor.RUN,
                'window_id': successor.WINDOW_ID, 'instance_id': successor.INSTANCE_ID}
            window_hash = dump(window_dir / 'window.json', window)
            source_hashes = {'resume-ha-window04.py': 'a' * 64}
            preview = {'schema': 'lvms-ha-resume-boot-preview-v1',
                'window_sha256': window_hash, 'source_sha256': source_hashes}
            preview_hash = dump(window_dir / 'boot-preview.json', preview)
            intent = {'schema': 'lvms-ha-resume-boot-intent-v1', 'one_shot': True,
                'preview_filename': 'boot-preview.json', 'preview_sha256': preview_hash,
                'source_sha256': source_hashes}
            intent_hash = dump(window_dir / 'ha-resume-boot-intent.json', intent)
            plan = {'nodes': [{'name': 'guest-' + str(i), 'uuid': str(i)} for i in range(3)]}
            boot = {'intent_sha256': intent_hash, 'source_sha256': source_hashes,
                'permanent_firewall_unchanged': True,
                'running_guest_uuids': {'guest-' + str(i): str(i) for i in range(3)}}
            dump(window_dir / 'ha-resume-boot-result.json', boot)
            self.assertEqual(successor.validate_window04_boot_artifacts(window_dir, window, boot, plan)
                             ['preview_sha256'], preview_hash)
            boot['running_guest_uuids']['guest-2'] = 'wrong'
            with self.assertRaisesRegex(ValueError, 'one-shot planned guest starts'):
                successor.validate_window04_boot_artifacts(window_dir, window, boot, plan)

    def test_window03_device_rebind_uses_stop_map_not_missing_candidate_mode(self):
        path = '/pool/master-2-lvms-data.qcow2'
        original = {'path': path, 'realpath': path, 'inode': 146, 'device': 66308,
                    'regular_file': True, 'filesystem_uuid': 'd393b43f-74f5-4258-a062-0ec58abafaf6',
                    'volume_id': 'vol-0feed281b9c216829', 'pool_mountpoint': '/pool',
                    'format': 'qcow2', 'virtual_size': 10 * 1024**3, 'backing_filename': None}
        historical = {'path': path, 'realpath': path, 'inode': 146, 'device': 66306,
            'regular_file': True, 'filesystem_uuid': 'd393b43f-74f5-4258-a062-0ec58abafaf6',
            'volume_id': 'vol-0feed281b9c216829', 'pool_mountpoint': '/pool',
            'format': 'qcow2', 'virtual_size': 10 * 1024**3, 'backing_filename': None}
        prior_meta = {'path': path, 'realpath': path, 'inode': 146, 'device': 66308,
                      'mode': 384, 'regular_file': True, 'symlink': False}
        old_prestart_meta = dict(prior_meta, device=66306)
        old_host = {'backing_file_metadata': {path: old_prestart_meta}}
        old_prestart = {'window_sha256': 'windowhash', 'source_sha256':
            {'resume-ha-window-v2.py': '9852b609bedcf7c07394694621d79b9c7babf95ce32e1e80f3523d0abebdc292'},
            'host_capture': old_host}
        old_prestart['host_capture_sha256'] = successor.sha(successor._canonical(old_host))
        intent_raw = b'{"schema":"intent"}'
        old_boot = {'intent_sha256': successor.sha(intent_raw),
                    'source_sha256': old_prestart['source_sha256']}
        old_window = {'schema': 'lvms-ha-followon-window-v1', 'prior_host_raw_sha256': 'priorhash'}
        old_raw = {'backing_file_metadata': {path: prior_meta}}
        old_rebind = {'prior_host_raw_sha256': 'priorhash', 'prestart_capture_sha256': 'prehash',
            'boot_result_sha256': 'boothash', 'prior_device': 66308, 'current_device': 66306,
            'inode': 146}
        original_receipt_sha, admission_sha = 'receiptsha', 'admissionsha'
        historical_guest = {'host_backing_receipt_sha256': original_receipt_sha,
            'admission_receipt_sha256': admission_sha, 'resume_device_rebind': old_rebind}
        stop_meta = dict(old_prestart_meta)
        window04_prestart_meta = dict(stop_meta)
        candidate, proof = successor.derive_window03_stop_candidate(original, historical_guest,
            original_receipt_sha, admission_sha, old_window, 'windowhash', old_raw, 'priorhash',
            old_prestart, 'prehash', old_boot, 'boothash', intent_raw, historical, stop_meta,
            dict(stop_meta), window04_prestart_meta, '/pool', 2)
        self.assertEqual(candidate['device'], 66306)
        self.assertEqual(original['device'], 66308)
        self.assertEqual(proof['window03_device'], 66306)
        bad_prestart = dict(window04_prestart_meta, mode=600)
        with self.assertRaisesRegex(ValueError, 'Original candidate does not bind'):
            successor.derive_window03_stop_candidate(original, historical_guest,
                original_receipt_sha, admission_sha, old_window, 'windowhash', old_raw, 'priorhash',
                old_prestart, 'prehash', old_boot, 'boothash', intent_raw, historical, stop_meta,
                dict(stop_meta), bad_prestart, '/pool', 2)

    def test_reader_selection_uses_saved_name_and_uid_not_shared_labels(self):
        failed_reader = {'metadata': {'name': 'reader-failed', 'uid': 'old',
            'labels': {'app': 'same', 'run': 'p1'}}}
        current_reader = {'metadata': {'name': 'reader-current', 'uid': 'current',
            'labels': {'app': 'same', 'run': 'p1'}}}
        saved = {'name': 'reader-current', 'uid': 'current', 'labels': {'app': 'same', 'run': 'p1'}}
        self.assertIs(successor.select_exact_reader([failed_reader, current_reader], saved), current_reader)
        with self.assertRaisesRegex(ValueError, 'name/UID'):
            successor.select_exact_reader([failed_reader, dict(current_reader,
                metadata=dict(current_reader['metadata'], uid='replaced'))], saved)


if __name__ == '__main__':
    unittest.main()
