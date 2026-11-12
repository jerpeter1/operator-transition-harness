"""Requalify the same installed SNO after setup-only parking, without reinstall."""
import datetime as dt,json,os,subprocess,sys,time
from common import HERE,api,save
os.umask(0o077)
resume=json.loads((HERE/'prebaseline-resumed.json').read_text());resumed=dt.datetime.fromisoformat(resume['resumed_utc']);end=resumed+dt.timedelta(minutes=25)
assert resume['os_reinstalled'] is False and resume['all_other_guests_off'] is True
intent=HERE/'resumed-readiness-start.json'
def boot_id(identity):
 return next(line.split('=',1)[1] for line in identity['guest_identity'].splitlines() if line.startswith('boot_id='))
if not intent.exists():
 old=boot_id(json.loads((HERE/'sno-ssh-identity.json').read_text()));save('resumed-readiness-start.json',{'prior_guest_boot_id':old,'resumed_utc':resume['resumed_utc']})
prior=json.loads(intent.read_text())['prior_guest_boot_id'];attempt=0
while dt.datetime.now(dt.timezone.utc)<end:
 attempt+=1;r=subprocess.run([sys.executable,str(HERE/'bind-sno-key.py')],capture_output=True,text=True,timeout=150)
 save('resume-ssh-attempt-%03d.json'%attempt,{'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr})
 if r.returncode==0:
  identity=json.loads((HERE/'sno-ssh-identity.json').read_text());current_boot=boot_id(identity)
  assert current_boot!=prior and current_boot==identity['public_key_binding']['boot_id']
  print('Current resumed guest boot and strict SSH identity verified.',flush=True);break
 time.sleep(10)
else:raise SystemExit('Current boot identity not verified within startup budget; same guest retained')
stable=None;last=None
while dt.datetime.now(dt.timezone.utc)<end:
 x=api({'node':['get','node','master-0','-o','json'],'lease':['get','lease','master-0','-n','kube-node-lease','-o','json'],'operators':['get','co','-o','json'],'application':['get','application','operator-lab-http','-n','operator-lab-gitops','-o','json']});save('resumed-startup-latest.json',x);pending=[]
 if any(v['exit']!=0 for v in x['captures'].values()):pending=['API read incomplete']
 else:
  data={k:json.loads(v['stdout']) for k,v in x['captures'].items()};node=data['node'];conditions={c['type']:c['status'] for c in node['status'].get('conditions',[])}
  if node['status']['nodeInfo']['bootID'].replace('-','').lower()!=current_boot.replace('-','').lower():pending.append('Node status has not observed current boot')
  if dt.datetime.fromisoformat(data['lease']['spec']['renewTime'].replace('Z','+00:00'))<resumed:pending.append('Node lease predates resume')
  if conditions.get('Ready')!='True' or any(conditions.get(k)!='False' for k in ['MemoryPressure','DiskPressure','PIDPressure']):pending.append('Node readiness/pressure')
  for obj in data['operators']['items']:
   c={v['type']:v['status'] for v in obj.get('status',{}).get('conditions',[])}
   if any(c.get(k)!=v for k,v in [('Available','True'),('Progressing','False'),('Degraded','False')]):pending.append(obj['metadata']['name']+':unsettled')
  app=data['application'].get('status',{})
  if app.get('sync',{}).get('status')!='Synced' or app.get('sync',{}).get('revision')!='96585cb6460c3f85142197a808fe51c577525e97' or app.get('health',{}).get('status')!='Healthy':pending.append('Pinned application not Synced/Healthy')
  reconciled=app.get('reconciledAt')
  if not reconciled or dt.datetime.fromisoformat(reconciled.replace('Z','+00:00'))<resumed:pending.append('Application reconciliation predates resume')
 now=time.monotonic()
 if pending:stable=None
 elif stable is None:stable=now
 state=tuple(sorted(pending))
 if state!=last:print({'observed_utc':x['observed_utc'],'pending':list(state)},flush=True);last=state
 if not pending and now-stable>=60:break
 time.sleep(20)
else:raise SystemExit('Resumed platform did not stabilize within original startup budget; no repair or reboot applied')
for name,args,timeout in [('capture.py',['resumed-prebaseline','1'],330),('check-etcd.py',['1'],100),('verify-fixture.py',[],150)]:subprocess.run([sys.executable,str(HERE/name),*args],check=True,timeout=timeout)
save('resumed-prebaseline-ready.json',{'status':'Passed','observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'current_guest_boot_id':current_boot,'node_lease_and_application_reconciliation_after_resume':True,'same_installed_cluster':True,'nodes':1,'etcd_voters':1,'scope':'Pre-baseline qualification only; no added-node action or full-case result'})
print('Resumed SNO, exact single voter and pinned fixture qualified before baseline.',flush=True)
