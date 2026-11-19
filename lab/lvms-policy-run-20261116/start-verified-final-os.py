import datetime as dt,json,os
from remote import python,HERE
os.umask(0o077)
script=r'''import datetime as dt,hashlib,json,os,pathlib,subprocess,sys,xml.etree.ElementTree as ET
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads((b/'plan.json').read_bytes());n=p['nodes'][0]
assert not (b/'policy-activation-intent.json').exists(),'Final boot already attempted; inspect same guest'
assert not subprocess.check_output(['sudo','virsh','list','--name'],text=True).strip()
now=dt.datetime.now(dt.timezone.utc);window=json.loads((b/'window.json').read_bytes());assert (dt.datetime.fromisoformat(window['parking_start_utc'])-now).total_seconds()>3600
assert subprocess.check_output(['systemctl','is-active','lab-autostop.timer'],text=True).strip()=='active'
proof=json.loads((b/'boot-at-halt-01b-inspection.json').read_bytes());assert proof['classification']=='FinalMaster' and proof['may_restore_lifecycle_and_boot_final'] is True
xml=subprocess.check_output(['sudo','virsh','dumpxml',n['name'],'--inactive'],text=True).strip();root=ET.fromstring(xml)
assert root.findtext('uuid')==n['uuid'] and root.findtext('on_reboot')==root.findtext('on_crash')=='destroy'
assert root.find("./devices/disk[@device='disk']/source").get('file')==n['disk_path']
r=subprocess.run(['sudo','guestfish','--ro','-a',n['disk_path'],'run',':','mount-ro','/dev/sda3','/',':','cat',proof['boot_config_paths'][0]],capture_output=True,timeout=140)
assert r.returncode==0 and hashlib.sha256(r.stdout).hexdigest()==proof['artifact_sha256'],'Actual disk boot config changed after verification'
source_dir=b/'policy-verifier-v2';source_proof=json.loads((source_dir/'source.json').read_bytes());assert hashlib.sha256((source_dir/'lvms_policy_artifact.py').read_bytes()).hexdigest()==source_proof['source_sha256']
sys.path.insert(0,str(source_dir));import lvms_policy_artifact as gate
proposal_bytes=(b/'approved-proposal.json').read_bytes();auth=json.loads((b/'image-policy-authorization.json').read_bytes());assert hashlib.sha256(proposal_bytes).hexdigest()==auth['proposal_sha256'] and auth['authorized'] is True
verified=gate.evaluate(json.loads(r.stdout),json.loads(proposal_bytes),auth,json.loads((b/'base-policy.json').read_bytes()));assert verified['assessment']=='Verified'
sys.path.insert(0,str(b));from lvms_setup_reboot_gate import set_gate
setup_intent=json.loads((b/'setup-inspection-boot-intent.json').read_bytes());assert hashlib.sha256((b/'lvms_setup_reboot_gate.py').read_bytes()).hexdigest()==setup_intent['source_files_sha256']['lvms_setup_reboot_gate.py']
restored=set_gate(xml,n['uuid'],False)
file=b/'master-0-policy-verified.xml'
fd=os.open(file,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'w') as f:f.write(restored);f.flush();os.fsync(f.fileno())
subprocess.run(['virt-xml-validate',str(file),'domain'],capture_output=True,text=True,check=True,timeout=20)
mem={l.split(':')[0]:int(l.split()[1]) for l in pathlib.Path('/proc/meminfo').read_text().splitlines() if len(l.split())>1 and l.split()[1].isdigit()};assert mem['MemAvailable']/1024>n['memory_mib']+6144
for pool in ['/var/lib/libvirt/images/lvms-full-20261116','/var/lib/libvirt/images/gitops-full-20261112-serial3h']:
 m=json.loads(subprocess.check_output(['findmnt','--json','--mountpoint',pool,'--output','TARGET,OPTIONS'],text=True))['filesystems'];assert len(m)==1 and 'ro' in m[0]['options'].split(',')
record={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'run':p['run'],'guest_uuid':n['uuid'],'approved_digest_count':197,'artifact_sha256':proof['artifact_sha256'],'policy_sha256':verified['policy_sha256'],'policy_proof':verified,'before_xml_sha256':hashlib.sha256(xml.encode()).hexdigest(),'restored_xml_sha256':hashlib.sha256(restored.encode()).hexdigest(),'lifecycle_restore':{'on_reboot':'restart','on_crash':'restart','on_poweroff':'destroy'},'scope':'Final OS firstboot after actual disk policy proof; setup only, no LVMS baseline'}
with (b/'policy-activation-intent.json').open('x') as f:json.dump(record,f,indent=2);f.flush();os.fsync(f.fileno())
subprocess.run(['sudo','virsh','define',str(file)],check=True,capture_output=True,text=True,timeout=30)
for mode in (['--inactive'],):
 x=ET.fromstring(subprocess.check_output(['sudo','virsh','dumpxml',n['name'],*mode],text=True));assert x.findtext('uuid')==n['uuid'] and x.findtext('on_reboot')==x.findtext('on_crash')=='restart'
subprocess.run(['sudo','virsh','start',n['name']],check=True,capture_output=True,text=True,timeout=45)
state=subprocess.check_output(['sudo','virsh','domstate',n['name']],text=True).strip();assert state=='running'
for other in p['nodes'][1:]:assert subprocess.check_output(['sudo','virsh','domstate',other['name']],text=True).strip()=='shut off'
for old in p['retained_bindings']:assert subprocess.check_output(['sudo','sha256sum',old['old_nvram']],text=True).split()[0]==old['old_nvram_sha256']
record['started_at']=dt.datetime.now(dt.timezone.utc).isoformat();record['state']=state;record['old_nvram_unchanged']=True;record['other_guests_off']=True
with (b/'verified-final-os-boot.json').open('x') as f:json.dump(record,f,indent=2);f.flush();os.fsync(f.fileno())
print(json.dumps(record))
'''
result=python(script,230)
with (HERE/'verified-final-os-boot.json').open('x') as f:json.dump(result,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
print('Final installed OS started after exact policy proof; original reboot/crash behavior restored, prior disks/NVRAM preserved, other guests remain off.',flush=True)
