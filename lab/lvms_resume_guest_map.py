"""Fresh HA disk checks allowing only the exact already-provisioned CSI handles."""
POLICY_SHA = 'ff6c1d618a2f5cef9b5e3b41ebff031391e8ded762f4631ca313c659d537234f'

def require(ok, message):
    if not ok:
        raise ValueError(message)


def validate_guest_map(capture, planned, index, expected_handles):
    """Require all LVM PVs to be the node-owned 10-GiB data disk, never OS."""
    require(capture.get('hostname') == planned['hostname'] and
            capture.get('system_uuid', '').lower() == planned['uuid'].lower() and
            capture.get('boot_id') and capture.get('policy_sha256') == POLICY_SHA,
            'Guest boot, UUID, or approved image policy binding differs')
    serial = f'lvms-master-{index}-data'
    by_id = '/dev/disk/by-id/virtio-' + serial
    require(capture.get('data_by_id') == by_id and capture.get('data_realpath'),
            'Guest-owned data disk by-id identity is absent')
    lsblk = capture.get('lsblk', {}).get('blockdevices', [])
    require(isinstance(lsblk, list), 'Guest lsblk capture malformed')
    flat = []
    def visit(rows, disk=None):
        for row in rows:
            owner = row['path'] if row.get('type') == 'disk' else disk
            flat.append((row, owner)); visit(row.get('children', []), owner)
    visit(lsblk)
    data_rows = [r for r, _ in flat if r.get('path') == capture['data_realpath'] and
                 r.get('type') == 'disk' and r.get('serial') == serial]
    root_mount = capture.get('root_mount', {})
    sysroot_mount = capture.get('sysroot_mount', {})
    root_mount_source = root_mount.get('source', '').split('[', 1)[0]
    sysroot_source = sysroot_mount.get('source', '').split('[', 1)[0]
    root_majmin = (sysroot_mount if root_mount_source == 'composefs' else root_mount).get('maj_min')
    root_source = (sysroot_mount if root_mount_source == 'composefs' else root_mount).get('resolved_source')
    root_rows = [(r, owner) for r, owner in flat if
                 (root_majmin and r.get('maj:min') == root_majmin) or
                 (root_source and r.get('path') == root_source)]
    roots = {owner for _, owner in root_rows if owner}
    require(len(data_rows) == 1 and len(roots) == 1 and data_rows[0]['path'] not in roots and
            int(data_rows[0].get('size', 0)) == 10 * 1024**3,
            'Guest OS/data disk geometry or identity is ambiguous')
    pvs = capture.get('pvs', {}).get('report', [{}])[0].get('pv', [])
    lab = [p for p in pvs if p.get('vg_name', '').strip() == 'labvg']
    require(len(lab) == len(pvs) == 1 and lab[0].get('pv_name', '').strip() == capture['data_realpath'],
            'labvg must have exactly one PV on its owned data disk')
    require(all(p.get('pv_name', '').strip() == capture['data_realpath'] and
                p.get('vg_name', '').strip() == 'labvg' for p in pvs),
            'An OS or unrelated disk is an LVM physical volume')
    vgs = capture.get('vgs', {}).get('report', [{}])[0].get('vg', [])
    require(len(vgs) == 1 and vgs[0].get('vg_name', '').strip() == 'labvg' and
            int(vgs[0].get('pv_count', 0)) == 1,
            'Guest VG set is not exactly the single owned labvg')
    lvs = capture.get('lvs', {}).get('report', [{}])[0].get('lv', [])
    pool_name = 'thin-pool-1'
    pools = [v for v in lvs if v.get('lv_name', '').strip('[]') == pool_name and
             v.get('segtype', '').strip() == 'thin-pool']
    require(len(pools) == 1 and pools[0].get('vg_name', '').strip() == 'labvg',
            'Guest labvg does not have exactly the expected thin pool')
    for lv in lvs:
        name = lv.get('lv_name', '').strip()
        require(lv.get('vg_name', '').strip() == 'labvg',
                'A logical volume is outside the owned labvg')
        segtype = lv.get('segtype', '').strip()
        devices = lv.get('devices', '').strip()
        if segtype == 'thin-pool' and name == pool_name:
            # LVM reports the public pool against its internal data LV.
            require(devices.split('(', 1)[0].strip('[]') == pool_name + '_tdata',
                    'Thin-pool device chain differs from the expected internal data LV')
        elif segtype == 'thin':
            require(lv.get('pool_lv', '').strip() == pool_name,
                    'Thin logical volume is not in the expected thin pool')
        elif name in ('[' + pool_name + '_tdata]', '[' + pool_name + '_tmeta]', '[lvol0_pmspare]'):
            require(segtype == 'linear' and capture['data_realpath'] in devices,
                    'Internal thin-pool data/metadata is not on the owned disk')
        else:
            require(False, 'Unexpected logical-volume type or pool relationship')
    thin_volumes = [v for v in lvs if v.get('segtype', '').strip() == 'thin']
    actual_names = [v.get('lv_name', '').strip() for v in thin_volumes]
    require(len(actual_names) == len(set(actual_names)) and set(actual_names) == set(expected_handles),
            'Current thin volumes differ from the exact preserved CSI volume handles')
    return {'hostname': planned['hostname'], 'system_uuid': planned['uuid'],
            'node_boot_id': capture['boot_id'], 'policy_sha256': capture['policy_sha256'],
            'root_disk_path': next(iter(roots)), 'data_disk_path': data_rows[0]['path'],
            'data_serial': serial, 'labvg_pv': lab[0]['pv_name'].strip(), 'pv_count': len(pvs)}
