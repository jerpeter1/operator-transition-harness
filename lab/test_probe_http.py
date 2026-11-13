import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SPEC = importlib.util.spec_from_file_location('probe_http', Path(__file__).with_name('probe-http.py'))
PROBE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PROBE)


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == '/redirect':
            self.send_response(302)
            self.send_header('Location', '/ok')
        else:
            self.send_response(200 if self.path == '/ok' else 503)
        self.end_headers()
        self.wfile.write(b'pinned-workload')

    def log_message(self, *args):
        pass


class ProbeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f'http://127.0.0.1:{cls.server.server_port}'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def test_expected_body_and_status(self):
        digest = hashlib.sha256(b'pinned-workload').hexdigest()
        self.assertTrue(PROBE.sample(self.url + '/ok', 1, expected_sha256=digest)['ok'])
        self.assertFalse(PROBE.sample(self.url + '/ok', 1, expected_sha256='a' * 64)['ok'])
        self.assertFalse(PROBE.sample(self.url + '/unavailable', 1)['ok'])
        self.assertFalse(PROBE.sample(self.url + '/redirect', 1)['ok'])

    def test_recording_is_private_and_will_not_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'probe.jsonl'
            result = PROBE.run(self.url + '/ok', output, .12, .05, .5)
            rows = [json.loads(line) for line in output.read_text().splitlines()]
            self.assertEqual(rows[0]['type'], 'start')
            self.assertEqual(rows[-1]['type'], 'summary')
            self.assertGreater(result['samples'], 0)
            self.assertEqual(result['failed_samples'], 0)
            self.assertEqual(output.stat().st_mode & 0o777, 0o600)
            before = output.read_bytes()
            with self.assertRaises(FileExistsError):
                PROBE.run(self.url + '/ok', output, .1, .05, .5)
            self.assertEqual(output.read_bytes(), before)

    def test_failed_request_is_observation_not_a_passing_sample(self):
        self.assertFalse(PROBE.sample('http://127.0.0.1:1/unavailable', .1)['ok'])

    def test_invalid_inputs_do_not_create_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / 'probe.jsonl'
            for url, duration in [('file:///etc/passwd', 1), (self.url + '/?token=private', 1),
                                  (self.url, float('nan')), (self.url, 0)]:
                with self.subTest(url=url, duration=duration), self.assertRaises(ValueError):
                    PROBE.run(url, output, duration, 1, 1)
                self.assertFalse(output.exists())


if __name__ == '__main__':
    unittest.main()
