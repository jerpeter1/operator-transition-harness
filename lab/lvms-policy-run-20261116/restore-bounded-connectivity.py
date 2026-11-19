import json,os
from remote import python,HERE
os.umask(0o077)
r=python(r'''import datetime as dt,hashlib,json,os,pathlib,subprocess
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads((b/'plan.json').read_bytes());n=p['nodes'][0]
assert p['gateway']=='192.168.112.1' and p['bridge']=='gobasebm' and n['ip']=='192.168.112.80'
assert not (b/'first-mutation.json').exists() and not (b/'lvms-observation.jsonl').exists() and not (b/'connectivity-intent.json').exists(),'Setup-only finite rules; inspect existing action'
def call(args):return subprocess.check_output(args,text=True,timeout=20).strip()
assert call(['systemctl','is-active','lab-autostop.timer'])=='active'
assert call(['sudo','firewall-cmd','--get-zone-of-interface=gobasebm'])=='libvirt'
assert call(['sudo','virsh','domuuid',n['name']])==n['uuid'] and call(['sudo','virsh','domstate',n['name']])=='running'
for node in p['nodes'][1:]:assert call(['sudo','virsh','domstate',node['name']])=='shut off'
window=json.loads((b/'window.json').read_bytes());now=dt.datetime.now(dt.timezone.utc);end=dt.datetime.fromisoformat(window['deadline_utc']);seconds=min(14400,int((end-now).total_seconds())-60);assert seconds>=600
permanent=call(['sudo','firewall-cmd','--permanent','--zone=libvirt','--list-rich-rules']);before=call(['sudo','firewall-cmd','--zone=libvirt','--list-rich-rules'])
rules=['rule priority="-5" family="ipv4" source address="192.168.112.80/32" destination address="192.168.112.1/32" port port="'+port+'" protocol="tcp" accept' for port in ('6443','22623')]
intent={'at':now.isoformat(),'expires_at':(now+dt.timedelta(seconds=seconds)).isoformat(),'timeout_seconds':seconds,'rules':rules,'scope':'Pre-baseline initial LVMS guest only to existing private bridge API/MCS; no public access','permanent_before':permanent,'runtime_before':before,'reason':'Restore missed finite connectivity after host restart; diagnosed guest TCP connection refused','guest_restart':False}
with (b/'connectivity-intent.json').open('x') as f:json.dump(intent,f,indent=2);f.flush();os.fsync(f.fileno())
for rule in rules:call(['sudo','firewall-cmd','--zone=libvirt','--add-rich-rule='+rule,'--timeout='+str(seconds)])
assert call(['sudo','firewall-cmd','--permanent','--zone=libvirt','--list-rich-rules'])==permanent
for rule in rules:assert subprocess.run(['sudo','firewall-cmd','--zone=libvirt','--query-rich-rule='+rule],capture_output=True).returncode==0
result=dict(intent,finished_at=dt.datetime.now(dt.timezone.utc).isoformat(),runtime_after=call(['sudo','firewall-cmd','--zone=libvirt','--list-rich-rules']),permanent_unchanged=True,existing_runtime_rules_not_removed=True)
with (b/'bounded-connectivity.json').open('x') as f:json.dump(result,f,indent=2);f.flush();os.fsync(f.fileno())
print(json.dumps({'expires_at':result['expires_at'],'timeout_seconds':seconds,'source':'192.168.112.80/32','destination':'192.168.112.1/32','ports':[6443,22623],'permanent_unchanged':True,'guest_restart':False}))
''',90)
with (HERE/'bounded-connectivity.json').open('x') as f:json.dump(r,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
print(json.dumps(r))
