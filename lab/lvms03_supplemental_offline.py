#!/usr/bin/env python3
"""Offline supplemental evaluation of a frozen LVMS-03 raw capture.

This evaluator only reads saved files and writes a separate receipt. It does not
call Kubernetes, SSH, subprocesses, or the frozen evaluator's CLI.
"""
import argparse
import datetime as dt
import hashlib
import importlib
import json
import os
from pathlib import Path
import sys


SCHEMA = 'lvms03-supplemental-offline-result-v1'
READY_ERROR = 'Pinned aggregate LVMCluster negative state is not Failed'


def sha_bytes(raw):
    return hashlib.sha256(raw).hexdigest()


def read_bytes(path, label):
    if path.is_symlink() or not path.is_file():
        raise ValueError(label + ' must be a regular non-symlink file')
    return path.read_bytes()


def read_json(path, label):
    try:
        value = json.loads(read_bytes(path, label))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(label + ' must contain valid JSON') from exc
    if not isinstance(value, dict):
        raise ValueError(label + ' must be a JSON object')
    return value


def hashed_json(path, label):
    raw = read_bytes(path, label)
    try:
        value = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(label + ' must contain valid JSON') from exc
    if not isinstance(value, dict):
        raise ValueError(label + ' must be a JSON object')
    return value, sha_bytes(raw)


def supplemental_negative_status(original, cluster, target_node, original_projection):
    """Frozen negative-status checks, allowing only aggregate-ready omission."""
    status = cluster.get('status', {})
    ready_field = status.get('ready', _ABSENT)
    original.require((ready_field is _ABSENT or ready_field is False) and
                     status.get('state') == 'Failed', READY_ERROR)
    condition_rows = status.get('conditions', [])
    original.require(isinstance(condition_rows, list), 'Pinned aggregate conditions are malformed')
    ready_conditions = [c for c in condition_rows if c.get('type') == 'VolumeGroupsReady']
    original.require(len(ready_conditions) == 1,
                     'Pinned aggregate VolumeGroupsReady condition is missing or ambiguous')
    ready = ready_conditions[0]
    original.require(ready.get('status') == 'False' and ready.get('reason') == 'VGsFailed' and
                     ready.get('message') == 'One or more VGs are failed',
                     'Pinned aggregate VolumeGroupsReady condition differs')
    negative = original.cluster_status_entry(cluster, original.TEMP_CLASS)
    rows = negative.get('nodeStatus')
    original.require(isinstance(rows, list), 'Negative class per-node status is missing')
    target = [row for row in rows if row.get('node') == target_node]
    original.require(len(target) == 1, 'Negative class target node status is missing or ambiguous')
    item = target[0]
    devices = item.get('devices', [])
    excluded = item.get('excluded', [])
    original.require(isinstance(excluded, list), 'Negative class excluded-device records are malformed')
    excluded_names = [entry if isinstance(entry, str) else
                      entry.get('name', entry.get('path')) if isinstance(entry, dict) else None
                      for entry in excluded]
    original.require(item.get('status') == 'Failed' and
                     original.EXPECTED_REASON in item.get('reason', '') and
                     (devices == [] or 'devices' not in item) and
                     original.fixture.MISSING_PATH not in excluded_names,
                     'Pinned missing-mandatory-path failure or empty device set differs')
    original.validate_original_status(cluster,
        {row['node']: row['devices'][0] for row in original_projection})
    original.require(original.original_status_projection(cluster) == original_projection,
                     'Original labvg per-node status changed during negative case')
    classes = cluster.get('spec', {}).get('storage', {}).get('deviceClasses', [])
    original.require(len(classes) == 2 and classes[0].get('name') == 'labvg' and
                     classes[1].get('name') == original.TEMP_CLASS,
                     'Exactly the preserved original class plus one appended negative class is required')
    return {'aggregate_state': status['state'],
            'aggregate_ready_field': ('Absent' if ready_field is _ABSENT else False),
            'volume_groups_ready': ready, 'negative_node_status': item,
            'original_class_status': original_projection}


_ABSENT = object()


def validate_case_capture(original, base, plan, index, raw):
    """Run every frozen case-capture check using the narrow ready-field rule."""
    cluster_before = raw['cluster_before']
    cluster_after = raw['cluster_after']
    node_after = raw['node_after']
    resources_before = raw['resources_before']
    resources_after = raw['resources_after']
    guest_before = raw['guest_before']
    guest_after = raw['guest_after']
    target_node = plan['nodes'][index]['hostname']
    _, requested_class = original.class_expected(cluster_before, node_after)
    actual_classes = cluster_after.get('spec', {}).get('storage', {}).get('deviceClasses', [])
    original.require(len(actual_classes) == 2 and
                     original.canonical_class(actual_classes[-1]) ==
                     original.canonical_class(requested_class),
                     'Observed class differs from rendered class beyond documented CRD defaults')
    expected_class = actual_classes[-1]
    original.require(cluster_before['metadata']['uid'] == cluster_after['metadata']['uid'] and
                     cluster_after.get('spec') == original._append_class(cluster_before['spec'], expected_class),
                     'Singleton spec is not exact original plus one rendered negative class')
    expected = original.expected_original_devices(base, plan)
    original_projection = original.original_status_projection(cluster_before)
    negative = supplemental_negative_status(original, cluster_after, target_node, original_projection)
    before_semantic = original.semantic_guest(guest_before, plan, index)
    after_semantic = original.semantic_guest(guest_after, plan, index)
    original.require(before_semantic['boot_id'] == after_semantic['boot_id'] and
                     before_semantic['protected_disk_inventory'] == after_semantic['protected_disk_inventory'] and
                     before_semantic['lvm_reports'] == after_semantic['lvm_reports'],
                     'Guest identity, protected disk inventory, or raw PV/VG/LV reports changed')
    original.validate_original_status(cluster_after, expected)
    original.ensure_pre_add_absence(resources_before)
    resource_check = original.validate_resources(resources_after)
    return {'negative_status': negative, 'original_devices': expected,
            'guest_inventory_unchanged': True, 'resources': resource_check,
            'capacity_publication_scope': resource_check['capacity']}


def load_original(source_dir):
    source_dir = source_dir.resolve()
    module_file = source_dir / 'lvms_negative_case_window03_v3.py'
    if module_file.is_symlink() or not module_file.is_file():
        raise ValueError('Original frozen v3 source is missing or unsafe')
    sys.path.insert(0, str(source_dir))
    try:
        module = importlib.import_module('lvms_negative_case_window03_v3')
    finally:
        if sys.path[0] == str(source_dir):
            sys.path.pop(0)
    if Path(module.__file__).resolve() != module_file.resolve():
        raise ValueError('Loaded frozen source did not come from the requested source directory')
    hashes = module.source_hashes(source_dir)
    imported_helpers = (module.provisioning, module.volume_identity, module.admission,
                        module.added, module.lvms_data_probe, module.fixture, module.park,
                        module.lvms_witness, module.lvms_resume_data_binding)
    for helper in imported_helpers:
        helper_path = Path(helper.__file__).resolve()
        expected_path = (source_dir / (helper.__name__ + '.py')).resolve()
        if helper_path != expected_path or helper_path.name not in hashes:
            raise ValueError('Imported project helper did not come from requested frozen source directory: ' +
                             helper.__name__)
        if sha_bytes(read_bytes(helper_path, 'Imported project helper')) != hashes[helper_path.name]:
            raise ValueError('Imported project helper hash differs from the frozen source directory: ' +
                             helper.__name__)
    return module


def evaluate(state_dir, source_dir, raw_name, blocked_name):
    for value, label in ((raw_name, 'Raw capture'), (blocked_name, 'Blocked receipt')):
        if Path(value).name != value or value in ('', '.', '..'):
            raise ValueError(label + ' must be a direct filename')
    base = state_dir.resolve()
    original = load_original(source_dir)
    source_hashes = original.source_hashes(source_dir.resolve())
    plan, plan_hash = hashed_json(base / 'plan.json', 'Retained plan')
    index = 2
    intent, intent_hash = hashed_json(base / 'lvms03-start-intent.json', 'Frozen start intent')
    apply_result, apply_hash = hashed_json(base / 'lvms03-add-result.json', 'Frozen apply receipt')
    raw, raw_hash = hashed_json(base / raw_name, 'Saved case raw capture')
    blocked, blocked_hash = hashed_json(base / blocked_name, 'Original Blocked receipt')
    original.require(intent.get('schema') == 'lvms03-start-intent-v1' and
                     intent.get('source_sha256') == source_hashes,
                     'Original v3 source/helper hashes differ from frozen start intent')
    original.require(intent.get('plan_sha256') == plan_hash and intent.get('run') == plan.get('run') and
                     intent.get('index') in (1, 2), 'Frozen start intent plan/run/index binding differs')
    index = intent['index']
    original.require(apply_result.get('schema') == 'lvms03-add-result-v1' and
                     apply_result.get('applied') is True and apply_result.get('index') == index and
                     apply_result.get('run') == plan.get('run') and
                     apply_result.get('start_intent_sha256') == intent_hash,
                     'Frozen apply receipt is not bound to the start intent')
    preview_name = original.safe_name(intent.get('preview_raw_filename'), 'Frozen initial raw preview capture')
    preview_path = base / preview_name
    preview, preview_hash = hashed_json(preview_path, 'Frozen initial raw preview capture')
    original.require(preview_hash == intent.get('preview_raw_sha256') and
                     preview.get('schema') == 'lvms03-preview-raw-v1' and
                     preview.get('cluster', {}).get('metadata', {}).get('uid') == intent.get('cluster_uid') and
                     preview.get('cluster', {}).get('spec') == intent.get('initial_spec'),
                     'Frozen preview raw capture does not match the start intent')
    original.require(raw.get('schema') == 'lvms03-case-raw-v1' and
                     blocked.get('schema') == 'lvms03-case-result-v1' and
                     blocked.get('assessment') == 'Blocked' and
                     blocked.get('run') == plan.get('run') and blocked.get('index') == index and
                     blocked.get('node') == plan['nodes'][index]['hostname'] and
                     blocked.get('raw_capture_filename') == raw_name and
                     blocked.get('raw_capture_sha256') == raw_hash and
                     blocked.get('start_intent_sha256') == intent_hash,
                     'Original Blocked receipt does not bind the selected raw capture and intent')
    original.require(raw.get('cluster_before') == preview.get('cluster') and
                     raw.get('guest_before') == preview.get('guest_capture') and
                     raw.get('resources_before') == preview.get('resources_before') and
                     original.node_binding(raw.get('node_after', {})) ==
                     original.node_binding(preview.get('node', {})),
                     'Saved case capture before-state or selected Node differs from frozen preview')
    original.require(blocked.get('problems') == [READY_ERROR],
                     'Original Blocked receipt did not stop at the expected aggregate-ready check')
    input_hashes = {'plan.json': plan_hash, 'lvms03-start-intent.json': intent_hash,
                    'lvms03-add-result.json': apply_hash, preview_name: preview_hash,
                    raw_name: raw_hash,
                    blocked_name: blocked_hash}
    required = ['initial-device-20261116T202217626684Z-qualified.json',
                'added-master-1-admitted.json', 'added-master-2-admitted.json']
    for name in required:
        input_hashes[name] = sha_bytes(read_bytes(base / name, 'Original device admission input ' + name))
    checks = validate_case_capture(original, base, plan, index, raw)
    ready_state = checks['negative_status']['aggregate_ready_field']
    ready_text = ('absent' if ready_state == 'Absent' else 'explicitly False')
    return {'schema': SCHEMA, 'assessment': 'SupplementalObserved',
            'claim': 'Explicit negative failure corroborated; aggregate ready field ' + ready_text,
            'created_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
            'source_sha256': {'frozen_v3': source_hashes,
                              'supplemental_evaluator': sha_bytes(read_bytes(Path(__file__),
                                  'Supplemental evaluator source'))},
            'input_sha256': input_hashes,
            'original_blocked_receipt_sha256': blocked_hash,
            'checks': checks}


def save_receipt(path, result):
    if path.is_symlink() or path.exists():
        raise ValueError('Supplemental receipt output already exists or is unsafe')
    payload = (json.dumps(result, sort_keys=True, indent=2) + '\n').encode()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(payload)
            stream.flush()
            __import__('os').fsync(stream.fileno())
    except BaseException:
        try:
            path.unlink()
        except OSError:
            pass
        raise
    return sha_bytes(payload)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--source-dir', type=Path, required=True)
    parser.add_argument('--raw', required=True, help='direct filename of the saved raw capture')
    parser.add_argument('--blocked-result', required=True, help='direct filename of the original Blocked result')
    parser.add_argument('--output', default='lvms03-supplemental-offline-result.json',
                        help='direct filename for the separate supplemental receipt')
    args = parser.parse_args(argv)
    for value, label in ((args.raw, 'Raw capture'), (args.blocked_result, 'Blocked receipt')):
        if Path(value).name != value or value in ('', '.', '..'):
            parser.error(label + ' must be a direct filename')
    try:
        result = evaluate(args.state_dir, args.source_dir, args.raw, args.blocked_result)
        if Path(args.output).name != args.output or args.output in ('', '.', '..'):
            raise ValueError('Output must be a direct filename')
        digest = save_receipt(args.state_dir.resolve() / args.output, result)
        print(json.dumps({'receipt_filename': args.output, 'receipt_sha256': digest,
                          'result': result}, sort_keys=True, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        print(json.dumps({'schema': SCHEMA, 'assessment': 'Blocked', 'problem': str(exc)}, sort_keys=True))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
