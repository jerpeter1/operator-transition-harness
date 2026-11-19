#!/usr/bin/env python3
"""Capture one retained guest's public SSH host key through an authenticated Pod.

All API/stdout/log captures and receipts are private files in the LVMS state
directory. A normal invocation creates one retained reader Pod; --preview only
performs server-side dry-run and saves the proposed manifest and response.
"""
import argparse
import copy
import datetime as dt
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time
from types import SimpleNamespace


RUN_PATTERN = re.compile(r'lvms-full-[0-9]{8}(?:-[a-z0-9]+)?')


def require(condition, message):
    if not condition:
        raise ValueError(message)


def save(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream, indent=2)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def read_plain_json(path):
    return json.loads(read_plain_bytes(path, 'Input'))


def read_plain_bytes(path, label):
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise ValueError(label + ' is missing or is a symbolic link') from exc
    try:
        metadata = os.fstat(fd)
        require(stat.S_ISREG(metadata.st_mode), label + ' must be a plain file')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            return stream.read()
    finally:
        os.close(fd)


def load_hostkey_module():
    source = Path(__file__).with_name('lvms_public_hostkey.py')
    require(not source.is_symlink(), 'Public host-key helper must not be a symbolic link')
    spec = importlib.util.spec_from_file_location('lvms_public_hostkey_capture_binding', source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ensure_regular_input(path, label):
    require(not path.is_symlink(), label + ' must not be a symbolic link')
    try:
        mode = path.lstat().st_mode
    except OSError as exc:
        raise ValueError(label + ' is missing') from exc
    require(stat.S_ISREG(mode), label + ' must be a plain file')


def read_compare_line(base, name):
    require(isinstance(name, str) and name not in ('', '.', '..') and
            not Path(name).is_absolute() and len(Path(name).parts) == 1 and
            Path(name).name == name,
            '--compare-existing must name a file directly inside state-dir')
    path = base / name
    return read_plain_bytes(path, 'Existing known_hosts input')


def command_capture(base, label, counter, operation, args, *, input_text=None, timeout=30,
                    allow_exit=(0,)):
    command = ['oc', '--request-timeout=20s'] + list(args)
    try:
        result = subprocess.run(command, input=input_text, capture_output=True, text=True,
                                timeout=timeout,
                                env=dict(os.environ, KUBECONFIG=str(base / 'install/auth/kubeconfig')))
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout.decode('utf-8', errors='replace') if isinstance(exc.stdout, bytes) else (exc.stdout or '')
        stderr = exc.stderr.decode('utf-8', errors='replace') if isinstance(exc.stderr, bytes) else (exc.stderr or '')
        result = SimpleNamespace(returncode=124, stdout=stdout, stderr=stderr)
    raw_path = base / (label + '-' + operation + '-' + str(counter[0]).zfill(3) + '-raw.json')
    counter[0] += 1
    save(raw_path, {'command': command, 'exit': result.returncode,
                    'stdout': result.stdout, 'stderr': result.stderr})
    require(result.returncode in allow_exit,
            'Kubernetes command failed; inspect private capture ' + raw_path.name)
    return result.stdout, raw_path


def capture_json(base, label, counter, operation, args):
    output, _ = command_capture(base, label, counter, operation, args)
    try:
        value = json.loads(output)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ValueError(operation + ' returned malformed JSON') from exc
    require(isinstance(value, dict), operation + ' did not return an object')
    return value


def validate_node(node, expected):
    require(node.get('kind') == 'Node' and node.get('metadata', {}).get('name') == expected['hostname'],
            'Node capture differs from the expected hostname')
    require(node.get('metadata', {}).get('uid'), 'Node UID is missing')
    info = node.get('status', {}).get('nodeInfo', {})
    require(isinstance(info.get('systemUUID'), str) and
            info['systemUUID'].lower() == expected['uuid'].lower(),
            'Node system UUID differs from the retained guest')
    conditions = node.get('status', {}).get('conditions', [])
    ready = [condition for condition in conditions if condition.get('type') == 'Ready']
    require(len(ready) == 1 and ready[0].get('status') == 'True', 'Expected Node Ready=True')
    require(info.get('bootID'), 'Node boot ID is missing')
    return node


def validate_followed_preview_node(preview, node):
    """Bind a saved preview to the freshly captured pre-create Node identity."""
    info = node.get('status', {}).get('nodeInfo', {})
    require(isinstance(preview.get('node_uid_before'), str) and
            preview['node_uid_before'] == node.get('metadata', {}).get('uid') and
            isinstance(preview.get('node_boot_id_before'), str) and
            preview['node_boot_id_before'] == info.get('bootID'),
            'Saved preview Node UID/boot ID differs from the fresh pre-create Node')


def validate_followed_preview_identity(preview, expected, compare_existing, existing_hash):
    require(preview.get('run') == expected['run'] and preview.get('index') == expected['index'] and
            preview.get('hostname') == expected['hostname'] and
            preview.get('guest_uuid') == expected['uuid'] and
            preview.get('namespace') == expected['namespace'] and
            preview.get('compare_existing') == compare_existing and
            preview.get('existing_known_hosts_sha256') == existing_hash,
            'Saved preview does not bind this run, node, namespace or existing trust input')


def validate_namespace_capture(namespace_object, namespace):
    require(namespace in ('openshift-lvm-storage', 'openshift-machine-config-operator') and
            namespace_object.get('kind') == 'Namespace' and
            namespace_object.get('metadata', {}).get('name') == namespace,
            'Required allowlisted namespace does not exist')
    if namespace == 'openshift-machine-config-operator':
        labels = namespace_object.get('metadata', {}).get('labels', {})
        require(isinstance(labels, dict) and
                labels.get('pod-security.kubernetes.io/enforce') == 'privileged',
                'Admin namespace must already enforce privileged Pod Security Admission')


def normalize_dryrun(value):
    """Remove only API-generated metadata/status before exact preview comparison."""
    normalized = copy.deepcopy(value)
    metadata = normalized.get('metadata')
    if isinstance(metadata, dict):
        for key in ('uid', 'resourceVersion', 'creationTimestamp', 'managedFields'):
            metadata.pop(key, None)
    normalized.pop('status', None)
    return normalized


def validate_pod_response(pod, requested, require_uid=False):
    require(isinstance(pod, dict) and pod.get('kind') == 'Pod', 'API did not return a Pod')
    metadata = pod.get('metadata', {})
    spec = pod.get('spec', {})
    desired = requested['spec']
    require(metadata.get('name') == requested['metadata']['name'] and
            metadata.get('namespace') == requested['metadata']['namespace'],
            'Pod identity differs from the requested reader')
    if require_uid:
        require(isinstance(metadata.get('uid'), str) and metadata['uid'], 'Created Pod UID is missing')
    require(spec.get('nodeName') == desired['nodeName'] and
            spec.get('restartPolicy') == 'Never' and
            spec.get('automountServiceAccountToken') is False,
            'Pod scheduling, restart or service-account settings differ')
    require(len(spec.get('containers', [])) == 1 and len(spec.get('volumes', [])) == 1,
            'Pod reader must have exactly one container and one volume')
    actual_container = spec['containers'][0]
    wanted_container = desired['containers'][0]
    require(actual_container.get('name') == wanted_container['name'] and
            actual_container.get('image') == wanted_container['image'] and
            actual_container.get('command') == wanted_container['command'] and
            actual_container.get('securityContext') == wanted_container['securityContext'] and
            actual_container.get('volumeMounts') == wanted_container['volumeMounts'],
            'Pod image, command, security or read-only mount differs')
    require(spec['volumes'][0] == desired['volumes'][0], 'Pod hostPath source differs')
    return pod


def main():
    helper = load_hostkey_module()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--index', type=int, choices=(0, 1, 2), required=True)
    parser.add_argument('--namespace', choices=sorted(helper.ALLOWED_NAMESPACES),
                        default=helper.DEFAULT_NAMESPACE)
    parser.add_argument('--compare-existing', help='For index 0, compare against an existing direct child known_hosts file')
    phase = parser.add_mutually_exclusive_group()
    phase.add_argument('--preview', action='store_true', help='Save manifest and server dry-run only; create no Pod')
    phase.add_argument('--follow-preview', help='Create only if a saved direct-child preview and fresh server dry-run match')
    args = parser.parse_args()
    os.umask(0o077)
    require(not args.state_dir.is_symlink(), 'state-dir must not be a symbolic link')
    base = args.state_dir.resolve()
    plan_path = base / 'plan.json'
    plan = read_plain_json(plan_path)
    run = plan.get('run')
    require(isinstance(run, str) and RUN_PATTERN.fullmatch(run) and
            base == Path('/home/ec2-user') / run,
            'Unexpected LVMS state directory or run basename')
    require(len(plan.get('nodes', [])) == 3, 'Expected the retained three-node fixture plan')
    namespace = args.namespace
    marker = base / 'first-mutation.json'
    if args.index == 0:
        require(not marker.exists() and not marker.is_symlink(),
                'Initial host-key capture must precede the first-mutation marker')
        require(args.compare_existing == 'known_hosts.master-0',
                'Index 0 requires --compare-existing known_hosts.master-0')
    else:
        ensure_regular_input(marker, 'first-mutation marker')
        require(args.compare_existing is None,
                'Added-node captures emit a new binding receipt and never compare or replace trust')

    kubeconfig = base / 'install/auth/kubeconfig'
    ensure_regular_input(kubeconfig, 'Authenticated kubeconfig')
    expected_node = plan['nodes'][args.index]
    hostname = expected_node.get('hostname')
    require(hostname == 'master-' + str(args.index), 'Plan node order differs from the retained topology')
    expected = {'run': run, 'index': args.index, 'hostname': hostname,
                'uuid': expected_node['uuid'], 'namespace': namespace}
    require(re.fullmatch(r'[0-9a-fA-F-]{36}', expected['uuid']), 'Plan guest UUID is malformed')
    if args.index == 0:
        existing_line = read_compare_line(base, args.compare_existing)
        existing_line_sha256 = hashlib.sha256(existing_line).hexdigest()
    else:
        existing_line = None
        existing_line_sha256 = None

    followed_preview = None
    if args.follow_preview:
        require(Path(args.follow_preview).name == args.follow_preview and
                not Path(args.follow_preview).is_absolute(),
                '--follow-preview must be a direct filename inside state-dir')
        followed_preview = read_plain_json(base / args.follow_preview)
        require(followed_preview.get('schema') == 'lvms-public-hostkey-capture-preview-v1' and
                followed_preview.get('preview_only') is True,
                'Saved preview is not a host-key capture preview')
        validate_followed_preview_identity(followed_preview, expected, args.compare_existing,
                                           existing_line_sha256)

    label = 'public-hostkey-' + hostname + '-' + dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    counter = [0]
    namespace_capture = capture_json(base, label, counter, 'namespace-before',
        ['get', 'namespace', namespace, '-o', 'json'])
    validate_namespace_capture(namespace_capture, namespace)
    before = validate_node(capture_json(base, label, counter, 'node-before',
        ['get', 'node', hostname, '-o', 'json']), expected)
    if followed_preview is not None:
        validate_followed_preview_node(followed_preview, before)

    pod_manifest = helper.render(hostname, run, namespace)
    pod_name = pod_manifest['metadata']['name']
    existing, _ = command_capture(base, label, counter, 'pod-absence',
        ['get', 'pod', pod_name, '-n', namespace, '-o', 'json', '--ignore-not-found=true'])
    require(not existing.strip(), 'Reader Pod name already exists; preserve it and inspect')
    if followed_preview is not None:
        manifest_name = followed_preview.get('manifest_file')
        require(isinstance(manifest_name, str) and Path(manifest_name).name == manifest_name,
                'Saved preview manifest path is invalid')
        manifest_bytes = read_plain_bytes(base / manifest_name, 'Saved preview manifest')
        require(hashlib.sha256(manifest_bytes).hexdigest() == followed_preview.get('manifest_sha256') and
                json.loads(manifest_bytes) == pod_manifest,
                'Saved preview manifest differs from the current request')
        manifest_path = base / manifest_name
    else:
        manifest_bytes = (json.dumps(pod_manifest, sort_keys=True, indent=2) + '\n').encode()
        manifest_path = base / (label + '-manifest.json')
        fd = os.open(manifest_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(manifest_bytes)
            stream.flush()
            os.fsync(stream.fileno())
    dryrun_text, dryrun_raw_path = command_capture(base, label, counter, 'server-dry-run',
        ['create', '--dry-run=server', '-f', '-', '-o', 'json'], input_text=manifest_bytes.decode())
    try:
        dryrun = json.loads(dryrun_text)
    except json.JSONDecodeError as exc:
        raise ValueError('Server dry-run returned malformed JSON') from exc
    validate_pod_response(dryrun, pod_manifest)
    dryrun_path = base / (label + '-server-dry-run.json')
    save(dryrun_path, dryrun)
    if followed_preview is not None:
        prior_dryrun_name = followed_preview.get('dryrun_file')
        prior_raw_name = followed_preview.get('dryrun_raw_file')
        require(isinstance(prior_dryrun_name, str) and Path(prior_dryrun_name).name == prior_dryrun_name and
                isinstance(prior_raw_name, str) and Path(prior_raw_name).name == prior_raw_name,
                'Saved preview dry-run paths are invalid')
        prior_dryrun = read_plain_json(base / prior_dryrun_name)
        prior_raw = read_plain_json(base / prior_raw_name)
        require(prior_raw.get('exit') == 0 and
                hashlib.sha256(prior_raw.get('stdout', '').encode()).hexdigest() ==
                    followed_preview.get('dryrun_sha256') and
                json.loads(prior_raw['stdout']) == prior_dryrun and
                normalize_dryrun(prior_dryrun) == normalize_dryrun(dryrun),
                'Fresh server dry-run differs from the saved preview')
    preview = {'schema': 'lvms-public-hostkey-capture-preview-v1', 'run': run,
               'index': args.index, 'hostname': hostname, 'guest_uuid': expected['uuid'],
               'namespace': namespace,
               'node_uid_before': before['metadata']['uid'],
               'node_boot_id_before': before['status']['nodeInfo']['bootID'],
               'pod_name': pod_name, 'manifest_file': manifest_path.name,
               'manifest_sha256': hashlib.sha256(manifest_bytes).hexdigest(),
               'dryrun_file': dryrun_path.name,
               'dryrun_sha256': hashlib.sha256(dryrun_text.encode()).hexdigest(),
               'dryrun_raw_file': dryrun_raw_path.name,
               'compare_existing': args.compare_existing,
               'existing_known_hosts_sha256': existing_line_sha256,
               'preview_only': args.preview}
    if args.preview:
        preview_path = base / (label + '-preview.json')
        save(preview_path, dict(preview, mutation=False,
             scope='Server dry-run only; no Pod created and no trust file changed'))
        print(json.dumps({'fingerprint': None, 'node_uid': before['metadata']['uid'],
                          'boot_id': before['status']['nodeInfo']['bootID'],
                          'pod_uid': None, 'receipt_path': str(preview_path), 'preview': True}))
        return 0

    intent_path = base / ('public-hostkey-' + hostname + '-create-intent.json')
    save(intent_path, dict(preview, followed_preview=args.follow_preview,
         at=dt.datetime.now(dt.timezone.utc).isoformat(),
         scope='One exclusive reader-Pod create; retain Pod and evidence; no trust-file write'))
    create_text, _ = command_capture(base, label, counter, 'pod-create',
        ['create', '-f', '-', '-o', 'json'], input_text=manifest_bytes.decode())
    try:
        created = json.loads(create_text)
    except json.JSONDecodeError as exc:
        raise ValueError('Pod create returned malformed JSON; preserve intent and inspect API capture') from exc
    validate_pod_response(created, pod_manifest, require_uid=True)
    pod_uid = created['metadata']['uid']

    deadline = time.monotonic() + 240
    pod = created
    poll = 0
    while True:
        pod = capture_json(base, label, counter, 'pod-poll-' + str(poll).zfill(2),
            ['get', 'pod', pod_name, '-n', namespace, '-o', 'json'])
        validate_pod_response(pod, pod_manifest, require_uid=True)
        require(pod['metadata']['uid'] == pod_uid, 'Reader Pod UID changed during polling')
        phase = pod.get('status', {}).get('phase')
        if phase == 'Succeeded':
            break
        require(phase != 'Failed', 'Reader Pod failed; preserve Pod and evidence')
        require(time.monotonic() < deadline, 'Reader Pod did not succeed within 240 seconds')
        poll += 1
        time.sleep(min(3, max(0, deadline - time.monotonic())))

    pod = capture_json(base, label, counter, 'pod-final',
        ['get', 'pod', pod_name, '-n', namespace, '-o', 'json'])
    validate_pod_response(pod, pod_manifest, require_uid=True)
    require(pod['metadata']['uid'] == pod_uid and pod.get('status', {}).get('phase') == 'Succeeded',
            'Final Pod capture differs from the completed reader')
    public_log, _ = command_capture(base, label, counter, 'public-key-log',
        ['logs', pod_name, '-n', namespace, '-c', 'public-key', '--tail=10'])
    after = validate_node(capture_json(base, label, counter, 'node-after',
        ['get', 'node', hostname, '-o', 'json']), expected)
    binding = helper.bind(expected, before, after, pod, public_log)
    if existing_line is not None:
        require(binding['known_hosts_line'].encode() == existing_line,
                'Captured public key differs byte-for-byte from the existing known_hosts line')

    receipt_path = base / (label + '-binding.json')
    receipt = dict(binding, observed_utc=dt.datetime.now(dt.timezone.utc).isoformat(),
                   index=args.index, run=run, plan_sha256=hashlib.sha256(read_plain_bytes(plan_path, 'Plan')).hexdigest(),
                   node_uid_after=after['metadata']['uid'],
                   manifest_sha256=hashlib.sha256(manifest_bytes).hexdigest(),
                   compare_existing=args.compare_existing,
                   compared_exactly=(existing_line is not None),
                   pod_retained=True,
                   scope='New public host-key binding; no known_hosts write or trust rotation')
    save(receipt_path, receipt)
    print(json.dumps({'fingerprint': binding['fingerprint'],
                      'node_uid': binding['node_uid'], 'boot_id': binding['boot_id'],
                      'pod_uid': binding['reader_pod_uid'], 'receipt_path': str(receipt_path),
                      'preview': False}))
    return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print(json.dumps({'assessment': 'Blocked', 'reason': str(exc)}), file=sys.stderr)
        raise SystemExit(2)
