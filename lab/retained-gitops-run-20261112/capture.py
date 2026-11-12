import base64,datetime as dt,importlib.util,io,json,tarfile,sys,os
from pathlib import Path
from common import HERE,ROOT,run,save
os.umask(0o077)
label=sys.argv[1] if len(sys.argv)>1 else 'snapshot';assert label.replace('-','').isalnum()
remote='/home/ec2-user/gitops-full-gobase-20261112/evidence'
name=label+'-'+dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
encoded=base64.b64encode((ROOT/'repos/transition-readiness/lab/collect-cluster-evidence.sh').read_bytes()).decode()
script=f'''set -eu
umask 077
mkdir -p {remote}
printf %s {encoded} | base64 -d > {remote}/collect.sh
export PATH=/usr/local/bin:/usr/bin:/bin
export KUBECONFIG=/home/ec2-user/gitops-full-gobase-20261112/install/auth/kubeconfig
timeout 180 bash {remote}/collect.sh {remote}/{name} > {remote}/{name}.log
for row in 'fixture-configmap configmap operator-lab-http-content -n operator-lab-app' 'fixture-route route operator-lab-http -n operator-lab-app' 'machineconfigs machineconfigs' 'infra-crd crd infrastructures.config.openshift.io'; do
 set -- $row; f=$1; shift
 oc --request-timeout=20s get "$@" -o json > {remote}/{name}/$f.json 2> {remote}/{name}/$f.stderr || mv {remote}/{name}/$f.json {remote}/{name}/$f.partial
done
tar -C {remote}/{name} -czf - . | base64 -w0
'''
r=run(script,290);assert r.returncode==0,'Snapshot failed; private receipt retained'
dest=HERE/name;dest.mkdir(mode=0o700)
with tarfile.open(fileobj=io.BytesIO(base64.b64decode(r.stdout)),mode='r:gz') as a:
 for item in a.getmembers():
  if item.isfile():(dest/Path(item.name).name).write_bytes(a.extractfile(item).read())
repo=ROOT/'repos/transition-readiness';s=importlib.util.spec_from_file_location('check',repo/'lab/check-baseline.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
fail=m.evaluate(dest,'sha256:7ff38a397758086946e04ec5805dfe1f975bb005bb5853aeed50821fca5a6f1c',int(sys.argv[2]) if len(sys.argv)>2 else 1,dt.datetime.now(dt.timezone.utc),600)
if (int(sys.argv[2]) if len(sys.argv)>2 else 1)==1:
 spec=importlib.util.spec_from_file_location('sno',repo/'lab/qualify-sno.py');sno=importlib.util.module_from_spec(spec);spec.loader.exec_module(sno)
 evaluated=sno.evaluate(dest,'sha256:7ff38a397758086946e04ec5805dfe1f975bb005bb5853aeed50821fca5a6f1c',dt.datetime.now(dt.timezone.utc),600)
 fail=sorted(set(fail+evaluated['failures']))
if not (dest/'nodes.json').exists():
 result={'snapshot_prerequisites_pass':False,'failures':fail,'snapshot':str(dest),'scope':'Incomplete capture; preserved partial resources'}
 save('latest-platform-qualification.json',result);save(label+'-capture.json',result);print(json.dumps(result),flush=True);raise SystemExit(2)
plan=json.loads((HERE/'prepared-inputs.json').read_text())['plan'];count=int(sys.argv[2]) if len(sys.argv)>2 else 1
nodes=json.loads((dest/'nodes.json').read_text())['items'];expected={x['hostname']:x['uuid'].lower() for x in plan['nodes'][:count]}
actual={x['metadata']['name']:x.get('status',{}).get('nodeInfo',{}).get('systemUUID','').lower() for x in nodes}
if actual!=expected:fail.append('Fresh node identity set differs from retained hardware bindings')
cluster_id=json.loads((dest/'clusterversion.json').read_text())['spec']['clusterID']
# Reject every prior cluster identity while preserving the same virtual hardware.
prior_roots=[ROOT/'lab/private/remaining-enrollment-20261111',ROOT/'lab/private/gitops-fresh-20261111',ROOT/'lab/private/gitops-resume-20261112']
for prior in prior_roots:
 for old_cv in prior.glob('*/clusterversion.json'):
  previous=json.loads(old_cv.read_text())
  if cluster_id==previous.get('spec',{}).get('clusterID'):fail.append('Fresh cluster retained prior cluster identity: '+prior.name)
  old_nodes=old_cv.parent/'nodes.json'
  if old_nodes.exists():
   old_uids={n['metadata']['uid'] for n in json.loads(old_nodes.read_text()).get('items',[])}
   if old_uids & {n['metadata']['uid'] for n in nodes}:fail.append('Fresh cluster retained prior Kubernetes Node identity')
binding=HERE/'fresh-identity.json'
identity={'cluster_id':cluster_id,'initial_node_uid':next((x['metadata']['uid'] for x in nodes if x['metadata']['name']=='master-0'),None),'initial_system_uuid':expected['master-0']}
if binding.exists():
 if json.loads(binding.read_text())!=identity:fail.append('Fresh cluster or initial node identity changed from baseline')
elif not fail:save('fresh-identity.json',identity)
result={'snapshot_prerequisites_pass':not fail,'failures':fail,'snapshot':str(dest),'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'expected_nodes':count,'scope':'Fresh fixture platform prerequisite snapshot; GitOps baseline, API routing and continuous case evidence are separate'}
save('latest-platform-qualification.json',result);save(label+'-capture.json',result)
print(json.dumps(result),flush=True)
raise SystemExit(0 if not fail else 2)
