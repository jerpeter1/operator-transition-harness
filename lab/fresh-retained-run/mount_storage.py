#!/usr/bin/env python3
"""Run on the bound hypervisor: format only a new verified owned EBS volume.

An existing filesystem is accepted solely with this run's recorded volume/UUID
intent. No force-format option, fstab edit, existing guest-disk write, or boot.
"""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import stat
import subprocess
import time
import uuid

from safe_storage import validate_new_ebs_device, validate_owned_formatted_ebs_device

BASE = Path('/home/ec2-user/gitops-full-gobase-20261112')
POOL = Path('/var/lib/libvirt/images/gitops-full-20261112')


def require(value, message):
    if not value:
        raise ValueError(message)


def call(args, timeout=30, allowed=(0,)):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if result.returncode not in allowed:
        raise RuntimeError('Host operation failed: ' + args[0])
    return result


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


def lsblk():
    return json.loads(call(['sudo', 'lsblk', '--json', '--bytes', '--output',
                          'NAME,PATH,TYPE,SIZE,SERIAL,FSTYPE,UUID,MOUNTPOINTS,PKNAME']).stdout)


def mounted():
    result = call(['findmnt', '--json', '--mountpoint', str(POOL), '--output',
                   'SOURCE,TARGET,FSTYPE,UUID'], allowed=(0, 1))
    return json.loads(result.stdout)['filesystems'] if result.returncode == 0 else []


def wait_for_formatted_metadata(binding, intent):
    """udev filesystem properties may lag mkfs; never format again to fix it."""
    for attempt in range(20):
        try:
            return validate_owned_formatted_ebs_device(binding['volume_id'], lsblk(), binding['root_volume_id'],
                       recorded_fs_uuid=intent['filesystem_uuid'], expected_pool_mountpoint=str(POOL))
        except ValueError:
            if attempt == 19:
                raise
            time.sleep(0.5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binding', type=Path, default=BASE / 'volume-binding.json')
    args = parser.parse_args()
    os.umask(0o077)
    require(args.binding.resolve() == BASE / 'volume-binding.json', 'Use the bound private volume record')
    binding = json.loads(args.binding.read_text())
    require(binding['cloud_attachment_verified'] is True and binding['encrypted'] is True and
            binding['size_gib'] == 200 and binding['type'] == 'gp3', 'Cloud attachment evidence mismatch')
    require(binding['volume_id'] != binding['root_volume_id'], 'New volume must not be original root')
    for name in ['ostest_master_0', 'ostest_master_1', 'ostest_master_2',
                 'gobase_master_0', 'gobase_master_1', 'gobase_master_2']:
        require(call(['sudo', 'virsh', 'domstate', name]).stdout.strip() == 'shut off', 'Guest must remain off')
    require(call(['systemctl', 'is-active', 'lab-autostop.timer']).stdout.strip() == 'active', 'Timer must remain active')
    root = os.statvfs('/')
    require(root.f_bavail * root.f_frsize > 60 * 1024**3, 'Insufficient original-root free space')
    require(not POOL.is_symlink() and POOL.parent.resolve() == POOL.parent, 'Pool path must not traverse symlinks')
    intent_file = BASE / 'format-intent.json'
    if intent_file.exists():
        intent = json.loads(intent_file.read_text())
        require(intent['volume_id'] == binding['volume_id'] and intent['pool'] == str(POOL), 'Format intent mismatch')
    else:
        require(not POOL.exists() and not mounted(), 'Existing pool without format provenance')
        intent = {'volume_id': binding['volume_id'], 'pool': str(POOL), 'filesystem_uuid': str(uuid.uuid4()),
                  'recorded_utc': dt.datetime.now(dt.timezone.utc).isoformat()}
        write_new(intent_file, intent)
    rows = lsblk()
    # Accept a prior completed format only with the exact recorded XFS UUID.
    try:
        device = validate_owned_formatted_ebs_device(binding['volume_id'], rows,
                   binding['root_volume_id'], recorded_fs_uuid=intent['filesystem_uuid'], expected_pool_mountpoint=str(POOL))
        formatted = True
    except ValueError:
        device = validate_new_ebs_device(binding['volume_id'], rows, binding['root_volume_id'])
        formatted = False
    path = device['path']
    require(stat.S_ISBLK(os.stat(path).st_mode), 'Selected kernel path is not a block device')
    if not formatted:
        require(not mounted(), 'A blank target cannot already be mounted')
        signatures = call(['sudo', 'wipefs', '--no-act', '--noheadings', '--output', 'TYPE', path]).stdout
        require(not signatures.strip(), 'Target has existing signatures')
        # Fresh kernel discovery immediately before mkfs must identify the same disk.
        fresh = validate_new_ebs_device(binding['volume_id'], lsblk(), binding['root_volume_id'])
        require(fresh['path'] == path, 'Kernel device mapping changed')
        call(['sudo', 'mkfs.xfs', '-L', 'gitopsfull12', '-m', 'uuid=' + intent['filesystem_uuid'], path], timeout=60)
        call(['sudo', 'udevadm', 'settle', '--timeout=10'])
        wait_for_formatted_metadata(binding, intent)
    existing = mounted()
    if not existing:
        if not POOL.exists():
            call(['sudo', 'install', '-d', '-m', '0750', '-o', 'qemu', '-g', 'qemu', str(POOL)])
        require(POOL.is_dir() and not POOL.is_symlink() and not call(['sudo', 'find', str(POOL), '-mindepth', '1', '-maxdepth', '1', '-print', '-quit']).stdout.strip(), 'Mountpoint must be empty')
        call(['sudo', 'mount', '-t', 'xfs', path, str(POOL)])
    existing = mounted()
    require(len(existing) == 1 and existing[0]['target'] == str(POOL) and
            existing[0]['fstype'] == 'xfs' and existing[0]['uuid'] == intent['filesystem_uuid'],
            'Mounted pool UUID/type/target mismatch')
    verified = validate_owned_formatted_ebs_device(binding['volume_id'], lsblk(), binding['root_volume_id'],
                                       recorded_fs_uuid=intent['filesystem_uuid'], expected_pool_mountpoint=str(POOL))
    require(verified['mountpoints'].count(str(POOL)) == 1 and
            os.path.realpath(existing[0]['source']) == os.path.realpath(verified['path']),
            'Mounted filesystem is not the serial-bound owned volume')
    call(['sudo', 'chown', 'qemu:qemu', str(POOL)])
    call(['sudo', 'chmod', '0750', str(POOL)])
    call(['sudo', 'restorecon', str(POOL)])
    free_bytes = int(call(['sudo', 'python3', '-c', 'import os,sys; s=os.statvfs(sys.argv[1]); print(s.f_bavail*s.f_frsize)', str(POOL)]).stdout.strip())
    require(free_bytes > 40 * 1024**3, 'New pool free space below floor')
    result = dict(intent, observed_utc=dt.datetime.now(dt.timezone.utc).isoformat(),
                  mounted_and_verified=True, pool_available_gib=free_bytes / 1024**3,
                  original_root_available_gib=root.f_bavail * root.f_frsize / 1024**3,
                  prior_disks_modified=False, guests_booted=False)
    output = BASE / 'storage-mounted.json'
    if output.exists():
        require(json.loads(output.read_text())['filesystem_uuid'] == result['filesystem_uuid'], 'Prior mount receipt changed')
    else:
        write_new(output, result)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
