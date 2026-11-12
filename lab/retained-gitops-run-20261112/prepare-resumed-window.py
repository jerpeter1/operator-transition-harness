"""Restore the parked setup under the new guard without a fresh installation."""
import base64,json,os,subprocess,sys,time
from common import HERE,host_python,run,save
os.umask(0o077)
assert (HERE/'full-window-guard-launch.json').exists()
assert not (HERE/'prebaseline-resumed.json').exists()
end=time.monotonic()+180
while time.monotonic()<end:
 try:r=run('true',25)
 except subprocess.TimeoutExpired:r=None
 if r is not None and r.returncode==0:break
 time.sleep(3)
else:raise SystemExit('Same started host SSH not ready; inspect original start, do not issue another')
for script in ['archive-remote-setup.py','bound-test-connectivity.py']:
 subprocess.run([sys.executable,str(HERE/script)],check=True,timeout=160)
s=r'''import pathlib,subprocess,json,base64
b=pathlib.Path('/home/ec2-user/gitops-full-gobase-20261112');assert not (b/'prebaseline-resume-intent.json').exists(),'Inspect original resume intent; no repeat boot'
r=subprocess.run(['python3',str(b/'resume_sno.py'),'--boot'],capture_output=True,text=True,timeout=240)
(b/'prebaseline-resume.stdout').write_text(r.stdout);(b/'prebaseline-resume.stderr').write_text(r.stderr)
assert r.returncode==0,'Resume guard failed; inspect actual intent/mount/guest state, no blind retry'
print(json.dumps({'receipt_base64':base64.b64encode((b/'prebaseline-resumed.json').read_bytes()).decode()}))
'''
x=host_python(s,280);raw=base64.b64decode(x['receipt_base64']);receipt=json.loads(raw)
assert receipt['existing_sno_running'] is True and receipt['os_reinstalled'] is False and receipt['all_other_guests_off'] is True
fd=os.open(HERE/'prebaseline-resumed.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'wb') as f:f.write(raw);f.flush();os.fsync(f.fileno())
subprocess.run([sys.executable,str(HERE/'start-resource-monitor.py')],check=True,timeout=120)
print('Same installed SNO resumed, owned pool mounted, bounded connectivity and new resource observer active. Requalification pending.',flush=True)
