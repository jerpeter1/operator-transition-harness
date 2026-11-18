"""Read-only host identity facts across closed guest epochs.

This component does not replace frozen guest/CSI/data validators and grants no
current-health or mutation verdict. It checks file identity metadata only; it
does not establish file-content continuity, and does not compare file size or
timestamps because guest activity can legitimately change them. A caller must
pin the input inventory hash and independently retain the required guest/data
and current-state checks.
"""
from pathlib import Path
import datetime as dt
import hashlib
import json
import re
import xml.etree.ElementTree as ET

RUN = 'lvms-full-20261116-policy1'
INSTANCE = 'i-05679c215e5176bbb'
DOMAINS = {f'{prefix}_master_{i}' for prefix in ('gobase', 'ostest') for i in range(3)}
VOLUMES = {'vol-01d1c97c421826640', 'vol-02f0cb57ffb7fd959',
           'vol-07d7dd7f0e30e6ec9', 'vol-0b1cdbb6963a71b25', 'vol-0feed281b9c216829'}
FILE_FIELDS = ('path', 'realpath', 'inode', 'device', 'mode', 'regular_file', 'symlink')
MOUNT_FIELDS = ('source', 'target', 'uuid', 'fstype', 'options')
PLAN_SHA = '738915b56d05d31afd24cdcb75ec6767a054dcdce3bf3e7b1019ceb9d934392d'
TIMER_SHA = '27b2790c54ec05f713ff1d69ecda4078f9e207df341e2fad448ef593e7763740'


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()


def stamp(value):
    require(isinstance(value, str), 'Missing timestamp')
    parsed = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    require(parsed.tzinfo is not None, 'Naive timestamp')
    return parsed.astimezone(dt.timezone.utc)


def require_epoch_after(previous_deadline, start):
    require(previous_deadline is None or start > previous_deadline,
            'Next closed epoch starts before previous deadline expires')


def safe_file(root, relative):
    require(isinstance(relative, str) and relative and
            not Path(relative).is_absolute() and '..' not in Path(relative).parts,
            'Unsafe closed-input path')
    root = Path(root).resolve()
    path = root / relative
    require(path.resolve().is_relative_to(root) and path.is_file() and not path.is_symlink(),
            'Missing, escaped or linked closed input: ' + relative)
    cursor = path.parent
    while cursor != root:
        require(not cursor.is_symlink(), 'Linked closed-input directory')
        cursor = cursor.parent
    return path


def read_reference(reference, roots):
    require(set(reference) == {'origin', 'path', 'sha256'} and
            reference['origin'] in roots and
            re.fullmatch('[0-9a-f]{64}', reference['sha256'] or ''),
            'Malformed closed-input reference')
    path = safe_file(roots[reference['origin']], reference['path'])
    raw = path.read_bytes()
    require(sha(raw) == reference['sha256'], 'Closed-input hash changed: ' + reference['path'])
    return json.loads(raw), path


def file_facts(host):
    rows = host.get('backing_file_metadata')
    require(isinstance(rows, dict) and len(rows) == 19, 'Expected exact nineteen-file inventory')
    result = {}
    for path, row in rows.items():
        require(Path(path).is_absolute() and row.get('path') == row.get('realpath') == path and
                row.get('regular_file') is True and row.get('symlink') is False and
                all(type(row.get(k)) is int and row[k] > 0 for k in ('inode', 'device', 'mode')),
                'Unsafe or incomplete backing-file identity')
        result[path] = {k: row[k] for k in FILE_FIELDS}
    return result


def domain_facts(host):
    rows = host.get('domains', {})
    require(set(rows) == DOMAINS, 'Exact six-domain inventory required')
    result = {}
    for name, row in rows.items():
        require(row.get('state') == 'shut off' and row.get('uuid') and
                re.fullmatch('[0-9a-f]{64}', row.get('xml_sha256', '')) and
                isinstance(row.get('disk_sources'), list) and row['disk_sources'],
                'Closed domain state/definition/attachments incomplete')
        views = row.get('xml', {})
        require(set(views) == {'live', 'inactive'} and all(
            sha(views[v]['xml'].encode()) == views[v]['sha256'] for v in views),
            'Raw domain XML hash differs')
        for view in views.values():
            xml = ET.fromstring(view['xml'])
            require(xml.findtext('name') == name and
                    xml.findtext('uuid', '').lower() == row['uuid'].lower() and
                    xml.findtext('os/nvram') == view.get('nvram_path') and
                    view.get('nvram_path') in host.get('backing_file_metadata', {}),
                    'Raw domain XML identity or NVRAM differs')
        require(sha(canonical({v: views[v]['sha256'] for v in views})) == row['xml_sha256'],
                'Combined domain XML hash differs')
        result[name] = {k: row[k] for k in ('uuid', 'xml_sha256', 'disk_sources')}
    return result


def mounts(host):
    result = {}
    for kind in ('root_mount', 'pool_mount'):
        row = host.get(kind, {})
        require(all(row.get(k) for k in MOUNT_FIELDS) and row['fstype'] == 'xfs',
                'Root/current-pool filesystem identity incomplete')
        result[kind] = {k: row[k] for k in MOUNT_FIELDS}
    return result


def bind_current_pool_mount(host, pools):
    """Cross-check host mount evidence against the unique writable EBS pool row."""
    sources = [row.get('source') for row in pools.values()]
    require(all(isinstance(source, str) and source for source in sources) and
            len(set(sources)) == 3, 'Pool source paths are missing or duplicated')
    current = pools.get('vol-0feed281b9c216829')
    host_pool = host.get('pool_mount', {})
    require(current is not None and current['source'] == host_pool.get('source') and
            current['mountpoint'] == host_pool.get('target') and
            current['filesystem_uuid'] == host_pool.get('uuid') and
            current['options'] == host_pool.get('options') and current['mode'] == 'rw',
            'Current pool row and host pool mount differ')


def pool_facts(prestart):
    rows = prestart.get('pool_mounts', [])
    require(len(rows) == 3 and {r.get('volume_id') for r in rows} ==
            VOLUMES - {'vol-01d1c97c421826640', 'vol-07d7dd7f0e30e6ec9'},
            'Expected the three exact pool EBS volumes')
    result = {}
    sources = [r.get('source') for r in rows]
    require(all(isinstance(source, str) and source for source in sources) and
            len(set(sources)) == 3, 'Pool source paths are missing or duplicated')
    for row in rows:
        mode = 'rw' if row['volume_id'] == 'vol-0feed281b9c216829' else 'ro'
        require(row.get('mode') == mode and mode in row.get('options', '').split(',') and
                row.get('filesystem_uuid') and Path(row.get('mountpoint', '')).is_absolute(),
                'Pool filesystem or read-only protection differs')
        require(isinstance(row.get('options'), str) and row.get('options') and
                isinstance(row.get('source'), str) and row.get('source'),
                'Pool source or mount options are missing')
        result[row['volume_id']] = {k: row[k] for k in
                                  ('volume_id', 'filesystem_uuid', 'mountpoint', 'mode', 'source', 'options')}
    return result


def compare_files(left, right, *, cross_boot):
    require(set(left) == set(right), 'Backing-file inventory changed')
    fields = tuple(k for k in FILE_FIELDS if not (cross_boot and k == 'device'))
    for path in left:
        require(all(left[path][k] == right[path][k] for k in fields),
                'Backing-file identity changed: ' + path)


def compare_mounts(left, right, *, cross_boot):
    require(set(left) == set(right), 'Mount inventory changed')
    fields = tuple(k for k in MOUNT_FIELDS if not (cross_boot and k == 'source'))
    for name in left:
        require(all(left[name][key] == right[name][key] for key in fields),
                'Mount identity changed: ' + name)


def compare_pools(left, right, *, cross_boot):
    require(set(left) == set(right), 'Pool inventory changed')
    fields = ('volume_id', 'filesystem_uuid', 'mountpoint', 'mode', 'options')
    if not cross_boot:
        fields += ('source',)
    for volume in left:
        require(all(left[volume][key] == right[volume][key] for key in fields),
                'Pool identity changed: ' + volume)


def verify_source_manifest(manifest, path):
    files = manifest.get('files_sha256')
    require(isinstance(files, dict) and files, 'Missing source closure')
    for name, digest in files.items():
        require(Path(name).name == name and re.fullmatch('[0-9a-f]{64}', digest),
                'Unsafe source closure entry')
        require(sha(safe_file(path.parent, name).read_bytes()) == digest,
                'Frozen source dependency changed: ' + name)


def validate_closed_host_chain(inventory_path, *, inventory_sha256, archive_root, client_root):
    """Validate only closed host facts; all guest and current checks remain separate."""
    raw = Path(inventory_path).read_bytes()
    require(sha(raw) == inventory_sha256, 'Input inventory differs from caller pin')
    inventory = json.loads(raw)
    require(inventory.get('schema') == 'lvms-ordered-epoch-input-inventory-v1' and
            inventory.get('run') == RUN, 'Unexpected closed-host inventory')
    epochs = inventory.get('epochs', [])
    require([e.get('window_id') for e in epochs] ==
            [f'case-window-{i:02d}' for i in range(3, 7)],
            'Closed epochs missing, duplicated or reordered')
    roots = {'combined_archive': archive_root, 'owner_client_workspace': client_root}
    plan_raw = safe_file(archive_root, 'plan.json').read_bytes()
    require(sha(plan_raw) == PLAN_SHA and json.loads(plan_raw).get('run') == RUN, 'Retained plan pin differs')
    history = []
    previous = None
    for number, epoch in enumerate(epochs, 3):
        inputs = epoch['inputs']
        loaded = {role: read_reference(reference, roots) for role, reference in inputs.items()}
        values = {role: pair[0] for role, pair in loaded.items()}
        window, cloud, pre, boot, boot_intent, stop, stop_intent, host = (
            values[k] for k in ('window', 'cloud_binding', 'prestart', 'boot_result',
                               'boot_intent', 'stop_result', 'stop_intent', 'stop_raw'))
        require(window.get('schema') == 'lvms-ha-followon-window-v1' and
                window.get('run') == RUN and window.get('instance_id') == INSTANCE and
                window.get('window_id') == epoch['window_id'] and
                window.get('host_boot_id') == epoch['host_boot_id'] and
                window.get('previous_host_boot_id') == epoch['previous_host_boot_id'] and
                window['host_boot_id'] != window['previous_host_boot_id'],
                'Closed window identity differs')
        require(cloud.get('instance_id') == INSTANCE and cloud.get('instance_type') == 'r7i.2xlarge' and
                cloud.get('state') == 'running' and cloud.get('host_boot_id') == window['host_boot_id'] and
                cloud.get('attachment_set_unchanged') is True and all(
                    len(cloud.get(k, [])) == 5 and set(cloud[k]) == VOLUMES
                    for k in ('volume_ids', 'previous_volume_ids', 'current_volume_ids')),
                'Closed cloud instance or five-volume identity differs')
        for value, key, role in ((window, 'cloud_binding_sha256', 'cloud_binding'),
                                  (pre, 'window_sha256', 'window'),
                                  (boot, 'intent_sha256', 'boot_intent'),
                                  (stop, 'window_sha256', 'window'),
                                  (stop, 'cloud_binding_sha256', 'cloud_binding'),
                                  (stop, 'prestart_capture_sha256', 'prestart'),
                                  (stop, 'boot_intent_sha256', 'boot_intent'),
                                  (stop, 'boot_result_sha256', 'boot_result'),
                                  (stop, 'intent_sha256', 'stop_intent'),
                                  (stop_intent, 'window_sha256', 'window'),
                                  (stop_intent, 'prestart_capture_sha256', 'prestart'),
                                  (stop_intent, 'boot_intent_sha256', 'boot_intent'),
                                  (stop_intent, 'boot_result_sha256', 'boot_result')):
            require(value.get(key) == inputs[role]['sha256'], 'Closed receipt chain hash differs: ' + key)
        require(pre.get('schema') == 'lvms-ha-resume-prestart-capture-v1' and
                pre.get('host_capture_sha256') == sha(canonical(pre.get('host_capture'))) and
                boot.get('schema') == 'lvms-ha-resume-boot-result-v1' and
                boot_intent.get('schema') == 'lvms-ha-resume-boot-intent-v1' and
                boot_intent.get('one_shot') is True and
                pre.get('source_sha256') == boot_intent.get('source_sha256') == boot.get('source_sha256') and
                boot.get('old_guests_remain_off') is True and
                boot.get('permanent_firewall_unchanged') is True,
                'Closed prestart/one-shot boot provenance differs')
        require(stop.get('schema') == f'lvms-final-ha-stop-window{number:02d}-v3-result-v1' and
                stop.get('all_six_domains_off') is True and
                stop.get('destroy_or_force_performed') is False and
                stop.get('auto_stop_timer_unchanged') is True and
                host.get('host_boot_id') == window['host_boot_id'],
                'Closed shutdown identity differs')
        start, cutoff, deadline = (stamp(window[k]) for k in
                                   ('started_utc', 'preparation_cutoff_utc', 'deadline_utc'))
        minutes = (45, 60) if number == 3 else (30, 45)
        require(cutoff == start + dt.timedelta(minutes=minutes[0]) and
                deadline == start + dt.timedelta(minutes=minutes[1]) and
                start <= stamp(cloud['observed_utc']) <=
                stamp(boot_intent['created_utc']) <= stamp(pre['captured_utc']) <=
                stamp(boot['completed_utc']) <= stamp(stop_intent['created_utc']) <=
                stamp(stop['completed_utc']) <= stamp(host['captured_utc']) < deadline,
                'Closed epoch chronology differs')
        require(pre['host_capture'].get('plan_sha256') == host.get('plan_sha256') == PLAN_SHA and
                boot_intent.get('revalidation_host_capture_sha256') ==
                    sha(canonical(boot_intent.get('revalidation_host_capture'))),
                'Plan or boot-intent revalidation capture hash differs')
        before_files, after_files = file_facts(pre['host_capture']), file_facts(host)
        compare_files(file_facts(boot_intent['revalidation_host_capture']), before_files, cross_boot=False)
        before_domains, after_domains = domain_facts(pre['host_capture']), domain_facts(host)
        before_mounts, after_mounts = mounts(pre['host_capture']), mounts(host)
        pools = pool_facts(pre)
        bind_current_pool_mount(pre['host_capture'], pools)
        bind_current_pool_mount(boot_intent['revalidation_host_capture'], pools)
        bind_current_pool_mount(host, pools)
        require(domain_facts(boot_intent['revalidation_host_capture']) == before_domains and
                mounts(boot_intent['revalidation_host_capture']) == before_mounts,
                'Intent/prestart host identity changed within the epoch')
        compare_files(before_files, after_files, cross_boot=False)
        require(before_domains == after_domains and before_mounts == after_mounts and
                stop.get('final_backing_file_metadata') == host['backing_file_metadata'] and
                stop.get('domain_uuid') == {n: r['uuid'] for n, r in after_domains.items()} and
                stop.get('final_domain_xml_sha256') == {n: r['xml_sha256'] for n, r in after_domains.items()},
                'Closed raw/prestart/final identity facts differ')
        timer = host.get('auto_stop_timer', {})
        require(timer.get('active') is True and timer.get('unit_sha256') == TIMER_SHA and
                timer.get('on_boot_interval_us') == 4 * 60 * 60 * 1_000_000 and
                timer.get('target_service') == 'lab-autostop.service' and
                pre.get('timer_definition', {}).get('unit_sha256') == TIMER_SHA,
                'Native timer identity changed')
        if number >= 4:
            for role, key in (('ha_source_manifest', 'ha_source_manifest_sha256'),
                              ('cleanup_source_manifest', 'cleanup_source_manifest_sha256')):
                require(window.get(key) == inputs[role]['sha256'], 'Window source closure pin differs')
                verify_source_manifest(values[role], loaded[role][1])
            source_manifest = values['ha_source_manifest'].get('files_sha256', {})
            boot_sources = boot_intent.get('source_sha256')
            require(isinstance(boot_sources, dict) and boot_sources and all(
                source_manifest.get(name) == digest for name, digest in boot_sources.items()),
                'Boot source hashes are not bound by the HA source manifest')
            review = values['source_review']
            require(window.get('source_review_sha256') == inputs['source_review']['sha256'] and
                    review.get('review_complete') is True, 'Closed source review pin differs')
        if previous:
            require(window['previous_host_boot_id'] == previous['host_boot_id'] and
                    inputs['predecessor_stop']['sha256'] == previous['stop_sha256'] and
                    inputs['predecessor_raw']['sha256'] == previous['raw_sha256'] and
                    window.get('prior_stop_result_sha256') == previous['stop_sha256'] and
                    window.get('prior_host_raw_sha256') == previous['raw_sha256'],
                    'Closed predecessor chain disconnected')
            require_epoch_after(stamp(previous['deadline']), start)
            require(before_domains == previous['domains'],
                    'Cross-boot VM/EBS/filesystem identities changed')
            compare_mounts(previous['mounts'], before_mounts, cross_boot=True)
            compare_pools(previous['pools'], pools, cross_boot=True)
            compare_files(previous['files'], before_files, cross_boot=True)
        previous = {'window_id': window['window_id'], 'host_boot_id': window['host_boot_id'],
                    'stop_sha256': inputs['stop_result']['sha256'], 'raw_sha256': inputs['stop_raw']['sha256'],
                    'deadline': deadline.isoformat(), 'files': after_files, 'domains': after_domains,
                    'mounts': after_mounts, 'pools': pools}
        history.append(previous)
    return {'schema': 'lvms-closed-host-chain-facts-v1', 'run': RUN,
            'input_inventory_sha256': sha(raw), 'adapter_source_sha256': sha(Path(__file__).read_bytes()),
            'closed_epochs': history, 'last_guest_epoch': history[-1]['window_id'],
            'guest_csi_data_or_current_health_verdict': 'Not evaluated',
            'scope': ('Closed host physical identity metadata only; no file-content continuity claim. '
                      'Frozen guest/data and fresh current gates remain mandatory.')}


def validate_host_only_interventions(inventory_path, *, inventory_sha256, client_root,
                                     guest_epoch_boot_id, guest_epoch_deadline,
                                     guest_epoch_stop_result_sha256, expected_terminal_boot_id):
    """Check pinned intervening host events without inventing guest/file samples."""
    raw = Path(inventory_path).read_bytes()
    require(sha(raw) == inventory_sha256, 'Host-event inventory differs from caller pin')
    inventory = json.loads(raw)
    require(inventory.get('schema') == 'lvms-host-only-event-inputs-v1' and
            inventory.get('run') == RUN, 'Unexpected host-event inventory')
    roots = {'owner_client_workspace': client_root}
    initial_ref = inventory['preceding_cloud_stop']
    preceding, _ = read_reference(initial_ref, roots)
    require(preceding.get('state') == 'stopped' and
            preceding.get('instance_id') == INSTANCE and
            preceding.get('stop_result_sha256') == guest_epoch_stop_result_sha256 and
            preceding.get('all_six_guests_previously_verified_off') is True and
            preceding.get('before_fixed_deadline') is True and
            set(preceding.get('retained_volume_ids', [])) == VOLUMES,
            'Preceding guest-epoch cloud stop differs')
    previous_boot, previous_sha = guest_epoch_boot_id, initial_ref['sha256']
    previous_deadline, previous_stop = stamp(guest_epoch_deadline), stamp(preceding['observed_utc'])
    events = []
    for event in inventory.get('events', []):
        refs = event['inputs']
        values = {role: read_reference(ref, roots)[0] for role, ref in refs.items() if role not in ('program', 'finalizer_program')}
        program_ref = refs['program']
        program_path = safe_file(client_root, program_ref['path'])
        require(program_ref['origin'] == 'owner_client_workspace' and
                sha(program_path.read_bytes()) == program_ref['sha256'], 'Host-event program changed')
        intent, stopped, after, review, closure = (values[k] for k in
                                                   ('intent', 'cloud_stop', 'after_guard', 'review', 'closure'))
        require(event.get('kind') in ('HeldSourceRetrieval', 'OriginalSourceRetrieved') and
                intent.get('schema') in ('lvms-host-only-source-retrieval-v1', 'lvms-host-only-source-retrieval-v2') and
                intent.get('instance_id') == INSTANCE and
                intent.get('program_sha256') == review.get('program_sha256') == program_ref['sha256'] and
                review.get('review_complete') is True and
                intent.get('prior_cloud_stopped_sha256') == previous_sha and
                intent.get('prior_guest_epoch_host_boot_id') == guest_epoch_boot_id and
                intent.get('previous_host_boot_id', guest_epoch_boot_id) == previous_boot,
                'Host-only program, predecessor or guest-epoch binding differs')
        start, deadline = stamp(intent['started_utc']), stamp(intent['deadline_utc'])
        require_epoch_after(previous_deadline, start)
        require(previous_stop < start and deadline == start + dt.timedelta(minutes=15),
                'Host-only event timing differs')
        boot = stopped.get('host_boot_id')
        require(boot and boot != previous_boot and stopped.get('state') == 'stopped' and
                stopped.get('before_fixed_deadline') is True and
                stopped.get('all_six_guests_remained_off') is True and
                len(stopped.get('retained_volume_ids', [])) == 5 and
                set(stopped['retained_volume_ids']) == set(intent.get('retained_volume_ids', [])) == VOLUMES and
                stamp(stopped['observed_utc']) < deadline,
                'Host-only stop or retained attachments differ')
        for role in ('before_guard', 'after_guard'):
            if role not in values:
                require(role == 'before_guard' and event['kind'] == 'HeldSourceRetrieval' and
                        closure.get('copied_original_files') == 0,
                        'A successful retrieval lacks its before guard')
                continue
            guard = values[role]
            timer = guard.get('native_timer', {})
            require(guard.get('host_boot_id') == boot and
                    guard.get('all_six_guests_off') is True and
                    guard.get('all_six_uuids_and_xml_unchanged') is True and
                    guard.get('autostart_disabled') is True and
                    guard.get('pool_mounts_absent') is True and
                    guard.get('no_guest_or_mount_action') is True and
                    timer.get('active') is True and timer.get('unit_sha256') == TIMER_SHA and
                    timer.get('target_service') == 'lab-autostop.service' and
                    timer.get('on_boot_interval_us') == 4 * 60 * 60 * 1_000_000 and
                    start <= stamp(guard['captured_utc']) < stamp(stopped['observed_utc']),
                    'Host-only guard, unmounted pools or timer differs')
        if 'before_guard' in values:
            require(stamp(values['before_guard']['captured_utc']) <= stamp(after['captured_utc']),
                    'Host-only before/after order differs')
        if event['kind'] == 'HeldSourceRetrieval':
            finalizer = refs['finalizer_program']
            require(finalizer['origin'] == 'owner_client_workspace' and
                    sha(safe_file(client_root, finalizer['path']).read_bytes()) == finalizer['sha256'] and
                    values['held_outcome'].get('source_program_sha256') == finalizer['sha256'] and
                    values['held_outcome'].get('assessment') == closure.get('assessment') == 'Blocked' and
                    values['held_outcome'].get('original_files_copied') == closure.get('copied_original_files') == 0 and
                    values['held_outcome'].get('host_boot_id') == boot,
                    'Held host-only finalizer or no-copy outcome differs')
        else:
            require(closure.get('assessment') == 'OriginalInputsCopied' and
                    closure.get('copied_original_files') == 5,
                    'Successful source-copy closure differs')
        require(closure.get('host_boot_id') == boot and
                closure.get('last_guest_epoch_host_boot_id') == guest_epoch_boot_id and
                closure.get('all_six_guests_remained_off') is True and
                closure.get('pool_mounts_absent') is True and
                closure.get('cloud_stopped_utc') == stopped['observed_utc'],
                'Host-only closure differs')
        events.append({'event_id': event['event_id'], 'kind': event['kind'],
                       'previous_host_boot_id': previous_boot, 'host_boot_id': boot,
                       'started_utc': intent['started_utc'], 'deadline_utc': intent['deadline_utc'],
                       'cloud_stopped_utc': stopped['observed_utc'],
                       'input_sha256': {k: r['sha256'] for k, r in refs.items()}})
        previous_boot, previous_sha = boot, refs['cloud_stop']['sha256']
        previous_deadline, previous_stop = deadline, stamp(stopped['observed_utc'])
    require(events and previous_boot == expected_terminal_boot_id,
            'Intervening host event omitted or terminal boot differs')
    return {'schema': 'lvms-host-only-event-facts-v1', 'run': RUN, 'events': events,
            'input_inventory_sha256': sha(raw), 'last_host_boot_id': previous_boot,
            'last_deadline_utc': previous_deadline.isoformat(),
            'guest_or_data_verdict': 'Not evaluated',
            'scope': 'Pinned host-only intervention history; no mounted-file metadata or guest runtime invented'}
