import datetime as dt,json,time,os
from remote import python,HERE
os.umask(0o077)
end=time.monotonic()+2700
last=None
while time.monotonic()<end:
 value=python("""import datetime as dt,json,pathlib,subprocess,xml.etree.ElementTree as ET
b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads((b/'plan.json').read_bytes());node=p['nodes'][0]
xml=subprocess.check_output(['sudo','virsh','dumpxml',node['name'],'--inactive'],text=True);root=ET.fromstring(xml);assert root.findtext('uuid')==node['uuid']
assert root.findtext('on_reboot')==root.findtext('on_crash')=='destroy' and root.findtext('on_poweroff')=='destroy'
state=subprocess.check_output(['sudo','virsh','domstate',node['name'],'--reason'],text=True).strip()
others={n:subprocess.check_output(['sudo','virsh','domstate',n],text=True).strip() for n in ['ostest_master_0','ostest_master_1','ostest_master_2','gobase_master_1','gobase_master_2']}
assert all(x=='shut off' for x in others.values())
events=(b/'setup-domain-events.log').read_text(errors='replace').splitlines()[-8:]
print(json.dumps({'at':dt.datetime.now(dt.timezone.utc).isoformat(),'state':state,'events':events,'others_off':True,'inspection_gate':True}))
""",45)
 with (HERE/'natural-halt-observations.jsonl').open('a') as f:f.write(json.dumps(value)+'\n');f.flush();os.fsync(f.fileno())
 signature=(value['state'],str(value['events']))
 if signature!=last:
  print(json.dumps(value),flush=True);last=signature
 if value['state'].startswith('shut off'):
  with (HERE/'natural-halt.json').open('x') as f:json.dump(value,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
  print('Natural gated halt observed. Inspect same disk read-only before any restart.',flush=True);raise SystemExit(0)
 time.sleep(15)
raise SystemExit('Observation bound reached; this does not stop or classify installation. Inspect SAME guest/process; never restart from timeout alone.')
