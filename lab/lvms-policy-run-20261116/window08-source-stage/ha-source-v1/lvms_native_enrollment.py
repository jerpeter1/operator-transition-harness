#!/usr/bin/env python3
"""Review one current native LVMS join CSR through public serial-bound SSH.

Reuses the existing strict CSR subject/signature/journal and issued-client checks.
Only the private run path and SSH alias change. Default is read-only; --approve
writes one UID/resourceVersion protected approval after an exclusive intent.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

import lvms_park_setup as park

OLD_HOST = '/home/ec2-user/gitops-fresh-gobase-20261111'


class HostRuntime:
    def __init__(self, base, evidence):
        self.base = base
        self.HERE = evidence

    def host_python(self, source, timeout=60):
        # The reused validator's two host scripts contain one historical fixture
        # root. No options, rule, subject, trust or approval logic is replaced.
        source = source.replace(OLD_HOST, str(self.base))
        result = subprocess.run([sys.executable,'-'],input=source,capture_output=True,text=True,timeout=timeout)
        stamp=uuid.uuid4().hex
        park.save_exclusive(self.HERE/('command-'+stamp+'.json'),{'exit':result.returncode,'stdout':result.stdout,'stderr':result.stderr,'source_sha256':hashlib.sha256(source.encode()).hexdigest()})
        park.require(result.returncode==0,'Current native enrollment observation/write failed; inspect private evidence')
        return json.loads(result.stdout)

    def api(self, commands):
        captures={}
        for name,args in commands.items():
            result=subprocess.run(['oc','--kubeconfig='+str(self.base/'install/auth/kubeconfig'),'--request-timeout=20s']+args,capture_output=True,text=True,timeout=30)
            captures[name]={'exit':result.returncode,'stdout':result.stdout,'stderr':result.stderr}
        park.save_exclusive(self.HERE/('api-'+uuid.uuid4().hex+'.json'),captures)
        return {'captures':captures}


def original_cluster_id(base, plan, strict):
    receipt=park.read_json(base/'sno-platform-qualified.json','Original qualified SNO')
    park.require(receipt['run']==plan['run'] and receipt['snapshot_prerequisites_pass'] is True,'Original SNO qualification missing')
    capture=Path(receipt['snapshot'])/'clusterversion.json'
    park.require(capture.parent.parent==base and hashlib.sha256(capture.read_bytes()).hexdigest()==receipt['snapshot_hashes']['clusterversion.json'],'Original cluster identity capture changed')
    return strict.cluster_id_from_snapshot(json.loads(capture.read_bytes()))


def bind_identity(base, plan, index, binder, evidence):
    node=plan['nodes'][index];alias=plan['run']+'-'+node['hostname']
    park.require(park.domain_state(node['name'])=='running' and park.command(['sudo','virsh','domuuid',node['name']]).strip()==node['uuid'],'Current join guest UUID differs')
    raw=park.command(['sudo','virsh','dumpxml',node['name']])
    import xml.etree.ElementTree as ET
    root=ET.fromstring(raw)
    logs=[v.get('file') for v in root.findall('./devices/serial/log')]+[v.get('path') for v in root.findall('./devices/serial/source') if v.get('path')]
    park.require(node['serial_log'] in logs and node['serial_log']==plan['pool_root']+'/'+node['hostname']+'-serial0.log','Current domain serial source differs')
    text=park.command(['sudo','cat','--',node['serial_log']])
    alias,block,count=binder.bind(text,node['uuid'],alias)
    park.require(block['hostname']==node['hostname'],'Trusted public serial hostname differs')
    trust=base/('known_hosts.'+node['hostname'])
    status=binder._write_or_match(trust,binder._known_hosts_content(alias,block))
    binding={'status':status,'alias':alias,'domain_uuid':block['domain_uuid'],'boot_id':block['boot_id'],'hostname':block['hostname'],'complete_blocks_seen':count,
             'keys':[{'algorithm':key['algorithm'],'fingerprint':key['fingerprint']} for _,key in sorted(block['keys'].items())]}
    ssh=['ssh','-F','/dev/null','-i','/home/ec2-user/.ssh/id_rsa','-o','IdentitiesOnly=yes','-o','BatchMode=yes','-o','StrictHostKeyChecking=yes','-o','HostKeyAlgorithms=ssh-ed25519','-o','UserKnownHostsFile='+str(trust),'-o','HostKeyAlias='+alias,'-o','ConnectTimeout=10','core@'+node['ip'],'sudo python3 -']
    source="import json,pathlib,socket;print(json.dumps({'hostname':socket.gethostname(),'uuid':pathlib.Path('/sys/class/dmi/id/product_uuid').read_text().strip(),'boot_id':pathlib.Path('/proc/sys/kernel/random/boot_id').read_text().strip()}))"
    result=subprocess.run(ssh,input=source,capture_output=True,text=True,timeout=30)
    park.require(result.returncode==0,'Strict serial-bound SSH identity failed')
    fields=json.loads(result.stdout)
    park.require(fields['hostname']==node['hostname'] and fields['uuid'].lower()==node['uuid'].lower() and fields['boot_id']==binding['boot_id'],'Current identity differs from trusted serial boot')
    identity={'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat(),'public_key_binding':binding,'strict_ssh_exit':0,'guest_identity':'\n'.join(k+'='+fields[k] for k in ('hostname','uuid','boot_id'))+'\n','private_key_exported':False,'ssh_policy_weakened':False}
    park.save_exclusive(evidence/('node-'+str(index)+'-ssh-identity.json'),identity)
    return identity


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir',type=Path,required=True)
    parser.add_argument('--index',type=int,choices=(1,2),required=True)
    parser.add_argument('--signer',choices=('client','serving'),required=True)
    parser.add_argument('--client-csr-name');parser.add_argument('--client-csr-uid')
    parser.add_argument('--approve',action='store_true');args=parser.parse_args();os.umask(0o077)
    base=args.state_dir.resolve();plan=park.validate_plan(base,park.read_json(base/'plan.json','Plan'))
    park.require((base/'first-mutation.json').is_file() and (base/('added-master-'+str(args.index)+'-booted.json')).is_file(),'Current marker-bound node boot required')
    park.capture_timer(dt.datetime.now(dt.timezone.utc),900)
    source_dir=Path(__file__).resolve().parent
    native=park.load_local_module(source_dir/'approve-native-node-csr.py','lvms_strict_native')
    binder=park.load_local_module(source_dir/'bind-serial-ssh-hostkeys.py','lvms_serial_public')
    cluster_id=original_cluster_id(base,plan,native._strict);plan=dict(plan,clusterID=cluster_id)
    node='master-'+str(args.index);_,rule=native.plan_node(plan,node);rule['hostKeyAlias']=plan['run']+'-'+node
    evidence=base/('native-csr-'+node+'-'+args.signer+'-'+uuid.uuid4().hex);evidence.mkdir(mode=0o700)
    runtime=HostRuntime(base,evidence)
    identity=bind_identity(base,plan,args.index,binder,evidence)
    proof=native.observe_guest(runtime,node,args.index,rule,args.signer)
    journal=native.verify_provenance(node,rule,proof,args.signer)
    observed,csrs=native.fetch_live(runtime);park.require(observed==cluster_id,'Current cluster ID differs')
    csr=native.snapshot_csr({'items':csrs},journal['name']);client_identity=None
    if args.signer=='serving':
        park.require(args.client_csr_name and args.client_csr_uid,'Serving review requires the prior issued client CSR identity')
        node_obj,ca=native.fetch_serving_context(runtime,node)
        rule['servingSans']=native.derive_serving_sans(node_obj,node,rule,proof['guest_addresses'])
        prior=native.snapshot_csr({'items':csrs},args.client_csr_name)
        client_identity=native.confirm_issued_client_identity(prior,node,args.client_csr_name,args.client_csr_uid,ca,proof['guest_client_chain_sha256'])
    item=native.verify_csr(csr,node,rule,journal,args.signer,dt.datetime.now(dt.timezone.utc))
    park.save_exclusive(evidence/'review.json',{'item':item,'rule':rule,'evidence':proof,'client_identity':client_identity,'source_sha256':{n:hashlib.sha256((source_dir/n).read_bytes()).hexdigest() for n in ('approve-native-node-csr.py','approve-node-csrs.py','bind-serial-ssh-hostkeys.py')}})
    if args.approve:
        # Binding to CSR UID makes the intent unique across repeated observations.
        park.save_exclusive(base/('lvms-csr-approval-'+item['uid']+'-intent.json'),{'at':dt.datetime.now(dt.timezone.utc).isoformat(),'cluster_id':cluster_id,'item':item,'review_dir':str(evidence)})
        native.approve_live(runtime,item,cluster_id,node,args.index,rule,args.signer,proof,args.client_csr_name,args.client_csr_uid)
    result={'at':dt.datetime.now(dt.timezone.utc).isoformat(),'approved':args.approve,'name':item['name'],'uid':item['uid'],'node':node,'signer':args.signer,'review_dir':str(evidence)}
    park.save_exclusive(evidence/'result.json',result);print(json.dumps(result))

if __name__=='__main__':main()
