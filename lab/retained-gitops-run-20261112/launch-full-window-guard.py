"""Start one cloud-connected deadline guard for the new parked-setup resume."""
import datetime as dt,hashlib,json,os,subprocess,sys,time
from pathlib import Path
p=Path(__file__).resolve().parent;os.umask(0o077)
assert (p/'setup-window-retired.json').exists() and (p/'setup-window-archive-intent.json').exists()
assert not (p/'compute-final.json').exists() and not (p/'full-window-guard-launch.json').exists()
end=time.monotonic()+60
while time.monotonic()<end:
 try:
  raw=(p/'window.json').read_bytes();window=json.loads(raw);break
 except (OSError,ValueError):time.sleep(.2)
else:raise SystemExit('New bounded window not created; no guard or instance start retried')
old=json.loads((p/'prebaseline-parked.json').read_text());started=dt.datetime.fromisoformat(window['started_utc']);assert started>dt.datetime.fromisoformat(old['observed_utc'])
assert dt.datetime.fromisoformat(window['deadline_utc'])<=started+dt.timedelta(minutes=225)
fd=os.open(p/'full-window-guard-launch.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'w') as f:json.dump({'pid':os.getpid(),'process_start':subprocess.check_output(['ps','-p',str(os.getpid()),'-o','lstart='],text=True).strip(),'window_sha256':hashlib.sha256(raw).hexdigest(),'launched_utc':dt.datetime.now(dt.timezone.utc).isoformat()},f,indent=2);f.flush();os.fsync(f.fileno())
print('New bounded-window deadline guard active.',flush=True)
os.execv(sys.executable,[sys.executable,str(p/'deadline.py')])
