"""Copy a closed, hash-bound case evidence set to the owner's private workspace."""
from pathlib import Path
import base64,datetime as dt,hashlib,json,os,sys,io,tarfile
from remote import python,HERE
os.umask(0o077)
source=r'''from pathlib import Path
import base64,datetime,hashlib,io,json,os,stat,tarfile
b=Path('/home/ec2-user/lvms-full-20261116-policy1');selected=set()
def add(p):
 p=Path(p);rel=p.relative_to(b)
 assert not p.is_symlink() and p.is_file() and not rel.is_absolute() and '..' not in rel.parts
 assert p.stat().st_size<32*1024*1024,'Individual evidence file unexpectedly large'
 selected.add(p)
for name in ('plan.json','supplemental04-source-review.json','supplemental05-source-review.json','lvms03-supplemental-offline-followup-v1.json','lvms-final-ha-stop-window07-v3-result.json','final-ha-offline-host-raw-v3.json','lvms03-window08-outcome.json','lvms-workload-config.json','lvms-workload-image-source.json','lvms-workload-index-manifest.json','lvms-workload-leaf-manifest.json','lvms01-pre-marker-platform-qualified.json','added-master-1-disk-attached.json','added-master-2-disk-attached.json'):
 if (b/name).is_file():add(b/name)
# Require the exact restored original inputs and computed attachment dependencies before collection.
for required in ('lvms-workload-config.json','lvms-workload-image-source.json','lvms-workload-index-manifest.json','lvms-workload-leaf-manifest.json','lvms01-pre-marker-platform-qualified.json','added-master-1-disk-attached.json','added-master-2-disk-attached.json'):
 require=(b/required);assert require.is_file() and not require.is_symlink(), 'Required Window08 dependency missing: '+required;add(require)
for dirname in ('case-window-08',):
 for p in (b/dirname).rglob('*'):
  if p.is_file() and not p.is_symlink() and '__pycache__' not in p.parts:add(p)
history_sidecar=b/'closed-history-sidecar'
for name,digest in (('closed-host-input-inventory-v1.json','5bb8b7e05836b6097933c7aad32a45a54d6fdc030b287ccc314640e4ee83b970'),('host-only-event-inputs-v1.json','0a8176b7bd46246d4502a90aa2bc2e546eec8a3b7745e27d460acc551aa2a9fc')):
 path=history_sidecar/name;assert path.is_file() and not path.is_symlink() and hashlib.sha256(path.read_bytes()).hexdigest()==digest,'Closed history sidecar missing or changed: '+name;add(path)
for p in history_sidecar.rglob('*'):
 if p.is_file() and not p.is_symlink() and '__pycache__' not in p.parts:add(p)
for pattern in ('cleanup08-*','lvms-cleanup08-*','lvms03-window08-*'):
 for p in b.glob(pattern):
  if p.is_file() and p.suffix in ('.json','.jsonl','.log','.stdout','.stderr','.raw'):add(p)
# Preserve all full guest API/SSH captures, raw failures and worker stdout/stderr under this epoch.
for root in (b/'case-window-08',):
 for p in root.rglob('*'):
  if p.is_file() and not p.is_symlink() and '__pycache__' not in p.parts and (p.name.endswith(('.raw','.stdout','.stderr','.response','.capture','.api.json')) or 'failure' in p.name.lower() or 'error' in p.name.lower()):add(p)
# Follow the new qualified platform receipts into their exact snapshot closures.
for receipt_path in b.glob('lvms-cleanup08-*-qualification.json'):
 add(receipt_path);receipt=json.loads(receipt_path.read_bytes());snapshot=Path(receipt['snapshot']);assert snapshot.parent==b
 for name,digest in receipt['snapshot_hashes'].items():
  p=snapshot/name;assert Path(name).name==name and hashlib.sha256(p.read_bytes()).hexdigest()==digest;add(p)
finish=json.loads((b/'primary-observation.jsonl').read_bytes().splitlines()[-1]);assert finish.get('kind')=='finish' and finish.get('natural_completion') is True
files={p.relative_to(b).as_posix():p.read_bytes() for p in sorted(selected)}
assert sum(map(len,files.values()))<750*1024*1024,'Evidence set unexpectedly large'
manifest={'schema':'lvms-private-case-copy-v1','copied_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'run':b.name,'scope':'Closed Window08 delta only; includes full raw guest/API/SSH captures, every raw failure, the hash-bound closed-history sidecar, five restored source metadata inputs, and two computed added-disk attachment inputs; excludes credentials, installation secrets, VM disks and join media','parent_archive_sha256':'248097a07662ead09717de90c8671e060c5097cfcc70b223c5dfa504837be35e','files_sha256':{n:hashlib.sha256(raw).hexdigest() for n,raw in files.items()}}
manifest_raw=json.dumps(manifest,sort_keys=True,indent=2).encode();buf=io.BytesIO()
with tarfile.open(fileobj=buf,mode='w:gz') as tar:
 for name,raw in [('evidence-manifest.json',manifest_raw),*files.items()]:
  info=tarfile.TarInfo(name);info.size=len(raw);info.mode=0o600;tar.addfile(info,io.BytesIO(raw))
raw=buf.getvalue();assert len(raw)<100*1024*1024
print(json.dumps({'archive_base64':base64.b64encode(raw).decode(),'archive_sha256':hashlib.sha256(raw).hexdigest(),'file_count':len(files),'uncompressed_bytes':sum(map(len,files.values())),'manifest_sha256':hashlib.sha256(manifest_raw).hexdigest()}))
'''
r=python(source,150);raw=base64.b64decode(r.pop('archive_base64'),validate=True);assert hashlib.sha256(raw).hexdigest()==r['archive_sha256']
with tarfile.open(fileobj=io.BytesIO(raw),mode='r:gz') as tar:
 members=tar.getmembers();names=[m.name for m in members]
 assert len(names)==len(set(names)) and all(m.isfile() for m in members)
 manifest_raw=tar.extractfile('evidence-manifest.json').read()
 assert hashlib.sha256(manifest_raw).hexdigest()==r['manifest_sha256']
 manifest=json.loads(manifest_raw);expected=manifest['files_sha256']
 assert set(names)==set(expected)|{'evidence-manifest.json'}
 for name,digest in expected.items():
  assert not Path(name).is_absolute() and '..' not in Path(name).parts
  assert hashlib.sha256(tar.extractfile(name).read()).hexdigest()==digest
 r['locally_reverified_files']=len(expected)
stamp=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ');target=HERE/('case-window08-evidence-'+stamp+'.tar.gz')
with target.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
with target.with_suffix('.receipt.json').open('x') as f:json.dump(r,f,indent=2)
print(json.dumps({'private_archive':str(target),**r}))
