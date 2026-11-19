#!/usr/bin/env python3
"""Assess captured LVMS operator runtime against the exact checked bundle CSV.

Read-only/pure: callers must capture and preserve all API inputs, tie expected_csv
back to the checked catalog-owned bundle, and separately qualify storage operands.
"""

import copy


def normalized_env(value):
    """Apply only the core ObjectFieldSelector apiVersion=v1 default."""
    value = copy.deepcopy(value)
    source = value.get('valueFrom', {})
    if isinstance(source, dict) and isinstance(source.get('fieldRef'), dict):
        source['fieldRef'].setdefault('apiVersion', 'v1')
    return value


def evaluate(candidate, expected_csv, csv, deployment, replicasets, pods, node):
    problems = []
    def require(ok, message):
        if not ok:problems.append(message)
    try:
        ns, name, image = candidate['installation_namespace'], candidate['csv'], candidate['operator_image']
        require(csv['metadata']['name'] == name and csv['metadata']['namespace'] == ns and
                bool(csv['metadata']['uid']), 'Installed CSV identity differs')
        require(csv['status']['phase'] == 'Succeeded', 'CSV has not succeeded')
        require(csv['metadata']['annotations']['containerImage'] == image, 'CSV operator annotation differs')
        for field in ('install', 'version', 'relatedImages', 'customresourcedefinitions', 'installModes',
                      'minKubeVersion', 'apiservicedefinitions'):
            require(csv['spec'].get(field) == expected_csv['spec'].get(field), 'Installed CSV differs in ' + field)
        expected = expected_csv['spec']['install']['spec']['deployments']
        require(len(expected) == 1, 'Expected exactly one pinned operator Deployment')
        expected = expected[0]
        require(deployment['metadata']['name'] == expected['name'] and
                deployment['metadata']['namespace'] == ns and bool(deployment['metadata']['uid']),
                'Operator Deployment identity differs')
        require(any(o.get('kind') == 'ClusterServiceVersion' and o.get('uid') == csv['metadata']['uid']
                    for o in deployment['metadata'].get('ownerReferences', [])), 'Deployment owner is not installed CSV')
        desired = deployment['spec'].get('replicas', 1)
        status = deployment['status']
        require(desired == 1 and status.get('observedGeneration') == deployment['metadata']['generation'] and
                all(status.get(k, 0) == desired for k in ('replicas', 'updatedReplicas', 'readyReplicas', 'availableReplicas')) and
                status.get('unavailableReplicas', 0) == 0, 'Operator Deployment is not fully current and available')
        expected_pod = expected['spec']['template']['spec']
        template = deployment['spec']['template']['spec']
        require(template.get('serviceAccountName', 'default') == expected_pod.get('serviceAccountName', 'default'),
                'Operator service account differs')
        wanted = {c['name']: c for c in expected_pod['containers']}
        declared = {c['name']: c for c in template['containers']}
        require(len(wanted) == len(declared) == 1 and set(wanted) == set(declared), 'Operator container set differs')
        for key, original in wanted.items():
            actual = declared[key]
            require(original['image'] == actual['image'] == image, 'Operator container image differs')
            for field in ('command', 'args', 'envFrom'):
                require(actual.get(field, []) == original.get(field, []), 'Operator container differs in ' + field)
            wanted_env = {v['name']: normalized_env(v) for v in original.get('env', [])}
            actual_env = {v['name']: normalized_env(v) for v in actual.get('env', [])}
            require(all(actual_env.get(k) == v for k, v in wanted_env.items()), 'Operator declared environment changed')
            extras = set(actual_env) - set(wanted_env)
            require(extras <= {'OPERATOR_CONDITION_NAME'} and all(actual_env[k].get('value') == name for k in extras),
                    'Unexpected operator environment injection')
        rs_uids = {r['metadata']['uid'] for r in replicasets
                   if r['metadata'].get('namespace') == ns and any(o.get('kind') == 'Deployment' and
                       o.get('uid') == deployment['metadata']['uid'] for o in r['metadata'].get('ownerReferences', []))}
        owned = [p for p in pods if p['metadata'].get('namespace') == ns and any(o.get('kind') == 'ReplicaSet' and
                     o.get('uid') in rs_uids for o in p['metadata'].get('ownerReferences', [])) and
                     not p['metadata'].get('deletionTimestamp')]
        require(len(owned) == 1, 'Expected exactly one nonterminating operator Pod owned through its ReplicaSet')
        pod = owned[0]
        require(all(any(c.get('type') == kind and c.get('status') == 'True' for c in pod['status'].get('conditions', [])) for kind in ('Ready', 'ContainersReady')), 'Operator Pod readiness conditions are not True')
        require(pod['status']['phase'] == 'Running' and pod['spec']['nodeName'] == node['metadata']['name'],
                'Operator Pod is not running on the captured initial node')
        require(node['status']['nodeInfo']['architecture'] == 'amd64', 'Expected pinned amd64 node')
        require(any(c.get('type') == 'Ready' and c.get('status') == 'True' for c in node['status']['conditions']),
                'Initial node is not Ready')
        statuses = {v['name']: v for v in pod['status']['containerStatuses']}
        require(set(statuses) == set(wanted) and all(v.get('ready') is True and 'running' in v.get('state', {})
                    for v in statuses.values()), 'Operator containers are not Ready/running')
        require({c['name']: c['image'] for c in pod['spec']['containers']} == {k: image for k in wanted},
                'Running Pod image specification differs')
        pod_containers = {c['name']: c for c in pod['spec']['containers']}
        for key, declared_container in declared.items():
            for field in ('command', 'args', 'env', 'envFrom'):
                require(pod_containers[key].get(field, []) == declared_container.get(field, []), 'Running operator Pod differs in ' + field)
        require(pod['spec'].get('serviceAccountName', 'default') == template.get('serviceAccountName', 'default'), 'Running operator service account differs')
        repo = image.split('@')[0]
        accepted = {image, repo + '@' + candidate['operator_amd64_manifest']}
        observed = {}
        for key, value in statuses.items():
            image_id = value.get('imageID', '').removeprefix('docker-pullable://')
            require(image_id in accepted, 'Actual operator image ID differs from verified immutable index/amd64 manifest')
            observed[key] = {'image': value.get('image'), 'imageID': value.get('imageID'),
                             'containerID': value.get('containerID'), 'restartCount': value.get('restartCount')}
        result = {'csv_uid': csv['metadata']['uid'], 'deployment_uid': deployment['metadata']['uid'],
                  'pod_uid': pod['metadata']['uid'], 'node_uid': node['metadata']['uid'],
                  'observed_images': observed}
    except (KeyError, TypeError, ValueError, IndexError, AttributeError):
        problems.append('Runtime evidence is missing or malformed')
        result = {}
    return dict(result, schema='lvms-operator-runtime-v1',
                assessment='Blocked' if problems else 'Operator snapshot qualified',
                problems=list(dict.fromkeys(problems)),
                scope='Captured pinned operator only; operands, disks, PVC and live LVMS cases are separate')
