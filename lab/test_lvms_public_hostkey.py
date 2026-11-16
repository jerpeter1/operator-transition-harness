import base64
import copy
import hashlib
import struct
import unittest

from lvms_public_hostkey import bind, bind_console, render


class PublicHostkeyTests(unittest.TestCase):
    def setUp(self):
        self.expected = {'hostname': 'master-0', 'uuid': 'guest-uuid', 'run': 'lvms-full-20261116'}
        self.node = {'metadata': {'name': 'master-0', 'uid': 'node-uid'},
                     'status': {'nodeInfo': {'systemUUID': 'guest-uuid', 'bootID': 'boot'}}}
        self.pod = render('master-0', self.expected['run'])
        self.pod['metadata']['uid'] = 'reader-pod'
        self.pod['status'] = {'phase': 'Succeeded', 'containerStatuses': [{'name': 'public-key',
            'restartCount': 0, 'state': {'terminated': {'exitCode': 0}}}]}
        raw = struct.pack('>I', 11) + b'ssh-ed25519' + struct.pack('>I', 32) + b'k' * 32
        self.public = 'ssh-ed25519 ' + base64.b64encode(raw).decode() + ' root@master-0\n'

    def test_reader_mounts_only_existing_public_file_read_only_without_api_token(self):
        spec = self.pod['spec']
        self.assertFalse(spec['automountServiceAccountToken'])
        self.assertFalse(spec['containers'][0]['securityContext']['privileged'])
        self.assertTrue(spec['containers'][0]['volumeMounts'][0]['readOnly'])
        self.assertEqual(spec['volumes'][0]['hostPath']['type'], 'File')
        result = bind(self.expected, self.node, self.node, self.pod, self.public)
        self.assertTrue(result['known_hosts_line'].startswith('lvms-full-20261116-master-0 ssh-ed25519 '))

    def test_existing_admin_namespace_keeps_same_nonprivileged_public_reader(self):
        namespace = 'openshift-machine-config-operator'
        expected = dict(self.expected, namespace=namespace)
        pod = render('master-0', self.expected['run'], namespace)
        pod['metadata']['uid'] = 'reader-pod'
        pod['status'] = copy.deepcopy(self.pod['status'])
        spec = pod['spec']
        self.assertEqual(pod['metadata']['namespace'], namespace)
        self.assertEqual(spec['securityContext']['runAsUser'], 1001)
        self.assertFalse(spec['containers'][0]['securityContext']['privileged'])
        self.assertTrue(spec['containers'][0]['volumeMounts'][0]['readOnly'])
        self.assertEqual(bind(expected, self.node, self.node, pod, self.public)['namespace'], namespace)

    def test_unallowlisted_reader_namespace_is_refused(self):
        with self.assertRaises(ValueError):
            render('master-0', self.expected['run'], 'arbitrary-namespace')
        expected = dict(self.expected, namespace='arbitrary-namespace')
        with self.assertRaises(ValueError):
            bind(expected, self.node, self.node, self.pod, self.public)

    def test_wrong_guest_boot_or_reader_node_is_refused(self):
        for field in ('systemUUID', 'bootID'):
            altered = copy.deepcopy(self.node)
            altered['status']['nodeInfo'][field] = 'another'
            with self.subTest(field=field), self.assertRaises(ValueError):
                bind(self.expected, self.node, altered, self.pod, self.public)
        self.pod['spec']['nodeName'] = 'master-1'
        with self.assertRaises(ValueError):
            bind(self.expected, self.node, self.node, self.pod, self.public)

    def test_unexpected_or_malformed_key_is_not_trusted(self):
        for public in ('ssh-rsa AAAA\n', 'ssh-ed25519 AAAA\n', self.public + self.public):
            with self.subTest(public=public), self.assertRaises(ValueError):
                bind(self.expected, self.node, self.node, self.pod, public)

    def test_changed_reader_command_cannot_attest_a_host_key(self):
        self.pod['spec']['containers'][0]['command'] = ['echo', 'substitute key']
        with self.assertRaises(ValueError):
            bind(self.expected, self.node, self.node, self.pod, self.public)

    def test_untrusted_scan_requires_independent_console_fingerprint_and_domain(self):
        raw = base64.b64decode(self.public.split()[1])
        fingerprint = 'SHA256:' + base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip('=')
        scan = '192.168.112.80 ' + ' '.join(self.public.split()[:2]) + '\n'
        result = bind_console(self.expected, scan, fingerprint, 'a' * 64, 'guest-uuid')
        self.assertEqual(result['fingerprint'], fingerprint)
        with self.assertRaises(ValueError):
            bind_console(self.expected, scan + scan, fingerprint, 'a' * 64, 'guest-uuid')
        for actual_fingerprint, uuid in (('SHA256:untrusted', 'guest-uuid'), (fingerprint, 'another-guest')):
            with self.subTest(fingerprint=actual_fingerprint, uuid=uuid), self.assertRaises(ValueError):
                bind_console(self.expected, scan, actual_fingerprint, 'a' * 64, uuid)


if __name__ == '__main__':
    unittest.main()
