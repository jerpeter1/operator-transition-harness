import base64,json,os
from remote import run,HERE
os.umask(0o077)
s=r'''import pathlib,json,subprocess,xml.etree.ElementTree as E
b=pathlib.Path('/home/ec2-user/gitops-fresh-gobase-20261111');p=json.loads((b/'plan.json').read_text())
for n in p['old_domains_retained_offline']:assert subprocess.check_output(['sudo','virsh','domstate',n],text=True).strip()=='shut off'
assert 'gobasebm' not in subprocess.check_output(['sudo','virsh','net-list','--all','--name'],text=True).split()
uri='http://libvirt.org/schemas/network/dnsmasq/1.0';E.register_namespace('dnsmasq',uri)
r=E.Element('network');E.SubElement(r,'name').text='gobasebm';E.SubElement(r,'forward',mode='nat');E.SubElement(r,'bridge',name='gobasebm',stp='on',delay='0')
E.SubElement(r,'domain',name='gobase.test.metalkube.org',localOnly='yes');dns=E.SubElement(r,'dns')
h=E.SubElement(dns,'host',ip='192.168.112.1')
for name in ['api.gobase.test.metalkube.org','api-int.gobase.test.metalkube.org']:E.SubElement(h,'hostname').text=name
ip=E.SubElement(r,'ip',address='192.168.112.1',netmask='255.255.255.0');dhcp=E.SubElement(ip,'dhcp');E.SubElement(dhcp,'range',start='192.168.112.200',end='192.168.112.220')
for n in p['nodes']:
 E.SubElement(dhcp,'host',mac=n['mac'],name=n['hostname'],ip=n['ip'])
 h=E.SubElement(dns,'host',ip=n['ip']);E.SubElement(h,'hostname').text=n['hostname']+'.gobase.test.metalkube.org'
o=E.SubElement(r,'{'+uri+'}options');E.SubElement(o,'{'+uri+'}option',value='address=/.apps.gobase.test.metalkube.org/192.168.112.1')
f=b/'network.xml';f.write_text(E.tostring(r,encoding='unicode'))
# Stage only. Activation follows separate schema and collision checks.
v=subprocess.run(['virt-xml-validate',str(f),'network'],text=True,capture_output=True,timeout=20)
assert v.returncode==0,'Network schema validation failed'
print(json.dumps({'staged_network_xml':True,'schema_valid':True,'network_created':False}))
'''
r=run('printf %s '+base64.b64encode(s.encode()).decode()+' | base64 -d | python3 -',80)
if r.returncode:raise SystemExit('Network staging failed; private evidence retained')
x=json.loads(r.stdout);(HERE/'network-staged.json').write_text(json.dumps(x,indent=2));print(json.dumps(x))
