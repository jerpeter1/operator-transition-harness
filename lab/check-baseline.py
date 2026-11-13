#!/usr/bin/env python3
"""Evaluate a collector snapshot, not live health or operator correctness."""
import argparse
import csv
import datetime as dt
import json
import re
from pathlib import Path


_DIGEST = re.compile(r'^sha256:[0-9a-f]{64}$')
_MANIFEST_FIELDS = ('resource', 'started_utc', 'finished_utc', 'exit_code')


def evaluate(directory, expected_digest, expected_nodes, now, max_age):
    failures = []
    captures = {}
    try:
        with (directory / 'capture.tsv').open(newline='') as handle:
            reader = csv.DictReader(handle, delimiter='\t')
            if reader.fieldnames is None or any(field not in reader.fieldnames for field in _MANIFEST_FIELDS):
                return ['Capture manifest is missing required columns']
            for row in reader:
                name = row.get('resource')
                if not name:
                    failures.append('Capture manifest contains a row with no resource name')
                    continue
                if name in captures:
                    failures.append(f'{name}: duplicate capture manifest resource')
                    continue
                captures[name] = row
    except (OSError, csv.Error):
        return ['Missing or unreadable capture manifest']

    def read(name):
        row = captures.get(name)
        if row is None:
            failures.append(name + ': missing capture manifest row')
            return None
        try:
            if any(row.get(field) is None for field in _MANIFEST_FIELDS):
                raise ValueError('incomplete manifest row')
            if row['exit_code'] != '0':
                raise ValueError('capture command failed')
            started = dt.datetime.fromisoformat(row['started_utc'].replace('Z', '+00:00'))
            finished = dt.datetime.fromisoformat(row['finished_utc'].replace('Z', '+00:00'))
            if started.tzinfo is None or started.utcoffset() is None:
                raise ValueError('start timestamp has no timezone')
            if finished.tzinfo is None or finished.utcoffset() is None:
                raise ValueError('finish timestamp has no timezone')
            if started > finished:
                raise ValueError('start timestamp is after finish timestamp')
            age = (now - finished).total_seconds()
            if age < 0:
                raise ValueError('finish timestamp is in the future')
            if age > max_age:
                raise ValueError('capture is stale')
            value = json.loads((directory / (name + '.json')).read_text())
            if not isinstance(value, dict):
                raise ValueError('capture JSON must be an object')
            return value
        except (OSError, UnicodeError, json.JSONDecodeError, KeyError, ValueError, TypeError, OverflowError) as exc:
            detail = str(exc) or 'invalid capture'
            failures.append(f'{name}: {detail}')
            return None

    def read_items(name):
        value = read(name)
        if value is None:
            return []
        items = value.get('items')
        if not isinstance(items, list):
            failures.append(f'{name}: items must be an array')
            return []
        valid = []
        for index, item in enumerate(items):
            if not isinstance(item, dict):
                failures.append(f'{name}: item {index} must be an object')
            else:
                valid.append(item)
        return valid

    def conditions(resource, label, expected):
        status = resource.get('status')
        if not isinstance(status, dict):
            failures.append(f'{label}: status must be an object')
            return
        condition_list = status.get('conditions')
        if not isinstance(condition_list, list):
            failures.append(f'{label}: status.conditions must be an array')
            return
        actual = {}
        for index, condition in enumerate(condition_list):
            if not isinstance(condition, dict):
                failures.append(f'{label}: condition {index} must be an object')
                continue
            condition_type = condition.get('type')
            condition_status = condition.get('status')
            if not isinstance(condition_type, str) or not isinstance(condition_status, str):
                failures.append(f'{label}: condition {index} must have string type and status')
                continue
            actual[condition_type] = condition_status
        for key, value in expected.items():
            if actual.get(key) != value:
                failures.append(f'{label}: {key} must be {value}')

    def resource_label(kind, index, resource):
        metadata = resource.get('metadata')
        if metadata is not None and not isinstance(metadata, dict):
            failures.append(f'{kind} item {index}: metadata must be an object')
            return f'{kind} item {index}'
        name = (metadata or {}).get('name')
        if name is not None and not isinstance(name, str):
            failures.append(f'{kind} item {index}: metadata.name must be a string')
            return f'{kind} item {index}'
        return kind + ' ' + (name or '?')

    if not _DIGEST.fullmatch(expected_digest):
        failures.append('Expected digest must use sha256 followed by 64 lowercase hexadecimal characters')

    nodes = read_items('nodes')
    if len(nodes) != expected_nodes:
        failures.append(f'Expected {expected_nodes} nodes; captured {len(nodes)}')
    for index, node in enumerate(nodes):
        conditions(node, resource_label('node', index, node), {'Ready': 'True'})

    version = read('clusterversion')
    if version is not None:
        status = version.get('status')
        if not isinstance(status, dict):
            failures.append('ClusterVersion: status must be an object')
        else:
            desired = status.get('desired')
            if not isinstance(desired, dict):
                failures.append('ClusterVersion: status.desired must be an object')
            else:
                image = desired.get('image')
                if not isinstance(image, str):
                    failures.append('ClusterVersion: status.desired.image must be a string')
                elif _DIGEST.fullmatch(expected_digest) and not image.endswith('@' + expected_digest):
                    failures.append('ClusterVersion desired image does not match pinned digest')
        conditions(version, 'ClusterVersion', {'Available': 'True', 'Progressing': 'False', 'Failing': 'False'})

    operators = read_items('clusteroperators')
    if not operators:
        failures.append('No ClusterOperators captured')
    for index, operator in enumerate(operators):
        conditions(operator, resource_label('operator', index, operator),
                   {'Available': 'True', 'Progressing': 'False', 'Degraded': 'False'})

    pools = read_items('machineconfigpools')
    if not pools or not any(isinstance(p.get('metadata'), dict) and p['metadata'].get('name') == 'master'
                            for p in pools):
        failures.append('No master MachineConfigPool captured')
    for index, pool in enumerate(pools):
        conditions(pool, resource_label('pool', index, pool),
                   {'Updated': 'True', 'Updating': 'False', 'Degraded': 'False'})
    return failures


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot', type=Path)
    parser.add_argument('--digest', required=True)
    parser.add_argument('--nodes', type=int, default=1)
    parser.add_argument('--max-age-seconds', type=int, default=600)
    args = parser.parse_args()
    if args.nodes < 1 or args.max_age_seconds < 1:
        parser.error('nodes and max-age-seconds must be positive')
    failures = evaluate(args.snapshot, args.digest, args.nodes, dt.datetime.now(dt.timezone.utc), args.max_age_seconds)
    print(json.dumps({'snapshot_baseline_pass': not failures, 'failures': failures,
                      'scope': 'Node, payload, ClusterOperator and MachineConfigPool snapshot checks only; no operator workload or transition verdict.'}, indent=2))
    raise SystemExit(bool(failures))
