#!/usr/bin/env python3
"""Independently verify an external observation and read-only PVC record archive.

Acknowledgements form a set: an interrupted request may have committed without
an observed acknowledgement, leaving legitimate gaps. No availability, recovery
or convergence timing verdict is inferred. This component cannot pass a live case.
"""
import argparse
import base64
import datetime as dt
import hashlib
import json
import math
from pathlib import Path
import re

from lvms_data_probe import canonical, record_for


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def stamp(value):
    parsed = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.utcoffset() is None:
        raise ValueError('Timezone required')
    return parsed


def rows(raw, label, blocked):
    result = []
    if not raw.endswith(b'\n'):
        blocked.append(label + ' capture is incomplete (no terminal newline)')
    for line in raw.splitlines():
        try:
            item = json.loads(line)
            if not isinstance(item, dict):
                raise ValueError('Expected object')
            result.append(item)
        except (ValueError, UnicodeError):
            blocked.append(label + ' contains an invalid frame')
    return result


def decode(row, body_key, hash_key):
    raw = base64.b64decode(row[body_key], validate=True)
    if hashlib.sha256(raw).hexdigest() != row[hash_key]:
        raise ValueError('Captured bytes/hash mismatch')
    return raw


def evaluate(contract, observation, archive, *, baseline_slots=None):
    blocked, failed, acknowledgements = [], [], set()
    counts = {'recorded_slots': 0, 'successful_acknowledgements': 0,
              'failed_requests': 0, 'missed_slots': 0}
    result = {'schema': 'lvms-io-evaluation-v1', 'assessment': 'Blocked',
              'timing_verdict': 'Not graded', 'scope': ('Pre-mutation immutable-prefix observation only; current observer process and mutation ordering must be bound separately'
                        if baseline_slots is not None else 'Observation and record bytes only; no topology or case verdict'),
              'baseline_slots': baseline_slots,
              'observation_sha256': hashlib.sha256(observation).hexdigest(),
              'archive_sha256': hashlib.sha256(archive).hexdigest()}
    try:
        run, duration, interval = (contract[k] for k in ('run_id', 'duration_seconds', 'interval_seconds'))
        offset = contract.get('sequence_offset', 0)
        if (not isinstance(run, str) or not run or not number(duration) or duration <= 0 or
                not number(interval) or interval <= 0 or type(offset) is not int or offset < 0):
            raise ValueError('Invalid explicit contract')
        expected_slots = math.ceil(duration / interval)
        if baseline_slots is not None and (type(baseline_slots) is not int or not 1 <= baseline_slots <= expected_slots):
            raise ValueError('Invalid explicit baseline slot count')
        if offset + expected_slots > 2147483647:
            raise ValueError('Sequence range exceeds server protocol')
    except (KeyError, ValueError, TypeError) as exc:
        result['problems'] = ['Invalid contract: ' + str(exc)]
        return result
    events = rows(observation, 'Observation', blocked)
    starts = [e for e in events if e.get('kind') == 'start']
    finishes = [e for e in events if e.get('kind') == 'finish']
    header, footer = starts[0] if starts else {}, finishes[-1] if finishes else {}
    if len(starts) != 1 or not events or events[0] != header:
        blocked.append('One original start frame is required')
    if baseline_slots is None and (len(finishes) != 1 or not events or events[-1] != footer):
        blocked.append('One terminal finish frame is required')
    if baseline_slots is not None and finishes:
        blocked.append('Pre-mutation baseline requires an active, unfinished observation')
    try:
        if (header['schema'] != 'lvms-io-observation-v1' or header['run_id'] != run or
                header['duration_seconds'] != duration or header['interval_seconds'] != interval or
                header['sequence_offset'] != offset or header['expected_slots'] != expected_slots):
            raise ValueError('Observer contract differs')
        if (not re.fullmatch('[0-9a-f]{64}', header['source_sha256']) or
                header['source_sha256'] != contract['observer_source_sha256']):
            raise ValueError('Observer source differs from the explicit source binding')
        started = stamp(header['started_at'])
        finished = (stamp(footer['finished_at']) if baseline_slots is None else
                    started + dt.timedelta(seconds=duration))
        if baseline_slots is None and (footer['run_id'] != run or footer['natural_completion'] is not True or
                footer['expected_slots'] != expected_slots or not number(footer['elapsed_seconds']) or
                footer['elapsed_seconds'] < duration or (finished - started).total_seconds() < duration):
            raise ValueError('Original natural observation window not complete')
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        blocked.append('Window evidence: ' + str(exc))
    seen = set()
    for event in events:
        kind = event.get('kind')
        if kind in ('start', 'finish'):
            continue
        if kind != 'sample':
            blocked.append('Unknown observation frame')
            continue
        try:
            slot, seq = event['slot'], event['sequence']
            if (type(slot) is not int or not 0 <= slot < expected_slots or slot in seen or
                    type(seq) is not int or seq != offset + slot + 1):
                raise ValueError('Duplicate or invalid scheduled operation identity')
            seen.add(slot)
            counts['recorded_slots'] += 1
            if event['scheduled_offset_seconds'] != slot * interval:
                raise ValueError('Operation schedule differs')
            if event['not_sent'] is True:
                counts['missed_slots'] += 1
                if event['acknowledged'] is not False or event['status'] is not None:
                    raise ValueError('Unsent operation claims a response')
                continue
            if event['not_sent'] is not False:
                raise ValueError('Unknown send state')
            expected = canonical(record_for(run, seq))
            if event['request_sha256'] != hashlib.sha256(expected).hexdigest():
                raise ValueError('Request bytes not bound to expected record')
            start, end = event['started_offset_seconds'], event['finished_offset_seconds']
            if (not number(start) or not number(end) or start < slot * interval or end < start or
                    not number(event['elapsed_seconds']) or event['elapsed_seconds'] < 0):
                raise ValueError('Invalid operation offsets')
            try:
                for field in ('started_at', 'finished_at'):
                    # Missing coverage evidence must not erase known data failures.
                    if not stamp(header['started_at']) <= stamp(event[field]) <= (stamp(footer['finished_at']) if baseline_slots is None else
                            stamp(header['started_at']) + dt.timedelta(seconds=duration)):
                        raise ValueError('Operation timestamp outside original observation')
            except (KeyError, ValueError, TypeError, AttributeError) as exc:
                blocked.append('Operation timestamps: ' + str(exc))
            raw = None
            if event['response_body_base64'] is not None:
                raw = decode(event, 'response_body_base64', 'response_sha256')
            status, complete = event['status'], event['response_complete']
            if type(complete) is not bool or event['error_kind'] not in (None, 'transport', 'protocol'):
                raise ValueError('Unknown response completeness/error classification')
            if status is not None and (type(status) is not int or not 100 <= status <= 599):
                raise ValueError('Invalid HTTP status')
            matches = False
            if raw is not None:
                try:
                    matches = canonical(json.loads(raw)) == expected
                except (ValueError, UnicodeError):
                    pass
            length = event['declared_content_length']
            if complete and (raw is None or event['error_kind'] is not None or len(raw) > 8192 or
                    (length is not None and (not isinstance(length, str) or not length.isascii() or
                     not length.isdecimal() or int(length) != len(raw)))):
                raise ValueError('Claimed complete response is inconsistent with captured framing')
            acknowledged = status in (200, 201) and complete and matches
            if acknowledged:
                acknowledgements.add(seq)
                counts['successful_acknowledgements'] += 1
            else:
                counts['failed_requests'] += 1
            if status == 409:
                failed.append(f'Operation {seq}: fixture reports conflicting/corrupt immutable record')
            if status in (200, 201) and ((complete and not matches) or event['error_kind'] == 'protocol'):
                failed.append(f'Operation {seq}: successful HTTP status returned invalid record/protocol bytes')
            if event['acknowledged'] is not acknowledged or event['content_matches'] is not (complete and matches):
                raise ValueError('Derived acknowledgement differs from recorded flags')
        except (KeyError, ValueError, TypeError, AttributeError) as exc:
            blocked.append('Sample evidence: ' + str(exc))
    required_slots = set(range(expected_slots if baseline_slots is None else baseline_slots))
    if not required_slots <= seen:
        blocked.append('Scheduled slots are missing')
    if counts['missed_slots']:
        blocked.append('Observer missed scheduled slots; full sampling coverage unproven')
    if baseline_slots is None and any(footer.get(k) != v for k, v in counts.items()):
        blocked.append('Terminal counts differ from independently derived counts')
    if baseline_slots is not None and not {offset + s + 1 for s in required_slots} <= acknowledgements:
        blocked.append('First declared baseline slots are not all independently acknowledged')
    if not acknowledgements:
        blocked.append('No independently captured successful acknowledgements')

    frames = rows(archive, 'Archive', blocked)
    ast = [f for f in frames if f.get('kind') == 'archive_start']
    aft = [f for f in frames if f.get('kind') == 'archive_finish']
    archive_complete = (len(ast) == 1 and len(aft) == 1 and bool(frames) and frames[0] == ast[0] and
                        frames[-1] == aft[0] and ast[0].get('schema') == 'lvms-record-archive-v1' and
                        ast[0].get('run_id') == run and aft[0].get('run_id') == run and
                        ast[0].get('through_sequence') == (None if baseline_slots is None else offset + baseline_slots) and
                        aft[0].get('through_sequence') == (None if baseline_slots is None else offset + baseline_slots) and
                        aft[0].get('complete') is True and aft[0].get('errors') == 0)
    if not archive_complete:
        blocked.append('Independent read-only archive is incomplete')
    files, file_frames, other_entries = set(), 0, []
    for frame in frames:
        kind = frame.get('kind')
        if kind in ('archive_start', 'archive_finish'):
            continue
        if kind == 'other_entry':
            other_entries.append(frame.get('name'))
            continue
        if kind != 'file':
            blocked.append('Archive contains unreadable or unknown entry')
            archive_complete = False
            continue
        file_frames += 1
        try:
            match = re.fullmatch(r'record-([1-9][0-9]*)\.json', frame['name'])
            if not match or not 1 <= int(match[1]) <= 2147483647:
                raise ValueError('Invalid immutable record name')
            seq = int(match[1])
            if seq in files:
                raise ValueError('Duplicate archive record')
            raw = decode(frame, 'body_base64', 'sha256')
            if type(frame['size']) is not int or frame['size'] != len(raw):
                raise ValueError('Archive size differs')
            files.add(seq)
            if raw != canonical(record_for(run, seq)) + b'\n':
                failed.append(f'Published record {seq}: actual archived bytes differ from deterministic record')
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            blocked.append('Archive evidence: ' + str(exc))
            archive_complete = False
    if aft and aft[0].get('files') != file_frames:
        blocked.append('Archive file count differs')
        archive_complete = False
    archive_required = (acknowledgements if baseline_slots is None else
                        acknowledgements & {offset + s + 1 for s in required_slots})
    missing = sorted(archive_required - files)
    if missing and archive_complete:
        failed.append('Acknowledged record files missing from complete archive: ' + ','.join(map(str, missing)))
    elif missing:
        blocked.append('Cannot establish presence of all acknowledged records from incomplete archive')
    result.update({'assessment': 'Failed' if failed else ('Blocked' if blocked else 'Observed'),
                   'counts': counts, 'acknowledged_sequences': sorted(acknowledgements),
                   'published_records': len(files), 'other_entries': other_entries,
                   'failures': list(dict.fromkeys(failed)), 'problems': list(dict.fromkeys(blocked))})
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--contract', type=Path, required=True)
    parser.add_argument('--observation', type=Path, required=True)
    parser.add_argument('--archive', type=Path, required=True)
    parser.add_argument('--baseline-slots', type=int, help='Evaluate only pre-mutation prefix; never qualifies final window')
    args = parser.parse_args()
    result = evaluate(json.loads(args.contract.read_bytes()), args.observation.read_bytes(), args.archive.read_bytes(),
                      baseline_slots=args.baseline_slots)
    print(json.dumps(result, indent=2))
    return 0 if result['assessment'] == 'Observed' else 2


if __name__ == '__main__':
    raise SystemExit(main())
