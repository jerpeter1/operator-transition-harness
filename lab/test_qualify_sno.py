"""Prerequisite verdicts from synthetic, timestamped collector snapshots."""
import copy
import datetime as dt
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

BASE_SPEC = importlib.util.spec_from_file_location('test_check_baseline', Path(__file__).with_name('test_check_baseline.py'))
BASE = importlib.util.module_from_spec(BASE_SPEC)
BASE_SPEC.loader.exec_module(BASE)
DIGEST, NOW, healthy_snapshot = BASE.DIGEST, BASE.NOW, BASE.healthy_snapshot

SPEC = importlib.util.spec_from_file_location('qualify_sno', Path(__file__).with_name('qualify-sno.py'))
QUALIFY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(QUALIFY)
VERSION = '5.1.0-test'


def fixture():
    captures = healthy_snapshot()
    version = captures['clusterversion']
    version['spec'] = {'clusterID': 'test-cluster'}
    version['status']['desired']['version'] = VERSION
    version['status']['history'] = [dict(version['status']['desired'], state='Completed')]
    node = captures['nodes']['items'][0]
    node['metadata']['labels'] = {'node-role.kubernetes.io/control-plane': ''}
    node['spec'] = {}
    ready = next(condition for condition in node['status']['conditions'] if condition['type'] == 'Ready')
    ready['lastHeartbeatTime'] = (NOW - dt.timedelta(seconds=10)).isoformat().replace('+00:00', 'Z')
    node['status']['conditions'].extend({'type': key, 'status': 'False'}
                                        for key in ('MemoryPressure', 'DiskPressure', 'PIDPressure'))
    captures['infrastructure'] = {'spec': {'platformSpec': {'type': 'None'}}, 'status': {
        'infrastructureName': 'test-infra', 'controlPlaneTopology': 'SingleReplica',
        'infrastructureTopology': 'SingleReplica'}}
    captures['featuregates'] = {'spec': {'featureSet': 'DevPreviewNoUpgrade'}, 'status': {
        'featureGates': [{'version': VERSION, 'enabled': [{'name': 'MutableTopology'}], 'disabled': []}]}}
    captures['network'] = {key: {'networkType': 'OVNKubernetes'} for key in ('spec', 'status')}
    return captures


class QualifySnoTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)

    def evaluate(self, captures=None, bad_row=None, duplicate=None):
        captures = fixture() if captures is None else captures
        rows = ['resource\tstarted_utc\tfinished_utc\texit_code']
        for name, data in captures.items():
            (self.directory / f'{name}.json').write_text(json.dumps(data))
            row = f'{name}\t2026-11-04T20:59:30Z\t2026-11-04T20:59:50Z\t0'
            if bad_row and name == bad_row[0]:
                row = bad_row[1]
            rows.append(row)
            if name == duplicate:
                rows.append(row)
        (self.directory / 'capture.tsv').write_text('\n'.join(rows) + '\n')
        return QUALIFY.evaluate(self.directory, DIGEST, NOW)

    def test_healthy_identity_and_limited_scope(self):
        result = self.evaluate()
        self.assertTrue(result['snapshot_prerequisites_pass'], result)
        self.assertEqual({'clusterID': 'test-cluster', 'infraName': 'test-infra'}, result['identity'])
        self.assertIn('Does not qualify host capacity', result['scope'])

    def test_capture_failures(self):
        for resource in ('infrastructure', 'featuregates', 'network'):
            for start, finish, code in [('20:40:00', '20:40:01', '0'),
                                         ('20:59:30', '20:59:50', '1')]:
                with self.subTest(resource=resource, code=code):
                    row = f'{resource}\t2026-11-04T{start}Z\t2026-11-04T{finish}Z\t{code}'
                    self.assertFalse(self.evaluate(bad_row=(resource, row))['snapshot_prerequisites_pass'])
            self.assertFalse(self.evaluate(duplicate=resource)['snapshot_prerequisites_pass'])
            captures = fixture()
            del captures[resource]
            self.assertFalse(self.evaluate(captures)['snapshot_prerequisites_pass'])

    def test_ready_heartbeat_must_be_recent_timezone_aware_and_not_future(self):
        for heartbeat, expected_failure in [
                ((NOW - dt.timedelta(seconds=601)).isoformat(), 'Ready lastHeartbeatTime is stale'),
                ((NOW + dt.timedelta(seconds=1)).isoformat(), 'Ready lastHeartbeatTime is in the future'),
                ('2026-11-04T20:59:50', 'Ready lastHeartbeatTime needs a timezone')]:
            with self.subTest(heartbeat=heartbeat):
                captures = fixture()
                ready = next(condition for condition in captures['nodes']['items'][0]['status']['conditions']
                             if condition['type'] == 'Ready')
                ready['lastHeartbeatTime'] = heartbeat
                result = self.evaluate(captures)
                self.assertFalse(result['snapshot_prerequisites_pass'])
                self.assertTrue(any(expected_failure in failure for failure in result['failures']), result)

        captures = fixture()
        ready = next(condition for condition in captures['nodes']['items'][0]['status']['conditions']
                     if condition['type'] == 'Ready')
        del ready['lastHeartbeatTime']
        result = self.evaluate(captures)
        self.assertFalse(result['snapshot_prerequisites_pass'])
        self.assertTrue(any('lastHeartbeatTime' in failure for failure in result['failures']), result)

    def test_semantic_defects(self):
        changes = [
            ('featuregates', ('status', 'featureGates', 0, 'version'), 'wrong'),
            ('featuregates', ('status', 'featureGates', 0, 'enabled'), []),
            ('featuregates', ('status', 'featureGates', 0, 'disabled'), [{'name': 'MutableTopology'}]),
            ('featuregates', ('spec', 'featureSet'), 'Default'),
            ('network', ('status', 'networkType'), 'Other'),
            ('infrastructure', ('spec', 'platformSpec', 'type'), 'AWS'),
            ('infrastructure', ('status', 'controlPlaneTopology'), 'HighlyAvailable'),
            ('infrastructure', ('status', 'infrastructureTopology'), 'HighlyAvailable'),
            ('clusterversion', ('status', 'history', 0, 'state'), 'Partial'),
            ('clusterversion', ('status', 'history', 0, 'image'), 'wrong@sha256:' + 'b' * 64),
            ('clusterversion', ('status', 'history', 0, 'version'), 'wrong'),
            ('clusterversion', ('status', 'desired', 'version'), ''),
            ('nodes', ('items', 0, 'metadata', 'labels'), {}),
            ('nodes', ('items', 0, 'spec', 'unschedulable'), True),
            ('nodes', ('items', 0, 'status', 'conditions', 0, 'status'), 'False'),
            ('nodes', ('items', 0, 'status', 'conditions', 1, 'status'), 'True'),
        ]
        for resource, path, value in changes:
            with self.subTest(resource=resource, path=path):
                captures = fixture()
                parent = captures[resource]
                for part in path[:-1]:
                    parent = parent[part]
                parent[path[-1]] = value
                self.assertFalse(self.evaluate(captures)['snapshot_prerequisites_pass'])

    def test_malformed_shapes_fail_closed(self):
        for resource in fixture():
            for value in (None, [], 'invalid'):
                with self.subTest(resource=resource, value=value):
                    captures = fixture()
                    captures[resource] = value
                    self.assertFalse(self.evaluate(captures)['snapshot_prerequisites_pass'])
        captures = fixture()
        captures['nodes']['items'][0]['status']['conditions'].append(
            copy.deepcopy(captures['nodes']['items'][0]['status']['conditions'][0]))
        self.assertFalse(self.evaluate(captures)['snapshot_prerequisites_pass'])


if __name__ == '__main__':
    unittest.main()
