#!/usr/bin/env python3
"""Collect a naturally completed run without changing existing receipt bytes.

The frozen collector stops its owned resource observer and collects remote files.
This wrapper archives both serializations when equal JSON values have different
bytes, preserving existing canonical receipts and every collected byte string.
It refuses to run before the original HTTP window finishes naturally. The park
phase uses the unchanged graceful parking script after terminal evaluation.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys

METADATA = ('http-baseline-600-result.json', 'http-process.json',
            'resource-latest.json', 'resource-monitor-launch.json',
            'resource-monitor-finished.json', 'case-events-progress.json',
            'first-mutation.json', 'boot-added-master-1-intent.json',
            'boot-added-master-1.json', 'boot-added-master-2-intent.json',
            'boot-added-master-2.json', 'join-media-master-1.json',
            'join-media-master-2.json', 'observation-finish-receipt.json',
            'join-media-receipt.json')
MUTABLE_LATEST = {'resource-latest.json', 'resource-monitor-finished.json',
                  'observation-finish-receipt.json'}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def write_new(path, raw):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())


def canonical_json(raw):
    def unique(pairs):
        value = {}
        for key, entry in pairs:
            if key in value:
                raise ValueError('Duplicate receipt field')
            value[key] = entry
        return value
    value = json.loads(raw, object_pairs_hook=unique)
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


def require_natural(directory, now=None):
    receipt = json.loads((directory / 'http-natural-completion.json').read_text())
    raw = (directory / 'http-continuous.jsonl').read_bytes()
    rows = raw.splitlines()
    header, summary = json.loads(rows[0]), json.loads(rows[-1])
    end = dt.datetime.fromisoformat(header['started_utc'].replace('Z', '+00:00')) + dt.timedelta(seconds=header['duration_seconds'])
    current = now or dt.datetime.now(dt.timezone.utc)
    if (receipt['sha256'] != digest(raw) or receipt['summary'] != summary
            or summary.get('type') != 'summary'
            or summary.get('observation_complete') is not True
            or summary.get('interrupted') is not False
            or header.get('duration_seconds') != 10800
            or summary.get('considered_slots') != 10800 or current < end):
        raise ValueError('Original declared observation has not completed naturally')
    if (directory / 'ha-http-start-receipt.json').exists():
        ha = json.loads((directory / 'ha-http-finish-receipt.json').read_text())
        if digest((directory / 'ha-http-continuous.jsonl').read_bytes()) != ha['sha256']:
            raise ValueError('Separate HA observer closure is not verified')
    return digest(raw)


def preserve_after_collection(directory, archive, originals):
    records, conflicts = {}, []
    for name, old in originals.items():
        path = directory / name
        collected = path.read_bytes()
        write_new(archive / ('collected-' + name), collected)
        try:
            same_values = canonical_json(old) == canonical_json(collected)
            valid_json = True
        except (ValueError, TypeError):
            same_values, valid_json = False, False
        restore = same_values and old != collected
        if restore or not valid_json or (not same_values and name not in MUTABLE_LATEST):
            temporary = directory / ('.preserve-' + name)
            write_new(temporary, old)
            os.replace(temporary, path)
        if not valid_json or (not same_values and name not in MUTABLE_LATEST):
            conflicts.append(name)
        records[name] = {'original_sha256': digest(old),
                         'collected_sha256': digest(collected),
                         'canonical_sha256': digest(path.read_bytes()),
                         'json_values_equal': same_values,
                         'original_serialization_preserved': restore}
    return records, conflicts


def collect(directory, project, *, phase='collect'):
    phases = {'collect': ('finish-observation.py', 'final-observation-collection', 170),
              'park': ('park.py', 'final-parking-collection', 1100)}
    if phase not in phases:
        raise ValueError('Unknown final observation phase')
    directory, project = Path(directory).resolve(strict=True), Path(project).resolve(strict=True)
    if not directory.is_relative_to(project / 'lab/private'):
        raise ValueError('Expected a private project run directory')
    initial_http = require_natural(directory)
    if phase == 'park':
        evaluated = json.loads((directory / 'gitops-01-result.json').read_text())
        if evaluated.get('case') != 'GITOPS-01' or evaluated.get('status') not in {'Passed', 'Incomplete'}:
            raise ValueError('Terminal full-case evaluation is required before normal parking')
    filename, archive_name, timeout = phases[phase]
    source = directory / filename
    manifest = json.loads((directory / 'generated-source-manifest.json').read_text())
    if digest(source.read_bytes()) != manifest['files'][filename]:
        raise ValueError('Frozen observation collector source differs')
    archive = directory / archive_name
    archive.mkdir(mode=0o700)
    originals = {}
    for name in METADATA:
        path = directory / name
        if path.exists():
            metadata = path.lstat()
            if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid():
                raise ValueError('Unexpected receipt input type or owner')
            originals[name] = path.read_bytes()
            write_new(archive / ('original-' + name), originals[name])
    env = {**os.environ, 'GITOPS_PROJECT_ROOT': str(project), 'GITOPS_RUN_DIR': str(directory)}
    with (archive / 'collector.stdout').open('x') as out, (archive / 'collector.stderr').open('x') as err:
        result = subprocess.run([sys.executable, str(source)], env=env, stdout=out, stderr=err, timeout=timeout)
    records, conflicts = preserve_after_collection(directory, archive, originals)
    http_unchanged = digest((directory / 'http-continuous.jsonl').read_bytes()) == initial_http
    report = {'observed_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
              'phase': phase,
              'collector_exit': result.returncode, 'collector_source_sha256': digest(source.read_bytes()),
              'preserver_source_sha256': digest(Path(__file__).read_bytes()),
              'http_record_unchanged': http_unchanged, 'receipts': records,
              'resource_record_sha256': digest((directory / 'resource-observations.jsonl').read_bytes()),
              'conflicts': conflicts, 'scope': 'Post-test collection only; no verdict or receipt normalization.'}
    write_new(archive / 'receipt-preservation.json', (json.dumps(report, indent=2) + '\n').encode())
    if result.returncode or conflicts or not http_unchanged:
        raise ValueError('Collection incomplete or conflicting; inspect preserved evidence before further action')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-directory', type=Path, required=True)
    parser.add_argument('--project-root', type=Path, required=True)
    parser.add_argument('--phase', choices=('collect', 'park'), default='collect')
    args = parser.parse_args()
    os.umask(0o077)
    report = collect(args.run_directory, args.project_root, phase=args.phase)
    print(json.dumps({'collector_exit': report['collector_exit'], 'conflicts': report['conflicts'],
                      'http_record_unchanged': report['http_record_unchanged']}))


if __name__ == '__main__':
    main()
