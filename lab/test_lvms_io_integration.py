"""Exercise the actual HTTP service, observer, read-only archive and verifier."""
import io
import hashlib
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest

from check_lvms_io_observation import evaluate
import lvms_io_observer
from lvms_io_observer import observe
from lvms_io_server import build_server
from lvms_record_archive import archive


class IOIntegrationTests(unittest.TestCase):
    def test_original_observer_survives_service_restart_and_verifies_acknowledged_bytes(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            data = root / 'data'
            data.mkdir()
            output = root / 'observation.jsonl'
            run = 'restart-integration'
            server = build_server(data, run, host='127.0.0.1', port=0)
            port = server.server_port
            service = threading.Thread(target=lambda: server.serve_forever(poll_interval=0.005), daemon=True)
            service.start()
            errors = []
            def observing():
                try:
                    observe(f'http://127.0.0.1:{port}', run, output, 1.2, interval=0.03, timeout=0.1)
                except BaseException as exc:
                    errors.append(exc)
            observer = threading.Thread(target=observing)
            observer.start()
            try:
                limit = time.monotonic() + 1
                while len(list(data.glob('record-*.json'))) < 3 and time.monotonic() < limit:
                    time.sleep(0.005)
                self.assertGreaterEqual(len(list(data.glob('record-*.json'))), 3)
                server.shutdown()
                service.join(timeout=1)
                server.server_close()
                # Intentional outage in this local test, not a lab intervention.
                time.sleep(0.15)
                server = build_server(data, run, host='127.0.0.1', port=port)
                service = threading.Thread(target=lambda: server.serve_forever(poll_interval=0.005), daemon=True)
                service.start()
                observer.join(timeout=4)
                self.assertFalse(observer.is_alive())
                self.assertEqual(errors, [])
                captured = io.StringIO()
                self.assertEqual(archive(data, run, captured), 0)
                contract = {'run_id': run, 'duration_seconds': 1.2, 'interval_seconds': 0.03,
                            'observer_source_sha256': hashlib.sha256(Path(lvms_io_observer.__file__).read_bytes()).hexdigest()}
                result = evaluate(contract, output.read_bytes(), captured.getvalue().encode())
                self.assertEqual(result['assessment'], 'Observed', result)
                self.assertGreater(result['counts']['failed_requests'], 0)
                acks = result['acknowledged_sequences']
                self.assertLessEqual(min(acks), 3)
                self.assertGreater(max(acks), 30)
                frames = [json.loads(line) for line in output.read_bytes().splitlines()]
                self.assertEqual(sum(f['kind'] == 'start' for f in frames), 1)
                self.assertGreaterEqual(frames[-1]['elapsed_seconds'], 1.2)
                # Independent post-window data loss must fail with the same witness.
                (data / f'record-{acks[0]}.json').unlink()
                lost = io.StringIO()
                archive(data, run, lost)
                result = evaluate(contract, output.read_bytes(), lost.getvalue().encode())
                self.assertEqual(result['assessment'], 'Failed', result)
            finally:
                server.shutdown()
                server.server_close()
                service.join(timeout=1)
                observer.join(timeout=4)


if __name__ == '__main__':
    unittest.main()
