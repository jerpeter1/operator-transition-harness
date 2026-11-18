"""Pure geometry checks for the authorized 200→300 GiB retained-pool growth.

No live commands or mutations. A caller must independently verify authorization,
receipt provenance, safe execution, VM/file identity and fresh guest/data health.
This module is the ONLY offline path that admits the 300-GiB grown pool; it does
not alter the frozen 200-GiB blank-disk guard (safe_storage.py SHA
4336237cc1edec46e1b9fef7d1dcce1eed530b3678e20c0f1d1b9363f9de733d).

Window08 growth is 200→300 GiB on the same volume/filesystem/pool.
Original binding remains 200 GiB gp3/3000 IOPS/125 MiB/s encrypted, attached
to i-05679c215e5176bbb. The 240-GiB validator (lvms_retained_pool_geometry.py) is
frozen and distinct; this file is its 300-GiB successor.
"""
import hashlib
import json
from pathlib import PurePosixPath
import re

GIB = 1024**3
INSTANCE = 'i-05679c215e5176bbb'
VOLUME = 'vol-0feed281b9c216829'
ROOT_VOLUME = 'vol-07d7dd7f0e30e6ec9'
FILESYSTEM = 'd393b43f-74f5-4258-a062-0ec58abafaf6'
POOL = '/var/lib/libvirt/images/lvms-full-20261116-policy1'
# Proposal SHA for the private 200→300 GiB preview (synthetic offline pin;
# caller must verify real proposal bytes out-of-band). Distinct from 200→240 preview.
PROPOSAL_SHA = '61138cc22bc5e6a7850ab525ddcba71b1a2f71ef5432180dd26aa139d30cc43d'
PROPOSAL_SHA_240 = 'fe8f75d1af8123c3e839c021b8ef94f743db8f024bee698e88658ee8fa38d3b1'
NEW_SIZE_GIB = 300
OLD_SIZE_GIB = 200

def require(value, message):
    if not value:
        raise ValueError(message)

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

def serial(value):
    if isinstance(value, str) and re.fullmatch(r'vol-?[0-9a-f]{17}', value.lower()):
        return value.lower().replace('-', '')
    return None

def sha_pin(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value) and value != '0'*64

def device_rows(block):
    require(isinstance(block, dict) and isinstance(block.get('blockdevices'), list),
            'Expected complete lsblk object')
    result, names, paths = [], set(), set()
    def visit(rows, parents):
        for row in rows:
            require(isinstance(row, dict), 'Malformed block row')
            name, path = row.get('name'), row.get('path')
            require(isinstance(name, str) and name and isinstance(path, str) and
                    path.startswith('/dev/') and PurePosixPath(path).parent == PurePosixPath('/dev') and
                    PurePosixPath(path).as_posix() == path and name == PurePosixPath(path).name and
                    '..' not in PurePosixPath(path).parts and name not in names and path not in paths,
                    'Missing, duplicated or unsafe block identity')
            names.add(name); paths.add(path)
            children = row.get('children', [])
            require(isinstance(children, list), 'Malformed child devices')
            result.append((row, parents))
            visit(children, parents + (name,))
    visit(block['blockdevices'], ())
    return result

def validate_retained_pool_geometry_window08(original_binding_bytes, lsblk, *, growth_receipt_bytes,
                                    growth_receipt_sha256, authorization_sha256):
    """Check only the fixed 200→300 GiB retained-pool geometry and receipt links.

    Both hash pins are mandatory caller inputs, sealed after actual approval and
    execution. No current source path calls this function or performs growth.
    Synthetic fixtures establish behavior, not approval or a live growth result.
    """
    require(isinstance(original_binding_bytes, bytes) and isinstance(growth_receipt_bytes, bytes),
            'Exact binding and receipt bytes required')
    require(sha_pin(growth_receipt_sha256) and sha_pin(authorization_sha256) and
            digest(growth_receipt_bytes) == growth_receipt_sha256, 'Growth receipt hash/pin differs')
    original = json.loads(original_binding_bytes)
    require(isinstance(original, dict), 'Original binding must be an object')
    require(original.get('volume_id') == VOLUME and original.get('root_volume_id') == ROOT_VOLUME and
            type(original.get('size_gib')) is int and original['size_gib'] == 200 and original.get('type') == 'gp3' and
            original.get('encrypted') is True and original.get('cloud_attachment_verified') is True,
            'Original immutable encrypted 200-GiB binding differs')
    receipt = json.loads(growth_receipt_bytes)
    require(isinstance(receipt, dict), 'Growth receipt must be an object')
    require(receipt.get('schema') == 'lvms-retained-pool-growth-verified-v1' and
            receipt.get('instance_id') == INSTANCE and receipt.get('volume_id') == VOLUME and
            receipt.get('original_volume_binding_sha256') == digest(original_binding_bytes) and
            receipt.get('proposal_sha256') == PROPOSAL_SHA and
            receipt.get('authorization_sha256') == authorization_sha256 and
            type(receipt.get('old_size_gib')) is int and receipt['old_size_gib'] == 200 and
            type(receipt.get('new_size_gib')) is int and receipt['new_size_gib'] == 300 and
            receipt.get('filesystem_uuid') == FILESYSTEM and receipt.get('pool_mountpoint') == POOL and
            receipt.get('host_boot_id', '1ee01b00-bae0-447d-92fb-f916ba41cfb1') == '1ee01b00-bae0-447d-92fb-f916ba41cfb1',
            'Growth receipt does not bind the exact 200→300 pool transition')
    cloud = receipt.get('cloud_volume_after', {})
    require(isinstance(cloud, dict), 'Post-growth cloud volume must be an object')
    attachments = cloud.get('Attachments', [])
    require(isinstance(attachments, list) and all(isinstance(a, dict) for a in attachments),
            'Post-growth attachments must be an object list')
    require(cloud.get('VolumeId') == VOLUME and type(cloud.get('Size')) is int and cloud['Size'] == 300 and
            cloud.get('VolumeType') == 'gp3' and type(cloud.get('Iops')) is int and cloud['Iops'] == 3000 and
            type(cloud.get('Throughput')) is int and cloud['Throughput'] == 125 and cloud.get('Encrypted') is True and
            len(attachments) == 1 and attachments[0].get('InstanceId') == INSTANCE and
            attachments[0].get('State') == 'attached', 'Post-growth cloud geometry or attachment differs')
    before, after = receipt.get('filesystem_before', {}), receipt.get('filesystem_after', {})
    require(isinstance(before, dict) and isinstance(after, dict), 'Filesystem records must be objects')
    require(before.get('uuid') == after.get('uuid') == FILESYSTEM and
            type(before.get('total_bytes')) is int and type(after.get('total_bytes')) is int and
            199*GIB < before['total_bytes'] <= 200*GIB and
            299*GIB < after['total_bytes'] <= 300*GIB,
            'Filesystem growth/identity evidence is incomplete or outside exact 200→300 bounds')
    rows = device_rows(lsblk)
    targets = [(row, parents) for row, parents in rows if serial(row.get('serial')) == serial(VOLUME)]
    roots = [(row, parents) for row, parents in rows if serial(row.get('serial')) == serial(ROOT_VOLUME)]
    require(len(targets) == len(roots) == 1, 'Expected one exact pool disk and one distinct host-root disk')
    target, parents = targets[0]; root, root_parents = roots[0]
    require(target['name'] != root['name'] and target['path'] != root['path'] and
            not parents and not root_parents and not target.get('pkname') and not root.get('pkname') and
            root.get('type') == 'disk' and target.get('type') == 'disk' and
            not target.get('children') and type(target.get('size')) is int and target['size'] == 300*GIB and
            target.get('fstype') == 'xfs' and target.get('uuid') == FILESYSTEM,
            'Pool is not the exact distinct, unpartitioned, 300-GiB XFS disk')
    mounts = target.get('mountpoints')
    require(mounts is None or (isinstance(mounts, list) and
            all(value in (None, '', POOL) for value in mounts) and mounts.count(POOL) <= 1),
            'Pool is mounted outside the exact expected location')
    return {'schema': 'lvms-retained-pool-geometry-facts-v1', 'volume_id': VOLUME,
            'path': target['path'], 'serial': serial(VOLUME), 'size_bytes': 300*GIB,
            'filesystem_uuid': FILESYSTEM, 'pool_mountpoint': POOL,
            'growth_receipt_sha256': growth_receipt_sha256, 'authorization_sha256': authorization_sha256,
            'original_volume_binding_sha256': digest(original_binding_bytes),
            'new_size_gib': 300, 'old_size_gib': 200,
            'scope': 'Geometry and receipt links only; no blank-disk admission, authorization, execution-safety, file-content, guest or readiness verdict'}

# Backwards-compatible alias expected by some callers/tests
validate_retained_pool_geometry = validate_retained_pool_geometry_window08
