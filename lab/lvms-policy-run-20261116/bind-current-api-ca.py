import json,os
from remote import python,HERE
os.umask(0o077)
result=python(r'''import base64,csv,datetime as dt,hashlib,io,json,os,pathlib,stat,subprocess,time,urllib.parse,yaml
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');target='/etc/haproxy/gobase/api-ca.pem';config='/etc/haproxy/gobase/haproxy.cfg'
assert not (b/'first-mutation.json').exists() and not (b/'baseline-observer-binding.json').exists() and not (b/'proxy-ca-bind-intent.json').exists(),'Trust setup must precede baseline; no blind repeat'
assert subprocess.check_output(['systemctl','is-active','lab-autostop.timer'],text=True).strip()=='active'
p=json.loads((b/'plan.json').read_bytes());assert subprocess.check_output(['sudo','virsh','domuuid',p['nodes'][0]['name']],text=True).strip()==p['nodes'][0]['uuid']
for n in p['nodes'][1:]:assert subprocess.check_output(['sudo','virsh','domstate',n['name']],text=True).strip()=='shut off'
original_ca=subprocess.check_output(['sudo','cat',target]);original_cfg=subprocess.check_output(['sudo','cat',config]);assert b'verify required ca-file /etc/haproxy/gobase/api-ca.pem' in original_cfg
cfg=yaml.safe_load((b/'install/auth/kubeconfig').read_bytes());cluster=cfg['clusters'][0]['cluster'];name=urllib.parse.urlsplit(cluster['server']).hostname;assert name=='api.gobase.test.metalkube.org'
new=base64.b64decode(cluster['certificate-authority-data'],validate=True);assert b'BEGIN CERTIFICATE' in new and b'PRIVATE KEY' not in new and new!=original_ca
meta=json.loads(subprocess.check_output(['sudo','python3','-c','import os,json,stat,sys;s=os.stat(sys.argv[1]);print(json.dumps({"uid":s.st_uid,"gid":s.st_gid,"mode":stat.S_IMODE(s.st_mode)}))',target],text=True))
newfile=b/'current-api-ca.pem';fd=os.open(newfile,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'wb') as f:f.write(new);f.flush();os.fsync(f.fileno())
# Authenticated current release check + independent TLS/SNI verification; no insecure flags.
probe=subprocess.run(['oc','--kubeconfig='+str(b/'install/auth/kubeconfig'),'--server=https://192.168.112.80:6443','--tls-server-name='+name,'--request-timeout=12s','get','clusterversion','version','-o','json'],capture_output=True,text=True,timeout=20)
assert probe.returncode==0
cv=json.loads(probe.stdout);assert cv['status']['desired']['image'].endswith('@sha256:7ff38a397758086946e04ec5805dfe1f975bb005bb5853aeed50821fca5a6f1c')
curl=subprocess.run(['curl','--fail','--silent','--show-error','--max-time','10','--cacert',str(newfile),'--resolve',name+':6443:192.168.112.80','https://'+name+':6443/version'],capture_output=True,text=True,timeout=15);assert curl.returncode==0 and json.loads(curl.stdout)['gitVersion']
intent={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'scope':'Fresh LVMS fixture isolated proxy publicCA pin before baseline; preserves required TLS verification and all routes','old_ca_sha256':hashlib.sha256(original_ca).hexdigest(),'new_ca_sha256':hashlib.sha256(new).hexdigest(),'config_sha256':hashlib.sha256(original_cfg).hexdigest(),'metadata':meta,'cluster_id':cv['spec']['clusterID'],'signature_rules_changed':False}
fd=os.open(b/'proxy-ca-bind-intent.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'w') as f:json.dump(intent,f,indent=2);f.flush();os.fsync(f.fileno())
rootcode="""import hashlib,json,os,pathlib,shutil,stat,sys,tempfile
old=pathlib.Path(sys.argv[1]);new=pathlib.Path(sys.argv[2]);backup=pathlib.Path(sys.argv[3]);expected=sys.argv[4]
assert hashlib.sha256(old.read_bytes()).hexdigest()==expected
meta=old.stat();fd=os.open(backup,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'wb') as f:f.write(old.read_bytes());f.flush();os.fsync(f.fileno())
fd,name=tempfile.mkstemp(prefix='.lvms-ca-',dir=old.parent)
with os.fdopen(fd,'wb') as f:f.write(new.read_bytes());f.flush();os.fsync(f.fileno())
shutil.copystat(old,name);os.chown(name,meta.st_uid,meta.st_gid);os.chmod(name,stat.S_IMODE(meta.st_mode));os.replace(name,old)
d=os.open(old.parent,os.O_RDONLY);os.fsync(d);os.close(d)
"""
subprocess.run(['sudo','python3','-c',rootcode,target,str(newfile),str(b/'previous-proxy-api-ca.pem'),intent['old_ca_sha256']],check=True,timeout=20)
subprocess.run(['sudo','restorecon',target],check=True,timeout=10)
subprocess.run(['sudo','haproxy','-c','-f',config],check=True,capture_output=True,timeout=20)
subprocess.run(['sudo','systemctl','reload','gobase-proxy.service'],check=True,capture_output=True,timeout=30)
assert subprocess.check_output(['sudo','sha256sum',target],text=True).split()[0]==intent['new_ca_sha256']
assert subprocess.check_output(['sudo','sha256sum',config],text=True).split()[0]==intent['config_sha256']
nowmeta=json.loads(subprocess.check_output(['sudo','python3','-c','import os,json,stat,sys;s=os.stat(sys.argv[1]);print(json.dumps({"uid":s.st_uid,"gid":s.st_gid,"mode":stat.S_IMODE(s.st_mode)}))',target],text=True));assert nowmeta==meta
command=['oc','--kubeconfig='+str(b/'install/auth/kubeconfig'),'--request-timeout=12s','get','clusterversion','version','-o','json']
final=subprocess.run(command,capture_output=True,text=True,timeout=20)
result=dict(intent,finished_at=dt.datetime.now(dt.timezone.utc).isoformat(),proxy_reloaded=True,configuration_bytes_preserved=True,permissions_preserved=True,old_public_ca_preserved=True,canonical_api_exit=final.returncode)
if final.returncode==0:result['api_conditions']={v['type']:v['status'] for v in json.loads(final.stdout)['status'].get('conditions',[])}
with (b/'proxy-ca-binding.json').open('x') as f:json.dump(result,f,indent=2);f.flush();os.fsync(f.fileno())
print(json.dumps(result))
''',160)
with (HERE/'proxy-ca-binding.json').open('x') as f:json.dump(result,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
print(json.dumps({'canonical_api_exit':result['canonical_api_exit'],'configuration_bytes_preserved':result['configuration_bytes_preserved'],'permissions_preserved':result['permissions_preserved'],'old_public_ca_preserved':result['old_public_ca_preserved'],'api_conditions':result.get('api_conditions')}),flush=True)
