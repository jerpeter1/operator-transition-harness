import base64,hashlib,json,os
from remote import python,HERE,ROOT
os.umask(0o077)
files={}
for name in ('lvms_wait_install.py','lvms_platform_capture.py'):
 files[name]=(ROOT/'repos/transition-readiness/lab'/name).read_bytes()
for name in ('collect-cluster-evidence.sh','check-baseline.py','qualify-sno.py'):
 files['helpers/'+name]=(ROOT/'repos/transition-readiness/lab'/name).read_bytes()
payload=base64.b64encode(json.dumps({k:base64.b64encode(v).decode() for k,v in files.items()}).encode()).decode()
r=python(r'''import base64,datetime as dt,hashlib,json,os,pathlib,subprocess
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1')
assert (b/'verified-final-os-boot.json').exists() and not (b/'install-wait-process.json').exists(),'Wait already launched or final OS not verified'
assert subprocess.check_output(['sudo','virsh','domstate','gobase_master_0'],text=True).strip()=='running'
(b/'helpers').mkdir(mode=0o700);hashes={}
for name,value in json.loads(base64.b64decode('__FILES__')).items():
 raw=base64.b64decode(value);hashes[name]=hashlib.sha256(raw).hexdigest();fd=os.open(b/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
with (b/'install-wait-worker.stdout').open('xb') as out,(b/'install-wait-worker.stderr').open('xb') as err:
 p=subprocess.Popen(['python3',str(b/'lvms_wait_install.py'),'--state-dir',str(b)],stdin=subprocess.DEVNULL,stdout=out,stderr=err,start_new_session=True)
proof={'pid':p.pid,'start_ticks':pathlib.Path('/proc/'+str(p.pid)+'/stat').read_text().rsplit(')',1)[1].split()[19],'boot_id':pathlib.Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'started_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'source_files_sha256':hashes,'scope':'Follow existing finalOS installation only; never restart'}
with (b/'install-wait-process.json').open('x') as f:json.dump(proof,f,indent=2);f.flush();os.fsync(f.fileno())
print(json.dumps(proof))
'''.replace('__FILES__',payload),90)
with (HERE/'install-wait-process.json').open('x') as f:json.dump(r,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
print('Bounded read-only installer waiter launched for the verified final OS; no restart or policy change.',flush=True)
