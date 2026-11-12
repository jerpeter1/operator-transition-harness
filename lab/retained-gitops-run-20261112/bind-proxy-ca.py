"""Bind dedicated proxy TLS health checks to this fresh cluster before baseline."""
import base64,json,os
from common import HERE,host_python,save
os.umask(0o077)
pre=json.loads((HERE/'proxy-ca-precheck.json').read_text())
cfg=base64.b64encode(json.dumps(pre).encode()).decode()
s=r'''import base64,datetime,hashlib,json,pathlib,subprocess,os
b=pathlib.Path('/home/ec2-user/gitops-full-gobase-20261112');c=json.loads(base64.b64decode('CONFIG'));target='/etc/haproxy/gobase/api-ca.pem'
assert not (b/'first-mutation.json').exists() and not (b/'http-process.json').exists(),'Trust setup must precede test baseline'
assert not (b/'proxy-ca-bind-intent.json').exists(),'Inspect existing trust bind attempt; do not repeat blindly'
def call(a):return subprocess.check_output(a,text=True,timeout=30).strip()
assert call(['sudo','sha256sum',target]).split()[0]==c['old_ca_sha256']
assert hashlib.sha256((b/'api-ca.pem').read_bytes()).hexdigest()==c['new_ca_sha256']
assert call(['sudo','sha256sum','/etc/haproxy/gobase/haproxy.cfg']).split()[0]==c['config_sha256']
r=subprocess.run(['curl','--fail','--silent','--show-error','--max-time','8','--cacert',str(b/'api-ca.pem'),'--resolve','api.gobase.test.metalkube.org:6443:192.168.112.80','https://api.gobase.test.metalkube.org:6443/readyz'],capture_output=True,text=True,timeout=12)
assert r.returncode==0 and r.stdout.strip()=='ok','Fresh CA does not verify current direct API'
intent={'started_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'old_ca_sha256':c['old_ca_sha256'],'new_ca_sha256':c['new_ca_sha256'],'scope':'Fresh-fixture dedicated proxy trust setup, before baseline; no cluster resource or proxy route change'}
fd=os.open(b/'proxy-ca-bind-intent.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'w') as f:json.dump(intent,f,indent=2);f.flush();os.fsync(f.fileno())
rootcode="""import os,pathlib,stat,tempfile,hashlib,sys
old=pathlib.Path(sys.argv[1]);new=pathlib.Path(sys.argv[2]);backup=pathlib.Path(sys.argv[3]);expected=sys.argv[4]
assert hashlib.sha256(old.read_bytes()).hexdigest()==expected
meta=old.stat();fd=os.open(backup,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'wb') as f:f.write(old.read_bytes());f.flush();os.fsync(f.fileno())
fd,name=tempfile.mkstemp(prefix='.fresh-ca-',dir=old.parent)
with os.fdopen(fd,'wb') as f:f.write(new.read_bytes());f.flush();os.fsync(f.fileno())
os.chown(name,meta.st_uid,meta.st_gid);os.chmod(name,stat.S_IMODE(meta.st_mode));os.replace(name,old)
d=os.open(old.parent,os.O_RDONLY);os.fsync(d);os.close(d)
"""
subprocess.run(['sudo','python3','-c',rootcode,target,str(b/'api-ca.pem'),str(b/'previous-proxy-api-ca.pem'),c['old_ca_sha256']],check=True,timeout=20)
subprocess.run(['sudo','restorecon',target],check=True,timeout=10)
subprocess.run(['sudo','haproxy','-c','-f','/etc/haproxy/gobase/haproxy.cfg'],check=True,capture_output=True,timeout=20)
subprocess.run(['sudo','systemctl','reload','gobase-proxy.service'],check=True,capture_output=True,timeout=30)
assert call(['sudo','sha256sum',target]).split()[0]==c['new_ca_sha256']
assert call(['sudo','sha256sum','/etc/haproxy/gobase/haproxy.cfg']).split()[0]==c['config_sha256']
meta=json.loads(call(['sudo','python3','-c','import os,json,sys,stat;s=os.stat(sys.argv[1]);print(json.dumps({"uid":s.st_uid,"gid":s.st_gid,"mode":stat.S_IMODE(s.st_mode)}))',target]));assert meta==c['metadata']
result={**intent,'finished_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'proxy_reloaded':True,'config_bytes_preserved':True,'permissions_preserved':True,'old_public_ca_preserved':True}
(b/'proxy-ca-binding.json').write_text(json.dumps(result,indent=2));print(json.dumps(result))
'''.replace('CONFIG',cfg)
x=host_python(s,110);save('proxy-ca-binding.json',x);print(x)
