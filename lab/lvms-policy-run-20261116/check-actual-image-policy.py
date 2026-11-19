import base64,json,os
from remote import python,HERE
os.umask(0o077)
meta=json.loads((HERE/'bounded-negative-image-metadata-summary.json').read_bytes())
negative=next(x['ref'] for x in meta['results'] if x['tag'].endswith('.sig') and x['outside_approved_scopes'])
payload=base64.b64encode(negative.encode()).decode()
r=python(r'''import base64,datetime as dt,hashlib,json,os,pathlib,shlex,subprocess,time
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads((b/'plan.json').read_bytes());n=p['nodes'][0]
positive='quay.io/openshift-release-dev/ocp-v5.0-art-dev@sha256:a4ed8e87df43925176adb84c8a3b716afeabbf80179424e0fb45d6ca2bdfdb48';negative=base64.b64decode('__NEGATIVE__').decode()
allowed={v['scope'] for v in json.loads((b/'approved-proposal.json').read_bytes())['changes']};assert positive in allowed and negative not in allowed
assert not (b/'actual-image-policy-intent.json').exists(),'Inspect previous check instead of replaying'
ssh=['ssh','-F','/dev/null','-i','/home/ec2-user/.ssh/id_rsa','-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','HostKeyAlgorithms=ssh-ed25519','-o','UserKnownHostsFile='+str(b/'known_hosts.master-0'),'-o','HostKeyAlias='+p['run']+'-master-0','-o','ConnectTimeout=10','core@'+n['ip']]
def g(args,timeout=25):return subprocess.run(ssh+[shlex.join(args)],capture_output=True,text=True,timeout=timeout)
def value(args):
 r=g(args);assert r.returncode==0,r.stderr[-200:];return r.stdout.strip()
assert value(['sudo','cat','/sys/class/dmi/id/product_uuid']).lower()==n['uuid'].lower();boot=value(['cat','/proc/sys/kernel/random/boot_id']);expected='ff6c1d618a2f5cef9b5e3b41ebff031391e8ded762f4631ca313c659d537234f'
assert value(['sudo','sha256sum','/etc/containers/policy.json']).split()[0]==expected
intent={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'boot_id':boot,'positive':positive,'negative':negative,'negative_kind':'Existing valid OCI signature-storage image manifest, independently fetched and content-digest verified; outside all197 scopes; no execution','policy_sha256':expected,'policy_changed':False,'image_executed':False}
with (b/'actual-image-policy-intent.json').open('x') as f:json.dump(intent,f,indent=2);f.flush();os.fsync(f.fileno())
results={}
for name,image in [('positive',positive),('negative',negative)]:
 started=time.monotonic();r=g(['sudo','podman','pull','--policy=always','--authfile','/var/lib/kubelet/config.json',image],180);results[name]={'exit':r.returncode,'duration_seconds':time.monotonic()-started,'stdout':r.stdout,'stderr':r.stderr}
 with (b/('actual-image-policy-'+name+'.json')).open('x') as f:json.dump(results[name],f,indent=2);f.flush();os.fsync(f.fileno())
assert value(['cat','/proc/sys/kernel/random/boot_id'])==boot
assert value(['sudo','sha256sum','/etc/containers/policy.json']).split()[0]==expected
negative_signature_rejected=results['negative']['exit']!=0 and any(t in results['negative']['stderr'].lower() for t in ['signature required','rejected by policy','no signatures','signature verification failed'])
summary={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'guest_boot_id':boot,'positive_exit':results['positive']['exit'],'negative_exit':results['negative']['exit'],'negative_signature_rejected':negative_signature_rejected,'durations_seconds':{k:v['duration_seconds'] for k,v in results.items()},'policy_sha256':expected,'policy_unchanged':True,'image_executed':False}
with (b/'actual-image-policy-summary.json').open('x') as f:json.dump(summary,f,indent=2);f.flush();os.fsync(f.fileno())
print(json.dumps(summary))
'''.replace('__NEGATIVE__',payload),430)
with (HERE/'actual-image-policy-summary.json').open('x') as f:json.dump(r,f,indent=2);f.write('\n')
print(json.dumps(r))
assert r['positive_exit']==0 and r['negative_signature_rejected'],'Actual policy-engine qualification incomplete; inspect private diagnostic output'
