"""Durably bind the full-case start before any added-node mutation."""
import base64, datetime as dt, json, os
from common import HERE, host_python, save
os.umask(0o077)

def read(name):return json.loads((HERE/name).read_text())
now=dt.datetime.now(dt.timezone.utc)
q=read('latest-platform-qualification.json');e=read('latest-etcd-health.json');f=read('current-fixture-ready.json');baseline=read('baseline-http-first600.json')
assert q['snapshot_prerequisites_pass'] is True and q['failures']==[] and q['expected_nodes']==1
assert e['status']=='Passed' and e['voters']==e['members']==e['healthy_endpoints']==1 and e['learners']==0
assert f['ready'] is True and f['ha_enabled'] is False
assert baseline['accepted'] is True and baseline['complete'] is True
for v in (q,e,f):
 stamp=dt.datetime.fromisoformat(v['observed_utc']);assert stamp.tzinfo and 0<=(now-stamp).total_seconds()<=600
identity=read('fresh-identity.json')
assert identity['cluster_id'] and identity['initial_node_uid']
# Preserve exact fixture object identities as captured, not just a mutable label.
snapshot=__import__('pathlib').Path(q['snapshot'])
objects={}
for name in ('clusterversion','nodes','applications','argocds','deployments'):
 p=snapshot/(name+'.json')
 if p.exists():
  data=json.loads(p.read_text());objects[name]=[{'name':x['metadata']['name'],'namespace':x['metadata'].get('namespace'),'uid':x['metadata']['uid']} for x in data.get('items',[data])]
assert 'nodes' in objects and 'clusterversion' in objects
payload={'qualification':q,'etcd':e,'fixture':f,'baseline':baseline,'identity':identity,'object_uids':objects,'window':read('window.json')}
encoded=base64.b64encode(json.dumps(payload).encode()).decode()
code=r'''import base64,datetime as dt,hashlib,json,os,pathlib,subprocess
b=pathlib.Path('/home/ec2-user/gitops-full-gobase-20261112');c=json.loads(base64.b64decode('PAYLOAD'));now=dt.datetime.now(dt.timezone.utc)
assert not (b/'first-mutation.json').exists(),'Existing start marker: inspect original run, never reset its clock'
assert not (b/'join').exists(),'Addition media already exists; full-case start cannot be invented afterward'
pbytes=(b/'plan.json').read_bytes();p=json.loads(pbytes);assert p['run']=='gitops-full-20261112'
assert (dt.datetime.fromisoformat(c['window']['parking_start_utc'])-now).total_seconds()>7200,'Insufficient full-observation budget before parking'
for key in ('qualification','etcd','fixture'):
 stamp=dt.datetime.fromisoformat(c[key]['observed_utc']);assert stamp.tzinfo and 0<=(now-stamp).total_seconds()<=600
base=json.loads((b/'http-baseline-600-result.json').read_text())
assert base==c['baseline'] and base['accepted'] is True and base['complete'] is True
assert [base[k] for k in ('window_seconds','expected_slots','recorded_samples','failed_samples','missing_slots','duplicate_slots')]==[600,600,600,0,0,0]
proofs={}
for kind,file in [('http','http-process.json'),('resource','resource-monitor-launch.json')]:
 proof=json.loads((b/file).read_text());proc=pathlib.Path('/proc')/str(proof['pid']);st=(proc/'stat').read_text().split();cmd=(proc/'cmdline').read_bytes()
 assert st[2]!='Z' and st[21]==str(proof['proc_start_ticks']),kind+' observer PID changed'
 if 'proc_cmdline_sha256' in proof:assert hashlib.sha256(cmd).hexdigest()==proof['proc_cmdline_sha256']
 args=[x.decode() for x in cmd.split(bytes([0])) if x];source=b/('probe-http.py' if kind=='http' else 'resource-monitor.py')
 assert str(source) in args
 if kind=='http':
  a={args[i]:args[i+1] for i in range(len(args)-1) if args[i].startswith('--')}
  assert (a.get('--duration'),a.get('--interval'),a.get('--timeout'),a.get('--max-in-flight'))==('7200','1','5','6')
  assert a['--url']==c['fixture']['url'] and a['--expected-sha256']==c['fixture']['expected_body_sha256']
  assert hashlib.sha256(source.read_bytes()).hexdigest()==proof['probe_script_sha256']
  h=json.loads((b/'http-continuous.jsonl').read_text().splitlines()[0]);assert h['model']=='fixed-cadence-bounded' and h['max_in_flight']==6
  assert now<dt.datetime.fromisoformat(h['started_utc'])+dt.timedelta(seconds=7200)
 proofs[kind]={**proof,'proc_cmdline_sha256':hashlib.sha256(cmd).hexdigest(),'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest()}
r=json.loads((b/'resource-latest.json').read_text());stamp=dt.datetime.fromisoformat(r['observed_utc'])
assert 0<=(now-stamp).total_seconds()<90 and r['host_floor_breached'] is False and r['pool_identity_verified'] is True
assert not (b/'resource-floor-breach.json').exists(),'Earlier resource floor breach cannot be hidden'
for i,n in enumerate(p['nodes'][1:],1):
 assert subprocess.check_output(['sudo','virsh','domstate',n['name']],text=True).strip()=='shut off'
 xml=subprocess.check_output(['sudo','virsh','dumpxml',n['name'],'--inactive'],text=True).strip()
 assert hashlib.sha256(xml.encode()).hexdigest()==p['retained_bindings'][i]['xml_sha256']
 for k in ('disk_path','nvram_path','media_path','serial_log'):assert subprocess.run(['sudo','test','-e',n[k]],capture_output=True).returncode==1
assert subprocess.check_output(['systemctl','is-active','lab-autostop.timer'],text=True).strip()=='active'
value={'run':p['run'],'first_mutation_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'prior_observation_interrupted':False,'plan_sha256':hashlib.sha256(pbytes).hexdigest(),'http':proofs['http'],'resource':proofs['resource'],'gates':c,'scope':'Marker precedes earliest added-node media/disk/NVRAM/domain/network/boot operation; shared passive setup is separate'}
fd=os.open(b/'first-mutation.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'w') as f:json.dump(value,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
dfd=os.open(b,os.O_RDONLY);os.fsync(dfd);os.close(dfd)
events={'run':value['run'],'first_mutation_utc':value['first_mutation_utc'],'confirmed_utc':None,'converged_utc':None,'prior_observation_interrupted':False,'interventions_during_topology':[]}
fd=os.open(b/'case-events-progress.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'w') as f:json.dump(events,f,indent=2);f.flush();os.fsync(f.fileno())
dfd=os.open(b,os.O_RDONLY);os.fsync(dfd);os.close(dfd)
print(json.dumps(value))
'''.replace('PAYLOAD',encoded)
x=host_python(code,90)
save('first-mutation.json',x)
save('gitops-01-events-progress.json',{'first_mutation_utc':x['first_mutation_utc'],'confirmed_utc':None,'converged_utc':None,'interventions_during_topology':[],'prior_observation_interrupted':False,'run':x['run'],'marker':'first-mutation.json'})
print({'first_mutation_utc':x['first_mutation_utc'],'run':x['run'],'observers_verified':True})
