import base64,json,os
from remote import python,HERE
os.umask(0o077)
guest=r'''import base64,hashlib,json,pathlib,urllib.request,urllib.parse
repo='openshift-release-dev/ocp-v5.0-art-dev';host='https://quay.io';auths=json.loads(pathlib.Path('/var/lib/kubelet/config.json').read_text())['auths'];entry=auths.get('quay.io') or auths.get('https://quay.io');assert entry and entry.get('auth')
def req(url,headers):
 assert url.startswith(host+'/');r=urllib.request.urlopen(urllib.request.Request(url,headers=headers),timeout=20);return r.read(),dict(r.headers)
query=urllib.parse.urlencode({'service':'quay.io','scope':'repository:'+repo+':pull'})
raw,_=req(host+'/v2/auth?'+query,{'Authorization':'Basic '+entry['auth']});token=json.loads(raw)['token'];headers={'Authorization':'Bearer '+token}
raw,h=req(host+'/v2/'+repo+'/tags/list?n=2',headers);tags=json.loads(raw)['tags'];assert 0<len(tags)<=2
accept='application/vnd.oci.image.index.v1+json,application/vnd.docker.distribution.manifest.list.v2+json,application/vnd.oci.image.manifest.v1+json,application/vnd.docker.distribution.manifest.v2+json'
results=[]
for tag in tags:
 raw,h=req(host+'/v2/'+repo+'/manifests/'+urllib.parse.quote(tag,safe=''),dict(headers,Accept=accept));digest='sha256:'+hashlib.sha256(raw).hexdigest();m=json.loads(raw);results.append({'ref':'quay.io/'+repo+'@'+digest,'tag':tag,'mediaType':m.get('mediaType'),'manifests':m.get('manifests',[])})
print(json.dumps({'results':results,'credentials_exported':False,'requests_bounded':4}))
'''
payload=base64.b64encode(guest.encode()).decode()
r=python(r'''import base64,json,pathlib,subprocess,shlex
b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads((b/'plan.json').read_bytes());n=p['nodes'][0]
ssh=['ssh','-F','/dev/null','-i','/home/ec2-user/.ssh/id_rsa','-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','HostKeyAlgorithms=ssh-ed25519','-o','UserKnownHostsFile='+str(b/'known_hosts.master-0'),'-o','HostKeyAlias='+p['run']+'-master-0','-o','ConnectTimeout=10','core@'+n['ip']]
r=subprocess.run(ssh+[shlex.join(['sudo','python3','-c',"import base64;exec(base64.b64decode('__PAYLOAD__'))"])],capture_output=True,text=True,timeout=100)
raw={'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr}
with (b/'bounded-negative-image-metadata.json').open('x') as f:json.dump(raw,f,indent=2)
assert r.returncode==0,'Bounded metadata lookup failed; private diagnostics retained'
value=json.loads(r.stdout);proposal=json.loads((b/'approved-proposal.json').read_bytes());allowed={v['scope'] for v in proposal['changes']}
for item in value['results']:item['outside_approved_scopes']=item['ref'] not in allowed
print(json.dumps(value))
'''.replace('__PAYLOAD__',payload),120)
(HERE/'bounded-negative-image-metadata-summary.json').write_text(json.dumps(r,indent=2));print(json.dumps(r))
