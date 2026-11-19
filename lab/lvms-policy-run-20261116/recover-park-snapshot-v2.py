import base64,json,os
from remote import python,HERE,ROOT
os.umask(0o077);names=['lvms_park_setup.py','check_lvms_volume_identity.py','lvms_device_inventory.py','safe_storage.py'];payload=base64.b64encode(json.dumps({n:base64.b64encode((ROOT/'repos/transition-readiness/lab'/('fresh-retained-run/safe_storage.py' if n=='safe_storage.py' else n)).read_bytes()).decode() for n in names}).encode()).decode()
r=python(r'''import base64,datetime as dt,hashlib,importlib.util,json,os,pathlib,subprocess,sys
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');assert (b/'lvms-setup-park-intent.json').is_file() and not (b/'lvms-setup-parked-snapshot.json').exists() and not (b/'first-mutation.json').exists();intent=json.loads((b/'lvms-setup-park-intent.json').read_bytes());p=json.loads((b/'plan.json').read_bytes());staged=b/'park-source-v3';staged.mkdir(mode=0o700);hashes={}
for name,encoded in json.loads(base64.b64decode('__FILES__')).items():
 raw=base64.b64decode(encoded);path=staged/name
 with path.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
 hashes[name]=hashlib.sha256(raw).hexdigest()
sys.path.insert(0,str(staged));import lvms_park_setup as park,lvms_device_inventory as inventory,safe_storage,check_lvms_volume_identity as evaluator
park.validate_plan(b,p);assert all(park.domain_state(name)=='shut off' for name in park.domain_names(p)),'Recovery is read-only after actual graceful shutdown only'
receipt_name='primary-setup-qualified-20261116T204521271507Z.json';receipt,receipt_sha,identity_name=park.validate_setup_receipt(b,receipt_name,p['run'],dt.datetime.fromisoformat(intent['at']));assert receipt_sha==intent['setup_receipt_sha256'];identity=park.validate_setup_identity(b,receipt,identity_name,evaluator)
initial_inventory=json.loads((b/'initial-device-20261116T202217626684Z-qualified.json').read_bytes());earlier=initial_inventory['host']['domain_xml'];current=park.capture_all_xml(p,inventory)
for name,value in current.items():assert value['xml'].strip()==earlier[name+':inactive'].strip(),'Inactive domain differs from earlier independently captured XML'
future=[n[k] for n in p['nodes'][1:] for k in ['disk_path','nvram_path','media_path']];probe='import json,os,sys;print(json.dumps({p:os.path.lexists(p) for p in json.loads(sys.argv[1])}))';absence=json.loads(subprocess.check_output(['sudo','python3','-c',probe,json.dumps(future)],text=True));assert not any(absence.values()),'Added-node resource exists before baseline marker'
timer=park.capture_timer(dt.datetime.now(dt.timezone.utc),1500);assert timer['unit_sha256']==intent['auto_stop_unit_sha256'] and timer['next_elapse_monotonic_us']==intent['auto_stop_deadline_monotonic_us']
recovery={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'reason':'Graceful shutdown succeeded; unprivileged findmnt failed on protected backing path. Metadata reads use sudo; prior 300-second OS hash timed out on a 39,918,764,032-byte file. Allow 600 seconds for the same full read-only hash; no permissions changed and no guest restarted.','original_park_intent_sha256':hashlib.sha256((b/'lvms-setup-park-intent.json').read_bytes()).hexdigest(),'all_guests_off':True,'earlier_inventory_sha256':hashlib.sha256((b/'initial-device-20261116T202217626684Z-qualified.json').read_bytes()).hexdigest(),'all_inactive_xml_match_earlier':True,'future_artifacts':absence,'source_sha256':hashes}
park.save_exclusive(b/'park-snapshot-recovery-v2-intent.json',recovery)
snapshot=park.capture_initial_state(p,inventory,safe_storage,b,receipt_sha,identity,timer,current);snapshot['park_intent_sha256']=recovery['original_park_intent_sha256'];snapshot['recovery']=recovery;park.save_exclusive(b/'lvms-setup-parked-snapshot.json',snapshot)
raw=(b/'lvms-setup-parked-snapshot.json').read_bytes();print(json.dumps({'snapshot_path':str(b/'lvms-setup-parked-snapshot.json'),'snapshot_sha256':hashlib.sha256(raw).hexdigest(),'all_guests_off':True,'read_only_snapshot_recovery':True,'initial_sno_uuid':p['nodes'][0]['uuid'],'root_disk_path':p['nodes'][0]['disk_path'],'data_disk_path':p['pool_root']+'/master-0-lvms-data.qcow2','data_disk_serial':'lvms-master-0-data','aws_stop_performed':False}))
'''.replace('__FILES__',payload),950)
with (HERE/'park-apply-summary.json').open('x') as f:json.dump(r,f,indent=2);f.write('\n')
print(json.dumps(r))
