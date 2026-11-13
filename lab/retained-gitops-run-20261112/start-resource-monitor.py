import base64,json,os
from common import host_python,save,HERE
os.umask(0o077)
worker=r'''import datetime as dt,json,pathlib,subprocess,time,os
os.umask(0o077);b=pathlib.Path(__file__).resolve().parent;p=json.loads((pathlib.Path('/home/ec2-user/gitops-full-gobase-20261112')/'plan.json').read_text());end=dt.datetime.fromisoformat((b/'resource-deadline').read_text());initial_oom=None
while dt.datetime.now(dt.timezone.utc)<end and not (b/'resource-stop').exists():
 started=time.monotonic();mem={l.split(':')[0]:int(l.split()[1]) for l in pathlib.Path('/proc/meminfo').read_text().splitlines() if len(l.split())>1 and l.split()[1].isdigit()};vm={l.split()[0]:int(l.split()[1]) for l in pathlib.Path('/proc/vmstat').read_text().splitlines()};v=os.statvfs('/')
 if initial_oom is None:initial_oom=vm.get('oom_kill',0)
 o={'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'host_available_mib':mem['MemAvailable']/1024,'host_free_gib':v.f_bavail*v.f_frsize/1024**3,'host_oom_kill_delta':vm.get('oom_kill',0)-initial_oom,'guests':{}}
 for n in p['nodes']:
  name=n['hostname'];kh=pathlib.Path('/home/ec2-user/gitops-full-gobase-20261112')/('known_hosts.'+name)
  if not kh.exists():o['guests'][name]={'state':'Host key not yet independently bound; no SSH attempted'};continue
  args=['ssh','-F','/dev/null','-i','/home/ec2-user/.ssh/id_rsa','-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(kh),'-o','HostKeyAlias=gobase-'+name,'-o','ConnectTimeout=5','core@'+n['ip'],'cat /proc/meminfo; cat /proc/vmstat; test -d /proc/pressure && echo PSI_AVAILABLE=yes || echo PSI_AVAILABLE=no']
  try:
   r=subprocess.run(args,text=True,capture_output=True,timeout=9);d={l.split(':')[0]:int(l.split()[1]) for l in r.stdout.splitlines() if l.startswith(('MemAvailable:','MemTotal:'))};oom=[l for l in r.stdout.splitlines() if l.startswith('oom_kill ')]
   o['guests'][name]={'exit':r.returncode,'memory_available_mib':d.get('MemAvailable',0)/1024 if 'MemAvailable' in d else None,'memory_total_mib':d.get('MemTotal',0)/1024 if 'MemTotal' in d else None,'oom_kill_current_boot':int(oom[0].split()[1]) if oom else None,'psi_available':'PSI_AVAILABLE=yes' in r.stdout}
  except subprocess.TimeoutExpired:o['guests'][name]={'exit':124,'state':'No fresh guest metric; unknown during timeout'}
 pool=pathlib.Path(p['pool_root']);probe=subprocess.run(['findmnt','--noheadings','--mountpoint',str(pool),'--output','UUID'],capture_output=True,text=True,timeout=8);o['pool_identity_verified']=probe.returncode==0 and probe.stdout.strip()==p['pool_filesystem_uuid'];o['pool_free_gib']=None
 if o['pool_identity_verified']:
  free=int(subprocess.check_output(['sudo','python3','-c','import os,sys;s=os.statvfs(sys.argv[1]);print(s.f_bavail*s.f_frsize)',str(pool)],text=True,timeout=8));o['pool_free_gib']=free/1024**3
 breach=o['host_available_mib']<4096 or o['host_free_gib']<40 or o['host_oom_kill_delta']>0 or not o['pool_identity_verified'] or o['pool_free_gib']<40;o['host_floor_breached']=breach
 with (b/'resource-observations.jsonl').open('a') as f:f.write(json.dumps(o)+'\n')
 t=b/'.resource-latest.tmp';t.write_text(json.dumps(o,indent=2));os.replace(t,b/'resource-latest.json')
 if breach and not (b/'resource-floor-breach.json').exists():(b/'resource-floor-breach.json').write_text(json.dumps(o,indent=2))
 time.sleep(max(1,30-(time.monotonic()-started)))
(b/'resource-monitor-finished.json').write_text(json.dumps({'finished_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'reason':'Deadline or requested stop; no VM power action'}))
'''
s="import pathlib,base64,json,subprocess,datetime,os\nos.umask(0o077);b=pathlib.Path('/home/ec2-user/gitops-full-gobase-20261112')\nassert not (b/'resource-monitor-launch.json').exists(),'Observe existing resource monitor'\n(b/'resource-monitor.py').write_bytes(base64.b64decode("+repr(base64.b64encode(worker.encode()).decode())+"))\n(b/'resource-deadline').write_text("+repr(json.loads((HERE/'window.json').read_text())['deadline_utc'])+")\nwith (b/'resource-worker.stdout').open('x') as out,(b/'resource-worker.stderr').open('x') as err:\n p=subprocess.Popen(['python3',str(b/'resource-monitor.py')],stdin=subprocess.DEVNULL,stdout=out,stderr=err,start_new_session=True)\nx={'pid':p.pid,'proc_start_ticks':pathlib.Path('/proc/'+str(p.pid)+'/stat').read_text().split()[21],'started_utc':datetime.datetime.now(datetime.timezone.utc).isoformat()}\n(b/'resource-monitor-launch.json').write_text(json.dumps(x,indent=2));print(json.dumps(x))\n"
x=host_python(s,70);save('resource-monitor-launch.json',x);print(json.dumps(x))
