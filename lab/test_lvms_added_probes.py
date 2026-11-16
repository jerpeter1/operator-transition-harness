import hashlib
import json
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import lvms_added_probes as controller
import render_lvms_new_node_probe


class AddedProbeControllerTests(unittest.TestCase):
    def test_render_is_unique_finite_pinned_and_restricted_for_each_added_node(self):
        for index, node in ((1, 'master-1'), (2, 'master-2')):
            with self.subTest(node=node):
                resource = controller.rendered(index, {'run': 'lvms-full-fixture'},
                                               Path(__file__).parent)
                self.assertEqual(len(resource['items']), 4)
                pods = {item['metadata']['name'].split('-', 1)[0]: item
                        for item in resource['items'] if item['kind'] == 'Pod'}
                self.assertEqual(set(pods), {'writer', 'reader'})
                writer = pods['writer']
                self.assertEqual(writer['spec']['nodeSelector']['kubernetes.io/hostname'], node)
                self.assertEqual(writer['spec']['containers'][0]['command'][
                    writer['spec']['containers'][0]['command'].index('--duration') + 1], '30')
                self.assertEqual(writer['spec']['containers'][0]['image'], controller.IMAGE)
                self.assertTrue(all(p['spec']['automountServiceAccountToken'] is False for p in pods.values()))
                reader_mount = next(m for m in pods['reader']['spec']['containers'][0]['volumeMounts']
                                    if m['mountPath'] == '/data')
                self.assertIs(reader_mount['readOnly'], True)
                self.assertEqual({item['kind'] for item in resource['items']},
                                 {'ConfigMap', 'PersistentVolumeClaim', 'Pod'})
                self.assertTrue(all(item['metadata']['namespace'] == controller.NAMESPACE
                                    for item in resource['items']))

    def test_render_rejects_non_added_node_and_unbounded_duration(self):
        with self.assertRaises(ValueError):
            render_lvms_new_node_probe.render('unique', 'master-0', 30, 'source')
        with self.assertRaises(ValueError):
            render_lvms_new_node_probe.render('unique', 'master-1', 601, 'source')

    def test_primary_gate_requires_full_natural_contract_and_ungraded_timing(self):
        contract = {'run_id': 'lvms-full-fixture', 'duration_seconds': 10800,
                    'interval_seconds': 1, 'sequence_offset': 0}
        observed = {'assessment': 'Observed', 'timing_verdict': 'Not graded'}
        with patch.object(controller.io_observation, 'evaluate', return_value=observed) as evaluate:
            self.assertEqual(controller.validate_primary(contract, b'complete', b'full'), observed)
            evaluate.assert_called_once_with(contract, b'complete', b'full')
        for field, value in (('duration_seconds', 600), ('interval_seconds', 2), ('sequence_offset', 1)):
            broken = dict(contract, **{field: value})
            with self.subTest(field=field), self.assertRaises(ValueError):
                controller.validate_primary(broken, b'complete', b'full')
        with patch.object(controller.io_observation, 'evaluate', return_value={
                'assessment': 'Blocked', 'timing_verdict': 'Not graded'}):
            with self.assertRaises(ValueError):
                controller.validate_primary(contract, b'partial', b'prefix')
        with patch.object(controller.io_observation, 'evaluate', return_value={
                'assessment': 'Observed', 'timing_verdict': 'Pass'}):
            with self.assertRaises(ValueError):
                controller.validate_primary(contract, b'complete', b'full')

    def test_platform_receipt_must_hash_every_snapshot_used_by_ha_gate(self):
        required = controller.REQUIRED_PLATFORM_SNAPSHOT_FILES
        self.assertTrue(controller.validate_platform_snapshot_hashes(
            {name: 'a' * 64 for name in required}))
        for missing in required:
            with self.subTest(missing=missing), self.assertRaisesRegex(ValueError, 'omits hashes'):
                controller.validate_platform_snapshot_hashes(
                    {name: 'a' * 64 for name in required if name != missing})
        with self.assertRaisesRegex(ValueError, 'omits hashes'):
            controller.validate_platform_snapshot_hashes([])

    def test_restricted_guard_rejects_renderer_mutation_before_api(self):
        plan = {'run': 'lvms-full-fixture'}
        with patch.object(controller.render_lvms_new_node_probe, 'render') as render:
            bad = {'items': [{'apiVersion': 'v1', 'kind': 'Namespace',
                              'metadata': {'name': 'operator-lab-lvms'}}]}
            render.return_value = bad
            with self.assertRaises(ValueError):
                controller.rendered(1, plan, Path(__file__).parent)

    def test_apply_uses_create_and_never_replace_semantics(self):
        resource = {'apiVersion': 'v1', 'kind': 'List', 'items': []}
        with patch.object(controller.subprocess, 'run', return_value=SimpleNamespace(
                returncode=0, stdout='{}', stderr='')) as run:
            controller.oc_create(Path('/tmp/state'), resource, False)
        argv = run.call_args.args[0]
        self.assertIn('create', argv)
        self.assertNotIn('apply', argv)
        self.assertIn('-f', argv)

    def test_per_node_apply_requires_durable_preview_for_exact_resources(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            (base / 'lvms02-start-intent.json').write_text('{"intent":true}')
            plan = {'run': 'lvms-full-fixture'}
            resources = {'apiVersion': 'v1', 'kind': 'List', 'items': []}
            fresh = {'platform': {'receipt_sha256': 'a' * 64},
                     'workload_image_binding': {'binding_sha256': 'b' * 64}}
            with patch.object(controller, 'check_start_intent'), \
                 patch.object(controller, 'preflight', return_value=fresh), \
                 patch.object(controller, 'rendered', return_value=resources), \
                 patch.object(controller, 'oc_create', return_value={'kind': 'List'}) as create, \
                 patch.object(controller, 'save_applied'):
                controller.create_index(base, plan, 1, 'archive.json', 'platform.json', Path(__file__).parent, False)
                self.assertTrue((base / 'lvms02-master-1-preview.json').is_file())
                controller.create_index(base, plan, 1, 'archive.json', 'platform.json', Path(__file__).parent, True)
                self.assertEqual(create.call_count, 2)
            receipt = json.loads((base / 'lvms02-master-1-apply-intent.json').read_text())
            self.assertEqual(receipt['schema'], 'lvms02-node-apply-intent-v1')

    def test_master2_apply_revalidates_master1_raw_capture_before_cluster_create(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            start_intent = base / 'lvms02-start-intent.json'
            start_intent.write_text('{"intent":true}')
            resources = {'apiVersion': 'v1', 'kind': 'List', 'items': []}
            resource_hash = controller.sha(json.dumps(
                resources, sort_keys=True, separators=(',', ':')).encode())
            capture = {'data_window': {'assessment': 'Observed'},
                       'timing_verdict': 'Not graded'}
            (base / 'lvms02-master-1-capture.json').write_text(json.dumps(capture))
            preview = {'schema': 'lvms02-server-preview-v1', 'run': 'lvms-full-fixture',
                       'index': 2, 'resources_sha256': resource_hash,
                       'start_intent_sha256': controller.bytes_hash(start_intent)}
            (base / 'lvms02-master-2-preview.json').write_text(json.dumps(preview))
            fresh = {'platform': {'receipt_sha256': 'a' * 64},
                     'workload_image_binding': {'binding_sha256': 'b' * 64}}
            with patch.object(controller, 'check_start_intent'), \
                 patch.object(controller, 'preflight', return_value=fresh), \
                 patch.object(controller, 'rendered', return_value=resources), \
                 patch.object(controller, 'validate_saved_capture', side_effect=ValueError('invalid raw capture')) as validate, \
                 patch.object(controller, 'oc_create') as create:
                with self.assertRaisesRegex(ValueError, 'invalid raw capture'):
                    controller.create_index(base, {'run': 'lvms-full-fixture'}, 2,
                        'archive.json', 'platform.json', Path(__file__).parent, True)
            validate.assert_called_once_with(base, 1, capture,
                fresh['workload_image_binding'], 'lvms-full-fixture-p1')
            create.assert_not_called()

    def test_image_binding_accepts_only_the_verified_index_or_amd64_leaf(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            config = json.dumps({'os': 'linux', 'architecture': 'amd64'}, sort_keys=True).encode()
            config_digest = hashlib.sha256(config).hexdigest()
            leaf = json.dumps({'schemaVersion': 2,
                               'config': {'digest': 'sha256:' + config_digest}}, sort_keys=True).encode()
            leaf_digest = hashlib.sha256(leaf).hexdigest()
            index = json.dumps({'schemaVersion': 2, 'manifests': [{
                'digest': 'sha256:' + leaf_digest,
                'platform': {'os': 'linux', 'architecture': 'amd64'}}]}, sort_keys=True).encode()
            index_digest = hashlib.sha256(index).hexdigest()
            source = json.dumps({'at': '2026-11-16T12:00:00Z',
                'image': 'registry.example/ubi@sha256:' + index_digest,
                'requests': [
                    {'url': 'https://registry.example/v2/ubi/manifests/sha256:' + index_digest,
                     'final_url': 'https://registry.example/v2/ubi/manifests/sha256:' + index_digest,
                     'sha256': index_digest, 'bytes': len(index)},
                    {'url': 'https://registry.example/v2/ubi/manifests/sha256:' + leaf_digest,
                     'final_url': 'https://registry.example/v2/ubi/manifests/sha256:' + leaf_digest,
                     'sha256': leaf_digest, 'bytes': len(leaf)},
                    {'url': 'https://registry.example/v2/ubi/blobs/sha256:' + config_digest,
                     'final_url': 'https://registry.example/v2/ubi/blobs/sha256:' + config_digest,
                     'sha256': config_digest, 'bytes': len(config)}],
                'tls_verification': 'Default system trust; no insecure option',
                'scope': 'Public metadata only; no pull/execution/image-policy change'}, sort_keys=True).encode()
            files = {'index.raw': index, 'leaf.raw': leaf, 'config.raw': config, 'source.json': source}
            for name, raw in files.items():
                (base / name).write_bytes(raw)
            binding = {'schema': 'lvms-workload-image-binding-v1',
                'image': 'registry.example/ubi@sha256:' + index_digest,
                'os': 'linux', 'architecture': 'amd64', 'index_digest': 'sha256:' + index_digest,
                'leaf_digest': 'sha256:' + leaf_digest,
                'index_manifest_filename': 'index.raw', 'index_manifest_sha256': index_digest,
                'leaf_manifest_filename': 'leaf.raw', 'leaf_manifest_sha256': leaf_digest,
                'config_filename': 'config.raw', 'config_sha256': config_digest,
                'source_evidence_filename': 'source.json',
                'source_evidence_sha256': hashlib.sha256(source).hexdigest()}
            (base / controller.IMAGE_BINDING_NAME).write_text(json.dumps(binding))
            with patch.object(controller, 'IMAGE', binding['image']):
                verified = controller.workload_image_binding(base)
                self.assertTrue(controller.verify_image_id(binding['image'], verified))
                self.assertTrue(controller.verify_image_id(
                    'docker-pullable://registry.example/ubi@sha256:' + leaf_digest, verified))
                self.assertFalse(controller.verify_image_id(
                    'registry.example/ubi@sha256:' + 'f' * 64, verified))
                bad = dict(binding, leaf_digest='sha256:' + 'f' * 64)
                (base / controller.IMAGE_BINDING_NAME).write_text(json.dumps(bad))
                with self.assertRaises(ValueError):
                    controller.workload_image_binding(base)

    def test_identity_start_binding_ignores_only_pod_uid(self):
        value = {'verdict': 'Observed', 'before': {'pvc_uid': 'p', 'pv_uid': 'v',
            'storage_class_uid': 's', 'csi_driver': 'topolvm.io', 'volume_handle': 'h',
            'storage_class_provisioner': 'topolvm.io', 'node_affinity': {'node': 'master-0'},
            'pod_node': 'master-0', 'pod_uid': 'before'},
            'after': {'pvc_uid': 'p', 'pv_uid': 'v', 'storage_class_uid': 's',
            'csi_driver': 'topolvm.io', 'volume_handle': 'h', 'storage_class_provisioner': 'topolvm.io',
            'node_affinity': {'node': 'master-0'}, 'pod_node': 'master-0', 'pod_uid': 'after'}}
        binding = controller.identity_binding(value)
        self.assertEqual(binding['before']['pv_uid'], binding['after']['pv_uid'])
        self.assertNotIn('pod_uid', binding['before'])
        changed = json.loads(json.dumps(value))
        changed['after']['volume_handle'] = 'other'
        self.assertNotEqual(controller.identity_binding(value), controller.identity_binding(changed))

    def test_single_manifest_image_binds_index_and_leaf_to_same_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            config = json.dumps({'os': 'linux', 'architecture': 'amd64'}, sort_keys=True).encode()
            config_digest = hashlib.sha256(config).hexdigest()
            manifest = json.dumps({'schemaVersion': 2,
                'config': {'digest': 'sha256:' + config_digest}}, sort_keys=True).encode()
            digest = hashlib.sha256(manifest).hexdigest()
            image = 'registry.example/ubi@sha256:' + digest
            evidence = json.dumps({'at': '2026-11-16T12:00:00Z', 'image': image,
                'requests': [
                    {'url': 'https://registry.example/v2/ubi/manifests/sha256:' + digest,
                     'final_url': 'https://registry.example/v2/ubi/manifests/sha256:' + digest,
                     'sha256': digest, 'bytes': len(manifest)},
                    {'url': 'https://registry.example/v2/ubi/blobs/sha256:' + config_digest,
                     'final_url': 'https://registry.example/v2/ubi/blobs/sha256:' + config_digest,
                     'sha256': config_digest, 'bytes': len(config)}],
                'tls_verification': 'Default system trust; no insecure option',
                'scope': 'Public metadata only; no pull/execution/image-policy change'}, sort_keys=True).encode()
            for name, raw in (('manifest.json', manifest), ('config.json', config), ('source.json', evidence)):
                (base / name).write_bytes(raw)
            binding = {'schema': 'lvms-workload-image-binding-v1', 'image': image,
                'os': 'linux', 'architecture': 'amd64', 'index_digest': 'sha256:' + digest,
                'leaf_digest': 'sha256:' + digest,
                'index_manifest_filename': 'manifest.json', 'index_manifest_sha256': digest,
                'leaf_manifest_filename': 'manifest.json', 'leaf_manifest_sha256': digest,
                'config_filename': 'config.json', 'config_sha256': config_digest,
                'source_evidence_filename': 'source.json',
                'source_evidence_sha256': hashlib.sha256(evidence).hexdigest()}
            (base / controller.IMAGE_BINDING_NAME).write_text(json.dumps(binding))
            with patch.object(controller, 'IMAGE', image):
                verified = controller.workload_image_binding(base)
                self.assertEqual(verified['index_digest'], verified['leaf_digest'])
                self.assertTrue(controller.verify_image_id(image, verified))


if __name__ == '__main__':
    unittest.main()
