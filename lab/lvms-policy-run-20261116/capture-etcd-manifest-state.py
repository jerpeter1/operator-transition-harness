import json,os
from remote import python,HERE
os.umask(0o077)
r=python(r'''import datetime,json,os,pathlib,re,shlex,subprocess
os.umask(0o077);b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads((b/'plan.json').read_bytes());n=p['nodes'][0]
ssh=['ssh','-F','/dev/null','-i','/home/ec2-user/.ssh/id_rsa','-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','HostKeyAlgorithms=ssh-ed25519','-o','UserKnownHostsFile='+str(b/'known_hosts.master-0'),'-o','HostKeyAlias='+p['run']+'-master-0','-o','ConnectTimeout=10','core@'+n['ip']]
def g(args):
 r=subprocess.run(ssh+[shlex.join(args)],capture_output=True,text=True,timeout=25);assert r.returncode==0,r.stderr[-200:];return r.stdout
assert g(['sudo','cat','/sys/class/dmi/id/product_uuid']).strip().lower()==n['uuid'].lower();boot=g(['cat','/proc/sys/kernel/random/boot_id']).strip()
captures={name:g(args) for name,args in {'kubelet':['sudo','journalctl','-b','-u','kubelet.service','-n','250','--no-pager','-o','cat'],'bootkube':['sudo','journalctl','-b','-u','bootkube.service','-n','40','--no-pager','-o','cat'],'containers':['sudo','crictl','ps','-a','-o','json'],'manifests':['sudo','ls','-la','/etc/kubernetes/manifests'],'pods':['sudo','crictl','pods','-o','json']}.items()}
assert g(['cat','/proc/sys/kernel/random/boot_id']).strip()==boot
at=datetime.datetime.now(datetime.timezone.utc).isoformat();record={'at':at,'boot_id':boot,'captures':captures};name='etcd-manifest-progress-'+datetime.datetime.now(datetime.timezone.utc).strftime('%H%M%S')
with (b/(name+'.json')).open('x') as f:json.dump(record,f,indent=2)
lines={k:[re.sub(r'[A-Za-z0-9+/]{100,}={0,2}','[redacted]',v)[:450] for v in captures[k].splitlines() if not re.search(r'password|client-key|authorization:|bearer |token=',v,re.I)][-14:] for k in ['kubelet','bootkube']}
containers=json.loads(captures['containers'])['containers'];print(json.dumps({'at':at,'boot_id':boot,'lines':lines,'manifests':captures['manifests'],'pods':[{'name':v['metadata']['name'],'state':v['state']} for v in json.loads(captures['pods'])['items'] if 'etcd' in v['metadata']['name']],'containers':[{'name':c['metadata']['name'],'state':c['state'],'attempt':c['metadata']['attempt']} for c in containers if 'etcd' in c['metadata']['name']]}))
''',160)
(HERE/'etcd-manifest-progress-summary.json').write_text(json.dumps(r,indent=2));print(json.dumps(r))
