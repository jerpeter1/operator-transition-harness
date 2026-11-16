#!/usr/bin/env python3
"""Render pinned LVMS OLM inputs or check a manual InstallPlan offline.

This module never applies a resource or approves a plan. Runtime capture must
still verify the installed CSV and actual operator/operand image IDs.
"""
import argparse
import json
from pathlib import Path
import re


def binding(path=None):
    path = path or Path(__file__).parents[1] / 'fixtures/lvms-data/release-candidate.json'
    value = json.loads(Path(path).read_text())
    for key in ('catalog_image', 'bundle_image', 'operator_image'):
        if not re.fullmatch(r'[^\s]+@sha256:[0-9a-f]{64}', value[key]):
            raise ValueError('Immutable image reference required: ' + key)
    if value['package'] != 'lvms-operator' or value['installation_namespace'] != 'openshift-lvm-storage':
        raise ValueError('Unexpected operator binding')
    return value


def render(candidate):
    ns = candidate['installation_namespace']
    return {'apiVersion': 'v1', 'kind': 'List', 'items': [
        {'apiVersion': 'v1', 'kind': 'Namespace',
         'metadata': {'name': ns, 'annotations': {'workload.openshift.io/allowed': 'management'}}},
        {'apiVersion': 'operators.coreos.com/v1', 'kind': 'OperatorGroup',
         'metadata': {'name': 'operator-lab-lvms', 'namespace': ns},
         'spec': {'targetNamespaces': [ns]}},
        {'apiVersion': 'operators.coreos.com/v1alpha1', 'kind': 'CatalogSource',
         'metadata': {'name': 'operator-lab-lvms-catalog', 'namespace': 'openshift-marketplace'},
         'spec': {'sourceType': 'grpc', 'image': candidate['catalog_image'],
                  'displayName': 'Pinned LVMS lab catalog', 'publisher': 'Operator lab',
                  'grpcPodConfig': {'securityContextConfig': 'restricted'}}},
        {'apiVersion': 'operators.coreos.com/v1alpha1', 'kind': 'Subscription',
         'metadata': {'name': 'operator-lab-lvms', 'namespace': ns},
         'spec': {'name': candidate['package'], 'channel': candidate['channel'],
                  'source': 'operator-lab-lvms-catalog', 'sourceNamespace': 'openshift-marketplace',
                  'startingCSV': candidate['csv'], 'installPlanApproval': 'Manual'}}]}


def check_plan(plan, candidate):
    problems = []
    try:
        if plan['metadata']['namespace'] != candidate['installation_namespace']:
            problems.append('InstallPlan namespace differs')
        if not plan['metadata'].get('uid') or not plan['metadata'].get('resourceVersion'):
            problems.append('InstallPlan identity/resourceVersion missing')
        if plan['spec']['approval'] != 'Manual' or plan['spec']['approved'] is not False:
            problems.append('Plan must be unapproved and Manual')
        if plan['spec']['clusterServiceVersionNames'] != [candidate['csv']]:
            problems.append('Plan requests another CSV or extra dependency')
        lookups = plan['status']['bundleLookups']
        if len(lookups) != 1 or lookups[0]['path'] != candidate['bundle_image']:
            problems.append('Resolved bundle graph differs from immutable binding')
        steps = plan['status']['plan']
        csv_steps = [step['resource'] for step in steps
                     if step['resource']['kind'] == 'ClusterServiceVersion']
        if len(csv_steps) != 1 or csv_steps[0]['name'] != candidate['csv']:
            problems.append('CSV installation steps differ')
        else:
            resource = csv_steps[0]
            if (resource['sourceName'] != 'operator-lab-lvms-catalog' or
                    resource['sourceNamespace'] != 'openshift-marketplace'):
                problems.append('CSV resolved from an unexpected catalog')
            csv = json.loads(resource['manifest'])
            if csv['metadata']['annotations']['containerImage'] != candidate['operator_image']:
                problems.append('CSV operator image differs')
    except (KeyError, TypeError, ValueError, IndexError):
        problems.append('InstallPlan evidence is missing or malformed')
    return {'schema': 'lvms-install-plan-check-v1',
            'assessment': 'Blocked' if problems else 'Eligible manual plan',
            'problems': problems,
            'scope': 'Offline plan binding only; does not apply, approve or establish installed health'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binding', type=Path)
    parser.add_argument('--check-plan', type=Path)
    args = parser.parse_args()
    candidate = binding(args.binding)
    result = check_plan(json.loads(args.check_plan.read_text()), candidate) if args.check_plan else render(candidate)
    print(json.dumps(result, indent=2))
    return 2 if result.get('assessment') == 'Blocked' else 0


if __name__ == '__main__':
    raise SystemExit(main())
