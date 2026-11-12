import base64,datetime as dt,hashlib,json,sys,time
from pathlib import Path
from remote import ROOT,run
HERE=Path(__file__).resolve().parent
DEADLINE=dt.datetime.now(dt.timezone.utc)+dt.timedelta(seconds=1800)
assert json.loads((HERE/'installed-csv.json').read_text())['status']['phase']=='Succeeded'
REV='96585cb6460c3f85142197a808fe51c577525e97'
PRE='export PATH=/usr/local/bin:/usr/bin:/bin\nexport KUBECONFIG=/home/ec2-user/gitops-fresh-gobase-20261111/install/auth/kubeconfig\n'
REPO=ROOT/'repos/transition-readiness'
def apply(body):
    b64=base64.b64encode(body.encode()).decode()
    r=run(PRE+f'set -eu\numask 077\necho {b64} | base64 -d > /home/ec2-user/gitops-fresh-gobase-20261111/staging.json\noc --request-timeout=20s apply --dry-run=server -f /home/ec2-user/gitops-fresh-gobase-20261111/staging.json >/dev/null\noc --request-timeout=20s apply -f /home/ec2-user/gitops-fresh-gobase-20261111/staging.json\nrm /home/ec2-user/gitops-fresh-gobase-20261111/staging.json',60)
    if r.returncode:raise SystemExit(r.stderr[-1200:])
    print(r.stdout.strip(),flush=True)
def oc(cmd):
    r=run(PRE+'timeout 25 oc --request-timeout=15s '+cmd,40)
    if r.returncode:raise RuntimeError(r.stderr[-500:])
    return json.loads(r.stdout)
# Bootstrap namespaces before namespaced CRs; the YAML stays byte-identical to the reviewed source.
apply(json.dumps({'apiVersion':'v1','kind':'List','items':[{'apiVersion':'v1','kind':'Namespace','metadata':{'name':n}} for n in ['operator-lab-gitops','operator-lab-app']]}))
import urllib.request
with urllib.request.urlopen('https://api.github.com/meta',timeout=20) as response:metadata=json.load(response)
current=sorted(metadata['ssh_keys'])
oldkeys=sorted(line.strip() for line in (ROOT/'lab/private/resume-20261105/github-public-host-keys.txt').read_text().splitlines() if line.strip())
assert current==oldkeys,'GitHub host keys differ from the prior trusted metadata; inspect before rotation'
(HERE/'github-public-host-keys.txt').write_text('\n'.join(current)+'\n')
hosts=''.join('github.com '+key+'\n' for key in current);assert 'ssh-ed25519 ' in hosts
apply((REPO/'fixtures/gitops-http/bootstrap.yaml').read_text())
patch=json.dumps({'spec':{'initialSSHKnownHosts':{'excludeDefaultHosts':True,'keys':hosts}}})
# shlex quoting is used for shell arguments; JSON serialization alone is not shell escaping.
import shlex
r=run(PRE+'set -eu\noc --request-timeout=20s patch argocd operator-lab -n operator-lab-gitops --type=merge -p '+shlex.quote(patch),45)
assert r.returncode==0,'Known-host binding failed'
secret={'apiVersion':'v1','kind':'Secret','metadata':{'name':'operator-lab-harness-repository','namespace':'operator-lab-gitops','labels':{'argocd.argoproj.io/secret-type':'repository'}},'stringData':{'type':'git','url':'git@github.com:jerpeter1/operator-transition-harness.git','sshPrivateKey':(ROOT/'lab/private/resume-20261105/gitops-deploy-key').read_text()}}
apply(json.dumps(secret))
app=(REPO/'fixtures/gitops-http/application.yaml.template').read_text().replace('__GIT_REVISION__',REV)
apply(app)
last=None
while dt.datetime.now(dt.timezone.utc)<DEADLINE:
    start=time.monotonic()
    try:
        a=oc('get application operator-lab-http -n operator-lab-gitops -o json')
        pods=oc('get pods -n operator-lab-app -l app=operator-lab-http -o json')
        HERE.joinpath('application.json').write_text(json.dumps(a,indent=2));HERE.joinpath('fixture-pods.json').write_text(json.dumps(pods,indent=2))
        status=a.get('status',{});state={'sync':status.get('sync',{}).get('status'),'revision':status.get('sync',{}).get('revision'),'health':status.get('health',{}).get('status'),'conditions':status.get('conditions',[]),'pods':[(p['metadata']['name'],p.get('status',{}).get('phase')) for p in pods['items']]}
        if state!=last:print(json.dumps(state),flush=True);last=state
        if state['sync']=='Synced' and state['revision']==REV and state['health']=='Healthy':
            ready=[p for p in pods['items'] if p.get('status',{}).get('phase')=='Running' and any(c.get('type')=='Ready' and c.get('status')=='True' for c in p.get('status',{}).get('conditions',[]))]
            if len(ready)==1:
                p=ready[0];scc=p['metadata'].get('annotations',{}).get('openshift.io/scc','');uid=p['spec']['containers'][0].get('securityContext',{}).get('runAsUser',p['spec'].get('securityContext',{}).get('runAsUser'))
                if not scc.startswith('restricted') or not isinstance(uid,int) or uid<=0:raise SystemExit('Fixture SCC/UID qualification failed; no relaxation permitted')
                expected_image=json.loads((ROOT/'lab/operator-bindings.json').read_text())['gitops_fixture_research']['selected']['image']
                assert len(p['spec']['containers'])==1 and p['spec']['containers'][0]['image']==expected_image,'Fixture pod image differs from immutable reviewed pin'
                argo=oc('get argocd operator-lab -n operator-lab-gitops -o json');assert argo['spec']['ha']['enabled'] is False,'Initial GitOps fixture must remain non-HA'
                HERE.joinpath('argocd.json').write_text(json.dumps(argo,indent=2))
                route=oc('get route operator-lab-http -n operator-lab-app -o json')
                result={'ready':True,'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'requested_image':expected_image,'ha_enabled':False,'application_revision':REV,'scc':scc,'runAsUser':uid,'url':'https://'+route['spec']['host']+'/','imageIDs':[x.get('imageID') for x in p['status'].get('containerStatuses',[])],'expected_body_sha256':'caca1e3d4ec63e9e388b25784ad9af21e7ce341bbb0054b86f8b7cb3daf1d34c','exploratory_compatibility_exception':True}
                HERE.joinpath('fixture-ready.json').write_text(json.dumps(result,indent=2));print(json.dumps(result),flush=True);raise SystemExit(0)
    except (RuntimeError,ValueError) as exc:print(type(exc).__name__+': '+str(exc)[-500:],flush=True)
    time.sleep(max(0,min(30-(time.monotonic()-start),(DEADLINE-dt.datetime.now(dt.timezone.utc)).total_seconds())))
raise SystemExit('Fixture readiness deadline reached; no SCC/HA override permitted')
