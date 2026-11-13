import datetime as dt,json,sys,re,concurrent.futures
from common import HERE,host_python,api,save
from guest_util import guest
resource=r'''import subprocess,json,datetime,pathlib
out={'observed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat()}
for k,args in {'memory':['cat','/proc/meminfo'],'disk':['df','-Pk','/','/var'],'vmstat':['vmstat','1','2'],'oom':['journalctl','-k','-b','--no-pager','--grep=Out of memory|oom-kill|Killed process']}.items():
 r=subprocess.run(args,capture_output=True,text=True,timeout=15);out[k]={'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr}
for k in ['cpu','memory','io']:
 p=pathlib.Path('/proc/pressure/'+k);out['psi_'+k]={'available':p.exists(),'stdout':p.read_text() if p.exists() else ''}
print(json.dumps(out))
'''
hostscript=resource.replace("['journalctl'","['sudo','journalctl'")
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
 jobs=[pool.submit(host_python,hostscript,90),pool.submit(guest,1,resource,90),pool.submit(guest,2,resource,90),pool.submit(guest,0,resource,90)];rows=[j.result() for j in jobs]
queries=api({'nodes':['get','nodes','-o','json'],'operators':['get','clusteroperators','-o','json'],'cv':['get','clusterversion','version','-o','json'],'etcd_pods':['get','pods','-n','openshift-etcd','-o','json']})
result={'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'host':rows[0],'guests':{'master-1':rows[1],'master-2':rows[2],'master-0':rows[3]},'api':queries,'failures':[],'headroom':{}}
for label,row in [('host',rows[0]),('master-1',rows[1]),('master-2',rows[2]),('master-0',rows[3])]:
 for key in ['memory','disk','vmstat']:
  if row[key]['exit']:result['failures'].append(label+' failed '+key+' capture')
 if row['memory']['exit']==0:
  available=int(re.search(r'^MemAvailable:\s+(\d+)',row['memory']['stdout'],re.M)[1])/1024;result['headroom'][label+'_mem_available_mib']=available
  if label=='host' and available<4096:result['failures'].append('Host MemAvailable below4GiB')
 if row['disk']['exit']==0:
  free=[int(x.split()[3])/1024**2 for x in row['disk']['stdout'].splitlines()[1:]];result['headroom'][label+('_root_min_free_gib' if label=='host' else '_writable_var_free_gib')]=(min(free) if label=='host' else free[-1])
  if label=='host' and min(free)<40:result['failures'].append('Host root free below40GiB')
 oom=row['oom']
 if not (oom['exit']==1 and '-- No entries --' in oom['stdout']):
  if oom['exit']!=0:result['failures'].append(label+' OOM capture failed')
  elif oom['stdout'].strip() and oom['stdout'].strip()!='-- No entries --':result['failures'].append(label+' kernel OOM evidence')
 for k in ['cpu','memory','io']:
  metric=row['psi_'+k]
  if label=='host' and not metric['available']:result['failures'].append('Missing host '+k+' PSI')
  if metric['available'] and not re.search(r'^some avg10=[0-9.]+ avg60=[0-9.]+ avg300=[0-9.]+ total=\d+',metric['stdout'],re.M):result['failures'].append(label+' malformed '+k+' PSI')
for key,row in queries['captures'].items():
 if row['exit']:result['failures'].append('API '+key+' capture failed')
if queries['captures']['nodes']['exit']==0:
 for node in json.loads(queries['captures']['nodes']['stdout'])['items']:
  conditions={x['type']:x['status'] for x in node['status']['conditions']}
  for k in ['MemoryPressure','DiskPressure','PIDPressure']:
   if conditions.get(k)!='False':result['failures'].append(node['metadata']['name']+' '+k+' notFalse')
result['status']='Passed' if not result['failures'] else 'Blocked';stamp=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ');save('runtime-'+stamp+'.json',result);save('latest-runtime.json',result);print(json.dumps({'runtime_capacity_gate':result['status'],'failures':result['failures'],'headroom':result['headroom']}),flush=True)
raise SystemExit(0 if not result['failures'] else 2)
