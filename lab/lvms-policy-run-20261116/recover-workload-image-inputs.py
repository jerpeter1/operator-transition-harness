"""Recover exact pinned bytes; never create a new historical observation."""
from pathlib import Path
import datetime as dt,hashlib,json,os,re,urllib.request
os.umask(0o077)
p=Path(__file__).resolve().parent;b=p/'closed-window06-combined';binding_path=b/'lvms-workload-image-binding.json';binding_raw=binding_path.read_bytes();binding=json.loads(binding_raw);dest=p/'recovered-workload-image-inputs-v1';dest.mkdir(mode=0o700)
sha=lambda raw:hashlib.sha256(raw).hexdigest()
started=dt.datetime.now(dt.timezone.utc).isoformat();requests=[];current_fetches=[]
registry,reference=binding['image'].split('@');host,repo=registry.split('/',1);assert host=='registry.access.redhat.com' and repo=='ubi9/python-312';root='https://'+host+'/v2/'+repo
accept=', '.join(['application/vnd.oci.image.index.v1+json','application/vnd.docker.distribution.manifest.list.v2+json','application/vnd.oci.image.manifest.v1+json','application/vnd.docker.distribution.manifest.v2+json'])
def save(name,raw):
 path=dest/name
 with path.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
def fetch(kind,digest):
 assert re.fullmatch(r'sha256:[0-9a-f]{64}',digest)
 url=root+'/'+kind+'/'+digest;at=dt.datetime.now(dt.timezone.utc).isoformat();req=urllib.request.Request(url,headers={'Accept':accept,'Accept-Encoding':'identity'})
 with urllib.request.urlopen(req,timeout=30) as response:
  assert response.geturl().startswith('https://');raw=response.read(4*1024*1024+1);assert len(raw)<=4*1024*1024 and response.status==200
  assert sha(raw)==digest.split(':')[1]
  entry={'url':url,'final_url':response.geturl(),'sha256':sha(raw),'bytes':len(raw),'content_type':response.headers.get('Content-Type')};requests.append(entry);current_fetches.append({'fetched_utc':at,**entry})
 return raw,json.loads(raw)
index_raw,index=fetch('manifests',reference)
if 'manifests' in index:
 selected=[v for v in index['manifests'] if v.get('platform',{}).get('architecture')=='amd64' and v.get('platform',{}).get('os')=='linux'];assert len(selected)==1;leaf=selected[0]['digest'];leaf_raw,manifest=fetch('manifests',leaf)
else:leaf=reference;leaf_raw,manifest=index_raw,index
config_raw,config=fetch('blobs',manifest['config']['digest']);assert config['architecture']=='amd64' and config['os']=='linux' and leaf==binding['leaf_digest']
for role,raw in [('index_manifest',index_raw),('leaf_manifest',leaf_raw),('config',config_raw)]:
 assert sha(raw)==binding[role+'_sha256'];save(binding[role+'_filename'],raw)
# Candidate fields are not historical evidence on their own. Only an exact
# pre-existing digest match permits the bytes to be treated as recovered.
candidate={'at':binding['observed_utc'],'image':binding['image'],'requests':requests,'tls_verification':'Default system trust; no insecure option','scope':'Public metadata only; no pull/execution/image-policy change'}
source_raw=(json.dumps(candidate,indent=2)+'\n').encode();matched=sha(source_raw)==binding['source_evidence_sha256']
if matched:save(binding['source_evidence_filename'],source_raw)
else:save('unaccepted-source-candidate.json',source_raw)
receipt={'schema':'lvms-exact-workload-input-recovery-v1','recovery_started_utc':started,'completed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'original_binding_sha256':sha(binding_raw),'saved_original_producer_sha256':sha((p/'capture-workload-image-binding.py').read_bytes()),'recovery_program_sha256':sha(Path(__file__).read_bytes()),'expected_sha256':{role:binding[role+'_sha256'] for role in ('index_manifest','leaf_manifest','config','source_evidence')},'actual_sha256':{'index_manifest':sha(index_raw),'leaf_manifest':sha(leaf_raw),'config':sha(config_raw),'source_evidence':sha(source_raw)},'all_original_hashes_match':matched,'method':'Fetch immutable public metadata; reconstruct source JSON using saved timestamp and producer serialization. Current HTTP fields supply candidates only; the independently saved digest is the acceptance gate.','reconstructed_fields':['source.at from original binding','source.image from original binding','source.requests from current metadata responses','source.tls_verification and scope from saved producer'],'historical_http_exchange_repeated':False,'historical_headers_independently_proven':False,'original_binding_changed':False,'current_fetches':current_fetches,'scope':'Offline dependency byte recovery only; no live qualification or new historical observation'}
save('recovery-receipt.json',(json.dumps(receipt,indent=2)+'\n').encode());assert binding_path.read_bytes()==binding_raw
print(json.dumps({'all_original_hashes_match':matched,'accepted_file_count':4 if matched else 3,'private_directory':str(dest),'source_candidate_sha256':sha(source_raw),'original_binding_unchanged':True}))
if not matched:raise SystemExit(2)
