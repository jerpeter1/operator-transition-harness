from remote import python
import json
code=r'''from pathlib import Path
import json,datetime,subprocess
b=Path('/home/ec2-user/lvms-full-20261116-policy1');w=b/'case-window-07';out={'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'workers':{},'resource':[]}
for d in w.glob('resource-observer-*'):
 for name in ('resource-floor-breach.json','resource-latest.json'):
  p=d/name
  if p.exists():
   v=json.loads(p.read_bytes());out['resource'].append({'filename':name,**{k:v.get(k) for k in ('observed_utc','host_available_mib','host_free_gib','pool_free_gib','host_oom_kill_delta_since_sampling_start','host_floor_breached')}})
for name in ('await-resumed-ha','cleanup07-execution'):
 d=w/name;launch=json.loads((d/'launch.json').read_bytes());pid=launch['pid'];cmd=Path('/proc')/str(pid)/'cmdline'
 out['workers'][name]={'active':cmd.exists() and str(d/'worker.py').encode() in cmd.read_bytes(),'latest':json.loads((d/'latest.json').read_bytes()) if (d/'latest.json').exists() else None,'result':json.loads((d/'result.json').read_bytes()) if (d/'result.json').exists() else None}
out['cleanup_apply_intent_present']=(w/'lvms03-cleanup-successor07-apply-intent.json').exists();out['domains']=subprocess.run(['sudo','virsh','list','--all'],capture_output=True,text=True,timeout=15).stdout
print(json.dumps(out))
'''
print(json.dumps(python(code,45)))
