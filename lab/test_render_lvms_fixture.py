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
        fixture = self.render()
        objects = {o['kind']: o for o in fixture['items'] if o['kind'] != 'Pod'}
        pod = next(o['spec'] for o in fixture['items'] if o['metadata']['name'] == 'lvms-writer')
        self.assertNotIn('nodeName', pod)
        self.assertEqual(pod['restartPolicy'], 'Never')
        self.assertFalse(pod['automountServiceAccountToken'])
        container = pod['containers'][0]
        self.assertIn('@sha256:', container['image'])
        self.assertTrue(container['securityContext']['readOnlyRootFilesystem'])
        self.assertEqual(container['securityContext']['capabilities']['drop'], ['ALL'])
        self.assertEqual(objects['PersistentVolumeClaim']['spec']['storageClassName'], 'lvms-labvg')
        device = objects['LVMCluster']['spec']['storage']['deviceClasses'][0]
        expressions = device['nodeSelector']['nodeSelectorTerms'][0]['matchExpressions']
        self.assertEqual(len(expressions), 2)
        self.assertEqual(expressions[1], {'key': 'operator-lab/lvms-data-admitted',
            'operator': 'In', 'values': ['lvms-01-unique']})
        self.assertFalse(device['default'])
        self.assertFalse(device['deviceSelector']['forceWipeDevicesAndDestroyAllData'])
        self.assertNotIn('paths', device['deviceSelector'])
        self.assertTrue(objects['ConfigMap']['immutable'])

    def test_independent_reader_mounts_same_claim_read_only_after_writer_exits(self):
        fixture = self.render()
        reader = next(o['spec'] for o in fixture['items'] if o['metadata']['name'] == 'lvms-reader')
        self.assertEqual(reader['volumes'][0]['persistentVolumeClaim']['claimName'], 'continuity')
        self.assertTrue(reader['volumes'][0]['persistentVolumeClaim']['readOnly'])
        self.assertTrue(reader['containers'][0]['volumeMounts'][0]['readOnly'])
        self.assertEqual(reader['nodeSelector'], {'kubernetes.io/hostname': 'master-0'})
        self.assertEqual(reader['restartPolicy'], 'Never')

    def test_ambiguous_disk_names_or_nodes_are_rejected(self):
        for kwargs in ({'device_paths': ['/dev/sda'] * 3},
                       {'hostnames': ['master-0'] * 3}, {'run_id': '../old-run'}, {'run_id': 'invalid-'},
                       {'duration': 0}, {'duration': 14400}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.render(**kwargs)


if __name__ == '__main__':
    unittest.main()
