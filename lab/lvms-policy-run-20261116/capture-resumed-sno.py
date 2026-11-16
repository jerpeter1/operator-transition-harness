"""Read-only initial SNO policy and used-disk identity after the host restart."""
import json,os
from remote import python,HERE
os.umask(0o077)
r=python(r'''import base64,datetime,hashlib,json,os,pathlib,shlex,subprocess
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads((b/'plan.json').read_bytes());n=p['nodes'][0];s=json.loads((b/'lvms-setup-parked-snapshot.json').read_bytes());oc=['oc','--kubeconfig='+str(b/'install/auth/kubeconfig'),'--request-timeout=20s']
def call(args,timeout=30):return subprocess.check_output(args,text=True,timeout=timeout)
node=json.loads(call(oc+['get','node','master-0','-o','json']));assert node['metadata']['uid']=='68cd2902-c54c-46df-a891-c688b6763760';assert node['status']['nodeInfo']['systemUUID'].lower()==n['uuid'].lower();assert node['metadata']['labels']['operator-lab/lvms-data-admitted']==p['run'];assert node['status']['nodeInfo']['bootID']!='907e7d0f-cdf9-48d7-be80-98585059bb8d'
program="""import hashlib,json,pathlib,subprocess
byid=pathlib.Path('/dev/disk/by-id/virtio-lvms-master-0-data');data=str(byid.resolve(strict=True))
def c(a):return subprocess.check_output(a,text=True,timeout=20).strip()
print(json.dumps({'hostname':c(['hostname']),'uuid':pathlib.Path('/sys/class/dmi/id/product_uuid').read_text().strip(),'boot_id':pathlib.Path('/proc/sys/kernel/random/boot_id').read_text().strip(),'policy_sha256':hashlib.sha256(pathlib.Path('/etc/containers/policy.json').read_bytes()).hexdigest(),'data_by_id':str(byid),'data_resolved':data,'blocks':json.loads(c(['lsblk','--json','--bytes','--paths','--tree','--output','NAME,PATH,TYPE,SIZE,SERIAL,FSTYPE,UUID,MOUNTPOINTS,PKNAME'])),'sysroot':json.loads(c(['findmnt','--json','--evaluate','--target','/sysroot','--output','SOURCE,FSTYPE,TARGET']))}))"""
ssh=['ssh','-F','/dev/null','-i','/home/ec2-user/.ssh/id_rsa','-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','HostKeyAlgorithms=ssh-ed25519','-o','UserKnownHostsFile='+str(b/'known_hosts.master-0'),'-o','HostKeyAlias='+p['run']+'-master-0','-o','ConnectTimeout=10','core@'+n['ip']]
command=['sudo','python3','-c','import base64;exec(base64.b64decode('+repr(base64.b64encode(program.encode()).decode())+'))'];guest=json.loads(call(ssh+[shlex.join(command)],90))
assert guest['hostname']=='master-0' and guest['uuid'].lower()==n['uuid'].lower() and guest['boot_id']==node['status']['nodeInfo']['bootID'] and guest['policy_sha256']=='ff6c1d618a2f5cef9b5e3b41ebff031391e8ded762f4631ca313c659d537234f'
blocks=[v for v in guest['blocks']['blockdevices'] if v['type']=='disk'];assert len(blocks)==2;data=next(v for v in blocks if v['path']==guest['data_resolved']);root=next(v for v in blocks if v is not data)
assert data['serial']=='lvms-master-0-data' and data['size']==10737418240 and data['fstype']=='LVM2_member' and data['uuid'];assert root['path']=='/dev/sda' and root['size']==128849018880
for name,v in s['inactive_domains'].items():
 assert call(['sudo','virsh','domuuid',name]).strip()==v['uuid']
 assert (call(['sudo','virsh','domstate',name]).strip()=='running')==(name==n['name'])
 assert hashlib.sha256(call(['sudo','virsh','dumpxml',name,'--inactive']).encode()).hexdigest()==v['xml_sha256']
at=datetime.datetime.now(datetime.timezone.utc).isoformat();name='resumed-sno-runtime-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')+'.json';result={'at':at,'node':node,'guest':guest,'all_other_guests_off':True,'inactive_xml_unchanged':True,'approved_policy_unchanged':True,'scope':'Fresh resumed SNO/used-disk/policy identity only; no new blankness or case verdict'}
with (b/name).open('x') as f:json.dump(result,f,indent=2);f.flush();os.fsync(f.fileno())
print(json.dumps({'receipt':name,'sha256':hashlib.sha256((b/name).read_bytes()).hexdigest(),'approved_policy_unchanged':True,'data_disk_same_serial_size_lvm_member':True,'node_uid_unchanged':True,'new_boot_bound':True}))
''',150)
with (HERE/(r['receipt'].removesuffix('.json')+'-summary.json')).open('x') as f:json.dump(r,f,indent=2)
print(json.dumps(r))
