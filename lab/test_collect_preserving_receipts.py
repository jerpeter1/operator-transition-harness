import datetime as dt
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import collect_preserving_receipts as collector


class ReceiptPreservation(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.archive = self.root / 'archive'
        self.archive.mkdir()

    def test_format_only_collection_keeps_both_raw_forms_and_canonical_hash(self):
        old = b'{"confirmed_utc": "t", "exit": 1}\n'
        remote = b'{\n  "exit": 1,\n  "confirmed_utc": "t"\n}'
        path = self.root / 'case-events-progress.json'
        path.write_bytes(remote)
        records, conflicts = collector.preserve_after_collection(self.root, self.archive, {path.name: old})
        self.assertEqual(conflicts, [])
        self.assertEqual(path.read_bytes(), old)
        self.assertEqual((self.archive / ('collected-' + path.name)).read_bytes(), remote)
        self.assertEqual(records[path.name]['canonical_sha256'], collector.digest(old))
        self.assertTrue(records[path.name]['original_serialization_preserved'])

    def test_actual_receipt_change_is_not_normalized_to_success(self):
        name = 'http-process.json'
        old = b'{"exit":1,"pid":42}'
        remote = b'{"exit":0,"pid":43}'
        (self.root / name).write_bytes(remote)
        records, conflicts = collector.preserve_after_collection(self.root, self.archive, {name: old})
        self.assertEqual(conflicts, [name])
        self.assertEqual((self.root / name).read_bytes(), old)
        self.assertEqual((self.archive / ('collected-' + name)).read_bytes(), remote)
        self.assertFalse(records[name]['json_values_equal'])

    def test_boolean_and_integer_or_duplicate_fields_cannot_be_format_only(self):
        for index, remote in enumerate([b'{"value":1}', b'{"value":true,"value":false}']):
            with self.subTest(remote=remote):
                archive = self.root / str(index)
                archive.mkdir()
                name, old = 'http-process.json', b'{"value":true}'
                (self.root / name).write_bytes(remote)
                _, conflicts = collector.preserve_after_collection(self.root, archive, {name: old})
                self.assertEqual(conflicts, [name])
                self.assertEqual((self.root / name).read_bytes(), old)

    def test_mutable_latest_observation_may_advance_with_original_archived(self):
        name, old, new = 'resource-latest.json', b'{"sample":1}', b'{"sample":2}'
        (self.root / name).write_bytes(new)
        records, conflicts = collector.preserve_after_collection(self.root, self.archive, {name: old})
        self.assertEqual(conflicts, [])
        self.assertEqual((self.root / name).read_bytes(), new)
        self.assertFalse(records[name]['json_values_equal'])

    def test_no_collection_before_verified_natural_end(self):
        start = dt.datetime(2026, 11, 12, 21, 33, 59, tzinfo=dt.timezone.utc)
        header = {'started_utc': start.isoformat(), 'duration_seconds': 10800}
        summary = {'type': 'summary', 'observation_complete': True,
                   'interrupted': False, 'considered_slots': 10800}
        raw = ('\n'.join(json.dumps(row) for row in [header, summary]) + '\n').encode()
        (self.root / 'http-continuous.jsonl').write_bytes(raw)
        receipt = {'sha256': collector.digest(raw), 'summary': summary}
        (self.root / 'http-natural-completion.json').write_text(json.dumps(receipt))
        with self.assertRaises(ValueError):
            collector.require_natural(self.root, start + dt.timedelta(seconds=10799))
        self.assertEqual(collector.require_natural(self.root, start + dt.timedelta(seconds=10800)), collector.digest(raw))
        (self.root / 'http-continuous.jsonl').write_bytes(raw + b'\n')
        with self.assertRaises(ValueError):
            collector.require_natural(self.root, start + dt.timedelta(seconds=10801))

    def test_normal_parking_cannot_start_before_terminal_evaluation(self):
        run = self.root / 'lab/private/run'
        run.mkdir(parents=True)
        with mock.patch.object(collector, 'require_natural', return_value='verified'), \
                mock.patch.object(collector.subprocess, 'run') as launch:
            with self.assertRaises(FileNotFoundError):
                collector.collect(run, self.root, phase='park')
            (run / 'gitops-01-result.json').write_text(json.dumps({'case': 'GITOPS-01', 'status': 'Pending'}))
            with self.assertRaises(ValueError):
                collector.collect(run, self.root, phase='park')
            launch.assert_not_called()
            self.assertFalse((run / 'final-parking-collection').exists())


if __name__ == '__main__':
    unittest.main()
