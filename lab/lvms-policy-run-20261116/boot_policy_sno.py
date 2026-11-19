#!/usr/bin/env python3
"""Fresh OS boot on the exact retained SNO hardware; additions stay untouched."""
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess

from safe_storage import transform_retained_domain_xml, validate_owned_formatted_ebs_device

BASE = Path('/home/ec2-user/lvms-full-20261116-policy1')
POOL = Path('/var/lib/libvirt/images/lvms-full-20261116-policy1')


def require(value, message):
    if not value:
        raise ValueError(message)


def call(args, timeout=30):
    return subprocess.check_output(args, text=True, timeout=timeout).strip()


def write_new(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def verify_pool():
    binding = json.loads((BASE / 'volume-binding.json').read_text())
    mounted = json.loads((BASE / 'storage-mounted.json').read_text())
    rows = json.loads(call(['sudo', 'lsblk', '--json', '--bytes', '--output',
                           'NAME,PATH,TYPE,SIZE,SERIAL,FSTYPE,UUID,MOUNTPOINTS,PKNAME']))
    device = validate_owned_formatted_ebs_device(binding['volume_id'], rows, binding['root_volume_id'],
                 recorded_fs_uuid=mounted['filesystem_uuid'], expected_pool_mountpoint=str(POOL))
    require(device['mountpoints'].count(str(POOL)) == 1, 'Owned volume is not mounted at the pool')
    mount = json.loads(call(['findmnt', '--json', '--mountpoint', str(POOL), '--output', 'SOURCE,UUID']))['filesystems']
    require(len(mount) == 1 and mount[0]['uuid'] == mounted['filesystem_uuid'] and
            os.path.realpath(mount[0]['source']) == os.path.realpath(device['path']), 'Pool source mismatch')
    free = int(call(['sudo', 'python3', '-c',
                    'import os,sys;s=os.statvfs(sys.argv[1]);print(s.f_bavail*s.f_frsize)', str(POOL)]))
    require(free > 180 * 1024**3, 'Insufficient fresh pool capacity before SNO provisioning')


def main():
    os.umask(0o077)
    require(not (BASE / 'boot-sno-intent.json').exists(), 'SNO provisioning was already attempted; inspect actual state')
    require(json.loads((BASE / 'build-result.json').read_text())['exit'] == 0, 'Agent image build did not finish successfully')
    plan = json.loads((BASE / 'plan.json').read_text())
    node = plan['nodes'][0]
    require(node['name'] == 'gobase_master_0' and node['hostname'] == 'master-0' and
            node['ip'] == '192.168.112.80', 'Initial SNO identity/order mismatch')
    for name in ['ostest_master_0', 'ostest_master_1', 'ostest_master_2'] + [n['name'] for n in plan['nodes']]:
        require(call(['sudo', 'virsh', 'domstate', name]) == 'shut off', 'Retained guest must remain off')
    require(call(['systemctl', 'is-active', 'lab-autostop.timer']) == 'active', 'Timer missing')
    require(call(['systemctl', 'is-active', 'gobase-proxy.service']) == 'active', 'Existing proxy not ready')
    require(call(['sudo', 'virsh', 'net-info', 'gobasebm']).split('Active:')[1].splitlines()[0].strip() == 'yes',
            'Existing network not active')
    verify_pool()
    memory = {line.split(':')[0]: int(line.split()[1]) for line in Path('/proc/meminfo').read_text().splitlines()
              if len(line.split()) > 1 and line.split()[1].isdigit()}
    require(memory['MemAvailable'] / 1024 > node['memory_mib'] + 6144, 'Insufficient initial memory headroom')
    require(os.statvfs('/').f_bavail * os.statvfs('/').f_frsize > 60 * 1024**3, 'Root free space below preparation floor')
    current_xml = call(['sudo', 'virsh', 'dumpxml', node['name'], '--inactive'])
    binding = plan['retained_bindings'][0]
    require(hashlib.sha256(current_xml.encode()).hexdigest() == binding['xml_sha256'], 'Retained SNO definition changed')
    staged = transform_retained_domain_xml(current_xml, guest_off=True, trusted_binding=binding,
                    new_disk_path=node['disk_path'], new_nvram_path=node['nvram_path'],
                    new_media_path=node['media_path'], new_serial_log_path=node['serial_log'])
    from lvms_setup_reboot_gate import set_gate
    staged = set_gate(staged, node['uuid'], True)
    xml = BASE / 'master-0.xml'
    with xml.open('x') as stream:
        os.chmod(xml, 0o600)
        stream.write(staged)
        stream.flush()
        os.fsync(stream.fileno())
    subprocess.run(['virt-xml-validate', str(xml), 'domain'], capture_output=True, text=True, check=True, timeout=20)
    for key in ['disk_path', 'nvram_path', 'serial_log', 'media_path']:
        require(subprocess.run(['sudo', 'test', '-e', node[key]]).returncode == 1, 'Fresh SNO path collision')
    source = BASE / 'install/agent.x86_64.iso'
    digest = call(['sha256sum', str(source)], 60).split()[0]
    write_new(BASE / 'boot-sno-intent.json', {'started_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
               'retained_uuid': node['uuid'], 'xml_sha256': hashlib.sha256(staged.encode()).hexdigest(),
               'iso_sha256': digest, 'scope': 'Initial fresh SNO setup only; no added-node changes'})
    call(['sudo', 'install', '-m', '0640', '-o', 'qemu', '-g', 'qemu', str(source), node['media_path']], 60)
    require(call(['sudo', 'sha256sum', node['media_path']], 60).split()[0] == digest, 'Media copy mismatch')
    # Reserve only the new path exclusively before qemu-img writes its empty inode.
    call(['sudo', 'python3', '-c',
          'import os,sys;fd=os.open(sys.argv[1],os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.close(fd)', node['disk_path']])
    call(['sudo', 'qemu-img', 'create', '-f', 'qcow2', node['disk_path'], '120G'])
    call(['sudo', 'chown', 'qemu:qemu', node['disk_path']])
    call(['sudo', 'chmod', '0600', node['disk_path']])
    call(['sudo', 'restorecon', node['media_path'], node['disk_path']])
    info = json.loads(call(['sudo', 'qemu-img', 'info', '--output=json', node['disk_path']]))
    require(info['virtual-size'] == 120 * 1024**3 and not info.get('backing-filename'), 'Fresh disk must have no backing file')
    call(['sudo', 'virsh', 'define', str(xml)])
    require(call(['sudo', 'virsh', 'domuuid', node['name']]) == node['uuid'], 'Retained UUID changed')
    require('disable' in call(['sudo', 'virsh', 'dominfo', node['name']]).split('Autostart:')[1].splitlines()[0], 'Autostart changed')
    call(['sudo', 'virsh', 'start', node['name']])
    require(call(['sudo', 'virsh', 'domstate', node['name']]) == 'running', 'SNO boot not established')
    for i, other in enumerate(plan['nodes'][1:], 1):
        require(call(['sudo', 'virsh', 'domstate', other['name']]) == 'shut off', 'Added guest must remain off')
        current = call(['sudo', 'virsh', 'dumpxml', other['name'], '--inactive'])
        require(hashlib.sha256(current.encode()).hexdigest() == plan['retained_bindings'][i]['xml_sha256'],
                'Added guest definition changed during initial setup')
    for old in plan['retained_bindings']:
        require(call(['sudo', 'sha256sum', old['old_nvram']]).split()[0] == old['old_nvram_sha256'],
                'Retained NVRAM changed')
        require(subprocess.run(['sudo', 'test', '-f', old['old_root_disk']]).returncode == 0,
                'Retained OS disk no longer present')
    result = {'booted_utc': dt.datetime.now(dt.timezone.utc).isoformat(), 'new_sno_running': True,
              'domain_uuid_bound': True, 'iso_sha256': digest, 'disk_virtual_gib': 120,
              'fresh_os_on_retained_hardware': True, 'old_disks_untouched': True,
              'added_guest_definitions_unchanged': True, 'native_autostop_active': True,
              'guest_autostart': False}
    write_new(BASE / 'boot-sno.json', result)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
