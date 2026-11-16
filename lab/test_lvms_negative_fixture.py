import copy
import unittest

from lvms_negative_fixture import (
    DEVICE_CLASS_NAME,
    MISSING_PATH,
    render,
)


def healthy_cluster():
    return {
        'apiVersion': 'lvm.topolvm.io/v1alpha1',
        'kind': 'LVMCluster',
        'metadata': {
            'name': 'operator-lab',
            'namespace': 'openshift-lvm-storage',
            'uid': 'a1b2c3d4-e5f6-4a1b-8c2d-123456789abc',
            'resourceVersion': '3417',
        },
        'spec': {
            'storage': {'deviceClasses': [{
                'name': 'labvg',
                'default': False,
                'deviceSelector': {
                    'optionalPaths': ['/dev/disk/by-id/virtio-lvms-master-0-data'],
                    'forceWipeDevicesAndDestroyAllData': False,
                },
                'thinPoolConfig': {
                    'name': 'thin-pool-1',
                    'sizePercent': 80,
                    'overprovisionRatio': 1,
                },
            }]},
            'tolerations': [],
        },
        'status': {
            'ready': True,
            'state': 'Ready',
            'conditions': [
                {'type': 'ResourcesAvailable', 'status': 'True',
                 'reason': 'ResourcesAvailable'},
                {'type': 'VolumeGroupsReady', 'status': 'True',
                 'reason': 'VGsReady'},
            ],
        },
    }


def healthy_node():
    return {
        'apiVersion': 'v1',
        'kind': 'Node',
        'metadata': {
            'name': 'master-0',
            'labels': {'kubernetes.io/hostname': 'master-0'},
        },
    }


class NegativeFixtureTests(unittest.TestCase):
    def test_preview_is_guarded_and_appends_one_nondestructive_class(self):
        cluster = healthy_cluster()
        original = copy.deepcopy(cluster['spec'])
        patch = render(cluster, healthy_node())

        self.assertEqual([op['op'] for op in patch], ['test', 'test', 'test', 'add'])
        self.assertEqual([op['path'] for op in patch[:3]], [
            '/metadata/uid', '/metadata/resourceVersion', '/spec'])
        self.assertEqual(patch[0]['value'], cluster['metadata']['uid'])
        self.assertEqual(patch[1]['value'], cluster['metadata']['resourceVersion'])
        self.assertEqual(patch[2]['value'], original)
        self.assertEqual(cluster['spec'], original)

        op = patch[3]
        self.assertEqual(op['path'], '/spec/storage/deviceClasses/-')
        device_class = op['value']
        self.assertEqual(device_class['name'], DEVICE_CLASS_NAME)
        self.assertFalse(device_class['default'])
        self.assertEqual(device_class['deviceSelector'], {
            'paths': [MISSING_PATH],
            'forceWipeDevicesAndDestroyAllData': False,
        })
        self.assertNotIn('thinPoolConfig', device_class)
        self.assertEqual(device_class['nodeSelector']['nodeSelectorTerms'][0]
                         ['matchExpressions'][0]['values'], ['master-0'])
        self.assertEqual(cluster['spec']['storage']['deviceClasses'], original['storage']['deviceClasses'])

    def test_rejects_cluster_not_healthy_at_capture(self):
        cluster = healthy_cluster()
        cluster['status']['ready'] = False
        with self.assertRaisesRegex(ValueError, 'healthy'):
            render(cluster, healthy_node())

    def test_rejects_nonready_volume_groups_condition(self):
        cluster = healthy_cluster()
        cluster['status']['conditions'][1]['status'] = 'False'
        cluster['status']['conditions'][1]['reason'] = 'VGsFailed'
        with self.assertRaisesRegex(ValueError, 'VolumeGroupsReady'):
            render(cluster, healthy_node())

    def test_rejects_missing_resources_condition(self):
        cluster = healthy_cluster()
        cluster['status']['conditions'].pop(0)
        with self.assertRaisesRegex(ValueError, 'ResourcesAvailable'):
            render(cluster, healthy_node())

    def test_rejects_existing_temporary_class(self):
        cluster = healthy_cluster()
        cluster['spec']['storage']['deviceClasses'].append({'name': DEVICE_CLASS_NAME})
        with self.assertRaisesRegex(ValueError, 'already exists'):
            render(cluster, healthy_node())

    def test_rejects_conflicting_mandatory_or_optional_path(self):
        for field in ('paths', 'optionalPaths'):
            with self.subTest(field=field):
                cluster = healthy_cluster()
                cluster['spec']['storage']['deviceClasses'][0]['deviceSelector'][field] = [MISSING_PATH]
                with self.assertRaisesRegex(ValueError, 'conflicts'):
                    render(cluster, healthy_node())

    def test_rejects_node_hostname_label_mismatch(self):
        node = healthy_node()
        node['metadata']['labels']['kubernetes.io/hostname'] = 'master-1'
        with self.assertRaisesRegex(ValueError, 'exactly match'):
            render(healthy_cluster(), node)

    def test_rejects_malformed_node_identifier(self):
        node = healthy_node()
        node['metadata']['name'] = 'master/0'
        with self.assertRaisesRegex(ValueError, 'Node name is malformed'):
            render(healthy_cluster(), node)

    def test_rejects_malformed_cluster_identifier(self):
        cluster = healthy_cluster()
        cluster['metadata']['name'] = '../operator-lab'
        with self.assertRaisesRegex(ValueError, 'LVMCluster name is malformed'):
            render(cluster, healthy_node())

    def test_rejects_wrong_namespace_or_unbound_capture(self):
        cluster = healthy_cluster()
        cluster['metadata']['namespace'] = 'default'
        with self.assertRaisesRegex(ValueError, 'must be in'):
            render(cluster, healthy_node())
        cluster = healthy_cluster()
        cluster['metadata'].pop('resourceVersion')
        with self.assertRaisesRegex(ValueError, 'resourceVersion'):
            render(cluster, healthy_node())


if __name__ == '__main__':
    unittest.main()
