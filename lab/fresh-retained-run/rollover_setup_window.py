#!/usr/bin/env python3
"""Archive a parked SETUP window before an explicitly bounded full-test window.

Defaults read-only. --archive checks live EC2 stopped state and retired guard
proof, then moves an allowlist of old window/observer receipts into an exclusive
archive. It never starts compute, changes a timer, or resets an existing test.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess

RUN='gitops-full-20261112'
FILES=('window.json','start-intent.json','aws-running.json','aws-stop.json','compute-final.json',
       'resource-monitor-launch.json','resource-deadline','resource-stop','resource-latest.json',
       'resource-observations.jsonl','resource-monitor-finished.json','resource-floor-breach.json',
       'resource-worker.stdout','resource-worker.stderr','observation-finish-receipt.json',
       'collected-observation-files.json','guest-shutdown.stdout','guest-shutdown.stderr')
FORBIDDEN=('first-mutation.json','http-start-receipt.json','http-process.json','http-continuous.jsonl',
           'join-media-preparation.json','join','boot-added-master-1-intent.json','boot-added-master-2-intent.json')

def require(ok,message):
 if not ok:raise ValueError(message)

def utc(value):
 result=dt.datetime.fromisoformat(value.replace('Z','+00:00'))
 require(result.tzinfo is not None,'Window timestamps require timezone');return result.astimezone(dt.timezone.utc)

def validate_receipts(window,retired,parked,final,*,window_sha,now):
 require(retired.get('run')==parked.get('run')==RUN,'Setup retirement run mismatch')
 require(retired.get('old_window_sha256')==window_sha,'Retired guard belongs to another window')
 require(retired.get('guard_session_id')==32951 and type(retired.get('guard_exit_code')) is int and retired['guard_exit_code']==0,
         'Actual original cloud guard terminal result is missing')
 require(final.get('host_state')=='stopped' and final.get('forced_shutdown') is False,'Clean stopped compute receipt missing')
 require(parked.get('no_addition_mutation') is True and parked.get('no_http_probe') is True and parked.get('all_guests_off') is True,
         'Setup had a started case or unparked guest; no window rollover allowed')
 require(parked.get('window')==window,'Parked snapshot belongs to another window')
 require(utc(window['started_utc'])<=utc(parked['observed_utc'])<=utc(final['observed_utc'])<=utc(retired['observed_utc'])<=now,
         'Setup retirement timestamps are not ordered')
 require(retired.get('parked_snapshot_sha256') and retired.get('compute_final_sha256'),'Retirement source hashes missing')

def private_directory(root,directory):
 root=root.resolve(strict=True);directory=directory.absolute()
 require(not directory.is_symlink() and directory.resolve(strict=True).is_relative_to(root/'lab/private'),
         'Run directory must be inside the project private lab area')
 return directory.resolve(strict=True)

def aws_instance(iid):
 result=subprocess.run(['aws','--profile','microshift-dev','--region','us-west-2','ec2','describe-instances',
                        '--instance-ids',iid,'--output','json','--no-cli-pager'],capture_output=True,text=True,check=True,timeout=35)
 rows=json.loads(result.stdout)['Reservations'];require(len(rows)==1 and len(rows[0]['Instances'])==1,'Unexpected instance result')
 return rows[0]['Instances'][0]

def write_new(path,value):
 fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'w') as f:json.dump(value,f,indent=2);f.write('\n');f.flush();os.fsync(f.fileno())
 d=os.open(path.parent,os.O_RDONLY);os.fsync(d);os.close(d)

def main():
 parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--project-root',type=Path,required=True);parser.add_argument('--run-directory',type=Path,required=True);parser.add_argument('--archive',action='store_true');args=parser.parse_args();os.umask(0o077)
 p=private_directory(args.project_root,args.run_directory)
 for name in FORBIDDEN:require(not(p/name).exists() and not(p/name).is_symlink(),'Started test artifact forbids rollover: '+name)
 def read(name):return json.loads((p/name).read_text())
 window_bytes=(p/'window.json').read_bytes();window=json.loads(window_bytes);retired=read('setup-window-retired.json');parked=read('prebaseline-parked.json');final=read('compute-final.json')
 validate_receipts(window,retired,parked,final,window_sha=hashlib.sha256(window_bytes).hexdigest(),now=dt.datetime.now(dt.timezone.utc))
 for name,key in [('prebaseline-parked.json','parked_snapshot_sha256'),('compute-final.json','compute_final_sha256')]:
  require(hashlib.sha256((p/name).read_bytes()).hexdigest()==retired[key],'Retirement source changed: '+name)
 binding=read('host-binding.json');volume=read('volume-binding.json');iid=binding['instance_id'];require(window['instance_id']==iid,'Window instance identity mismatch')
 instance=aws_instance(iid)
 require(instance['InstanceId']==iid and instance['State']['Name']=='stopped' and instance['InstanceType']=='r7i.2xlarge'
         and instance['Placement']['AvailabilityZone']==binding['availability_zone'],'Bound smaller host is not stopped')
 disks=instance['BlockDeviceMappings'];require(next(x['Ebs']['VolumeId'] for x in disks if x['DeviceName']==instance['RootDeviceName'])==volume['root_volume_id'],'Root volume changed')
 require(any(x['DeviceName']==volume['device_hint'] and x['Ebs']['VolumeId']==volume['volume_id'] for x in disks),'Owned data volume attachment changed')
 require(not(p/'setup-window-archive-intent.json').exists(),'Archive already attempted; inspect actual files before proceeding')
 files=[]
 for name in FILES:
  f=p/name
  if f.exists():require(f.is_file() and not f.is_symlink(),'Unexpected window artifact type');files.append({'file':name,'sha256':hashlib.sha256(f.read_bytes()).hexdigest()})
 if not args.archive:print(json.dumps({'ready_for_setup_archive':True,'files':len(files),'cloud_state':'stopped','action':'Read-only; no files moved'}));return
 directory=p/'windows'/('setup-'+utc(window['started_utc']).strftime('%Y%m%dT%H%M%SZ'))
 require(not directory.exists(),'Setup window archive already exists')
 write_new(p/'setup-window-archive-intent.json',{'run':RUN,'old_window_sha256':retired['old_window_sha256'],'archive':str(directory),'files':files,'scope':'Pre-addition setup archive only; no test clock reset'})
 directory.parent.mkdir(mode=0o700,exist_ok=True);directory.mkdir(mode=0o700)
 for row in files:
  source=p/row['file'];require(hashlib.sha256(source.read_bytes()).hexdigest()==row['sha256'],'Window source changed during archive');source.rename(directory/row['file'])
 write_new(directory/'archive-manifest.json',{'run':RUN,'files':files,'archived_utc':dt.datetime.now(dt.timezone.utc).isoformat()})
 for folder in [p,directory]:
  fd=os.open(folder,os.O_RDONLY);os.fsync(fd);os.close(fd)
 print(json.dumps({'setup_window_archived':True,'files':len(files),'archive':str(directory),'compute_started':False,'test_clock_reset':False}))

if __name__=='__main__':main()
