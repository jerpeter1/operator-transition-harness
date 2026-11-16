import base64,json,os
from remote import python,HERE
os.umask(0o077)
worker=r'''import datetime as dt,json,os,pathlib,subprocess,time
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads((b/'plan.json').read_bytes());intent=json.loads((b/'install-followup-01-intent.json').read_bytes())
started=time.monotonic()
with (b/'install-followup-01.log').open('xb') as log:
 try:r=subprocess.run(intent['command'],stdout=log,stderr=subprocess.STDOUT,timeout=intent['limit_seconds']);code=r.returncode
 except subprocess.TimeoutExpired:code=124
 log.flush();os.fsync(log.fileno())
result={'exit':code,'started_utc':intent['at'],'finished_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'elapsed_seconds':time.monotonic()-started,'command':intent['command'],'scope':'Additional read-only native wait for same existing installation; original exit6 preserved; no installation/guest restart'}
with (b/'install-followup-01-result.json').open('x') as f:json.dump(result,f,indent=2);f.flush();os.fsync(f.fileno())
'''
payload=base64.b64encode(worker.encode()).decode()
r=python(r'''import base64,datetime as dt,hashlib,json,os,pathlib,subprocess
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads((b/'plan.json').read_bytes());n=p['nodes'][0]
assert not (b/'install-followup-01-intent.json').exists(),'Inspect same followup instead of replay'
assert json.loads((b/'install-wait-result.json').read_bytes())['exit']==6
assert not (b/'first-mutation.json').exists()
assert subprocess.check_output(['systemctl','is-active','lab-autostop.timer'],text=True).strip()=='active'
assert subprocess.check_output(['sudo','virsh','domuuid',n['name']],text=True).strip()==n['uuid']
assert subprocess.check_output(['sudo','virsh','domstate',n['name']],text=True).strip()=='running'
for other in p['nodes'][1:]:assert subprocess.check_output(['sudo','virsh','domstate',other['name']],text=True).strip()=='shut off'
now=dt.datetime.now(dt.timezone.utc);window=json.loads((b/'window.json').read_bytes());limit=min(5400,int((dt.datetime.fromisoformat(window['parking_start_utc'])-now).total_seconds())-600);assert limit>900
command=['/home/ec2-user/openshift-metal3/dev-scripts/ocp/ostest/openshift-install','agent','wait-for','install-complete','--dir',str(b/'install'),'--log-level','debug']
intent={'at':now.isoformat(),'command':command,'limit_seconds':limit,'original_wait_result_sha256':hashlib.sha256((b/'install-wait-result.json').read_bytes()).hexdigest(),'guest_uuid':n['uuid'],'scope':'Read-only followup after original native40m wait expired across connectivity setup outage; installation not restarted'}
with (b/'install-followup-01-intent.json').open('x') as f:json.dump(intent,f,indent=2);f.flush();os.fsync(f.fileno())
raw=base64.b64decode('__WORKER__');worker=b/'install-followup-01-worker.py'
with worker.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
with (b/'install-followup-01-worker.stdout').open('xb') as out,(b/'install-followup-01-worker.stderr').open('xb') as err:proc=subprocess.Popen(['python3',str(worker)],stdin=subprocess.DEVNULL,stdout=out,stderr=err,start_new_session=True)
proof={'pid':proc.pid,'start_ticks':pathlib.Path('/proc/'+str(proc.pid)+'/stat').read_text().rsplit(')',1)[1].split()[19],'host_boot_id':pathlib.Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'worker_sha256':hashlib.sha256(raw).hexdigest(),'intent':intent}
with (b/'install-followup-01-process.json').open('x') as f:json.dump(proof,f,indent=2);f.flush();os.fsync(f.fileno())
print(json.dumps(proof))
'''.replace('__WORKER__',payload),70)
with (HERE/'install-followup-01-process.json').open('x') as f:json.dump(r,f,indent=2);f.write('\n')
print(json.dumps({'following_same_installation':True,'pid':r['pid'],'limit_seconds':r['intent']['limit_seconds'],'original_exit6_preserved':True}))
