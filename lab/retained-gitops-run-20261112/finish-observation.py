"""Stop only owned observers, preserve raw evidence, then allow graceful parking."""
import base64,io,json,os,tarfile
from pathlib import Path
from common import host_python,run,save,HERE
os.umask(0o077)
s=r'''import os,signal,time,pathlib,json,hashlib,datetime
b=pathlib.Path('/home/ec2-user/gitops-full-gobase-20261112');o={'observed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat()}
proof=b/'http-process.json';f=b/'http-continuous.jsonl';o['intentional_stop']=False
if proof.exists():
 p=json.loads(proof.read_text());proc=pathlib.Path('/proc/'+str(p['pid']));owned=False
 if (proc/'stat').exists():
  st=(proc/'stat').read_text().split();owned=st[2]!='Z' and st[21]==p['proc_start_ticks'] and hashlib.sha256((proc/'cmdline').read_bytes()).hexdigest()==p['proc_cmdline_sha256']
 if owned:
  os.kill(p['pid'],signal.SIGINT);o['intentional_stop']=True
  for _ in range(40):
   try:
    lines=f.read_text().splitlines();last=json.loads(lines[-1]) if lines else {}
    if last.get('type')=='summary':break
   except (OSError,json.JSONDecodeError):pass
   time.sleep(.5)
 else:o['probe_already_terminal_or_pid_not_owned']=True
if f.exists():
 rows=[];bad_lines=0
 for line in f.read_text().splitlines():
  try:rows.append(json.loads(line))
  except json.JSONDecodeError:bad_lines+=1
 samples=[r for r in rows if r.get('type')=='sample'];o.update(samples=len(samples),failed_samples=sum(r.get('ok') is not True for r in samples),malformed_lines=bad_lines,summary=rows[-1] if rows and rows[-1].get('type')=='summary' else None)
(b/'resource-stop').touch(mode=0o600,exist_ok=True)
if (b/'resource-monitor-launch.json').exists():
 p=json.loads((b/'resource-monitor-launch.json').read_text());proc=pathlib.Path('/proc/'+str(p['pid'])+'/stat')
 for _ in range(45):
  if not proc.exists():break
  st=proc.read_text().split()
  if st[2]=='Z' or st[21]!=p['proc_start_ticks']:break
  time.sleep(1)
 o['resource_monitor_finish_receipt_present']=(b/'resource-monitor-finished.json').exists()
(b/'observation-finish-receipt.json').write_text(json.dumps(o,indent=2));print(json.dumps(o))
'''
x=host_python(s,100);save('observation-finish-receipt.json',x)
s=r'''import pathlib,subprocess,base64,json
b=pathlib.Path('/home/ec2-user/gitops-full-gobase-20261112')
files=[n for n in ['http-continuous.jsonl','http-baseline-600.jsonl','http-baseline-600-result.json','http-process.json','http.stdout','http.stderr','resource-observations.jsonl','resource-latest.json','resource-floor-breach.json','resource-monitor-launch.json','resource-monitor-finished.json','case-events-progress.json','first-mutation.json','boot-added-master-1-intent.json','boot-added-master-1.json','boot-added-master-2-intent.json','boot-added-master-2.json','join/join-media-master-1.json','join/join-media-master-2.json','observation-finish-receipt.json','join/join-media-receipt.json'] if (b/n).is_file()]
r=subprocess.run(['tar','-C',str(b),'-czf','-',*files],capture_output=True,check=True,timeout=30);print(json.dumps({'archive_base64':base64.b64encode(r.stdout).decode(),'files':files}))
'''
a=host_python(s,50)
with tarfile.open(fileobj=io.BytesIO(base64.b64decode(a['archive_base64'])),mode='r:gz') as t:
 for member in t.getmembers():
  if member.isfile():
   name=Path(member.name).name;out=HERE/name;data=t.extractfile(member).read()
   if name=='first-mutation.json' and out.exists():assert out.read_bytes()==data,'Immutable marker differs from host original'
   out.write_bytes(data);out.chmod(0o600)
save('collected-observation-files.json',{'files':a['files']});print({k:x.get(k) for k in ['samples','failed_samples','intentional_stop','malformed_lines','resource_monitor_finish_receipt_present']})
