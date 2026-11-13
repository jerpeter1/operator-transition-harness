import base64,datetime as dt,json,time
from pathlib import Path
from remote import run,ROOT
HERE=Path(__file__).resolve().parent
DEADLINE=dt.datetime.now(dt.timezone.utc)+dt.timedelta(seconds=1800)
q=json.loads((HERE/'latest-platform-qualification.json').read_text());assert q['snapshot_prerequisites_pass'] is True
assert q['expected_nodes']==1 and 0 <= (dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(q['observed_utc'])).total_seconds()<600

CSV='openshift-gitops-operator.v1.22.3'
PRE='export PATH=/usr/local/bin:/usr/bin:/bin\nexport KUBECONFIG=/home/ec2-user/gitops-fresh-gobase-20261111/install/auth/kubeconfig\n'
def oc(command,timeout=25):
    r=run(PRE+'timeout '+str(timeout)+' oc --request-timeout=15s '+command,timeout+15)
    if r.returncode: raise RuntimeError(r.stderr[-700:])
    return json.loads(r.stdout)
def wait(label,fn):
    last=None
    while dt.datetime.now(dt.timezone.utc)<DEADLINE:
        beginning=time.monotonic()
        try:
            result=fn()
            if result:
                print(label+': ready',flush=True);return result
            state='waiting'
        except (RuntimeError,ValueError) as exc:state=str(exc)[-500:]
        if state!=last:print(label+': '+state,flush=True);last=state
        time.sleep(max(0,min(30-(time.monotonic()-beginning),(DEADLINE-dt.datetime.now(dt.timezone.utc)).total_seconds())))
    raise SystemExit('GitOps setup deadline reached at '+label)
def fresh_node():
    d=oc('get lease master-0 -n kube-node-lease -o json')
    t=dt.datetime.fromisoformat(d['spec']['renewTime'].replace('Z','+00:00'))
    return t>=dt.datetime.fromisoformat(json.loads((HERE/'boot-sno.json').read_text())['booted_utc']) and (dt.datetime.now(dt.timezone.utc)-t).total_seconds()<120
wait('Fresh guest node lease',fresh_node)
catalog_spec=json.loads((ROOT/'lab/private/resume-20261105/final-evidence/redhat-catalog.json').read_text())['spec']
catalog_spec['image']='registry.redhat.io/redhat/redhat-operator-index@sha256:b84537597b9fdce81e0c014177e9a7fbc76957f3e1f2d477ae1c79e36982d7f9'
catalog={'apiVersion':'operators.coreos.com/v1alpha1','kind':'CatalogSource','metadata':{'name':'operator-lab-redhat-pinned','namespace':'openshift-marketplace'},'spec':catalog_spec}
encoded=base64.b64encode(json.dumps(catalog).encode()).decode()
r=run(PRE+'set -eu\nprintf %s '+encoded+' | base64 -d | oc apply --dry-run=server -f - >/dev/null\n' + 'printf %s '+encoded+' | base64 -d | oc apply -f -',60)
assert r.returncode==0,'Pinned catalog apply failed'
print('Dedicated immutable catalog applied; default catalog settings preserved',flush=True)
resources=[{'apiVersion':'v1','kind':'Namespace','metadata':{'name':'openshift-gitops-operator'}},
 {'apiVersion':'operators.coreos.com/v1','kind':'OperatorGroup','metadata':{'name':'operator-lab-gitops-operators','namespace':'openshift-gitops-operator'},'spec':{}},
 {'apiVersion':'operators.coreos.com/v1alpha1','kind':'Subscription','metadata':{'name':'operator-lab-gitops','namespace':'openshift-gitops-operator'},'spec':{'name':'openshift-gitops-operator','channel':'latest','source':'operator-lab-redhat-pinned','sourceNamespace':'openshift-marketplace','startingCSV':CSV,'installPlanApproval':'Manual','config':{'env':[{'name':'DISABLE_DEFAULT_ARGOCD_INSTANCE','value':'true'}]}}}]
body=json.dumps({'apiVersion':'v1','kind':'List','items':resources})
b64=base64.b64encode(body.encode()).decode()
r=run(PRE+f"set -eu\necho {b64} | base64 -d > /home/ec2-user/gitops-fresh-gobase-20261111/subscription.json\noc --request-timeout=20s apply --dry-run=server -f /home/ec2-user/gitops-fresh-gobase-20261111/subscription.json\noc --request-timeout=20s apply -f /home/ec2-user/gitops-fresh-gobase-20261111/subscription.json",60)
# Namespace must exist before server-dry-running namespaced objects.
if r.returncode and 'not found' in r.stderr:
    r=run(PRE+'set -eu\noc create namespace openshift-gitops-operator --dry-run=client -o yaml | oc apply -f -\noc --request-timeout=20s apply --dry-run=server -f /home/ec2-user/gitops-fresh-gobase-20261111/subscription.json\noc --request-timeout=20s apply -f /home/ec2-user/gitops-fresh-gobase-20261111/subscription.json',60)
if r.returncode: raise SystemExit(r.stderr[-1000:])
print('Manual Subscription applied with default-instance suppression',flush=True)
def plan():
    sub=oc('get subscription operator-lab-gitops -n openshift-gitops-operator -o json')
    name=sub.get('status',{}).get('installPlanRef',{}).get('name')
    if not name:return None
    p=oc('get installplan '+name+' -n openshift-gitops-operator -o json')
    HERE.joinpath('installplan.json').write_text(json.dumps(p,indent=2))
    csvs=p['spec'].get('clusterServiceVersionNames',[])
    if csvs!=[CSV]:raise SystemExit('InstallPlan resolves unexpected CSVs; no approval: '+str(csvs))
    expected=json.loads((ROOT/'lab/operator-bindings.json').read_text())['operators']['GitOps']['candidate']
    lookups=p.get('status',{}).get('bundleLookups',[])
    matched=[x for x in lookups if x.get('identifier')==CSV]
    if len(matched)!=1:return None
    if matched[0].get('path')!=expected['bundle_image']:raise SystemExit('Resolved bundle differs from approved immutable candidate; no approval')
    return name
name=wait('Resolved pinned manual InstallPlan',plan)
oc('patch installplan '+name+' -n openshift-gitops-operator --type=merge -p \'{"spec":{"approved":true}}\' -o json')
print('Approved exact candidate InstallPlan '+name,flush=True)
def installed():
    d=oc('get csv '+CSV+' -n openshift-gitops-operator -o json')
    HERE.joinpath('installed-csv.json').write_text(json.dumps(d,indent=2))

    if d.get('status',{}).get('phase')!='Succeeded':return None
    images=[c['image'] for dep in d['spec']['install']['spec']['deployments'] for c in dep['spec']['template']['spec']['containers']]
    assert json.loads((ROOT/'lab/operator-bindings.json').read_text())['operators']['GitOps']['candidate']['operator_image'] in images,'Installed operator image differs from approved pin'
    return d
wait('GitOps CSV Succeeded',installed)
print('OPERATOR_READY',flush=True)
