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
        self.run = Path(self.temp.name) / 'gitops-resume-20261112'
        self.run.mkdir()
        for name, value in valid_evidence().items():
            write_json(self.run / name, value)

    def tearDown(self):
        self.temp.cleanup()

    def test_allowlist_summarizes_evidence_and_strips_raw_fields(self):
        observed, errors = auto_update.evidence(self.run)
        self.assertEqual(errors, [])
        self.assertEqual({value['origin_run'] for value in observed.values()}, {self.run.name})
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
        self.assertEqual(result['automatic']['observations']['topology']['observed_at'], dated['observed_at'])
        self.assertEqual(result['automatic']['observations']['topology']['origin_run'], 'gitops-resume-20261112')
        self.assertEqual(result['automatic']['invalid_sections'], ['topology'])
        self.assertEqual(result['host']['state'], 'stopped')
        self.assertEqual(aws.call_count, 2)

    def test_collect_exposes_current_attempt_separately_and_preserves_previous_evidence_dates(self):
        previous = {'automatic': {'observations': {
            'drift': {'observed_at': '2026-11-12T14:15:52Z', 'elapsed_seconds': 8.0},
        }}}
        active = self.run / 'gitops-full-20261112'
        active.mkdir()
        write_json(active / 'prepared-inputs.json', {
            'prepared': True, 'guest_definitions_changed': False, 'addition_resources_created': False,
            'plan': {'run': 'gitops-full-20261112',
                     'fixture_model': 'Fresh OS installations on exact retained virtual hardware'},
        })
        write_json(active / 'boot-sno.json', {
            'new_sno_running': True, 'domain_uuid_bound': True, 'fresh_os_on_retained_hardware': True,
            'added_guest_definitions_unchanged': True, 'old_disks_untouched': True,
        })
        write_json(active / 'window.json', {
            'started_utc': '2026-11-12T15:00:00Z', 'deadline_utc': '2026-11-12T19:00:00Z',
        })
        observed_at = auto_update.monitor.now()
        write_json(active / 'latest-install.json', {
            'observed_utc': observed_at, 'same_process': True,
            'process_state': 'S', 'domain_state': 'running', 'serial_tail': 'must not escape',
        })
        base = json.loads((ROOT / 'dist/status.json').read_text())
        aws_responses = [
            {'Stacks': [{'Outputs': [{'OutputKey': 'InstanceId', 'OutputValue': 'test-instance'}]}]},
            {'Reservations': [{'Instances': [{'State': {'Name': 'running'}}]}]},
        ]
        with patch.object(auto_update.monitor, 'aws', side_effect=aws_responses):
            result = auto_update.collect(base, self.run, previous, active)
        self.assertEqual(result['active_attempt']['run'], 'gitops-full-20261112')
        self.assertEqual(result['active_attempt']['stage'], 'Fresh SNO installing')
        self.assertEqual(result['active_attempt']['observed_at'], observed_at)
        self.assertTrue(result['active_attempt']['added_node_provisioning_not_started'])
        self.assertEqual(result['automatic']['observations']['drift']['observed_at'], '2026-11-12T14:15:52Z')
        self.assertEqual(result['automatic']['observations']['drift']['origin_run'], 'gitops-resume-20261112')
        self.assertNotIn('must not escape', json.dumps(result))

class ReviewOwnershipTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.run = Path(self.temp.name) / 'gitops-resume-20261112'
        self.run.mkdir()
        for name, value in valid_evidence().items():
            write_json(self.run / name, value)
        self.base = json.loads((ROOT / 'dist/status.json').read_text())
        self.review = json.loads((ROOT / 'dist/review.json').read_text())
        self.assertNotIn('review', self.base)

    def tearDown(self):
        self.temp.cleanup()

    def collect_with_stopped_host(self, previous, bundled=None, server=None):
        responses = [
            {'Stacks': [{'Outputs': [{'OutputKey': 'InstanceId', 'OutputValue': 'test-instance'}]}]},
            {'Reservations': [{'Instances': [{'State': {'Name': 'stopped'}}]}]},
        ]
        with patch.object(auto_update.monitor, 'aws', side_effect=responses):
            return auto_update.collect(self.base, self.run, previous,
                                       bundled_review=bundled, server_review=server)

    def test_review_survives_two_collector_refreshes_without_timestamp_laundering(self):
        first = self.collect_with_stopped_host(None, self.review)
        second = self.collect_with_stopped_host(first, self.review)
        self.assertEqual(first['review'], self.review)
        self.assertEqual(second['review'], self.review)
        self.assertEqual(second['review']['reviewed_at'], self.review['reviewed_at'])
        self.assertEqual(second['review']['published_at'], self.review['published_at'])
        self.assertNotEqual(first['generated_at'], second['generated_at'])
        allowed = {'schema_version', 'revision', 'generated_at', 'mode', 'review',
                   'host', 'automatic', 'lvms', 'lvms_unavailable', 'active_attempt',
                   'tasks', 'jira', 'operators', 'transitions'}
        self.assertLessEqual(set(second), allowed)
        self.assertNotIn('project', second)

    def test_newer_bundled_or_server_review_wins_over_older_previous_record(self):
        newer = copy.deepcopy(self.review)
        newer['revision'] = self.review['revision'] + 1
        newer['reviewed_at'] = '2026-11-24T15:00:00Z'
        self.assertEqual(self.collect_with_stopped_host(self.review, newer)['review']['revision'], self.review['revision'] + 1)
        self.assertEqual(self.collect_with_stopped_host(self.review, self.review, newer)['review']['revision'], self.review['revision'] + 1)

    def test_rollback_retains_newer_previously_published_review(self):
        newer = copy.deepcopy(self.review)
        newer['revision'] = self.review['revision'] + 1
        newer['reviewed_at'] = '2026-11-24T15:00:00Z'
        result = self.collect_with_stopped_host({'review': newer}, self.review)
        self.assertEqual(result['review']['revision'], self.review['revision'] + 1)

    def test_fetch_effective_review_reads_and_validates_server_record(self):
        class Response:
            def read(self):
                return json.dumps(self.review).encode()
            def __enter__(self):
                return self
            def __exit__(self, *args):
                return False
        response = Response()
        response.review = self.review
        opener = type('Opener', (), {'open': lambda self, request, timeout: response})()
        config = {'url': 'https://operator-lab-progress.red-hat-ente-1378.chatgpt.site',
                  'site_token': 'test-site-token'}
        with patch.object(auto_update.urllib.request, 'build_opener', return_value=opener):
            self.assertEqual(auto_update.fetch_effective_review(config), self.review)

    def test_same_revision_content_mismatch_stops_collection(self):
        mismatched = copy.deepcopy(self.review)
        mismatched['status'] = 'tampered'
        with self.assertRaises(ValueError):
            self.collect_with_stopped_host({'review': mismatched}, self.review)



if __name__ == '__main__':
    unittest.main()
