"""Wait on the original owned probe; collect its natural terminal record."""
import base64,hashlib,json
from common import HERE,host_python,save
s=r'''import pathlib,json,hashlib,time,base64,datetime
p=pathlib.Path('/home/ec2-user/gitops-fresh-gobase-20261111/attempt-20261112');proof=json.loads((p/'http-process.json').read_text());proc=pathlib.Path('/proc/'+str(proof['pid']))
assert hashlib.sha256((p/'probe-http.py').read_bytes()).hexdigest()==proof['probe_script_sha256']
end=time.monotonic()+600
while True:
 raw=(p/'http-continuous.jsonl').read_bytes()
 try:last=json.loads(raw.splitlines()[-1])
 except (ValueError,IndexError):last={}
 if last.get('type')=='summary':break
 stat=(proc/'stat').read_text().split();assert stat[2]!='Z' and stat[21]==proof['proc_start_ticks'] and hashlib.sha256((proc/'cmdline').read_bytes()).hexdigest()==proof['proc_cmdline_sha256'],'Probe is not the original live owned process and has no terminal summary'
 assert time.monotonic()<end,'Observation wait expired; same probe retained, no restart'
 time.sleep(5)
assert last['observation_complete'] is True and last['interrupted'] is False,'Original planned window did not complete naturally'
print(json.dumps({'observed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'summary':last,'sha256':hashlib.sha256(raw).hexdigest(),'raw_base64':base64.b64encode(raw).decode()}))
'''
x=host_python(s,640);raw=base64.b64decode(x.pop('raw_base64'));assert hashlib.sha256(raw).hexdigest()==x['sha256']
out=HERE/'http-continuous.jsonl';out.write_bytes(raw);out.chmod(0o600);save('http-natural-completion.json',x)
print({'original_http_window_completed_naturally':True,'summary':x['summary']},flush=True)
