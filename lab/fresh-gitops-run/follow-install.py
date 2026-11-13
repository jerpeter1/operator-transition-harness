import subprocess,sys,json,time,datetime as dt,os
from pathlib import Path
os.umask(0o077);p=Path(__file__).resolve().parent;end=time.monotonic()+(int(sys.argv[1]) if len(sys.argv)>1 else 900);last=None
while time.monotonic()<end:
 r=subprocess.run([sys.executable,str(p/'observe-install.py')],capture_output=True,text=True,timeout=110)
 if r.returncode:print('Observation temporarily unavailable; retaining same installation.',flush=True);time.sleep(30);continue
 x=json.loads((p/'latest-install.json').read_text())
 with (p/'install-observations.jsonl').open('a') as f:f.write(json.dumps({k:v for k,v in x.items() if k not in ['log_tail','serial_tail']})+'\n')
 phase=(x.get('result',{}).get('exit'),x['api_readyz']['status'],x['serial_public_key_marker_seen'])
 if phase!=last:
  print(json.dumps({k:v for k,v in x.items() if k not in ['log_tail','serial_tail']}),flush=True);last=phase
 if 'result' in x:raise SystemExit(0 if x['result']['exit']==0 else 2)
 if not x['same_process'] or x['process_state']=='Z':print('Waiter terminal without result; inspect actual installer.',flush=True);raise SystemExit(3)
 if x['host_available_mib']<4096 or x['host_free_gib']<40:print('Measured resource floor breach; inspect before intervention.',flush=True);raise SystemExit(4)
 time.sleep(30)
print('Observation interval ended; installation remains active unless receipt says otherwise.',flush=True)
