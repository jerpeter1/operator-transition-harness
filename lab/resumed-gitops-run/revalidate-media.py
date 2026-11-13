import json,base64
from common import host_python,save,HERE
old=json.loads((HERE.parent/'gitops-fresh-20261111/join-media-preparation.json').read_text())
s=r'''import pathlib,json,subprocess,hashlib,datetime
b=pathlib.Path('/home/ec2-user/gitops-fresh-gobase-20261111');obs=b/'attempt-20261112';m=json.loads((b/'join/join-media-receipt.json').read_text());expected=EXPECTED
proof=json.loads((obs/'http-process.json').read_text());pid=proof['pid'];stat=pathlib.Path('/proc/'+str(pid)+'/stat').read_text().split();assert stat[2]!='Z' and stat[21]==proof['proc_start_ticks'];assert hashlib.sha256(pathlib.Path('/proc/'+str(pid)+'/cmdline').read_bytes()).hexdigest()==proof['proc_cmdline_sha256']
assert len(m['outputs'])==2
for i,r in enumerate(m['outputs']):
 assert r['hostname']=='master-'+str(i+1) and r['sha256']==expected['output_sha256'][i]
 actual=subprocess.check_output(['sudo','sha256sum',r['path']],text=True,timeout=60).split()[0];assert actual==r['sha256']
o=dict(expected);o['revalidated_utc']=datetime.datetime.now(datetime.timezone.utc).isoformat();o['http_started_utc']=proof['started_utc'];o['live_http_pid_start_ticks_verified']=True;o['scope']='Retained immutable staged media reverified; no media modification, disk/domain creation or guest boot';o['prior_created_utc']=expected['created_utc'];print(json.dumps(o))
'''.replace('EXPECTED',repr(old))
x=host_python(s,160);save('join-media-preparation.json',x);print('Both retained master ISOs match original hashes; current HTTP process verified.')
