#!/usr/bin/env python3
"""Render a guarded JSON Patch preview for a pinned LVMS negative fixture.

This tool never applies changes and does not prove that the configured path is
absent on the selected node. The caller must verify that separately.
"""
import argparse
import json
from pathlib import Path
import re


API_VERSION = 'lvm.topolvm.io/v1alpha1'
OPERATOR_NAMESPACE = 'openshift-lvm-storage'
HOSTNAME_LABEL = 'kubernetes.io/hostname'
DEVICE_CLASS_NAME = 'lvms03-missing'
MISSING_PATH = '/dev/disk/by-id/lvms03-intentionally-absent'

_DNS_LABEL = re.compile(r'^[a-z0-9](?:[-a-z0-9]*[a-z0-9])?$', re.ASCII)


def _require(condition, message):
    if not condition:
        raise ValueError(message)


def _valid_dns_subdomain(value):
    return (isinstance(value, str) and 0 < len(value) <= 253 and
            all(0 < len(label) <= 63 and _DNS_LABEL.fullmatch(label)
                for label in value.split('.')))


def _validate_cluster(cluster):
    _require(isinstance(cluster, dict), 'LVMCluster capture must be an object')
    _require(cluster.get('apiVersion') == API_VERSION,
             f'LVMCluster apiVersion must be {API_VERSION}')
    _require(cluster.get('kind') == 'LVMCluster', 'capture kind must be LVMCluster')
    metadata = cluster.get('metadata')
    _require(isinstance(metadata, dict), 'LVMCluster metadata is missing')
    name = metadata.get('name')
    _require(_valid_dns_subdomain(name),
             'LVMCluster name is malformed')
    _require(metadata.get('namespace') == OPERATOR_NAMESPACE,
             f'LVMCluster must be in {OPERATOR_NAMESPACE}')
    uid = metadata.get('uid')
    _require(isinstance(uid, str) and re.fullmatch(r'[A-Za-z0-9-]{8,128}', uid),
             'LVMCluster UID is missing or malformed')
    resource_version = metadata.get('resourceVersion')
    _require(isinstance(resource_version, str) and resource_version,
             'LVMCluster resourceVersion is missing')

    status = cluster.get('status')
    _require(isinstance(status, dict), 'LVMCluster status is missing')
    _require(status.get('ready') is True and status.get('state') == 'Ready',
             'LVMCluster must be healthy (ready=true, state=Ready) before preview')
    conditions = status.get('conditions')
    _require(isinstance(conditions, list), 'LVMCluster status.conditions is missing')
    conditions_by_type = {}
    for condition in conditions:
        if isinstance(condition, dict) and isinstance(condition.get('type'), str):
            _require(condition['type'] not in conditions_by_type,
                     'LVMCluster has duplicate status condition types')
            conditions_by_type[condition['type']] = condition
    expected_conditions = {
        'ResourcesAvailable': ('True', 'ResourcesAvailable'),
        'VolumeGroupsReady': ('True', 'VGsReady'),
    }
    for condition_type, expected in expected_conditions.items():
        condition = conditions_by_type.get(condition_type)
        _require(isinstance(condition, dict) and
                 (condition.get('status'), condition.get('reason')) == expected,
                 f'LVMCluster condition {condition_type} must be True with reason {expected[1]}')

    spec = cluster.get('spec')
    _require(isinstance(spec, dict), 'LVMCluster spec is missing')
    storage = spec.get('storage')
    _require(isinstance(storage, dict), 'LVMCluster spec.storage is missing')
    classes = storage.get('deviceClasses')
    _require(isinstance(classes, list) and classes,
             'LVMCluster must have at least one existing device class')
    names = set()
    paths = set()
    for device_class in classes:
        _require(isinstance(device_class, dict), 'existing device class is malformed')
        name = device_class.get('name')
        _require(isinstance(name, str) and _DNS_LABEL.fullmatch(name),
                 'existing device class name is malformed')
        _require(name not in names, 'LVMCluster has duplicate device class names')
        names.add(name)
        selector = device_class.get('deviceSelector')
        if selector is None:
            selector = {}
        _require(isinstance(selector, dict), 'existing deviceSelector is malformed')
        for field in ('paths', 'optionalPaths'):
            configured = selector.get(field, [])
            _require(isinstance(configured, list), f'existing deviceSelector.{field} is malformed')
            for path in configured:
                _require(isinstance(path, str), f'existing deviceSelector.{field} contains a non-string path')
                paths.add(path)
    _require(DEVICE_CLASS_NAME not in names,
             f'temporary device class {DEVICE_CLASS_NAME} already exists')
    _require(MISSING_PATH not in paths,
             'negative fixture path conflicts with an existing device selector')
    return metadata, spec


def _validate_node(node):
    _require(isinstance(node, dict), 'Node capture must be an object')
    _require(node.get('apiVersion') == 'v1' and node.get('kind') == 'Node',
             'capture must be a core/v1 Node')
    metadata = node.get('metadata')
    _require(isinstance(metadata, dict), 'Node metadata is missing')
    name = metadata.get('name')
    _require(_valid_dns_subdomain(name),
             'Node name is malformed')
    labels = metadata.get('labels')
    _require(isinstance(labels, dict) and labels.get(HOSTNAME_LABEL) == name,
             'Node hostname label must exactly match metadata.name')
    _require(_valid_dns_subdomain(labels[HOSTNAME_LABEL]),
             'Node hostname label is malformed')
    return name


def render(cluster, node):
    """Return JSON Patch operations; never infer that MISSING_PATH is absent."""
    metadata, original_spec = _validate_cluster(cluster)
    hostname = _validate_node(node)
    temporary_class = {
        'name': DEVICE_CLASS_NAME,
        'default': False,
        'nodeSelector': {
            'nodeSelectorTerms': [{
                'matchExpressions': [{
                    'key': HOSTNAME_LABEL,
                    'operator': 'In',
                    'values': [hostname],
                }],
            }],
        },
        'deviceSelector': {
            'paths': [MISSING_PATH],
            'forceWipeDevicesAndDestroyAllData': False,
        },
    }
    return [
        {'op': 'test', 'path': '/metadata/uid', 'value': metadata['uid']},
        {'op': 'test', 'path': '/metadata/resourceVersion',
         'value': metadata['resourceVersion']},
        {'op': 'test', 'path': '/spec', 'value': original_spec},
        {'op': 'add', 'path': '/spec/storage/deviceClasses/-', 'value': temporary_class},
    ]


def _read_json(path):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise SystemExit(f'cannot read JSON capture {path}: {exc}') from exc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--lvmcluster', required=True,
                        help='path to actual captured LVMCluster JSON')
    parser.add_argument('--node', required=True,
                        help='path to actual captured core/v1 Node JSON')
    args = parser.parse_args()
    try:
        patch = render(_read_json(args.lvmcluster), _read_json(args.node))
    except ValueError as exc:
        raise SystemExit(f'fixture preview rejected: {exc}') from exc
    print(json.dumps(patch, indent=2, sort_keys=True))


if __name__ == '__main__':
    main()
