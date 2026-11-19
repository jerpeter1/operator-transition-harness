"""Offline current-guard replay with explicit historical CSI fixture scope."""
import datetime as dt
import importlib
import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from lab import test_lvms03_cleanup_successor_window06_v2_preview as fixtures

EVIDENCE = fixtures.EVIDENCE
SOURCE = fixtures.SOURCE
ACTUAL_CONTINUITY = fixtures.ACTUAL_CONTINUITY


def load_module(path):
    spec = importlib.util.spec_from_file_location('cleanup_window06_v2_hybrid', path)
    module = importlib.util.module_from_spec(spec)
    module.__file__ = str(path)
    exec(compile(path.read_bytes(), str(path), 'exec'), module.__dict__)
    return module


class CurrentGuardsHybridTests(unittest.TestCase):
    def test_current_guard_stops_on_missing_retained_oci_evidence(self):
        original_proof = json.loads(ACTUAL_CONTINUITY.read_text())
        actual_module = load_module(SOURCE)
        replay_now = dt.datetime.fromisoformat(original_proof['observed_utc']) + dt.timedelta(seconds=100)
        actual_module.validate_continuity(EVIDENCE, EVIDENCE / 'case-window-06', ACTUAL_CONTINUITY,
            now=replay_now, current_boot_id=original_proof['host_boot_id'])

        with tempfile.TemporaryDirectory() as tmp:
            base, window_dir, source_dir, proof_path, _window, proof = fixtures.copy_fixture(
                Path(tmp) / actual_module.RUN)
            shutil.copytree(EVIDENCE / 'case-window-02', base / 'case-window-02')
            shutil.copytree(EVIDENCE / 'olm-setup-source-v2', base / 'olm-setup-source-v2')
            module = load_module(source_dir / 'lvms03_cleanup_successor_window06.py')
            module.dt = SimpleNamespace(datetime=fixtures.FrozenDateTime, timezone=dt.timezone,
                                        timedelta=dt.timedelta)
            saved_sys_path = list(sys.path)
            source_names = {p.stem for p in (base / 'case-negative-window03-v3').glob('*.py')}
            absent, old_modules, changed_attrs = object(), {}, []
            old_modules = {name: sys.modules.get(name, absent) for name in source_names}
            original_read_text = Path.read_text
            def offline_read_text(path, *args, **kwargs):
                if str(path) == '/proc/sys/kernel/random/boot_id':
                    return proof['host_boot_id']
                return original_read_text(path, *args, **kwargs)

            real_import_module = importlib.import_module
            def import_with_state_path_adapter(name, package=None):
                imported = real_import_module(name, package)
                if name == 'lvms_negative_case_window03_v3':
                    park_path = imported.park.Path
                    added_path = imported.added.Path
                    remote_root = park_path('/home/ec2-user')
                    remote_state = remote_root / module.RUN
                    def fixture_path(value='.'):
                        result = park_path(value)
                        if result == remote_root:
                            return base.parent.resolve()
                        if result == remote_state or remote_state in result.parents:
                            return base / result.relative_to(remote_state)
                        return result
                    changed_attrs.extend(((imported.park, 'Path', park_path),
                                          (imported.added, 'Path', added_path)))
                    imported.park.Path = fixture_path
                    imported.added.Path = fixture_path
                return imported

            try:
                with mock.patch.object(Path, 'read_text', offline_read_text), \
                     mock.patch.object(importlib, 'import_module', side_effect=import_with_state_path_adapter):
                    ctx = module._load_context(base, window_dir, base / 'case-negative-window03-v3',
                        'lvms03-supplemental-offline-followup-v1.json', proof_path.name)
                    with self.assertRaisesRegex(ValueError, 'Raw OCI index/manifest is missing'):
                        self._run_to_cluster_and_platform(module, ctx, base, proof)
            finally:
                for owner, attr, old_value in reversed(changed_attrs):
                    setattr(owner, attr, old_value)
                sys.path[:] = saved_sys_path
                for name, old_module in old_modules.items():
                    if old_module is absent:
                        sys.modules.pop(name, None)
                    else:
                        sys.modules[name] = old_module
            binding = json.loads((base / 'lvms-workload-image-binding.json').read_text())
            missing = [binding[field] for field in ('index_manifest_filename', 'leaf_manifest_filename',
                       'config_filename', 'source_evidence_filename')
                       if not (base / binding[field]).is_file()]
            self.assertEqual(missing, [binding[field] for field in ('index_manifest_filename',
                'leaf_manifest_filename', 'config_filename', 'source_evidence_filename')])
            self.assertFalse((window_dir / 'lvms03-cleanup-successor06-hybrid-offline-preview.json').exists())

    def _run_to_cluster_and_platform(self, module, ctx, base, proof):
        o = ctx['original']
        raw = ctx['continuity']['runtime_raw']
        platform = json.loads((base / proof['platform_receipt_filename']).read_text())
        snapshot = base / Path(platform['snapshot']).name
        added_ro = ctx['continuity']['added_readonly']
        original_capture = raw['original_volume_capture']
        stop_raw = json.loads((base / 'case-window-05' / module.WINDOW05_STOP_RAW_NAME).read_text())
        cluster = raw['cluster']
        nodes = raw['nodes']

        def get_json(_base, args):
            kind = args[1]
            if kind.startswith('lvmclusters'): return {'items': [cluster]}
            if kind == 'nodes': return {'items': nodes}
            if kind == 'node': return next(x for x in nodes if x['metadata']['name'] == args[2])
            if kind == 'csv': return raw['live_operator_capture']['csv']
            if kind == 'pods': return {'items': [x['reader'] for x in added_ro['nodes'].values()]}
            if kind == 'pvc':
                return next(x['capture']['pvc'] for x in added_ro['nodes'].values()
                            if x['capture']['pvc']['metadata']['name'] == args[2])
            if kind == 'pv':
                return next(x['capture']['pv'] for x in added_ro['nodes'].values()
                            if x['capture']['pv']['metadata']['name'] == args[2])
            if kind == 'storageclass':
                return next(x['capture']['storage_class'] for x in added_ro['nodes'].values()
                            if x['capture']['storage_class']['metadata']['name'] == args[2])
            raise AssertionError('No actual captured API response for ' + repr(args))

        def json_command(args):
            kind = args[args.index('get') + 1] if 'get' in args else None
            if kind == 'pvc': return original_capture['pvc']
            if kind == 'pv': return original_capture['pv']
            if kind == 'storageclass': return original_capture['storage_class']
            if kind == 'pods': return {'items': [original_capture['pod']]}
            if args and args[0] == 'findmnt': return {'filesystems': [raw['current_pool_mount']]}
            if 'stat.S_IMODE' in ' '.join(args): return 384
            raise AssertionError('No actual captured host JSON response for ' + repr(args))

        def api_snapshot(_base):
            names = ('lvmclusters', 'lvmvolumegroups', 'lvmvolumegroupnodestatuses', 'logicalvolumes',
                     'storageclasses', 'persistentvolumes', 'persistentvolumeclaims', 'csistoragecapacities')
            raw_capture, objects = {}, {}
            for name in names:
                good, partial, stderr = snapshot / (name + '.json'), snapshot / (name + '.partial'), snapshot / (name + '.stderr')
                success = good.exists()
                payload = good.read_bytes() if success else (partial.read_bytes() if partial.exists() else b'')
                error = stderr.read_text() if stderr.exists() else ''
                raw_capture[name] = {'exit': 0 if success else 1, 'stdout': payload.decode(), 'stderr': error}
                objects[name] = json.loads(payload) if success and payload else None
            # The Window06 qualification snapshot did not capture CSIStorageCapacity.
            # Use only the original Window03 raw response as an explicitly historical
            # offline fixture for this guard; this is not current Window06 evidence.
            historical = json.loads((base / 'lvms03-case-raw-20261117T025309111219Z.json').read_text())
            csi = historical['resources_after']['raw']['csistoragecapacities']
            raw_capture['csistoragecapacities'] = csi
            objects['csistoragecapacities'] = historical['resources_after']['objects'].get('csistoragecapacities')
            return {'raw': raw_capture, 'objects': objects, 'captured_utc': platform['observed_utc']}

        def command(args, timeout=None):
            if args[:3] == ['sudo', 'virsh', 'dumpxml']:
                return raw['host']['domains'][args[-1]]['live']
            if args and args[0] == 'ssh':
                host = ctx['plan']['nodes'][ctx['index']]['hostname']
                return json.dumps(raw['host']['guest_raw'][host])
            if args[:2] == ['lsblk', '-ndo']:
                return raw['current_pool_serial']
            raise AssertionError('No actual captured host command response for ' + repr(args))

        def server_dry_run(args, timeout=None):
            patch = json.loads(args[args.index('-p') + 1])
            simulated = json.loads(json.dumps(cluster))
            simulated['spec']['storage']['deviceClasses'].append(patch[-1]['value'])
            return {'exit': 0, 'stdout': json.dumps(simulated), 'stderr': ''}

        fake_time = SimpleNamespace(datetime=fixtures.FrozenDateTime, timezone=dt.timezone,
                                    timedelta=dt.timedelta)
        with mock.patch.object(o, 'dt', fake_time, create=True), \
             mock.patch.object(o.park, 'dt', fake_time, create=True), \
             mock.patch.object(o.added, 'dt', fake_time, create=True), \
             mock.patch.object(o, 'get_json', side_effect=get_json), \
             mock.patch.object(o, 'api_snapshot', side_effect=api_snapshot), \
             mock.patch.object(o.park, 'capture_timer', return_value=stop_raw['auto_stop_timer']), \
             mock.patch.object(o.park, 'json_command', side_effect=json_command), \
             mock.patch.object(o.park, 'command', side_effect=command), \
             mock.patch.object(o.park, 'domain_state', return_value='running'), \
             mock.patch.object(o.park, 'stat_paths', side_effect=lambda paths: [
                 next(row for row in raw['host']['stat'] if row['path'] == path) for path in paths]), \
             mock.patch.object(o, 'run_capture', side_effect=server_dry_run):
            current = module._read_current(ctx, run_dry_run=True)
            raw_name, raw_sha = module._save_current_raw(ctx, current, 'hybrid-preview-test')
            preview = module._preview_value(ctx, current, raw_name, raw_sha)
            saved = 'lvms03-cleanup-successor06-hybrid-offline-preview.json'
            o.park.save_exclusive(ctx['window_dir'] / saved, preview)
        self.assertEqual(preview['schema'], 'lvms06-cleanup-preview-v1')
        self.assertEqual(preview['platform_receipt_sha256'], proof['platform_receipt_sha256'])
        self.assertEqual(preview['node_boot_ids'], proof['current_node_boot_ids'])
        self.assertTrue((ctx['window_dir'] / saved).is_file())


if __name__ == '__main__':
    unittest.main()
