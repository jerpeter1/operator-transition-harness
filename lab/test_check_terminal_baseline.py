import base64
import datetime as dt
import hashlib
import importlib.util
import json
from pathlib import Path
import shutil
import tempfile
import unittest

from check_lvms_io_observation import evaluate
from lvms_data_probe import canonical, record_for


SOURCE = Path(__file__).with_name('lvms-policy-run-20261116') / 'check-terminal-baseline.py'
SPEC = importlib.util.spec_from_file_location('check_terminal_baseline', SOURCE)
terminal = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(terminal)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


class TerminalBaselineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name) / 'run'
        self.base.mkdir()
        self.source_dir = Path(self.temp.name) / 'source'
        self.source_dir.mkdir()
        local_lab = Path(__file__).parent
        for name in ('lvms_io_observer.py', 'lvms_data_probe.py', 'lvms_observer_binding.py',
                     'check_lvms_io_observation.py'):
            shutil.copyfile(local_lab / name, self.source_dir / name)
        self.run = 'lvms-full-20261116-policy1'
        self.started = dt.datetime(2026, 11, 16, 22, 21, 8, tzinfo=dt.timezone.utc)
        self.contract = {'run_id': self.run, 'duration_seconds': 10800,
            'interval_seconds': 1, 'timeout_seconds': 5, 'max_in_flight': 6,
            'sequence_offset': 0,
            'observer_source_sha256': sha((self.source_dir / 'lvms_io_observer.py').read_bytes()),
            'source_files_sha256': {
                name: sha((self.source_dir / name).read_bytes())
                for name in ('lvms_io_observer.py', 'lvms_data_probe.py')}}
        self.plan = {'run': self.run, 'nodes': [{'name': f'gobase_master_{i}'} for i in range(3)]}
        self.plan_raw = json.dumps(self.plan, sort_keys=True).encode()
        self.write_private('plan.json', self.plan_raw)
        self.contract_raw = json.dumps(self.contract, sort_keys=True).encode()
        self.write_private('primary-observation-contract.json', self.contract_raw)
        self.url = 'http://192.168.112.80:30112'
        argv = ['/usr/bin/python3', '-u', str(self.source_dir / 'lvms_io_observer.py'),
            '--url', self.url, '--run-id', self.run,
            '--output', str(self.base / 'primary-observation.jsonl'),
            '--duration', '10800', '--interval', '1', '--timeout', '5',
            '--max-in-flight', '6', '--sequence-offset', '0']
        self.process = {'pid': 501, 'proc_start_ticks': '8842', 'boot_id': 'original-host-boot',
            'cmdline_sha256': sha(b'\0'.join(x.encode() for x in argv) + b'\0'),
            'source_files_sha256': self.contract['source_files_sha256'],
            'evidence_identity': {'device': 66312, 'inode': 12345},
            'writable_observation_fds': [3]}
        self.header = {'kind': 'start', 'schema': 'lvms-io-observation-v1', 'run_id': self.run,
            'started_at': self.started.isoformat(), 'url': self.url, **self.contract,
            'expected_slots': 10800, 'source_sha256': self.contract['observer_source_sha256'],
            'source_files_sha256': self.contract['source_files_sha256'],
            'process': {k: self.process[k] for k in ('pid', 'proc_start_ticks', 'boot_id', 'cmdline_sha256')}}
        self.argv = argv
        self.samples, archive_files = [], []
        for slot in range(601):
            event, archived = self.sample(slot)
            self.samples.append(event)
            if slot < 600:
                archive_files.append(archived)
        baseline_prefix = b''.join(canonical(row) + b'\n' for row in [self.header, *self.samples[:600]])
        mutation_prefix = b''.join(canonical(row) + b'\n' for row in [self.header, *self.samples])
        baseline_at = self.started + dt.timedelta(seconds=601)
        mutation_at = self.started + dt.timedelta(seconds=610)
        finish_at = self.started + dt.timedelta(seconds=10800)
        footer = {'kind': 'finish', 'run_id': self.run, 'finished_at': finish_at.isoformat(),
            'natural_completion': True, 'elapsed_seconds': 10800, 'expected_slots': 10800,
            'recorded_slots': 10800, 'successful_acknowledgements': 10800,
            'failed_requests': 0, 'missed_slots': 0}
        full_observation = mutation_prefix + canonical(footer) + b'\n'
        self.write_private('primary-observation.jsonl', full_observation)
        observation_stat = (self.base / 'primary-observation.jsonl').stat()
        self.process['evidence_identity'] = {'device': observation_stat.st_dev,
                                             'inode': observation_stat.st_ino}
        archive_rows = [{'kind': 'archive_start', 'schema': 'lvms-record-archive-v1',
            'run_id': self.run, 'through_sequence': 600,
            'captured_at': (baseline_at - dt.timedelta(seconds=1)).isoformat()},
            *archive_files,
            {'kind': 'archive_finish', 'run_id': self.run, 'through_sequence': 600,
             'finished_at': baseline_at.isoformat(), 'complete': True, 'files': 600, 'errors': 0}]
        self.archive_raw = b''.join(canonical(row) + b'\n' for row in archive_rows)
        self.write_private('baseline-archive.jsonl', self.archive_raw)
        self.baseline_eval = evaluate(self.contract, baseline_prefix, self.archive_raw, baseline_slots=600)
        self.assertEqual(self.baseline_eval['assessment'], 'Observed')
        gate_sources = {name: sha((self.source_dir / name).read_bytes()) for name in
            ('lvms_observer_binding.py', 'check_lvms_io_observation.py', 'lvms_data_probe.py')}
        receipt = {'schema': 'lvms-baseline-observer-binding-v1', 'run_id': self.run,
            'observed_at': baseline_at.isoformat(),
            'contract_sha256': terminal.canonical_sha(self.contract),
            'observation_prefix_sha256': sha(baseline_prefix),
            'observation_prefix_bytes': len(baseline_prefix), 'archive_sha256': sha(self.archive_raw),
            'process': self.process, 'baseline': self.baseline_eval,
            'gate_sources_sha256': gate_sources}
        self.receipt_raw = json.dumps(receipt, sort_keys=True).encode()
        self.write_private('baseline-observer-binding.json', self.receipt_raw)
        launch = {'at': (self.started + dt.timedelta(seconds=1)).isoformat(),
            'process': self.process, 'command': argv}
        self.write_private('primary-observation-launch.json', json.dumps(launch, sort_keys=True).encode())
        marker = {'schema': 'lvms-first-mutation-v1', 'run': self.run,
            'plan_sha256': sha(self.plan_raw), 'first_mutation_utc': mutation_at.isoformat(),
            'baseline_receipt_filename': 'baseline-observer-binding.json',
            'baseline_receipt_sha256': sha(self.receipt_raw),
            'baseline_archive_filename': 'baseline-archive.jsonl',
            'baseline_archive_sha256': sha(self.archive_raw),
            'baseline_observed_utc': baseline_at.isoformat(),
            'main_observation_contract_sha256': sha(self.contract_raw),
            'main_observation_prefix_sha256': sha(mutation_prefix),
            'main_observation_prefix_bytes': len(mutation_prefix)}
        self.marker_raw = json.dumps(marker, sort_keys=True).encode()
        self.write_private('first-mutation.json', self.marker_raw)
        for index in (1, 2):
            intent = {'at': (mutation_at + dt.timedelta(seconds=1)).isoformat(),
                'index': index, 'run': self.run, 'plan_sha256': sha(self.plan_raw),
                'first_mutation_sha256': sha(self.marker_raw),
                'observer_process': self.process, 'applied': False}
            booted = {**intent, 'applied': True,
                'booted_utc': (mutation_at + dt.timedelta(seconds=1200 + index)).isoformat()}
            self.write_private(f'added-master-{index}-boot-intent.json',
                               json.dumps(intent, sort_keys=True).encode())
            self.write_private(f'added-master-{index}-booted.json',
                               json.dumps(booted, sort_keys=True).encode())

    def sample(self, slot):
        sequence = slot + 1
        body = canonical(record_for(self.run, sequence))
        event = {'kind': 'sample', 'slot': slot, 'sequence': sequence,
            'scheduled_offset_seconds': slot, 'started_offset_seconds': slot + 0.01,
            'finished_offset_seconds': slot + 0.1, 'elapsed_seconds': 0.09,
            'started_at': (self.started + dt.timedelta(seconds=slot + 0.01)).isoformat(),
            'finished_at': (self.started + dt.timedelta(seconds=slot + 0.1)).isoformat(),
            'not_sent': False, 'status': 201, 'response_complete': True,
            'declared_content_length': str(len(body)), 'error_kind': None, 'error': None,
            'request_sha256': sha(body), 'acknowledged': True, 'content_matches': True,
            'response_body_base64': base64.b64encode(body).decode(), 'response_sha256': sha(body)}
        archived_body = body + b'\n'
        archived = {'kind': 'file', 'name': f'record-{sequence}.json',
            'size': len(archived_body), 'body_base64': base64.b64encode(archived_body).decode(),
            'sha256': sha(archived_body)}
        return event, archived

    def write_private(self, name, raw):
        path = self.base / name
        path.write_bytes(raw)
        path.chmod(0o600)

    def test_terminal_baseline_reproduces_saved_prefix_and_marker_boot_bindings(self):
        result = terminal.verify_baseline(self.base, self.source_dir)
        self.assertEqual(result['baseline_assessment'], 'Observed')
        self.assertEqual(result['natural_finish']['elapsed_seconds'], 10800)
        self.assertEqual(set(result['added_boots']), {'1', '2'})
        self.assertEqual(result['assessment_scope'],
            'Baseline provenance only; not a terminal case verdict')

    def test_marker_derived_filename_traversal_refuses(self):
        marker_path = self.base / 'first-mutation.json'
        marker = json.loads(marker_path.read_bytes())
        marker['baseline_receipt_filename'] = '../baseline-observer-binding.json'
        self.write_private('first-mutation.json', json.dumps(marker).encode())
        with self.assertRaisesRegex(ValueError, 'safe direct filename'):
            terminal.verify_baseline(self.base, self.source_dir)

    def test_changed_saved_baseline_prefix_or_added_boot_marker_refuses(self):
        obs_path = self.base / 'primary-observation.jsonl'
        raw = obs_path.read_bytes()
        obs_path.write_bytes(raw.replace(b'"status":201', b'"status":202', 1))
        obs_path.chmod(0o600)
        with self.assertRaisesRegex(ValueError, 'prefix'):
            terminal.verify_baseline(self.base, self.source_dir)
        # Restore original observation and tamper one marker binding.
        obs_path.write_bytes(raw)
        obs_path.chmod(0o600)
        boot_path = self.base / 'added-master-2-booted.json'
        boot = json.loads(boot_path.read_bytes())
        boot['first_mutation_sha256'] = '0' * 64
        self.write_private(boot_path.name, json.dumps(boot).encode())
        with self.assertRaisesRegex(ValueError, 'boot evidence does not bind'):
            terminal.verify_baseline(self.base, self.source_dir)

    def test_identical_observation_bytes_on_replaced_inode_refuse(self):
        observation = self.base / 'primary-observation.jsonl'
        original = observation.read_bytes()
        preserved = self.base / 'original-inode'
        observation.rename(preserved)
        observation.write_bytes(original)
        observation.chmod(0o600)
        with self.assertRaisesRegex(ValueError, 'device/inode'):
            terminal.verify_baseline(self.base, self.source_dir)


if __name__ == '__main__':
    unittest.main()
