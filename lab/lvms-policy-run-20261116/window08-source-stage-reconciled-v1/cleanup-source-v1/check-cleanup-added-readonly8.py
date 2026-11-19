"""Read both existing added-node probe files after the negative case, without writers."""
from pathlib import Path
import sys,json,datetime as dt,hashlib,os,argparse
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

b=Path('/home/ec2-user/lvms-full-20261116-policy1');w=b/'case-window-08';sys.path.insert(0,str(b/'case-post-v6'))
import lvms_added_probes as a
parser=argparse.ArgumentParser();parser.add_argument('--phase',choices=('before','after'),required=True);args=parser.parse_args()
plan=json.loads((b/'plan.json').read_bytes());image=a.workload_image_binding(b);results={}
window=json.loads((w/'window.json').read_bytes());now=dt.datetime.now(dt.timezone.utc);cutoff=dt.datetime.fromisoformat(window['preparation_cutoff_utc']) if args.phase=='before' else dt.datetime.fromisoformat(window['deadline_utc'])-dt.timedelta(minutes=10)
a.require((cutoff-now).total_seconds()>=90 and Path('/proc/sys/kernel/random/boot_id').read_text().strip()==window['host_boot_id'],'Added RO phase lacks host identity or protected stop reserve')
for index in (1,2):
 run=plan['run']+'-p'+str(index);name='reader-'+run+'-cleanup08'
 saved=json.loads((b/f'lvms02-master-{index}-capture.json').read_bytes())
 node=a.oc_json(b,['get','node','master-'+str(index),'-o','json']);admitted=json.loads((b/f'added-master-{index}-admitted.json').read_bytes())
 a.require(node['metadata']['uid']==admitted['result']['metadata']['uid'] and node['status']['nodeInfo']['systemUUID'].lower()==plan['nodes'][index]['uuid'].lower(),'Added reader current Node UID/UUID changed')
 a.validate_saved_capture(b,index,saved,image,run)
 reader=a.oc_json(b,['get','pod',name,'-n',a.NAMESPACE,'-o','json'])
 a.require(reader['status']['phase']=='Running' and any(c.get('type')=='Ready' and c.get('status')=='True' for c in reader['status'].get('conditions',[])),'Postcase reader not Running/Ready')
 a.require(reader['spec']['nodeName']=='master-'+str(index) and reader['metadata']['labels'].get('operator-lab/run')==run,'Postcase reader placement/run differs')
 statuses=reader['status']['containerStatuses'];a.require(len(statuses)==1 and a.verify_image_id(statuses[0].get('imageID'),image) and reader['spec']['containers'][0]['image']==a.IMAGE,'Postcase reader actual image differs')
 mount=next(m for c in reader['spec']['containers'] for m in c['volumeMounts'] if m.get('mountPath')=='/data');a.require(mount.get('readOnly') is True,'Postcase API mount not RO')
 prefix=['exec','-n',a.NAMESPACE,name,'-c','reader','--']
 stat="import json,os;s=os.stat('/data/%s.jsonl');print(json.dumps({'ro':bool(os.statvfs('/data').f_flag & os.ST_RDONLY),'uid':os.getuid(),'dev':s.st_dev,'ino':s.st_ino,'size':s.st_size,'mtime_ns':s.st_mtime_ns}))"%run
 before=json.loads(a.command(b,prefix+['python3','-c',stat]));a.require(before['ro'] is True and before['uid']>0,'Postcase mount not actual kernel RO/nonroot')
 data=a.command(b,prefix+['cat','/data/'+run+'.jsonl'],binary=True)
 after=json.loads(a.command(b,prefix+['python3','-c',stat]));a.require(before==after and len(data)==before['size'] and hashlib.sha256(data).hexdigest()==saved['data_sha256'],'Postcase acknowledged added-node data changed')
 pvc=a.oc_json(b,['get','pvc','probe-'+run,'-n',a.NAMESPACE,'-o','json']);pv=a.oc_json(b,['get','pv',pvc['spec']['volumeName'],'-o','json']);sc=a.oc_json(b,['get','storageclass','lvms-labvg','-o','json'])
 capture={'schema':'lvms-volume-identity-capture-v1','captured_at':dt.datetime.now(dt.timezone.utc).isoformat(),'pvc':pvc,'pv':pv,'storage_class':sc,'pod':reader}
 identity=a.volume_identity.evaluate(saved['volume_contract'],saved['running_volume_capture'],capture);a.require(identity['verdict']=='Observed','Postcase added volume identity differs')
 results[str(index)]={'node_boot_id':node['status']['nodeInfo']['bootID'],'node_uid':node['metadata']['uid'],'identity':identity,'data_sha256':hashlib.sha256(data).hexdigest(),'records':len(data.splitlines()),'reader':reader,'mount_before':before,'mount_after':after,'capture':capture}
receipt={'assessment':'Observed','host_boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'window_sha256':hashlib.sha256((w/'window.json').read_bytes()).hexdigest(),'producer_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'scope':'Independent kernel-RO cleanup-only check of both existing added volumes; no writer replay','phase':args.phase,'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'nodes':results}
receipt_name='cleanup08-added-readonly-'+args.phase+'-'+dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json'
with (w/receipt_name).open('x') as f:json.dump(receipt,f,indent=2)
print(json.dumps({'assessment':'Observed','receipt':receipt_name,'records':{k:v['records'] for k,v in results.items()}}))
