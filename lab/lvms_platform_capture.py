#!/usr/bin/env python3
"""Capture and re-evaluate LVMS-lane platform/etcd prerequisites read-only.

Stage the existing collector/checkers in STATE/helpers. Every attempt creates a
new private snapshot. A failed attempt is retained and never restarts anything.
"""
import argparse
import datetime as dt
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import subprocess
from types import SimpleNamespace

DIGEST = 'sha256:7ff38a397758086946e04ec5805dfe1f975bb005bb5853aeed50821fca5a6f1c'
DEFAULT_SNO_RECEIPT = 'sno-platform-qualified.json'
RECEIPT_NAME = re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]*\.json\Z')


def validate_sno_receipt_name(name, *, custom, require_sno):
    """Validate the SNO receipt option without touching state or running commands."""
    if custom and not require_sno:
        raise ValueError('--sno-receipt requires --require-sno')
    if (not isinstance(name, str) or not name or name in ('.', '..') or
            Path(name).is_absolute() or '/' in name or '\\' in name or
            not RECEIPT_NAME.fullmatch(name)):
        raise ValueError('SNO receipt must be a safe direct .json filename')
    return name


def validate_sno_receipt_target(base, name):
    """Refuse receipt collisions or symlinks before the evidence collector runs."""
    target = Path(base) / name
    if target.is_symlink() or target.exists():
        raise ValueError('SNO qualification receipt already exists or is a symlink; preserve it')
    return target


def prepare_sno_receipt_target(base, name, *, require_sno):
    """Only reserve the target when this capture can emit an SNO receipt."""
    return validate_sno_receipt_target(base, name) if require_sno else None


def exact_etcd(members, health, nodes):
    expected_names = {node['hostname'] for node in nodes}
    expected_urls = {'https://' + node['ip'] + ':2379' for node in nodes}
    rows = members.get('members') if isinstance(members, dict) else None
    if not isinstance(rows, list) or not isinstance(health, list):
        return ['Missing structured etcd membership/health evidence']
    try:
        names = [row['name'] for row in rows]
        identifiers = [row['ID'] for row in rows]
        endpoints = [row['endpoint'] for row in health]
        urls = [url for row in rows for url in row['clientURLs']]
        if (len(rows) != len(nodes) or len(health) != len(nodes) or
                len(set(names)) != len(nodes) or set(names) != expected_names or
                len(set(identifiers)) != len(nodes) or
                any(row.get('isLearner', False) is not False for row in rows) or
                any(row.get('health') is not True for row in health) or
                len(set(endpoints)) != len(nodes) or set(endpoints) != expected_urls or
                len(urls) != len(nodes) or set(urls) != expected_urls):
            return ['Etcd membership/voters/health do not bind exactly to the expected nodes']
    except (KeyError, TypeError):
        return ['Malformed etcd membership/health evidence']
    return []


def as_text(value):
    return value.decode('utf-8', errors='replace') if isinstance(value, bytes) else (value or '')


def save(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream, indent=2)
        stream.flush()
        os.fsync(stream.fileno())


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--expected-nodes', type=int, choices=(1, 2, 3), required=True)
    parser.add_argument('--phase', required=True)
    parser.add_argument('--require-sno', action='store_true')
    parser.add_argument('--require-ha', action='store_true')
    parser.add_argument('--sno-receipt', help='new direct filename for a successful SNO qualification receipt')
    args = parser.parse_args()
    if not re.fullmatch('[a-z0-9-]+', args.phase) or (args.require_sno and args.expected_nodes != 1):
        parser.error('Invalid phase or SNO node count')
    receipt_name = (args.sno_receipt if args.sno_receipt is not None
                    else DEFAULT_SNO_RECEIPT)
    try:
        validate_sno_receipt_name(receipt_name, custom=args.sno_receipt is not None,
                                  require_sno=args.require_sno)
        sno_receipt_path = prepare_sno_receipt_target(
            args.state_dir, receipt_name, require_sno=args.require_sno)
    except ValueError as exc:
        parser.error(str(exc))
    os.umask(0o077)
    base = args.state_dir.resolve()
    plan = json.loads((base / 'plan.json').read_text())
    assert base == Path('/home/ec2-user') / plan['run'] and plan['run'].startswith('lvms-full-')
    helper = base / 'helpers'
    label = args.phase + '-' + dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    snapshot = base / label
    environment = dict(os.environ, KUBECONFIG=str(base / 'install/auth/kubeconfig'))
    try:
        capture = subprocess.run(['bash', str(helper / 'collect-cluster-evidence.sh'), str(snapshot)],
                                 capture_output=True, text=True, env=environment, timeout=360)
    except subprocess.TimeoutExpired as exc:
        capture = SimpleNamespace(returncode=124, stdout=as_text(exc.stdout), stderr=as_text(exc.stderr))
    save(base / (label + '-capture-command.json'),
         {'exit': capture.returncode, 'stdout': capture.stdout, 'stderr': capture.stderr})
    failures = []
    if capture.returncode != 0:
        failures.append('Snapshot collector did not finish successfully')
    now = dt.datetime.now(dt.timezone.utc)
    checker = load_module(helper / 'check-baseline.py', 'lvms_baseline_check')
    failures.extend(checker.evaluate(snapshot, DIGEST, args.expected_nodes, now, 600))
    sno_result = None
    if args.require_sno:
        sno = load_module(helper / 'qualify-sno.py', 'lvms_sno_check')
        sno_result = sno.evaluate(snapshot, DIGEST, now, 600)
        failures.extend(sno_result['failures'])
    wanted = plan['nodes'][:args.expected_nodes]
    try:
        nodes = json.loads((snapshot / 'nodes.json').read_text())['items']
        if {n['metadata']['name'] for n in nodes} != {n['hostname'] for n in wanted}:
            failures.append('Registered node names differ from retained fixture plan')
        for node in nodes:
            conditions = {c['type']: c['status'] for c in node['status']['conditions']}
            if any(conditions.get(k) != 'False' for k in ('MemoryPressure', 'DiskPressure', 'PIDPressure')):
                failures.append('A node has pressure or missing pressure evidence')
        infrastructure = json.loads((snapshot / 'infrastructure.json').read_text())
        if args.require_ha and any(infrastructure['status'].get(k) != 'HighlyAvailable'
                for k in ('controlPlaneTopology', 'infrastructureTopology')):
            failures.append('Expected HA platform topology is not observed')
    except (OSError, ValueError, KeyError, TypeError):
        failures.append('Node/topology snapshot evidence is incomplete')
    etcd = {}
    commands = {
        'members': ['member', 'list', '-w', 'json'],
        'health': ['endpoint', 'health', '--cluster', '-w', 'json']}
    for name, tail in commands.items():
        command = ['oc', '--kubeconfig=' + str(base / 'install/auth/kubeconfig'), '--request-timeout=20s',
                   'exec', '-n', 'openshift-etcd', 'etcd-master-0', '-c', 'etcd', '--', 'etcdctl',
                   '--dial-timeout=5s', '--command-timeout=8s'] + tail
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        except subprocess.TimeoutExpired as exc:
            result = SimpleNamespace(returncode=124, stdout=as_text(exc.stdout), stderr=as_text(exc.stderr))
        etcd[name] = {'exit': result.returncode, 'stdout': result.stdout, 'stderr': result.stderr}
    save(snapshot / 'exact-etcd-raw.json', etcd)
    try:
        if any(item['exit'] != 0 for item in etcd.values()):
            failures.append('Etcd capture command failed')
        else:
            failures.extend(exact_etcd(json.loads(etcd['members']['stdout']),
                                       json.loads(etcd['health']['stdout']), wanted))
    except (ValueError, KeyError, TypeError):
        failures.append('Etcd command output is malformed')
    hashes = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
              for p in snapshot.iterdir() if p.is_file()}
    result = {'schema': 'lvms-platform-prerequisites-v1', 'run': plan['run'],
              'observed_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
              'snapshot': str(snapshot), 'expected_nodes': args.expected_nodes,
              'snapshot_prerequisites_pass': not failures, 'failures': failures,
              'plan_sha256': hashlib.sha256((base / 'plan.json').read_bytes()).hexdigest(),
              'snapshot_hashes': hashes, 'sno': sno_result,
              'scope': 'Read-only platform and exact etcd prerequisites only; no LVMS case verdict'}
    save(base / (label + '-qualification.json'), result)
    if args.require_sno and not failures:
        save(sno_receipt_path, result)
    print(json.dumps(result))
    return 0 if not failures else 2


if __name__ == '__main__':
    raise SystemExit(main())
