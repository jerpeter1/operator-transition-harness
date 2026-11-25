import datetime as dt
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))
spec = importlib.util.spec_from_file_location('auto_update', ROOT / 'auto_update.py')
auto_update = importlib.util.module_from_spec(spec)
spec.loader.exec_module(auto_update)

BRIDGE = ROOT / 'tests' / 'worker-publish-receipts.mjs'
CONFIG = {
    'url': 'https://operator-lab-progress.red-hat-ente-1378.chatgpt.site',
    'write_token': 'local-test-only',
    'site_token': 'local-site-only',
}


class ExactResponse:
    def __init__(self, body):
        self.body = body.encode()

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class WorkerReceiptOpener:
    def __init__(self, responses):
        self.responses = list(responses)
        self.requests = []

    def open(self, request, timeout=None):
        self.requests.append(request)
        if not self.responses:
            raise AssertionError('unexpected extra HTTP request')
        return ExactResponse(self.responses.pop(0))


def worker_receipts(snapshot):
    completed = subprocess.run(
        ['node', str(BRIDGE)], input=json.dumps(snapshot), text=True,
        capture_output=True, timeout=15, check=True,
    )
    assert completed.stderr == '', completed.stderr
    return json.loads(completed.stdout)


def fresh_snapshot():
    now = dt.datetime.now(dt.timezone.utc).isoformat()
    return {
        'schema_version': 2,
        'revision': 'publish-contract-' + now,
        'generated_at': now,
        'mode': 'automatic-feed',
        'host': {'state': 'stopped', 'observed_at': now},
        'tasks': [],
        'operators': [],
        'transitions': {'total': 15, 'completed': 0},
    }


class PublishContractTests(unittest.TestCase):
    def setUp(self):
        self.receipts = worker_receipts(fresh_snapshot())
        self.snapshot = self.receipts['snapshot']

    def run_publish(self, put_body, get_body):
        opener = WorkerReceiptOpener([put_body, get_body])
        handlers = []

        def build_opener(handler):
            handlers.append(handler)
            return opener

        with patch.object(auto_update.urllib.request, 'build_opener', side_effect=build_opener):
            auto_update.publish(self.snapshot, CONFIG)
        return opener, handlers

    def test_real_worker_put_and_get_receipts_flow_through_auto_update(self):
        receipts = self.receipts
        self.assertEqual(receipts['put']['status'], 200)
        self.assertEqual(json.loads(receipts['put']['body']), {'revision': self.snapshot['revision']})
        self.assertEqual(receipts['get']['status'], 200)

        opener, handlers = self.run_publish(receipts['put']['body'], receipts['get']['body'])
        self.assertEqual(len(opener.requests), 2)
        self.assertEqual(opener.requests[0].get_method(), 'PUT')
        self.assertEqual(opener.requests[1].get_method(), 'GET')
        self.assertEqual(json.loads(opener.requests[0].data.decode()), self.snapshot)
        self.assertEqual(opener.requests[0].headers.get('Authorization'), 'Bearer local-test-only')
        self.assertEqual(opener.requests[0].headers.get('Oai-sites-authorization'), 'Bearer local-site-only')
        self.assertEqual(len(handlers), 1)
        for handler in handlers:
            self.assertIsNone(handler.redirect_request('unused', 'unused', 'unused'))

    def test_real_worker_readback_tampering_is_rejected(self):
        receipts = self.receipts
        readback = json.loads(receipts['get']['body'])
        readback['review']['status'] = 'tampered read-back'
        with self.assertRaisesRegex(ValueError, 'read-back mismatch'):
            self.run_publish(receipts['put']['body'], json.dumps(readback))

    def test_missing_put_revision_is_rejected(self):
        receipts = self.receipts
        put = json.loads(receipts['put']['body'])
        put.pop('revision')
        with self.assertRaisesRegex(ValueError, 'PUT receipt revision mismatch'):
            self.run_publish(json.dumps(put), receipts['get']['body'])


if __name__ == '__main__':
    unittest.main()
