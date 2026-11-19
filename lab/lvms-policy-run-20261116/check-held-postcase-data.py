import pathlib,json,subprocess,datetime
b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');w=b/'case-window-03';d=pathlib.Path(__file__).parent;s=w/'postcase-readchecks-v2'
results={}
try:
 for name,script,timeout in [('original','check-resumed-original-data.py',120),('added','check-postcase-added-readonly.py',90)]:
  (d/'latest.json').write_text(json.dumps({'stage':name,'at':datetime.datetime.now(datetime.timezone.utc).isoformat()}))
  r=subprocess.run(['python3',str(s/script)],capture_output=True,text=True,timeout=timeout)
  (d/(name+'.stdout')).write_text(r.stdout);(d/(name+'.stderr')).write_text(r.stderr)
  assert r.returncode==0,name+' data check refused; preserve raw evidence'
  results[name]=json.loads(r.stdout)
 (d/'result.json').write_text(json.dumps({'exit':0,'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'checks':results,'scope':'Read-only data proof while negative case is held; no claim that cleanup or aggregate negative state qualified'}))
except Exception as exc:(d/'result.json').write_text(json.dumps({'exit':2,'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'reason':str(exc)}))
