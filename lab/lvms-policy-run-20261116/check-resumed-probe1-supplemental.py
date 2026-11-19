"""Supplemental independent RO check of the existing first added-node volume."""
from pathlib import Path
import sys,json,os,datetime as dt,hashlib
os.umask(0o077)
b=Path('/home/ec2-user/lvms-full-20261116-policy1');w=b/'case-window-03';sys.path.insert(0,str(b/'case-post-v6'))
import lvms_added_probes as a
p=json.loads((b/'plan.json').read_bytes());run=p['run']+'-p1';name='reader-'+run+'-resume03'
saved=json.loads((b/'lvms02-master-1-capture.json').read_bytes())
a.validate_saved_capture(b,1,saved,a.workload_image_binding(b),run)
reader=a.oc_json(b,['get','pod',name,'-n',a.NAMESPACE,'-o','json'])
a.require(reader['status']['phase']=='Running' and any(c.get('type')=='Ready' and c.get('status')=='True' for c in reader['status'].get('conditions',[])),'Supplemental first-probe reader is not Running/Ready; preserve it, do not replay writer')
a.require(reader['spec']['nodeName']=='master-1' and reader['metadata']['labels'].get('operator-lab/run')==run,'First probe reader placement/run differs')
statuses=reader.get('status',{}).get('containerStatuses',[])
a.require(len(statuses)==1 and a.verify_image_id(statuses[0].get('imageID'),a.workload_image_binding(b)) and reader['spec']['containers'][0]['image']==a.IMAGE,'Supplemental reader actual image is not the pinned bound leaf')
mount=next(m for c in reader['spec']['containers'] for m in c['volumeMounts'] if m.get('mountPath')=='/data');a.require(mount.get('readOnly') is True,'First probe reader is not RO')
prefix=['exec','-n',a.NAMESPACE,name,'-c','reader','--']
stat="import json,os;s=os.stat('/data/%s.jsonl');print(json.dumps({'ro':bool(os.statvfs('/data').f_flag & os.ST_RDONLY),'uid':os.getuid(),'dev':s.st_dev,'ino':s.st_ino,'size':s.st_size,'mtime_ns':s.st_mtime_ns}))"%run
before=json.loads(a.command(b,prefix+['python3','-c',stat]));a.require(before['ro'] is True and before['uid']>0,'First probe actual mount is not kernel RO/nonroot')
data=a.command(b,prefix+['cat','/data/'+run+'.jsonl'],binary=True)
after=json.loads(a.command(b,prefix+['python3','-c',stat]));a.require(before==after and len(data)==before['size'],'First probe changed while read')
a.require(hashlib.sha256(data).hexdigest()==saved['data_sha256'],'First probe data differs from captured 30-record window')
pvc=a.oc_json(b,['get','pvc','probe-'+run,'-n',a.NAMESPACE,'-o','json']);pv=a.oc_json(b,['get','pv',pvc['spec']['volumeName'],'-o','json']);sc=a.oc_json(b,['get','storageclass','lvms-labvg','-o','json'])
capture={'schema':'lvms-volume-identity-capture-v1','captured_at':dt.datetime.now(dt.timezone.utc).isoformat(),'pvc':pvc,'pv':pv,'storage_class':sc,'pod':reader}
identity=a.volume_identity.evaluate(saved['volume_contract'],saved['running_volume_capture'],capture)
a.require(identity['verdict']=='Observed','First probe PVC/PV/CSI/SC identity differs')
receipt={'assessment':'Observed','scope':'Supplemental fresh RO recheck of existing node1 probe; writer never replayed','identity':identity,'reader':reader,'mount_before':before,'mount_after':after,'data_sha256':hashlib.sha256(data).hexdigest(),'capture':capture,'observed_utc':capture['captured_at']}
with (w/'resumed-probe1-supplemental-readonly.json').open('x') as f:json.dump(receipt,f,indent=2)
print(json.dumps({'assessment':'Observed','receipt':'resumed-probe1-supplemental-readonly.json','records':len(data.splitlines())}))
