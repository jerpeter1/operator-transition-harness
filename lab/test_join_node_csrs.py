import datetime as dt
import importlib.util
from pathlib import Path
import json
import tempfile
import types
import unittest

SPEC = importlib.util.spec_from_file_location('join_nodes', Path(__file__).with_name('join-node-csrs.py'))
JOIN = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(JOIN)


def nodes():
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    return {'items': [{'metadata': {'name': name, 'labels': {'node-role.kubernetes.io/control-plane': ''}},
                       'spec': {}, 'status': {'conditions': [
                           {'type': key, 'status': status, 'lastHeartbeatTime': now}
                           for key, status in [('Ready', 'True'), ('MemoryPressure', 'False'),
                                               ('DiskPressure', 'False'), ('PIDPressure', 'False')]]}}
                      for name in ['sno', 'master-1', 'master-2']]}


class JoinTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.clock = 0
        self.calls = []
        self.reply = nodes()
        class Refusal(Exception):
            pass
        self.approver = types.SimpleNamespace(Refusal=Refusal, TIMEOUT_SECONDS=15,
            load_json=lambda _: {}, validate_plan=lambda _: {}, safe_dns_subdomain=lambda _: True,
            main=self.validate, run=self.fake_run)

    def validate(self, argv):
        self.calls.append(argv)
        return 0

    def fake_run(self, argv, **kwargs):
        self.calls.append(argv)
        return json.dumps(self.reply)

    def sleep(self, seconds):
        self.clock += seconds

    def observe(self):
        return JOIN.observe(self.approver, self.root / 'plan', self.root / 'evidence', 'sno', False,
                            timeout=120, monotonic=lambda: self.clock, sleep=self.sleep)

    def test_read_only_join_is_bounded_and_never_provisions(self):
        result = self.observe()
        self.assertEqual(result['status'], 'Three nodes observed Ready')
        self.assertNotIn('--approve', self.calls[0])
        self.assertIn('--allow-empty', self.calls[0])
        self.assertEqual((self.root / 'evidence').stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.root / 'evidence/result.json').stat().st_mode & 0o777, 0o600)

    def test_timeout_records_blocker_at_fixed_cadence(self):
        self.reply = {'items': []}
        result = self.observe()
        self.assertEqual(result['status'], 'Blocked')
        self.assertEqual(result['polls'], 2)
        self.assertEqual(result['elapsed_seconds'], 120)

    def test_validator_refusal_stops_without_node_query(self):
        self.approver.main = lambda _: 2
        result = self.observe()
        self.assertEqual(result['status'], 'Blocked')
        self.assertEqual(self.calls, [])

    def test_failed_setup_has_no_api_or_approval_calls(self):
        def fail(_):
            raise ValueError('unbound pins')
        self.approver.validate_plan = fail
        with self.assertRaises(ValueError):
            self.observe()
        self.assertEqual(self.calls, [])
        self.assertFalse((self.root / 'evidence').exists())

    def test_existing_evidence_directory_refused_before_calls(self):
        (self.root / 'evidence').mkdir()
        with self.assertRaises(FileExistsError):
            self.observe()
        self.assertEqual(self.calls, [])

    def test_unexpected_identity_and_stale_nodes_do_not_pass(self):
        self.reply['items'][0]['metadata']['name'] = 'unexpected'
        self.assertEqual(self.observe()['status'], 'Blocked')
        stale = nodes()
        stale['items'][0]['status']['conditions'][0]['lastHeartbeatTime'] = '2020-01-01T00:00:00Z'
        self.assertFalse(JOIN.node_readiness(stale, ['sno', 'master-1', 'master-2'], dt.datetime.now(dt.timezone.utc)))

    def test_heartbeat_freshness_matches_snapshot_policy(self):
        now = dt.datetime(2026, 11, 11, 17, 0, tzinfo=dt.timezone.utc)
        for age, expected in [(300, True), (600, True), (600.001, False), (-1, False)]:
            with self.subTest(age=age):
                data = nodes()
                for node in data['items']:
                    node['status']['conditions'][0]['lastHeartbeatTime'] = (
                        now - dt.timedelta(seconds=age)).isoformat()
                self.assertEqual(JOIN.node_readiness(data, ['sno', 'master-1', 'master-2'], now), expected)

    def test_fresh_heartbeat_does_not_override_pressure_or_unschedulable(self):
        for field in ['unschedulable', 'pressure', 'not_ready']:
            with self.subTest(field=field):
                data = nodes()
                if field == 'unschedulable':
                    data['items'][0]['spec']['unschedulable'] = True
                elif field == 'pressure':
                    data['items'][0]['status']['conditions'][1]['status'] = 'True'
                else:
                    data['items'][0]['status']['conditions'][0]['status'] = 'False'
                self.assertFalse(JOIN.node_readiness(data, ['sno', 'master-1', 'master-2'], dt.datetime.now(dt.timezone.utc)))


if __name__ == '__main__':
    unittest.main()
