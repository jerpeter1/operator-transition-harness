import base64,json,os,re
from remote import python,HERE,ROOT
os.umask(0o077)
wrapper=json.loads((ROOT/'lab/private/lvms-full-20261116/pinned-release-info.json').read_bytes());release=json.loads(wrapper['stdout'])
image=next(t['from']['name'] for t in release['references']['spec']['tags'] if t['name']=='machine-config-operator')
assert re.fullmatch(r'quay\.io/openshift-release-dev/ocp-v5\.0-art-dev@sha256:[0-9a-f]{64}',image)
payload=base64.b64encode(image.encode()).decode()
r=python(r'''import base64,datetime as dt,json,pathlib,subprocess
b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');image=base64.b64decode('__IMAGE__').decode()
r=subprocess.run(['oc','image','info','--filter-by-os=linux/amd64','-o','json',image],capture_output=True,text=True,timeout=90)
raw={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'source_ref':image,'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr}
with (b/'policy-test-image-metadata.json').open('x') as f:json.dump(raw,f,indent=2)
result={'exit':r.returncode,'image_policy_or_host_settings_changed':False}
if r.returncode==0:
 d=json.loads(r.stdout);result['keys']=list(d);result['digests']={k:v for k,v in d.items() if 'digest' in k.lower() and isinstance(v,str)}
print(json.dumps(result))
'''.replace('__IMAGE__',payload),110)
with (HERE/'policy-test-image-metadata-summary.json').open('x') as f:json.dump(r,f,indent=2);f.write('\n')
print(json.dumps(r))
