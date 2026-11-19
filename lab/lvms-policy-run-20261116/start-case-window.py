"""Start the same stopped small host once; keep SSH key and alias pins unchanged."""
import argparse
import re
import datetime as dt
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import subprocess
import time

BASE = Path(__file__).resolve().parent
IID = 'i-05679c215e5176bbb'
PREFIX = ['aws', '--profile', 'microshift-dev', '--region', 'us-west-2', 'ec2']
os.umask(0o077)

def save(path, value):
    with path.open('x') as stream:
        json.dump(value, stream, indent=2);stream.flush();os.fsync(stream.fileno())

def aws(args):
    return json.loads(subprocess.check_output(PREFIX + args + ['--output', 'json'],text=True,timeout=35))

snapshot_raw = (BASE/'lvms-setup-parked-snapshot.json').read_bytes()
assert hashlib.sha256(snapshot_raw).hexdigest() == 'feea7f5157ca03f60214299aed10cdf56969653c89eb68e396bb5b996faae0ba'
snapshot = json.loads(snapshot_raw)
assert snapshot['all_guests_off'] and all(s=='shut off' for s in snapshot['guest_states'].values())
parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--window-name',required=True);options=parser.parse_args()
assert re.fullmatch(r'case-window-[0-9]{2}',options.window_name),'Explicit direct case-window-NN name required'
windowdir = BASE/options.window_name
assert not windowdir.exists(), 'Window action already exists; inspect, never blindly restart'
x = aws(['describe-instances','--instance-ids',IID])['Reservations'][0]['Instances'][0]
assert x['InstanceId']==IID and x['InstanceType']=='r7i.2xlarge' and x['State']['Name']=='stopped'
attached = {v['Ebs']['VolumeId'] for v in x['BlockDeviceMappings']}
assert {snapshot['owned_pool']['volume_id'], snapshot['owned_pool']['root_volume_id']} <= attached
binding_path = BASE/'ssh-binding.json'
binding = json.loads(binding_path.read_bytes())
assert set(binding)=={'host','user','host_key_alias','identity_file','known_hosts_file'}
pins = {name: hashlib.sha256(Path(binding[name]).read_bytes()).hexdigest()
        for name in ('identity_file','known_hosts_file')}
windowdir.mkdir(mode=0o700)
now = dt.datetime.now(dt.timezone.utc)
window = {'started_utc':now.isoformat(), 'parking_start_utc':(now+dt.timedelta(minutes=210)).isoformat(),
          'deadline_utc':(now+dt.timedelta(minutes=225)).isoformat(), 'instance_id':IID,
          'scope':'Current user goal: complete LVMS qualification and three cases; same smaller host and four-hour timer, retained storage and trust. Timing measured without verdicts.',
          'snapshot_sha256':hashlib.sha256(snapshot_raw).hexdigest()}
save(windowdir/'window.json', window)
save(windowdir/'cloud-start-intent.json',{'at':now.isoformat(),'instance_id':IID,'ssh_binding_before':binding,'pinned_file_sha256':pins})
save(windowdir/'cloud-start-result.json',aws(['start-instances','--instance-ids',IID]))
for _ in range(60):
    x=aws(['describe-instances','--instance-ids',IID])['Reservations'][0]['Instances'][0]
    if x['State']['Name']=='running' and x.get('PublicIpAddress'):
        assert x['InstanceType']=='r7i.2xlarge'
        ipaddress.IPv4Address(x['PublicIpAddress'])
        save(windowdir/'cloud-running.json',{k:x[k] for k in ('InstanceId','InstanceType','PublicIpAddress','LaunchTime','State')})
        assert json.loads(binding_path.read_bytes())==binding
        for name,digest in pins.items():assert hashlib.sha256(Path(binding[name]).read_bytes()).hexdigest()==digest
        updated=dict(binding,host=x['PublicIpAddress'])
        temporary=BASE/('ssh-binding.'+options.window_name+'.tmp')
        save(temporary,updated);os.replace(temporary,binding_path)
        save(windowdir/'ssh-address-refreshed.json',{'at':dt.datetime.now(dt.timezone.utc).isoformat(),'host_address_only_changed':True,'pins_unchanged':pins,'host_key_alias':binding['host_key_alias']})
        print(json.dumps({'instance_id':IID,'state':'running','type':x['InstanceType'],'window':options.window_name+'/window.json','ssh_pins_preserved':True}))
        break
    time.sleep(5)
else:raise RuntimeError('Startup not confirmed; inspect existing intent before continuing')
