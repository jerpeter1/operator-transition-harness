import datetime as dt,hashlib,json,os,time
from remote import python,HERE
os.umask(0o077);end=time.monotonic()+5700;last=None
query="""import datetime as dt,hashlib,json,pathlib,subprocess
b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads((b/'install-followup-01-process.json').read_bytes());proc=pathlib.Path('/proc')/str(p['pid'])
fields=(proc/'stat').read_text().rsplit(')',1)[1].split() if (proc/'stat').exists() else None
result=json.loads((b/'install-followup-01-result.json').read_bytes()) if (b/'install-followup-01-result.json').exists() else None
proof={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'boot_matches':pathlib.Path('/proc/sys/kernel/random/boot_id').read_text().strip()==p['host_boot_id'],'pid_matches':fields is not None and fields[19]==p['start_ticks'],'state':fields[0] if fields else None,'result':result,'source_matches':hashlib.sha256((b/'install-followup-01-worker.py').read_bytes()).hexdigest()==p['worker_sha256']}
command=['oc','--kubeconfig='+str(b/'install/auth/kubeconfig'),'--request-timeout=10s','get','clusterversion','version','-o','json']
try:
 r=subprocess.run(command,capture_output=True,text=True,timeout=15)
 if r.returncode==0:
  c=json.loads(r.stdout);proof['api']={'available':True,'conditions':{v['type']:v['status'] for v in c['status'].get('conditions',[])},'release_history_state':c['status'].get('history',[{}])[0].get('state')}
 else:proof['api']={'available':False,'exit':r.returncode}
except subprocess.TimeoutExpired:proof['api']={'available':False,'exit':124}
proof['domain_state']=subprocess.check_output(['sudo','virsh','domstate','gobase_master_0','--reason'],text=True).strip()
print(json.dumps(proof))
"""
while time.monotonic()<end:
 x=python(query,60)
 with (HERE/'followup-01-observations.jsonl').open('a') as f:f.write(json.dumps(x)+'\n');f.flush();os.fsync(f.fileno())
 assert x['boot_matches'] and x['source_matches'],'Host boot/source changed; no recovery/restart'
 signature=(x['result'] is not None,json.dumps(x['api'],sort_keys=True),x['domain_state'])
 if signature!=last:
  print(json.dumps({'at':x['at'],'same_waiter':x['pid_matches'],'result':x['result'],'api':x['api'],'domain_state':x['domain_state']}),flush=True);last=signature
 if x['result'] is not None:
  with (HERE/'install-followup-01-result.json').open('x') as f:json.dump(x['result'],f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
  assert x['result']['exit']==0,'Waiter did not complete successfully; inspect original installation, never restart from timeout'
  break
 assert x['pid_matches'] and x['state'] not in ('Z','X'),'Same waiter missing/terminal without a receipt; inspect same guest'
 time.sleep(30)
else:raise SystemExit('Follow window ended; last observation is not proof installation stopped. Reattach same waiter, never restart.')
print('Existing installer completed; collecting fresh platform/SNO/exact-voter evidence.',flush=True)
value=python("""import hashlib,json,pathlib,subprocess
b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads((b/'install-followup-01-process.json').read_bytes())
original=json.loads((b/'install-wait-process.json').read_bytes())
for name,digest in original['source_files_sha256'].items():assert hashlib.sha256((b/name).read_bytes()).hexdigest()==digest
r=subprocess.run(['python3',str(b/'lvms_platform_capture.py'),'--state-dir',str(b),'--expected-nodes','1','--phase','pre-lvms-sno','--require-sno'],capture_output=True,text=True,timeout=500)
print(json.dumps({'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr}))
""",540)
with (HERE/'sno-platform-followup-01-transport.json').open('x') as f:json.dump(value,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
assert value['exit']==0,'Platform qualification incomplete; retain fresh raw evidence and inspect changed inputs'
result=json.loads(value['stdout'])
with (HERE/'sno-platform-qualified.json').open('x') as f:json.dump(result,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
print('Fresh SNO platform and exact one-voter etcd prerequisites qualified. LVMS operator/data cases still Not run.',flush=True)
