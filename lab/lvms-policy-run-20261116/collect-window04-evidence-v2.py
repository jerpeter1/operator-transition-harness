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
 assert p.stat().st_size<25*1024*1024,'Individual evidence file unexpectedly large'
 selected.add(p)
for name in ('plan.json','supplemental04-source-review.json','lvms03-supplemental-offline-followup-v1.json','lvms-window03-stop-v3-result.json','lvms-window03-offline-host-raw.json','lvms03-window04-outcome.json'):
 if (b/name).is_file():add(b/name)
for dirname in ('ha-cleanup-source-v1','cleanup-source-v1','case-final-stop-window04-v2','case-final-stop-window04-v3','case-window-04'):
 for p in (b/dirname).rglob('*'):
  if p.is_file() and not p.is_symlink() and '__pycache__' not in p.parts:add(p)
for pattern in ('cleanup04-*','lvms-cleanup04-*'):
 for p in b.glob(pattern):
  if p.is_file() and p.suffix in ('.json','.jsonl','.log'):add(p)
# Follow the new qualified platform receipts into their exact snapshot closures.
for receipt_path in b.glob('lvms-cleanup04-*-qualification.json'):
 add(receipt_path);receipt=json.loads(receipt_path.read_bytes());snapshot=Path(receipt['snapshot']);assert snapshot.parent==b
 for name,digest in receipt['snapshot_hashes'].items():
  p=snapshot/name;assert Path(name).name==name and hashlib.sha256(p.read_bytes()).hexdigest()==digest;add(p)
finish=json.loads((b/'primary-observation.jsonl').read_bytes().splitlines()[-1]);assert finish.get('kind')=='finish' and finish.get('natural_completion') is True
files={p.relative_to(b).as_posix():p.read_bytes() for p in sorted(selected)}
assert sum(map(len,files.values()))<750*1024*1024,'Evidence set unexpectedly large'
manifest={'schema':'lvms-private-case-copy-v1','copied_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'run':b.name,'scope':'Closed Window04 delta only; excludes credentials, installation secrets, VM disks and join media','parent_archive_sha256':'31f3c17c56b2158f464b70b7d17849d7069fecce109c20353d7f757229d1b0d4','files_sha256':{n:hashlib.sha256(raw).hexdigest() for n,raw in files.items()}}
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
stamp=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ');target=HERE/('case-window04-evidence-'+stamp+'.tar.gz')
with target.open('xb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
with target.with_suffix('.receipt.json').open('x') as f:json.dump(r,f,indent=2)
print(json.dumps({'private_archive':str(target),**r}))
