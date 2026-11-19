import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent / 'fresh-retained-run'))
import lvms_host_preparation as host


class PriorStorageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.volume = 'vol-0123456789abcdef0'
        self.root = 'vol-1123456789abcdef0'
        self.pool = '/var/lib/libvirt/images/gitops-full-20261112-serial3h'
        self.uuid = 'recorded-filesystem'
        (self.base / 'prior-storage.json').write_text(json.dumps({
            'binding': {'volume_id': self.volume, 'root_volume_id': self.root},
            'format_intent': {'volume_id': self.volume, 'pool': self.pool, 'filesystem_uuid': self.uuid}}))
        self.rows = {'blockdevices': [
            {'name': 'nvme0n1', 'path': '/dev/nvme0n1', 'type': 'disk', 'serial': self.root,
             'size': 400 * 1024**3},
            {'name': 'nvme3n1', 'path': '/dev/nvme3n1', 'type': 'disk', 'serial': self.volume,
             'size': 200 * 1024**3, 'fstype': 'xfs', 'uuid': self.uuid,
             'mountpoints': [self.pool]}]}
        self.options = 'ro,norecovery,relatime'
        self.calls = []

    def call(self, args, **kwargs):
        self.calls.append(args)
        if 'lsblk' in args:
            return types.SimpleNamespace(returncode=0, stdout=json.dumps(self.rows))
        if args[0] == 'findmnt':
            return types.SimpleNamespace(returncode=0, stdout=json.dumps({'filesystems': [{
                'source': '/dev/nvme3n1', 'target': self.pool, 'fstype': 'xfs',
                'uuid': self.uuid, 'options': self.options}]}))
        self.fail('Unexpected host mutation: ' + repr(args))

    def test_matching_prior_pool_is_only_accepted_read_only(self):
        # The target is Linux; macOS /var is itself a /private/var alias.
        with patch.object(Path, 'resolve', lambda path: path), patch.object(host, 'call', side_effect=self.call):
            result = host.preserve_prior_pool(self.base)
        self.assertTrue(result['read_only'])
        self.assertFalse(result['format_performed'])
        self.assertEqual(len(self.calls), 2)

    def test_rw_or_wrong_uuid_is_refused_without_mount_changes(self):
        for options, uuid in (('rw,relatime', self.uuid), ('ro,norecovery', 'other-filesystem')):
            self.options = options
            self.rows['blockdevices'][1]['uuid'] = uuid
            with self.subTest(options=options, uuid=uuid):
                with patch.object(Path, 'resolve', lambda path: path), patch.object(host, 'call', side_effect=self.call), self.assertRaises(ValueError):
                    host.preserve_prior_pool(self.base)


if __name__ == '__main__':
    unittest.main()
