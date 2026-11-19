"""Resolve only raw public manifest/config metadata; never pull or execute images."""
import json,os
from remote import python,HERE
os.umask(0o077)
r=python(r'''import datetime,hashlib,json,os,pathlib,re,urllib.request
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');image='registry.access.redhat.com/ubi9/python-312@sha256:b93a97b7a4728f6cf2df2e760837a429290ba77f3d41cb495f5f3f7090a0ea7b';registry,reference=image.split('@');host,repo=registry.split('/',1);root='https://'+host+'/v2/'+repo;assert not (b/'lvms-workload-image-binding.json').exists()
accept=', '.join(['application/vnd.oci.image.index.v1+json','application/vnd.docker.distribution.manifest.list.v2+json','application/vnd.oci.image.manifest.v1+json','application/vnd.docker.distribution.manifest.v2+json']);requests=[]
def fetch(kind,digest):
 assert re.fullmatch(r'sha256:[0-9a-f]{64}',digest)
 url=root+'/'+kind+'/'+digest;req=urllib.request.Request(url,headers={'Accept':accept,'Accept-Encoding':'identity'})
 with urllib.request.urlopen(req,timeout=30) as response:
  assert response.geturl().startswith('https://');raw=response.read(4*1024*1024+1);assert len(raw)<=4*1024*1024 and response.status==200
  assert hashlib.sha256(raw).hexdigest()==digest.split(':')[1],'Registry metadata content digest mismatch'
  requests.append({'url':url,'final_url':response.geturl(),'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw),'content_type':response.headers.get('Content-Type')})
 return raw,json.loads(raw)
def save(name,raw):
 with (b/name).open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
index_raw,index=fetch('manifests',reference)
if 'manifests' in index:
 selected=[v for v in index['manifests'] if v.get('platform',{}).get('architecture')=='amd64' and v.get('platform',{}).get('os')=='linux'];assert len(selected)==1,'Pinned index must select exactly one linux/amd64 image';leaf=selected[0]['digest'];leaf_raw,manifest=fetch('manifests',leaf)
else:leaf=reference;leaf_raw,manifest=index_raw,index
config_digest=manifest['config']['digest'];config_raw,config=fetch('blobs',config_digest);assert config['architecture']=='amd64' and config['os']=='linux'
index_name='lvms-workload-index-manifest.json';leaf_name='lvms-workload-leaf-manifest.json';config_name='lvms-workload-config.json';source_name='lvms-workload-image-source.json'
for name,raw in [(index_name,index_raw),(leaf_name,leaf_raw),(config_name,config_raw)]:save(name,raw)
source={'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'image':image,'requests':requests,'tls_verification':'Default system trust; no insecure option','scope':'Public metadata only; no pull/execution/image-policy change'};source_raw=(json.dumps(source,indent=2)+'\n').encode();save(source_name,source_raw)
value={'schema':'lvms-workload-image-binding-v1','image':image,'os':'linux','architecture':'amd64','index_digest':reference,'leaf_digest':leaf,'index_manifest_filename':index_name,'index_manifest_sha256':hashlib.sha256(index_raw).hexdigest(),'leaf_manifest_filename':leaf_name,'leaf_manifest_sha256':hashlib.sha256(leaf_raw).hexdigest(),'config_filename':config_name,'config_sha256':hashlib.sha256(config_raw).hexdigest(),'source_evidence_filename':source_name,'source_evidence_sha256':hashlib.sha256(source_raw).hexdigest(),'observed_utc':source['at']};save('lvms-workload-image-binding.json',(json.dumps(value,indent=2)+'\n').encode());print(json.dumps(value))
''',130)
with (HERE/'lvms-workload-image-binding.json').open('x') as f:json.dump(r,f,indent=2)
print(json.dumps({'workload_image_metadata_bound':True,'index_digest':r['index_digest'],'amd64_leaf_digest':r['leaf_digest'],'image_executed':False}))
