from pathlib import Path
import ast,json,hashlib,base64,sys
p=Path('/Volumes/Projects/Layered Operators Topology Testing/lab/private/lvms-full-20261116-policy1');r=p.parents[2]/'repos/transition-readiness/lab/lvms-policy-run-20261116'
s=(r/'park-final-ha-window04-v2.py').read_text().replace("({host_binding.get('root_volume_id')} | {volume_binding.get('root_volume_id')}),","({host_binding.get('root_volume_id')} | {volume_binding.get('root_volume_id')} | {'vol-01d1c97c421826640'}),").replace('window04-v2-','window04-v3-');f=r/'park-final-ha-window04-v3.py';f.write_text(s);compile(s,str(f),'exec')
pre=json.loads((p/'case-window-04/ha-resume-boot-prestart-capture.json').read_bytes());cloud=json.loads((p/'case-window-04/cloud-binding.json').read_bytes());vb=json.loads((p/'volume-binding.json').read_bytes());mounts=pre['pool_mounts'];actual={x['volume_id'] for x in mounts};expected=set(cloud['volume_ids'])-{vb['root_volume_id'],'vol-01d1c97c421826640'};assert actual==expected and len(expected)==3
plan=json.loads((p/'plan.json').read_bytes());pools={plan['pool_root']:(vb['volume_id'],json.loads((p/'closed-window03-evidence/format-intent.json').read_bytes())['filesystem_uuid'])}
for name in ('prior-storage.json','failed-setup-storage.json'):
 v=json.loads((p/name).read_bytes());pools[v['format_intent']['pool']]=(v['binding']['volume_id'],v['format_intent']['filesystem_uuid'])
assert {x['mountpoint']:(x['volume_id'],x['filesystem_uuid']) for x in mounts}==pools
assert actual!=(set(cloud['volume_ids'])-{vb['root_volume_id'],'vol-00000000000000000'})
park=(p/'park-cleanup04-v2.py').read_text().replace('case-final-stop-window04-v2','case-final-stop-window04-v3').replace('park-final-ha-window04-v2.py','park-final-ha-window04-v3.py').replace('park-v2-','park-v3-').replace('offline-host-raw-v2','offline-host-raw-v3').replace('parked-v2','parked-v3');(p/'park-cleanup04-v3.py').write_text(park)
(p/'stop-window04-cloud-v3.py').write_text((p/'stop-window04-cloud-v2.py').read_text().replace('window04-v2-result','window04-v3-result'))
for text in (s,park):
 for n in ast.walk(ast.parse(text)):
  if isinstance(n,ast.Constant) and isinstance(n.value,str) and n.value.startswith('from pathlib import Path\n'):compile(n.value,'stop04v3:remote','exec')
print('Actual five attachments, three mounted pool IDs and exact EBS/XFS map validated; wrong fifth rejected')
sys.path.insert(0,str(p));import remote
raw=f.read_bytes();h=hashlib.sha256(raw).hexdigest()
code=r'''from pathlib import Path
import base64,hashlib,json,os,shutil,datetime as dt
os.umask(0o077);b=Path('/home/ec2-user/lvms-full-20261116-policy1');w=b/'case-window-04';old=b/'ha-cleanup-source-v1';new=b/'case-final-stop-window04-v3';window=json.loads((w/'window.json').read_bytes());sha=lambda raw:hashlib.sha256(raw).hexdigest();mraw=(old/'source-manifest.json').read_bytes();assert sha(mraw)==window['ha_source_manifest_sha256'];m=json.loads(mraw)
for name,h in m['files_sha256'].items():assert sha((old/name).read_bytes())==h
assert not new.exists()
for name in ('lvms-final-ha-stop-window04-intent.json','lvms-final-ha-stop-window04-v2-intent.json','lvms-final-ha-stop-window04-v3-intent.json'):assert not (w/name).exists()
new.mkdir(mode=0o700)
for name in m['files_sha256']:shutil.copyfile(old/name,new/name)
raw=base64.b64decode('__RAW__');assert sha(raw)=='__SHA__';(new/'park-final-ha-window04-v3.py').write_bytes(raw);hashes={**m['files_sha256'],'park-final-ha-window04-v3.py':sha(raw)};manifest_raw=json.dumps({'schema':'lvms-window04-stop-v3-source-manifest-v1','files_sha256':hashes},sort_keys=True,indent=2).encode();(new/'source-manifest.json').write_bytes(manifest_raw)
for name,h in hashes.items():assert sha((new/name).read_bytes())==h
review={'schema':'lvms-window04-stop-v3-review-v1','observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'controller_sha256':sha(raw),'source_manifest_sha256':sha(manifest_raw),'prior_source_manifest_sha256':sha(mraw),'actual_saved_five_attachment_and_three_pool_binding_checked':True,'substituted_fifth_rejected':True,'prior_two_previews_refused_before_any_shutdown_intent':True,'window_sha256':sha((w/'window.json').read_bytes())}
with (w/'stop-v3-source-review.json').open('x') as f:json.dump(review,f,indent=2)
print(json.dumps({'staged_reviewed_stop_v3':True,'controller_sha256':sha(raw)}))
'''.replace('__RAW__',base64.b64encode(raw).decode()).replace('__SHA__',h)
print(json.dumps(remote.python(code,60)))
