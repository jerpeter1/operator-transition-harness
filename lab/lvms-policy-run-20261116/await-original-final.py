from pathlib import Path
import subprocess,json,datetime,time,os,hashlib,sys
b=Path('/home/ec2-user/lvms-full-20261116-policy1');d=Path(__file__).parent;s=b/'case-source-v2';sys.path.insert(0,str(s))
import lvms_park_setup as park
from lvms_observer_binding import capture_process,validate_capture
now=datetime.datetime.now(datetime.timezone.utc);contract=park.read_json(b/'primary-observation-contract.json','Original contract');raw=(b/'primary-observation.jsonl').read_bytes();assert raw.endswith(b'\n');header=json.loads(raw.splitlines()[0]);proof=validate_capture(contract,header,capture_process(header,s,b/'primary-observation.jsonl'),s,b/'primary-observation.jsonl',now);assert proof==park.read_json(b/'primary-observation-launch.json','Original launch')['process']
assert not list(b.glob('primary-final-archive-*.jsonl')),'A final archive already exists; inspect instead of duplicating'
park.save_exclusive(d/'original-process-binding.json',{'at':now.isoformat(),'proof':proof,'contract_sha256':hashlib.sha256((b/'primary-observation-contract.json').read_bytes()).hexdigest()})
window=park.read_json(b/'case-window-02/window.json','Fixed window');stop=datetime.datetime.fromisoformat(window['parking_start_utc'])-datetime.timedelta(minutes=2)
while datetime.datetime.now(datetime.timezone.utc)<stop:
 raw=(b/'primary-observation.jsonl').read_bytes()
 if raw.endswith(b'\n'):
  last=json.loads(raw.splitlines()[-1])
  if last.get('kind')=='finish':
   assert last.get('natural_completion') is True and last.get('expected_slots')==10800 and last.get('elapsed_seconds',0)>=10800,'Original process did not naturally complete full duration'
   park.save_exclusive(b/'primary-final-capture-intent.json',{'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'original_launch':proof,'finish':last,'observation_sha256':hashlib.sha256(raw).hexdigest(),'worker':str(d/'worker.py'),'worker_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()})
   r=subprocess.run(['python3',str(s/'lvms_primary_observation.py'),'--state-dir',str(b),'--action','final'],capture_output=True,text=True,timeout=180)
   (d/'final.stdout').write_text(r.stdout);(d/'final.stderr').write_text(r.stderr)
   park.save_exclusive(d/'result.json',{'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'exit':r.returncode,'natural_finish_seen':True,'scope':'Independent full RO archive and original observation evaluation only; not a complete LVMS01 topology/disk audit'})
   break
 time.sleep(20)
else:park.save_exclusive(d/'result.json',{'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'exit':2,'reason':'No full natural finish before fixed capture reserve; original clock was not changed','timing_verdict':'Not graded'})
