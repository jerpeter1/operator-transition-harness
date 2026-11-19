import datetime as dt,json,os,sys
from remote import python,HERE
os.umask(0o077)
phase=sys.argv[1];assert phase in ('01b','02','03')
script=r'''import base64,datetime as dt,hashlib,json,os,pathlib,subprocess,sys,xml.etree.ElementTree as ET
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');phase='__PHASE__';p=json.loads((b/'plan.json').read_bytes());n=p['nodes'][0]
assert not subprocess.check_output(['sudo','virsh','list','--name'],text=True).strip(),'Never inspect a running successor disk'
x=subprocess.check_output(['sudo','virsh','dumpxml',n['name'],'--inactive'],text=True);root=ET.fromstring(x);assert root.findtext('uuid')==n['uuid']
assert root.findtext('on_reboot')==root.findtext('on_crash')=='destroy'
assert pathlib.Path(n['disk_path']).parent==pathlib.Path(p['pool_root']) and pathlib.Path(n['disk_path']).name=='master-0.qcow2'
assert root.find("./devices/disk[@device='disk']/source").get('file')==n['disk_path']
info=json.loads(subprocess.check_output(['sudo','qemu-img','info','--output=json',n['disk_path']],text=True));assert info['format']=='qcow2' and info['virtual-size']==120*1024**3 and not info.get('backing-filename')
state=subprocess.check_output(['sudo','virsh','domstate',n['name'],'--reason'],text=True).strip();assert state in ('shut off (destroyed)','shut off (shutdown)'), 'Unexpected stop reason; investigate rather than resume' 
def guestfish(tail):
 r=subprocess.run(['sudo','guestfish','--ro','-a',n['disk_path'],'run',':','mount-ro','/dev/sda3','/',*tail],capture_output=True,timeout=140)
 assert r.returncode==0,r.stderr[-300:]
 return r.stdout
raw=None;paths=[]
for path in ('/ignition/config.ign','/boot/ignition/config.ign'):
 if guestfish([':','is-file',path]).strip()==b'true':
  candidate=guestfish([':','cat',path]);assert raw is None or candidate==raw,'Ambiguous boot configs';raw=candidate;paths.append(path)
assert raw,'Boot Ignition artifact missing; preserve disk, no automatic restart'
artifact=b/('boot-at-halt-'+phase+'.ign')
with artifact.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
source_dir=b/'policy-verifier-v2';intent=json.loads((source_dir/'source.json').read_bytes());assert hashlib.sha256((source_dir/'lvms_policy_artifact.py').read_bytes()).hexdigest()==intent['source_sha256']
sys.path.insert(0,str(source_dir));import lvms_policy_artifact as gate
cfg=json.loads(raw);proposal_bytes=(b/'approved-proposal.json').read_bytes();proposal=json.loads(proposal_bytes);auth=json.loads((b/'image-policy-authorization.json').read_bytes());base=json.loads((b/'base-policy.json').read_bytes())
assert hashlib.sha256(proposal_bytes).hexdigest()==auth['proposal_sha256']
expected=gate.verify_approval(proposal,auth,base)
units=[u for c in gate.configs(cfg) for u in c.get('systemd',{}).get('units',[]) if u.get('name')=='bootkube.service' and u.get('contents')]
final=any(gate.POST_REBOOT in u['contents'] for u in units)
result={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'phase':phase,'state':state,'artifact_sha256':hashlib.sha256(raw).hexdigest(),'artifact_bytes':len(raw),'boot_config_paths':paths,'read_only':True,'disk_info':info,'bootkube_descriptions':[line for u in units for line in u['contents'].splitlines() if line.startswith('Description=')],'inspection_gate_held':True}
if final:
 result['classification']='FinalMaster'
 result['policy_proof']=gate.evaluate(cfg,proposal,auth,base)
 result['may_restore_lifecycle_and_boot_final']=result['policy_proof']['assessment']=='Verified'
else:
 files=[f for c in gate.configs(cfg) for f in c.get('storage',{}).get('files',[])]
 names={f['path'] for f in files}
 manifests=[f for f in files if f.get('path','').startswith('/opt/openshift/openshift/') and 'pinned-nightly-image-policy' in f['path']]
 assert '/usr/local/bin/bootstrap-in-place.sh' in names and '/usr/local/bin/install-to-disk.sh' in names and len(manifests)==1,'Not a proven initial BIP configuration; do not restart'
 manifest=gate.resource(manifests[0]['contents'])
 try:mc=json.loads(manifest)
 except ValueError:
  import yaml
  mc=yaml.safe_load(manifest)
 assert mc==proposal['machine_config'],'Initial BIP MC differs from approval'
 result.update({'classification':'InitialBIP','approved_master_manifest':manifests[0]['path'],'may_boot_initial_bip_with_gate_held':True,'may_restore_lifecycle_and_boot_final':False})
with (b/('boot-at-halt-'+phase+'-inspection.json')).open('x') as f:json.dump(result,f,indent=2);f.flush();os.fsync(f.fileno())
print(json.dumps(result))
'''.replace('__PHASE__',phase)
result=python(script,650)
with (HERE/('boot-at-halt-'+phase+'-inspection.json')).open('x') as f:json.dump(result,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
print(json.dumps({'phase':phase,'classification':result['classification'],'artifact_sha256':result['artifact_sha256'],'may_boot_initial_bip_with_gate_held':result.get('may_boot_initial_bip_with_gate_held',False),'may_restore_lifecycle_and_boot_final':result['may_restore_lifecycle_and_boot_final'],'policy_proof':result.get('policy_proof')}),flush=True)
