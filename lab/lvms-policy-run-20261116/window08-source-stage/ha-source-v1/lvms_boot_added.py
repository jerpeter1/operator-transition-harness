#!/usr/bin/env python3
"""Create and boot exactly one retained LVMS join guest after the first marker.

No CSR approval, LVMS admission, topology change or automatic repair. An existing
boot intent always refuses replay; inspect actual state after any partial action.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

import lvms_park_setup as park
import lvms_platform_capture as platform
from lvms_observer_binding import capture_process, validate_capture
from check_lvms_io_observation import evaluate
from safe_storage import transform_retained_domain_xml


def connectivity_rules(node, gateway):
    park.require(node['hostname'] in ('master-1','master-2') and
                 node['ip'] == '192.168.112.' + str(80 + int(node['hostname'][-1])) and
                 gateway == '192.168.112.1', 'New-node connectivity scope differs')
    return ['rule priority="-5" family="ipv4" source address="'+node['ip']+'/32" destination address="192.168.112.1/32" port port="'+port+'" protocol="tcp" accept'
            for port in ('6443','22623')]


def validate_media(plan, index, receipt, marker_sha):
    node = plan['nodes'][index]
    park.require(receipt['run'] == plan['run'] and receipt['first_mutation_sha256'] == marker_sha,
                 'Join media does not bind the first mutation')
    rows = [v for v in receipt['outputs'] if v['hostname'] == node['hostname']]
    park.require(len(rows) == 1, 'Expected exactly one planned join ISO')
    row = rows[0]
    park.require(row['disk_serial'] == 'gobase-' + node['hostname'] + '-root' and
                 row['disk_bytes'] == 120 * 1024**3 and row['ip'] == node['ip'],
                 'Join media disk/IP binding differs')
    return row


def render_xml(original, binding, node, data_path):
    park.require(node['hostname'] in ('master-1','master-2') and
                 data_path == str(Path(node['disk_path']).parent / (node['hostname'] + '-lvms-data.qcow2')),
                 'Added data path is outside its exact node namespace')
    raw = transform_retained_domain_xml(original, guest_off=True, trusted_binding=binding,
        new_disk_path=node['disk_path'], new_nvram_path=node['nvram_path'],
        new_media_path=node['media_path'], new_serial_log_path=node['serial_log'])
    root = ET.fromstring(raw)
    disks = [d for d in root.findall('./devices/disk') if d.get('device') == 'disk']
    park.require(len(disks) == 1 and disks[0].find('target').get('dev') == 'sda',
                 'Join installer requires the single retained SCSI OS disk')
    serial = disks[0].find('serial')
    if serial is None:
        serial = ET.SubElement(disks[0], 'serial')
    serial.text = 'gobase-' + node['hostname'] + '-root'
    data = ET.SubElement(root.find('devices'), 'disk', {'type':'file','device':'disk'})
    ET.SubElement(data, 'driver', {'name':'qemu','type':'qcow2','cache':'none','discard':'unmap'})
    ET.SubElement(data, 'source', {'file':data_path})
    ET.SubElement(data, 'target', {'dev':'vdb','bus':'virtio'})
    ET.SubElement(data, 'serial').text = 'lvms-' + node['hostname'] + '-data'
    return ET.tostring(root, encoding='unicode')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--index', type=int, choices=(1,2), required=True)
    parser.add_argument('--platform-receipt', required=True)
    parser.add_argument('--media-receipt', required=True)
    parser.add_argument('--observer-source-dir', type=Path, required=True)
    parser.add_argument('--window',type=Path,required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args();os.umask(0o077)
    b=args.state_dir.resolve();p=park.validate_plan(b,park.read_json(b/'plan.json','Plan'));i=args.index;n=p['nodes'][i]
    intent_path=b/('added-master-'+str(i)+'-boot-intent.json')
    park.require(not os.path.lexists(intent_path), 'Boot intent exists; never replay')
    marker_raw=park.read_plain_bytes(b/'first-mutation.json','First mutation marker');marker=json.loads(marker_raw)
    plan_sha=hashlib.sha256((b/'plan.json').read_bytes()).hexdigest()
    park.require(marker['run']==p['run'] and marker['plan_sha256']==plan_sha,'First mutation marker plan differs')
    snapshot=park.read_json(b/'lvms-setup-parked-snapshot.json','Stopped setup snapshot')
    now=dt.datetime.now(dt.timezone.utc);timer=park.capture_timer(now,3600)
    window=park.read_json(args.window,'Fresh case window');started=dt.datetime.fromisoformat(window['started_utc']);deadline=dt.datetime.fromisoformat(window['deadline_utc'])
    park.require(args.window.resolve().is_relative_to(b) and started<=now<deadline<=started+dt.timedelta(minutes=225) and
                 deadline<dt.datetime.fromisoformat(timer['projected_wall_deadline_utc']), 'New-node connectivity window is invalid')
    park.require((deadline-now).total_seconds()>=1800,'New-node installation lacks safe parking reserve')
    rules=connectivity_rules(n,p['gateway'])
    permanent=park.command(['sudo','firewall-cmd','--permanent','--zone=libvirt','--list-rich-rules'])
    for rule in rules:
        park.require(subprocess.run(['sudo','firewall-cmd','--zone=libvirt','--query-rich-rule='+rule],capture_output=True).returncode==1,'New-node runtime rule already exists; inspect instead of extending')
    states={name:park.domain_state(name) for name in park.domain_names(p)}
    park.require(states=={name:('running' if name in [v['name'] for v in p['nodes'][:i]] else 'shut off') for name in park.domain_names(p)},'Only previous planned prefix may be running')
    for name in park.domain_names(p):
        park.autostart_disabled(name)
        if name not in [v['name'] for v in p['nodes'][:i]]:
            raw=park.command(['sudo','virsh','dumpxml',name,'--inactive'])
            park.require(hashlib.sha256(raw.encode()).hexdigest()==snapshot['inactive_domains'][name]['xml_sha256'],'An offline retained definition changed')
    receipt_name=park.safe_direct_filename(args.platform_receipt,'Platform receipt')
    q=park.read_json(b/receipt_name,'Fresh platform receipt')
    park.require(q['run']==p['run'] and q['plan_sha256']==plan_sha and q['snapshot_prerequisites_pass'] is True and q['failures']==[] and q['expected_nodes']==i,'Platform prefix did not qualify')
    park.require(0<=(now-dt.datetime.fromisoformat(q['observed_utc'])).total_seconds()<=300,'Platform prefix qualification is stale')
    captured=Path(q['snapshot']);park.require(captured.parent==b,'Platform capture escaped run')
    for name,digest in q['snapshot_hashes'].items():
        park.safe_direct_filename(name,'Platform evidence filename')
        park.require(hashlib.sha256((captured/name).read_bytes()).hexdigest()==digest,'Platform raw evidence changed')
    oc=['oc','--kubeconfig='+str(b/'install/auth/kubeconfig'),'--request-timeout=20s']
    nodes=park.json_command(oc+['get','nodes','-o','json'])['items']
    park.require({v['metadata']['name'] for v in nodes}=={v['hostname'] for v in p['nodes'][:i]},'Current registered prefix differs')
    for planned in p['nodes'][:i]:
        node=next(v for v in nodes if v['metadata']['name']==planned['hostname'])
        park.require(node['status']['nodeInfo']['systemUUID'].lower()==planned['uuid'].lower() and node['metadata']['labels'].get('operator-lab/lvms-data-admitted')==p['run'],'Existing node UUID/admission differs')
    etcd=[]
    for tail in (['member','list','-w','json'],['endpoint','health','--cluster','-w','json']):
        etcd.append(park.json_command(oc+['exec','-n','openshift-etcd','etcd-master-0','-c','etcd','--','etcdctl','--dial-timeout=5s','--command-timeout=8s']+tail))
    park.require(not platform.exact_etcd(etcd[0],etcd[1],p['nodes'][:i]),'Current exact voters/endpoints do not qualify')
    contract=park.read_json(b/'primary-observation-contract.json','Main observation contract')
    observation=b/'primary-observation.jsonl';raw=observation.read_bytes();park.require(raw.endswith(b'\n'),'Current observer capture is torn')
    header=json.loads(raw.splitlines()[0]);proof=validate_capture(contract,header,capture_process(header,args.observer_source_dir,observation),args.observer_source_dir,observation,now)
    park.require(proof==park.read_json(b/'primary-observation-launch.json','Original launch')['process'],'Original observer identity changed')
    archive_name=park.safe_direct_filename(marker['baseline_archive_filename'],'Baseline archive')
    park.require(evaluate(contract,raw,(b/archive_name).read_bytes(),baseline_slots=600)['assessment']=='Observed','Original first600 baseline no longer qualifies')
    media_name=park.safe_direct_filename(args.media_receipt,'Media receipt')
    media=validate_media(p,i,park.read_json(b/media_name,'Join media'),hashlib.sha256(marker_raw).hexdigest())
    media_path=Path(media['path']);park.require(media_path.is_relative_to(b/'join'),'Media source escaped owned join directory')
    park.require(park.hash_paths([str(media_path)])[str(media_path)]==media['sha256'],'Join ISO changed')
    data_path=p['pool_root']+'/master-'+str(i)+'-lvms-data.qcow2'
    paths=[n[k] for k in ('disk_path','nvram_path','media_path','serial_log')]+[data_path]
    park.require(n['media_path'] == p['pool_root'] + '/master-' + str(i) + '.iso' and
                 n['serial_log'] == p['pool_root'] + '/master-' + str(i) + '-serial0.log',
                 'New media/log paths escaped the exact owned namespace')
    probe = 'import json,os,sys;print(json.dumps({p:os.path.lexists(p) for p in json.loads(sys.argv[1])}))'
    absence = park.json_command(['sudo','python3','-c',probe,json.dumps(paths)])
    park.require(set(absence) == set(paths) and not any(absence.values()), 'New resource path exists or is a symlink')
    old=park.command(['sudo','virsh','dumpxml',n['name'],'--inactive'])
    binding=p['retained_bindings'][i]
    park.require(hashlib.sha256(old.strip().encode()).hexdigest()==hashlib.sha256((b/'prior-xml'/('master-'+str(i)+'.xml')).read_text().strip().encode()).hexdigest(),'Original retained XML differs')
    xml=render_xml(old,binding,n,data_path)
    import safe_storage
    pool=park.capture_volume_binding(b,p,safe_storage)
    mem={line.split(':')[0]:int(line.split()[1]) for line in Path('/proc/meminfo').read_text().splitlines() if len(line.split())>1 and line.split()[1].isdigit()}
    park.require(mem['MemAvailable']-n['memory_mib']*1024>=4608*1024,'Measured host headroom is insufficient')
    free=os.statvfs(p['pool_root']);park.require(free.f_bavail*free.f_frsize>=55*1024**3,'Owned pool lacks installation headroom')
    park.require(park.hash_paths([binding['old_nvram']])[binding['old_nvram']]==binding['old_nvram_sha256'],'Retained NVRAM changed')
    result={'at':now.isoformat(),'index':i,'run':p['run'],'media_sha256':media['sha256'],'plan_sha256':plan_sha,'first_mutation_sha256':hashlib.sha256(marker_raw).hexdigest(),'observer_process':proof,'new_paths':paths,'xml_sha256':hashlib.sha256(xml.encode()).hexdigest(),'pool':pool,'narrow_runtime_rules':rules,'connectivity_deadline_utc':deadline.isoformat(),'permanent_firewall_before':permanent,'applied':False}
    if not args.apply:
        print(json.dumps(result));return
    park.save_exclusive(intent_path,result)
    xml_path=b/('added-master-'+str(i)+'.xml')
    with xml_path.open('x') as f:f.write(xml);f.flush();os.fsync(f.fileno())
    for path,size in [(n['disk_path'],'120G'),(data_path,'10G')]:
        park.command(['sudo','qemu-img','create','-f','qcow2',path,size])
        park.command(['sudo','chown','qemu:qemu',path]);park.command(['sudo','chmod','0600',path])
    park.command(['sudo','install','-m','0600','-o','qemu','-g','qemu',binding['old_nvram'],n['nvram_path']])
    park.command(['sudo','install','-m','0640','-o','qemu','-g','qemu',str(media_path),n['media_path']],timeout=90)
    park.command(['sudo','restorecon',n['disk_path'],data_path,n['nvram_path'],n['media_path']])
    park.require(park.hash_paths([n['media_path']])[n['media_path']]==media['sha256'],'Installed media copy differs')
    park.command(['sudo','virsh','define',str(xml_path)])
    park.require(park.command(['sudo','virsh','domuuid',n['name']]).strip()==n['uuid'],'Defined guest UUID differs')
    park.autostart_disabled(n['name'])
    ttl=int((deadline-dt.datetime.now(dt.timezone.utc)).total_seconds())-60
    park.require(ttl>600,'New-node window expired before boot')
    for rule in rules:park.command(['sudo','firewall-cmd','--zone=libvirt','--add-rich-rule='+rule,'--timeout='+str(ttl)])
    park.require(park.command(['sudo','firewall-cmd','--permanent','--zone=libvirt','--list-rich-rules'])==permanent,'Permanent firewall changed')
    park.command(['sudo','virsh','start',n['name']])
    park.require(park.domain_state(n['name'])=='running','Guest startup uncertain')
    result.update(applied=True,booted_utc=dt.datetime.now(dt.timezone.utc).isoformat())
    park.save_exclusive(b/('added-master-'+str(i)+'-booted.json'),result)
    park.save_exclusive(b/('added-master-'+str(i)+'-disk-attached.json'),{'path':data_path,'serial':'lvms-master-'+str(i)+'-data','guest_uuid':n['uuid']})
    print(json.dumps(result))

if __name__=='__main__':main()
