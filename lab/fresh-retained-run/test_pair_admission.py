import datetime as dt
import hashlib
import json
import unittest

from boot_added import POOL, RUN, expected_profile
from pair_admission import admit_paired_boot
from safe_storage import GuardError


NOW = dt.datetime.fromisoformat('2026-11-12T17:00:00+00:00')
MARKER_SHA = 'b' * 64


def sample_plan(*, paired=True):
    nodes = []
    bindings = []
    for index in range(3):
        vcpus, memory_mib, disk_gib = expected_profile(index)
        host = f'master-{index}'
        storage = host
        nodes.append({
            'name': f'gobase_master_{index}', 'hostname': host,
            'mac': f'52:54:00:00:00:{index + 1:02x}',
            'ip': f'192.168.112.{80 + index}', 'vcpus': vcpus,
            'memory_mib': memory_mib, 'disk_gib': disk_gib,
            'disk_path': str(POOL / (storage + '.qcow2')),
            'nvram_path': str(POOL / (storage + '-VARS.fd')),
            'serial_log': str(POOL / (storage + '-serial0.log')),
            'media_path': str(POOL / (storage + '.iso')),
            'uuid': f'00000000-0000-0000-0000-00000000000{index + 1}',
        })
        bindings.append({
            'new_pool_root': str(POOL),
            'xml_sha256': f'{index + 1:064x}',
            'guest_disk_serial': 'gobase-' + host + '-root',
            'old_nvram_sha256': f'{index + 4:064x}',
            'old_disk_actual_size': 12 * 1024**3 + index,
        })
    plan = {
        'run': RUN,
        'fixture_model': 'Fresh OS installations on exact retained virtual hardware',
        'cluster': 'gobase', 'pool_root': str(POOL), 'bridge': 'gobasebm',
        'old_domains_retained_offline': ['ostest_master_0', 'ostest_master_1', 'ostest_master_2'],
        'nodes': nodes, 'retained_bindings': bindings,
    }
    if paired:
        plan['addition_protocol'] = 'paired-v1'
    return plan


def sample_inputs(*, paired=True):
    plan = sample_plan(paired=paired)
    plan_bytes = json.dumps(plan, sort_keys=True, separators=(',', ':')).encode()
    plan_sha = hashlib.sha256(plan_bytes).hexdigest()
    baseline = {
        'accepted': True, 'complete': True, 'window_seconds': 600,
        'expected_slots': 600, 'recorded_samples': 600,
        'failed_samples': 0, 'missing_slots': 0, 'duplicate_slots': 0,
    }
    marker = {
        'run': RUN, 'first_mutation_utc': '2026-11-12T16:45:00Z',
        'prior_observation_interrupted': False, 'plan_sha256': plan_sha,
        'gates': {'baseline': baseline},
    }
    platform = {
        'run': RUN, 'plan_sha256': plan_sha,
        'observed_utc': '2026-11-12T16:59:00Z',
        'snapshot_prerequisites_pass': True, 'failures': [],
        'expected_nodes': 1, 'snapshot': '/private/sno-snapshot.json',
    }
    etcd = {
        'run': RUN, 'plan_sha256': plan_sha,
        'observed_utc': '2026-11-12T16:59:10Z', 'status': 'Passed',
        'members': 1, 'voters': 1, 'learners': 0, 'healthy_endpoints': 1,
        'member_names': ['master-0'],
    }
    header = {
        'type': 'start', 'model': 'fixed-cadence-bounded',
        'started_utc': '2026-11-12T16:30:00Z', 'duration_seconds': 7200,
        'interval_seconds': 1, 'timeout_seconds': 5, 'max_in_flight': 6,
        'url': 'https://fixture.example/', 'expected_body_sha256': 'c' * 64,
    }
    proof = {
        'started_utc': header['started_utc'], 'duration_seconds': header['duration_seconds'],
        'url': header['url'], 'expected_sha256': header['expected_body_sha256'],
    }
    window = {
        'parking_start_utc': '2026-11-12T20:00:00Z',
        'deadline_utc': '2026-11-12T21:00:00Z',
    }
    resource = {
        'observed_utc': '2026-11-12T16:59:30Z', 'host_floor_breached': False,
        'host_available_mib': 40000, 'host_free_gib': 90,
        'pool_identity_verified': True, 'pool_free_gib': 100,
        'host_oom_kill_delta': 0,
    }
    host = {
        'observed_utc': '2026-11-12T16:59:30Z',
        'autostop_timer_active': True,
        # Deliberately informational only: memory admission binds to fresh resource receipt.
        'available_mib': 40000,
    }
    targets = {}
    media = {}
    for index in (1, 2):
        node = plan['nodes'][index]
        binding = plan['retained_bindings'][index]
        targets[index] = {
            'index': index, 'domain_state': 'shut off', 'autostart_disabled': True,
            'uuid': node['uuid'], 'hostname': node['hostname'],
            'ip': node['ip'], 'mac': node['mac'],
            'guest_disk_serial': binding['guest_disk_serial'],
            'inactive_xml_sha256': binding['xml_sha256'],
            'old_disk_present': True, 'old_disk_virtual_size_bytes': node['disk_gib'] * 1024**3,
            'old_disk_actual_size': binding['old_disk_actual_size'],
            'old_nvram_sha256': binding['old_nvram_sha256'],
            'new_paths': {
                key: {'path': node[key], 'exists': False, 'is_symlink': False}
                for key in ('disk_path', 'nvram_path', 'media_path', 'serial_log')
            },
        }
        media[index] = {
            'run': RUN, 'plan_sha256': plan_sha, 'first_mutation_sha256': MARKER_SHA,
            'node_index': index, 'hostname': node['hostname'],
            'disk_serial': binding['guest_disk_serial'], 'ip': node['ip'],
            'mac': node['mac'], 'source': f'join/{node["hostname"]}.iso',
            'sha256': hashlib.sha256(node['hostname'].encode()).hexdigest(),
        }
    artifacts = {
        key: {'exists': False, 'is_symlink': False}
        for key in (
            'pair_intent', 'pair_result',
            'boot-added-master-1-intent', 'boot-added-master-1',
            'boot-added-master-2-intent', 'boot-added-master-2',
        )
    }
    return {
        'plan': plan, 'plan_sha256': plan_sha, 'marker_sha256': MARKER_SHA,
        'marker': marker, 'baseline': baseline, 'platform': platform, 'etcd': etcd,
        'http_header': header, 'http_proof': proof, 'window': window,
        'resource': resource, 'host': host, 'targets': targets,
        'media': media, 'artifacts': artifacts, 'now': NOW,
    }


class PairedBootAdmissionTests(unittest.TestCase):
    def admit(self, inputs):
        return admit_paired_boot(**inputs)

    def test_good_initial_sno_admission_binds_both_retained_targets(self):
        inputs = sample_inputs()
        result = self.admit(inputs)
        self.assertTrue(result['admitted'])
        self.assertEqual(result['protocol'], 'paired-v1')
        self.assertEqual(result['target_indices'], [1, 2])
        self.assertIn('no durable intent', result['scope'])
        self.assertNotIn('plan_sha256', inputs['plan'])
        self.assertEqual(inputs['marker']['plan_sha256'], inputs['plan_sha256'])

    def test_existing_live_plan_without_explicit_opt_in_is_rejected(self):
        inputs = sample_inputs(paired=False)
        with self.assertRaisesRegex(GuardError, 'explicitly opt in'):
            self.admit(inputs)

    def test_each_target_is_required_and_must_be_off_with_absent_paths(self):
        for mutate in (
            lambda i: i['targets'].pop(2),
            lambda i: i['targets'][2].update(domain_state='running'),
            lambda i: i['targets'][1]['new_paths']['disk_path'].update(exists=True),
        ):
            inputs = sample_inputs()
            mutate(inputs)
            with self.subTest(inputs=inputs['targets']):
                with self.assertRaises(GuardError):
                    self.admit(inputs)

    def test_boolean_indices_are_not_accepted_as_integer_target_indices(self):
        inputs = sample_inputs()
        target = inputs['targets'].pop(1)
        target['index'] = True
        inputs['targets'][True] = target
        with self.assertRaises(GuardError):
            self.admit(inputs)
        inputs = sample_inputs()
        media = inputs['media'].pop(1)
        inputs['media'][True] = media
        with self.assertRaises(GuardError):
            self.admit(inputs)

    def test_pair_memory_budget_includes_both_guests_and_reserve(self):
        inputs = sample_inputs()
        inputs['host']['available_mib'] = 2 * 16384 + 8192
        inputs['resource']['host_available_mib'] = 2 * 16384 + 4095
        with self.assertRaisesRegex(GuardError, 'both guests'):
            self.admit(inputs)

    def test_old_identity_or_preservation_mismatch_is_rejected(self):
        inputs = sample_inputs()
        inputs['targets'][1]['uuid'] = 'different'
        with self.assertRaisesRegex(GuardError, 'identity/address/storage'):
            self.admit(inputs)
        inputs = sample_inputs()
        inputs['targets'][2]['old_nvram_sha256'] = '0' * 64
        with self.assertRaisesRegex(GuardError, 'old disk or NVRAM'):
            self.admit(inputs)
        inputs = sample_inputs()
        inputs['targets'][2]['old_disk_actual_size'] += 1
        with self.assertRaisesRegex(GuardError, 'old disk or NVRAM'):
            self.admit(inputs)

    def test_stale_initial_sno_proof_or_wrong_membership_is_rejected(self):
        inputs = sample_inputs()
        inputs['platform']['observed_utc'] = '2026-11-12T16:49:59Z'
        with self.assertRaisesRegex(GuardError, 'stale'):
            self.admit(inputs)
        inputs = sample_inputs()
        inputs['etcd']['voters'] = 2
        with self.assertRaisesRegex(GuardError, 'exact expected voters'):
            self.admit(inputs)

    def test_baseline_and_original_clock_are_required(self):
        inputs = sample_inputs()
        inputs['baseline']['missing_slots'] = 1
        with self.assertRaisesRegex(GuardError, '600-sample baseline'):
            self.admit(inputs)
        inputs = sample_inputs()
        inputs['http_header']['started_utc'] = '2026-11-12T17:00:01Z'
        with self.assertRaisesRegex(GuardError, 'newer than the immutable'):
            self.admit(inputs)

    def test_resource_and_budget_refusals_are_preserved(self):
        inputs = sample_inputs()
        inputs['resource']['pool_identity_verified'] = False
        with self.assertRaisesRegex(GuardError, 'resource observation'):
            self.admit(inputs)
        inputs = sample_inputs()
        inputs['http_header']['started_utc'] = '2026-11-12T15:59:59Z'
        inputs['http_proof']['started_utc'] = inputs['http_header']['started_utc']
        with self.assertRaisesRegex(GuardError, 'Less than 60 minutes'):
            self.admit(inputs)

    def test_stale_host_timer_observation_is_rejected(self):
        inputs = sample_inputs()
        inputs['host']['observed_utc'] = '2026-11-12T16:58:29Z'
        with self.assertRaisesRegex(GuardError, 'Host auto-stop observation is stale'):
            self.admit(inputs)

    def test_any_partial_pair_or_individual_attempt_artifact_blocks_admission(self):
        for key in ('pair_intent', 'boot-added-master-1', 'boot-added-master-2-intent'):
            inputs = sample_inputs()
            inputs['artifacts'][key]['exists'] = True
            with self.subTest(key=key):
                with self.assertRaisesRegex(GuardError, 'explicitly observed absent'):
                    self.admit(inputs)

    def test_staged_media_receipts_bind_both_node_identities(self):
        inputs = sample_inputs()
        inputs['media'][2]['first_mutation_sha256'] = 'd' * 64
        with self.assertRaisesRegex(GuardError, 'Staged media receipt'):
            self.admit(inputs)


if __name__ == '__main__':
    unittest.main()
