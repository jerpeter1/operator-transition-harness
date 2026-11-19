import unittest

from render_lvms_new_node_probe import render


class AddedNodeProbeTests(unittest.TestCase):
    def test_each_probe_preserves_cluster_selector_and_primary_claim_by_omission(self):
        claims = []
        for node in ('master-1', 'master-2'):
            run = 'lvms02-' + node
            items = render(run, node, 30, 'bound probe source')['items']
            self.assertEqual(sorted(item['kind'] for item in items),
                             ['ConfigMap', 'PersistentVolumeClaim', 'Pod', 'Pod'])
            pvc = next(item for item in items if item['kind'] == 'PersistentVolumeClaim')
            claims.append(pvc['metadata']['name'])
            self.assertNotEqual(pvc['metadata']['name'], 'continuity')
            self.assertEqual(pvc['spec']['storageClassName'], 'lvms-labvg')
            writer = next(item for item in items if item['metadata']['name'] == 'writer-' + run)
            spec = writer['spec']
            self.assertEqual(spec['nodeSelector'], {'kubernetes.io/hostname': node})
            self.assertNotIn('nodeName', spec)
            self.assertEqual(spec['volumes'][0]['persistentVolumeClaim']['claimName'], pvc['metadata']['name'])
            command = spec['containers'][0]['command']
            self.assertEqual(command[command.index('--duration')+1], '30')
            self.assertEqual(command[command.index('--run-id')+1], run)
            self.assertEqual(command[command.index('--data')+1], '/data/' + run + '.jsonl')
            self.assertEqual(spec['restartPolicy'], 'Never')
        self.assertEqual(len(set(claims)), 2)

    def test_non_added_nodes_unsafe_identity_and_implicit_duration_are_rejected(self):
        for run, node, duration in (('case', 'master-0', 30), ('../old', 'master-1', 30),
                                    ('invalid-', 'master-1', 30), ('case', 'master-1', 0), ('case', 'master-1', True),
                                    ('case', 'master-1', 601)):
            with self.subTest(node=node, duration=duration), self.assertRaises(ValueError):
                render(run, node, duration, 'bound source')


if __name__ == '__main__':
    unittest.main()
