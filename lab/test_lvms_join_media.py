import base64
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

import lvms_join_media as media


def plan():
    nodes = []
    for index in range(3):
        nodes.append({'name': 'gobase_master_' + str(index),
            'hostname': 'master-' + str(index),
            'uuid': '00000000-0000-4000-8000-00000000000' + str(index),
            'mac': '52:54:00:aa:bb:' + format(index, '02x'),
            'ip': '192.168.112.' + str(80 + index),
            'disk_path': '/var/lib/libvirt/images/lvms-full-20261116-policy1/master-' + str(index) + '.qcow2',
            'nvram_path': '/var/lib/libvirt/images/lvms-full-20261116-policy1/master-' + str(index) + '-VARS.fd',
            'media_path': '/var/lib/libvirt/images/lvms-full-20261116-policy1/master-' + str(index) + '.iso',
            'serial_log': '/var/lib/libvirt/images/lvms-full-20261116-policy1/master-' + str(index) + '-serial0.log'})
    return {'run': 'lvms-full-20261116-policy1', 'pool_root':'/var/lib/libvirt/images/lvms-full-20261116-policy1', 'cluster': 'gobase',
        'base_domain': 'test.example', 'machine_cidr': '192.168.112.0/24',
        'gateway': '192.168.112.1', 'nodes': nodes}


class JoinMediaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name) / 'lvms-full-20261116-policy1'
        self.base.mkdir()
        self.p = plan()

    def test_plan_binds_exact_retained_hostnames_ips_uuids_and_macs(self):
        self.assertEqual(len(media.validate_plan(self.p, self.base)), 3)
        changed = json.loads(json.dumps(self.p))
        changed['nodes'][2]['ip'] = '192.168.112.81'
        with self.assertRaises(ValueError):
            media.validate_plan(changed, self.base)
        changed = json.loads(json.dumps(self.p))
        changed['nodes'][1]['mac'] = 'not-a-mac'
        with self.assertRaises(ValueError):
            media.validate_plan(changed, self.base)

    def test_static_network_keyfile_pins_exact_mac_and_address(self):
        keyfile = media.network_keyfile(self.p['nodes'][1], self.p['gateway'], 'gobase.test.example')
        self.assertIn('mac-address=52:54:00:AA:BB:01', keyfile)
        self.assertIn('method=manual\naddress1=192.168.112.81/24,192.168.112.1', keyfile)
        self.assertIn('method=disabled', keyfile)
        self.assertNotIn('method=auto', keyfile)

    def test_ignition_has_only_public_user_key_and_serial_key_service(self):
        obj = media.ignition_for(self.p['nodes'][1], self.p, 'CERT',
            'https://api-int.gobase.test.example:22623/config/master', 'ssh-ed25519 AAA public')
        self.assertEqual(obj['passwd']['users'][0]['name'], 'core')
        self.assertEqual(obj['passwd']['users'][0]['sshAuthorizedKeys'], ['ssh-ed25519 AAA public'])
        self.assertIn('/etc/ssh/ssh_host_ed25519_key.pub', media.ssh_hostkey_console_script())
        self.assertNotIn('ssh_host_*_key.pub', media.ssh_hostkey_console_script())
        self.assertIn('LAB_PUBLIC_SSH_HOSTKEY_BEGIN', media.ssh_hostkey_console_script())
        self.assertIn('TTYPath=/dev/ttyS0', obj['systemd']['units'][0]['contents'])
        self.assertEqual(obj['ignition']['config']['merge'][0]['source'],
            'https://api-int.gobase.test.example:22623/config/master')

    def test_install_config_is_loaded_as_native_yaml_with_public_key_only(self):
        path = self.base / 'install-config.yaml'
        path.write_text('apiVersion: v1\nsshKey: ssh-ed25519 AAA-public-key comment\npullSecret: "{}"\n')
        path.chmod(0o600)
        observed = []
        def yaml_safe_loader(raw):
            observed.append(raw)
            self.assertIn('sshKey: ssh-ed25519 AAA-public-key comment', raw)
            return {'sshKey': 'ssh-ed25519 AAA-public-key comment', 'pullSecret': '{}'}
        self.assertEqual(media.public_key_from_install_config(path, yaml_safe_loader),
                         'ssh-ed25519 AAA-public-key comment')
        self.assertEqual(len(observed), 1)

    def policy_bundle(self):
        verifier = media.load_module(Path(media.__file__).with_name('lvms_policy_artifact.py'),
                                     'join_media_test_policy_artifact')
        scopes = ['quay.io/openshift-release-dev/ocp-v5.0-art-dev@sha256:' + format(i + 1, '064x')
                  for i in range(197)]
        base_policy = {'transports': {'docker': {scope: [{'type': 'reject'}] for scope in scopes}}}
        expected = json.loads(json.dumps(base_policy))
        changes = []
        for scope in scopes:
            before = expected['transports']['docker'][scope]
            after = [{'type': 'insecureAcceptAnything'}]
            changes.append({'scope': scope, 'before': before, 'after': after})
            expected['transports']['docker'][scope] = after
        expected_bytes = (json.dumps(expected, indent=2, sort_keys=True) + '\n').encode()
        proposal = {'image_count': 197, 'changed_scope_count': 197, 'payload_digest': 'sha256:payload',
            'base_policy_sha256': verifier.sha(verifier.canonical(base_policy)), 'changes': changes,
            'policy': expected, 'proposed_policy_sha256': verifier.sha(expected_bytes)}
        proposal_raw = json.dumps(proposal, sort_keys=True).encode()
        authorization = {'authorized': True, 'image_count': 197, 'payload_digest': 'sha256:payload',
            'allowed_scopes': scopes, 'proposed_policy_sha256': proposal['proposed_policy_sha256'],
            'proposal_sha256': hashlib.sha256(proposal_raw).hexdigest()}
        return verifier, base_policy, proposal_raw, authorization, expected_bytes

    def test_normal_mcs_master_ignition_qualifies_by_current_rendered_master_policy(self):
        verifier, base_policy, proposal_raw, authorization, expected = self.policy_bundle()
        media.save_bytes_exclusive(self.base / 'approved-proposal.json', proposal_raw)
        media.save_exclusive(self.base / 'image-policy-authorization.json', authorization)
        media.save_exclusive(self.base / 'base-policy.json', base_policy)
        master_config = {'apiVersion': 'machineconfiguration.openshift.io/v1', 'kind': 'MachineConfig',
            'metadata': {'name': 'rendered-master-test'}, 'spec': {'config': {
                'ignition': {'version': '3.2.0'}, 'storage': {'files': [{
                    'path': '/etc/containers/policy.json', 'mode': 420, 'overwrite': True,
                    'contents': {'source': 'data:text/plain;charset=utf-8;base64,' +
                        base64.b64encode(expected).decode()}}]}}}}
        node = {'metadata': {'name': 'master-0', 'annotations': {
                    'machineconfiguration.openshift.io/currentConfig': 'rendered-master-test',
                    'machineconfiguration.openshift.io/desiredConfig': 'rendered-master-test'}},
                'status': {'nodeInfo': {'systemUUID': self.p['nodes'][0]['uuid']}}}
        mcs_policy_file = {'path': '/etc/containers/policy.json', 'mode': 420, 'overwrite': True,
            'contents': {'source': 'data:text/plain;charset=utf-8;base64,' +
                base64.b64encode(expected).decode()}}
        normal_mcs = {'ignition': {'version': '3.2.0'}, 'storage': {'files': [mcs_policy_file]}}
        ca_path = self.base / 'mcs-ca.pem'
        ca_path.write_text('CURRENT CA')
        calls = []
        def runner(args, **kwargs):
            calls.append(args)
            if args[0] == 'curl':
                self.assertIn('--cacert', args)
                self.assertIn('Accept: application/vnd.coreos.ignition+json; version=3.2.0', args)
                output = json.dumps(normal_mcs).encode()
                return subprocess.CompletedProcess(args, 0, stdout=output, stderr=b'')
            if 'get' in args and args[args.index('get') + 1:args.index('get') + 3] == ['node', 'master-0']:
                return subprocess.CompletedProcess(args, 0, stdout=json.dumps(node), stderr='')
            if 'get' in args and args[args.index('get') + 1:args.index('get') + 2] == ['machineconfig']:
                return subprocess.CompletedProcess(args, 0, stdout=json.dumps(master_config), stderr='')
            raise AssertionError(args)
        result = media.fetch_and_verify_master_config(self.base, self.p, ca_path, self.base, runner=runner)
        self.assertEqual(result[4]['assessment'], 'Verified')
        self.assertEqual(result[4]['current_config'], 'rendered-master-test')
        self.assertEqual(result[4]['mcs_policy_file_count'], 1)
        self.assertEqual(result[4]['current_policy_file_count'], 1)
        self.assertNotIn('bootkube.service', json.dumps(result[1]))
        self.assertNotIn('/etc/mcs-machine-config-content.json', json.dumps(result[1]))
        self.assertEqual(len(calls), 3)
        normal_mcs['storage']['files'][0]['contents']['source'] = \
            'data:text/plain;charset=utf-8;base64,' + base64.b64encode(b'{"wrong-mcs-policy":true}\n').decode()
        with self.assertRaises(ValueError):
            media.fetch_and_verify_master_config(self.base, self.p, ca_path, self.base, runner=runner)
        normal_mcs['storage']['files'][0]['contents']['source'] = \
            'data:text/plain;charset=utf-8;base64,' + base64.b64encode(expected).decode()
        master_config['spec']['config']['storage']['files'][0]['contents']['source'] = \
            'data:text/plain;charset=utf-8;base64,' + base64.b64encode(b'{"different":true}\n').decode()
        with self.assertRaises(ValueError):
            media.fetch_and_verify_master_config(self.base, self.p, ca_path, self.base, runner=runner)

    def test_preinstall_guard_targets_serial_bound_root_and_checks_separate_data_disk(self):
        node = self.p['nodes'][1]
        guard = media.preinstall_script(node, 'gobase-master-1-root', 'lvms-master-1-data')
        self.assertIn('lsblk -dn -o SERIAL /dev/sda', guard)
        self.assertIn(str(media.ROOT_BYTES), guard)
        self.assertIn('/dev/disk/by-id/virtio-$data', guard)
        self.assertIn(str(media.DATA_BYTES), guard)
        self.assertIn(node['uuid'], guard)
        args = media.customize_args(Path('/cache.iso'), Path('/out.iso'), Path('/join.ign'),
            Path('/network'), Path('/guard'), Path('/config'), 'gobase-master-1-root')
        self.assertEqual(args[args.index('--dest-device') + 1], '/dev/sda')
        self.assertEqual(args[-1], '/cache.iso')

    def test_coreos_installer_must_support_offline_customization_flags(self):
        help_text = ' '.join(media.CUSTOMIZE_FLAGS) + '\n'
        capability = media.validate_customize_help(help_text)
        self.assertEqual(capability['supported_flags'], list(media.CUSTOMIZE_FLAGS))
        with self.assertRaises(ValueError):
            media.validate_customize_help('--output --dest-device', 0)
        with self.assertRaises(ValueError):
            media.validate_customize_help(help_text, 1)

    def test_cache_binding_is_bound_to_actual_build_log_and_iso_bytes(self):
        cache = self.base / 'rhcos.iso'
        cache.write_bytes(b'cached rhcos')
        build_raw = b'{"exit":0}\n'
        log_raw = ('Using cache ISO ' + str(cache) + '\n').encode()
        (self.base / 'build-result.json').write_bytes(build_raw)
        (self.base / 'image-build.log').write_bytes(log_raw)
        binding = {'schema': 'lvms-rhcos-cache-binding-v1', 'run': self.p['run'],
            'build_result_sha256': hashlib.sha256(build_raw).hexdigest(),
            'image_build_log_sha256': hashlib.sha256(log_raw).hexdigest(),
            'cache_path': str(cache), 'cache_iso_sha256': hashlib.sha256(b'cached rhcos').hexdigest(),
            'cache_iso_bytes': len(b'cached rhcos'), 'pinned_release_digest': media.PINNED_RELEASE,
            'source_metadata_identity': {'installer_version_sha256': 'a', 'build_worker_sha256': 'b'},
            'source_selection_evidence': 'actual successful build log',
            'source_release_digest': media.PINNED_RELEASE}
        media.save_exclusive(self.base / 'rhcos-cache-binding.json', binding)
        checked, digest, found_path, iso_sha = media.validate_cache_binding(self.base, self.p)
        self.assertEqual(found_path, cache)
        self.assertEqual(iso_sha, binding['cache_iso_sha256'])
        self.assertEqual(digest, hashlib.sha256((self.base / 'rhcos-cache-binding.json').read_bytes()).hexdigest())
        cache.write_bytes(b'changed')
        with self.assertRaises(ValueError):
            media.validate_cache_binding(self.base, self.p)

    def test_first_marker_preflight_refuses_any_future_guest_path(self):
        media.save_exclusive(self.base / 'plan.json', self.p)
        def path_runner(args, **kwargs):
            paths = json.loads(args[-1])
            return subprocess.CompletedProcess(args, 0,
                stdout=json.dumps({path: Path(path).exists() for path in paths}), stderr='')
        media.validate_marker_output_absence(self.base, path_runner)
        def data_present(args, **kwargs):
            paths=json.loads(args[-1])
            return subprocess.CompletedProcess(args,0,stdout=json.dumps({path:path.endswith('master-1-lvms-data.qcow2') for path in paths}),stderr='')
        with self.assertRaisesRegex(ValueError, 'added-node disk/NVRAM'):
            media.validate_marker_output_absence(self.base, data_present)
        future = self.base / 'future.nvram'
        self.p['nodes'][1]['nvram_path'] = str(future)
        future.write_text('')
        (self.base / 'plan.json').write_text(json.dumps(self.p))
        with self.assertRaisesRegex(ValueError, 'added-node disk/NVRAM'):
            media.validate_marker_output_absence(self.base, path_runner)

    def test_private_direct_filenames_reject_path_traversal(self):
        self.assertEqual(media.direct_name('archive.json', 'archive'), 'archive.json')
        for name in ('../archive.json', '/tmp/a.json', 'a\\b.json', ''):
            with self.subTest(name=name), self.assertRaises(ValueError):
                media.direct_name(name, 'archive')


if __name__ == '__main__':
    unittest.main()
