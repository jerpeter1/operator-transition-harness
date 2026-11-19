"""Preview/apply a supplemental RO Pod for existing p1 data; never replay writer."""
from pathlib import Path
import sys,json,hashlib,datetime as dt,subprocess,os
os.umask(0o077)
b=Path('/home/ec2-user/lvms-full-20261116-policy1');w=b/'case-window-03';s=b/'case-post-v6';sys.path.insert(0,str(s))
import lvms_added_probes as a
plan=json.loads((b/'plan.json').read_bytes());oldname='reader-'+plan['run']+'-p1';newname=oldname+'-resume03'
old=a.oc_json(b,['get','pod',oldname,'-n',a.NAMESPACE,'-o','json'])
a.require(old['status']['phase']=='Failed' and old['spec']['nodeName']=='master-1','Original first reader must be retained terminal Failed on master-1')
obj=next(x for x in a.rendered(1,plan,s)['items'] if x['kind']=='Pod' and x['metadata']['name']==oldname)
obj['metadata']['name']=newname
obj['metadata'].setdefault('annotations',{})['operator-lab/scope']='Supplemental read-only data recheck after clean HA resume; original writer/capture unchanged'
a.require(obj['spec']['nodeSelector']=={'kubernetes.io/hostname':'master-1'} and len(obj['spec']['containers'])==1,'Supplemental reader placement differs')
c=obj['spec']['containers'][0];a.require(c['name']=='reader' and all(m.get('readOnly') is True for m in c['volumeMounts'] if m.get('mountPath')=='/data'),'Supplemental reader must be RO')
preview=w/'supplemental-probe1-reader-preview.json'
sha=lambda v:hashlib.sha256(v).hexdigest()
if '--apply' not in sys.argv:
 a.require(not preview.exists(),'Supplemental preview exists; inspect before replay')
 r=subprocess.run(a.oc_base(b)+['create','--dry-run=server','-f','-','-o','json'],input=json.dumps(obj),capture_output=True,text=True,timeout=45)
 a.require(r.returncode==0,'Supplemental reader server preview failed: '+r.stderr[-500:])
 record={'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'desired':obj,'server_preview':json.loads(r.stdout),'old_failed_reader':old,'scope':'One new restricted RO Pod using only existing p1 PVC and ConfigMap; no writer/new volume/disk change'}
 with preview.open('x') as f:json.dump(record,f,indent=2)
 print(json.dumps({'assessment':'Eligible RO supplemental reader preview','preview':preview.name,'name':newname}))
else:
 saved=json.loads(preview.read_bytes());a.require(saved['desired']==obj and saved['old_failed_reader']['metadata']['uid']==old['metadata']['uid'],'Supplemental preview/old reader changed')
 for name in ('check-resumed-ha','check-resumed-original-data'):
  checked=json.loads((w/'fresh-readchecks-v2'/(name+'.stdout')).read_bytes());a.require(checked['assessment']=='Observed','Fresh prechecks not qualified')
 a.require(dt.datetime.now(dt.timezone.utc)<dt.datetime.fromisoformat(json.loads((w/'window.json').read_bytes())['preparation_cutoff_utc']),'Preparation cutoff reached')
 with (w/'supplemental-probe1-reader-intent.json').open('x') as f:json.dump({'preview_sha256':sha(preview.read_bytes()),'created_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'name':newname,'one_shot':True},f,indent=2)
 r=subprocess.run(a.oc_base(b)+['create','-f','-','-o','json'],input=json.dumps(obj),capture_output=True,text=True,timeout=45)
 (w/'supplemental-probe1-reader-apply.stdout').write_text(r.stdout);(w/'supplemental-probe1-reader-apply.stderr').write_text(r.stderr)
 a.require(r.returncode==0,'Supplemental reader apply refused; preserve intent, no replay')
 print(json.dumps({'assessment':'Created supplemental RO reader','name':newname}))
