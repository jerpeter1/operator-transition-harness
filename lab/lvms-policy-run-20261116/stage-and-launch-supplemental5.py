"""Stage and launch only a separately reviewed continuation; preserve the prior Blocked run."""
from pathlib import Path
import base64,datetime as dt,hashlib,json,os,py_compile
from remote import python,HERE as p
os.umask(0o077);sha=lambda raw:hashlib.sha256(raw).hexdigest();w=p/'case-window-05';window=json.loads((w/'window.json').read_bytes());source=p/'cleanup-supplemental-parent5.py';raw=source.read_bytes();review=json.loads((p/'supplemental05-source-review.json').read_bytes())
assert review['review_complete'] is True and review['parent_source_sha256']==sha(raw) and review['launcher_source_sha256']==sha(Path(__file__).read_bytes());py_compile.compile(str(source),doraise=True)
manifest={'schema':'lvms05-supplemental-cleanup-source-manifest-v1','files_sha256':{source.name:sha(raw)}};manifest_raw=json.dumps(manifest,sort_keys=True,indent=2).encode();summary_raw=(w/'identity-stability-qualified-summary.json').read_bytes();summary=json.loads(summary_raw);diagnostic=w/summary['receipt_directory']/'result.json'
binding={'schema':'lvms05-supplemental-cleanup-launch-v1','run':window['run'],'window_id':window['window_id'],'window_sha256':sha((w/'window.json').read_bytes()),'original_coordinator_result_sha256':sha((w/'cleanup05-execution/result.json').read_bytes()),'original_outcome_sha256':sha((p/'lvms03-window05-outcome.json').read_bytes()),'stability_summary_sha256':sha(summary_raw),'stability_result_sha256':sha(diagnostic.read_bytes()),'source_manifest_sha256':sha(manifest_raw),'parent_source_sha256':sha(raw),'worker_sha256':sha(raw),'stability_source_sha256':review['stability_source_sha256'],'focused_source_review_sha256':sha((p/'supplemental05-source-review.json').read_bytes()),'original_failure_interpretation':'Unclassified; consistent with transient readiness; not proven readiness-only or uninterrupted continuity.'}
# No one-shot case action occurs while transferring these exclusive source parts.
parts=[raw[i:i+24000] for i in range(0,len(raw),24000)]
for i,part in enumerate(parts):
 code="from pathlib import Path\nimport base64,json,os\nos.umask(0o077);d=Path('/home/ec2-user/lvms-full-20261116-policy1/case-window-05/supplemental-cleanup05-source-v1');d.mkdir(exist_ok=True,mode=0o700);p=d/'parent.part-"+str(i)+"';raw=base64.b64decode('"+base64.b64encode(part).decode()+"')\nif p.exists():assert p.read_bytes()==raw\nelse:p.write_bytes(raw)\nprint(json.dumps({'source_part_staged':True}))\n"
 python(code,30)
payload={'review':base64.b64encode((p/'supplemental05-source-review.json').read_bytes()).decode(),'manifest':base64.b64encode(manifest_raw).decode(),'binding':binding,'summary':base64.b64encode(summary_raw).decode(),'parts':len(parts),'parent_sha256':sha(raw)}
code=r'''from pathlib import Path
import base64,datetime as dt,hashlib,json,os,subprocess
os.umask(0o077);b=Path('/home/ec2-user/lvms-full-20261116-policy1');w=b/'case-window-05';s=w/'supplemental-cleanup05-source-v1';d=w/'supplemental-cleanup05-execution-v1';p=json.loads(base64.b64decode('__PAYLOAD__'));binding=p['binding'];window=json.loads((w/'window.json').read_bytes());sha=lambda raw:hashlib.sha256(raw).hexdigest()
assert sha((w/'window.json').read_bytes())==binding['window_sha256'];assert Path('/proc/sys/kernel/random/boot_id').read_text().strip()==window['host_boot_id'];assert (dt.datetime.fromisoformat(window['preparation_cutoff_utc'])-dt.datetime.now(dt.timezone.utc)).total_seconds()>=600,'Less than ten preparation minutes remain; do not launch'
assert not d.exists(),'Supplemental execution already exists; never replay'
assert sha((w/'cleanup05-execution/result.json').read_bytes())==binding['original_coordinator_result_sha256'];assert sha((b/'lvms03-window05-outcome.json').read_bytes())==binding['original_outcome_sha256']
assert not (w/'cleanup05-readers-apply-intent.json').exists() and not (w/'lvms03-cleanup-successor05-apply-intent.json').exists()
raw=b''.join((s/('parent.part-'+str(i))).read_bytes() for i in range(p['parts']));assert sha(raw)==p['parent_sha256'];manifest_raw=base64.b64decode(p['manifest']);assert sha(manifest_raw)==binding['source_manifest_sha256'];summary_raw=base64.b64decode(p['summary']);assert sha(summary_raw)==binding['stability_summary_sha256']
for path,data in [(b/'supplemental05-source-review.json',base64.b64decode(p['review'])),(s/'cleanup-supplemental-parent5.py',raw),(s/'source-manifest.json',manifest_raw),(s/'launch-binding.json',json.dumps(binding,sort_keys=True,indent=2).encode()),(w/'identity-stability-qualified-summary.json',summary_raw)]:
 assert not path.exists()
 with path.open('xb') as f:f.write(data);f.flush();os.fsync(f.fileno())
d.mkdir(mode=0o700);(d/'worker.py').write_bytes(raw)
f=(d/'worker.log').open('x');gate="import os,pathlib,time;d=pathlib.Path("+repr(str(d))+");end=time.monotonic()+5\nwhile not (d/'launch.ready').exists() and time.monotonic()<end:time.sleep(0.025)\nassert (d/'launch.ready').exists();os.execvp('python3',['python3',str(d/'worker.py')])";proc=subprocess.Popen(['python3','-c',gate],stdout=f,stderr=subprocess.STDOUT,start_new_session=True);f.close()
record={'pid':proc.pid,'source_sha256':sha(raw),'window_sha256':binding['window_sha256'],'source_manifest_sha256':binding['source_manifest_sha256'],'at':dt.datetime.now(dt.timezone.utc).isoformat(),'prior_blocked_result_sha256':binding['original_coordinator_result_sha256'],'stability_summary_sha256':binding['stability_summary_sha256'],'stability_result_sha256':binding['stability_result_sha256'],'stability_source_sha256':binding['stability_source_sha256']}
with (d/'launch.json').open('x') as f:json.dump(record,f,indent=2);f.flush();os.fsync(f.fileno())
(d/'launch.ready').touch(exist_ok=False)
print(json.dumps({'launched':True,'directory':d.name,'parent_source_sha256':sha(raw),'prior_blocked_preserved':True,'deadline_utc':window['deadline_utc']}))
'''.replace('__PAYLOAD__',base64.b64encode(json.dumps(payload).encode()).decode())
r=python(code,45)
with (w/'supplemental-parent-launched.json').open('x') as f:json.dump(r,f,indent=2)
print(json.dumps(r))
