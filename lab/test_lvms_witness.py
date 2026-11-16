import json
from pathlib import Path
import tempfile
import unittest

from lvms_data_probe import ACK_SCHEMA, canonical, record_for
from lvms_witness import ingest


class WitnessTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.output = Path(self.temp.name) / 'witness.jsonl'
        self.acks = [{'schema': ACK_SCHEMA, 'run_id': 'case', 'sequence': seq,
                      'checksum_sha256': record_for('case', seq)['checksum_sha256'],
                      'restart_id': 'original-writer', 'acknowledged_at': '2026-11-16T16:00:00Z'}
                     for seq in range(1, 4)]

    def raw(self, records):
        return b''.join(canonical(item) + b'\n' for item in records)

    def test_reconnect_replay_never_duplicates_acknowledgements(self):
        ingest(self.raw(self.acks[:2]), self.output, 'case')
        result = ingest(self.raw(self.acks), self.output, 'case')
        self.assertEqual(result['new_records'], 1)
        self.assertEqual(result['acknowledged_high_water'], 3)
        self.assertEqual(len(self.output.read_bytes().splitlines()), 3)
        self.assertEqual(ingest(self.raw(self.acks), self.output, 'case')['new_records'], 0)

    def test_rewritten_history_is_refused_without_changing_witness(self):
        ingest(self.raw(self.acks), self.output, 'case')
        original = self.output.read_bytes()
        self.acks[0]['restart_id'] = 'different-process'
        with self.assertRaises(ValueError):
            ingest(self.raw(self.acks), self.output, 'case')
        self.assertEqual(self.output.read_bytes(), original)

    def test_gaps_partial_snapshots_and_wrong_runs_do_not_create_witness(self):
        for raw, run in ((self.raw(self.acks[1:]), 'case'),
                         (self.raw(self.acks)[:-1], 'case'),
                         (self.raw(self.acks), 'other'), (b'', 'case')):
            with self.subTest(raw=raw, run=run), self.assertRaises(ValueError):
                ingest(raw, self.output, run)
            self.assertFalse(self.output.exists())

    def test_truncated_replay_and_symlink_are_refused(self):
        ingest(self.raw(self.acks), self.output, 'case')
        with self.assertRaises(ValueError):
            ingest(self.raw(self.acks[:2]), self.output, 'case')
        alias = self.output.parent / 'alias'
        alias.symlink_to(self.output)
        with self.assertRaises(ValueError):
            ingest(self.raw(self.acks), alias, 'case')


if __name__ == '__main__':
    unittest.main()
