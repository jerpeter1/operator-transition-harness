import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace

import start_serial_full_window as launcher


RUN = 'gitops-full-20261112-serial3h'


class FakeGuard:
    pid = 4321
    def __init__(self): self.exit = None
    def poll(self): return self.exit


class SerialFullWindowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.state = self.root / 'lab/private' / RUN
        self.state.mkdir(parents=True, mode=0o700)
        os.chmod(self.state, 0o700)
        self.write('run-protocol.json', {'run': RUN, 'duration_seconds': 10800})
        self.write('setup-window-retired.json', {'guard_exit_code': 0})
        self.write('setup-window-archive-intent.json', {'archived': True})
        self.write('prebaseline-parked.json', {'all_guests_off': True})
        self.write('host-binding.json', {'instance_id': 'i-test', 'instance_type': 'r7i.2xlarge'})
        self.write('ssh-binding.json', {'host': '203.0.113.10', 'user': 'ec2-user',
                    'host_key_alias': 'pin-alias', 'identity_file': '/private/key',
                    'known_hosts_file': '/private/known'})
        self.calls = []
        self.guard = FakeGuard()

    def write(self, name, value):
        path = self.state / name
        path.write_text(json.dumps(value))
        path.chmod(0o600)

    def fake_popen(self, args, **kwargs):
        self.calls.append(('guard', Path(args[1]).name))
        self.assert_guard_first(kwargs)
        return self.guard

    def assert_guard_first(self, kwargs):
        self.assertTrue(kwargs['start_new_session'])
        self.assertEqual(kwargs['stdin'], launcher.subprocess.DEVNULL)
        self.assertEqual(kwargs['env']['GITOPS_RUN_DIR'], str(self.state.resolve()))

    def fake_child(self, fail=None):
        def run(args, **kwargs):
            name = Path(args[1]).name
            self.calls.append(('child', name))
            self.assertEqual(kwargs['env']['GITOPS_PROJECT_ROOT'], str(self.root.resolve()))
            if name == 'start-host.py':
                window = {'instance_id': 'i-test', 'started_utc': '2026-11-12T20:00:00+00:00'}
                raw = (json.dumps(window, indent=2) + '\n').encode()
                (self.state / 'window.json').write_bytes(raw)
                (self.state / 'window.json').chmod(0o600)
                self.write('start-intent.json', {'instance_id': 'i-test'})
                self.write('aws-running.json', {'InstanceId': 'i-test', 'InstanceType': 'r7i.2xlarge',
                            'PublicIpAddress': '198.51.100.24', 'State': {'Name': 'running'}})
                self.write('full-window-guard-launch.json', {
                    'pid': self.guard.pid, 'process_start': 'fixture-start',
                    'window_sha256': hashlib.sha256(raw).hexdigest()})
            return SimpleNamespace(returncode=1 if name == fail else 0,
                                   stdout=name + ' stdout', stderr=name + ' stderr')
        return run

    def test_guard_starts_first_and_resume_phases_run_in_fixed_order(self):
        out = launcher.run_launch(self.root, self.state, verify=lambda p: self.assertEqual(p, self.state.resolve()),
            popen=self.fake_popen, run_child=self.fake_child(),
            process_identity=lambda pid: 'ps-lstart:fixture-start', sleep=lambda _: None)
        self.assertIs(out['guard'], self.guard)
        self.assertEqual(self.calls, [('guard', 'launch-full-window-guard.py')] +
                         [('child', name) for name, _ in launcher.PHASES])
        new = json.loads((self.state / 'ssh-binding.json').read_text())
        old = json.loads((self.state / 'ssh-binding-before-resume.json').read_text())['old_binding']
        self.assertEqual(new['host'], '198.51.100.24')
        self.assertEqual({k: v for k, v in new.items() if k != 'host'},
                         {k: v for k, v in old.items() if k != 'host'})
        self.assertEqual((self.state / 'full-window-guard-verified.json').stat().st_mode & 0o777, 0o600)
        self.assertTrue((self.state / 'serial-full-window-05-begin-full-baseline.stdout').exists())

    def test_existing_window_refuses_before_guard_or_child_start(self):
        self.write('window.json', {'instance_id': 'i-test'})
        with self.assertRaisesRegex(ValueError, 'already exists'):
            launcher.run_launch(self.root, self.state, verify=lambda _: None,
                                popen=self.fake_popen, run_child=self.fake_child())
        self.assertEqual(self.calls, [])
        self.assertFalse((self.state / launcher.INTENT).exists())
        (self.state / 'window.json').unlink()
        self.write('compute-final.json', {'host_state': 'stopped'})
        with self.assertRaisesRegex(ValueError, 'already exists'):
            launcher.run_launch(self.root, self.state, verify=lambda _: None,
                                popen=self.fake_popen, run_child=self.fake_child())
        self.assertEqual(self.calls, [])

    def test_unchanged_valid_public_ip_still_preserves_pinned_binding(self):
        self.write('ssh-binding.json', {'host': '198.51.100.24', 'user': 'ec2-user',
                    'host_key_alias': 'pin-alias', 'identity_file': '/private/key',
                    'known_hosts_file': '/private/known'})
        self.write('aws-running.json', {'InstanceId': 'i-test', 'InstanceType': 'r7i.2xlarge',
                    'PublicIpAddress': '198.51.100.24', 'State': {'Name': 'running'}})
        old = json.loads((self.state / 'ssh-binding.json').read_text())
        self.assertEqual(launcher._refresh_host(self.state, 'i-test'), '198.51.100.24')
        self.assertEqual(json.loads((self.state / 'ssh-binding.json').read_text()), old)
        receipt = json.loads((self.state / 'ssh-binding-before-resume.json').read_text())
        self.assertEqual(receipt['old_binding'], old)
        self.assertEqual((self.state / 'ssh-binding.json').stat().st_mode & 0o777, 0o600)

    def test_phase_failure_stops_sequence_and_leaves_guard_running(self):
        with self.assertRaisesRegex(RuntimeError, 'prepare-resumed-window.py'):
            launcher.run_launch(self.root, self.state, verify=lambda _: None,
                popen=self.fake_popen, run_child=self.fake_child('prepare-resumed-window.py'),
                process_identity=lambda pid: 'ps-lstart:fixture-start', sleep=lambda _: None)
        self.assertEqual(self.calls[-2:], [('child', 'start-host.py'), ('child', 'prepare-resumed-window.py')])
        self.assertIsNone(self.guard.poll())
        self.assertTrue((self.state / 'full-window-guard.stdout').exists())
        failed_log = self.state / 'serial-full-window-02-prepare-resumed-window.stdout'
        failed_err = self.state / 'serial-full-window-02-prepare-resumed-window.stderr'
        self.assertIn(b'prepare-resumed-window.py stdout', failed_log.read_bytes())
        self.assertIn(b'prepare-resumed-window.py stderr', failed_err.read_bytes())
        self.assertFalse((self.state / 'serial-full-window-03-qualify-kvm.log').exists())

    def test_source_graph_verification_failure_precedes_intent_and_guard(self):
        with self.assertRaisesRegex(ValueError, 'changed graph'):
            launcher.run_launch(self.root, self.state,
                verify=lambda _: (_ for _ in ()).throw(ValueError('changed graph')),
                popen=self.fake_popen, run_child=self.fake_child())
        self.assertEqual(self.calls, [])
        self.assertFalse((self.state / launcher.INTENT).exists())


if __name__ == '__main__':
    unittest.main()
