import copy
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location('auto_update', ROOT / 'auto_update.py')
auto_update = importlib.util.module_from_spec(spec)
spec.loader.exec_module(auto_update)


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def valid_evidence():
    return {
        'topology-completion-verified.json': {
            'status': 'Observed within original convergence deadline',
            'confirmed_utc': '2026-11-12T13:46:42Z',
            'converged_utc': '2026-11-12T14:07:41Z',
            'verified_utc': '2026-11-12T14:13:05Z',
            'elapsed_seconds': 1259.0,
            'within_original_1800_second_limit': True,
            'interventions_during_topology': [],
            'full_GITOPS_01_status': 'Not established across interrupted earlier provisioning',
            'cco_completion': {
                'verified': True,
                'controlPlaneTopology': {'spec': 'HighlyAvailable', 'status': 'HighlyAvailable'},
                'infrastructureTopology': {'spec': 'HighlyAvailable', 'status': 'HighlyAvailable'},
                'configOperatorConfig': {
                    'TopologyTransitionControllerUpgradeable': {
                        'status': 'True', 'reason': 'TopologyTransitionComplete'},
                    'TopologyTransitionControllerProgressing': {
                        'status': 'False', 'reason': 'TopologyTransitionComplete'},
                },
            },
            'raw_snapshot': {'secret': 'must not escape'},
        },
        'gitops-02-result.json': {
            'case': 'GITOPS-02', 'status': 'Observed', 'outcome': 'AutomatedDriftRestored',
            'blockers': [], 'deadline_pass_claimed': False, 'outage_sla_claimed': False,
            'drift_observed_utc': '2026-11-12T14:15:44Z',
            'restored_utc': '2026-11-12T14:15:52Z', 'restoration_elapsed_seconds': 8.0,
            'raw_capture': 'must not escape',
        },
        'http-current-summary.json': {
            'samples': 12, 'successful_samples': 9, 'failed_samples': 3,
            'missing_slots_through_last_sample': 1,
            'availability': 'Not graded; failures and missed slots retained',
            'started_utc': '2026-11-12T12:55:43Z',
            'last_sample_finished_utc': '2026-11-12T14:15:00Z',
            'observed_utc': '2026-11-12T14:15:01Z',
            'planned_window_complete': False,
            'raw_status_body': 'must not escape',
        },
    }


class AutoUpdateEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.run = Path(self.temp.name)
        for name, value in valid_evidence().items():
            write_json(self.run / name, value)

    def tearDown(self):
        self.temp.cleanup()

    def test_allowlist_summarizes_evidence_and_strips_raw_fields(self):
        observed, errors = auto_update.evidence(self.run)
        self.assertEqual(errors, [])
        self.assertEqual(observed['topology']['elapsed_seconds'], 1259.0)
        self.assertEqual(observed['drift']['elapsed_seconds'], 8.0)
        self.assertEqual(observed['http']['samples'], 12)
        self.assertEqual(observed['http']['successful_samples'], 9)
        payload = json.dumps(observed)
        for private_value in ('must not escape', 'raw_snapshot', 'raw_capture', 'raw_status_body'):
            self.assertNotIn(private_value, payload)

    def test_allowlist_rejects_contradictory_http_sum_and_topology_deadline(self):
        originals = valid_evidence()
        bad_http = copy.deepcopy(originals['http-current-summary.json'])
        bad_http['successful_samples'] += 1
        bad_topology = copy.deepcopy(originals['topology-completion-verified.json'])
        bad_topology['within_original_1800_second_limit'] = False
        for name, candidate, section in (
            ('http-current-summary.json', bad_http, 'http'),
            ('topology-completion-verified.json', bad_topology, 'topology'),
        ):
            with self.subTest(section=section):
                write_json(self.run / name, candidate)
                observed, errors = auto_update.evidence(self.run)
                self.assertIn(section, errors)
                self.assertNotIn(section, observed)
                write_json(self.run / name, originals[name])

    def test_collect_retains_dated_prior_section_on_invalid_receipt_and_mocks_aws(self):
        bad = copy.deepcopy(valid_evidence()['topology-completion-verified.json'])
        bad['elapsed_seconds'] = 1
        write_json(self.run / 'topology-completion-verified.json', bad)
        dated = {'observed_at': '2026-11-12T13:50:00Z', 'elapsed_seconds': 1200.0}
        previous = {'automatic': {'observations': {'topology': dated}}}
        base = json.loads((ROOT / 'dist/status.json').read_text())
        aws_responses = [
            {'Stacks': [{'Outputs': [{'OutputKey': 'InstanceId', 'OutputValue': 'test-instance'}]}]},
            {'Reservations': [{'Instances': [{'State': {'Name': 'stopped'}}]}]},
        ]
        with patch.object(auto_update.monitor, 'aws', side_effect=aws_responses) as aws:
            result = auto_update.collect(base, self.run, previous)
        self.assertEqual(result['automatic']['observations']['topology'], dated)
        self.assertEqual(result['automatic']['invalid_sections'], ['topology'])
        self.assertEqual(result['host']['state'], 'stopped')
        self.assertEqual(aws.call_count, 2)


if __name__ == '__main__':
    unittest.main()
