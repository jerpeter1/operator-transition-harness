"""Correct only the filename guard after proven no-mutation refusal."""
import base64,hashlib,json,os,subprocess
from common import HERE,ROOT,host_python,save
os.umask(0o077)
repo=ROOT/'repos/transition-readiness';path='lab/fresh-retained-run/boot_added.py'
old=subprocess.check_output(['git','show','87b7908:'+path],cwd=repo);new=(repo/path).read_bytes()
assert old!=new
cfg=base64.b64encode(json.dumps({'old_sha':hashlib.sha256(old).hexdigest(),'new_sha':hashlib.sha256(new).hexdigest(),'source_b64':base64.b64encode(new).decode(),'first_mutation_utc':json.loads((HERE/'first-mutation.json').read_text())['first_mutation_utc']}).encode()).decode()
s=r'''import pathlib,json,base64,hashlib,subprocess,os,datetime
b=pathlib.Path('/home/ec2-user/gitops-full-gobase-20261112');c=json.loads(base64.b64decode('PAYLOAD'));p=b/'boot_added.py'
assert not (b/'boot-guard-source-update.json').exists(),'Inspect existing source update receipt; no blind rewrite'
assert hashlib.sha256(p.read_bytes()).hexdigest()==c['old_sha']
assert json.loads((b/'first-mutation.json').read_text())['first_mutation_utc']==c['first_mutation_utc']
assert not (b/'boot-added-master-1-intent.json').exists() and not(b/'boot-added-master-1.json').exists()
plan=json.loads((b/'plan.json').read_text());n=plan['nodes'][1]
assert subprocess.check_output(['sudo','virsh','domstate',n['name']],text=True).strip()=='shut off'
xml=subprocess.check_output(['sudo','virsh','dumpxml',n['name'],'--inactive'],text=True).strip();assert hashlib.sha256(xml.encode()).hexdigest()==plan['retained_bindings'][1]['xml_sha256']
for k in ['disk_path','nvram_path','media_path','serial_log']:assert subprocess.run(['sudo','test','-e',n[k]],capture_output=True).returncode==1
for source,target in [(p,b/'boot_added.before-hostname-path-guard.py'),(b/'boot-added-master-1.stderr',b/'boot-added-master-1.path-refusal.stderr')]:
 fd=os.open(target,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'wb') as f:f.write(source.read_bytes());f.flush();os.fsync(f.fileno())
data=base64.b64decode(c['source_b64']);assert hashlib.sha256(data).hexdigest()==c['new_sha'];compile(data,'new-boot-guard','exec')
tmp=b/'.boot_added.hostname-guard.tmp';fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
os.replace(tmp,p);d=os.open(b,os.O_RDONLY);os.fsync(d);os.close(d)
x={'observed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'old_source_sha256':c['old_sha'],'new_source_sha256':c['new_sha'],'first_mutation_utc':c['first_mutation_utc'],'guest_off':True,'new_disk_or_boot_intent_existed':False,'guest_definition_changed':False,'clock_reset':False,'scope':'Correct guard expectation to match existing hostname-based plan; original refusal/source preserved; no guest or plan mutation'}
fd=os.open(b/'boot-guard-source-update.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'w') as f:json.dump(x,f,indent=2);f.flush();os.fsync(f.fileno())
print(json.dumps(x))
'''.replace('PAYLOAD',cfg)
x=host_python(s,80);save('boot-guard-source-update.json',x);print(x)
