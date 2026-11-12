import json
from common import host_python,save
s=r'''import pathlib,json,datetime,hashlib,math
b=pathlib.Path('/home/ec2-user/gitops-fresh-gobase-20261111/attempt-20261112');p=json.loads((b/'http-process.json').read_text());proc=pathlib.Path('/proc/'+str(p['pid']));st=(proc/'stat').read_text().split();assert st[2]!='Z' and st[21]==p['proc_start_ticks'] and hashlib.sha256((proc/'cmdline').read_bytes()).hexdigest()==p['proc_cmdline_sha256']
raw=(b/'http-continuous.jsonl').read_text();lines=raw.splitlines();rows=[]
for i,line in enumerate(lines):
 try:rows.append(json.loads(line))
 except json.JSONDecodeError:assert i==len(lines)-1 and not raw.endswith('\n')
samples=[r for r in rows if r.get('type')=='sample'];slots={math.floor(r['start_offset_seconds']+1e-6) for r in samples};res=json.loads((b/'resource-latest.json').read_text());rp=json.loads((b/'resource-monitor-launch.json').read_text());rst=pathlib.Path('/proc/'+str(rp['pid'])+'/stat').read_text().split()
o={'observed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'probe_running':True,'probe_started_utc':rows[0]['started_utc'],'planned_duration_seconds':rows[0]['duration_seconds'],'recorded_samples':len(samples),'failed_samples':sum(r['ok'] is not True for r in samples),'content_mismatches':sum(r.get('body_sha256') not in [None,p['expected_sha256']] for r in samples),'missing_slots_through_last_observed_start':len(set(range(max(slots)+1))-slots) if slots else None,'last_sample_finished_utc':samples[-1]['finished_utc'] if samples else None,'planned_window_complete':any(r.get('type')=='summary' for r in rows),'resource_monitor_same_process_running':rst[2]!='Z' and rst[21]==rp['proc_start_ticks'],'resource_floor_breach_ever_recorded':(b/'resource-floor-breach.json').exists(),'latest_resources':res,'scope':'Partial active probe, not a full transition verdict or outage SLA'}
print(json.dumps(o))
'''
x=host_python(s,45);save('running-probe-observation.json',x);print({k:v for k,v in x.items() if k!='latest_resources'})
