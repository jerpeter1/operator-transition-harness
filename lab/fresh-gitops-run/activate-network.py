import base64,json,os
from remote import run,HERE
os.umask(0o077)
s=r'''import pathlib,json,subprocess,hashlib,socket,datetime
b=pathlib.Path('/home/ec2-user/gitops-fresh-gobase-20261111')
def call(a):return subprocess.check_output(a,text=True,timeout=25)
def old():return {n:hashlib.sha256(call(['sudo','virsh','net-dumpxml',n,'--inactive']).encode()).hexdigest() for n in ['default','ostestbm','ostestpr']}
for n in ['ostest_master_0','ostest_master_1','ostest_master_2']:assert call(['sudo','virsh','domstate',n]).strip()=='shut off'
pre=old();assert 'gobasebm' not in call(['sudo','virsh','net-list','--all','--name']).split()
call(['sudo','virsh','net-define',str(b/'network.xml')]);call(['sudo','virsh','net-start','gobasebm'])
assert old()==pre,'Retained network XML changed'
checks={}
for name in ['api.gobase.test.metalkube.org','api-int.gobase.test.metalkube.org','test.apps.gobase.test.metalkube.org']:
 r=subprocess.run(['dig','+short','@192.168.112.1',name],text=True,capture_output=True,timeout=10);assert r.returncode==0 and r.stdout.strip()=='192.168.112.1';checks[name]=r.stdout.strip()
z=call(['sudo','firewall-cmd','--get-zone-of-interface=gobasebm']).strip();assert z=='libvirt'
o={'observed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'network_defined_active':True,'new_network_autostart':False,'retained_network_xml_unchanged':True,'retained_guests_all_off':True,'dns_verified':checks,'zone':z,'zone_settings':call(['sudo','firewall-cmd','--zone=libvirt','--list-all'])}
(b/'network-activation.json').write_text(json.dumps(o,indent=2));print(json.dumps(o))
'''
r=run('printf %s '+base64.b64encode(s.encode()).decode()+' | base64 -d | python3 -',140)
if r.returncode:raise SystemExit('New network activation incomplete; inspect same network before retry')
x=json.loads(r.stdout);(HERE/'network-activation.json').write_text(json.dumps(x,indent=2));print(json.dumps({k:v for k,v in x.items() if k!='zone_settings'}))
