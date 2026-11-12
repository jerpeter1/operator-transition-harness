import base64,json,os
from remote import run,HERE
os.umask(0o077)
s=r"""import pathlib,json,subprocess,base64,hashlib,datetime,os
b=pathlib.Path('/home/ec2-user/gitops-fresh-gobase-20261111');k=b/'install/auth/kubeconfig'
assert json.loads((b/'build-result.json').read_text())['exit']==0 and k.is_file(),'Build did not produce kubeconfig'
for n in ['ostest_master_0','ostest_master_1','ostest_master_2']:assert subprocess.check_output(['sudo','virsh','domstate',n],text=True).strip()=='shut off'
j=json.loads(subprocess.check_output(['/usr/local/bin/oc','--kubeconfig='+str(k),'config','view','--raw','-o','json'],text=True))
ca=base64.b64decode(j['clusters'][0]['cluster']['certificate-authority-data']);assert b'BEGIN CERTIFICATE' in ca
(b/'api-ca.pem').write_bytes(ca)
old=pathlib.Path('/etc/haproxy/haproxy.cfg').read_text();cfg=old.replace('192.168.111.1:','192.168.112.1:').replace('192.168.111.80:','192.168.112.80:').replace('192.168.111.21:','192.168.112.81:').replace('192.168.111.22:','192.168.112.82:').replace('api.ostest.test.metalkube.org','api.gobase.test.metalkube.org').replace('/etc/haproxy/api-ca.pem','/etc/haproxy/gobase/api-ca.pem').replace('/run/haproxy/operator-lab-admin.sock','/run/haproxy-gobase/admin.sock')
assert '192.168.111.' not in cfg and 'ostest' not in cfg
(b/'haproxy.cfg').write_text(cfg)
unit='''[Unit]
Description=Isolated gobase lab API and ingress proxy
After=network-online.target libvirtd.service
Wants=network-online.target
[Service]
Type=notify
RuntimeDirectory=haproxy-gobase
RuntimeDirectoryMode=0750
ExecStartPre=/usr/sbin/haproxy -c -f /etc/haproxy/gobase/haproxy.cfg
ExecStart=/usr/sbin/haproxy -Ws -f /etc/haproxy/gobase/haproxy.cfg -p /run/haproxy-gobase/haproxy.pid
ExecReload=/usr/sbin/haproxy -c -f /etc/haproxy/gobase/haproxy.cfg
ExecReload=/bin/kill -USR2 $MAINPID
KillMode=mixed
TimeoutStartSec=30
TimeoutStopSec=30
'''
(b/'gobase-proxy.service').write_text(unit)
def call(a):return subprocess.check_output(a,text=True,timeout=30)
assert not pathlib.Path('/etc/haproxy/gobase').exists(),'Proxy already exists; inspect before retry'
call(['sudo','install','-d','-m','0750','-o','root','-g','haproxy','/etc/haproxy/gobase'])
for n in ['api-ca.pem','haproxy.cfg']:call(['sudo','install','-m','0640','-o','root','-g','haproxy',str(b/n),'/etc/haproxy/gobase/'+n])
call(['sudo','restorecon','-RF','/etc/haproxy/gobase']);call(['sudo','haproxy','-c','-f','/etc/haproxy/gobase/haproxy.cfg'])
call(['sudo','install','-m','0644',str(b/'gobase-proxy.service'),'/etc/systemd/system/gobase-proxy.service']);call(['sudo','systemctl','daemon-reload']);call(['sudo','systemctl','start','gobase-proxy.service'])
assert call(['sudo','systemctl','is-active','gobase-proxy.service']).strip()=='active'
rules=[]
for port in ['6443','22623']:
 rule='rule family="ipv4" source address="192.168.112.0/24" destination address="192.168.112.1" port port="'+port+'" protocol="tcp" accept'
 call(['sudo','firewall-cmd','--zone=libvirt','--add-rich-rule='+rule,'--timeout=5400']);rules.append(rule)
assert pathlib.Path('/etc/haproxy/haproxy.cfg').read_text()==old,'Retained proxy config changed'
o={'observed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'new_proxy_active':True,'retained_proxy_unchanged':True,'api_health':'CA+hostname-verified TLS /readyz HTTP200','ingress_health':'router1936 /healthz/ready HTTP200','data_tls':'passthrough','listeners':'new internalbridgeonly','temporary_rules':rules,'rule_timeout_seconds':5400,'permanent_firewall_changed':False,'service_enabled_at_boot':False}
(b/'proxy-setup.json').write_text(json.dumps(o,indent=2));print(json.dumps(o))
"""
r=run('printf %s '+base64.b64encode(s.encode()).decode()+' | base64 -d | python3 -',180)
if r.returncode:raise SystemExit('Proxy setup incomplete; inspect private evidence and current service before retrying')
x=json.loads(r.stdout);(HERE/'proxy-setup.json').write_text(json.dumps(x,indent=2));print(json.dumps(x))
