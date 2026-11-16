"""Focused /proc-fixture checks; not a live Linux-host qualification."""
import base64
import copy
import datetime as dt
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from lvms_data_probe import canonical, record_for
from lvms_observer_binding import bind_baseline, capture_process, revalidate_baseline, validate_capture


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


class OriginalObserverBindingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / 'source'
        self.source.mkdir()
        self.hashes = {}
        for name in ('lvms_io_observer.py', 'lvms_data_probe.py'):
            raw = ('bound source ' + name).encode()
            (self.source / name).write_bytes(raw)
            self.hashes[name] = sha(raw)
        self.observation = self.root / 'observation.jsonl'
        self.archive = self.root / 'archive.jsonl'
        self.receipt = self.root / 'baseline-observer-binding.json'
        self.started = dt.datetime(2026, 11, 16, 12, tzinfo=dt.timezone.utc)
        self.now = self.started + dt.timedelta(seconds=601)
        self.contract = {'run_id': 'lvms-full-20261116', 'duration_seconds': 10800, 'interval_seconds': 1,
                         'timeout_seconds': 5, 'max_in_flight': 6, 'sequence_offset': 0,
                         'observer_source_sha256': self.hashes['lvms_io_observer.py'],
                         'source_files_sha256': self.hashes}
        self.argv = ['/usr/bin/python3', '-u', str(self.source / 'lvms_io_observer.py'),
                     '--url', 'http://192.168.112.80:30080', '--run-id', self.contract['run_id'],
                     '--output', str(self.observation), '--duration', '10800', '--interval', '1',
                     '--timeout', '5', '--max-in-flight', '6', '--sequence-offset', '0']
        self.cmdline = b'\0'.join(part.encode() for part in self.argv) + b'\0'
        self.header = {'kind': 'start', 'schema': 'lvms-io-observation-v1', **self.contract,
                       'expected_slots': 10800, 'url': 'http://192.168.112.80:30080',
                       'started_at': self.started.isoformat(), 'source_sha256': self.hashes['lvms_io_observer.py'],
                       'process': {'pid': 123, 'proc_start_ticks': '777', 'boot_id': 'original-boot',
                                   'cmdline_sha256': sha(self.cmdline)}}
        samples = []
        archive = [{'kind': 'archive_start', 'schema': 'lvms-record-archive-v1',
                    'run_id': self.contract['run_id'], 'through_sequence': 600,
                    'captured_at': (self.now - dt.timedelta(seconds=1)).isoformat()}]
        for slot in range(600):
            raw = canonical(record_for(self.contract['run_id'], slot + 1))
            samples.append({'kind': 'sample', 'slot': slot, 'sequence': slot + 1,
                'scheduled_offset_seconds': slot, 'started_offset_seconds': slot + 0.01,
                'finished_offset_seconds': slot + 0.1, 'elapsed_seconds': 0.09,
                'started_at': (self.started + dt.timedelta(seconds=slot + 0.01)).isoformat(),
                'finished_at': (self.started + dt.timedelta(seconds=slot + 0.1)).isoformat(),
                'not_sent': False, 'status': 201, 'response_complete': True,
                'declared_content_length': str(len(raw)), 'error_kind': None, 'error': None,
                'request_sha256': sha(raw), 'acknowledged': True, 'content_matches': True,
                'response_body_base64': base64.b64encode(raw).decode(), 'response_sha256': sha(raw)})
            archive.append({'kind': 'file', 'name': f'record-{slot+1}.json', 'size': len(raw)+1,
                'body_base64': base64.b64encode(raw+b'\n').decode(), 'sha256': sha(raw+b'\n')})
        archive.append({'kind': 'archive_finish', 'run_id': self.contract['run_id'], 'through_sequence': 600,
                        'finished_at': self.now.isoformat(), 'complete': True, 'files': 600, 'errors': 0})
        self.events = [self.header, *samples]
        self.observation.write_bytes(b''.join(canonical(row)+b'\n' for row in self.events))
        self.observation.chmod(0o600)
        self.archive.write_bytes(b''.join(canonical(row)+b'\n' for row in archive))
        self.proc = self.root / 'proc'
        self.process = self.proc / '123'
        (self.process / 'fd').mkdir(parents=True)
        (self.process / 'fdinfo').mkdir()
        (self.process / 'stat').write_text('123 (worker name with spaces) ' + ' '.join(['S']+['0']*18+['777']))
        (self.process / 'cmdline').write_bytes(self.cmdline)
        (self.process / 'fd' / '3').symlink_to(self.observation)
        (self.process / 'fdinfo' / '3').write_text('pos:\t100\nflags:\t0100001\n')
        (self.proc / 'sys/kernel/random').mkdir(parents=True)
        (self.proc / 'sys/kernel/random/boot_id').write_text('original-boot\n')

    def captured(self):
        return capture_process(self.header, self.source, self.observation, self.proc)

    def validate(self, captured=None, header=None):
        return validate_capture(self.contract, header or self.header, captured or self.captured(),
                                self.source, self.observation, self.now)

    def bind(self):
        return bind_baseline(self.contract, self.observation, self.archive, self.source,
                             self.receipt, proc_root=self.proc, now=self.now)

    def test_linux_stat_with_spaces_and_original_open_evidence_are_bound(self):
        result = self.validate()
        self.assertEqual(result['pid'], 123)
        self.assertEqual(result['writable_observation_fds'], [3])

    def test_reused_pid_reboot_or_replaced_command_cannot_qualify(self):
        for field, value in (('proc_start_ticks', '888'), ('boot_id', 'new-boot'),
                             ('cmdline_sha256', '0'*64), ('state', 'Z'), ('state', 'T')):
            capture = self.captured()
            capture[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.validate(capture)

    def test_same_path_replaced_inode_cannot_qualify(self):
        original = self.root / 'old-observation'
        self.observation.rename(original)
        (self.process / 'fd' / '3').unlink()
        (self.process / 'fd' / '3').symlink_to(original)
        self.observation.write_bytes(original.read_bytes())
        self.observation.chmod(0o600)
        with self.assertRaises(ValueError):
            self.validate()

    def test_read_only_handle_cannot_stand_in_for_running_writer(self):
        (self.process / 'fdinfo' / '3').write_text('flags:\t0100000\n')
        with self.assertRaises(ValueError):
            self.validate()

    def test_changed_dependency_and_symlink_sources_are_rejected(self):
        (self.source / 'lvms_data_probe.py').write_bytes(b'changed')
        with self.assertRaises(ValueError):
            self.validate()
        original = self.source / 'lvms_data_probe.py'
        original.unlink()
        original.symlink_to(self.archive)
        with self.assertRaises(ValueError):
            self.captured()

    def test_duplicate_flags_or_new_clock_or_origin_are_rejected(self):
        for option, value in (('--duration', '7200'), ('--url', 'http://another-host'),
                              ('--output', str(self.root/'new-output')), ('--interval', '0.5')):
            capture = self.captured()
            capture['argv'][capture['argv'].index(option)+1] = value
            with self.subTest(option=option), self.assertRaises(ValueError):
                self.validate(capture)
        capture = self.captured()
        capture['argv'] += ['--duration', '10800']
        with self.assertRaises(ValueError):
            self.validate(capture)

    def test_full_baseline_is_recomputed_and_receipt_is_private_exclusive(self):
        result = self.bind()
        self.assertEqual(result['baseline']['assessment'], 'Observed')
        self.assertEqual(result['baseline']['counts']['successful_acknowledgements'], 600)
        self.assertEqual(self.receipt.stat().st_mode & 0o777, 0o600)
        original = self.receipt.read_bytes()
        with self.assertRaises(ValueError):
            self.bind()
        self.assertEqual(self.receipt.read_bytes(), original)

    def test_revalidation_reads_actual_process_and_raw_history_without_rewriting_marker(self):
        self.bind()
        original = self.receipt.read_bytes()
        result = revalidate_baseline(self.contract, self.observation, self.archive, self.source,
                                    self.receipt, proc_root=self.proc, now=self.now)
        self.assertEqual(result['baseline']['assessment'], 'Observed')
        self.assertEqual(self.receipt.read_bytes(), original)
        (self.process / 'stat').write_text('123 (reused pid) ' + ' '.join(['S']+['0']*18+['999']))
        with self.assertRaises(ValueError):
            revalidate_baseline(self.contract, self.observation, self.archive, self.source,
                                self.receipt, proc_root=self.proc, now=self.now)

    def test_revalidation_rejects_changed_history_archive_and_stale_receipt(self):
        self.bind()
        original = self.observation.read_bytes()
        self.observation.write_bytes(original.replace(b'"status":201', b'"status":503', 1))
        with self.assertRaises(ValueError):
            revalidate_baseline(self.contract, self.observation, self.archive, self.source,
                                self.receipt, proc_root=self.proc, now=self.now)
        self.observation.write_bytes(original)
        with self.assertRaises(ValueError):
            revalidate_baseline(self.contract, self.observation, self.archive, self.source,
                                self.receipt, proc_root=self.proc, now=self.now+dt.timedelta(seconds=301))
        self.archive.write_bytes(self.archive.read_bytes()+b'{}\n')
        with self.assertRaises(ValueError):
            revalidate_baseline(self.contract, self.observation, self.archive, self.source,
                                self.receipt, proc_root=self.proc, now=self.now)

    def test_failed_or_torn_baseline_never_writes_binding(self):
        self.observation.write_bytes(self.observation.read_bytes()[:-1])
        with self.assertRaises(ValueError):
            self.bind()
        self.assertFalse(self.receipt.exists())

    def test_stale_pvc_readback_cannot_write_binding(self):
        frames = [json.loads(line) for line in self.archive.read_bytes().splitlines()]
        frames[-1]['finished_at'] = (self.now-dt.timedelta(seconds=301)).isoformat()
        frames[0]['captured_at'] = (self.now-dt.timedelta(seconds=302)).isoformat()
        self.archive.write_bytes(b''.join(canonical(row)+b'\n' for row in frames))
        with self.assertRaises(ValueError):
            self.bind()
        self.assertFalse(self.receipt.exists())

    def test_natural_end_or_not_yet_started_never_qualifies_as_live(self):
        capture = self.captured()
        for offset in (-1, 10800):
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                validate_capture(self.contract, self.header, capture, self.source, self.observation,
                                 self.started+dt.timedelta(seconds=offset))


if __name__ == '__main__':
    unittest.main()
