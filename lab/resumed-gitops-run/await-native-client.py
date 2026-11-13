import subprocess,sys,time,datetime as dt,json,os
from common import HERE,save
index=int(sys.argv[1]) if len(sys.argv)>1 else 1;assert index in (1,2)
end=time.monotonic()+600;attempt=0
while time.monotonic()<end:
 attempt+=1
 r=subprocess.run([sys.executable,str(HERE/'approve-native-node-csr.py'),'--index',str(index),'--signer','client'],capture_output=True,text=True,timeout=160)
 save('native-client-dryrun-master-'+str(index)+'-attempt-'+str(attempt)+'.json',{'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'exit':r.returncode,'stdout':r.stdout,'stderr':r.stderr})
 if r.returncode==0:
  d=json.loads(r.stdout);save('native-client-dryrun-master-'+str(index)+'-ready.json',d);print('Current native client request verified',d['name'],d['uid'],flush=True);raise SystemExit(0)
 print('Waiting for current native guest/request evidence; attempt',attempt,'exit',r.returncode,flush=True)
 time.sleep(30)
raise SystemExit('Current client request not verified within10minutes; inspect precise refusal without weakening guards')
