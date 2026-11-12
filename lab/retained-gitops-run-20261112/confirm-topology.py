"""Confirm topology only after fresh-run, observer, storage, and approval gates pass."""
import datetime as dt
import hashlib
import json
from pathlib import Path
import base64
import glob

from common import HERE, host_python, save


def read(name):
    return json.loads((HERE / name).read_text())


def age(value, limit):
    stamp = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    seconds = (dt.datetime.now(dt.timezone.utc) - stamp).total_seconds()
    assert stamp.tzinfo and 0 <= seconds < limit, f"stale/future receipt: {value}"


marker = read("first-mutation.json")
event_path = HERE / "case-events-progress.json"
events = json.loads(event_path.read_text()) if event_path.exists() else read("gitops-01-events-progress.json")
plan = read("prepared-inputs.json")["plan"]
assert marker["run"] == plan["run"] == "gitops-full-20261112"
assert marker["prior_observation_interrupted"] is False
assert events["run"] == marker["run"] and events["first_mutation_utc"] == marker["first_mutation_utc"]
assert events["confirmed_utc"] is None and events["converged_utc"] is None
assert marker["gates"]["qualification"]["expected_nodes"] == 1
age(marker["first_mutation_utc"], 60 * 60 * 24)

q = read("pre-topology-capture.json")
assert q["snapshot_prerequisites_pass"] and q["expected_nodes"] == 3 and q["failures"] == []
age(q["observed_utc"], 600)
assert read("routing-qualification.json")["status"] == "Passed"
assert read("topology-preview.json")["exit"] == 0
assert read("gitops-post-enrollment.json")["status"] == "Passed"
assert read("http-start-receipt.json")["exit"] == 0

snapshot = Path(q["snapshot"])
argocd = json.loads((snapshot / "argocds.json").read_text())
argo = next(x for x in argocd["items"] if x["metadata"]["name"] == "operator-lab" and x["metadata"]["namespace"] == "operator-lab-gitops")
assert argo["spec"]["ha"]["enabled"] is False
contract = read("execution-contract.json")
assert contract["topology_confirmation_authorized"] is True

marker_hash = hashlib.sha256(json.dumps(marker, sort_keys=True).encode()).hexdigest()
signers = {
    "kubernetes.io/kube-apiserver-client-kubelet": "client",
    "kubernetes.io/kubelet-serving": "serving",
}
approvals = []
for receipt_path in glob.glob(str(HERE / "native-csr-review-master-*.json")):
    receipt = json.loads(Path(receipt_path).read_text())
    if receipt.get("mode") != "approved":
        continue
    node, signer, name, uid = receipt.get("node"), signers.get(receipt.get("signer")), receipt.get("name"), receipt.get("uid")
    assert node in {"master-1", "master-2"} and signer in {"client", "serving"}
    assert receipt.get("writes") == [name] and isinstance(uid, str) and uid
    approvals.append({"node": node, "signer": signer, "signer_name": receipt["signer"], "name": name, "uid": uid, "spki_sha256": receipt.get("spkiSha256"), "boot_id": receipt.get("bootId")})
expected_pairs = {(node, signer) for node in ("master-1", "master-2") for signer in ("client", "serving")}
assert {(x["node"], x["signer"]) for x in approvals} == expected_pairs and len(approvals) == len(expected_pairs), "approved native CSR receipts are missing or duplicated"
for node in ("master-1", "master-2"):
    consumed = read("serving-consumed-" + node + ".json")
    serving = next(x for x in approvals if x["node"] == node and x["signer"] == "serving")
    assert consumed["status"] == "Passed" and consumed["node"] == node
    assert consumed["csr"] == serving["name"] and consumed["uid"] == serving["uid"]
approval_payload = base64.b64encode(json.dumps(approvals).encode()).decode()
script = r'''import datetime as dt,hashlib,json,os,pathlib,subprocess, time
b=pathlib.Path('/home/ec2-user/gitops-full-gobase-20261112');now=dt.datetime.now(dt.timezone.utc)
def load(n):return json.loads((b/n).read_text())
def fresh(stamp,limit):
 t=dt.datetime.fromisoformat(stamp.replace('Z','+00:00'));age=(now-t).total_seconds();assert t.tzinfo and 0<=age<limit
base=['/usr/local/bin/oc','--kubeconfig=/home/ec2-user/gitops-full-gobase-20261112/install/auth/kubeconfig','--request-timeout=30s']
assert json.loads(subprocess.check_output(['/usr/local/bin/oc','version','--client','-o','json']))['clientVersion']['gitCommit']=='2f55121aecb29c388ce2f8a6aab1705d911c494a'
plan=load('plan.json');assert plan['run']=='gitops-full-20261112'
marker=load('first-mutation.json');events=load('case-events-progress.json')
assert hashlib.sha256(json.dumps(marker,sort_keys=True).encode()).hexdigest()=='MARKER_HASH'
approval_bundle=json.loads(__import__('base64').b64decode('APPROVAL_PAYLOAD'))
assert marker['run']==plan['run'] and marker['prior_observation_interrupted'] is False
assert events['run']==marker['run'] and events['first_mutation_utc']==marker['first_mutation_utc'] and events['confirmed_utc'] is None and events['converged_utc'] is None
assert marker['gates']['qualification']['expected_nodes']==1
fresh(marker['first_mutation_utc'],86400)
assert not (b/'topology-confirmation-start.json').exists(),'Confirmation already recorded; preserve original clock'
i=json.loads(subprocess.check_output(base+['get','infrastructure','cluster','-o','json']))
assert all(i['status'][k]=='SingleReplica' for k in ['controlPlaneTopology','infrastructureTopology'])
assert all(i['spec'].get(k) in [None,'SingleReplica'] for k in ['controlPlaneTopology','infrastructureTopology'])
conditions=i['status']['topologyTransitionStatus']['conditions'];assert any(x['type']=='TopologyTransitionsEvaluated' and x['status']=='True' and x['observedGeneration']==i['metadata']['generation'] for x in conditions)
env=os.environ.copy();env['OC_ENABLE_CMD_TRANSITION_TOPOLOGY']='true'
preview=subprocess.run(base+['adm','transition','topology','--control-plane=HighlyAvailable','--infrastructure=HighlyAvailable'],env=env,capture_output=True,text=True,timeout=60);assert preview.returncode==0
http=[json.loads(x) for x in (b/'http-continuous.jsonl').read_text().splitlines()];proof=load('http-process.json')
assert len(http)>600 and http[0]['type']=='start' and http[0]['model']==proof['model']=='fixed-cadence-bounded' and http[0]['max_in_flight']==proof['max_in_flight']==6
assert http[0]['interval_seconds']==1 and http[0]['timeout_seconds']==5 and http[0]['duration_seconds']==proof['duration_seconds']==7200
assert http[0]['expected_body_sha256']==proof['expected_sha256']
assert http[-1]['type']=='sample' and (now-dt.datetime.fromisoformat(http[-1]['finished_utc'].replace('Z','+00:00'))).total_seconds()<10
proc=pathlib.Path('/proc/'+str(proof['pid']));st=(proc/'stat').read_text().split();cmd=(proc/'cmdline').read_bytes()
assert st[2]!='Z' and st[21]==str(proof['proc_start_ticks']) and hashlib.sha256(cmd).hexdigest()==proof['proc_cmdline_sha256']
args=[x.decode() for x in cmd.split(bytes([0])) if x];assert str(b/'probe-http.py') in args
assert hashlib.sha256((b/'probe-http.py').read_bytes()).hexdigest()==proof['probe_script_sha256']
assert args[args.index('--max-in-flight')+1]=='6' and args[args.index('--duration')+1]=='7200'
assert all(x['ok'] is True and x['body_sha256']==proof['expected_sha256'] for x in http[-5:])
assert (dt.datetime.fromisoformat(http[0]['started_utc'].replace('Z','+00:00'))+dt.timedelta(seconds=7200)-now).total_seconds()>1900
r=load('resource-latest.json');fresh(r['observed_utc'],90)
assert r['host_floor_breached'] is False and r['host_available_mib']>=4096 and r['host_free_gib']>=40
assert r['pool_identity_verified'] is True and r['pool_free_gib']>=40 and r.get('pool_filesystem_uuid',plan['pool_filesystem_uuid'])==plan['pool_filesystem_uuid']
assert not (b/'resource-floor-breach.json').exists()
expected={(n,s) for n in ('master-1','master-2') for s in ('client','serving')}
assert {(x['node'],x['signer']) for x in approval_bundle}==expected and len(approval_bundle)==len(expected),'Missing/duplicate approved CSR receipt bundle'
approved=[]
for receipt in approval_bundle:
 csr=json.loads(subprocess.check_output(base+['get','csr',receipt['name'],'-o','json']))
 assert csr['metadata']['uid']==receipt['uid'] and csr['spec']['signerName']==receipt['signer_name']
 conditions={x['type']:x['status'] for x in csr.get('status',{}).get('conditions',[])}
 assert conditions.get('Approved')=='True' and conditions.get('Denied')!='True' and csr.get('status',{}).get('certificate')
 node=receipt['node'];signer=receipt['signer']
 if signer=='serving':
  assert csr['spec'].get('username')=='system:node:'+node
 else:
  assert csr['spec'].get('username')=='system:serviceaccount:openshift-machine-config-operator:node-bootstrapper'
 approved.append({'name':receipt['name'],'uid':receipt['uid'],'node':node,'signer':signer})
for n in ('master-1','master-2'):
 consumed=load('serving-consumed-'+n+'.json');serving=next(x for x in approved if x['node']==n and x['signer']=='serving')
 assert consumed['status']=='Passed' and consumed['node']==n and consumed['csr']==serving['name'] and consumed['uid']==serving['uid']
nodes=json.loads(subprocess.check_output(base+['get','nodes','-o','json']))['items']
planned={x['hostname']:x['uuid'].lower() for x in plan['nodes']}
assert {x['metadata']['name']:x.get('status',{}).get('nodeInfo',{}).get('systemUUID','').lower() for x in nodes}==planned
for j,n in enumerate(plan['nodes'][1:],1):
 assert subprocess.check_output(['sudo','virsh','domstate',n['name']],text=True).strip()=='running'
# Start the original clock only after preflight; revalidate live observations now.
now=dt.datetime.now(dt.timezone.utc)
r=load('resource-latest.json');fresh(r['observed_utc'],90)
assert r['host_floor_breached'] is False and r['host_available_mib']>=4096 and r['host_free_gib']>=40 and r['pool_identity_verified'] is True and r['pool_free_gib']>=40
assert not (b/'resource-floor-breach.json').exists()
stat=(proc/'stat').read_text().split();assert stat[2]!='Z' and stat[21]==str(proof['proc_start_ticks']) and hashlib.sha256((proc/'cmdline').read_bytes()).hexdigest()==proof['proc_cmdline_sha256']
current=[json.loads(line) for line in (b/'http-continuous.jsonl').read_text().splitlines()];assert current[-1]['type']=='sample'
assert 0<=(now-dt.datetime.fromisoformat(current[-1]['finished_utc'].replace('Z','+00:00'))).total_seconds()<10
assert all(row['ok'] is True and row['body_sha256']==proof['expected_sha256'] for row in current[-5:])
assert (dt.datetime.fromisoformat(current[0]['started_utc'].replace('Z','+00:00'))+dt.timedelta(seconds=7200)-now).total_seconds()>1900
marker2={'confirmed_utc':now.isoformat(),'command':base+['adm','transition','topology','--control-plane=HighlyAvailable','--infrastructure=HighlyAvailable','--confirm'],'first_mutation_utc':marker['first_mutation_utc'],'marker_sha256':hashlib.sha256(json.dumps(marker,sort_keys=True).encode()).hexdigest(),'native_approval_receipts':approved,'native_enrollment_operator_approvals':len(approved),'normal_certificate_rotation_unchanged':True,'interventions_during_topology':[],'full_GITOPS_01_status':'Pending continuous full-window HTTP evaluation and final gates'}
fd=os.open(b/'topology-confirmation-start.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'w') as f:json.dump(marker2,f,indent=2);f.flush();os.fsync(f.fileno())
events['confirmed_utc']=marker2['confirmed_utc'];events['convergence_deadline_utc']=(now+dt.timedelta(seconds=1800)).isoformat()
tmp=b/'.case-events-confirmation.tmp';fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'w') as f:json.dump(events,f,indent=2);f.flush();os.fsync(f.fileno())
os.replace(tmp,b/'case-events-progress.json');dfd=os.open(b,os.O_RDONLY);os.fsync(dfd);os.close(dfd);marker2['events']=events
try:
 r=subprocess.run(marker2['command'],env=env,capture_output=True,text=True,timeout=65);marker2.update({'confirmation_exit_code':r.returncode,'stdout':r.stdout,'stderr':r.stderr})
except subprocess.TimeoutExpired:marker2.update({'confirmation_exit_code':124,'transport_or_timeout_uncertain':True})
marker2['command_finished_utc']=dt.datetime.now(dt.timezone.utc).isoformat();(b/'topology-confirmation-result.json').write_text(json.dumps(marker2,indent=2));print(json.dumps(marker2))
'''.replace('MARKER_HASH', marker_hash).replace('APPROVAL_PAYLOAD', approval_payload)
x = host_python(script, 200)
save("topology-confirmation-result.json", x)
assert x["first_mutation_utc"] == marker["first_mutation_utc"]
save("case-events-progress.json", x["events"])
print({"confirmation_exit": x["confirmation_exit_code"], "confirmed_utc": x["confirmed_utc"], "stdout": x.get("stdout"), "stderr": x.get("stderr")}, flush=True)
if x["confirmation_exit_code"] != 0:
    raise SystemExit("Confirmation did not succeed; preserve diagnostics and do not retry against the same marker")
