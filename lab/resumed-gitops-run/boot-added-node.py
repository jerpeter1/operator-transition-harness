"""Provision one uniquely bound new master, preserving the continuous case clock."""
import datetime as dt,json,os,sys,base64
from pathlib import Path
from common import HERE,host_python,save
os.umask(0o077);i=int(sys.argv[1]);assert i==2
assert json.loads((HERE/'serving-consumed-master-1.json').read_text())['status']=='Passed'
q=json.loads((HERE/'latest-platform-qualification.json').read_text());assert q['snapshot_prerequisites_pass'] is True and q['failures']==[] and q['expected_nodes']==i
age=(dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(q['observed_utc'])).total_seconds();assert 0<=age<=600
h=json.loads((HERE/'baseline-http-first600.json').read_text());assert h['complete'] is True and h['accepted'] is True and (h['recorded_samples'],h['failed_samples'],h['missing_slots'])==(600,0,0)
d=Path(q['snapshot']);apps=json.loads((d/'applications.json').read_text())['items'];argos=json.loads((d/'argocds.json').read_text())['items']
a=[x for x in apps if x['metadata']['name']=='operator-lab-http' and x['metadata']['namespace']=='operator-lab-gitops'];g=[x for x in argos if x['metadata']['name']=='operator-lab' and x['metadata']['namespace']=='operator-lab-gitops'];assert len(a)==len(g)==1
assert a[0]['status']['sync']['status']=='Synced' and a[0]['status']['health']['status']=='Healthy' and a[0]['status']['sync']['revision']=='96585cb6460c3f85142197a808fe51c577525e97' and g[0]['spec']['ha']['enabled'] is False
assert a[0]['metadata']['uid']==json.loads((HERE/'application.json').read_text())['metadata']['uid'] and g[0]['metadata']['uid']==json.loads((HERE/'argocd.json').read_text())['metadata']['uid']
et=json.loads((HERE/'latest-etcd-health.json').read_text());assert et['status']=='Passed' and et['voters']==et['healthy_endpoints']==i and et['learners']==0
assert 0<=(dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(et['observed_utc'])).total_seconds()<=600
cfg={'index':i,'pre_snapshot':q['snapshot'],'deadline_utc':json.loads((HERE/'window.json').read_text())['deadline_utc']}
s=r'''import pathlib,json,subprocess,datetime as dt,hashlib,os,base64
c=json.loads(base64.b64decode(CFG));i=c['index'];b=pathlib.Path('/home/ec2-user/gitops-fresh-gobase-20261111');obs=b/'attempt-20261112';p=json.loads((b/'plan.json').read_text());n=p['nodes'][i]
def call(a,timeout=30):return subprocess.check_output(a,text=True,timeout=timeout)
def sha(path):return call(['sudo','sha256sum',str(path)]).split()[0]
now=dt.datetime.now(dt.timezone.utc);assert (dt.datetime.fromisoformat(c['deadline_utc'])-now).total_seconds()>3600
for old in p['old_domains_retained_offline']:assert call(['sudo','virsh','domstate',old]).strip()=='shut off'
assert call(['systemctl','is-active','lab-autostop.timer']).strip()=='active'
assert call(['systemctl','is-active','gobase-proxy.service']).strip()=='active'
proof=json.loads((obs/'http-process.json').read_text());proc=pathlib.Path('/proc/'+str(proof['pid']));st=(proc/'stat').read_text().split();assert st[2]!='Z' and st[21]==proof['proc_start_ticks'];assert hashlib.sha256((proc/'cmdline').read_bytes()).hexdigest()==proof['proc_cmdline_sha256']
rows=[]
for line in (obs/'http-continuous.jsonl').read_text().splitlines():
 try:r=json.loads(line)
 except json.JSONDecodeError:continue
 if r.get('type')=='sample':rows.append(r)
assert len(rows)>=600 and all(r['ok'] is True and r['http_status']==200 and r['body_sha256']==proof['expected_sha256'] for r in rows[-5:])
assert 0<=(now-dt.datetime.fromisoformat(rows[-1]['finished_utc'])).total_seconds()<10
resource=json.loads((obs/'resource-latest.json').read_text());assert 0<=(now-dt.datetime.fromisoformat(resource['observed_utc'])).total_seconds()<90 and resource['host_floor_breached'] is False and not (obs/'resource-floor-breach.json').exists()
rp=json.loads((obs/'resource-monitor-launch.json').read_text());rs=pathlib.Path('/proc/'+str(rp['pid'])+'/stat').read_text().split();assert rs[2]!='Z' and rs[21]==rp['proc_start_ticks']
mem={l.split(':')[0]:int(l.split()[1]) for l in pathlib.Path('/proc/meminfo').read_text().splitlines() if len(l.split())>1 and l.split()[1].isdigit()};available=mem['MemAvailable']/1024;assert available-n['memory_mib']>=4608,'Insufficient measured headroom to preserve 4GiB floor plus boot margin'
v=os.statvfs('/');assert v.f_bavail*v.f_frsize>60*1024**3
assert n['name'] not in call(['sudo','virsh','list','--all','--name']).split()
for k in ['disk_path','nvram_path','serial_log']:assert subprocess.run(['sudo','test','-e',n[k]]).returncode==1,'New resource path collision'
media=json.loads((b/'join/join-media-receipt.json').read_text());m=[x for x in media['outputs'] if x['hostname']==n['hostname']];assert len(m)==1;m=m[0];assert sha(m['path'])==m['sha256']
assert m['disk_serial']=='gobase-'+n['hostname']+'-root'
xml=b/('master-'+str(i)+'.xml');assert xml.is_file()
# The first provisioning mutation is recorded once, before any new domain/disk action.
events=obs/'case-events-progress.json'
if i==1:
 assert not events.exists(),'Case already started; inspect existing progress instead of resetting'
 progress={'first_mutation_utc':dt.datetime.now(dt.timezone.utc).isoformat().replace('+00:00','Z'),'confirmed_utc':None,'converged_utc':None,'confirmation_exit_code':None,'interventions':[],'pre_local_snapshot':c['pre_snapshot'],'provisioning_actions':[]}
else:
 assert events.exists();progress=json.loads(events.read_text());assert progress['first_mutation_utc'] and progress['confirmed_utc'] is None
progress['provisioning_actions'].append({'node_index':i,'action':'Begin planned isolated control-plane provisioning','started_utc':dt.datetime.now(dt.timezone.utc).isoformat()});events.write_text(json.dumps(progress,indent=2))
iso='/var/lib/libvirt/images/gobase-20261111/master-'+str(i)+'.iso';assert subprocess.run(['sudo','test','-e',iso]).returncode==1
call(['sudo','install','-m','0640','-o','qemu','-g','qemu',m['path'],iso],60);assert sha(iso)==m['sha256']
call(['sudo','qemu-img','create','-f','qcow2',n['disk_path'],'120G']);call(['sudo','chown','qemu:qemu',n['disk_path']]);call(['sudo','chmod','0600',n['disk_path']]);call(['sudo','restorecon',iso,n['disk_path']])
info=json.loads(call(['sudo','qemu-img','info','--output=json',n['disk_path']]));assert info['virtual-size']==128849018880 and 'backing-filename' not in info
call(['sudo','virsh','define',str(xml)]);assert call(['sudo','virsh','domuuid',n['name']]).strip()==n['uuid'];assert 'disable' in call(['sudo','virsh','dominfo',n['name']]).split('Autostart:')[1].splitlines()[0]
call(['sudo','virsh','start',n['name']]);assert call(['sudo','virsh','domstate',n['name']]).strip()=='running'
for old in p['old_domains_retained_offline']:assert call(['sudo','virsh','domstate',old]).strip()=='shut off'
o={'node_index':i,'booted_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'new_guest_running':True,'old_guests_remain_off':True,'native_autostop_active':True,'guest_autostart':False,'domain_uuid_bound':True,'disk_serial':m['disk_serial'],'disk_virtual_gib':120,'iso_sha256':m['sha256'],'host_available_mib_before':available,'expected_min_after_full_allocation_mib':available-n['memory_mib'],'events':progress}
(obs/('node-'+str(i)+'-boot.json')).write_text(json.dumps(o,indent=2));print(json.dumps(o))
'''.replace('CFG',repr(base64.b64encode(json.dumps(cfg).encode()).decode()))
x=host_python(s,230);save('node-'+str(i)+'-boot.json',x);save('gitops-01-events-progress.json',x['events']);print({k:v for k,v in x.items() if k not in ['events','disk_serial']})
