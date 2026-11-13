import datetime as dt,json,time,subprocess,sys,os
from pathlib import Path
os.umask(0o077);p=Path(__file__).resolve().parent
w=json.loads((p/'window.json').read_text());deadline=dt.datetime.fromisoformat(w['deadline_utc'])
while dt.datetime.now(dt.timezone.utc)<deadline:
 if (p/'compute-final.json').exists():print('Fresh run already parked.');raise SystemExit(0)
 time.sleep(min(30,max(1,(deadline-dt.datetime.now(dt.timezone.utc)).total_seconds())))
print('Fresh run bounded deadline reached; graceful parking.',flush=True)
raise SystemExit(subprocess.run([sys.executable,str(p/'park.py')]).returncode)
