import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location('probe_http_fixed', Path(__file__).with_name('probe-http.py'))
PROBE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROBE)


class FixedCadenceProbeTests(unittest.TestCase):
    def setUp(self):
        self.digest = hashlib.sha256(b'pinned-workload').hexdigest()

    def slow_success(self, delay):
        digest = self.digest

        def sample(*args, **kwargs):
            started = PROBE.utc_now()
            before = time.monotonic()
            time.sleep(delay)
            return {'type': 'sample', 'started_utc': started, 'finished_utc': PROBE.utc_now(),
                    'elapsed_seconds': time.monotonic() - before, 'http_status': 200,
                    'body_sha256': digest, 'ok': True, 'error': None}
        return sample

    def test_fixed_cadence_covers_slots_with_slow_successful_requests(self):
        with tempfile.TemporaryDirectory() as tmp:
            legacy_path = Path(tmp) / 'legacy.jsonl'
            fixed_path = Path(tmp) / 'fixed.jsonl'
            with patch.object(PROBE, 'sample', side_effect=self.slow_success(.16)):
                legacy = PROBE.run('http://example.test/ok', legacy_path, .9, .15, .5,
                                   expected_sha256=self.digest)
                fixed = PROBE.run_fixed('http://example.test/ok', fixed_path, .9, .15, .5,
                                        expected_sha256=self.digest, max_in_flight=2)
            self.assertGreater(legacy['missed_schedule_slots'], 0)
            self.assertEqual(fixed['model'], 'fixed-cadence-bounded')
            self.assertEqual(fixed['considered_slots'], 6)
            self.assertEqual(fixed['missed_slot_indices'], [])
            rows = [json.loads(line) for line in fixed_path.read_text().splitlines()]
            samples = rows[1:-1]
            self.assertEqual([row['scheduled_slot'] for row in samples], list(range(6)))
            self.assertTrue(all(row['ok'] for row in samples))
            self.assertTrue(all(row['elapsed_seconds'] > .15 for row in samples))

    def test_overload_records_unknown_slots_without_catchup_samples(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'fixed.jsonl'
            with patch.object(PROBE, 'sample', side_effect=self.slow_success(.09)):
                result = PROBE.run_fixed('http://example.test/ok', path, .18, .03, .5,
                                         expected_sha256=self.digest, max_in_flight=1)
            rows = [json.loads(line) for line in path.read_text().splitlines()]
            samples = rows[1:-1]
            self.assertEqual(result['considered_slots'], 6)
            self.assertGreater(result['missed_schedule_slots'], 0)
            self.assertEqual(result['missed_slot_indices'], sorted(set(result['missed_slot_indices'])))
            self.assertEqual([row['scheduled_slot'] for row in samples],
                             sorted(row['scheduled_slot'] for row in samples))
            self.assertTrue(set(result['missed_slot_indices']).isdisjoint(row['scheduled_slot'] for row in samples))
            self.assertEqual(result['samples'] + result['missed_schedule_slots'], result['considered_slots'])

    def test_fast_natural_run_waits_through_requested_duration(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'fast.jsonl'
            started = time.monotonic()
            with patch.object(PROBE, 'sample', side_effect=self.slow_success(0)):
                result = PROBE.run_fixed('http://example.test/ok', path, .12, .04, .5,
                                         expected_sha256=self.digest, max_in_flight=2)
            elapsed = time.monotonic() - started
            self.assertGreaterEqual(elapsed, .12)
            self.assertEqual(result['considered_slots'], 3)
            self.assertFalse(result['interrupted'])

    def test_concurrency_limit_above_64_fails_before_output_creation(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'invalid.jsonl'
            with self.assertRaisesRegex(ValueError, 'between 1 and 64'):
                PROBE.run_fixed('http://example.test/ok', path, .1, .05, .5,
                                expected_sha256=self.digest, max_in_flight=65)
            self.assertFalse(path.exists())

    def test_interrupt_during_final_deadline_wait_is_recorded(self):
        real_sleep = time.sleep
        calls = 0

        def interrupt_final_wait(delay):
            nonlocal calls
            if delay > .01:
                calls += 1
                if calls == 3:
                    raise KeyboardInterrupt
            real_sleep(delay)

        def instant_success(*args, **kwargs):
            now = PROBE.utc_now()
            return {'type': 'sample', 'started_utc': now, 'finished_utc': now,
                    'elapsed_seconds': 0.0, 'http_status': 200,
                    'body_sha256': self.digest, 'ok': True, 'error': None}

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'interrupt.jsonl'
            with patch.object(PROBE, 'sample', side_effect=instant_success), \
                    patch.object(PROBE.time, 'sleep', side_effect=interrupt_final_wait):
                result = PROBE.run_fixed('http://example.test/ok', path, .12, .04, .5,
                                         expected_sha256=self.digest, max_in_flight=2)
            self.assertTrue(result['interrupted'])
            self.assertFalse(result['observation_complete'])
            self.assertEqual(result['considered_slots'], 3)


if __name__ == '__main__':
    unittest.main()
