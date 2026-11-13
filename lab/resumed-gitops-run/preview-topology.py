from common import host_python,save
s=r'''import json,subprocess,os,datetime,pathlib
out={'started_utc':datetime.datetime.now(datetime.timezone.utc).isoformat()}
base=['oc','--kubeconfig=/home/ec2-user/gitops-fresh-gobase-20261111/install/auth/kubeconfig','--request-timeout=30s']
def c(args):return subprocess.run(args,capture_output=True,text=True,check=True,timeout=45).stdout
version=json.loads(c(['oc','version','--client','-o','json']));assert version['clientVersion']['gitCommit']=='2f55121aecb29c388ce2f8a6aab1705d911c494a'
before=json.loads(c(base+['get','infrastructure','cluster','-o','json']));out['infra_before']=before
out['command']=base+['adm','transition','topology','--control-plane=HighlyAvailable','--infrastructure=HighlyAvailable']
env=os.environ.copy();env['OC_ENABLE_CMD_TRANSITION_TOPOLOGY']='true'
r=subprocess.run(out['command'],env=env,capture_output=True,text=True,timeout=60);out.update({'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr})
after=json.loads(c(base+['get','infrastructure','cluster','-o','json']));out['infra_after']=after
out['spec_and_generation_unchanged']=before['spec']==after['spec'] and before['metadata']['generation']==after['metadata']['generation']
out['finished_utc']=datetime.datetime.now(datetime.timezone.utc).isoformat();print(json.dumps(out))
'''
x=host_python(s,180);save('topology-preview.json',x);print({'preview_exit':x['exit'],'spec_unchanged':x['spec_and_generation_unchanged'],'preview':x['stdout'],'stderr':x['stderr']},flush=True);assert x['exit']==0 and x['spec_and_generation_unchanged']
