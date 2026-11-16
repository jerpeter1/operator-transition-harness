import json,os
from remote import python,HERE
os.umask(0o077)
r=python(r'''import datetime,hashlib,json,pathlib,subprocess,shlex
os=__import__('os');os.umask(0o077)
b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads((b/'plan.json').read_bytes());n=p['nodes'][0]
image='quay.io/openshift-release-dev/ocp-v5.0-art-dev@sha256:a4ed8e87df43925176adb84c8a3b716afeabbf80179424e0fb45d6ca2bdfdb48'
ssh=['ssh','-F','/dev/null','-i','/home/ec2-user/.ssh/id_rsa','-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','HostKeyAlgorithms=ssh-ed25519','-o','UserKnownHostsFile='+str(b/'known_hosts.master-0'),'-o','HostKeyAlias='+p['run']+'-master-0','-o','ConnectTimeout=10','core@'+n['ip']]
def g(args,timeout=30):
 r=subprocess.run(ssh+[shlex.join(args)],capture_output=True,text=True,timeout=timeout);assert r.returncode==0,r.stderr[-200:];return r.stdout
assert g(['sudo','cat','/sys/class/dmi/id/product_uuid']).strip().lower()==n['uuid'].lower();boot=g(['cat','/proc/sys/kernel/random/boot_id']).strip()
raw=g(['sudo','skopeo','inspect','--raw','--authfile','/var/lib/kubelet/config.json','docker://'+image],100)
assert 'sha256:'+hashlib.sha256(raw.encode()).hexdigest()==image.split('@')[1], 'Registry manifest content digest mismatch'
m=json.loads(raw);result={'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'image':image,'mediaType':m.get('mediaType'),'manifests':m.get('manifests',[]),'guest_boot_id':boot,'credentials_exported':False,'policy_changed':False}
assert g(['cat','/proc/sys/kernel/random/boot_id']).strip()==boot
with (b/'authenticated-image-manifest.json').open('x') as f:json.dump(result,f,indent=2)
print(json.dumps(result))
''',150)
(HERE/'authenticated-image-manifest-summary.json').write_text(json.dumps(r,indent=2));print(json.dumps(r))
