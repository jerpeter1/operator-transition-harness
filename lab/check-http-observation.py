#!/usr/bin/env python3
"""Check whether HTTP samples cover the requested observation window."""
import argparse
from datetime import datetime, timedelta
import json
import math
from pathlib import Path
import re
import sys

ROUNDING_TOLERANCE = 1.1e-6  # Probe offsets and elapsed values are rounded to six decimals.


def _finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _timestamp(value):
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        return parsed if parsed.tzinfo is not None and parsed.utcoffset() is not None else None
    except ValueError:
        return None


def evaluate(lines, duration, interval, expected_sha256):
    """Return a JSON-serializable verdict; malformed or insufficient evidence fails."""
    reasons = []
    if not _finite_number(duration) or duration <= 0:
        return {'verdict': 'fail', 'reasons': ['duration must be finite and positive'],
                'scope': 'HTTP samples only; unsampled periods are unknown availability.'}
    if not _finite_number(interval) or interval <= 0:
        return {'verdict': 'fail', 'reasons': ['interval must be finite and positive'],
                'scope': 'HTTP samples only; unsampled periods are unknown availability.'}
    if not isinstance(expected_sha256, str) or not re.fullmatch(r'[a-f0-9]{64}', expected_sha256):
        return {'verdict': 'fail', 'reasons': ['expected SHA-256 must be 64 lowercase hexadecimal characters'],
                'scope': 'HTTP samples only; unsampled periods are unknown availability.'}

    rows = []
    for line_number, raw in enumerate(lines, 1):
        try:
            row = json.loads(raw)
        except (json.JSONDecodeError, TypeError):
            reasons.append(f'line {line_number} is not valid JSON')
            continue
        if not isinstance(row, dict):
            reasons.append(f'line {line_number} is not a JSON object')
            continue
        rows.append(row)

    starts = [row for row in rows if row.get('type') == 'start']
    summaries = [row for row in rows if row.get('type') == 'summary']
    samples = [row for row in rows if row.get('type') == 'sample']
    if len(starts) != 1:
        reasons.append('evidence must contain exactly one start record')
    if len(summaries) != 1:
        reasons.append('evidence must contain exactly one summary record')
    if rows and rows[0].get('type') != 'start':
        reasons.append('start record must be first')
    if rows and rows[-1].get('type') != 'summary':
        reasons.append('summary record must be last; evidence may be truncated')
    if any(row.get('type') not in ('start', 'sample', 'summary') for row in rows):
        reasons.append('evidence contains an unknown record type')

    start = starts[0] if len(starts) == 1 else {}
    start_time = None
    timeout = None
    if start:
        if start.get('duration_seconds') != duration:
            reasons.append('recorded duration does not match requested duration')
        if start.get('interval_seconds') != interval:
            reasons.append('recorded interval does not match requested interval')
        if start.get('expected_status') != 200:
            reasons.append('recorded expected status is not 200')
        if start.get('expected_body_sha256') != expected_sha256:
            reasons.append('recorded expected body hash does not match requested hash')
        start_time = _timestamp(start.get('started_utc'))
        if start_time is None:
            reasons.append('start timestamp is missing or invalid')
        timeout = start.get('timeout_seconds')
        if not _finite_number(timeout) or timeout <= 0:
            reasons.append('recorded request timeout must be finite and positive')

    expected_count = math.ceil(duration / interval)
    if len(samples) != expected_count:
        reasons.append(f'expected {expected_count} samples, found {len(samples)}')

    sample_times = []
    for index, sample in enumerate(samples):
        if sample.get('sequence') != index:
            reasons.append(f'sample {index} has a missing, duplicate, or out-of-order sequence')
        offset = sample.get('start_offset_seconds')
        elapsed = sample.get('elapsed_seconds')
        if (not _finite_number(offset) or offset < -ROUNDING_TOLERANCE
                or offset >= duration + ROUNDING_TOLERANCE):
            reasons.append(f'sample {index} has an invalid start offset')
            continue
        if not _finite_number(elapsed) or elapsed < 0:
            reasons.append(f'sample {index} has an invalid elapsed duration')
        slot_start = index * interval
        slot_end = min((index + 1) * interval, duration)
        if offset < slot_start - ROUNDING_TOLERANCE or offset >= slot_end + ROUNDING_TOLERANCE:
            reasons.append(f'sample {index} falls outside its scheduled interval')
        if _finite_number(elapsed):
            if timeout is not None and _finite_number(timeout) and elapsed > timeout + ROUNDING_TOLERANCE:
                reasons.append(f'sample {index} elapsed time exceeds the recorded request timeout')
            if elapsed > duration - offset + ROUNDING_TOLERANCE:
                reasons.append(f'sample {index} elapsed time extends beyond the observation window')
        if sample.get('ok') is not True:
            reasons.append(f'sample {index} did not succeed')
        if sample.get('http_status') != 200:
            reasons.append(f'sample {index} did not return HTTP 200')
        if sample.get('body_sha256') != expected_sha256:
            reasons.append(f'sample {index} body hash does not match')
        if sample.get('error') is not None:
            reasons.append(f'sample {index} contains an error')
        sample_start = _timestamp(sample.get('started_utc'))
        sample_finish = _timestamp(sample.get('finished_utc'))
        if sample_start is None or sample_finish is None:
            reasons.append(f'sample {index} has a missing or invalid timestamp')
        else:
            if sample_finish < sample_start - timedelta(seconds=ROUNDING_TOLERANCE):
                reasons.append(f'sample {index} finishes before it starts')
            if start_time is not None and sample_start < start_time - timedelta(seconds=ROUNDING_TOLERANCE):
                reasons.append(f'sample {index} starts before the observation')
            sample_times.append((sample_start, sample_finish))

    if len(sample_times) == len(samples):
        for index in range(1, len(sample_times)):
            if sample_times[index][0] < sample_times[index - 1][1] - timedelta(seconds=ROUNDING_TOLERANCE):
                reasons.append(f'sample {index} starts before the preceding sample finishes')
                break

    if len(samples) != expected_count:
        reasons.append('samples do not cover every scheduled slot from first through final interval')

    summary = summaries[0] if len(summaries) == 1 else {}
    if summary:
        successful = sum(sample.get('ok') is True for sample in samples)
        failed = len(samples) - successful
        for key, expected in (('samples', len(samples)), ('successful_samples', successful),
                              ('failed_samples', failed)):
            if summary.get(key) != expected:
                reasons.append(f'summary {key} does not match sample records')
        if summary.get('missed_schedule_slots') != 0:
            reasons.append('summary reports missed schedule slots')
        if summary.get('interrupted') is not False:
            reasons.append('observation was interrupted or interruption state is missing')
        if summary.get('observation_complete') is not True:
            reasons.append('summary does not mark observation complete')
        summary_time = _timestamp(summary.get('finished_utc'))
        if summary_time is None:
            reasons.append('summary timestamp is missing or invalid')
        else:
            if start_time is not None and summary_time < start_time + timedelta(seconds=duration - ROUNDING_TOLERANCE):
                reasons.append('summary finishes before the requested observation duration')
            if sample_times and summary_time < sample_times[-1][1] - timedelta(seconds=ROUNDING_TOLERANCE):
                reasons.append('summary finishes before the final sample')

    return {
        'verdict': 'pass' if not reasons else 'fail',
        'duration_seconds': duration,
        'interval_seconds': interval,
        'expected_samples': expected_count,
        'observed_samples': len(samples),
        'reasons': reasons,
        'scope': 'HTTP samples only; unsampled periods are unknown availability. This is not a continuous-availability or SLA claim.',
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, type=Path, help='probe JSONL file')
    parser.add_argument('--duration', required=True, type=float, help='requested observation duration in seconds')
    parser.add_argument('--interval', required=True, type=float, help='requested sample interval in seconds')
    parser.add_argument('--expected-sha256', required=True, help='expected workload body SHA-256')
    args = parser.parse_args(argv)
    try:
        with args.input.open(encoding='utf-8') as handle:
            result = evaluate(handle, args.duration, args.interval, args.expected_sha256)
    except (OSError, UnicodeError) as exc:
        result = {'verdict': 'fail', 'reasons': [f'cannot read input: {exc}'],
                  'scope': 'HTTP samples only; unsampled periods are unknown availability.'}
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result['verdict'] == 'pass' else 1


if __name__ == '__main__':
    sys.exit(main())
