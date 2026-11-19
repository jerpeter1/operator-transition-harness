import copy
import contextlib
import io
import tempfile
from pathlib import Path
import unittest

from check_lvms_data_window import evaluate
from lvms_data_probe import ACK_SCHEMA, canonical, record_for
import lvms_data_probe as probe
from lvms_witness import ingest


class ObservationWindowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data, self.witness = self.root / 'data', self.root / 'witness'
        self.contract = {'run_id': 'run', 'duration_seconds': 2, 'interval_seconds': 1}
        self.acks = [{'schema': ACK_SCHEMA, 'run_id': 'run', 'sequence': seq,
                      'checksum_sha256': record_for('run', seq)['checksum_sha256'],
                      'restart_id': 'original', 'acknowledged_at': f'2026-11-16T12:00:0{seq}Z'}
                     for seq in (1, 2)]
        self.terminal = {'event': 'writer_finished', 'run_id': 'run', 'records': 2,
                         'started_at': '2026-11-16T12:00:00Z', 'finished_at': '2026-11-16T12:00:02Z',
                         'requested_duration_seconds': 2, 'requested_interval_seconds': 1,
                         'elapsed_seconds': 2.001}
        self.data.write_bytes(b''.join(canonical(dict(record_for('run', seq),
                              written_at='2026-11-16T12:00:00Z')) + b'\n' for seq in (1, 2)))
        self.snapshot = b''.join(canonical(item) + b'\n' for item in self.acks + [self.terminal])
        self.receipt = ingest(self.snapshot, self.witness, 'run')

    def result(self, **kwargs):
        args = {'contract': self.contract, 'data_path': self.data, 'witness_path': self.witness,
                'snapshot': self.snapshot, 'receipt': self.receipt}
        args.update(kwargs)
        return evaluate(**args)

    def test_bound_natural_window_is_observed_without_a_timing_verdict(self):
        result = self.result()
        self.assertEqual(result['assessment'], 'Observed')
        self.assertEqual(result['timing_verdict'], 'Not graded')

    def test_missing_terminal_receipt_does_not_erase_known_acknowledged_data_loss(self):
        self.data.write_bytes(self.data.read_bytes().splitlines(keepends=True)[0])
        result = self.result(snapshot=b''.join(canonical(item) + b'\n' for item in self.acks))
        self.assertEqual(result['assessment'], 'Failed')
        self.assertTrue(any('completion' in message for message in result['problems']))

    def test_changed_log_or_witness_binding_blocks(self):
        altered = copy.deepcopy(self.receipt)
        altered['source_snapshot_sha256'] = '0' * 64
        self.assertEqual(self.result(receipt=altered)['assessment'], 'Blocked')

    def test_shortened_or_different_requested_window_never_qualifies(self):
        for field, value in (('duration_seconds', 3), ('interval_seconds', 2)):
            contract = dict(self.contract, **{field: value})
            self.assertEqual(self.result(contract=contract)['assessment'], 'Blocked')

    def test_real_writer_stream_flows_through_durable_ingest_and_window_verification(self):
        from unittest.mock import patch
        data, witness = self.root / 'actual-data', self.root / 'actual-witness'
        output, errors = io.BytesIO(), io.StringIO()
        with patch.object(probe.sys, 'stdout', type('Stdout', (), {'buffer': output})()), contextlib.redirect_stderr(errors):
            self.assertEqual(probe.main(['write', '--data', str(data), '--run-id', 'actual',
                                         '--duration', '0.03', '--interval', '0.005']), 0)
        snapshot = output.getvalue()
        receipt = ingest(snapshot, witness, 'actual')
        result = evaluate({'run_id': 'actual', 'duration_seconds': 0.03, 'interval_seconds': 0.005},
                          data, witness, snapshot, receipt)
        self.assertEqual(errors.getvalue(), '')
        self.assertEqual(result['assessment'], 'Observed')


if __name__ == '__main__':
    unittest.main()
