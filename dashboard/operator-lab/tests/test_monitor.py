import copy
import base64
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = next(
    (candidate for ancestor in (ROOT, *ROOT.parents)
     for candidate in (ancestor, ancestor / "repos/transition-readiness")
     if (candidate / '.github/scripts/run_offline_unittest.py').is_file()
     and (candidate / 'lab').is_dir()),
    ROOT.parents[1],
)
FIXTURE_ROOT = ROOT / 'tests/fixtures'
spec = importlib.util.spec_from_file_location('monitor', ROOT / 'monitor.py')
monitor = importlib.util.module_from_spec(spec)
spec.loader.exec_module(monitor)


def _fixture_bytes(name):
    return (FIXTURE_ROOT / name).read_text()


def _load_fixture(name):
    return json.loads(_fixture_bytes(name))


def _write_fixture(root, relative, name):
    target = root / relative
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(_fixture_bytes(name))
    return target


class RecordTests(unittest.TestCase):
    def _write_private(self, path, value):
        path.write_text(json.dumps(value))
        path.chmod(0o600)

    def _new_protocol(self, run, duration=10800):
        protocol = {
            'schema_version': 1, 'run': run,
            'remote_root': '/home/ec2-user/' + run,
            'storage_root': '/var/lib/libvirt/images/' + run,
            'duration_seconds': duration, 'interval_seconds': 1, 'timeout_seconds': 5,
            'max_in_flight': 6, 'baseline_seconds': 600,
            'node_admission_reserve_seconds': 3600,
            'topology_pipeline_reserve_seconds': 2400,
            'topology_confirmation_reserve_seconds': 1900,
            'convergence_seconds': 1800, 'post_observation_reserve_seconds': 1200,
        }
        canonical = json.dumps(protocol, sort_keys=True, separators=(',', ':'),
                               ensure_ascii=False).encode()
        digest = hashlib.sha256(canonical).hexdigest()
        return protocol, digest

    def _write_source_only_run(self, directory, *, run='gitops-full-20261112-serial3h',
                               duration=10800, with_prepared=False):
        run_dir = Path(directory) / run
        run_dir.parent.mkdir(parents=True, exist_ok=True)
        run_dir.mkdir()
        protocol, digest = self._new_protocol(run, duration)
        self._write_private(run_dir / 'run-protocol.json', protocol)
        source_file = run_dir / 'frozen-source.py'
        source_bytes = b'# frozen fixture source\n'
        source_file.write_bytes(source_bytes)
        source_file.chmod(0o600)
        source_digest = hashlib.sha256(source_bytes).hexdigest()
        manifest = {'run': run, 'observation_protocol_sha256': digest, 'source_only': True,
                    'source_inputs': {'source/frozen-source.py': source_digest},
                    'files': {'frozen-source.py': source_digest}}
        self._write_private(run_dir / 'generated-source-manifest.json', manifest)
        plan = {'run': run,
                'fixture_model': 'Fresh OS installations on exact retained virtual hardware',
                'observation_protocol_sha256': digest}
        if with_prepared:
            self._write_private(run_dir / 'prepared-inputs.json', {
                'prepared': True, 'guest_definitions_changed': False,
                'addition_resources_created': False, 'plan': plan})
            self._write_private(run_dir / 'boot-sno.json', {
                'new_sno_running': True, 'domain_uuid_bound': True,
                'fresh_os_on_retained_hardware': True,
                'added_guest_definitions_unchanged': True, 'old_disks_untouched': True})
            self._write_private(run_dir / 'window.json', {
                'started_utc': '2026-11-12T15:00:00Z',
                'deadline_utc': '2026-11-12T23:00:00Z'})
        return run_dir, protocol, digest, plan

    def _write_new_http_attempt(self, run, protocol, digest, *, complete=False,
                                header_duration=None, future=False, short_raw=False,
                                process_digest=None, marker_digest=None):
        started = '2026-11-12T17:46:00.102004+00:00'
        duration = protocol['duration_seconds']
        end = monitor.dt.datetime.fromisoformat(started) + monitor.dt.timedelta(seconds=duration)
        end_text = end.isoformat()
        marker_at = '2026-11-12T18:00:00Z'
        baseline = {'accepted': True, 'complete': True, 'window_seconds': 600,
                    'expected_slots': 600, 'recorded_samples': 600, 'failed_samples': 0,
                    'missing_slots': 0, 'duplicate_slots': 0,
                    'observed_utc': '2026-11-12T17:56:00Z'}
        self._write_private(run / 'first-mutation.json', {
            'run': protocol['run'], 'first_mutation_utc': marker_at,
            'observation_protocol_sha256': marker_digest or digest,
            'prior_observation_interrupted': False, 'gates': {'baseline': baseline}})
        proof = {'observation_protocol_sha256': process_digest or digest,
                 'started_utc': started, 'duration_seconds': duration,
                 'model': 'fixed-cadence-bounded', 'max_in_flight': 6,
                 'url': 'https://example.invalid/health', 'expected_sha256': 'a' * 64}
        self._write_private(run / 'http-start-receipt.json', {
            'exit': 0, 'observed_utc': '2026-11-12T17:46:02Z',
            'stdout': json.dumps({'http_process': proof}), 'stderr': ''})
        self._write_private(run / 'pre-topology-cutoff-state.json', {
            'observed_utc': '2026-11-12T18:00:30Z', 'node2_state': 'shut off',
            'retained_node2_xml_unchanged': True,
            'new_node2_paths_exist': {'disk_path': False, 'nvram_path': False,
                                      'media_path': False, 'serial_log': False},
            'node2_boot_intent_absent': True, 'topology_confirmation_absent': True})
        outcome_at = end + monitor.dt.timedelta(seconds=2)
        outcome_at = outcome_at.isoformat() if complete else '2026-11-12T18:01:00Z'
        outcome = {'run': protocol['run'], 'observed_utc': outcome_at,
                   'first_mutation_utc': marker_at, 'status': 'Incomplete',
                   'stage': 'Before topology confirmation', 'reason': 'private reason',
                   'third_node_boot_attempted': False, 'topology_confirmation_invoked': False,
                   'no_case_clock_reset': True, 'topology_repairs_applied': False,
                   'state_receipt': 'pre-topology-cutoff-state.json',
                   'http_observation_complete': complete}
        if complete:
            outcome['original_http_end_utc'] = end_text
            outcome['http_completion_receipt'] = 'http-natural-completion.json'
        self._write_private(run / 'attempt-outcome.json', outcome)
        if not complete:
            return
        finished = end + monitor.dt.timedelta(milliseconds=100)
        if future:
            finished = monitor.dt.datetime.now(monitor.dt.timezone.utc) + monitor.dt.timedelta(seconds=60)
        summary = {'type': 'summary', 'model': 'fixed-cadence-bounded',
                   'observation_complete': True, 'interrupted': False,
                   'considered_slots': duration,
                   'finished_utc': finished.isoformat()}
        header = {'type': 'start', 'model': 'fixed-cadence-bounded',
                  'started_utc': started, 'duration_seconds': header_duration or duration,
                  'interval_seconds': 1, 'timeout_seconds': 5, 'max_in_flight': 6,
                  'url': proof['url'], 'expected_body_sha256': proof['expected_sha256']}
        lines = [json.dumps(header)]
        if not short_raw:
            lines.extend(json.dumps({'type': 'sample', 'scheduled_slot': index})
                         for index in range(duration))
        lines.append(json.dumps(summary))
        raw = ('\n'.join(lines) + '\n').encode()
        (run / 'http-continuous.jsonl').write_bytes(raw)
        (run / 'http-continuous.jsonl').chmod(0o600)
        completion = {'observed_utc': (finished + monitor.dt.timedelta(milliseconds=100)).isoformat(),
                      'summary': summary, 'sha256': hashlib.sha256(raw).hexdigest()}
        self._write_private(run / 'http-natural-completion.json', completion)

    def _write_typed_recovery(self, run, protocol, digest):
        """Synthetic exact existing-worker recovery; never contacts the worker."""
        project = run.parents[2]
        verifier = (REPO_ROOT / 'lab/http_start_evidence.py').read_bytes()
        verifier_path = project / 'repos/transition-readiness/lab/http_start_evidence.py'
        verifier_path.parent.mkdir(parents=True, exist_ok=True)
        verifier_path.write_bytes(verifier)
        snapshot = run / 'source-revisions/before-http-recovery-support'
        snapshot.mkdir(parents=True)
        started = '2026-11-12T17:46:00.102004+00:00'
        fixture = {'url': 'https://example.invalid/health', 'expected_body_sha256': 'a' * 64}
        self._write_private(run / 'fixture-ready.json', fixture)
        self._write_private(snapshot / 'fixture-ready.json', fixture)
        self._write_private(run / 'window.json', {
            'started_utc': '2026-11-12T15:00:00Z', 'deadline_utc': '2026-11-12T23:00:00Z',
            'parking_start_utc': '2026-11-12T22:00:00Z'})
        self._write_private(snapshot / 'window.json', json.loads((run / 'window.json').read_text()))
        launch = {'exit': 1, 'observed_utc': '2026-11-12T17:46:02Z',
                  'stdout': json.dumps({'http_tls_body_preflight': {
                      'ok': True, 'http_status': 200, 'body_sha256': 'a' * 64,
                      'finished_utc': '2026-11-12T17:45:59Z'}}),
                  'stderr': "ModuleNotFoundError: No module named 'protocol_binding'\n"}
        self._write_private(run / 'http-start-receipt.json', launch)
        self._write_private(run / 'source-revisions/http-start-proof-failure.json', launch)
        (snapshot / 'start-http.py').write_bytes(b'# frozen launch source\n')
        (snapshot / 'start-http.py').chmod(0o600)
        launch_sha = hashlib.sha256((snapshot / 'start-http.py').read_bytes()).hexdigest()
        self._write_private(snapshot / 'generated-source-manifest.json', {
            'run': run.name, 'observation_protocol_sha256': digest,
            'files': {'start-http.py': launch_sha}})
        proof = {'pid': 4242, 'proc_start_ticks': '123456',
                 'observation_protocol_sha256': digest, 'started_utc': started,
                 'proof_observed_utc': '2026-11-12T17:46:02Z',
                 'duration_seconds': protocol['duration_seconds'],
                 'model': 'fixed-cadence-bounded', 'max_in_flight': 6,
                 'url': fixture['url'], 'expected_sha256': fixture['expected_body_sha256'],
                 'probe_script_sha256': 'b' * 64, 'proc_cmdline_sha256': 'c' * 64}
        self._write_private(run / 'http-process.json', proof)
        header = {'type': 'start', 'model': 'fixed-cadence-bounded', 'started_utc': started,
                  'duration_seconds': protocol['duration_seconds'], 'interval_seconds': 1,
                  'timeout_seconds': 5, 'max_in_flight': 6, 'url': fixture['url'],
                  'expected_body_sha256': fixture['expected_body_sha256'],
                  'expected_status': 200}
        header_raw = json.dumps(header, separators=(',', ':')).encode()
        observed = {'live_process_verified': True, 'other_guests_off': True,
                    'worker_restarted': False, 'clock_reset': False, 'proof': proof,
                    'raw_header_base64': base64.b64encode(header_raw).decode(),
                    'raw_header_sha256': hashlib.sha256(header_raw).hexdigest(),
                    'process_started_unix_seconds': monitor._utc(started, 'start').timestamp(),
                    'verified_utc': '2026-11-12T17:46:04Z'}
        self._write_private(run / 'http-start-existing-worker-verification.json', {
            'exit': 0, 'output': observed})
        verifier_rel = 'source-revisions/http-start-existing-worker-verifier.py'
        verifier_copy = run / verifier_rel
        verifier_copy.parent.mkdir(parents=True, exist_ok=True)
        verifier_copy.write_bytes(verifier)
        verifier_copy.chmod(0o600)
        transport_name = 'transport-logs/ssh-existing-worker.json'
        transport_path = run / transport_name
        transport_path.parent.mkdir()
        transport = {'returncode': 0, 'stdout_tail': json.dumps(observed),
                     'command_sha256': 'd' * 64}
        self._write_private(transport_path, transport)
        acceptance = {
            'schema': 'http-start-recovery-v1', 'run': run.name,
            'original_launcher_exit': 1, 'ownership_verification_exit': 0,
            'declaration_sha256': digest,
            'proof_sha256': hashlib.sha256(json.dumps(proof, sort_keys=True,
                                                        separators=(',', ':')).encode()).hexdigest(),
            'raw_header_sha256': hashlib.sha256(header_raw).hexdigest(),
            'accepted_utc': '2026-11-12T17:46:05Z',
            'verification_transport_receipt': transport_name,
            'verification_transport_sha256': hashlib.sha256(transport_path.read_bytes()).hexdigest(),
            'verification_command_sha256': transport['command_sha256'],
        }
        hashes = {
            'original_receipt_sha256': run / 'http-start-receipt.json',
            'original_manifest_sha256': snapshot / 'generated-source-manifest.json',
            'launch_source_sha256': snapshot / 'start-http.py',
            'fixture_snapshot_sha256': snapshot / 'fixture-ready.json',
            'window_sha256': run / 'window.json',
            'verification_receipt_sha256': run / 'http-start-existing-worker-verification.json',
            'verifier_source_sha256': verifier_copy,
        }
        for field, path in hashes.items():
            acceptance[field] = hashlib.sha256(path.read_bytes()).hexdigest()
        self._write_private(run / 'http-start-recovery-acceptance.json', acceptance)
        return proof, acceptance

    def _active_run(self, directory):
        run = Path(directory) / 'gitops-full-20261112'
        run.mkdir()
        (run / 'prepared-inputs.json').write_text(json.dumps({
            'prepared': True, 'guest_definitions_changed': False, 'addition_resources_created': False,
            'plan': {'run': 'gitops-full-20261112',
                     'fixture_model': 'Fresh OS installations on exact retained virtual hardware'},
        }))
        (run / 'boot-sno.json').write_text(json.dumps({
            'new_sno_running': True, 'domain_uuid_bound': True, 'fresh_os_on_retained_hardware': True,
            'added_guest_definitions_unchanged': True, 'old_disks_untouched': True,
        }))
        (run / 'window.json').write_text(json.dumps({
            'started_utc': '2026-11-12T15:00:00Z', 'deadline_utc': '2026-11-12T19:00:00Z',
        }))
        return run

    def _write_incomplete_attempt(self, run, *, outcome_changes=None, state_changes=None):
        baseline = {'accepted': True, 'complete': True, 'window_seconds': 600,
                    'expected_slots': 600, 'recorded_samples': 600, 'failed_samples': 0,
                    'missing_slots': 0, 'duplicate_slots': 0,
                    'observed_utc': '2026-11-12T15:55:00Z'}
        marker = {'run': 'gitops-full-20261112', 'first_mutation_utc': '2026-11-12T15:59:00Z',
                  'prior_observation_interrupted': False, 'gates': {'baseline': baseline}}
        (run / 'first-mutation.json').write_text(json.dumps(marker))
        state = {'observed_utc': '2026-11-12T15:59:30Z', 'node2_state': 'shut off',
                 'retained_node2_xml_unchanged': True,
                 'new_node2_paths_exist': {'disk_path': False, 'nvram_path': False,
                                            'media_path': False, 'serial_log': False},
                 'node2_boot_intent_absent': True, 'topology_confirmation_absent': True}
        state.update(state_changes or {})
        (run / 'pre-topology-cutoff-state.json').write_text(json.dumps(state))
        outcome = {'run': 'gitops-full-20261112', 'observed_utc': '2026-11-12T15:59:40Z',
                   'first_mutation_utc': marker['first_mutation_utc'], 'status': 'Incomplete',
                   'stage': 'Before topology confirmation', 'reason': 'private raw reason',
                   'http_observation_complete': False, 'third_node_boot_attempted': False,
                   'topology_confirmation_invoked': False, 'no_case_clock_reset': True,
                   'topology_repairs_applied': False,
                   'state_receipt': 'pre-topology-cutoff-state.json',
                   'private_id': 'do-not-export'}
        outcome.update(outcome_changes or {})
        (run / 'attempt-outcome.json').write_text(json.dumps(outcome))
        return marker

    def test_aws_failure_retains_observation_time_and_project_results(self):
        base = {'host': {'state': 'stopped', 'observed_at': '2026-11-05T14:37:00Z'},
                'project': {'observed_at': '2026-11-05T14:33:00Z'}, 'http': {'successful_samples': 600}}
        with patch.object(monitor, 'aws', side_effect=RuntimeError('offline')):
            result = monitor.refresh_host(base)
        self.assertEqual(result['host']['observed_at'], base['host']['observed_at'])
        self.assertTrue(result['host']['error'])
        self.assertEqual(result['project'], base['project'])
        self.assertEqual(result['http'], base['http'])
        self.assertNotIn('error', base['host'])

    def test_successful_host_check_does_not_redate_qualification(self):
        base = {'host': {'state': 'running', 'observed_at': 'old', 'error': True},
                'project': {'observed_at': '2026-11-05T14:33:00Z'}}
        responses = [{'Stacks': [{'Outputs': [{'OutputKey': 'InstanceId', 'OutputValue': 'test'}]}]},
                     {'Reservations': [{'Instances': [{'State': {'Name': 'stopped'}}]}]}]
        with patch.object(monitor, 'aws', side_effect=responses), patch.object(monitor, 'now', return_value='new'):
            result = monitor.refresh_host(base)
        self.assertEqual(result['host']['observed_at'], 'new')
        self.assertEqual(result['project'], base['project'])
        self.assertNotIn('error', result['host'])
        self.assertIn('do not apply', result['host']['checks'])

    def test_host_storage_failure_keeps_successful_host_observation_and_prior_storage_dates(self):
        base = {'host': {'state': 'stopped', 'observed_at': 'old-host', 'root_storage_gib': 400,
                         'additional_storage_gib': 200, 'storage_observed_at': 'old-storage'}}
        responses = [
            {'Stacks': [{'Outputs': [{'OutputKey': 'InstanceId', 'OutputValue': 'test'}]}]},
            {'Reservations': [{'Instances': [{
                'State': {'Name': 'running'}, 'RootDeviceName': '/dev/sda1',
                'BlockDeviceMappings': [
                    {'DeviceName': '/dev/sda1', 'Ebs': {'VolumeId': 'vol-root'}},
                    {'DeviceName': '/dev/sdf', 'Ebs': {'VolumeId': 'vol-data'}},
                ],
            }]}]},
        ]
        with patch.object(monitor, 'aws', side_effect=[*responses, RuntimeError('storage unavailable')]), \
                patch.object(monitor, 'now', side_effect=['new-host', 'not-called']):
            result = monitor.refresh_host(base)
        self.assertEqual(result['host']['state'], 'running')
        self.assertEqual(result['host']['observed_at'], 'new-host')
        self.assertTrue(result['host']['storage_error'])
        self.assertEqual(result['host']['root_storage_gib'], 400)
        self.assertEqual(result['host']['additional_storage_gib'], 200)
        self.assertEqual(result['host']['storage_observed_at'], 'old-storage')
        self.assertNotIn('error', result['host'])

    def test_host_refresh_allowlists_attached_storage_sizes_and_encryption(self):
        base = {'host': {'state': 'unknown', 'observed_at': 'old'}}
        responses = [
            {'Stacks': [{'Outputs': [{'OutputKey': 'InstanceId', 'OutputValue': 'test'}]}]},
            {'Reservations': [{'Instances': [{
                'State': {'Name': 'running'}, 'RootDeviceName': '/dev/sda1',
                'BlockDeviceMappings': [
                    {'DeviceName': '/dev/sda1', 'Ebs': {'VolumeId': 'vol-root'}},
                    {'DeviceName': '/dev/sdf', 'Ebs': {'VolumeId': 'vol-data'}},
                ],
            }]}]},
            {'Volumes': [
                {'VolumeId': 'vol-root', 'Size': 400, 'Encrypted': True, 'Tags': [{'Key': 'secret', 'Value': 'omit'}]},
                {'VolumeId': 'vol-data', 'Size': 200, 'Encrypted': True, 'Tags': [{'Key': 'secret', 'Value': 'omit'}]},
            ]},
        ]
        with patch.object(monitor, 'aws', side_effect=responses) as aws, patch.object(monitor, 'now', side_effect=['host-time', 'storage-time']):
            result = monitor.refresh_host(base)
        self.assertEqual(result['host']['root_storage_gib'], 400)
        self.assertEqual(result['host']['additional_storage_gib'], 200)
        self.assertTrue(result['host']['root_storage_encrypted'])
        self.assertTrue(result['host']['additional_storage_encrypted'])
        self.assertEqual(result['host']['storage_observed_at'], 'storage-time')
        self.assertNotIn('secret', json.dumps(result))
        self.assertEqual(aws.call_args.args[2:], ('--volume-ids', 'vol-root', 'vol-data'))

    def test_active_attempt_reports_only_recent_install_or_terminal_success(self):
        now = monitor.dt.datetime.fromisoformat('2026-11-12T16:00:00+00:00')
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory) / 'gitops-full-20261112'
            run.mkdir()
            (run / 'prepared-inputs.json').write_text(json.dumps({
                'prepared': True, 'guest_definitions_changed': False, 'addition_resources_created': False,
                'plan': {'run': 'gitops-full-20261112',
                         'fixture_model': 'Fresh OS installations on exact retained virtual hardware'},
                'ignored_private_field': 'secret material',
            }))
            (run / 'boot-sno.json').write_text(json.dumps({
                'new_sno_running': True, 'domain_uuid_bound': True, 'fresh_os_on_retained_hardware': True,
                'added_guest_definitions_unchanged': True, 'old_disks_untouched': True,
                'raw_log': 'must not escape',
            }))
            (run / 'window.json').write_text(json.dumps({
                'started_utc': '2026-11-12T15:00:00Z', 'deadline_utc': '2026-11-12T19:00:00Z',
            }))
            latest = {
                'observed_utc': '2026-11-12T15:59:00Z', 'same_process': True,
                'process_state': 'S', 'domain_state': 'running',
                'serial_tail': 'must not escape', 'api_readyz': {'status': 503},
            }
            (run / 'latest-install.json').write_text(json.dumps(latest))
            active = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(active['stage'], 'Fresh SNO installing')
            self.assertEqual(active['observed_at'], latest['observed_utc'])
            self.assertEqual(active['deadline_at'], '2026-11-12T19:00:00Z')
            self.assertTrue(active['added_node_provisioning_not_started'])
            self.assertNotIn('must not escape', json.dumps(active))
            self.assertNotIn('secret material', json.dumps(active))

            latest.update(observed_utc='2026-11-12T15:30:00Z', process_state='Z',
                          result={'exit': 0, 'finished_utc': '2026-11-12T15:30:00Z'})
            (run / 'latest-install.json').write_text(json.dumps(latest))
            terminal = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(terminal['stage'], 'SNO installed; qualification pending')
            self.assertEqual(terminal['observed_at'], '2026-11-12T15:30:00Z')
            self.assertEqual(terminal['scope'], 'Current attempt stage only; no full-case qualification claim.')

    def test_active_attempt_unknown_for_stale_or_unverified_installer_state(self):
        now = monitor.dt.datetime.fromisoformat('2026-11-12T16:00:00+00:00')
        with tempfile.TemporaryDirectory() as directory:
            run = Path(directory) / 'gitops-full-20261112'
            run.mkdir()
            (run / 'prepared-inputs.json').write_text(json.dumps({
                'prepared': True, 'guest_definitions_changed': False, 'addition_resources_created': False,
                'plan': {'run': 'gitops-full-20261112',
                         'fixture_model': 'Fresh OS installations on exact retained virtual hardware'},
            }))
            (run / 'boot-sno.json').write_text(json.dumps({
                'new_sno_running': True, 'domain_uuid_bound': True, 'fresh_os_on_retained_hardware': True,
                'added_guest_definitions_unchanged': True, 'old_disks_untouched': True,
            }))
            (run / 'window.json').write_text(json.dumps({
                'started_utc': '2026-11-12T15:00:00Z', 'deadline_utc': '2026-11-12T19:00:00Z',
            }))
            latest = {'observed_utc': '2026-11-12T15:56:59Z', 'same_process': True,
                      'process_state': 'S', 'domain_state': 'running'}
            path = run / 'latest-install.json'
            path.write_text(json.dumps(latest))
            stale = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(stale['stage'], 'Unknown · verification needed')
            self.assertIsNone(stale['added_node_provisioning_not_started'])

            latest.update(observed_utc='2026-11-12T15:59:30Z', same_process=False)
            path.write_text(json.dumps(latest))
            unverified = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(unverified['stage'], 'Unknown · verification needed')
            self.assertEqual(unverified['observed_at'], latest['observed_utc'])

    def test_active_attempt_reports_single_node_qualification_from_exact_dated_receipts(self):
        now = monitor.dt.datetime.fromisoformat('2026-11-12T16:00:00+00:00')
        with tempfile.TemporaryDirectory() as directory:
            run = self._active_run(directory)
            receipts = {
                'fresh-sno-ready.json': {'status': 'Passed', 'nodes': 1, 'etcd_voters': 1,
                                         'observed_utc': '2026-11-12T15:50:00Z'},
                'latest-platform-qualification.json': {'snapshot_prerequisites_pass': True,
                    'failures': [], 'expected_nodes': 1, 'observed_utc': '2026-11-12T15:55:00Z'},
                'latest-etcd-health.json': {'status': 'Passed', 'members': 1, 'voters': 1,
                    'learners': 0, 'healthy_endpoints': 1, 'observed_utc': '2026-11-12T15:56:00Z'},
            }
            for name, value in receipts.items():
                (run / name).write_text(json.dumps(value))
            result = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(result['stage'], 'Fresh SNO qualified; GitOps baseline pending')
            self.assertEqual(result['observed_at'], '2026-11-12T15:56:00+00:00')
            self.assertTrue(result['added_node_provisioning_not_started'])
            self.assertNotIn('member_names', json.dumps(result))

            receipts['latest-etcd-health.json']['healthy_endpoints'] = 2
            (run / 'latest-etcd-health.json').write_text(json.dumps(receipts['latest-etcd-health.json']))
            invalid = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(invalid['stage'], 'Unknown · verification needed')
            self.assertIsNone(invalid['added_node_provisioning_not_started'])

            receipts['latest-etcd-health.json']['healthy_endpoints'] = 1
            receipts['latest-platform-qualification.json']['observed_utc'] = '2026-11-12T16:00:01Z'
            (run / 'latest-etcd-health.json').write_text(json.dumps(receipts['latest-etcd-health.json']))
            (run / 'latest-platform-qualification.json').write_text(json.dumps(receipts['latest-platform-qualification.json']))
            future = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(future['stage'], 'Unknown · verification needed')

    def test_active_attempt_reports_baseline_only_with_current_pinned_nonha_fixture(self):
        now = monitor.dt.datetime.fromisoformat('2026-11-12T16:00:00+00:00')
        with tempfile.TemporaryDirectory() as directory:
            run = self._active_run(directory)
            (run / 'fresh-sno-ready.json').write_text(json.dumps({
                'status': 'Passed', 'nodes': 1, 'etcd_voters': 1,
                'observed_utc': '2026-11-12T15:50:00Z',
            }))
            (run / 'latest-platform-qualification.json').write_text(json.dumps({
                'snapshot_prerequisites_pass': True, 'failures': [], 'expected_nodes': 1,
                'observed_utc': '2026-11-12T15:55:00Z',
            }))
            (run / 'latest-etcd-health.json').write_text(json.dumps({
                'status': 'Passed', 'members': 1, 'voters': 1, 'learners': 0,
                'healthy_endpoints': 1, 'observed_utc': '2026-11-12T15:56:00Z',
            }))
            (run / 'baseline-http-first600.json').write_text(json.dumps({
                'accepted': True, 'complete': True, 'window_seconds': 600,
                'expected_slots': 600, 'recorded_samples': 600, 'failed_samples': 0,
                'missing_slots': 0, 'duplicate_slots': 0, 'observed_utc': '2026-11-12T15:58:00Z',
                'raw_samples': [{'must_not_escape': 'private'}],
            }))
            fixture = {'ready': True, 'ha_enabled': False,
                       'application_revision': '96585cb6460c3f85142197a808fe51c577525e97',
                       'expected_body_sha256': 'caca1e3d4ec63e9e388b25784ad9af21e7ce341bbb0054b86f8b7cb3daf1d34c',
                       'observed_utc': '2026-11-12T15:58:30Z', 'url': 'private-url'}
            (run / 'current-fixture-ready.json').write_text(json.dumps(fixture))
            accepted = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(accepted['stage'], 'First baseline accepted; additions pending')
            self.assertEqual(accepted['observed_at'], '2026-11-12T15:58:30+00:00')
            self.assertTrue(accepted['added_node_provisioning_not_started'])
            self.assertNotIn('private-url', json.dumps(accepted))
            self.assertNotIn('must_not_escape', json.dumps(accepted))

            fixture['observed_utc'] = '2026-11-12T16:00:01Z'
            (run / 'current-fixture-ready.json').write_text(json.dumps(fixture))
            future_fixture = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(future_fixture['stage'], 'Unknown · verification needed')
            fixture['observed_utc'] = '2026-11-12T15:58:30Z'
            fixture['ha_enabled'] = True
            (run / 'current-fixture-ready.json').write_text(json.dumps(fixture))
            ha = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(ha['stage'], 'Fresh SNO qualified; GitOps baseline pending')
            self.assertTrue(ha['added_node_provisioning_not_started'])

    def test_first_mutation_marker_precedes_baseline_and_malformed_marker_is_unknown(self):
        now = monitor.dt.datetime.fromisoformat('2026-11-12T16:00:00+00:00')
        with tempfile.TemporaryDirectory() as directory:
            run = self._active_run(directory)
            baseline = {'accepted': True, 'complete': True, 'window_seconds': 600,
                        'expected_slots': 600, 'recorded_samples': 600, 'failed_samples': 0,
                        'missing_slots': 0, 'duplicate_slots': 0,
                        'observed_utc': '2026-11-12T15:55:00Z'}
            (run / 'baseline-http-first600.json').write_text(json.dumps(baseline))
            (run / 'current-fixture-ready.json').write_text(json.dumps({
                'ready': True, 'ha_enabled': False,
                'application_revision': '96585cb6460c3f85142197a808fe51c577525e97',
                'expected_body_sha256': 'caca1e3d4ec63e9e388b25784ad9af21e7ce341bbb0054b86f8b7cb3daf1d34c',
                'observed_utc': '2026-11-12T15:54:00Z',
            }))
            (run / 'first-mutation.json').write_text(json.dumps({
                'run': 'gitops-full-20261112', 'first_mutation_utc': '2026-11-12T15:59:00Z',
                'prior_observation_interrupted': False, 'gates': {'baseline': baseline},
                'private_process_data': 'must not escape',
            }))
            started = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(started['stage'], 'Node-addition phase started; qualification pending')
            self.assertEqual(started['observed_at'], '2026-11-12T15:59:00+00:00')
            self.assertFalse(started['added_node_provisioning_not_started'])
            self.assertNotIn('private_process_data', json.dumps(started))

            marker = json.loads((run / 'first-mutation.json').read_text())
            marker['run'] = 'other-run'
            (run / 'first-mutation.json').write_text(json.dumps(marker))
            malformed = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(malformed['stage'], 'Unknown · verification needed')
            self.assertIsNone(malformed['added_node_provisioning_not_started'])

            (run / 'first-mutation.json').write_text('{broken')
            broken = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(broken['stage'], 'Unknown · verification needed')
            self.assertIsNone(broken['added_node_provisioning_not_started'])

    def test_valid_incomplete_attempt_receipt_precedes_lower_phases_without_raw_fields(self):
        now = monitor.dt.datetime.fromisoformat('2026-11-12T16:00:00+00:00')
        with tempfile.TemporaryDirectory() as directory:
            run = self._active_run(directory)
            self._write_incomplete_attempt(run)
            result = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(result['stage'],
                             'Attempt incomplete before topology confirmation; observation pending')
            self.assertEqual(result['observed_at'], '2026-11-12T15:59:40+00:00')
            self.assertFalse(result['added_node_provisioning_not_started'])
            self.assertNotIn('private raw reason', json.dumps(result))
            self.assertNotIn('do-not-export', json.dumps(result))

    def test_observation_complete_requires_matching_natural_end_receipt_and_original_window(self):
        now = monitor.dt.datetime.fromisoformat('2026-11-12T20:00:00+00:00')
        with tempfile.TemporaryDirectory() as directory:
            run = self._active_run(directory)
            self._write_incomplete_attempt(run, outcome_changes={
                'observed_utc': '2026-11-12T19:46:01Z',
                'original_http_end_utc': '2026-11-12T19:46:00.102004+00:00',
                'http_observation_complete': True,
                'http_completion_receipt': 'http-natural-completion.json',
            })
            start_receipt = {'exit': 0, 'stdout': json.dumps({'http_process': {
                'started_utc': '2026-11-12T17:46:00.102004+00:00',
                'duration_seconds': 7200, 'model': 'fixed-cadence-bounded'}})}
            (run / 'http-start-receipt.json').write_text(json.dumps(start_receipt))
            summary = {'type': 'summary', 'model': 'fixed-cadence-bounded',
                       'observation_complete': True, 'interrupted': False,
                       'considered_slots': 7200,
                       'finished_utc': '2026-11-12T19:46:00.102004+00:00'}
            completion = {'observed_utc': '2026-11-12T19:46:00.5Z', 'summary': summary}
            (run / 'http-natural-completion.json').write_text(json.dumps(completion))
            raw = (json.dumps({'type': 'start'}) + '\n' + json.dumps(summary) + '\n').encode()
            (run / 'http-continuous.jsonl').write_bytes(raw)
            completion['sha256'] = hashlib.sha256(raw).hexdigest()
            (run / 'http-natural-completion.json').write_text(json.dumps(completion))

            result = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(result['stage'],
                             'Attempt incomplete before topology confirmation; original observation complete')
            self.assertEqual(result['observed_at'], '2026-11-12T19:46:01+00:00')
            self.assertNotIn('summary', json.dumps(result))
            self.assertNotIn('sha256', json.dumps(result))

    def test_observation_complete_boolean_alone_does_not_advance_attempt_stage(self):
        now = monitor.dt.datetime.fromisoformat('2026-11-12T20:00:00+00:00')
        with tempfile.TemporaryDirectory() as directory:
            run = self._active_run(directory)
            self._write_incomplete_attempt(run, outcome_changes={
                'observed_utc': '2026-11-12T19:46:01Z',
                'http_observation_complete': True,
            })
            result = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(result['stage'], 'Node-addition phase started; qualification pending')

    def test_source_only_serial_run_stays_unknown_until_prepared_and_boot_bound(self):
        now = monitor.dt.datetime.fromisoformat('2026-11-12T18:01:00+00:00')
        with tempfile.TemporaryDirectory() as directory:
            run, _, _, _ = self._write_source_only_run(directory, with_prepared=False)
            source_only = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(source_only['stage'], 'Unknown · verification needed')
            self.assertIsNone(source_only['added_node_provisioning_not_started'])
            self.assertFalse(source_only['case_stages']['project_baseline_complete'])
            self.assertIn('GITOPS-01: Pending, availability Not graded', source_only['scope'])

        with tempfile.TemporaryDirectory() as directory:
            run, _, _, _ = self._write_source_only_run(directory, with_prepared=True)
            prepared_no_install = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(prepared_no_install['stage'], 'Unknown · verification needed')
            self.assertIsNone(prepared_no_install['added_node_provisioning_not_started'])

    def test_valid_serial3h_marker_reports_phase_and_declared_http_completion(self):
        now = monitor.dt.datetime.fromisoformat('2026-11-12T21:00:00+00:00')
        with tempfile.TemporaryDirectory() as directory:
            run, protocol, digest, _ = self._write_source_only_run(
                Path(directory) / 'project/lab/private', with_prepared=True)
            self._write_new_http_attempt(run, protocol, digest, complete=False)
            pending = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(pending['run'], 'gitops-full-20261112-serial3h')
            self.assertEqual(pending['stage'], 'Attempt incomplete before topology confirmation; observation pending')
            self.assertNotIn('private reason', json.dumps(pending))

        with tempfile.TemporaryDirectory() as directory:
            run, protocol, digest, _ = self._write_source_only_run(
                Path(directory) / 'project/lab/private', with_prepared=True)
            self._write_new_http_attempt(run, protocol, digest, complete=True)
            complete = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(complete['stage'],
                             'Attempt incomplete before topology confirmation; original observation complete')
            self.assertEqual(complete['observed_at'], '2026-11-12T20:46:02.102004+00:00')
            self.assertNotIn('private reason', json.dumps(complete))

    def test_typed_http_recovery_is_bound_to_original_failed_receipt_and_typed_hashes(self):
        with tempfile.TemporaryDirectory() as directory:
            run, protocol, digest, _ = self._write_source_only_run(
                Path(directory) / 'project/lab/private', with_prepared=True)
            self._write_new_http_attempt(run, protocol, digest, complete=False)
            self._write_typed_recovery(run, protocol, digest)
            proof, provenance, _ = monitor._http_start_evidence(run, {
                'run': run.name, 'duration_seconds': 10800, 'protocol_sha256': digest})
            self.assertEqual(proof['pid'], 4242)
            self.assertEqual(provenance['mode'], 'verified-existing-worker')
            self.assertEqual(provenance['harness_interventions'][0]['worker_restarted'], False)
            self.assertEqual(json.loads((run / 'http-start-receipt.json').read_text())['exit'], 1)
            accepted = json.loads((run / 'http-start-recovery-acceptance.json').read_text())
            accepted['proof_sha256'] = '0' * 64
            self._write_private(run / 'http-start-recovery-acceptance.json', accepted)
            with self.assertRaises(ValueError):
                monitor._http_start_evidence(run, {
                    'run': run.name, 'duration_seconds': 10800, 'protocol_sha256': digest})

    def test_recovered_active_phase_requires_marker_provenance_and_original_budget(self):
        now = monitor.dt.datetime.fromisoformat('2026-11-12T18:02:00+00:00')
        with tempfile.TemporaryDirectory() as directory:
            run, protocol, digest, _ = self._write_source_only_run(
                Path(directory) / 'project/lab/private', with_prepared=True)
            self._write_new_http_attempt(run, protocol, digest, complete=False)
            proof, _ = self._write_typed_recovery(run, protocol, digest)
            _, provenance, _ = monitor._http_start_evidence(run, {
                'run': run.name, 'duration_seconds': 10800, 'protocol_sha256': digest})
            marker = json.loads((run / 'first-mutation.json').read_text())
            marker['gates']['baseline']['window_started_utc'] = proof['started_utc']
            marker['gates']['window'] = {'parking_start_utc': '2026-11-12T22:00:00+00:00'}
            marker['gates']['http_start_evidence'] = provenance
            start = monitor._utc(proof['started_utc'], 'start')
            mutation = monitor._utc(marker['first_mutation_utc'], 'mutation')
            end = start + monitor.dt.timedelta(seconds=10800)
            marker['gates']['observation_budget'] = {
                'basis': 'original-declared-http-header',
                'original_http_started_utc': start.isoformat(),
                'observation_end_utc': end.isoformat(),
                'post_reserve_end_utc': (end + monitor.dt.timedelta(seconds=1200)).isoformat(),
                'parking_start_utc': '2026-11-12T22:00:00+00:00',
                'first_node_health_cutoff_utc': (end - monitor.dt.timedelta(seconds=3720)).isoformat(),
                'checked_utc': mutation.isoformat(),
                'legacy_duration_from_mutation_gate_would_refuse': False,
            }
            self._write_private(run / 'first-mutation.json', marker)
            active = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(active['stage'],
                             'Attempt incomplete before topology confirmation; observation pending')
            self.assertEqual(active['http_start_mode'], 'verified-existing-worker')
            self.assertEqual(active['observation_budget_basis'], 'original-declared-http-header')
            public = json.dumps(active)
            for private in ('4242', 'proof_sha256', 'http-start-recovery-acceptance.json'):
                self.assertNotIn(private, public)

            marker['gates']['http_start_evidence']['proof_sha256'] = '0' * 64
            self._write_private(run / 'first-mutation.json', marker)
            rejected = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(rejected['stage'], 'Unknown · verification needed')
            self.assertNotIn('http_start_mode', rejected)

    def test_generic_recovered_flag_never_overrides_failed_launcher(self):
        now = monitor.dt.datetime.fromisoformat('2026-11-12T18:02:00+00:00')
        with tempfile.TemporaryDirectory() as directory:
            run, protocol, digest, _ = self._write_source_only_run(directory, with_prepared=True)
            self._write_new_http_attempt(run, protocol, digest, complete=False)
            self._write_private(run / 'http-start-receipt.json', {
                'exit': 1, 'stderr': 'some unrelated error', 'recovered': True,
                'stdout': json.dumps({'http_process': {'duration_seconds': 10800}})})
            active = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(active['stage'], 'Unknown · verification needed')
            self.assertNotIn('recovered', json.dumps(active))

    def test_serial_run_rejects_manifest_plan_marker_and_process_hash_mismatches(self):
        now = monitor.dt.datetime.fromisoformat('2026-11-12T18:02:00+00:00')
        with tempfile.TemporaryDirectory() as directory:
            run, protocol, digest, _ = self._write_source_only_run(directory, with_prepared=True)
            manifest = json.loads((run / 'generated-source-manifest.json').read_text())
            manifest['observation_protocol_sha256'] = '0' * 64
            self._write_private(run / 'generated-source-manifest.json', manifest)
            self.assertEqual(monitor.active_attempt_record(run, now_at=now)['stage'],
                             'Unknown · verification needed')

        with tempfile.TemporaryDirectory() as directory:
            run, protocol, digest, plan = self._write_source_only_run(directory, with_prepared=True)
            plan['observation_protocol_sha256'] = '0' * 64
            self._write_private(run / 'prepared-inputs.json', {
                'prepared': True, 'guest_definitions_changed': False,
                'addition_resources_created': False, 'plan': plan})
            self.assertEqual(monitor.active_attempt_record(run, now_at=now)['stage'],
                             'Unknown · verification needed')

        for mismatch in ('marker', 'process'):
            with self.subTest(mismatch=mismatch), tempfile.TemporaryDirectory() as directory:
                run, protocol, digest, _ = self._write_source_only_run(directory, with_prepared=True)
                self._write_new_http_attempt(run, protocol, digest, complete=False,
                                             marker_digest=('0' * 64 if mismatch == 'marker' else None),
                                             process_digest=('0' * 64 if mismatch == 'process' else None))
                self.assertEqual(monitor.active_attempt_record(run, now_at=now)['stage'],
                                 'Unknown · verification needed')

    def test_historical_run_rejects_declared_10800_seconds(self):
        now = monitor.dt.datetime.fromisoformat('2026-11-12T18:02:00+00:00')
        with tempfile.TemporaryDirectory() as directory:
            run, _, _, _ = self._write_source_only_run(
                directory, run='gitops-full-20261112', duration=10800, with_prepared=True)
            self.assertEqual(monitor.active_attempt_record(run, now_at=now)['stage'],
                             'Unknown · verification needed')

    def test_serial_protocol_requires_exact_schema_secure_files_and_safe_manifest_paths(self):
        now = monitor.dt.datetime.fromisoformat('2026-11-12T18:02:00+00:00')
        with tempfile.TemporaryDirectory() as directory:
            run, protocol, digest, _ = self._write_source_only_run(directory, with_prepared=True)
            protocol['timeout_seconds'] = 5.0
            self._write_private(run / 'run-protocol.json', protocol)
            manifest = json.loads((run / 'generated-source-manifest.json').read_text())
            manifest['observation_protocol_sha256'] = hashlib.sha256(json.dumps(
                protocol, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()
            self._write_private(run / 'generated-source-manifest.json', manifest)
            self.assertEqual(monitor.active_attempt_record(run, now_at=now)['stage'],
                             'Unknown · verification needed')

        with tempfile.TemporaryDirectory() as directory:
            run, protocol, _, _ = self._write_source_only_run(directory, with_prepared=True)
            protocol['remote_root'] = '/home/ec2-user/other-run'
            self._write_private(run / 'run-protocol.json', protocol)
            manifest = json.loads((run / 'generated-source-manifest.json').read_text())
            manifest['observation_protocol_sha256'] = hashlib.sha256(json.dumps(
                protocol, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()).hexdigest()
            self._write_private(run / 'generated-source-manifest.json', manifest)
            self.assertEqual(monitor.active_attempt_record(run, now_at=now)['stage'],
                             'Unknown · verification needed')

        with tempfile.TemporaryDirectory() as directory:
            run, _, _, _ = self._write_source_only_run(directory, with_prepared=True)
            (run / 'run-protocol.json').chmod(0o644)
            self.assertEqual(monitor.active_attempt_record(run, now_at=now)['stage'],
                             'Unknown · verification needed')

        with tempfile.TemporaryDirectory() as directory:
            run, _, _, _ = self._write_source_only_run(directory, with_prepared=True)
            manifest = json.loads((run / 'generated-source-manifest.json').read_text())
            digest = next(iter(manifest['files'].values()))
            manifest['files'] = {'../escaped.py': digest}
            self._write_private(run / 'generated-source-manifest.json', manifest)
            self.assertEqual(monitor.active_attempt_record(run, now_at=now)['stage'],
                             'Unknown · verification needed')

    def test_serial_completion_rejects_float_header_short_raw_and_future_summary(self):
        now = monitor.dt.datetime.fromisoformat('2026-11-12T21:00:00+00:00')
        variants = ({'header_duration': 10800.0}, {'short_raw': True}, {'future': True})
        for changes in variants:
            with self.subTest(changes=changes), tempfile.TemporaryDirectory() as directory:
                run, protocol, digest, _ = self._write_source_only_run(directory, with_prepared=True)
                self._write_new_http_attempt(run, protocol, digest, complete=True, **changes)
                result = monitor.active_attempt_record(run, now_at=now)
                self.assertEqual(result['stage'], 'Node-addition phase started; qualification pending')
                self.assertNotIn('original observation complete', result['stage'])

    def test_incomplete_attempt_rejects_mismatched_bindings_and_falls_back(self):
        now = monitor.dt.datetime.fromisoformat('2026-11-12T16:00:00+00:00')
        for changes in ({'run': 'other-run'}, {'first_mutation_utc': '2026-11-12T15:58:00Z'},
                        {'state_receipt': 'other-state.json'}, {'topology_confirmation_invoked': True}):
            with self.subTest(changes=changes), tempfile.TemporaryDirectory() as directory:
                run = self._active_run(directory)
                self._write_incomplete_attempt(run, outcome_changes=changes)
                result = monitor.active_attempt_record(run, now_at=now)
                self.assertEqual(result['stage'], 'Node-addition phase started; qualification pending')
                self.assertEqual(result['observed_at'], '2026-11-12T15:59:00+00:00')

    def test_incomplete_attempt_rejects_any_failed_cutoff_state_binding(self):
        now = monitor.dt.datetime.fromisoformat('2026-11-12T16:00:00+00:00')
        bad_paths = {'disk_path': True, 'nvram_path': False, 'media_path': False, 'serial_log': False}
        cases = ({'node2_state': 'running'}, {'retained_node2_xml_unchanged': False},
                 {'new_node2_paths_exist': bad_paths}, {'node2_boot_intent_absent': False},
                 {'topology_confirmation_absent': False})
        for changes in cases:
            with self.subTest(changes=changes), tempfile.TemporaryDirectory() as directory:
                run = self._active_run(directory)
                self._write_incomplete_attempt(run, state_changes=changes)
                result = monitor.active_attempt_record(run, now_at=now)
                self.assertEqual(result['stage'], 'Node-addition phase started; qualification pending')

    def test_incomplete_attempt_rejects_future_and_out_of_order_receipts(self):
        now = monitor.dt.datetime.fromisoformat('2026-11-12T16:00:00+00:00')
        with tempfile.TemporaryDirectory() as directory:
            run = self._active_run(directory)
            self._write_incomplete_attempt(run, outcome_changes={
                'observed_utc': '2026-11-12T16:00:01Z'})
            future_outcome = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(future_outcome['stage'], 'Node-addition phase started; qualification pending')

        now = monitor.dt.datetime.fromisoformat('2026-11-12T16:01:00+00:00')
        with tempfile.TemporaryDirectory() as directory:
            run = self._active_run(directory)
            self._write_incomplete_attempt(run, outcome_changes={
                'observed_utc': '2026-11-12T15:59:40Z'},
                state_changes={'observed_utc': '2026-11-12T15:59:50Z'})
            out_of_order = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(out_of_order['stage'], 'Node-addition phase started; qualification pending')

    def test_incomplete_attempt_rejects_conflicting_node2_boot_or_topology_receipt(self):
        now = monitor.dt.datetime.fromisoformat('2026-11-12T16:00:00+00:00')
        for name in ('boot-added-master-2.json', 'topology-confirmation-result.json'):
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                run = self._active_run(directory)
                self._write_incomplete_attempt(run)
                (run / name).write_text('{}')
                result = monitor.active_attempt_record(run, now_at=now)
                self.assertEqual(result['stage'], 'Node-addition phase started; qualification pending')

    def test_marker_phases_follow_strongest_valid_producer_receipt_precedence(self):
        now = monitor.dt.datetime.fromisoformat('2026-11-12T16:00:00+00:00')
        with tempfile.TemporaryDirectory() as directory:
            run = self._active_run(directory)
            baseline = {'accepted': True, 'complete': True, 'window_seconds': 600,
                        'expected_slots': 600, 'recorded_samples': 600, 'failed_samples': 0,
                        'missing_slots': 0, 'duplicate_slots': 0,
                        'observed_utc': '2026-11-12T13:59:00Z'}
            marker = {'run': 'gitops-full-20261112', 'first_mutation_utc': '2026-11-12T14:00:00Z',
                      'prior_observation_interrupted': False, 'gates': {'baseline': baseline}}
            (run / 'first-mutation.json').write_text(json.dumps(marker))

            def save(name, data):
                (run / name).write_text(json.dumps(data))

            def enrollment(index, when):
                node = 'master-' + str(index)
                save(f'native-enrollment-ready-{node}.json', {
                    'status': 'Passed', 'observed_utc': when, 'node': node,
                    'normal_rotation_unchanged': True, 'client_csr': 'private-id',
                })
                save(f'serving-consumed-{node}.json', {
                    'status': 'Passed', 'observed_utc': when, 'node': node,
                    'tls_chain_hostname_time_verified': True, 'issued_and_live_leaf_sha256': 'private-hash',
                })

            def health(count, ready_time, platform_time, etcd_time):
                kind = 'two' if count == 2 else 'three'
                save(kind + '-node-health-ready.json', {
                    'status': 'Passed', 'observed_utc': ready_time,
                    'nodes': count, 'etcd_voters': count, 'no_force_uncordon': True,
                })
                save('latest-platform-qualification.json', {
                    'snapshot_prerequisites_pass': True, 'failures': [],
                    'expected_nodes': count, 'observed_utc': platform_time,
                })
                save('latest-etcd-health.json', {
                    'status': 'Passed', 'observed_utc': etcd_time,
                    'members': count, 'voters': count, 'learners': 0,
                    'healthy_endpoints': count,
                    'member_names': [f'master-{i}' for i in range(count)],
                })

            enrollment(1, '2026-11-12T14:10:00Z')
            started = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(started['stage'], 'First added node certificates verified; platform checks pending')
            self.assertEqual(started['observed_at'], '2026-11-12T14:10:00+00:00')
            self.assertFalse(started['added_node_provisioning_not_started'])

            health(2, '2026-11-12T14:15:00Z', '2026-11-12T14:16:00Z', '2026-11-12T14:17:00Z')
            two = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(two['stage'], 'Two control planes qualified; third node pending')
            self.assertEqual(two['observed_at'], '2026-11-12T14:17:00+00:00')
            self.assertFalse(two['added_node_provisioning_not_started'])

            enrollment(2, '2026-11-12T14:18:00Z')
            health(3, '2026-11-12T14:19:00Z', '2026-11-12T14:20:00Z', '2026-11-12T14:21:00Z')
            three = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(three['stage'], 'Three control planes qualified; topology pending')
            self.assertEqual(three['observed_at'], '2026-11-12T14:21:00+00:00')
            self.assertFalse(three['added_node_provisioning_not_started'])

            save('topology-confirmation-result.json', {
                'confirmation_exit_code': 0, 'first_mutation_utc': marker['first_mutation_utc'],
                'confirmed_utc': '2026-11-12T14:30:00Z',
                'command_finished_utc': '2026-11-12T14:31:00Z',
                'interventions_during_topology': [], 'stdout': 'private',
            })
            confirmed = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(confirmed['stage'], 'Topology transition confirmed; convergence pending')
            self.assertEqual(confirmed['observed_at'], '2026-11-12T14:31:00+00:00')
            self.assertFalse(confirmed['added_node_provisioning_not_started'])
            self.assertNotIn('private', json.dumps(confirmed))

            save('topology-completion-verified.json', {
                'status': 'Observed within original convergence deadline',
                'first_mutation_utc': marker['first_mutation_utc'],
                'confirmed_utc': '2026-11-12T14:30:00Z',
                'converged_utc': '2026-11-12T14:40:00Z',
                'verified_utc': '2026-11-12T14:42:00Z',
                'within_original_1800_second_limit': True,
                'interventions_during_topology': [], 'cluster_id': 'private',
            })
            verified = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(verified['stage'], 'Topology converged; full observation pending')
            self.assertEqual(verified['observed_at'], '2026-11-12T14:42:00+00:00')
            self.assertFalse(verified['added_node_provisioning_not_started'])
            self.assertNotIn('private', json.dumps(verified))

    def test_invalid_higher_marker_phase_falls_back_only_to_valid_lower_marker_phase(self):
        now = monitor.dt.datetime.fromisoformat('2026-11-12T16:00:00+00:00')
        with tempfile.TemporaryDirectory() as directory:
            run = self._active_run(directory)
            marker = {'run': 'gitops-full-20261112', 'first_mutation_utc': '2026-11-12T14:00:00Z',
                      'prior_observation_interrupted': False,
                      'gates': {'baseline': {'accepted': True, 'complete': True,
                          'window_seconds': 600, 'expected_slots': 600, 'recorded_samples': 600,
                          'failed_samples': 0, 'missing_slots': 0, 'duplicate_slots': 0,
                          'observed_utc': '2026-11-12T13:59:00Z'}}}
            (run / 'first-mutation.json').write_text(json.dumps(marker))
            (run / 'native-enrollment-ready-master-1.json').write_text(json.dumps({
                'status': 'Passed', 'observed_utc': '2026-11-12T14:10:00Z',
                'node': 'master-1', 'normal_rotation_unchanged': True,
            }))
            (run / 'serving-consumed-master-1.json').write_text(json.dumps({
                'status': 'Passed', 'observed_utc': '2026-11-12T14:11:00Z',
                'node': 'master-1', 'tls_chain_hostname_time_verified': True,
            }))
            (run / 'topology-confirmation-result.json').write_text(json.dumps({
                'confirmation_exit_code': True, 'first_mutation_utc': marker['first_mutation_utc'],
                'confirmed_utc': '2026-11-12T14:30:00Z',
                'command_finished_utc': '2026-11-12T14:31:00Z',
                'interventions_during_topology': [],
            }))
            (run / 'two-node-health-ready.json').write_text(json.dumps({
                'status': 'Passed', 'observed_utc': '2026-11-12T14:15:00Z',
                'nodes': 2, 'etcd_voters': 2, 'no_force_uncordon': True,
            }))
            (run / 'latest-platform-qualification.json').write_text(json.dumps({
                'snapshot_prerequisites_pass': True, 'failures': [], 'expected_nodes': 2,
                'observed_utc': '2026-11-12T14:16:00Z',
            }))
            (run / 'latest-etcd-health.json').write_text(json.dumps({
                'status': 'Passed', 'observed_utc': '2026-11-12T14:17:00Z',
                'members': 2, 'voters': 1, 'learners': 0, 'healthy_endpoints': 2,
                'member_names': ['master-0', 'master-1'],
            }))
            result = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(result['stage'], 'First added node certificates verified; platform checks pending')
            self.assertFalse(result['added_node_provisioning_not_started'])

            (run / 'serving-consumed-master-1.json').write_text(json.dumps({
                'status': 'Passed', 'observed_utc': '2026-11-12T16:00:01Z',
                'node': 'master-1', 'tls_chain_hostname_time_verified': True,
            }))
            future = monitor.active_attempt_record(run, now_at=now)
            self.assertEqual(future['stage'], 'Node-addition phase started; qualification pending')
            self.assertFalse(future['added_node_provisioning_not_started'])

    def test_live_host_refresh_never_reintroduces_old_installer_checkpoint(self):
        record = {'schema_version': 2, 'host': {'state': 'stopped', 'observed_at': 'old'},
                  'project': {'milestone': 'Complete'}, 'generated_at': 'recorded'}
        with patch.object(monitor, 'ROOT') as root, patch.object(monitor, 'refresh_host', return_value=copy.deepcopy(record)):
            root.__truediv__.return_value.read_text.return_value = json.dumps(record)
            monitor.CACHE.update(at=0, data=None)
            result = monitor.status(force=True)
        self.assertEqual(result['project']['milestone'], 'Complete')
        self.assertNotIn('deployment', result)

    def test_jira_failure_keeps_dated_verified_task_states(self):
        base = {'jira': {'observed_at': 'prior'}, 'tasks': [{'key': 'OCPEDGE-3187', 'status': 'In Progress'}]}
        with patch.object(monitor.urllib.request, 'urlopen', side_effect=OSError('offline')):
            stamp, tasks = monitor.jira_statuses(base)
        self.assertEqual(stamp, {'observed_at': 'prior', 'error': True})
        self.assertEqual(tasks, base['tasks'])

    def test_qualification_is_separate_from_transition_counts(self):
        source = json.loads((ROOT / 'dist/status.json').read_text())
        # Use the self-contained synthetic historical binding while mocking mutable
        # milestone receipts so this contract test cannot depend on live run state.
        latest = {
            'observed_at': '2026-11-11T22:08:46Z',
            'snapshot_at': '2026-11-11T22:08:46Z',
            'compute_stop_observed_at': '2026-11-11T22:20:24.274205+00:00',
            'compute_state_at_snapshot_end': 'stopped',
            'case_counts': {'behavior_observations': 2, 'incomplete': 1,
                            'other_matrix_cases_unrun': 12, 'completed_transition_passes': 0,
                            'matrix_total': 15},
            'drift_case': {'http': {'samples': 10}},
            'ha_case': {'redis_distinct_ready_hosts': 3, 'http': {'samples': 296}},
            'broader_http': {'failed_samples': 34, 'planned_window_complete': False},
            'goal_complete': False,
            'scope': 'Bounded exploratory fixture; no product support or outage SLA claim.',
            'next': 'Continue the fresh SNO fixture; preserve prior observations separately.',
        }
        fresh_run = {
            'stage': 'Topology transition in progress',
            'recorded_at': '2026-11-12T13:51:57Z',
            'initial_guest_booted_at': '2026-11-12T12:45:12Z',
            'initial_guest_running': True,
            'added_guests_created': 2,
            'installation_complete': True,
            'gitops_baseline_qualified': True,
            'continuous_transition_case_complete': False,
            'next': 'Monitor topology convergence through the original deadline.',
            'enrollment_authorized': True,
            'enrollment_scope': 'Two fresh control-plane nodes',
            'topology_confirmation_pending': False,
            'topology_transition_in_progress': True,
            'registered_ready_controlplanes': 3,
            'healthy_etcd_voters': 3,
            'native_client_approvals': 2,
            'native_serving_approvals': 2,
            'new_nodes_registered': 2,
            'first_baseline_complete': True,
        }
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory)
            _write_fixture(project, 'repos/operator-transition-harness/fixtures/gitops-http/binding.json',
                           'gitops-http-binding.json')
            with patch.object(monitor, 'enrollment_record', return_value=None), \
                    patch.object(monitor, 'latest_qualification_record', return_value=copy.deepcopy(latest)), \
                    patch.object(monitor, 'fresh_run_record', return_value=copy.deepcopy(fresh_run)):
                result = monitor.project_record(project, source)
        self.assertEqual(result['transitions']['completed'], 0)
        self.assertEqual(result['http']['successful_samples'], 600)
        gitops = next(x for x in result['operators'] if x['name'] == 'GitOps')
        self.assertFalse(gitops['fixture_passed'])
        self.assertEqual(gitops['cases_completed'], 0)
        latest = result['latest_qualification']
        self.assertEqual(latest['compute_state_at_snapshot_end'], 'stopped')
        self.assertEqual(latest['compute_stop_observed_at'], '2026-11-11T22:20:24.274205+00:00')
        self.assertEqual(latest['case_counts'], {
            'behavior_observations': 2, 'incomplete': 1, 'other_matrix_cases_unrun': 12,
            'completed_transition_passes': 0, 'matrix_total': 15})
        self.assertEqual(latest['drift_case']['http']['samples'], 10)
        self.assertEqual(latest['ha_case']['redis_distinct_ready_hosts'], 3)
        self.assertEqual(latest['ha_case']['http']['samples'], 296)
        self.assertEqual(latest['broader_http']['failed_samples'], 34)
        self.assertFalse(latest['broader_http']['planned_window_complete'])
        self.assertFalse(latest['goal_complete'])
        self.assertIn(result['fresh_run']['stage'], {
            'Fresh platform qualified; pinned GitOps installation started',
            'Fresh GitOps baseline qualified; continuous observation active',
            'First added control-plane guest installed; enrollment awaiting certificate verification',
            'Fresh run parked at certificate-verification gate',
            'Resumed SNO qualified; standard enrollment authorized',
            'Three control planes enrolled; topology confirmation pending',
            'Topology transition in progress'})
        self.assertTrue(result['fresh_run']['installation_complete'])
        self.assertTrue(result['fresh_run']['gitops_baseline_qualified'])
        self.assertFalse(result['fresh_run']['continuous_transition_case_complete'])
        self.assertIn(result['fresh_run']['added_guests_created'], (0, 1, 2))
        self.assertIs(type(result['fresh_run']['initial_guest_running']), bool)
        if result['fresh_run'].get('topology_confirmation_pending') or result['fresh_run'].get('topology_transition_in_progress'):
            self.assertEqual(result['fresh_run']['registered_ready_controlplanes'], 3)
            self.assertEqual(result['fresh_run']['healthy_etcd_voters'], 3)
            self.assertEqual(result['fresh_run']['native_client_approvals'], 2)
            self.assertEqual(result['fresh_run']['native_serving_approvals'], 2)
            self.assertFalse(result['fresh_run']['continuous_transition_case_complete'])
        elif result['fresh_run']['enrollment_authorized']:
            self.assertEqual(result['fresh_run']['resumed_etcd_voters'], 1)
            self.assertFalse(result['fresh_run']['first_baseline_complete'])
            self.assertFalse(result['fresh_run']['first_added_guest_running'])
            self.assertFalse(result['fresh_run']['second_added_guest_created'])
            self.assertEqual(result['fresh_run']['new_nodes_registered'], 0)
            self.assertEqual(result['fresh_run']['csr_approvals_issued'], 0)
            self.assertEqual(result['fresh_run']['continuous_observation_seconds'], 7200)
        self.assertEqual(result['project']['next'], result['fresh_run']['next'])
        self.assertNotIn('clusterID', json.dumps(result))

    def test_latest_qualification_rejects_scope_inflation_and_missing_failures(self):
        original = _load_fixture('gitops-qualification-results.json')
        # The fixture stays synthetic; recover the pinned source reference from
        # the real monitor contract instead of duplicating a private PR URL.
        original['source_pr'] = next(
            value for value in monitor.latest_qualification_record.__code__.co_consts
            if isinstance(value, str) and value.startswith('https://github.com/jerpeter1/'))
        for mutate, message in [
            (lambda x: x.update(goal_complete=True), 'overall goal completion'),
            (lambda x: x['GITOPS-01'].update(status='Passed'), 'failed deadline'),
            (lambda x: x['GITOPS-01'].update(within_original_1800_second_limit=True), 'failed deadline'),
            (lambda x: x['qualification_http'].update(failed_samples=0), 'Broader HTTP failures'),
            (lambda x: x['GITOPS-03'].update(redis_distinct_ready_hosts=2), 'placement or exploratory'),
            (lambda x: x['GITOPS-02']['http_case_interval']['source_probe_totals'].update(failed_requests=0), 'source totals'),
        ]:
            with self.subTest(message=message), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                target = root / 'lab/gitops-qualification-results.json'
                target.parent.mkdir(parents=True)
                candidate = copy.deepcopy(original)
                mutate(candidate)
                target.write_text(json.dumps(candidate))
                with self.assertRaisesRegex(ValueError, message):
                    monitor.latest_qualification_record(root)

    def test_fresh_run_allowlist_rejects_install_or_transition_completion_claims(self):
        original = {
            'recorded_utc': '2026-11-12T12:00:00Z',
            'initial_guest_booted_utc': '2026-11-12T11:00:00Z',
            'phase': 'Fresh GitOps baseline qualified; continuous observation active',
            'retained_cluster_offline': True,
            'new_initial_guest_running': True,
            'added_guests_created': 0,
            'installation_complete': True,
            'gitops_baseline_qualified': True,
            'continuous_transition_case_complete': False,
            'profile': 'Original single-node profile retained: 24 GiB, 8 vCPU, 120 GiB thin disk',
            'next': 'Record the single-node workload baseline, add the two control-plane nodes under continuous observation, then invoke and evaluate the pinned topology transition.',
        }
        with tempfile.TemporaryDirectory() as directory:
            workspace = Path(directory)
            target = workspace / 'lab/gitops-fresh-run.json'
            target.parent.mkdir(parents=True)
            target.write_text(json.dumps(original))
            clean = monitor.fresh_run_record(workspace)
        self.assertEqual(clean['stage'], original['phase'])
        self.assertEqual(clean['recorded_at'], original['recorded_utc'])
        self.assertEqual(clean['added_guests_created'], original['added_guests_created'])
        self.assertEqual(clean['initial_guest_running'], original['new_initial_guest_running'])
        self.assertTrue(clean['installation_complete'])
        self.assertTrue(clean['gitops_baseline_qualified'])
        self.assertFalse(clean['continuous_transition_case_complete'])
        self.assertNotIn('profile', clean)

        def evaluate(candidate):
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                target = root / 'lab/gitops-fresh-run.json'
                target.parent.mkdir(parents=True)
                target.write_text(json.dumps(candidate))
                return monitor.fresh_run_record(root)

        initial = copy.deepcopy(original)
        initial.update(
            phase='Fresh single-node installation started',
            installation_complete=False,
            gitops_baseline_qualified=False,
            added_guests_created=0,
            new_initial_guest_running=True,
            continuous_transition_case_complete=False,
            next='Verify fresh installation and GitOps baseline, start continuous workload observations, then add control-plane nodes and invoke the pinned topology transition.')
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / 'lab/gitops-fresh-run.json'
            target.parent.mkdir(parents=True)
            target.write_text(json.dumps(initial))
            self.assertFalse(monitor.fresh_run_record(root)['installation_complete'])

        installing = copy.deepcopy(original)
        installing.update(
            phase='Fresh platform qualified; pinned GitOps installation started',
            installation_complete=True,
            gitops_baseline_qualified=False,
            continuous_transition_case_complete=False,
            added_guests_created=0,
            new_initial_guest_running=True,
            next='Finish the pinned GitOps installation and qualify the application, start continuous workload observations, then add the control-plane nodes and invoke the pinned topology transition.')
        self.assertFalse(evaluate(installing)['gitops_baseline_qualified'])

        baseline = copy.deepcopy(original)
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / 'lab/gitops-fresh-run.json'
            target.parent.mkdir(parents=True)
            target.write_text(json.dumps(baseline))
            qualified = monitor.fresh_run_record(root)
            self.assertTrue(qualified['installation_complete'])
            self.assertTrue(qualified['gitops_baseline_qualified'])
            self.assertFalse(qualified['continuous_transition_case_complete'])
            self.assertEqual(qualified['added_guests_created'], 0)

        first_added = copy.deepcopy(original)
        first_added.update(
            phase='First added control-plane guest installed; enrollment awaiting certificate verification',
            installation_complete=True,
            gitops_baseline_qualified=True,
            continuous_transition_case_complete=False,
            added_guests_created=1,
            new_initial_guest_running=True,
            next='Resolve the certificate-verification decision for the first new control-plane guest, then continue observed node enrollment and the pinned topology transition.')
        first_added_result = evaluate(first_added)
        self.assertEqual(first_added_result['added_guests_created'], 1)
        self.assertNotIn('node_registration', first_added_result)
        self.assertNotIn('profile', first_added_result)

        parked = copy.deepcopy(first_added)
        parked.update(
            phase='Fresh run parked at certificate-verification gate',
            new_initial_guest_running=False,
            next='Choose the enrollment verification method, then resume the retained single-node fixture and repeat continuous observations before continuing node enrollment.')
        parked_result = evaluate(parked)
        self.assertFalse(parked_result['initial_guest_running'])
        self.assertEqual(parked_result['added_guests_created'], 1)
        self.assertEqual(parked_result['next'], parked['next'])

        resumed = copy.deepcopy(original)
        resumed.update(
            phase='Resumed SNO qualified; standard enrollment authorized',
            recorded_utc='2026-11-12T12:58:20+00:00',
            initial_guest_booted_utc='2026-11-12T12:45:12.835253+00:00',
            new_initial_guest_running=True,
            added_guests_created=1,
            resumed_sno_qualification_utc='2026-11-12T12:55:41.132412+00:00',
            resumed_etcd_health_utc='2026-11-12T12:55:42.217984+00:00',
            resumed_etcd_members=1,
            resumed_etcd_voters=1,
            resumed_etcd_healthy_endpoints=1,
            continuous_observation_started_utc='2026-11-12T12:55:45.801077+00:00',
            continuous_observation_seconds=7200,
            first_baseline_samples_required=600,
            first_baseline_complete=False,
            first_added_guest_running=False,
            second_added_guest_created=False,
            new_nodes_registered=0,
            csr_approvals_issued=0,
            next='Finish the first 600-sample HTTP baseline while the 7,200-second observation continues; then enroll the first authorized node, verify two-node health, and continue toward the second node and topology transition.')
        authorization = {
            'recorded_utc': '2026-11-12T12:43:43.009637+00:00',
            'scope': 'Only two new gobase control-plane nodes',
            'user_answer': 'Allow standard enrollment for these two nodes',
            'method': 'Verified guest identity, current native kubelet request journal, subject and signature; independent guest SPKI pin exception',
            'normal_certificate_rotation': 'unchanged',
            'old_requests': 'Never approve pre-shutdown requests',
            'original_case': 'Interrupted earlier observation preserved; no retroactive continuity claim',
        }
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / 'lab/gitops-fresh-run.json'
            target.parent.mkdir(parents=True)
            target.write_text(json.dumps(resumed))
            auth = root / 'lab/private/gitops-resume-20261112/enrollment-authorization.json'
            auth.parent.mkdir(parents=True)
            auth.write_text(json.dumps(authorization))
            qualified = monitor.fresh_run_record(root)
            self.assertTrue(qualified['enrollment_authorized'])
            self.assertEqual(qualified['new_nodes_registered'], 0)
            self.assertEqual(qualified['csr_approvals_issued'], 0)
            bad = copy.deepcopy(resumed)
            bad['new_nodes_registered'] = 1
            target.write_text(json.dumps(bad))
            with self.assertRaisesRegex(ValueError, 'Resumed-run qualification or enrollment authorization'):
                monitor.fresh_run_record(root)
            auth_data = copy.deepcopy(authorization)
            auth_data['scope'] = 'All nodes'
            auth.write_text(json.dumps(auth_data))
            target.write_text(json.dumps(resumed))
            with self.assertRaisesRegex(ValueError, 'Resumed-run qualification or enrollment authorization'):
                monitor.fresh_run_record(root)

        for candidate in (
            {**installing, 'phase': 'unknown future stage'},
            {**installing, 'installation_complete': False},
            {**installing, 'added_guests_created': 1},
            {**installing, 'gitops_baseline_qualified': True},
            {**baseline, 'gitops_baseline_qualified': False},
            {**baseline, 'added_guests_created': 1},
            {**first_added, 'added_guests_created': 0},
            {**first_added, 'added_guests_created': 2},
            {**first_added, 'new_initial_guest_running': False},
            {**first_added, 'continuous_transition_case_complete': True},
            {**first_added, 'retained_cluster_offline': False},
            {**parked, 'new_initial_guest_running': True},
            {**parked, 'added_guests_created': 0},
            {**parked, 'continuous_transition_case_complete': True},
        ):
            with self.subTest(phase=candidate['phase'], added=candidate['added_guests_created']):
                with self.assertRaisesRegex(ValueError, 'Fresh-run phase'):
                    evaluate(candidate)

    def test_three_node_phase_requires_current_health_authorization_and_scoped_csr_receipts(self):
        original = _load_fixture('gitops-fresh-run.json')
        phase = copy.deepcopy(original)
        phase.update(
            recorded_utc='2026-11-12T13:40:00+00:00',
            phase='Three control planes enrolled; topology confirmation pending',
            initial_guest_booted_utc='2026-11-12T12:45:12.835253+00:00',
            new_initial_guest_running=True,
            added_guests_created=2,
            installation_complete=True,
            gitops_baseline_qualified=True,
            continuous_transition_case_complete=False,
            registered_ready_controlplanes=3,
            healthy_etcd_voters=3,
            native_client_approvals=2,
            native_serving_approvals=2,
            new_nodes_registered=2,
            topology_confirmed=False,
            topology_cli_invoked=False,
            first_baseline_complete=True,
            continuous_observation_started_utc='2026-11-12T12:55:43.818902+00:00',
            continuous_observation_seconds=7200,
            continuous_observation_complete=False,
            latest_platform_qualification_utc='2026-11-12T13:35:00+00:00',
            latest_etcd_health_utc='2026-11-12T13:35:02+00:00',
            three_node_health_ready_utc='2026-11-12T13:35:03+00:00',
            first_baseline_ready_utc='2026-11-12T13:06:17.737502+00:00',
            serving_master_1_consumed_utc='2026-11-12T13:24:04.568264+00:00',
            serving_master_2_consumed_utc='2026-11-12T13:35:04+00:00',
            next='Preflight the pinned topology command and its confirmation effect; then invoke it and grade the original 1,800-second convergence deadline while the continuous workload observation continues.')
        authorization = {
            'recorded_utc': '2026-11-12T12:43:43.009637+00:00',
            'scope': 'Only two new gobase control-plane nodes',
            'user_answer': 'Allow standard enrollment for these two nodes',
            'method': 'Verified guest identity, current native kubelet request journal, subject and signature; independent guest SPKI pin exception',
            'normal_certificate_rotation': 'unchanged',
            'old_requests': 'Never approve pre-shutdown requests',
            'original_case': 'Interrupted earlier observation preserved; no retroactive continuity claim',
        }
        receipts = {
            'latest-platform-qualification.json': {
                'snapshot_prerequisites_pass': True, 'failures': [], 'expected_nodes': 3,
                'observed_utc': phase['latest_platform_qualification_utc']},
            'latest-etcd-health.json': {
                'status': 'Passed', 'observed_utc': phase['latest_etcd_health_utc'],
                'members': 3, 'voters': 3, 'learners': 0, 'healthy_endpoints': 3,
                'member_names': ['master-0', 'master-2', 'master-1']},
            'three-node-health-ready.json': {
                'status': 'Passed', 'observed_utc': phase['three_node_health_ready_utc'],
                'nodes': 3, 'etcd_voters': 3, 'no_force_uncordon': True},
            'resume-baseline-ready.json': {
                'observed_utc': phase['first_baseline_ready_utc'], 'fresh600accepted': True},
            'prepared-inputs.json': {'plan': {'nodes': [
                {'hostname': 'master-0', 'uuid': 'uuid0', 'ip': '192.168.112.80'},
                {'hostname': 'master-1', 'uuid': 'uuid1', 'ip': '192.168.112.81'},
                {'hostname': 'master-2', 'uuid': 'uuid2', 'ip': '192.168.112.82'}]}},
            'serving-consumed-master-1.json': {
                'status': 'Passed', 'observed_utc': phase['serving_master_1_consumed_utc'],
                'node': 'master-1', 'csr': 'csr-serving-master-1',
                'tls_chain_hostname_time_verified': True, 'issued_and_live_leaf_sha256': 'a' * 64},
            'serving-consumed-master-2.json': {
                'status': 'Passed', 'observed_utc': phase['serving_master_2_consumed_utc'],
                'node': 'master-2', 'csr': 'csr-serving-master-2',
                'tls_chain_hostname_time_verified': True, 'issued_and_live_leaf_sha256': 'b' * 64},
        }
        reviews = []
        for node, ip in (('master-1', '192.168.112.81'), ('master-2', '192.168.112.82')):
            reviews.extend([
                (f'native-csr-review-{node}-client-approved.json', {
                    'mode': 'approved', 'node': node, 'name': 'csr-client-' + node,
                    'signer': 'kubernetes.io/kube-apiserver-client-kubelet'}),
                (f'native-csr-review-{node}-serving-approved.json', {
                    'mode': 'approved', 'node': node, 'name': 'csr-serving-' + node,
                    'signer': 'kubernetes.io/kubelet-serving',
                    'servingSans': {'dns': [node], 'ip': [ip]}}),
            ])

        def evaluate(candidate=phase, receipt_changes=None, authorization_change=None, extra_reviews=None):
            with tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                lab = root / 'lab'
                lab.mkdir()
                (lab / 'gitops-fresh-run.json').write_text(json.dumps(candidate))
                resume = lab / 'private/gitops-resume-20261112'
                resume.mkdir(parents=True)
                auth_data = copy.deepcopy(authorization)
                if authorization_change:
                    auth_data.update(authorization_change)
                (resume / 'enrollment-authorization.json').write_text(json.dumps(auth_data))
                fixture_receipts = copy.deepcopy(receipts)
                for name, value in (receipt_changes or {}).items():
                    if value is None:
                        fixture_receipts.pop(name, None)
                    else:
                        fixture_receipts[name] = value
                for name, value in fixture_receipts.items():
                    (resume / name).write_text(json.dumps(value))
                for name, value in reviews + (extra_reviews or []):
                    (resume / name).write_text(json.dumps(value))
                return monitor.fresh_run_record(root)

        result = evaluate()
        self.assertEqual(result['registered_ready_controlplanes'], 3)
        self.assertEqual(result['healthy_etcd_voters'], 3)
        self.assertEqual(result['native_client_approvals'], 2)
        self.assertEqual(result['native_serving_approvals'], 2)
        self.assertTrue(result['topology_confirmation_pending'])
        self.assertFalse(result['continuous_transition_case_complete'])
        self.assertNotIn('uuid', json.dumps(result).lower())
        self.assertNotIn('192.168.', json.dumps(result))
        self.assertEqual(receipts['latest-etcd-health.json']['member_names'], ['master-0', 'master-2', 'master-1'])

        invalid_cases = [
            (lambda x: x.update(topology_cli_invoked=True), {}, {}, 'pending topology gates'),
            (lambda x: x.update(native_serving_approvals=1), {}, {}, 'pending topology gates'),
            (lambda x: x.update(registered_ready_controlplanes=2), {}, {}, 'pending topology gates'),
        ]
        for mutate, receipt_changes, auth_change, message in invalid_cases:
            bad = copy.deepcopy(phase)
            mutate(bad)
            with self.subTest(message=message, source=bad):
                with self.assertRaisesRegex(ValueError, message):
                    evaluate(bad, receipt_changes, auth_change)
        bad_etcd = copy.deepcopy(receipts['latest-etcd-health.json'])
        bad_etcd['voters'] = 2
        with self.assertRaisesRegex(ValueError, 'platform, etcd, health, or baseline'):
            evaluate(phase, {'latest-etcd-health.json': bad_etcd})
        for member_names in (['master-0', 'master-1', 'master-1'], ['master-0', 'master-1', 'master-3']):
            bad_etcd = copy.deepcopy(receipts['latest-etcd-health.json'])
            bad_etcd['member_names'] = member_names
            with self.subTest(member_names=member_names):
                with self.assertRaisesRegex(ValueError, 'platform, etcd, health, or baseline'):
                    evaluate(phase, {'latest-etcd-health.json': bad_etcd})
        bad_platform = copy.deepcopy(receipts['latest-platform-qualification.json'])
        bad_platform['expected_nodes'] = 2
        with self.assertRaisesRegex(ValueError, 'platform, etcd, health, or baseline'):
            evaluate(phase, {'latest-platform-qualification.json': bad_platform})
        with self.assertRaisesRegex(ValueError, 'evidence is missing: serving-consumed-master-2'):
            evaluate(phase, {'serving-consumed-master-2.json': None})
        bad_auth = {'scope': 'All nodes'}
        with self.assertRaisesRegex(ValueError, 'scope or authorization is inconsistent'):
            evaluate(phase, authorization_change=bad_auth)
        bad_review = ('native-csr-review-master-2-serving-approved.json', {
            'mode': 'approved', 'node': 'master-2', 'name': 'csr-serving-master-2',
            'signer': 'kubernetes.io/kubelet-serving',
            'servingSans': {'dns': ['master-2'], 'ip': ['192.168.112.81']}})
        with self.assertRaisesRegex(ValueError, 'serving CSR SANs differ'):
            evaluate(phase, extra_reviews=[bad_review])

        progress = copy.deepcopy(phase)
        progress.update(
            recorded_utc='2026-11-12T13:47:00+00:00',
            phase='Topology transition in progress',
            topology_confirmed=True,
            topology_cli_invoked=True,
            topology_transition_in_progress=True,
            topology_confirmation_exit_code=0,
            topology_confirmed_utc='2026-11-12T13:46:42.641212+00:00',
            topology_convergence_deadline_utc='2026-11-12T14:16:42.641212+00:00',
            next='Monitor topology convergence through the original 1,800-second deadline and capture the supported completion conditions; preserve the interrupted earlier provisioning interval as separate history.')
        topology_receipt = {
            'confirmed_utc': progress['topology_confirmed_utc'],
            'command': ['/usr/local/bin/oc', '--kubeconfig=/private/kubeconfig', '--request-timeout=30s',
                        'adm', 'transition', 'topology', '--control-plane=HighlyAvailable',
                        '--infrastructure=HighlyAvailable', '--confirm'],
            'interventions_during_topology': [],
            'native_enrollment_operator_approvals': 4,
            'enrollment_method_exception_authorized': True,
            'normal_certificate_rotation_unchanged': True,
            'prior_observation_interrupted': True,
            'full_original_case_verdict': 'Earlier provisioning observation interrupted; resumed continuous membership transition graded separately',
            'events': {
                'first_mutation_utc': '2026-11-11T23:47:52.624379Z',
                'confirmed_utc': progress['topology_confirmed_utc'],
                'converged_utc': None,
                'confirmation_exit_code': None,
                'interventions': [],
                'convergence_deadline_utc': progress['topology_convergence_deadline_utc'],
            },
            'confirmation_exit_code': 0,
            'command_finished_utc': '2026-11-12T13:46:42.751539+00:00',
        }
        receipts['topology-confirmation-result.json'] = topology_receipt
        progress_result = evaluate(progress)
        self.assertFalse(progress_result['topology_confirmation_pending'])
        self.assertTrue(progress_result['topology_transition_in_progress'])
        self.assertEqual(progress_result['topology_confirmation_exit_code'], 0)
        self.assertEqual(progress_result['topology_confirmed_at'], progress['topology_confirmed_utc'])
        self.assertEqual(progress_result['topology_deadline_at'], progress['topology_convergence_deadline_utc'])
        self.assertFalse(progress_result['continuous_transition_case_complete'])

        bad_deadline = copy.deepcopy(progress)
        bad_deadline['topology_convergence_deadline_utc'] = '2026-11-12T14:17:00+00:00'
        with self.assertRaisesRegex(ValueError, 'confirmed command receipt'):
            evaluate(bad_deadline)
        bad_topology_receipt = copy.deepcopy(topology_receipt)
        bad_topology_receipt['confirmation_exit_code'] = 1
        with self.assertRaisesRegex(ValueError, 'confirmation receipt or original deadline'):
            evaluate(progress, {'topology-confirmation-result.json': bad_topology_receipt})
        bad_topology_receipt = copy.deepcopy(topology_receipt)
        bad_topology_receipt['interventions_during_topology'] = ['manual change']
        with self.assertRaisesRegex(ValueError, 'confirmation receipt or original deadline'):
            evaluate(progress, {'topology-confirmation-result.json': bad_topology_receipt})

    def test_inconsistent_success_evidence_cannot_be_published(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / 'repos/operator-transition-harness/fixtures/gitops-http/binding.json'
            target.parent.mkdir(parents=True)
            target.write_text(json.dumps({'fixture': {'http_observation': {
                'acceptance': 'pass', 'observation_complete': True, 'samples': 600,
                'successful_samples': 599, 'failed_samples': 1, 'missed_schedule_slots': 0}}}))
            with self.assertRaisesRegex(ValueError, 'Inconsistent'):
                monitor.project_record(root, {})

    def test_blocked_preparation_preserves_historical_fixture_and_zero_cases(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binding = root / 'repos/operator-transition-harness/fixtures/gitops-http/binding.json'
            binding.parent.mkdir(parents=True)
            binding.write_text(_fixture_bytes('gitops-http-binding.json'))
            preparation = {'status': 'Blocked', 'transition_case_status': 'Not run',
                           'node_addition_ready': False, 'topology_confirmation_ready': False,
                           'host_inventory_observed_at': '2026-11-05T15:29:22Z',
                           'contract': {'convergence_seconds': 1800, 'outage_limit_seconds': None},
                           'capacity': {'guest_memory_mib': 57344, 'host_memory_mib': 63000,
                                        'memory_margin_after_reserve_mib': 1560},
                           'private_inventory': 'must never be copied'}
            target = root / 'lab/gitops-01-readiness.json'
            target.parent.mkdir()
            target.write_text(json.dumps(preparation))
            result = monitor.project_record(root, {})
            self.assertEqual(result['transitions']['completed'], 0)
            self.assertEqual(result['http']['successful_samples'], 600)
            self.assertEqual(result['preparation']['status'], 'Blocked before execution')
            self.assertNotIn('must never be copied', json.dumps(result))
            self.assertIn('30-minute', result['preparation']['contract'])
            preparation['node_addition_ready'] = True
            target.write_text(json.dumps(preparation))
            with self.assertRaisesRegex(ValueError, 'inconsistent'):
                monitor.project_record(root, {})

    def test_boot_checkpoint_replaces_stale_planned_labels_without_a_transition_pass(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            binding = root / 'repos/operator-transition-harness/fixtures/gitops-http/binding.json'
            binding.parent.mkdir(parents=True)
            binding.write_text(_fixture_bytes('gitops-http-binding.json'))
            stage = {'case_status': 'Not run', 'csr_approvals_issued': 0, 'topology_confirmed': False,
                     'status': 'Boot staged; join gated', 'observed_at': '2026-11-05T19:30:00Z',
                     'nodes': [{'name': name, 'created': True, 'state': 'Shut off', 'kvm_verified': True}
                               for name in ['master-1', 'master-2']],
                     'blockers': ['Node key binding and separate CSR authorization'],
                     'resource_scope': 'Boot headroom only; full runtime capacity unqualified',
                     'detail': 'Two new guests booted from the bound payload ISO and parked',
                     'topology_detail': 'Two added VMs staged; topology still SingleReplica',
                     'next_action': 'Review independent identity evidence; confirmation remains closed',
                     'raw_private_inventory': 'must not copy'}
            stage['http'] = {'recorded_samples': 5, 'successful_samples': 5, 'failed_requests': 0,
                             'content_mismatches': 0, 'missed_schedule_slots': 0,
                             'closure': 'Planned window intentionally ended early; incomplete'}
            target = root / 'lab/gitops-01-staging.json'
            target.parent.mkdir()
            target.write_text(json.dumps(stage))
            result = monitor.project_record(root, {})
            self.assertEqual(result['new_nodes'][0]['state'], 'Created · parked')
            self.assertEqual(result['transitions']['completed'], 0)
            self.assertEqual(result['http']['successful_samples'], 600)
            self.assertNotIn('must not copy', json.dumps(result))
            self.assertIn('5/5', result['preparation']['detail'])
            stage['http']['successful_samples'] = 4
            target.write_text(json.dumps(stage))
            with self.assertRaisesRegex(ValueError, 'Inconsistent stage HTTP'):
                monitor.project_record(root, {})
            stage['http']['successful_samples'] = 5
            stage['csr_approvals_issued'] = 1
            target.write_text(json.dumps(stage))
            with self.assertRaisesRegex(ValueError, 'cannot imply'):
                monitor.project_record(root, {})

    def test_diagnostics_override_stale_pass_and_fail_closed_on_incomplete_evidence(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for relative, fixture_name in [
                    ('repos/operator-transition-harness/fixtures/gitops-http/binding.json', 'gitops-http-binding.json'),
                    ('lab/gitops-01-staging.json', 'gitops-01-staging.json'),
                    ('lab/gitops-01-diagnostics.json', 'gitops-01-diagnostics.json')]:
                _write_fixture(root, relative, fixture_name)
            result = monitor.project_record(root, {})
            self.assertEqual(result['qualification']['status'], 'Current health unqualified')
            self.assertEqual(result['gitops']['status'], 'Current health unqualified')
            self.assertEqual(result['diagnostics']['pending_client_csrs'], 5)
            self.assertTrue(result['preparation']['diagnostics'])
            self.assertEqual(result['http']['successful_samples'], 600)
            self.assertEqual(result['transitions']['completed'], 0)
            target = root / 'lab/gitops-01-diagnostics.json'
            diagnostic = json.loads(target.read_text())
            diagnostic['raw_private_inventory'] = 'private key never copy'
            target.write_text(json.dumps(diagnostic))
            self.assertNotIn('private key never copy', json.dumps(monitor.project_record(root, {})))
            for field in ['disk_stats_unchanged', 'strict_authenticated_access']:
                diagnostic['ssh_handoff'][field] = False
                target.write_text(json.dumps(diagnostic))
                with self.assertRaisesRegex(ValueError, 'incomplete'):
                    monitor.project_record(root, {})
                diagnostic['ssh_handoff'][field] = True
            diagnostic['cluster']['current_health_qualified'] = True
            target.write_text(json.dumps(diagnostic))
            with self.assertRaisesRegex(ValueError, 'unauthorized'):
                monitor.project_record(root, {})

    def test_latest_enrollment_overrides_stale_ui_without_redating_historical_fixture(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for relative, fixture_name in [
                    ('repos/operator-transition-harness/fixtures/gitops-http/binding.json', 'gitops-http-binding.json'),
                    ('lab/remaining-control-plane-enrollment-results.json', 'remaining-control-plane-enrollment-results.json'),
                    ('lab/staged-node-enrollment-psi-results.json', 'staged-node-enrollment-psi-results.json')]:
                _write_fixture(root, relative, fixture_name)
            result = monitor.project_record(root, json.loads((ROOT / 'dist/status.json').read_text()))
            self.assertEqual(result['project']['observed_at'], '2026-11-11T18:56:33.797719+00:00')
            self.assertEqual(result['project']['milestone'], 'Historical three-control-plane enrollment snapshot recorded Nov 11')
            self.assertEqual(result['qualification']['status'], 'Passed dated Nov 11 snapshot · current host reported separately')
            self.assertNotIn('preparation', result)
            self.assertNotIn('diagnostics', result)
            self.assertEqual(result['new_nodes'], [{'name': 'master-1', 'state': 'Enrolled · at Nov 11 snapshot'},
                                                   {'name': 'master-2', 'state': 'Enrolled · at Nov 11 snapshot'}])
            self.assertEqual(result['enrollment']['ready_controlplanes'], 3)
            self.assertEqual(result['enrollment']['etcd_voters'], 3)
            self.assertEqual(result['enrollment']['controlled_keys'], 4)
            self.assertEqual(result['enrollment']['controlled_csrs'], 4)
            self.assertEqual(result['enrollment']['http']['samples'], 675)
            self.assertFalse(result['enrollment']['http']['planned_window_complete'])
            self.assertEqual(result['enrollment']['http']['availability'], 'Not graded')
            self.assertEqual(result['enrollment']['transition_cases'], '0 / 15 · Not run')
            self.assertEqual(result['http']['successful_samples'], 600)
            self.assertEqual(result['enrollment']['http']['historical_fixture']['finished_at'], result['http']['finished_at'])
            self.assertNotIn('d82852c28f42e29fe472f5fdfc11c9c3348e80c3493b2db543882b59691671dd', json.dumps(result))

    def test_latest_enrollment_refuses_contradictory_voter_csr_transition_or_http_claims(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for relative, fixture_name in [
                    ('repos/operator-transition-harness/fixtures/gitops-http/binding.json', 'gitops-http-binding.json'),
                    ('lab/remaining-control-plane-enrollment-results.json', 'remaining-control-plane-enrollment-results.json'),
                    ('lab/staged-node-enrollment-psi-results.json', 'staged-node-enrollment-psi-results.json')]:
                _write_fixture(root, relative, fixture_name)
            latest_path = root / 'lab/remaining-control-plane-enrollment-results.json'
            base = json.loads(latest_path.read_text())
            corruptions = [
                ('etcd', lambda x: x['etcd'].update(voters=2)),
                ('CSR', lambda x: x['cumulative_staged_enrollment'].update(controlled_admin_csrs=3)),
                ('transition', lambda x: x.update(transition_cases='All15 Passed')),
                ('HTTP', lambda x: x['http_observation'].update(successful_samples=674)),
            ]
            for expected, corrupt in corruptions:
                broken = copy.deepcopy(base)
                corrupt(broken)
                latest_path.write_text(json.dumps(broken))
                with self.subTest(expected=expected), self.assertRaisesRegex(ValueError, 'Enrollment'):
                    monitor.project_record(root, {})

    def _write_case_stage_fixture(self, root, run=None):
        if run is None:
            run = root / 'lab/private/gitops-full-20261112-serial3h'
        else:
            root = run.parents[2]
        run.mkdir(parents=True, exist_ok=True)
        evaluator = root / 'repos/transition-readiness/lab/check-gitops-02-freshness.py'
        evaluator.parent.mkdir(parents=True)
        evaluator.write_bytes(b'# public evaluator fixture\n')
        def private_bytes(path, data):
            path.write_bytes(data)
            path.chmod(0o600)

        artifacts = {}
        original = {
            'case': 'GITOPS-02', 'status': 'Blocked',
            'blockers': ['restored must be an object'],
            'availability_verdict': 'Not evaluated', 'deadline_verdict': 'Not graded',
        }
        evidence_bytes = json.dumps({'case': 'GITOPS-02'}, sort_keys=True, separators=(',', ':')).encode()
        original_bytes = json.dumps(original, sort_keys=True, separators=(',', ':')).encode()
        restoration_bytes = json.dumps({'deployment': {'readyReplicas': 1}},
                                       sort_keys=True, separators=(',', ':')).encode()
        audit_bytes = json.dumps({'events': []}, sort_keys=True, separators=(',', ':')).encode()
        private_bytes(run / 'gitops-02-evidence.json', evidence_bytes)
        private_bytes(run / 'gitops-02-result.json', original_bytes)
        for name, data in {
            'original_evidence': evidence_bytes,
            'original_result': original_bytes,
        }.items():
            artifacts[name] = {'base64': base64.b64encode(data).decode(),
                               'sha256': hashlib.sha256(data).hexdigest()}
        for name, data in {'restoration_capture': restoration_bytes,
                           'audit_capture': audit_bytes}.items():
            artifacts[name] = {'base64': base64.b64encode(data).decode(),
                               'sha256': hashlib.sha256(data).hexdigest()}
        bundle = {'protocol': 'gitops-02-causal-freshness-v2', 'artifacts': artifacts}
        bundle_bytes = json.dumps(bundle, sort_keys=True, separators=(',', ':')).encode()
        private_bytes(run / 'gitops-02-freshness-v2-evidence.json', bundle_bytes)
        self._write_private(run / 'gitops-02-freshness-v2-result.json', {
            'case': 'GITOPS-02', 'protocol': 'gitops-02-causal-freshness-v2',
            'status': 'Observed', 'outcome': 'AutomaticRestorationObservedWithAuditCorroboration',
            'blockers': [], 'evidence_sha256': hashlib.sha256(bundle_bytes).hexdigest(),
            'evaluator_sha256': hashlib.sha256(evaluator.read_bytes()).hexdigest(),
            'original_evidence_sha256': artifacts['original_evidence']['sha256'],
            'original_result_sha256': artifacts['original_result']['sha256'],
            'restoration_capture_sha256': artifacts['restoration_capture']['sha256'],
            'audit_capture_sha256': artifacts['audit_capture']['sha256'],
            'original_result_status': 'Blocked', 'original_result_blockers': original['blockers'],
            'restored_utc': '2026-11-12T23:45:32Z',
            'restoration_timing_basis': 'Fresh full read-only Deployment capture',
            'restoration_observed_upper_bound_seconds': 10,
            'availability_verdict': 'Not evaluated', 'deadline_verdict': 'Not graded',
            'deadline_pass_claimed': False, 'outage_sla_claimed': False,
        })
        start = '2026-11-13T00:03:50.745164Z'
        finished = '2026-11-13T00:04:00Z'
        captured = '2026-11-13T00:07:08Z'
        self._write_private(run / 'gitops-03-patch.json', {
            'case': 'GITOPS-03', 'patch_started_utc': start, 'patch_finished_utc': finished,
            'patch_exit_code': 0, 'interventions': [],
        })
        self._write_private(run / 'gitops-03-evidence.json', {
            'patch_started_utc': start, 'patch_finished_utc': finished,
            'patch_exit_code': 0, 'capture_finished_utc': captured, 'interventions': [],
        })
        elapsed = (monitor._utc(captured, 'capture') - monitor._utc(start, 'start')).total_seconds()
        self._write_private(run / 'gitops-03-result.json', {
            'case': 'GITOPS-03', 'status': 'Observed expected HA behavior', 'failures': [],
            'elapsed_seconds': elapsed, 'availability_verdict': 'Not graded',
        })
        return run

    def test_current_gitops_stages_keep_v1_blocked_and_validate_v2_hash_chain(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = self._write_case_stage_fixture(root)
            context = {'run': run.name, 'duration_seconds': 10800}
            stages = monitor.current_case_stage_records(run, context)
            self.assertEqual(stages['gitops_02_original']['status'], 'Blocked')
            self.assertEqual(stages['gitops_02_freshness_v2']['status'], 'Observed')
            self.assertEqual(stages['gitops_02_freshness_v2']['deadline_verdict'], 'Not graded')
            self.assertFalse(stages['gitops_02_freshness_v2']['outage_sla_claimed'])
            self.assertEqual(stages['gitops_03']['status'], 'Observed')
            self.assertFalse(stages['project_baseline_complete'])

            result_path = run / 'gitops-02-freshness-v2-result.json'
            result = json.loads(result_path.read_text())
            result['evidence_sha256'] = '0' * 64
            self._write_private(result_path, result)
            rejected = monitor.current_case_stage_records(run, context)
            self.assertEqual(rejected['gitops_02_original']['status'], 'Blocked')
            self.assertEqual(rejected['gitops_02_freshness_v2']['status'], 'Pending')

    def test_current_gitops_stages_reject_mismatched_ha_result_and_report_ungraded_http(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = self._write_case_stage_fixture(root)
            self._write_private(run / 'gitops-03-http-result.json', {
                'case': 'GITOPS-03', 'case_evidence_status': 'Observed expected HA behavior',
                'case_interval': {'start_utc': '2026-11-13T00:03:50.745164Z',
                                  'end_utc': '2026-11-13T00:07:00Z'},
                'sampling': {'expected_slots_in_case_interval': 190,
                             'requests_starting_in_case_interval': 190,
                             'missing_scheduled_slots': 0},
                'case_requests': {'failed_requests': 0, 'content_mismatches': 0},
                'availability_verdict': 'Not graded', 'coverage': 'Complete scheduled sampling',
                'probe_span': {'observation_complete': False},
            })
            context = {'run': run.name, 'duration_seconds': 10800}
            stages = monitor.current_case_stage_records(run, context)
            self.assertEqual(stages['gitops_03']['http_sampling']['requests'], 190)
            self.assertFalse(stages['gitops_03']['http_sampling']['observation_complete'])
            self.assertEqual(stages['gitops_01_terminal']['availability_verdict'], 'Not graded')

            bad = json.loads((run / 'gitops-03-result.json').read_text())
            bad['elapsed_seconds'] += 1
            self._write_private(run / 'gitops-03-result.json', bad)
            rejected = monitor.current_case_stage_records(run, context)
            self.assertEqual(rejected['gitops_03']['status'], 'Pending')

    def test_current_gitops_terminal_incomplete_is_separate_and_never_completes_goal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = self._write_case_stage_fixture(root)
            self._write_private(run / 'gitops-01-result.json', {
                'case': 'GITOPS-01', 'run': run.name, 'status': 'Incomplete',
                'evaluated_utc': '2026-11-13T00:34:10Z', 'availability_verdict': 'Not graded',
                'outage_sla_claimed': False,
            })
            stages = monitor.current_case_stage_records(run, {'run': run.name, 'duration_seconds': 10800})
            self.assertEqual(stages['gitops_01_terminal']['status'], 'Incomplete')
            self.assertEqual(stages['gitops_01_terminal']['availability_verdict'], 'Not graded')
            self.assertFalse(stages['project_baseline_complete'])

    def test_current_gitops_terminal_pass_requires_original_natural_http_window(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            run = self._write_case_stage_fixture(root)
            started = '2026-11-12T21:33:59.053849Z'
            end = (monitor._utc(started, 'start') + monitor.dt.timedelta(seconds=10800))
            finished = (end + monitor.dt.timedelta(milliseconds=100)).isoformat()
            summary = {'type': 'summary', 'model': 'fixed-cadence-bounded',
                       'observation_complete': True, 'interrupted': False,
                       'considered_slots': 10800, 'finished_utc': finished}
            header = {'type': 'start', 'model': 'fixed-cadence-bounded',
                      'started_utc': started, 'duration_seconds': 10800}
            rows = [header] + [{'type': 'sample', 'scheduled_slot': index} for index in range(10800)] + [summary]
            raw = ('\n'.join(json.dumps(row, separators=(',', ':')) for row in rows) + '\n').encode()
            path = run / 'http-continuous.jsonl'
            path.write_bytes(raw)
            path.chmod(0o600)
            self._write_private(run / 'http-natural-completion.json', {
                'sha256': hashlib.sha256(raw).hexdigest(), 'summary': summary,
            })
            self._write_private(run / 'gitops-01-result.json', {
                'case': 'GITOPS-01', 'run': run.name, 'status': 'Passed',
                'evaluated_utc': '2026-11-13T00:34:10Z', 'failures': [],
                'availability_verdict': 'Not graded', 'outage_sla_claimed': False,
                'evidence': {
                    'convergence': {'converged': True},
                    'http': {'coverage': 'Complete sampled window', 'issues': [],
                             'content_mismatches': 0, 'samples': 10800},
                },
            })
            stages = monitor.current_case_stage_records(run, {'run': run.name, 'duration_seconds': 10800})
            self.assertEqual(stages['gitops_01_terminal']['status'], 'Passed')
            self.assertFalse(stages['project_baseline_complete'])

            raw_path = run / 'http-continuous.jsonl'
            raw_path.write_bytes(raw.replace(b'"scheduled_slot":10799', b'"scheduled_slot":10800'))
            raw_path.chmod(0o600)
            rejected = monitor.current_case_stage_records(run, {'run': run.name, 'duration_seconds': 10800})
            self.assertEqual(rejected['gitops_01_terminal']['status'], 'Pending')

    def test_active_attempt_stage_and_time_follow_validated_terminal_gitops01_result(self):
        with tempfile.TemporaryDirectory() as directory:
            project = Path(directory) / 'project'
            run, protocol, digest, _ = self._write_source_only_run(
                project / 'lab/private', with_prepared=True)
            self._write_new_http_attempt(run, protocol, digest, complete=True)
            self._write_case_stage_fixture(project, run)
            self._write_private(run / 'gitops-01-result.json', {
                'case': 'GITOPS-01', 'run': run.name, 'status': 'Passed',
                'evaluated_utc': '2026-11-13T00:34:16.074819+00:00', 'failures': [],
                'availability_verdict': 'Not graded', 'outage_sla_claimed': False,
                'evidence': {
                    'convergence': {'converged': True},
                    'http': {'coverage': 'Complete sampled window', 'issues': [],
                             'content_mismatches': 0, 'samples': 10800},
                },
            })
            marker = json.loads((run / 'first-mutation.json').read_text())
            self._write_private(run / 'topology-confirmation-result.json', {
                'confirmation_exit_code': 0, 'first_mutation_utc': marker['first_mutation_utc'],
                'confirmed_utc': '2026-11-12T20:50:00Z',
                'command_finished_utc': '2026-11-12T20:51:00Z',
                'interventions_during_topology': [],
            })
            self._write_private(run / 'topology-completion-verified.json', {
                'status': 'Observed within original convergence deadline',
                'first_mutation_utc': marker['first_mutation_utc'],
                'confirmed_utc': '2026-11-12T20:50:00Z',
                'converged_utc': '2026-11-12T20:55:00Z',
                'verified_utc': '2026-11-12T21:00:00Z',
                'within_original_1800_second_limit': True,
                'interventions_during_topology': [],
            })
            active = monitor.active_attempt_record(
                run, now_at=monitor.dt.datetime.fromisoformat('2026-11-13T00:35:00+00:00'))
            self.assertIn('GITOPS-01 passed', active['stage'])
            self.assertEqual(active['activity'], 'Historical terminal run; not active work')
            self.assertTrue(active['stage'].startswith('Recorded GitOps'))
            self.assertNotIn('Current GitOps', active['scope'])
            self.assertEqual(active['observed_at'], '2026-11-13T00:34:16.074819+00:00')
            self.assertNotIn('full observation pending', active['stage'])
            self.assertIn('12 other matrix cases remain unrun', active['scope'])
            self.assertIn('original GITOPS-02 v1 remains Blocked', active['scope'])
            self.assertFalse(active['case_stages']['project_baseline_complete'])

if __name__ == '__main__':
    unittest.main()
