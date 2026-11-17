"""Bind actual fresh runtime and kernel-RO receipts for cleanup; no API actions."""
from pathlib import Path
import argparse,datetime as dt,hashlib,json,os
from cleanup08_bridge_inputs import historical_bridge_bindings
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

b=Path('/home/ec2-user/lvms-full-20261116-policy1');w=b/'case-window-08';parser=argparse.ArgumentParser();parser.add_argument('--runtime-receipt',required=True);parser.add_argument('--original-receipt',required=True);parser.add_argument('--added-receipt',required=True);args=parser.parse_args()
sha=lambda raw:hashlib.sha256(raw).hexdigest()
def require(ok,message):
 if not ok:raise ValueError(message)
def direct(parent,name):
 require(Path(name).name==name and name not in ('','.','..'),'Receipt must be a direct filename');p=parent/name;require(p.is_file() and not p.is_symlink(),'Receipt must be a regular nonlink');return p
runtime_path=direct(w,args.runtime_receipt);original_path=direct(b,args.original_receipt);added_path=direct(w,args.added_receipt)
runtime=json.loads(runtime_path.read_bytes());original=json.loads(original_path.read_bytes());added=json.loads(added_path.read_bytes());window=json.loads((w/'window.json').read_bytes());now=dt.datetime.now(dt.timezone.utc);boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip()
require(window['window_id']=='case-window-08' and window['host_boot_id']==boot and now<dt.datetime.fromisoformat(window['preparation_cutoff_utc']),'Current cleanup window/boot/cutoff differs')
for value in (runtime,original,added):
 require(value['assessment']=='Observed' and value['host_boot_id']==boot and value['window_sha256']==sha((w/'window.json').read_bytes()),'A fresh actual receipt belongs to a different window/host')
 require(0<=(now-dt.datetime.fromisoformat(value['observed_utc'])).total_seconds()<=300,'Actual source receipt is stale')
require(runtime['phase']==original['phase']==added['phase']=='before','Only before-cleanup observations can authorize cleanup')
require(runtime['boot_result_sha256']==sha((w/'ha-resume-boot-result.json').read_bytes()),'Runtime resume binding changed')
require(set(runtime['current_node_boot_ids'])=={'master-0','master-1','master-2'} and all(runtime['current_node_boot_ids'].values()),'Runtime current node boot identities incomplete')
require(original['acknowledged_records']==10524 and original['bad_sequences']==[] and original['missing_acknowledged_sequences']==[],'Original acknowledged data did not verify')
archive_path=direct(b,original['archive_filename']);binding=json.loads(archive_path.with_suffix('.binding.json').read_bytes())
require(sha(archive_path.read_bytes())==original['archive_sha256']==binding['archive_sha256'] and binding['readonly_mount']['readonly'] is True and binding['readonly_mount']['uid']>0 and binding['pod_uid']==runtime['workload_actual_images']['lvms-reader']['pod_uid'],'Current archive/actual kernel-RO reader binding differs')
require(set(added['nodes'])=={'1','2'},'Both existing added volumes must be read')
for index in (1,2):
 entry=added['nodes'][str(index)];saved=json.loads((b/f'lvms02-master-{index}-capture.json').read_bytes())
 require(entry['records']==30 and entry['data_sha256']==saved['data_sha256'] and entry['identity']['verdict']=='Observed' and entry['mount_before']==entry['mount_after'] and entry['mount_before']['ro'] is True and entry['mount_before']['uid']>0,'Existing added-node RO data/identity proof differs')
 require(entry['node_boot_id']==runtime['current_node_boot_ids']['master-'+str(index)],'Added Node boot changed between runtime and data proof')
platform_path=direct(b,runtime['platform_receipt']);platform=json.loads(platform_path.read_bytes());require(platform['snapshot_prerequisites_pass'] is True and platform['expected_nodes']==3 and platform['failures']==[],'Qualified exact-three-node platform proof missing')
oldest=min(dt.datetime.fromisoformat(value['observed_utc']) for value in (runtime,original,added));proof={'schema':'lvms08-cleanup-continuity-v1','run':window['run'],'observed_utc':oldest.isoformat(),'assembled_utc':now.isoformat(),'host_boot_id':boot,'window_sha256':sha((w/'window.json').read_bytes()),'boot_result_sha256':sha((w/'ha-resume-boot-result.json').read_bytes()),'current_node_boot_ids':runtime['current_node_boot_ids'],'producer_sha256':sha(Path(__file__).read_bytes())}
for role,path in [('platform_receipt',platform_path),('runtime_receipt',runtime_path),('original_readonly_receipt',original_path),('added_readonly_receipt',added_path)]:proof[role+'_filename']=path.name;proof[role+'_sha256']=sha(path.read_bytes())
proof.update(historical_bridge_bindings(b))
name='cleanup08-continuity-'+now.strftime('%Y%m%dT%H%M%S%fZ')+'.json'
with (w/name).open('x') as f:json.dump(proof,f,indent=2)
print(json.dumps({'assessment':'Fresh cleanup continuity bound','receipt':name,'sha256':sha((w/name).read_bytes()),'oldest_observed_utc':proof['observed_utc']}))
