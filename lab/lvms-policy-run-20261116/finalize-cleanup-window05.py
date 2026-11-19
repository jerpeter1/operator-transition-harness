"""Stage pinned controllers and bind fresh host; never start guests or mount pools."""
from pathlib import Path
import base64,datetime as dt,hashlib,json,os
from remote import python,HERE as p
os.umask(0o077);sha=lambda x:hashlib.sha256(x).hexdigest();w=p/'case-window-05'
seed=json.loads((w/'window-seed.json').read_bytes());running=json.loads((w/'cloud-running.json').read_bytes());prior=json.loads((p/'case-window-04/cloud-stopped.json').read_bytes())
volumes=sorted(x['Ebs']['VolumeId'] for x in running['BlockDeviceMappings']);assert volumes==sorted(prior['retained_volume_ids']) and len(volumes)==5
# Small chunks avoid the SSH per-argument limit. Every write is exclusive or byte-identical.
for dirname in ('ha-source-v1','cleanup-source-v1'):
 for path in sorted((p/'window05-source-stage'/dirname).iterdir()):
  if not path.is_file():continue
  raw=path.read_bytes();parts=[raw[i:i+24000] for i in range(0,len(raw),24000)]
  for i,part in enumerate(parts):
   code="""from pathlib import Path
import base64,hashlib,json,os
os.umask(0o077);b=Path('/home/ec2-user/lvms-full-20261116-policy1');d=b/'case-window-05'/__DIR__;d.mkdir(exist_ok=True,parents=True,mode=0o700);path=d/__NAME__;chunk=d/(__NAME__+'.part-__I__');raw=base64.b64decode('__RAW__')
if chunk.exists():assert chunk.read_bytes()==raw
else:chunk.write_bytes(raw)
print(json.dumps({'staged_part':True}))
""".replace('__DIR__',repr(dirname)).replace('__NAME__',repr(path.name)).replace('__I__',str(i)).replace('__RAW__',base64.b64encode(part).decode())
   python(code,30)
  code="""from pathlib import Path
import hashlib,json,os
b=Path('/home/ec2-user/lvms-full-20261116-policy1');d=b/'case-window-05'/__DIR__;path=d/__NAME__;parts=[d/(__NAME__+'.part-'+str(i)) for i in range(__COUNT__)];raw=b''.join(x.read_bytes() for x in parts);assert hashlib.sha256(raw).hexdigest()=='__SHA__'
if path.exists():assert path.read_bytes()==raw
else:
 with path.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
for part in parts:part.unlink()
print(json.dumps({'staged':path.name}))
""".replace('__DIR__',repr(dirname)).replace('__NAME__',repr(path.name)).replace('__COUNT__',str(len(parts))).replace('__SHA__',sha(raw))
  python(code,30)
# Supply only the new own-schema supplemental receipt; original Blocked remains intact.
sup=(p/'closed-window03-evidence/lvms03-supplemental-offline-followup-v1.json').read_bytes();assert sha(sup)=='13b07f64f8668424e19fb2f226904f444813209f4f59613b3d36182637bfc48c'
payload={'review':base64.b64encode((p/'cleanup05-source-review.json').read_bytes()).decode(),'seed':seed,'sup':base64.b64encode(sup).decode(),'cloud':{'instance_id':running['InstanceId'],'instance_type':running['InstanceType'],'state':running['State']['Name'],'volume_ids':volumes,'previous_volume_ids':volumes,'current_volume_ids':volumes,'attachment_set_unchanged':True}}
code=r'''from pathlib import Path
import base64,datetime as dt,hashlib,json,os,sys
os.umask(0o077);b=Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads(base64.b64decode('__PAYLOAD__'));seed=p['seed'];now=dt.datetime.now(dt.timezone.utc);boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip();assert boot!=seed['previous_host_boot_id'];assert now<dt.datetime.fromisoformat(seed['preparation_cutoff_utc'])
def digest(raw):return hashlib.sha256(raw).hexdigest()
def put(path,raw):
 if path.exists():assert path.read_bytes()==raw
 else:
  with path.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
for dirname,key in [('ha-source-v1','ha_source_manifest_sha256'),('cleanup-source-v1','cleanup_source_manifest_sha256')]:
 d=b/'case-window-05'/dirname;raw=(d/'source-manifest.json').read_bytes();assert digest(raw)==seed[key]
 for name,h in json.loads(raw)['files_sha256'].items():assert Path(name).name==name and not (d/name).is_symlink() and digest((d/name).read_bytes())==h
sys.path.insert(0,str(b/'case-window-05/ha-source-v1'));import lvms_park_setup as park
names=[x.strip() for x in park.command(['sudo','virsh','list','--all','--name']).splitlines() if x.strip()];assert set(names)=={'gobase_master_'+str(i) for i in range(3)}|{'ostest_master_'+str(i) for i in range(3)} and len(names)==6
for name in names:assert park.domain_state(name)=='shut off';park.autostart_disabled(name)
timer=park.capture_timer(now,required_remaining=3600)
oldraw=(b/'case-window-04/final-ha-offline-host-raw-v3.json').read_bytes();stopraw=(b/'case-window-04/lvms-final-ha-stop-window04-v3-result.json').read_bytes();assert digest(oldraw)==seed['prior_host_raw_sha256'] and digest(stopraw)==seed['prior_stop_result_sha256'];assert timer['unit_sha256']==json.loads(oldraw)['auto_stop_timer']['unit_sha256']
put(b/seed['prior_stop_result_filename'],stopraw);put(b/seed['prior_host_raw_filename'],oldraw);put(b/'lvms03-supplemental-offline-followup-v1.json',base64.b64decode(p['sup']))
w=b/'case-window-05';w.mkdir(exist_ok=True,mode=0o700);assert not (w/'window.json').exists();cloud={**p['cloud'],'host_boot_id':boot,'observed_utc':now.isoformat()};cloudraw=json.dumps(cloud,indent=2).encode();window={**seed,'schema':'lvms-ha-followon-window-v1','host_boot_id':boot,'cloud_binding_filename':'cloud-binding.json','cloud_binding_sha256':digest(cloudraw)}
review_raw=base64.b64decode(p['review']);assert digest(review_raw)==seed['source_review_sha256'];put(w/'source-review.json',review_raw);put(w/'cloud-binding.json',cloudraw);put(w/'window.json',json.dumps(window,indent=2).encode());put(w/'host-preparation-proof.json',json.dumps({'at':now.isoformat(),'all_six_guests_off':True,'host_boot_id':boot,'timer':timer},indent=2).encode())
print(json.dumps({'window':window,'all_six_guests_off':True,'source_verified':True}))
'''.replace('__PAYLOAD__',base64.b64encode(json.dumps(payload).encode()).decode())
r=python(code,90)
with (w/'window.json').open('x') as f:json.dump(r.pop('window'),f,indent=2)
with (w/'host-and-source-prepared.json').open('x') as f:json.dump(r,f,indent=2)
print(json.dumps(r))
