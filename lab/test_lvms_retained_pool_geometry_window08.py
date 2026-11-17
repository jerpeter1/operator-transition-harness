"""Offline tests for the separate retained-pool 200-to-300 GiB checker.

The original binding is read byte-for-byte from the closed Window07 evidence.
All proposed growth receipts and post-growth host/cloud facts below are synthetic.
"""
import copy
import hashlib
import json
from pathlib import Path
import sys
import unittest

REPO = Path(__file__).resolve().parents[1]
WORKSPACE = REPO.parents[1]
sys.path.insert(0, str(REPO / 'lab'))
try:
    from lvms_retained_pool_geometry_window08 import (
        FILESYSTEM,
        GIB,
        INSTANCE,
        POOL,
        PROPOSAL_SHA,
        ROOT_VOLUME,
        VOLUME,
        validate_retained_pool_geometry_window08 as validate_retained_pool_geometry,
    )
finally:
    sys.path.pop(0)

ORIGINAL_BINDING_PATH = (
    WORKSPACE / 'lab/private/lvms-full-20261116-policy1/closed-window07-combined/volume-binding.json'
)
ORIGINAL_BINDING = ORIGINAL_BINDING_PATH.read_bytes()
ORIGINAL_BINDING_SHA = 'd8d4059957cd09f30ebbdd0d8461671338cfa94e0bb4027b7882a14837f7d40e'
AUTHORIZATION_SHA = 'a' * 64  # Synthetic link pin; this does not represent user approval.


def receipt(binding=ORIGINAL_BINDING):
    return {
        'schema': 'lvms-retained-pool-growth-verified-v1',
        'instance_id': INSTANCE,
        'volume_id': VOLUME,
        'original_volume_binding_sha256': hashlib.sha256(binding).hexdigest(),
        'proposal_sha256': PROPOSAL_SHA,
        'authorization_sha256': AUTHORIZATION_SHA,
        'old_size_gib': 200,
        'new_size_gib': 300,
        'filesystem_uuid': FILESYSTEM,
        'pool_mountpoint': POOL,
        'cloud_volume_after': {
            'VolumeId': VOLUME,
            'Size': 300,
            'VolumeType': 'gp3',
            'Iops': 3000,
            'Throughput': 125,
            'Encrypted': True,
            'Attachments': [{'InstanceId': INSTANCE, 'State': 'attached'}],
        },
        'filesystem_before': {'uuid': FILESYSTEM, 'total_bytes': 199 * GIB + GIB // 2},
        'filesystem_after': {'uuid': FILESYSTEM, 'total_bytes': 299 * GIB + GIB // 2},
    }


def block(target_overrides=None):
    target = {
        'name': 'nvme1n1', 'path': '/dev/nvme1n1', 'serial': VOLUME.replace('-', ''),
        'size': 300 * GIB, 'type': 'disk', 'fstype': 'xfs', 'uuid': FILESYSTEM,
        'mountpoints': [POOL], 'children': [],
    }
    target.update(target_overrides or {})
    root = {
        'name': 'nvme0n1', 'path': '/dev/nvme0n1', 'serial': ROOT_VOLUME.replace('-', ''),
        'size': 100 * GIB, 'type': 'disk', 'fstype': 'xfs', 'uuid': 'root-fs',
        'mountpoints': ['/'], 'children': [],
    }
    return {'blockdevices': [root, target]}


def invoke(receipt_value=None, *, binding=ORIGINAL_BINDING, lsblk=None,
           receipt_sha=None, authorization_sha=AUTHORIZATION_SHA):
    raw_receipt = json.dumps(receipt_value if receipt_value is not None else receipt(),
                             sort_keys=True).encode()
    return validate_retained_pool_geometry(
        binding,
        block() if lsblk is None else lsblk,
        growth_receipt_bytes=raw_receipt,
        growth_receipt_sha256=receipt_sha or hashlib.sha256(raw_receipt).hexdigest(),
        authorization_sha256=authorization_sha,
    )


class RetainedPoolGeometryTest(unittest.TestCase):
    def test_uses_exact_original_window07_binding_bytes_and_accepts_mounted_300g(self):
        self.assertEqual(hashlib.sha256(ORIGINAL_BINDING).hexdigest(), ORIGINAL_BINDING_SHA)
        result = invoke()
        self.assertEqual(result['volume_id'], VOLUME)
        self.assertEqual(result['size_bytes'], 300 * GIB)
        self.assertEqual(result['filesystem_uuid'], FILESYSTEM)
        self.assertEqual(result['pool_mountpoint'], POOL)
        self.assertEqual(result['original_volume_binding_sha256'], ORIGINAL_BINDING_SHA)
        self.assertEqual(result['authorization_sha256'], AUTHORIZATION_SHA)
        self.assertIn('Geometry and receipt links only', result['scope'])

    def test_accepts_unmounted_retained_pool(self):
        result = invoke(lsblk=block({'mountpoints': None}))
        self.assertEqual(result['size_bytes'], 300 * GIB)

    def test_rejects_receipt_and_authorization_hash_pins(self):
        raw = json.dumps(receipt(), sort_keys=True).encode()
        with self.assertRaises(ValueError):
            invoke(receipt_sha='0' * 64)
        with self.assertRaises(ValueError):
            invoke(authorization_sha='not-a-sha256')
        with self.assertRaises(ValueError):
            invoke(authorization_sha='b' * 64)  # receipt still links to AUTHORIZATION_SHA
        with self.assertRaises(ValueError):
            invoke(receipt_sha=hashlib.sha256(raw).hexdigest().upper())

    def test_rejects_wrong_original_binding_identity_geometry_or_security(self):
        variants = []
        for key, value in (
                ('volume_id', 'vol-00000000000000000'),
                ('root_volume_id', 'vol-00000000000000000'),
                ('size_gib', 240), ('type', 'io2'), ('encrypted', False),
                ('cloud_attachment_verified', False)):
            original = json.loads(ORIGINAL_BINDING)
            original[key] = value
            variants.append(json.dumps(original).encode())
        for altered in variants:
            with self.subTest(binding=json.loads(altered)):
                with self.assertRaises(ValueError):
                    invoke(binding=altered)

    def test_rejects_receipt_record_pin_and_transition_mismatches(self):
        changes = (
            ('schema', 'wrong-schema'), ('instance_id', 'i-00000000000000000'),
            ('volume_id', 'vol-00000000000000000'),
            ('original_volume_binding_sha256', 'b' * 64), ('proposal_sha256', 'c' * 64),
            ('authorization_sha256', 'b' * 64), ('old_size_gib', 199),
            ('new_size_gib', 241), ('filesystem_uuid', 'wrong-fs'),
            ('pool_mountpoint', '/elsewhere'),
        )
        for key, value in changes:
            altered = receipt()
            altered[key] = value
            with self.subTest(field=key), self.assertRaises(ValueError):
                invoke(altered)

    def test_rejects_cloud_volume_geometry_and_attachment_mismatches(self):
        mutations = (
            lambda c: c.update(VolumeId='vol-00000000000000000'),
            lambda c: c.update(Size=200),
            lambda c: c.update(VolumeType='io2'),
            lambda c: c.update(Iops=6000),
            lambda c: c.update(Throughput=250),
            lambda c: c.update(Encrypted=False),
            lambda c: c.update(Attachments=[]),
            lambda c: c['Attachments'][0].update(InstanceId='i-00000000000000000'),
            lambda c: c['Attachments'][0].update(State='attaching'),
            lambda c: c.update(Attachments=[{}, {}]),
        )
        for mutate in mutations:
            altered = receipt()
            mutate(altered['cloud_volume_after'])
            with self.subTest(cloud=altered['cloud_volume_after']), self.assertRaises(ValueError):
                invoke(altered)

    def test_rejects_filesystem_uuid_and_size_mismatches(self):
        for section, key, value in (
                ('filesystem_before', 'uuid', 'wrong-fs'),
                ('filesystem_after', 'uuid', 'wrong-fs'),
                ('filesystem_before', 'total_bytes', 199 * GIB),
                ('filesystem_before', 'total_bytes', 201 * GIB),
                ('filesystem_after', 'total_bytes', 299 * GIB),
                ('filesystem_after', 'total_bytes', 301 * GIB),
                ('filesystem_after', 'total_bytes', True)):
            altered = receipt()
            altered[section][key] = value
            with self.subTest(section=section, key=key, value=value), self.assertRaises(ValueError):
                invoke(altered)

    def test_rejects_lsblk_id_root_ancestry_children_and_size_mismatches(self):
        bad_blocks = []
        bad_blocks.append(block({'serial': 'vol-00000000000000000'}))
        nested = block()
        nested['blockdevices'][0]['children'].append(nested['blockdevices'].pop())
        bad_blocks.append(nested)
        bad_blocks.append(block({'children': [{'name': 'nvme1n1p1', 'path': '/dev/nvme1n1p1',
                                               'serial': None, 'type': 'part', 'children': []}]}))
        bad_blocks.append(block({'pkname': 'nvme0n1'}))
        bad_blocks.append(block({'size': 200 * GIB}))  # 200 must still be rejected for 300 validator
        bad_blocks.append(block({'size': 301 * GIB}))
        bad_blocks.append(block({'size': True}))
        bad_blocks.append(block({'name': 'nvme0n1', 'path': '/dev/nvme0n1'}))
        for bad in bad_blocks:
            with self.subTest(block=bad), self.assertRaises(ValueError):
                invoke(lsblk=bad)

    def test_rejects_flat_root_parent_splice_and_malformed_serial(self):
        altered=block()
        altered['blockdevices'][0]['pkname']='nvme1n1'
        with self.assertRaises(ValueError):invoke(lsblk=altered)
        with self.assertRaises(ValueError):invoke(lsblk=block({'serial':'v-o-l-0feed281b9c216829'}))
        for field,value in [('Iops',3000.0),('Throughput',125.0)]:
            altered=receipt();altered['cloud_volume_after'][field]=value
            with self.subTest(field=field),self.assertRaises(ValueError):invoke(altered)

    def test_rejects_lsblk_filesystem_and_mount_mismatches(self):
        for change in (
                {'type': 'part'}, {'fstype': 'ext4'}, {'uuid': 'wrong-fs'},
                {'mountpoints': ['/other']}, {'mountpoints': [POOL, POOL]},
                {'mountpoints': 'not-a-list'}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                invoke(lsblk=block(change))

    def test_rejects_duplicate_block_rows_malformed_inputs_and_unsafe_paths(self):
        duplicate = block()
        duplicate['blockdevices'].append(copy.deepcopy(duplicate['blockdevices'][1]))
        malformed = [
            {'wrong': []}, {'blockdevices': [None]},
            {'blockdevices': [{'name': 'x', 'path': '/dev/../x'}]},
            {'blockdevices': [{'name': 'x', 'path': '/dev/other'}]},
            {'blockdevices': [{'name': 'x', 'path': '/dev/x', 'children': {}}]},
            duplicate,
        ]
        for bad in malformed:
            with self.subTest(block=bad), self.assertRaises(ValueError):
                invoke(lsblk=bad)
        for binding, receipt_bytes in ((b'not-json', json.dumps(receipt()).encode()),
                                       (ORIGINAL_BINDING, b'not-json'),
                                       (b'[]', json.dumps(receipt()).encode()),
                                       (ORIGINAL_BINDING, b'[]')):
            with self.subTest(binding=binding[:12], receipt=receipt_bytes[:12]), self.assertRaises(ValueError):
                validate_retained_pool_geometry(
                    binding, block(), growth_receipt_bytes=receipt_bytes,
                    growth_receipt_sha256=hashlib.sha256(receipt_bytes).hexdigest(),
                    authorization_sha256=AUTHORIZATION_SHA)



    def test_authorized_300_transition_accepts_and_rejects_240_299_301(self):
        # 300 is the only authorized post-growth size; 240 (prior proposal), 299 and 301 must be rejected
        result = invoke()
        self.assertEqual(result['size_bytes'], 300 * GIB)
        # receipt new_size_gib must be exactly 300
        for bad in (240, 299, 301):
            with self.subTest(bad_new_size_gib=bad):
                altered = receipt()
                altered['new_size_gib'] = bad
                with self.assertRaises(ValueError):
                    invoke(altered)
            # cloud volume size alone also enforces 300
            with self.subTest(bad_cloud_size=bad):
                altered = receipt()
                altered['cloud_volume_after']['Size'] = bad
                with self.assertRaises(ValueError):
                    invoke(altered)
            # lsblk disk size must be exactly 300 GiB
            with self.subTest(bad_lsblk_size=bad):
                with self.assertRaises(ValueError):
                    invoke(lsblk=block({'size': bad * GIB}))
            # filesystem_after bounds: for 240 would be ~239.5, for 299 ~298.5, for 301 over 300
            with self.subTest(bad_filesystem_after=bad):
                altered = receipt()
                if bad == 240:
                    altered['filesystem_after']['total_bytes'] = 239 * GIB + GIB // 2
                elif bad == 299:
                    altered['filesystem_after']['total_bytes'] = 298 * GIB + GIB // 2
                else:  # 301 -> 300.5 exceeds 300 bound
                    altered['filesystem_after']['total_bytes'] = 300 * GIB + GIB // 2
                with self.assertRaises(ValueError):
                    invoke(altered)

    def test_rejects_240_prior_proposal_explicitly(self):
        # Explicitly verify the superseded 240 proposal is not admitted
        altered = receipt()
        altered['new_size_gib'] = 240
        altered['cloud_volume_after']['Size'] = 240
        altered['filesystem_after']['total_bytes'] = 239 * GIB + GIB // 2
        with self.assertRaises(ValueError):
            invoke(altered, lsblk=block({'size': 300 * GIB}))



class FrozenBlankDiskGuardTest(unittest.TestCase):
    def test_original_safe_storage_source_pin_is_unchanged_and_blank_300g_is_rejected(self):
        # Import the existing guard as-is; no constant or behavior is patched.
        import sys
        sys.path.insert(0, str(REPO / 'lab/fresh-retained-run'))
        try:
            import safe_storage
        finally:
            sys.path.pop(0)

        source = (REPO / 'lab/fresh-retained-run/safe_storage.py').read_bytes()
        self.assertEqual(hashlib.sha256(source).hexdigest(),
                         '4336237cc1edec46e1b9fef7d1dcce1eed530b3678e20c0f1d1b9363f9de733d')
        root = {'name': 'nvme0n1', 'path': '/dev/nvme0n1', 'serial': ROOT_VOLUME.replace('-', ''),
                'size': '100G', 'type': 'disk', 'children': []}
        target = {'name': 'nvme1n1', 'path': '/dev/nvme1n1', 'serial': VOLUME.replace('-', ''),
                  'size': '240G', 'type': 'disk', 'children': []}
        with self.assertRaisesRegex(safe_storage.GuardError, 'exactly 200 GiB'):
            safe_storage.validate_new_ebs_device(VOLUME, {'blockdevices': [root, target]}, 'nvme0n1')


if __name__ == '__main__':
    unittest.main()
