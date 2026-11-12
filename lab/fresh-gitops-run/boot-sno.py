import base64,json,os
from remote import run,HERE
os.umask(0o077)
s=r'''import pathlib,json,subprocess,hashlib,datetime,os,socket
b=pathlib.Path('/home/ec2-user/gitops-fresh-gobase-20261111');p=json.loads((b/'plan.json').read_text());n=p['nodes'][0]
def call(a):return subprocess.check_output(a,text=True,timeout=30)
assert not (b/'boot-sno.json').exists(),'Fresh SNO already booted; observe it'
for old in p['old_domains_retained_offline']:assert call(['sudo','virsh','domstate',old]).strip()=='shut off'
assert call(['systemctl','is-active','lab-autostop.timer']).strip()=='active'
assert call(['sudo','systemctl','is-active','gobase-proxy.service']).strip()=='active'
assert json.loads((b/'build-result.json').read_text())['exit']==0
assert n['name'] not in call(['sudo','virsh','list','--all','--name']).split()
mem={l.split(':')[0]:int(l.split()[1]) for l in pathlib.Path('/proc/meminfo').read_text().splitlines() if len(l.split())>=2 and l.split()[1].isdigit()}
assert mem['MemAvailable']/1024 >= n['memory_mib']+6144,'Insufficient measured initial headroom'
v=os.statvfs('/');assert v.f_bavail*v.f_frsize>60*1024**3,'Insufficient host disk headroom'
for k in ['disk_path','nvram_path','serial_log']:assert subprocess.run(['sudo','test','-e',n[k]]).returncode==1,'New path collision'
for name in ['api.gobase.test.metalkube.org','api-int.gobase.test.metalkube.org']:
 assert call(['dig','+short','@192.168.112.1',name]).strip()=='192.168.112.1'
# Add only the new owned cluster names to the host resolver; preserve existing bytes and attributes.
hosts=pathlib.Path('/etc/hosts').read_text();assert 'gobase.test.metalkube.org' not in hosts
(b/'hosts-before.txt').write_text(hosts)
names=['api','api-int'];fq=[x+'.gobase.test.metalkube.org' for x in names]+[x+'.apps.gobase.test.metalkube.org' for x in ['oauth-openshift','console-openshift-console','prometheus-k8s-openshift-monitoring','thanos-querier-openshift-monitoring','operator-lab-http-operator-lab-app']]
append='\n# BEGIN isolated gobase lab 20261111\n192.168.112.1 '+' '.join(fq)+'\n# END isolated gobase lab 20261111\n'
call(['sudo','python3','-c','import pathlib,sys;p=pathlib.Path("/etc/hosts");p.open("a").write(sys.argv[1])',append]);assert pathlib.Path('/etc/hosts').read_text()==hosts+append
for name in fq:assert socket.gethostbyname(name)=='192.168.112.1'
image_dir='/var/lib/libvirt/images/gobase-20261111';assert not pathlib.Path(image_dir).exists()
call(['sudo','install','-d','-m','0750','-o','qemu','-g','qemu',image_dir])
iso=str(b/'install/agent.x86_64.iso');copied=image_dir+'/agent.x86_64.iso';call(['sudo','install','-m','0640','-o','qemu','-g','qemu',iso,copied])
def sha(path):return call(['sudo','sha256sum',path]).split()[0]
iso_sha=sha(iso);assert sha(copied)==iso_sha
call(['sudo','qemu-img','create','-f','qcow2',n['disk_path'],'120G']);call(['sudo','chown','qemu:qemu',n['disk_path']]);call(['sudo','chmod','0600',n['disk_path']]);call(['sudo','restorecon','-RF',image_dir])
info=json.loads(call(['sudo','qemu-img','info','--output=json',n['disk_path']]));assert info['virtual-size']==120*1024**3 and 'backing-filename' not in info
call(['sudo','virsh','define',str(b/'master-0.xml')]);assert call(['sudo','virsh','domuuid',n['name']]).strip()==n['uuid']
assert 'disable' in call(['sudo','virsh','dominfo',n['name']]).split('Autostart:')[1].splitlines()[0]
call(['sudo','virsh','start',n['name']]);assert call(['sudo','virsh','domstate',n['name']]).strip()=='running'
for old in p['old_domains_retained_offline']:assert call(['sudo','virsh','domstate',old]).strip()=='shut off'
o={'booted_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'new_sno_running':True,'domain_uuid_bound':True,'iso_sha256':iso_sha,'disk_virtual_gib':120,'disk_initial_allocated_bytes':info['actual-size'],'old_guests_retained_offline':True,'native_autostop_active':True,'guest_autostart':False,'host_available_mib_before':mem['MemAvailable']/1024,'host_free_gib_before':v.f_bavail*v.f_frsize/1024**3,'host_resolver_only_new_owned_names_added':True}
(b/'boot-sno.json').write_text(json.dumps(o,indent=2));print(json.dumps(o))
'''
r=run('printf %s '+base64.b64encode(s.encode()).decode()+' | base64 -d | python3 -',240)
if r.returncode:raise SystemExit('Fresh boot incomplete; inspect actual domain/disk/proxy before retrying')
x=json.loads(r.stdout);(HERE/'boot-sno.json').write_text(json.dumps(x,indent=2));print(json.dumps(x))
