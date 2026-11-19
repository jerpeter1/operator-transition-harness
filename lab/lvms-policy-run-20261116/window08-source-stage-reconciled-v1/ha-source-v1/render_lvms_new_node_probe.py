#!/usr/bin/env python3
"""Render a short added-node probe on the existing LVMS class; never apply it.

Creates only uniquely named probe ConfigMap/PVC/Pods. It cannot modify the
singleton LVMCluster, existing class selector, Node labels or primary claim.
Run separately on both admitted added nodes after LVMS-01 is frozen.
"""
import argparse
import copy
import json
from pathlib import Path

from render_lvms_fixture import render as full_fixture


def render(run_id, node, duration, source):
    if node not in ('master-1', 'master-2'):
        raise ValueError('Explicit added-node hostname required')
    if type(duration) is not int or not 1 <= duration <= 600:
        raise ValueError('Explicit finite post-case duration must be 1..600 seconds')
    hosts = [node] + [f'master-{i}' for i in range(3) if f'master-{i}' != node]
    paths = [f'/dev/disk/by-id/virtio-lvms-master-{i}-data' for i in range(3)]
    template = full_fixture(run_id, hosts, paths, 600, source)
    items = [copy.deepcopy(item) for item in template['items']
             if item['kind'] in ('ConfigMap', 'PersistentVolumeClaim', 'Pod')]
    claim = 'probe-' + run_id
    for item in items:
        if item['kind'] == 'PersistentVolumeClaim':
            item['metadata']['name'] = claim
        elif item['kind'] == 'Pod':
            role = 'writer' if item['metadata']['name'] == 'lvms-writer' else 'reader'
            item['metadata']['name'] = role + '-' + run_id
            item['metadata']['labels']['app'] = 'lvms-new-node-' + role
            spec = item['spec']
            spec['volumes'][0]['persistentVolumeClaim']['claimName'] = claim
            if role == 'writer':
                command = spec['containers'][0]['command']
                command[command.index('--duration') + 1] = str(duration)
    return {'apiVersion': 'v1', 'kind': 'List', 'items': items}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--node', choices=('master-1', 'master-2'), required=True)
    parser.add_argument('--duration', type=int, required=True)
    args = parser.parse_args()
    print(json.dumps(render(args.run_id, args.node, args.duration,
                            Path(__file__).with_name('lvms_data_probe.py').read_text()), indent=2))


if __name__ == '__main__':
    main()
