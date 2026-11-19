import json,os
from remote import python,HERE
os.umask(0o077)
r=python(r'''import datetime as dt,hashlib,json,os,pathlib,subprocess
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');binding=json.loads((b/'public-hostkey-master-0-20261116T201948819159Z-binding.json').read_bytes());p=json.loads((b/'plan.json').read_bytes());assert binding['compared_exactly'] is True and binding['node_uid']=='68cd2902-c54c-46df-a891-c688b6763760';name='public-hostkey-master-0';ns='openshift-machine-config-operator';base=['oc','--kubeconfig='+str(b/'install/auth/kubeconfig'),'--request-timeout=15s']
assert not (b/'public-key-cleanup-intent.json').exists()
r=subprocess.run(base+['get','pod',name,'-n',ns,'-o','json'],capture_output=True,text=True,timeout=20);assert r.returncode==0;pod=json.loads(r.stdout)
assert pod['metadata']['uid']==binding['reader_pod_uid'] and pod['metadata']['labels']['operator-lab/run']==p['run'] and pod['status']['phase']=='Succeeded' and pod['spec']['nodeName']=='master-0'
assert len(pod['spec']['volumes'])==1 and pod['spec']['volumes'][0]['hostPath']=={'path':'/etc/ssh/ssh_host_ed25519_key.pub','type':'File'} and pod['spec']['containers'][0]['volumeMounts'][0]['readOnly'] is True
with (b/'public-key-cleanup-intent.json').open('x') as f:json.dump({'at':dt.datetime.now(dt.timezone.utc).isoformat(),'pod':pod,'binding_sha256':hashlib.sha256((b/'public-hostkey-master-0-20261116T201948819159Z-binding.json').read_bytes()).hexdigest(),'scope':'Delete only own completed bare administrative Pod; retain all raw evidence and trust unchanged'},f,indent=2);f.flush();os.fsync(f.fileno())
r=subprocess.run(base+['delete','pod',name,'-n',ns,'--wait=true','--timeout=30s'],capture_output=True,text=True,timeout=40)
with (b/'public-key-cleanup-result.json').open('x') as f:json.dump({'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr},f,indent=2)
assert r.returncode==0,'Inspect cleanup; no forced retry'
check=subprocess.run(base+['get','pod',name,'-n',ns,'-o','json','--ignore-not-found'],capture_output=True,text=True,timeout=20);assert check.returncode==0 and not check.stdout.strip()
print(json.dumps({'deleted_completed_pod':name,'uid':binding['reader_pod_uid'],'evidence_retained':True,'trust_unchanged':True,'policy_unchanged':True}))
''',100)
with (HERE/'public-key-cleanup-summary.json').open('x') as f:json.dump(r,f,indent=2);f.write('\n')
print(json.dumps(r))
