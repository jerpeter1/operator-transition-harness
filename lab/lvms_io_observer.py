#!/usr/bin/env python3
"""Observe durable PVC operations from outside the cluster on one fixed clock.

Each scheduled operation has a distinct deterministic sequence. Failed requests
remain measured interruptions with unknown commit state, never acknowledged data.
Successful acknowledgements are fsynced to this independent observation file.
The workload may restart naturally; this observer never restarts it or its clock.
"""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import datetime as dt
import hashlib
import http.client
import json
import math
import os
from pathlib import Path
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import lvms_data_probe
from lvms_data_probe import canonical, record_for, write_all


def utc():
    return dt.datetime.now(dt.timezone.utc).isoformat()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def operation(url, run_id, slot, sequence, beginning, timeout):
    body = canonical(record_for(run_id, sequence))
    started = time.monotonic()
    event = {'kind': 'sample', 'slot': slot, 'sequence': sequence,
             'started_at': utc(), 'started_offset_seconds': started - beginning,
             'request_sha256': hashlib.sha256(body).hexdigest(),
             'status': None, 'response_body_base64': None, 'acknowledged': False,
             'content_matches': False, 'not_sent': False, 'error': None,
             'error_kind': None, 'response_complete': False, 'declared_content_length': None}
    request = urllib.request.Request(url.rstrip('/') + '/records/' + str(sequence), data=body,
        headers={'Content-Type': 'application/json', 'Accept': 'application/json'}, method='PUT')
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    raw = None
    try:
        try:
            response = opener.open(request, timeout=timeout)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            event['status'] = response.code
            declared_length = response.headers.get('Content-Length')
            event['declared_content_length'] = declared_length
            raw = response.read(8193)
        if declared_length is not None and (not declared_length.isascii() or not declared_length.isdecimal()):
            event['error_kind'] = 'protocol'
            event['error'] = 'Invalid HTTP Content-Length'
        elif declared_length is not None and int(declared_length) > len(raw) and len(raw) <= 8192:
            event['error_kind'] = 'transport'
            event['error'] = 'Incomplete HTTP response body; commit/acknowledgement state unknown'
        elif len(raw) > 8192:
            event['error_kind'] = 'protocol'
            event['error'] = 'Response exceeded the bounded protocol body'
            raw = raw[:8192]
        else:
            event['response_complete'] = True
            try:
                event['content_matches'] = canonical(json.loads(raw)) == body
            except (ValueError, UnicodeError):
                pass
        event['acknowledged'] = event['status'] in (200, 201) and event['content_matches']
    except (OSError, urllib.error.URLError, TimeoutError, http.client.HTTPException) as exc:
        event['error_kind'] = 'transport'
        event['error'] = type(exc).__name__ + ': ' + str(exc)
    if raw is not None:
        event['response_body_base64'] = base64.b64encode(raw).decode()
        event['response_sha256'] = hashlib.sha256(raw).hexdigest()
    event['finished_at'] = utc()
    event['elapsed_seconds'] = time.monotonic() - started
    event['finished_offset_seconds'] = time.monotonic() - beginning
    return event


def observe(url, run_id, output, duration, interval=1, timeout=5, max_in_flight=6, sequence_offset=0):
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or
            parsed.password or parsed.query or parsed.fragment or parsed.path not in ('', '/')):
        raise ValueError('Use a direct HTTP(S) fixture origin without credentials or redirects')
    if not isinstance(run_id, str) or not run_id.strip():
        raise ValueError('Explicit run ID required')
    if any(type(v) not in (int, float) or not math.isfinite(v) or v <= 0 for v in (duration, interval, timeout)):
        raise ValueError('Positive finite observation parameters required')
    if type(max_in_flight) is not int or not 1 <= max_in_flight <= 32:
        raise ValueError('Explicit bounded concurrency required')
    slots = math.ceil(duration / interval)
    if type(sequence_offset) is not int or sequence_offset < 0 or sequence_offset + slots > 2147483647:
        raise ValueError('Sequence range differs from server protocol')
    output = Path(output)
    fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    directory = os.open(output.parent, os.O_RDONLY)
    os.fsync(directory)
    os.close(directory)
    counts = {'recorded_slots': 0, 'successful_acknowledgements': 0,
              'failed_requests': 0, 'missed_slots': 0}

    def emit(event):
        write_all(fd, canonical(event) + b'\n')
        os.fsync(fd)
        if event['kind'] == 'sample':
            counts['recorded_slots'] += 1
            if event['not_sent']:
                counts['missed_slots'] += 1
            elif event['acknowledged']:
                counts['successful_acknowledgements'] += 1
            else:
                counts['failed_requests'] += 1

    wall_started = utc()
    beginning = time.monotonic()
    process = {'pid': os.getpid(), 'proc_start_ticks': None, 'cmdline_sha256': None, 'boot_id': None}
    proc = Path('/proc/self')
    if proc.exists():
        process['proc_start_ticks'] = (proc / 'stat').read_text().rsplit(')', 1)[1].split()[19]
        process['boot_id'] = Path('/proc/sys/kernel/random/boot_id').read_text().strip()
        process['cmdline_sha256'] = hashlib.sha256((proc / 'cmdline').read_bytes()).hexdigest()
    header = {'kind': 'start', 'schema': 'lvms-io-observation-v1', 'run_id': run_id,
              'started_at': wall_started, 'url': url.rstrip('/'), 'duration_seconds': duration,
              'interval_seconds': interval, 'timeout_seconds': timeout,
              'max_in_flight': max_in_flight, 'sequence_offset': sequence_offset,
              'expected_slots': slots, 'process': process,
              'source_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              'source_files_sha256': {
                  'lvms_io_observer.py': hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                  'lvms_data_probe.py': hashlib.sha256(Path(lvms_data_probe.__file__).read_bytes()).hexdigest()},
              'scope': 'Durable operation observation only; availability and convergence timing are not graded'}
    executor = ThreadPoolExecutor(max_workers=max_in_flight)
    pending = {}
    next_slot = 0
    try:
        emit(header)
        while next_slot < slots or pending or time.monotonic() < beginning + duration:
            for future in [f for f in pending if f.done()]:
                metadata = pending.pop(future)
                event = future.result()
                event['scheduled_offset_seconds'] = metadata['scheduled_offset_seconds']
                emit(event)
            now = time.monotonic()
            while next_slot < slots and now >= beginning + next_slot * interval:
                slot = next_slot
                sequence = sequence_offset + slot + 1
                scheduled = slot * interval
                if now >= beginning + scheduled + interval or len(pending) >= max_in_flight:
                    emit({'kind': 'sample', 'slot': slot, 'sequence': sequence,
                          'scheduled_offset_seconds': scheduled, 'not_sent': True,
                          'acknowledged': False, 'status': None, 'content_matches': False,
                          'started_at': utc(), 'finished_at': utc(),
                          'error': 'Observer scheduling/capacity gap; operation was not sent'})
                else:
                    future = executor.submit(operation, url, run_id, slot, sequence, beginning, timeout)
                    pending[future] = {'scheduled_offset_seconds': scheduled}
                next_slot += 1
                now = time.monotonic()
            if next_slot >= slots and not pending and now >= beginning + duration:
                break
            next_time = beginning + next_slot * interval if next_slot < slots else beginning + duration
            time.sleep(max(0.001, min(0.02, next_time - now)))
        terminal = {'kind': 'finish', 'run_id': run_id, 'finished_at': utc(),
                    'natural_completion': True, 'elapsed_seconds': time.monotonic() - beginning,
                    'expected_slots': slots, **counts}
        emit(terminal)
        return terminal
    finally:
        executor.shutdown(wait=True)
        os.close(fd)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True)
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--duration', required=True, type=float)
    parser.add_argument('--interval', type=float, default=1)
    parser.add_argument('--timeout', type=float, default=5)
    parser.add_argument('--max-in-flight', type=int, default=6)
    parser.add_argument('--sequence-offset', type=int, default=0)
    args = parser.parse_args()
    result = observe(args.url, args.run_id, args.output, args.duration, args.interval,
                     args.timeout, args.max_in_flight, args.sequence_offset)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
