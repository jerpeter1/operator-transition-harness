#!/usr/bin/env python3
"""Check SNO snapshot prerequisites; never contact or modify a cluster."""
import argparse
import csv
import datetime as dt
import importlib.util
import json
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location('check_baseline', Path(__file__).with_name('check-baseline.py'))
_BASELINE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_BASELINE)
SCOPE = ('Snapshot prerequisites only. Does not qualify host capacity, hardware, routing, '
         'transition readiness, CLI invocation, or operator behavior.')


def require(value, message):
    if not value:
        raise ValueError(message)


def field(value, key, kind):
    require(isinstance(value, dict), f'parent of {key} must be an object')
    result = value.get(key)
    require(isinstance(result, kind), f'{key} must be {kind.__name__}')
    return result


def evaluate(directory, expected_digest, now, max_age=600):
    try:
        failures = _BASELINE.evaluate(directory, expected_digest, 1, now, max_age)
    except (OSError, UnicodeError, ValueError, TypeError, KeyError, OverflowError) as exc:
        failures = [f'Baseline snapshot evaluation failed: {exc}']
    identity = {}
    captures = {}
    try:
        with (directory / 'capture.tsv').open(newline='') as handle:
            for row in csv.DictReader(handle, delimiter='\t'):
                name = row.get('resource')
                require(name and name not in captures, 'missing or duplicate capture resource')
                captures[name] = row
    except (OSError, UnicodeError, csv.Error, ValueError) as exc:
        failures.append(str(exc))

    def read(name):
        row = captures.get(name)
        require(isinstance(row, dict), 'missing capture manifest row')
        require(row.get('exit_code') == '0', 'capture command failed')
        started = dt.datetime.fromisoformat(row['started_utc'].replace('Z', '+00:00'))
        finished = dt.datetime.fromisoformat(row['finished_utc'].replace('Z', '+00:00'))
        require(started.tzinfo is not None and finished.tzinfo is not None, 'timestamps need timezones')
        require(started <= finished, 'start after finish')
        require(0 <= (now - finished).total_seconds() <= max_age, 'stale or future capture')
        result = json.loads((directory / f'{name}.json').read_text())
        require(isinstance(result, dict), 'JSON must be an object')
        return result

    desired_version = None
    for name in ('clusterversion', 'infrastructure', 'featuregates', 'network', 'nodes'):
        try:
            data = read(name)
            if name == 'clusterversion':
                cluster_id = field(field(data, 'spec', dict), 'clusterID', str)
                require(bool(cluster_id.strip()), 'empty clusterID')
                identity['clusterID'] = cluster_id
                status = field(data, 'status', dict)
                desired = field(status, 'desired', dict)
                desired_version = field(desired, 'version', str)
                require(bool(desired_version.strip()), 'empty desired version')
                history = field(status, 'history', list)
                require(bool(history), 'missing release history')
                latest = history[0]
                require(field(latest, 'state', str) == 'Completed', 'latest history is not Completed')
                require(field(latest, 'version', str) == desired_version, 'history version differs from desired')
                require(field(latest, 'image', str).endswith('@' + expected_digest), 'history image differs from pin')
            elif name == 'infrastructure':
                spec = field(data, 'spec', dict)
                require(field(field(spec, 'platformSpec', dict), 'type', str) == 'None', 'platform must be None')
                status = field(data, 'status', dict)
                infra_name = field(status, 'infrastructureName', str)
                require(bool(infra_name.strip()), 'empty infrastructureName')
                identity['infraName'] = infra_name
                for topology in ('controlPlaneTopology', 'infrastructureTopology'):
                    require(field(status, topology, str) == 'SingleReplica', f'{topology} must be SingleReplica')
            elif name == 'featuregates':
                require(field(field(data, 'spec', dict), 'featureSet', str) == 'DevPreviewNoUpgrade',
                        'featureSet must be DevPreviewNoUpgrade')
                gates = field(field(data, 'status', dict), 'featureGates', list)
                require(all(isinstance(g, dict) and isinstance(g.get('version'), str) for g in gates),
                        'malformed versioned feature gates')
                matching = [g for g in gates if g['version'] == desired_version]
                require(desired_version and len(matching) == 1, 'need exactly one feature gate entry for desired version')
                enabled = field(matching[0], 'enabled', list)
                disabled = field(matching[0], 'disabled', list)
                for entries in (enabled, disabled):
                    require(all(isinstance(g, dict) and isinstance(g.get('name'), str) for g in entries),
                            'malformed gate names')
                require(sum(g['name'] == 'MutableTopology' for g in enabled) == 1 and
                        not any(g['name'] == 'MutableTopology' for g in disabled), 'MutableTopology must be enabled')
            elif name == 'network':
                for section in ('spec', 'status'):
                    require(field(field(data, section, dict), 'networkType', str) == 'OVNKubernetes',
                            f'{section}.networkType must be OVNKubernetes')
            else:
                nodes = field(data, 'items', list)
                require(len(nodes) == 1, 'need exactly one node')
                node = nodes[0]
                labels = field(field(node, 'metadata', dict), 'labels', dict)
                require('node-role.kubernetes.io/control-plane' in labels, 'node lacks control-plane role')
                spec = field(node, 'spec', dict)
                require(spec.get('unschedulable', False) is False, 'node must be schedulable')
                conditions = field(field(node, 'status', dict), 'conditions', list)
                actual = {}
                for condition in conditions:
                    key = field(condition, 'type', str)
                    require(key not in actual, 'duplicate node condition')
                    field(condition, 'status', str)
                    actual[key] = condition
                for key, expected in [('Ready', 'True'), ('MemoryPressure', 'False'),
                                      ('DiskPressure', 'False'), ('PIDPressure', 'False')]:
                    condition = actual.get(key)
                    require(isinstance(condition, dict) and condition.get('status') == expected,
                            f'{key} must be {expected}')
                heartbeat = field(actual.get('Ready'), 'lastHeartbeatTime', str)
                heartbeat_time = dt.datetime.fromisoformat(heartbeat.replace('Z', '+00:00'))
                require(heartbeat_time.tzinfo is not None and heartbeat_time.utcoffset() is not None,
                        'Ready lastHeartbeatTime needs a timezone')
                heartbeat_age = (now - heartbeat_time).total_seconds()
                require(heartbeat_age >= 0, 'Ready lastHeartbeatTime is in the future')
                require(heartbeat_age <= max_age, 'Ready lastHeartbeatTime is stale')
        except (OSError, UnicodeError, ValueError, TypeError, KeyError, OverflowError) as exc:
            failures.append(f'{name}: {exc}')
    return {'snapshot_prerequisites_pass': not failures, 'identity': identity, 'failures': failures, 'scope': SCOPE}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('snapshot', type=Path)
    parser.add_argument('--digest', required=True)
    parser.add_argument('--max-age-seconds', type=int, default=600)
    args = parser.parse_args()
    if args.max_age_seconds < 1:
        parser.error('max-age-seconds must be positive')
    result = evaluate(args.snapshot, args.digest, dt.datetime.now(dt.timezone.utc), args.max_age_seconds)
    print(json.dumps(result, indent=2))
    raise SystemExit(not result['snapshot_prerequisites_pass'])
