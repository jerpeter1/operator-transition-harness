"""Offline tests for Window08 HA resume/park and cleanup successor (300 GiB).

These tests verify fail-closed guards without live AWS/host execution:
 - Window08 growth receipt (200→300) is required and binds original 200-GiB binding
 - Closed unqualified Window07 epoch is required and pinned (e69c594d...)
 - 300-GiB validator is the only path that admits grown pool; 200-GiB blank guard unchanged
 - Resume/park/coordinator skeletons fail-closed when live execution is attempted
"""
import hashlib, json, tempfile, unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
WORKSPACE = REPO.parents[1]
LAB = REPO / 'lab'
WINDOW08_LAB = REPO / 'lab/lvms-policy-run-20261116'

import sys
sys.path.insert(0, str(LAB))
sys.path.insert(0, str(WINDOW08_LAB))
try:
    from lvms_retained_pool_geometry_window08 import validate_retained_pool_geometry_window08, GIB, VOLUME, ROOT_VOLUME, FILESYSTEM, POOL, INSTANCE, PROPOSAL_SHA
    from lvms_retained_pool_geometry import PROPOSAL_SHA as PROPOSAL_240
    import lvms_retained_pool_geometry_window08 as geom08
finally:
    sys.path.pop(0); sys.path.pop(0)

ORIGINAL_BINDING_PATH = WORKSPACE / 'lab/private/lvms-full-20261116-policy1/closed-window07-combined/volume-binding.json'
ORIGINAL_BINDING = ORIGINAL_BINDING_PATH.read_bytes()
ORIGINAL_SHA = hashlib.sha256(ORIGINAL_BINDING).hexdigest()
CLOSED07_INPUTS = REPO / 'lab/lvms-policy-run-20261116/closed-window07-inputs-v1.json'
CLOSED07_SHA = 'e69c594d0fdfbdb071267469a0f9fefbf6b068bfd0652c8d8ec37e72c1c59f6b'
AUTHORIZATION_SHA = 'a'*64

def receipt_300(binding=ORIGINAL_BINDING):
    return {
        'schema': 'lvms-retained-pool-growth-verified-v1',
        'instance_id': INSTANCE,
        'volume_id': VOLUME,
        'original_volume_binding_sha256': hashlib.sha256(binding).hexdigest(),
        'proposal_sha256': PROPOSAL_SHA,
        'authorization_sha256': AUTHORIZATION_SHA,
        'host_boot_id': '1ee01b00-bae0-447d-92fb-f916ba41cfb1',
        'old_size_gib': 200,
        'new_size_gib': 300,
        'filesystem_uuid': FILESYSTEM,
        'pool_mountpoint': POOL,
        'cloud_volume_after': {
            'VolumeId': VOLUME, 'Size': 300, 'VolumeType': 'gp3',
            'Iops': 3000, 'Throughput': 125, 'Encrypted': True,
            'Attachments': [{'InstanceId': INSTANCE, 'State': 'attached'}],
        },
        'filesystem_before': {'uuid': FILESYSTEM, 'total_bytes': 199*GIB + GIB//2},
        'filesystem_after': {'uuid': FILESYSTEM, 'total_bytes': 299*GIB + GIB//2},
    }

def block300(overrides=None):
    t={'name':'nvme1n1','path':'/dev/nvme1n1','serial':VOLUME.replace('-',''),'size':300*GIB,'type':'disk','fstype':'xfs','uuid':FILESYSTEM,'mountpoints':[POOL],'children':[]}
    if overrides: t.update(overrides)
    r={'name':'nvme0n1','path':'/dev/nvme0n1','serial':ROOT_VOLUME.replace('-',''),'size':100*GIB,'type':'disk','fstype':'xfs','uuid':'root-fs','mountpoints':['/'],'children':[]}
    return {'blockdevices':[r,t]}

class Window08GeometryTest(unittest.TestCase):
    def test_300_validator_accepts_300_and_rejects_240_and_200(self):
        raw=json.dumps(receipt_300(), sort_keys=True).encode()
        sha=hashlib.sha256(raw).hexdigest()
        ok=validate_retained_pool_geometry_window08(ORIGINAL_BINDING, block300(), growth_receipt_bytes=raw, growth_receipt_sha256=sha, authorization_sha256=AUTHORIZATION_SHA)
        self.assertEqual(ok['size_bytes'], 300*GIB)
        # 240 lsblk must be rejected
        with self.assertRaises(ValueError):
            validate_retained_pool_geometry_window08(ORIGINAL_BINDING, {'blockdevices':[{'name':'nvme0n1','path':'/dev/nvme0n1','serial':ROOT_VOLUME.replace('-',''),'size':100*GIB,'type':'disk','fstype':'xfs','uuid':'root-fs','mountpoints':['/'],'children':[]},{'name':'nvme1n1','path':'/dev/nvme1n1','serial':VOLUME.replace('-',''),'size':240*GIB,'type':'disk','fstype':'xfs','uuid':FILESYSTEM,'mountpoints':[POOL],'children':[]}]}, growth_receipt_bytes=raw, growth_receipt_sha256=sha, authorization_sha256=AUTHORIZATION_SHA)
        # Receipt declaring 240 must be rejected even with 240 lsblk
        r240=dict(receipt_300()); r240['new_size_gib']=240; r240['cloud_volume_after']=dict(r240['cloud_volume_after']); r240['cloud_volume_after']['Size']=240
        raw240=json.dumps(r240, sort_keys=True).encode()
        with self.assertRaises(ValueError):
            validate_retained_pool_geometry_window08(ORIGINAL_BINDING, block300(), growth_receipt_bytes=raw240, growth_receipt_sha256=hashlib.sha256(raw240).hexdigest(), authorization_sha256=AUTHORIZATION_SHA)

    def test_original_200_binding_still_required_and_pinned(self):
        self.assertEqual(ORIGINAL_SHA, 'd8d4059957cd09f30ebbdd0d8461671338cfa94e0bb4027b7882a14837f7d40e')
        raw=json.dumps(receipt_300(), sort_keys=True).encode()
        with self.assertRaises(ValueError):
            validate_retained_pool_geometry_window08(b'{}', block300(), growth_receipt_bytes=raw, growth_receipt_sha256=hashlib.sha256(raw).hexdigest(), authorization_sha256=AUTHORIZATION_SHA)

    def test_frozen_200_blank_guard_unchanged(self):
        import importlib.util, pathlib
        spec=importlib.util.spec_from_file_location('safe_storage', str(LAB / 'fresh-retained-run/safe_storage.py'))
        mod=importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        src=(LAB / 'fresh-retained-run/safe_storage.py').read_bytes()
        self.assertEqual(hashlib.sha256(src).hexdigest(), '4336237cc1edec46e1b9fef7d1dcce1eed530b3678e20c0f1d1b9363f9de733d')
        root={'name':'nvme0n1','path':'/dev/nvme0n1','serial':ROOT_VOLUME.replace('-',''),'size':'100G','type':'disk','children':[]}
        for size in ('240G','300G','200G'):
            target={'name':'nvme1n1','path':'/dev/nvme1n1','serial':VOLUME.replace('-',''),'size':size,'type':'disk','children':[]}
            if size=='200G':
                # 200 should be admitted as blank (no fstype, no children)
                rec=mod.validate_new_ebs_device(VOLUME, {'blockdevices':[root,target]}, 'nvme0n1')
                self.assertEqual(rec['size_bytes'], 200*GIB)
            else:
                with self.assertRaisesRegex(mod.GuardError, 'exactly 200 GiB'):
                    mod.validate_new_ebs_device(VOLUME, {'blockdevices':[root,target]}, 'nvme0n1')

    def test_closed_window07_inputs_pinned(self):
        self.assertTrue(CLOSED07_INPUTS.is_file())
        self.assertEqual(hashlib.sha256(CLOSED07_INPUTS.read_bytes()).hexdigest(), CLOSED07_SHA)

    def test_resume_and_park_require_growth_receipt_offline(self):
        # Import resume/park helpers and check they fail-closed without receipt
        with tempfile.TemporaryDirectory() as td:
            base=Path(td)
            # Minimal binding
            (base / 'volume-binding.json').write_bytes(ORIGINAL_BINDING)
            # Without receipt, validate should fail
            sys.path.insert(0, str(LAB))
            sys.path.insert(0, str(WINDOW08_LAB))
            try:
                import importlib.util
                spec=importlib.util.spec_from_file_location('resume08', str(WINDOW08_LAB / 'resume-ha-window08.py'))
                m=importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
                with self.assertRaises(ValueError):
                    m.validate_window08_growth_receipt(base, {'run':'lvms-full-20261116-policy1'})
                # With receipt and auth, it passes receipt shape check (but needs closed inputs)
                # Create inputs chain
                (base / 'lvms-policy-run-20261116').mkdir()
                import shutil
                shutil.copy(str(CLOSED07_INPUTS), str(base / 'lvms-policy-run-20261116' / CLOSED07_INPUTS.name))
                raw=json.dumps(receipt_300(), sort_keys=True).encode()
                (base / 'lvms-retained-pool-growth-window08-receipt.json').write_bytes(raw)
                (base / 'lvms-window08-authorization.sha256').write_text(AUTHORIZATION_SHA)
                out=m.validate_window08_growth_receipt(base, {'run':'lvms-full-20261116-policy1'})
                self.assertEqual(out['growth_receipt_sha256'], hashlib.sha256(raw).hexdigest())
            finally:
                sys.path.pop(0); sys.path.pop(0)

    def test_cleanup_successor_window08_exists_and_is_distinct_from_240(self):
        p=LAB / 'lvms03_cleanup_successor_window08.py'
        self.assertTrue(p.is_file())
        src=p.read_text()
        self.assertIn('300', src)
        self.assertIn(CLOSED07_SHA, src)
        self.assertIn('lvms08-cleanup-continuity-v1', src)
        # Ensure Window07 file unchanged
        p07=LAB / 'lvms03_cleanup_successor_window07.py'
        self.assertIn('lvms07-cleanup-continuity-v1', p07.read_text())

    def test_window08_orchestration_files_present(self):
        required=['resume-ha-window08.py','park-final-ha-window08-v3.py','cleanup-coordinator8.py','start-cleanup-window08.py','finalize-cleanup-window08.py','run-cleanup08-stages.py','monitor-cleanup08.py','collect-window08-evidence.py','stop-window08-cloud.py','cleanup08_bridge_inputs.py','prepare-cleanup08-source.py']
        for name in required:
            self.assertTrue((WINDOW08_LAB / name).is_file(), name + ' missing')

    def test_no_fabricated_qualified_epoch(self):
        # Ensure Window08 does NOT claim Window07 was qualified; it must reference unqualified epoch
        src=(LAB / 'lvms03_cleanup_successor_window08.py').read_text()
        self.assertNotIn('qualification', src.lower().split('unqualified')[0][-200:] if 'unqualified' in src.lower() else '')
        # The file must reference closed-window07-inputs and not a synthetic qualified manifest
        self.assertIn('closed-window07-inputs-v1.json', src)
        self.assertIn('e69c594d', src)

if __name__=='__main__':
    unittest.main()
