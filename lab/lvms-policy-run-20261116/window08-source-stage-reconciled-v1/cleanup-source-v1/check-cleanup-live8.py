"""Independent fresh HA continuation check; no original receipt overwritten."""
from pathlib import Path
import sys,os,json,hashlib,datetime as dt,copy,argparse
from types import SimpleNamespace
os.umask(0o077)

# Window08 300-GiB growth gate — must be present before any live mutation; not a separate previous boot
GROWTH_RECEIPT = 'lvms-retained-pool-growth-window08-receipt.json'
GROWTH_HOST_BOOT = '1ee01b00-bae0-447d-92fb-f916ba41cfb1'
def _require_growth_gate():
    p = BASE / GROWTH_RECEIPT if 'BASE' in globals() else Path('/home/ec2-user/lvms-full-20261116-policy1') / GROWTH_RECEIPT
    if not p.is_file() or p.is_symlink():
        raise ValueError('Window08 growth receipt missing: ' + GROWTH_RECEIPT)
    import json as _js
    r = _js.loads(p.read_bytes())
    if r.get('host_boot_id') != GROWTH_HOST_BOOT or r.get('new_size_gib') != 300 or r.get('old_size_gib') != 200:
        raise ValueError('Window08 growth receipt must bind 200→300 on host ' + GROWTH_HOST_BOOT + ' (same as current Window08 boot)')
    # Also require closed unqualified Window07 epoch still pinned
    q = (BASE / 'lvms-policy-run-20261116/closed-window07-inputs-v1.json') if 'BASE' in globals() else None
    if q is not None and q.is_file():
        import hashlib as _hl
        if _hl.sha256(q.read_bytes()).hexdigest() != 'e69c594d0fdfbdb071267469a0f9fefbf6b068bfd0652c8d8ec37e72c1c59f6b':
            raise ValueError('Closed Window07 inputs hash changed for Window08')

base=Path('/home/ec2-user/lvms-full-20261116-policy1');w=base/'case-window-08'
parser=argparse.ArgumentParser();parser.add_argument('--phase',choices=('before','after'),default='before');parser.add_argument('--platform-receipt');cli=parser.parse_args()
source=base/'case-negative-window03-v3';own=Path(__file__).resolve().parent
window_bootstrap=json.loads((w/'window.json').read_bytes())
manifest_path=own/'source-manifest.json';manifest_raw=manifest_path.read_bytes()
if hashlib.sha256(manifest_raw).hexdigest()!=window_bootstrap['cleanup_source_manifest_sha256']:
    raise ValueError('Cleanup producer source manifest differs from the reviewed window binding')
own_hashes=json.loads(manifest_raw)['files_sha256']
for filename,expected_sha in own_hashes.items():
    target=own/filename
    if Path(filename).name!=filename or target.is_symlink() or hashlib.sha256(target.read_bytes()).hexdigest()!=expected_sha:
        raise ValueError('Cleanup producer/helper source changed: '+filename)
frozen_manifest=source/'source-manifest.json'
if hashlib.sha256(frozen_manifest.read_bytes()).hexdigest()!='122310f3e06cb4cdf172bce7f031da54e6833130971247129229188d5d0e0fcf':
    raise ValueError('Frozen negative-case v3 manifest changed')
for filename,expected_sha in json.loads(frozen_manifest.read_bytes())['files_sha256'].items():
    target=source/filename
    if Path(filename).name!=filename or target.is_symlink() or hashlib.sha256(target.read_bytes()).hexdigest()!=expected_sha:
        raise ValueError('Frozen negative-case v3 source changed: '+filename)
sys.path=[str(source),str(own)]+[item for item in sys.path if item not in (str(source),str(own))]
import lvms_primary_final_audit as frozen_audit
from lvms_primary_final_audit import *
import lvms_negative_case_window03_v3 as negative
import lvms03_supplemental_offline as supplemental
import lvms_resume_guest_map as resumed_guest
for module,filename in ((frozen_audit,'lvms_primary_final_audit.py'),(negative,'lvms_negative_case_window03_v3.py')):
    require(Path(module.__file__).resolve()==(source/filename).resolve(),'Frozen runtime import came from an unexpected directory: '+filename)
for module,filename in ((supplemental,'lvms03_supplemental_offline.py'),(resumed_guest,'lvms_resume_guest_map.py')):
    require(Path(module.__file__).resolve()==(own/filename).resolve() and digest(Path(module.__file__).read_bytes())==own_hashes[filename],'Cleanup helper import differs from the reviewed adjacent source: '+filename)
plan=park.read_json(base/'plan.json','Plan');now=dt.datetime.now(dt.timezone.utc)
window=park.read_json(w/'window.json','Window')
require((now < dt.datetime.fromisoformat(window['preparation_cutoff_utc'])) if cli.phase=='before' else (dt.datetime.fromisoformat(window['deadline_utc'])-now).total_seconds()>=600,'Cleanup runtime phase lacks its protected stop reserve')
require(Path('/proc/sys/kernel/random/boot_id').read_text().strip()==window['host_boot_id'],'Host boot changed')
ready=park.read_json(w/'await-resumed-ha/result.json','Fresh HA result');require(ready['exit']==0,'HA not ready')
args=SimpleNamespace(platform_receipt=cli.platform_receipt or ready['platform_receipt'])
boot=park.read_json(w/'ha-resume-boot-result.json','Fresh exact boot result')
require(boot['old_guests_remain_off'] is True and boot['permanent_firewall_unchanged'] is True,'Boot result not qualified')
prestart=park.read_json(w/'ha-resume-boot-prestart-capture.json','Fresh preboot capture')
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
def capture_readonly(argv, timeout=30):
    command=negative.run_capture(argv,timeout=timeout)
    stamp=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'-'+os.urandom(6).hex()
    park.save_exclusive(w/('cleanup-runtime-command-'+stamp+'-raw.json'),command)
    require(command.get('exit')==0,'Read-only capture command failed; full raw response retained')
    return json.loads(command['stdout'])
def get(kind, name=None, namespace=None):
    return capture_readonly(oc + ['get', kind] + ([name] if name else []) +
                             (['-n', namespace] if namespace else []) + ['-o', 'json'])
def collect_guest(plan,index,node):
    planned=plan['nodes'][index]
    ssh=['ssh','-F','/dev/null','-i','/home/ec2-user/.ssh/id_rsa','-o','IdentitiesOnly=yes',
        '-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','HostKeyAlgorithms=ssh-ed25519',
        '-o','UserKnownHostsFile='+str(base/f'known_hosts.master-{index}'),
        '-o','HostKeyAlias='+plan['run']+f'-master-{index}','-o','ConnectTimeout=10','core@'+planned['ip']]
    remote=['sudo','python3','-c','import base64;exec(base64.b64decode('+repr(__import__('base64').b64encode(guest_probe_code(index).encode()).decode())+'))']
    return capture_readonly(ssh+[__import__('shlex').join(remote)],timeout=90)
nodes_raw = get('nodes')['items']
nodes = validate_actual_nodes(plan, nodes_raw, receipts['admissions'])
cluster = get('lvmcluster', 'operator-lab', 'openshift-lvm-storage')
supplement = supplemental.evaluate(base, base/'case-negative-window03-v3', 'lvms03-case-raw-20261117T025309111219Z.json', 'lvms03-case-result-20261117T025309132797Z.json')
require(supplement['assessment']=='SupplementalObserved','Historical separate negative audit did not reproduce')
frozen_negative_raw=park.read_json(base/'lvms03-case-raw-20261117T025309111219Z.json','Frozen negative raw')
require(cluster['metadata']['uid']==frozen_negative_raw['cluster_after']['metadata']['uid'],'Current singleton UID differs from the retained case')
if cli.phase=='before':
    require(cluster['spec']==frozen_negative_raw['cluster_after']['spec'],'Current singleton differs from the exact retained negative-case spec')
    negative_state=supplemental.supplemental_negative_status(negative,cluster,'master-2',negative.original_status_projection(cluster))
else:
    frozen_intent=park.read_json(base/'lvms03-start-intent.json','Frozen original negative intent')
    require(cluster['spec']==frozen_intent['initial_spec'],'Cleanup did not restore the exact original spec')
    validate_singleton(plan,cluster)
    negative_state={'scope':'Fresh post-cleanup observation','original_spec_restored':True,'aggregate_state':cluster['status']['state']}

initial_receipt = park.read_json(base / 'initial-device-20261116T202217626684Z-qualified.json',
                                 'Original initial-device admission')
expected_paths = {'master-0': initial_receipt['guest']['device']['resolved_path']}
for i in (1, 2):
    expected_paths[f'master-{i}'] = receipts['admissions'][i]['live_blank_and_policy']['capture']['device']['resolved_path']
negative.validate_original_status(cluster, expected_paths)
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
resources_raw=negative.api_snapshot(base)
park.save_exclusive(w/('cleanup-runtime-resources-'+dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'-raw.json'),resources_raw)
host = collect_host(plan)
park.save_exclusive(w/('cleanup-runtime-host-'+dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'-raw.json'),host)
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
attempt_stamp=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
for i, planned in enumerate(plan['nodes']):
    capture = collect_guest(plan, i, nodes[planned['hostname']])
    park.save_exclusive(w/('cleanup-runtime-guest-'+attempt_stamp+'-'+str(i)+'-raw.json'),capture)
    validate_guest_boot_binding(capture, nodes[planned['hostname']])
    expected_handles = [volume['capture']['pv']['spec']['csi']['volumeHandle']] if i == 0 else [park.read_json(base/('lvms02-master-'+str(i)+'-capture.json'),'Preserved added-probe capture')['pv']['spec']['csi']['volumeHandle']]
    guest[planned['hostname']] = resumed_guest.validate_guest_map(capture, planned, i, expected_handles)
    host.setdefault('guest_raw', {})[planned['hostname']] = capture
raw={'phase':cli.phase,'captured_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'host':host,'resources':resources_raw,'nodes':nodes_raw,'cluster':cluster,'current_etcd':etcd,'original_volume_capture':volume['capture'],'live_operator_capture':live_operator_capture,'workload_pods':workload_pods,'preboot_device_rebinds':rebinds,'current_pool_mount':mount,'current_pool_serial':serial}
name='cleanup-ha-live-check-'+dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
park.save_exclusive(w/(name+'-raw.json'),raw)
result={'schema':'lvms-ha-cleanup-runtime-v1','assessment':'Observed','phase':cli.phase,'producer_sha256':digest(Path(__file__).read_bytes()),'window_sha256':digest((w/'window.json').read_bytes()),'boot_result_sha256':digest((w/'ha-resume-boot-result.json').read_bytes()),'prestart_sha256':digest((w/'ha-resume-boot-prestart-capture.json').read_bytes()),'frozen_manifest_sha256':digest((source/'source-manifest.json').read_bytes()),'guest_map_source_sha256':digest(Path(resumed_guest.__file__).read_bytes()),'host_boot_id':window['host_boot_id'],'current_node_boot_ids':{name:proof['node_boot_id'] for name,proof in guest.items()},'policy_sha256':POLICY_SHA,'operator_image':negative.OPERATOR_IMAGE,'workload_image':added.IMAGE,'workload_image_binding':image_binding,'workload_image_binding_sha256':image_binding['binding_sha256'],'guest_inventory_known':True,'disk_inventory_known':True,'csi_handle_inventory_known':True,'negative_status':negative_state,'historical_negative_supplement':{'assessment':supplement['assessment'],'original_raw_sha256':supplement['input_sha256']['lvms03-case-raw-20261117T025309111219Z.json']},'scope':'Fresh cleanup-only HA/runtime/policy/disk/volume check with the retained negative class; original cases stay frozen','observed_utc':raw['captured_utc'],'platform_receipt':args.platform_receipt,'preboot_device_rebinds':rebinds,'raw_filename':name+'-raw.json','raw_sha256':digest((w/(name+'-raw.json')).read_bytes()),'guest_storage':guest,'operator':operator,'original_volume_identity':volume['identity'],'workload_actual_images':actual_images,'timing_verdict':'Not graded'}
park.save_exclusive(w/(name+'.json'),result)
print(json.dumps({'assessment':'Observed','receipt':name+'.json','platform_receipt':args.platform_receipt}))
