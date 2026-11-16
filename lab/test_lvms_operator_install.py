import copy
import json
import unittest

from lvms_operator_install import binding, check_plan, render


class PinnedInstallTests(unittest.TestCase):
    def setUp(self):
        self.candidate = binding()
        self.plan = {'metadata': {'namespace': 'openshift-lvm-storage', 'uid': 'plan-uid', 'resourceVersion': '1'},
                     'spec': {'approval': 'Manual', 'approved': False,
                              'clusterServiceVersionNames': [self.candidate['csv']]},
                     'status': {'bundleLookups': [{'path': self.candidate['bundle_image']}],
                                'plan': [{'resource': {'kind': 'ClusterServiceVersion',
                                    'name': self.candidate['csv'], 'sourceName': 'operator-lab-lvms-catalog',
                                    'sourceNamespace': 'openshift-marketplace',
                                    'manifest': json.dumps({'metadata': {'annotations': {
                                        'containerImage': self.candidate['operator_image']}}})}}]}}

    def test_render_uses_pinned_catalog_own_namespace_and_manual_approval(self):
        objects = {item['kind']: item for item in render(self.candidate)['items']}
        self.assertEqual(objects['OperatorGroup']['spec']['targetNamespaces'], ['openshift-lvm-storage'])
        self.assertEqual(objects['CatalogSource']['spec']['image'], self.candidate['catalog_image'])
        self.assertEqual(objects['Subscription']['spec']['installPlanApproval'], 'Manual')
        self.assertEqual(check_plan(self.plan, self.candidate)['assessment'], 'Eligible manual plan')

    def test_another_bundle_or_dependency_or_already_approved_plan_blocks(self):
        variants = []
        altered = copy.deepcopy(self.plan); altered['spec']['approved'] = True; variants.append(altered)
        altered = copy.deepcopy(self.plan); altered['spec']['clusterServiceVersionNames'].append('unrelated'); variants.append(altered)
        altered = copy.deepcopy(self.plan); altered['status']['bundleLookups'][0]['path'] = 'another'; variants.append(altered)
        altered = copy.deepcopy(self.plan); altered['status']['plan'][0]['resource']['sourceName'] = 'unbound'; variants.append(altered)
        for plan in variants:
            with self.subTest(plan=plan):
                self.assertEqual(check_plan(plan, self.candidate)['assessment'], 'Blocked')

    def test_missing_plan_never_qualifies(self):
        for plan in ({}, None, []):
            self.assertEqual(check_plan(plan, self.candidate)['assessment'], 'Blocked')


if __name__ == '__main__':
    unittest.main()
