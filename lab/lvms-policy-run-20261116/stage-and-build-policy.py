import base64,datetime as dt,hashlib,json,os
from remote import python,HERE
os.umask(0o077)
proposal=json.loads((HERE/'approved-proposal.json').read_bytes());auth=json.loads((HERE/'image-policy-authorization.json').read_bytes())
assert auth['authorized'] is True and auth['image_count']==proposal['image_count']==197 and auth['proposed_policy_sha256']==proposal['proposed_policy_sha256']
mc=(json.dumps(proposal['machine_config'],indent=2)+'\n').encode();mc_hash=hashlib.sha256(mc).hexdigest()
source=(HERE/'build_image.py').read_text()
anchor="started=dt.datetime.now(dt.timezone.utc).isoformat();begin=time.monotonic()"
assert source.count(anchor)==1
source=source.replace(anchor,"""assert not os.environ.get('OPENSHIFT_INSTALL_EXPERIMENTAL_DISABLE_IMAGE_POLICY'),'Broad image-policy bypass is forbidden'
policy=BASE/'install/openshift/99-master-lvms-pinned-nightly-image-policy.yaml'
assert __import__('hashlib').sha256(policy.read_bytes()).hexdigest()==__MC_SHA__,'Approved manifest changed'
(inputs/'openshift').mkdir(mode=0o700)
fd=os.open(inputs/'openshift'/policy.name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'wb') as f:f.write(policy.read_bytes());f.flush();os.fsync(f.fileno())
""".replace('__MC_SHA__',repr(mc_hash))+anchor)
raw=source.encode();local=HERE/'build_policy_image.py';local.write_bytes(raw);local.chmod(0o600)
payload=base64.b64encode(json.dumps({'mc':base64.b64encode(mc).decode(),'builder':base64.b64encode(raw).decode(),'mc_sha256':mc_hash,'builder_sha256':hashlib.sha256(raw).hexdigest()}).encode()).decode()
script=r'''import base64,datetime as dt,hashlib,json,os,pathlib,subprocess
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads(base64.b64decode('__PAYLOAD__'))
assert not (b/'build-intent.json').exists() and not (b/'policy-build-process.json').exists(),'Build already attempted; inspect original process'
assert not subprocess.check_output(['sudo','virsh','list','--name'],text=True).strip()
assert subprocess.check_output(['systemctl','is-active','lab-autostop.timer'],text=True).strip()=='active'
auth=json.loads((b/'image-policy-authorization.json').read_bytes());assert auth['authorized'] is True and auth['image_count']==197
(b/'install/openshift').mkdir(mode=0o700)
for path,key,digest in [(b/'install/openshift/99-master-lvms-pinned-nightly-image-policy.yaml','mc','mc_sha256'),(b/'build_policy_image.py','builder','builder_sha256')]:
 raw=base64.b64decode(p[key]);assert hashlib.sha256(raw).hexdigest()==p[digest]
 fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
with (b/'policy-build-worker.stdout').open('xb') as out,(b/'policy-build-worker.stderr').open('xb') as err:
 process=subprocess.Popen(['python3',str(b/'build_policy_image.py')],stdin=subprocess.DEVNULL,stdout=out,stderr=err,start_new_session=True)
record={'pid':process.pid,'start_ticks':pathlib.Path('/proc/'+str(process.pid)+'/stat').read_text().rsplit(')',1)[1].split()[19],'boot_id':pathlib.Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'started_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'source_sha256':p['builder_sha256'],'manifest_sha256':p['mc_sha256'],'policy_applied_to_guest':False,'guest_boots':[]}
with (b/'policy-build-process.json').open('x') as f:json.dump(record,f,indent=2);f.flush();os.fsync(f.fileno())
print(json.dumps(record))
'''.replace('__PAYLOAD__',payload)
result=python(script,90)
with (HERE/'policy-build-process.json').open('x') as f:json.dump(result,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
print('Approved exact-digest MachineConfig staged in supported Agent openshift directory; bounded image build launched, all guests remain off.',flush=True)
