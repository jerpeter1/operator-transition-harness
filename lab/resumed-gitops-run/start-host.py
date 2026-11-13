import os,json,subprocess,time,datetime as dt
from pathlib import Path
os.umask(0o077);p=Path(__file__).resolve().parent
base=['aws','--profile','microshift-dev','--region','us-west-2']
def aws(a):return json.loads(subprocess.run(base+a+['--output','json'],capture_output=True,text=True,check=True,timeout=30).stdout)
s=aws(['cloudformation','describe-stacks','--stack-name','geri-operator-lab-small'])['Stacks'][0]
iid=next(x['OutputValue'] for x in s['Outputs'] if x['OutputKey']=='InstanceId')
x=aws(['ec2','describe-instances','--instance-ids',iid])['Reservations'][0]['Instances'][0]
assert x['InstanceType']=='r7i.2xlarge' and x['State']['Name']=='stopped'
now=dt.datetime.now(dt.timezone.utc)
w={k:(now+dt.timedelta(minutes=m)).isoformat() for k,m in [('started_utc',0),('parking_start_utc',180),('deadline_utc',210)]}
w['fixture']='gobase; old ostest domains must remain shut off'
w['authorization']='User active goal: complete qualification and test GitOps; Fresh isolated Agent SNO followed by observed node addition and supported topology transition; existing ostest cluster retained offline. Preserve smaller lab, guest bindings, security and timer; no merge.'
w['instance_id']=iid
(p/'window.json').write_text(json.dumps(w,indent=2));aws(['ec2','start-instances','--instance-ids',iid])
for n in range(60):
 x=aws(['ec2','describe-instances','--instance-ids',iid])['Reservations'][0]['Instances'][0]
 if x['State']['Name']=='running' and x.get('PublicIpAddress'):
  (p/'aws-running.json').write_text(json.dumps({k:x[k] for k in ['InstanceId','InstanceType','PublicIpAddress','State']},indent=2));print('Existing smaller host running; qualification window recorded.',flush=True);break
 time.sleep(5)
else:raise SystemExit('Host startup incomplete; inspect same instance before retry')
