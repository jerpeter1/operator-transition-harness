import copy
import unittest

from lvms_node_admission import render
from render_lvms_fixture import ADMISSION_LABEL


class NodeAdmissionPreviewTests(unittest.TestCase):
    def setUp(self):
        self.node = {'apiVersion': 'v1', 'kind': 'Node', 'metadata': {
            'name': 'master-1', 'uid': 'new-node-uid', 'resourceVersion': '123',
            'labels': {'kubernetes.io/hostname': 'master-1', 'unrelated': 'preserved'}}}

    def test_patch_preserves_labels_and_tests_exact_api_identity(self):
        original = copy.deepcopy(self.node)
        result = render(self.node, 'lvms-full-20261116', 'master-1')
        self.assertFalse(result['applied'])
        self.assertEqual(self.node, original)
        patch = result['patch']
        self.assertEqual([p['op'] for p in patch], ['test', 'test', 'test', 'add'])
        self.assertEqual(patch[0]['value'], 'new-node-uid')
        self.assertEqual(patch[1]['value'], '123')
        self.assertEqual(patch[2]['value'], original['metadata']['labels'])
        self.assertEqual(patch[3]['path'], '/metadata/labels/operator-lab~1lvms-data-admitted')
        self.assertEqual(patch[3]['value'], 'lvms-full-20261116')

    def test_other_node_or_conflicting_hostname_label_is_rejected(self):
        with self.assertRaises(ValueError):
            render(self.node, 'lvms-full-20261116', 'master-2')
        self.node['metadata']['labels']['kubernetes.io/hostname'] = 'master-0'
        with self.assertRaises(ValueError):
            render(self.node, 'lvms-full-20261116', 'master-1')

    def test_existing_admission_is_never_overwritten_or_silently_reused(self):
        for value in ('old-run', 'lvms-full-20261116'):
            self.node['metadata']['labels'][ADMISSION_LABEL] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                render(self.node, 'lvms-full-20261116', 'master-1')

    def test_missing_api_identity_and_unsafe_run_are_rejected(self):
        for key in ('uid', 'resourceVersion'):
            node = copy.deepcopy(self.node)
            node['metadata'][key] = ''
            with self.subTest(key=key), self.assertRaises(ValueError):
                render(node, 'lvms-full-20261116', 'master-1')
        for run in ('../old', 'invalid-', 'a' * 64):
            with self.subTest(run=run), self.assertRaises(ValueError):
                render(self.node, run, 'master-1')


if __name__ == '__main__':
    unittest.main()
