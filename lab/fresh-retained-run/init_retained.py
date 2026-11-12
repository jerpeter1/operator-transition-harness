#!/usr/bin/env python3
"""Prepare fresh SNO inputs and read-only retained hardware/disk inventory.

Run on the hypervisor after storage mounting. Does not define/boot a guest,
create an added-node disk/NVRAM/media, or modify an old disk or network config.
"""
import copy
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

BASE = Path('/home/ec2-user/gitops-full-gobase-20261112')
OLD = Path('/home/ec2-user/gitops-fresh-gobase-20261111')
POOL = Path('/var/lib/libvirt/images/gitops-full-20261112')


def call(args):
    return subprocess.check_output(args, text=True, timeout=30).strip()


def require(value, message):
    if not value:
        raise ValueError(message)


def write(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream:
        stream.write(value)
        stream.flush()
        os.fsync(stream.fileno())
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def main():
    os.umask(0o077)
    require(not (BASE / 'plan.json').exists(), 'Plan already exists; inspect existing preparation')
    storage = json.loads((BASE / 'storage-mounted.json').read_text())
    require(storage['mounted_and_verified'] is True and storage['pool'] == str(POOL), 'Storage preparation missing')
    mounts = json.loads(call(['findmnt', '--json', '--mountpoint', str(POOL), '--output', 'TARGET,UUID']))['filesystems']
    require(len(mounts) == 1 and mounts[0]['uuid'] == storage['filesystem_uuid'], 'Storage mount identity changed')
    require(storage['pool_available_gib'] > 180, 'Insufficient initial pool capacity for fresh fixture plus reserve')
    require(call(['systemctl', 'is-active', 'lab-autostop.timer']) == 'active', 'Auto-stop safeguard missing')
    old = json.loads((OLD / 'plan.json').read_text())
    require(old['cluster'] == 'gobase' and old['gateway'] == '192.168.112.1', 'Retained address binding changed')
    require(len(old['nodes']) == 3 and all(n['name'] == 'gobase_master_' + str(i) and
            n['hostname'] == 'master-' + str(i) and n['ip'] == '192.168.112.' + str(80 + i)
            for i, n in enumerate(old['nodes'])), 'Retained node order/name/address bindings changed')
    for name in ['ostest_master_0', 'ostest_master_1', 'ostest_master_2'] + [n['name'] for n in old['nodes']]:
        require(call(['sudo', 'virsh', 'domstate', name]) == 'shut off', 'Retained guests must all be off')
    preserved = BASE / 'preserved'
    preserved.mkdir(mode=0o700)
    plan = copy.deepcopy(old)
    plan.update(host_artifacts=str(BASE), host_install_dir=str(BASE / 'install'),
                old_domains_retained_offline=['ostest_master_0', 'ostest_master_1', 'ostest_master_2'],
                fixture_model='Fresh OS installations on exact retained virtual hardware',
                pool_root=str(POOL), pool_filesystem_uuid=storage['filesystem_uuid'],
                run='gitops-full-20261112', retained_bindings=[])
    for i, node in enumerate(plan['nodes']):
        original = old['nodes'][i]
        xml = call(['sudo', 'virsh', 'dumpxml', node['name'], '--inactive'])
        tree = ET.fromstring(xml)
        require(tree.findtext('name') == node['name'] and tree.findtext('uuid') == node['uuid'], 'Retained guest identity mismatch')
        require(int(tree.findtext('memory')) == node['memory_mib'] * 1024 and
                int(tree.findtext('vcpu')) == node['vcpus'], 'Retained hardware profile mismatch')
        interfaces = tree.findall('./devices/interface')
        require(len(interfaces) == 1 and interfaces[0].find('mac').get('address') == node['mac'] and
                interfaces[0].find('source').get('bridge') == old['bridge'], 'Retained NIC binding mismatch')
        disks = [d for d in tree.findall('./devices/disk') if d.get('device') == 'disk' and d.find('readonly') is None]
        require(len(disks) == 1 and disks[0].find('source').get('file') == original['disk_path'] and
                tree.findtext('os/nvram') == original['nvram_path'], 'Retained storage binding mismatch')
        media = tree.findall("./devices/disk[@device='cdrom']")
        require(len(media) == 1 and media[0].find('readonly') is not None, 'Unexpected retained install media')
        old_media = media[0].find('source').get('file')
        require(old_media.startswith('/var/lib/libvirt/images/gobase-20261111/'), 'Retained media path outside prior owned fixture')
        logs = tree.findall('./devices/serial/log') + tree.findall('./devices/console/log')
        require(logs and all(log.get('file') == original['serial_log'] for log in logs), 'Retained serial log mismatch')
        serial = disks[0].findtext('serial')
        if i:
            require(serial == 'gobase-' + node['hostname'] + '-root', 'Added guest disk serial mismatch')
        require('disable' in call(['sudo', 'virsh', 'dominfo', node['name']]).split('Autostart:')[1].splitlines()[0],
                'Retained guest autostart must remain disabled')
        name = node['hostname']
        write(preserved / (name + '.xml'), xml + '\n')
        identity = {'name': node['name'], 'uuid': node['uuid'], 'memory': tree.findtext('memory'),
                    'memory_attributes': tree.find('memory').attrib, 'vcpu': tree.findtext('vcpu'),
                    'vcpu_attributes': tree.find('vcpu').attrib,
                    'interfaces': [ET.tostring(n, encoding='unicode') for n in interfaces]}
        info = json.loads(call(['sudo', 'qemu-img', 'info', '--output=json', original['disk_path']]))
        require(info['format'] == 'qcow2' and info['virtual-size'] == 120 * 1024**3, 'Retained disk geometry mismatch')
        binding = {'identity': identity, 'old_root_disk': original['disk_path'],
                   'old_nvram': original['nvram_path'], 'old_media': old_media,
                   'old_serial_log': original['serial_log'], 'guest_disk_serial': serial,
                   'new_pool_root': str(POOL), 'xml_sha256': hashlib.sha256(xml.encode()).hexdigest(),
                   'old_disk_actual_size': info.get('actual-size'),
                   'old_nvram_sha256': call(['sudo', 'sha256sum', original['nvram_path']]).split()[0]}
        plan['retained_bindings'].append(binding)
        node.update(disk_path=str(POOL / (name + '.qcow2')), nvram_path=str(POOL / (name + '-VARS.fd')),
                    serial_log=str(POOL / (name + '-serial0.log')), media_path=str(POOL / (name + '.iso')))
        for key in ['disk_path', 'nvram_path', 'serial_log', 'media_path']:
            require(subprocess.run(['sudo', 'test', '-e', node[key]]).returncode == 1, 'New resource collision')
    install = BASE / 'install'
    install.mkdir(mode=0o700)
    config = json.loads((OLD / 'source-inputs/install-config.yaml').read_text())
    agent = json.loads((OLD / 'source-inputs/agent-config.yaml').read_text())
    require(config['metadata']['name'] == 'gobase' and config['controlPlane']['replicas'] == 1 and
            config['compute'][0]['replicas'] == 0 and config['featureSet'] == 'DevPreviewNoUpgrade',
            'Pinned SNO configuration changed')
    require(json.loads(config['pullSecret'])['auths'] and config['sshKey'].startswith(('ssh-rsa ', 'ssh-ed25519 ')),
            'Existing registry/private access configuration missing')
    require(len(agent['hosts']) == 1 and agent['hosts'][0]['hostname'] == 'master-0' and
            agent['hosts'][0]['interfaces'][0]['macAddress'] == plan['nodes'][0]['mac'], 'Initial Agent identity mismatch')
    for name, obj in [('install-config.yaml', config), ('agent-config.yaml', agent)]:
        write(install / name, json.dumps(obj, indent=2) + '\n')
    write(BASE / 'plan.json', json.dumps(plan, indent=2) + '\n')
    print(json.dumps({'prepared': True, 'observed_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
                      'plan': plan, 'prior_disk_contents_unchanged': True, 'guest_definitions_changed': False,
                      'guests_booted': False, 'addition_resources_created': False}))


if __name__ == '__main__':
    main()
