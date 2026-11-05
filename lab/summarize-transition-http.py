#!/usr/bin/env python3
"""Summarize exploratory transition HTTP samples without an outage SLA verdict.

Uses probe-http.py JSONL. Incomplete coverage is reported explicitly. This tool
does not establish platform convergence, authorize execution or pass a test case.
"""
import argparse
import datetime as dt
import json
import math
import os
from pathlib import Path


def timestamp(value):
    parsed = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ValueError('timestamp needs a timezone')
    return parsed


def number(value):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
        raise ValueError('invalid nonnegative number')
    return value


def summarize(rows, contract, mutation_started, converged):
    if contract['mode'] != 'exploratory' or contract['outage_limit_seconds'] is not None:
        raise ValueError('requires exploratory contract without outage SLA')
    if (not rows or rows[0].get('type') != 'start' or rows[-1].get('type') != 'summary'
            or sum(r.get('type') == 'start' for r in rows) != 1
            or sum(r.get('type') == 'summary' for r in rows) != 1
            or any(r.get('type') != 'sample' for r in rows[1:-1])):
        raise ValueError('missing, duplicated, unknown or truncated probe records')
    start, summary, samples = rows[0], rows[-1], rows[1:-1]
    interval = contract['probe_interval_seconds']
    if (interval != 1 or start['interval_seconds'] != interval
            or start['timeout_seconds'] != contract['probe_timeout_seconds']
            or start['expected_status'] != 200
            or start['expected_body_sha256'] != contract['expected_body_sha256']):
        raise ValueError('probe configuration differs from pinned contract')
    beginning, ending = timestamp(start['started_utc']), timestamp(summary['finished_utc'])
    duration = number(start['duration_seconds'])
    if duration <= 0 or ending < beginning:
        raise ValueError('invalid observation duration')
    first_mutation, completion = timestamp(mutation_started), timestamp(converged)
    if completion < first_mutation:
        raise ValueError('completion precedes first mutation')
    issues, slots, previous, bad_windows = [], set(), None, []
    failed, mismatches, active_window = 0, 0, None
    max_gap = 0
    for index, sample in enumerate(samples):
        if sample['sequence'] != index:
            raise ValueError('sample sequence is missing, duplicated or unordered')
        offset, elapsed = number(sample['start_offset_seconds']), number(sample['elapsed_seconds'])
        when, finish = timestamp(sample['started_utc']), timestamp(sample['finished_utc'])
        if (offset >= duration or finish < when or elapsed > start['timeout_seconds'] + 0.01
                or abs((when - beginning).total_seconds() - offset) > 1
                or abs((finish - when).total_seconds() - elapsed) > 1):
            raise ValueError('invalid sample timing')
        if previous is not None:
            if when < previous[1]:
                raise ValueError('samples overlap or move backwards')
            max_gap = max(max_gap, (when - previous[0]).total_seconds())
        previous = (when, finish)
        slot = math.floor(offset / interval)
        if slot in slots:
            raise ValueError('multiple samples occupy the same scheduled slot')
        slots.add(slot)
        good = (sample['http_status'] == 200 and sample['body_sha256'] == contract['expected_body_sha256']
                and sample['error'] is None)
        if type(sample.get('ok')) is not bool or sample['ok'] != good:
            raise ValueError('sample ok flag contradicts status/hash/error')
        mismatch = sample['http_status'] == 200 and sample['body_sha256'] != contract['expected_body_sha256']
        mismatches += int(mismatch)
        if not good:
            failed += 1
            if active_window is None:
                active_window = {'first_failed_sample': sample['started_utc'], 'last_failed_sample': sample['started_utc'], 'samples': 0}
                bad_windows.append(active_window)
            active_window['last_failed_sample'] = sample['started_utc']
            active_window['samples'] += 1
        else:
            active_window = None
    expected_slots = math.ceil(duration / interval)
    missing = expected_slots - len(slots)
    for key, expected in [('samples', len(samples)), ('failed_samples', failed), ('successful_samples', len(samples) - failed)]:
        if summary.get(key) != expected:
            raise ValueError('summary contradicts sample records: ' + key)
    reported_missing = summary.get('missed_schedule_slots')
    if type(reported_missing) is not int or reported_missing < 0:
        raise ValueError('invalid missed-schedule count')
    if missing or reported_missing:
        issues.append('Missing scheduled samples; unsampled availability is unknown')
    if summary.get('interrupted') is not False or summary.get('observation_complete') is not True:
        issues.append('Probe was interrupted or did not complete')
    if ending < beginning + dt.timedelta(seconds=duration - 0.01):
        issues.append('Probe ended before its requested duration')
    if not samples:
        issues.append('No HTTP samples')
    if beginning > first_mutation or ending < completion:
        issues.append('Probe does not span first mutation through recorded convergence')
    return {'case': 'GITOPS-01', 'availability_verdict': 'Not graded',
            'transition_verdict': 'Not evaluated by this tool',
            'coverage': 'Incomplete' if issues else 'Complete sampled window',
            'samples': len(samples), 'failed_requests': failed, 'content_mismatches': mismatches,
            'missing_scheduled_samples': missing, 'reported_missed_schedule_slots': reported_missing,
            'max_sample_start_gap_seconds': max_gap, 'failure_sample_windows': bad_windows,
            'issues': issues, 'scope': 'Failure sample windows are observations, not exact continuous outage durations. Gaps are unknown. Platform convergence and intervention evidence must be evaluated separately.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--probe', required=True, type=Path)
    parser.add_argument('--contract', type=Path, default=Path(__file__).with_name('gitops-01-contract.json'))
    parser.add_argument('--first-mutation', required=True)
    parser.add_argument('--converged', required=True)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    try:
        rows = [json.loads(line) for line in args.probe.read_text().splitlines()]
        if not all(isinstance(row, dict) for row in rows):
            raise ValueError('probe records must be objects')
        result = summarize(rows, json.loads(args.contract.read_text()), args.first_mutation, args.converged)
        descriptor = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, 'w') as handle:
            json.dump(result, handle, indent=2)
            handle.write('\n')
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        parser.exit(2, f'Cannot summarize transition probe: {exc}\n')
    print(json.dumps(result, indent=2))
    return 1 if result['issues'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
