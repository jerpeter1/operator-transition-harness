import copy
import unittest

from lvms_platform_capture import exact_etcd


class ExactDatabaseEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.nodes = [{'hostname': 'master-0', 'ip': '192.168.112.80'},
                      {'hostname': 'master-1', 'ip': '192.168.112.81'}]
        self.members = {'members': [{'ID': i + 1, 'name': node['hostname'],
            'clientURLs': ['https://' + node['ip'] + ':2379']} for i, node in enumerate(self.nodes)]}
        self.health = [{'endpoint': 'https://' + n['ip'] + ':2379', 'health': True} for n in self.nodes]

    def test_exact_healthy_voters_match_planned_nodes(self):
        self.assertEqual(exact_etcd(self.members, self.health, self.nodes), [])

    def test_learner_duplicate_or_wrong_endpoint_cannot_satisfy_count(self):
        learner = copy.deepcopy(self.members); learner['members'][1]['isLearner'] = True
        duplicate = copy.deepcopy(self.members); duplicate['members'][1]['ID'] = 1
        for members, health in ((learner, self.health), (duplicate, self.health),
                                (self.members, self.health[:1]),
                                (self.members, [self.health[0], self.health[0]])):
            with self.subTest(members=members, health=health):
                self.assertTrue(exact_etcd(members, health, self.nodes))

    def test_missing_membership_is_not_healthy(self):
        self.assertTrue(exact_etcd({}, [], self.nodes))


if __name__ == '__main__':
    unittest.main()
