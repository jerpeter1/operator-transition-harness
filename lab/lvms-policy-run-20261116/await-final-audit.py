"""Wait for the existing final archive owner, then capture read-only final audit."""
from pathlib import Path
import datetime as dt,hashlib,json,os,subprocess,sys,time
os.umask(0o077)
b=Path('/home/ec2-user/lvms-full-20261116-policy1');d=Path(__file__).parent;s=b/'case-post-v5'
now=lambda:dt.datetime.now(dt.timezone.utc)
def save(name,value):
 p=d/name
 with p.open('x') as f:json.dump(value,f,indent=2);f.flush();os.fsync(f.fileno())
def exclusive(path,raw):
 fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
def phase(name,args,timeout):
 r=subprocess.run(args,capture_output=True,timeout=timeout)
 exclusive(d/(name+'.stdout'),r.stdout);exclusive(d/(name+'.stderr'),r.stderr)
 save(name+'-command.json',{'at':now().isoformat(),'command':args,'exit':r.returncode})
 assert r.returncode==0,name+' refused; inspect preserved output'
 return json.loads(r.stdout)
try:
 manifest=s/'source-manifest.json'
 assert hashlib.sha256(manifest.read_bytes()).hexdigest()=='5dcbb0578a843f3795259c3f4469f21110097856a7419cd64614a862b4aacc7c'
 for name,digest in json.loads(manifest.read_bytes())['files_sha256'].items():
  assert Path(name).name==name and hashlib.sha256((s/name).read_bytes()).hexdigest()==digest
 w=json.loads((b/'case-window-02/window.json').read_bytes());deadline=dt.datetime.fromisoformat(w['parking_start_utc'])-dt.timedelta(seconds=120)
 owner=b/'case-window-02/await-original-final-20261116T230455283275Z/result.json'
 save('launch-binding.json',{'at':now().isoformat(),'existing_final_archive_owner':str(owner),'source_manifest_sha256':hashlib.sha256(manifest.read_bytes()).hexdigest(),'deadline':deadline.isoformat(),'scope':'Read-only final resource freeze, platform capture and LVMS01 audit only; no workload, disk, topology, timer or power changes'})
 while now()<deadline:
  if owner.is_file():break
  time.sleep(10)
 assert owner.is_file(),'Existing archive owner did not finish before reserve'
 assert json.loads(owner.read_bytes()).get('exit')==0,'Existing final archive capture refused; do not duplicate'
 rows=[json.loads(x) for x in (b/'primary-observation.jsonl').read_bytes().splitlines()]
 assert rows[-1].get('kind')=='finish' and rows[-1].get('natural_completion') is True and rows[-1].get('expected_slots')==10800
 archives=list(b.glob('primary-final-archive-*.jsonl'));assert len(archives)==1,'Final archive ambiguous'
 assert archives[0].with_suffix('.binding.json').is_file()
 sampler=b/'case-window-02/resource-observer-20261116T235118162352Z'
 assert hashlib.sha256((sampler/'worker.py').read_bytes()).hexdigest()=='5f07c24adcdb009dd8c775991fd9ba7e2d67b2f74853981422476cd6e8f1a320'
 raw=(sampler/'resource-observations.jsonl').read_bytes();assert b'\n' in raw
 prefix=raw[:raw.rfind(b'\n')+1]
 exclusive(b/'lvms01-resource-source-prefix.jsonl',prefix)
 exclusive(b/'lvms01-resource-launch.json',(sampler/'launch.json').read_bytes())
 resource=phase('resource',['python3',str(s/'lvms_resource_evidence.py'),'--state-dir',str(b),'--sampler-jsonl','lvms01-resource-source-prefix.jsonl','--sampler-launch','lvms01-resource-launch.json','--host-boot-id','b4af0789-94dc-4053-9907-e1420f41958b','--pool-uuid','d393b43f-74f5-4258-a062-0ec58abafaf6','--mountpoint','/var/lib/libvirt/images/lvms-full-20261116-policy1','--guest-name','master-0','--guest-name','master-1','--guest-name','master-2'],30)
 assert now()<deadline
 platform=phase('platform',['python3',str(s/'lvms_platform_capture.py'),'--state-dir',str(b),'--expected-nodes','3','--phase','lvms01-post-window-ha','--require-ha'],420)
 assert platform.get('snapshot_prerequisites_pass') is True
 receipt=Path(platform['snapshot']).name+'-qualification.json';assert (b/receipt).is_file()
 assert now()<deadline
 audit=phase('audit',['python3',str(s/'lvms_primary_final_audit.py'),'--state-dir',str(b),'--primary-archive',archives[0].name,'--platform-receipt',receipt,'--resource-summary','lvms01-resource-summary.json'],240)
 sys.path.insert(0,str(s));import lvms_primary_final_audit as validator
 rechecked=validator.validate_saved_assessment(b,json.loads((b/'plan.json').read_bytes()),archives[0].name)
 save('saved-audit-revalidated.json',{'at':now().isoformat(),'assessment_sha256':rechecked['assessment_sha256'],'raw_capture_sha256':rechecked['raw_capture_sha256']})
 save('result.json',{'at':now().isoformat(),'exit':0,'primary_archive':archives[0].name,'platform_receipt':receipt,'resource_summary':'lvms01-resource-summary.json','audit':audit,'resource_coverage':resource.get('coverage'),'timing_verdict':'Not graded','scope':'Original LVMS01 final audit only; resource gap acceptance and follow-on cases remain separate'})
except Exception as exc:
 save('result.json',{'at':now().isoformat(),'exit':2,'reason':str(exc),'timing_verdict':'Not graded'});raise
