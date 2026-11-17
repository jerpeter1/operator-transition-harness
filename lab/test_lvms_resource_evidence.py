import datetime as dt
import json
import unittest

import lvms_resource_evidence as resource


START = dt.datetime(2026, 11, 16, 22, 21, 8, tzinfo=dt.timezone.utc)
FINISH = START + dt.timedelta(seconds=10800)
BOOT = 'host-boot-current'
POOL = 'owned-fs-uuid'
MOUNT = '/var/lib/libvirt/images/lvms-full'
GUESTS = ['gobase_master_0', 'gobase_master_1', 'gobase_master_2']
SOURCE = 'a' * 64


def obs_raw():
    return ('\n'.join(json.dumps(row) for row in [
        {'kind': 'start', 'schema': 'lvms-io-observation-v1', 'duration_seconds': 10800,
         'expected_slots': 10800, 'run_id': 'case-01', 'started_at': START.isoformat()},
        {'kind': 'finish', 'expected_slots': 10800, 'run_id': 'case-01', 'natural_completion': True,
         'finished_at': FINISH.isoformat(), 'elapsed_seconds': 10800}]) + '\n').encode()


def sample(when, **changes):
    row = {'kind': 'sample', 'observed_utc': when.isoformat(), 'host_boot_id': BOOT,
        'host_available_mib': 8192, 'host_free_gib': 80.0,
        'host_oom_kill_current_boot': 0, 'host_oom_kill_delta_since_sampling_start': 0,
        'pool_identity_verified': True, 'pool_free_gib': 100.0,
        'host_floor_breached': False,
        'mount': [{'uuid': POOL, 'fstype': 'xfs', 'target': MOUNT}],
        'guests': {name: {'exit': 0, 'hostname': name, 'boot_id': f'{name}-boot',
                          'available_mib': 1024.0, 'total_mib': 16384.0,
                          'oom_kill_current_boot': 0, 'psi_available': True} for name in GUESTS},
        'collection_seconds': 1.2}
    row.update(changes)
    return row


def jsonl(rows):
    return ('\n'.join(json.dumps(row, sort_keys=True) for row in rows) + '\n').encode()


def launch_raw(offset=5409.372585):
    sampler_start = START + dt.timedelta(seconds=offset)
    return json.dumps({'source_sha256': SOURCE, 'pid': 42, 'proc_start_ticks': 9876,
        'started_utc': sampler_start.isoformat(), 'original_io_started_utc': START.isoformat(),
        'continuous_resource_sampling_gap_seconds': max(0, offset)}).encode()


class ResourceEvidenceTests(unittest.TestCase):
    def test_partial_retains_leading_gap_without_backfill(self):
        rows = [sample(START + dt.timedelta(seconds=5410)),
                sample(START + dt.timedelta(seconds=5440)),
                sample(FINISH - dt.timedelta(seconds=30))]
        result = resource.summarize(jsonl(rows), obs_raw(), BOOT, POOL, MOUNT, GUESTS)
        self.assertEqual(result['coverage'], 'Partial')
        self.assertEqual(result['leading_gap_seconds'], 5410.0)
        self.assertEqual(result['sample_count'], 3)
        self.assertEqual(result['host_floor_status'], 'Clear')
        self.assertIn('no availability or convergence SLA', result['limitations'][0])

    def test_outside_window_samples_are_retained_as_counts_without_lowering_host_coverage(self):
        rows = [sample(START - dt.timedelta(seconds=10))]
        rows.extend(sample(START + dt.timedelta(seconds=10 + 30 * i)) for i in range(360))
        rows.append(sample(FINISH + dt.timedelta(seconds=10)))
        result = resource.summarize(jsonl(rows), obs_raw(), BOOT, POOL, MOUNT, GUESTS)
        self.assertEqual(result['coverage'], 'Full')
        self.assertEqual(result['pre_observation_sample_count'], 1)
        self.assertEqual(result['post_observation_sample_count'], 1)
        self.assertEqual(result['unknown_sample_count'], 0)

    def test_complete_regular_samples_can_be_full_without_timing_grade(self):
        rows = [sample(START + dt.timedelta(seconds=10 + 30 * i)) for i in range(360)]
        result = resource.summarize(jsonl(rows), obs_raw(), BOOT, POOL, MOUNT, GUESTS)
        self.assertEqual(result['coverage'], 'Full')
        self.assertEqual(result['internal_gap_count'], 0)
        self.assertEqual(result['host_floor_status'], 'Clear')
        self.assertEqual(result['host_oom_status'], 'None observed')

    def test_floor_and_oom_are_recomputed_from_raw_metrics(self):
        rows = [sample(START + dt.timedelta(seconds=10), host_available_mib=1024,
                       host_free_gib=20, pool_free_gib=30, host_floor_breached=False,
                       host_oom_kill_delta_since_sampling_start=1)]
        result = resource.summarize(jsonl(rows), obs_raw(), BOOT, POOL, MOUNT, GUESTS)
        self.assertEqual(result['host_floor_status'], 'Breached')
        self.assertEqual(result['host_floor_breaches'], {
            'host_available_mib': 1, 'host_free_gib': 1, 'pool_free_gib': 1})
        self.assertEqual(result['host_oom_status'], 'Observed')
        self.assertEqual(result['sampler_floor_flag_mismatches'], 1)
        self.assertEqual(result['host_floor_breached_samples'], 1)
        self.assertEqual(result['host_oom_breach_samples'], 1)
        self.assertEqual(result['coverage'], 'Partial')

    def test_positive_host_oom_delta_alone_sets_recomputed_breach(self):
        row = sample(START + dt.timedelta(seconds=10),
                     host_oom_kill_delta_since_sampling_start=1, host_floor_breached=True)
        result = resource.summarize(jsonl([row]), obs_raw(), BOOT, POOL, MOUNT, GUESTS)
        self.assertEqual(result['host_floor_status'], 'Breached')
        self.assertEqual(result['host_floor_breached_samples'], 1)
        self.assertEqual(result['host_oom_breach_samples'], 1)
        self.assertEqual(result['sampler_floor_flag_mismatches'], 0)
        self.assertEqual(result['host_oom_status'], 'Observed')

    def test_unknown_samples_and_wrong_pool_identity_remain_partial(self):
        rows = [sample(START + dt.timedelta(seconds=10), mount=[{
            'uuid': 'different-fs', 'fstype': 'xfs', 'target': MOUNT}]),
            {'kind': 'error', 'observed_utc': START.isoformat()}]
        result = resource.summarize(jsonl(rows), obs_raw(), BOOT, POOL, MOUNT, GUESTS)
        self.assertEqual(result['coverage'], 'Partial')
        self.assertEqual(result['pool_identity_unknown_samples'], 1)
        self.assertGreaterEqual(result['unknown_sample_count'], 2)

    def test_bundle_recomputes_and_rejects_changed_samples_or_launch(self):
        samples = jsonl([sample(START + dt.timedelta(seconds=5410))])
        observation = obs_raw()
        launch = launch_raw()
        bundle = resource.make_bundle(samples, launch, observation, SOURCE, BOOT, POOL, MOUNT,
            'samples.jsonl', 'launch.json', GUESTS)
        summary = json.dumps(bundle, sort_keys=True).encode()
        verified = resource.verify_bundle(summary, samples, launch, observation, BOOT,
            POOL, MOUNT, GUESTS)
        self.assertEqual(verified['coverage'], 'Partial')
        self.assertEqual(verified['sampler_reported_gap_seconds'], 5409.372585)
        changed = samples + jsonl([sample(START + dt.timedelta(seconds=40))])
        with self.assertRaisesRegex(ValueError, 'immutable sample'):
            resource.verify_bundle(summary, changed, launch, observation, BOOT, POOL, MOUNT, GUESTS)
        wrong_launch = json.dumps(dict(json.loads(launch_raw()), source_sha256='b' * 64)).encode()
        with self.assertRaisesRegex(ValueError, 'immutable sample, launch'):
            resource.verify_bundle(summary, samples, wrong_launch, observation, BOOT, POOL, MOUNT, GUESTS)
        with self.assertRaisesRegex(ValueError, 'predate the actual sampler launch'):
            resource.make_bundle(jsonl([sample(START + dt.timedelta(seconds=10))]), launch,
                observation, SOURCE, BOOT, POOL, MOUNT, 'backfilled.jsonl', 'launch.json', GUESTS)

    def test_actual_launch_string_ticks_and_pre_observation_start(self):
        observation = obs_raw()
        sampler_start = START - dt.timedelta(seconds=60)
        launch = json.dumps({'source_sha256': SOURCE, 'pid': 6490, 'proc_start_ticks': '649344',
            'started_utc': sampler_start.isoformat(), 'original_io_started_utc': START.isoformat(),
            'continuous_resource_sampling_gap_seconds': 0}).encode()
        rows = [sample(START + dt.timedelta(seconds=10))]
        bundle = resource.make_bundle(jsonl(rows), launch, observation, SOURCE, BOOT, POOL, MOUNT,
            'samples.jsonl', 'launch.json', GUESTS)
        self.assertEqual(bundle['sampler_proc_start_ticks'], '649344')
        self.assertEqual(bundle['sampler_reported_gap_seconds'], 0)
        bad = json.dumps(dict(json.loads(launch), proc_start_ticks='0649344')).encode()
        with self.assertRaisesRegex(ValueError, 'process start ticks'):
            resource.make_bundle(jsonl(rows), bad, observation, SOURCE, BOOT, POOL, MOUNT,
                'samples.jsonl', 'launch.json', GUESTS)

    def test_resource_cli_refuses_non_natural_or_mismatched_finish(self):
        rows = jsonl([sample(START + dt.timedelta(seconds=10))])
        for changes in ({'natural_completion': False}, {'run_id': 'other-run'}):
            events = [json.loads(line) for line in obs_raw().splitlines()]
            events[-1].update(changes)
            malformed = ('\n'.join(json.dumps(row) for row in events) + '\n').encode()
            with self.assertRaisesRegex(ValueError, 'naturally completed'):
                resource.summarize(rows, malformed, BOOT, POOL, MOUNT, GUESTS)


if __name__ == '__main__':
    unittest.main()
