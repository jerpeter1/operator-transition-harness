import base64,datetime as dt,hashlib,json,os
from pathlib import Path
from remote import python,HERE,ROOT
os.umask(0o077)
files={name:(HERE/name).read_bytes() for name in ('boot_policy_sno.py','base-policy.json','setup-inspection-gate-plan.json')}
for name in ('lvms_policy_artifact.py','lvms_setup_reboot_gate.py'):files[name]=(ROOT/'repos/transition-readiness/lab'/name).read_bytes()
payload=base64.b64encode(json.dumps({k:base64.b64encode(v).decode() for k,v in files.items()}).encode()).decode()
script=r'''import base64,datetime as dt,hashlib,json,os,pathlib,subprocess,xml.etree.ElementTree as ET
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1')
assert not (b/'setup-inspection-boot-intent.json').exists() and not (b/'boot-sno-intent.json').exists(),'Boot already attempted; inspect same domain'
assert not subprocess.check_output(['sudo','virsh','list','--name'],text=True).strip(),'Unexpected active guest'
assert json.loads((b/'build-result.json').read_bytes())['exit']==0
proof=json.loads((b/'agent-image-policy-manifest-proof.json').read_bytes());assert proof['embedded_manifest_matches'] is True
sha=subprocess.check_output(['sha256sum',str(b/'install/agent.x86_64.iso')],text=True,timeout=90).split()[0];assert sha==proof['iso_sha256']
auth=json.loads((b/'image-policy-authorization.json').read_bytes());assert auth['authorized'] is True and auth['image_count']==197 and hashlib.sha256((b/'approved-proposal.json').read_bytes()).hexdigest()==auth['proposal_sha256']
window=json.loads((b/'window.json').read_bytes());assert (dt.datetime.fromisoformat(window['parking_start_utc'])-dt.datetime.now(dt.timezone.utc)).total_seconds()>7200
hashes={}
for name,value in json.loads(base64.b64decode('__FILES__')).items():
 raw=base64.b64decode(value);hashes[name]=hashlib.sha256(raw).hexdigest()
 fd=os.open(b/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
intent={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'source_files_sha256':hashes,'iso_sha256':sha,'on_reboot':'destroy','on_crash':'destroy','reason':'Declared pre-finalOS installation inspection; no LVMS case/baseline begun','additional_nodes_untouched':True}
with (b/'setup-inspection-boot-intent.json').open('x') as f:json.dump(intent,f,indent=2);f.flush();os.fsync(f.fileno())
with (b/'setup-domain-events.log').open('xb') as out,(b/'setup-domain-events.stderr').open('xb') as err:
 monitor=subprocess.Popen(['sudo','virsh','event','--domain','gobase_master_0','--all','--loop','--timestamp','--timeout','10800'],stdin=subprocess.DEVNULL,stdout=out,stderr=err,start_new_session=True)
record={'pid':monitor.pid,'start_ticks':pathlib.Path('/proc/'+str(monitor.pid)+'/stat').read_text().rsplit(')',1)[1].split()[19],'boot_id':pathlib.Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'started_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'command':['sudo','virsh','event','--domain','gobase_master_0','--all','--loop','--timestamp','--timeout','10800']}
with (b/'setup-event-monitor.json').open('x') as f:json.dump(record,f,indent=2);f.flush();os.fsync(f.fileno())
r=subprocess.run(['python3',str(b/'boot_policy_sno.py')],capture_output=True,text=True,timeout=360)
result={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr,'event_monitor':record}
if r.returncode==0:
 for mode in ([],['--inactive']):
  xml=subprocess.check_output(['sudo','virsh','dumpxml','gobase_master_0',*mode],text=True);root=ET.fromstring(xml)
  assert root.findtext('on_reboot')==root.findtext('on_crash')=='destroy' and root.findtext('on_poweroff')=='destroy'
 result['live_and_persistent_inspection_gate_verified']=True
with (b/'setup-inspection-boot-result.json').open('x') as f:json.dump(result,f,indent=2);f.flush();os.fsync(f.fileno())
print(json.dumps(result))
'''.replace('__FILES__',payload)
result=python(script,420)
with (HERE/'setup-inspection-boot-result.json').open('x') as f:json.dump(result,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
assert result['exit']==0,'Boot attempt failed or uncertain; inspect same domain; no retry'
print('Initial live successor started; live and persistent reboot/crash inspection gates verified. Other five guests remain off; final installed-OS boot not permitted yet.',flush=True)
