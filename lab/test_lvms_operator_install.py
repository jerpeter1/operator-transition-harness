import copy
import base64
import gzip
import hashlib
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
                                    'manifest': json.dumps({'kind': 'ClusterServiceVersion',
                                        'metadata': {'name': self.candidate['csv'], 'annotations': {
                                        'containerImage': self.candidate['operator_image']}}})}}]}}

    def reference_inputs(self):
        catalog_uid = 'catalog-uid'
        csv = {'apiVersion': 'operators.coreos.com/v1alpha1', 'kind': 'ClusterServiceVersion',
               'metadata': {'name': self.candidate['csv'], 'annotations': {
                   'containerImage': self.candidate['operator_image']}}}
        decoded = json.dumps(csv, sort_keys=True).encode()
        compressed = gzip.compress(decoded)
        encoded = base64.b64encode(base64.b64encode(compressed)).decode()
        reference = {'apiVersion': 'v1', 'kind': 'ConfigMap',
                     'name': 'lvms-bundle-csv', 'namespace': 'openshift-marketplace',
                     'catalogSourceName': 'operator-lab-lvms-catalog',
                     'catalogSourceNamespace': 'openshift-marketplace'}
        self.plan['status']['plan'][0]['resource']['manifest'] = json.dumps(reference)
        configmap = {'apiVersion': 'v1', 'kind': 'ConfigMap',
                     'metadata': {'name': 'lvms-bundle-csv', 'namespace': 'openshift-marketplace',
                                  'uid': 'bundle-cm-uid', 'resourceVersion': '17',
                                  'labels': {'olm.managed': 'true'},
                                  'annotations': {'olm.sourceImage': self.candidate['bundle_image'],
                                      'olm.contentEncoding': 'gzip+base64',
                                      'operators.operatorframework.io.bundle.package.v1': 'lvms-operator',
                                      'operators.operatorframework.io.bundle.channel.default.v1': 'stable-5.0'},
                                  'ownerReferences': [{'apiVersion': 'operators.coreos.com/v1alpha1',
                                      'kind': 'CatalogSource', 'name': 'operator-lab-lvms-catalog',
                                      'uid': catalog_uid}]},
                     'binaryData': {'lvms-operator.v5.0.0.clusterserviceversion.yaml': encoded}}
        return catalog_uid, {('openshift-marketplace', 'lvms-bundle-csv'): configmap}, decoded

    def test_render_uses_pinned_catalog_own_namespace_and_manual_approval(self):
        objects = {item['kind']: item for item in render(self.candidate)['items']}
        self.assertEqual(objects['OperatorGroup']['spec']['targetNamespaces'], ['openshift-lvm-storage'])
        self.assertEqual(objects['CatalogSource']['spec']['image'], self.candidate['catalog_image'])
        self.assertEqual(objects['Subscription']['spec']['installPlanApproval'], 'Manual')
        result = check_plan(self.plan, self.candidate)
        self.assertEqual(result['assessment'], 'Eligible manual plan')
        self.assertEqual(result['csv_evidence']['bundle_configmap_uid'], None)

    def test_native_bundle_reference_is_decoded_and_bound_without_mutating_plan(self):
        catalog_uid, configmaps, decoded = self.reference_inputs()
        original = copy.deepcopy(self.plan)
        result = check_plan(self.plan, self.candidate, bundle_configmaps=configmaps,
                            catalog_uid=catalog_uid)
        self.assertEqual(result['assessment'], 'Eligible manual plan')
        self.assertEqual(result['csv_evidence'], {
            'bundle_configmap_uid': 'bundle-cm-uid',
            'bundle_configmap_resource_version': '17',
            'csv_manifest_sha256': hashlib.sha256(decoded).hexdigest()})
        self.assertEqual(self.plan, original)

    def test_missing_or_mismatched_configmap_binding_blocks(self):
        catalog_uid, configmaps, _ = self.reference_inputs()
        self.assertEqual(check_plan(self.plan, self.candidate)['assessment'], 'Blocked')
        self.assertEqual(check_plan(self.plan, self.candidate, bundle_configmaps=configmaps,
                                    catalog_uid=None)['assessment'], 'Blocked')
        mutations = [
            lambda cm: cm['metadata']['ownerReferences'][0].update(uid='other'),
            lambda cm: cm['metadata']['ownerReferences'][0].update(name='other-catalog'),
            lambda cm: cm['metadata']['annotations'].update({'olm.sourceImage': 'other@sha256:' + '0' * 64}),
            lambda cm: cm['metadata']['annotations'].update({'olm.contentEncoding': 'base64'}),
            lambda cm: cm['metadata'].update(name='other-cm'),
            lambda cm: cm['metadata'].update(namespace='other-namespace'),
            lambda cm: cm['metadata'].pop('resourceVersion'),
            lambda cm: cm['metadata']['labels'].update({'olm.managed': 'false'}),
            lambda cm: cm['metadata']['annotations'].update({'operators.operatorframework.io.bundle.package.v1': 'other'}),
            lambda cm: cm['metadata']['annotations'].update({'operators.operatorframework.io.bundle.channel.default.v1': 'other'}),
            lambda cm: cm['binaryData'].clear(),
        ]
        for mutate in mutations:
            altered = copy.deepcopy(configmaps)
            mutate(altered[('openshift-marketplace', 'lvms-bundle-csv')])
            with self.subTest(mutate=mutate):
                self.assertEqual(check_plan(self.plan, self.candidate, bundle_configmaps=altered,
                                            catalog_uid=catalog_uid)['assessment'], 'Blocked')

    def test_reference_name_and_catalog_fields_must_match(self):
        catalog_uid, configmaps, _ = self.reference_inputs()
        for field, value in [('name', 'other-cm'), ('namespace', 'other-namespace')]:
            altered = copy.deepcopy(self.plan)
            ref = json.loads(altered['status']['plan'][0]['resource']['manifest'])
            ref[field] = value
            altered['status']['plan'][0]['resource']['manifest'] = json.dumps(ref)
            self.assertEqual(check_plan(altered, self.candidate, bundle_configmaps=configmaps,
                                        catalog_uid=catalog_uid)['assessment'], 'Blocked')
        altered = copy.deepcopy(self.plan)
        ref = json.loads(altered['status']['plan'][0]['resource']['manifest'])
        ref['metadata'] = {'name': ref['name'], 'namespace': ref['namespace']}
        del ref['name']
        del ref['namespace']
        altered['status']['plan'][0]['resource']['manifest'] = json.dumps(ref)
        self.assertEqual(check_plan(altered, self.candidate, bundle_configmaps=configmaps,
                                    catalog_uid=catalog_uid)['assessment'], 'Blocked')

    def test_decoded_csv_kind_name_and_operator_image_are_pinned(self):
        catalog_uid, configmaps, _ = self.reference_inputs()
        valid_csv = {'apiVersion': 'operators.coreos.com/v1alpha1',
                     'kind': 'ClusterServiceVersion',
                     'metadata': {'name': self.candidate['csv'], 'annotations': {
                         'containerImage': self.candidate['operator_image']}}}
        for mutate in (
                lambda csv: csv.update(kind='ConfigMap'),
                lambda csv: csv['metadata'].update(name='other-csv'),
                lambda csv: csv['metadata']['annotations'].update(containerImage='other-image')):
            altered = copy.deepcopy(configmaps)
            csv = copy.deepcopy(valid_csv)
            mutate(csv)
            decoded = json.dumps(csv, sort_keys=True).encode()
            compressed = gzip.compress(decoded)
            altered[('openshift-marketplace', 'lvms-bundle-csv')]['binaryData'][
                'lvms-operator.v5.0.0.clusterserviceversion.yaml'] = base64.b64encode(
                    base64.b64encode(compressed)).decode()
            with self.subTest(mutate=mutate):
                self.assertEqual(check_plan(self.plan, self.candidate, bundle_configmaps=altered,
                                            catalog_uid=catalog_uid)['assessment'], 'Blocked')
        for field, value in [('catalogSourceName', 'other'),
                             ('catalogSourceNamespace', 'other-namespace')]:
            altered = copy.deepcopy(self.plan)
            ref = json.loads(altered['status']['plan'][0]['resource']['manifest'])
            ref[field] = value
            altered['status']['plan'][0]['resource']['manifest'] = json.dumps(ref)
            self.assertEqual(check_plan(altered, self.candidate, bundle_configmaps=configmaps,
                                        catalog_uid=catalog_uid)['assessment'], 'Blocked')

    def test_bad_encoding_truncated_gzip_and_size_limits_block(self):
        catalog_uid, configmaps, _ = self.reference_inputs()
        def result_for(encoded):
            altered = copy.deepcopy(configmaps)
            altered[('openshift-marketplace', 'lvms-bundle-csv')]['binaryData'][
                'lvms-operator.v5.0.0.clusterserviceversion.yaml'] = encoded
            return check_plan(self.plan, self.candidate, bundle_configmaps=altered,
                              catalog_uid=catalog_uid)['assessment']
        self.assertEqual(result_for('not base64!'), 'Blocked')
        truncated = gzip.compress(b'{"kind":"ClusterServiceVersion"}')[:-4]
        self.assertEqual(result_for(base64.b64encode(base64.b64encode(truncated)).decode()), 'Blocked')
        self.assertEqual(result_for('A' * (4 * 1024 * 1024 + 1)), 'Blocked')
        oversized = gzip.compress(b'x' * (2 * 1024 * 1024 + 1))
        self.assertEqual(result_for(base64.b64encode(base64.b64encode(oversized)).decode()), 'Blocked')

    def test_original_inline_csv_handling_and_image_pin_remain(self):
        altered = copy.deepcopy(self.plan)
        csv = json.loads(altered['status']['plan'][0]['resource']['manifest'])
        csv.pop('kind')
        csv['metadata'].pop('name')
        altered['status']['plan'][0]['resource']['manifest'] = json.dumps(csv)
        self.assertEqual(check_plan(altered, self.candidate)['assessment'], 'Eligible manual plan')
        csv['metadata']['annotations']['containerImage'] = 'other'
        altered['status']['plan'][0]['resource']['manifest'] = json.dumps(csv)
        self.assertEqual(check_plan(altered, self.candidate)['assessment'], 'Blocked')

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
