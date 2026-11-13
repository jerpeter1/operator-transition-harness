import datetime as dt
import json
import os
from pathlib import Path
import tempfile
import unittest

import declared_guard_retirement as guard
from observation_protocol import make_protocol, protocol_sha256

NOW = dt.datetime(2026, 11, 12, 20, 0, tzinfo=dt.timezone.utc)
RUN = 'gitops-full-20261112-serial3h'


class GuardRetirementTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.p = self.root / 'lab/private' / RUN
        self.p.mkdir(parents=True, mode=0o700)
        source = self.root / 'repos/transition-readiness/lab/launch_declared_deadline.py'
        source.parent.mkdir(parents=True)
        source.write_text('# fixed initial launcher fixture\n')
        self.window = {'started_utc': NOW.isoformat(),
                       'deadline_utc': (NOW + dt.timedelta(minutes=225)).isoformat()}
        self.write('window.json', self.window)
        protocol = make_protocol(RUN, 10800)
        self.write('run-protocol.json', protocol)
        self.launch = {'run': RUN, 'pid': 1234, 'proc_start_string': 'fixture-start',
                       'started_utc': NOW.isoformat(), 'window_started_utc': NOW.isoformat(),
                       'deadline_utc': self.window['deadline_utc'],
                       'window_raw_sha256': guard.sha(self.p / 'window.json'),
                       'protocol_sha256': protocol_sha256(protocol),
                       'source_sha256': guard.sha(source)}
        self.write('initial-window-guard-launch.json', self.launch)
        self.live = lambda pid: 'fixture-start'
        self.gone = lambda pid: None

    def write(self, name, value):
        path = self.p / name
        path.write_text(json.dumps(value))
        path.chmod(0o600)

    def bind(self):
        return guard.bind_session(self.p, 14784, now=NOW + dt.timedelta(minutes=1), probe=self.live)

    def park(self):
        self.write('prebaseline-parked.json', {
            'window': self.window, 'all_guests_off': True, 'no_http_probe': True,
            'no_addition_mutation': True, 'observed_utc': (NOW + dt.timedelta(minutes=2)).isoformat()})
        self.write('compute-final.json', {'host_state': 'stopped', 'forced_shutdown': False,
                                         'observed_utc': (NOW + dt.timedelta(minutes=3)).isoformat()})

    def retired(self):
        self.bind()
        self.park()
        return guard.retire_session(self.p, 14784, 0, now=NOW + dt.timedelta(minutes=4), probe=self.gone)

    def test_actual_session_binds_only_to_the_original_live_process(self):
        with self.assertRaises(ValueError):
            guard.bind_session(self.p, 14784, now=NOW, probe=self.gone)
        bound = self.bind()
        self.assertEqual(bound['guard_session_id'], 14784)
        self.assertTrue(bound['live_identity_verified'])
        self.assertEqual((self.p / guard.BINDING).stat().st_mode & 0o777, 0o600)
        with self.assertRaises(FileExistsError):
            self.bind()

    def test_retirement_requires_gone_process_exact_session_and_zero_exit(self):
        self.bind()
        self.park()
        for session, code, probe in [(32951, 0, self.gone), (14784, 1, self.gone),
                                     (14784, False, self.gone), (14784, 0, self.live)]:
            with self.subTest(session=session, code=code), self.assertRaises(ValueError):
                guard.retire_session(self.p, session, code, now=NOW + dt.timedelta(minutes=4), probe=probe)
        self.assertFalse((self.p / 'setup-window-retired.json').exists())

    def test_valid_proof_returns_exact_bound_session(self):
        retired = self.retired()
        session = guard.validate_retired_guard(self.p, self.window, retired,
                                              NOW + dt.timedelta(minutes=5), probe=self.gone)
        self.assertEqual(session, 14784)
        self.assertEqual(retired['guard_session_binding_sha256'], guard.sha(self.p / guard.BINDING))
        self.assertEqual((self.p / 'setup-window-retired.json').stat().st_mode & 0o777, 0o600)

    def test_changed_launch_source_window_or_binding_fails_closed(self):
        retired = self.retired()
        for key in ['guard_launch_sha256', 'guard_source_sha256', 'old_window_sha256',
                    'guard_proc_start_string', 'protocol_sha256', 'guard_session_binding_sha256']:
            bad = dict(retired, **{key: 'changed'})
            with self.subTest(key=key), self.assertRaises(ValueError):
                guard.validate_retired_guard(self.p, self.window, bad,
                                              NOW + dt.timedelta(minutes=5), probe=self.gone)
        source = self.root / 'repos/transition-readiness/lab/launch_declared_deadline.py'
        source.write_text('# changed source\n')
        with self.assertRaises(ValueError):
            guard.validate_retired_guard(self.p, self.window, retired,
                                          NOW + dt.timedelta(minutes=5), probe=self.gone)

    def test_parked_proof_changes_and_started_case_are_rejected(self):
        retired = self.retired()
        final = guard.read(self.p / 'compute-final.json')
        self.write('compute-final.json', dict(final, forced_shutdown=True))
        with self.assertRaises(ValueError):
            guard.validate_retired_guard(self.p, self.window, retired,
                                          NOW + dt.timedelta(minutes=5), probe=self.gone)
        self.write('compute-final.json', final)
        self.write('first-mutation.json', {'started': True})
        with self.assertRaises(ValueError):
            guard.validate_retired_guard(self.p, self.window, retired,
                                          NOW + dt.timedelta(minutes=5), probe=self.gone)

    def test_unavailable_or_reused_process_identity_is_not_confused_with_live_owner(self):
        retired = self.retired()
        self.assertEqual(guard.validate_retired_guard(self.p, self.window, retired,
                         NOW + dt.timedelta(minutes=5), probe=lambda _: 'different-start'), 14784)
        def unavailable(_):
            raise ValueError('process observation unavailable')
        with self.assertRaises(ValueError):
            guard.validate_retired_guard(self.p, self.window, retired,
                                          NOW + dt.timedelta(minutes=5), probe=unavailable)


if __name__ == '__main__':
    unittest.main()
