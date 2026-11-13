import json
from common import host_python,save
s=r'''import pathlib,json,datetime,hashlib,collections,math
b=pathlib.Path('/home/ec2-user/gitops-fresh-gobase-20261111/attempt-20261112');p=json.loads((b/'http-process.json').read_text());proc=pathlib.Path('/proc/'+str(p['pid']));running=False
assert hashlib.sha256((b/'probe-http.py').read_bytes()).hexdigest()==p['probe_script_sha256']
if (proc/'stat').exists():
 stat=(proc/'stat').read_text().split();running=stat[2]!='Z' and stat[21]==p['proc_start_ticks'] and hashlib.sha256((proc/'cmdline').read_bytes()).hexdigest()==p['proc_cmdline_sha256']
rows=[];raw=(b/'http-continuous.jsonl').read_text()
for i,l in enumerate(raw.splitlines()):
 try:rows.append(json.loads(l))
 except json.JSONDecodeError:assert i==len(raw.splitlines())-1 and not raw.endswith('\n')
s=[r for r in rows if r.get('type')=='sample'];bad=[r for r in s if r['ok'] is not True];slots={math.floor(r['start_offset_seconds']+1e-6) for r in s};now=datetime.datetime.now(datetime.timezone.utc);summary=rows[-1] if rows[-1].get('type')=='summary' else None;assert running or summary;assert rows[0]['type']=='start' and rows[0]['url']==p['url'] and rows[0]['expected_body_sha256']==p['expected_sha256'] and rows[0]['duration_seconds']==p['duration_seconds'];assert summary or (now-datetime.datetime.fromisoformat(s[-1]['finished_utc'])).total_seconds()<10
out={'observed_utc':now.isoformat(),'process_owned_and_running':running,'started_utc':rows[0]['started_utc'],'samples':len(s),'successful_samples':len(s)-len(bad),'failed_samples':len(bad),'missing_slots_through_last_sample':len(set(range(max(slots)+1))-slots),'failed_http_statuses':dict(collections.Counter(str(r.get('http_status')) for r in bad)),'first_failed_finished_utc':bad[0]['finished_utc'] if bad else None,'last_failed_finished_utc':bad[-1]['finished_utc'] if bad else None,'last_sample_finished_utc':s[-1]['finished_utc'],'recent_last_five_ok':len(s)>=5 and all(r['ok'] is True and r['body_sha256']==p['expected_sha256'] for r in s[-5:]),'planned_duration_seconds':rows[0]['duration_seconds'],'planned_window_complete':bool(summary and summary['observation_complete'] and not summary['interrupted']),'availability':'Not graded; missed slots unknown'}
print(json.dumps(out))
'''
x=host_python(s,45);save('http-current-summary.json',x);print(x)
