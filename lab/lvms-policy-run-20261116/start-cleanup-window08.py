"""Start the same stopped small host only after reviewed cleanup source is frozen."""
from pathlib import Path
import datetime as dt,hashlib,importlib.util,ipaddress,json,os,time
BASE=Path(__file__).resolve().parent;PROJECT=BASE.parents[2];IID='i-05679c215e5176bbb'
spec=importlib.util.spec_from_file_location('owned_cloud_helpers',BASE/'start-ha-followon-window.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
os.umask(0o077)
sha=lambda raw:hashlib.sha256(raw).hexdigest()
now=dt.datetime.now(dt.timezone.utc);retrieval=BASE/'source-retrieval-20261117-v2';prior=json.loads((retrieval/'cloud-stopped.json').read_bytes());retrieval_intent=json.loads((retrieval/'intent.json').read_bytes());retrieval_closure=json.loads((BASE/'source-retrieval-v2-closure.json').read_bytes())
m.require(prior['state']=='stopped' and prior['all_six_guests_remained_off'] is True and prior['host_boot_id']=='f72cd037-e08d-4cc2-8449-d96c450f39e4' and retrieval_intent['instance_id']==IID and prior['before_fixed_deadline'] is True and prior['deadline_utc']==retrieval_intent['deadline_utc'] and now>dt.datetime.fromisoformat(retrieval_intent['deadline_utc']),'Latest host-only retrieval must be closed/stopped and its fixed deadline expired')
m.require(retrieval_closure.get('assessment')=='OriginalInputsCopied' and retrieval_closure.get('host_boot_id')==prior['host_boot_id'] and retrieval_closure.get('pool_mounts_absent') is True,'Latest host-only retrieval closure differs')
closed=BASE/'closed-window07-combined';stop_raw=(closed/'case-window-07/lvms-final-ha-stop-window07-v3-result.json').read_bytes();host_raw=(closed/'case-window-07/final-ha-offline-host-raw-v3.json').read_bytes()
m.require(sha(stop_raw)=='066e9226dd8b7fc721d5f37aed8c77338e8c91c79e37093783f2296c9ada2065' and sha(host_raw)=='49e44c39e7bbc4fc387f38dd9a593b00214be108338ba066916e19c4617a43f7','Closed actual Window06 successful stop/offline records changed')
review_path=BASE/'cleanup08-source-review.json';review=json.loads(review_path.read_bytes())
m.require(review.get('review_complete') is True and set(review.get('controllers',{}))=={'resume','stop','cleanup'},'Reviewed resume, cleanup and graceful-stop source is required before compute')
for path,digest in review['files_sha256'].items():
 p=Path(path);m.require(p.resolve().is_relative_to(PROJECT) and not p.is_symlink() and sha(p.read_bytes())==digest,'Reviewed source changed: '+p.name)
instance=m.aws(['describe-instances','--instance-ids',IID])['Reservations'][0]['Instances'][0]
volumes={x['Ebs']['VolumeId'] for x in instance['BlockDeviceMappings']}
m.require(instance['InstanceId']==IID and instance['InstanceType']=='r7i.2xlarge' and instance['State']['Name']=='stopped' and volumes==set(prior['retained_volume_ids']),'Same stopped smaller host and all five retained volumes are required')
behavior=m.aws(['describe-instance-attribute','--instance-id',IID,'--attribute','instanceInitiatedShutdownBehavior']);m.require(behavior['InstanceInitiatedShutdownBehavior']['Value']=='stop','Existing native shutdown behavior must remain stop')
binding_path=BASE/'ssh-binding.json';binding=json.loads(binding_path.read_bytes());pins={name:sha(Path(binding[name]).read_bytes()) for name in ('identity_file','known_hosts_file')}
window_dir=BASE/'case-window-08';m.require(not window_dir.exists(),'A Window08 start already exists; preserve it instead of replaying');window_dir.mkdir(mode=0o700)
seed={'schema':'lvms-ha-followon-window-seed-v1','run':BASE.name,'window_id':'case-window-08','instance_id':IID,'previous_host_boot_id':'27e2a924-96e9-4f65-8533-868248e731ad','started_utc':now.isoformat(),'preparation_cutoff_utc':(now+dt.timedelta(minutes=30)).isoformat(),'deadline_utc':(now+dt.timedelta(minutes=45)).isoformat(),'prior_stop_result_filename':'lvms-final-ha-stop-window07-v3-result.json','prior_stop_result_sha256':sha(stop_raw),'prior_host_raw_filename':'final-ha-offline-host-raw-v3.json','prior_host_raw_sha256':sha(host_raw),'cleanup_source_dirname':'cleanup-source-v1','host_only_event_inputs_filename':'host-only-event-inputs-v1.json','host_only_event_inputs_sha256':sha((BASE/'host-only-event-inputs-v1.json').read_bytes()),'latest_host_only_boot_id':'f72cd037-e08d-4cc2-8449-d96c450f39e4','last_guest_epoch_host_boot_id':'27e2a924-96e9-4f65-8533-868248e731ad','cleanup_source_manifest_sha256':review['cleanup_source_manifest_sha256'],'ha_source_dirname':'ha-source-v1','ha_source_manifest_sha256':review['ha_source_manifest_sha256'],'source_review_sha256':sha(review_path.read_bytes()),'scope':'Cleanup-only bounded continuation; original observation, writers, raw negative case and original Blocked result stay frozen; native four-hour timer configuration unchanged'}
m.save(window_dir/'window-seed.json',seed);m.save(window_dir/'cloud-start-intent.json',{'at':now.isoformat(),'instance_id':IID,'prior_stop_sha256':sha(stop_raw),'prior_offline_raw_sha256':sha(host_raw),'source_review_sha256':sha(review_path.read_bytes()),'retained_volume_ids':sorted(volumes),'ssh_pinned_file_sha256':pins})
m.save(window_dir/'cloud-start-result.json',m.aws(['start-instances','--instance-ids',IID]))
for _ in range(60):
 current=m.aws(['describe-instances','--instance-ids',IID])['Reservations'][0]['Instances'][0]
 if current['State']['Name']=='running' and current.get('PublicIpAddress'):
  m.require(current['InstanceId']==IID and current['InstanceType']=='r7i.2xlarge' and {x['Ebs']['VolumeId'] for x in current['BlockDeviceMappings']}==volumes,'Running host or retained volumes differ')
  ipaddress.IPv4Address(current['PublicIpAddress']);m.require(json.loads(binding_path.read_bytes())==binding,'SSH binding changed concurrently')
  for name,digest in pins.items():m.require(sha(Path(binding[name]).read_bytes())==digest,'Pinned SSH key or trust changed')
  m.save(window_dir/'cloud-running.json',current);temporary=BASE/'ssh-binding.case-window-08.tmp';m.save(temporary,dict(binding,host=current['PublicIpAddress']));os.replace(temporary,binding_path)
  m.save(window_dir/'ssh-address-refreshed.json',{'at':dt.datetime.now(dt.timezone.utc).isoformat(),'only_host_address_changed':True,'pinned_file_sha256':pins,'host_key_alias':binding['host_key_alias']})
  print(json.dumps({'instance_id':IID,'state':'running','instance_type':current['InstanceType'],'deadline_utc':seed['deadline_utc'],'guest_start_performed':False,'ssh_pins_preserved':True}));break
 time.sleep(5)
else:raise RuntimeError('Start requested but not confirmed; inspect one-shot receipts without replay')
