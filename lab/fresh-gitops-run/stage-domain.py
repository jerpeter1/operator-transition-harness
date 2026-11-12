import base64,json,os
from remote import run,HERE
os.umask(0o077)
s=r'''import pathlib,json,subprocess,xml.etree.ElementTree as E,hashlib
b=pathlib.Path('/home/ec2-user/gitops-fresh-gobase-20261111');p=json.loads((b/'plan.json').read_text());n=p['nodes'][0]
for old in p['old_domains_retained_offline']:assert subprocess.check_output(['sudo','virsh','domstate',old],text=True).strip()=='shut off'
q=subprocess.run(['/usr/libexec/qemu-kvm','-device','virtio-balloon-pci,help'],text=True,capture_output=True,timeout=20)
assert q.returncode==0 and 'free-page-reporting' in q.stdout+q.stderr,'QEMU does not advertise page reporting'
r=E.fromstring(subprocess.check_output(['sudo','virsh','dumpxml','ostest_master_0','--inactive'],text=True))
r.find('name').text=n['name'];r.find('uuid').text=n['uuid'];r.find('memory').text=str(n['memory_mib']*1024);r.find('currentMemory').text=str(n['memory_mib']*1024);r.find('vcpu').text=str(n['vcpus'])
r.find('os/nvram').text=n['nvram_path'];devices=r.find('devices');cds=devices.findall("disk[@device='cdrom']")
for cd in cds:devices.remove(cd)
cd=E.SubElement(devices,'disk',type='file',device='cdrom');E.SubElement(cd,'driver',name='qemu',type='raw');E.SubElement(cd,'source',file='/var/lib/libvirt/images/gobase-20261111/agent.x86_64.iso');E.SubElement(cd,'target',dev='sdc',bus='sata');E.SubElement(cd,'readonly');E.SubElement(cd,'boot',order='2')
disk=devices.find("disk[@device='disk']");disk.set('type','file');disk.find('driver').set('cache','none');disk.remove(disk.find('source'));E.SubElement(disk,'source',file=n['disk_path'])
interfaces=devices.findall('interface')
for interface in interfaces:devices.remove(interface)
i=E.SubElement(devices,'interface',type='bridge');E.SubElement(i,'mac',address=n['mac']);E.SubElement(i,'source',bridge=p['bridge']);E.SubElement(i,'model',type='virtio')
for name in ['serial','console']:
 d=devices.find(name);d.find('log').set('file',n['serial_log']);source=d.find('source')
 if source is not None:d.remove(source)
balloon=devices.find('memballoon');balloon.set('freePageReporting','on')
g=devices.find('graphics');g.set('listen','127.0.0.1');g.find('listen').set('address','127.0.0.1')
f=b/'master-0.xml';f.write_text(E.tostring(r,encoding='unicode'))
v=subprocess.run(['virt-xml-validate',str(f),'domain'],text=True,capture_output=True,timeout=20);assert v.returncode==0,'Domain schema invalid'
o={'domain_xml_staged':True,'schema_valid':True,'qemu_page_reporting_advertised':True,'new_domain_defined':False,'new_disk_created':False,'booted':False,'xml_sha256':hashlib.sha256(f.read_bytes()).hexdigest(),'profile':{'memory_mib':n['memory_mib'],'vcpus':n['vcpus'],'disk_gib':n['disk_gib'],'freePageReporting':'on'}}
(b/'domain-staged.json').write_text(json.dumps(o,indent=2));print(json.dumps(o))
'''
r=run('printf %s '+base64.b64encode(s.encode()).decode()+' | base64 -d | python3 -',110)
if r.returncode:raise SystemExit('New domain staging failed; inspect evidence')
x=json.loads(r.stdout);(HERE/'domain-staged.json').write_text(json.dumps(x,indent=2));print(json.dumps(x))
