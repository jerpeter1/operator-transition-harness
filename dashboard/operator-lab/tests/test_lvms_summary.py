import copy
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]

def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

lvms_summary = load_module('lvms_summary', ROOT / 'lvms_summary.py')
auto_update = load_module('auto_update_lvms_test', ROOT / 'auto_update.py')
monitor = load_module('monitor_lvms_test', ROOT / 'monitor.py')


def valid_summary():
    return {
        'schema': 'lvms-dashboard-v1',
        'run': 'lvms-full-20261116-policy1',
        'source_pr': 'https://github.com/jerpeter1/operator-transition-harness/pull/4',
        'observed_at': '2026-11-16T23:51:18.165599Z',
        'stage': 'Original IO observation in progress; final case verdict pending',
        'next': 'Wait for natural completion and the independent full read-only archive, then finish the added-node and missing-path cases.',
        'timing_verdict': 'Not graded',
        'io_observation': {
            'requested_seconds': 10800, 'observed_seconds': 5410,
            'samples': 5410, 'successful_samples': 5410, 'failed_samples': 0,
            'missed_slots': 0, 'natural_completion': False, 'full_ro_archive': False,
        },
        'ha_health': {'expected_nodes': 3, 'ready_nodes': 3,
                      'expected_voters': 3, 'healthy_voters': 3},
        'cases': {
            '01': {'status': 'In progress', 'proof': {
                'full_natural_10800': False, 'full_ro_archive': False, 'same_volume': False,
                'ha': False, 'disk_identity': False}},
            '02': {'status': 'Not run', 'proof': {
                'added_node_1_probe': False, 'added_node_2_probe': False, 'unique_volume_handles': False}},
            '03': {'status': 'Not run', 'proof': {
                'missing_path_failure': False, 'no_unintended_disk': False, 'cleanup_restored': False}},
        },
        'resource_coverage': {'coverage': 'Partial', 'gap_seconds': 5409.372585,
                              'note': 'Continuous resource sampling began after a documented startup gap.',
                              'user_gap_accepted': False},
        'operator_goal_complete': False,
        # Deliberately ignored. Raw data must never cross the allowlist.
        'raw_capture': 'PRIVATE-SHOULD-NOT-ESCAPE',
    }


class LvmsSummaryTests(unittest.TestCase):
    def test_allowlists_sanitized_summary_and_preserves_partial_coverage(self):
        clean = lvms_summary.validate_summary(valid_summary())
        self.assertEqual(clean['cases']['01']['status'], 'In progress')
        self.assertEqual(clean['resource_coverage']['gap_seconds'], 5409.372585)
        self.assertEqual(clean['timing_verdict'], 'Not graded')
        self.assertNotIn('raw_capture', clean)
        self.assertNotIn('PRIVATE-SHOULD-NOT-ESCAPE', json.dumps(clean))

    def test_observed_case_requires_concrete_proof(self):
        source = valid_summary()
        source['cases']['02']['status'] = 'Observed'
        source['cases']['02']['proof']['added_node_2_probe'] = False
        with self.assertRaisesRegex(ValueError, 'concrete proof'):
            lvms_summary.validate_summary(source)

    def test_operator_goal_inflation_and_unaccepted_gap_are_rejected(self):
        source = valid_summary()
        source['operator_goal_complete'] = True
        with self.assertRaisesRegex(ValueError, 'goal completion exceeds'):
            lvms_summary.validate_summary(source)

    def test_goal_can_complete_after_all_cases_and_explicit_gap_acceptance(self):
        source = valid_summary()
        for case in source['cases'].values():
            case['status'] = 'Observed'
            case['proof'] = {key: True for key in case['proof']}
        source['io_observation'].update(observed_seconds=10800, samples=10798,
                                       successful_samples=10797, failed_samples=1,
                                       missed_slots=2, natural_completion=True, full_ro_archive=True)
        source['resource_coverage']['user_gap_accepted'] = True
        source['operator_goal_complete'] = True
        clean = lvms_summary.validate_summary(source)
        self.assertTrue(clean['operator_goal_complete'])
        self.assertTrue(clean['resource_coverage']['user_gap_accepted'])
        self.assertEqual(clean['io_observation']['failed_samples'], 1)
        self.assertEqual(clean['io_observation']['missed_slots'], 2)
        source = valid_summary()
        for case in source['cases'].values():
            case['status'] = 'Observed'
            case['proof'] = {key: True for key in case['proof']}
        source['io_observation'].update(observed_seconds=10800, samples=10798,
                                       successful_samples=10797, failed_samples=1,
                                       missed_slots=2, natural_completion=True, full_ro_archive=True)
        source['operator_goal_complete'] = True
        with self.assertRaisesRegex(ValueError, 'goal completion exceeds'):
            lvms_summary.validate_summary(source)

    def test_natural_window_and_case_precedence_gates(self):
        source = valid_summary()
        source['io_observation'].update(observed_seconds=10800, samples=10797,
                                        successful_samples=10796, failed_samples=1,
                                        missed_slots=2, natural_completion=True, full_ro_archive=True)
        with self.assertRaisesRegex(ValueError, 'all 10,800 scheduled slots'):
            lvms_summary.validate_summary(source)
        source = valid_summary()
        source['io_observation'].update(observed_seconds=10800, samples=10798,
                                        successful_samples=10797, failed_samples=1,
                                        missed_slots=2, natural_completion=True, full_ro_archive=True)
        for case in source['cases'].values():
            case['proof'] = {key: True for key in case['proof']}
        source['cases']['02']['status'] = 'Observed'
        with self.assertRaisesRegex(ValueError, 'before LVMS-01'):
            lvms_summary.validate_summary(source)
        source['cases']['01']['status'] = 'Observed'
        source['cases']['02']['status'] = 'Not run'
        source['cases']['03']['status'] = 'Observed'
        with self.assertRaisesRegex(ValueError, 'before LVMS-02'):
            lvms_summary.validate_summary(source)
        source['cases']['03']['status'] = 'Not run'
        source['ha_health']['ready_nodes'] = 2
        source['cases']['02']['status'] = 'Observed'
        with self.assertRaisesRegex(ValueError, 'three-node HA health gate'):
            lvms_summary.validate_summary(source)

    def test_fixed_run_timing_and_private_text_constraints(self):
        for field, value in [('run', 'other-run'), ('timing_verdict', 'Passed')]:
            source = valid_summary()
            source[field] = value
            with self.assertRaises(ValueError):
                lvms_summary.validate_summary(source)
        source = valid_summary()
        source['resource_coverage']['note'] = 'Node address 192.168.1.2'
        with self.assertRaisesRegex(ValueError, 'sanitized resource note'):
            lvms_summary.validate_summary(source)

    def test_auto_update_retains_prior_record_and_marks_invalid_section(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'lab').mkdir()
            (root / 'lab/lvms-dashboard.json').write_text('{"schema":"wrong"}')
            prior = lvms_summary.validate_summary(valid_summary())
            previous = {'lvms': prior, 'automatic': {'observations': {}}}
            base = json.loads((ROOT / 'dist/status.json').read_text())
            aws_responses = [
                {'Stacks': [{'Outputs': [{'OutputKey': 'InstanceId', 'OutputValue': 'fake'}]}]},
                {'Reservations': [{'Instances': [{'State': {'Name': 'running'}}]}]},
            ]
            with patch.object(auto_update.monitor, 'aws', side_effect=aws_responses):
                result = auto_update.collect(base, root / 'private-run', previous, project_root=root)
            self.assertEqual(result['lvms']['observed_at'], prior['observed_at'])
            self.assertTrue(result['lvms_unavailable'])
            self.assertIn('lvms', result['automatic']['invalid_sections'])
            self.assertEqual(result['transitions']['total'], 15)
            self.assertEqual(result['transitions']['completed'], 0)
            self.assertNotIn('case_stages', result.get('lvms', {}))

    def test_missing_input_keeps_prior_record_and_valid_input_changes_only_lvms(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'lab').mkdir()
            prior = lvms_summary.validate_summary(valid_summary())
            previous = {'lvms': prior, 'automatic': {'observations': {}}}
            base = json.loads((ROOT / 'dist/status.json').read_text())
            gitops_active = {'run': 'gitops-full-20261116', 'case_stages': {
                'gitops_01_terminal': {'status': 'Passed'},
                'gitops_02_freshness_v2': {'status': 'Observed'},
                'gitops_03': {'status': 'Observed'},
            }}
            base['active_attempt'] = copy.deepcopy(gitops_active)
            with patch.object(auto_update.monitor, 'aws', side_effect=RuntimeError('mock')):
                retained = auto_update.collect(base, root / 'private-run', previous, project_root=root)
            self.assertEqual(retained['lvms'], prior)
            self.assertFalse(retained['lvms_unavailable'])

            source = valid_summary()
            (root / 'lab/lvms-dashboard.json').write_text(json.dumps(source))
            responses = [
                {'Stacks': [{'Outputs': [{'OutputKey': 'InstanceId', 'OutputValue': 'fake'}]}]},
                {'Reservations': [{'Instances': [{'State': {'Name': 'running'}}]}]},
            ]
            with patch.object(auto_update.monitor, 'aws', side_effect=responses):
                updated = auto_update.collect(base, root / 'private-run', previous, project_root=root)
            self.assertEqual(updated['lvms']['run'], 'lvms-full-20261116-policy1')
            self.assertEqual(updated['transitions'], base['transitions'])
            self.assertEqual(updated['active_attempt'], gitops_active)
            self.assertEqual(updated['automatic']['invalid_sections'], [])


    def test_missing_receipts_are_unverifiable_even_with_exploratory_completion(self):
        result = lvms_summary.validate_summary(valid_summary())
        self.assertEqual(result['evidence_completeness']['qualification_reproducibility'], 'UNVERIFIABLE')
        self.assertIn('exploratory', result['completion_scope'])
        source = valid_summary()
        source['evidence_completeness'] = dict(result['evidence_completeness'], qualification_reproducibility='Passed')
        with self.assertRaises(ValueError):
            lvms_summary.validate_summary(source)


if __name__ == '__main__':
    unittest.main()
