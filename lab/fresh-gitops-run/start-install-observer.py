import base64,json,os
from remote import run,HERE
os.umask(0o077)
s=r'''import pathlib,json,subprocess,datetime,os
os.umask(0o077);b=pathlib.Path('/home/ec2-user/gitops-fresh-gobase-20261111')
assert not (b/'install-wait-launch.json').exists(),'Observe existing installation waiter'
assert json.loads((b/'boot-sno.json').read_text())['new_sno_running']
worker="""import pathlib,subprocess,json,datetime,os
os.umask(0o077);b=pathlib.Path(__file__).resolve().parent;start=datetime.datetime.now(datetime.timezone.utc).isoformat()
try:
 with (b/'install-wait.stdout').open('x') as out,(b/'install-wait.stderr').open('x') as err:
  r=subprocess.run(['/home/ec2-user/openshift-metal3/dev-scripts/ocp/ostest/openshift-install','agent','wait-for','install-complete','--dir',str(b/'install'),'--log-level=info'],stdin=subprocess.DEVNULL,stdout=out,stderr=err,timeout=6000)
 result={'started_utc':start,'finished_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'exit':r.returncode}
except subprocess.TimeoutExpired:result={'started_utc':start,'exit':124,'timeout_seconds':6000}
(b/'install-wait-result.json').write_text(json.dumps(result,indent=2))
"""
(b/'install-wait-worker.py').write_text(worker)
with (b/'install-worker.stdout').open('x') as out,(b/'install-worker.stderr').open('x') as err:
 p=subprocess.Popen(['python3',str(b/'install-wait-worker.py')],stdout=out,stderr=err,stdin=subprocess.DEVNULL,start_new_session=True)
x={'pid':p.pid,'proc_start_ticks':pathlib.Path('/proc/'+str(p.pid)+'/stat').read_text().split()[21],'started_utc':datetime.datetime.now(datetime.timezone.utc).isoformat()};(b/'install-wait-launch.json').write_text(json.dumps(x,indent=2));print(json.dumps(x))
'''
r=run('printf %s '+base64.b64encode(s.encode()).decode()+' | base64 -d | python3 -',90)
if r.returncode:raise SystemExit('Installation observer launch incomplete; inspect same process before retrying')
x=json.loads(r.stdout);(HERE/'install-wait-launch.json').write_text(json.dumps(x,indent=2));print(json.dumps(x))
