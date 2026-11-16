"""Bounded image-build worker, run once in the private host directory."""
import datetime as dt,json,os,subprocess,time
from pathlib import Path
BASE=Path('/home/ec2-user/lvms-full-20261116-policy1')
INSTALLER='/home/ec2-user/openshift-metal3/dev-scripts/ocp/ostest/openshift-install'
os.umask(0o077)
def save(name,value):
 fd=os.open(BASE/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'w') as f:json.dump(value,f,indent=2);f.flush();os.fsync(f.fileno())
 directory=os.open(BASE,os.O_RDONLY);os.fsync(directory);os.close(directory)
assert not (BASE/'build-intent.json').exists(),'Build already attempted; inspect same worker/artifacts'
assert subprocess.check_output(['systemctl','is-active','lab-autostop.timer'],text=True).strip()=='active'
assert not subprocess.check_output(['sudo','virsh','list','--name'],text=True).strip(),'Guests must remain off during image build'
version=subprocess.check_output([INSTALLER,'version'],text=True)
assert '5.1.0-0.nightly-2026-11-04-060553' in version and 'sha256:7ff38a397758086946e04ec5805dfe1f975bb005bb5853aeed50821fca5a6f1c' in version
inputs=BASE/'source-inputs';inputs.mkdir(mode=0o700)
for name in ('install-config.yaml','agent-config.yaml'):
 data=(BASE/'install'/name).read_bytes()
 fd=os.open(inputs/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'wb') as f:f.write(data);f.flush();os.fsync(f.fileno())
assert not os.environ.get('OPENSHIFT_INSTALL_EXPERIMENTAL_DISABLE_IMAGE_POLICY'),'Broad image-policy bypass is forbidden'
policy=BASE/'install/openshift/99-master-lvms-pinned-nightly-image-policy.yaml'
assert __import__('hashlib').sha256(policy.read_bytes()).hexdigest()=='aa76005899891e02df0fe3a53ba63448b113f722bdbac5db71fcdb07011b3cfb','Approved manifest changed'
(inputs/'openshift').mkdir(mode=0o700)
fd=os.open(inputs/'openshift'/policy.name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'wb') as f:f.write(policy.read_bytes());f.flush();os.fsync(f.fileno())
started=dt.datetime.now(dt.timezone.utc).isoformat();begin=time.monotonic()
save('build-intent.json',{'started_utc':started,'pid':os.getpid(),'scope':'LVMS fresh SNO setup image only'})
with (BASE/'image-build.log').open('xb') as log:
 try:
  result=subprocess.run([INSTALLER,'agent','create','image','--dir',str(BASE/'install'),'--log-level','debug'],stdout=log,stderr=subprocess.STDOUT,timeout=3600)
  code=result.returncode
 except subprocess.TimeoutExpired:code=124
 log.flush();os.fsync(log.fileno())
save('build-result.json',{'exit':code,'started_utc':started,'finished_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'elapsed_seconds':time.monotonic()-begin})
raise SystemExit(code)
