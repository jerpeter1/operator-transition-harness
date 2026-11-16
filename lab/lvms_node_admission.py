#!/usr/bin/env python3
"""Preview a run-bound LVMS node admission label patch; never apply it.

Before any patch is applied, independently bind host/guest identities, whole blank
owned disk inventory and the correct transition stage. Patches for added nodes
must follow the immutable first-mutation marker. This renderer proves neither
that prerequisite nor disk eligibility; no caller-supplied green flag substitutes
for raw evidence. Existing labels are retained and UID/resourceVersion are tested.
"""
import argparse
import copy
import json
from pathlib import Path
import re

from render_lvms_fixture import ADMISSION_LABEL


def render(node, run_id, expected_hostname):
    if not isinstance(run_id, str) or not re.fullmatch('[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', run_id):
        raise ValueError('Explicit DNS-safe run ID required')
    if not isinstance(expected_hostname, str) or not re.fullmatch('[a-z0-9][a-z0-9.-]*', expected_hostname):
        raise ValueError('Explicit plan-bound node hostname required')
    if node.get('kind') != 'Node' or node.get('apiVersion') != 'v1':
        raise ValueError('Capture must be a Kubernetes Node')
    metadata = node['metadata']
    if metadata['name'] != expected_hostname or metadata.get('namespace'):
        raise ValueError('Node does not match the expected cluster-scoped identity')
    for key in ('uid', 'resourceVersion'):
        if not isinstance(metadata.get(key), str) or not metadata[key]:
            raise ValueError('Exact Node UID/resourceVersion required')
    labels = metadata['labels']
    if not isinstance(labels, dict) or labels.get('kubernetes.io/hostname') != expected_hostname:
        raise ValueError('Node hostname label differs from its bound identity')
    if ADMISSION_LABEL in labels:
        raise ValueError('Node already carries an admission label; inspect original action, never overwrite')
    escaped = ADMISSION_LABEL.replace('~', '~0').replace('/', '~1')
    patch = [
        {'op': 'test', 'path': '/metadata/uid', 'value': metadata['uid']},
        {'op': 'test', 'path': '/metadata/resourceVersion', 'value': metadata['resourceVersion']},
        {'op': 'test', 'path': '/metadata/labels', 'value': copy.deepcopy(labels)},
        {'op': 'add', 'path': '/metadata/labels/' + escaped, 'value': run_id}]
    return {'schema': 'lvms-node-admission-preview-v1', 'run_id': run_id, 'node': expected_hostname,
            'node_uid': metadata['uid'], 'patch': patch, 'applied': False,
            'scope': 'Label patch preview only; no blank-disk, stage, mutation-order or live qualification claim'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--node', type=Path, required=True)
    parser.add_argument('--plan', type=Path, required=True)
    parser.add_argument('--index', type=int, choices=(0, 1, 2), required=True)
    args = parser.parse_args()
    plan = json.loads(args.plan.read_bytes())
    result = render(json.loads(args.node.read_bytes()), plan['run'], plan['nodes'][args.index]['hostname'])
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
