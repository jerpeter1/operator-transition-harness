import datetime as dt
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from safe_storage import GuardError
from boot_added import (POOL, RUN, expected_guest_state, expected_profile,
                        needs_original_xml_hash, validate_join_media_receipt,
                        validate_observation_budget,
                        validate_plan, validate_pre_add_receipts)


def sample_plan():
    nodes = []
    for index in range(3):
        vcpus, memory_mib, disk_gib = expected_profile(index)
        name = f'gobase_master_{index}'
        storage_name = f'master-{index}'
        nodes.append({'name': name, 'hostname': f'master-{index}', 'mac': f'52:54:00:00:00:{index + 1:02x}',
                      'ip': f'192.168.112.{80 + index}', 'vcpus': vcpus,
                      'memory_mib': memory_mib, 'disk_gib': disk_gib,
                      'disk_path': str(POOL / (storage_name + '.qcow2')),
                      'nvram_path': str(POOL / (storage_name + '-VARS.fd')),
                      'serial_log': str(POOL / (storage_name + '-serial0.log')),
                      'media_path': str(POOL / (storage_name + '.iso'))})
    return {'run': RUN, 'fixture_model': 'Fresh OS installations on exact retained virtual hardware',
            'cluster': 'gobase', 'pool_root': str(POOL), 'bridge': 'gobasebm',
            'old_domains_retained_offline': ['ostest_master_0', 'ostest_master_1', 'ostest_master_2'],
            'nodes': nodes, 'retained_bindings': [{'new_pool_root': str(POOL)} for _ in range(3)]}


class AddedNodePreflightTests(unittest.TestCase):
    def setUp(self):
        self.now = dt.datetime.fromisoformat('2026-11-12T18:00:00+00:00')
        self.plan = sample_plan()
        self.plan_sha = 'a' * 64
        self.baseline = {'accepted': True, 'complete': True, 'window_seconds': 600,
                         'expected_slots': 600, 'recorded_samples': 600,
                         'failed_samples': 0, 'missing_slots': 0, 'duplicate_slots': 0}
        self.marker = {'run': RUN, 'first_mutation_utc': '2026-11-12T16:00:00Z',
                       'prior_observation_interrupted': False, 'plan_sha256': self.plan_sha,
                       'gates': {'baseline': self.baseline}}
        self.platform = {'run': RUN, 'plan_sha256': self.plan_sha,
                         'observed_utc': '2026-11-12T17:55:00Z',
                         'snapshot_prerequisites_pass': True, 'failures': [],
                         'expected_nodes': 1, 'snapshot': '/private/snapshot'}
        self.etcd = {'run': RUN, 'plan_sha256': self.plan_sha,
                     'observed_utc': '2026-11-12T17:55:30Z', 'status': 'Passed',
                     'members': 1, 'voters': 1, 'learners': 0, 'healthy_endpoints': 1,
                     'member_names': ['master-0']}

    def test_plan_keeps_original_sno_profile_and_two_added_profiles(self):
        valid = validate_plan(self.plan)
        self.assertEqual((valid['nodes'][0]['vcpus'], valid['nodes'][0]['memory_mib']), (8, 24576))
        self.assertEqual((valid['nodes'][1]['vcpus'], valid['nodes'][1]['memory_mib']), (4, 16384))
        changed = sample_plan()
        changed['nodes'][0]['vcpus'] = 4
        with self.assertRaisesRegex(GuardError, 'hardware/address/storage plan changed'):
            validate_plan(changed)

    def test_domain_named_disk_path_does_not_match_hostname_based_producer(self):
        plan=sample_plan();plan['nodes'][1]['disk_path']=str(POOL/'gobase_master_1.qcow2')
        with self.assertRaisesRegex(GuardError,'hardware/address/storage plan changed'):validate_plan(plan)

    def test_pre_add_receipts_require_baseline_and_exact_fresh_platform_and_etcd_counts(self):
        stamp = validate_pre_add_receipts(self.marker, self.baseline, self.platform, self.etcd,
                     plan=self.plan, plan_sha256=self.plan_sha, index=1, now=self.now)
        self.assertEqual(stamp, dt.datetime.fromisoformat('2026-11-12T16:00:00+00:00'))
        for mutate, pattern in (
            (lambda p, e, m: p.update(expected_nodes=2), 'expected node count'),
            (lambda p, e, m: e.update(voters=2), 'exact expected voters'),
            (lambda p, e, m: p.update(plan_sha256='b' * 64), 'exact plan'),
            (lambda p, e, m: p.update(observed_utc='2026-11-12T17:40:00Z'), 'stale'),
            (lambda p, e, m: m.update(first_mutation_utc='2026-11-12T18:01:00Z'), 'future'),
        ):
            with self.subTest(pattern=pattern):
                platform = dict(self.platform)
                etcd = dict(self.etcd)
                marker = dict(self.marker)
                mutate(platform, etcd, marker)
                with self.assertRaisesRegex(GuardError, pattern):
                    validate_pre_add_receipts(marker, self.baseline, platform, etcd,
                        plan=self.plan, plan_sha256=self.plan_sha, index=1, now=self.now)

    def test_index_two_requires_two_exact_voters(self):
        platform = dict(self.platform, expected_nodes=2)
        etcd = dict(self.etcd, members=2, voters=2, healthy_endpoints=2,
                    member_names=['master-1', 'master-0'])
        validate_pre_add_receipts(self.marker, self.baseline, platform, etcd,
                     plan=self.plan, plan_sha256=self.plan_sha, index=2, now=self.now)

    def test_original_http_budget_must_cover_node_work_and_finish_before_parking(self):
        header = {'type': 'start', 'model': 'fixed-cadence-bounded',
                  'started_utc': '2026-11-12T17:00:00Z', 'duration_seconds': 7200,
                  'interval_seconds': 1, 'timeout_seconds': 5, 'max_in_flight': 6,
                  'url': 'https://fixture.example/', 'expected_body_sha256': 'd' * 64}
        proof = {'started_utc': header['started_utc'], 'duration_seconds': 7200,
                 'url': header['url'], 'expected_sha256': header['expected_body_sha256']}
        window = {'parking_start_utc': '2026-11-12T19:30:00Z'}
        first = dt.datetime.fromisoformat('2026-11-12T17:10:00+00:00')
        now = dt.datetime.fromisoformat('2026-11-12T18:00:00+00:00')
        end = validate_observation_budget(header, proof, window, first, now=now)
        self.assertEqual(end, dt.datetime.fromisoformat('2026-11-12T19:00:00+00:00'))
        with self.assertRaisesRegex(GuardError, 'Less than 60 minutes'):
            validate_observation_budget(header, proof, window, first,
                now=now + dt.timedelta(seconds=1))
        with self.assertRaisesRegex(GuardError, 'before automatic parking'):
            validate_observation_budget(header, proof,
                {'parking_start_utc': '2026-11-12T18:59:59Z'}, first, now=now)
        broken = dict(header, max_in_flight=1)
        with self.assertRaisesRegex(GuardError, 'original bounded observation'):
            validate_observation_budget(broken, proof, window, first, now=now)

    def test_join_iso_receipt_matches_marker_bound_staged_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            join = base / 'join'
            join.mkdir()
            source = join / 'master-1.iso'
            content = b'isolated staged join image'
            source.write_bytes(content)
            digest = hashlib.sha256(content).hexdigest()
            marker_sha = 'c' * 64
            node = self.plan['nodes'][1]
            (join / 'join-media-master-1.json').write_text(json.dumps({
                'run': RUN, 'plan_sha256': self.plan_sha, 'first_mutation_sha256': marker_sha,
                'hostname': 'master-1', 'source_path': str(source), 'sha256': digest,
                'observed_utc': '2026-11-12T16:10:00Z',
            }))
            (join / 'join-media-receipt.json').write_text(json.dumps({
                'created_utc': '2026-11-12T16:10:00Z', 'outputs': [
                    {'hostname': 'master-1', 'path': str(source), 'sha256': digest,
                     'disk_serial': 'gobase-master-1-root', 'ip': '192.168.112.81',
                     'mac_sha256': hashlib.sha256(b'52:54:00:00:00:02').hexdigest(),
                     'disk_bytes': 120 * 1024**3},
                ],
            }))
            result_path, result_sha = validate_join_media_receipt(base, node, self.plan_sha,
                marker_sha, dt.datetime.fromisoformat('2026-11-12T16:00:00+00:00'))
            self.assertEqual(result_path, source.resolve())
            self.assertEqual(result_sha, digest)
            alias = join / 'master-1-alias.iso'
            alias.symlink_to(source)
            per_node_path = join / 'join-media-master-1.json'
            per_node = json.loads(per_node_path.read_text())
            per_node['source_path'] = str(alias)
            per_node_path.write_text(json.dumps(per_node))
            with self.assertRaisesRegex(GuardError, 'may not be a symlink'):
                validate_join_media_receipt(base, node, self.plan_sha, marker_sha,
                    dt.datetime.fromisoformat('2026-11-12T16:00:00+00:00'))
            per_node['source_path'] = str(source)
            per_node_path.write_text(json.dumps(per_node))
            source.write_bytes(b'changed')
            with self.assertRaisesRegex(GuardError, 'digest mismatch'):
                validate_join_media_receipt(base, node, self.plan_sha, marker_sha,
                    dt.datetime.fromisoformat('2026-11-12T16:00:00+00:00'))

    def test_post_boot_target_is_running_and_no_longer_requires_old_xml_hash(self):
        self.assertEqual(expected_guest_state(0, 1, before_boot=False), 'running')
        self.assertEqual(expected_guest_state(1, 1, before_boot=False), 'running')
        self.assertEqual(expected_guest_state(2, 1, before_boot=False), 'shut off')
        self.assertTrue(needs_original_xml_hash(1, 1, before_boot=True))
        self.assertFalse(needs_original_xml_hash(1, 1, before_boot=False))
        self.assertTrue(needs_original_xml_hash(2, 1, before_boot=False))


class ResourceObservationTests(unittest.TestCase):
    def test_current_resource_floors_and_stale_or_breached_refusal(self):
        from boot_added import validate_resource_observation
        now = dt.datetime.fromisoformat('2026-11-12T16:30:00+00:00')
        good = dict(observed_utc='2026-11-12T16:29:40Z',host_floor_breached=False,
                    host_available_mib=6000,host_free_gib=90,pool_identity_verified=True,
                    pool_free_gib=100,host_oom_kill_delta=0)
        validate_resource_observation(good,now=now)
        for changes in [dict(observed_utc='2026-11-12T16:28:00Z'),dict(host_floor_breached=True),
                        dict(pool_identity_verified=False),dict(host_oom_kill_delta=1),
                        dict(host_available_mib=4095),dict(pool_free_gib=39)]:
            with self.assertRaises(GuardError):validate_resource_observation(dict(good,**changes),now=now)


if __name__ == '__main__':
    unittest.main()
