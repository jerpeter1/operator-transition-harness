import base64,json,os,datetime as dt
from pathlib import Path
from remote import python,HERE
os.umask(0o077)
files={'prior-plan.json':base64.b64encode((HERE/'prior-plan.json').read_bytes()).decode()}
for p in (HERE/'prior-xml').iterdir():files['prior-xml/'+p.name]=base64.b64encode(p.read_bytes()).decode()
payload=base64.b64encode(json.dumps(files).encode()).decode()
script=r'''import base64,json,os,pathlib,subprocess,datetime as dt
b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');os.umask(0o077)
assert not (b/'plan.json').exists(),'Inspect existing successor preparation instead of repeating it'
(b/'prior-xml').mkdir(mode=0o700)
for name,encoded in json.loads(base64.b64decode('__FILES__')).items():
 fd=os.open(b/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'wb') as f:f.write(base64.b64decode(encoded));f.flush();os.fsync(f.fileno())
r=subprocess.run(['python3',str(b/'lvms_host_preparation.py'),'--state-dir',str(b)],capture_output=True,text=True,timeout=360)
result={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr,'successor_booted':False,'policy_activated':False}
with (b/'successor-preparation-result.json').open('x') as f:json.dump(result,f,indent=2);f.flush();os.fsync(f.fileno())
print(json.dumps(result))
'''.replace('__FILES__',payload)
r=python(script,400)
with (HERE/'successor-preparation-result.json').open('x') as f:json.dump(r,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
assert r['exit']==0,'Successor preparation failed; inspect preserved result; no build/boot started'
p=json.loads(r['stdout']);plan=p['phases']['init_retained.py']['plan']
with (HERE/'plan.json').open('x') as f:json.dump(plan,f,indent=2);f.write('\n')
print('Fresh successor pool prepared and initial-SNO inputs generated. Failed and GitOps disks remain read-only. No guest boot or policy activation.',flush=True)
