"""Stage exact source bytes once; does not boot a guest or start a case."""
import argparse
import re
import base64
import json
import os
from remote import python,HERE,ROOT
os.umask(0o077)
parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--bundle-name',required=True);args=parser.parse_args()
assert re.fullmatch(r'case-source-v[0-9]+',args.bundle_name),'Explicit immutable source-bundle version required'
names=['lvms_resume_setup.py','lvms_park_setup.py','lvms_platform_capture.py',
       'lvms_primary_observation.py','lvms_io_observer.py','lvms_data_probe.py',
       'lvms_observer_binding.py','check_lvms_io_observation.py','lvms_record_archive.py',
       'check_lvms_volume_identity.py','lvms_boot_added.py','lvms_added_admission.py',
       'lvms_native_enrollment.py','lvms_topology_control.py','approve-native-node-csr.py','approve-node-csrs.py',
       'bind-serial-ssh-hostkeys.py','lvms_device_inventory.py','check_lvms_devices.py',
       'collect_lvms_guest_disk.py','lvms_node_admission.py','render_lvms_fixture.py',
       'lvms_public_hostkey.py','lvms_public_hostkey_capture.py','lvms_join_media.py','lvms_policy_artifact.py']
files={n:base64.b64encode((ROOT/'repos/transition-readiness/lab'/n).read_bytes()).decode() for n in names}
files['safe_storage.py']=base64.b64encode((ROOT/'repos/transition-readiness/lab/fresh-retained-run/safe_storage.py').read_bytes()).decode()
payload=base64.b64encode(json.dumps(files).encode()).decode()
source=r'''import base64,datetime,hashlib,json,os,pathlib
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');d=b/'__BUNDLE__';assert not d.exists() and not d.is_symlink(),'Case source already staged; inspect exact immutable bundle'
d.mkdir(mode=0o700);hashes={}
for n,v in json.loads(base64.b64decode('__FILES__')).items():
 assert pathlib.Path(n).name==n
 raw=base64.b64decode(v)
 with (d/n).open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
 hashes[n]=hashlib.sha256(raw).hexdigest()
m={'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'scope':'Source only; no case clock, first mutation, guest or disk action','files_sha256':hashes}
with (d/'source-manifest.json').open('x') as f:json.dump(m,f,indent=2);f.flush();os.fsync(f.fileno())
print(json.dumps({'staged_source_dir':str(d),'files':len(hashes),'manifest_sha256':hashlib.sha256((d/'source-manifest.json').read_bytes()).hexdigest(),'case_started':False}))
'''.replace('__FILES__',payload).replace('__BUNDLE__',args.bundle_name)
r=python(source,90)
with (HERE/(args.bundle_name+'-staged.json')).open('x') as f:json.dump(r,f,indent=2)
print(json.dumps(r))
