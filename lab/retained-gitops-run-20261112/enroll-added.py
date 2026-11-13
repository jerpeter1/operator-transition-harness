"""Enroll only one approved retained guest using current strict native CSR proofs."""
import argparse,datetime as dt,json,os,subprocess,sys,time
from common import HERE,save
os.umask(0o077)
p=argparse.ArgumentParser();p.add_argument('--index',type=int,choices=(1,2),required=True);args=p.parse_args();i=args.index;node=f'master-{i}'
boot=json.loads((HERE/f'boot-added-master-{i}.json').read_text());marker=json.loads((HERE/'first-mutation.json').read_text())
assert boot['domain_running'] is True and boot['retained_uuid_verified'] is True and boot['first_mutation_utc']==marker['first_mutation_utc'] and boot['plan_sha256']==marker['plan_sha256']
CLIENT='kubernetes.io/kube-apiserver-client-kubelet';SERVING='kubernetes.io/kubelet-serving'
def existing(signer):
 rows=[]
 for f in HERE.glob('native-csr-review-master-*.json'):
  x=json.loads(f.read_text())
  if x.get('mode')=='approved' and x.get('node')==node and x.get('signer')==signer:
   assert x['writes']==[x['name']];rows.append(x)
 assert len(rows)<=1,'More than one approved current receipt; inspect before progressing'
 return rows[0] if rows else None

def invoke(arguments,timeout):
 r=subprocess.run([sys.executable,str(HERE/'approve-native-node-csr.py'),*arguments],capture_output=True,text=True,timeout=timeout)
 save('native-enrollment-last-'+node+'.json',{'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'arguments':arguments,'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr})
 return r
client=existing(CLIENT)
if client is None:
 subprocess.run([sys.executable,str(HERE/'await-native-client.py'),str(i)],check=True,timeout=800)
 r=invoke(['--index',str(i),'--signer','client','--approve'],360)
 if r.returncode:raise SystemExit('Client approval did not complete; inspect actual CSR/receipt before retrying')
 client=json.loads(r.stdout);assert client['mode']=='approved' and client['node']==node and client['signer']==CLIENT and client['writes']==[client['name']]
print('Current native client certificate approved for '+node,flush=True)
serving=existing(SERVING)
if serving is None:
 context=['--index',str(i),'--signer','serving','--client-csr-name',client['name'],'--client-csr-uid',client['uid']]
 end=time.monotonic()+600;attempt=0
 while time.monotonic()<end:
  attempt+=1;r=invoke(context,180)
  save('native-serving-ready-'+node+'-%03d.json'%attempt,{'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr})
  if r.returncode==0:break
  time.sleep(15)
 else:raise SystemExit('Current native serving request not verified within10minutes; no policy change')
 r=invoke(context+['--approve'],360)
 if r.returncode:raise SystemExit('Serving approval did not complete; inspect actual CSR/receipt before retrying')
 serving=json.loads(r.stdout);assert serving['mode']=='approved' and serving['node']==node and serving['signer']==SERVING and serving['writes']==[serving['name']]
subprocess.run([sys.executable,str(HERE/'verify-serving-consumption.py'),str(i),serving['name'],serving['uid']],check=True,timeout=150)
save('native-enrollment-ready-'+node+'.json',{'status':'Passed','observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'node':node,'client_csr':client['name'],'client_uid':client['uid'],'serving_csr':serving['name'],'serving_uid':serving['uid'],'normal_rotation_unchanged':True,'scope':'Current native certificates and issued serving-leaf consumption only; platform/etcd readiness is separate'})
print('Native client and live serving certificates verified for '+node+'; platform readiness remains separate.',flush=True)
