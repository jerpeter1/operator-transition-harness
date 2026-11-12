"""Collect the existing probe at its original natural end; never launch a probe."""
import datetime as dt,json,os,subprocess,sys,time
from common import HERE,save
os.umask(0o077)
r=json.loads((HERE/'http-start-receipt.json').read_text());assert r['exit']==0
proofs=[]
for line in r['stdout'].splitlines():
 try:x=json.loads(line)
 except ValueError:continue
 if isinstance(x,dict) and 'http_process' in x:proofs.append(x['http_process'])
assert len(proofs)==1 and proofs[0]['duration_seconds']==7200
started=dt.datetime.fromisoformat(proofs[0]['started_utc']);assert started==dt.datetime.fromisoformat('2026-11-12T17:46:00.102004+00:00')
end=started+dt.timedelta(seconds=7200)
intent=HERE/'http-completion-follower-start.json'
with intent.open('x') as f:
 json.dump({'started_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'original_http_started_utc':started.isoformat(),'original_http_end_utc':end.isoformat(),'scope':'Observation only; existing probe is never restarted.'},f);f.flush();os.fsync(f.fileno())
print('Following original HTTP observer to natural end '+end.isoformat(),flush=True)
while dt.datetime.now(dt.timezone.utc)<end-dt.timedelta(seconds=60):
 time.sleep(min(30,max(0,(end-dt.timedelta(seconds=60)-dt.datetime.now(dt.timezone.utc)).total_seconds())))
r=subprocess.run([sys.executable,str(HERE/'await-completed-http.py')],timeout=700)
assert r.returncode==0,'Natural-end collection failed; inspect original observer/evidence, never restart it'
completion=json.loads((HERE/'http-natural-completion.json').read_text());summary=completion['summary']
assert summary['type']=='summary' and summary['model']=='fixed-cadence-bounded' and summary['observation_complete'] is True and summary['interrupted'] is False
assert summary['considered_slots']==7200 and dt.datetime.fromisoformat(summary['finished_utc'])>=end
outcome=json.loads((HERE/'attempt-outcome.json').read_text());assert outcome['status']=='Incomplete' and outcome['run']=='gitops-full-20261112'
assert outcome['third_node_boot_attempted'] is False and outcome['topology_confirmation_invoked'] is False and outcome['no_case_clock_reset'] is True
outcome.update({'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'http_observation_complete':True,'http_completion_receipt':'http-natural-completion.json'})
save('attempt-outcome.json',outcome)
save('http-completion-follower-result.json',{'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'status':'Collected original natural completion','original_http_end_utc':end.isoformat(),'full_case_status':'Incomplete before topology confirmation'})
print('Original HTTP completed naturally; full case remains Incomplete.',flush=True)
