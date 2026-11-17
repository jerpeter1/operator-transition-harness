"""Full offline v2 preview path over immutable closed Window06 observations.

The fixture rebinds only the staged source manifest and its test-copy boot
preview/intent/result. All platform, runtime, original-data, added-data,
historical bridge, raw, plan, and intent observations are copied byte-for-byte.
Live Kubernetes/SSH/timer calls are replaced at their I/O boundary below.
"""
import datetime as dt
import hashlib
import importlib.util
import importlib
import json
import shutil
import tempfile
import unittest
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[3]
LAB = ROOT / 'repos/transition-readiness/lab'
EVIDENCE = ROOT / 'lab/private/lvms-full-20261116-policy1/closed-window06-combined'
WINDOW = EVIDENCE / 'case-window-06'
SOURCE = LAB / 'lvms03_cleanup_successor_window06_v2.py'
ACTUAL_CONTINUITY = WINDOW / 'cleanup06-continuity-20261117T063604283767Z.json'


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def json_bytes(value):
    return (json.dumps(value, sort_keys=True, indent=2) + '\n').encode()


def load_module(path):
    spec = importlib.util.spec_from_file_location('cleanup_window06_v2_full_preview', path)
    module = importlib.util.module_from_spec(spec)
    module.__file__ = str(path)
    exec(compile(path.read_bytes(), str(path), 'exec'), module.__dict__)
    return module


def copy_fixture(base):
    base = base.resolve()
    base.mkdir(parents=True)
    for path in EVIDENCE.iterdir():
        if path.is_file():
            shutil.copy2(path, base / path.name)
    for name in ('case-negative-window03-v3', 'case-post-v5', 'case-window-03',
                 'case-window-04', 'case-window-05', 'case-window-06',
                 'case-source-v2', 'ha-cleanup-source-v1', 'ha-resume-source-v1'):
        shutil.copytree(EVIDENCE / name, base / name)
    platform_names = {
        json.loads((base / 'lvms03-start-intent.json').read_text())['platform_receipt_filename'],
        json.loads(ACTUAL_CONTINUITY.read_text())['platform_receipt_filename'],
    }
    for receipt_name in platform_names:
        receipt = json.loads((base / receipt_name).read_text())
        snapshot_name = Path(receipt['snapshot']).name
        shutil.copytree(EVIDENCE / snapshot_name, base / snapshot_name)
    source_dir = base / 'case-window-06' / 'cleanup-source-v1'
    # Execute the new v2 bytes at the original staged entry point, and bind
    # that exact program in a new fixture manifest/window.
    staged_entry = source_dir / 'lvms03_cleanup_successor_window06.py'
    shutil.copy2(SOURCE, staged_entry)
    manifest_path = source_dir / 'source-manifest.json'
    manifest = json.loads(manifest_path.read_text())
    manifest['files_sha256']['lvms03_cleanup_successor_window06.py'] = sha(staged_entry.read_bytes())
    manifest_path.write_bytes(json_bytes(manifest))

    window_dir = base / 'case-window-06'
    window_path = window_dir / 'window.json'
    window = json.loads(window_path.read_text())
    window['cleanup_source_manifest_sha256'] = sha(manifest_path.read_bytes())
    review = {'schema': 'lvms06-offline-v2-source-review-fixture-v1',
              'source_manifest_sha256': window['cleanup_source_manifest_sha256'],
              'successor_sha256': sha(staged_entry.read_bytes()),
              'basis_window_sha256': sha(window_path.read_bytes())}
    review_path = window_dir / 'v2-offline-source-review.json'
    review_path.write_bytes(json_bytes(review))
    window['source_review_sha256'] = sha(review_path.read_bytes())
    window_path.write_bytes(json_bytes(window))
    window_sha = sha(window_path.read_bytes())

    # Preserve the real one-shot boot semantics while rebinding its saved
    # preview and intent to the test-only source/window copy.
    preview_path = window_dir / 'ha-resume-boot-preview.json'
    if not preview_path.exists():
        candidates = list(window_dir.glob('ha-resume-boot-preview-*.json'))
        if len(candidates) != 1:
            raise AssertionError('Expected one saved Window06 boot preview')
        preview_path = candidates[0]
    preview = json.loads(preview_path.read_text())
    preview['window_sha256'] = window_sha
    preview_path.write_bytes(json_bytes(preview))
    intent_path = window_dir / 'ha-resume-boot-intent.json'
    intent = json.loads(intent_path.read_text())
    intent['preview_sha256'] = sha(preview_path.read_bytes())
    intent_path.write_bytes(json_bytes(intent))
    boot_path = window_dir / 'ha-resume-boot-result.json'
    boot = json.loads(boot_path.read_text())
    boot['intent_sha256'] = sha(intent_path.read_bytes())
    boot_path.write_bytes(json_bytes(boot))

    proof_path = window_dir / ACTUAL_CONTINUITY.name
    proof = json.loads(proof_path.read_text())
    proof['window_sha256'] = window_sha
    proof['boot_result_sha256'] = sha(boot_path.read_bytes())
    proof_path.write_bytes(json_bytes(proof))
    return base, window_dir, source_dir, proof_path, window, proof


class FrozenDateTime(dt.datetime):
    frozen = dt.datetime.fromisoformat('2026-11-17T06:36:08+00:00')

    @classmethod
    def now(cls, tz=None):
        return cls.frozen.astimezone(tz) if tz else cls.frozen.replace(tzinfo=None)


class ActualContextTests(unittest.TestCase):
    def test_actual_closed_receipts_validate_load_context_with_v2_source(self):
        actual = json.loads(ACTUAL_CONTINUITY.read_text())
        actual_now = dt.datetime.fromisoformat(actual['observed_utc']) + dt.timedelta(seconds=100)
        actual_module = load_module(SOURCE)
        # First validate the exact producer-minted receipt and all actual
        # receipt hashes before creating any v2-only test fixture bindings.
        actual_proof = actual_module.validate_continuity(
            EVIDENCE, WINDOW, ACTUAL_CONTINUITY, now=actual_now,
            current_boot_id=actual['host_boot_id'])
        self.assertEqual(actual_proof['hashes']['platform_receipt_filename'], actual['platform_receipt_sha256'])
        self.assertEqual(actual_proof['hashes']['runtime_receipt_filename'], actual['runtime_receipt_sha256'])

        with tempfile.TemporaryDirectory() as tmp:
            base, window_dir, source_dir, proof_path, fixture_window, proof = copy_fixture(Path(tmp) / actual_module.RUN)
            module = load_module(source_dir / 'lvms03_cleanup_successor_window06.py')
            module.dt = SimpleNamespace(datetime=FrozenDateTime, timezone=dt.timezone,
                                        timedelta=dt.timedelta)
            original_read_text = Path.read_text

            def offline_read_text(path, *args, **kwargs):
                if str(path) == '/proc/sys/kernel/random/boot_id':
                    return proof['host_boot_id']
                return original_read_text(path, *args, **kwargs)

            real_import_module = importlib.import_module
            mapped_modules = []
            old_sys_path = list(sys.path)
            project_names = {path.stem for path in (base / 'case-negative-window03-v3').glob('*.py')}
            absent = object()
            old_modules = {name: sys.modules.get(name, absent) for name in project_names}

            def import_with_state_path_adapter(name, package=None):
                imported = real_import_module(name, package)
                if name == 'lvms_negative_case_window03_v3':
                    path_type = imported.park.Path
                    remote_root = path_type('/home/ec2-user')
                    remote_state = remote_root / module.RUN
                    def fixture_path(value='.'):
                        result = path_type(value)
                        if result == remote_root:
                            return base.parent.resolve()
                        if result == remote_state or remote_state in result.parents:
                            return base / result.relative_to(remote_state)
                        return result
                    mapped_modules.extend(((imported.park, 'Path', path_type),
                                           (imported.added, 'Path', imported.added.Path)))
                    imported.park.Path = fixture_path
                    imported.added.Path = fixture_path
                return imported

            try:
                with mock.patch.object(Path, 'read_text', offline_read_text), \
                     mock.patch.object(importlib, 'import_module', side_effect=import_with_state_path_adapter):
                    ctx = module._load_context(base, window_dir, base / 'case-negative-window03-v3',
                        'lvms03-supplemental-offline-followup-v1.json', proof_path.name)
            finally:
                for owner, attr, old_value in reversed(mapped_modules):
                    setattr(owner, attr, old_value)
                sys.path[:] = old_sys_path
                for name, old_module in old_modules.items():
                    if old_module is absent:
                        sys.modules.pop(name, None)
                    else:
                        sys.modules[name] = old_module
            self.assertEqual(ctx['own_source']['files_sha256']['lvms03_cleanup_successor_window06.py'],
                             sha(SOURCE.read_bytes()))
            self.assertEqual(ctx['continuity']['hashes']['platform_receipt_filename'],
                             proof['platform_receipt_sha256'])
            self.assertEqual(ctx['continuity']['hashes']['runtime_receipt_filename'],
                             proof['runtime_receipt_sha256'])
            # This stops at the actual context boundary. Current live API/SSH
            # replay and server dry-run are deliberately not inferred here.
            self.assertEqual(ctx['boot_bindings']['intent_sha256'],
                             sha((window_dir / 'ha-resume-boot-intent.json').read_bytes()))


if __name__ == '__main__':
    unittest.main()
