import json,os
from remote import python,HERE
os.umask(0o077)
r=python(r'''import datetime,json,os,pathlib,re,shlex,subprocess
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads((b/'plan.json').read_bytes());n=p['nodes'][0]
ssh=['ssh','-F','/dev/null','-i','/home/ec2-user/.ssh/id_rsa','-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','HostKeyAlgorithms=ssh-ed25519','-o','UserKnownHostsFile='+str(b/'known_hosts.master-0'),'-o','HostKeyAlias='+p['run']+'-master-0','-o','ConnectTimeout=10','core@'+n['ip']]
def g(args):
 r=subprocess.run(ssh+[shlex.join(args)],capture_output=True,text=True,timeout=25);return {'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr}
identity=g(['sudo','cat','/sys/class/dmi/id/product_uuid']);assert identity['stdout'].strip().lower()==n['uuid'].lower();boot=g(['cat','/proc/sys/kernel/random/boot_id'])['stdout'].strip()
raw={'ss':g(['sudo','ss','-ltnp']),'bootkube':g(['sudo','journalctl','-b','-u','bootkube.service','-n','25','--no-pager','-o','cat']),'containers':g(['sudo','crictl','ps','-a','-o','json'])};containers=json.loads(raw['containers']['stdout'])['containers'];selected=[c for c in containers if c['metadata']['name']=='etcd'];raw['apilogs']={c['id']:g(['sudo','crictl','logs','--tail','35',c['id']]) for c in selected[:2]}
raw['member_list']={c['id']:g(['sudo','crictl','exec',c['id'],'etcdctl','--command-timeout=8s','member','list','-w','json']) for c in selected if c['state']=='CONTAINER_RUNNING'}
raw['endpoint_health']={c['id']:g(['sudo','crictl','exec',c['id'],'etcdctl','--command-timeout=8s','endpoint','health','--cluster','-w','json']) for c in selected if c['state']=='CONTAINER_RUNNING'}
assert g(['cat','/proc/sys/kernel/random/boot_id'])['stdout'].strip()==boot
at=datetime.datetime.now(datetime.timezone.utc).isoformat();name='etcd-startup-'+datetime.datetime.now(datetime.timezone.utc).strftime('%H%M%S')
with (b/(name+'.json')).open('x') as f:json.dump({'at':at,'boot':boot,'raw':raw},f,indent=2)
def clean(text):return [re.sub(r'[A-Za-z0-9+/]{100,}={0,2}','[redacted]',v)[:550] for v in text.splitlines() if not re.search(r'password|client-key|authorization:|bearer |token=',v,re.I)]
print(json.dumps({'at':at,'boot':boot,'listeners':[v for v in clean(raw['ss']['stdout']) if ':2379' in v],'bootkube':clean(raw['bootkube']['stdout'])[-8:],'api_containers':[{'name':c['labels'].get('io.kubernetes.pod.name'),'state':c['state'],'attempt':c['metadata']['attempt']} for c in selected],'member_list':raw['member_list'],'endpoint_health':raw['endpoint_health'],'api_logs':{k:clean(v['stdout']+v['stderr'])[-12:] for k,v in raw['apilogs'].items()}}))
''',170)
(HERE/'etcd-startup-summary.json').write_text(json.dumps(r,indent=2));print(json.dumps(r))
