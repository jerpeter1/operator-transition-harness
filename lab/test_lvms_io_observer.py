import base64
import http.server
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest

from lvms_io_observer import observe


class Handler(http.server.BaseHTTPRequestHandler):
    mode = 'echo'

    def do_PUT(self):
        raw = self.rfile.read(int(self.headers['Content-Length']))
        if self.mode == 'slow':
            time.sleep(0.06)
        code = 503 if self.mode == 'unavailable' else 201
        body = b'{}' if self.mode == 'corrupt' else raw
        self.send_response(code)
        if self.mode == 'disconnect':
            self.send_header('Content-Length', str(len(raw) + 100))
            self.end_headers()
            self.wfile.write(b'{')
            self.wfile.flush()
            self.close_connection = True
            return
        self.send_header('Content-Length', 'invalid' if self.mode == 'malformed-length' else str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


class ObserverTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'raw.jsonl'
        self.server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        Handler.mode = 'echo'
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.url = 'http://127.0.0.1:' + str(self.server.server_port)

    def run_observer(self, **kwargs):
        parameters = {'duration': 0.16, 'interval': 0.04, 'timeout': 0.3, 'max_in_flight': 6}
        parameters.update(kwargs)
        terminal = observe(self.url, 'case', self.path, **parameters)
        return terminal, [json.loads(line) for line in self.path.read_bytes().splitlines()]

    def test_fixed_clock_captures_all_durable_acknowledgements(self):
        terminal, rows = self.run_observer()
        self.assertTrue(terminal['natural_completion'])
        self.assertGreaterEqual(terminal['elapsed_seconds'], 0.16)
        self.assertEqual(terminal['successful_acknowledgements'], 4)
        self.assertEqual(sorted(r['slot'] for r in rows if r['kind'] == 'sample'), [0, 1, 2, 3])
        self.assertEqual(rows[0]['schema'], 'lvms-io-observation-v1')
        self.assertEqual(rows[-1]['kind'], 'finish')
        for row in rows[1:-1]:
            self.assertEqual(json.loads(base64.b64decode(row['response_body_base64']))['run_id'], 'case')

    def test_operator_interruptions_are_measured_without_fabricated_acknowledgements(self):
        Handler.mode = 'unavailable'
        terminal, rows = self.run_observer()
        self.assertEqual(terminal['failed_requests'], 4)
        self.assertEqual(terminal['successful_acknowledgements'], 0)
        self.assertTrue(all(r['status'] == 503 and not r['acknowledged'] for r in rows[1:-1]))

    def test_response_corruption_is_retained_for_independent_evaluation(self):
        Handler.mode = 'corrupt'
        _, rows = self.run_observer()
        self.assertTrue(all(r['status'] == 201 and not r['content_matches'] for r in rows[1:-1]))
        self.assertTrue(all(r['response_body_base64'] for r in rows[1:-1]))

    def test_slow_requests_overlap_instead_of_moving_the_schedule(self):
        Handler.mode = 'slow'
        terminal, rows = self.run_observer()
        self.assertEqual(terminal['recorded_slots'], 4)
        self.assertEqual(terminal['missed_slots'], 0)
        starts = sorted(r['started_offset_seconds'] for r in rows[1:-1])
        self.assertLess(starts[1] - starts[0], 0.06)

    def test_malformed_length_is_retained_without_ending_the_clock(self):
        Handler.mode = 'malformed-length'
        terminal, rows = self.run_observer()
        self.assertTrue(terminal['natural_completion'])
        self.assertEqual(terminal['successful_acknowledgements'], 0)
        self.assertTrue(all(r['error_kind'] == 'protocol' for r in rows[1:-1]))

    def test_existing_recording_is_never_overwritten(self):
        self.path.write_bytes(b'old evidence\n')
        with self.assertRaises(FileExistsError):
            self.run_observer()
        self.assertEqual(self.path.read_bytes(), b'old evidence\n')

    def test_mid_response_disconnect_does_not_terminate_the_observer_clock(self):
        Handler.mode = 'disconnect'
        terminal, rows = self.run_observer()
        self.assertTrue(terminal['natural_completion'])
        self.assertEqual(terminal['failed_requests'], 4)
        self.assertTrue(all(r['error'] for r in rows[1:-1]))


if __name__ == '__main__':
    unittest.main()
