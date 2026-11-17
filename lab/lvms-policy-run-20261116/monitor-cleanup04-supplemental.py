"""Deterministic private-state polling; report only milestone changes."""
from remote import python,HERE
import datetime as dt,json,time
window=json.loads((HERE/'case-window-04/window.json').read_bytes());end=dt.datetime.fromisoformat(window['deadline_utc'])-dt.timedelta(minutes=12)
source=r'''from pathlib import Path
import json,datetime as dt
b=Path('/home/ec2-user/lvms-full-20261116-policy1');w=b/'case-window-04';out={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'workers':{}}
for name in ('supplemental-cleanup04-execution-v1',):
 d=w/name;latest=json.loads((d/'latest.json').read_bytes()) if (d/'latest.json').exists() else {};result=json.loads((d/'result.json').read_bytes()) if (d/'result.json').exists() else None
 pid=json.loads((d/'launch.json').read_bytes())['pid'];cmd=Path('/proc')/str(pid)/'cmdline';active=cmd.exists() and str(d/'worker.py').encode() in cmd.read_bytes()
 out['workers'][name]={'latest':latest,'result':result,'active':active}
resource=sorted(w.glob('resource-observer-*'));out['resource_breach']=any((d/'resource-floor-breach.json').exists() for d in resource)
if resource and (resource[-1]/'resource-latest.json').exists():
 sample=json.loads((resource[-1]/'resource-latest.json').read_bytes());out['resource_latest']={k:sample.get(k) for k in ('observed_utc','host_available_mib','host_free_gib','pool_free_gib','host_floor_breached')}
if (b/'cleanup04-supplemental-parent-outcome.json').exists():out['outcome']=json.loads((b/'cleanup04-supplemental-parent-outcome.json').read_bytes())
print(json.dumps(out))
'''
previous=None
while dt.datetime.now(dt.timezone.utc)<end:
 state=python(source,35)
 with (HERE/'case-window-04/monitor-private.jsonl').open('a') as f:f.write(json.dumps(state)+'\n')
 compact={'stages':{k:v['latest'].get('stage') for k,v in state['workers'].items()},'results':{k:(v['result'] or {}).get('exit') for k,v in state['workers'].items()},'active':{k:v['active'] for k,v in state['workers'].items()},'resource_breach':state['resource_breach'],'assessment':state.get('outcome',{}).get('assessment')}
 if compact!=previous:print(json.dumps({'at':state['at'],**compact}),flush=True);previous=compact
 if all(v['result'] is not None and not v['active'] for v in state['workers'].values()):break
 if any(not v['active'] and v['result'] is None for v in state['workers'].values()):raise RuntimeError('An owned worker exited without a terminal result; preserve evidence and inspect')
 if state['resource_breach']:raise RuntimeError('Resource floor breach recorded; inspect before further action')
 time.sleep(25)
else:raise RuntimeError('Protected twelve-minute stop reserve reached; inspect exact active phase without force')
