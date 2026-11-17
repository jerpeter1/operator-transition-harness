"""Independent fresh HA continuation check; no original receipt overwritten."""
from pathlib import Path
import sys,os,json,hashlib,datetime as dt,copy
from types import SimpleNamespace
os.umask(0o077)
base=Path('/home/ec2-user/lvms-full-20261116-policy1');w=base/'case-window-03'
sys.path.insert(0,str(base/'case-post-v5'))
sys.path.insert(0,str(Path(__file__).parent))
from lvms_primary_final_audit import *
import lvms_resume_guest_map as resumed_guest
source=base/'case-post-v5'
require(digest((source/'source-manifest.json').read_bytes())=='5dcbb0578a843f3795259c3f4469f21110097856a7419cd64614a862b4aacc7c','Frozen v5 manifest changed')
for name,sha in json.loads((source/'source-manifest.json').read_bytes())['files_sha256'].items():
    require(digest((source/name).read_bytes())==sha,'Frozen v5 source changed')
plan=park.read_json(base/'plan.json','Plan');now=dt.datetime.now(dt.timezone.utc)
window=park.read_json(w/'window.json','Window')
require(now < dt.datetime.fromisoformat(window['preparation_cutoff_utc']),'Case preparation cutoff reached')
require(Path('/proc/sys/kernel/random/boot_id').read_text().strip()==window['host_boot_id'],'Host boot changed')
ready=park.read_json(w/'await-resumed-ha/result.json','Fresh HA result');require(ready['exit']==0,'HA not ready')
args=SimpleNamespace(platform_receipt=ready['platform_receipt'])
boot=park.read_json(w/'ha-resume-boot-v2-result.json','Fresh exact boot result')
require(boot['old_guests_remain_off'] is True and boot['permanent_firewall_unchanged'] is True,'Boot result not qualified')
prestart=park.read_json(w/'ha-resume-boot-v2-prestart-capture.json','Fresh preboot capture')
require(prestart['window_sha256']==digest((w/'window.json').read_bytes()),'Preboot window changed')
mount=park.json_command(['findmnt','--json','-T',plan['pool_root'],'-o','SOURCE,TARGET,FSTYPE,UUID,OPTIONS'])['filesystems'][0]
require(mount['target']==plan['pool_root'] and mount['fstype']=='xfs' and mount['uuid']=='d393b43f-74f5-4258-a062-0ec58abafaf6' and 'rw' in mount['options'].split(','),'Fresh mounted pool identity differs')
serial=park.command(['lsblk','-ndo','SERIAL',mount['source']]).strip()
require(serial=='vol0feed281b9c216829','Fresh pool EBS serial differs')
for name in ('ostest_master_0','ostest_master_1','ostest_master_2'):
    require(park.command(['sudo','virsh','domstate',name]).strip()=='shut off','Old guest running')
archive_name='primary-final-archive-20261117T012126545560Z.jsonl'
receipts=check_case_receipts(base,plan,archive_name)
resume_pool_binding=verify_resume_pool_binding(base,plan,live=False)
platform_proof = added.verify_platform(base, plan, args.platform_receipt, now, max_age=300)
volume = added.live_original(base, plan)
oc = ['oc', '--kubeconfig=' + str(base / 'install/auth/kubeconfig'), '--request-timeout=20s']
def get(kind, name=None, namespace=None):
    return park.json_command(oc + ['get', kind] + ([name] if name else []) +
                             (['-n', namespace] if namespace else []) + ['-o', 'json'])
nodes_raw = get('nodes')['items']
nodes = validate_actual_nodes(plan, nodes_raw, receipts['admissions'])
cluster = get('lvmcluster', 'operator-lab', 'openshift-lvm-storage')
statuses = validate_singleton(plan, cluster)
initial_receipt = park.read_json(base / 'initial-device-20261116T202217626684Z-qualified.json',
                                 'Original initial-device admission')
expected_paths = {'master-0': initial_receipt['guest']['device']['resolved_path']}
for i in (1, 2):
    expected_paths[f'master-{i}'] = receipts['admissions'][i]['live_blank_and_policy']['capture']['device']['resolved_path']
topology.validate_class_devices(statuses, expected_paths)
etcd = [park.json_command(oc + ['exec', '-n', 'openshift-etcd', 'etcd-master-0', '-c', 'etcd', '--',
    'etcdctl', '--dial-timeout=5s', '--command-timeout=8s'] + tail) for tail in
    (['member', 'list', '-w', 'json'], ['endpoint', 'health', '--cluster', '-w', 'json'])]
import lvms_platform_capture as platform
require(not platform.exact_etcd(etcd[0], etcd[1], plan['nodes']),
        'Fresh live etcd proof does not show exactly the three planned healthy voters')
candidate_path = base / 'olm-setup-source-v2/release-candidate.json'
candidate = lvms_operator_install.binding(candidate_path)
runtime_receipt_path = select_latest_runtime_receipt(base.glob('operator-runtime-*-qualified.json'))
runtime_summary = park.read_json(runtime_receipt_path, 'Latest operator runtime qualified receipt')
capture_path = Path(runtime_summary.get('capture', ''))
require(capture_path.parent == base and not capture_path.is_symlink() and
        digest(park.read_plain_bytes(capture_path, 'Operator runtime raw capture')) ==
        runtime_summary.get('capture_sha256'),
        'Operator runtime receipt does not bind its raw capture')
saved_operator_capture = park.read_json(capture_path, 'Operator runtime raw capture')
approval = park.read_json(base / 'olm-approve-intent.json', 'Pinned operator approval intent')
approval_result = park.read_json(base / 'olm-approve-result.json', 'Pinned operator approval result')
require(approval_result.get('exit') == 0 and
        saved_operator_capture.get('approval_intent_sha256') == digest(
            park.read_plain_bytes(base / 'olm-approve-intent.json', 'Operator approval intent')) and
        saved_operator_capture.get('expected_csv') == approval.get('resolved_csv') and
        saved_operator_capture.get('plan', {}).get('metadata', {}).get('uid') ==
            approval.get('plan', {}).get('metadata', {}).get('uid') and
        saved_operator_capture.get('plan', {}).get('spec', {}).get('approved') is True and
        saved_operator_capture.get('plan', {}).get('status', {}).get('phase') == 'Complete',
        'Operator runtime capture is not bound to the successful exact native approved plan')
expected_csv = saved_operator_capture['expected_csv']
saved_runtime = lvms_operator_runtime.evaluate(candidate, expected_csv, saved_operator_capture['csv'],
    saved_operator_capture['deployment'], saved_operator_capture['replicasets'],
    saved_operator_capture['pods'], saved_operator_capture['node'])
require(saved_runtime.get('assessment') == 'Operator snapshot qualified' and
        saved_operator_capture.get('assessment') == saved_runtime and
        runtime_summary.get('assessment') == 'Operator snapshot qualified' and
        runtime_summary.get('csv_uid') == saved_runtime.get('csv_uid'),
        'Retained operator runtime receipt is not bound to the approved pinned CSV/image provenance')
expected_deployments = expected_csv.get('spec', {}).get('install', {}).get('spec', {}).get('deployments', [])
require(len(expected_deployments) == 1, 'Approved bundle does not bind exactly one manager Deployment')
operator_ns = candidate['installation_namespace']
current_csv = get('clusterserviceversion', candidate['csv'], operator_ns)
current_deployment = get('deployment', expected_deployments[0]['name'], operator_ns)
current_replicasets = get('replicasets', namespace=operator_ns)['items']
current_operator_pods = get('pods', namespace=operator_ns)['items']
approved_plan = approval['plan']
current_plan = get('installplan', approved_plan['metadata']['name'], operator_ns)
require(current_plan.get('metadata', {}).get('uid') == approved_plan['metadata'].get('uid') and
        current_plan.get('spec', {}).get('approved') is True and
        current_plan.get('status', {}).get('phase') == 'Complete',
        'Current native InstallPlan is not the exact completed approved plan')
manager_node_name = owned_manager_node(current_deployment, current_replicasets,
                                        current_operator_pods, operator_ns, nodes)
live_operator_capture = {'expected_csv': expected_csv, 'csv': current_csv,
    'deployment': current_deployment, 'replicasets': current_replicasets,
    'pods': current_operator_pods, 'node': nodes[manager_node_name],
    'install_plan': current_plan,
    'observed_utc': dt.datetime.now(dt.timezone.utc).isoformat()}
operator = lvms_operator_runtime.evaluate(candidate, expected_csv, current_csv,
    current_deployment, current_replicasets, current_operator_pods, nodes[manager_node_name])
require(operator.get('assessment') == 'Operator snapshot qualified' and
        operator.get('csv_uid') == saved_runtime.get('csv_uid'),
        'Current pinned operator CSV/owned manager image/readiness is not qualified')
image_binding = added.workload_image_binding(base)
workload_pods = get('pods', namespace='operator-lab-lvms')['items']
actual_images = {}
for app in ('lvms-io', 'lvms-reader'):
    actual_images[app] = validate_workload_pod(workload_pods, app, plan['run'], image_binding, 'master-0')
host = collect_host(plan)
addition_receipts = {i: park.read_json(base / receipts['admissions'][i]['device_receipt_filename'],
                     'Added-node device receipt') for i in (1, 2)}
added_os_backings = validate_added_os_backings(base, plan, receipts['admissions'], host)
# Only in-memory device-number translation, bound to the complete preboot map.
rebinds = {}
for i in (1, 2):
    candidate = addition_receipts[i]['host']['candidate']
    saved = prestart['host_capture']['backing_file_metadata'][candidate['path']]
    current = next(x for x in host['stat'] if x['path'] == candidate['path'])
    require(saved['inode'] == candidate['inode'] == current['inode'] and
            current['device'] == saved['device'] and current['mode'] == saved['mode'],
            'Fresh added data backing differs from independently qualified preboot mapping')
    rebinds[str(i)] = {'old_device': candidate['device'], 'current_device': current['device'], 'inode': current['inode']}
    candidate['device'] = current['device']
host_expected = validate_host_map(plan, initial_receipt, receipts['admissions'], addition_receipts,
                                  host['domains'], host['stat'], host['qemu'], resume_pool_binding,
                                  added_os_backings)
host['resume_pool_binding'] = resume_pool_binding
host['added_os_backings'] = added_os_backings
guest = {}
for i, planned in enumerate(plan['nodes']):
    capture = collect_guest(plan, i, nodes[planned['hostname']])
    validate_guest_boot_binding(capture, nodes[planned['hostname']])
    park.save_exclusive(w/('resumed-guest-'+str(i)+'-raw.json'),capture)
    expected_handles = [volume['capture']['pv']['spec']['csi']['volumeHandle']] if i == 0 else ([park.read_json(base/'lvms02-master-1-capture.json','Preserved first-probe capture')['pv']['spec']['csi']['volumeHandle']] if i == 1 else [])
    guest[planned['hostname']] = resumed_guest.validate_guest_map(capture, planned, i, expected_handles)
    host.setdefault('guest_raw', {})[planned['hostname']] = capture
raw={'captured_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'host':host,'nodes':nodes_raw,'cluster':cluster,'current_etcd':etcd,'original_volume_capture':volume['capture'],'live_operator_capture':live_operator_capture,'workload_pods':workload_pods,'preboot_device_rebinds':rebinds,'current_pool_mount':mount,'current_pool_serial':serial}
name='resumed-ha-live-check-'+dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
park.save_exclusive(w/(name+'-raw.json'),raw)
result={'assessment':'Observed','scope':'Fresh HA continuation runtime/policy/disk/volume check; original LVMS01 remains frozen','observed_utc':raw['captured_utc'],'platform_receipt':args.platform_receipt,'preboot_device_rebinds':rebinds,'raw_filename':name+'-raw.json','raw_sha256':digest((w/(name+'-raw.json')).read_bytes()),'guest_storage':guest,'operator':operator,'original_volume_identity':volume['identity'],'workload_actual_images':actual_images,'timing_verdict':'Not graded'}
park.save_exclusive(w/(name+'.json'),result)
print(json.dumps({'assessment':'Observed','receipt':name+'.json','platform_receipt':args.platform_receipt}))
