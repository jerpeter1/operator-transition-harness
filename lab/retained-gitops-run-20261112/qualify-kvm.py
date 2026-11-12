"""Read-only actual KVM acceleration check for this run's current SNO."""
import base64,json,os
from common import HERE,ROOT,host_python,save
os.umask(0o077)
source=base64.b64encode((ROOT/'repos/transition-readiness/lab/check-kvm.py').read_bytes()).decode()
s=r'''import base64,pathlib,subprocess,json,datetime
b=pathlib.Path('/home/ec2-user/gitops-full-gobase-20261112');p=b/'check-kvm.py';data=base64.b64decode('SOURCE')
if p.exists():assert p.read_bytes()==data,'KVM checker source changed'
else:p.write_bytes(data);p.chmod(0o600)
r=subprocess.run(['sudo','python3',str(p),'gobase_master_0'],capture_output=True,text=True,timeout=45);assert r.returncode==0,'Actual KVM acceleration check failed; private output retained'
x=json.loads(r.stdout);assert x['actual_l2_kvm_pass'] is True and x['failures']==[];x['observed_utc']=datetime.datetime.now(datetime.timezone.utc).isoformat();print(json.dumps(x))
'''.replace('SOURCE',source)
x=host_python(s,65);save('fresh-kvm-qualification.json',x);print({'actual_l2_kvm_pass':x['actual_l2_kvm_pass'],'observed_utc':x['observed_utc'],'scope':x['scope']})
