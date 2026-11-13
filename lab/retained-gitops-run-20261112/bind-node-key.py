import base64,json,os,sys
index=int(sys.argv[1]);assert index in (1,2)
from common import host_python,save,ROOT
os.umask(0o077)
binder=base64.b64encode((ROOT/'repos/transition-readiness/lab/bind-serial-ssh-hostkeys.py').read_bytes()).decode()
s=r'''import pathlib,json,subprocess,base64,datetime,os
b=pathlib.Path('/home/ec2-user/gitops-full-gobase-20261112');n=json.loads((b/'plan.json').read_text())['nodes'][INDEX]
assert (b/'first-mutation.json').is_file() and (b/'boot-added-master-INDEX.json').is_file(),'Fresh added boot receipt missing'
assert subprocess.check_output(['sudo','virsh','domuuid',n['name']],text=True).strip()==n['uuid']
f=b/'bind-serial-ssh-hostkeys.py';f.write_bytes(base64.b64decode(BINDER));f.chmod(0o700)
a=['sudo','python3',str(f),'--serial-log',n['serial_log'],'--expected-domain-uuid',n['uuid'],'--alias','gobase-master-INDEX','--output-known-hosts',str(b/'known_hosts.master-INDEX')]
r=subprocess.run(a,text=True,capture_output=True,timeout=20);assert r.returncode==0,'Serial host-key binding failed; do not weaken SSH checks'
receipt=json.loads(r.stdout);subprocess.run(['sudo','chown','ec2-user:ec2-user',str(b/'known_hosts.master-INDEX')],check=True)
cmd=['ssh','-F','/dev/null','-i','/home/ec2-user/.ssh/id_rsa','-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(b/'known_hosts.master-INDEX'),'-o','HostKeyAlias=gobase-master-INDEX','-o','ConnectTimeout=10','core@'+n['ip'],'sudo bash -s']
r=subprocess.run(cmd,input='set -eu\nprintf "hostname="; hostname\nprintf "uuid="; cat /sys/class/dmi/id/product_uuid\nprintf "boot_id="; cat /proc/sys/kernel/random/boot_id\ncat /etc/os-release\nsystemctl is-active kubelet\n',text=True,capture_output=True,timeout=35)
assert r.returncode==0,'Strict SSH/read-only identity check failed'
fields=dict(l.split('=',1) for l in r.stdout.splitlines() if l.startswith(('hostname=','uuid=','boot_id=')))
assert fields['hostname']==n['hostname'] and fields['uuid'].lower()==n['uuid'].lower() and fields['boot_id']==receipt['boot_id'],'Current native guest identity differs from trusted serial evidence'
x={'observed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'public_key_binding':receipt,'strict_ssh_exit':r.returncode,'guest_identity':r.stdout,'private_key_exported':False,'ssh_policy_weakened':False};(b/'node-INDEX-ssh-identity.json').write_text(json.dumps(x,indent=2));print(json.dumps(x))
'''.replace('BINDER',repr(binder)).replace('INDEX',str(index))
x=host_python(s,110);save('node-'+str(index)+'-ssh-identity.json',x);print({'strict_ssh_exit':x['strict_ssh_exit'],'key_algorithms':[k['algorithm'] for k in x['public_key_binding']['keys']],'boot_uuid_matches_trusted_serial':x['public_key_binding']['boot_id'] in x['guest_identity'],'private_key_exported':False,'ssh_policy_weakened':False})
