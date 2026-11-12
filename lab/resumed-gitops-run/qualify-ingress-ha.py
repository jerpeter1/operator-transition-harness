import json
from common import HERE,host_python,save
drift=json.loads((HERE/'gitops-02-result.json').read_text());assert drift['status']=='Observed' and not drift['blockers']
fixture=json.loads((HERE/'fixture-ready.json').read_text())
s=r'''import subprocess,json,socket,csv,io,datetime,hashlib,time,pathlib
b=pathlib.Path('/home/ec2-user/gitops-fresh-gobase-20261111');p=b/'attempt-20261112'
out={'started_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'backend_results':{},'errors':[]}
def c(a):return subprocess.check_output(a,text=True,timeout=15).strip()
assert c(['systemctl','is-active','lab-autostop.timer'])=='active'
original=c(['sudo','sha256sum','/etc/haproxy/haproxy.cfg']).split()[0];dedicated=c(['sudo','sha256sum','/etc/haproxy/gobase/haproxy.cfg']).split()[0]
sockcode="import socket,sys;s=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM);s.settimeout(5);s.connect('/run/haproxy-gobase/admin.sock');s.sendall((sys.argv[1]+'\\n').encode());s.shutdown(socket.SHUT_WR);out=b''\nwhile True:\n part=s.recv(65536)\n if not part:break\n out+=part\nprint(out.decode())"
def admin(cmd):return c(['sudo','python3','-c',sockcode,cmd])
def states():
 rows=[r for r in csv.DictReader(io.StringIO(admin('show stat').lstrip('# '))) if r['pxname']=='lab-https-backends' and r['svname'] in ['master-0','master-1','master-2']]
 assert len(rows)==3 and len({r['svname'] for r in rows})==3
 return {r['svname']:r['status'] for r in rows}
def set_state(name,value):
 reply=admin('set server lab-https-backends/'+name+' state '+value)
 assert not reply.strip(),'Proxy rejected state command'
before=states();assert not any('MAINT' in v for v in before.values());active=[n for n,v in before.items() if v.startswith('UP')];assert len(active)>=2
out.update({'stats_before':before,'active_ingress_backends':active})
try:
 for selected in active:
  for name in before:set_state(name,'ready' if name==selected else 'maint')
  selected_states=states();assert all(v.startswith('UP') if name==selected else v.startswith('MAINT') for name,v in selected_states.items())
  checks={}
  for name,url,codes in [('fixture',FIXTURE_URL,[200]),('oauth','https://oauth-openshift.apps.gobase.test.metalkube.org/healthz',[200]),('console','https://console-openshift-console.apps.gobase.test.metalkube.org',[200,302])]:
   r=subprocess.run(['curl','--silent','--show-error','--connect-timeout','4','--max-time','12','--cacert',str(p/'ingress-ca.pem'),'--write-out','\n%{http_code}',url],capture_output=True,timeout=18)
   body,_,code=r.stdout.rpartition(b'\n');status=int(code) if code.isdigit() else None
   checks[name]={'exit':r.returncode,'status':status,'body_sha256':hashlib.sha256(body).hexdigest() if name=='fixture' else None,'passed':r.returncode==0 and status in codes and (name!='fixture' or hashlib.sha256(body).hexdigest()==BODY_HASH)}
  out['backend_results'][selected]=checks
except Exception as exc:out['errors'].append(type(exc).__name__)
finally:
 restoration_errors=[]
 for name in before:
  try:set_state(name,'ready')
  except Exception as exc:restoration_errors.append(type(exc).__name__)
 restored=False;after={}
 for attempt in range(10):
  try:
   after=states();restored=not any('MAINT' in v for v in after.values()) and all(after[n].startswith('UP') for n in active)
  except Exception as exc:restoration_errors.append(type(exc).__name__)
  if restored:break
  time.sleep(1)
 out.update({'backend_selection_restored':restored and not restoration_errors,'stats_after':after,'restoration_errors':restoration_errors})
 (p/'ingress-routing-restoration-receipt.json').write_text(json.dumps(out,indent=2))
out['configuration_bytes_preserved']=original==c(['sudo','sha256sum','/etc/haproxy/haproxy.cfg']).split()[0] and dedicated==c(['sudo','sha256sum','/etc/haproxy/gobase/haproxy.cfg']).split()[0]
passed=not out['errors'] and out['backend_selection_restored'] and out['configuration_bytes_preserved'] and set(out['backend_results'])==set(active) and all(len(checks)==3 and all(r['passed'] for r in checks.values()) for checks in out['backend_results'].values())
out['status']='Passed' if passed else 'Failed';out['finished_utc']=datetime.datetime.now(datetime.timezone.utc).isoformat();out['scope']='Planned temporary HTTPS backend selection, restored; trusted TLS/body/OAuth/console checks. No node stop or cluster resource change; not hypervisor failover.'
print(json.dumps(out))
'''.replace('FIXTURE_URL',repr(fixture['url'])).replace('BODY_HASH',repr(fixture['expected_body_sha256']))
compile(s,'remote-ingress-qualifier','exec')
x=host_python(s,220);save('ingress-ha-qualification.json',x)
print({'ingress_backend_paths':len(x['active_ingress_backends']),'status':x['status'],'restored':x['backend_selection_restored']},flush=True)
raise SystemExit(0 if x['status']=='Passed' else 2)
