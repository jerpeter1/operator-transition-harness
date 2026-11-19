"""Focused pure checks for the Window04 cleanup coordinator's reader gate."""
import importlib.util
import copy
from pathlib import Path
import unittest


SOURCE = Path(__file__).resolve().parent / 'lvms-policy-run-20261116/cleanup-coordinator4.py'
EVIDENCE = Path(__file__).resolve().parents[3] / 'lab/private/lvms-full-20261116-policy1/closed-window03-evidence'
SPEC = importlib.util.spec_from_file_location('cleanup_coordinator4_tested', SOURCE)
coordinator = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(coordinator)


def fixture():
    container = {'name': 'reader', 'image': 'registry.example/reader@sha256:' + 'a' * 64,
                 'volumeMounts': [{'name': 'data', 'mountPath': '/data', 'readOnly': True}]}
    volume = {'name': 'data', 'persistentVolumeClaim': {'claimName': 'probe-run-p1'}}
    expected = {'spec': {'nodeSelector': {'kubernetes.io/hostname': 'master-1'},
                         'containers': [copy.deepcopy(container)], 'volumes': [copy.deepcopy(volume)]}}
    actual = {'metadata': {'name': 'reader-run-p1-cleanup04', 'namespace': 'operator-lab-lvms',
                           'uid': 'uid-actual-reader'},
              'spec': {'nodeName': 'master-1', 'nodeSelector': {'kubernetes.io/hostname': 'master-1'},
                       'automountServiceAccountToken': False, 'containers': [copy.deepcopy(container)],
                       'volumes': [copy.deepcopy(volume)]},
              'status': {'phase': 'Running', 'conditions': [{'type': 'Ready', 'status': 'True'}],
                         'containerStatuses': [{'name': 'reader', 'ready': True,
                                               'imageID': 'registry.example/reader@sha256:' + 'a' * 64}]}}
    return expected, actual


class CleanupCoordinatorReaderGateTests(unittest.TestCase):
    def test_actual_ready_pod_shape_matches_server_preview(self):
        expected, actual = fixture()
        self.assertTrue(coordinator.ready_reader_matches(actual, expected))

    def test_not_ready_pod_is_rejected(self):
        expected, actual = fixture()
        actual['status']['conditions'][0]['status'] = 'False'
        self.assertFalse(coordinator.ready_reader_matches(actual, expected))

    def test_wrong_node_or_mutated_volume_spec_is_rejected(self):
        expected, actual = fixture()
        actual['spec']['nodeName'] = 'master-2'
        self.assertFalse(coordinator.ready_reader_matches(actual, expected))
        expected, actual = fixture()
        actual['spec']['volumes'][0]['persistentVolumeClaim']['claimName'] = 'other-pvc'
        self.assertFalse(coordinator.ready_reader_matches(actual, expected))

    def test_running_pod_without_actual_image_identity_is_rejected(self):
        expected, actual = fixture()
        actual['status']['containerStatuses'][0]['imageID'] = ''
        self.assertFalse(coordinator.ready_reader_matches(actual, expected))

    def test_restored_ready_fields_match_actual_window03_cluster_shape(self):
        raw_path = EVIDENCE / 'lvms03-case-raw-20261117T025309111219Z.json'
        raw = __import__('json').loads(raw_path.read_bytes())
        self.assertTrue(coordinator.healthy_restored_cluster(raw['cluster_before']))
        self.assertFalse(coordinator.healthy_restored_cluster(raw['cluster_after']))


if __name__ == '__main__':
    unittest.main()
