import base64,json,os
from remote import python,HERE,ROOT
os.umask(0o077)
payload=base64.b64encode((ROOT/'repos/transition-readiness/lab/lvms_operator_runtime.py').read_bytes()).decode()
r=python(r'''import base64,datetime as dt,hashlib,json,os,pathlib,subprocess,sys
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads((b/'plan.json').read_bytes());candidate=json.loads((b/'olm-setup-source-v2/release-candidate.json').read_bytes());approval=json.loads((b/'olm-approve-intent.json').read_bytes());approved=json.loads((b/'olm-approve-result.json').read_bytes());assert approved['exit']==0
expected=approval['resolved_csv'];assert expected and approval['csv_evidence']['csv_manifest_sha256']
staged=b/'operator-runtime-source-v2';staged.mkdir(mode=0o700,exist_ok=True);assert not staged.is_symlink() and staged.resolve().parent==b.resolve();target=staged/'lvms_operator_runtime.py';raw=base64.b64decode('__MODULE__');assert not target.is_symlink()
if target.exists():assert target.is_file() and target.read_bytes()==raw,'Runtime source changed; use separate version'
else:
 with target.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
sys.path.insert(0,str(staged));from lvms_operator_runtime import evaluate
base=['oc','--kubeconfig='+str(b/'install/auth/kubeconfig'),'--request-timeout=15s'];ns=candidate['installation_namespace']
def get(kind,name=None,missing=False):
 args=base+['get',kind]+([name] if name else [])+([] if kind=='node' else ['-n',ns])+['-o','json']+(['--ignore-not-found'] if missing else [])
 r=subprocess.run(args,capture_output=True,text=True,timeout=22);assert r.returncode==0,'Runtime API capture failed: '+kind
 return json.loads(r.stdout) if r.stdout.strip() else None
csv=get('clusterserviceversion',candidate['csv'],True);deployments=expected['spec']['install']['spec']['deployments'];assert len(deployments)==1
deployment=get('deployment',deployments[0]['name'],True);replicasets=get('replicasets')['items'];pods=get('pods')['items'];node=get('node',p['nodes'][0]['hostname']);plan=get('installplan',approval['plan']['metadata']['name']);assert plan['metadata']['uid']==approval['plan']['metadata']['uid'] and plan['spec']['approved'] is True
assert node['status']['nodeInfo']['systemUUID'].lower()==p['nodes'][0]['uuid'].lower()
result=evaluate(candidate,expected,csv,deployment,replicasets,pods,node)
if plan.get('status',{}).get('phase')!='Complete':result['assessment']='Blocked';result['problems'].append('Native InstallPlan has not completed')
at=dt.datetime.now(dt.timezone.utc).isoformat();stem='operator-runtime-'+dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ');capture={'observed_at':at,'expected_csv':expected,'csv':csv,'deployment':deployment,'replicasets':replicasets,'pods':pods,'node':node,'plan':plan,'assessment':result,'module_sha256':hashlib.sha256(raw).hexdigest(),'approval_intent_sha256':hashlib.sha256((b/'olm-approve-intent.json').read_bytes()).hexdigest()}
path=b/(stem+'-capture.json')
with path.open('x') as f:json.dump(capture,f,indent=2);f.flush();os.fsync(f.fileno())
summary=dict(result,observed_at=at,capture=str(path),capture_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),csv_phase=None if csv is None else csv.get('status',{}).get('phase'),csv_reason=None if csv is None else csv.get('status',{}).get('reason'),plan_phase=plan.get('status',{}).get('phase'),node_boot_id=node['status']['nodeInfo']['bootID'])
if result['assessment']=='Operator snapshot qualified':
 receipt=b/(stem+'-qualified.json');summary['receipt']=str(receipt)
 with receipt.open('x') as f:json.dump(summary,f,indent=2);f.flush();os.fsync(f.fileno())
print(json.dumps(summary))
'''.replace('__MODULE__',payload),200)
with (HERE/('operator-runtime-'+r['observed_at'].replace(':','').replace('+','')+'-summary.json')).open('x') as f:json.dump(r,f,indent=2);f.write('\n')
print(json.dumps(r))
