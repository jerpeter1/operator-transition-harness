from remote import python,HERE
import json,hashlib
code=r'''from pathlib import Path
import datetime,json,os,stat,subprocess
b=Path('/home/ec2-user/lvms-full-20261116-policy1');w=b/'case-window-07';plan=json.loads((b/'plan.json').read_bytes());boot=Path('/proc/sys/kernel/random/boot_id').read_text().strip();assert boot==json.loads((w/'window.json').read_bytes())['host_boot_id']
for name in [f'{prefix}_master_{i}' for prefix in ('gobase','ostest') for i in range(3)]:
 r=subprocess.run(['sudo','virsh','domstate',name],capture_output=True,text=True,timeout=15);assert r.returncode==0 and r.stdout.strip()=='shut off'
p=Path(plan['pool_root']);fs=os.statvfs(p);rows=[]
for f in p.iterdir():
 s=f.lstat()
 if stat.S_ISREG(s.st_mode):rows.append({'path':str(f),'inode':s.st_ino,'size_bytes':s.st_size,'allocated_bytes':s.st_blocks*512})
result={'schema':'lvms07-stopped-pool-capacity-v1','observed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'host_boot_id':boot,'all_six_domains_off':True,'pool_root':str(p),'pool_total_bytes':fs.f_blocks*fs.f_frsize,'pool_available_bytes':fs.f_bavail*fs.f_frsize,'files':sorted(rows,key=lambda r:r['allocated_bytes'],reverse=True),'scope':'Read-only capacity diagnosis after graceful guest stop; no files altered or removed'}
print(json.dumps(result))
'''
wrapped='import subprocess,sys; r=subprocess.run(["sudo","python3","-c",'+repr(code)+'],capture_output=True,text=True,timeout=90);sys.stdout.write(r.stdout);sys.stderr.write(r.stderr);sys.exit(r.returncode)'
v=python(wrapped,100);raw=(json.dumps(v,sort_keys=True,indent=2)+'\n').encode();target=HERE/'case-window-07/stopped-pool-capacity.json'
with target.open('xb') as f:f.write(raw)
print(json.dumps({'all_six_domains_off':v['all_six_domains_off'],'pool_total_gib':v['pool_total_bytes']/1024**3,'pool_available_gib':v['pool_available_bytes']/1024**3,'receipt_sha256':hashlib.sha256(raw).hexdigest()}))
