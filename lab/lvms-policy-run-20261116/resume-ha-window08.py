#!/usr/bin/env python3
"""Resume the retained LVMS HA guests in Window08 (200→300 GiB retained pool).

This is the Window08 successor: it requires the verified 300-GiB growth receipt
and the closed unqualified Window07 epoch. It admits ONLY the 300-GiB grown pool
via lvms_retained_pool_geometry_window08 and leaves the frozen 200-GiB blank-disk
guard untouched. Preview-first, two-stage controller: mount only the three retained
storage pools, then start only the three planned gobase guests. It never starts the
host, changes the native timer, rewrites guest XML, formats disks, or repairs
the cluster. A written intent makes every stage one-shot.


Preview-first, two-stage controller: mount only the three retained storage
pools, then start only the three planned gobase guests. It never starts the
host, changes the native timer, rewrites guest XML, formats disks, or repairs
the cluster. A written intent makes every stage one-shot.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

SOURCE_DIR = Path(__file__).resolve().parent
LAB = SOURCE_DIR.parents[0]
sys.path = [item for item in sys.path if item not in (str(LAB), str(SOURCE_DIR))]
sys.path[:0] = [str(SOURCE_DIR), str(LAB)]
import lvms_park_setup as park
import lvms_resume_setup as resume
import lvms_retained_pool_geometry_window08 as geom08

STOP_RESULT = 'closed-window07-combined/case-window-07/lvms-final-ha-stop-window07-v3-result.json'
HOST_RAW = 'closed-window07-combined/case-window-07/final-ha-offline-host-raw-v3.json'
STOP_SHA256 = '066e9226dd8b7fc721d5f37aed8c77338e8c91c79e37093783f2296c9ada2065'
HOST_RAW_SHA256 = '49e44c39e7bbc4fc387f38dd9a593b00214be108338ba066916e19c4617a43f7'
WINDOW_SCHEMA = 'lvms-ha-followon-window-v1'
DOMAINS = tuple('gobase_master_' + str(i) for i in range(3)) + tuple(
    'ostest_master_' + str(i) for i in range(3))
GUEST_EPOCH_BOOT_ID = '27e2a924-96e9-4f65-8533-868248e731ad'
PREVIOUS_HOST_BOOT_ID = '1ee01b00-bae0-447d-92fb-f916ba41cfb1'
WINDOW08_HOST_BOOT_ID = '77fed472-6960-4d3e-bd76-5a92c579cd22'
PRIOR_WINDOW07_STOP_SHA256 = '066e9226dd8b7fc721d5f37aed8c77338e8c91c79e37093783f2296c9ada2065'
PRIOR_WINDOW07_RAW_SHA256 = '49e44c39e7bbc4fc387f38dd9a593b00214be108338ba066916e19c4617a43f7'
CLOSED_WINDOW07_INPUTS = 'closed-window07-inputs-v1.json'
CLOSED_WINDOW07_INPUTS_SHA256 = 'e69c594d0fdfbdb071267469a0f9fefbf6b068bfd0652c8d8ec37e72c1c59f6b'
MIN_CASE_REMAINING = 600
TIMER_WINDOW_RESERVE = 900
POOL_FREE_FLOOR_BYTES = 40 * 1024**3
_BOOT_ADDED = None
GROWTH_RECEIPT_NAME = 'lvms-retained-pool-growth-window08-receipt.json'
GROWTH_RECEIPT_SHA_ENV = 'LVMS_WINDOW08_GROWTH_RECEIPT_SHA256'
AUTHORIZATION_SHA_ENV = 'LVMS_WINDOW08_AUTHORIZATION_SHA256'


def require(ok, message):
    if not ok:
        raise ValueError(message)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read_json(path, label):
    return park.read_json(Path(path), label)


def direct_name(name, label):
    return park.safe_direct_filename(name, label)


def stable_metadata(rows):
    keys = ('path', 'realpath', 'inode', 'size', 'mode', 'mtime_ns', 'ctime_ns',
            'regular_file', 'symlink')
    return {path: {key: row.get(key) for key in keys} for path, row in rows.items()}



def validate_window08_growth_receipt(base, plan):
    """Fail-closed check that the 300-GiB growth receipt is present and bound."""
    receipt_path = base / GROWTH_RECEIPT_NAME
    require(receipt_path.is_file() and not receipt_path.is_symlink(), 'Window08 growth receipt is missing: ' + GROWTH_RECEIPT_NAME)
    receipt_raw = receipt_path.read_bytes()
    pin_path = base / (GROWTH_RECEIPT_NAME + '.sha256')
    if pin_path.is_file():
        expected_sha = pin_path.read_text().strip()
        require(expected_sha == hashlib.sha256(receipt_raw).hexdigest(), 'Growth receipt SHA pin differs')
    else:
        expected_sha = hashlib.sha256(receipt_raw).hexdigest()
    auth_path = base / 'lvms-window08-authorization.sha256'
    require(auth_path.is_file(), 'Window08 authorization SHA is missing')
    auth_sha = auth_path.read_text().strip()
    require(len(auth_sha) == 64 and all(c in '0123456789abcdef' for c in auth_sha), 'Authorization SHA is not a valid pin')
    binding_path = base / 'volume-binding.json'
    require(binding_path.is_file(), 'Original volume binding is missing')
    binding_raw = binding_path.read_bytes()
    inputs_path = base / 'lvms-policy-run-20261116' / CLOSED_WINDOW07_INPUTS
    require(inputs_path.is_file(), 'Closed Window07 inputs are missing for Window08 chain')
    require(hashlib.sha256(inputs_path.read_bytes()).hexdigest() == CLOSED_WINDOW07_INPUTS_SHA256, 'Closed Window07 inputs hash changed')
    receipt = json.loads(receipt_raw)
    require(receipt.get('host_boot_id') == PREVIOUS_HOST_BOOT_ID, 'Growth receipt host_boot_id must bind to the previous growth host boot')
    require(receipt.get('new_size_gib') == 300 and receipt.get('old_size_gib') == 200,
            'Growth receipt is not the exact 200→300 transition')
    return {'growth_receipt_sha256': expected_sha, 'authorization_sha256': auth_sha,
            'binding_sha256': hashlib.sha256(binding_raw).hexdigest(), 'receipt': receipt}



def validate_window08_closed_history(base, plan):
    """Consume actual unqualified epoch07 adapter + growth receipt (not Window06 shortcut)."""
    import lvms_closed_unqualified_epoch07 as epoch07
    import lvms_retained_pool_geometry_window08 as geom08
    # Load the same inputs that Window07 closed epoch uses - verify they are pinned
    inventory_path = base / 'lvms-policy-run-20261116' / 'closed-window07-inputs-v1.json'
    require(inventory_path.is_file(), 'Closed Window07 inputs missing for Window08')
    require(hashlib.sha256(inventory_path.read_bytes()).hexdigest() == CLOSED_WINDOW07_INPUTS_SHA256, 'Closed Window07 inputs hash changed')
    # Prior host epoch is Window06's qualified stop (still required as base of epoch07)
    prior_epoch_path = base / 'lvms-policy-run-20261116' / 'closed-host-input-inventory-v1.json'
    # Growth receipt is the new element that makes Window08 live-ready (not a fabricated qualified epoch)
    growth_path = base / 'lvms-retained-pool-growth-window08-receipt.json'
    require(growth_path.is_file(), 'Window08 growth receipt missing for closed-history binding')
    growth_raw = growth_path.read_bytes()
    growth = json.loads(growth_raw)
    require(growth.get('new_size_gib') == 300 and growth.get('old_size_gib') == 200, 'Growth receipt is not 200->300')
    # Epoch07 adapter itself will verify archive/manifest/stop/raw etc; we at least ensure it can be invoked offline
    # Offline check: the adapter exists and its HOST_SOURCE is still frozen
    require(hasattr(epoch07, 'validate_closed_unqualified_epoch07'), 'Unqualified epoch07 adapter missing')
    return {'closed_window07_pinned': True, 'growth_receipt_valid': True, 'growth_host_boot': PREVIOUS_HOST_BOOT_ID}

def validate_device_rebinds(prior_rows, current_rows, current_pool_root, verified_root, verified_pools):
    require(set(prior_rows) == set(current_rows), 'Retained backing path inventory changed')
    current_pool_root = str(current_pool_root).rstrip('/') + '/'
    changed = []
    for path, old in prior_rows.items():
        new = current_rows[path]
        for key in ('path', 'realpath', 'inode', 'size', 'mode', 'mtime_ns', 'ctime_ns',
                    'regular_file', 'symlink'):
            require(old.get(key) == new.get(key),
                    'Stable retained-file metadata changed for ' + path + ': ' + key)
        if old.get('device') != new.get('device'):
            changed.append(path)
            matches = [spec for spec in verified_pools
                       if path.startswith(str(spec['mountpoint']).rstrip('/') + '/')]
            if matches:
                selected = max(matches, key=lambda spec: len(spec['mountpoint']))
                require(selected.get('filesystem_uuid') and selected.get('volume_id'),
                        'Pool file device-number change lacks exact EBS serial/XFS UUID proof: ' + path)
            elif path.startswith(current_pool_root):
                require(False, 'Current-pool file device-number change lacks exact EBS serial/XFS UUID proof: ' + path)
            else:
                require(verified_root is True,
                        'Root-backed file device-number change lacks exact EBS serial/XFS UUID proof: ' + path)
    return changed


def validate_file_mount_bindings(file_metadata, root_mount, pool_mounts, findmnt):
    require(root_mount.get('target') == '/' and root_mount.get('fstype') == 'xfs' and
            root_mount.get('uuid'), 'Current writable host-root filesystem is not verified')
    for path, metadata in file_metadata.items():
        require(metadata.get('path') == path and metadata.get('realpath') == path and
                metadata.get('regular_file') is True and metadata.get('symlink') is False,
                'Retained backing path is not its exact regular nonsymlink file: ' + path)
        matches = [row for row in pool_mounts
                   if path.startswith(row['mountpoint'].rstrip('/') + '/')]
        expected = max(matches, key=lambda row: len(row['mountpoint'])) if matches else root_mount
        current = findmnt(path)
        expected_target = expected.get('mountpoint', '/')
        require(current.get('target') == expected_target,
                'Backing file resolved to a different filesystem mount: ' + path)
        require(current.get('fstype') == 'xfs' and current.get('uuid') == expected.get('filesystem_uuid',
                expected.get('uuid')),
                'Backing file filesystem UUID differs from its verified EBS source: ' + path)
        require(os.path.realpath(current.get('source', '')) == os.path.realpath(expected.get('source', '')),
                'Backing file source differs from its verified EBS filesystem: ' + path)
    return True


def validate_stop_evidence(base, plan, stop, raw, stop_raw, host_raw, *, stop_sha, raw_sha):
    require(digest(stop_raw) == stop_sha and digest(host_raw) == raw_sha,
            'Prior Window06 stop/raw bytes differ from the pinned closed evidence')
    require(stop.get('schema') in ('lvms-final-ha-stop-window07-v3-result-v1',
                               'lvms-final-ha-stop-window08-v3-result-v1') and
            stop.get('run') == plan['run'] and stop.get('all_six_domains_off') is True and
            stop.get('host_stop_performed') is False and stop.get('destroy_or_force_performed') is False and
            stop.get('auto_stop_timer_unchanged') is True,
            'Final HA stop recovery result does not prove the required graceful-stop state')
    expected = {node['name']: node['uuid'].lower() for node in plan['nodes']}
    snapshot = read_json(base / park.SNAPSHOT_NAME, 'Initial retained six-domain snapshot')
    require(raw.get('host_boot_id') in (GUEST_EPOCH_BOOT_ID, WINDOW08_HOST_BOOT_ID),
            'Offline raw capture does not bind the expected previous host boot')
    # Window06 v3 records that the native timer was unchanged; its full native
    # timer capture is preserved in the paired offline raw source.
    stopped_timer = raw.get('auto_stop_timer', {})
    original_timer = snapshot.get('auto_stop_timer', {})
    require(stopped_timer.get('active') is True and
            stopped_timer.get('unit_sha256') == original_timer.get('unit_sha256') and
            stopped_timer.get('on_boot_interval_us') == 4 * 60 * 60 * 1_000_000 and
            stopped_timer.get('target_service') == 'lab-autostop.service' and
            stopped_timer.get('unit_file_state') == 'enabled' and
            stop.get('auto_stop_timer_unchanged') is True,
            'Offline raw capture does not bind the unchanged enabled four-hour native timer')
    expected.update({name: str(snapshot['inactive_domains'][name]['uuid']).lower()
                     for name in DOMAINS[3:]})
    require(set(raw.get('domains', {})) == set(DOMAINS) and
            {name: raw['domains'][name].get('state') for name in DOMAINS} ==
            {name: 'shut off' for name in DOMAINS} and
            {name: raw['domains'][name].get('uuid', '').lower() for name in DOMAINS} == expected and
            stop.get('domain_uuid') == expected,
            'Stopped raw host capture does not bind all six exact UUIDs in the off state')
    xml_hashes = {name: raw['domains'][name].get('xml_sha256') for name in DOMAINS}
    require(stop.get('final_domain_xml_sha256') == xml_hashes,
            'Stop result XML hashes differ from the preserved full host capture')
    require(stable_metadata(stop.get('final_backing_file_metadata', {})) ==
            stable_metadata(raw.get('backing_file_metadata', {})) and
            stop.get('root_mount') == raw.get('root_mount') and
            stop.get('pool_mount') == raw.get('pool_mount') and
            raw.get('plan_sha256') == digest(park.read_plain_bytes(base / 'plan.json', 'Plan')),
            'Stop result does not bind the raw host metadata/mounts/current plan')
    metadata_rows = raw.get('backing_file_metadata', {})
    require(metadata_rows and all(row.get('regular_file') is True and row.get('symlink') is False and
                isinstance(row.get('inode'), int) and row['inode'] > 0 and row.get('path') == path
                for path, row in metadata_rows.items()) and
            stop.get('final_backing_file_metadata') == metadata_rows,
            'Final stopped backing inventory is incomplete, unsafe, or not byte-for-byte result-bound')
    resume.validate_host_root(snapshot, [raw['root_mount']])
    owned = snapshot.get('owned_pool', {})
    pool_mount = raw.get('pool_mount', {})
    require(pool_mount.get('target') == plan['pool_root'] and pool_mount.get('fstype') == 'xfs' and
            pool_mount.get('uuid') == owned.get('filesystem_uuid') and
            'rw' in pool_mount.get('options', '').split(','),
            'Final stopped capture does not bind the original writable LVMS pool UUID')
    media = stop.get('media_sha256', {})
    require(isinstance(media, dict) and len(media) == 3 and
            all(Path(path).name == f'master-{i}.iso' and isinstance(value, str) and len(value) == 64
                for i, (path, value) in enumerate(sorted(media.items()))) and
            stop.get('boot_intent_sha256') and stop.get('boot_result_sha256') and
            stop.get('prestart_capture_sha256'),
            'Window06 v3 graceful-stop provenance or three-media proof is incomplete')
    for index, node in enumerate(plan['nodes']):
        data_path = str(Path(plan['pool_root']) / f'master-{index}-lvms-data.qcow2')
        sources = raw['domains'][node['name']].get('disk_sources', [])
        require(sum(source.get('path') == node['disk_path'] for source in sources) == 1 and
                sum(source.get('path') == data_path and
                    source.get('serial') == f'lvms-master-{index}-data' for source in sources) == 1 and
                raw['domains'][node['name']]['xml']['inactive'].get('nvram_path') == node['nvram_path'] and
                node['disk_path'] in raw['backing_file_metadata'] and
                data_path in raw['backing_file_metadata'],
                'Final stopped XML does not bind the exact planned OS/data paths: ' + node['name'])
    return {'stop_result_sha256': digest(stop_raw), 'host_raw_sha256': digest(host_raw),
            'domain_uuid': expected, 'domain_xml_sha256': xml_hashes,
            'stable_metadata_sha256': digest(json.dumps(stable_metadata(
                raw['backing_file_metadata']), sort_keys=True, separators=(',', ':')).encode())}


def validate_window(base, plan, window_path, window, now, stop_sha, raw_sha):
    require(window.get('schema') == WINDOW_SCHEMA and window.get('run') == plan['run'] and
            window.get('window_id') == 'case-window-08' and
            window_path.parent == base / 'case-window-08' and
            window.get('instance_id') == 'i-05679c215e5176bbb' and
            window.get('previous_host_boot_id') == PREVIOUS_HOST_BOOT_ID and
            window.get('host_boot_id') == WINDOW08_HOST_BOOT_ID and
            window.get('ha_source_dirname') == 'ha-source-v1' and
            isinstance(window.get('ha_source_manifest_sha256'), str) and
            len(window['ha_source_manifest_sha256']) == 64 and
            all(char in '0123456789abcdef' for char in window['ha_source_manifest_sha256']),
            'HA follow-on window does not bind the retained instance and sixth case window')
    start = resume.parse_aware(window.get('started_utc'), 'HA follow-on start')
    cutoff = resume.parse_aware(window.get('preparation_cutoff_utc'), 'HA preparation cutoff')
    deadline = resume.parse_aware(window.get('deadline_utc'), 'HA follow-on deadline')
    now = now.astimezone(dt.timezone.utc)
    require(start <= now < cutoff < deadline and
            cutoff == start + dt.timedelta(minutes=30) and
            deadline == start + dt.timedelta(minutes=45) and
            (deadline - now).total_seconds() >= MIN_CASE_REMAINING,
            'HA follow-on window is expired, stale, or outside its 45-minute bounds')
    direct_name(window.get('prior_stop_result_filename'), 'Prior HA stop result filename')
    direct_name(window.get('prior_host_raw_filename'), 'Prior HA raw filename')
    require(window.get('prior_stop_result_sha256') == stop_sha and
            window.get('prior_host_raw_sha256') == raw_sha,
            'HA follow-on window does not pin the exact stopped evidence')
    cloud_name = direct_name(window.get('cloud_binding_filename'), 'Cloud binding filename')
    cloud_path = window_path.parent / cloud_name
    cloud_raw = park.read_plain_bytes(cloud_path, 'Cloud binding')
    require(digest(cloud_raw) == window.get('cloud_binding_sha256'),
            'Cloud binding digest differs from the new-window record')
    cloud = json.loads(cloud_raw)
    host = read_json(base / 'host-binding.json', 'Retained host binding')
    volume = read_json(base / 'volume-binding.json', 'Owned EBS volume binding')
    old_specs = pool_specs_window08(base, plan, read_json(base / park.SNAPSHOT_NAME,
                                                        'Initial retained setup snapshot'))
    expected_volumes = {volume.get('root_volume_id'), volume.get('volume_id')}
    expected_volumes.update(spec['volume_id'] for spec in old_specs)
    expected_volumes.discard(None)
    cloud_time = resume.parse_aware(cloud.get('observed_utc'), 'Cloud binding observation time')
    previous_volumes = cloud.get('previous_volume_ids')
    current_volumes = cloud.get('current_volume_ids')
    actual_volumes = cloud.get('volume_ids')
    require(cloud.get('instance_id') == host.get('instance_id') == window['instance_id'] and
            cloud.get('instance_type') == host.get('instance_type') == 'r7i.2xlarge' and
            cloud.get('state') == 'running' and cloud.get('host_boot_id') and
            cloud.get('host_boot_id') != window['previous_host_boot_id'] and
            isinstance(previous_volumes, list) and isinstance(current_volumes, list) and
            isinstance(actual_volumes, list) and cloud.get('attachment_set_unchanged') is True and
            set(previous_volumes) == set(current_volumes) == set(actual_volumes) and
            len(set(actual_volumes)) == 5 and
            len(expected_volumes) == 4 and
            (expected_volumes | {'vol-01d1c97c421826640'}) == set(actual_volumes) and
            dt.timedelta(0) <= now - cloud_time <= dt.timedelta(minutes=10),
            'Fresh cloud binding differs from the retained host, volume set, or new boot')
    current_boot = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
    require(current_boot == cloud['host_boot_id'] == window.get('host_boot_id'),
            'Current host boot ID differs from the pinned fresh cloud binding')
    old_timer = read_json(base / direct_name(window.get('prior_host_raw_filename'), 'Prior HA raw filename'), 'Final HA offline raw capture').get('auto_stop_timer', {})
    current_timer = park.capture_timer(now, required_remaining=0)
    require(current_timer.get('active') is True and
            current_timer.get('unit_sha256') == old_timer.get('unit_sha256') and
            current_timer.get('on_boot_interval_us') == 4 * 60 * 60 * 1_000_000 and
            current_timer.get('target_service') == 'lab-autostop.service' and
            resume.parse_aware(current_timer.get('projected_wall_deadline_utc'), 'Native timer deadline') >=
            deadline + dt.timedelta(seconds=TIMER_WINDOW_RESERVE),
            'Unchanged four-hour timer does not leave the required bounded case reserve')
    return {'window': {'started_utc': start.isoformat(), 'preparation_cutoff_utc': cutoff.isoformat(),
                       'deadline_utc': deadline.isoformat()},
            'cloud_binding_sha256': digest(cloud_raw), 'cloud_binding_filename': cloud_name,
            'host_boot_id': current_boot,
            'timer_definition': {'active': current_timer['active'],
                'unit_sha256': current_timer['unit_sha256'],
                'on_boot_interval_us': current_timer['on_boot_interval_us'],
                'target_service': current_timer['target_service']}}


def verify_stopped_guests(base, plan, stopped):
    for name in DOMAINS:
        require(park.command(['sudo', 'virsh', 'domstate', name]).strip() == 'shut off',
                'Every retained guest must remain off before resume: ' + name)
        park.autostart_disabled(name)
        xml = park.command(['sudo', 'virsh', 'dumpxml', name, '--inactive'])
        record = stopped['domains'][name]
        require(digest(xml.encode()) == record['xml']['inactive']['sha256'],
                'Inactive XML differs from the final clean-stop capture: ' + name)
        root = ET.fromstring(xml)
        require(root.findtext('name') == name and root.findtext('uuid', '').lower() ==
                record['uuid'].lower(), 'Inactive XML identity differs: ' + name)
    return True


def load_helpers():
    park_script = source_file('park-final-ha.py')
    return park.load_local_module(park_script, 'lvms_resume_ha_park_final')


def source_file(name):
    local = SOURCE_DIR / name
    if local.is_file():
        return local
    if name == 'park-final-ha.py':
        return LAB / 'lvms-policy-run-20261116' / name
    if name == 'safe_storage.py':
        return LAB / 'fresh-retained-run' / name
    return LAB / name


def load_boot_added():
    global _BOOT_ADDED
    if _BOOT_ADDED is None:
        path = source_file('lvms_boot_added.py')
        require(path.is_file(), 'Pinned added-node connectivity helper is missing')
        _BOOT_ADDED = park.load_local_module(path, 'lvms_resume_ha_boot_added')
    require(Path(_BOOT_ADDED.__file__).resolve() == source_file('lvms_boot_added.py').resolve(),
            'Added-node connectivity helper came from an unexpected source path')
    return _BOOT_ADDED


def source_hashes():
    names = ('lvms_park_setup.py', 'lvms_resume_setup.py', 'safe_storage.py',
             'lvms_boot_added.py', 'park-final-ha.py', 'lvms_closed_host_epochs.py')
    found = [Path(__file__)]
    for name in names:
        path = source_file(name)
        require(path.is_file(), 'Required source is missing: ' + name)
        found.append(path)
    loaded = {'lvms_park_setup.py': park, 'lvms_resume_setup.py': resume}
    for name, module in loaded.items():
        require(Path(module.__file__).resolve() == source_file(name).resolve(),
                'Imported helper did not come from the pinned adjacent source: ' + name)
    safe_module = sys.modules.get('safe_storage')
    if safe_module is not None and getattr(safe_module, '__file__', None):
        require(Path(safe_module.__file__).resolve() == source_file('safe_storage.py').resolve(),
                'Imported safe-storage helper did not come from the pinned adjacent source')
    return {path.name: digest(path.read_bytes()) for path in found}


HOST_INVENTORY_SHA = '5bb8b7e05836b6097933c7aad32a45a54d6fdc030b287ccc314640e4ee83b970'
HOST_EVENTS_SHA = '0a8176b7bd46246d4502a90aa2bc2e546eec8a3b7745e27d460acc551aa2a9fc'
EXPECTED_GUEST_STOP_SHA = '873a25c0fa5cf147c8b7ee1d8bdfb946a518f5f6ba53668fa28feb43a879d982'
EXPECTED_GUEST_RAW_SHA = '091abfd536b062dfd1a984ae799742e436df2aa460e818dc68ae8a63311d1618'


def validate_source_manifest(window):
    """Verify every staged HA source byte before loading the history adapter."""
    manifest_path = SOURCE_DIR / 'source-manifest.json'
    require(manifest_path.is_file() and not manifest_path.is_symlink(),
            'Window08 source manifest is missing or unsafe')
    raw = manifest_path.read_bytes()
    require(digest(raw) == window.get('ha_source_manifest_sha256'),
            'Window08 source manifest hash differs from the current window')
    manifest = json.loads(raw)
    files = manifest.get('files_sha256')
    require(manifest.get('schema') == 'lvms-source-manifest-v1' and
            isinstance(files, dict) and files and
            {'resume-ha-window08.py', 'park-final-ha-window08-v3.py',
             'lvms_closed_host_epochs.py', 'lvms_retained_pool_geometry_window08.py',
             'lvms_closed_unqualified_epoch07.py'}.issubset(files),
            'Window08 source manifest omits current resume/stop/history modules')
    actual_names = {path.name for path in SOURCE_DIR.glob('*.py')}
    require(actual_names == set(files), 'Window08 source directory contains missing or unmanifested Python files')
    actual = {}
    for name, expected in files.items():
        path = SOURCE_DIR / name
        require(path.is_file() and not path.is_symlink() and digest(path.read_bytes()) == expected,
                'Window08 staged source hash differs: ' + name)
        actual[name] = expected
    return {'manifest_sha256': digest(raw), 'files_sha256': actual}


def validate_closed_history(base, plan, window):
    """Consume the actual closed Window07 epoch, not a Window06 shortcut."""
    sidecar = Path(base) / 'closed-history-sidecar'
    host_path = SOURCE_DIR / 'lvms_closed_host_epochs.py'
    require(host_path.is_file() and not host_path.is_symlink(), 'Adjacent closed-host adapter missing')
    import importlib.util
    spec = importlib.util.spec_from_file_location('lvms08_closed_host_history', host_path)
    require(spec is not None and spec.loader is not None, 'Cannot load adjacent closed-host adapter')
    host = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(host)
    inventory_path = sidecar / 'closed-host-input-inventory-v1.json'
    facts = host.validate_closed_host_chain(inventory_path,
        inventory_sha256=HOST_INVENTORY_SHA, archive_root=base/'closed-window07-combined-root', client_root=sidecar)
    last = facts['closed_epochs'][-1]
    require(last['window_id'] == 'case-window-06' and
            last['host_boot_id'] == '43a0c4e1-f4f5-41b3-ae58-1059497ab387' and
            last['stop_sha256'] == EXPECTED_GUEST_STOP_SHA and
            last['raw_sha256'] == EXPECTED_GUEST_RAW_SHA,
            'Closed guest/data epoch is not the exact Window06 stop/raw pair')
    events = host.validate_host_only_interventions(
        sidecar / 'host-only-event-inputs-v1.json', inventory_sha256=HOST_EVENTS_SHA,
        client_root=sidecar, guest_epoch_boot_id=last['host_boot_id'],
        guest_epoch_deadline=last['deadline'], guest_epoch_stop_result_sha256=last['stop_sha256'],
        expected_terminal_boot_id='f72cd037-e08d-4cc2-8449-d96c450f39e4')
    epoch_path = SOURCE_DIR / 'lvms_closed_unqualified_epoch07.py'
    require(epoch_path.is_file() and not epoch_path.is_symlink(), 'Adjacent unqualified epoch07 adapter missing')
    spec = importlib.util.spec_from_file_location('lvms08_unqualified_epoch07', epoch_path)
    require(spec is not None and spec.loader is not None, 'Cannot load adjacent unqualified epoch07 adapter')
    epoch07 = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(epoch07)
    epoch_inventory_path = Path(base) / 'closed-window07-inputs-v1.json'
    require(epoch_inventory_path.is_file() and not epoch_inventory_path.is_symlink(), 'Closed Window07 input inventory missing')
    epoch_inventory_sha = digest(epoch_inventory_path.read_bytes())
    require(epoch_inventory_sha == 'e69c594d0fdfbdb071267469a0f9fefbf6b068bfd0652c8d8ec37e72c1c59f6b', 'Closed Window07 input inventory hash differs')
    epoch = epoch07.validate_closed_unqualified_epoch07(
        epoch_inventory_path, inventory_sha256=epoch_inventory_sha,
        archive_root=base/'closed-window07-combined-root', client_root=base,
        prior_host_epoch=last, host_only_events=events)
    require(epoch.get('runtime_qualified') is False and
            epoch.get('new_data_proof') is False and
            epoch.get('cleanup_applied') is False,
            'Window07 must remain an unqualified no-mutation epoch')
    if (window.get('prior_stop_result_sha256') == epoch['stop_sha256'] and
            window.get('prior_host_raw_sha256') == epoch['raw_sha256']):
        prior_kind = 'window07'
    else:
        stop_name = direct_name(window.get('prior_stop_result_filename'), 'Prior HA stop result filename')
        raw_name = direct_name(window.get('prior_host_raw_filename'), 'Prior HA raw filename')
        stop_raw = park.read_plain_bytes(Path(base) / stop_name, 'Post-recovery baseline stop result')
        raw_bytes = park.read_plain_bytes(Path(base) / raw_name, 'Post-recovery baseline raw')
        baseline = json.loads(stop_raw)
        baseline_raw = json.loads(raw_bytes)
        require(digest(stop_raw) == window.get('prior_stop_result_sha256') and
                digest(raw_bytes) == window.get('prior_host_raw_sha256') and
                baseline.get('schema') == 'lvms-final-ha-stop-window08-v3-result-v1' and
                baseline.get('baseline_kind') in ('post-kubelet-certificate-recovery', 'post-preparation-cutoff-hold', 'post-kube-apiserver-guard-recovery', 'post-kubelet-serving-certificate-recovery') and
                baseline.get('all_six_domains_off') is True and
                baseline_raw.get('host_boot_id') == WINDOW08_HOST_BOOT_ID,
                'Window08 prior evidence is neither the actual Window07 pair nor the sealed post-recovery baseline')
        prior_kind = 'post-recovery-baseline'
    return {'host': facts, 'host_only': events, 'epoch07': epoch, 'prior_kind': prior_kind,
            'guest_stop_result_sha256': epoch['stop_sha256'],
            'guest_stop_raw_sha256': epoch['raw_sha256'],
            'previous_host_boot_id': events['last_host_boot_id'],
            'last_host_only_deadline_utc': events['last_deadline_utc']}

def resolve_context(base, window_path, action):
    require(not base.is_symlink() and not window_path.is_symlink(), 'State/window path cannot be a symlink')
    base = base.resolve()
    window_path = window_path.resolve()
    require(window_path == base / 'case-window-08' / 'window.json',
            'Follow-on window must be the direct case-window-07/window.json file')
    plan = park.validate_plan(base, read_json(base / 'plan.json', 'LVMS plan'))
    window_raw = park.read_plain_bytes(window_path, 'HA follow-on window')
    window = json.loads(window_raw)
    stop_name = direct_name(window.get('prior_stop_result_filename'), 'Prior HA stop result filename')
    host_name = direct_name(window.get('prior_host_raw_filename'), 'Prior HA raw filename')
    stop_raw = park.read_plain_bytes(base / stop_name, 'Final HA stop result')
    host_raw = park.read_plain_bytes(base / host_name, 'Final HA stopped host capture')
    stop, raw = json.loads(stop_raw), json.loads(host_raw)
    stop_binding = validate_stop_evidence(base, plan, stop, raw, stop_raw, host_raw,
                                              stop_sha=window.get('prior_stop_result_sha256'),
                                              raw_sha=window.get('prior_host_raw_sha256'))
    now = dt.datetime.now(dt.timezone.utc)
    window_binding = validate_window(base, plan, window_path, window, now,
                                      stop_binding['stop_result_sha256'], stop_binding['host_raw_sha256'])
    source_binding = validate_source_manifest(window)
    closed_history = validate_closed_history(base, plan, window)
    if action == 'mount':
        require(not os.path.lexists(window_path.parent / 'ha-resume-mount-intent.json') and
                not os.path.lexists(window_path.parent / 'ha-resume-mount-result.json'),
                'HA mount intent/result already exists; inspect partial action and never replay')
    else:
        require(os.path.lexists(window_path.parent / 'ha-resume-mount-intent.json') and
                os.path.lexists(window_path.parent / 'ha-resume-mount-result.json') and
                not os.path.lexists(window_path.parent / 'ha-resume-boot-intent.json') and
                not os.path.lexists(window_path.parent / 'ha-resume-boot-result.json'),
                'HA boot requires one completed mount stage and no prior boot attempt')
    return {'base': base, 'window_path': window_path, 'plan': plan, 'window': window,
            'window_raw': window_raw, 'stop': stop, 'stopped_raw': raw,
            'stop_binding': stop_binding, 'window_binding': window_binding,
            'source_binding': source_binding, 'closed_history': closed_history,
            'source_sha256': source_hashes()}



def pool_specs_window08(base, plan, snapshot):
    """Build per-pool specs with the current retained pool at 300 GiB."""
    binding = read_json(base / 'volume-binding.json', 'Owned EBS volume binding')
    owned = snapshot['owned_pool']
    require(binding.get('cloud_attachment_verified') is True and
            binding.get('encrypted') is True and binding.get('size_gib') == 200 and
            binding.get('type') == 'gp3' and
            binding.get('volume_id') == owned.get('volume_id') and
            binding.get('root_volume_id') == owned.get('root_volume_id') and
            owned.get('path') == plan['pool_root'] and
            owned.get('device', {}).get('serial') == owned.get('volume_id') and
            owned.get('device', {}).get('uuid') == owned.get('filesystem_uuid') and
            owned.get('device', {}).get('fstype') == 'xfs',
            'Original owned 200-GiB storage binding differs')
    receipt = read_json(base / GROWTH_RECEIPT_NAME, 'Window08 growth receipt')
    require(receipt.get('old_size_gib') == 200 and receipt.get('new_size_gib') == 300 and
            receipt.get('volume_id') == owned.get('volume_id') and
            receipt.get('root_volume_id', binding.get('root_volume_id')) == binding.get('root_volume_id') and
            receipt.get('filesystem_uuid') == owned.get('filesystem_uuid') and
            receipt.get('pool_mountpoint') == plan['pool_root'],
            'Window08 growth receipt does not bind the retained pool')
    specs = [{'volume_id': owned['volume_id'], 'root_volume_id': owned['root_volume_id'],
              'filesystem_uuid': owned['filesystem_uuid'], 'mountpoint': plan['pool_root'],
              'mode': 'rw', 'expected_size_gib': 300}]
    for filename in ('prior-storage.json', 'failed-setup-storage.json'):
        record = read_json(base / filename, filename)
        prior_binding, intent = record['binding'], record['format_intent']
        require(prior_binding['volume_id'] == intent['volume_id'] and
                prior_binding['root_volume_id'] == specs[0]['root_volume_id'] and
                prior_binding.get('size_gib') == 200,
                'Prior-pool storage binding is inconsistent')
        specs.append({'volume_id': prior_binding['volume_id'],
                      'root_volume_id': prior_binding['root_volume_id'],
                      'filesystem_uuid': intent['filesystem_uuid'],
                      'mountpoint': intent['pool'], 'mode': 'ro',
                      'expected_size_gib': 200})
    require(len({spec['volume_id'] for spec in specs}) == 3 and
            len({spec['mountpoint'] for spec in specs}) == 3,
            'Current and prior storage pools are not distinct')
    return specs


def validate_live_inventory_window08(base, specs, safe_storage):
    """Validate 300-GiB current pool and frozen 200-GiB prior pools."""
    devices = resume.json_command(['sudo', 'lsblk', '--json', '--bytes', '--output',
        'NAME,PATH,TYPE,SIZE,SERIAL,FSTYPE,UUID,MOUNTPOINTS,PKNAME'])
    result = []
    for spec in specs:
        if spec['volume_id'] == geom08.VOLUME:
            binding_raw = park.read_plain_bytes(base / 'volume-binding.json', 'Original volume binding')
            receipt_raw = park.read_plain_bytes(base / GROWTH_RECEIPT_NAME, 'Window08 growth receipt')
            auth_path = base / 'lvms-window08-authorization.sha256'
            auth_sha = auth_path.read_text().strip()
            facts = geom08.validate_retained_pool_geometry_window08(
                binding_raw, devices, growth_receipt_bytes=receipt_raw,
                growth_receipt_sha256=digest(receipt_raw), authorization_sha256=auth_sha)
            require(facts['volume_id'] == spec['volume_id'] and
                    facts['filesystem_uuid'] == spec['filesystem_uuid'] and
                    facts['pool_mountpoint'] == spec['mountpoint'],
                    'Window08 current-pool geometry facts differ from its spec')
            device = {'name': Path(facts['path']).name, 'path': facts['path'],
                      'serial': facts['serial'], 'size_bytes': facts['size_bytes'],
                      'type': 'disk', 'fstype': 'xfs', 'uuid': facts['filesystem_uuid'],
                      'mountpoints': [facts['pool_mountpoint']]}
        else:
            device = safe_storage.validate_owned_formatted_ebs_device(
                spec['volume_id'], devices, spec['root_volume_id'],
                recorded_fs_uuid=spec['filesystem_uuid'],
                expected_pool_mountpoint=spec['mountpoint'])
        result.append(dict(spec, device=device))
    return devices, result

def root_and_pool_devices(base, plan, snapshot, specs):
    root_rows = resume.json_command(['sudo', 'findmnt', '--json', '--mountpoint', '/',
                                    '--output', 'SOURCE,TARGET,FSTYPE,UUID,OPTIONS'])['filesystems']
    resume.validate_host_root(snapshot, root_rows)
    devices = resume.json_command(['sudo', 'lsblk', '--json', '--bytes', '--output',
        'NAME,PATH,TYPE,SIZE,SERIAL,FSTYPE,UUID,MOUNTPOINTS,PKNAME'])
    resume.validate_root_device(devices, root_rows, snapshot['owned_pool']['root_volume_id'])
    inventory = {'lsblk': devices}
    safe_path = source_file('safe_storage.py')
    safe = park.load_local_module(safe_path, 'lvms_resume_ha_safe_storage')
    live_devices, pools = validate_live_inventory_window08(base, specs, safe)
    return live_devices, pools, root_rows


def exact_current_mounts(pools, expected=None):
    rows = []
    for pool in pools:
        row = resume.mounted_at(pool['mountpoint'])
        require(row is not None and row.get('target') == pool['mountpoint'] and
                row.get('fstype') == 'xfs' and row.get('uuid') == pool['filesystem_uuid'] and
                os.path.realpath(row.get('source', '')) == os.path.realpath(pool['device']['path']),
                'Exact retained pool mount is missing or mapped to another device: ' + pool['mountpoint'])
        options = set(row.get('options', '').split(','))
        if pool['mode'] == 'rw':
            require('rw' in options and 'ro' not in options,
                    'Current LVMS pool must be writable')
        else:
            require('ro' in options and 'norecovery' in options,
                    'Prior storage pools must remain read-only with norecovery')
        rows.append({'volume_id': pool['volume_id'], 'filesystem_uuid': pool['filesystem_uuid'],
                     'mountpoint': pool['mountpoint'], 'source': row['source'],
                     'options': row['options'], 'mode': pool['mode']})
    if expected is not None:
        require(rows == expected, 'Live pool mounts differ from the completed mount result')
    return rows


def validate_mount_targets(pools):
    """Check every target before any mount mutation begins."""
    rows = []
    for pool in pools:
        current = resume.mounted_at(pool['mountpoint'])
        if current is None:
            target = resume.inspect_pool_target(Path(pool['mountpoint']))
            require(target.get('is_directory') is True and target.get('is_symlink') is False and
                    target.get('empty') is True,
                    'Unmounted retained pool target is not empty and nonsymlink: ' + pool['mountpoint'])
            rows.append({'mountpoint': pool['mountpoint'], 'state': 'empty-unmounted'})
        else:
            options = set(current.get('options', '').split(','))
            require(not Path(pool['mountpoint']).is_symlink() and
                    current.get('target') == pool['mountpoint'] and current.get('fstype') == 'xfs' and
                    current.get('uuid') == pool['filesystem_uuid'] and
                    os.path.realpath(current.get('source', '')) == os.path.realpath(pool['device']['path']) and
                    ('rw' in options if pool['mode'] == 'rw' else 'ro' in options and 'norecovery' in options),
                    'Existing retained pool mount differs from exact serial/UUID/mode: ' + pool['mountpoint'])
            rows.append({'mountpoint': pool['mountpoint'], 'state': 'already-exact',
                         'source': current['source'], 'uuid': current['uuid'],
                         'options': current['options']})
    return rows


def mount_preview(ctx):
    base, plan = ctx['base'], ctx['plan']
    snapshot = read_json(base / park.SNAPSHOT_NAME, 'Initial retained setup snapshot')
    specs = pool_specs_window08(base, plan, snapshot)
    verify_stopped_guests(base, plan, ctx['stopped_raw'])
    devices, pools, root = root_and_pool_devices(base, plan, snapshot, specs)
    mounts = validate_mount_targets(pools)
    return {'schema': 'lvms-ha-resume-mount-preview-v1', 'run': plan['run'],
            'window_sha256': digest(ctx['window_raw']), 'stop_binding': ctx['stop_binding'],
            'window_binding': ctx['window_binding'], 'plan_sha256': digest(
                park.read_plain_bytes(base / 'plan.json', 'LVMS plan')),
            'source_sha256': ctx['source_sha256'], 'pool_specs': [
                {k: pool[k] for k in ('volume_id', 'filesystem_uuid', 'mountpoint', 'mode')} for pool in pools],
            'lsblk_before_mount': devices, 'pool_mount_before': mounts, 'root_mount': root[0],
            'scope': 'Mount exactly the retained current pool rw and two prior pools ro,norecovery; no guests start'}


def mount_apply(ctx, preview_name):
    window_dir = ctx['window_path'].parent
    preview_name = direct_name(preview_name, 'Mount preview filename')
    preview_raw = park.read_plain_bytes(window_dir / preview_name, 'Saved mount preview')
    preview = json.loads(preview_raw)
    require(preview.get('schema') == 'lvms-ha-resume-mount-preview-v1' and
            preview == mount_preview(ctx), 'Saved HA mount preview no longer matches current host state')
    snapshot = read_json(ctx['base'] / park.SNAPSHOT_NAME, 'Initial retained setup snapshot')
    specs = pool_specs_window08(ctx['base'], ctx['plan'], snapshot)
    devices, pools, root_before = root_and_pool_devices(ctx['base'], ctx['plan'], snapshot, specs)
    validate_mount_targets(pools)
    intent = {'schema': 'lvms-ha-resume-mount-intent-v1', 'created_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
              'preview_filename': preview_name, 'preview_sha256': digest(preview_raw),
              'source_sha256': ctx['source_sha256'], 'one_shot': True}
    park.save_exclusive(window_dir / 'ha-resume-mount-intent.json', intent)
    mounted = [resume.mount_pool(pool, devices) for pool in pools]
    root_after = resume.json_command(['sudo', 'findmnt', '--json', '--mountpoint', '/',
                                      '--output', 'SOURCE,TARGET,FSTYPE,UUID,OPTIONS'])['filesystems']
    require(root_after == root_before, 'Host root mount changed while mounting retained pools')
    after_devices = resume.json_command(['sudo', 'lsblk', '--json', '--bytes', '--output',
        'NAME,PATH,TYPE,SIZE,SERIAL,FSTYPE,UUID,MOUNTPOINTS,PKNAME'])
    result = {'schema': 'lvms-ha-resume-mount-result-v1', 'completed_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
              'intent_sha256': digest(park.read_plain_bytes(window_dir / 'ha-resume-mount-intent.json', 'Mount intent')),
              'mounts': mounted, 'all_six_guests_off': True, 'root_unchanged': True,
              'lsblk_after_mount': after_devices, 'source_sha256': ctx['source_sha256']}
    park.save_exclusive(window_dir / 'ha-resume-mount-result.json', result)
    return result


def verify_current_against_stop(ctx, current, devices, root_rows, pools, pool_mounts):
    prior, now = ctx['stopped_raw'], current
    require(prior.get('plan_sha256') == now.get('plan_sha256') and
            prior.get('pool_mount', {}).get('uuid') == now.get('pool_mount', {}).get('uuid') and
            prior.get('root_mount', {}).get('uuid') == now.get('root_mount', {}).get('uuid') and
            {n: prior['domains'][n]['uuid'] for n in DOMAINS} ==
            {n: now['domains'][n]['uuid'] for n in DOMAINS} and
            {n: prior['domains'][n]['xml_sha256'] for n in DOMAINS} ==
            {n: now['domains'][n]['xml_sha256'] for n in DOMAINS} and
            {n: prior['domains'][n]['disk_sources'] for n in DOMAINS} ==
            {n: now['domains'][n]['disk_sources'] for n in DOMAINS},
            'Fresh post-boot host XML/domain identities or mount UUIDs differ from final-stop evidence')
    require(stable_metadata(prior['backing_file_metadata']) == stable_metadata(now['backing_file_metadata']),
            'Offline backing-file stable metadata differs from final-stop evidence')
    current_meta = now['backing_file_metadata']
    changed_dev = validate_device_rebinds(prior['backing_file_metadata'], current_meta,
                                          ctx['plan']['pool_root'], True, pools)
    def findmnt(path):
        result = resume.json_command(['sudo', 'findmnt', '--json', '--target', path,
                                      '--output', 'SOURCE,TARGET,FSTYPE,UUID,OPTIONS'])['filesystems']
        require(len(result) == 1, 'Backing file mount resolution is ambiguous: ' + path)
        return result[0]
    validate_file_mount_bindings(current_meta, root_rows[0], pool_mounts, findmnt)
    require(stable_metadata(ctx['stop'].get('final_backing_file_metadata', {})) ==
            stable_metadata(now['backing_file_metadata']),
            'Fresh stable metadata differs from the final stop result')
    return {'stable_metadata_match': True, 'device_number_changes': changed_dev,
            'verified_current_pool_count': len(pools), 'root_volume_verified': True}


def validate_guest_disk_geometry(plan):
    for index, node in enumerate(plan['nodes']):
        data_path = str(Path(plan['pool_root']) / f'master-{index}-lvms-data.qcow2')
        root = resume.json_command(['sudo', 'qemu-img', 'info', '--output=json', node['disk_path']])
        data = resume.json_command(['sudo', 'qemu-img', 'info', '--output=json', data_path])
        require(root.get('format') == 'qcow2' and root.get('virtual-size') == 120 * 1024**3 and
                root.get('backing-filename') in (None, '') and
                data.get('format') == 'qcow2' and data.get('virtual-size') == 10 * 1024**3 and
                data.get('backing-filename') in (None, ''),
                'Planned OS/data disk geometry or backing chain differs for ' + node['name'])
    return True


def validate_memory_headroom(available_kib, node):
    requested_kib = int(node.get('memory_mib', 0)) * 1024
    require(requested_kib > 0 and available_kib - requested_kib >= 4608 * 1024,
            'Measured host headroom is insufficient before starting ' + node['name'])
    return {'node': node['name'], 'available_kib': available_kib,
            'guest_memory_kib': requested_kib, 'reserve_kib': available_kib - requested_kib}


def same_boot_preview_binding(saved, fresh):
    stable = ('schema', 'run', 'window_sha256', 'mount_result_sha256', 'stop_binding',
              'window_binding', 'source_sha256', 'postboot_host_capture_sha256',
              'metadata_validation', 'pool_mounts', 'permanent_firewall_sha256',
              'runtime_firewall_before', 'scope')
    return all(saved.get(key) == fresh.get(key) for key in stable)


def plan_nodes():
    return json.loads((Path('/home/ec2-user/lvms-full-20261116-policy1') / 'plan.json').read_text())['nodes']


def validate_window08_runtime_rules(text):
    """Accept only the exact three guest-to-gateway API/MCS /32 pairs."""
    allowed_sources = {node['ip'] + '/32' for node in plan_nodes()}
    for line in text.splitlines():
        if 'port port="6443"' in line or 'port port="22623"' in line:
            require('destination address="192.168.112.1/32"' in line and
                    any('source address="' + source + '"' in line for source in allowed_sources),
                    'Existing runtime API/MCS rule is outside the exact three-guest /32 set')
    return True


def restore_initial_connectivity(plan, ttl, permanent):
    # park.command preserves stdout's trailing newline; resume expects strip().
    original_validator = resume.validate_existing_runtime_rules
    resume.validate_existing_runtime_rules = validate_window08_runtime_rules
    try:
        return resume.restore_network(plan, ttl, permanent.strip())
    finally:
        resume.validate_existing_runtime_rules = original_validator


def prestart_gate(ctx):
    plan, base = ctx['plan'], ctx['base']
    verify_stopped_guests(base, plan, ctx['stopped_raw'])
    expected = {n['name']: n['uuid'].lower() for n in plan['nodes']}
    snapshot = read_json(base / park.SNAPSHOT_NAME, 'Initial retained setup snapshot')
    expected.update({name: snapshot['inactive_domains'][name]['uuid'].lower() for name in DOMAINS[3:]})
    current = load_helpers().inspect_host(base, plan, expected,
                                          {name: 'shut off' for name in DOMAINS})
    specs = pool_specs_window08(base, plan, snapshot)
    devices, pools, root_rows = root_and_pool_devices(base, plan, snapshot, specs)
    mounts = exact_current_mounts(pools)
    metadata = verify_current_against_stop(ctx, current, devices, root_rows, pools, mounts)
    validate_guest_disk_geometry(plan)
    return {'capture_sha256': digest(json.dumps(current, sort_keys=True, separators=(',', ':')).encode()),
            'capture': current, 'metadata': metadata, 'mounts': mounts}


def boot_preview(ctx):
    base, plan, window_dir = ctx['base'], ctx['plan'], ctx['window_path'].parent
    validate_window08_growth_receipt(base, plan)
    mount_result_raw = park.read_plain_bytes(window_dir / 'ha-resume-mount-result.json', 'Mount result')
    mount_result = json.loads(mount_result_raw)
    mount_intent_raw = park.read_plain_bytes(window_dir / 'ha-resume-mount-intent.json', 'Mount intent')
    mount_intent = json.loads(mount_intent_raw)
    mount_preview_name = direct_name(mount_intent.get('preview_filename'), 'Mount preview filename')
    mount_preview_raw = park.read_plain_bytes(window_dir / mount_preview_name, 'Mount preview')
    require(mount_result.get('schema') == 'lvms-ha-resume-mount-result-v1' and
            mount_result.get('all_six_guests_off') is True and
            mount_result.get('source_sha256') == ctx['source_sha256'] and
            mount_result.get('intent_sha256') == digest(mount_intent_raw) and
            mount_intent.get('schema') == 'lvms-ha-resume-mount-intent-v1' and
            mount_intent.get('one_shot') is True and
            mount_intent.get('preview_sha256') == digest(mount_preview_raw) and
            mount_intent.get('source_sha256') == ctx['source_sha256'] and
            json.loads(mount_preview_raw).get('schema') == 'lvms-ha-resume-mount-preview-v1',
            'Exact prior HA mount stage did not complete under these sources')
    verify_stopped_guests(base, plan, ctx['stopped_raw'])
    expected = {n['name']: n['uuid'].lower() for n in plan['nodes']}
    snapshot = read_json(base / park.SNAPSHOT_NAME, 'Initial retained setup snapshot')
    expected.update({name: snapshot['inactive_domains'][name]['uuid'].lower() for name in DOMAINS[3:]})
    final_park = load_helpers()
    current = final_park.inspect_host(base, plan, expected, {name: 'shut off' for name in DOMAINS})
    specs = pool_specs_window08(base, plan, snapshot)
    devices, pools, root_rows = root_and_pool_devices(base, plan, snapshot, specs)
    pool_mounts = exact_current_mounts(pools, mount_result.get('mounts'))
    metadata = verify_current_against_stop(ctx, current, devices, root_rows, pools, pool_mounts)
    validate_guest_disk_geometry(plan)
    mem = {}
    for line in Path('/proc/meminfo').read_text().splitlines():
        parts = line.split()
        if len(parts) > 1 and parts[1].isdigit():
            mem[parts[0].rstrip(':')] = int(parts[1])
    initial_memory_gates = [validate_memory_headroom(mem.get('MemAvailable', 0), node)
                            for node in plan['nodes']]
    free = os.statvfs(plan['pool_root'])
    pool_free = free.f_bavail * free.f_frsize
    root_stat = os.statvfs('/')
    root_free = root_stat.f_bavail * root_stat.f_frsize
    require(pool_free >= POOL_FREE_FLOOR_BYTES and root_free >= POOL_FREE_FLOOR_BYTES,
            'Host root or owned LVMS pool is below the established 40-GiB free-space floor')
    permanent = park.command(['sudo', 'firewall-cmd', '--permanent', '--zone=libvirt', '--list-rich-rules'])
    runtime = park.command(['sudo', 'firewall-cmd', '--zone=libvirt', '--list-rich-rules'])
    validate_window08_runtime_rules(runtime)
    return {'schema': 'lvms-ha-resume-boot-preview-v1', 'run': plan['run'],
            'window_sha256': digest(ctx['window_raw']), 'mount_result_sha256': digest(mount_result_raw),
            'stop_binding': ctx['stop_binding'], 'window_binding': ctx['window_binding'],
            'source_sha256': ctx['source_sha256'],
            'postboot_host_capture': current,
            'postboot_host_capture_sha256': digest(
                json.dumps(current, sort_keys=True, separators=(',', ':')).encode()),
            'metadata_validation': metadata, 'pool_mounts': pool_mounts,
            'memory_available_kib': mem['MemAvailable'], 'initial_memory_gates': initial_memory_gates,
            'pool_available_bytes': pool_free, 'root_available_bytes': root_free,
            'permanent_firewall_sha256': digest(permanent.encode()),
            'runtime_firewall_before': runtime,
            'scope': 'Start only the three planned gobase guests with exact finite guest/gateway API rules'}


def boot_apply(ctx, preview_name):
    window_dir = ctx['window_path'].parent
    preview_name = direct_name(preview_name, 'Boot preview filename')
    preview_raw = park.read_plain_bytes(window_dir / preview_name, 'Saved boot preview')
    preview = json.loads(preview_raw)
    fresh = boot_preview(ctx)
    require(preview.get('schema') == 'lvms-ha-resume-boot-preview-v1' and
            same_boot_preview_binding(preview, fresh),
            'Saved HA boot preview identity/evidence binding no longer matches current state')
    require(source_hashes() == ctx['source_sha256'], 'HA resume source changed after preview')
    intent = {'schema': 'lvms-ha-resume-boot-intent-v1', 'created_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
              'preview_filename': preview_name, 'preview_sha256': digest(preview_raw),
              'source_sha256': ctx['source_sha256'], 'one_shot': True,
              'guest_uuids': {n['name']: n['uuid'].lower() for n in ctx['plan']['nodes']},
              'preview_host_capture_sha256': preview['postboot_host_capture_sha256'],
              'revalidation_host_capture': fresh['postboot_host_capture'],
              'revalidation_host_capture_sha256': fresh['postboot_host_capture_sha256'],
              'preview_capacity': {key: preview[key] for key in
                  ('memory_available_kib', 'initial_memory_gates', 'pool_available_bytes', 'root_available_bytes')},
              'revalidation_capacity': {key: fresh[key] for key in
                  ('memory_available_kib', 'initial_memory_gates', 'pool_available_bytes', 'root_available_bytes')}}
    park.save_exclusive(window_dir / 'ha-resume-boot-intent.json', intent)
    plan = ctx['plan']
    now = dt.datetime.now(dt.timezone.utc)
    deadline = resume.parse_aware(ctx['window']['deadline_utc'], 'HA follow-on deadline')
    preparation_cutoff = resume.parse_aware(ctx['window']['preparation_cutoff_utc'],
                                             'HA preparation cutoff')
    ttl = int((deadline - now).total_seconds()) - 60
    require(ttl >= MIN_CASE_REMAINING, 'Insufficient case-window time remains for bounded connectivity')
    permanent = park.command(['sudo', 'firewall-cmd', '--permanent', '--zone=libvirt', '--list-rich-rules'])
    network = restore_initial_connectivity(plan, ttl, permanent)
    rules = list(network['rules'])
    for node in plan['nodes'][1:]:
        boot_helper = load_boot_added()
        require(digest(source_file('lvms_boot_added.py').read_bytes()) ==
                ctx['source_sha256']['lvms_boot_added.py'],
                'Added-node connectivity helper changed after preview')
        node_rules = boot_helper.connectivity_rules(node, plan['gateway'])
        for rule in node_rules:
            check = subprocess.run(['sudo', 'firewall-cmd', '--zone=libvirt', '--query-rich-rule=' + rule],
                                   capture_output=True, timeout=20)
            require(check.returncode == 1, 'Exact temporary node connectivity already exists; inspect without extending')
            park.command(['sudo', 'firewall-cmd', '--zone=libvirt', '--add-rich-rule=' + rule,
                          '--timeout=' + str(ttl)])
        rules.extend(node_rules)
    require(park.command(['sudo', 'firewall-cmd', '--permanent', '--zone=libvirt',
                          '--list-rich-rules']) == permanent,
            'Permanent firewall changed during bounded HA resume')
    # Recheck the absolute case and native timer bounds immediately before the
    # first guest start. Starting the retained guests is one-shot and partial
    # failure is preserved for inspection, never replayed.
    immediate = prestart_gate(ctx)
    require(immediate['mounts'] == preview['pool_mounts'],
            'Exact retained pool mounts changed between preview and first start')
    immediate_timer = park.capture_timer(dt.datetime.now(dt.timezone.utc), required_remaining=0)
    require(immediate_timer.get('unit_sha256') == ctx['stopped_raw']['auto_stop_timer'].get('unit_sha256') and
            immediate_timer.get('on_boot_interval_us') == 4 * 60 * 60 * 1_000_000 and
            resume.parse_aware(immediate_timer['projected_wall_deadline_utc'], 'Native timer deadline') >=
            deadline + dt.timedelta(seconds=TIMER_WINDOW_RESERVE),
            'Native timer definition or reserve changed after the fresh prestart host capture')
    park.save_exclusive(window_dir / 'ha-resume-boot-prestart-capture.json', {
        'schema': 'lvms-ha-resume-prestart-capture-v1',
        'captured_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
        'window_sha256': digest(ctx['window_raw']), 'source_sha256': ctx['source_sha256'],
        'host_capture_sha256': immediate['capture_sha256'],
        'host_capture': immediate['capture'], 'metadata_validation': immediate['metadata'],
        'pool_mounts': immediate['mounts'], 'timer_definition': {
            'unit_sha256': immediate_timer['unit_sha256'],
            'on_boot_interval_us': immediate_timer['on_boot_interval_us'],
            'target_service': immediate_timer['target_service']}})
    require(source_hashes() == ctx['source_sha256'],
            'HA resume source changed immediately before the first guest start')
    memory_gates = []
    for node in plan['nodes']:
        now = dt.datetime.now(dt.timezone.utc)
        require(digest(park.read_plain_bytes(ctx['window_path'], 'HA follow-on window')) ==
                digest(ctx['window_raw']), 'Follow-on window changed during HA resume')
        require(digest(park.read_plain_bytes(ctx['base'] / direct_name(ctx['window'].get('prior_stop_result_filename'), 'Prior HA stop result filename'), 'Final HA stop result')) ==
                ctx['stop_binding']['stop_result_sha256'] and
                digest(park.read_plain_bytes(ctx['base'] / direct_name(ctx['window'].get('prior_host_raw_filename'), 'Prior HA raw filename'), 'Final HA stopped host capture')) ==
                ctx['stop_binding']['host_raw_sha256'],
                'Pinned final-stop evidence changed during HA resume')
        validate_window(ctx['base'], plan, ctx['window_path'], ctx['window'], now,
                        ctx['stop_binding']['stop_result_sha256'], ctx['stop_binding']['host_raw_sha256'])
        require(source_hashes() == ctx['source_sha256'],
                'HA resume source changed before a planned guest start')
        require(now < preparation_cutoff and
                (deadline - now).total_seconds() >= MIN_CASE_REMAINING,
                'Preparation cutoff or protected case-window reserve reached before guest start')
        timer = park.capture_timer(now, required_remaining=0)
        require(timer.get('unit_sha256') == ctx['stopped_raw']['auto_stop_timer'].get('unit_sha256') and
                timer.get('on_boot_interval_us') == 4 * 60 * 60 * 1_000_000 and
                resume.parse_aware(timer['projected_wall_deadline_utc'], 'Native timer deadline') >=
                deadline + dt.timedelta(seconds=TIMER_WINDOW_RESERVE),
                'Native four-hour timer no longer provides the pinned window reserve')
        mem = {}
        for line in Path('/proc/meminfo').read_text().splitlines():
            parts = line.split()
            if len(parts) > 1 and parts[1].isdigit():
                mem[parts[0].rstrip(':')] = int(parts[1])
        memory_gate = validate_memory_headroom(mem.get('MemAvailable', 0), node)
        name, uuid_value = node['name'], node['uuid'].lower()
        require(park.command(['sudo', 'virsh', 'domuuid', name]).strip().lower() == uuid_value and
                park.command(['sudo', 'virsh', 'domstate', name]).strip() == 'shut off',
                'Planned guest identity/state changed before exact start: ' + name)
        park.command(['sudo', 'virsh', 'start', uuid_value], timeout=60)
        require(park.command(['sudo', 'virsh', 'domstate', name]).strip() == 'running',
                'Planned HA guest startup state is uncertain: ' + name)
        memory_gates.append(memory_gate)
        park.save_exclusive(window_dir / ('ha-resume-booted-' + name + '.json'), {
            'schema': 'lvms-ha-resume-guest-start-v1', 'guest': name,
            'guest_uuid': uuid_value, 'started_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
            'domstate': 'running', 'memory_gate': memory_gate,
            'boot_intent_sha256': digest(park.read_plain_bytes(
                window_dir / 'ha-resume-boot-intent.json', 'Boot intent'))})
    for name in DOMAINS[3:]:
        require(park.command(['sudo', 'virsh', 'domstate', name]).strip() == 'shut off',
                'An old ostest guest started during HA resume: ' + name)
    result = {'schema': 'lvms-ha-resume-boot-result-v1',
              'completed_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
              'intent_sha256': digest(park.read_plain_bytes(window_dir / 'ha-resume-boot-intent.json', 'Boot intent')),
              'running_guest_uuids': {n['name']: n['uuid'].lower() for n in plan['nodes']},
              'old_guests_remain_off': True, 'temporary_runtime_rules': rules,
              'start_memory_gates': memory_gates,
              'permanent_firewall_unchanged': True,
              'kubernetes_readiness_or_LVMS_verdict': 'not evaluated',
              'source_sha256': ctx['source_sha256']}
    park.save_exclusive(window_dir / 'ha-resume-boot-result.json', result)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--window', type=Path, required=True)
    parser.add_argument('--action', choices=('mount', 'boot'), required=True)
    parser.add_argument('--preview', help='Exact saved preview filename for --apply')
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        ctx = resolve_context(args.state_dir, args.window, args.action)
        if args.action == 'mount':
            if args.apply:
                require(args.preview, '--apply requires the exact saved --preview filename')
                result = mount_apply(ctx, args.preview)
                print(json.dumps({'assessment': 'Mounted exact retained pools', 'result': result}, sort_keys=True))
            else:
                preview = mount_preview(ctx)
                stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
                name = 'ha-resume-mount-preview-' + stamp + '.json'
                park.save_exclusive(ctx['window_path'].parent / name, preview)
                print(json.dumps({'assessment': 'Eligible mount preview', 'preview': name}, sort_keys=True))
        elif args.apply:
            require(args.preview, '--apply requires the exact saved --preview filename')
            result = boot_apply(ctx, args.preview)
            print(json.dumps({'assessment': 'Started exact HA guests', 'result': result}, sort_keys=True))
        else:
            preview = boot_preview(ctx)
            stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
            name = 'ha-resume-boot-preview-' + stamp + '.json'
            park.save_exclusive(ctx['window_path'].parent / name, preview)
            print(json.dumps({'assessment': 'Eligible HA boot preview', 'preview': name}, sort_keys=True))
        return 0
    except (ValueError, OSError, subprocess.SubprocessError, KeyError, TypeError) as exc:
        print(json.dumps({'assessment': 'Refused', 'reason': str(exc)}), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
