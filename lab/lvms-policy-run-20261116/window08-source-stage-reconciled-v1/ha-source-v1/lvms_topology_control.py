#!/usr/bin/env python3
"""Preview or confirm native topology transition for the exact three LVMS nodes.

No draining, restarts, status patches or repairs. Timings are observations only.
An existing confirmation intent refuses replay after any uncertain result.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess

import lvms_park_setup as park
import lvms_platform_capture as platform
from lvms_observer_binding import capture_process,validate_capture
from check_lvms_volume_identity import evaluate as volume_evaluate


def validate_preview(before, after, exit_code):
    park.require(exit_code == 0 and before['spec'] == after['spec'] and
                 before['metadata']['generation'] == after['metadata']['generation'],
                 'Native topology preview refused or changed desired state')


def validate_native_eligibility(infrastructure):
    conditions=infrastructure['status'].get('topologyTransitionStatus',{}).get('conditions',[])
    park.require(any(c['type']=='TopologyTransitionsEvaluated' and c['status']=='True' and
                 c.get('observedGeneration')==infrastructure['metadata']['generation'] for c in conditions),
                 'Current native topology eligibility is not observed')


def validate_class_devices(statuses, expected):
    park.require(len(statuses)==len(expected) and {v['node'] for v in statuses}==set(expected) and
                 all(v['status']=='Ready' and v['devices']==[expected[v['node']]] for v in statuses),
                 'Reported LVMS devices differ from the independently admitted guest paths')


def validate_requested_state(before, after):
    park.require(all(after['spec'].get(k)=='HighlyAvailable' for k in
                 ('controlPlaneTopology','infrastructureTopology')) and
                 after['metadata']['generation']>before['metadata']['generation'],
                 'Native confirmation did not produce the requested desired topology')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir',type=Path,required=True)
    parser.add_argument('--platform-receipt',required=True)
    parser.add_argument('--observer-source-dir',type=Path,required=True)
    parser.add_argument('--confirm',action='store_true')
    args=parser.parse_args();os.umask(0o077)
    b=args.state_dir.resolve();p=park.validate_plan(b,park.read_json(b/'plan.json','Plan'));now=dt.datetime.now(dt.timezone.utc)
    park.require((b/'first-mutation.json').is_file() and all((b/('added-master-'+str(i)+'-admitted.json')).is_file() for i in (1,2)),'Both marker-bound added nodes must be admitted')
    park.require(not os.path.lexists(b/'lvms-topology-confirmation-intent.json'),'Confirmation intent exists; inspect actual state, never replay')
    park.capture_timer(now,1800)
    name=park.safe_direct_filename(args.platform_receipt,'Platform receipt');q=park.read_json(b/name,'Fresh three-node platform')
    park.require(q['run']==p['run'] and q['plan_sha256']==hashlib.sha256((b/'plan.json').read_bytes()).hexdigest() and q['expected_nodes']==3 and q['snapshot_prerequisites_pass'] is True and q['failures']==[] and
                 0<=(now-dt.datetime.fromisoformat(q['observed_utc'])).total_seconds()<=300,'Fresh three-node platform did not qualify')
    snapshot=Path(q['snapshot']);park.require(snapshot.parent==b,'Platform snapshot escaped run')
    for filename,digest in q['snapshot_hashes'].items():
        park.safe_direct_filename(filename,'Evidence filename');park.require(hashlib.sha256((snapshot/filename).read_bytes()).hexdigest()==digest,'Platform evidence changed')
    oc=['oc','--kubeconfig='+str(b/'install/auth/kubeconfig'),'--request-timeout=20s']
    def get(kind,name=None,namespace=None):
        return park.json_command(oc+['get',kind]+([name] if name else [])+(['-n',namespace] if namespace else [])+['-o','json'])
    nodes=get('nodes')['items'];park.require({v['metadata']['name'] for v in nodes}=={v['hostname'] for v in p['nodes']},'Current node names differ')
    for n in p['nodes']:
        node=next(v for v in nodes if v['metadata']['name']==n['hostname'])
        index=int(n['hostname'][-1])
        expected_uid=('68cd2902-c54c-46df-a891-c688b6763760' if index==0 else
            park.read_json(b/('added-master-'+str(index)+'-admitted.json'),'Added admission')['result']['metadata']['uid'])
        park.require(node['metadata']['uid']==expected_uid,'Registered Node UID changed after admission')
        park.require(node['status']['nodeInfo']['systemUUID'].lower()==n['uuid'].lower() and node['metadata']['labels'].get('operator-lab/lvms-data-admitted')==p['run'] and
                     any(c['type']=='Ready' and c['status']=='True' for c in node['status']['conditions']),'Current planned node UUID/admission/readiness differs')
    members=[]
    for tail in (['member','list','-w','json'],['endpoint','health','--cluster','-w','json']):
        members.append(park.json_command(oc+['exec','-n','openshift-etcd','etcd-master-0','-c','etcd','--','etcdctl','--dial-timeout=5s','--command-timeout=8s']+tail))
    park.require(not platform.exact_etcd(members[0],members[1],p['nodes']),'Exact three voters/endpoints failed')
    initial=park.read_json(b/'primary-initial-volume-identity.json','Original volume identity');contract=park.read_json(b/'primary-initial-volume-contract.json','Original volume contract')
    podrows=get('pods',namespace='operator-lab-lvms')['items'];pods=[v for v in podrows if v['metadata'].get('labels',{}).get('app')=='lvms-io' and v['metadata']['labels'].get('operator-lab/run')==p['run'] and not v['metadata'].get('deletionTimestamp')]
    park.require(len(pods)==1,'Original volume consumer is ambiguous')
    current={'schema':'lvms-volume-identity-capture-v1','captured_at':dt.datetime.now(dt.timezone.utc).isoformat(),'pvc':get('pvc','continuity','operator-lab-lvms'),'pv':get('pv',contract['pv_name']),'storage_class':get('storageclass','lvms-labvg'),'pod':pods[0]}
    volume=volume_evaluate(contract,initial,current);park.require(volume['verdict']=='Observed','Original PVC/PV/CSI/placement identity differs')
    cluster=get('lvmcluster','operator-lab','openshift-lvm-storage');park.require(cluster['metadata']['uid']=='61321bd3-0fb3-430b-acb6-f814f5be8189' and cluster['status']['ready'] is True and cluster['status']['state']=='Ready','Original LVMS singleton is not Ready')
    classes=cluster['status']['deviceClassStatuses'];park.require(len(classes)==1 and classes[0]['name']=='labvg','Original LVMS class differs')
    statuses=classes[0]['nodeStatus']
    expected_devices={'master-0':park.read_json(b/'initial-device-20261116T202217626684Z-qualified.json','Initial admitted disk')['guest']['device']['resolved_path']}
    for index in (1,2):
        admitted=park.read_json(b/('added-master-'+str(index)+'-admitted.json'),'Added disk admission')
        expected_devices['master-'+str(index)]=admitted['live_blank_and_policy']['capture']['device']['resolved_path']
    validate_class_devices(statuses,expected_devices)
    observation=b/'primary-observation.jsonl';raw=observation.read_bytes();park.require(raw.endswith(b'\n'),'Current observation snapshot is torn')
    header=json.loads(raw.splitlines()[0]);io_contract=park.read_json(b/'primary-observation-contract.json','Main observation contract')
    proof=validate_capture(io_contract,header,capture_process(header,args.observer_source_dir,observation),args.observer_source_dir,observation,now)
    park.require(proof==park.read_json(b/'primary-observation-launch.json','Original launch')['process'],'Original live observer changed')
    original=park.read_json(b/'sno-platform-qualified.json','Original client version binding');original_path=Path(original['snapshot'])/'client-version.json'
    park.require(original_path.parent.parent==b and hashlib.sha256(original_path.read_bytes()).hexdigest()==original['snapshot_hashes']['client-version.json'],'Original client version evidence changed')
    expected=json.loads(original_path.read_bytes())['clientVersion']['gitCommit'];actual=park.json_command(['oc','version','--client','-o','json'])['clientVersion']['gitCommit'];park.require(actual==expected,'Native topology client version changed')
    before=get('infrastructure','cluster');park.require(all(before['status'][k]=='SingleReplica' for k in ('controlPlaneTopology','infrastructureTopology')),'Current topology is not pre-transition SingleReplica')
    command=oc+['adm','transition','topology','--control-plane=HighlyAvailable','--infrastructure=HighlyAvailable']
    environment=dict(os.environ,OC_ENABLE_CMD_TRANSITION_TOPOLOGY='true')
    preview=subprocess.run(command,env=environment,capture_output=True,text=True,timeout=65)
    after=get('infrastructure','cluster');validate_preview(before,after,preview.returncode)
    stamp=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    evidence={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'platform_receipt':name,'platform_receipt_sha256':hashlib.sha256((b/name).read_bytes()).hexdigest(),'nodes':nodes,'etcd':members,'original_volume':volume,'lvmcluster':cluster,'observer_process':proof,'client_git_commit':actual,'infrastructure_before':before,'preview':{'exit':preview.returncode,'stdout':preview.stdout,'stderr':preview.stderr},'command':command,'timing_verdict':'Not graded','confirmed':False}
    park.save_exclusive(b/('lvms-topology-preview-'+stamp+'.json'),evidence)
    if args.confirm:
        validate_native_eligibility(after)
        evidence.update(confirmed_utc=dt.datetime.now(dt.timezone.utc).isoformat())
        park.save_exclusive(b/'lvms-topology-confirmation-intent.json',evidence)
        try:
            result=subprocess.run(command+['--confirm'],env=environment,capture_output=True,text=True,timeout=65)
            evidence.update(confirmed=True,exit=result.returncode,stdout=result.stdout,stderr=result.stderr)
            if result.returncode==0:
                post=get('infrastructure','cluster');evidence['infrastructure_after_confirmation']=post
                try:
                    validate_requested_state(before,post);evidence['requested_state_observed']=True
                except ValueError as exc:
                    evidence.update(requested_state_observed=False,uncertain=True,post_write_problem=str(exc))
        except subprocess.TimeoutExpired:
            evidence.update(confirmed=True,exit=124,uncertain=True)
        evidence['finished_utc']=dt.datetime.now(dt.timezone.utc).isoformat()
        park.save_exclusive(b/'lvms-topology-confirmation-result.json',evidence)
        park.require(evidence['exit']==0 and evidence.get('requested_state_observed') is True,
                     'Confirmation uncertain/refused; inspect actual desired state, never replay')
    print(json.dumps({'confirmed':evidence['confirmed'],'timing_verdict':'Not graded','preview_exit':preview.returncode,'original_volume_identity_unchanged':True}))

if __name__=='__main__':main()
