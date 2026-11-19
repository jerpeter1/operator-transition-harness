"""Preview/create only two supplemental RO Pods on the existing added volumes."""
from pathlib import Path
import argparse,copy,datetime as dt,hashlib,json,os,subprocess,sys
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

b=Path('/home/ec2-user/lvms-full-20261116-policy1');w=b/'case-window-08';s=b/'case-negative-window03-v3'
sys.path.insert(0,str(s));import lvms_added_probes as a
parser=argparse.ArgumentParser();parser.add_argument('--runtime-receipt',required=True);parser.add_argument('--apply',action='store_true');parser.add_argument('--preview');args=parser.parse_args()
sha=lambda raw:hashlib.sha256(raw).hexdigest()
window=json.loads((w/'window.json').read_bytes());plan=json.loads((b/'plan.json').read_bytes())
a.require(window['window_id']=='case-window-08' and Path('/proc/sys/kernel/random/boot_id').read_text().strip()==window['host_boot_id'],'Current cleanup host/window differs')
a.require(Path(args.runtime_receipt).name==args.runtime_receipt,'Runtime receipt must be a direct window filename')
runtime_path=w/args.runtime_receipt;runtime=json.loads(runtime_path.read_bytes());now=dt.datetime.now(dt.timezone.utc)
a.require(runtime['assessment']=='Observed' and runtime['phase']=='before' and runtime['window_sha256']==sha((w/'window.json').read_bytes()) and runtime['host_boot_id']==window['host_boot_id'] and 0<=(now-dt.datetime.fromisoformat(runtime['observed_utc'])).total_seconds()<=300,'Fresh qualified cleanup runtime receipt is required')
a.require(now<dt.datetime.fromisoformat(window['preparation_cutoff_utc']),'Cleanup preparation cutoff reached')
objects=[];volumes={}
for index in (1,2):
 oldname='reader-'+plan['run']+'-p'+str(index);newname=oldname+'-cleanup08'
 obj=next(x for x in a.rendered(index,plan,s)['items'] if x['kind']=='Pod' and x['metadata']['name']==oldname)
 obj['metadata']['name']=newname;obj['metadata'].setdefault('annotations',{})['operator-lab/scope']='Cleanup-only supplemental read-only access to the existing volume; no writer replay'
 a.require(obj['spec']['nodeSelector']=={'kubernetes.io/hostname':'master-'+str(index)} and obj['spec']['automountServiceAccountToken'] is False,'Supplemental reader escaped the authored placement/security')
 containers=obj['spec']['containers'];a.require(len(containers)==1 and containers[0]['name']=='reader' and containers[0]['image']==a.IMAGE,'Only the pinned reader is permitted')
 a.require(next(m for m in containers[0]['volumeMounts'] if m['mountPath']=='/data')['readOnly'] is True,'Supplemental reader data mount must be RO')
 saved=json.loads((b/f'lvms02-master-{index}-capture.json').read_bytes());a.validate_saved_capture(b,index,saved,a.workload_image_binding(b),plan['run']+'-p'+str(index))
 pvc=a.oc_json(b,['get','pvc','probe-'+plan['run']+'-p'+str(index),'-n',a.NAMESPACE,'-o','json']);pv=a.oc_json(b,['get','pv',pvc['spec']['volumeName'],'-o','json'])
 a.require(pvc['metadata']['uid']==saved['pvc']['metadata']['uid'] and pv['metadata']['uid']==saved['pv']['metadata']['uid'] and pv['spec']['csi']['volumeHandle']==saved['pv']['spec']['csi']['volumeHandle'],'Existing added PVC/PV/CSI identity differs')
 absent=subprocess.run(a.oc_base(b)+['get','pod',newname,'-n',a.NAMESPACE,'--ignore-not-found','-o','json'],capture_output=True,text=True,timeout=45)
 a.require(absent.returncode==0 and not absent.stdout.strip(),'Supplemental reader name already exists; no replay')
 objects.append(obj);volumes[str(index)]={'pvc_uid':pvc['metadata']['uid'],'pv_uid':pv['metadata']['uid'],'volume_handle':pv['spec']['csi']['volumeHandle']}
record={'schema':'lvms08-supplemental-readers-preview-v1','created_utc':now.isoformat(),'window_sha256':sha((w/'window.json').read_bytes()),'runtime_filename':args.runtime_receipt,'runtime_sha256':sha(runtime_path.read_bytes()),'producer_sha256':sha(Path(__file__).read_bytes()),'desired':objects,'volumes':volumes}
if not args.apply:
 dry=[]
 for obj in objects:
  r=subprocess.run(a.oc_base(b)+['create','--dry-run=server','-f','-','-o','json'],input=json.dumps(obj),capture_output=True,text=True,timeout=45)
  a.require(r.returncode==0,'Supplemental reader server preview refused: '+r.stderr[-500:]);dry.append(json.loads(r.stdout))
 record['server_previews']=dry;name='cleanup08-readers-preview-'+now.strftime('%Y%m%dT%H%M%S%fZ')+'.json';a.park.save_exclusive(w/name,record)
 print(json.dumps({'assessment':'Eligible RO readers preview','preview':name,'names':[x['metadata']['name'] for x in objects]}))
else:
 a.require(args.preview and Path(args.preview).name==args.preview,'Apply requires the exact direct preview filename')
 preview_path=w/args.preview;preview=json.loads(preview_path.read_bytes())
 for key in ('schema','window_sha256','runtime_filename','runtime_sha256','producer_sha256','desired','volumes'):
  a.require(preview.get(key)==record[key],'Supplemental readers preview binding changed: '+key)
 intent={'schema':'lvms08-supplemental-readers-intent-v1','at':now.isoformat(),'preview_filename':args.preview,'preview_sha256':sha(preview_path.read_bytes()),'one_shot':True,'names':[x['metadata']['name'] for x in objects]}
 a.park.save_exclusive(w/'cleanup08-readers-apply-intent.json',intent)
 for index,obj in zip((1,2),objects):
  a.require(dt.datetime.now(dt.timezone.utc)<dt.datetime.fromisoformat(window['preparation_cutoff_utc']),'Preparation cutoff reached; stop further reader creates')
  r=subprocess.run(a.oc_base(b)+['create','-f','-','-o','json'],input=json.dumps(obj),capture_output=True,text=True,timeout=45)
  with (w/f'cleanup08-reader-{index}-apply.stdout').open('x') as f:f.write(r.stdout)
  with (w/f'cleanup08-reader-{index}-apply.stderr').open('x') as f:f.write(r.stderr)
  a.require(r.returncode==0,'Supplemental reader create refused; preserve one-shot intent and partial receipts')
  actual=json.loads(r.stdout);a.require(actual['kind']=='Pod' and actual['metadata']['name']==obj['metadata']['name'] and actual['metadata']['namespace']==a.NAMESPACE,'Unexpected create response identity')
 a.park.save_exclusive(w/'cleanup08-readers-created.json',{'at':dt.datetime.now(dt.timezone.utc).isoformat(),'created':intent['names'],'only_existing_volumes':volumes})
 print(json.dumps({'assessment':'Created supplemental RO readers','names':intent['names']}))
