#!/usr/bin/env python3
"""Build a sanitized project record; optionally serve read-only local AWS status."""
import argparse
import copy
import datetime as dt
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import json
from pathlib import Path
import subprocess
import threading
import time
import urllib.request

ROOT = Path(__file__).resolve().parent
LOCK = threading.Lock()
CACHE = {'at': 0, 'data': None}
TASK_DETAILS = {
    '3182': 'Agreed five-operator scope recorded.',
    '3183': 'Pinned-source audit delivered; installed GitOps source now bound separately.',
    '3184': '15-case transition matrix delivered; transition cases remain Not run.',
    '3185': 'Nov 11 snapshot: three Ready control planes and three healthy etcd voters; lab parked cleanly. HA routing and topology qualification remain open.',
    '3186': 'GITOPS-01: exploratory 30-minute convergence limit agreed; outages measured without an outage SLA. Other operator contracts remain open.',
    '3187': 'Three control planes enrolled with controlled guest keys and protected serving approvals; client approval remained automatic. HA routing and topology qualification remain open.',
    '3188': '0/15 transition cases run. The GitOps fixture observation is a prerequisite result.',
    '3189': 'Repeatable CI integration remains to do.',
}
TASK_TITLES = ['Confirm operator scope', 'Audit transition-sensitive behavior', 'Draft transition matrix',
               'Provision and qualify the lab', 'Bind releases and acceptance criteria',
               'Implement shared harness', 'Execute operator transition baseline', 'Integrate repeatable CI']


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def revision(data):
    payload = {k: v for k, v in data.items() if k not in ('revision', 'mode')}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


def aws(*args):
    result = subprocess.run(['aws', *args, '--profile', 'microshift-dev', '--region', 'us-west-2', '--output', 'json'],
                            capture_output=True, text=True, timeout=20)
    if result.returncode:
        raise RuntimeError('AWS read failed')
    return json.loads(result.stdout)


def refresh_host(base):
    """Only a successful AWS observation may advance the host timestamp."""
    result = copy.deepcopy(base)
    try:
        stack = aws('cloudformation', 'describe-stacks', '--stack-name', 'geri-operator-lab-small')['Stacks'][0]
        instance = next(x['OutputValue'] for x in stack['Outputs'] if x['OutputKey'] == 'InstanceId')
        host = aws('ec2', 'describe-instances', '--instance-ids', instance)['Reservations'][0]['Instances'][0]
        state = host['State']['Name']
        result['host'] = {'state': state, 'observed_at': now(),
                          'checks': 'Host stopped; runtime health checks do not apply.' if state == 'stopped'
                          else 'Infrastructure state verified; no cluster-health inference.'}
    except (RuntimeError, OSError, subprocess.TimeoutExpired, KeyError, IndexError, ValueError, StopIteration):
        result['host']['error'] = True
    result['revision'] = revision(result)
    return result


def jira_statuses(previous):
    tasks = []
    for n, title in zip(range(3182, 3190), TASK_TITLES):
        key = 'OCPEDGE-' + str(n)
        request = urllib.request.Request('https://redhat.atlassian.net/rest/api/2/issue/' + key + '?fields=status',
                                         headers={'Accept': 'application/json'})
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                status = json.load(response)['fields']['status']['name']
        except (OSError, ValueError, KeyError):
            return {'observed_at': previous.get('jira', {}).get('observed_at'), 'error': True}, previous.get('tasks', [])
        tasks.append({'key': key, 'title': title, 'status': status, 'detail': TASK_DETAILS[str(n)]})
    return {'observed_at': now()}, tasks


def enrollment_record(project_root):
    """Allowlist the latest staged enrollment facts and reject scope inflation."""
    latest_path = project_root / 'lab/remaining-control-plane-enrollment-results.json'
    staged_path = project_root / 'lab/staged-node-enrollment-psi-results.json'
    if not latest_path.exists():
        return None
    latest = json.loads(latest_path.read_text())
    staged = json.loads(staged_path.read_text())
    cumulative = latest['cumulative_staged_enrollment']
    qualification = latest['final_qualification']
    pool = qualification['master_pool']
    etcd = latest['etcd']
    http = latest['http_observation']
    compute = latest['compute_final_state']
    proof = latest['remaining_guest_proof']
    staged_enrollment = staged['controlled_enrollment']

    if (latest['status'] != 'Completed: remaining master-2 enrolled; final healthy three-control-plane/three-voter snapshot; cleanly parked'
            or cumulative['completed_guests'] != ['master-1', 'master-2']
            or cumulative['registered_controlplanes_total'] != 3
            or qualification['snapshot_prerequisites_pass'] is not True
            or qualification['registered_fresh_ready_schedulable_pressure_free_controlplanes'] != 3
            or not qualification['retained_cluster_and_node_identities_preserved']
            or not qualification['healthy_operators_completed_pinned_release']
            or pool != {'machineCount': 3, 'readyMachineCount': 3, 'updatedMachineCount': 3,
                        'unavailableMachineCount': 0, 'degradedMachineCount': 0}
            or etcd['status'] != 'Passed' or (etcd['members'], etcd['voters'], etcd['learners'], etcd['healthy_endpoints']) != (3, 3, 0, 3)
            or cumulative['controlled_guest_local_keys'] != 4 or cumulative['controlled_admin_csrs'] != 4
            or cumulative['protected_operator_serving_approvals'] != 2 or cumulative['manual_client_approvals'] != 0
            or cumulative['kubelet_stop_start_cycles'] != 2
            or proof['new_exact_admin_csrs'] != 2 or proof['protected_operator_serving_approvals'] != 1
            or proof['client_autoapproval_actor'] != 'system:serviceaccount:kube-system:certificate-controller'
            or proof['operator_client_approvals'] != 0 or proof['kubelet_stop_start_cycles'] != 1
            or proof['private_key_export'] is not False
            or staged_enrollment['enrolled_guests'] != ['master-1']
            or staged_enrollment['operator_generated_guest_local_keys'] != 2
            or staged_enrollment['new_exact_administrator_csrs'] != 2
            or staged_enrollment['client_automatic_approval_actor'] != 'system:serviceaccount:kube-system:certificate-controller'
            or staged_enrollment['protected_operator_serving_approvals'] != 1
            or staged_enrollment['operator_client_approvals'] != 0
            or staged_enrollment['planned_kubelet_stop_start_cycles'] != 1
            or staged_enrollment['private_key_export'] is not False
            or staged['transition_cases'] != 'All15 Not run'
            or staged['convergence_clock_started'] is not False
            or staged['ha_routing_qualified'] is not False):
        raise ValueError('Enrollment binding is inconsistent with the three-control-plane/CSR evidence')
    if (latest['transition_cases'] != 'All15 Not run' or latest['convergence_clock_started'] is not False
            or latest['ha_routing_or_dns_change'] is not False or latest['ha_routing_qualified'] is not False
            or qualification['infrastructure_topology_status'] != {
                'controlPlaneTopology': 'SingleReplica', 'infrastructureTopology': 'SingleReplica', 'platform': 'None'}
            or qualification['infrastructure_topology_spec'] != {
                'controlPlaneTopology': None, 'infrastructureTopology': None}):
        raise ValueError('Enrollment binding cannot imply HA, topology confirmation, or transition completion')
    counts = (http['samples'], http['successful_samples'], http['failed_samples'], http['missed_schedule_slots'])
    if (counts != (675, 675, 0, 0) or http['planned_window_complete'] is not False
            or http['intentional_parking_boundary_stop'] is not True or http['availability'] != 'Not graded'
            or compute['host_state'] != 'stopped' or compute['forced_shutdown'] is not False
            or not latest['finished_utc']):
        raise ValueError('Enrollment HTTP or parked-host evidence is inconsistent')

    return {
        'observed_at': latest['finished_utc'],
        'status': 'Three control planes enrolled; cleanly parked',
        'ready_controlplanes': 3, 'etcd_voters': 3,
        'etcd_observed_at': etcd['observed_utc'],
        'enrolled_nodes': [
            {'name': 'master-1', 'state': 'Enrolled · parked'},
            {'name': 'master-2', 'state': 'Enrolled · parked'},
        ],
        'controlled_keys': cumulative['controlled_guest_local_keys'],
        'controlled_csrs': cumulative['controlled_admin_csrs'],
        'protected_serving_approvals': cumulative['protected_operator_serving_approvals'],
        'manual_client_approvals': cumulative['manual_client_approvals'],
        'stop_start_cycles': cumulative['kubelet_stop_start_cycles'],
        'http': {'samples': http['samples'], 'successful_samples': http['successful_samples'],
                 'failed_samples': http['failed_samples'], 'missed_schedule_slots': http['missed_schedule_slots'],
                 'planned_window_complete': False, 'availability': 'Not graded',
                 'first_sample_at': http['first_sample_utc'], 'last_sample_at': http['last_sample_utc']},
        'topology': 'SingleReplica · platform None; topology spec fields absent',
        'next': 'Qualify HA routing and DNS, then review the pinned topology schema before any convergence evaluation.',
        'transition_cases': '0 / 15 · Not run',
        'boundary': 'Three-node platform and exploratory GitOps snapshot passed before shutdown. HA routing, full combined-operator capacity, topology transition, and the 30-minute convergence case remain unqualified.',
    }


def project_record(project_root, previous):
    """Allowlist facts from reviewable bindings; never copy raw logs or credentials."""
    path = project_root / 'repos/operator-transition-harness/fixtures/gitops-http/binding.json'
    binding = json.loads(path.read_text())
    fixture = binding['fixture']
    observation = fixture['http_observation']
    if not isinstance(observation, dict):
        raise ValueError('GitOps HTTP observation has not been recorded')
    passed = (observation.get('acceptance') == 'pass' and observation.get('observation_complete') is True
              and observation.get('samples') == 600 and observation.get('successful_samples') == 600
              and observation.get('failed_samples') == 0 and observation.get('missed_schedule_slots') == 0)
    if observation.get('acceptance') == 'pass' and not passed:
        raise ValueError('Inconsistent passing HTTP evidence; refusing publication')
    data = {
        'schema_version': 2, 'mode': 'published-snapshot', 'generated_at': now(),
        'project': {'observed_at': binding['observed_utc'], 'milestone': 'SNO + exploratory GitOps fixture qualification complete',
                    'next': 'Agree recovery/outage limits, qualify HA capacity and routing, and validate identity-scoped node joining before any node addition. Bind the remaining operator fixtures.',
                    'scope': 'Historical qualification evidence. Current cluster health requires a new observation. A sampled HTTP observation is not a recovery SLA or a transition verdict.'},
        'host': copy.deepcopy(previous.get('host', {'state': 'Unknown', 'observed_at': None, 'checks': 'AWS has not been checked.'})),
        'sno': {'state': 'Prerequisites passed', 'detail': 'Same 8-vCPU / 24-GiB / 120-GiB SNO preserved. Fresh prerequisite snapshots passed before and after GitOps installation. Two added control planes remain planned; HA routing and combined-operator capacity are unqualified.'},
        'kvm': 'Guest KVM enabled and verified Nov 5; deeper guest VM execution unqualified.',
        'autostop': 'Four-hour safeguard preserved; verified active before clean shutdown.',
        'old_stack': {'state': 'DELETE_COMPLETE', 'observed_at': '2026-11-04T21:25:55Z'},
        'qualification': {'status': 'Passed snapshot', 'detail': 'Pinned release completed; healthy operators/pools, fresh Ready heartbeat, required topology and feature gates.'},
        'gitops': {'status': 'Synced / Healthy', 'detail': 'GitOps 1.22.3 · non-HA · pinned revision/image · restricted-v2 · non-root.',
                   'compatibility': binding['compatibility']['status'] + '. Installed image/source revisions are bound in the private qualification report.'},
        'http': {'samples': observation['samples'], 'successful_samples': observation['successful_samples'],
                 'failed_samples': observation['failed_samples'], 'missed_schedule_slots': observation['missed_schedule_slots'],
                 'finished_at': observation['finished_utc'], 'status': 'Passed' if passed else 'Not accepted',
                 'detail': ('10 minutes · verified TLS · 0 failures · 0 missed slots. Expected body hash matched.' if passed else 'Observation not accepted; inspect the private evidence.')},
        'platform': binding['platform'],
        'transitions': {'completed': 0, 'total': 15, 'detail': 'Transition cases not run. The successful fixture observation is separate.'},
        'jira': copy.deepcopy(previous.get('jira', {'observed_at': None})), 'tasks': copy.deepcopy(previous.get('tasks', [])),
        'operators': [
            {'name': 'Virtualization', 'fixture_status': 'Unqualified fixture', 'fixture_passed': False, 'detail': 'Guest KVM is enabled; deeper guest VM execution still needs qualification.'},
            {'name': 'LVMS', 'fixture_status': 'Unqualified fixture', 'fixture_passed': False, 'detail': 'Isolated disks and existing/new-node PVC behavior remain to be validated.'},
            {'name': 'SR-IOV', 'fixture_status': 'Fixture blocked', 'fixture_passed': False, 'detail': 'No guest PF interfaces advertised; qualified PF/VF hardware and traffic peer needed.'},
            {'name': 'Local Storage', 'fixture_status': 'Unqualified fixture', 'fixture_passed': False, 'detail': 'Disjoint test disks, PV identity and node affinity checks remain open.'},
            {'name': 'GitOps', 'fixture_status': 'Fixture passed · exploratory' if passed else 'Observation not accepted', 'fixture_passed': passed,
             'detail': 'Non-HA Application Synced/Healthy; 600/600 sampled HTTP responses passed. Transition, drift and HA cases remain unrun.' if passed else 'HTTP acceptance must pass before fixture qualification.'},
        ],
    }
    for operator in data['operators']:
        operator.update(cases_completed=0, cases_total=3)
    preparation_path = project_root / 'lab/gitops-01-readiness.json'
    if preparation_path.exists():
        preparation = json.loads(preparation_path.read_text())
        if (preparation['status'] != 'Blocked' or preparation['transition_case_status'] != 'Not run'
                or preparation['node_addition_ready'] is not False
                or preparation['topology_confirmation_ready'] is not False
                or preparation['contract']['convergence_seconds'] != 1800
                or preparation['contract']['outage_limit_seconds'] is not None):
            raise ValueError('Preparation binding is inconsistent; cannot imply transition readiness')
        capacity = preparation['capacity']
        data['preparation'] = {
            'status': 'Blocked before execution', 'observed_at': preparation['host_inventory_observed_at'],
            'contract': 'Exploratory · 30-minute convergence from confirmed CLI invocation · outages measured, no outage SLA',
            'capacity': f"Planning only: {capacity['guest_memory_mib']:,} MiB guest RAM on {capacity['host_memory_mib']:,} MiB host; {capacity['memory_margin_after_reserve_mib']:,} MiB left after 4-GiB host reserve. Three-node runtime remains unqualified.",
            'blockers': ['Fresh running SNO/GitOps baseline and independently verified node key pins',
                         'Independent guest key binding and separate staging / CSR / confirmation permissions',
                         'Three-node runtime capacity and HA gateway/DNS/routing qualification'],
            'boundary': 'No nodes added, CSR approvals, network changes or topology transition. Separate staging and confirmation authorizations remain closed.',
        }
        data['project']['next'] = 'Review blocked GITOPS-01 preparation. Decide whether to authorize boot staging only, then independently bind guest keys and qualify capacity/routing; CSR approval and topology confirmation stay separately gated.'
    stage_path = project_root / 'lab/gitops-01-staging.json'
    if stage_path.exists():
        stage = json.loads(stage_path.read_text())
        nodes = stage['nodes']
        if (stage['case_status'] != 'Not run' or type(stage['csr_approvals_issued']) is not int or stage['csr_approvals_issued'] != 0
                or stage['topology_confirmed'] is not False or len(nodes) != 2
                or [node['name'] for node in nodes] != ['master-1', 'master-2']
                or any(type(node['created']) is not bool or node['state'] not in ('Not created', 'Running', 'Shut off') for node in nodes)
                or any(node['created'] == (node['state'] == 'Not created') for node in nodes)
                or not isinstance(stage['blockers'], list)):
            raise ValueError('Boot-stage binding cannot imply a transition or approval verdict')
        if stage['status'] not in ('Boot staged; join gated', 'Blocked'):
            raise ValueError('Unknown boot-stage result')
        if stage['status'] == 'Boot staged; join gated' and not all(node['created'] and node['kvm_verified'] for node in nodes):
            raise ValueError('Boot-stage result lacks both created KVM guests')
        data['preparation'] = {
            'status': stage['status'], 'observed_at': stage['observed_at'], 'staging': True,
            'contract': 'Exploratory · 30-minute convergence starts only at confirmed CLI invocation · outages measured, no outage SLA',
            'capacity': stage['resource_scope'], 'detail': stage['detail'],
            'blockers': stage['blockers'],
            'boundary': 'CSR approval commands issued: 0. Topology confirmation: not invoked. HA gateway routing is unqualified. All 15 transition cases remain Not run.',
        }
        if 'http' in stage:
            probe = stage['http']
            fields = ('recorded_samples', 'successful_samples', 'failed_requests', 'content_mismatches', 'missed_schedule_slots')
            if (any(type(probe[key]) is not int or probe[key] < 0 for key in fields)
                    or probe['successful_samples'] + probe['failed_requests'] != probe['recorded_samples']
                    or probe['content_mismatches'] > probe['failed_requests']):
                raise ValueError('Inconsistent stage HTTP observation')
            data['preparation']['detail'] += f" Boot HTTP: {probe['successful_samples']:,}/{probe['recorded_samples']:,} expected recorded responses; {probe['failed_requests']} failures, {probe['content_mismatches']} content mismatches, {probe['missed_schedule_slots']} missed slots. " + probe['closure'] + '.'
        data['new_nodes'] = [{'state': ('Created · parked' if node['state'] == 'Shut off' else 'Created · running')
                               if node['created'] else 'Not created'} for node in nodes]
        data['project']['next'] = stage['next_action']
        data['sno']['detail'] = 'Existing 8-vCPU / 24-GiB SNO preserved. ' + stage['topology_detail']
    diagnostic_path = project_root / 'lab/gitops-01-diagnostics.json'
    if diagnostic_path.exists():
        diagnostic = json.loads(diagnostic_path.read_text())
        cluster = diagnostic['cluster']
        handoff = diagnostic['ssh_handoff']
        pending = diagnostic['pending_csrs']
        if (diagnostic['status'] != 'Diagnosis complete; recovery blocked'
                or diagnostic['case_status'] != 'Not run'
                or type(diagnostic['csr_approvals_issued']) is not int or diagnostic['csr_approvals_issued'] != 0
                or diagnostic['topology_confirmed'] is not False
                or cluster['current_health_qualified'] is not False
                or cluster['registered_nodes'] != 1
                or diagnostic['sno_client_certificate']['expired_at_observation'] is not True
                or handoff['status'] != 'Verified' or handoff['guests'] != 2
                or any(handoff[field] is not True for field in ('read_only_offline', 'strict_authenticated_access', 'disk_stats_unchanged'))
                or type(pending['total']) is not int or pending['total'] != 5
                or pending['per_node'] != {'master-0': 1, 'master-1': 2, 'master-2': 2}
                or pending['independent_pending_key_binding'] != 'Unestablished'
                or not diagnostic['observed_at'] or not diagnostic['blockers']):
            raise ValueError('Diagnostic binding is incomplete or implies unauthorized qualification')
        data['project']['observed_at'] = diagnostic['observed_at']
        data['project']['milestone'] = 'Trusted guest diagnosis complete; certificate recovery blocked'
        data['project']['next'] = diagnostic['next_action']
        data['sno'] = {'state': 'Recovery blocked', 'detail': diagnostic['detail']}
        data['qualification'] = {'status': 'Current health unqualified',
                                'detail': 'Expired SNO kubelet client certificate. Last Ready heartbeat: ' + cluster['ready_heartbeat_utc'] + '. Earlier prerequisite passes remain historical.'}
        historical_gitops = next(operator for operator in data['operators'] if operator['name'] == 'GitOps')
        historical_gitops['fixture_status'] = 'Historical fixture pass · exploratory'
        historical_gitops['detail'] = 'Earlier non-HA Application was Synced/Healthy; 600/600 HTTP responses passed. Current health unqualified; transition cases Not run.'
        data['gitops']['status'] = 'Current health unqualified'
        data['gitops']['detail'] = 'Earlier pinned non-HA fixture passed. No fresh Synced/Healthy or HTTP verdict during certificate failure.'
        data['preparation'].update(status=diagnostic['status'], observed_at=diagnostic['observed_at'], diagnostics=True,
                                   detail=diagnostic['detail'], blockers=diagnostic['blockers'],
                                   boundary='CSR approval commands issued: 0. No recovery, policy change or topology confirmation. All 15 transition cases remain Not run.')
        data['diagnostics'] = {'ssh_handoff': '2/2 verified with strict SSH', 'pending_client_csrs': pending['total'],
                               'sno_certificate_expiry': diagnostic['sno_client_certificate']['not_after_utc'],
                               'ready_heartbeat': cluster['ready_heartbeat_utc'], 'observed_at': diagnostic['observed_at']}
        for task in data['tasks']:
            if task['key'] == 'OCPEDGE-3185':
                task['detail'] = TASK_DETAILS['3185']
    enrollment = enrollment_record(project_root)
    if enrollment:
        data['enrollment'] = enrollment
        data.pop('preparation', None)
        data.pop('diagnostics', None)
        data['project']['observed_at'] = enrollment['observed_at']
        data['project']['milestone'] = 'Three control planes enrolled; final snapshot passed and lab parked'
        data['project']['next'] = enrollment['next']
        data['qualification'] = {'status': 'Passed Nov 11 snapshot · lab now parked',
                                 'detail': 'Three fresh Ready control planes; healthy completed pinned release and master pool. This dated snapshot is not live health.'}
        data['gitops'] = {'status': 'Synced / Healthy at Nov 11 snapshot',
                          'detail': 'Exploratory non-HA Application · pinned revision and image · restricted-v2. Declared 5.1 support remains unestablished.',
                          'compatibility': data['gitops']['compatibility']}
        data['new_nodes'] = enrollment['enrolled_nodes']
        data['sno'] = {'state': 'Three control planes enrolled · parked',
                       'detail': 'Existing cluster and node identities preserved. Final Nov 11 platform snapshot passed; all three guests and host were cleanly stopped.'}
        data['enrollment']['http']['historical_fixture'] = {
            'samples': data['http']['samples'], 'successful_samples': data['http']['successful_samples'],
            'finished_at': data['http']['finished_at'], 'status': data['http']['status']}
        for task in data['tasks']:
            if task['key'] in ('OCPEDGE-3185', 'OCPEDGE-3187', 'OCPEDGE-3188'):
                task['detail'] = TASK_DETAILS[task['key'].removeprefix('OCPEDGE-')]
    data['revision'] = revision(data)
    return data


def status(force=False):
    with LOCK:
        if not force and CACHE['data'] and time.monotonic() - CACHE['at'] < 55:
            return CACHE['data']
        base = json.loads((ROOT / 'dist/status.json').read_text())
        data = refresh_host(base)
        data['mode'] = 'local-live'
        CACHE.update(at=time.monotonic(), data=data)
        return data


class Handler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path.split('?')[0] != '/api/status':
            return super().do_GET()
        payload = json.dumps(status(force='force=1' in self.path)).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--snapshot', action='store_true')
    parser.add_argument('--project-root', type=Path, default=ROOT.parents[1])
    args = parser.parse_args()
    if args.snapshot:
        destination = ROOT / 'dist/status.json'
        previous = json.loads(destination.read_text())
        data = project_record(args.project_root, previous)
        data['jira'], data['tasks'] = jira_statuses(previous)
        data = refresh_host(data)
        data['revision'] = revision(data)
        temporary = destination.with_suffix('.tmp')
        temporary.write_text(json.dumps(data, indent=2) + '\n')
        temporary.replace(destination)
        print('Sanitized project record updated. AWS verified:', not data['host'].get('error'), '; Jira verified:', not data['jira'].get('error'))
    else:
        print(f'Local monitor: http://127.0.0.1:{args.port}', flush=True)
        ThreadingHTTPServer(('127.0.0.1', args.port), partial(Handler, directory=str(ROOT / 'dist'))).serve_forever()
