#!/usr/bin/env python3
"""Prepare a bound LVMS setup on the host, preserving prior disks read-only.

Run only from an isolated generated setup bundle. This can mount the newly
owned blank pool, prepare initial-SNO inputs and read prior storage. It never
starts a guest or an installer and never creates an added-node resource.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from safe_storage import validate_owned_formatted_ebs_device


def require(condition, message):
    if not condition:
        raise ValueError(message)


def call(args, allowed=(0,), timeout=45):
    result = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    require(result.returncode in allowed, 'Host preparation command failed: ' + args[0])
    return result


def source_gate(base):
    manifest = json.loads((base / 'setup-source-manifest.json').read_text())
    require(re.fullmatch(r'lvms-full-[0-9]{8}(?:-[a-z0-9]+)?', manifest['run']), 'Invalid LVMS run')
    require(base == Path('/home/ec2-user') / manifest['run'], 'Unexpected private host path')
    for name, digest in manifest['files'].items():
        require(Path(name).name == name and not (base / name).is_symlink(), 'Invalid source path')
        require(hashlib.sha256((base / name).read_bytes()).hexdigest() == digest,
                'Staged setup source differs: ' + name)
    authorization = json.loads((base / 'execution-authorization.json').read_text())
    require(authorization['run'] == manifest['run'] and authorization['authorized'] is True and
            authorization['scope'] == 'lvms-fresh-sno-setup-preserve-prior-storage',
            'Current LVMS setup authorization missing')
    expiry = dt.datetime.fromisoformat(authorization['expires_utc'])
    require(expiry.tzinfo is not None and expiry > dt.datetime.now(dt.timezone.utc),
            'Setup authorization expired')
    return manifest


def preserve_prior_pool(base):
    record = json.loads((base / 'prior-storage.json').read_text())
    binding, intent = record['binding'], record['format_intent']
    pool = Path(intent['pool'])
    require(str(pool) == '/var/lib/libvirt/images/gitops-full-20261112-serial3h',
            'Prior pool differs from completed GitOps run')
    require(binding['volume_id'] == intent['volume_id'] and binding['volume_id'] != binding['root_volume_id'],
            'Prior storage identity is inconsistent')
    rows = json.loads(call(['sudo', 'lsblk', '--json', '--bytes', '--output',
                           'NAME,PATH,TYPE,SIZE,SERIAL,FSTYPE,UUID,MOUNTPOINTS,PKNAME']).stdout)
    device = validate_owned_formatted_ebs_device(binding['volume_id'], rows,
        binding['root_volume_id'], recorded_fs_uuid=intent['filesystem_uuid'],
        expected_pool_mountpoint=str(pool))
    require(not pool.is_symlink() and pool.parent.resolve() == pool.parent,
            'Prior pool path traverses a symbolic link')
    mounted = call(['findmnt', '--json', '--mountpoint', str(pool), '--output',
                    'SOURCE,TARGET,FSTYPE,UUID,OPTIONS'], allowed=(0, 1))
    if mounted.returncode == 1:
        require(pool.is_dir() and not call(['sudo', 'find', str(pool), '-mindepth', '1',
                    '-maxdepth', '1', '-print', '-quit']).stdout.strip(),
                'Prior mountpoint is not an empty existing directory')
        call(['sudo', 'mount', '-t', 'xfs', '-o', 'ro,norecovery', device['path'], str(pool)])
        mounted = call(['findmnt', '--json', '--mountpoint', str(pool), '--output',
                         'SOURCE,TARGET,FSTYPE,UUID,OPTIONS'])
    entries = json.loads(mounted.stdout)['filesystems']
    require(len(entries) == 1 and entries[0]['uuid'] == intent['filesystem_uuid'] and
            entries[0]['target'] == str(pool) and entries[0]['fstype'] == 'xfs' and
            'ro' in entries[0]['options'].split(',') and
            os.path.realpath(entries[0]['source']) == os.path.realpath(device['path']),
            'Prior pool is not mounted read-only with its bound filesystem')
    return {'volume_id': binding['volume_id'], 'filesystem_uuid': intent['filesystem_uuid'],
            'read_only': True, 'format_performed': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, required=True)
    args = parser.parse_args()
    base = args.state_dir.resolve()
    os.umask(0o077)
    manifest = source_gate(base)
    require(not call(['sudo', 'virsh', 'list', '--name']).stdout.strip(), 'All guests must remain off')
    require(call(['systemctl', 'is-active', 'lab-autostop.timer']).stdout.strip() == 'active',
            'Four-hour safeguard is inactive')
    require(not (base / 'plan.json').exists(), 'Setup already prepared; inspect existing phase')
    preserved = preserve_prior_pool(base)
    phases = {}
    for name in ('mount_storage.py', 'init_retained.py'):
        result = call([sys.executable, str(base / name)], timeout=180)
        phases[name] = json.loads(result.stdout)
    print(json.dumps({'run': manifest['run'], 'prior_pool': preserved,
                      'phases': phases, 'guest_actions': [], 'installer_started': False}))


if __name__ == '__main__':
    main()
