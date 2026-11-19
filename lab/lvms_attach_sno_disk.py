#!/usr/bin/env python3
"""Attach one new isolated SNO LVMS fixture disk after installation qualifies.

Default is preview. --apply can create only the new run-owned 10-GiB qcow2 disk
and attach it to the initial guest. No old disk, partition or signature is edited.
This setup-only helper deliberately cannot provision either added node.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import xml.etree.ElementTree as ET

from safe_storage import validate_owned_formatted_ebs_device


def require(condition, message):
    if not condition:
        raise ValueError(message)


def disk_xml(node, pool):
    require(node['hostname'] == 'master-0' and node['name'] == 'gobase_master_0',
            'This helper is only for the initial SNO')
    path = str(Path(pool) / 'master-0-lvms-data.qcow2')
    require(path != node['disk_path'] and Path(node['disk_path']).parent == Path(pool),
            'Data/root pool or path mismatch')
    disk = ET.Element('disk', {'type': 'file', 'device': 'disk'})
    ET.SubElement(disk, 'driver', {'name': 'qemu', 'type': 'qcow2', 'cache': 'none', 'io': 'native'})
    ET.SubElement(disk, 'source', {'file': path})
    ET.SubElement(disk, 'target', {'dev': 'vdb', 'bus': 'virtio'})
    ET.SubElement(disk, 'serial').text = 'lvms-master-0-data'
    return path, ET.tostring(disk, encoding='unicode')


def validate_initial_domain(node, xml):
    root = ET.fromstring(xml)
    require(root.tag == 'domain' and root.get('type') == 'kvm', 'Expected retained KVM domain')
    require(root.findtext('name') == node['name'] and root.findtext('uuid') == node['uuid'],
            'Initial guest identity mismatch')
    require(root.findtext('os/nvram') == node['nvram_path'], 'Unexpected NVRAM')
    require(not root.findall('.//hostdev'), 'Unexpected host device')
    disks = [d for d in root.findall('./devices/disk') if d.get('device') == 'disk']
    require(len(disks) == 1 and disks[0].get('type') == 'file' and
            disks[0].find('source').get('file') == node['disk_path'] and
            disks[0].find('readonly') is None,
            'Initial domain must have only its bound fresh OS disk')
    require(not any(d.find('target') is not None and d.find('target').get('dev') == 'vdb'
                    for d in root.findall('./devices/disk')), 'Target disk slot occupied')
    return root


def call(args, timeout=30):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    require(result.returncode == 0, 'Host disk setup command failed: ' + args[0])
    return result.stdout.strip()


def save(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())
    directory = os.open(path.parent, os.O_RDONLY)
    os.fsync(directory)
    os.close(directory)


def validate_install_wait_receipt(state_dir, selected_name='install-wait-result.json'):
    """Validate the default install receipt or a separately preserved native wait."""
    base = Path(state_dir).resolve()
    default_name = 'install-wait-result.json'

    def read_receipt(name):
        require(isinstance(name, str) and name not in ('', '.', '..') and
                not Path(name).is_absolute() and len(Path(name).parts) == 1 and
                Path(name).name == name,
                'Install wait receipt must be a filename directly inside state-dir')
        directory_fd = os.open(base, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
        try:
            try:
                fd = os.open(name, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0), dir_fd=directory_fd)
            except OSError as exc:
                raise ValueError('Install wait receipt is missing or is a symlink') from exc
            try:
                metadata = os.fstat(fd)
                require(stat.S_ISREG(metadata.st_mode), 'Install wait receipt must be a plain file')
                with os.fdopen(fd, 'rb', closefd=False) as stream:
                    raw = stream.read()
            finally:
                os.close(fd)
        finally:
            os.close(directory_fd)
        try:
            value = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError('Install wait receipt must contain valid JSON') from exc
        require(isinstance(value, dict), 'Install wait receipt must be a JSON object')
        return value, hashlib.sha256(raw).hexdigest()

    if selected_name == default_name:
        receipt, digest = read_receipt(default_name)
        require(receipt.get('exit') == 0, 'Installation waiter has not succeeded')
    else:
        # Preserve the original native-wait receipt and allow its nonzero result;
        # the selected follow-up must independently prove the exact native wait.
        read_receipt(default_name)
        receipt, digest = read_receipt(selected_name)
        expected_command = [
            '/home/ec2-user/openshift-metal3/dev-scripts/ocp/ostest/openshift-install',
            'agent', 'wait-for', 'install-complete', '--dir', str(base / 'install'),
            '--log-level', 'debug']
        require(receipt.get('exit') == 0, 'Selected native installation waiter has not succeeded')
        require(receipt.get('command') == expected_command,
                'Selected receipt does not bind the exact native installation wait command')
    return {'file': selected_name, 'sha256': digest}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--install-wait-result', default='install-wait-result.json',
                        help='Successful wait receipt filename inside state-dir; alternate receipts must bind the exact native install wait')
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    os.umask(0o077)
    base = args.state_dir.resolve()
    plan = json.loads((base / 'plan.json').read_text())
    require(base == Path('/home/ec2-user') / plan['run'] and plan['run'].startswith('lvms-full-'),
            'Unexpected LVMS setup context')
    require(not (base / 'first-mutation.json').exists(), 'SNO setup cannot change an active transition')
    wait_receipt = validate_install_wait_receipt(base, args.install_wait_result)
    qualification = json.loads((base / 'sno-platform-qualified.json').read_text())
    age = (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(qualification['observed_utc'])).total_seconds()
    require(qualification['snapshot_prerequisites_pass'] is True and 0 <= age <= 300,
            'Fresh platform qualification required')
    require(call(['systemctl', 'is-active', 'lab-autostop.timer']) == 'active', 'Timer inactive')
    node = plan['nodes'][0]
    require(call(['sudo', 'virsh', 'domstate', node['name']]) == 'running', 'SNO is not running')
    for other in plan['nodes'][1:]:
        require(call(['sudo', 'virsh', 'domstate', other['name']]) == 'shut off', 'Added guest is active')
    original_xml = call(['sudo', 'virsh', 'dumpxml', node['name'], '--inactive'])
    validate_initial_domain(node, original_xml)
    pool = Path(plan['pool_root'])
    binding = json.loads((base / 'volume-binding.json').read_text())
    rows = json.loads(call(['sudo', 'lsblk', '--json', '--bytes', '--output',
                           'NAME,PATH,TYPE,SIZE,SERIAL,FSTYPE,UUID,MOUNTPOINTS,PKNAME']))
    device = validate_owned_formatted_ebs_device(binding['volume_id'], rows, binding['root_volume_id'],
        recorded_fs_uuid=plan['pool_filesystem_uuid'], expected_pool_mountpoint=str(pool))
    require(device['mountpoints'].count(str(pool)) == 1 and not pool.is_symlink(), 'Pool not mounted as bound')
    free = int(call(['sudo', 'python3', '-c',
        'import os,sys;s=os.statvfs(sys.argv[1]);print(s.f_bavail*s.f_frsize)', str(pool)]))
    require(free > 50 * 1024**3, 'Pool lacks 10-GiB worst-case disk plus 40-GiB reserve')
    path, xml = disk_xml(node, pool)
    require(subprocess.run(['sudo', 'test', '-e', path]).returncode == 1,
            'Test disk path already exists; inspect it, never overwrite')
    preview = {'run': plan['run'], 'node': node['hostname'], 'guest_uuid': node['uuid'],
               'path': path, 'serial': 'lvms-master-0-data', 'size_gib': 10,
               'guest_path': '/dev/disk/by-id/virtio-lvms-master-0-data',
               'install_wait_result_file': wait_receipt['file'],
               'install_wait_result_sha256': wait_receipt['sha256'],
               'root_xml_sha256': hashlib.sha256(original_xml.encode()).hexdigest()}
    if not args.apply:
        print(json.dumps(dict(preview, mutation=False)))
        return
    save(base / 'sno-data-disk-intent.json', dict(preview, at=dt.datetime.now(dt.timezone.utc).isoformat()))
    disk_spec = base / 'sno-data-disk.xml'
    fd = os.open(disk_spec, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream:
        stream.write(xml)
        stream.flush()
        os.fsync(stream.fileno())
    call(['sudo', 'python3', '-c',
          'import os,sys;fd=os.open(sys.argv[1],os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.close(fd)', path])
    call(['sudo', 'qemu-img', 'create', '-f', 'qcow2', path, '10G'])
    info = json.loads(call(['sudo', 'qemu-img', 'info', '--output=json', path]))
    require(info['virtual-size'] == 10 * 1024**3 and not info.get('backing-filename'), 'Blank disk geometry/backing mismatch')
    call(['sudo', 'chown', 'qemu:qemu', path])
    call(['sudo', 'chmod', '0600', path])
    call(['sudo', 'restorecon', path])
    require(call(['sudo', 'virsh', 'dumpxml', node['name'], '--inactive']) == original_xml,
            'Guest definition changed before attachment')
    call(['sudo', 'virsh', 'attach-device', node['name'], str(disk_spec), '--config', '--live'])
    for view in ([], ['--inactive']):
        actual = ET.fromstring(call(['sudo', 'virsh', 'dumpxml', node['name']] + view))
        disks = [d for d in actual.findall('./devices/disk') if d.get('device') == 'disk']
        require(len(disks) == 2 and {d.find('source').get('file') for d in disks} == {path, node['disk_path']},
                'Unexpected root/data attachments')
        require(sum(d.findtext('serial') == 'lvms-master-0-data' for d in disks) == 1,
                'Guest data disk serial missing/duplicated')
        require(actual.findtext('uuid') == node['uuid'] and actual.findtext('os/nvram') == node['nvram_path'],
                'Retained identity/NVRAM changed')
    result = dict(preview, attached_at=dt.datetime.now(dt.timezone.utc).isoformat(),
                  existing_disk_writes=False, guest_restarts=0)
    save(base / 'sno-data-disk-attached.json', result)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
