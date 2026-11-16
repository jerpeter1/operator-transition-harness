import base64,datetime as dt,hashlib,json,os
from pathlib import Path
from remote import python,HERE
os.umask(0o077)
stamp=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S')
script=r'''import base64,hashlib,json,pathlib,subprocess,xml.etree.ElementTree as ET
b=pathlib.Path('/home/ec2-user/lvms-full-20261116-policy1');p=json.loads((b/'plan.json').read_bytes());n=p['nodes'][0]
x=subprocess.check_output(['sudo','virsh','dumpxml',n['name']],text=True);assert ET.fromstring(x).findtext('uuid')==n['uuid']
file=pathlib.Path(p['pool_root'])/'console-__STAMP__.png'
assert subprocess.run(['sudo','test','-e',str(file)]).returncode==1
q=subprocess.run(['sudo','virsh','qemu-monitor-command',n['name'],json.dumps({'execute':'screendump','arguments':{'filename':str(file),'format':'png'}})],capture_output=True,text=True,timeout=20)
assert q.returncode==0 and 'error' not in json.loads(q.stdout),q.stderr[-200:]
r=subprocess.run(['sudo','cat',str(file)],capture_output=True,timeout=20);assert r.returncode==0
print(json.dumps({'domain_uuid':n['uuid'],'sha256':hashlib.sha256(r.stdout).hexdigest(),'base64':base64.b64encode(r.stdout).decode()}))
'''.replace('__STAMP__',stamp)
r=python(script,60);raw=base64.b64decode(r.pop('base64'));assert hashlib.sha256(raw).hexdigest()==r['sha256'];image=HERE/('console-'+stamp+'.png');image.write_bytes(raw);image.chmod(0o600)
with (HERE/('console-'+stamp+'.json')).open('x') as f:json.dump(r,f,indent=2)
print(str(image))
