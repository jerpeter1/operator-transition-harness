import json,sys,datetime as dt,base64,time
from common import api,host_python,save,HERE
index=int(sys.argv[1]);assert index in (1,2);name=sys.argv[2];uid=sys.argv[3];node='master-'+str(index);plan=json.loads((HERE/'prepared-inputs.json').read_text())['plan']['nodes'][index]
x=api({'csr':['get','csr',name,'-o','json'],'ca':['get','configmap','kubelet-serving-ca','-n','openshift-kube-apiserver','-o','jsonpath={.data.ca-bundle\\.crt}']});save('serving-consumption-api-'+node+'.json',x)
assert all(v['exit']==0 for v in x['captures'].values());c=json.loads(x['captures']['csr']['stdout']);assert c['metadata']['uid']==uid and c['spec']['signerName']=='kubernetes.io/kubelet-serving' and c['spec']['username']=='system:node:'+node
assert any(z['type']=='Approved' and z['status']=='True' for z in c['status']['conditions']);cert=base64.b64decode(c['status']['certificate'],validate=True).decode('ascii');ca=x['captures']['ca']['stdout'];assert 'BEGIN CERTIFICATE' in ca
cfg=base64.b64encode(json.dumps({'node':node,'ip':plan['ip'],'certificate':cert,'ca':ca,'csr':name,'uid':uid}).encode()).decode()
s=r'''import base64,json,ssl,socket,hashlib,datetime,time
c=json.loads(base64.b64decode('CFG'));ctx=ssl.create_default_context(cadata=c['ca']);expected=hashlib.sha256(ssl.PEM_cert_to_DER_cert(c['certificate'])).hexdigest();end=time.monotonic()+90;last=None
while time.monotonic()<end:
 try:
  with socket.create_connection((c['ip'],10250),timeout=6) as raw:
   with ctx.wrap_socket(raw,server_hostname=c['node']) as t:actual=hashlib.sha256(t.getpeercert(binary_form=True)).hexdigest()
  if actual==expected:
   print(json.dumps({'status':'Passed','observed_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'node':c['node'],'csr':c['csr'],'uid':c['uid'],'tls_chain_hostname_time_verified':True,'issued_and_live_leaf_sha256':actual}));break
  last='Actual serving leaf does not yet match issued CSR'
 except (OSError,ssl.SSLError) as e:last=type(e).__name__
 time.sleep(5)
else:raise SystemExit('Issued serving leaf not yet consumed; '+str(last))
'''.replace('CFG',cfg)
r=host_python(s,110);save('serving-consumed-'+node+'.json',r);print(r)
