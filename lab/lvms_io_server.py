#!/usr/bin/env python3
"""PVC-backed, immutable HTTP records for a fixed LVMS observation run.

Each accepted PUT is acknowledged only after the exact deterministic record
has been written, fsynced, published without replacement, and the data
directory fsynced. HTTP acknowledgements still need an independent host-side
collector if they are to serve as external witness evidence.
"""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import re
import socketserver
import sys
import tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from lvms_data_probe import canonical, fsync_directory, record_for, write_all


MAX_REQUEST_BYTES = 8192
MAX_SLOT = 2147483647
SLOT_PATH = re.compile(r"^/records/([1-9][0-9]*)$")


class LVMSHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64


def utc_now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _record_path(data_dir, slot):
    return Path(data_dir) / f"record-{slot}.json"


def _slot_from_path(path):
    match = SLOT_PATH.fullmatch(path)
    if match is None:
        return None
    slot = int(match.group(1))
    return slot if slot <= MAX_SLOT else None


def _read_valid_record(path, run_id, slot):
    try:
        raw = Path(path).read_bytes()
        record = json.loads(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None, None
    expected = record_for(run_id, slot)
    if not isinstance(record, dict) or record != expected or raw != canonical(expected) + b"\n":
        return raw, None
    return raw, expected


def _store_record(data_dir, run_id, slot, raw):
    """Create an immutable slot file; return ``created`` or ``existing``."""
    directory = Path(data_dir)
    final_path = _record_path(directory, slot)
    expected = record_for(run_id, slot)
    expected_raw = canonical(expected) + b"\n"
    if raw != expected_raw:
        raise ValueError("request body does not match deterministic record")

    fd, temporary = tempfile.mkstemp(prefix=f".{slot}.", suffix=".tmp", dir=str(directory))
    try:
        os.fchmod(fd, 0o600)
        write_all(fd, expected_raw)
        os.fsync(fd)
        os.close(fd)
        fd = -1
        try:
            # Linking a same-directory temporary publishes atomically and
            # fails if the immutable final name already exists.
            os.link(temporary, final_path)
        except FileExistsError:
            existing_raw, existing_record = _read_valid_record(final_path, run_id, slot)
            if existing_record is None:
                raise FileExistsError("slot already exists with different or corrupt contents")
            if existing_raw != expected_raw:
                raise FileExistsError("slot already exists with different contents")
            existing_fd = os.open(str(final_path), os.O_RDONLY)
            try:
                os.fsync(existing_fd)
            finally:
                os.close(existing_fd)
            fsync_directory(directory)
            return "existing"
        fsync_directory(directory)
        return "created"
    finally:
        if fd >= 0:
            os.close(fd)
        try:
            os.unlink(temporary)
            fsync_directory(directory)
        except FileNotFoundError:
            pass


def make_handler(data_dir, run_id, *, request_timeout=5):
    """Build a request handler bound to one PVC directory and immutable run ID."""
    directory = Path(data_dir)

    class LVMSIOHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def setup(self):
            super().setup()
            self.connection.settimeout(request_timeout)

        def log_message(self, fmt, *args):
            message = fmt % args
            print(f"{utc_now()} client={self.client_address[0]} {message}",
                  file=sys.stderr, flush=True)

        def _send_json(self, status, value, *, body=None):
            payload = body if body is not None else canonical(value) + b"\n"
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(payload)
                self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, socketserver.socket.timeout):
                # The durable record remains available to a later retry/read.
                pass

        def _send_error(self, status, problem):
            self._send_json(status, {"error": problem, "observed_at": utc_now()})

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/health":
                try:
                    info = directory.stat()
                    ready = directory.is_dir() and os.access(directory, os.R_OK | os.W_OK | os.X_OK)
                except OSError:
                    ready = False
                    info = None
                if not ready:
                    self._send_error(503, "data directory is not ready")
                    return
                self._send_json(200, {"status": "ready", "run_id": run_id,
                                      "observed_at": utc_now()})
                return
            slot = _slot_from_path(path)
            if slot is None:
                self._send_error(404, "not found")
                return
            target = _record_path(directory, slot)
            if not target.exists():
                self._send_error(404, "record not found")
                return
            raw, record = _read_valid_record(target, run_id, slot)
            if record is None:
                self._send_error(409, "stored record is corrupt or mismatched")
                return
            # Send the canonical bytes read from the PVC, not reconstructed
            # process memory, as the authoritative response.
            self._send_json(200, record, body=raw)

        def do_PUT(self):
            path = urlsplit(self.path).path
            slot = _slot_from_path(path)
            if slot is None:
                self._send_error(404, "not found")
                return
            length_header = self.headers.get("Content-Length")
            if length_header is None or not re.fullmatch(r"[0-9]+", length_header):
                self._send_error(411, "valid Content-Length is required")
                return
            length = int(length_header)
            if length <= 0:
                self._send_error(400, "empty request body")
                return
            if length > MAX_REQUEST_BYTES:
                self._send_error(413, "request body exceeds limit")
                return
            try:
                body = self.rfile.read(length)
            except (OSError, socketserver.socket.timeout):
                self._send_error(408, "request body read timed out")
                return
            if len(body) != length:
                self._send_error(400, "request body is incomplete")
                return
            try:
                requested = json.loads(body)
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send_error(400, "request body is not JSON")
                return
            expected = record_for(run_id, slot)
            if requested != expected:
                self._send_error(400, "request run or deterministic record mismatch")
                return
            try:
                stored = _store_record(directory, run_id, slot, canonical(requested) + b"\n")
            except FileExistsError as exc:
                self._send_error(409, str(exc))
                return
            except (OSError, ValueError) as exc:
                self._send_error(500, f"durable write failed: {type(exc).__name__}")
                return
            # The observer records receipt time and response status externally;
            # this body is the immutable PVC record for independent comparison.
            status = 201 if stored == "created" else 200
            self._send_json(status, expected)

        def do_POST(self):
            self._send_error(405, "method not allowed")

        def do_DELETE(self):
            self._send_error(405, "method not allowed")

    return LVMSIOHandler


def build_server(data_dir, run_id, host="0.0.0.0", port=8080, *, server_class=LVMSHTTPServer):
    if not isinstance(run_id, str) or not run_id:
        raise ValueError("run_id must be a non-empty string")
    directory = Path(data_dir)
    if not directory.is_dir():
        raise ValueError("data directory must already exist on the mounted PVC")
    server = server_class((host, port), make_handler(directory, run_id))
    server.timeout = 0.5
    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", required=True, help="existing PVC mount directory")
    parser.add_argument("--run-id", required=True, help="fixed run identifier")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    args = parser.parse_args(argv)
    try:
        server = build_server(args.data_dir, args.run_id, args.host, args.port)
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps({"event": "server_started", "observed_at": utc_now(),
                      "host": args.host, "port": server.server_address[1],
                      "run_id": args.run_id}), flush=True)
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
