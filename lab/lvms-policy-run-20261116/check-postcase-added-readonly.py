"""Read both existing added-node probe files after the negative case, without writers."""
from pathlib import Path
import sys,json,datetime as dt,hashlib,os
os.umask(0o077)
b=Path('/home/ec2-user/lvms-full-20261116-policy1');w=b/'case-window-03';sys.path.insert(0,str(b/'case-post-v6'))
import lvms_added_probes as a
plan=json.loads((b/'plan.json').read_bytes());image=a.workload_image_binding(b);results={}
for index in (1,2):
 run=plan['run']+'-p'+str(index);name='reader-'+run+('-resume03' if index==1 else '')
 saved=json.loads((b/f'lvms02-master-{index}-capture.json').read_bytes())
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
 results[str(index)]={'identity':identity,'data_sha256':hashlib.sha256(data).hexdigest(),'records':len(data.splitlines()),'reader':reader,'mount_before':before,'mount_after':after,'capture':capture}
receipt={'assessment':'Observed','scope':'Independent kernel-RO post-negative-case check of both existing added volumes; no writer replay','observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'nodes':results}
with (w/'postcase-added-readonly.json').open('x') as f:json.dump(receipt,f,indent=2)
print(json.dumps({'assessment':'Observed','receipt':'postcase-added-readonly.json','records':{k:v['records'] for k,v in results.items()}}))
