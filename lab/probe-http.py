#!/usr/bin/env python3
"""Record HTTP workload observations without inferring a transition verdict."""
import argparse
from concurrent.futures import ThreadPoolExecutor, Future
import datetime as dt
import hashlib
import http.client
import json
import math
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


def utc_now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def sample(url, timeout, expected_status=200, expected_sha256=None):
    started = utc_now()
    before = time.monotonic()
    status, digest, error = None, None, None
    try:
        # Redirects can hide a failed application behind an unrelated login page.
        opener = urllib.request.build_opener(NoRedirect)
        try:
            response = opener.open(url, timeout=timeout)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            status = response.status
            body = response.read(1024 * 1024 + 1)
            if len(body) > 1024 * 1024:
                error = 'body_exceeds_1MiB'
            else:
                digest = hashlib.sha256(body).hexdigest()
    except (OSError, urllib.error.URLError, http.client.HTTPException):
        # Exception text can contain credential-bearing URLs. Keep only a class.
        error = 'request_failed'
    elapsed = time.monotonic() - before
    if error is None and status != expected_status:
        error = 'unexpected_status'
    if error is None and expected_sha256 is not None and digest != expected_sha256:
        error = 'body_sha256_mismatch'
    good = error is None
    return {'type': 'sample', 'started_utc': started, 'finished_utc': utc_now(),
            'elapsed_seconds': round(elapsed, 6), 'http_status': status,
            'body_sha256': digest, 'ok': good, 'error': error}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, request, response, code, message, headers, new_url):
        return None


def run(url, output, duration, interval, timeout, expected_status=200, expected_sha256=None):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        raise ValueError('url must be an absolute HTTP(S) URL')
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError('use a probe URL without credentials, query parameters or fragment')
    for name, value in [('duration', duration), ('interval', interval), ('timeout', timeout)]:
        if not math.isfinite(value) or value <= 0:
            raise ValueError(name + ' must be finite and positive')
    if not 100 <= expected_status <= 599:
        raise ValueError('expected status must be 100..599')
    if expected_sha256 is not None and not re.fullmatch('[a-f0-9]{64}', expected_sha256):
        raise ValueError('expected SHA-256 must be 64 lowercase hexadecimal characters')
    descriptor = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    counts = {'samples': 0, 'successful_samples': 0, 'failed_samples': 0,
              'missed_schedule_slots': 0, 'max_start_gap_seconds': 0.0}
    with os.fdopen(descriptor, 'w') as handle:
        def write(row):
            handle.write(json.dumps(row, sort_keys=True) + '\n')
            handle.flush()
        write({'type': 'start', 'started_utc': utc_now(), 'url': url,
               'duration_seconds': duration, 'interval_seconds': interval,
               'timeout_seconds': timeout, 'expected_status': expected_status,
               'expected_body_sha256': expected_sha256,
               'scope': 'HTTP samples only; unsampled periods are unknown availability. No outage SLA or transition verdict.'})
        beginning = time.monotonic()
        deadline, scheduled, previous = beginning + duration, beginning, None
        interrupted = False
        try:
            while time.monotonic() < deadline:
                current = time.monotonic()
                if previous is not None:
                    counts['max_start_gap_seconds'] = max(counts['max_start_gap_seconds'], current - previous)
                previous = current
                row = sample(url, min(timeout, max(0.001, deadline - current)), expected_status, expected_sha256)
                row['sequence'] = counts['samples']
                row['start_offset_seconds'] = round(current - beginning, 6)
                write(row)
                counts['samples'] += 1
                counts['successful_samples' if row['ok'] else 'failed_samples'] += 1
                scheduled += interval
                current = time.monotonic()
                # Skip missed slots instead of producing misleading catch-up samples.
                if scheduled < current:
                    missed = math.ceil((current - scheduled) / interval)
                    counts['missed_schedule_slots'] += missed
                    scheduled += missed * interval
                time.sleep(max(0, min(scheduled, deadline) - current))
        except KeyboardInterrupt:
            interrupted = True
        summary = dict(type='summary', finished_utc=utc_now(), interrupted=interrupted,
                       observation_complete=not interrupted, **counts)
        write(summary)
    return summary


def run_fixed(url, output, duration, interval, timeout, expected_status=200,
              expected_sha256=None, max_in_flight=1):
    """Sample fixed monotonic slots with bounded concurrency and explicit gaps."""
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname:
        raise ValueError('url must be an absolute HTTP(S) URL')
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError('use a probe URL without credentials, query parameters or fragment')
    for name, value in [('duration', duration), ('interval', interval), ('timeout', timeout)]:
        if not math.isfinite(value) or value <= 0:
            raise ValueError(name + ' must be finite and positive')
    if type(max_in_flight) is not int or not 1 <= max_in_flight <= 64:
        raise ValueError('max_in_flight must be an integer between 1 and 64')
    if not 100 <= expected_status <= 599:
        raise ValueError('expected status must be 100..599')
    if expected_sha256 is not None and not re.fullmatch('[a-f0-9]{64}', expected_sha256):
        raise ValueError('expected SHA-256 must be 64 lowercase hexadecimal characters')

    planned_slots = max(1, math.ceil(duration / interval - 1e-12))
    descriptor = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    counts = {'samples': 0, 'successful_samples': 0, 'failed_samples': 0,
              'max_start_gap_seconds': 0.0}
    with os.fdopen(descriptor, 'w') as handle:
        def write(row):
            handle.write(json.dumps(row, sort_keys=True) + '\n')
            handle.flush()

        write({'type': 'start', 'model': 'fixed-cadence-bounded', 'started_utc': utc_now(),
               'url': url, 'duration_seconds': duration, 'interval_seconds': interval,
               'timeout_seconds': timeout, 'max_in_flight': max_in_flight,
               'expected_status': expected_status, 'expected_body_sha256': expected_sha256,
               'scope': 'HTTP samples only; unsampled scheduled slots are unknown availability. No outage SLA or transition verdict.'})
        beginning = time.monotonic()
        deadline = beginning + duration
        considered_slots = 0
        missed: set[int] = set()
        pending_rows: dict[int, dict] = {}
        futures: dict[int, Future] = {}
        next_slot_to_write = 0
        previous_start = None
        interrupted = False

        def reap_done():
            for slot, future in list(futures.items()):
                if not future.done():
                    continue
                del futures[slot]
                row = future.result()
                if row is None:
                    missed.add(slot)
                else:
                    pending_rows[slot] = row

        def flush_prefix():
            nonlocal next_slot_to_write, previous_start
            while next_slot_to_write < considered_slots:
                if next_slot_to_write in missed:
                    next_slot_to_write += 1
                    continue
                row = pending_rows.pop(next_slot_to_write, None)
                if row is None:
                    return
                offset = row['start_offset_seconds']
                if previous_start is not None:
                    counts['max_start_gap_seconds'] = max(counts['max_start_gap_seconds'], offset - previous_start)
                previous_start = offset
                row['sequence'] = counts['samples']
                write(row)
                counts['samples'] += 1
                counts['successful_samples' if row['ok'] else 'failed_samples'] += 1
                next_slot_to_write += 1

        def run_slot(slot, scheduled_at):
            actual_start = time.monotonic()
            # Never let a delayed worker turn an old slot into a late/catch-up sample.
            if actual_start >= min(scheduled_at + interval, deadline):
                return None
            row = sample(url, min(timeout, max(0.001, deadline - actual_start)),
                         expected_status, expected_sha256)
            row['scheduled_slot'] = slot
            row['start_offset_seconds'] = actual_start - beginning
            return row

        with ThreadPoolExecutor(max_workers=max_in_flight, thread_name_prefix='http-probe') as executor:
            try:
                for slot in range(planned_slots):
                    scheduled_at = beginning + slot * interval
                    while True:
                        remaining = scheduled_at - time.monotonic()
                        if remaining <= 0:
                            break
                        time.sleep(remaining)
                    considered_slots = slot + 1
                    reap_done()
                    flush_prefix()
                    # Capacity is based only on unfinished requests, not completed
                    # futures waiting behind an earlier slot for ordered output.
                    in_flight = sum(not future.done() for future in futures.values())
                    if time.monotonic() >= deadline or in_flight >= max_in_flight:
                        missed.add(slot)
                    else:
                        futures[slot] = executor.submit(run_slot, slot, scheduled_at)
                    reap_done()
                    flush_prefix()
            except KeyboardInterrupt:
                interrupted = True

            # Drain actual requests after interrupt or natural scheduling completion.
            # Repeated Ctrl+C is suppressed while owned requests are collected.
            while futures:
                try:
                    for slot, future in list(futures.items()):
                        if future.done():
                            del futures[slot]
                            row = future.result()
                            if row is None:
                                missed.add(slot)
                            else:
                                pending_rows[slot] = row
                    flush_prefix()
                    if futures:
                        time.sleep(0.005)
                except KeyboardInterrupt:
                    interrupted = True
                    continue
            for slot in range(next_slot_to_write, considered_slots):
                if slot not in missed and slot not in pending_rows:
                    missed.add(slot)
            flush_prefix()

            if not interrupted:
                try:
                    while time.monotonic() < deadline:
                        time.sleep(deadline - time.monotonic())
                except KeyboardInterrupt:
                    interrupted = True

        missed_indices = sorted(missed)
        summary = dict(type='summary', model='fixed-cadence-bounded',
                       max_in_flight=max_in_flight, considered_slots=considered_slots,
                       missed_slot_indices=missed_indices, missed_schedule_slots=len(missed_indices),
                       finished_utc=utc_now(), interrupted=interrupted,
                       observation_complete=not interrupted, **counts)
        write(summary)
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True)
    parser.add_argument('--output', required=True, type=Path)
    parser.add_argument('--duration', required=True, type=float, help='observation duration in seconds')
    parser.add_argument('--interval', type=float, default=1)
    parser.add_argument('--timeout', type=float, default=5)
    parser.add_argument('--expected-status', type=int, default=200)
    parser.add_argument('--expected-sha256')
    parser.add_argument('--max-in-flight', type=int, default=1,
                        help='use fixed-cadence bounded sampling when greater than 1; default preserves legacy sequential behavior')
    args = parser.parse_args()
    try:
        if args.max_in_flight > 1:
            result = run_fixed(args.url, args.output, args.duration, args.interval, args.timeout,
                               args.expected_status, args.expected_sha256, args.max_in_flight)
        elif args.max_in_flight == 1:
            # Preserve the historical JSONL model for default and explicit 1.
            result = run(args.url, args.output, args.duration, args.interval, args.timeout,
                         args.expected_status, args.expected_sha256)
        else:
            raise ValueError('max-in-flight must be at least 1')
    except (OSError, ValueError) as exc:
        parser.exit(2, f'Cannot record probe: {exc}\n')
    print(json.dumps(result, indent=2))
    raise SystemExit(1 if result['interrupted'] else 0)
