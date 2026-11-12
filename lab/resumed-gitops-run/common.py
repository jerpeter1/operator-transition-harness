import base64,json,subprocess,datetime as dt,os,uuid
from remote import run,HERE,ROOT
KUBECONFIG='/home/ec2-user/gitops-fresh-gobase-20261111/install/auth/kubeconfig'
def host_python(script,timeout=150):
 r=run('printf %s '+base64.b64encode(script.encode()).decode()+' | base64 -d | python3 -',timeout)
 if r.returncode:raise RuntimeError('Host command failed; private evidence retained')
 return json.loads(r.stdout)
def api(queries):
 script="import subprocess,json,datetime\nout={'observed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'captures':{}}\nbase="+repr(['/usr/local/bin/oc','--kubeconfig='+KUBECONFIG,'--request-timeout=15s'])+"\nfor name,args in "+repr(queries)+".items():\n try:\n  r=subprocess.run(base+args,text=True,capture_output=True,timeout=20);out['captures'][name]={'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr}\n except subprocess.TimeoutExpired:out['captures'][name]={'exit':124}\nprint(json.dumps(out))\n"
 return host_python(script,25*len(queries)+15)
def save(name,data):
 tmp=HERE/('.'+name+'.'+uuid.uuid4().hex+'.tmp')
 with tmp.open('x') as f:
  os.chmod(tmp,0o600);json.dump(data,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
 os.replace(tmp,HERE/name)
