import copy
import unittest

from lvms_public_hostkey_capture import (normalize_dryrun, validate_followed_preview_identity,
                                         validate_followed_preview_node, validate_namespace_capture)


class PublicHostkeyCaptureTests(unittest.TestCase):
    def setUp(self):
        self.dryrun = {
            'apiVersion': 'v1', 'kind': 'Pod',
            'metadata': {'name': 'public-hostkey-master-0', 'namespace': 'openshift-lvm-storage',
                         'labels': {'operator-lab/run': 'lvms-full-20261116-policy1'}},
            'spec': {'nodeName': 'master-0', 'restartPolicy': 'Never',
                     'automountServiceAccountToken': False,
                     'containers': [{'name': 'public-key', 'image': 'pinned@sha256:abc',
                                     'command': ['python3', '-c', 'read-public-key'],
                                     'securityContext': {'privileged': False,
                                                         'allowPrivilegeEscalation': False},
                                     'volumeMounts': [{'name': 'public-key',
                                                       'mountPath': '/public/hostkey.pub',
                                                       'readOnly': True}]}],
                     'volumes': [{'name': 'public-key', 'hostPath': {
                         'path': '/etc/ssh/ssh_host_ed25519_key.pub', 'type': 'File'}}]},
            'status': {'phase': 'Pending'}}

    def test_normalization_ignores_only_server_generated_metadata_and_status(self):
        captured = copy.deepcopy(self.dryrun)
        captured['metadata'].update({'uid': 'generated', 'resourceVersion': '7',
                                     'creationTimestamp': '2026-11-16T00:00:00Z',
                                     'managedFields': [{'manager': 'apiserver'}]})
        captured['status'] = {'phase': 'Pending', 'hostIP': '192.0.2.1'}
        self.assertEqual(normalize_dryrun(self.dryrun), normalize_dryrun(captured))
        self.assertNotIn('uid', self.dryrun['metadata'])

    def test_normalization_preserves_image_command_security_and_mount_drift(self):
        mutations = (
            lambda pod: pod['spec']['containers'][0].update(image='other@sha256:def'),
            lambda pod: pod['spec']['containers'][0].update(command=['unexpected']),
            lambda pod: pod['spec']['containers'][0]['securityContext'].update(privileged=True),
            lambda pod: pod['spec']['containers'][0]['volumeMounts'][0].update(readOnly=False),
        )
        for mutate in mutations:
            altered = copy.deepcopy(self.dryrun)
            mutate(altered)
            with self.subTest(mutate=mutate):
                self.assertNotEqual(normalize_dryrun(self.dryrun), normalize_dryrun(altered))

    def test_follow_preview_must_match_fresh_node_uid_and_boot(self):
        node = {'metadata': {'uid': 'node-uid'},
                'status': {'nodeInfo': {'bootID': 'boot-id'}}}
        preview = {'node_uid_before': 'node-uid', 'node_boot_id_before': 'boot-id'}
        validate_followed_preview_node(preview, node)
        for key, value in [('node_uid_before', 'other-uid'),
                           ('node_boot_id_before', 'other-boot')]:
            altered = dict(preview, **{key: value})
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_followed_preview_node(altered, node)

    def test_follow_preview_identity_includes_namespace(self):
        expected = {'run': 'lvms-full-20261116-policy1', 'index': 0, 'hostname': 'master-0',
                    'uuid': 'guest-uuid', 'namespace': 'openshift-machine-config-operator'}
        preview = {'run': expected['run'], 'index': 0, 'hostname': expected['hostname'],
                   'guest_uuid': expected['uuid'], 'namespace': expected['namespace'],
                   'compare_existing': 'known_hosts.master-0',
                   'existing_known_hosts_sha256': 'a' * 64}
        validate_followed_preview_identity(preview, expected, 'known_hosts.master-0', 'a' * 64)
        altered = dict(preview, namespace='openshift-lvm-storage')
        with self.assertRaises(ValueError):
            validate_followed_preview_identity(altered, expected, 'known_hosts.master-0', 'a' * 64)

    def test_admin_namespace_requires_existing_privileged_psa_label(self):
        admin = {'kind': 'Namespace', 'metadata': {'name': 'openshift-machine-config-operator',
                 'labels': {'pod-security.kubernetes.io/enforce': 'privileged'}}}
        validate_namespace_capture(admin, 'openshift-machine-config-operator')
        for labels, namespace in (({'pod-security.kubernetes.io/enforce': 'restricted'},
                                   'openshift-machine-config-operator'),
                                  ({}, 'arbitrary-namespace')):
            captured = {'kind': 'Namespace', 'metadata': {'name': namespace, 'labels': labels}}
            with self.subTest(namespace=namespace, labels=labels), self.assertRaises(ValueError):
                validate_namespace_capture(captured, namespace)


if __name__ == '__main__':
    unittest.main()
