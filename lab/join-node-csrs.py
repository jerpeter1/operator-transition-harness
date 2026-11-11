#!/usr/bin/env python3
"""Bounded node-join observer with optional identity-scoped CSR approval only.

Never creates, boots, deletes or reconfigures a VM, network or topology. Default
mode is read-only. --approve is a separate explicit write option. Trust/key pins
must already exist in the private plan; no key is learned from API requests.
"""
import argparse
import datetime as dt
import importlib.util
import json
import math
import os
from pathlib import Path
import sys
import time


# Match the existing snapshot qualification policy; kubelet may report every five minutes.
MAX_HEARTBEAT_AGE_SECONDS = 600


def node_readiness(data, expected_names, now):
    nodes = data['items']
    if not isinstance(nodes, list) or len(nodes) != 3:
        return False
    if {node['metadata']['name'] for node in nodes} != set(expected_names):
        raise ValueError('node identities differ from the three expected names')
    for node in nodes:
        if ('node-role.kubernetes.io/control-plane' not in node['metadata']['labels']
                or node.get('spec', {}).get('unschedulable', False) is not False):
            return False
        entries = node['status']['conditions']
        conditions = {entry['type']: entry for entry in entries}
        if len(conditions) != len(entries):
            raise ValueError('duplicate node conditions')
        for key, status in [('Ready', 'True'), ('MemoryPressure', 'False'), ('DiskPressure', 'False'), ('PIDPressure', 'False')]:
            if conditions.get(key, {}).get('status') != status:
                return False
        heartbeat = dt.datetime.fromisoformat(conditions['Ready']['lastHeartbeatTime'].replace('Z', '+00:00'))
        if heartbeat.tzinfo is None or not 0 <= (now - heartbeat).total_seconds() <= MAX_HEARTBEAT_AGE_SECONDS:
            return False
    return True


def save(path, value):
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w') as stream:
        json.dump(value, stream, indent=2)
        stream.write('\n')


def observe(approver, plan, evidence, existing_node, approve, timeout=1800, interval=60,
            monotonic=time.monotonic, sleep=time.sleep):
    if timeout <= 0 or not math.isfinite(timeout) or interval != 60:
        raise ValueError('positive bounded timeout and fixed 60-second cadence required')
    # Failed setup must occur before the first API call or CSR approval.
    plan_data = approver.load_json(plan)
    approver.validate_plan(plan_data)
    if existing_node in ('master-1', 'master-2') or not approver.safe_dns_subdomain(existing_node):
        raise ValueError('bind a distinct existing SNO node name')
    if approve and not os.environ.get('KUBECONFIG'):
        raise ValueError('approval requires the existing KUBECONFIG')
    evidence.mkdir(mode=0o700, parents=False, exist_ok=False)
    began = monotonic()
    deadline = began + timeout
    original_run = approver.run
    original_timeout = approver.TIMEOUT_SECONDS
    def bounded_run(argv, **kwargs):
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise approver.Refusal('join deadline reached before next API operation')
        approver.TIMEOUT_SECONDS = min(15, remaining)
        return original_run(argv, **kwargs)
    approver.run = bounded_run
    result = {'status': 'Blocked', 'mode': 'approve' if approve else 'read-only',
              'scope': 'Node join evidence only; no topology or HA-capacity verdict', 'polls': 0}
    try:
        while monotonic() < deadline:
            poll = result['polls']
            args = ['--plan', str(plan), '--allow-empty', '--report', str(evidence / f'csr-{poll:04d}.json')]
            if approve:
                args.append('--approve')
            if approver.main(args) != 0:
                raise ValueError('identity-scoped CSR validation refused; preserve the CSR report/stderr')
            nodes = json.loads(bounded_run(['oc', '--request-timeout=15s', 'get', 'nodes', '-o', 'json']))
            now = dt.datetime.now(dt.timezone.utc)
            save(evidence / f'nodes-{poll:04d}.json', {'observed_utc': now.isoformat(), 'nodes': nodes})
            result['polls'] += 1
            ready = node_readiness(nodes, [existing_node, 'master-1', 'master-2'], now)
            if ready and monotonic() <= deadline:
                result['status'] = 'Three nodes observed Ready'
                break
            # Deterministic slots: skip elapsed slots; never burst to catch up.
            target = began + (math.floor((monotonic() - began) / interval) + 1) * interval
            sleep(max(0, min(target, deadline) - monotonic()))
        else:
            result['reason'] = 'join deadline reached'
        if result['status'] == 'Blocked' and 'reason' not in result:
            result['reason'] = 'join deadline reached'
    except (ValueError, OSError, KeyError, TypeError, AttributeError, approver.Refusal) as exc:
        result['reason'] = str(exc)
    finally:
        approver.run = original_run
        approver.TIMEOUT_SECONDS = original_timeout
        result['elapsed_seconds'] = monotonic() - began
        save(evidence / 'result.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan', required=True, type=Path)
    parser.add_argument('--approver', type=Path, default=Path(__file__).with_name('approve-node-csrs.py'))
    parser.add_argument('--evidence-dir', required=True, type=Path)
    parser.add_argument('--existing-node', required=True)
    parser.add_argument('--approve', action='store_true')
    parser.add_argument('--timeout', type=float, default=1800)
    args = parser.parse_args()
    try:
        spec = importlib.util.spec_from_file_location('identity_csr', args.approver)
        approver = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(approver)
        result = observe(approver, args.plan, args.evidence_dir, args.existing_node, args.approve, args.timeout)
    except (OSError, ValueError, TypeError, AttributeError, ImportError) as exc:
        parser.exit(2, f'Cannot set up node-join observer: {exc}\n')
    print(json.dumps(result, indent=2))
    return 0 if result['status'] == 'Three nodes observed Ready' else 2


if __name__ == '__main__':
    raise SystemExit(main())
