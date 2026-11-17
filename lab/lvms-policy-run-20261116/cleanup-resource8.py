from pathlib import Path
import json,subprocess,datetime,time,os,hashlib,shlex,concurrent.futures
os.umask(0o077)

# Window08 300-GiB growth gate — must be present before any live mutation; not a separate previous boot
GROWTH_RECEIPT = 'lvms-retained-pool-growth-window08-receipt.json'
GROWTH_HOST_BOOT = '1ee01b00-bae0-447d-92fb-f916ba41cfb1'
def _require_growth_gate():
    p = BASE / GROWTH_RECEIPT if 'BASE' in globals() else Path('/home/ec2-user/lvms-full-20261116-policy1') / GROWTH_RECEIPT
    if not p.is_file() or p.is_symlink():
        raise ValueError('Window08 growth receipt missing: ' + GROWTH_RECEIPT)
    import json as _js
    r = _js.loads(p.read_bytes())
    if r.get('host_boot_id') != GROWTH_HOST_BOOT or r.get('new_size_gib') != 300 or r.get('old_size_gib') != 200:
        raise ValueError('Window08 growth receipt must bind 200→300 on host ' + GROWTH_HOST_BOOT + ' (same as current Window08 boot)')
    # Also require closed unqualified Window07 epoch still pinned
    q = (BASE / 'lvms-policy-run-20261116/closed-window07-inputs-v1.json') if 'BASE' in globals() else None
    if q is not None and q.is_file():
        import hashlib as _hl
        if _hl.sha256(q.read_bytes()).hexdigest() != 'e69c594d0fdfbdb071267469a0f9fefbf6b068bfd0652c8d8ec37e72c1c59f6b':
            raise ValueError('Closed Window07 inputs hash changed for Window08')

b=Path('/home/ec2-user/lvms-full-20261116-policy1');d=Path(__file__).parent;p=json.loads((b/'plan.json').read_text());window=json.loads((b/'case-window-08/window.json').read_text());end=datetime.datetime.fromisoformat(window['deadline_utc'])-datetime.timedelta(seconds=60);initial_oom=None
probe="import json,pathlib,socket;m={l.split(':')[0]:int(l.split()[1]) for l in pathlib.Path('/proc/meminfo').read_text().splitlines() if len(l.split())>1 and l.split()[1].isdigit()};v={l.split()[0]:int(l.split()[1]) for l in pathlib.Path('/proc/vmstat').read_text().splitlines()};print(json.dumps({'hostname':socket.gethostname(),'boot_id':pathlib.Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'available_mib':m['MemAvailable']/1024,'total_mib':m['MemTotal']/1024,'oom_kill_current_boot':v.get('oom_kill'),'psi_available':pathlib.Path('/proc/pressure').is_dir()}))"
def guest(n):
 args=['ssh','-F','/dev/null','-i','/home/ec2-user/.ssh/id_rsa','-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','HostKeyAlgorithms=ssh-ed25519','-o','UserKnownHostsFile='+str(b/('known_hosts.'+n['hostname'])),'-o','HostKeyAlias='+p['run']+'-'+n['hostname'],'-o','ConnectTimeout=5','core@'+n['ip'],shlex.join(['python3','-c',probe])]
 try:
  r=subprocess.run(args,capture_output=True,text=True,timeout=9);return n['hostname'],({'exit':0,**json.loads(r.stdout)} if r.returncode==0 else {'exit':r.returncode,'state':'Unknown','stderr':r.stderr[-300:]})
 except Exception as exc:return n['hostname'],{'state':'Unknown','error':type(exc).__name__}
with concurrent.futures.ThreadPoolExecutor(max_workers=3) as workers:
 while datetime.datetime.now(datetime.timezone.utc)<end and not (d/'resource-stop').exists():
  started=time.monotonic();o={'observed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'kind':'sample','host_boot_id':Path('/proc/sys/kernel/random/boot_id').read_text().strip()}
  try:
   mem={l.split(':')[0]:int(l.split()[1]) for l in Path('/proc/meminfo').read_text().splitlines() if len(l.split())>1 and l.split()[1].isdigit()};vm={l.split()[0]:int(l.split()[1]) for l in Path('/proc/vmstat').read_text().splitlines()};root=os.statvfs('/');oom=vm.get('oom_kill',0)
   if initial_oom is None:initial_oom=oom
   r=subprocess.run(['sudo','findmnt','--json','--mountpoint',p['pool_root'],'--output','SOURCE,TARGET,FSTYPE,UUID,OPTIONS'],capture_output=True,text=True,timeout=8);mounts=json.loads(r.stdout).get('filesystems',[]) if r.returncode==0 else [];verified=len(mounts)==1 and mounts[0].get('uuid')==p['pool_filesystem_uuid'] and mounts[0].get('fstype')=='xfs' and mounts[0].get('target')==p['pool_root'];pool=None
   if verified:
    r=subprocess.run(['sudo','python3','-c','import os,sys;s=os.statvfs(sys.argv[1]);print(s.f_bavail*s.f_frsize)',p['pool_root']],capture_output=True,text=True,timeout=8);pool=int(r.stdout)/1024**3 if r.returncode==0 else None
   o.update(host_available_mib=mem['MemAvailable']/1024,host_free_gib=root.f_bavail*root.f_frsize/1024**3,host_oom_kill_current_boot=oom,host_oom_kill_delta_since_sampling_start=oom-initial_oom,pool_identity_verified=verified,pool_free_gib=pool,mount=mounts)
   o['host_floor_breached']=None if pool is None else (o['host_available_mib']<4096 or o['host_free_gib']<40 or pool<40 or oom-initial_oom>0)
  except Exception as exc:o.update(host_floor_breached=None,error=type(exc).__name__+': '+str(exc))
  o['guests']=dict(workers.map(guest,p['nodes']));o['collection_seconds']=time.monotonic()-started
  with (d/'resource-observations.jsonl').open('a') as f:f.write(json.dumps(o)+'\n');f.flush();os.fsync(f.fileno())
  tmp=d/'.resource-latest.tmp';tmp.write_text(json.dumps(o));os.replace(tmp,d/'resource-latest.json')
  if o.get('host_floor_breached') is True and not (d/'resource-floor-breach.json').exists():
   with (d/'resource-floor-breach.json').open('x') as f:json.dump(o,f);f.flush();os.fsync(f.fileno())
  time.sleep(max(1,30-(time.monotonic()-started)))
with (d/'resource-monitor-finished.json').open('x') as f:json.dump({'finished_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'reason':'Fixed deadline or explicit resource-stop; no VM power action'},f)
