import datetime as dt,json,time,os
from common import host_python,save
os.umask(0o077)
s=r'''import pathlib,json,datetime,math,hashlib
b=pathlib.Path('/home/ec2-user/gitops-full-gobase-20261112');proof=json.loads((b/'http-process.json').read_text());pid=proof['pid'];st=pathlib.Path('/proc/'+str(pid)+'/stat').read_text().split();assert st[21]==proof['proc_start_ticks'] and st[2]!='Z'
assert hashlib.sha256(pathlib.Path('/proc/'+str(pid)+'/cmdline').read_bytes()).hexdigest()==proof['proc_cmdline_sha256']
lines=(b/'http-continuous.jsonl').read_text().splitlines();rows=[]
for i,l in enumerate(lines):
 try:rows.append(json.loads(l))
 except json.JSONDecodeError:
  assert i==len(lines)-1,'Malformed earlier probe row'
assert rows and rows[0]['type']=='start';h=rows[0];assert h['duration_seconds']==7200 and h['interval_seconds']==1 and h['timeout_seconds']==5 and h['expected_status']==200 and h['expected_body_sha256']==proof['expected_sha256'] and h['url']==proof['url']
samples=[r for r in rows if r.get('type')=='sample']
model=h.get('model')
if model=='fixed-cadence-bounded':
 assert proof.get('model')==model and proof.get('max_in_flight')==h.get('max_in_flight')==6
 chosen=[r for r in samples if type(r.get('scheduled_slot')) is int and 0<=r['scheduled_slot']<600]
 slots=[r['scheduled_slot'] for r in chosen]
 bad=[];previous=None
 for i,r in enumerate(chosen):
  try:
   when=datetime.datetime.fromisoformat(r['started_utc'].replace('Z','+00:00'));finish=datetime.datetime.fromisoformat(r['finished_utc'].replace('Z','+00:00'))
   valid=(r.get('sequence')==i and r.get('scheduled_slot')==i and math.floor(r['start_offset_seconds'])==i and finish>=when and (previous is None or when>previous))
   previous=when
  except (KeyError,TypeError,ValueError):valid=False
  if not(valid and r.get('ok') is True and r.get('http_status')==200 and r.get('body_sha256')==proof['expected_sha256'] and r.get('error') is None):bad.append(r)
 complete=len(chosen)==600 and slots==list(range(600))
else:
 assert model is None,'Unexpected HTTP sampling model'
 chosen=[r for r in samples if 0<=r['start_offset_seconds']<600]
 slots=[math.floor(r['start_offset_seconds']+1e-6) for r in chosen]
 bad=[r for r in chosen if not(r['ok'] is True and r['http_status']==200 and r['body_sha256']==proof['expected_sha256'] and r['error'] is None)]
 complete=bool(samples and samples[-1]['start_offset_seconds']>=600)
o={'observed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'window_started_utc':h['started_utc'],'window_seconds':600,'complete':complete,'accepted':complete and len(chosen)==600 and slots==list(range(600)) and not bad,'expected_slots':600,'recorded_samples':len(chosen),'failed_samples':len(bad),'missing_slots':len(set(range(600))-set(slots)),'duplicate_slots':len(slots)-len(set(slots)),'max_sample_start_gap_seconds':max([z['start_offset_seconds']-a['start_offset_seconds'] for a,z in zip(chosen,chosen[1:])],default=0),'last_observed_offset_seconds':chosen[-1]['start_offset_seconds'] if chosen else None,'sampling_model':model,'scope':'First 600 scheduled one-second workload samples only, while full continuous observation continues; no transition verdict or outage SLA'}
if complete and not (b/'http-baseline-600-result.json').exists():
 (b/'http-baseline-600-result.json').write_text(json.dumps(o,indent=2));(b/'http-baseline-600.jsonl').write_text('\n'.join(json.dumps(x) for x in [h,*chosen])+'\n')
print(json.dumps(o))
'''
end=time.monotonic()+900
while time.monotonic()<end:
 x=host_python(s,45);save('baseline-http-status.json',x)
 if x['complete']:
  save('baseline-http-first600.json',x);print(json.dumps(x),flush=True);raise SystemExit(0 if x['accepted'] else 2)
 time.sleep(30)
raise SystemExit('Baseline observation interval exceeded; inspect same probe, no restart')
