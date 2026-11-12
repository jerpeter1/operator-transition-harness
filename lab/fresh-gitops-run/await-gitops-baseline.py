"""Continue authorized fresh-fixture setup only after native install and strict checks."""
import datetime as dt,fcntl,json,os,subprocess,sys,time
from pathlib import Path
os.umask(0o077);p=Path(__file__).resolve().parent
window=json.loads((p/'window.json').read_text());deadline=dt.datetime.fromisoformat(window['parking_start_utc'])
def now():return dt.datetime.now(dt.timezone.utc)
def record(phase,**extra):
 (p/'baseline-pipeline-state.json').write_text(json.dumps({'phase':phase,'observed_utc':now().isoformat(),**extra},indent=2));print(phase,flush=True)
def step(label,args,timeout):
 record(label)
 with (p/(label+'.stdout')).open('x') as out,(p/(label+'.stderr')).open('x') as err:
  r=subprocess.run([sys.executable,*args],stdout=out,stderr=err,timeout=timeout)
 if r.returncode:record('Stopped at failed setup gate',step=label,exit=r.returncode);raise SystemExit(r.returncode)
with (p/'baseline-pipeline.lock').open('a') as lock:
 fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 assert not (p/'baseline-pipeline-finished.json').exists(),'Pipeline already completed; inspect existing result'
 record('Waiting for same native installer')
 while now()<deadline:
  if (p/'latest-install.json').exists():
   x=json.loads((p/'latest-install.json').read_text());age=(now()-dt.datetime.fromisoformat(x['observed_utc'])).total_seconds()
   if 'result' in x and 0<=age<90:
    if x['result']['exit']!=0:record('Native installation did not complete',result=x['result']);raise SystemExit(2)
    assert x['old_domains_off'] and x['domain_state']=='running' and x['host_available_mib']>=4096 and x['host_free_gib']>=40
    break
   if not x.get('same_process',True) and 'result' not in x and 0<=age<90:record('Native waiter terminal without result; inspect actual state');raise SystemExit(3)
  time.sleep(15)
 else:record('Setup window ended before native installation completed');raise SystemExit(4)
 step('fresh-sno-platform-capture',[str(p/'capture.py'),'fresh-sno-platform','1'],330)
 step('install-pinned-gitops',[str(p/'install-gitops.py')],1900)
 step('configure-pinned-fixture',[str(p/'setup-fixture.py')],1900)
 step('fresh-sno-gitops-capture',[str(p/'capture.py'),'fresh-sno-gitops','1'],330)
 stop_deadline=dt.datetime.fromisoformat(window['deadline_utc'])
 if (stop_deadline-now()).total_seconds()<7320:
  record('Fixture ready; planned probe window needs scheduling before start');raise SystemExit(5)
 step('start-continuous-http',[str(p/'start-http.py')],120)
 result={'phase':'Fresh SNO GitOps fixture ready; continuous HTTP observation started','observed_utc':now().isoformat(),'nodes_added':0,'full_original_case_complete':False}
 (p/'baseline-pipeline-finished.json').write_text(json.dumps(result,indent=2));record(result['phase'])
