"""One read-only capture explaining the failed original-volume guard; no cleanup action."""
from pathlib import Path
import datetime as dt,hashlib,json,sys,os
os.umask(0o077);b=Path('/home/ec2-user/lvms-full-20261116-policy1');w=b/'case-window-04';s=b/'case-negative-window03-v3'
mraw=(s/'source-manifest.json').read_bytes();assert hashlib.sha256(mraw).hexdigest()=='122310f3e06cb4cdf172bce7f031da54e6833130971247129229188d5d0e0fcf'
for name,h in json.loads(mraw)['files_sha256'].items():assert hashlib.sha256((s/name).read_bytes()).hexdigest()==h
sys.path.insert(0,str(s));import lvms_added_probes as a
plan=json.loads((b/'plan.json').read_bytes());contract=json.loads((b/'primary-initial-volume-contract.json').read_bytes());initial=json.loads((b/'primary-initial-volume-identity.json').read_bytes())
pvc=a.oc_json(b,['get','pvc','continuity','-n',a.NAMESPACE,'-o','json']);pv=a.oc_json(b,['get','pv',contract['pv_name'],'-o','json']);sc=a.oc_json(b,['get','sc','lvms-labvg','-o','json']);pods=a.oc_json(b,['get','pods','-n',a.NAMESPACE,'-o','json'])['items']
consumers=[p for p in pods if p['metadata'].get('labels',{}).get('app')=='lvms-io' and p['metadata'].get('labels',{}).get('operator-lab/run')==plan['run'] and not p['metadata'].get('deletionTimestamp')];assert len(consumers)==1
capture={'schema':'lvms-volume-identity-capture-v1','captured_at':dt.datetime.now(dt.timezone.utc).isoformat(),'pvc':pvc,'pv':pv,'storage_class':sc,'pod':consumers[0]};identity=a.volume_identity.evaluate(contract,initial,capture)
value={'schema':'lvms04-original-identity-diagnostic-v1','run':plan['run'],'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'host_boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'window_sha256':hashlib.sha256((w/'window.json').read_bytes()).hexdigest(),'producer_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'capture':capture,'identity':identity,'pods':pods,'cluster':a.oc_json(b,['get','lvmcluster','operator-lab','-n','openshift-lvm-storage','-o','json'])}
name='original-identity-diagnostic-'+dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json'
with (w/name).open('x') as f:json.dump(value,f,indent=2)
print(json.dumps({'receipt':name,'verdict':identity.get('verdict'),'problems':identity.get('problems'),'pod_phase':capture['pod']['status'].get('phase'),'pod_ready':[x for x in capture['pod']['status'].get('conditions',[]) if x.get('type')=='Ready'],'pvc_uid':pvc['metadata']['uid'],'pv_uid':pv['metadata']['uid'],'volume_handle':pv['spec']['csi']['volumeHandle'],'cluster_state':value['cluster']['status'].get('state')}))
