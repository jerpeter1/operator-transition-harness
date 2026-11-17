import unittest

import lvms_negative_case_window03_v3 as frozen
import lvms03_supplemental_offline as supplemental


class SupplementalReadyOmissionTests(unittest.TestCase):
    def fixture(self, ready_marker='absent'):
        rows = [{'node': f'master-{i}', 'status': 'Ready', 'devices': [f'/dev/disk/by-id/data-{i}']}
                for i in range(3)]
        target = {'node': 'master-2', 'status': 'Failed',
                  'reason': frozen.EXPECTED_REASON + ': /dev/disk/by-id/missing'}
        cluster = {'status': {'state': 'Failed', 'conditions': [
            {'type': 'VolumeGroupsReady', 'status': 'False', 'reason': 'VGsFailed',
             'message': 'One or more VGs are failed'}],
            'deviceClassStatuses': [
                {'name': 'labvg', 'nodeStatus': rows},
                {'name': frozen.TEMP_CLASS, 'nodeStatus': [target]}]},
            'spec': {'storage': {'deviceClasses': [{'name': 'labvg'}, {'name': frozen.TEMP_CLASS}]}}}
        if ready_marker != 'absent':
            cluster['status']['ready'] = ready_marker
        projection = frozen.original_status_projection(cluster)
        return cluster, projection

    def test_absent_ready_is_allowed_and_reported_as_absent(self):
        cluster, projection = self.fixture()
        result = supplemental.supplemental_negative_status(frozen, cluster, 'master-2', projection)
        self.assertEqual(result['aggregate_ready_field'], 'Absent')
        self.assertEqual(result['aggregate_state'], 'Failed')

    def test_only_exact_boolean_false_is_allowed_when_present(self):
        cluster, projection = self.fixture(False)
        result = supplemental.supplemental_negative_status(frozen, cluster, 'master-2', projection)
        self.assertIs(result['aggregate_ready_field'], False)

    def test_null_true_string_and_zero_are_rejected(self):
        for value in (None, True, 'false', 0):
            with self.subTest(value=value):
                cluster, projection = self.fixture(value)
                with self.assertRaisesRegex(ValueError, 'aggregate LVMCluster negative state'):
                    supplemental.supplemental_negative_status(frozen, cluster, 'master-2', projection)

    def test_explicit_negative_condition_and_target_failure_remain_required(self):
        cluster, projection = self.fixture()
        cluster['status']['conditions'][0]['status'] = 'True'
        with self.assertRaisesRegex(ValueError, 'VolumeGroupsReady condition'):
            supplemental.supplemental_negative_status(frozen, cluster, 'master-2', projection)
        cluster, projection = self.fixture()
        cluster['status']['deviceClassStatuses'][1]['nodeStatus'][0]['status'] = 'Ready'
        with self.assertRaisesRegex(ValueError, 'missing-mandatory-path failure'):
            supplemental.supplemental_negative_status(frozen, cluster, 'master-2', projection)

    def test_duplicate_volume_groups_ready_conditions_are_rejected(self):
        cluster, projection = self.fixture()
        cluster['status']['conditions'].append(dict(cluster['status']['conditions'][0]))
        with self.assertRaisesRegex(ValueError, 'missing or ambiguous'):
            supplemental.supplemental_negative_status(frozen, cluster, 'master-2', projection)


if __name__ == '__main__':
    unittest.main()
