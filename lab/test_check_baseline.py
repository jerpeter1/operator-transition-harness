import datetime as dt
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


MODULE_PATH = Path(__file__).with_name('check-baseline.py')
SPEC = importlib.util.spec_from_file_location('check_baseline', MODULE_PATH)
CHECK_BASELINE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(CHECK_BASELINE)


DIGEST = 'sha256:' + 'a' * 64
NOW = dt.datetime(2026, 11, 4, 21, 0, tzinfo=dt.timezone.utc)


def conditions(*pairs):
    return [{'type': key, 'status': value} for key, value in pairs]


def healthy_snapshot():
    return {
        'nodes': {'items': [{
            'metadata': {'name': 'master-0'},
            'status': {'conditions': conditions(('Ready', 'True'))},
        }]},
        'clusterversion': {
            'status': {
                'desired': {'image': 'quay.io/example/release@' + DIGEST},
                'conditions': conditions(('Available', 'True'), ('Progressing', 'False'), ('Failing', 'False')),
            },
        },
        'clusteroperators': {'items': [{
            'metadata': {'name': 'example'},
            'status': {'conditions': conditions(('Available', 'True'), ('Progressing', 'False'), ('Degraded', 'False'))},
        }]},
        'machineconfigpools': {'items': [{
            'metadata': {'name': 'master'},
            'status': {'conditions': conditions(('Updated', 'True'), ('Updating', 'False'), ('Degraded', 'False'))},
        }]},
    }


class CheckBaselineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name)
        self.captures = healthy_snapshot()
        self.resources = list(self.captures)
        self.started = (NOW - dt.timedelta(seconds=30)).isoformat().replace('+00:00', 'Z')
        self.finished = (NOW - dt.timedelta(seconds=10)).isoformat().replace('+00:00', 'Z')
        self.write_snapshot()

    def tearDown(self):
        self.temp.cleanup()

    def write_snapshot(self):
        for name, value in self.captures.items():
            (self.directory / f'{name}.json').write_text(json.dumps(value))
        rows = ['resource\tstarted_utc\tfinished_utc\texit_code']
        rows.extend(f'{name}\t{self.started}\t{self.finished}\t0' for name in self.resources)
        (self.directory / 'capture.tsv').write_text('\n'.join(rows) + '\n')

    def evaluate(self, digest=DIGEST, max_age=600):
        return CHECK_BASELINE.evaluate(self.directory, digest, 1, NOW, max_age)

    def test_healthy_snapshot_passes(self):
        self.assertEqual([], self.evaluate())

    def test_invalid_digest_syntax_fails(self):
        failures = self.evaluate('sha256:not-a-digest')
        self.assertTrue(any('Expected digest' in failure for failure in failures))

    def test_duplicate_manifest_resource_fails(self):
        with (self.directory / 'capture.tsv').open('a') as handle:
            handle.write(f'nodes\t{self.started}\t{self.finished}\t0\n')
        failures = self.evaluate()
        self.assertTrue(any('nodes: duplicate capture manifest resource' == failure for failure in failures))

    def test_start_after_finish_fails(self):
        self.started = (NOW - dt.timedelta(seconds=5)).isoformat().replace('+00:00', 'Z')
        self.write_snapshot()
        failures = self.evaluate()
        self.assertTrue(any('nodes: start timestamp is after finish timestamp' == failure for failure in failures))

    def test_timezone_free_timestamp_fails(self):
        self.finished = (NOW - dt.timedelta(seconds=10)).replace(tzinfo=None).isoformat()
        self.write_snapshot()
        failures = self.evaluate()
        self.assertTrue(any('nodes: finish timestamp has no timezone' == failure for failure in failures))

    def test_future_and_stale_finished_timestamps_fail(self):
        self.finished = (NOW + dt.timedelta(seconds=1)).isoformat().replace('+00:00', 'Z')
        self.write_snapshot()
        self.assertTrue(any('nodes: finish timestamp is in the future' == failure for failure in self.evaluate()))
        self.finished = (NOW - dt.timedelta(seconds=601)).isoformat().replace('+00:00', 'Z')
        self.started = (NOW - dt.timedelta(seconds=602)).isoformat().replace('+00:00', 'Z')
        self.write_snapshot()
        self.assertTrue(any('nodes: capture is stale' == failure for failure in self.evaluate(max_age=600)))

    def test_non_object_item_fails_without_traceback(self):
        self.captures['nodes']['items'] = ['not-an-object']
        self.write_snapshot()
        failures = self.evaluate()
        self.assertTrue(any('nodes: item 0 must be an object' == failure for failure in failures))

    def test_invalid_items_container_fails_without_traceback(self):
        self.captures['nodes']['items'] = {'name': 'master-0'}
        self.write_snapshot()
        failures = self.evaluate()
        self.assertTrue(any('nodes: items must be an array' == failure for failure in failures))

    def test_invalid_status_and_conditions_shapes_fail_without_traceback(self):
        self.captures['nodes']['items'][0]['status'] = []
        self.captures['clusteroperators']['items'][0]['status']['conditions'] = [{'type': 'Available'}]
        self.write_snapshot()
        failures = self.evaluate()
        self.assertTrue(any('node master-0: status must be an object' == failure for failure in failures))
        self.assertTrue(any('operator example: condition 0 must have string type and status' == failure
                            for failure in failures))

    def test_non_object_condition_and_metadata_fail_without_traceback(self):
        self.captures['clusteroperators']['items'][0]['status']['conditions'] = [None]
        self.captures['machineconfigpools']['items'][0]['metadata'] = 'master'
        self.write_snapshot()
        failures = self.evaluate()
        self.assertTrue(any('operator example: condition 0 must be an object' == failure for failure in failures))
        self.assertTrue(any('pool item 0: metadata must be an object' == failure
                            for failure in failures))

    def test_malformed_cluster_version_nested_status_fails_without_traceback(self):
        self.captures['clusterversion']['status'] = []
        self.write_snapshot()
        failures = self.evaluate()
        self.assertTrue(any('ClusterVersion: status must be an object' == failure for failure in failures))


if __name__ == '__main__':
    unittest.main()
