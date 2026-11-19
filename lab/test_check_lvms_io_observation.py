import base64
import copy
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest

from check_lvms_io_observation import evaluate
from lvms_data_probe import canonical, record_for
from lvms_record_archive import archive


def encoded(raw, body='response_body_base64', digest='response_sha256'):
    return {body: base64.b64encode(raw).decode(), digest: hashlib.sha256(raw).hexdigest()}


def lines(items):
    return b''.join(canonical(item) + b'\n' for item in items)


class ObservationEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.contract = {'run_id': 'case', 'duration_seconds': 3, 'interval_seconds': 1, 'observer_source_sha256': '1' * 64}
        self.start = {'kind': 'start', 'schema': 'lvms-io-observation-v1', 'run_id': 'case',
                      'duration_seconds': 3, 'interval_seconds': 1, 'sequence_offset': 0,
                      'expected_slots': 3, 'source_sha256': '1' * 64,
                      'started_at': '2026-11-16T12:00:00Z'}
        self.samples = []
        for slot in range(3):
            raw = canonical(record_for('case', slot + 1))
            self.samples.append({'kind': 'sample', 'slot': slot, 'sequence': slot + 1,
                'scheduled_offset_seconds': slot, 'started_offset_seconds': slot + 0.01,
                'finished_offset_seconds': slot + 0.1, 'elapsed_seconds': 0.09,
                'started_at': f'2026-11-16T12:00:0{slot}.010000Z',
                'finished_at': f'2026-11-16T12:00:0{slot}.100000Z',
                'not_sent': False, 'status': 201, 'response_complete': True,
                'declared_content_length': str(len(raw)), 'error_kind': None, 'error': None,
                'request_sha256': hashlib.sha256(raw).hexdigest(),
                'acknowledged': True, 'content_matches': True, **encoded(raw)})
        self.finish = {'kind': 'finish', 'run_id': 'case', 'natural_completion': True,
            'finished_at': '2026-11-16T12:00:03.010000Z', 'elapsed_seconds': 3.01,
            'expected_slots': 3, 'recorded_slots': 3, 'successful_acknowledgements': 3,
            'failed_requests': 0, 'missed_slots': 0}
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for seq in range(1, 4):
            (self.root / f'record-{seq}.json').write_bytes(canonical(record_for('case', seq)) + b'\n')

    def capture(self):
        output = io.StringIO()
        archive(self.root, 'case', output)
        return output.getvalue().encode()

    def result(self, observation=None, captured=None):
        return evaluate(self.contract, observation if observation is not None else
                        lines([self.start, *self.samples, self.finish]),
                        captured if captured is not None else self.capture())

    def interrupted(self, slot):
        sample = self.samples[slot]
        sample.update({'status': 503, 'acknowledged': False, 'content_matches': False,
                       'declared_content_length': '2', **encoded(b'{}')})
        self.finish['successful_acknowledgements'] -= 1
        self.finish['failed_requests'] += 1

    def test_full_bound_window_and_bytes_are_observed_without_timing_verdict(self):
        result = self.result()
        self.assertEqual(result['assessment'], 'Observed', result)
        self.assertEqual(result['timing_verdict'], 'Not graded')
        self.assertEqual(result['acknowledged_sequences'], [1, 2, 3])

    def test_unacknowledged_hole_is_not_invented_data_loss(self):
        self.interrupted(1)
        (self.root / 'record-2.json').unlink()
        result = self.result()
        self.assertEqual(result['assessment'], 'Observed', result)
        self.assertEqual(result['acknowledged_sequences'], [1, 3])

    def test_unknown_commit_may_be_published_without_counting_as_acknowledgement(self):
        self.interrupted(1)
        self.assertEqual(self.result()['assessment'], 'Observed')

    def test_missing_acknowledged_file_fails_even_when_window_footer_is_missing(self):
        (self.root / 'record-2.json').unlink()
        result = self.result(observation=lines([self.start, *self.samples]))
        self.assertEqual(result['assessment'], 'Failed', result)
        self.assertTrue(result['problems'])
        self.assertIn('2', result['failures'][0])

    def test_archive_transport_corruption_blocks_without_claiming_storage_corruption(self):
        frames = [json.loads(line) for line in self.capture().splitlines()]
        frames[1]['body_base64'] = base64.b64encode(b'bad').decode()
        result = self.result(captured=lines(frames))
        self.assertEqual(result['assessment'], 'Blocked', result)
        self.assertFalse(result['failures'])

    def test_actual_published_corruption_fails_including_unacknowledged_records(self):
        self.interrupted(1)
        (self.root / 'record-2.json').write_bytes(b'bad\n')
        result = self.result()
        self.assertEqual(result['assessment'], 'Failed', result)
        self.assertIn('Published record 2', result['failures'][0])

    def test_invalid_success_response_is_known_failure_without_footer(self):
        self.samples[0].update({**encoded(b'{}'), 'declared_content_length': '2',
                                'acknowledged': False, 'content_matches': False})
        result = self.result(observation=lines([self.start, *self.samples]))
        self.assertEqual(result['assessment'], 'Failed', result)

    def test_truncated_success_response_is_unknown_commit_not_corruption(self):
        self.samples[0].update({**encoded(b'{'), 'declared_content_length': '100',
            'response_complete': False, 'error_kind': 'transport', 'error': 'truncated',
            'acknowledged': False, 'content_matches': False})
        self.finish.update(successful_acknowledgements=2, failed_requests=1)
        result = self.result()
        self.assertEqual(result['assessment'], 'Observed', result)
        self.assertEqual(result['acknowledged_sequences'], [2, 3])

    def test_duplicate_or_missing_slots_cannot_qualify_window(self):
        for samples in (self.samples[:2], self.samples + [self.samples[0]]):
            self.assertEqual(self.result(observation=lines([self.start, *samples, self.finish]))['assessment'], 'Blocked')

    def test_changed_observer_source_cannot_qualify_bound_evidence(self):
        self.start['source_sha256'] = '2' * 64
        self.assertEqual(self.result()['assessment'], 'Blocked')

    def test_short_window_and_changed_contract_cannot_qualify(self):
        self.finish['elapsed_seconds'] = 2.99
        self.assertEqual(self.result()['assessment'], 'Blocked')
        self.finish['elapsed_seconds'] = 3.01
        self.contract['duration_seconds'] = 10800
        self.assertEqual(self.result()['assessment'], 'Blocked')

    def test_no_successful_acknowledgements_is_insufficient_evidence(self):
        for slot in range(3):
            self.interrupted(slot)
        self.assertEqual(self.result()['assessment'], 'Blocked')

    def test_claimed_acknowledgement_flag_cannot_replace_actual_bytes(self):
        self.samples[0]['acknowledged'] = False
        result = self.result()
        self.assertEqual(result['assessment'], 'Blocked')
        self.assertEqual(result['acknowledged_sequences'], [1, 2, 3])

    def test_incomplete_archive_cannot_prove_missing_acknowledged_file(self):
        frames = [json.loads(line) for line in self.capture().splitlines()]
        frames.pop(1)
        frames.pop()
        result = self.result(captured=lines(frames))
        self.assertEqual(result['assessment'], 'Blocked', result)
        self.assertFalse(result['failures'])

    def test_prefix_baseline_checks_every_initial_slot_without_finishing_original_clock(self):
        output = io.StringIO()
        archive(self.root, 'case', output, through_sequence=2)
        observed = lines([self.start, *self.samples])
        result = evaluate(self.contract, observed, output.getvalue().encode(), baseline_slots=2)
        self.assertEqual(result['assessment'], 'Observed', result)
        self.assertEqual(result['baseline_slots'], 2)
        # A prefix archive must never qualify a complete observation.
        self.assertEqual(self.result(captured=output.getvalue().encode())['assessment'], 'Blocked')
        self.interrupted(1)
        result = evaluate(self.contract, lines([self.start, *self.samples]),
                          output.getvalue().encode(), baseline_slots=2)
        self.assertEqual(result['assessment'], 'Blocked', result)

    def test_baseline_rejects_missing_readback_and_finished_observer(self):
        (self.root / 'record-2.json').unlink()
        output = io.StringIO()
        archive(self.root, 'case', output, through_sequence=2)
        result = evaluate(self.contract, lines([self.start, *self.samples]),
                          output.getvalue().encode(), baseline_slots=2)
        self.assertEqual(result['assessment'], 'Failed', result)
        (self.root / 'record-2.json').write_bytes(canonical(record_for('case', 2)) + b'\n')
        output = io.StringIO()
        archive(self.root, 'case', output, through_sequence=2)
        result = evaluate(self.contract, lines([self.start, *self.samples, self.finish]),
                          output.getvalue().encode(), baseline_slots=2)
        self.assertEqual(result['assessment'], 'Blocked', result)

    def test_prefix_archive_ignores_later_sequence_creation_during_capture(self):
        root = self.root
        class ConcurrentOutput(io.StringIO):
            def write(self, text):
                if '"kind":"file"' in text:
                    (root / 'record-99.json').write_bytes(canonical(record_for('case', 99)) + b'\n')
                return super().write(text)
        output = ConcurrentOutput()
        self.assertEqual(archive(root, 'case', output, through_sequence=2), 0)
        captured = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertTrue(captured[-1]['complete'])
        self.assertEqual(captured[-1]['files'], 2)
        self.assertNotIn('record-99.json', [f.get('name') for f in captured])

    def test_symlink_is_not_followed_and_archive_fails_closed(self):
        (self.root / 'record-2.json').unlink()
        (self.root / 'record-2.json').symlink_to('/etc/hosts')
        captured = self.capture()
        self.assertIn(b'archive_error', captured)
        self.assertNotIn(Path('/etc/hosts').read_bytes(), captured)
        self.assertEqual(self.result(captured=captured)['assessment'], 'Blocked')


if __name__ == '__main__':
    unittest.main()
