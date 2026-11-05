import contextlib
from datetime import datetime, timedelta
import hashlib
import importlib.util
import io
import json
import math
from pathlib import Path
import tempfile
import unittest

SPEC = importlib.util.spec_from_file_location('check_http_observation', Path(__file__).with_name('check-http-observation.py'))
CHECK = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CHECK)

BODY_HASH = hashlib.sha256(b'pinned-workload').hexdigest()
TIMESTAMP = '2026-11-05T12:00:00+00:00'


def timestamp(seconds):
    start = datetime.fromisoformat(TIMESTAMP)
    return (start + timedelta(seconds=seconds)).isoformat()


def evidence(duration=3, interval=1):
    count = math.ceil(duration / interval)
    rows = [{
        'type': 'start', 'started_utc': TIMESTAMP, 'duration_seconds': duration,
        'interval_seconds': interval, 'timeout_seconds': 1, 'expected_status': 200,
        'expected_body_sha256': BODY_HASH,
    }]
    for sequence in range(count):
        offset = sequence * interval
        rows.append({
            'type': 'sample', 'sequence': sequence,
            'started_utc': timestamp(offset + 0.001),
            'finished_utc': timestamp(offset + 0.011),
            'start_offset_seconds': offset, 'elapsed_seconds': 0.01,
            'http_status': 200, 'body_sha256': BODY_HASH,
            'ok': True, 'error': None,
        })
    rows.append({
        'type': 'summary', 'finished_utc': timestamp(duration + 0.001), 'interrupted': False,
        'observation_complete': True, 'samples': count,
        'successful_samples': count, 'failed_samples': 0,
        'missed_schedule_slots': 0,
    })
    return rows


def check(rows, duration=3, interval=1):
    return CHECK.evaluate((json.dumps(row) for row in rows), duration, interval, BODY_HASH)


class HttpObservationCheckerTests(unittest.TestCase):
    def test_nominal_complete_observation_passes(self):
        result = check(evidence())
        self.assertEqual(result['verdict'], 'pass')
        self.assertEqual(result['expected_samples'], 3)
        self.assertIn('unsampled periods are unknown availability', result['scope'])
        self.assertIn('not a continuous-availability or SLA claim', result['scope'])

    def test_failed_request_fails_even_with_complete_summary(self):
        rows = evidence()
        rows[2]['ok'] = False
        rows[2]['http_status'] = None
        rows[2]['body_sha256'] = None
        rows[2]['error'] = 'request_failed'
        rows[-1]['successful_samples'] = 2
        rows[-1]['failed_samples'] = 1
        result = check(rows)
        self.assertEqual(result['verdict'], 'fail')
        self.assertTrue(any('did not succeed' in reason for reason in result['reasons']))

    def test_interrupted_or_timeout_incomplete_observation_fails(self):
        rows = evidence()
        rows.pop(-2)
        rows[-1]['interrupted'] = True
        rows[-1]['observation_complete'] = False
        rows[-1]['samples'] = 2
        rows[-1]['successful_samples'] = 2
        result = check(rows)
        self.assertEqual(result['verdict'], 'fail')
        self.assertTrue(any('expected 3 samples' in reason for reason in result['reasons']))
        self.assertTrue(any('interrupted' in reason for reason in result['reasons']))

    def test_missing_slot_duplicate_records_and_wrong_settings_fail(self):
        rows = evidence()
        rows[2]['start_offset_seconds'] = 0.5
        rows[3]['sequence'] = 1
        rows[0]['interval_seconds'] = 2
        result = check(rows)
        self.assertEqual(result['verdict'], 'fail')
        self.assertTrue(any('interval does not match' in reason for reason in result['reasons']))
        self.assertTrue(any('outside its scheduled interval' in reason for reason in result['reasons']))

    def test_out_of_order_sample_timestamps_fail(self):
        rows = evidence()
        rows[2]['started_utc'] = timestamp(0.005)
        rows[2]['finished_utc'] = timestamp(0.010)
        result = check(rows)
        self.assertEqual(result['verdict'], 'fail')
        self.assertTrue(any('before the preceding sample finishes' in reason for reason in result['reasons']))

    def test_summary_must_cover_requested_wall_time_and_timestamps_need_timezone(self):
        rows = evidence()
        rows[-1]['finished_utc'] = timestamp(2.9)
        result = check(rows)
        self.assertEqual(result['verdict'], 'fail')
        self.assertTrue(any('before the requested observation duration' in reason for reason in result['reasons']))
        rows = evidence()
        rows[0]['started_utc'] = '2026-11-05T12:00:00'
        self.assertEqual(check(rows)['verdict'], 'fail')

    def test_truncated_duplicate_and_malformed_evidence_fail(self):
        rows = evidence()
        self.assertEqual(check(rows[:-1])['verdict'], 'fail')
        duplicate = evidence()
        duplicate.insert(-1, dict(duplicate[0]))
        self.assertEqual(check(duplicate)['verdict'], 'fail')
        result = CHECK.evaluate(['{broken'], 3, 1, BODY_HASH)
        self.assertEqual(result['verdict'], 'fail')

    def test_cli_returns_nonzero_for_failed_evidence_and_zero_for_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'probe.jsonl'
            path.write_text('\n'.join(json.dumps(row) for row in evidence()) + '\n', encoding='utf-8')
            output = io.StringIO()
            args = ['--input', str(path), '--duration', '3', '--interval', '1', '--expected-sha256', BODY_HASH]
            with contextlib.redirect_stdout(output):
                self.assertEqual(CHECK.main(args), 0)
            self.assertEqual(json.loads(output.getvalue())['verdict'], 'pass')
            path.write_text('{broken\n', encoding='utf-8')
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(CHECK.main(args), 1)


if __name__ == '__main__':
    unittest.main()
