import unittest

from render_lvms_primary import render


class PrimaryFixtureTests(unittest.TestCase):
    def fixture(self):
        return render('lvms-full-20261116', ['master-0', 'master-1', 'master-2'],
            [f'/dev/disk/by-id/virtio-lvms-master-{i}-data' for i in range(3)],
            'deterministic record source', 'server source', 'archive source')

    def test_primary_clock_is_external_and_deployment_can_recover_naturally(self):
        items = self.fixture()['items']
        self.assertFalse(any(item['kind'] == 'Pod' for item in items))
        cluster = next(item for item in items if item['kind'] == 'LVMCluster')
        expressions = cluster['spec']['storage']['deviceClasses'][0]['nodeSelector']['nodeSelectorTerms'][0]['matchExpressions']
        self.assertIn({'key': 'operator-lab/lvms-data-admitted', 'operator': 'In',
                       'values': ['lvms-full-20261116']}, expressions)
        deployment = next(i for i in items if i['kind'] == 'Deployment' and i['metadata']['name'] == 'lvms-io')
        spec = deployment['spec']['template']['spec']
        self.assertEqual(spec['restartPolicy'], 'Always')
        self.assertNotIn('nodeName', spec)
        self.assertEqual(spec['nodeSelector'], {'kubernetes.io/hostname': 'master-0'})
        container = spec['containers'][0]
        self.assertIn('/probe/lvms_io_server.py', container['command'])
        self.assertNotIn('--duration', container['command'])
        self.assertTrue(container['securityContext']['readOnlyRootFilesystem'])
        self.assertFalse(spec['automountServiceAccountToken'])
        service = next(i for i in items if i['kind'] == 'Service')
        self.assertEqual(service['spec']['type'], 'NodePort')
        self.assertNotIn('nodePort', service['spec']['ports'][0])

    def test_immutable_program_and_read_only_reader_share_original_claim(self):
        items = self.fixture()['items']
        program = next(i for i in items if i['kind'] == 'ConfigMap')
        self.assertTrue(program['immutable'])
        self.assertEqual(set(program['data']), {
            'lvms_data_probe.py', 'lvms_io_server.py', 'lvms_record_archive.py'})
        reader = next(i['spec']['template']['spec'] for i in items
                      if i['kind'] == 'Deployment' and i['metadata']['name'] == 'lvms-reader')
        self.assertEqual(reader['volumes'][0]['persistentVolumeClaim']['claimName'], 'continuity')
        self.assertFalse(reader['volumes'][0]['persistentVolumeClaim']['readOnly'])
        self.assertTrue(reader['containers'][0]['volumeMounts'][0]['readOnly'])
        writer = next(i['spec']['template']['spec'] for i in items
                      if i['kind'] == 'Deployment' and i['metadata']['name'] == 'lvms-io')
        self.assertNotIn('readOnly', writer['volumes'][0]['persistentVolumeClaim'])
        self.assertNotIn('readOnly', writer['containers'][0]['volumeMounts'][0])
        claim = next(i['spec'] for i in items if i['kind'] == 'PersistentVolumeClaim')
        self.assertEqual(claim['storageClassName'], 'lvms-labvg')
        self.assertEqual(claim['accessModes'], ['ReadWriteOnce'])
        archive_mount = next(m for m in reader['containers'][0]['volumeMounts']
                             if m['name'] == 'probe')
        self.assertEqual(archive_mount['mountPath'], '/probe')
        self.assertTrue(archive_mount['readOnly'])
        program_volume = next(v for v in reader['volumes'] if v['name'] == 'probe')
        self.assertEqual(program_volume['configMap']['name'], program['metadata']['name'])
        self.assertIn('lvms_record_archive.py', program['data'])


if __name__ == '__main__':
    unittest.main()
