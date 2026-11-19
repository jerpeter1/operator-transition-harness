#!/usr/bin/env python3
"""Admit one added Node only after fresh independent blank-disk qualification.

Default previews the guarded label patch. --apply rechecks host backing, actual
whole blank guest disk and approved policy over existing pinned SSH immediately
before a UID/resourceVersion/all-labels tested patch. Never changes LVMCluster.
"""
import argparse
import base64
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import xml.etree.ElementTree as ET

import lvms_park_setup as park
from lvms_device_inventory import compose
from check_lvms_devices import evaluate
from lvms_node_admission import render
from render_lvms_fixture import render as fixture

POLICY_SHA = 'ff6c1d618a2f5cef9b5e3b41ebff031391e8ded762f4631ca313c659d537234f'
OPERATOR = 'registry.redhat.io/lvms4/lvms-rhel9-operator@sha256:0207bd072068344d11ef68de053022d2c9e797b2dc74eedf8409adfc01757d39'


def validate_cluster(plan, cluster):
    expected=fixture(plan['run'],[n['hostname'] for n in plan['nodes']],
        ['/dev/disk/by-id/virtio-lvms-master-'+str(i)+'-data' for i in range(3)],600,'source')['items'][1]
    park.require(cluster['metadata']['uid']=='61321bd3-0fb3-430b-acb6-f814f5be8189', 'Original singleton UID changed')
    classes=cluster['spec']['storage']['deviceClasses'];wanted=expected['spec']['storage']['deviceClasses']
    park.require(len(classes)==len(wanted)==1,'Original singleton class count changed')
    actual=classes[0];wanted=wanted[0]
    # The API's bool `default,omitempty` serializes false as an absent field.
    # Only that documented zero value is equivalent; null/true/other types fail.
    park.require(actual.get('default', False) is False, 'Original singleton default class changed')
    for key in ('name','fstype','nodeSelector'):
        park.require(actual.get(key)==wanted[key], 'Original singleton safety field changed: '+key)
    park.require(all(actual.get('thinPoolConfig',{}).get(k)==v for k,v in wanted['thinPoolConfig'].items()),
                 'Original singleton thin pool configuration changed')
    selector=actual['deviceSelector']
    park.require(selector.get('optionalPaths')==wanted['deviceSelector']['optionalPaths'] and
                 selector.get('forceWipeDevicesAndDestroyAllData') is False and
                 not selector.get('paths') and not selector.get('excludePaths'), 'Original singleton disk scope changed')


def recheck_host_map(node, candidate, serial):
    metadata=park.stat_paths([candidate['path']])[0]
    park.require(metadata['regular_file'] and not metadata['symlink'] and
                 metadata['inode']==candidate['inode'] and metadata['device']==candidate['device'] and
                 metadata['realpath']==candidate['realpath'], 'Current host backing changed')
    for flags in ([],['--inactive']):
        xml=ET.fromstring(park.command(['sudo','virsh','dumpxml',node['name']]+flags))
        disks=[d for d in xml.findall('./devices/disk') if d.get('device')=='disk']
        park.require(xml.findtext('uuid')==node['uuid'] and len(disks)==2 and
            {d.find('source').get('file') for d in disks}=={node['disk_path'],candidate['path']},
            'Current domain disk map differs')
        data=next(d for d in disks if d.find('source').get('file')==candidate['path'])
        park.require(data.findtext('serial')==serial and data.find('readonly') is None,
                     'Current data attachment differs')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir',type=Path,required=True)
    parser.add_argument('--index',type=int,choices=(1,2),required=True)
    parser.add_argument('--device-receipt',required=True)
    parser.add_argument('--apply',action='store_true')
    args=parser.parse_args();os.umask(0o077)
    b=args.state_dir.resolve();p=park.validate_plan(b,park.read_json(b/'plan.json','Plan'));i=args.index;n=p['nodes'][i]
    park.require((b/'first-mutation.json').is_file(),'First mutation marker is required')
    intent=b/('added-master-'+str(i)+'-admission-intent.json')
    park.require(not os.path.lexists(intent),'Admission intent exists; inspect instead of replaying')
    name=park.safe_direct_filename(args.device_receipt,'Device qualification receipt')
    record=park.read_json(b/name,'Device qualification');now=dt.datetime.now(dt.timezone.utc)
    guest=record['guest'];host=record['host'];attachment=park.read_json(b/('added-master-'+str(i)+'-disk-attached.json'),'Owned data attachment')
    inventory=compose(p,i,attachment,guest,host,now)
    park.require(evaluate(inventory,now,300,'addition')['assessment']=='Eligible snapshot','Fresh independent disk qualification failed')
    park.capture_timer(now,1800)
    oc=['oc','--kubeconfig='+str(b/'install/auth/kubeconfig'),'--request-timeout=20s']
    def get(kind,name=None,namespace=None):
        return park.json_command(oc+['get',kind]+([name] if name else [])+(['-n',namespace] if namespace else [])+['-o','json'])
    node=get('node',n['hostname'])
    captured=next(v for v in host['registered_nodes'] if v['metadata']['name']==n['hostname'])
    park.require(node['metadata']['uid']==captured['metadata']['uid'] and node['status']['nodeInfo']['bootID']==guest['identity']['boot_id'] and
                 node['status']['nodeInfo']['systemUUID'].lower()==n['uuid'].lower(),'Current Node UUID/UID/boot differs')
    cluster=get('lvmcluster','operator-lab','openshift-lvm-storage');validate_cluster(p,cluster)
    csv=get('csv','lvms-operator.v5.0.0','openshift-lvm-storage')
    park.require(csv['status']['phase']=='Succeeded' and csv['metadata']['annotations']['containerImage']==OPERATOR,
                 'Pinned operator CSV status or image differs')
    for domain,state in host['domain_states'].items():park.require(park.domain_state(domain)==state,'Guest activity prefix changed')
    candidate=host['candidate'];recheck_host_map(n,candidate,attachment['serial'])
    source=Path(__file__).with_name('collect_lvms_guest_disk.py').read_bytes()
    park.require(hashlib.sha256(source).hexdigest()==host['source_sha256']['collect_lvms_guest_disk.py'],'Guest collector source changed')
    code="import base64,json,hashlib,pathlib;scope={'__name__':'live_blank'};exec(base64.b64decode("+repr(base64.b64encode(source).decode())+"),scope);result=scope['collect'](by_id="+repr(guest['device']['by_id_path'])+",expected_serial="+repr(attachment['serial'])+",expected_hostname="+repr(n['hostname'])+",expected_guest_uuid="+repr(n['uuid'])+");print(json.dumps({'capture':result,'policy_sha256':hashlib.sha256(pathlib.Path('/etc/containers/policy.json').read_bytes()).hexdigest()}))"
    ssh=['ssh','-F','/dev/null','-i','/home/ec2-user/.ssh/id_rsa','-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','HostKeyAlgorithms=ssh-ed25519','-o','UserKnownHostsFile='+str(b/('known_hosts.master-'+str(i))),'-o','HostKeyAlias='+p['run']+'-master-'+str(i),'-o','ConnectTimeout=10','core@'+n['ip']]
    command=['sudo','python3','-c','import base64;exec(base64.b64decode('+repr(base64.b64encode(code.encode()).decode())+'))']
    live=json.loads(park.command(ssh+[shlex.join(command)],timeout=120))
    park.require(live['policy_sha256']==POLICY_SHA and live['capture']['assessment']=='Eligible snapshot' and
                 live['capture']['identity']['boot_id']==guest['identity']['boot_id'] and
                 live['capture']['device']['resolved_path']==guest['device']['resolved_path'],'Actual blank disk or approved image policy differs')
    after=get('node',n['hostname']);park.require(after['metadata']['uid']==node['metadata']['uid'] and after['status']['nodeInfo']==node['status']['nodeInfo'],'Node changed during final blankness check')
    node=after;preview=render(node,p['run'],n['hostname'])
    patch=oc+['patch','node',n['hostname'],'--type=json','-p',json.dumps(preview['patch']),'-o','json']
    dry=park.json_command(patch+['--dry-run=server']);park.require(dry['metadata']['uid']==node['metadata']['uid'],'Admission preview identity differs')
    proof={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'index':i,'device_receipt_filename':name,'device_receipt_sha256':hashlib.sha256((b/name).read_bytes()).hexdigest(),'live_blank_and_policy':live,'node':node,'preview':preview,'singleton_uid':cluster['metadata']['uid'],'applied':False}
    if args.apply:
        validate_cluster(p,get('lvmcluster','operator-lab','openshift-lvm-storage'))
        recheck_host_map(n,candidate,attachment['serial'])
        park.save_exclusive(intent,proof)
        result=park.json_command(patch)
        park.require(result['metadata']['uid']==node['metadata']['uid'] and result['metadata']['labels']['operator-lab/lvms-data-admitted']==p['run'],'Admission result uncertain')
        proof.update(applied=True,result=result)
        park.save_exclusive(b/('added-master-'+str(i)+'-admitted.json'),proof)
    print(json.dumps({'index':i,'applied':proof['applied'],'node_uid':node['metadata']['uid'],'approved_policy_verified':True,'fresh_blank_disk_verified':True}))

if __name__=='__main__':main()
