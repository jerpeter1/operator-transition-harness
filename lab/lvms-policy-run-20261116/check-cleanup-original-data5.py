"""Independent read-only check of original acknowledged data after separate cases."""
from pathlib import Path
import sys,datetime as dt,json,hashlib,base64,os,argparse
os.umask(0o077)
parser=argparse.ArgumentParser();parser.add_argument('--phase',choices=('before','after'),default='before');cli=parser.parse_args()
b=Path('/home/ec2-user/lvms-full-20261116-policy1');sys.path.insert(0,str(b/'case-source-v2'))
import lvms_primary_observation as p
from lvms_data_probe import canonical,record_for
now=dt.datetime.now(dt.timezone.utc);window=json.loads((b/'case-window-05/window.json').read_bytes())
if Path('/proc/sys/kernel/random/boot_id').read_text().strip()!=window['host_boot_id']:raise ValueError('Cleanup window host boot changed')
cutoff=dt.datetime.fromisoformat(window['preparation_cutoff_utc']) if cli.phase=='before' else dt.datetime.fromisoformat(window['deadline_utc'])-dt.timedelta(minutes=10)
if (cutoff-now).total_seconds()<120:raise ValueError('Insufficient read-only capture and protected stop reserve')
observation=(b/'primary-observation.jsonl').read_bytes();events=[json.loads(x) for x in observation.splitlines()];footer=events[-1]
if not (footer.get('kind')=='finish' and footer.get('natural_completion') is True and footer.get('expected_slots')==10800):raise ValueError('Original natural observation must be complete')
archives=list(b.glob('primary-final-archive-*.jsonl'))
if len(archives)!=1:raise ValueError('Original final archive owner is ambiguous')
contract=json.loads((b/'primary-observation-contract.json').read_bytes());evaluated=p.evaluate(contract,observation,archives[0].read_bytes())
if evaluated.get('assessment')!='Observed':raise ValueError('Original full evidence does not re-evaluate as Observed')
stamp=now.strftime('%Y%m%dT%H%M%S%fZ');name='cleanup05-original-archive-through-10800-'+stamp+'.jsonl';plan=json.loads((b/'plan.json').read_bytes())
raw=p.archive(b,plan,b/name,through_sequence=10800);frames=[json.loads(x) for x in raw.splitlines()];head,end=frames[0],frames[-1]
if not (head.get('kind')=='archive_start' and end.get('kind')=='archive_finish' and head.get('run_id')==end.get('run_id')==plan['run'] and head.get('through_sequence')==end.get('through_sequence')==10800 and end.get('complete') is True and end.get('errors')==0):raise ValueError('Postcase bounded archive is incomplete')
files=set();bad=[]
for f in frames[1:-1]:
 if f.get('kind')!='file':raise ValueError('Unexpected postcase archive entry')
 seq=int(f['name'][7:-5]);data=base64.b64decode(f['body_base64'],validate=True)
 if not (1<=seq<=10800 and seq not in files and f['size']==len(data) and f['sha256']==hashlib.sha256(data).hexdigest()):raise ValueError('Postcase archive framing/identity differs')
 files.add(seq)
 if data!=canonical(record_for(plan['run'],seq))+b'\n':bad.append(seq)
if end.get('files')!=len(files):raise ValueError('Postcase archive file count differs')
missing=sorted(set(evaluated['acknowledged_sequences'])-files)
result={'schema':'lvms-postcase-original-data-v1','phase':cli.phase,'host_boot_id':window['host_boot_id'],'window_sha256':hashlib.sha256((b/'case-window-05/window.json').read_bytes()).hexdigest(),'producer_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),'run':plan['run'],'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'assessment':'Observed' if not bad and not missing else 'Failed','timing_verdict':'Not graded','scope':'Independent bounded read-only original-data check after separate cases; does not replace the original single full final archive or reset its clock','archive_filename':name,'archive_sha256':hashlib.sha256(raw).hexdigest(),'original_observation_sha256':hashlib.sha256(observation).hexdigest(),'acknowledged_records':len(evaluated['acknowledged_sequences']),'archived_records':len(files),'bad_sequences':bad,'missing_acknowledged_sequences':missing}
receipt='cleanup05-original-data-check-'+stamp+'.json';p.park.save_exclusive(b/receipt,result)
print(json.dumps({'receipt':receipt,'assessment':result['assessment'],'acknowledged_records':result['acknowledged_records'],'archived_records':len(files),'bad_records':len(bad),'missing_acknowledged_records':len(missing)}))
if result['assessment']!='Observed':raise SystemExit(2)
