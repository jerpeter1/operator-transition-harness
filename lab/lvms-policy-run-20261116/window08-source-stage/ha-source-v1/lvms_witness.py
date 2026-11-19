#!/usr/bin/env python3
"""Durably ingest replayable acknowledgement snapshots on independent storage.

Input is stdout from the LVMS writer, retrieved with read-only pod logs. A later
fetch may replay the same prefix; differing replays or missing sequences refuse
ingestion. This never runs or restarts the workload. The raw witness contains
only acknowledgements whose bytes were flushed and fsynced here.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path

from lvms_data_probe import ACK_SCHEMA, canonical, fsync_directory, record_for, write_all


def validate_ack(ack, run_id, sequence):
    if (not isinstance(ack, dict) or ack.get('schema') != ACK_SCHEMA or
            ack.get('run_id') != run_id or type(ack.get('sequence')) is not int or
            ack['sequence'] != sequence or ack.get('checksum_sha256') !=
            record_for(run_id, sequence)['checksum_sha256'] or
            not isinstance(ack.get('restart_id'), str) or not ack['restart_id']):
        raise ValueError('Acknowledgement identity, checksum or sequence differs')
    stamp = dt.datetime.fromisoformat(ack['acknowledged_at'].replace('Z', '+00:00'))
    if stamp.utcoffset() is None:
        raise ValueError('Acknowledgement timestamp has no timezone')


def decode(raw, run_id, *, terminal_allowed=False):
    if raw and not raw.endswith(b'\n'):
        raise ValueError('Truncated acknowledgement snapshot')
    result = []
    terminal = None
    lines = raw.splitlines()
    for index, line in enumerate(lines, 1):
        ack = json.loads(line)
        # The normal writer termination frame is last on the same stdout stream
        # as acknowledgements. Retain it without inventing another acknowledgement.
        if isinstance(ack, dict) and ack.get('event') == 'writer_finished' and terminal_allowed:
            if (index != len(lines) or ack.get('run_id') != run_id or
                    type(ack.get('records')) is not int or ack['records'] != len(result)):
                raise ValueError('Writer completion receipt differs from captured acknowledgements')
            stamp = dt.datetime.fromisoformat(ack['finished_at'].replace('Z', '+00:00'))
            if stamp.utcoffset() is None:
                raise ValueError('Writer completion timestamp has no timezone')
            terminal = ack
            continue
        validate_ack(ack, run_id, index)
        result.append(ack)
    return (result, terminal) if terminal_allowed else result


def ingest(snapshot, witness, run_id):
    witness = Path(witness)
    incoming, terminal = decode(snapshot, run_id, terminal_allowed=True)
    if not incoming:
        raise ValueError('Empty acknowledgement snapshot')
    if witness.is_symlink():
        raise ValueError('Witness must not be a symbolic link')
    previous = witness.read_bytes() if witness.exists() else b''
    existing = decode(previous, run_id)
    if len(incoming) < len(existing) or incoming[:len(existing)] != existing:
        raise ValueError('Acknowledgement history changed or was truncated')
    # The parent must already be independently provisioned. Never create a path
    # on the workload volume as a side effect of a misspelled witness location.
    if not witness.parent.is_dir():
        raise ValueError('Independent witness directory must exist')
    flags = os.O_WRONLY | os.O_APPEND | getattr(os, 'O_NOFOLLOW', 0)
    if not witness.exists():
        flags |= os.O_CREAT | os.O_EXCL
    fd = os.open(witness, flags, 0o600)
    try:
        import fcntl
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if witness.read_bytes() != previous:
            raise ValueError('Witness changed concurrently')
        for ack in incoming[len(existing):]:
            write_all(fd, canonical(ack) + b'\n')
            os.fsync(fd)
        os.fsync(fd)
        fsync_directory(witness.parent)
    finally:
        os.close(fd)
    raw = witness.read_bytes()
    return {'schema': 'lvms-witness-ingest-v1', 'run_id': run_id,
            'captured_at': dt.datetime.now(dt.timezone.utc).isoformat(),
            'acknowledged_high_water': len(incoming), 'new_records': len(incoming) - len(existing),
            'witness_sha256': hashlib.sha256(raw).hexdigest(),
            'source_snapshot_sha256': hashlib.sha256(snapshot).hexdigest(),
            'writer_finished': terminal,
            'scope': 'Durable captured acknowledgements only; workload window completeness is separate'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--snapshot', required=True)
    parser.add_argument('--witness', required=True)
    parser.add_argument('--run-id', required=True)
    args = parser.parse_args()
    try:
        result = ingest(Path(args.snapshot).read_bytes(), args.witness, args.run_id)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        print(json.dumps({'assessment': 'Blocked', 'problem': str(exc)}))
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
