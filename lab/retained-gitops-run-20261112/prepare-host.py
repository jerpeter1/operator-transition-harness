"""Stage reviewed host helpers and prepare only shared infrastructure/SNO inputs."""
import base64,json,hashlib,os,time,datetime as dt,subprocess
from pathlib import Path
from common import ROOT,HERE,run,save
os.umask(0o077)
folder=ROOT/'repos/transition-readiness/lab/fresh-retained-run'
files={name:(folder/name).read_text() for name in ['safe_storage.py','mount_storage.py','init_retained.py','boot_sno.py']}
files.update({'volume-binding.json':(HERE/'volume-binding.json').read_text(),'window.json':(HERE/'window.json').read_text()})
cfg=base64.b64encode(json.dumps(files).encode()).decode()
s=r'''import base64,json,pathlib,subprocess,os,datetime,hashlib
os.umask(0o077);b=pathlib.Path('/home/ec2-user/gitops-full-gobase-20261112')
assert not b.exists(),'Existing preparation must be inspected; do not overwrite'
def call(a):return subprocess.check_output(a,text=True,timeout=20).strip()
assert call(['systemctl','is-active','lab-autostop.timer'])=='active'
for n in ['ostest_master_0','ostest_master_1','ostest_master_2','gobase_master_0','gobase_master_1','gobase_master_2']:assert call(['sudo','virsh','domstate',n])=='shut off'
before=call(['sudo','virsh','net-dumpxml','gobasebm','--inactive'])
if call(['sudo','virsh','net-info','gobasebm']).split('Active:')[1].splitlines()[0].strip()!='yes':call(['sudo','virsh','net-start','gobasebm'])
assert call(['sudo','virsh','net-dumpxml','gobasebm','--inactive'])==before,'Passive network definition changed'
status=subprocess.run(['systemctl','is-active','gobase-proxy.service'],capture_output=True,text=True)
if status.stdout.strip()!='active':call(['sudo','systemctl','start','gobase-proxy.service'])
version=call(['/home/ec2-user/openshift-metal3/dev-scripts/ocp/ostest/openshift-install','version']);assert '5.1.0-0.nightly-2026-11-04-060553' in version and '970dca4c46db1c163cec79146dd6e4b3de0b6b5c' in version and 'sha256:7ff38a397758086946e04ec5805dfe1f975bb005bb5853aeed50821fca5a6f1c' in version
client=json.loads(call(['/usr/local/bin/oc','version','--client','-o','json']));assert client['clientVersion']['gitCommit']=='2f55121aecb29c388ce2f8a6aab1705d911c494a'
b.mkdir(mode=0o700)
for name,text in json.loads(base64.b64decode('PAYLOAD')).items():
 with (b/name).open('x') as f:f.write(text)
 os.chmod(b/name,0o600)
out={'observed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'host_helpers_staged':True,'timer_active':True,'passive_network_definition_unchanged':True,'no_guest_mutation':True,'installer_release_and_commit_verified':True,'cli_commit_verified':True,'helper_sha256':{name:hashlib.sha256((b/name).read_bytes()).hexdigest() for name in ['safe_storage.py','mount_storage.py','init_retained.py','boot_sno.py']}}
(b/'host-source-preparation.json').write_text(json.dumps(out,indent=2));print(json.dumps(out))
'''.replace('PAYLOAD',cfg)
last=None
for _ in range(24):
 try:r=run('true',15)
 except subprocess.TimeoutExpired:
  time.sleep(5);continue
 assert not any(x in r.stderr for x in ['Host key verification failed','REMOTE HOST IDENTIFICATION HAS CHANGED']),'Pinned SSH identity mismatch; no trust change allowed'
 if r.returncode==0:break
 time.sleep(5)
else:raise SystemExit('Pinned host SSH not ready; observe the same host, do not restart')
r=run('printf %s '+base64.b64encode(s.encode()).decode()+' | base64 -d | python3 -',100)
assert r.returncode==0,'Host helper staging incomplete; inspect private receipt before retry'
save('host-source-preparation.json',json.loads(r.stdout))
for name,resultfile in [('mount_storage.py','storage-mounted.json'),('init_retained.py','prepared-inputs.json')]:
 r=run('python3 /home/ec2-user/gitops-full-gobase-20261112/'+name,150)
 assert r.returncode==0,'Host preparation stopped at '+name+'; original disks preserved; inspect same phase'
 x=json.loads(r.stdout);save(resultfile,x)
print('Owned storage mounted and retained hardware recorded; fresh SNO inputs ready, added guests/disks unchanged.',flush=True)
