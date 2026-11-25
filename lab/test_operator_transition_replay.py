from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from operator_transition_replay import load, ordered, strict_json, validate_manifest

DIST = Path(__file__).resolve().parents[1] / 'dashboard/operator-lab/dist/transition-replay'
MANIFEST = strict_json((DIST / 'scenes.json').read_bytes())


class ReplayContractTests(unittest.TestCase):
    def test_hosted_manifest_has_verified_caveats_and_all_stages(self):
        validate_manifest(MANIFEST)
        scenes = {s['id']: s for s in MANIFEST['scenes']}
        self.assertEqual([scenes[f'gitops-{s}']['node_count'] for s in ('before','node2','after')], [1,2,3])
        self.assertEqual([scenes[f'lvms-{s}']['node_count'] for s in ('before','node2','read')], [1,2,3])
        self.assertIn('159 failed', scenes['gitops-http']['value'])
        self.assertIn('availability not graded', scenes['gitops-http']['detail'])
        self.assertIn('276 transport failures', scenes['lvms-read']['detail'])
        self.assertIn('5,409.407 seconds', scenes['lvms-added']['detail'])

    def test_private_receipt_missing_changed_and_duplicate_keys_fail_closed(self):
        with TemporaryDirectory() as temp:
            p = Path(temp)
            raw = b'{"observation": true}'
            cfg = {'a': ('receipt.json', sha256(raw).hexdigest(), 'test')}
            with self.assertRaisesRegex(ValueError, 'Missing required receipt'):
                load(p,cfg)
            p.joinpath('receipt.json').write_bytes(raw)
            self.assertEqual(load(p,cfg), {'a': {'observation': True}})
            p.joinpath('receipt.json').write_bytes(raw+b'\n')
            with self.assertRaisesRegex(ValueError, 'digest mismatch'):
                load(p,cfg)
        with self.assertRaisesRegex(ValueError, 'duplicate keys'):
            strict_json('{"count": 3, "count": 2}')

    def test_timestamp_and_output_contract_fail_closed(self):
        with self.assertRaisesRegex(ValueError, 'chronology'):
            ordered('2026-11-16T23:00:00Z','2026-11-16T22:00:00Z')
        for mutate, pattern in [
            (lambda s: s.update({'unreviewed_receipt': 'arbitrary'}), 'allowlist'),
            (lambda s: s.update({'subtitle': 'unexpected https://private.invalid'}), 'privacy'),
            (lambda s: s.update({'date': '2026-11-20 · 23:00:00 UTC'}), 'chronology'),
            (lambda s: s.update({'sources': ['UNKNOWN']}), 'evidence references')]:
            m = deepcopy(MANIFEST)
            mutate(m['scenes'][1])
            with self.assertRaisesRegex(ValueError,pattern):
                validate_manifest(m)
