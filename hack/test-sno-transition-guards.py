#!/usr/bin/env python3
"""Exercise SNO transition safety guards with local Ansible and a fake oc."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
ANSIBLE_PLAYBOOK = os.environ.get('SNO_TEST_ANSIBLE_PLAYBOOK') or shutil.which('ansible-playbook')
if not ANSIBLE_PLAYBOOK:
    raise SystemExit('Set SNO_TEST_ANSIBLE_PLAYBOOK or add ansible-playbook to PATH')
ANSIBLE_PLAYBOOK = str(Path(ANSIBLE_PLAYBOOK).expanduser().resolve())
if not Path(ANSIBLE_PLAYBOOK).is_file():
    raise SystemExit(f'Ansible playbook executable not found: {ANSIBLE_PLAYBOOK}')
ROLE_TASKS = ROOT / 'deploy/openshift-clusters/roles/mutable-topology/sno-to-3node/tasks'

FAKE_OC = r'''#!/usr/bin/env python3
import json
import os
from pathlib import Path
import sys

args = sys.argv[1:]
with Path(os.environ["FAKE_OC_LOG"]).open("a") as log:
    log.write("oc " + " ".join(args) + "\n")
joined = " ".join(args)

if len(args) > 1 and args[0] == "get" and args[1] == "ingresscontroller/default":
    reset_done = Path(os.environ["FAKE_OC_STATE"]).exists()
    print(json.dumps({"spec": {"replicas": 2 if reset_done else 1}}))
elif len(args) > 1 and args[0] == "delete" and args[1].startswith("ingresscontroller"):
    Path(os.environ["FAKE_OC_STATE"]).touch()
elif args[:2] == ["get", "pods"] and "name=ingress-operator" in joined:
    print(json.dumps({"items": [{"status": {"phase": "Running", "containerStatuses": [{"ready": True}]}}]}))
elif args[:2] == ["get", "pods"] and "ingresscontroller.operator.openshift.io/deployment-ingresscontroller=default" in joined:
    print(json.dumps({"items": [{"metadata": {"name": "router-x"}, "spec": {"hostNetwork": True}, "status": {"phase": "Running", "containerStatuses": [{"ready": True}]}}]}))
elif args[:2] == ["get", "csr"]:
    mode = os.environ.get("FAKE_CSR_MODE", "valid")
    if mode == "get-failed":
        sys.exit(23)
    responses = {
        "valid": {"items": [
            {"metadata": {"name": "csr-test-1"}},
            {"metadata": {"name": "csr-test-2"}},
        ]},
        "malformed-json": "{not json",
        "top-level-not-object": [],
        "items-not-list": {"items": {}},
        "item-not-object": {"items": ["bad"]},
        "metadata-not-object": {"items": [{"metadata": []}]},
        "name-missing": {"items": [{"metadata": {}}]},
        "unsafe-name": {"items": [{"metadata": {"name": "csr-x;echo-pwned"}}]},
        "status-not-object": {"items": [{"metadata": {"name": "csr-x"}, "status": []}]},
        "conditions-not-list": {"items": [{"metadata": {"name": "csr-x"}, "status": {"conditions": {}}}]},
        "condition-not-object": {"items": [{"metadata": {"name": "csr-x"}, "status": {"conditions": [None]}}]},
        "condition-missing-status": {"items": [{"metadata": {"name": "csr-x"}, "status": {"conditions": [{"type": "Approved"}]}}]},
    }
    response = responses.get(mode, responses["valid"])
    print(response if isinstance(response, str) else json.dumps(response))
elif args[:2] == ["get", "co"]:
    mode = os.environ.get("FAKE_CO_MODE", "healthy")
    if mode == "failed":
        sys.exit(24)
    responses = {
        "healthy": {"items": [{"metadata": {"name": "machine-api"}, "status": {"conditions": [
            {"type": "Available", "status": "True"},
            {"type": "Progressing", "status": "False"},
            {"type": "Degraded", "status": "False"},
        ]}}]},
        "degraded": {"items": [{"metadata": {"name": "network"}, "status": {"conditions": [
            {"type": "Available", "status": "True"},
            {"type": "Progressing", "status": "False"},
            {"type": "Degraded", "status": "True"},
        ]}}]},
        "malformed": "{not json",
        "empty": {"items": []},
    }
    response = responses[mode]
    print(response if isinstance(response, str) else json.dumps(response))
elif args[:2] == ["adm", "certificate"] and len(args) >= 4 and args[2] == "approve":
    print("approved")
elif args[:2] == ["get", "nodes"] and "--no-headers" in args:
    print("master-0 Ready control-plane\nmaster-1 Ready control-plane\nmaster-2 Ready control-plane")
elif args[:2] == ["get", "nodes"]:
    print("NAME STATUS ROLES AGE VERSION\nmaster-0 Ready control-plane 1h v1\nmaster-1 Ready control-plane 1h v1\nmaster-2 Ready control-plane 1h v1")
elif args[:3] == ["get", "infrastructure", "cluster"]:
    print("HighlyAvailable,HighlyAvailable")
elif args[:2] == ["patch", "infrastructure"]:
    print("patched")
'''


class TransitionGuardTests(unittest.TestCase):
    def test_boot_stage_requires_bound_media_before_any_guest_action(self):
        _, returncode, output, commands = self.run_tasks('boot-stage-image.yml', {})
        self.assertNotEqual(returncode, 0, output)
        self.assertIn('Boot staging requires an explicitly extracted payload ISO', output)
        self.assertEqual(commands, '')

    def run_tasks(self, task_file, variables, csr_mode='valid', start_at=None,
                  co_mode='healthy', domain_collision=False, disk_collision=False,
                  network_collision=False):
        case_dir = tempfile.TemporaryDirectory(prefix='transition-guard-', dir=tempfile.gettempdir())
        self.addCleanup(case_dir.cleanup)
        case = Path(case_dir.name)
        fake_bin = case / 'bin'
        fake_bin.mkdir()
        fake_oc = fake_bin / 'oc'
        fake_oc.write_text(FAKE_OC)
        fake_oc.chmod(0o755)
        fake_sudo = fake_bin / 'sudo'
        fake_sudo.write_text('#!/bin/sh\nexec "$@"\n')
        fake_sudo.chmod(0o755)
        fake_virsh = fake_bin / 'virsh'
        fake_virsh.write_text(
            '#!/bin/sh\n'
            'if [ "$1" = "list" ]; then\n'
            '  printf "%s\\n" "$FAKE_VIRSH_DOMAINS"\n'
            'elif [ "$1" = "net-dumpxml" ]; then\n'
            '  printf "%s\\n" "$FAKE_NET_XML"\n'
            'else exit 2; fi\n'
        )
        fake_virsh.chmod(0o755)
        ansible_tmp = case / 'ansible-tmp'
        ansible_tmp.mkdir()
        ansible_home = case / 'ansible-home'
        ansible_home.mkdir()
        config = case / 'ansible.cfg'
        config.write_text(f'[defaults]\nremote_tmp = {ansible_tmp}\nlocal_tmp = {ansible_tmp}\n')
        log = case / 'oc.log'
        state = case / 'ingress-reset'

        environment = os.environ.copy()
        environment.update({
            'PATH': str(fake_bin) + os.pathsep + environment.get('PATH', ''),
            'FAKE_OC_LOG': str(log),
            'FAKE_OC_STATE': str(state),
            'FAKE_CSR_MODE': csr_mode,
            'FAKE_CO_MODE': co_mode,
            'FAKE_VIRSH_DOMAINS': 'ostest_master_1' if domain_collision else '',
            'FAKE_NET_XML': (
                '<network><ip><dhcp><host mac="52:54:00:00:00:01" ip="192.168.111.21" /></dhcp></ip></network>'
                if network_collision else '<network><ip><dhcp /></ip></network>'
            ),
            'ANSIBLE_CONFIG': str(config),
            'ANSIBLE_LOCAL_TEMP': str(ansible_tmp),
            'ANSIBLE_HOME': str(ansible_home),
            'ANSIBLE_RETRY_FILES_ENABLED': 'False',
        })

        var_lines = [
            '    sno_oc_env:',
            '      KUBECONFIG: /mock/kubeconfig',
            '      PATH: "{{ lookup(\'env\', \'PATH\') }}"',
            '    sno_node_join_timeout_minutes: 1',
            '    sno_new_nodes:',
            '      - {name: ostest_master_1, hostname: master-1, ip: 192.168.111.21}',
            '      - {name: ostest_master_2, hostname: master-2, ip: 192.168.111.22}',
            f'    sno_vm_image_dir: {case / "images"}',
            '    sno_libvirt_network: ostestbm',
        ]
        var_lines.extend(f'    {key}: {json.dumps(value)}' for key, value in variables.items())
        playbook = case / 'playbook.yml'
        image_dir = case / 'images'
        image_dir.mkdir()
        if disk_collision:
            (image_dir / 'ostest_master_1.qcow2').write_bytes(b'fixture')
        playbook.write_text(
            '- hosts: localhost\n'
            '  connection: local\n'
            '  gather_facts: false\n'
            '  vars:\n' + '\n'.join(var_lines) +
            '\n  tasks:\n    - import_tasks: ' + str(ROLE_TASKS / task_file) + '\n'
        )
        command = [str(ANSIBLE_PLAYBOOK), '-i', 'localhost,', str(playbook)]
        if start_at:
            command.extend(['--start-at-task', start_at])
        result = subprocess.run(
            command,
            cwd=case,
            env=environment,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            check=False,
            timeout=60,
        )
        commands = log.read_text() if log.exists() else ''
        return case, result.returncode, result.stdout, commands

    def test_node_addition_is_denied_before_preflight_by_default(self):
        _, returncode, output, commands = self.run_tasks('node-addition-gate.yml', {})
        self.assertNotEqual(returncode, 0, output)
        self.assertIn('Node addition is not authorized', output)
        self.assertEqual(commands, '')
        main = (ROLE_TASKS / 'main.yml').read_text()
        self.assertLess(main.index('import_tasks: node-addition-gate.yml'),
                        main.index('import_tasks: preflight.yml'))

    def test_node_addition_gate_accepts_only_explicit_permission(self):
        _, returncode, output, commands = self.run_tasks(
            'node-addition-gate.yml', {'sno_allow_node_addition': True})
        self.assertEqual(returncode, 0, output)
        self.assertEqual(commands, '')

    def test_topology_confirmation_needs_its_own_permission(self):
        _, returncode, output, commands = self.run_tasks(
            'topology-confirmation-gate.yml', {'sno_allow_node_addition': True})
        self.assertNotEqual(returncode, 0, output)
        self.assertIn('Topology confirmation is not authorized', output)
        self.assertEqual(commands, '')
        topology = (ROLE_TASKS / 'topology.yml').read_text()
        self.assertLess(topology.index('import_tasks: topology-confirmation-gate.yml'),
                        topology.index('name: "[topology] Initiate topology transition'))

    def test_identity_join_refuses_unbound_setup_before_any_approval(self):
        _, returncode, output, commands = self.run_tasks(
            'wait-nodes-identity.yml', {'sno_allow_node_addition': True, 'sno_use_identity_csr_join': True})
        self.assertNotEqual(returncode, 0, output)
        self.assertIn('Identity-scoped join is unbound', output)
        self.assertEqual(commands, '')

    def test_node_boot_stop_precedes_all_role_csr_approval_and_network_transition(self):
        _, returncode, output, commands = self.run_tasks('node-boot-stop.yml', {})
        self.assertEqual(returncode, 0, output)
        self.assertEqual(commands, '')
        main = (ROLE_TASKS / 'main.yml').read_text()
        self.assertLess(main.index('import_tasks: node-boot-stop.yml'), main.index('import_tasks: wait-nodes.yml'))
        self.assertLess(main.index('import_tasks: node-boot-stop.yml'), main.index('import_tasks: haproxy-setup.yml'))

    def test_staging_collision_guard_refuses_existing_domains_disks_and_network_records(self):
        for collision in ('domain', 'disk', 'network'):
            with self.subTest(collision=collision):
                _, returncode, output, commands = self.run_tasks(
                    'target-collision-guard.yml', {},
                    domain_collision=collision == 'domain',
                    disk_collision=collision == 'disk',
                    network_collision=collision == 'network',
                )
                self.assertNotEqual(returncode, 0, output)
                self.assertIn('staging-guard', output)

        main = (ROLE_TASKS / 'main.yml').read_text()
        self.assertLess(main.index('import_tasks: node-addition-gate.yml'),
                        main.index('import_tasks: target-collision-guard.yml'))
        self.assertLess(main.index('import_tasks: target-collision-guard.yml'),
                        main.index('import_tasks: preflight.yml'))

    def test_operator_capture_failures_and_degradation_fail_closed(self):
        for mode, expected in (('failed', 'non-zero return code'),
                               ('malformed', 'from_json'),
                               ('empty', 'empty or malformed'),
                               ('degraded', 'Unhealthy cluster operators')):
            with self.subTest(mode=mode):
                _, returncode, output, _ = self.run_tasks(
                    'preflight.yml', {'sno_allow_transition_with_warnings': False},
                    co_mode=mode,
                    start_at='[preflight] Check for degraded cluster operators',
                )
                self.assertNotEqual(returncode, 0, output)
                self.assertIn(expected, output)

    def test_boot_path_requires_strict_trust_offline_install_and_kvm(self):
        boot = (ROLE_TASKS / 'boot-nodes.yml').read_text()
        create = (ROLE_TASKS / 'create-vms.yml').read_text()
        ignition = (ROLE_TASKS / 'ignition.yml').read_text()
        installer = (ROLE_TASKS.parent / 'templates/auto-install.ign.j2').read_text()
        self.assertEqual(boot.count('--virt-type kvm'), 1)
        self.assertIn('--cpu host-model', boot)
        self.assertIn('--virt-type kvm', create)
        self.assertIn('--cpu host-model', create)
        self.assertNotIn('--insecure', installer)
        self.assertIn('--offline', installer)
        self.assertNotIn('curl -sk', ignition)
        self.assertIn('--fail', ignition)
        self.assertIn('--cacert /tmp/sno-mcs-ca.crt', ignition)
        self.assertIn('--resolve "api-int.{{ sno_cluster_domain }}:22623:{{ sno_master0_ip }}"', ignition)
        self.assertIn('--max-time 10', ignition)
        self.assertIn('mcs_ca_raw.stdout | trim | length > 0', ignition)
        self.assertIn('failed_when: mcs_health.rc != 0', ignition)
        self.assertIn('command -v coreos-installer', boot)
        self.assertNotIn('dnf install', boot)

    def test_identity_csr_approval_requires_separate_permission(self):
        _, returncode, output, commands = self.run_tasks(
            'identity-csr-approval-gate.yml', {'sno_allow_node_addition': True})
        self.assertNotEqual(returncode, 0, output)
        self.assertIn('Scoped CSR approval is not authorized', output)
        self.assertEqual(commands, '')

    def test_ingress_reset_is_denied_by_default(self):
        _, returncode, output, commands = self.run_tasks(
            'ingress-reconfigure.yml', {'sno_allow_ingress_reset': False})
        self.assertNotEqual(returncode, 0, output)
        self.assertIn('No resources were deleted', output)
        self.assertNotIn('oc delete pod', commands)
        self.assertNotIn('oc delete ingresscontroller', commands)

    def test_ingress_reset_runs_with_explicit_opt_in(self):
        _, returncode, output, commands = self.run_tasks(
            'ingress-reconfigure.yml', {'sno_allow_ingress_reset': True})
        self.assertEqual(returncode, 0, output)
        self.assertIn('oc delete pod', commands)
        self.assertIn('oc delete ingresscontroller/default', commands)
        self.assertIn('IngressController reconfiguration complete', output)

    def test_pending_csr_is_denied_by_default(self):
        _, returncode, output, commands = self.run_tasks(
            'wait-nodes.yml', {'sno_allow_unfiltered_csr_approval': False})
        self.assertNotEqual(returncode, 0, output)
        self.assertIn('identity-scoped review', output)
        self.assertIn('RESULT=refused', output)
        self.assertNotIn('oc adm certificate approve', commands)

    def test_explicit_broad_csr_override_preserves_approval_path(self):
        _, returncode, output, commands = self.run_tasks(
            'wait-nodes.yml', {'sno_allow_unfiltered_csr_approval': True})
        self.assertEqual(returncode, 0, output)
        self.assertIn('explicit broad', output)
        self.assertIn('oc adm certificate approve csr-test-1', commands)
        self.assertIn('oc adm certificate approve csr-test-2', commands)
        self.assertIn('Nodes joined', output)

    def test_failed_csr_retrieval_is_refused_even_with_override(self):
        _, returncode, output, commands = self.run_tasks(
            'wait-nodes.yml', {'sno_allow_unfiltered_csr_approval': True}, csr_mode='get-failed')
        self.assertNotEqual(returncode, 0, output)
        self.assertIn('Unable to retrieve CSRs', output)
        self.assertIn('RESULT=refused', output)
        self.assertNotIn('oc adm certificate approve', commands)

    def test_malformed_csr_responses_are_refused_without_approval(self):
        malformed_modes = (
            'malformed-json', 'top-level-not-object', 'items-not-list', 'item-not-object',
            'metadata-not-object', 'name-missing', 'unsafe-name', 'status-not-object', 'conditions-not-list',
            'condition-not-object', 'condition-missing-status',
        )
        for mode in malformed_modes:
            with self.subTest(mode=mode):
                _, returncode, output, commands = self.run_tasks(
                    'wait-nodes.yml', {'sno_allow_unfiltered_csr_approval': True}, csr_mode=mode)
                self.assertNotEqual(returncode, 0, output)
                self.assertIn('CSR response was malformed', output)
                self.assertIn('RESULT=refused', output)
                self.assertNotIn('oc adm certificate approve', commands)
                self.assertNotIn('not json', output)

    def test_manual_topology_status_patch_is_denied_by_default(self):
        _, returncode, output, commands = self.run_tasks(
            'topology.yml', {
                'sno_allow_manual_topology_status_patch': False,
                'topology_cmd_check': {'rc': 0},
                'sno_already_ha': False,
                'cco_reconciled': False,
            },
            start_at='[topology] Stop when CCO fails to reconcile status without recovery permission',
        )
        self.assertNotEqual(returncode, 0, output)
        self.assertIn('No manual status patch was applied', output)
        self.assertNotIn('oc patch infrastructure', commands)

    def test_manual_topology_status_patch_runs_with_explicit_opt_in(self):
        _, returncode, output, commands = self.run_tasks(
            'topology.yml', {
                'sno_allow_manual_topology_status_patch': True,
                'topology_cmd_check': {'rc': 0},
                'sno_already_ha': False,
                'cco_reconciled': False,
            },
            start_at='[topology] Stop when CCO fails to reconcile status without recovery permission',
        )
        self.assertEqual(returncode, 0, output)
        self.assertIn('oc patch infrastructure cluster', commands)
        self.assertIn('via manual patch', output)


if __name__ == '__main__':
    unittest.main(verbosity=2)
