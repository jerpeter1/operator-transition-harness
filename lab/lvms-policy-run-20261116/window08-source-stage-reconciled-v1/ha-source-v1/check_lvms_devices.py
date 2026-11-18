#!/usr/bin/env python3
"""Check a normalized, private LVMS device inventory without contacting a lab.

This checks supplied evidence only. It cannot authorize device use or replace
fresh host/guest identity, alias, backing-file and signature verification.
"""
import argparse
import datetime as dt
import json
import sys


def evaluate(inventory, now, max_age_seconds, stage='three-node'):
    problems = []

    def require(condition, message):
        if not condition:
            problems.append(message)

    try:
        require(type(max_age_seconds) is int and max_age_seconds > 0,
                'A positive explicit evidence age limit is required')
        require(inventory['schema'] == 'lvms-device-inventory-v1', 'Unknown schema')
        captured = dt.datetime.fromisoformat(inventory['captured_at'].replace('Z', '+00:00'))
        require(captured.utcoffset() is not None and now.utcoffset() is not None,
                'Evidence and evaluation times must include timezones')
        age = (now - captured).total_seconds()
        require(0 <= age <= max_age_seconds, 'Inventory is future-dated or stale')
        require(stage in ('sno', 'addition', 'three-node'), 'Unknown inventory stage')
        expected_nodes = 3 if stage == 'three-node' else 1
        expected_initial = 0 if stage == 'addition' else 1
        nodes = inventory['nodes']
        protected_backings = inventory['protected_backing_ids']
        require(type(protected_backings) is list and bool(protected_backings) and
                all(isinstance(x, str) and x for x in protected_backings),
                'Protected host backing identities are required')
        require(type(nodes) is list and len(nodes) == expected_nodes,
                'Inventory node count differs from the explicit stage')
        node_ids, guest_ids, backing_ids = set(), set(), set()
        for node in nodes:
            name, guest = node['node'], node['guest_uuid']
            require(isinstance(name, str) and bool(name) and name not in node_ids,
                    'Node names must be nonempty and unique')
            require(isinstance(guest, str) and bool(guest) and guest not in guest_ids,
                    'Guest identities must be nonempty and unique')
            node_ids.add(name)
            guest_ids.add(guest)
            require(node['role'] in ('initial', 'addition'), 'Unknown planned node role')
            # Canonical IDs must include OS/retained/LSO disks and all their aliases.
            protected = node['protected_device_ids']
            require(type(protected) is list and bool(protected) and
                    all(isinstance(x, str) and x for x in protected),
                    'Protected OS/retained/LSO device identities are required')
            devices = node['devices']
            require(type(devices) is list and bool(devices), 'Each node needs an explicit test disk')
            device_ids, paths = set(), set()
            for device in devices:
                canonical, path, backing = (device['canonical_id'], device['path'],
                                            device['backing_id'])
                require(isinstance(canonical, str) and bool(canonical) and
                        canonical not in device_ids and canonical not in protected,
                        'Test disk is duplicated, unbound or overlaps a protected device')
                require(isinstance(path, str) and path.startswith('/dev/disk/by-id/') and
                        len(path) > len('/dev/disk/by-id/') and
                        all(x not in ('', '.', '..') for x in path.split('/')[1:]) and
                        path not in paths, 'Unique stable by-id paths required')
                require(isinstance(backing, str) and bool(backing) and backing not in backing_ids
                        and backing not in protected_backings,
                        'Guest disks must have distinct bound backing identities')
                require(device['owner'] == 'lvms-test', 'Disk is not allocated exclusively to LVMS')
                require(device['whole_disk'] is True, 'Whole test disks required')
                require(device['read_only'] is False, 'Read-only state unknown or enabled')
                require(type(device['size_bytes']) is int and device['size_bytes'] > 0,
                        'Positive observed disk size required')
                for field in ('mountpoints', 'signatures', 'holders', 'partitions'):
                    require(type(device[field]) is list and device[field] == [],
                            f'Test disk has {field} or evidence is absent')
                device_ids.add(canonical)
                paths.add(path)
                backing_ids.add(backing)
        require(sum(n['role'] == 'initial' for n in nodes) == expected_initial and
                sum(n['role'] == 'addition' for n in nodes) == expected_nodes - expected_initial,
                'Inventory roles differ from the explicit stage')
    except (KeyError, TypeError, ValueError, AttributeError):
        problems.append('Inventory is malformed or required evidence is missing')
    return {
        'schema': 'lvms-device-assessment-v1',
        'stage': stage,
        'assessment': 'Blocked' if problems else 'Eligible snapshot',
        'problems': list(dict.fromkeys(problems)),
        'case_status': {case: 'Not run' for case in ('LVMS-01', 'LVMS-02', 'LVMS-03')},
        'scope': 'Supplied device evidence only; no installation authorization, capacity or transition verdict',
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inventory')
    parser.add_argument('--stage', choices=('sno', 'addition', 'three-node'), default='three-node',
                        help='Blank-device snapshots only; qualify each addition before its admission label, not after LVMS consumes it')
    parser.add_argument('--max-age-seconds', required=True, type=int,
                        help='Explicit capture freshness bound, not an acceptance SLA')
    args = parser.parse_args()
    try:
        with open(args.inventory) as stream:
            inventory = json.load(stream)
    except (OSError, ValueError):
        print(json.dumps({'assessment': 'Blocked', 'problems': ['Cannot read inventory JSON']}))
        return 2
    result = evaluate(inventory, dt.datetime.now(dt.timezone.utc), args.max_age_seconds, args.stage)
    print(json.dumps(result, indent=2))
    return 2 if result['assessment'] == 'Blocked' else 0


if __name__ == '__main__':
    sys.exit(main())
