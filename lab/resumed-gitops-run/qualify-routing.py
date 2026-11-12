import json,datetime as dt
from common import host_python,save,HERE
q=json.loads((HERE/'latest-platform-qualification.json').read_text());e=json.loads((HERE/'latest-etcd-health.json').read_text());assert q['snapshot_prerequisites_pass'] and q['expected_nodes']==3 and e['voters']==e['healthy_endpoints']==3 and e['learners']==0
for r in [q,e]:assert 0<=(dt.datetime.now(dt.timezone.utc)-dt.datetime.fromisoformat(r['observed_utc'])).total_seconds()<600
for i in [1,2]:assert json.loads((HERE/('serving-consumed-master-'+str(i)+'.json')).read_text())['status']=='Passed'
s=r'''import subprocess,socket,json,datetime,pathlib,hashlib,csv,io,concurrent.futures
b=pathlib.Path('/home/ec2-user/gitops-fresh-gobase-20261111');p=json.loads((b/'plan.json').read_text());out={'observed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'per_backend':{}}
def c(a):return subprocess.check_output(a,text=True,timeout=20).strip()
assert c(['systemctl','is-active','lab-autostop.timer'])=='active'
for old in p['old_domains_retained_offline']:assert c(['sudo','virsh','domstate',old])=='shut off'
for n in p['nodes']:assert c(['sudo','virsh','domuuid',n['name']])==n['uuid'] and c(['sudo','virsh','domstate',n['name']])=='running'
original_proxy=c(['sudo','sha256sum','/etc/haproxy/haproxy.cfg']).split()[0];new_proxy=c(['sudo','sha256sum','/etc/haproxy/gobase/haproxy.cfg']).split()[0]
sockcode="import socket,sys;s=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);s.settimeout(5);s.connect('/run/haproxy-gobase/admin.sock');s.sendall((sys.argv[1]+'\\n').encode());s.shutdown(socket.SHUT_WR);out=b''\nwhile True:\n part=s.recv(65536)\n if not part:break\n out+=part\nprint(out.decode())"
def admin(cmd):return c(['sudo','python3','-c',sockcode,cmd])
def server_states(stats):
 rows=list(csv.DictReader(io.StringIO(stats.lstrip('# '))));servers={r['svname']:r['status'] for r in rows if r.get('pxname')=='lab-api-backends' and r.get('svname') in ['master-0','master-1','master-2']};assert set(servers)=={'master-0','master-1','master-2'};return servers
def set_state(index,state):
 reply=admin('set server lab-api-backends/master-'+str(index)+' state '+state);assert not reply.strip(),'Proxy rejected explicit state command: '+reply
out['stats_before']=admin('show stat');assert all(v=='UP' for v in server_states(out['stats_before']).values())
base=['/usr/local/bin/oc','--kubeconfig='+str(b/'install/auth/kubeconfig'),'--request-timeout=15s']
try:
 for i in range(3):
  for j in range(3):set_state(j,'ready' if i==j else 'maint')
  states=server_states(admin('show stat'));assert all((v=='UP' if n=='master-'+str(i) else v.startswith('MAINT')) for n,v in states.items()),'Proxy backend selection not established'
  r=subprocess.run(base+['get','--raw=/readyz'],capture_output=True,text=True,timeout=20);out['per_backend']['master-'+str(i)]={'exit':r.returncode,'readyz_ok':r.stdout.strip()=='ok','stderr':r.stderr}
finally:
 errors=[]
 for j in range(3):
  try:set_state(j,'ready')
  except Exception as exc:errors.append(str(exc))
 import time
 end=time.monotonic()+8
 while True:
  out['stats_after_restoration']=admin('show stat');restored=all(v=='UP' for v in server_states(out['stats_after_restoration']).values())
  if restored or time.monotonic()>=end:break
  time.sleep(1)
 (b/'attempt-20261112/routing-restoration-receipt.json').write_text(json.dumps({'restored':restored,'errors':errors,'stats':out['stats_after_restoration']},indent=2))
 assert restored and not errors,'Proxy restoration not established'
assert c(['sudo','sha256sum','/etc/haproxy/haproxy.cfg']).split()[0]==original_proxy and c(['sudo','sha256sum','/etc/haproxy/gobase/haproxy.cfg']).split()[0]==new_proxy
code="""import json,socket,pathlib,datetime
out={'observed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'uuid':pathlib.Path('/sys/class/dmi/id/product_uuid').read_text().strip(),'hostname':socket.gethostname(),'resolutions':{}}
for name in ['api.gobase.test.metalkube.org','api-int.gobase.test.metalkube.org','qualification.apps.gobase.test.metalkube.org']:out['resolutions'][name]=sorted({x[4][0] for x in socket.getaddrinfo(name,None,socket.AF_INET)})
print(json.dumps(out))"""
def one(n):
 a=['ssh','-F','/dev/null','-i','/home/ec2-user/.ssh/id_rsa','-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(b/('known_hosts.'+n['hostname'])),'-o','HostKeyAlias=gobase-'+n['hostname'],'-o','ConnectTimeout=10','core@'+n['ip'],'sudo python3 -'];r=subprocess.run(a,input=code,capture_output=True,text=True,timeout=25);assert r.returncode==0;d=json.loads(r.stdout);assert d['uuid'].lower()==n['uuid'].lower() and d['hostname']==n['hostname'];return n['hostname'],d
with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:out['guest_dns']=dict(pool.map(one,p['nodes']))
out['all_api_backend_paths_passed']=all(r['exit']==0 and r['readyz_ok'] for r in out['per_backend'].values());out['all_guest_dns_passed']=all(v==['192.168.112.1'] for d in out['guest_dns'].values() for v in d['resolutions'].values());out['configuration_bytes_preserved']=True;out['proxy_selection_restored']=True;print(json.dumps(out))
'''
x=host_python(s,210);save('routing-backend-qualification.json',x);passed=x['all_api_backend_paths_passed'] and x['all_guest_dns_passed'];r={'status':'Passed' if passed else 'Failed','observed_utc':x['observed_utc'],'api_all_three_backend_paths':x['all_api_backend_paths_passed'],'guest_dns_all_three_proxy':x['all_guest_dns_passed'],'proxy_selection_restored':True,'configuration_bytes_preserved':True,'scope':'Planned temporary API backend selection, restored; no node shutdown or cluster resource mutation. Current SNO ingress mode only; HA router spread checked after topology transition.'};save('routing-qualification.json',r);print(r);raise SystemExit(0 if passed else 2)
