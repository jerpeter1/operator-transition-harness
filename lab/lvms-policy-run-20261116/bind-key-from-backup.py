import json,os
from remote import python,HERE
os.umask(0o077)
r=python(r'''import base64,datetime as dt,hashlib,json,os,pathlib,re,shlex,stat,struct,subprocess,xml.etree.ElementTree as ET
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads((b/'plan.json').read_bytes());n=p['nodes'][0];intent=json.loads((b/'diagnostic-backup-intent.json').read_bytes());copy=pathlib.Path(intent['target'])
assert copy!=pathlib.Path(n['disk_path']) and copy.parent==pathlib.Path(p['pool_root'])
assert subprocess.check_output(['sudo','virsh','domstate',n['name']],text=True).strip()=='running'
xml=subprocess.check_output(['sudo','virsh','dumpxml',n['name'],'--inactive'],text=True).strip();assert hashlib.sha256(xml.encode()).hexdigest()==intent['inactive_xml_sha256']
assert ET.fromstring(xml).findtext('uuid')==n['uuid']
job=subprocess.check_output(['sudo','virsh','domjobinfo',n['name'],'--completed','--keep-completed','--anystats'],text=True);assert re.search(r'^Job type:\s+Completed\s*$',job,re.M) and re.search(r'^Operation:\s+Backup\s*$',job,re.M)
meta=json.loads(subprocess.check_output(['sudo','python3','-c','import json,os,stat,sys;s=os.stat(sys.argv[1]);print(json.dumps({"mode":stat.S_IMODE(s.st_mode),"size":s.st_size,"inode":s.st_ino}))',str(copy)],text=True));assert meta['mode'] & 0o077==0
info=json.loads(subprocess.check_output(['sudo','qemu-img','info','--output=json',str(copy)],text=True));assert info['format']=='qcow2' and info['virtual-size']==120*1024**3 and not info.get('backing-filename')
def read_guest(tail):
 r=subprocess.run(['sudo','guestfish','--ro','-a',str(copy),'run',':','mount-options','ro,norecovery','/dev/sda4','/',*tail],capture_output=True,timeout=140)
 assert r.returncode==0,r.stderr[-300:]
 return r.stdout
paths=read_guest([':','glob-expand','/ostree/deploy/*/deploy/*/etc/ssh/ssh_host_ed25519_key.pub']).decode().splitlines();assert paths,'No public hostkey found in backup'
keys=[];sources=[]
for path in paths:
 assert path.endswith('/etc/ssh/ssh_host_ed25519_key.pub')
 value=read_guest([':','cat',path]).decode().strip();lines=value.splitlines();fields=value.split();assert len(lines)==1 and len(fields)>=2 and fields[0]=='ssh-ed25519'
 raw=base64.b64decode(fields[1],validate=True);assert len(raw)==51 and raw[:4]==struct.pack('>I',11) and raw[4:15]==b'ssh-ed25519' and raw[15:19]==struct.pack('>I',32)
 keys.append(fields[1]);sources.append({'path':path,'public_file_sha256':hashlib.sha256(value.encode()).hexdigest()})
assert len(set(keys))==1,'Different deployment keys; no selection by untrusted network'
key=keys[0];alias=p['run']+'-master-0';known=b/'known_hosts.master-0';assert not known.exists()
line=alias+' ssh-ed25519 '+key+'\n';fd=os.open(known,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'w') as f:f.write(line);f.flush();os.fsync(f.fileno())
record={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'trust_source':'Completed hypervisor online backup, read-only public-file extraction; active disk unchanged','guest_uuid':n['uuid'],'backup':str(copy),'backup_info':info,'backup_metadata':meta,'sources':sources,'alias':alias,'fingerprint':'SHA256:'+base64.b64encode(hashlib.sha256(base64.b64decode(key)).digest()).decode().rstrip('='),'private_key_exported':False,'old_trust_changed':False}
with (b/'backup-public-hostkey-binding.json').open('x') as f:json.dump(record,f,indent=2);f.flush();os.fsync(f.fileno())
ssh=['ssh','-F','/dev/null','-i','/home/ec2-user/.ssh/id_rsa','-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','HostKeyAlgorithms=ssh-ed25519','-o','UserKnownHostsFile='+str(known),'-o','HostKeyAlias='+alias,'-o','ConnectTimeout=10','core@'+n['ip']]
def guest(args):
 r=subprocess.run(ssh+[shlex.join(args)],capture_output=True,text=True,timeout=30);assert r.returncode==0,r.stderr[-250:];return r.stdout
uuid=guest(['sudo','cat','/sys/class/dmi/id/product_uuid']).strip();assert uuid.lower()==n['uuid'].lower()
boot=guest(['cat','/proc/sys/kernel/random/boot_id']).strip();hostname=guest(['hostname']).strip()
captures={}
for name,args in {'policy_sha256':['sudo','sha256sum','/etc/containers/policy.json'],'services':['systemctl','show','kubelet.service','bootkube.service','machine-config-daemon-firstboot.service','--property=Id,ActiveState,SubState,ExecMainStatus'],'kubelet_journal':['sudo','journalctl','-b','-u','kubelet.service','-n','100','--no-pager','-o','cat'],'bootkube_journal':['sudo','journalctl','-b','-u','bootkube.service','-n','70','--no-pager','-o','cat'],'kexec_loaded':['cat','/sys/kernel/kexec_loaded']}.items():captures[name]=guest(args)
assert guest(['cat','/proc/sys/kernel/random/boot_id']).strip()==boot,'Guest rebooted during read-only capture'
record.update({'strict_ssh_verified':True,'actual_guest_uuid':uuid,'boot_id':boot,'hostname':hostname,'captures':captures})
with (b/'strict-guest-bootstrap-diagnostic.json').open('x') as f:json.dump(record,f,indent=2);f.flush();os.fsync(f.fileno())
lines=[]
for source in ('kubelet_journal','bootkube_journal'):
 for text in captures[source].splitlines():
  if re.search(r'password|client-key-data|certificate-authority-data|authorization:|bearer ',text,re.I):continue
  if re.search(r'error|failed|waiting|csr|register|hostname',text,re.I):lines.append(source+': '+re.sub(r'[A-Za-z0-9+/]{100,}={0,2}','[redacted-long-data]',text)[:500])
print(json.dumps({'strict_ssh_verified':True,'guest_uuid':uuid,'boot_id':boot,'hostname':hostname,'policy_sha256':captures['policy_sha256'].split()[0],'services':captures['services'],'diagnostic_lines':lines[-14:],'guest_not_restarted':True,'private_key_exported':False}))
''',650)
with (HERE/'strict-guest-bootstrap-diagnostic-summary.json').open('x') as f:json.dump(r,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
print(json.dumps(r))
