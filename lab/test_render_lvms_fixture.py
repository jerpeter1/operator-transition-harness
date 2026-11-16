import unittest

from render_lvms_fixture import render


class FixtureTests(unittest.TestCase):
    def render(self, **kwargs):
        args = {'run_id': 'lvms-01-unique', 'hostnames': ['master-0', 'master-1', 'master-2'],
                'device_paths': [f'/dev/disk/by-id/virtio-lvms-master-{i}-data' for i in range(3)],
                'duration': 10800, 'source': 'print("test")\n'}
        args.update(kwargs)
        return render(**args)

    def test_fixture_is_pinned_and_restricted_without_preassigned_node(self):
        objects = {o['kind']: o for o in self.render()['items']}
        pod = objects['Pod']['spec']
        self.assertNotIn('nodeName', pod)
        self.assertEqual(pod['restartPolicy'], 'Never')
        self.assertFalse(pod['automountServiceAccountToken'])
        container = pod['containers'][0]
        self.assertIn('@sha256:', container['image'])
        self.assertTrue(container['securityContext']['readOnlyRootFilesystem'])
        self.assertEqual(container['securityContext']['capabilities']['drop'], ['ALL'])
        self.assertEqual(objects['PersistentVolumeClaim']['spec']['storageClassName'], 'lvms-labvg')
        device = objects['LVMCluster']['spec']['storage']['deviceClasses'][0]
        self.assertFalse(device['default'])
        self.assertFalse(device['deviceSelector']['forceWipeDevicesAndDestroyAllData'])
        self.assertNotIn('paths', device['deviceSelector'])
        self.assertTrue(objects['ConfigMap']['immutable'])

    def test_ambiguous_disk_names_or_nodes_are_rejected(self):
        for kwargs in ({'device_paths': ['/dev/sda'] * 3},
                       {'hostnames': ['master-0'] * 3}, {'run_id': '../old-run'},
                       {'duration': 0}, {'duration': 14400}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.render(**kwargs)


if __name__ == '__main__':
    unittest.main()
