import base64,json,re,os
from remote import run,HERE
os.umask(0o077)
s=r'''import pathlib,json,subprocess,datetime,os
b=pathlib.Path('/home/ec2-user/gitops-full-gobase-20261112');j=json.loads((b/'install-wait-launch.json').read_text());p=pathlib.Path('/proc/'+str(j['pid'])+'/stat');o={'observed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat()}
if p.exists():
 t=p.read_text().split();o.update(process_state=t[2],same_process=t[21]==j['proc_start_ticks'])
else:o.update(process_state='missing',same_process=False)
if (b/'install-wait-result.json').exists():o['result']=json.loads((b/'install-wait-result.json').read_text())
o['log_tail']=(b/'install-wait.stderr').read_text()[-6000:] if (b/'install-wait.stderr').exists() else ''
o['domain_state']=subprocess.check_output(['sudo','virsh','domstate','gobase_master_0'],text=True).strip()
o['old_domains_off']=all(subprocess.check_output(['sudo','virsh','domstate',n],text=True).strip()=='shut off' for n in ['ostest_master_0','ostest_master_1','ostest_master_2'])
m={l.split(':')[0]:int(l.split()[1]) for l in pathlib.Path('/proc/meminfo').read_text().splitlines() if len(l.split())>=2 and l.split()[1].isdigit()};o['host_available_mib']=m['MemAvailable']/1024
v=os.statvfs('/');o['host_free_gib']=v.f_bavail*v.f_frsize/1024**3
a=['curl','--silent','--show-error','--max-time','5','--cacert',str(b/'api-ca.pem'),'--resolve','api.gobase.test.metalkube.org:6443:192.168.112.1','-o','/dev/null','-w','%{http_code}','https://api.gobase.test.metalkube.org:6443/readyz']
r=subprocess.run(a,text=True,capture_output=True,timeout=8);o['api_readyz']={'exit':r.returncode,'status':r.stdout}
r=subprocess.run(['sudo','tail','-100',str(pathlib.Path('/var/lib/libvirt/images/gitops-full-20261112/master-0-serial0.log'))],text=True,capture_output=True,timeout=10);o['serial_tail']=r.stdout;o['serial_public_key_marker_seen']='LAB_PUBLIC_SSH_HOSTKEY_BEGIN' in r.stdout
print(json.dumps(o))
'''
r=run('printf %s '+base64.b64encode(s.encode()).decode()+' | base64 -d | python3 -',100)
if r.returncode:raise SystemExit('Installation observation unavailable; do not restart installation')
x=json.loads(r.stdout);(HERE/'latest-install.json').write_text(json.dumps(x,indent=2));log=x.pop('log_tail');x.pop('serial_tail');print(json.dumps(x));print('\n'.join('[sensitive line omitted]' if re.search('auth|secret|password|token|credential|login|username| -p ',l,re.I) else l for l in log.splitlines()[-12:]))
