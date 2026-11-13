import base64,json,os
from remote import run,HERE
os.umask(0o077)
s=r"""import json,pathlib,subprocess,os,base64,datetime,shutil
os.umask(0o077);b=pathlib.Path('/home/ec2-user/gitops-fresh-gobase-20261111');d=b/'install'
assert not (b/'build-launch.json').exists(),'Build already launched; observe same process'
for n in ['ostest_master_0','ostest_master_1','ostest_master_2']:assert subprocess.check_output(['sudo','virsh','domstate',n],text=True).strip()=='shut off'
a=json.loads((d/'agent-config.yaml').read_text());a['kind']='AgentConfig';(d/'agent-config.yaml').write_text(json.dumps(a,indent=2)+'\n')
backup=b/'source-inputs';backup.mkdir(mode=0o700)
for n in ['install-config.yaml','agent-config.yaml']:shutil.copy2(d/n,backup/n)
script='''#!/usr/bin/bash
set -eu
echo LAB_PUBLIC_SSH_HOSTKEY_BEGIN
printf 'domain_uuid='; cat /sys/class/dmi/id/product_uuid
printf 'boot_id='; cat /proc/sys/kernel/random/boot_id
printf 'hostname='; hostname
for key in /etc/ssh/ssh_host_*_key.pub; do
 test -r "$key" || continue
 cat "$key"
done
echo LAB_PUBLIC_SSH_HOSTKEY_END
'''
unit='''[Unit]
Description=Record native public SSH host keys on trusted hypervisor serial
After=sshd-keygen.target sshd.service
Wants=sshd-keygen.target
ConditionPathExists=/etc/ssh/ssh_host_ed25519_key.pub
[Service]
Type=oneshot
ExecStart=/usr/local/sbin/lab-public-hostkey-evidence
StandardOutput=tty
StandardError=journal
TTYPath=/dev/ttyS0
[Install]
WantedBy=multi-user.target
'''
mc={'apiVersion':'machineconfiguration.openshift.io/v1','kind':'MachineConfig','metadata':{'name':'99-master-lab-public-hostkey-evidence','labels':{'machineconfiguration.openshift.io/role':'master'}},'spec':{'config':{'ignition':{'version':'3.4.0'},'storage':{'files':[{'path':'/usr/local/sbin/lab-public-hostkey-evidence','mode':493,'overwrite':False,'contents':{'source':'data:text/plain;charset=utf-8;base64,'+base64.b64encode(script.encode()).decode()}}]},'systemd':{'units':[{'name':'lab-public-hostkey-evidence.service','enabled':True,'contents':unit}]}}}}
(d/'openshift').mkdir(mode=0o700);(d/'openshift'/'00-master-public-hostkey-evidence.yaml').write_text(json.dumps(mc,indent=2)+'\n')
worker='''import subprocess,json,os,pathlib,datetime,time
os.umask(0o077);b=pathlib.Path(__file__).resolve().parent
env=dict(os.environ);env['OPENSHIFT_INSTALL_EXPERIMENTAL_DISABLE_IMAGE_POLICY']='true'
start=datetime.datetime.now(datetime.timezone.utc).isoformat()
try:
 with (b/'image-build.stdout').open('x') as out,(b/'image-build.stderr').open('x') as err:
  r=subprocess.run(['/home/ec2-user/openshift-metal3/dev-scripts/ocp/ostest/openshift-install','agent','create','image','--dir',str(b/'install'),'--log-level=info'],env=env,stdin=subprocess.DEVNULL,stdout=out,stderr=err,timeout=2700)
 result={'started_utc':start,'finished_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'exit':r.returncode,'iso_exists':(b/'install/agent.x86_64.iso').is_file()}
except subprocess.TimeoutExpired:result={'started_utc':start,'exit':124,'timeout_seconds':2700}
(b/'build-result.json').write_text(json.dumps(result,indent=2))
'''
(b/'build-image-worker.py').write_text(worker)
with (b/'worker.stdout').open('x') as out,(b/'worker.stderr').open('x') as err:
 p=subprocess.Popen(['python3',str(b/'build-image-worker.py')],stdout=out,stderr=err,stdin=subprocess.DEVNULL,start_new_session=True)
x={'pid':p.pid,'proc_start_ticks':pathlib.Path('/proc/'+str(p.pid)+'/stat').read_text().split()[21],'started_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'scope':'Create fresh initial Agent ISO only; no new domain started'}
(b/'build-launch.json').write_text(json.dumps(x,indent=2));print(json.dumps(x))
"""
r=run('printf %s '+base64.b64encode(s.encode()).decode()+' | base64 -d | python3 -',120)
if r.returncode:raise SystemExit('Image build launch incomplete; inspect receipt/process, do not restart blindly')
x=json.loads(r.stdout);(HERE/'build-launch.json').write_text(json.dumps(x,indent=2));print(json.dumps(x))
