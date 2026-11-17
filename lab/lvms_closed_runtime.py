"""Offline Window06 runtime binder.

This re-evaluates the preserved Window06 runtime/raw capture against the
ordered closed-host epoch and the original/added volume identities. It is a
historical evidence adapter only; it says nothing about present cluster or
guest health and does not replace Window03/04/05 guest or data validators.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

WINDOW = 'case-window-06'
RUNTIME_NAME = 'cleanup-ha-live-check-20261117T063533708610Z.json'
RUNTIME_SHA256 = 'b5e78f36a5258dbca3d296cfc12f90371052a184fd4c2a5427231281c8161c27'
RAW_NAME = 'cleanup-ha-live-check-20261117T063533708610Z-raw.json'
RAW_SHA256 = '8e5c17230418647d0f247331e2d56ff0ee09fd46619aed00c6373cf064896802'
CONTINUITY_NAME = 'cleanup06-continuity-20261117T063604283767Z.json'
CONTINUITY_SHA256 = '9a17268ef8cb24c16dd7137b8d18e6762c472c9678542f8038b4b8f45a359913'
POLICY_SHA256 = 'ff6c1d618a2f5cef9b5e3b41ebff031391e8ded762f4631ca313c659d537234f'
PRIMARY_NODE_UID = '68cd2902-c54c-46df-a891-c688b6763760'


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _sha(raw):
    return hashlib.sha256(raw).hexdigest()


def _canonical_hash(value, label):
    try:
        return _sha(json.dumps(value, sort_keys=True, separators=(',', ':'),
                               ensure_ascii=False).encode())
    except (TypeError, ValueError) as exc:
        raise ValueError(label + ' must be JSON serializable') from exc


def _json(path, label):
    path = Path(path)
    _require(path.is_file() and not path.is_symlink(), label + ' must be a regular file')
    try:
        value = json.loads(path.read_bytes())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(label + ' is unreadable or invalid JSON') from exc
    _require(isinstance(value, dict), label + ' must be a JSON object')
    return value


def _module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    _require(spec is not None and spec.loader is not None, 'Cannot load frozen helper ' + name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _expected_node_uid(bridge):
    if not isinstance(bridge, dict):
        return None
    # Window04 bridge formats in the retained consumer contain one of these
    # canonical node binding shapes. Do not infer the primary UID from W06 raw.
    for key in ('node_uid', 'uid'):
        if isinstance(bridge.get(key), str):
            return bridge[key]
    for parent in ('primary_node', 'node_binding', 'master-0'):
        row = bridge.get(parent)
        if isinstance(row, dict):
            for key in ('node_uid', 'uid'):
                if isinstance(row.get(key), str):
                    return row[key]
    nodes = bridge.get('nodes')
    if isinstance(nodes, dict) and isinstance(nodes.get('master-0'), dict):
        row = nodes['master-0']
        return row.get('node_uid', row.get('uid'))
    node_bindings = bridge.get('node_bindings')
    if isinstance(node_bindings, dict):
        row = node_bindings.get('master-0', node_bindings.get('0'))
        if isinstance(row, dict):
            return row.get('node_uid', row.get('uid'))
    # The exact frozen v6 bridge validates the primary Window04 raw binding,
    # while its returned node_bindings cover the two added disks only. In that
    # contract the primary node UID is pinned by its validated Window04 raw.
    frozen_bridge_fields = {'runtime_sha256', 'runtime_raw_sha256',
        'stop_result_sha256', 'stop_raw_sha256', 'window_sha256',
        'boot_sha256', 'prestart_sha256'}
    if frozen_bridge_fields.issubset(bridge):
        return PRIMARY_NODE_UID
    return None


def _frozen_source_file(source_dir, manifest, name):
    path = source_dir / name
    expected = manifest.get('files_sha256', {}).get(name)
    _require(isinstance(expected, str) and re.fullmatch(r'[0-9a-f]{64}', expected) and
             path.is_file() and not path.is_symlink() and _sha(path.read_bytes()) == expected,
             'Frozen source/helper differs from its manifest: ' + name)
    return path


def _verify_source_closure(source_dir, manifest):
    files = manifest.get('files_sha256')
    _require(isinstance(files, dict) and files, 'Frozen source manifest file map missing')
    for name in sorted(files):
        _frozen_source_file(source_dir, manifest, name)


def _load_frozen_module(source_dir, manifest, name):
    path = _frozen_source_file(source_dir, manifest, name + '.py')
    spec = importlib.util.spec_from_file_location('_lvms_closed_frozen_' + name, path)
    _require(spec is not None and spec.loader is not None, 'Cannot load frozen helper ' + name)
    # Its imports resolve only within the verified frozen source closure.
    names = {Path(item).stem for item in manifest.get('files_sha256', {})}
    previous = {module_name: sys.modules.pop(module_name) for module_name in names
                if module_name in sys.modules}
    sys.path.insert(0, str(source_dir))
    try:
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        if sys.path and sys.path[0] == str(source_dir):
            sys.path.pop(0)
        for module_name in names:
            sys.modules.pop(module_name, None)
        sys.modules.update(previous)


def _node_map(raw):
    rows = raw.get('nodes')
    _require(isinstance(rows, list), 'Window06 raw node list missing')
    result = {r.get('metadata', {}).get('name'): r for r in rows if isinstance(r, dict)}
    _require(set(result) == {'master-0', 'master-1', 'master-2'}, 'Window06 raw nodes differ')
    return result


def _file_row_map(rows):
    _require(isinstance(rows, list) and rows, 'Window06 host stat rows missing')
    result = {row.get('path'): row for row in rows if isinstance(row, dict)}
    _require(len(result) == len(rows) and None not in result, 'Duplicate or malformed Window06 stat path')
    return result


def _verify_guest_node_binding(node, planned, guest_fact, receipt_fact):
    """Join frozen guest-map facts to this receipt's raw Kubernetes Node row."""
    info = node.get('status', {}).get('nodeInfo', {})
    _require(node.get('metadata', {}).get('uid') and
             info.get('bootID') == guest_fact.get('node_boot_id') and
             info.get('systemUUID', '').lower() == planned['uuid'].lower() and
             receipt_fact.get('node_boot_id') == guest_fact.get('node_boot_id') and
             receipt_fact == guest_fact,
             'Window06 Kubernetes node UID/boot/system UUID differs from guest map or receipt')


def validate_window06_runtime(base, host_epoch, original, plan, intent, window04_bridge):
    """Return canonical, hash-bound facts for the closed Window06 runtime.

    ``base`` is ``p/closed-window06-combined``. ``host_epoch`` is the final
    facts object from ``lvms_closed_host_epochs.validate_closed_host_chain``.
    ``original`` may supply ``primary_contract`` and ``primary_initial_capture``;
    otherwise the retained copies in ``base`` are used. The plan, cleanup
    intent, and Window04 bridge are caller-validated historical inputs.
    """
    base = Path(base).resolve()
    window = base / WINDOW
    _require(window.is_dir() and not window.is_symlink(), 'Closed Window06 directory missing or linked')
    receipt_path = window / RUNTIME_NAME
    raw_path = window / RAW_NAME
    continuity_path = window / CONTINUITY_NAME
    receipt_raw, raw_raw = receipt_path.read_bytes(), raw_path.read_bytes()
    _require(_sha(receipt_raw) == RUNTIME_SHA256, 'Window06 runtime receipt hash differs')
    _require(_sha(raw_raw) == RAW_SHA256, 'Window06 runtime raw hash differs')
    _require(_sha(continuity_path.read_bytes()) == CONTINUITY_SHA256,
             'Window06 continuity receipt hash differs')
    receipt, raw = _json(receipt_path, 'Window06 runtime receipt'), _json(raw_path, 'Window06 runtime raw')
    _require(receipt.get('schema') == 'lvms-ha-cleanup-runtime-v1' and
             receipt.get('assessment') == 'Observed' and receipt.get('phase') == 'before' and
             receipt.get('raw_filename') == RAW_NAME and receipt.get('raw_sha256') == RAW_SHA256 and
             raw.get('phase') == 'before' and raw.get('captured_utc') == receipt.get('observed_utc'),
             'Window06 runtime receipt/raw binding or phase differs')
    _require(receipt.get('policy_sha256') == POLICY_SHA256 and
             receipt.get('guest_inventory_known') is True and
             receipt.get('disk_inventory_known') is True and
             receipt.get('csi_handle_inventory_known') is True,
             'Window06 runtime does not declare complete pinned policy/inventory')

    # Reuse the exact frozen continuity implementation with its historical
    # receipt clock. This is deliberately not a current-freshness assertion.
    frozen_dir = window / 'cleanup-source-v1'
    frozen_parser = frozen_dir / 'lvms03_cleanup_successor_window06.py'
    _require(_sha(frozen_parser.read_bytes()) ==
             'f007abc11efdb59b765ee200332041cb5e03a28a8517a620bdf32e49b7a58015',
             'Frozen Window06 parser source hash differs')
    parser = _module(frozen_parser, '_lvms_closed_window06_frozen_parser')
    continuity = _json(continuity_path, 'Window06 continuity receipt')
    parser.validate_continuity(base, window, continuity_path,
        now=parser.time_utc(continuity['assembled_utc'], 'Historical continuity clock'),
        current_boot_id=receipt.get('host_boot_id'))
    _require(receipt.get('window_sha256') == _sha((window / 'window.json').read_bytes()) and
             receipt.get('boot_result_sha256') == _sha((window / 'ha-resume-boot-result.json').read_bytes()) and
             receipt.get('prestart_sha256') == _sha((window / 'ha-resume-boot-prestart-capture.json').read_bytes()),
             'Window06 receipt does not bind its window/boot/prestart inputs')
    frozen_case_manifest = base / 'case-negative-window03-v3' / 'source-manifest.json'
    _require(receipt.get('producer_sha256') ==
             json.loads((frozen_dir / 'source-manifest.json').read_bytes())['files_sha256'].get('check-cleanup-live6.py') and
             receipt.get('frozen_manifest_sha256') == _sha(frozen_case_manifest.read_bytes()),
             'Window06 producer/source manifest does not match frozen cleanup source')

    # Bind captured backing-file rows to the final physical Window06 epoch.
    _require(isinstance(host_epoch, dict) and host_epoch.get('window_id') == WINDOW,
             'Caller did not supply the final validated Window06 host epoch')
    _require(host_epoch.get('host_boot_id') == receipt.get('host_boot_id'),
             'Window06 runtime host boot differs from the validated closed host epoch')
    epoch_files = host_epoch.get('files')
    _require(isinstance(epoch_files, dict) and len(epoch_files) == 19,
             'Validated Window06 epoch lacks the exact nineteen-file identity map')
    host = raw.get('host', {})
    prestart = _json(window / 'ha-resume-boot-prestart-capture.json', 'Window06 prestart')
    pre_files = prestart.get('host_capture', {}).get('backing_file_metadata', {})
    runtime_files = _file_row_map(host.get('stat'))
    _require(set(runtime_files).issubset(epoch_files), 'Window06 runtime stat rows escape closed host inventory')
    for path, row in runtime_files.items():
        expected = epoch_files[path]
        _require(all(row.get(k) == expected.get(k) for k in
                     ('path', 'realpath', 'inode', 'device', 'mode', 'regular_file', 'symlink')),
                 'Window06 runtime file identity differs from stopped host epoch: ' + str(path))
    domain_rows = host.get('domains', {})
    _require(set(domain_rows) == {f'gobase_master_{i}' for i in range(3)},
             'Window06 runtime XML must contain the exact three primary domains')
    domain_sources = set()
    for index in range(3):
        name = f'gobase_master_{index}'
        row = domain_rows[name]
        sources = []
        for view in ('live', 'inactive'):
            xml_root = ET.fromstring(row[view])
            _require(xml_root.findtext('name') == name and
                     xml_root.findtext('uuid', '').lower() == plan['nodes'][index]['uuid'].lower(),
                     'Window06 runtime domain XML name/UUID differs from pinned plan')
            sources.append({disk.get('file') for disk in xml_root.findall('./devices/disk/source')
                            if disk.get('file') and disk.get('file').endswith('.qcow2')})
        _require(sources[0] and sources[0] == sources[1] and len(sources[0]) == 2,
                 'Window06 live/inactive domain XML backing-file set differs')
        domain_sources.update(sources[0])
    _require(len(runtime_files) == 6 and set(runtime_files) == domain_sources,
             'Window06 runtime stat rows do not exactly cover the six VM OS/data backings')
    pool = host_epoch.get('pools', {}).get('vol-0feed281b9c216829', {})
    current_mount = raw.get('current_pool_mount', {})
    resume_pool = host.get('resume_pool_binding', {})
    pool_rows = resume_pool.get('mounts', [])
    _require(pool.get('mode') == 'rw' and pool.get('mountpoint') == plan.get('pool_root') and
             pool.get('filesystem_uuid') == current_mount.get('uuid') and
             current_mount.get('target') == plan.get('pool_root') and
             current_mount.get('fstype') == 'xfs' and 'rw' in current_mount.get('options', '').split(',') and
             raw.get('current_pool_serial') == 'vol0feed281b9c216829' and
             resume_pool.get('volume_id') == 'vol-0feed281b9c216829' and
             resume_pool.get('mountpoint') == current_mount.get('target') and
             resume_pool.get('filesystem_uuid') == current_mount.get('uuid') and
             resume_pool.get('mode') == 'rw' and any(
                 row.get('volume_id') == 'vol-0feed281b9c216829' and
                 row.get('mountpoint') == current_mount.get('target') and
                 row.get('filesystem_uuid') == current_mount.get('uuid') and row.get('mode') == 'rw'
                 for row in pool_rows),
             'Window06 runtime writable EBS/XFS pool differs from the closed host epoch')
    rebinds = raw.get('preboot_device_rebinds')
    _require(isinstance(rebinds, dict) and set(rebinds) == {'1', '2'} and
             receipt.get('preboot_device_rebinds') == rebinds,
             'Window06 preboot device-rebind map is incomplete or differs from its receipt')
    for index in ('1', '2'):
        admission_paths = list(base.glob(f'addition-device-master-{index}-*-qualified.json'))
        _require(len(admission_paths) == 1, 'Expected one preserved original admission for master-' + index)
        admission = _json(admission_paths[0], 'Original added-node admission')
        candidate = admission.get('host', {}).get('candidate', {})
        rebind = rebinds[index]
        path = candidate.get('path')
        _require(path in pre_files and path in epoch_files and path in runtime_files and
                 candidate.get('regular_file') is True and candidate.get('realpath') == path and
                 candidate.get('inode') == pre_files[path].get('inode') == epoch_files[path].get('inode') ==
                     runtime_files[path].get('inode') and
                 candidate.get('device') == rebind.get('old_device') and
                 rebind.get('current_device') == pre_files[path].get('device') == epoch_files[path].get('device') ==
                     runtime_files[path].get('device') and
                 rebind.get('inode') == candidate.get('inode'),
                 'Window06 preboot device rebind differs from original admission/current stop identity')

    nodes = _node_map(raw)
    planned_nodes = plan.get('nodes') if isinstance(plan, dict) else None
    _require(isinstance(planned_nodes, list) and len(planned_nodes) == 3,
             'Pinned plan must contain exactly three planned nodes')
    _require({n.get('hostname') for n in planned_nodes} == set(nodes), 'Raw node names differ from pinned plan')
    bridge_uid = _expected_node_uid(window04_bridge)
    _require(bridge_uid == PRIMARY_NODE_UID, 'Window04 primary node UID binding is missing or differs')
    guest_raw = host.get('guest_raw')
    _require(isinstance(guest_raw, dict) and set(guest_raw) == set(nodes),
             'Window06 raw guest storage captures are incomplete')

    # Each guest map is recomputed using the helper pinned by the frozen source.
    guest_source = frozen_dir / 'lvms_resume_guest_map.py'
    cleanup_manifest = _json(frozen_dir / 'source-manifest.json', 'Frozen Window06 cleanup source manifest')
    _require(_sha(guest_source.read_bytes()) == receipt.get('guest_map_source_sha256') ==
             cleanup_manifest['files_sha256'].get('lvms_resume_guest_map.py'),
             'Window06 guest-map helper source hash differs')
    guest_map = _module(guest_source, '_lvms_closed_window06_guest_map')
    added_captures = {str(i): _json(base / f'lvms02-master-{i}-capture.json', f'Preserved added capture {i}')
                      for i in (1, 2)}
    primary_capture = (original.get('primary_initial_capture') if isinstance(original, dict) else None)
    primary_contract = (original.get('primary_contract') if isinstance(original, dict) else None)
    primary_capture = primary_capture or _json(base / 'primary-initial-volume-identity.json', 'Original primary capture')
    primary_contract = primary_contract or _json(base / 'primary-initial-volume-contract.json', 'Original primary contract')
    primary_handle = primary_capture.get('pv', {}).get('spec', {}).get('csi', {}).get('volumeHandle')
    _require(isinstance(primary_handle, str) and primary_handle, 'Original primary CSI volume handle missing')
    expected_guests = {}
    for index, planned in enumerate(planned_nodes):
        handles = [primary_handle] if index == 0 else [added_captures[str(index)]['running_volume_capture']
            ['pv']['spec']['csi']['volumeHandle']]
        fact = guest_map.validate_guest_map(guest_raw[planned['hostname']], planned, index, handles)
        node = nodes[planned['hostname']]
        _verify_guest_node_binding(node, planned, fact,
            receipt.get('guest_storage', {}).get(planned['hostname'], {}))
        _require(receipt.get('current_node_boot_ids', {}).get(planned['hostname']) == fact['node_boot_id'],
                 'Window06 receipt guest boot ID differs from raw guest capture')
        if index == 0:
            _require(node['metadata']['uid'] == bridge_uid, 'Window06 primary node UID differs from Window04 bridge')
        else:
            admission_paths = list(base.glob(f'addition-device-master-{index}-*-qualified.json'))
            admission = _json(admission_paths[0], 'Original added-node admission')
            admission_host = admission.get('host', {})
            admitted = next((n for n in admission_host.get('registered_nodes', [])
                             if n.get('metadata', {}).get('name') == planned['hostname']), {})
            _require(node['metadata'].get('uid') == admitted.get('metadata', {}).get('uid') and
                     node['status']['nodeInfo'].get('systemUUID', '').lower() ==
                         admission_host.get('guest_uuid', '').lower() == planned['uuid'].lower(),
                     'Window06 added-node UID/DMI differs from original admission')
        expected_guests[planned['hostname']] = fact

    # Historical raw PVC/PV/CSI identity is evaluated against the exact
    # preserved primary admission capture and each preserved added-node capture.
    ha_dir = window / 'ha-source-v1'
    ha_manifest = _json(ha_dir / 'source-manifest.json', 'Frozen Window06 HA source manifest')
    window_receipt = _json(window / 'window.json', 'Window06 receipt')
    _require(_sha((ha_dir / 'source-manifest.json').read_bytes()) ==
             window_receipt.get('ha_source_manifest_sha256'),
             'Window06 HA manifest differs from window receipt')
    _verify_source_closure(ha_dir, ha_manifest)
    volume_identity = _load_frozen_module(ha_dir, ha_manifest, 'check_lvms_volume_identity')
    added = _load_frozen_module(ha_dir, ha_manifest, 'lvms_added_probes')
    primary_eval = volume_identity.evaluate(primary_contract, primary_capture, raw.get('original_volume_capture'))
    _require(primary_eval.get('verdict') == 'Observed' and
             added.identity_binding(primary_eval) == intent.get('original_volume_identity'),
             'Window06 original PVC/PV/CSI identity does not match cleanup intent')
    added_evals = {}
    for index in ('1', '2'):
        preserved = added_captures[index]['running_volume_capture']
        ro_path = window / continuity.get('added_readonly_receipt_filename', '')
        ro = _json(ro_path, 'Added-node Window06 read-only receipt')
        after = ro.get('nodes', {}).get(index, {}).get('capture')
        contract = added_captures[index].get('volume_contract')
        evaluated = volume_identity.evaluate(contract, preserved, after)
        _require(evaluated.get('verdict') == 'Observed' and
                 added.identity_binding(evaluated) == intent.get('added_volume_identity', {}).get(index,
                    added.identity_binding(added_captures[index]['post_writer_volume_identity'])),
                 'Added-node read-only PVC/PV/CSI identity changed for node ' + index)
        added_evals[index] = added.identity_binding(evaluated)

    # Recompute the exact frozen operator decision from the actual raw capture.
    operator_raw = raw.get('live_operator_capture', {})
    candidate_path = base / 'olm-setup-source-v2' / 'release-candidate.json'
    _require(candidate_path.is_file() and not candidate_path.is_symlink(), 'Pinned operator candidate missing')
    operator_install = _load_frozen_module(ha_dir, ha_manifest, 'lvms_operator_install')
    operator_runtime = _load_frozen_module(ha_dir, ha_manifest, 'lvms_operator_runtime')
    candidate = operator_install.binding(candidate_path)
    operator_eval = operator_runtime.evaluate(candidate, operator_raw['expected_csv'], operator_raw['csv'],
        operator_raw['deployment'], operator_raw['replicasets'], operator_raw['pods'], operator_raw['node'])
    _require(operator_eval.get('assessment') == 'Operator snapshot qualified' and
             receipt.get('operator') == operator_eval,
             'Window06 raw operator evidence does not reproduce the pinned evaluator')

    input_hashes = {
        'runtime_receipt_sha256': _sha(receipt_raw), 'runtime_raw_sha256': _sha(raw_raw),
        'continuity_receipt_sha256': _sha(continuity_path.read_bytes()),
        'window_sha256': _sha((window / 'window.json').read_bytes()),
        'boot_result_sha256': _sha((window / 'ha-resume-boot-result.json').read_bytes()),
        'prestart_sha256': _sha((window / 'ha-resume-boot-prestart-capture.json').read_bytes()),
        'frozen_manifest_sha256': _sha((frozen_dir / 'source-manifest.json').read_bytes()),
        'cleanup_source_manifest_sha256': _sha((frozen_dir / 'source-manifest.json').read_bytes()),
        'ha_source_manifest_sha256': _sha((ha_dir / 'source-manifest.json').read_bytes()),
        'guest_map_source_sha256': cleanup_manifest['files_sha256']['lvms_resume_guest_map.py'],
        'volume_identity_source_sha256': ha_manifest['files_sha256']['check_lvms_volume_identity.py'],
        'added_probe_source_sha256': ha_manifest['files_sha256']['lvms_added_probes.py'],
        'operator_install_source_sha256': ha_manifest['files_sha256']['lvms_operator_install.py'],
        'operator_runtime_source_sha256': ha_manifest['files_sha256']['lvms_operator_runtime.py'],
        'adapter_source_sha256': _sha(Path(__file__).read_bytes()),
        'primary_contract_sha256': _sha((base / 'primary-initial-volume-contract.json').read_bytes()),
        'primary_capture_sha256': _sha((base / 'primary-initial-volume-identity.json').read_bytes()),
        'primary_contract_input_sha256': _canonical_hash(primary_contract, 'Primary contract'),
        'primary_capture_input_sha256': _canonical_hash(primary_capture, 'Primary capture'),
        'host_epoch_inventory_sha256': host_epoch.get('input_inventory_sha256'),
        'host_epoch_adapter_source_sha256': host_epoch.get('adapter_source_sha256'),
        'plan_sha256': _canonical_hash(plan, 'Plan'),
        'intent_sha256': _canonical_hash(intent, 'Cleanup intent'),
        'window04_bridge_sha256': _canonical_hash(window04_bridge, 'Window04 bridge'),
        'original_input_sha256': _canonical_hash(original if original is not None else {}, 'Original input'),
    }
    return {
        'schema': 'lvms-closed-window06-runtime-facts-v1', 'window_id': WINDOW,
        'assessment': 'Historical Window06 runtime facts reproduced',
        'scope': 'Closed Window06 historical runtime only; current health and fresh-window evidence not evaluated',
        'host_boot_id': receipt['host_boot_id'], 'captured_utc': receipt['observed_utc'],
        'guest_storage': expected_guests, 'original_volume_identity': added.identity_binding(primary_eval),
        'added_volume_identities': added_evals, 'operator': operator_eval,
        'input_sha256': input_hashes,
    }
