#!/usr/bin/env python3
"""Re-evaluate acknowledged bytes and natural writer-window completion offline.

This is an observation component, not a topology/case verdict. Requested and
actual duration are used to establish observation coverage, never a convergence
or availability SLA. Known data failures survive incomplete window evidence.
"""
import datetime as dt
import hashlib
import math

from lvms_data_probe import verify
from lvms_witness import decode


def stamp(value):
    parsed = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.utcoffset() is None:
        raise ValueError('Timestamp must include a timezone')
    return parsed


def evaluate(contract, data_path, witness_path, snapshot, receipt):
    problems = []
    data_result = None
    try:
        data_result = verify(data_path, witness_path, contract['run_id'])
        if data_result['assessment'] != 'Passed':
            problems.extend(data_result['problems'])
    except (OSError, ValueError, TypeError, KeyError) as exc:
        problems.append('Cannot independently verify acknowledged data: ' + str(exc))
    try:
        run = contract['run_id']
        duration, interval = contract['duration_seconds'], contract['interval_seconds']
        if (not isinstance(run, str) or not run or type(duration) not in (int, float) or
                type(interval) not in (int, float) or not math.isfinite(duration) or
                not math.isfinite(interval) or duration <= 0 or interval <= 0):
            raise ValueError('Invalid explicit writer-window contract')
        incoming, terminal = decode(snapshot, run, terminal_allowed=True)
        if not terminal:
            raise ValueError('Natural writer completion receipt missing')
        if (terminal['requested_duration_seconds'] != duration or
                terminal['requested_interval_seconds'] != interval):
            raise ValueError('Writer requested a different observation protocol')
        elapsed = terminal['elapsed_seconds']
        if type(elapsed) not in (int, float) or not math.isfinite(elapsed) or elapsed < duration:
            raise ValueError('Writer did not complete the declared scheduling window')
        started, finished = stamp(terminal['started_at']), stamp(terminal['finished_at'])
        if (finished - started).total_seconds() < duration:
            raise ValueError('Wall-clock coverage is shorter than the declared window')
        if not incoming or any(not started <= stamp(ack['acknowledged_at']) <= finished for ack in incoming):
            raise ValueError('Acknowledgement timestamps fall outside the declared writer window')
        if len({ack['restart_id'] for ack in incoming}) != 1:
            raise ValueError('Writer process identity changed within the observation')
        witness = witness_path.read_bytes()
        if (receipt['schema'] != 'lvms-witness-ingest-v1' or receipt['run_id'] != run or
                receipt['writer_finished'] != terminal or
                receipt['source_snapshot_sha256'] != hashlib.sha256(snapshot).hexdigest() or
                receipt['witness_sha256'] != hashlib.sha256(witness).hexdigest() or
                receipt['acknowledged_high_water'] != terminal['records'] or
                len(incoming) != terminal['records']):
            raise ValueError('Final captured log/witness receipt binding differs')
        if decode(witness, run) != incoming:
            raise ValueError('Persisted witness differs from complete captured writer history')
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        problems.append(str(exc))
    assessment = ('Failed' if data_result and data_result['assessment'] == 'Failed' else
                  ('Blocked' if problems else 'Observed'))
    return {'schema': 'lvms-data-window-evaluation-v1', 'assessment': assessment,
            'data': data_result, 'problems': list(dict.fromkeys(problems)),
            'timing_verdict': 'Not graded',
            'scope': 'Acknowledged data and natural observation window only; no topology or LVMS case verdict'}
