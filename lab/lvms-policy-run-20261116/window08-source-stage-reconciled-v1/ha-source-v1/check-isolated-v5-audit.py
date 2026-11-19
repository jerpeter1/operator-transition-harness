"""Supplemental dependency-isolated historical audit; never a live-readiness claim."""
import argparse
import datetime as dt
import hashlib
import json
import sys
from pathlib import Path

p=argparse.ArgumentParser();p.add_argument('--state-dir',type=Path,required=True);p.add_argument('--expected-assessment-sha256',required=True);a=p.parse_args()
b=a.state_dir
if b.is_symlink():raise ValueError('Unsafe state directory')
b=b.resolve();s=b/'case-post-v5';assessment=b/'lvms01-assessment.json'
def sha(raw):return hashlib.sha256(raw).hexdigest()
if sys.flags.isolated!=1:raise ValueError('This supplemental check requires python -I')
if sha(assessment.read_bytes())!=a.expected_assessment_sha256:raise ValueError('Original assessment differs from independently copied archive pin')
manifest=s/'source-manifest.json'
if s.is_symlink() or sha(manifest.read_bytes())!='5dcbb0578a843f3795259c3f4469f21110097856a7419cd64614a862b4aacc7c':raise ValueError('Original source manifest differs')
hashes=json.loads(manifest.read_bytes())['files_sha256']
for name,digest in hashes.items():
 path=s/name
 if Path(name).name!=name or path.is_symlink() or sha(path.read_bytes())!=digest:raise ValueError('Original source bytes differ: '+name)
sys.path.insert(0,str(s))
import lvms_primary_final_audit as auditor
saved=json.loads(assessment.read_bytes());plan=json.loads((b/'plan.json').read_bytes());archive=saved['primary_final_receipt'];primary=json.loads((b/archive).read_bytes())
archives=[name for name in saved['input_sha256'] if name.startswith('primary-final-archive-') and name.endswith('.jsonl')]
if len(archives)!=1:raise ValueError('Original archive binding is ambiguous')
result=auditor.validate_saved_assessment(b,plan,archives[0]);modules={}
for name,module in tuple(sys.modules.items()):
 filename=getattr(module,'__file__',None)
 if not filename or name=='__main__':continue
 path=Path(filename).resolve()
 if not path.is_relative_to(b):continue
 if path.parent!=s or path.name not in hashes or sha(path.read_bytes())!=hashes[path.name]:raise ValueError('Project dependency escaped the verified original source: '+name)
 modules[name]={'relative_source':str(path.relative_to(b)),'sha256':hashes[path.name]}
print(json.dumps({'schema':'lvms-isolated-historical-audit-v1','observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'run':plan['run'],'assessment':'Observed','scope':'Supplemental isolated revalidation of the original historical LVMS01 assessment only; current HA, policy, volume and data checks remain required before continuation','original_assessment_sha256':result['assessment_sha256'],'raw_capture_sha256':result['raw_capture_sha256'],'source_sha256':result['source_sha256'],'input_sha256':result['input_sha256'],'imported_project_modules':modules,'isolated_python':True,'source_bundle':'case-post-v5','original_source_manifest_sha256':sha(manifest.read_bytes()),'timing_verdict':'Not graded'}))
