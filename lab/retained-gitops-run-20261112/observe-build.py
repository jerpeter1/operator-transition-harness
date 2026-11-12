import base64,json,re,os
from remote import run,HERE
os.umask(0o077)
s=r'''import json,pathlib,datetime
b=pathlib.Path('/home/ec2-user/gitops-full-gobase-20261112');j=json.loads((b/'build-launch.json').read_text());p=pathlib.Path('/proc/'+str(j['pid'])+'/stat');o={'observed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat()}
if p.exists():
 t=p.read_text().split();o.update(process_state=t[2],same_process=t[21]==j['proc_start_ticks'])
else:o.update(process_state='missing',same_process=False)
for name in ['build-result.json']:
 if (b/name).exists():o['result']=json.loads((b/name).read_text())
o['log_tail']=(b/'image-build.stderr').read_text()[-5000:] if (b/'image-build.stderr').exists() else ''
o['iso_exists']=(b/'install/agent.x86_64.iso').is_file()
print(json.dumps(o))
'''
r=run('printf %s '+base64.b64encode(s.encode()).decode()+' | base64 -d | python3 -',60)
if r.returncode:raise SystemExit('Build observation unavailable; do not restart process')
x=json.loads(r.stdout);(HERE/'latest-build.json').write_text(json.dumps(x,indent=2));log=x.pop('log_tail');print(json.dumps(x));print('\n'.join('[sensitive line omitted]' if re.search('auth|pullsecret|password|token|sshkey',l,re.I) else l for l in log.splitlines()[-15:]))
