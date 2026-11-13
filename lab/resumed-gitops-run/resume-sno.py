from common import host_python,save
s=r'''import subprocess,json,pathlib,datetime,os
b=pathlib.Path('/home/ec2-user/gitops-fresh-gobase-20261111');p=json.loads((b/'plan.json').read_text());a=b/'attempt-20261112'
def c(args):return subprocess.check_output(args,text=True,timeout=30).strip()
assert c(['systemctl','is-active','lab-autostop.timer'])=='active'
for name in p['old_domains_retained_offline']:assert c(['sudo','virsh','domstate',name])=='shut off'
for n in p['nodes'][:2]:
 assert c(['sudo','virsh','domstate',n['name']])=='shut off'
 assert c(['sudo','virsh','domuuid',n['name']])==n['uuid']
assert p['nodes'][2]['name'] not in c(['sudo','virsh','list','--all','--name']).split()
a.mkdir(mode=0o700,exist_ok=False)
net=c(['sudo','virsh','net-info','gobasebm'])
assert 'no' in net.split('Autostart:')[1].splitlines()[0]
c(['sudo','virsh','net-start','gobasebm'])
c(['sudo','systemctl','start','gobase-proxy.service'])
assert c(['systemctl','is-active','gobase-proxy.service'])=='active'
for port in ['6443','22623']:
 rule='rule family="ipv4" source address="192.168.112.0/24" destination address="192.168.112.1" port port="'+port+'" protocol="tcp" accept'
 c(['sudo','firewall-cmd','--zone=libvirt','--add-rich-rule='+rule,'--timeout=12600'])
mem={l.split(':')[0]:int(l.split()[1]) for l in pathlib.Path('/proc/meminfo').read_text().splitlines() if len(l.split())>=2 and l.split()[1].isdigit()}
assert mem['MemAvailable']/1024>30720
c(['sudo','virsh','start',p['nodes'][0]['name']])
o={'observed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'sno_running':True,'first_added_guest_off':c(['sudo','virsh','domstate',p['nodes'][1]['name']])=='shut off','old_guests_off':True,'temporary_internal_rules_seconds':12600,'permanent_firewall_changed':False,'timer_active':True,'prior_evidence_preserved':True}
(a/'resume-sno-receipt.json').write_text(json.dumps(o,indent=2));print(json.dumps(o))
'''
x=host_python(s,180);save('resume-sno-receipt.json',x);print(x)
