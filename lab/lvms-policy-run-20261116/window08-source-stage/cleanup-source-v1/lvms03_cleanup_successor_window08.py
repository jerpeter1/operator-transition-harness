#!/usr/bin/env python3
"""Window08 cleanup successor retaining every frozen historical bridge.

Window08 adds the verified 200→300 GiB retained-pool growth receipt to the
frozen Window07 unqualified epoch. It binds preserved Window03-07 evidence plus
the growth event before removing only the exact appended DeviceClass.
Frozen source, start intent, raw capture and Blocked receipt are read-only inputs.


This module binds preserved Window03, Window04 and Window05 evidence to a fresh
Window07 continuity proof and removes only the exact appended DeviceClass.
Frozen source, start intent, raw capture and Blocked receipt are read-only inputs.
"""
import argparse
import ast
import base64
import contextlib
import copy
import datetime as dt
import hashlib
import importlib.util
import json
import os
import shlex
import subprocess
import sysconfig
import xml.etree.ElementTree as ET
from pathlib import Path
import sys

SCHEMA = 'lvms08-cleanup-continuity-v1'
WINDOW_SCHEMA = 'lvms-ha-followon-window-v1'
MAX_PROOF_AGE_SECONDS = 300
RUN = 'lvms-full-20261116-policy1'
GROWTH_RECEIPT_NAME = 'lvms-retained-pool-growth-window08-receipt.json'
GROWTH_HOST_BOOT_ID = '1ee01b00-bae0-447d-92fb-f916ba41cfb1'
GROWTH_NEW_SIZE = 300
GROWTH_OLD_SIZE = 200
CLOSED_WINDOW07_INPUTS = 'closed-window07-inputs-v1.json'
CLOSED_WINDOW07_INPUTS_SHA256 = 'e69c594d0fdfbdb071267469a0f9fefbf6b068bfd0652c8d8ec37e72c1c59f6b'
WINDOW_ID = 'case-window-08'
INSTANCE_ID = 'i-05679c215e5176bbb'
FROZEN_V3_MANIFEST_SHA256 = '122310f3e06cb4cdf172bce7f031da54e6833130971247129229188d5d0e0fcf'
FROZEN_V5_MANIFEST_SHA256 = '5dcbb0578a843f3795259c3f4469f21110097856a7419cd64614a862b4aacc7c'
OLD_BOOT_ID = 'f72cd037-e08d-4cc2-8449-d96c450f39e4'
WINDOW05_BOOT_ID = '270d3a88-8b6c-4fd9-8742-19487e4f7558'
WINDOW04_BOOT_ID = '10901453-9c71-4f06-a1d7-f1c64bcbd088'
WINDOW05_RUNTIME_RECEIPT_SHA256 = '9fdbc65dce95115a6b5c4e0f818c0d1085c47292fed2dfd845f4c49a5d75033f'
WINDOW05_RUNTIME_RAW_SHA256 = 'fca8dea62a84a31581538b4c39a4055909f8888a8ae892bdea5455bec092cd60'
WINDOW05_WINDOW_SHA256 = 'd3a9573faa7d1c52fcdd3391420a4bf9efa552c2ec1b494844c25c37d84d0ad3'
WINDOW05_BOOT_SHA256 = '2c77a96dbd2be72a4915ca291e2a5e46c2cdd469c9874c19dfcc806860589ed0'
WINDOW05_PRESTART_SHA256 = 'aaaf7bc2100795c50d09863481c5aa53116b053adae6c300dffddffe18849f62'
WINDOW05_STOP_RESULT_SHA256 = 'fff4f6d4b0f680481f687929b3fa2fd50803bc7bd2520514868eba8cae9bb603'
WINDOW05_STOP_RAW_SHA256 = '49fcc28cb0d72eae8106e2536ebf828618348d820447c82f8f6dd0369336d784'
WINDOW05_BLOCKED_RESULT_SHA256 = '22e6ef2f5a287ea17689e983c1017cafad75ecf7478847dbb2ce0f441f23ff46'
WINDOW05_OUTCOME_SHA256 = 'bb153198108ed639a4d7ab62673acd9a7d3ae94d53ccda683ac0745a48fd8ec2'
WINDOW05_HELD_SUMMARY_SHA256 = '49481e3588a487d9254d682201ad005988ed49b21536232f75f9cd09ada64539'
WINDOW05_IDENTITY_SUMMARY_SHA256 = '9d73912be89e0fb25130d5f3a4b831276e45cf80ee6c450d451b0f308fa801a3'
WINDOW05_IDENTITY_CAPTURE_SHA256 = {
    'result.json': '150012e95a218935f59250008ece15f065a8de077885929d0e78c631ee8cf5b0',
    'pods-raw.json': 'ef571f2a155b07a2a0c8ee0482ae06058c08485c8bd151308833ef6b8f685463',
    'pv-raw.json': 'be135d0308c1e3a4c2b6b697cb84bd25b90cdd815ee2bf3b9f86d076b3a86553',
    'pvc-raw.json': '2dc3730cf74d2bcf3c09eda28973fffe461ee5b68604c85c1cbd6f322df997b2',
    'storage_class-raw.json': '95a0d113802c3998708e0ec02327cacfa8da878a9491622a082f329862e279ce',
}
WINDOW05_NO_MUTATION_CLOSURE_SHA256 = 'e9478ac2dedfe4b38e891282bc064b24408e070f5a067c772108927eb182e071'
WINDOW05_RUNTIME_NAME = 'cleanup-ha-live-check-20261117T054610342002Z.json'
WINDOW05_STOP_NAME = 'lvms-final-ha-stop-window05-v3-result.json'
WINDOW05_STOP_RAW_NAME = 'final-ha-offline-host-raw-v3.json'
WINDOW05_STOP_ALIAS = 'lvms-final-ha-stop-window05-v3-result.json'
WINDOW05_RAW_ALIAS = 'final-ha-offline-host-raw-v3.json'
WINDOW05_HELD_SUMMARY_NAME = 'cleanup05-held-final-readonly/result.json'
WINDOW05_IDENTITY_SUMMARY_NAME = 'identity-stability-qualified-summary.json'
STOP03_RESULT_SHA256 = 'c7a0e9ec218bf3e27bb98e0a17c73992957188c99d8114e24486c746eaeadf40'
STOP03_RAW_SHA256 = '2487344448d235007344930772b392fd3e6eb41bb415e0419545b45cf19ee978'
STOP04_RESULT_SHA256 = 'fd82e5de648f6ab5bd8c2f448c609b6f315978bf5bb2a5bee6ee59a2b22fc327'
STOP04_RAW_SHA256 = '13b7b5cc39c568b4d37bfd7d298c397966c0cdb75a7e57946de20822042b552e'
WINDOW04_RUNTIME_SHA256 = '699878a7ce24bd9f29f012635f6c0ee0736a8b02188ebe9444aa5b0d89e12266'
WINDOW04_RUNTIME_RAW_SHA256 = '3f5fbf2eba2541ff22ecd63c49d194dddd8331215cf30c3d83a3f294ba884d2d'
WINDOW04_WINDOW_SHA256 = '8b4c83b32403331b3aeec8e5567a9b561e643eab37d584686154dc002fe31ccf'
WINDOW04_BOOT_SHA256 = 'd0a1fb1387e60f765bbad0c6f86933427ad49e4bda451b87937d56e7582bcea2'
WINDOW04_PRESTART_SHA256 = '1caeedf1de16632c0c65c69774801a33c0b5a93c4f6234abec0071dbb306a097'
WINDOW04_PRIMARY_BLOCKED_RESULT_SHA256 = '8e65a6ec4a212212b880269cb561f04f6d119fce28fc76da6fc673ea17a11bca'
WINDOW04_SUPPLEMENTAL_BLOCKED_RESULT_SHA256 = 'd6fb92ade8590eac6886b13a46a2bc73e10f470c54bab19273c6781d8a33aaee'
WINDOW04_PRIMARY_OUTCOME_SHA256 = 'd3ee068a0c787dea36397dd314dd5ff75df7a4df7fb200ff21bf03d8966c3e6a'
WINDOW04_SUPPLEMENTAL_OUTCOME_SHA256 = '47611aa1fd226d3d03eab82b398fb66b0106537f8889b87b364327b1f96b38b5'
POLICY_SHA256 = 'ff6c1d618a2f5cef9b5e3b41ebff031391e8ded762f4631ca313c659d537234f'
RECEIPT_FIELDS = {
    'platform_receipt_filename': 'root',
    'runtime_receipt_filename': 'window',
    'original_readonly_receipt_filename': 'root',
    'added_readonly_receipt_filename': 'window',
    'window04_runtime_receipt_filename': 'window04',
    'window04_stop_result_filename': 'window04',
    'window04_stop_raw_filename': 'window04',
    'window05_runtime_receipt_filename': 'window05',
    'window05_stop_result_filename': 'window05',
    'window05_stop_raw_filename': 'window05',
    'window05_identity_summary_filename': 'window05',
    'window05_outcome_filename': 'root',
}



def validate_window08_growth_binding(base_dir, growth_receipt_bytes, growth_sha, auth_sha):
    """Validate the 200→300 receipt is present and not a fabricated qualified epoch."""
    require(growth_sha and auth_sha, 'Window08 growth pins missing')
    # Caller must have already validated original 200-GiB binding elsewhere; this helper
    # checks the growth receipt itself binds that exact original and declares 300.
    raw = growth_receipt_bytes
    require(hashlib.sha256(raw).hexdigest() == growth_sha, 'Growth receipt SHA differs')
    data = json.loads(raw)
    require(data.get('old_size_gib') == 200 and data.get('new_size_gib') == 300,
            'Growth receipt is not 200→300')
    require(data.get('schema') == 'lvms-retained-pool-growth-verified-v1', 'Growth receipt schema differs')
    # Also require closed Window07 inputs pin
    inputs_path = base_dir / 'lvms-policy-run-20261116' / CLOSED_WINDOW07_INPUTS
    require(inputs_path.is_file(), 'Closed Window07 inputs missing')
    require(hashlib.sha256(inputs_path.read_bytes()).hexdigest() == CLOSED_WINDOW07_INPUTS_SHA256,
            'Closed Window07 inputs hash changed')
    return True

def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def direct_file(directory, name, label):
    require(isinstance(name, str) and name not in ('', '.', '..') and Path(name).name == name,
            label + ' must be a direct filename')
    path = Path(directory) / name
    require(not path.is_symlink() and path.is_file(), label + ' must be a regular non-symlink file')
    return path


def load_json(path, label):
    try:
        value = json.loads(Path(path).read_bytes())
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(label + ' must contain valid JSON') from exc
    require(isinstance(value, dict), label + ' must be a JSON object')
    return value


def time_utc(value, label):
    try:
        parsed = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError(label + ' must be an ISO timestamp') from exc
    require(parsed.tzinfo is not None and parsed.utcoffset() is not None,
            label + ' must include a timezone')
    return parsed.astimezone(dt.timezone.utc)


def require_fresh_timestamp(value, now, label):
    age = (now.astimezone(dt.timezone.utc) - time_utc(value, label)).total_seconds()
    require(0 <= age <= MAX_PROOF_AGE_SECONDS, label + ' is stale or future dated')
    return age


def _load_cleanup_supplemental():
    path = Path(__file__).resolve().parent / 'lvms03_supplemental_offline.py'
    require(not path.is_symlink() and path.is_file(), 'Adjacent cleanup supplemental evaluator is missing or unsafe')
    spec = importlib.util.spec_from_file_location('lvms03_supplemental_offline_cleanup04', path)
    require(spec is not None and spec.loader is not None, 'Cannot load adjacent cleanup supplemental evaluator')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_supplemental(state_dir, source_dir, receipt_path, supplemental_module=None):
    """Re-evaluate the separate SupplementalObserved receipt against all frozen inputs."""
    receipt = load_json(receipt_path, 'Supplemental receipt')
    require(receipt.get('schema') == 'lvms03-supplemental-offline-result-v1' and
            receipt.get('assessment') == 'SupplementalObserved',
            'A successful supplemental offline receipt is required')
    inputs = receipt.get('input_sha256')
    require(isinstance(inputs, dict), 'Supplemental receipt input hash map is missing')
    raw_names = [name for name in inputs if name.startswith('lvms03-case-raw-')]
    blocked_names = [name for name in inputs if name.startswith('lvms03-case-result-')]
    require(len(raw_names) == len(blocked_names) == 1,
            'Supplemental receipt must identify exactly one original raw capture and Blocked result')
    supplemental = supplemental_module or _load_cleanup_supplemental()
    raw_name, blocked_name = raw_names[0], blocked_names[0]
    reevaluated = supplemental.evaluate(Path(state_dir), Path(source_dir), raw_name, blocked_name)
    # created_utc is the sole evaluator-produced field excluded from equality.
    expected = dict(receipt)
    expected.pop('created_utc', None)
    actual = dict(reevaluated)
    actual.pop('created_utc', None)
    require(actual == expected, 'Supplemental receipt does not reproduce from the frozen source and inputs')
    require(sha(direct_file(state_dir, raw_name, 'Original raw capture').read_bytes()) == inputs[raw_name] and
            sha(direct_file(state_dir, blocked_name, 'Original Blocked result').read_bytes()) == inputs[blocked_name],
            'Original Window03 evidence hash differs')
    return {'receipt_sha256': sha(Path(receipt_path).read_bytes()),
            'raw_filename': raw_name, 'blocked_filename': blocked_name,
            'supplemental': actual}


def validate_own_source_manifest(source_dir, window):
    """Verify this staged program and its adjacent evaluator against Window04's manifest pin."""
    source_dir = Path(source_dir).resolve()
    require(source_dir.name == 'cleanup-source-v1' and
            window.get('cleanup_source_dirname') == source_dir.name,
            'Window04 does not bind the expected cleanup-source-v1 directory')
    manifest_path = direct_file(source_dir, 'source-manifest.json', 'Cleanup source manifest')
    manifest = load_json(manifest_path, 'Cleanup source manifest')
    files = manifest.get('files_sha256')
    required_names = {'lvms03_cleanup_successor_window07.py', 'lvms03_supplemental_offline.py',
                      'cleanup-coordinator7.py', 'lvms_closed_host_epochs.py', 'lvms_closed_runtime.py'}
    require(isinstance(files, dict) and required_names.issubset(files) and
            all(isinstance(name, str) and name.endswith('.py') and Path(name).name == name
                for name in files),
            'Cleanup source manifest omits a required coordinator program or has unsafe entries')
    expected_names = set(files)
    require({path.name for path in source_dir.glob('*.py')} == expected_names,
            'Cleanup source directory contains a stale or unmanifested Python dependency')
    actual = {name: sha(direct_file(source_dir, name, 'Staged cleanup source').read_bytes())
              for name in sorted(expected_names)}
    require(actual == files, 'Staged cleanup source hash differs from its source manifest')
    manifest_sha = sha(manifest_path.read_bytes())
    require(window.get('cleanup_source_manifest_sha256') == manifest_sha,
            'Window04 does not bind the exact staged cleanup source manifest')
    return {'dirname': source_dir.name, 'manifest_sha256': manifest_sha,
            'files_sha256': actual}


def _clear_project_import_shadows(source_dir):
    """Clear same-name project imports so frozen source resolution starts cleanly."""
    source_dir = Path(source_dir).resolve()
    module_names = {path.stem for path in source_dir.glob('*.py') if path.is_file()}
    for name in module_names:
        sys.modules.pop(name, None)


def validate_frozen_v3_manifest(source_dir):
    """Hash every frozen v3 file from its manifest before importing any v3 helper."""
    source_dir = Path(source_dir).resolve()
    manifest_path = direct_file(source_dir, 'source-manifest.json', 'Frozen v3 source manifest')
    require(sha(manifest_path.read_bytes()) == FROZEN_V3_MANIFEST_SHA256,
            'Frozen v3 manifest differs from the closed Window03 evidence')
    manifest = load_json(manifest_path, 'Frozen v3 source manifest')
    hashes = manifest.get('files_sha256')
    require(isinstance(hashes, dict) and len(hashes) == 43,
            'Frozen v3 source manifest must cover the complete 43-file closure')
    source_path = direct_file(source_dir, 'lvms_negative_case_window03_v3.py', 'Frozen v3 evaluator')
    try:
        syntax = ast.parse(source_path.read_text())
        names = None
        for node in syntax.body:
            if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == 'SOURCES'
                    for target in node.targets):
                names = ast.literal_eval(node.value)
                break
        require(isinstance(names, (tuple, list)) and set(names).issubset(hashes) and
                'lvms_negative_case_window03_v3.py' in hashes,
                'Frozen v3 source list is not covered by its pre-import manifest')
    except (OSError, SyntaxError, ValueError) as exc:
        raise ValueError('Frozen v3 source list cannot be safely checked before import') from exc
    actual = {name: sha(direct_file(source_dir, name, 'Frozen v3 source').read_bytes())
              for name in hashes}
    require(actual == hashes, 'Frozen v3 source/helper hash differs from its manifest')
    return {'manifest_sha256': sha(manifest_path.read_bytes()), 'files_sha256': actual}


def validate_frozen_v5_manifest(source_dir):
    """Hash the complete frozen v5 auditor/helper closure before dynamic imports."""
    source_dir = Path(source_dir).resolve()
    manifest_path = direct_file(source_dir, 'source-manifest.json', 'Frozen v5 source manifest')
    require(sha(manifest_path.read_bytes()) == FROZEN_V5_MANIFEST_SHA256,
            'Frozen v5 source manifest differs from the retained audit')
    manifest = load_json(manifest_path, 'Frozen v5 source manifest')
    hashes = manifest.get('files_sha256')
    require(isinstance(hashes, dict) and hashes, 'Frozen v5 manifest has no source closure')
    actual = {name: sha(direct_file(source_dir, name, 'Frozen v5 source').read_bytes())
              for name in hashes}
    require(actual == hashes, 'Frozen v5 audit/helper source differs from its manifest')
    audit_path = direct_file(source_dir, 'lvms_primary_final_audit.py', 'Frozen v5 primary auditor')
    syntax = ast.parse(audit_path.read_text())
    sources = next((ast.literal_eval(node.value) for node in syntax.body
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == 'SOURCES'
            for t in node.targets)), None)
    require(isinstance(sources, (tuple, list)) and sources and
            set(sources).issubset(hashes) and all(Path(name).name == name for name in sources),
            'Frozen v5 audit dependency list is not covered by the exact source manifest')
    return {'manifest_sha256': sha(manifest_path.read_bytes()), 'files_sha256': actual,
            'sources': tuple(sources)}


def _verified_python_paths(v3_dir, v5_dir):
    system = sysconfig.get_paths()
    roots = []
    for key in ('stdlib', 'platstdlib', 'purelib', 'platlib'):
        value = system.get(key)
        if value and value not in roots:
            roots.append(Path(value).resolve())
    stdlib_roots = [root for root in roots if root.name.startswith('python') and 'site-packages' not in str(root)]
    if stdlib_roots:
        roots.extend(root / 'lib-dynload' for root in stdlib_roots)
    safe = []
    for entry in sys.path:
        if not entry:
            continue
        candidate = Path(entry).resolve()
        if any(candidate == root or root in candidate.parents for root in roots):
            safe.append(str(candidate))
        elif candidate.suffix == '.zip' and any(candidate.parent == root.parent for root in stdlib_roots):
            safe.append(str(candidate))
    return [str(Path(v5_dir).resolve()), str(Path(v3_dir).resolve()), *dict.fromkeys(safe)]


@contextlib.contextmanager
def verified_project_import_context(v3_dir, v3_hashes, v5_dir, v5_hashes):
    """Temporarily resolve only manifest-verified project modules, then restore caches."""
    v3_dir, v5_dir = Path(v3_dir).resolve(), Path(v5_dir).resolve()
    module_names = {Path(name).stem for name in (*v3_hashes, *v5_hashes) if name.endswith('.py')}
    saved_modules = {name: sys.modules.pop(name) for name in module_names if name in sys.modules}
    saved_path = list(sys.path)
    sys.path[:] = _verified_python_paths(v3_dir, v5_dir)
    try:
        yield
        for name, module in list(sys.modules.items()):
            if name not in module_names:
                continue
            origin = getattr(module, '__file__', None)
            if not origin:
                continue
            path = Path(origin).resolve()
            if path.parent == v5_dir:
                require(v5_hashes.get(path.name) == sha(path.read_bytes()),
                        'Dynamic v5 project import is not manifest-pinned: ' + name)
            elif path.parent == v3_dir:
                require(v3_hashes.get(path.name) == sha(path.read_bytes()),
                        'Dynamic v3 project import is not manifest-pinned: ' + name)
            else:
                raise ValueError('Dynamic project import escaped both frozen source directories: ' + name)
    finally:
        for name in module_names:
            sys.modules.pop(name, None)
        sys.modules.update(saved_modules)
        sys.path[:] = saved_path


def smoke_import_frozen_v5_audit(v3_dir, v3_hashes, v5_dir, v5_info):
    """Load the real v5 auditor and its imports without evidence/API calls."""
    v5_dir = Path(v5_dir).resolve()
    audit_path = direct_file(v5_dir, 'lvms_primary_final_audit.py', 'Frozen v5 primary auditor')
    with verified_project_import_context(v3_dir, v3_hashes, v5_dir, v5_info['files_sha256']):
        spec = importlib.util.spec_from_file_location('_verified_v5_audit_import_smoke', audit_path)
        require(spec is not None and spec.loader is not None, 'Cannot initialize verified v5 auditor')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        require(callable(getattr(module, 'validate_saved_assessment', None)),
                'Verified v5 auditor import chain omitted its read-only audit entry point')
        return {'audit_path': str(audit_path), 'audit_sha256': sha(audit_path.read_bytes()),
                'manifest_sha256': v5_info['manifest_sha256'],
                'imported_project_modules': sorted(name for name in v5_info['files_sha256']
                    if name[:-3] in sys.modules)}


def validate_window07_boot_artifacts(window_dir, window, boot, plan):
    """Reproduce Window07's exact one-shot boot intent, preview and guest identity."""
    intent_path = direct_file(window_dir, 'ha-resume-boot-intent.json', 'Window07 boot intent')
    intent_raw = intent_path.read_bytes()
    intent = load_json(intent_path, 'Window04 boot intent')
    require(intent.get('schema') == 'lvms-ha-resume-boot-intent-v1' and
            intent.get('one_shot') is True and boot.get('intent_sha256') == sha(intent_raw) and
            intent.get('source_sha256') == boot.get('source_sha256') and
            boot.get('permanent_firewall_unchanged') is True and
            boot.get('running_guest_uuids') == {n['name']: n['uuid'].lower() for n in plan['nodes']},
            'Window07 boot result/intent does not bind exact one-shot planned guest starts')
    preview_path = direct_file(window_dir, intent.get('preview_filename'), 'Window07 boot preview')
    preview_raw = preview_path.read_bytes()
    preview = load_json(preview_path, 'Window07 boot preview')
    window_path = direct_file(window_dir, 'window.json', 'Window07 window')
    require(intent.get('preview_sha256') == sha(preview_raw) and
            preview.get('schema') == 'lvms-ha-resume-boot-preview-v1' and
            preview.get('window_sha256') == sha(window_path.read_bytes()) and
            preview.get('source_sha256') == intent.get('source_sha256'),
            'Window07 saved boot preview does not bind intent/window/source')
    return {'intent_sha256': sha(intent_raw), 'preview_sha256': sha(preview_raw),
            'source_sha256': intent['source_sha256']}


def validate_continuity(root_dir, window_dir, receipt_path, *, now=None, current_boot_id=None):
    """Check all exact direct-file/hash bindings and freshness of Window05 proof."""
    now = now or dt.datetime.now(dt.timezone.utc)
    proof = load_json(receipt_path, 'Cleanup continuity receipt')
    require(proof.get('schema') == SCHEMA and proof.get('run') == RUN,
            'Cleanup continuity schema or run differs')
    observed = time_utc(proof.get('observed_utc'), 'Continuity observed_utc')
    age = (now.astimezone(dt.timezone.utc) - observed).total_seconds()
    require(0 <= age <= MAX_PROOF_AGE_SECONDS, 'Cleanup continuity proof is stale or future dated')
    window_path = direct_file(window_dir, 'window.json', 'Window07 receipt')
    window = load_json(window_path, 'Window07 receipt')
    require(window.get('schema') == WINDOW_SCHEMA and window.get('run') == RUN and
            window.get('window_id') == WINDOW_ID and window.get('instance_id') == INSTANCE_ID and
            window.get('previous_host_boot_id') == OLD_BOOT_ID and
            window.get('host_boot_id') == proof.get('host_boot_id') and
            window.get('host_boot_id') != OLD_BOOT_ID,
            'Window07 identity/current host boot binding differs')
    cutoff = time_utc(window.get('preparation_cutoff_utc'), 'Window07 preparation cutoff')
    deadline = time_utc(window.get('deadline_utc'), 'Window07 deadline')
    started = time_utc(window.get('started_utc'), 'Window07 start')
    now_utc = now.astimezone(dt.timezone.utc)
    require(started <= now_utc < cutoff < deadline and
            deadline - now_utc >= dt.timedelta(minutes=15),
            'Window07 is past preparation cutoff or lacks the 15-minute stop reserve')
    if current_boot_id is not None:
        require(current_boot_id == proof.get('host_boot_id'), 'Current host boot differs from fresh continuity proof')
    require(proof.get('window_sha256') == sha(window_path.read_bytes()), 'Window07 receipt hash differs')
    boot_path = direct_file(window_dir, 'ha-resume-boot-result.json', 'Window07 boot result')
    boot = load_json(boot_path, 'Window07 boot result')
    require(proof.get('boot_result_sha256') == sha(boot_path.read_bytes()), 'Window07 boot result hash differs')
    require(boot.get('schema') == 'lvms-ha-resume-boot-result-v1' and
            boot.get('old_guests_remain_off') is True and
            boot.get('kubernetes_readiness_or_LVMS_verdict') == 'not evaluated',
            'Window07 resume boot result differs from continuity proof')
    hashes = {}
    for field, location in RECEIPT_FIELDS.items():
        name = proof.get(field)
        if location == 'root':
            directory = root_dir
        elif location == 'window04':
            directory = Path(window_dir).parent / 'case-window-04'
        elif location == 'window05':
            directory = Path(window_dir).parent / 'case-window-05'
        else:
            directory = window_dir
        path = direct_file(directory, name, field)
        digest_field = field.removesuffix('_filename') + '_sha256'
        require(proof.get(digest_field) == sha(path.read_bytes()), field + ' hash differs')
        hashes[field] = proof[digest_field]
    require(proof.get('window04_runtime_receipt_filename') ==
                'cleanup-ha-live-check-20261117T043828942756Z.json' and
            proof.get('window04_stop_result_filename') ==
                'lvms-final-ha-stop-window04-v3-result.json' and
            proof.get('window04_stop_raw_filename') == 'final-ha-offline-host-raw-v3.json' and
            proof.get('window04_runtime_raw_sha256') == WINDOW04_RUNTIME_RAW_SHA256 and
            proof.get('window04_window_sha256') == WINDOW04_WINDOW_SHA256 and
            proof.get('window04_boot_result_sha256') == WINDOW04_BOOT_SHA256 and
            proof.get('window04_prestart_sha256') == WINDOW04_PRESTART_SHA256 and
            proof.get('window04_primary_blocked_result_sha256') == WINDOW04_PRIMARY_BLOCKED_RESULT_SHA256 and
            proof.get('window04_supplemental_blocked_result_sha256') == WINDOW04_SUPPLEMENTAL_BLOCKED_RESULT_SHA256,
            'Window05 continuity receipt omits or changes the exact Window04 bridge bindings')
    require(hashes.get('window04_runtime_receipt_filename') == WINDOW04_RUNTIME_SHA256 and
            hashes.get('window04_stop_result_filename') == STOP04_RESULT_SHA256 and
            hashes.get('window04_stop_raw_filename') == STOP04_RAW_SHA256,
            'Window07 continuity does not hash-bind the Window04 runtime and final stop pair')
    require(proof.get('window05_runtime_receipt_filename') ==
                WINDOW05_RUNTIME_NAME and
            proof.get('window05_stop_result_filename') == WINDOW05_STOP_NAME and
            proof.get('window05_stop_raw_filename') == WINDOW05_STOP_RAW_NAME and
            proof.get('window05_runtime_raw_sha256') == WINDOW05_RUNTIME_RAW_SHA256 and
            proof.get('window05_window_sha256') == WINDOW05_WINDOW_SHA256 and
            proof.get('window05_boot_result_sha256') == WINDOW05_BOOT_SHA256 and
            proof.get('window05_prestart_sha256') == WINDOW05_PRESTART_SHA256 and
            proof.get('window05_primary_blocked_result_sha256') == WINDOW05_BLOCKED_RESULT_SHA256 and
            proof.get('window05_stop_result_sha256') == WINDOW05_STOP_RESULT_SHA256 and
            proof.get('window05_stop_raw_sha256') == WINDOW05_STOP_RAW_SHA256 and
            proof.get('window05_outcome_sha256') == WINDOW05_OUTCOME_SHA256 and
            proof.get('window05_held_runtime_summary_sha256') == WINDOW05_HELD_SUMMARY_SHA256 and
            proof.get('window05_identity_summary_sha256') == WINDOW05_IDENTITY_SUMMARY_SHA256 and
            proof.get('window05_no_mutation_closure_sha256') == WINDOW05_NO_MUTATION_CLOSURE_SHA256 and
            proof.get('window05_held_runtime_summary_filename') == WINDOW05_HELD_SUMMARY_NAME and
            proof.get('window05_identity_summary_filename') == WINDOW05_IDENTITY_SUMMARY_NAME and
            proof.get('window05_outcome_filename') == 'lvms03-window05-outcome.json',
            'Window07 continuity omits or changes the exact Window05 bridge bindings')
    require(hashes.get('window05_runtime_receipt_filename') == WINDOW05_RUNTIME_RECEIPT_SHA256 and
            hashes.get('window05_stop_result_filename') == WINDOW05_STOP_RESULT_SHA256 and
            hashes.get('window05_stop_raw_filename') == WINDOW05_STOP_RAW_SHA256,
            'Window07 continuity does not hash-bind the Window05 runtime and final stop pair')
    platform = load_json(Path(root_dir) / proof['platform_receipt_filename'], 'Platform receipt')
    require(platform.get('schema') == 'lvms-platform-prerequisites-v1' and
            platform.get('run') == RUN and platform.get('expected_nodes') == 3 and
            platform.get('snapshot_prerequisites_pass') is True and platform.get('failures') == [],
            'Fresh platform receipt is not qualified for all three nodes')
    runtime = load_json(Path(window_dir) / proof['runtime_receipt_filename'], 'Runtime receipt')
    require(runtime.get('assessment') == 'Observed' and runtime.get('policy_sha256') == POLICY_SHA256 and
            runtime.get('observed_utc') and
            require_fresh_timestamp(runtime.get('observed_utc'), now, 'Runtime receipt timestamp') >= 0,
            'Fresh runtime assessment or pinned policy hash differs')
    require(proof.get('window04_window_sha256') == WINDOW04_WINDOW_SHA256 and
            proof.get('window04_boot_result_sha256') == WINDOW04_BOOT_SHA256 and
            proof.get('window04_prestart_sha256') == WINDOW04_PRESTART_SHA256,
            'Window04 historical window/boot/prestart bridge hashes differ')
    original_ro = load_json(Path(root_dir) / proof['original_readonly_receipt_filename'], 'Original RO receipt')
    require(original_ro.get('schema') == 'lvms-postcase-original-data-v1' and
            original_ro.get('run') == RUN and original_ro.get('assessment') == 'Observed' and
            original_ro.get('acknowledged_records') == original_ro.get('archived_records') == 10524 and
            original_ro.get('bad_sequences') == [] and original_ro.get('missing_acknowledged_sequences') == [],
            'Original read-only result does not reproduce the held-window archive counts')
    require_fresh_timestamp(original_ro.get('observed_utc'), now, 'Original read-only receipt timestamp')
    archive_name = original_ro.get('archive_filename')
    archive_path = direct_file(root_dir, archive_name, 'Original read-only archive')
    binding_name = archive_name.removesuffix('.jsonl') + '.binding.json'
    binding = load_json(direct_file(root_dir, binding_name, 'Original archive binding'),
                        'Original archive binding')
    require(sha(archive_path.read_bytes()) == original_ro.get('archive_sha256') ==
            binding.get('archive_sha256') and binding.get('readonly_mount', {}).get('readonly') is True and
            isinstance(binding.get('readonly_mount', {}).get('uid'), int) and
            binding['readonly_mount']['uid'] > 0 and binding.get('pod_uid'),
            'Original read-only archive or kernel RO binding differs')
    added_ro = load_json(Path(window_dir) / proof['added_readonly_receipt_filename'], 'Added-node RO receipt')
    require(added_ro.get('assessment') == 'Observed' and set(added_ro.get('nodes', {})) == {'1', '2'},
            'Added-node read-only proof does not contain both existing node captures')
    require_fresh_timestamp(added_ro.get('observed_utc'), now, 'Added-node read-only receipt timestamp')
    added_bindings = {}
    for idx in ('1', '2'):
        item = added_ro['nodes'][idx]
        before, after = item.get('mount_before', {}), item.get('mount_after', {})
        identity, capture = item.get('identity', {}), item.get('capture', {})
        contract = identity.get('contract', {})
        after_identity = identity.get('after', {})
        expected_contract = {'schema': 'lvms-volume-identity-contract-v1',
            'initial_node': 'master-' + idx, 'pvc_name': 'probe-' + RUN + '-p' + idx,
            'pvc_namespace': 'operator-lab-lvms', 'storage_class_name': 'lvms-labvg'}
        csi = capture.get('pv', {}).get('spec', {}).get('csi', {})
        reader = item.get('reader', {})
        reader_spec, reader_status = reader.get('spec', {}), reader.get('status', {})
        reader_containers = reader_spec.get('containers', [])
        reader_security = reader_containers[0].get('securityContext', {}) if len(reader_containers) == 1 else {}
        reader_mounts = reader_containers[0].get('volumeMounts', []) if len(reader_containers) == 1 else []
        reader_statuses = reader_status.get('containerStatuses', [])
        require(item.get('records') == 30 and item.get('data_sha256') and
                all(contract.get(field) == value for field, value in expected_contract.items()) and
                before.get('ro') is True and after.get('ro') is True and
                all(before.get(field) == after.get(field) for field in ('dev', 'ino', 'size', 'mtime_ns')) and
                isinstance(before.get('uid'), int) and before['uid'] > 0 and
                before.get('uid') == after.get('uid') and
                identity.get('verdict') == 'Observed' and after_identity.get('volume_handle') == csi.get('volumeHandle') and
                after_identity.get('pvc_uid') and after_identity.get('pv_uid') and
                after_identity.get('pod_node') == 'master-' + idx and
                after_identity.get('mount_paths') == ['/data'] and after_identity.get('pod_ready') is True and
                len(reader_containers) == 1 and
                reader_containers[0].get('image') and
                reader_spec.get('automountServiceAccountToken') is False and
                reader_spec.get('securityContext', {}).get('runAsNonRoot') is True and
                reader_spec.get('securityContext', {}).get('seccompProfile', {}).get('type') == 'RuntimeDefault' and
                reader_security.get('allowPrivilegeEscalation') is False and
                reader_security.get('readOnlyRootFilesystem') is True and
                isinstance(reader_security.get('runAsUser'), int) and reader_security['runAsUser'] > 0 and
                reader_security.get('capabilities', {}).get('drop') == ['ALL'] and
                {m.get('mountPath') for m in reader_mounts if m.get('readOnly') is True} >= {'/data', '/probe'} and
                reader_status.get('phase') == 'Running' and len(reader_statuses) == 1 and
                reader_statuses[0].get('ready') is True and
                reader_statuses[0].get('imageID'),
                'Added-node read-only/identity evidence is incomplete: ' + idx)
        added_bindings[idx] = {'data_sha256': item['data_sha256'],
            'volume_handle': csi['volumeHandle'], 'pvc_uid': after_identity['pvc_uid'],
            'pv_uid': after_identity['pv_uid']}
    node_boot_ids = runtime.get('node_boot_ids', runtime.get('current_node_boot_ids'))
    require(isinstance(node_boot_ids, dict) and set(node_boot_ids) == {'master-0', 'master-1', 'master-2'} and
            all(isinstance(v, str) and v for v in node_boot_ids.values()) and
            (proof.get('current_node_boot_ids') is None or node_boot_ids == proof.get('current_node_boot_ids')),
            'Runtime current Node boot IDs are missing or differ from the continuity proof')
    require(set(runtime.get('guest_storage', {})) == set(node_boot_ids),
            'Runtime guest storage inventory is incomplete')
    for hostname in ('master-0', 'master-1', 'master-2'):
        guest = runtime['guest_storage'][hostname]
        require(guest.get('hostname') == hostname and guest.get('node_boot_id') == node_boot_ids[hostname] and
                guest.get('system_uuid') and guest.get('data_serial') == 'lvms-' + hostname + '-data' and
                guest.get('root_disk_path') == '/dev/sda' and guest.get('data_disk_path') == '/dev/vda' and
                guest.get('labvg_pv') == '/dev/vda' and guest.get('pv_count') == 1 and
                guest.get('policy_sha256') == POLICY_SHA256,
                'Runtime current guest storage/boot/policy qualification is incomplete: ' + hostname)
    require(runtime.get('operator', {}).get('assessment') == 'Operator snapshot qualified' and
            runtime.get('operator_image') ==
                'registry.redhat.io/lvms4/lvms-rhel9-operator@sha256:0207bd072068344d11ef68de053022d2c9e797b2dc74eedf8409adfc01757d39' and
            runtime.get('workload_image') and runtime.get('workload_image_binding_sha256'),
            'Runtime pinned operator/workload image bindings are incomplete')
    actual_images = runtime.get('workload_actual_images', {})
    require(set(actual_images) == {'lvms-io', 'lvms-reader'} and
            all(item.get('image_ids') for item in actual_images.values()),
            'Runtime workload actual image observations are incomplete')
    raw_name = runtime.get('raw_filename')
    raw_path = direct_file(window_dir, raw_name, 'Runtime raw capture')
    runtime_raw = load_json(raw_path, 'Runtime raw capture')
    require(sha(raw_path.read_bytes()) == runtime.get('raw_sha256'), 'Runtime raw capture hash differs')
    return {'proof_sha256': sha(Path(receipt_path).read_bytes()), 'age_seconds': age,
            'window': window, 'boot': boot, 'hashes': hashes,
            'runtime': runtime, 'runtime_raw': runtime_raw, 'node_boot_ids': node_boot_ids,
            'original_readonly': original_ro, 'original_readonly_binding': binding,
            'added_readonly': added_ro, 'added_readonly_bindings': added_bindings}



HOST_INVENTORY_SHA = '5bb8b7e05836b6097933c7aad32a45a54d6fdc030b287ccc314640e4ee83b970'
HOST_EVENTS_SHA = '0a8176b7bd46246d4502a90aa2bc2e546eec8a3b7745e27d460acc551aa2a9fc'
STOP06_SHA = '873a25c0fa5cf147c8b7ee1d8bdfb946a518f5f6ba53668fa28feb43a879d982'
RAW06_SHA = '091abfd536b062dfd1a984ae799742e436df2aa460e818dc68ae8a63311d1618'


def _history_module(name):
    # Production callers verify the entire adjacent source manifest first.
    path = Path(__file__).resolve().parent / name
    spec = importlib.util.spec_from_file_location('_cleanup07_' + path.stem, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_closed_history(base, window_dir, plan, intent, window04_bridge):
    """Preserve closed guest epochs and both explicit host-only interventions."""
    base, window_dir = Path(base), Path(window_dir)
    sidecar = base / 'closed-history-sidecar'
    host = _history_module('lvms_closed_host_epochs.py')
    facts = host.validate_closed_host_chain(sidecar / 'closed-host-input-inventory-v1.json',
        inventory_sha256=HOST_INVENTORY_SHA, archive_root=base, client_root=sidecar)
    last = facts['closed_epochs'][-1]
    runtime = _history_module('lvms_closed_runtime.py').validate_window06_runtime(
        base, last, {}, plan, intent, window04_bridge)
    events = host.validate_host_only_interventions(sidecar / 'host-only-event-inputs-v1.json',
        inventory_sha256=HOST_EVENTS_SHA, client_root=sidecar,
        guest_epoch_boot_id=last['host_boot_id'], guest_epoch_deadline=last['deadline'],
        guest_epoch_stop_result_sha256=last['stop_sha256'], expected_terminal_boot_id=OLD_BOOT_ID)
    window = load_json(window_dir / 'window.json', 'Current window')
    require(window.get('previous_host_boot_id') == events['last_host_boot_id'] and
            time_utc(window.get('started_utc'), 'Current start') >
                time_utc(events['last_deadline_utc'], 'Last intervention deadline') and
            window.get('prior_stop_result_sha256') == last['stop_sha256'] == STOP06_SHA and
            window.get('prior_host_raw_sha256') == last['raw_sha256'] == RAW06_SHA,
            'Current window does not join exact last host intervention and guest stop')
    return {'host': facts, 'runtime06': runtime, 'host_only': events}


def cleanup_patch(original, cluster, initial_spec, expected_class):
    """Delegate the exact owned-class removal patch to the frozen pure helper."""
    return original.cleanup_patch(cluster, initial_spec, expected_class)


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()


def _file_sha(path):
    return sha(Path(path).read_bytes())


def _load_context(base, window_dir, source_dir, supplemental_name, continuity_name):
    base, window_dir, source_dir = Path(base).resolve(), Path(window_dir).resolve(), Path(source_dir).resolve()
    require(window_dir == base / 'case-window-08', 'Window directory must be the direct case-window-08 directory')
    own_source_dir = Path(__file__).resolve().parent
    supplemental_path = direct_file(base, supplemental_name, 'Supplemental receipt')
    continuity_path = direct_file(window_dir, continuity_name, 'Continuity receipt')
    continuity = validate_continuity(base, window_dir, continuity_path,
        current_boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip())
    own_source = validate_own_source_manifest(own_source_dir, continuity['window'])
    frozen_source = validate_frozen_v3_manifest(source_dir)
    frozen_v5_dir = base / 'case-post-v5'
    frozen_v5 = validate_frozen_v5_manifest(frozen_v5_dir)
    supplemental_module = _load_cleanup_supplemental()
    _clear_project_import_shadows(source_dir)
    sys.path.insert(0, str(source_dir))
    try:
        supplemental = validate_supplemental(base, source_dir, supplemental_path, supplemental_module)
        original = supplemental_module.load_original(source_dir)
    finally:
        if sys.path and sys.path[0] == str(source_dir):
            sys.path.pop(0)
    plan = original.park.validate_plan(base, original.park.read_json(base / 'plan.json', 'Retained plan'))
    imported_hashes = original.source_hashes(source_dir)
    require(all(frozen_source['files_sha256'].get(name) == digest
                for name, digest in imported_hashes.items()),
            'Imported frozen v3 source hashes differ from the pre-import manifest')
    require(plan.get('run') == RUN, 'Retained plan run differs')
    boot_bindings = validate_window07_boot_artifacts(window_dir, continuity['window'],
                                                     continuity['boot'], plan)
    input_hashes = supplemental['supplemental']['input_sha256']
    raw_name = supplemental['raw_filename']
    blocked_name = supplemental['blocked_filename']
    raw = original.park.read_json(base / raw_name, 'Original Window03 raw capture')
    blocked = original.park.read_json(base / blocked_name, 'Original Window03 Blocked result')
    index = 2
    intent = original.verify_intent(base, plan, index,
        original.park.read_json(base / 'lvms03-start-intent.json', 'Frozen start intent')['primary']['filename'],
        original.park.read_json(window_dir / continuity_name, 'Continuity receipt')['platform_receipt_filename'],
        source_dir)
    window04_bridge = validate_window04_bridge(base, plan, intent, original)
    window05_bridge = validate_window05_bridge(base, plan, intent, original)
    closed_history = validate_closed_history(base, window_dir, plan, intent, window04_bridge)
    require(blocked.get('assessment') == 'Blocked' and raw.get('schema') == 'lvms03-case-raw-v1' and
            _file_sha(base / blocked_name) == input_hashes[blocked_name] and
            _file_sha(base / raw_name) == input_hashes[raw_name],
            'Original Blocked/raw Window03 evidence does not match supplemental proof')
    return {'base': base, 'window_dir': window_dir, 'source_dir': source_dir,
            'original': original, 'plan': plan, 'index': index, 'intent': intent,
            'raw': raw, 'raw_name': raw_name, 'blocked_name': blocked_name,
            'supplemental': supplemental, 'continuity': continuity,
            'continuity_path': continuity_path, 'supplemental_path': supplemental_path,
            'supplemental_module': supplemental_module, 'own_source': own_source,
            'own_source_dir': own_source_dir, 'frozen_source': frozen_source,
            'frozen_v5_dir': frozen_v5_dir, 'frozen_v5': frozen_v5,
            'boot_bindings': boot_bindings, 'window04_bridge': window04_bridge,
            'window05_bridge': window05_bridge, 'closed_history': closed_history}


def derive_window03_stop_candidate(original_candidate, historical_guest, original_receipt_sha,
        admission_sha, window03, window03_sha, historical_map, historical_map_sha,
        window03_prestart, window03_prestart_sha, window03_boot, window03_boot_sha,
        window03_intent_raw, historical_candidate, stop_meta, stop_result_meta,
        window04_prestart_meta, pool_root, index):
    """Derive the stop-03 device number only through the recorded original→03 chain."""
    historical_rebind = historical_guest.get('resume_device_rebind', {})
    path = original_candidate.get('path')
    historical_prior_meta = historical_map.get('backing_file_metadata', {}).get(path)
    historical_prestart_meta = window03_prestart.get('host_capture', {}).get(
        'backing_file_metadata', {}).get(path)
    require(original_receipt_sha == historical_guest.get('host_backing_receipt_sha256') and
            admission_sha == historical_guest.get('admission_receipt_sha256'),
            'Original Window03 capture does not bind unchanged admission/device receipt bytes')
    require(window03.get('schema') == 'lvms-ha-followon-window-v1' and
            window03_sha and historical_map_sha == window03.get('prior_host_raw_sha256') ==
                historical_rebind.get('prior_host_raw_sha256') and
            window03_prestart_sha == historical_rebind.get('prestart_capture_sha256') and
            window03_boot_sha == historical_rebind.get('boot_result_sha256') and
            window03_boot.get('intent_sha256') == sha(window03_intent_raw) and
            window03_prestart.get('window_sha256') == window03_sha and
            window03_prestart.get('source_sha256') == window03_boot.get('source_sha256') and
            window03_boot.get('source_sha256', {}).get('resume-ha-window-v2.py') ==
                '9852b609bedcf7c07394694621d79b9c7babf95ce32e1e80f3523d0abebdc292' and
            window03_prestart.get('host_capture_sha256') ==
                sha(_canonical(window03_prestart.get('host_capture'))) and
            isinstance(historical_prior_meta, dict) and isinstance(historical_prestart_meta, dict) and
            historical_prior_meta.get('device') == original_candidate.get('device') and
            historical_prestart_meta.get('device') == historical_candidate.get('device') and
            historical_prestart_meta.get('inode') == historical_candidate.get('inode') and
            all(historical_prior_meta.get(field) == historical_prestart_meta.get(field)
                for field in ('path', 'realpath', 'inode', 'mode', 'regular_file', 'symlink')),
            'Historical Window03 rebind lacks its exact original prestart/boot/raw chain')
    require(isinstance(stop_meta, dict) and isinstance(stop_result_meta, dict) and
            isinstance(window04_prestart_meta, dict) and
            all(stop_meta.get(field) == stop_result_meta.get(field) for field in
                ('path', 'realpath', 'inode', 'device', 'mode', 'regular_file', 'symlink')) and
            stop_meta.get('device') == historical_candidate.get('device') ==
                historical_rebind.get('current_device') and
            historical_rebind.get('prior_device') == original_candidate.get('device') and
            historical_rebind.get('inode') == original_candidate.get('inode') ==
                historical_candidate.get('inode') == stop_meta.get('inode') and
            all(original_candidate.get(field) == historical_candidate.get(field) == stop_meta.get(field)
                for field in ('path', 'realpath', 'inode')) and
            original_candidate.get('regular_file') is True and
            historical_candidate.get('filesystem_uuid') == 'd393b43f-74f5-4258-a062-0ec58abafaf6' and
            historical_candidate.get('volume_id') == 'vol-0feed281b9c216829' and
            historical_candidate.get('pool_mountpoint') == pool_root and
            stop_meta.get('path') == path and stop_meta.get('regular_file') is True and
            stop_meta.get('symlink') is False and
            all(stop_meta.get(field) == window04_prestart_meta.get(field) for field in
                ('path', 'realpath', 'inode', 'device', 'mode', 'regular_file', 'symlink')),
            'Original candidate does not bind through recorded Window03 to stop/prestart host maps')
    candidate = copy.deepcopy(original_candidate)
    candidate['device'] = stop_meta['device']
    return candidate, {'original_device': original_candidate.get('device'),
        'window03_device': historical_candidate.get('device'), 'stop03_device': stop_meta.get('device'),
        'inode': stop_meta.get('inode'), 'path': path,
        'original_receipt_sha256': original_receipt_sha, 'admission_receipt_sha256': admission_sha,
        'window03_sha256': window03_sha, 'window03_prior_map_sha256': historical_map_sha,
        'window03_prestart_sha256': window03_prestart_sha, 'window03_boot_sha256': window03_boot_sha}


def derive_window04_stop_candidate(candidate, historical_binding, runtime_rebind,
        runtime_stat, prestart04_meta, stop04_meta, stop04_result_meta,
        prestart05_meta, current_meta, expected_inode):
    """Bridge 04 evidence to 05; require exact st_dev inside epoch 04 only."""
    path = candidate.get('path')
    stable = ('path', 'realpath', 'inode', 'mode', 'regular_file', 'symlink')
    require(path and candidate.get('inode') == expected_inode and
            historical_binding.get('original_device') == runtime_rebind.get('old_device') and
            historical_binding.get('stop03_device') == runtime_rebind.get('current_device') and
            candidate.get('device') == historical_binding.get('stop03_device') and
            runtime_rebind.get('inode') == expected_inode and
            runtime_stat.get('path') == path and
            all(isinstance(item, dict) for item in
                (runtime_stat, prestart04_meta, stop04_meta, stop04_result_meta, prestart05_meta, current_meta)),
            'Original→03→04 candidate/runtime binding is incomplete')
    # Same running epoch: runtime, 04 prestart, stop raw, and stop result must
    # agree on the exact host device as well as stable file identity.
    epoch04 = (runtime_stat, prestart04_meta, stop04_meta, stop04_result_meta)
    require(all(all(item.get(field) == prestart04_meta.get(field) for field in stable)
                  for item in epoch04) and
            all(item.get('device') == runtime_rebind.get('current_device') for item in epoch04) and
            candidate.get('path') == prestart04_meta.get('path') and
            candidate.get('realpath') == prestart04_meta.get('realpath') and
            candidate.get('inode') == prestart04_meta.get('inode') and
            candidate.get('regular_file') is True and
            all(item.get('regular_file') is True and item.get('symlink') is False for item in epoch04),
            'Within-04-epoch host device/file metadata is not exact')
    # Across the 04→05 reboot, st_dev may change. Keep exact path/realpath,
    # inode, mode, file type and link state, then translate only the copy.
    require(all(stop04_meta.get(field) == prestart05_meta.get(field) == current_meta.get(field)
                for field in stable) and
            current_meta.get('regular_file') is True and current_meta.get('symlink') is False and
            prestart05_meta.get('device') == current_meta.get('device'),
            'Cross-epoch 04→05 identity or current prestart device binding changed')
    translated = copy.deepcopy(candidate)
    translated['device'] = stop04_meta['device']
    translated['mode'] = stop04_meta['mode']
    return translated, {'schema':'lvms05-cleanup-device-bridge-v1',
        'original_device':historical_binding.get('original_device'),
        'window03_device':historical_binding.get('window03_device'),
        'window04_device':stop04_meta['device'], 'window05_device':current_meta['device'],
        'inode':expected_inode, 'mode':stop04_meta['mode'], 'path':path,
        'within_window04_st_dev_exact':True,
        'cross_window04_to_05_st_dev_equal_required':False}


def derive_window05_stop_candidate(candidate, historical_binding, runtime_rebind,
        runtime_stat, prestart05_meta, stop05_meta, stop05_result_meta,
        prestart06_meta, current_meta, expected_inode):
    """Extend the retained candidate through Window05, preserving epoch boundaries."""
    path = candidate.get('path')
    stable = ('path', 'realpath', 'inode', 'mode', 'regular_file', 'symlink')
    require(path and candidate.get('inode') == expected_inode and
            candidate.get('device') == historical_binding.get('window04_device') and
            historical_binding.get('original_device') == runtime_rebind.get('old_device') and
            runtime_rebind.get('inode') == expected_inode and
            all(isinstance(item, dict) for item in
                (runtime_stat, prestart05_meta, stop05_meta, stop05_result_meta, prestart06_meta, current_meta)),
            'Original→03→04 candidate/Window05 runtime binding is incomplete')
    epoch05 = (runtime_stat, prestart05_meta, stop05_meta, stop05_result_meta)
    require(all(all(item.get(field) == prestart05_meta.get(field) for field in stable)
                   for item in epoch05) and
            all(item.get('device') == runtime_rebind.get('current_device') for item in epoch05) and
            runtime_rebind.get('current_device') == prestart05_meta.get('device') ==
                stop05_meta.get('device') == stop05_result_meta.get('device') and
            all(item.get('regular_file') is True and item.get('symlink') is False for item in epoch05) and
            candidate.get('path') == prestart05_meta.get('path') and
            candidate.get('realpath') == prestart05_meta.get('realpath') and
            candidate.get('inode') == prestart05_meta.get('inode') and
            candidate.get('regular_file') is True,
            'Window05 within-epoch host device/file metadata is not exact')
    require(all(stop05_meta.get(field) == prestart06_meta.get(field) == current_meta.get(field)
                for field in stable) and
            current_meta.get('regular_file') is True and current_meta.get('symlink') is False and
            prestart06_meta.get('device') == current_meta.get('device'),
            'Cross-epoch Window05→06 identity or current prestart device binding changed')
    translated = copy.deepcopy(candidate)
    translated['device'] = stop05_meta['device']
    translated['mode'] = stop05_meta['mode']
    return translated, {'schema':'lvms07-cleanup-device-bridge-v1',
        'original_device':historical_binding.get('original_device'),
        'window03_device':historical_binding.get('window03_device'),
        'window04_device':historical_binding.get('window04_device'),
        'window05_device':stop05_meta['device'], 'window07_device':current_meta['device'],
        'inode':expected_inode, 'mode':stop05_meta['mode'], 'path':path,
        'within_window05_st_dev_exact':True,
        'cross_window05_to_06_st_dev_equal_required':False}


def validate_window04_bridge(base, plan, intent, original):
    """Validate the complete closed Window04 runtime→stop chain before Window05 use."""
    w4 = Path(base) / 'case-window-04'
    names = {'runtime':'cleanup-ha-live-check-20261117T043828942756Z.json',
        'stop_result':'lvms-final-ha-stop-window04-v3-result.json',
        'stop_raw':'final-ha-offline-host-raw-v3.json',
        'window':'window.json','boot':'ha-resume-boot-result.json',
        'prestart':'ha-resume-boot-prestart-capture.json'}
    files = {key:direct_file(w4, name, 'Window04 ' + key) for key,name in names.items()}
    expected_hashes = {'runtime':WINDOW04_RUNTIME_SHA256,'stop_result':STOP04_RESULT_SHA256,
        'stop_raw':STOP04_RAW_SHA256,'window':WINDOW04_WINDOW_SHA256,
        'boot':WINDOW04_BOOT_SHA256,'prestart':WINDOW04_PRESTART_SHA256}
    require(all(sha(files[key].read_bytes()) == digest for key,digest in expected_hashes.items()),
            'Closed Window04 runtime/stop bridge file hash differs')
    runtime = load_json(files['runtime'],'Window04 qualified runtime')
    runtime_raw_path = direct_file(w4, runtime.get('raw_filename'),'Window04 raw runtime capture')
    runtime_raw = load_json(runtime_raw_path,'Window04 raw runtime capture')
    window = load_json(files['window'],'Window04 window')
    boot = load_json(files['boot'],'Window04 boot result')
    prestart = load_json(files['prestart'],'Window04 prestart map')
    stop = load_json(files['stop_result'],'Window04 final stop result')
    stop_raw = load_json(files['stop_raw'],'Window04 final host raw')
    primary_blocked_path = w4/'cleanup-execution/result.json'
    supplemental_blocked_path = w4/'supplemental-cleanup04-execution-v1/result.json'
    primary_outcome_path = Path(base)/'lvms03-window04-outcome.json'
    supplemental_outcome_path = Path(base)/'cleanup04-supplemental-parent-outcome.json'
    require(sha(primary_blocked_path.read_bytes()) == WINDOW04_PRIMARY_BLOCKED_RESULT_SHA256 and
            sha(supplemental_blocked_path.read_bytes()) == WINDOW04_SUPPLEMENTAL_BLOCKED_RESULT_SHA256 and
            sha(primary_outcome_path.read_bytes()) == WINDOW04_PRIMARY_OUTCOME_SHA256 and
            sha(supplemental_outcome_path.read_bytes()) == WINDOW04_SUPPLEMENTAL_OUTCOME_SHA256 and
            not (w4/'lvms03-cleanup-successor04-apply-intent.json').exists() and
            not (w4/'lvms03-cleanup-successor04-apply-result.json').exists(),
            'Window04 parent receipts changed or a cleanup apply marker exists')
    primary_blocked = load_json(primary_blocked_path,'Original Window04 coordinator Blocked result')
    supplemental_blocked = load_json(supplemental_blocked_path,'Window04 supplemental parent Blocked result')
    require(primary_blocked.get('assessment') == 'Blocked' and primary_blocked.get('exit') == 2 and
            primary_blocked.get('phase') == 'fresh-runtime-before' and
            supplemental_blocked.get('assessment') == 'Blocked' and supplemental_blocked.get('exit') == 2 and
            supplemental_blocked.get('phase') == 'cleanup-preview' and
            'ModuleNotFoundError' in supplemental_blocked.get('error','') and
            'lvms_operator_install' in supplemental_blocked.get('error',''),
            'Window04 parent failures do not match the preserved pre-cleanup holds')
    require(sha(runtime_raw_path.read_bytes()) == WINDOW04_RUNTIME_RAW_SHA256 and
            runtime.get('schema') == 'lvms-ha-cleanup-runtime-v1' and
            runtime.get('assessment') == 'Observed' and runtime.get('phase') == 'before' and
            runtime.get('host_boot_id') == WINDOW04_BOOT_ID and
            runtime.get('frozen_manifest_sha256') == FROZEN_V3_MANIFEST_SHA256 and
            runtime.get('policy_sha256') == POLICY_SHA256 and
            runtime.get('guest_inventory_known') is True and
            runtime.get('disk_inventory_known') is True and
            runtime.get('csi_handle_inventory_known') is True and
            isinstance(runtime.get('guest_map_source_sha256'), str) and
            len(runtime['guest_map_source_sha256']) == 64 and
            runtime.get('window_sha256') == WINDOW04_WINDOW_SHA256 and
            runtime.get('boot_result_sha256') == WINDOW04_BOOT_SHA256 and
            runtime.get('prestart_sha256') == WINDOW04_PRESTART_SHA256 and
            runtime.get('raw_sha256') == WINDOW04_RUNTIME_RAW_SHA256 and
            runtime_raw.get('phase') == 'before' and
            runtime_raw.get('preboot_device_rebinds') == runtime.get('preboot_device_rebinds') and
            window.get('window_id') == 'case-window-04' and window.get('host_boot_id') == WINDOW04_BOOT_ID and
            boot.get('schema') == 'lvms-ha-resume-boot-result-v1' and
            prestart.get('window_sha256') == WINDOW04_WINDOW_SHA256 and
            prestart.get('host_capture_sha256') == sha(_canonical(prestart.get('host_capture'))),
            'Window04 runtime/raw/window/boot/prestart bindings disagree')
    require(stop.get('schema') == 'lvms-final-ha-stop-window04-v3-result-v1' and
            stop.get('run') == RUN and stop.get('window_sha256') == WINDOW04_WINDOW_SHA256 and
            stop.get('boot_result_sha256') == WINDOW04_BOOT_SHA256 and
            stop.get('prestart_capture_sha256') == WINDOW04_PRESTART_SHA256 and
            stop.get('auto_stop_timer_unchanged') is True and
            stop.get('all_six_domains_off') is True and stop.get('destroy_or_force_performed') is False and
            stop.get('host_stop_performed') is False and
            stop_raw.get('host_boot_id') == WINDOW04_BOOT_ID and
            stop_raw.get('backing_file_metadata') == stop.get('final_backing_file_metadata') and
            len(stop_raw.get('backing_file_metadata',{})) == 19,
            'Window04 stop pair is incomplete, changed, or not six-guest graceful')
    expected_domains = {n['name'] for n in plan['nodes']} | {
        'ostest_' + n['hostname'].replace('-', '_') for n in plan['nodes']}
    require(set(stop.get('domain_state',{})) == expected_domains and
            all(v == 'shut off' for v in stop['domain_state'].values()) and
            set(stop_raw.get('domains',{})) == expected_domains and
            all(v.get('state') == 'shut off' for v in stop_raw['domains'].values()),
            'Window04 stop/raw do not bind all six planned guests off')
    chronology = (time_utc(window.get('started_utc'),'Window04 start'),
        time_utc(prestart.get('captured_utc'),'Window04 prestart capture'),
        time_utc(boot.get('completed_utc'),'Window04 boot completion'),
        time_utc(runtime.get('observed_utc'),'Window04 runtime observation'),
        time_utc(stop.get('completed_utc'),'Window04 stop completion'),
        time_utc(stop_raw.get('captured_utc'),'Window04 offline stop capture'))
    require(list(chronology) == sorted(chronology),
            'Window04 prestart/runtime/stop chronology is inconsistent')
    require(stop_raw.get('pool_mount') == stop.get('pool_mount') and
            stop_raw['pool_mount'].get('target') == plan['pool_root'] and
            stop_raw['pool_mount'].get('fstype') == 'xfs' and
            stop_raw['pool_mount'].get('uuid') == 'd393b43f-74f5-4258-a062-0ec58abafaf6' and
            'rw' in stop_raw['pool_mount'].get('options','').split(','),
            'Window04 stop EBS/XFS pool identity differs')
    pool_mount = runtime_raw.get('current_pool_mount',{})
    require(pool_mount.get('target') == plan['pool_root'] and pool_mount.get('fstype') == 'xfs' and
            pool_mount.get('uuid') == stop_raw['pool_mount']['uuid'] and
            runtime_raw.get('current_pool_serial') == 'vol0feed281b9c216829' and
            any(m.get('mountpoint') == plan['pool_root'] and m.get('volume_id') == 'vol-0feed281b9c216829'
                and m.get('filesystem_uuid') == pool_mount.get('uuid') and m.get('mode') == 'rw'
                for m in runtime_raw.get('host',{}).get('resume_pool_binding',{}).get('mounts',[])) and
            any(m.get('mountpoint') == plan['pool_root'] and m.get('volume_id') == 'vol-0feed281b9c216829'
                and m.get('filesystem_uuid') == pool_mount.get('uuid') and m.get('mode') == 'rw'
                for m in prestart.get('pool_mounts',[])),
            'Window04 runtime/prestart/stop do not bind the same EBS serial and XFS UUID')
    intent_identity = intent.get('original_volume_identity')
    require(original.added.identity_binding(runtime.get('original_volume_identity',{})) == intent_identity,
            'Window04 runtime original volume identity differs from original admission intent')
    runtime_nodes = {row.get('metadata',{}).get('name'):row for row in runtime_raw.get('nodes',[])}
    guest_storage = runtime.get('guest_storage',{})
    require(set(runtime.get('current_node_boot_ids',{})) == {'master-0','master-1','master-2'} and
            set(guest_storage) == {'master-0','master-1','master-2'} and
            set(runtime_nodes) == {'master-0','master-1','master-2'},
            'Window04 runtime boot/guest map is incomplete')
    per_node = {}
    for idx in (1,2):
        hostname = 'master-' + str(idx)
        admitted = load_json(Path(base)/f'added-{hostname}-admitted.json', 'Window04-bound original admission')
        receipt_name = admitted.get('device_receipt_filename')
        receipt_path = direct_file(base, receipt_name, 'Original device receipt')
        device_receipt = load_json(receipt_path,'Original device receipt')
        candidate = device_receipt.get('host',{}).get('candidate',{})
        path = str(Path(plan['pool_root'])/f'{hostname}-lvms-data.qcow2')
        rebind = runtime.get('preboot_device_rebinds',{}).get(str(idx),{})
        premeta = prestart.get('host_capture',{}).get('backing_file_metadata',{}).get(path,{})
        stopmeta = stop_raw.get('backing_file_metadata',{}).get(path,{})
        stopresultmeta = stop.get('final_backing_file_metadata',{}).get(path,{})
        stat_rows = [x for x in runtime_raw.get('host',{}).get('stat',[]) if x.get('path') == path]
        require(len(stat_rows) == 1 and candidate.get('path') == path and
                candidate.get('device') == rebind.get('old_device') and
                rebind.get('current_device') == premeta.get('device') == stopmeta.get('device') ==
                    stopresultmeta.get('device') == stat_rows[0].get('device') and
                candidate.get('inode') == rebind.get('inode') == premeta.get('inode') ==
                    stopmeta.get('inode') == stat_rows[0].get('inode') and
                admitted.get('result',{}).get('metadata',{}).get('uid') ==
                    runtime_raw.get('host',{}).get('added_os_backings',{}).get(plan['nodes'][idx]['disk_path'],{}).get('admitted_node_uid') and
                runtime_nodes.get(hostname,{}).get('metadata',{}).get('uid') ==
                    admitted.get('result',{}).get('metadata',{}).get('uid'),
                'Window04 runtime host/device/guest map is not bound to the original admission: ' + hostname)
        stable_fields=('path','realpath','inode','mode','regular_file','symlink')
        require(all(all(meta.get(field) == premeta.get(field) for field in stable_fields)
                    for meta in (stat_rows[0],stopmeta,stopresultmeta)) and
                premeta.get('regular_file') is True and premeta.get('symlink') is False and
                premeta.get('device') == stat_rows[0].get('device') == stopmeta.get('device') ==
                    stopresultmeta.get('device'),
                'Window04 same-epoch device/path/inode/mode/type/symlink metadata differs: ' + hostname)
        guest = guest_storage[hostname]
        raw_guest = runtime_raw.get('host',{}).get('guest_raw',{}).get(hostname,{})
        require(guest.get('node_boot_id') == runtime.get('current_node_boot_ids',{}).get(hostname) ==
                    runtime_nodes[hostname].get('status',{}).get('nodeInfo',{}).get('bootID') and
                guest.get('system_uuid','').lower() == plan['nodes'][idx]['uuid'].lower() and
                guest.get('data_serial') == f'lvms-master-{idx}-data' and guest.get('data_disk_path') == '/dev/vda' and
                guest.get('root_disk_path') == '/dev/sda' and guest.get('labvg_pv') == '/dev/vda' and
                guest.get('pv_count') == 1 and raw_guest.get('system_uuid','').lower() == plan['nodes'][idx]['uuid'].lower() and
                raw_guest.get('boot_id') == guest.get('node_boot_id') and
                raw_guest.get('policy_sha256') == POLICY_SHA256,
                'Window04 runtime guest storage map differs from original admission/policy: ' + hostname)
        per_node[str(idx)]={'path':path,'inode':candidate['inode'],'mode':premeta.get('mode'),
            'original_device':candidate['device'],'window04_device':premeta['device'],
            'admission_sha256':sha((Path(base)/f'added-{hostname}-admitted.json').read_bytes()),
            'device_receipt_sha256':sha(receipt_path.read_bytes())}
    return {'runtime_sha256':WINDOW04_RUNTIME_SHA256,'runtime_raw_sha256':WINDOW04_RUNTIME_RAW_SHA256,
        'stop_result_sha256':STOP04_RESULT_SHA256,'stop_raw_sha256':STOP04_RAW_SHA256,
        'window_sha256':WINDOW04_WINDOW_SHA256,'boot_sha256':WINDOW04_BOOT_SHA256,
        'prestart_sha256':WINDOW04_PRESTART_SHA256,'node_bindings':per_node,
        'primary_blocked_result_sha256':WINDOW04_PRIMARY_BLOCKED_RESULT_SHA256,
        'supplemental_blocked_result_sha256':WINDOW04_SUPPLEMENTAL_BLOCKED_RESULT_SHA256,
        'primary_outcome_sha256':WINDOW04_PRIMARY_OUTCOME_SHA256,
        'supplemental_outcome_sha256':WINDOW04_SUPPLEMENTAL_OUTCOME_SHA256}


def validate_window05_bridge(base, plan, intent, original):
    """Bind the qualified Window05 runtime and graceful stop to the next epoch."""
    base = Path(base)
    w5 = base / 'case-window-05'
    names = {'runtime': WINDOW05_RUNTIME_NAME, 'window': 'window.json',
        'boot': 'ha-resume-boot-result.json', 'prestart': 'ha-resume-boot-prestart-capture.json',
        'stop_result': WINDOW05_STOP_NAME, 'stop_raw': WINDOW05_STOP_RAW_NAME,
        'identity_summary': WINDOW05_IDENTITY_SUMMARY_NAME,
        'no_mutation': 'cleanup05-no-mutation-closure.json'}
    paths = {key: direct_file(w5, name, 'Window05 ' + key) for key, name in names.items()}
    held_path = w5 / WINDOW05_HELD_SUMMARY_NAME
    require(not held_path.parent.is_symlink() and held_path.is_file() and not held_path.is_symlink(),
            'Canonical Window05 held-runtime summary is missing or unsafe')
    outcome_path = direct_file(base, 'lvms03-window05-outcome.json', 'Window05 original outcome')
    blocked_path = direct_file(w5 / 'cleanup05-execution', 'result.json', 'Window05 original Blocked result')
    runtime_raw = None
    runtime = load_json(paths['runtime'], 'Window05 qualified runtime')
    runtime_raw_path = direct_file(w5, runtime.get('raw_filename'), 'Window05 runtime raw capture')
    runtime_raw = load_json(runtime_raw_path, 'Window05 runtime raw capture')
    stop_alias_path = direct_file(w5, WINDOW05_STOP_ALIAS, 'Window05 stop-result receipt')
    stop_raw_alias_path = direct_file(w5, WINDOW05_RAW_ALIAS, 'Window05 stop-raw receipt')
    require(all(sha(path.read_bytes()) == expected for path, expected in (
                (paths['runtime'], WINDOW05_RUNTIME_RECEIPT_SHA256),
                (runtime_raw_path, WINDOW05_RUNTIME_RAW_SHA256),
                (paths['window'], WINDOW05_WINDOW_SHA256),
                (paths['boot'], WINDOW05_BOOT_SHA256),
                (paths['prestart'], WINDOW05_PRESTART_SHA256),
                (paths['stop_result'], WINDOW05_STOP_RESULT_SHA256),
                (paths['stop_raw'], WINDOW05_STOP_RAW_SHA256),
                (stop_alias_path, WINDOW05_STOP_RESULT_SHA256),
                (stop_raw_alias_path, WINDOW05_STOP_RAW_SHA256),
                (blocked_path, WINDOW05_BLOCKED_RESULT_SHA256),
                (outcome_path, WINDOW05_OUTCOME_SHA256),
                (held_path, WINDOW05_HELD_SUMMARY_SHA256),
                (paths['identity_summary'], WINDOW05_IDENTITY_SUMMARY_SHA256),
                (paths['no_mutation'], WINDOW05_NO_MUTATION_CLOSURE_SHA256))),
            'Window05 bridge file hashes differ from the sealed stopped evidence')
    require(paths['stop_result'].read_bytes() == stop_alias_path.read_bytes() and
            paths['stop_raw'].read_bytes() == stop_raw_alias_path.read_bytes(),
            'Window05 root aliases do not reproduce the closed stop pair bytes')
    window = load_json(paths['window'], 'Window05 window')
    boot = load_json(paths['boot'], 'Window05 boot result')
    prestart = load_json(paths['prestart'], 'Window05 prestart map')
    stop = load_json(paths['stop_result'], 'Window05 final stop result')
    stop_raw = load_json(paths['stop_raw'], 'Window05 final stop raw')
    blocked = load_json(blocked_path, 'Window05 original Blocked result')
    outcome = load_json(outcome_path, 'Window05 original outcome')
    held = load_json(held_path, 'Window05 canonical held-runtime summary')
    identity_summary = load_json(paths['identity_summary'], 'Window05 identity summary')
    mutation = load_json(paths['no_mutation'], 'Window05 no-mutation closure')
    cloud_path = direct_file(w5, window.get('cloud_binding_filename'), 'Window05 cloud binding')
    cloud = load_json(cloud_path, 'Window05 cloud binding')
    require(window.get('schema') == WINDOW_SCHEMA and window.get('run') == RUN and
            window.get('window_id') == 'case-window-05' and window.get('instance_id') == INSTANCE_ID and
            window.get('host_boot_id') == WINDOW05_BOOT_ID and window.get('previous_host_boot_id') == WINDOW04_BOOT_ID and
            window.get('cloud_binding_sha256') == sha(cloud_path.read_bytes()),
            'Window05 window identity/cloud binding differs')
    require(window.get('prior_stop_result_filename') == 'lvms-window04-stop-v3-result.json' and
            window.get('prior_stop_result_sha256') == STOP04_RESULT_SHA256 and
            window.get('prior_host_raw_filename') == 'lvms-window04-offline-host-raw-v3.json' and
            window.get('prior_host_raw_sha256') == STOP04_RAW_SHA256,
            'Window05 does not directly continue from the exact Window04 stop pair')
    for dirname_key, manifest_key in (('ha_source_dirname', 'ha_source_manifest_sha256'),
                                      ('cleanup_source_dirname', 'cleanup_source_manifest_sha256')):
        source_dir = w5 / window.get(dirname_key, '')
        manifest_path = direct_file(source_dir, 'source-manifest.json', 'Window05 historical source manifest')
        manifest = load_json(manifest_path, 'Window05 historical source manifest')
        files = manifest.get('files_sha256')
        require(window.get(manifest_key) == sha(manifest_path.read_bytes()) and isinstance(files, dict) and files,
                'Window05 historical source manifest/window binding differs')
        require({p.name for p in source_dir.glob('*.py')} == set(files) and
                all(sha(direct_file(source_dir, name, 'Window05 staged source').read_bytes()) == digest
                    for name, digest in files.items()),
                'Window05 staged source closure differs from its pinned manifest')
    source_review_path = direct_file(w5, 'source-review.json', 'Window05 source review')
    source_review = load_json(source_review_path, 'Window05 source review')
    require(window.get('source_review_sha256') == sha(source_review_path.read_bytes()) and
            source_review.get('review_complete') is True and
            source_review.get('ha_source_manifest_sha256') == window.get('ha_source_manifest_sha256') and
            source_review.get('cleanup_source_manifest_sha256') == window.get('cleanup_source_manifest_sha256'),
            'Window05 source review does not bind both staged closures')
    require(boot.get('schema') == 'lvms-ha-resume-boot-result-v1' and
            boot.get('old_guests_remain_off') is True and
            boot.get('kubernetes_readiness_or_LVMS_verdict') == 'not evaluated' and
            prestart.get('window_sha256') == WINDOW05_WINDOW_SHA256 and
            prestart.get('source_sha256') == boot.get('source_sha256') and
            prestart.get('host_capture_sha256') == sha(_canonical(prestart.get('host_capture'))),
            'Window05 boot/prestart evidence does not bind the exact running epoch')
    require(cloud.get('instance_id') == INSTANCE_ID and cloud.get('instance_type') == 'r7i.2xlarge' and
            cloud.get('attachment_set_unchanged') is True and
            isinstance(cloud.get('previous_volume_ids'), list) and
            set(cloud.get('previous_volume_ids', [])) == set(cloud.get('current_volume_ids', [])) ==
                set(cloud.get('volume_ids', [])) and len(set(cloud.get('volume_ids', []))) == 5 and
            cloud.get('host_boot_id') == WINDOW05_BOOT_ID,
            'Window05 cloud receipt does not preserve the same five EBS attachments/current boot')
    require(runtime.get('schema') == 'lvms-ha-cleanup-runtime-v1' and
            runtime.get('assessment') == 'Observed' and runtime.get('phase') == 'before' and
            runtime.get('host_boot_id') == WINDOW05_BOOT_ID and
            runtime.get('window_sha256') == WINDOW05_WINDOW_SHA256 and
            runtime.get('boot_result_sha256') == WINDOW05_BOOT_SHA256 and
            runtime.get('prestart_sha256') == WINDOW05_PRESTART_SHA256 and
            runtime.get('raw_sha256') == WINDOW05_RUNTIME_RAW_SHA256 and
            runtime_raw.get('phase') == 'before' and
            runtime_raw.get('preboot_device_rebinds') == runtime.get('preboot_device_rebinds') and
            runtime.get('frozen_manifest_sha256') == FROZEN_V3_MANIFEST_SHA256 and
            runtime.get('policy_sha256') == POLICY_SHA256 and
            runtime.get('guest_inventory_known') is True and runtime.get('disk_inventory_known') is True and
            runtime.get('csi_handle_inventory_known') is True and
            runtime.get('operator', {}).get('assessment') == 'Operator snapshot qualified' and
            runtime.get('operator_image') ==
                'registry.redhat.io/lvms4/lvms-rhel9-operator@sha256:0207bd072068344d11ef68de053022d2c9e797b2dc74eedf8409adfc01757d39' and
            runtime.get('workload_image') and runtime.get('workload_image_binding_sha256') and
            set(runtime.get('workload_actual_images', {})) == {'lvms-io', 'lvms-reader'} and
            all(item.get('image_ids') for item in runtime.get('workload_actual_images', {}).values()),
            'Window05 qualified runtime/raw/window/boot/prestart bindings disagree')
    require(runtime_raw.get('current_pool_mount', {}).get('target') == plan['pool_root'] and
            runtime_raw['current_pool_mount'].get('fstype') == 'xfs' and
            runtime_raw['current_pool_mount'].get('uuid') == 'd393b43f-74f5-4258-a062-0ec58abafaf6' and
            runtime_raw.get('current_pool_serial') == 'vol0feed281b9c216829' and
            any(item.get('mountpoint') == plan['pool_root'] and
                item.get('volume_id') == 'vol-0feed281b9c216829' and
                item.get('filesystem_uuid') == 'd393b43f-74f5-4258-a062-0ec58abafaf6' and
                item.get('mode') == 'rw' for item in runtime_raw.get('host', {}).get('resume_pool_binding', {}).get('mounts', [])),
            'Window05 live runtime does not bind the selected EBS serial and XFS pool')
    require(stop.get('schema') == 'lvms-final-ha-stop-window05-v3-result-v1' and
            stop.get('run') == RUN and stop.get('window_sha256') == WINDOW05_WINDOW_SHA256 and
            stop.get('boot_result_sha256') == WINDOW05_BOOT_SHA256 and
            stop.get('prestart_capture_sha256') == WINDOW05_PRESTART_SHA256 and
            stop.get('cloud_binding_sha256') == window.get('cloud_binding_sha256') and
            stop.get('auto_stop_timer_unchanged') is True and stop.get('all_six_domains_off') is True and
            stop.get('destroy_or_force_performed') is False and stop.get('host_stop_performed') is False and
            stop_raw.get('host_boot_id') == WINDOW05_BOOT_ID and
            stop_raw.get('backing_file_metadata') == stop.get('final_backing_file_metadata') and
            len(stop_raw.get('backing_file_metadata', {})) == 19,
            'Window05 stop pair is incomplete, changed, or not six-guest graceful')
    expected_domains = {n['name'] for n in plan['nodes']} | {
        'ostest_' + n['hostname'].replace('-', '_') for n in plan['nodes']}
    require(set(stop.get('domain_state', {})) == expected_domains and
            all(v == 'shut off' for v in stop['domain_state'].values()) and
            set(stop_raw.get('domains', {})) == expected_domains and
            all(v.get('state') == 'shut off' for v in stop_raw['domains'].values()),
            'Window05 stop/raw do not bind all six planned guests off')
    require(stop_raw.get('pool_mount', {}).get('target') == plan['pool_root'] and
            stop_raw['pool_mount'].get('fstype') == 'xfs' and
            stop_raw['pool_mount'].get('uuid') == 'd393b43f-74f5-4258-a062-0ec58abafaf6' and
            'rw' in stop_raw['pool_mount'].get('options', '').split(','),
            'Window05 stop does not bind the retained XFS pool')
    pool_mounts = prestart.get('pool_mounts', [])
    require(len(pool_mounts) == 3 and len({item.get('mountpoint') for item in pool_mounts}) == 3 and
            len({item.get('filesystem_uuid') for item in pool_mounts}) == 3 and
            all(item.get('volume_id') in set(cloud['volume_ids']) and item.get('filesystem_uuid') and
                item.get('mode') in {'rw', 'ro'} for item in pool_mounts) and
            sum(item.get('mountpoint') == plan['pool_root'] and item.get('mode') == 'rw' and
                item.get('filesystem_uuid') == 'd393b43f-74f5-4258-a062-0ec58abafaf6'
                for item in pool_mounts) == 1 and
            all(item.get('mode') == 'ro' for item in pool_mounts if item.get('mountpoint') != plan['pool_root']),
            'Window05 prestart pools do not bind to the exact five-volume cloud set')
    chronology = (time_utc(window.get('started_utc'), 'Window05 start'),
        time_utc(prestart.get('captured_utc'), 'Window05 prestart'),
        time_utc(boot.get('completed_utc'), 'Window05 boot completion'),
        time_utc(runtime.get('observed_utc'), 'Window05 runtime observation'),
        time_utc(stop.get('completed_utc'), 'Window05 stop completion'),
        time_utc(stop_raw.get('captured_utc'), 'Window05 stop capture'))
    require(list(chronology) == sorted(chronology), 'Window05 prestart/runtime/stop chronology is inconsistent')
    prior_raw_path = direct_file(base, 'lvms-window04-offline-host-raw-v3.json', 'Window04 prior raw map')
    prior_stop_raw = load_json(prior_raw_path, 'Window04 prior raw map')
    old_map = prior_stop_raw.get('backing_file_metadata', {})
    pre_map = prestart.get('host_capture', {}).get('backing_file_metadata', {})
    stop_map = stop_raw.get('backing_file_metadata', {})
    require(set(old_map) == set(pre_map) == set(stop_map) and len(old_map) == 19,
            'Window04/05 stopped and prestart maps do not preserve the exact 19-file inventory')
    stable_fields = ('path', 'realpath', 'inode', 'mode', 'regular_file', 'symlink')
    mutable_paths = {node[key] for node in plan['nodes'] for key in ('disk_path', 'nvram_path')}
    mutable_paths.update(str(Path(plan['pool_root']) / f'master-{idx}-lvms-data.qcow2') for idx in range(3))
    media_paths = set(stop.get('media_sha256', {}))
    require(mutable_paths.issubset(pre_map) and media_paths.issubset(pre_map) and
            not (mutable_paths & media_paths),
            'Window05 full 19-file map omits an expected disk, data file, NVRAM or media path')
    allowed_device_changes = sorted(prestart.get('metadata_validation', {}).get('device_number_changes', []))
    observed_device_changes = []
    pool_rows = prestart.get('pool_mounts', [])
    for path, stop_meta in stop_map.items():
        before, after = old_map[path], pre_map[path]
        require(all(before.get(field) == after.get(field) == stop_meta.get(field) for field in stable_fields) and
                after.get('device') == stop_meta.get('device') and
                stop_meta.get('regular_file') is True and stop_meta.get('symlink') is False,
                'Window05 within-epoch 19-file identity/device binding differs: ' + path)
        if before.get('device') != after.get('device'):
            observed_device_changes.append(path)
            matching_pool = [mount for mount in pool_rows
                if path.startswith(str(mount.get('mountpoint', '')).rstrip('/') + '/')]
            require(matching_pool and max(matching_pool, key=lambda item: len(item.get('mountpoint', '')))
                    .get('volume_id') in set(cloud.get('volume_ids', [])),
                    'Window05 cross-epoch device change is not on a cloud-bound EBS pool: ' + path)
        if path in media_paths:
            require(all(before.get(field) == after.get(field) == stop_meta.get(field)
                        for field in ('size', 'mtime_ns')) and
                    before.get('ctime_ns') == after.get('ctime_ns') and
                    stop.get('media_sha256', {}).get(path),
                    'Window05 original media size/mtime/content binding changed: ' + path)
        elif path not in mutable_paths:
            require(all(before.get(field) == after.get(field) == stop_meta.get(field)
                        for field in ('size', 'mtime_ns', 'ctime_ns')),
                    'Window05 nonmutable file metadata changed across the resume: ' + path)
        else:
            require(all(before.get(field) == after.get(field) for field in ('size', 'mtime_ns', 'ctime_ns')),
                    'Window05 active file metadata changed before its boot: ' + path)
    require(sorted(observed_device_changes) == allowed_device_changes,
            'Window05 prestart device-number changes differ from its pinned validation list')
    runtime_nodes = {row.get('metadata', {}).get('name'): row for row in runtime_raw.get('nodes', [])}
    guest_storage = runtime.get('guest_storage', {})
    require(set(runtime.get('current_node_boot_ids', {})) == {'master-0', 'master-1', 'master-2'} and
            set(runtime_nodes) == set(guest_storage) == {'master-0', 'master-1', 'master-2'},
            'Window05 runtime node/guest map is incomplete')
    require(original.added.identity_binding(runtime.get('original_volume_identity', {})) ==
            intent.get('original_volume_identity'),
            'Window05 runtime original PVC/PV/CSI identity differs from the frozen admission contract')
    per_node = {}
    runtime_stat = {row.get('path'): row for row in runtime_raw.get('host', {}).get('stat', [])}
    for idx in (0, 1, 2):
        hostname = f'master-{idx}'
        admitted_path = Path(base) / f'added-{hostname}-admitted.json'
        admitted = load_json(admitted_path, 'Window05 original admission') if idx else None
        guest = guest_storage[hostname]
        node_boot = runtime.get('current_node_boot_ids', {}).get(hostname)
        row = runtime_nodes[hostname]
        raw_guest = runtime_raw.get('host', {}).get('guest_raw', {}).get(hostname, {})
        require(guest.get('hostname') == hostname and guest.get('node_boot_id') == node_boot ==
                row.get('status', {}).get('nodeInfo', {}).get('bootID') and
                guest.get('system_uuid', '').lower() == plan['nodes'][idx]['uuid'].lower() and
                guest.get('policy_sha256') == POLICY_SHA256 and
                guest.get('data_serial') == f'lvms-master-{idx}-data' and
                guest.get('root_disk_path') == '/dev/sda' and guest.get('data_disk_path') == '/dev/vda' and
                guest.get('labvg_pv') == '/dev/vda' and guest.get('pv_count') == 1 and
                raw_guest.get('boot_id') == node_boot and
                raw_guest.get('system_uuid', '').lower() == plan['nodes'][idx]['uuid'].lower(),
                'Window05 current guest boot/storage identity differs: ' + hostname)
        if idx:
            require(row.get('metadata', {}).get('uid') == admitted.get('result', {}).get('metadata', {}).get('uid'),
                    'Window05 runtime selected Node UID differs from original admission: ' + hostname)
        data_path = str(Path(plan['pool_root']) / f'{hostname}-lvms-data.qcow2')
        live_stat = runtime_stat.get(data_path)
        require(isinstance(live_stat, dict), 'Window05 runtime host stat omitted the data path: ' + hostname)
        admitted_device = None
        if idx:
            device_name = admitted.get('device_receipt_filename')
            device_receipt = load_json(direct_file(base, device_name, 'Window05 admitted device receipt'),
                                       'Window05 admitted device receipt')
            original_candidate = device_receipt.get('host', {}).get('candidate', {})
            rebind = runtime.get('preboot_device_rebinds', {}).get(str(idx), {})
            admitted_device = original_candidate.get('device')
            require(original_candidate.get('path') == data_path and
                    rebind.get('old_device') == admitted_device and
                    rebind.get('inode') == original_candidate.get('inode') and
                    rebind.get('current_device') == pre_map.get(data_path, {}).get('device') ==
                        stop_map.get(data_path, {}).get('device') == live_stat.get('device') and
                    rebind.get('inode') == pre_map.get(data_path, {}).get('inode') ==
                        stop_map.get(data_path, {}).get('inode') == live_stat.get('inode') and
                    all(live_stat.get(key) == pre_map.get(data_path, {}).get(key) ==
                        stop_map.get(data_path, {}).get(key) for key in stable_fields) and
                    live_stat.get('regular_file') is True and live_stat.get('symlink') is False,
                    'Window05 admitted candidate/runtime/prestart/stop device chain differs: ' + hostname)
        else:
            require(live_stat is not None and
                    all(live_stat.get(key) == pre_map.get(data_path, {}).get(key) ==
                        stop_map.get(data_path, {}).get(key) for key in stable_fields) and
                    live_stat.get('device') == pre_map.get(data_path, {}).get('device') ==
                        stop_map.get(data_path, {}).get('device'),
                    'Window05 master-0 runtime/prestart/stop data-file map differs')
        per_node[hostname] = {'node_boot_id': node_boot,
            'admission_sha256': sha(admitted_path.read_bytes()) if idx else None,
            'candidate_original_device': admitted_device,
            'runtime_device': live_stat.get('device') if isinstance(live_stat, dict) else None,
            'data_inode': live_stat.get('inode') if isinstance(live_stat, dict) else None}
    identity_result_dir = w5 / 'qualified-identity-stability-20261117T053443643688Z'
    identity_capture_paths = {name: direct_file(identity_result_dir, name, 'Window05 identity capture')
                              for name in WINDOW05_IDENTITY_CAPTURE_SHA256}
    require(all(sha(path.read_bytes()) == WINDOW05_IDENTITY_CAPTURE_SHA256[name]
                for name, path in identity_capture_paths.items()),
            'Window05 raw identity captures differ from the sealed stable-identity proof')
    identity_result = load_json(identity_capture_paths['result.json'], 'Window05 qualified identity result')
    identity = identity_result.get('identity', {})
    identity_objects = {name: json.loads(load_json(path, 'Window05 raw identity command').get('stdout', '{}'))
                        for name, path in identity_capture_paths.items() if name.endswith('-raw.json')}
    pv_obj = identity_objects['pv-raw.json']
    pvc_obj = identity_objects['pvc-raw.json']
    sc_obj = identity_objects['storage_class-raw.json']
    pods_obj = identity_objects['pods-raw.json']
    identity_after = identity.get('after', {})
    require(identity_summary.get('verdict') == 'Observed' and identity_summary.get('problems') == [] and
            identity_summary.get('errors') == {} and identity_summary.get('host_boot_id') == WINDOW05_BOOT_ID and
            identity_result.get('schema') == 'lvms05-volume-diagnostic-v2' and
            identity_result.get('errors') == {} and identity_result.get('pods') == identity_summary.get('pods') and
            identity.get('verdict') == 'Observed' and identity.get('problems') == [] and
            identity.get('contract', {}).get('pvc_namespace') == 'operator-lab-lvms' and
            identity.get('contract', {}).get('pvc_name') == 'continuity' and
            identity.get('contract', {}).get('storage_class_name') == 'lvms-labvg' and
            identity.get('before', {}).get('pvc_uid') == identity.get('after', {}).get('pvc_uid') and
            identity.get('before', {}).get('pv_uid') == identity.get('after', {}).get('pv_uid') and
            identity.get('before', {}).get('storage_class_uid') == identity.get('after', {}).get('storage_class_uid') and
            identity.get('before', {}).get('volume_handle') == identity.get('after', {}).get('volume_handle') and
            pvc_obj.get('metadata', {}).get('uid') == identity_after.get('pvc_uid') and
            pvc_obj.get('metadata', {}).get('name') == 'continuity' and
            pvc_obj.get('metadata', {}).get('namespace') == 'operator-lab-lvms' and
            pv_obj.get('metadata', {}).get('uid') == identity_after.get('pv_uid') and
            pv_obj.get('spec', {}).get('csi', {}).get('driver') == identity_after.get('csi_driver') == 'topolvm.io' and
            pv_obj.get('spec', {}).get('csi', {}).get('volumeHandle') == identity_after.get('volume_handle') and
            sc_obj.get('metadata', {}).get('uid') == identity_after.get('storage_class_uid') and
            sc_obj.get('provisioner') == identity_after.get('storage_class_provisioner') == 'topolvm.io' and
            isinstance(pods_obj.get('items'), list) and len(pods_obj['items']) == 2 and
            all(row.get('field') == 'pod_uid' and row.get('allowed_replacement') is True
                for row in identity.get('differences', [])) and
            set(p.get('app') for p in identity_summary.get('pods', [])) == {'lvms-io', 'lvms-reader'} and
            len(identity_summary.get('pods', [])) == 2 and
            all(p.get('phase') == 'Running' and any(c.get('type') == 'Ready' and c.get('status') == 'True'
                for c in p.get('conditions', [])) for p in identity_summary.get('pods', [])),
            'Window05 qualified identity summary does not preserve the original PVC/PV/SC and Ready workloads')
    require(blocked.get('schema') == 'lvms03-window05-cleanup-execution-v1' and
            blocked.get('assessment') == 'Blocked' and blocked.get('exit') == 2 and
            blocked.get('phase') == 'fresh-runtime-before' and blocked.get('receipts') == [] and
            blocked.get('original_blocked_result_sha256') == outcome.get('original_blocked_result_sha256') and
            outcome.get('schema') == 'lvms03-window05-outcome-v1' and
            outcome.get('assessment') == 'Blocked' and outcome.get('phase') == 'fresh-runtime-before' and
            outcome.get('original_lvms03_assessment') == 'Blocked',
            'Window05 early Blocked outcome or no-mutation state changed')
    require(mutation.get('schema') == 'lvms05-no-test-mutation-closure-v1' and
            mutation.get('host_boot_id') == WINDOW05_BOOT_ID and
            mutation.get('runtime_filename') == WINDOW05_RUNTIME_NAME and
            mutation.get('runtime_sha256') == WINDOW05_RUNTIME_RECEIPT_SHA256 and
            mutation.get('runtime_raw_sha256') == WINDOW05_RUNTIME_RAW_SHA256 and
            mutation.get('window_sha256') == WINDOW05_WINDOW_SHA256 and
            set(mutation.get('cleanup_and_reader_intents_absent', {}).values()) == {True} and
            mutation.get('supplemental_worker_directory_absent') is True and
            mutation.get('latest_runtime_retains_exact_negative_spec') is True and
            mutation.get('latest_runtime_has_no_new_cleanup05_reader_names') is True and
            mutation.get('data_contents_reread_in_window05') is False and
            mutation.get('latest_full_data_content_proof_window') == 'case-window-04',
            'Window05 no-mutation closure does not confirm the bounded hold')
    marker_names = ('lvms03-cleanup-successor05-apply-intent.json',
                    'lvms03-cleanup-successor05-apply-result.json',
                    'cleanup05-readers-apply-intent.json')
    require(all(not (w5 / name).exists() and not (w5 / name).is_symlink() for name in marker_names) and
            not (w5 / 'supplemental-cleanup05-execution-v1').exists(),
            'Window05 reader/cleanup mutation marker or supplemental worker exists')
    return {'runtime_sha256': WINDOW05_RUNTIME_RECEIPT_SHA256,
        'runtime_raw_sha256': WINDOW05_RUNTIME_RAW_SHA256, 'window_sha256': WINDOW05_WINDOW_SHA256,
        'boot_sha256': WINDOW05_BOOT_SHA256, 'prestart_sha256': WINDOW05_PRESTART_SHA256,
        'stop_result_sha256': WINDOW05_STOP_RESULT_SHA256, 'stop_raw_sha256': WINDOW05_STOP_RAW_SHA256,
        'primary_blocked_result_sha256': WINDOW05_BLOCKED_RESULT_SHA256,
        'outcome_sha256': WINDOW05_OUTCOME_SHA256, 'held_summary_sha256': WINDOW05_HELD_SUMMARY_SHA256,
        'identity_summary_sha256': WINDOW05_IDENTITY_SUMMARY_SHA256,
        'no_mutation_closure_sha256': WINDOW05_NO_MUTATION_CLOSURE_SHA256,
        'node_bindings': per_node, 'window05_data_reread': False}


def _fresh_data_candidate(ctx, node_plan, attachment, device_receipt):
    """Translate the immutable candidate through 03, 04, 05 and the fresh 06 map."""
    o, base, window_dir = ctx['original'], ctx['base'], ctx['window_dir']
    prestart_path = direct_file(window_dir, 'ha-resume-boot-prestart-capture.json', 'Window07 prestart capture')
    prestart = o.park.read_json(prestart_path, 'Window07 prestart capture')
    window_path = direct_file(window_dir, 'window.json', 'Window07 window')
    boot_path = direct_file(window_dir, 'ha-resume-boot-result.json', 'Window07 boot result')
    require(prestart.get('schema') == 'lvms-ha-resume-prestart-capture-v1' and
            prestart.get('window_sha256') == _file_sha(window_path) and
            prestart.get('source_sha256') == ctx['continuity']['boot'].get('source_sha256') and
            prestart.get('host_capture_sha256') == sha(_canonical(prestart.get('host_capture'))),
            'Window07 prestart host map does not bind the exact current window/boot sources')
    host_capture = prestart.get('host_capture', {})
    original_candidate = copy.deepcopy(device_receipt.get('host', {}).get('candidate', {}))
    path = original_candidate.get('path')
    historical_guest = ctx['raw'].get('guest_after', {})
    historical_candidate = historical_guest.get('host_candidate', {})
    receipt_name = o.safe_name(o.park.read_json(base / f'added-master-{ctx["index"]}-admitted.json',
        'Original selected-node admission')['device_receipt_filename'], 'Original device receipt')
    original_receipt_sha = _file_sha(base / receipt_name)
    admission_sha = _file_sha(base / f'added-master-{ctx["index"]}-admitted.json')
    window03_dir = base / 'case-window-03'
    window03_path = direct_file(window03_dir, 'window.json', 'Historical Window03 receipt')
    window03 = o.park.read_json(window03_path, 'Historical Window03 receipt')
    window03_prior_name = o.safe_name(window03.get('prior_host_raw_filename'), 'Window03 prior host raw')
    window03_prior_path = direct_file(base, window03_prior_name, 'Window03 prior host raw')
    window03_prestart_path = direct_file(window03_dir, 'ha-resume-boot-v2-prestart-capture.json',
                                          'Window03 historical prestart')
    window03_boot_path = direct_file(window03_dir, 'ha-resume-boot-v2-result.json', 'Window03 historical boot')
    window03_intent_path = direct_file(window03_dir, 'ha-resume-boot-v2-intent.json', 'Window03 historical intent')
    window03_prestart = o.park.read_json(window03_prestart_path, 'Window03 historical prestart')
    window03_boot = o.park.read_json(window03_boot_path, 'Window03 historical boot')
    window03_intent_raw = window03_intent_path.read_bytes()
    historical_map = o.park.read_json(window03_prior_path, 'Window03 prior host raw')
    stop_raw_path = direct_file(base, 'lvms-window03-offline-host-raw.json', 'Final Window03 stopped host raw')
    stop_result_path = direct_file(base, 'lvms-window03-stop-v3-result.json', 'Final Window03 stop result')
    require(_file_sha(stop_raw_path) == STOP03_RAW_SHA256 and
            _file_sha(stop_result_path) == STOP03_RESULT_SHA256,
            'Final Window03 stopped-host evidence differs from the frozen handoff')
    stop_raw = o.park.read_json(stop_raw_path, 'Final Window03 stopped host raw')
    stop_result = o.park.read_json(stop_result_path, 'Final Window03 stop result')
    stop03_meta = stop_raw.get('backing_file_metadata', {}).get(path)
    stop03_result_meta = stop_result.get('final_backing_file_metadata', {}).get(path)
    # The historical 03→04 check must use the actual Window04 prestart map.
    w4 = base / 'case-window-04'
    w4_prestart_path = direct_file(w4, 'ha-resume-boot-prestart-capture.json', 'Window04 prestart capture')
    w4_prestart = o.park.read_json(w4_prestart_path, 'Window04 prestart capture')
    w4_prestart_meta = w4_prestart.get('host_capture', {}).get('backing_file_metadata', {}).get(path)
    candidate, historic_binding = derive_window03_stop_candidate(original_candidate,
        historical_guest, original_receipt_sha, admission_sha, window03, _file_sha(window03_path),
        historical_map, _file_sha(window03_prior_path), window03_prestart, _file_sha(window03_prestart_path),
        window03_boot, _file_sha(window03_boot_path), window03_intent_raw, historical_candidate,
        stop03_meta, stop03_result_meta, w4_prestart_meta, ctx['plan']['pool_root'], ctx['index'])
    history = ctx['closed_history']
    host = _history_module('lvms_closed_host_epochs.py')
    epochs = history['host']['closed_epochs']
    require(epochs[0]['files'][path] == {k: stop03_meta[k] for k in host.FILE_FIELDS},
            'Original-to-03 candidate does not join the closed host chain')
    # Every closed epoch has its own source/boot/prestart/stop and exact device.
    last = epochs[-1]
    before = host.file_facts(host_capture)
    host.compare_files(last['files'], before, cross_boot=True)
    host.compare_mounts(last['mounts'], host.mounts(host_capture), cross_boot=True)
    host.compare_pools(last['pools'], host.pool_facts(prestart), cross_boot=True)
    require(host.domain_facts(host_capture) == last['domains'],
            'Current prestart changed retained VM UUID/XML/attachments')
    current = o.park.stat_paths([path])[0]
    current['mode'] = o.park.json_command(['sudo', 'python3', '-c',
        'import os,stat,json,sys;print(json.dumps(stat.S_IMODE(os.lstat(sys.argv[1]).st_mode)))', path])
    require(all(current.get(k) == before[path].get(k) for k in host.FILE_FIELDS),
            'Current data-file identity differs within the new host epoch')
    mount = o.park.json_command(['findmnt', '--json', '-T', ctx['plan']['pool_root'],
                                 '-o', 'SOURCE,TARGET,FSTYPE,UUID,OPTIONS'])['filesystems'][0]
    serial = o.park.command(['lsblk', '-ndo', 'SERIAL', mount['source']]).strip()
    require(mount.get('target') == ctx['plan']['pool_root'] and mount.get('fstype') == 'xfs' and
            mount.get('uuid') == 'd393b43f-74f5-4258-a062-0ec58abafaf6' and
            'rw' in mount.get('options', '').split(',') and serial == 'vol0feed281b9c216829' and
            mount == host_capture.get('pool_mount'),
            'Current pool is not the same retained EBS/XFS mount')
    candidate['device'] = last['files'][path]['device']
    rebound = o.lvms_resume_data_binding.translate_candidate(candidate, last['files'][path],
        before[path], current)
    require(Path(path).parent == Path(ctx['plan']['pool_root']) and
            Path(path).name == f"master-{ctx['index']}-lvms-data.qcow2",
            'Current device rebind escaped selected existing data file')
    o.admission.recheck_host_map(node_plan, rebound, attachment['serial'])
    return rebound, {'schema': 'lvms07-cleanup-device-rebind-v1',
        'original_to_window03': historic_binding,
        'closed_host_history_sha256': sha(_canonical(history)),
        'window06_device': last['files'][path]['device'],
        'current_device': rebound['device'], 'path': path, 'inode': current['inode'],
        'current_prestart_sha256': _file_sha(prestart_path),
        'boot_result_sha256': _file_sha(boot_path), 'pool_mount': mount, 'pool_serial': serial}


def _capture_current_guest(ctx, node, node_api, expected_boot_id):
    o, base, plan, index = ctx['original'], ctx['base'], ctx['plan'], ctx['index']
    domain = node['name']
    require(o.park.domain_state(domain) == 'running', 'Selected admitted guest is not running')
    xml = o.park.command(['sudo', 'virsh', 'dumpxml', domain])
    root = ET.fromstring(xml)
    require(root.findtext('uuid', '').lower() == node['uuid'].lower(), 'Current domain UUID differs from plan')
    admitted = o.park.read_json(base / f'added-master-{index}-admitted.json', 'Added-node admission')
    receipt_name = o.safe_name(admitted['device_receipt_filename'], 'Device receipt')
    device_receipt = o.park.read_json(base / receipt_name, 'Original host/guest disk receipt')
    attachment = o.park.read_json(base / f'added-master-{index}-disk-attached.json', 'Owned data attachment')
    candidate, rebind = _fresh_data_candidate(ctx, node, attachment, device_receipt)
    runtime_guest = ctx['continuity']['runtime'].get('guest_storage', {}).get(node['hostname'], {})
    require(runtime_guest.get('node_boot_id') == expected_boot_id and
            runtime_guest.get('hostname') == node['hostname'] and
            runtime_guest.get('system_uuid', '').lower() == node['uuid'].lower() and
            runtime_guest.get('policy_sha256') == POLICY_SHA256,
            'Fresh runtime guest storage proof does not bind selected Node boot/policy identity')
    ssh = ['ssh', '-F', '/dev/null', '-i', '/home/ec2-user/.ssh/id_rsa', '-o', 'IdentitiesOnly=yes',
           '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=yes', '-o', 'HostKeyAlgorithms=ssh-ed25519',
           '-o', 'UserKnownHostsFile=' + str(base / f'known_hosts.master-{index}'),
           '-o', 'HostKeyAlias=' + plan['run'] + '-master-' + str(index), '-o', 'ConnectTimeout=10',
           'core@' + node['ip']]
    script = o.guest_script(node, plan)
    encoded = base64.b64encode(script.encode()).decode()
    remote = ['sudo', 'python3', '-c', 'import base64;exec(base64.b64decode(' + repr(encoded) + '))']
    command = o.run_capture(ssh + [shlex.join(remote)], timeout=90)
    stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    stamp += '-' + os.urandom(8).hex()
    command_path = ctx['window_dir'] / ('cleanup07-guest-ssh-' + stamp + '.json')
    o.park.save_exclusive(command_path, {'schema': 'lvms07-cleanup-guest-ssh-raw-v1',
        'observed_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
        'node': node['hostname'], 'expected_node_boot_id': expected_boot_id, **command})
    require(command.get('exit') == 0, 'Current guest SSH failed; raw response retained')
    raw = json.loads(command['stdout'])
    capture = {'captured_utc': dt.datetime.now(dt.timezone.utc).isoformat(), 'domain_xml': xml,
        'host_candidate': candidate, 'guest': raw, 'guest_ssh_exit': 0,
        'resume_device_rebind': rebind, 'host_backing_receipt_sha256': _file_sha(base / receipt_name),
        'admission_receipt_sha256': _file_sha(base / f'added-master-{index}-admitted.json')}
    capture['guest_ssh_raw_filename'] = command_path.name
    capture['guest_ssh_raw_sha256'] = _file_sha(command_path)
    capture_path = ctx['window_dir'] / ('cleanup07-guest-capture-' + stamp + '.json')
    o.park.save_exclusive(capture_path, capture)
    state = o.semantic_guest(capture, plan, index)
    require(state.get('boot_id') == expected_boot_id and
            node_api.get('status', {}).get('nodeInfo', {}).get('bootID') == expected_boot_id,
            'Current guest SSH boot ID, Node boot ID and fresh runtime boot binding differ')
    runtime_guest = ctx['continuity']['runtime']['guest_storage'][node['hostname']]
    require(runtime_guest.get('data_serial') == 'lvms-master-' + str(index) + '-data' and
            runtime_guest.get('root_disk_path') == '/dev/sda' and
            runtime_guest.get('data_disk_path') == '/dev/vda' and runtime_guest.get('pv_count') == 1,
            'Fresh runtime retained disk/LVM inventory differs for selected guest')
    return capture, state




def validate_retained_class_spec(original, raw_spec, initial_spec, rendered_class):
    """Admit only the frozen helper's known API defaults on the appended class."""
    classes = raw_spec.get('storage', {}).get('deviceClasses', [])
    initial = initial_spec.get('storage', {}).get('deviceClasses', [])
    require(isinstance(classes, list) and len(classes) == len(initial) + 1 and
            original.canonical_class(classes[-1]) == original.canonical_class(rendered_class) and
            raw_spec == original._append_class(initial_spec, classes[-1]),
            'Retained raw class differs beyond accepted defaults or changes original singleton spec')
    return classes[-1]


def validate_generated_volume_group_objects(current, captured, *, expected_names,
                                              cluster_uid, cluster_name, namespace):
    """Bind declarative VG objects to the accepted negative capture, not allocation.

    Actual PV/VG/LV and protected-disk checks remain separate and mandatory.
    A generated LVMVolumeGroup object is expected for the missing-path class.
    """
    def project(rows):
        require(isinstance(rows, list) and len(rows) == len(expected_names),
                'Generated VolumeGroup object inventory changed')
        result = {}
        for row in rows:
            meta = row.get('metadata', {})
            name = meta.get('name')
            owners = meta.get('ownerReferences', [])
            require(row.get('kind') == 'LVMVolumeGroup' and name in expected_names and
                    name not in result and meta.get('uid') and
                    meta.get('namespace') == namespace and not meta.get('deletionTimestamp') and
                    len(owners) == 1 and owners[0].get('kind') == 'LVMCluster' and
                    owners[0].get('name') == cluster_name and
                    owners[0].get('uid') == cluster_uid and owners[0].get('controller') is True and
                    isinstance(row.get('spec'), dict),
                    'Generated VolumeGroup object ownership or identity differs')
            result[name] = {'uid': meta['uid'], 'namespace': meta['namespace'],
                            'ownerReferences': owners, 'spec': row['spec']}
        require(set(result) == set(expected_names), 'Generated VolumeGroup object names changed')
        return result
    historical, live = project(captured), project(current)
    require(live == historical, 'Generated VolumeGroup object UID/spec changed from captured case')
    return live


def _read_current(ctx, *, run_dry_run):
    """Repeat all live cleanup guards and return only a current, removable class state."""
    o, base, plan, index = ctx['original'], ctx['base'], ctx['plan'], ctx['index']
    proof = ctx['continuity']
    own_source = validate_own_source_manifest(ctx['own_source_dir'], proof['window'])
    require(own_source == ctx['own_source'], 'Cleanup source manifest changed during cleanup preflight')
    now = dt.datetime.now(dt.timezone.utc)
    fresh_proof = validate_continuity(base, ctx['window_dir'], ctx['continuity_path'],
        now=now, current_boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip())
    require(fresh_proof['proof_sha256'] == proof['proof_sha256'],
            'Continuity proof changed during cleanup preflight')
    bridge04 = validate_window04_bridge(base, plan, ctx['intent'], o)
    bridge05 = validate_window05_bridge(base, plan, ctx['intent'], o)
    require(bridge04 == ctx['window04_bridge'] and bridge05 == ctx['window05_bridge'],
            'Historical Window04/05 bridge evidence changed during cleanup preflight')
    require(validate_closed_history(base, ctx['window_dir'], plan, ctx['intent'], bridge04) ==
            ctx['closed_history'], 'Closed history changed during fresh preflight')
    stop_path = direct_file(base / 'case-window-05', WINDOW05_STOP_NAME, 'Final Window05 stop result')
    stop_raw_path = direct_file(base / 'case-window-05', WINDOW05_STOP_RAW_NAME, 'Final Window05 stopped host raw')
    stop_result = o.park.read_json(stop_path, 'Final Window05 stop result')
    stop_raw = o.park.read_json(stop_raw_path, 'Final Window05 stopped host raw')
    timer_before = stop_raw.get('auto_stop_timer', {})
    timer_now = o.park.capture_timer(now, required_remaining=0)
    deadline = time_utc(proof['window'].get('deadline_utc'), 'Window07 deadline')
    timer_deadline = time_utc(timer_now.get('projected_wall_deadline_utc'), 'Current native timer deadline')
    require(stop_result.get('schema') == 'lvms-final-ha-stop-window05-v3-result-v1' and
            stop_result.get('auto_stop_timer_unchanged') is True and
            _file_sha(stop_path) == WINDOW05_STOP_RESULT_SHA256 and _file_sha(stop_raw_path) == WINDOW05_STOP_RAW_SHA256 and
            timer_now.get('active') is True and
            timer_now.get('unit_sha256') == timer_before.get('unit_sha256') and
            timer_now.get('on_boot_interval_us') == 4 * 60 * 60 * 1_000_000 and
            timer_now.get('target_service') == 'lab-autostop.service' and
            timer_deadline >= deadline + dt.timedelta(minutes=15),
            'Native four-hour auto-stop timer changed or lacks the 15-minute post-window reserve')
    intent = ctx['intent']
    platform_name = load_json(ctx['continuity_path'], 'Continuity proof')['platform_receipt_filename']
    archive_name = o.park.read_json(base / 'lvms03-start-intent.json', 'Frozen start intent')['primary']['filename']
    # v3's wrapper loads the v5 auditor by explicit file path; the auditor's
    # own dependencies are imported by module name. Keep both frozen closures
    # available, hash-pinned and first on sys.path for the entire guarded call.
    with verified_project_import_context(ctx['source_dir'], ctx['frozen_source']['files_sha256'],
            ctx['frozen_v5_dir'], ctx['frozen_v5']['files_sha256']):
        smoke_import_frozen_v5_audit(ctx['source_dir'], ctx['frozen_source']['files_sha256'],
                                     ctx['frozen_v5_dir'], ctx['frozen_v5'])
        gates = o.prerequisite_gate(base, plan, archive_name, platform_name)
    o.verify_original_binding(gates, intent)
    o.verify_lvms01_audit_binding(gates, intent)
    platform = gates['platform']
    require(platform['receipt_sha256'] == proof['hashes']['platform_receipt_filename'],
            'Fresh platform receipt differs from continuity proof')
    cluster, selected_node = o.current_cluster_node(base, plan, index)
    require(cluster.get('metadata', {}).get('uid') == intent['cluster_uid'] and
            cluster.get('spec') == ctx['raw']['cluster_after'].get('spec') and
            cluster.get('spec') == o._append_class(intent['initial_spec'],
                ctx['raw']['cluster_after']['spec']['storage']['deviceClasses'][-1]),
            'Live singleton UID/spec differs from frozen initial + exact negative class')
    require(cluster['metadata'].get('resourceVersion'), 'Live singleton resourceVersion is absent')
    admission_record = o.park.read_json(base / f'added-master-{index}-admitted.json', 'Selected Node admission')
    require(selected_node['metadata']['uid'] == admission_record['result']['metadata']['uid'] and
            selected_node['status']['nodeInfo']['systemUUID'].lower() == plan['nodes'][index]['uuid'].lower(),
            'Selected Node UID/DMI identity differs from original admission')
    all_nodes = o.get_json(base, ['get', 'nodes', '-o', 'json'])['items']
    node_boot_ids = {row['metadata']['name']: row.get('status', {}).get('nodeInfo', {}).get('bootID')
                     for row in all_nodes}
    require(node_boot_ids == proof['node_boot_ids'],
            'Current Kubernetes Node boot IDs differ from the fresh continuity receipt')
    o.validate_operator_binding(base)
    runtime = proof['runtime']
    workload_binding = o.added.workload_image_binding(base)
    require(runtime.get('workload_image') == workload_binding.get('image') and
            runtime.get('workload_image_binding_sha256') == workload_binding.get('binding_sha256'),
            'Runtime workload image does not match the retained OCI image binding')
    for app, observation in runtime.get('workload_actual_images', {}).items():
        require(all(o.added.verify_image_id(value, workload_binding)
                    for value in observation.get('image_ids', [])),
                'Fresh runtime workload image IDs do not match the pinned OCI binding: ' + app)
    for idx in ('1', '2'):
        reader = proof['added_readonly']['nodes'][idx].get('reader', {})
        containers = reader.get('spec', {}).get('containers', [])
        statuses = reader.get('status', {}).get('containerStatuses', [])
        require(len(containers) == len(statuses) == 1 and
                o.added.verify_image_id(containers[0].get('image'), workload_binding) and
                o.added.verify_image_id(statuses[0].get('imageID'), workload_binding),
                'Fresh added-node RO reader image does not match the pinned OCI binding: master-' + idx)
    runtime_volume = runtime.get('original_volume_identity')
    require(isinstance(runtime_volume, dict) and
            o.added.identity_binding(runtime_volume) == intent.get('original_volume_identity'),
            'Fresh runtime original PVC/PV/CSI binding differs from original case intent')
    live_original = o.added.live_original(base, plan)
    o.verify_original_binding({'original': live_original}, intent)
    added_live = _verify_current_added_volumes(ctx)
    added_handles = {value.get('after', {}).get('volume_handle') for value in added_live.values()}
    original_handle = live_original['identity'].get('after', {}).get('volume_handle')
    require(len(added_handles) == 2 and None not in added_handles and original_handle not in added_handles,
            'Added data PVC/PV/CSI identities are not unique from each other and original volume')
    resources = o.api_snapshot(base)
    resource_check = o.validate_resources(resources)
    validate_generated_volume_group_objects(
        o.resource_items(resources, 'lvmvolumegroups'),
        o.resource_items(ctx['raw']['resources_after'], 'lvmvolumegroups'),
        expected_names={row['name'] for row in ctx['raw']['cluster_after']['spec']['storage']['deviceClasses']},
        cluster_uid=intent['cluster_uid'], cluster_name=cluster['metadata']['name'],
        namespace=cluster['metadata']['namespace'])
    storageclasses = o.resource_items(resources, 'storageclasses')
    owned_sc = [row for row in storageclasses if row.get('metadata', {}).get('name') == o.TEMP_SC]
    require(len(owned_sc) == 1 and
            owned_sc[0].get('provisioner') == 'topolvm.io' and
            owned_sc[0].get('parameters', {}).get('topolvm.io/device-class') == o.TEMP_CLASS and
            owned_sc[0].get('reclaimPolicy') == 'Delete' and
            owned_sc[0].get('volumeBindingMode') == 'WaitForFirstConsumer' and
            owned_sc[0].get('metadata', {}).get('labels', {}).get('owned-by.topolvm.io/uid') ==
                intent['cluster_uid'],
            'Generated negative StorageClass is missing or no longer owned by the original singleton')
    o.validate_original_status(cluster, o.expected_original_devices(base, plan))
    # The historical evaluator already reproduced its original pre/post projection.
    # For a new boot, establish a new current projection so regenerated excluded-device
    # diagnostic ordering is not mistaken for a change in the original three VGs.
    original_projection = o.original_status_projection(cluster)
    # The separate offline evaluator admits ready omission or explicit bool False only.
    negative = ctx['supplemental']['supplemental']['checks']['negative_status']
    require(negative.get('aggregate_state') == 'Failed' and
            negative.get('aggregate_ready_field') in ('Absent', False),
            'Supplemental negative predicate is not a permitted explicit failure')
    negative_live = ctx['supplemental_module'].supplemental_negative_status(
        o, cluster, plan['nodes'][index]['hostname'], original_projection)
    _, requested_class = o.class_expected(ctx['raw']['cluster_before'], selected_node)
    current_class = cluster['spec']['storage']['deviceClasses'][-1]
    require(o.canonical_class(current_class) == o.canonical_class(requested_class),
            'Current appended class differs from the frozen rendered class')
    guest_capture, guest_state = _capture_current_guest(ctx, plan['nodes'][index], selected_node,
                                                        proof['node_boot_ids'][plan['nodes'][index]['hostname']])
    historical_state = o.semantic_guest(ctx['raw']['guest_after'], plan, index)
    require(guest_state.get('missing_path_state') == historical_state.get('missing_path_state') and
            guest_state.get('protected_disk_inventory') == historical_state.get('protected_disk_inventory') and
            guest_state.get('lvm_reports') == historical_state.get('lvm_reports'),
            'Current guest missing-path/protected disks/LVM inventory differs from captured case')
    # Verify the original data identity with the same helper used by the frozen source.
    case_patch, expected_class = o.class_expected(ctx['raw']['cluster_before'], selected_node)
    require(o.canonical_class(expected_class) == o.canonical_class(current_class),
            'Current appended class differs from the original intended class')
    validate_retained_class_spec(o, ctx['raw']['cluster_after']['spec'],
                                 intent['initial_spec'], expected_class)
    patch = cleanup_patch(o, cluster, intent['initial_spec'], ctx['raw']['cluster_after']['spec']['storage']['deviceClasses'][-1])
    dry = o.patch_preview(base, patch) if run_dry_run else None
    return {'cluster': cluster, 'node': selected_node, 'all_nodes': all_nodes,
        'node_boot_ids': node_boot_ids, 'guest_capture': guest_capture, 'guest_semantic': guest_state,
        'resource_snapshot': resources, 'resource_check': resource_check,
        'negative_status': negative_live, 'historical_negative_status': negative,
        'original_volume_identity': o.added.identity_binding(live_original['identity']),
        'added_volume_identities': added_live,
        'platform_receipt_sha256': platform['receipt_sha256'], 'current_class': current_class,
        'patch': patch, 'dry_run': dry, 'rebind': guest_capture['resume_device_rebind'],
        'case_patch': case_patch, 'current_proof': fresh_proof, 'timer': timer_now}


def _verify_current_added_volumes(ctx):
    """Re-read both admitted PVC/PV/CSI objects and compare them with fresh RO identity receipts."""
    o, base, plan = ctx['original'], ctx['base'], ctx['plan']
    result = {}
    for idx in (1, 2):
        key = str(idx)
        saved = ctx['continuity']['added_readonly']['nodes'][key]
        contract = saved['identity']['contract']
        saved_capture = saved['capture']
        pods = o.get_json(base, ['get', 'pods', '-n', contract['pvc_namespace'], '-o', 'json'])['items']
        reader_meta = saved.get('reader', {}).get('metadata', {})
        consumer = select_exact_reader(pods, reader_meta)
        current = {'schema': 'lvms-volume-identity-capture-v1',
            'captured_at': dt.datetime.now(dt.timezone.utc).isoformat(),
            'pvc': o.get_json(base, ['get', 'pvc', contract['pvc_name'], '-n', contract['pvc_namespace'], '-o', 'json']),
            'pv': o.get_json(base, ['get', 'pv', contract['pv_name'], '-o', 'json']),
            'storage_class': o.get_json(base, ['get', 'storageclass', contract['storage_class_name'], '-o', 'json']),
            'pod': consumer}
        current_eval = o.volume_identity.evaluate(contract, saved_capture, current)
        require(current_eval.get('verdict') == 'Observed' and
                current_eval.get('after', {}).get('volume_handle') == saved['identity']['after']['volume_handle'] and
                current_eval.get('after', {}).get('pvc_uid') == saved['identity']['after']['pvc_uid'] and
                current_eval.get('after', {}).get('pv_uid') == saved['identity']['after']['pv_uid'] and
                current_eval.get('after', {}).get('storage_class_uid') ==
                    saved['identity']['after']['storage_class_uid'],
                'Current added-node PVC/PV/CSI identity differs from fresh RO receipt: master-' + key)
        result[key] = o.added.identity_binding(current_eval)
    return result


def select_exact_reader(pods, saved_reader_metadata):
    """Resolve the exact fresh read-only reader by its saved name and UID."""
    name, uid = saved_reader_metadata.get('name'), saved_reader_metadata.get('uid')
    matches = [pod for pod in pods if pod.get('metadata', {}).get('name') == name]
    require(name and uid and len(matches) == 1 and
            matches[0].get('metadata', {}).get('uid') == uid and
            not matches[0].get('metadata', {}).get('deletionTimestamp'),
            'Exact current added-node RO reader name/UID is missing or changed')
    return matches[0]


def _save_current_raw(ctx, current, phase):
    stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    name = f'lvms03-cleanup-successor07-{phase}-raw-{stamp}.json'
    value = {'schema': 'lvms07-cleanup-live-raw-v1', 'captured_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
        'phase': phase, 'continuity_sha256': ctx['continuity']['proof_sha256'],
        'supplemental_sha256': ctx['supplemental']['receipt_sha256'],
        'cluster': current['cluster'], 'node': current['node'], 'all_nodes': current['all_nodes'],
        'node_boot_ids': current['node_boot_ids'], 'guest_capture': current['guest_capture'],
        'guest_semantic': current['guest_semantic'], 'resource_snapshot': current['resource_snapshot'],
        'resource_check': current['resource_check'], 'negative_status': current['negative_status'],
        'original_volume_identity': current['original_volume_identity'],
        'added_volume_identities': current['added_volume_identities'],
        'native_timer': current['timer'],
        'platform_receipt_sha256': current['platform_receipt_sha256'],
        'class': current['current_class'], 'device_rebind': current['rebind']}
    ctx['original'].park.save_exclusive(ctx['window_dir'] / name, value)
    return name, _file_sha(ctx['window_dir'] / name)


def _preview_value(ctx, current, raw_filename, raw_sha256):
    o = ctx['original']
    patch = current['patch']
    return {'schema': 'lvms07-cleanup-preview-v1', 'run': RUN, 'index': ctx['index'],
        'created_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
        'raw_filename': raw_filename, 'raw_sha256': raw_sha256,
        'continuity_receipt_filename': ctx['continuity_path'].name,
        'continuity_receipt_sha256': ctx['continuity']['proof_sha256'],
        'window07_boot_bindings': ctx['boot_bindings'],
        'closed_history_sha256': sha(_canonical(ctx['closed_history'])),
        'window04_bridge': ctx['window04_bridge'],
        'window05_bridge': ctx['window05_bridge'],
        'supplemental_receipt_filename': ctx['supplemental_path'].name,
        'supplemental_receipt_sha256': ctx['supplemental']['receipt_sha256'],
        'cleanup_source_manifest_sha256': ctx['own_source']['manifest_sha256'],
        'cleanup_source_files_sha256': ctx['own_source']['files_sha256'],
        'original_start_intent_sha256': _file_sha(ctx['base'] / 'lvms03-start-intent.json'),
        'frozen_v3_source_sha256': o.source_hashes(ctx['source_dir']),
        'cluster_uid': current['cluster']['metadata']['uid'],
        'cluster_resource_version': current['cluster']['metadata']['resourceVersion'],
        'cluster_spec_sha256': sha(_canonical(current['cluster']['spec'])),
        'initial_spec_sha256': sha(_canonical(ctx['intent']['initial_spec'])),
        'owned_class_canonical': o.canonical_class(current['current_class']),
        'node_uid': current['node']['metadata']['uid'], 'node_boot_ids': current['node_boot_ids'],
        'guest_semantic': current['guest_semantic'],
        'original_volume_identity': current['original_volume_identity'],
        'added_volume_identities': current['added_volume_identities'],
        'native_timer': current['timer'],
        'patch': patch, 'patch_sha256': sha(_canonical(patch)), 'dry_run': current['dry_run']}


def cleanup_action(base, window_dir, source_dir, continuity_name, supplemental_name,
                   preview_name=None, apply=False):
    require(not apply or preview_name is not None,
            '--apply requires --preview with the exact saved filename')
    require(apply or preview_name is None,
            '--preview is only accepted with --apply; default invocation creates a new preview')
    ctx = _load_context(base, window_dir, source_dir, supplemental_name, continuity_name)
    current = _read_current(ctx, run_dry_run=not apply)
    return _finish_cleanup_action(ctx, current, preview_name=preview_name, apply=apply)


def _finish_cleanup_action(ctx, current, *, preview_name=None, apply=False):
    # Real context/current guards are inputs; command sinks stay at I/O boundaries.
    if not apply:
        raw_name, raw_hash = _save_current_raw(ctx, current, 'preview')
        value = _preview_value(ctx, current, raw_name, raw_hash)
        stamp = dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
        name = 'lvms03-cleanup-successor07-preview-' + stamp + '.json'
        ctx['original'].park.save_exclusive(ctx['window_dir'] / name, value)
        return {'assessment': 'CleanupPreviewed', 'preview_filename': name, 'preview': value}
    preview_path = direct_file(ctx['window_dir'], preview_name, 'Exact cleanup preview')
    preview = load_json(preview_path, 'Exact cleanup preview')
    intent_path = ctx['window_dir'] / 'lvms03-cleanup-successor07-apply-intent.json'
    result_path = ctx['window_dir'] / 'lvms03-cleanup-successor07-apply-result.json'
    require(not intent_path.exists() and not intent_path.is_symlink() and
            not result_path.exists() and not result_path.is_symlink(),
            'Cleanup successor intent/result already exists; inspect and never replay')
    require(preview.get('schema') == 'lvms07-cleanup-preview-v1' and preview.get('run') == RUN and
            preview.get('index') == ctx['index'] and preview.get('patch_sha256') == sha(_canonical(preview.get('patch'))) and
            preview.get('original_start_intent_sha256') == _file_sha(ctx['base'] / 'lvms03-start-intent.json') and
            preview.get('cleanup_source_manifest_sha256') == ctx['own_source']['manifest_sha256'] and
            preview.get('cleanup_source_files_sha256') == ctx['own_source']['files_sha256'] and
            preview.get('frozen_v3_source_sha256') == ctx['original'].source_hashes(ctx['source_dir']) and
            preview.get('window07_boot_bindings') == ctx['boot_bindings'] and
            preview.get('closed_history_sha256') == sha(_canonical(ctx['closed_history'])) and
            preview.get('window04_bridge') == ctx['window04_bridge'] and
            preview.get('window05_bridge') == ctx['window05_bridge'] and
            preview.get('continuity_receipt_sha256') == ctx['continuity']['proof_sha256'] and
            preview.get('supplemental_receipt_sha256') == ctx['supplemental']['receipt_sha256'],
            'Saved cleanup preview does not bind these frozen and fresh receipts')
    raw_path = direct_file(ctx['window_dir'], preview.get('raw_filename'), 'Cleanup preview raw capture')
    require(_file_sha(raw_path) == preview.get('raw_sha256'), 'Preview raw capture changed')
    # Refresh RV only after proving the same UID/spec/owned class/guest/proof inputs.
    require(preview.get('cluster_uid') == current['cluster']['metadata']['uid'] and
            preview.get('cluster_spec_sha256') == sha(_canonical(current['cluster']['spec'])) and
            preview.get('initial_spec_sha256') == sha(_canonical(ctx['intent']['initial_spec'])) and
            preview.get('owned_class_canonical') == ctx['original'].canonical_class(current['current_class']) and
            preview.get('node_uid') == current['node']['metadata']['uid'] and
            preview.get('node_boot_ids') == current['node_boot_ids'] and
            preview.get('guest_semantic') == current['guest_semantic'] and
            preview.get('original_volume_identity') == current['original_volume_identity'] and
            preview.get('added_volume_identities') == current['added_volume_identities'],
            'Live UID/spec/class/guest/boot/volume state changed since preview')
    preview_patch = copy.deepcopy(preview['patch'])
    current_patch = current['patch']
    require(len(preview_patch) == len(current_patch) == 4 and
            preview_patch[0] == current_patch[0] and preview_patch[2:] == current_patch[2:] and
            preview_patch[1].get('path') == current_patch[1].get('path') == '/metadata/resourceVersion',
            'Cleanup preview logical patch differs from the fresh exact owned-class removal')
    # This server dry-run immediately precedes the immutable one-shot intent and apply.
    raw_name, raw_hash = _save_current_raw(ctx, current, 'preapply')
    require(validate_own_source_manifest(ctx['own_source_dir'], ctx['continuity']['window']) == ctx['own_source'],
            'Cleanup source manifest changed immediately before one-shot intent')
    dry = ctx['original'].patch_preview(ctx['base'], current_patch)
    immediate = validate_continuity(ctx['base'], ctx['window_dir'], ctx['continuity_path'],
        now=dt.datetime.now(dt.timezone.utc),
        current_boot_id=Path('/proc/sys/kernel/random/boot_id').read_text().strip())
    require(immediate['proof_sha256'] == ctx['continuity']['proof_sha256'] and
            validate_own_source_manifest(ctx['own_source_dir'], immediate['window']) == ctx['own_source'],
            'Continuity freshness/window cutoff or source binding changed after server dry-run')
    require(validate_window04_bridge(ctx['base'], ctx['plan'], ctx['intent'], ctx['original']) ==
                ctx['window04_bridge'] and
            validate_window05_bridge(ctx['base'], ctx['plan'], ctx['intent'], ctx['original']) ==
                ctx['window05_bridge'],
            'Historical Window04/05 bridge changed after server dry-run')
    stop_raw = ctx['original'].park.read_json(
        direct_file(ctx['base'] / 'case-window-05', WINDOW05_STOP_RAW_NAME, 'Final Window05 stopped host raw'),
        'Final Window05 stopped host raw')
    immediate_timer = ctx['original'].park.capture_timer(dt.datetime.now(dt.timezone.utc), required_remaining=0)
    require(immediate_timer.get('unit_sha256') == stop_raw.get('auto_stop_timer', {}).get('unit_sha256') and
            time_utc(immediate_timer.get('projected_wall_deadline_utc'), 'Immediate timer deadline') >=
                time_utc(immediate['window'].get('deadline_utc'), 'Window07 deadline') + dt.timedelta(minutes=15),
            'Native timer reserve changed after server dry-run')
    require(validate_closed_history(ctx['base'], ctx['window_dir'], ctx['plan'], ctx['intent'],
            ctx['window04_bridge']) == ctx['closed_history'],
            'Closed history changed immediately before one-shot intent')
    intent = {'schema': 'lvms07-cleanup-apply-intent-v1',
        'created_utc': dt.datetime.now(dt.timezone.utc).isoformat(), 'run': RUN, 'index': ctx['index'],
        'preview_filename': preview_name, 'preview_sha256': _file_sha(preview_path),
        'preapply_raw_filename': raw_name, 'preapply_raw_sha256': raw_hash,
        'continuity_receipt_sha256': ctx['continuity']['proof_sha256'],
        'post_dry_run_continuity_age_seconds': immediate['age_seconds'],
        'post_dry_run_native_timer': immediate_timer,
        'supplemental_receipt_sha256': ctx['supplemental']['receipt_sha256'],
        'cluster_uid': current['cluster']['metadata']['uid'],
        'cluster_resource_version': current['cluster']['metadata']['resourceVersion'],
        'cluster_spec_sha256': sha(_canonical(current['cluster']['spec'])),
        'patch_sha256': sha(_canonical(current_patch)), 'one_shot': True,
        'only_exact_owned_class_remove': True, 'server_dry_run_sha256': sha(_canonical(dry))}
    ctx['original'].park.save_exclusive(intent_path, intent)
    command_argv = ctx['original'].oc_base(ctx['base']) + ['patch', 'lvmcluster', 'operator-lab',
        '-n', 'openshift-lvm-storage', '--type=json', '-p',
        json.dumps(current_patch, separators=(',', ':')), '-o', 'json']
    command_result = ctx['original'].run_capture(command_argv, timeout=90)
    command = {'schema': 'lvms07-cleanup-command-result-v1',
        'created_utc': dt.datetime.now(dt.timezone.utc).isoformat(), 'label': 'cleanup-successor07',
        'intent_sha256': _file_sha(intent_path), 'argv': command_argv, **command_result}
    command_path = ctx['window_dir'] / 'lvms03-cleanup-successor07-command-result.json'
    ctx['original'].park.save_exclusive(command_path, command)
    require(command_result.get('exit') == 0,
            'One-shot cleanup patch failed or is uncertain; preserve intent/result and never replay')
    try:
        returned = json.loads(command_result['stdout'])
    except (KeyError, json.JSONDecodeError) as exc:
        raise ValueError('Cleanup patch returned malformed JSON; preserve intent/result and never replay') from exc
    require(returned.get('metadata', {}).get('uid') == ctx['intent']['cluster_uid'] and
            returned.get('spec') == ctx['intent']['initial_spec'],
            'One-shot cleanup patch did not return the exact original singleton spec')
    readback = ctx['original'].get_json(ctx['base'], ['get', 'lvmcluster', 'operator-lab', '-n',
        'openshift-lvm-storage', '-o', 'json'])
    require(readback.get('metadata', {}).get('uid') == ctx['intent']['cluster_uid'] and
            readback.get('spec') == ctx['intent']['initial_spec'],
            'Live singleton readback did not confirm the exact original spec')
    result = {'schema': 'lvms07-cleanup-apply-result-v1',
        'completed_utc': dt.datetime.now(dt.timezone.utc).isoformat(), 'run': RUN,
        'index': ctx['index'], 'intent_sha256': _file_sha(intent_path),
        'preview_sha256': _file_sha(preview_path), 'command_result': command,
        'result': returned, 'live_readback': readback,
        'only_exact_owned_class_removed': True, 'original_spec_restored': True}
    ctx['original'].park.save_exclusive(result_path, result)
    return {'assessment': 'CleanupApplied', 'result_filename': result_path.name,
            'uid': returned['metadata']['uid'], 'original_spec_restored': True,
            'removed_class': ctx['original'].TEMP_CLASS}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--window-dir', type=Path, required=True)
    parser.add_argument('--continuity-receipt', type=Path, required=True)
    parser.add_argument('--supplemental-receipt', type=Path, required=True)
    parser.add_argument('--source-dir', type=Path, required=True)
    parser.add_argument('--preview', help='Exact saved cleanup preview filename required with --apply')
    parser.add_argument('--apply', action='store_true', help='Apply only the exact cleanup preview patch once')
    args = parser.parse_args(argv)
    os.umask(0o077)
    try:
        require(args.window_dir.resolve() == args.state_dir.resolve() / 'case-window-08',
                '--window-dir must be the direct case-window-08 directory')
        require(args.continuity_receipt.name == str(args.continuity_receipt) and
                args.supplemental_receipt.name == str(args.supplemental_receipt),
                'Continuity and supplemental receipts must be direct filenames')
        result = cleanup_action(args.state_dir, args.window_dir, args.source_dir,
            args.continuity_receipt.name, args.supplemental_receipt.name,
            preview_name=args.preview, apply=args.apply)
        print(json.dumps(result, sort_keys=True, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        print(json.dumps({'assessment': 'Blocked', 'problem': str(exc)}, sort_keys=True), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
