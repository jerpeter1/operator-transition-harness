import http.client
import json
import os
from pathlib import Path
import stat
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import lvms_data_probe
import lvms_io_server as io_server


RUN_ID = "lvms-primary-test"


class RunningServer:
    def __init__(self, directory, run_id=RUN_ID):
        self.server = io_server.build_server(directory, run_id, host="127.0.0.1", port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    @property
    def base(self):
        host, port = self.server.server_address
        return f"http://{host}:{port}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)


class LVMSIOServerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.directory = Path(self.temp.name) / "pvc"
        self.directory.mkdir()
        self.running = RunningServer(self.directory)

    def tearDown(self):
        self.running.close()
        self.temp.cleanup()

    def request(self, method, path, body=None, *, base=None, headers=None):
        request = Request((base or self.running.base) + path, data=body,
                          headers=headers or {}, method=method)
        try:
            with urlopen(request, timeout=2) as response:
                return response.status, response.read()
        except HTTPError as error:
            return error.code, error.read()

    def put(self, slot, *, record=None):
        value = record or lvms_data_probe.record_for(RUN_ID, slot)
        return self.request("PUT", f"/records/{slot}", lvms_data_probe.canonical(value))

    def test_put_ack_follows_file_and_directory_fsync_and_returns_record(self):
        events = []
        real_fsync = os.fsync

        def observed_fsync(fd):
            mode = os.fstat(fd).st_mode
            events.append("dir-fsync" if stat.S_ISDIR(mode) else "file-fsync")
            return real_fsync(fd)

        class OrderedHandler(io_server.make_handler(self.directory, RUN_ID)):
            def _send_json(self, status, value, **kwargs):
                if status in (200, 201):
                    events.append("ack")
                return super()._send_json(status, value, **kwargs)

        server = io_server.ThreadingHTTPServer(("127.0.0.1", 0), OrderedHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            host, port = server.server_address
            with mock.patch.object(io_server.os, "fsync", side_effect=observed_fsync):
                status, body = self.request("PUT", "/records/1",
                                            lvms_data_probe.canonical(lvms_data_probe.record_for(RUN_ID, 1)),
                                            base=f"http://{host}:{port}")
            self.assertEqual(status, 201)
            self.assertEqual(json.loads(body), lvms_data_probe.record_for(RUN_ID, 1))
            self.assertLess(events.index("file-fsync"), events.index("dir-fsync"))
            self.assertLess(events.index("dir-fsync"), events.index("ack"))
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)

    def test_retry_is_idempotent_and_never_overwrites_corruption(self):
        self.assertEqual(self.put(2)[0], 201)
        self.assertEqual(self.put(2)[0], 200)
        record_path = self.directory / "record-2.json"
        record_path.write_bytes(b"corrupt\n")
        self.assertEqual(self.put(2)[0], 409)
        self.assertEqual(record_path.read_bytes(), b"corrupt\n")

    def test_concurrent_same_slot_requests_publish_one_immutable_record(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            statuses = list(pool.map(lambda _index: self.put(7)[0], range(8)))
        self.assertEqual(statuses.count(201), 1)
        self.assertEqual(statuses.count(200), 7)
        raw = (self.directory / "record-7.json").read_bytes()
        self.assertEqual(raw, lvms_data_probe.canonical(lvms_data_probe.record_for(RUN_ID, 7)) + b"\n")

    def test_get_reads_disk_and_fails_missing_or_corrupt_records(self):
        status, _ = self.request("GET", "/records/9")
        self.assertEqual(status, 404)
        self.assertEqual(self.put(3)[0], 201)
        status, body = self.request("GET", "/records/3")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), lvms_data_probe.record_for(RUN_ID, 3))
        (self.directory / "record-3.json").write_text("{}\n")
        status, _ = self.request("GET", "/records/3")
        self.assertEqual(status, 409)

    def test_restart_serves_record_from_same_directory(self):
        expected = lvms_data_probe.record_for(RUN_ID, 4)
        self.assertEqual(self.put(4)[0], 201)
        self.running.close()
        self.running = RunningServer(self.directory)
        status, body = self.request("GET", "/records/4")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body), expected)

    def test_rejects_wrong_run_body_oversize_and_path_injection(self):
        wrong = lvms_data_probe.record_for("some-other-run", 5)
        self.assertEqual(self.put(5, record=wrong)[0], 400)
        status, _ = self.request("PUT", "/records/6", b"x" * (io_server.MAX_REQUEST_BYTES + 1))
        self.assertEqual(status, 413)
        connection = http.client.HTTPConnection(*self.running.server.server_address, timeout=2)
        try:
            connection.request("GET", "/records/../outside")
            response = connection.getresponse()
            response.read()
            self.assertEqual(response.status, 404)
        finally:
            connection.close()
        self.assertFalse((Path(self.temp.name) / "outside").exists())

    def test_health_checks_existing_directory_and_slots_are_bounded(self):
        status, body = self.request("GET", "/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["status"], "ready")
        self.assertEqual(self.request("GET", f"/records/{io_server.MAX_SLOT + 1}")[0], 404)
        self.assertEqual(list(self.directory.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
