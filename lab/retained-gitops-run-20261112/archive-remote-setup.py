"""Preserve old host-window observers after restart, before resuming the SNO."""
import base64,hashlib,json,os
from common import HERE,host_python,save
os.umask(0o077)
intent=json.loads((HERE/'setup-window-archive-intent.json').read_text())
archive=__import__('pathlib').Path(intent['archive']).resolve();assert archive.is_relative_to(HERE/'windows')
old=(archive/'window.json').read_bytes();new=(HERE/'window.json').read_bytes();snapshot=(HERE/'prebaseline-parked.json').read_bytes()
cfg=base64.b64encode(json.dumps({'old_window':json.loads(old),'old_sha':hashlib.sha256(old).hexdigest(),'new_window_b64':base64.b64encode(new).decode(),'new_sha':hashlib.sha256(new).hexdigest(),'snapshot_sha':hashlib.sha256(snapshot).hexdigest()}).encode()).decode()
s=r'''import pathlib,base64,datetime,json,hashlib,os,subprocess
b=pathlib.Path('/home/ec2-user/gitops-full-gobase-20261112');c=json.loads(base64.b64decode('PAYLOAD'))
assert not (b/'remote-window-archive-intent.json').exists(),'Window archive already attempted; inspect original state'
for name in ['first-mutation.json','http-process.json','http-continuous.jsonl','join']:assert not(b/name).exists(),'Started case forbids setup rollover'
assert hashlib.sha256((b/'window.json').read_bytes()).hexdigest()==c['old_sha']
assert hashlib.sha256((b/'prebaseline-parked.json').read_bytes()).hexdigest()==c['snapshot_sha']
parked=json.loads((b/'prebaseline-parked.json').read_text());assert parked['window']==c['old_window']
assert pathlib.Path('/proc/sys/kernel/random/boot_id').read_text().strip()!=parked['host_boot_id'],'Host did not restart after parked snapshot'
for name in parked['all_xml_sha256']:
 assert subprocess.check_output(['sudo','virsh','domstate',name],text=True).strip()=='shut off'
 xml=subprocess.check_output(['sudo','virsh','dumpxml',name,'--inactive'],text=True).strip();assert hashlib.sha256(xml.encode()).hexdigest()==parked['all_xml_sha256'][name]
assert subprocess.check_output(['systemctl','is-active','lab-autostop.timer'],text=True).strip()=='active'
new=base64.b64decode(c['new_window_b64']);window=json.loads(new)
assert hashlib.sha256(new).hexdigest()==c['new_sha'] and window['instance_id']==c['old_window']['instance_id']
assert datetime.datetime.fromisoformat(window['started_utc'])>datetime.datetime.fromisoformat(parked['observed_utc'])
files=['window.json','resource-monitor-launch.json','resource-deadline','resource-stop','resource-latest.json','resource-observations.jsonl','resource-monitor-finished.json','resource-floor-breach.json','resource-worker.stdout','resource-worker.stderr','observation-finish-receipt.json']
rows=[]
for name in files:
 p=b/name
 if p.exists():assert p.is_file() and not p.is_symlink();rows.append({'file':name,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()})
label=datetime.datetime.fromisoformat(c['old_window']['started_utc']).strftime('%Y%m%dT%H%M%SZ');archive=b/'windows'/('setup-'+label)
assert not archive.exists()
fd=os.open(b/'remote-window-archive-intent.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'w') as f:json.dump({'old_window_sha256':c['old_sha'],'new_window_sha256':c['new_sha'],'files':rows,'scope':'Pre-baseline observer archive, no test clock reset'},f,indent=2);f.flush();os.fsync(f.fileno())
archive.parent.mkdir(mode=0o700,exist_ok=True);archive.mkdir(mode=0o700)
for row in rows:
 p=b/row['file'];assert hashlib.sha256(p.read_bytes()).hexdigest()==row['sha256'];p.rename(archive/row['file'])
fd=os.open(b/'window.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'wb') as f:f.write(new);f.flush();os.fsync(f.fileno())
for directory in [b,archive]:
 fd=os.open(directory,os.O_RDONLY);os.fsync(fd);os.close(fd)
print(json.dumps({'observed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'window_archived':True,'old_observer_files_preserved':len(rows),'new_window_sha256':c['new_sha'],'all_guests_remain_off':True,'test_clock_reset':False}))
'''.replace('PAYLOAD',cfg)
x=host_python(s,100);save('remote-window-archived.json',x);print(x)
