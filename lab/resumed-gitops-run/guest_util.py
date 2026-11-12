import base64,json
from common import host_python

def guest(index,program,timeout=90):
 assert index in (0,1,2)
 payload=base64.b64encode(json.dumps({'index':index,'program':program}).encode()).decode()
 code=r'''import base64,json,pathlib,subprocess
c=json.loads(base64.b64decode('PAYLOAD'));b=pathlib.Path('/home/ec2-user/gitops-fresh-gobase-20261111');n=json.loads((b/'plan.json').read_text())['nodes'][c['index']]
a=['ssh','-F','/dev/null','-i','/home/ec2-user/.ssh/id_rsa','-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','UserKnownHostsFile='+str(b/('known_hosts.'+n['hostname'])),'-o','HostKeyAlias=gobase-'+n['hostname'],'-o','ConnectTimeout=10','core@'+n['ip'],'sudo python3 -']
prefix="import pathlib;assert pathlib.Path('/sys/class/dmi/id/product_uuid').read_text().strip().lower()=="+repr(n['uuid'].lower())+"\n"
r=subprocess.run(a,input=prefix+c['program'],capture_output=True,text=True,timeout=100);assert r.returncode==0,'Trusted guest read failed';print(r.stdout)
'''.replace('PAYLOAD',payload)
 return host_python(code,timeout+35)
