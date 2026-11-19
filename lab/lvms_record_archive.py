#!/usr/bin/env python3
"""Read immutable record bytes through the independent read-only PVC mount.

Writes JSONL only to stdout. Capture stdout and exit status privately on the host;
use a full archive after observation/drain, or --through-sequence for an immutable
prefix baseline while later sequence files are still being created. Does not
create, modify, repair or delete any PVC file. A complete archive is not a case verdict.
"""
import argparse
import base64
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys


def archive(directory, run_id, output, through_sequence=None):
    if through_sequence is not None and (type(through_sequence) is not int or not 1 <= through_sequence <= 2147483647):
        raise ValueError("Invalid prefix bound")
    directory = Path(directory)
    def emit(row):
        output.write(json.dumps(row, sort_keys=True, separators=(',', ':')) + '\n')
        output.flush()
    emit({'kind': 'archive_start', 'schema': 'lvms-record-archive-v1', 'run_id': run_id,
          'through_sequence': through_sequence, 'captured_at': dt.datetime.now(dt.timezone.utc).isoformat()})
    count, errors = 0, 0
    def selected_names():
        names = sorted(os.listdir(directory))
        if through_sequence is None:
            return names
        return [name for name in names if re.fullmatch(r'record-[1-9][0-9]*\.json', name)
                and int(name[7:-5]) <= through_sequence]
    try:
        names = selected_names()
        for name in names:
            if not re.fullmatch(r'record-[1-9][0-9]*\.json', name):
                emit({'kind': 'other_entry', 'name': name})
                continue
            try:
                fd = os.open(directory / name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                try:
                    before = os.fstat(fd)
                    if not stat.S_ISREG(before.st_mode) or before.st_size > 8192:
                        raise ValueError('Record is not a bounded regular file')
                    chunks = []
                    while True:
                        chunk = os.read(fd, 8193 - sum(map(len, chunks)))
                        if not chunk:
                            break
                        chunks.append(chunk)
                        if sum(map(len, chunks)) > 8192:
                            raise ValueError('Record exceeds bound')
                    raw = b''.join(chunks)
                    after = os.fstat(fd)
                    if (before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
                            after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                        raise ValueError('Record changed during capture')
                finally:
                    os.close(fd)
                emit({'kind': 'file', 'name': name, 'size': len(raw),
                      'body_base64': base64.b64encode(raw).decode(),
                      'sha256': hashlib.sha256(raw).hexdigest()})
                count += 1
            except (OSError, ValueError) as exc:
                errors += 1
                emit({'kind': 'archive_error', 'name': name, 'error': str(exc)})
        if selected_names() != names:
            raise ValueError('Directory entries changed during capture')
    except (OSError, ValueError) as exc:
        errors += 1
        emit({'kind': 'archive_error', 'error': str(exc)})
    emit({'kind': 'archive_finish', 'run_id': run_id, 'files': count,
          'errors': errors, 'complete': errors == 0, 'through_sequence': through_sequence,
          'finished_at': dt.datetime.now(dt.timezone.utc).isoformat()})
    return 0 if errors == 0 else 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-dir', type=Path, required=True)
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--through-sequence', type=int, help='Archive only this immutable prefix; cannot qualify the final window')
    args = parser.parse_args()
    return archive(args.data_dir, args.run_id, sys.stdout, args.through_sequence)


if __name__ == '__main__':
    raise SystemExit(main())
