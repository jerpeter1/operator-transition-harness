import json,os
from remote import python,HERE
os.umask(0o077)
r=python(r'''import json,pathlib,subprocess,shlex
b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads((b/'plan.json').read_bytes());n=p['nodes'][0]
ssh=['ssh','-F','/dev/null','-i','/home/ec2-user/.ssh/id_rsa','-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','HostKeyAlgorithms=ssh-ed25519','-o','UserKnownHostsFile='+str(b/'known_hosts.master-0'),'-o','HostKeyAlias='+p['run']+'-master-0','-o','ConnectTimeout=10','core@'+n['ip']]
def g(args):
 r=subprocess.run(ssh+[shlex.join(args)],capture_output=True,text=True,timeout=25);assert r.returncode==0,r.stderr[-200:];return r.stdout
assert g(['sudo','cat','/sys/class/dmi/id/product_uuid']).strip().lower()==n['uuid'].lower()
result={}
for name,args in {'pull_help':['sudo','podman','pull','--help'],'manifest_help':['sudo','podman','manifest','inspect','--help'],'global_help':['sudo','podman','--help'],'skopeo_help':['sudo','skopeo','inspect','--help']}.items():
 r=subprocess.run(ssh+[shlex.join(args)],capture_output=True,text=True,timeout=25);result[name]={'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr}
(b/'policy-engine-tools.json').write_text(json.dumps(result,indent=2))
print(json.dumps({k:{'exit':v['exit'],'relevant_help':[line for line in v['stdout'].splitlines() if any(t in line for t in ('authfile','policy','raw','digest'))]} for k,v in result.items()}))
''',130)
(HERE/'policy-engine-tools-summary.json').write_text(json.dumps(r,indent=2));print(json.dumps(r))
