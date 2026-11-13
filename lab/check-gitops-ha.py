#!/usr/bin/env python3
"""Evaluate the separate exploratory GITOPS-03 HA enablement observation."""
import argparse
import copy
import datetime as dt
import json
from pathlib import Path

REVISION = '96585cb6460c3f85142197a808fe51c577525e97'
NAMESPACE = 'operator-lab-gitops'
NAME = 'operator-lab'


def stamp(value):
    result = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    if result.tzinfo is None:
        raise ValueError('timestamps must include timezone')
    return result


def identity(obj, name, kind):
    if obj.get('kind') != kind or obj['metadata'].get('name') != name or obj['metadata'].get('namespace') != NAMESPACE:
        raise ValueError('unexpected ' + kind + ' identity')
    if not obj['metadata'].get('uid'):
        raise ValueError(kind + ' UID missing')


def controller_owned(obj, owner):
    """Require the observed ArgoCD CR to own an operator-managed child."""
    uid = owner['metadata']['uid']
    if not any(ref.get('kind') == 'ArgoCD' and ref.get('name') == NAME and
               ref.get('uid') == uid and ref.get('controller') is True
               for ref in obj['metadata'].get('ownerReferences', [])):
        raise ValueError(obj.get('kind', 'resource') + ' not controller-owned by the observed ArgoCD')


def application_state(obj, when, *, fresh_after=None, fresh_before=None):
    status = obj['status']
    if (status.get('sync', {}).get('status') != 'Synced' or
            status.get('sync', {}).get('revision') != REVISION or
            status.get('health', {}).get('status') != 'Healthy' or
            obj['spec']['source']['targetRevision'] != REVISION):
        raise ValueError('Application not healthy at pinned revision: ' + when)
    reconciled = stamp(status['reconciledAt'])
    if fresh_after is not None and reconciled <= fresh_after:
        raise ValueError('Application was not reconciled after HA enablement')
    if fresh_before is not None and reconciled > fresh_before:
        raise ValueError('Application reconciliation is later than the evidence capture: ' + when)


def ready(obj, replicas):
    metadata, spec, status = obj['metadata'], obj['spec'], obj['status']
    if status.get('observedGeneration', -1) < metadata['generation'] or spec.get('replicas') != replicas:
        raise ValueError('desired generation or replicas not observed')
    for field in ['readyReplicas', 'updatedReplicas', 'replicas']:
        if status.get(field) != replicas:
            raise ValueError(field + ' differs from desired replicas')


def evaluate(data):
    errors = []
    try:
        if data['patch_exit_code'] != 0 or data['interventions']:
            raise ValueError('patch failed or assisted recovery occurred')
        changed = stamp(data['patch_started_utc'])
        if not changed <= stamp(data['patch_finished_utc']) <= stamp(data['capture_started_utc']) <= stamp(data['capture_finished_utc']):
            raise ValueError('patch and capture clocks are not ordered')
        before, patched, after = [data[k] for k in ['before_argocd', 'patched_argocd', 'after_argocd']]
        for obj in [before, patched, after]:
            identity(obj, NAME, 'ArgoCD')
        if len({x['metadata']['uid'] for x in [before, patched, after]}) != 1:
            raise ValueError('ArgoCD was replaced')
        expected = copy.deepcopy(before['spec'])
        if expected['ha']['enabled'] is not False:
            raise ValueError('initial ArgoCD must be non-HA')
        expected['ha']['enabled'] = True
        if patched['spec'] != expected or after['spec'] != expected:
            raise ValueError('HA enablement changed unrelated ArgoCD settings')
        if after['status'].get('phase') != 'Available' or after['status'].get('redis') != 'Running':
            raise ValueError('ArgoCD/Redis not available')
        nodes = data['nodes']['items']
        hostnames = {}
        for node in nodes:
            conditions = {x['type']: x['status'] for x in node['status']['conditions']}
            if conditions.get('Ready') == 'True' and not node.get('spec', {}).get('unschedulable', False):
                hostnames[node['metadata']['name']] = node['metadata']['labels'].get('kubernetes.io/hostname')
        if len(hostnames) != 3 or None in hostnames.values() or len(set(hostnames.values())) != 3:
            raise ValueError('three distinct Ready schedulable hosts required')
        sts = data['statefulset']
        identity(sts, NAME + '-redis-ha-server', 'StatefulSet')
        controller_owned(sts, after)
        ready(sts, 3)
        terms = sts['spec']['template']['spec']['affinity']['podAntiAffinity']['requiredDuringSchedulingIgnoredDuringExecution']
        label = {'app.kubernetes.io/name': NAME + '-redis-ha'}
        if not any(t.get('topologyKey') == 'kubernetes.io/hostname' and t.get('labelSelector', {}).get('matchLabels') == label for t in terms):
            raise ValueError('required Redis hostname anti-affinity missing')
        pods = data['redis_pods']['items']
        if len(pods) != 3:
            raise ValueError('exactly three Redis pods required')
        placed = set()
        redis_uids = set()
        for pod in pods:
            metadata, status = pod['metadata'], pod['status']
            if metadata.get('namespace') != NAMESPACE or metadata.get('labels', {}).get('app.kubernetes.io/name') != label['app.kubernetes.io/name']:
                raise ValueError('Redis pod identity/labels differ')
            if not any(o.get('uid') == sts['metadata']['uid'] and o.get('controller') is True for o in metadata.get('ownerReferences', [])):
                raise ValueError('Redis pod not owned by the observed StatefulSet')
            statuses = status.get('containerStatuses', [])
            if status.get('phase') != 'Running' or not statuses or not all(c.get('ready') is True for c in statuses) or not any(c.get('type') == 'Ready' and c.get('status') == 'True' for c in status.get('conditions', [])):
                raise ValueError('Redis pod not fully Ready')
            node = pod['spec'].get('nodeName')
            if node not in hostnames:
                raise ValueError('Redis pod scheduled outside qualified hosts')
            placed.add(hostnames[node]); redis_uids.add(metadata['uid'])
        if len(placed) != 3 or len(redis_uids) != 3:
            raise ValueError('Redis replicas do not span three distinct hosts')
        proxy = data['haproxy_deployment']
        identity(proxy, NAME + '-redis-ha-haproxy', 'Deployment')
        controller_owned(proxy, after)
        if proxy.get('spec', {}).get('selector', {}).get('matchLabels') != {'app.kubernetes.io/name': NAME + '-redis-ha-haproxy'}:
            raise ValueError('HAProxy Deployment selector differs from the pinned operator configuration')
        if proxy['spec']['selector'].get('matchExpressions'):
            raise ValueError('HAProxy Deployment selector has unexpected expressions')
        ready(proxy, 3)
        if proxy['status'].get('availableReplicas') != 3:
            raise ValueError('Redis proxy replicas unavailable')
        services = {x['metadata']['name']: x for x in data['services']['items'] if x['metadata'].get('namespace') == NAMESPACE}
        for service in [NAME + '-redis-ha', NAME + '-redis-ha-haproxy']:
            if service not in services:
                raise ValueError('HA service missing: ' + service)
            expected_label = NAME + ('-redis-ha' if service == NAME + '-redis-ha' else '-redis-ha-haproxy')
            if services[service].get('spec', {}).get('selector') != {'app.kubernetes.io/name': expected_label}:
                raise ValueError('HA service selector differs from the pinned operator configuration: ' + service)
            controller_owned(services[service], after)
            slices = [s for s in data['endpointslices']['items'] if s['metadata'].get('namespace') == NAMESPACE and s['metadata'].get('labels', {}).get('kubernetes.io/service-name') == service]
            if not slices or any(not any(o.get('uid') == services[service]['metadata']['uid'] and o.get('kind') == 'Service' for o in s['metadata'].get('ownerReferences', [])) for s in slices):
                raise ValueError('EndpointSlice not bound to the observed service')
            endpoints = [e for s in slices for e in s.get('endpoints', []) if e.get('conditions', {}).get('ready') is True]
            if service == NAME + '-redis-ha':
                redis_by_uid = {p['metadata']['uid']: p['metadata'] for p in pods}
                endpoint_uids = set()
                for endpoint in endpoints:
                    ref = endpoint.get('targetRef', {})
                    if (ref.get('kind') != 'Pod' or ref.get('namespace') != NAMESPACE or
                            ref.get('uid') not in redis_by_uid or
                            ref.get('name') != redis_by_uid[ref['uid']].get('name')):
                        raise ValueError('Redis service endpoint does not match an owned Ready Redis pod')
                    endpoint_uids.add(ref['uid'])
                if endpoint_uids != redis_uids:
                    raise ValueError('Redis service endpoints do not match all owned Ready Redis pods')
            if service == NAME + '-redis-ha-haproxy':
                proxy_pods = data['haproxy_pods']['items']
                expected_selector = {'app.kubernetes.io/name': NAME + '-redis-ha-haproxy'}
                rs_selector_keys = set(expected_selector) | {'pod-template-hash'}
                replica_sets = {
                    rs['metadata'].get('uid'): rs
                    for rs in data['replicasets']['items']
                    if rs['metadata'].get('namespace') == NAMESPACE
                }
                proxy_by_uid = {}
                for pod in proxy_pods:
                    metadata, status = pod['metadata'], pod['status']
                    if (metadata.get('namespace') != NAMESPACE or
                            any(metadata.get('labels', {}).get(key) != value for key, value in expected_selector.items()) or
                            status.get('phase') != 'Running' or
                            not any(c.get('type') == 'Ready' and c.get('status') == 'True' for c in status.get('conditions', [])) or
                            not status.get('containerStatuses') or
                            not all(c.get('ready') is True for c in status['containerStatuses'])):
                        raise ValueError('HAProxy pod is not a Ready pod selected by the operator Deployment')
                    owners = [o for o in metadata.get('ownerReferences', []) if o.get('controller') is True]
                    if len(owners) != 1 or owners[0].get('kind') != 'ReplicaSet':
                        raise ValueError('HAProxy pod must have exactly one controlling ReplicaSet owner')
                    owner_ref = owners[0]
                    rs = replica_sets.get(owner_ref.get('uid'))
                    rs_match_labels = rs.get('spec', {}).get('selector', {}).get('matchLabels', {}) if rs else {}
                    rs_controllers = [o for o in rs['metadata'].get('ownerReferences', [])
                                      if o.get('controller') is True] if rs else []
                    if (rs is None or owner_ref.get('name') != rs['metadata'].get('name') or
                            rs.get('kind') != 'ReplicaSet' or
                            set(rs_match_labels) != rs_selector_keys or
                            any(rs_match_labels.get(key) != value for key, value in expected_selector.items()) or
                            not rs_match_labels.get('pod-template-hash') or
                            rs.get('spec', {}).get('selector', {}).get('matchExpressions') or
                            len(rs_controllers) != 1 or rs_controllers[0].get('kind') != 'Deployment' or
                            rs_controllers[0].get('name') != proxy['metadata']['name'] or
                            rs_controllers[0].get('uid') != proxy['metadata']['uid']):
                        raise ValueError('HAProxy pod owner chain does not reach the observed operator Deployment')
                    if any(metadata.get('labels', {}).get(key) != value
                           for key, value in rs_match_labels.items()):
                        raise ValueError('HAProxy pod labels do not satisfy its owning ReplicaSet selector')
                    proxy_by_uid[metadata.get('uid')] = metadata
                endpoint_uids = set()
                for endpoint in endpoints:
                    ref = endpoint.get('targetRef', {})
                    if ref.get('kind') != 'Pod' or ref.get('namespace') != NAMESPACE or ref.get('uid') not in proxy_by_uid or ref.get('name') != proxy_by_uid[ref['uid']].get('name'):
                        raise ValueError('HAProxy service endpoint does not match a captured Ready HAProxy pod')
                    endpoint_uids.add(ref['uid'])
                if len(proxy_by_uid) != 3 or endpoint_uids != set(proxy_by_uid):
                    raise ValueError('HAProxy service endpoints do not match three Ready HAProxy pods')
        if NAME + '-redis' in services:
            raise ValueError('old non-HA Redis service remains')
        app, pre_app = data['application'], data['before_application']
        for obj in [app, pre_app]:
            identity(obj, 'operator-lab-http', 'Application')
        if app['metadata']['uid'] != pre_app['metadata']['uid'] or app['spec'] != pre_app['spec']:
            raise ValueError('Application identity/spec changed')
        application_state(pre_app, 'before enablement', fresh_before=changed)
        application_state(app, 'after enablement', fresh_after=changed,
                          fresh_before=stamp(data['capture_finished_utc']))
        elapsed = (stamp(data['capture_finished_utc']) - changed).total_seconds()
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        errors.append(str(exc))
    return {'case': 'GITOPS-03', 'status': 'Observed expected HA behavior' if not errors else 'Not established', 'failures': errors,
            'elapsed_seconds': elapsed if not errors else None, 'availability_verdict': 'Not graded',
            'scope': 'Separate exploratory HA enablement: replica readiness, required placement, service endpoints and pinned Application reconciliation. HTTP and platform/headroom evidence are evaluated separately. No outage SLA or full SNO-to-HA GITOPS-01 verdict.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('record', type=Path)
    args = parser.parse_args()
    result = evaluate(json.loads(args.record.read_text()))
    print(json.dumps(result, indent=2))
    return 0 if not result['failures'] else 2


if __name__ == '__main__':
    raise SystemExit(main())
