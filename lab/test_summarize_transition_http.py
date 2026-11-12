import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location('transition_http', ROOT / 'summarize-transition-http.py')
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
CONTRACT = json.loads((ROOT / 'gitops-01-contract.json').read_text())


def probe():
    rows = [{'type': 'start', 'started_utc': '2026-11-05T16:00:00Z', 'duration_seconds': 3,
             'interval_seconds': 1, 'timeout_seconds': 5, 'expected_status': 200,
             'expected_body_sha256': CONTRACT['expected_body_sha256']}]
    for n in range(3):
        rows.append({'type': 'sample', 'sequence': n, 'start_offset_seconds': n,
                     'elapsed_seconds': 0.1, 'started_utc': f'2026-11-05T16:00:0{n}Z',
                     'finished_utc': f'2026-11-05T16:00:0{n}.100Z',
                     'http_status': 200, 'body_sha256': CONTRACT['expected_body_sha256'], 'ok': True, 'error': None})
    rows.append({'type': 'summary', 'samples': 3, 'failed_samples': 0, 'successful_samples': 3,
                 'missed_schedule_slots': 0, 'interrupted': False, 'observation_complete': True,
                 'finished_utc': '2026-11-05T16:00:03Z'})
    return rows


def fixed_probe():
    begin = '2026-11-05T16:00:00Z'
    rows = [{'type': 'start', 'model': 'fixed-cadence-bounded', 'started_utc': begin,
             'duration_seconds': 3, 'interval_seconds': 1, 'timeout_seconds': 5,
             'max_in_flight': 2, 'expected_status': 200,
             'expected_body_sha256': CONTRACT['expected_body_sha256']}]
    for sequence, (offset, elapsed) in enumerate(((0.1, 1.4), (1.1, 1.3), (2.1, 0.1))):
        started = f'2026-11-05T16:00:0{int(offset)}.{int((offset % 1) * 1000):03d}Z'
        finish_seconds = offset + elapsed
        finished = f'2026-11-05T16:00:0{int(finish_seconds)}.{int((finish_seconds % 1) * 1000):03d}Z'
        rows.append({'type': 'sample', 'sequence': sequence, 'scheduled_slot': sequence,
                     'start_offset_seconds': offset, 'elapsed_seconds': elapsed,
                     'started_utc': started, 'finished_utc': finished,
                     'http_status': 200, 'body_sha256': CONTRACT['expected_body_sha256'],
                     'ok': True, 'error': None})
    rows.append({'type': 'summary', 'model': 'fixed-cadence-bounded', 'max_in_flight': 2,
                 'considered_slots': 3, 'missed_slot_indices': [], 'samples': 3,
                 'failed_samples': 0, 'successful_samples': 3, 'missed_schedule_slots': 0,
                 'interrupted': False, 'observation_complete': True,
                 'finished_utc': '2026-11-05T16:00:03Z'})
    return rows


class ExploratoryProbeTests(unittest.TestCase):
    def evaluate(self, rows):
        return MODULE.summarize(rows, CONTRACT, '2026-11-05T16:00:00Z', '2026-11-05T16:00:03Z')

    def test_complete_samples_do_not_pass_transition_or_availability(self):
        result = self.evaluate(probe())
        self.assertEqual(result['coverage'], 'Complete sampled window')
        self.assertEqual(result['availability_verdict'], 'Not graded')
        self.assertEqual(result['transition_verdict'], 'Not evaluated by this tool')

    def test_timeout_and_content_failure_measured_without_sla_failure(self):
        rows = probe()
        rows[1].update(ok=False, http_status=None, body_sha256=None, error='request_failed')
        rows[2].update(ok=False, body_sha256='0' * 64, error='body_sha256_mismatch')
        rows[-1].update(failed_samples=2, successful_samples=1)
        result = self.evaluate(rows)
        self.assertEqual(result['failed_requests'], 2)
        self.assertEqual(result['content_mismatches'], 1)
        self.assertEqual(result['failure_sample_windows'][0]['samples'], 2)
        self.assertEqual(result['availability_verdict'], 'Not graded')

    def test_skipped_slot_is_unknown(self):
        rows = probe()
        del rows[2]
        rows[2]['sequence'] = 1
        rows[-1].update(samples=2, successful_samples=2, missed_schedule_slots=1)
        result = self.evaluate(rows)
        self.assertEqual(result['missing_scheduled_samples'], 1)
        self.assertEqual(result['coverage'], 'Incomplete')

    def test_truncated_and_contradictory_evidence_refused(self):
        with self.assertRaises(ValueError):
            self.evaluate(probe()[:-1])
        rows = probe()
        rows[1]['body_sha256'] = '0' * 64
        with self.assertRaises(ValueError):
            self.evaluate(rows)

    def test_probe_must_span_first_mutation_to_convergence(self):
        result = MODULE.summarize(probe(), CONTRACT, '2026-11-05T15:59:59Z', '2026-11-05T16:00:04Z')
        self.assertEqual(result['coverage'], 'Incomplete')

    def test_fixed_cadence_accepts_chronological_overlap_within_bound(self):
        result = MODULE.summarize(fixed_probe(), CONTRACT,
                                  '2026-11-05T16:00:00Z', '2026-11-05T16:00:03Z')
        self.assertEqual(result['coverage'], 'Complete sampled window')

    def test_fixed_cadence_rejects_fake_bound_duplicate_wrong_or_missing_slot(self):
        cases = []
        rows = fixed_probe()
        rows[0]['max_in_flight'] = rows[-1]['max_in_flight'] = 1
        cases.append(rows)
        rows = fixed_probe()
        rows[2]['scheduled_slot'] = 0
        cases.append(rows)
        rows = fixed_probe()
        rows[2].update(start_offset_seconds=0.2, scheduled_slot=0,
                       started_utc='2026-11-05T16:00:00.200Z',
                       finished_utc='2026-11-05T16:00:01.500Z', elapsed_seconds=1.3)
        cases.append(rows)
        rows = fixed_probe()
        rows[2]['start_offset_seconds'] = 2.1
        cases.append(rows)
        rows = fixed_probe()
        rows[-1]['missed_slot_indices'] = [1]
        rows[-1]['missed_schedule_slots'] = 1
        cases.append(rows)
        rows = fixed_probe()
        rows[0]['max_in_flight'] = 1
        cases.append(rows)
        for candidate in cases:
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                self.evaluate(candidate)

    def test_fixed_interruption_only_accounts_for_considered_slots(self):
        rows = fixed_probe()
        rows[0]['duration_seconds'] = 5
        rows[-1].update(considered_slots=3, interrupted=True, observation_complete=False)
        result = MODULE.summarize(rows, CONTRACT,
                                 '2026-11-05T16:00:00Z', '2026-11-05T16:00:03Z')
        self.assertEqual(result['missing_scheduled_samples'], 2)
        self.assertEqual(result['coverage'], 'Incomplete')

    def test_legacy_sequential_model_still_rejects_overlapping_requests(self):
        rows = probe()
        rows[1]['finished_utc'] = '2026-11-05T16:00:01.500Z'
        rows[1]['elapsed_seconds'] = 1.5
        with self.assertRaisesRegex(ValueError, 'overlap'):
            self.evaluate(rows)

    def test_failed_setup_and_existing_output_preserved(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / 'result.json'
            output.write_text('preserve')
            args = [sys.executable, str(ROOT / 'summarize-transition-http.py'), '--probe', str(root / 'probe.jsonl'),
                    '--first-mutation', '2026-11-05T16:00:00Z', '--converged', '2026-11-05T16:00:03Z', '--output', str(output)]
            self.assertEqual(subprocess.run(args, capture_output=True).returncode, 2)
            (root / 'probe.jsonl').write_text('\n'.join(map(json.dumps, probe())))
            self.assertEqual(subprocess.run(args, capture_output=True).returncode, 2)
            self.assertEqual(output.read_text(), 'preserve')


if __name__ == '__main__':
    unittest.main()
