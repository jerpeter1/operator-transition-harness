#!/usr/bin/env python3
"""Bind normalized guest blankness to independently captured host file identities.

Pure composition only: the caller must collect and preserve current host/guest
raw evidence. No disk is opened or modified by this module.
"""
import datetime as dt
from pathlib import PurePosixPath


def validate_addition_activity(plan, index, host):
    """Check captured live prefix and protect disks already admitted to LVMS.

    The caller collects these facts; this pure function never stops another
    guest to make a blank-disk check pass.
    """
    def need(ok, message):
        if not ok:
            raise ValueError(message)
    need(index in (1, 2) and len(plan['nodes']) == 3, 'Addition requires exact three-node plan')
    expected = {n['name']: ('running' if i <= index else 'shut off')
                for i, n in enumerate(plan['nodes'])}
    expected.update({'ostest_master_' + str(i): 'shut off' for i in range(3)})
    need(host.get('domain_states') == expected, 'Only the planned prefix may be running')
    nodes = host.get('registered_nodes', [])
    need(len(nodes) == index + 1 and {n['metadata']['name'] for n in nodes} ==
         {n['hostname'] for n in plan['nodes'][:index + 1]}, 'Registered node prefix differs')
    protected = {v['path'] for v in host['protected_backings']}
    label = 'operator-lab/lvms-data-admitted'
    for i, planned in enumerate(plan['nodes'][:index + 1]):
        node = next(n for n in nodes if n['metadata']['name'] == planned['hostname'])
        need(node['metadata'].get('uid') and node['status']['nodeInfo']['systemUUID'].lower() == planned['uuid'].lower(),
             'Registered node UUID/UID differs')
        need(any(c['type'] == 'Ready' and c['status'] == 'True' for c in node['status']['conditions']),
             'Registered prefix is not Ready')
        labels = node['metadata'].get('labels', {})
        need(labels.get(label) == plan['run'] if i < index else label not in labels,
             'Earlier nodes must be admitted and candidate must be unadmitted')
        need(planned['disk_path'] in protected, 'Prefix OS backing is not protected')
        if i < index:
            data = str(PurePosixPath(plan['pool_root']) / ('master-' + str(i) + '-lvms-data.qcow2'))
            need(data in protected, 'Previously admitted data backing is not protected')


def compose(plan, index, attachment, guest, host, now, max_age_seconds=300):
    def require(ok, message):
        if not ok:
            raise ValueError(message)

    require(type(index) is int and index in (0, 1, 2) and index < len(plan['nodes']),
            'Only planned LVMS nodes are eligible')
    node = plan['nodes'][index]
    require(type(max_age_seconds) is int and max_age_seconds > 0, 'Explicit positive age bound required')
    timestamps = []
    for evidence, field in ((guest, 'observed_at'), (host, 'observed_at')):
        timestamp = dt.datetime.fromisoformat(evidence[field].replace('Z', '+00:00'))
        timestamps.append(timestamp)
        require(timestamp.utcoffset() is not None and now.utcoffset() is not None and
                0 <= (now - timestamp).total_seconds() <= max_age_seconds,
                'Host or guest evidence is stale/future/untimed')
    require(guest['assessment'] == 'Eligible snapshot' and not guest['problems'],
            'Guest blankness did not qualify')
    identity, device = guest['identity'], guest['device']
    serial = 'lvms-master-' + str(index) + '-data'
    path = str(PurePosixPath(plan['pool_root']) / ('master-' + str(index) + '-lvms-data.qcow2'))
    require(identity['hostname'] == node['hostname'] and
            identity['guest_uuid'].lower() == node['uuid'].lower(), 'Guest identity differs')
    require(host['guest_uuid'].lower() == node['uuid'].lower() and
            host['guest_boot_id'] == identity['boot_id'], 'Host transport is not bound to this guest boot')
    require(attachment['path'] == path and attachment['serial'] == serial and
            attachment['guest_uuid'].lower() == node['uuid'].lower(), 'Owned attachment receipt differs')
    require(device['serial'] == serial and device['by_id_path'] == '/dev/disk/by-id/virtio-' + serial,
            'Guest serial/by-id differs')
    backing = host['candidate']
    require(backing['path'] == path and backing['realpath'] == path and
            backing['filesystem_uuid'] == plan['pool_filesystem_uuid'] and
            backing['pool_mountpoint'] == plan['pool_root'] and
            backing['volume_id'] == host['bound_volume_id'], 'Host file/pool/volume binding differs')
    require(backing['format'] == 'qcow2' and backing['virtual_size'] == 10 * 1024**3 and
            backing['backing_filename'] is None and backing['regular_file'] is True,
            'Test file is not an independent regular 10-GiB qcow2')
    require(type(backing['inode']) is int and backing['inode'] > 0 and
            type(backing['device']) is int and backing['device'] >= 0 and
            host['candidate_stat_before'] == host['candidate_stat_after'] ==
            {'inode': backing['inode'], 'device': backing['device']},
            'File identity changed during capture')
    require(host['all_domains_captured'] is True, 'Complete domain evidence required')
    if index == 0:
        require(host['other_guests_off'] is True, 'Complete stopped-other-domain evidence required')
    else:
        validate_addition_activity(plan, index, host)
    views = host['candidate_attachments']
    require(len(views) == 2 and {v['view'] for v in views} == {'live', 'inactive'} and
            all(v['guest_uuid'].lower() == node['uuid'].lower() and v['serial'] == serial and
                v['target'] == 'vdb' and v['read_only'] is False and
                v['path'] == path and v['inode'] == backing['inode'] and
                v['device'] == backing['device'] for v in views),
            'Test backing is aliased, shared, or attached outside the expected two views')
    protected = host['protected_backings']
    require(isinstance(protected, list) and protected, 'No protected host map')
    require(all(isinstance(v.get('backing_id'), str) and v['backing_id'] for v in protected),
            'Protected host identity absent')
    require(all((v['inode'], v['device']) != (backing['inode'], backing['device']) for v in protected),
            'Test disk overlaps protected root/retained/LSO/diagnostic backing')
    require(any(v['path'] == node['disk_path'] for v in protected), 'Initial OS backing not protected')
    canonical = identity['guest_uuid'].lower() + ':serial:' + serial
    protected_guest = host['protected_guest_device_ids']
    require(isinstance(protected_guest, list) and protected_guest and canonical not in protected_guest and
            device['resolved_path'] not in protected_guest and device['by_id_path'] not in protected_guest,
            'Guest root/retained aliases overlap candidate or are missing')
    require(host['guest_all_disk_paths'] == sorted(set(host['guest_all_disk_paths'])) and
            len(host['guest_all_disk_paths']) == 2 and device['resolved_path'] in host['guest_all_disk_paths'] and
            len(host['guest_root_disk_paths']) == 1 and
            host['guest_root_disk_paths'][0] in host['guest_all_disk_paths'] and
            device['resolved_path'] not in host['guest_root_disk_paths'],
            'Expected only independently mapped root and test disks in initial guest')
    backing_id = 'file:' + backing['filesystem_uuid'] + ':' + str(backing['device']) + ':' + str(backing['inode'])
    require(backing_id not in {v['backing_id'] for v in protected}, 'Candidate identity is protected')
    normalized = {'canonical_id': canonical, 'path': device['by_id_path'], 'backing_id': backing_id,
                  'owner': 'lvms-test', 'whole_disk': device['whole_disk'],
                  'read_only': device['read_only'], 'size_bytes': device['size_bytes'],
                  'mountpoints': [v for v in device['mountpoints'] if v],
                  'signatures': device['signatures'], 'holders': device['holders'],
                  'partitions': device['partitions']}
    return {'schema': 'lvms-device-inventory-v1', 'captured_at': min(timestamps).astimezone(dt.timezone.utc).isoformat(),
            'protected_backing_ids': sorted({v['backing_id'] for v in protected}),
            'nodes': [{'node': node['hostname'], 'guest_uuid': node['uuid'],
                       'role': 'initial' if index == 0 else 'addition',
                       'protected_device_ids': protected_guest, 'devices': [normalized]}],
            'binding_scope': 'Fresh host file/domain/volume evidence plus independently normalized guest blankness; no case verdict'}


def guest_disk_layout(blockdevices, root_path, candidate_path, root_mount_source,
                      root_mount_fstype=None, sysroot_source=None, sysroot_fstype=None):
    """Bind the observed root filesystem to the XML root disk; ignore optical media."""
    if not isinstance(blockdevices, list) or any(v.get('type') not in ('disk', 'rom') for v in blockdevices):
        raise ValueError('Unexpected guest block-device layout')
    disks = [v for v in blockdevices if v['type'] == 'disk']
    if len(disks) != 2 or {v['path'] for v in disks} != {root_path, candidate_path} or root_path == candidate_path:
        raise ValueError('Expected distinct XML-bound root and candidate disks only')
    roots = [v for v in disks if v['path'] == root_path]
    def flatten(row):
        return [row] + [v for child in row.get('children', []) for v in flatten(child)]
    rows = flatten(roots[0])
    if root_mount_source == 'composefs' and root_mount_fstype == 'overlay' and sysroot_fstype == 'xfs':
        root_mount_source = sysroot_source
    if root_mount_source not in {v['path'] for v in rows} or not any(
            any(m in ('/', '/sysroot') for m in (v.get('mountpoints') or [])) for v in rows):
        raise ValueError('Actual root filesystem does not bind to XML OS disk')
    return disks, rows


def domain_disks(xml, view, resolve_volume):
    """Resolve file-backed libvirt volume indirection without opening disk data."""
    import xml.etree.ElementTree as ET
    root = ET.fromstring(xml)
    if root.tag != 'domain' or not root.findtext('uuid') or view not in ('live', 'inactive'):
        raise ValueError('Invalid domain identity/view')
    result = []
    for disk in root.findall('./devices/disk'):
        if disk.get('device') != 'disk':
            continue
        source, target = disk.find('source'), disk.find('target')
        if source is None or target is None or not target.get('dev'):
            raise ValueError('Disk source or target missing')
        kind = disk.get('type')
        if kind == 'file':
            path = source.get('file')
        elif kind == 'volume' and source.get('pool') and source.get('volume'):
            path = resolve_volume(source.get('pool'), source.get('volume'))
        else:
            raise ValueError('Unsupported disk backend; preserve and diagnose it')
        if not isinstance(path, str) or not path.startswith('/') or '..' in PurePosixPath(path).parts:
            raise ValueError('Resolved disk path is not absolute and safe')
        result.append({'view': view, 'guest_uuid': root.findtext('uuid'),
                       'serial': disk.findtext('serial'), 'target': target.get('dev'),
                       'read_only': disk.find('readonly') is not None, 'path': path,
                       'source_type': kind})
    return result
