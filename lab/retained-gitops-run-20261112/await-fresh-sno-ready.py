"""Follow existing install result, then qualify SNO once. Never launches installer."""
import datetime as dt,json,subprocess,sys,time,os
from common import HERE,host_python,save
os.umask(0o077)
limit=dt.datetime.fromisoformat(json.loads((HERE/'window.json').read_text())['parking_start_utc'])-dt.timedelta(seconds=8100)
while dt.datetime.now(dt.timezone.utc)<limit:
 x=json.loads((HERE/'latest-install.json').read_text())
 if 'result' not in x:
  if not x.get('same_process') or x.get('process_state')=='Z':raise SystemExit('Inspect original installer; no restart authorized by observation state')
  time.sleep(30);continue
 # Confirm terminal state from the actual host, independent of the local observation.
 result=host_python("import pathlib,json;b=pathlib.Path('/home/ec2-user/gitops-full-gobase-20261112');print((b/'install-wait-result.json').read_text())",40)
 save('install-wait-result.json',result)
 assert result['exit']==0,'Original installer failed; inspect, do not restart'
 print('Original installation completed; qualifying fresh single-node baseline.',flush=True)
 for script,args,timeout in [('capture.py',['fresh-sno','1'],330),('check-etcd.py',['1'],100)]:
  r=subprocess.run([sys.executable,str(HERE/script),*args],timeout=timeout)
  if r.returncode:raise SystemExit('Fresh SNO qualification not passing; inspect saved evidence')
 save('fresh-sno-ready.json',{'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'status':'Passed','nodes':1,'etcd_voters':1,'scope':'Platform baseline only; operator fixture and full test remain pending'})
 print('Fresh SNO platform and exact single-voter health qualified.',flush=True)
 raise SystemExit(0)
raise SystemExit('Setup observation budget ended before first addition; inspect same active install. No restart, shutdown or test mutation performed.')
