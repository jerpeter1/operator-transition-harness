import base64,hashlib,json,os
from common import HERE,host_python,save
s=r'''import pathlib,json,hashlib,signal,time,base64,datetime
p=pathlib.Path('/home/ec2-user/gitops-fresh-gobase-20261111/attempt-20261112/gitops-ha-http');proof=json.loads((p/'http-process.json').read_text());proc=pathlib.Path('/proc/'+str(proof['pid']));owned=False
if (proc/'stat').exists():
 st=(proc/'stat').read_text().split();owned=st[2]!='Z' and st[21]==proof['proc_start_ticks'] and hashlib.sha256((proc/'cmdline').read_bytes()).hexdigest()==proof['proc_cmdline_sha256']
if owned:os_kill=signal.SIGINT;__import__('os').kill(proof['pid'],os_kill)
for attempt in range(40):
 raw=(p/'http-continuous.jsonl').read_bytes();lines=raw.splitlines()
 try:last=json.loads(lines[-1])
 except (ValueError,IndexError):last={}
 if last.get('type')=='summary':break
 time.sleep(.5)
assert last.get('type')=='summary','Probe summary not established; raw files retained'
print(json.dumps({'finished_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'intentional_stop':owned,'summary':last,'raw_base64':base64.b64encode(raw).decode(),'sha256':hashlib.sha256(raw).hexdigest()}))
'''
x=host_python(s,60);raw=base64.b64decode(x.pop('raw_base64'));assert hashlib.sha256(raw).hexdigest()==x['sha256']
out=HERE/'ha-http-continuous.jsonl';out.write_bytes(raw);out.chmod(0o600);save('ha-http-finish-receipt.json',x)
print({'ha_probe_summary_collected':True,'intentional_stop':x['intentional_stop'],'samples':x['summary'].get('samples'),'failed_samples':x['summary'].get('failed_samples')})
