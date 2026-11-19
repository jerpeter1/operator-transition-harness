#!/usr/bin/env python3
"""Guarded LVMS-02 finite probes on the two admitted added nodes.

This controller only creates uniquely named ConfigMap/PVC/Pods from the
retained renderer. It requires a naturally completed and independently
archived LVMS-01 observation, unchanged original volume identity, and a fresh
three-voter HA platform receipt before every cluster action. It never deletes
resources or changes the singleton class/topology.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time
from urllib.parse import urlparse

import check_lvms_data_window as data_window
import check_lvms_io_observation as io_observation
import check_lvms_new_node_provisioning as provisioning
import check_lvms_volume_identity as volume_identity
import lvms_data_probe
import lvms_park_setup as park
import lvms_frozen_primary_audit
import lvms_platform_capture as platform
import lvms_witness
import render_lvms_new_node_probe

NODES = {1: 'master-1', 2: 'master-2'}
NAMESPACE = 'operator-lab-lvms'
IMAGE = render_lvms_new_node_probe.full_fixture.__globals__['IMAGE']
SOURCE_NAMES = (
    'lvms_added_probes.py', 'lvms_primary_final_audit.py', 'render_lvms_new_node_probe.py', 'render_lvms_fixture.py',
    'lvms_data_probe.py', 'lvms_witness.py', 'check_lvms_data_window.py',
    'check_lvms_io_observation.py', 'check_lvms_new_node_provisioning.py',
    'check_lvms_volume_identity.py', 'lvms_platform_capture.py', 'lvms_park_setup.py',
    'lvms_frozen_primary_audit.py',
)
IMAGE_BINDING_NAME = 'lvms-workload-image-binding.json'
REQUIRED_PLATFORM_SNAPSHOT_FILES = frozenset({
    'infrastructure.json', 'exact-etcd-raw.json', 'nodes.json'})


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def bytes_hash(path):
    return sha(park.read_plain_bytes(path, 'Evidence file'))


def validate_primary_final_audit(base, plan, archive_name):
    return lvms_frozen_primary_audit.validate_primary_final_audit(base, plan, archive_name)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def direct_name(value, label):
    return park.safe_direct_filename(value, label)


def validate_primary(contract, observation, archive):
    require(contract.get('run_id') and contract.get('duration_seconds') == 10800 and
            contract.get('interval_seconds') == 1 and contract.get('sequence_offset') == 0,
            'Original observation contract is not the full natural 10,800-second run')
    result = io_observation.evaluate(contract, observation, archive)
    require(result.get('assessment') == 'Observed',
            'Original observation and independent full archive are not Observed')
    require(result.get('timing_verdict') == 'Not graded', 'Timing must remain ungraded')
    return result


def identity_binding(identity):
    """Retain original immutable volume/placement values, not transient Pod UIDs."""
    keys = ('pvc_uid', 'pv_uid', 'storage_class_uid', 'csi_driver', 'volume_handle',
            'storage_class_provisioner', 'node_affinity', 'pod_node')
    return {'verdict': identity.get('verdict'),
            'before': {key: identity.get('before', {}).get(key) for key in keys},
            'after': {key: identity.get('after', {}).get(key) for key in keys}}


def workload_image_binding(base):
    """Verify the pinned index, linux/amd64 manifest, config and public evidence offline."""
    binding_path = base / IMAGE_BINDING_NAME
    binding = park.read_json(binding_path, 'Pinned workload image binding')
    index_digest = IMAGE.split('@', 1)[1]
    require(binding.get('schema') == 'lvms-workload-image-binding-v1' and
            binding.get('image') == IMAGE and binding.get('os') == 'linux' and
            binding.get('architecture') == 'amd64' and
            binding.get('index_digest') == index_digest and
            re.fullmatch(r'sha256:[0-9a-f]{64}', str(binding.get('leaf_digest', ''))),
            'Workload image binding does not match the exact pinned linux/amd64 image')
    index_name = direct_name(binding['index_manifest_filename'], 'OCI index evidence filename')
    leaf_name = direct_name(binding['leaf_manifest_filename'], 'OCI amd64 manifest filename')
    config_name = direct_name(binding['config_filename'], 'OCI config evidence filename')
    source_name = direct_name(binding['source_evidence_filename'], 'OCI source evidence filename')
    index_raw = park.read_plain_bytes(base / index_name, 'Raw OCI index/manifest')
    leaf_raw = park.read_plain_bytes(base / leaf_name, 'Raw OCI linux/amd64 manifest')
    config_raw = park.read_plain_bytes(base / config_name, 'Raw OCI image config')
    source_raw = park.read_plain_bytes(base / source_name, 'Public OCI source evidence')
    hashes = {'index_manifest_sha256': sha(index_raw), 'leaf_manifest_sha256': sha(leaf_raw),
              'config_sha256': sha(config_raw), 'source_evidence_sha256': sha(source_raw)}
    for field, actual in hashes.items():
        expected = binding.get(field)
        if isinstance(expected, str) and expected.startswith('sha256:'):
            expected = expected.split(':', 1)[1]
        require(expected == actual, 'Raw image evidence hash differs: ' + field)
    require('sha256:' + hashes['index_manifest_sha256'] == index_digest,
            'Raw OCI index bytes do not match the pinned image digest')
    require('sha256:' + hashes['leaf_manifest_sha256'] == binding['leaf_digest'],
            'Raw linux/amd64 manifest bytes do not match the bound leaf digest')
    index = json.loads(index_raw)
    if isinstance(index.get('manifests'), list):
        leaves = [m for m in index['manifests'] if isinstance(m, dict) and
                  m.get('platform', {}).get('os') == 'linux' and
                  m.get('platform', {}).get('architecture') == 'amd64']
        require(len(leaves) == 1 and leaves[0].get('digest') == binding['leaf_digest'],
                'Pinned OCI index does not uniquely select the bound linux/amd64 leaf')
    else:
        require(binding['leaf_digest'] == index_digest and sha(index_raw) == sha(leaf_raw),
                'Single-manifest image must bind the index and leaf to the same bytes')
        index = json.loads(leaf_raw)
    leaf = json.loads(leaf_raw)
    config_digest = leaf.get('config', {}).get('digest')
    require(config_digest == 'sha256:' + hashes['config_sha256'],
            'Bound leaf manifest does not select the captured image config')
    config = json.loads(config_raw)
    require(config.get('os') == 'linux' and config.get('architecture') == 'amd64',
            'Bound image config is not linux/amd64')
    source = json.loads(source_raw)
    observed = source.get('at')
    require(source.get('image') == IMAGE and isinstance(observed, str) and
            source.get('tls_verification') == 'Default system trust; no insecure option' and
            source.get('scope') == 'Public metadata only; no pull/execution/image-policy change',
            'OCI source evidence does not bind the pinned image, trusted TLS, and capture time')
    timestamp = dt.datetime.fromisoformat(observed.replace('Z', '+00:00'))
    require(timestamp.utcoffset() is not None, 'OCI source timestamp must include a timezone')
    requests = source.get('requests')
    require(isinstance(requests, list) and requests, 'OCI source request evidence is missing')
    for request in requests:
        require(isinstance(request, dict) and isinstance(request.get('url'), str) and
                isinstance(request.get('final_url'), str) and
                urlparse(request['url']).scheme == 'https' and urlparse(request['final_url']).scheme == 'https',
                'OCI source requests must retain original and final HTTPS URLs')
    request_hashes = {str(item.get('sha256', '')).removeprefix('sha256:'): item for item in requests}
    for name, digest, raw in (('index', hashes['index_manifest_sha256'], index_raw),
                              ('leaf', hashes['leaf_manifest_sha256'], leaf_raw),
                              ('config', hashes['config_sha256'], config_raw)):
        request = request_hashes.get(digest)
        require(request is not None and request.get('bytes') == len(raw),
                'Public OCI source request byte count/hash differs for ' + name)
    repo_path = '/' + IMAGE.split('@', 1)[0].split('/', 1)[1]
    registry = IMAGE.split('/', 1)[0]
    manifest_request = [item for item in requests if
        urlparse(item['url']).netloc == registry and
        urlparse(item['url']).path == f'/v2{repo_path}/manifests/{index_digest}']
    config_request = [item for item in requests if
        urlparse(item['url']).netloc == registry and
        urlparse(item['url']).path == f'/v2{repo_path}/blobs/sha256:{hashes["config_sha256"]}']
    require(manifest_request and config_request and
            any(item.get('sha256') == hashes['index_manifest_sha256'] and
                item.get('bytes') == len(index_raw) for item in manifest_request) and
            any(item.get('sha256') == hashes['config_sha256'] and
                item.get('bytes') == len(config_raw) for item in config_request),
            'OCI source original URLs do not bind the exact pinned repository manifest and config blob')
    return {'binding_filename': IMAGE_BINDING_NAME, 'binding_sha256': bytes_hash(binding_path),
            'image': IMAGE, 'index_digest': index_digest, 'leaf_digest': binding['leaf_digest'],
            'architecture': 'amd64', 'index_manifest_filename': index_name,
            'leaf_manifest_filename': leaf_name, 'config_filename': config_name,
            'source_evidence_filename': source_name, **hashes}


def verify_image_id(image_id, binding):
    if not isinstance(image_id, str):
        return False
    normalized = image_id.removeprefix('docker-pullable://')
    repository = IMAGE.split('@', 1)[0]
    return normalized in {IMAGE, repository + '@' + binding['leaf_digest']}


def validate_platform_snapshot_hashes(hashes):
    require(isinstance(hashes, dict) and REQUIRED_PLATFORM_SNAPSHOT_FILES.issubset(hashes),
            'Platform receipt omits hashes for consumed infrastructure/etcd/node snapshots')
    return True


def verify_platform(base, plan, receipt_name, now, *, max_age=300):
    receipt_path = base / direct_name(receipt_name, 'Platform receipt')
    receipt = park.read_json(receipt_path, 'Fresh three-node platform receipt')
    age = (now - dt.datetime.fromisoformat(receipt['observed_utc'])).total_seconds()
    require(receipt.get('schema') == 'lvms-platform-prerequisites-v1' and
            receipt.get('run') == plan['run'] and receipt.get('expected_nodes') == 3 and
            receipt.get('snapshot_prerequisites_pass') is True and receipt.get('failures') == [] and
            receipt.get('plan_sha256') == bytes_hash(base / 'plan.json') and
            0 <= age and (max_age is None or age <= max_age),
            'Fresh three-node platform receipt is invalid or stale')
    snapshot = Path(receipt['snapshot'])
    require(snapshot.parent == base and not snapshot.is_symlink() and snapshot.resolve().parent == base,
            'Platform snapshot escaped the private run directory or is a symlink')
    hashes = receipt.get('snapshot_hashes')
    validate_platform_snapshot_hashes(hashes)
    for name, digest in hashes.items():
        direct_name(name, 'Platform evidence filename')
        require(bytes_hash(snapshot / name) == digest, 'Platform raw evidence changed: ' + name)
    infrastructure = park.read_json(snapshot / 'infrastructure.json', 'Raw infrastructure status')
    status = infrastructure.get('status', {})
    require(status.get('controlPlaneTopology') == 'HighlyAvailable' and
            status.get('infrastructureTopology') == 'HighlyAvailable',
            'Raw infrastructure status does not show HA for both topologies')
    members = park.read_json(snapshot / 'exact-etcd-raw.json', 'Raw exact etcd proof')
    require(not platform.exact_etcd(json.loads(members['members']['stdout']),
                                    json.loads(members['health']['stdout']), plan['nodes']),
            'Raw etcd proof does not show exactly the three planned healthy voters')
    nodes_capture = park.read_json(snapshot / 'nodes.json', 'Fresh registered nodes')
    rows = nodes_capture['items']
    require({row['metadata']['name'] for row in rows} == {node['hostname'] for node in plan['nodes']},
            'Fresh platform node names differ from the plan')
    expected_uids = {'master-0': '68cd2902-c54c-46df-a891-c688b6763760'}
    for index in (1, 2):
        admission = park.read_json(base / f'added-master-{index}-admitted.json', 'Added-node admission')
        expected_uids[NODES[index]] = admission['result']['metadata']['uid']
    for node_plan in plan['nodes']:
        name = node_plan['hostname']
        row = next(r for r in rows if r['metadata']['name'] == name)
        expected_uid = expected_uids[name]
        require(row['metadata']['uid'] == expected_uid and
                row['status']['nodeInfo']['systemUUID'].lower() == node_plan['uuid'].lower() and
                row['status']['nodeInfo'].get('architecture') == 'amd64' and
                row['metadata']['labels'].get('operator-lab/lvms-data-admitted') == plan['run'] and
                any(c.get('type') == 'Ready' and c.get('status') == 'True'
                    for c in row['status']['conditions']),
                'Fresh node UID, UUID, admission label, or readiness changed: ' + name)
    return {'receipt': receipt, 'receipt_sha256': bytes_hash(receipt_path),
            'nodes': rows, 'expected_uids': expected_uids,
            'infrastructure': infrastructure, 'etcd_raw': members}


def live_original(base, plan):
    contract = park.read_json(base / 'primary-initial-volume-contract.json', 'Original volume contract')
    initial = park.read_json(base / 'primary-initial-volume-identity.json', 'Original volume identity')
    oc = ['oc', '--kubeconfig=' + str(base / 'install/auth/kubeconfig'), '--request-timeout=20s']
    def get(kind, name=None, namespace=None):
        return park.json_command(oc + ['get', kind] + ([name] if name else []) +
                                 (['-n', namespace] if namespace else []) + ['-o', 'json'])
    pvc = get('pvc', 'continuity', 'operator-lab-lvms')
    pv = get('pv', contract['pv_name'])
    sc = get('storageclass', 'lvms-labvg')
    pods = get('pods', namespace='operator-lab-lvms')['items']
    consumers = [p for p in pods if p['metadata'].get('labels', {}).get('app') == 'lvms-io' and
                 p['metadata'].get('labels', {}).get('operator-lab/run') == plan['run'] and
                 not p['metadata'].get('deletionTimestamp')]
    require(len(consumers) == 1, 'Original LVMS-01 consumer is ambiguous')
    capture = {'schema': 'lvms-volume-identity-capture-v1',
               'captured_at': dt.datetime.now(dt.timezone.utc).isoformat(),
               'pvc': pvc, 'pv': pv, 'storage_class': sc, 'pod': consumers[0]}
    identity = volume_identity.evaluate(contract, initial, capture)
    require(identity.get('verdict') == 'Observed', 'Original PVC/PV/CSI/StorageClass identity changed')
    return {'contract': contract, 'initial': initial, 'capture': capture, 'identity': identity}


def preflight(base, plan, archive_name, platform_name):
    final_audit = validate_primary_final_audit(base, plan, archive_name)
    now = dt.datetime.now(dt.timezone.utc)
    contract = park.read_json(base / 'primary-observation-contract.json', 'Primary observation contract')
    observation = park.read_plain_bytes(base / 'primary-observation.jsonl', 'Primary observation')
    archive_raw = park.read_plain_bytes(base / direct_name(archive_name, 'Full primary archive'),
                                        'Full primary archive')
    primary = validate_primary(contract, observation, archive_raw)
    platform_proof = verify_platform(base, plan, platform_name, now)
    original = live_original(base, plan)
    image_binding = workload_image_binding(base)
    return {'primary': primary, 'final_audit': final_audit, 'observation_sha256': sha(observation),
            'archive_filename': archive_name, 'archive_sha256': sha(archive_raw),
            'contract_sha256': bytes_hash(base / 'primary-observation-contract.json'),
            'platform': platform_proof, 'original_identity': original,
            'workload_image_binding': image_binding}


def rendered(index, plan, source_dir):
    node = NODES[index]
    run_id = plan['run'] + '-p' + str(index)
    source = (source_dir / 'lvms_data_probe.py').read_text()
    obj = render_lvms_new_node_probe.render(run_id, node, 30, source)
    items = obj['items']
    require(len(items) == 4 and {i['kind'] for i in items} == {'ConfigMap', 'PersistentVolumeClaim', 'Pod'},
            'Renderer did not produce exactly a ConfigMap, PVC, writer and reader')
    require(all(i['metadata'].get('namespace') == NAMESPACE for i in items), 'Rendered resource escaped probe namespace')
    pods = [i for i in items if i['kind'] == 'Pod']
    require(len(pods) == 2 and all(p['spec'].get('nodeSelector', {}).get('kubernetes.io/hostname') == node for p in pods),
            'Both pods must be pinned by scheduler selector to the selected added node')
    require(all(p['spec'].get('automountServiceAccountToken') is False and
                p['spec'].get('securityContext', {}).get('runAsNonRoot') is True and
                p['spec'].get('securityContext', {}).get('seccompProfile', {}).get('type') == 'RuntimeDefault' and
                all(c.get('securityContext', {}).get('allowPrivilegeEscalation') is False and
                    c.get('securityContext', {}).get('readOnlyRootFilesystem') is True and
                    c.get('securityContext', {}).get('capabilities', {}).get('drop') == ['ALL']
                    for c in p['spec']['containers']) for p in pods),
            'Rendered workload is not restricted')
    reader = next(p for p in pods if p['metadata']['name'].startswith('reader-'))
    rm = reader['spec']['containers'][0]['volumeMounts']
    require(any(m.get('mountPath') == '/data' and m.get('readOnly') is True for m in rm),
            'Independent reader mount is not authored read-only')
    pvc = next(i for i in items if i['kind'] == 'PersistentVolumeClaim')
    require(pvc['spec'].get('storageClassName') == 'lvms-labvg' and
            pvc['spec'].get('accessModes') == ['ReadWriteOnce'] and
            pvc['spec'].get('volumeMode') == 'Filesystem',
            'Rendered probe PVC differs from the existing LVMS class contract')
    return obj


def start_intent(base, plan, archive_name, platform_name, source_dir):
    evidence = preflight(base, plan, archive_name, platform_name)
    frozen_sources = {name: bytes_hash(source_dir / name) for name in SOURCE_NAMES}
    resources = {str(i): rendered(i, plan, source_dir) for i in (1, 2)}
    resource_hashes = {i: sha(json.dumps(value, sort_keys=True, separators=(',', ':')).encode())
                       for i, value in resources.items()}
    return {'schema': 'lvms02-start-intent-v1', 'run': plan['run'], 'plan_sha256': bytes_hash(base / 'plan.json'),
            'primary': {'contract_sha256': evidence['contract_sha256'],
                        'observation_sha256': evidence['observation_sha256'],
                        'archive_filename': archive_name, 'archive_sha256': evidence['archive_sha256'],
                        'assessment': evidence['primary']['assessment'],
                        'full_duration_seconds': 10800, 'timing_verdict': 'Not graded'},
            'primary_final_audit': evidence['final_audit'],
            'platform_receipt_filename': platform_name,
            'platform_receipt_sha256': evidence['platform']['receipt_sha256'],
            'platform_snapshot_hashes': evidence['platform']['receipt']['snapshot_hashes'],
            'workload_image_binding': evidence['workload_image_binding'],
            'original_volume_contract_sha256': bytes_hash(base / 'primary-initial-volume-contract.json'),
            'original_volume_capture_sha256': bytes_hash(base / 'primary-initial-volume-identity.json'),
            'original_volume_identity': identity_binding(evidence['original_identity']['identity']),
            'source_sha256': frozen_sources, 'rendered_sha256': resource_hashes,
            'run_ids': {str(i): plan['run'] + '-p' + str(i) for i in (1, 2)},
            'node_uids': evidence['platform']['expected_uids'],
            'admission_receipt_sha256': {str(i): bytes_hash(base / f'added-master-{i}-admitted.json')
                                         for i in (1, 2)},
            'scope': 'LVMS-02 finite 30-second added-node probes only; timing not graded'}


def check_start_intent(base, plan, archive_name, platform_name, source_dir):
    intent = park.read_json(base / 'lvms02-start-intent.json', 'LVMS-02 immutable start intent')
    require(intent.get('schema') == 'lvms02-start-intent-v1' and intent.get('run') == plan['run'] and
            intent.get('plan_sha256') == bytes_hash(base / 'plan.json'),
            'Frozen LVMS-02 plan binding changed')
    require(validate_primary_final_audit(base, plan, archive_name) == intent.get('primary_final_audit'),
            'Frozen LVMS-01 final audit changed')
    require(direct_name(archive_name, 'Full primary archive') == intent['primary']['archive_filename'] and
            direct_name(platform_name, 'Fresh platform receipt'), 'Unsafe action receipt filename')
    contract_path = base / 'primary-observation-contract.json'
    observation = park.read_plain_bytes(base / 'primary-observation.jsonl', 'Primary observation')
    archive_raw = park.read_plain_bytes(base / archive_name, 'Full primary archive')
    contract = park.read_json(contract_path, 'Primary observation contract')
    result = validate_primary(contract, observation, archive_raw)
    require(bytes_hash(contract_path) == intent['primary']['contract_sha256'] and
            sha(observation) == intent['primary']['observation_sha256'] and
            sha(archive_raw) == intent['primary']['archive_sha256'] and
            result['assessment'] == intent['primary']['assessment'] == 'Observed',
            'Frozen LVMS-01 observation/archive inputs changed')
    original_contract = base / 'primary-initial-volume-contract.json'
    original_capture = base / 'primary-initial-volume-identity.json'
    require(bytes_hash(original_contract) == intent['original_volume_contract_sha256'] and
            bytes_hash(original_capture) == intent['original_volume_capture_sha256'],
            'Frozen original volume identity evidence changed')
    require({str(i): bytes_hash(base / f'added-master-{i}-admitted.json') for i in (1, 2)} ==
            intent['admission_receipt_sha256'], 'Frozen added-node admission receipts changed')
    current = live_original(base, plan)
    require(identity_binding(current['identity']) == intent['original_volume_identity'],
            'Original live volume identity differs from frozen LVMS-02 start evidence')
    initial_platform_name = direct_name(intent['platform_receipt_filename'], 'Frozen initial platform receipt')
    frozen_platform = verify_platform(base, plan, initial_platform_name,
                                      dt.datetime.now(dt.timezone.utc), max_age=None)
    require(frozen_platform['receipt_sha256'] == intent['platform_receipt_sha256'] and
            frozen_platform['receipt']['snapshot_hashes'] == intent['platform_snapshot_hashes'] and
            frozen_platform['expected_uids'] == intent['node_uids'],
            'Frozen initial platform receipt or raw proof changed')
    require(workload_image_binding(base) == intent['workload_image_binding'],
            'Frozen pinned workload image index/amd64 binding changed')
    require({name: bytes_hash(source_dir / name) for name in SOURCE_NAMES} == intent['source_sha256'],
            'Frozen LVMS-02 source files changed')
    renders = {str(i): rendered(i, plan, source_dir) for i in (1, 2)}
    render_hashes = {i: sha(json.dumps(value, sort_keys=True, separators=(',', ':')).encode())
                     for i, value in renders.items()}
    require(render_hashes == intent['rendered_sha256'], 'Frozen LVMS-02 resource render changed')
    return intent


def oc_base(base):
    return ['oc', '--kubeconfig=' + str(base / 'install/auth/kubeconfig'), '--request-timeout=30s']


def oc_json(base, args):
    return park.json_command(oc_base(base) + args)


def _oc_create_items(stdout, resource):
    text = stdout.decode('utf-8') if isinstance(stdout, bytes) else stdout
    decoder = json.JSONDecoder()
    values = []
    offset = 0
    while True:
        while offset < len(text) and text[offset].isspace():
            offset += 1
        if offset == len(text):
            break
        value, offset = decoder.raw_decode(text, offset)
        require(isinstance(value, dict), 'Kubernetes create JSON stream contains a non-object')
        values.append(value)
    expected = resource.get('items') if isinstance(resource, dict) else None
    require(isinstance(expected, list) and expected, 'Rendered create input is not a nonempty List')
    if len(values) == 1 and values[0].get('kind') == 'List':
        items = values[0].get('items')
        require(isinstance(items, list), 'Kubernetes create returned a malformed List')
    else:
        items = values
    def identities(items):
        result = []
        for item in items:
            require(isinstance(item, dict) and isinstance(item.get('metadata'), dict),
                    'Kubernetes create result has malformed resource identity')
            metadata = item['metadata']
            result.append((item.get('apiVersion'), item.get('kind'), metadata.get('namespace'), metadata.get('name')))
        return result
    require(len(items) == len(expected) and sorted(identities(items)) == sorted(identities(expected)),
            'Kubernetes create result identities/count differ from the exact rendered resources')
    return {'apiVersion': 'v1', 'kind': 'List', 'items': items}


def oc_create(base, resource, dry_run):
    args = oc_base(base) + ['create']
    if dry_run:
        args += ['--dry-run=server']
    args += ['-f', '-', '-o', 'json']
    proc = subprocess.run(args, input=json.dumps(resource), capture_output=True, text=True, timeout=90)
    if proc.returncode:
        raise ValueError('Kubernetes create refused; stderr=' + proc.stderr)
    return _oc_create_items(proc.stdout, resource)


def write_exclusive(path, raw):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(raw); stream.flush(); os.fsync(stream.fileno())
    dfd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)


def save_or_match_regular(path, raw, label):
    """Persist immutable bytes once, or accept an exact regular-file replay."""
    path = Path(path)
    try:
        info = path.lstat()
    except FileNotFoundError:
        write_exclusive(path, raw)
        return
    require(stat.S_ISREG(info.st_mode), label + ' must be a regular non-symlink file')
    flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_NONBLOCK', 0)
    fd = os.open(path, flags)
    try:
        current_info = os.fstat(fd)
        require(stat.S_ISREG(current_info.st_mode), label + ' changed type while being read')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            current = stream.read()
    finally:
        os.close(fd)
    require(current == raw, label + ' already exists with different bytes; preserve it')


def capture_witness(logs, witness_path, receipt_path, run_id):
    """Create witness evidence once, or verify the original receipt on retry."""
    witness_path, receipt_path = Path(witness_path), Path(receipt_path)
    acknowledgements, terminal = lvms_witness.decode(logs, run_id, terminal_allowed=True)
    require(terminal is not None, 'Terminal writer log snapshot is missing its completion frame')
    expected_witness = b''.join(lvms_data_probe.canonical(item) + b'\n' for item in acknowledgements)
    have_witness = os.path.lexists(witness_path)
    have_receipt = os.path.lexists(receipt_path)
    if not have_witness and not have_receipt:
        receipt = lvms_witness.ingest(logs, witness_path, run_id)
        park.save_exclusive(receipt_path, receipt)
        return receipt
    require(have_witness and have_receipt,
            'Partial witness evidence lacks its original witness or receipt; preserve it')
    save_or_match_regular(witness_path, expected_witness, 'Witness')
    receipt = park.read_json(receipt_path, 'Original witness receipt')
    observed = dt.datetime.fromisoformat(str(receipt.get('captured_at', '')).replace('Z', '+00:00'))
    witness_raw = park.read_plain_bytes(witness_path, 'Original fsynced witness')
    require(observed.utcoffset() is not None and
            receipt.get('schema') == 'lvms-witness-ingest-v1' and
            receipt.get('run_id') == run_id and
            type(receipt.get('acknowledged_high_water')) is int and
            receipt.get('acknowledged_high_water') == len(acknowledgements) and
            type(receipt.get('new_records')) is int and
            receipt.get('new_records') == len(acknowledgements) and
            receipt.get('source_snapshot_sha256') == sha(logs) and
            receipt.get('witness_sha256') == sha(witness_raw) and
            receipt.get('writer_finished') == terminal and
            receipt.get('scope') == 'Durable captured acknowledgements only; workload window completeness is separate',
            'Original witness receipt does not bind the exact terminal writer snapshot')
    return receipt


def create_index(base, plan, index, archive_name, platform_name, source_dir, apply):
    check_start_intent(base, plan, archive_name, platform_name, source_dir)
    fresh = preflight(base, plan, archive_name, platform_name)
    if apply and index == 2:
        first = base / 'lvms02-master-1-capture.json'
        require(first.is_file(), 'Master-1 finite probe must be captured before master-2 apply')
        first_capture = park.read_json(first, 'Master-1 finite probe capture')
        require(first_capture.get('data_window', {}).get('assessment') == 'Observed' and
                first_capture.get('timing_verdict') == 'Not graded',
                'Master-1 finite window has not naturally completed and verified')
        validate_saved_capture(base, 1, first_capture, fresh['workload_image_binding'],
                               plan['run'] + '-p1')
    resource = rendered(index, plan, source_dir)
    stamp = f'master-{index}'
    resource_digest = sha(json.dumps(resource, sort_keys=True, separators=(',', ':')).encode())
    preview_path = base / f'lvms02-{stamp}-preview.json'
    if not apply:
        require(not os.path.lexists(preview_path), 'Preview receipt already exists; preserve it')
        preview = oc_create(base, resource, True)
        park.save_exclusive(preview_path, {'schema': 'lvms02-server-preview-v1',
            'at': dt.datetime.now(dt.timezone.utc).isoformat(), 'run': plan['run'], 'index': index,
            'resources_sha256': resource_digest,
            'start_intent_sha256': bytes_hash(base / 'lvms02-start-intent.json'),
            'platform_receipt_filename': platform_name,
            'platform_receipt_sha256': fresh['platform']['receipt_sha256'],
            'dry_run_result': preview})
        return preview
    require(preview_path.is_file(), 'A server-side preview of this node’s exact resources is required before apply')
    preview_receipt = park.read_json(preview_path, 'LVMS-02 server preview receipt')
    require(preview_receipt.get('schema') == 'lvms02-server-preview-v1' and
            preview_receipt.get('run') == plan['run'] and preview_receipt.get('index') == index and
            preview_receipt.get('resources_sha256') == resource_digest and
            preview_receipt.get('start_intent_sha256') == bytes_hash(base / 'lvms02-start-intent.json'),
            'Saved server preview does not bind the exact frozen resource objects')
    one_shot = base / f'lvms02-{stamp}-apply-intent.json'
    require(not os.path.lexists(one_shot), 'Per-node apply intent already exists; never replay')
    park.save_exclusive(one_shot, {'schema': 'lvms02-node-apply-intent-v1', 'at': dt.datetime.now(dt.timezone.utc).isoformat(),
        'run': plan['run'], 'index': index, 'resources_sha256': resource_digest,
        'start_intent_sha256': bytes_hash(base / 'lvms02-start-intent.json'),
        'platform_receipt_filename': platform_name,
        'platform_receipt_sha256': fresh['platform']['receipt_sha256'],
        'workload_image_binding_sha256': fresh['workload_image_binding']['binding_sha256']})
    created = oc_create(base, resource, False)  # create refuses every pre-existing name; never apply/replace.
    save_applied(base, index, created, resource)
    return created


def save_applied(base, index, created, resource):
    writer_name = next(i['metadata']['name'] for i in resource['items']
                       if i['kind'] == 'Pod' and i['metadata']['name'].startswith('writer-'))
    deadline = time.monotonic() + 180
    running = None
    running_observed_utc = None
    while time.monotonic() < deadline:
        pod = oc_json(base, ['get', 'pod', writer_name, '-n', NAMESPACE, '-o', 'json'])
        observed = dt.datetime.now(dt.timezone.utc).isoformat()
        if pod.get('status', {}).get('phase') == 'Running' and any(
                c.get('type') == 'Ready' and c.get('status') == 'True' for c in pod['status'].get('conditions', [])):
            running = pod
            running_observed_utc = observed
            break
        if pod.get('status', {}).get('phase') in ('Succeeded', 'Failed'):
            break
        time.sleep(1)
    require(running is not None, 'Writer did not yield an actual Running/Ready API snapshot; preserve objects')
    require(running['spec']['nodeName'] == NODES[index], 'Writer scheduled on an unexpected node')
    statuses = running.get('status', {}).get('containerStatuses', [])
    binding = workload_image_binding(base)
    require(len(statuses) == 1 and verify_image_id(statuses[0].get('imageID'), binding),
            'Actual writer imageID is neither the pinned index nor its bound amd64 leaf')
    name = f'lvms02-master-{index}-writer-running.json'
    write_exclusive(base / name, json.dumps(running, sort_keys=True, indent=2).encode())
    pvc_name = next(item['metadata']['name'] for item in resource['items']
                    if item['kind'] == 'PersistentVolumeClaim')
    pvc = oc_json(base, ['get', 'pvc', pvc_name, '-n', NAMESPACE, '-o', 'json'])
    pvc_captured_utc = dt.datetime.now(dt.timezone.utc).isoformat()
    require(pvc.get('status', {}).get('phase') == 'Bound' and pvc.get('spec', {}).get('volumeName'),
            'New PVC is not actually Bound while writer is Running')
    pv = oc_json(base, ['get', 'pv', pvc['spec']['volumeName'], '-o', 'json'])
    pv_captured_utc = dt.datetime.now(dt.timezone.utc).isoformat()
    sc = oc_json(base, ['get', 'storageclass', 'lvms-labvg', '-o', 'json'])
    sc_captured_utc = dt.datetime.now(dt.timezone.utc).isoformat()
    capture = {'schema': 'lvms-volume-identity-capture-v1',
               'captured_at': pvc_captured_utc,
               'pvc': pvc, 'pv': pv, 'storage_class': sc, 'pod': running}
    identity_contract = {'schema': 'lvms-volume-identity-contract-v1',
                         'pvc_namespace': NAMESPACE, 'pvc_name': pvc_name,
                         'pv_name': pv['metadata']['name'], 'storage_class_name': 'lvms-labvg',
                         'initial_node': NODES[index]}
    running_capture = {'contract': identity_contract, 'capture': capture,
                       'captured_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
                       'raw_capture_times_utc': {'writer_pod_observed_utc': running_observed_utc,
                           'pvc_captured_utc': pvc_captured_utc, 'pv_captured_utc': pv_captured_utc,
                           'storage_class_captured_utc': sc_captured_utc},
                       'writer_image_id': statuses[0]['imageID'], 'workload_image_binding': binding}
    park.save_exclusive(base / f'lvms02-master-{index}-running-capture.json', running_capture)
    return running_capture


def command(base, args, timeout=90, binary=False):
    result = subprocess.run(oc_base(base) + args, capture_output=True, timeout=timeout)
    if result.returncode:
        raise ValueError('Read-only Kubernetes capture failed: ' + result.stderr.decode(errors='replace')[-1000:])
    return result.stdout if binary else result.stdout.decode()


def capture_index(base, plan, index, archive_name, platform_name, source_dir):
    check_start_intent(base, plan, archive_name, platform_name, source_dir)
    fresh = preflight(base, plan, archive_name, platform_name)
    image_binding = fresh['workload_image_binding']
    node = NODES[index]
    run_id = plan['run'] + '-p' + str(index)
    pvc_name, writer_name, reader_name = 'probe-' + run_id, 'writer-' + run_id, 'reader-' + run_id
    running_capture = park.read_json(base / f'lvms02-master-{index}-running-capture.json', 'Captured running volume/Pod state')
    running = running_capture['capture']['pod']
    writer = oc_json(base, ['get', 'pod', writer_name, '-n', NAMESPACE, '-o', 'json'])
    writer_terminal_observed_utc = dt.datetime.now(dt.timezone.utc).isoformat()
    state = writer['status']['containerStatuses'][0].get('state', {})
    terminated = state.get('terminated')
    require(writer.get('status', {}).get('phase') == 'Succeeded' and terminated and terminated.get('exitCode') == 0,
            'Finite writer has not naturally succeeded with exit code zero')
    logs = command(base, ['logs', writer_name, '-n', NAMESPACE, '-c', 'writer'], timeout=60, binary=True)
    log_name = f'lvms02-master-{index}-writer.log'
    witness_path = base / f'lvms02-master-{index}-witness.jsonl'
    receipt_path = base / f'lvms02-master-{index}-witness-receipt.json'
    reader = oc_json(base, ['get', 'pod', reader_name, '-n', NAMESPACE, '-o', 'json'])
    reader_captured_utc = dt.datetime.now(dt.timezone.utc).isoformat()
    require(reader['status']['phase'] == 'Running' and any(
            c.get('type') == 'Ready' and c.get('status') == 'True' for c in reader['status'].get('conditions', [])) and
            reader['spec'].get('nodeName') == node, 'Independent RO reader is not Ready on selected node')
    mount = next((m for c in reader['spec']['containers'] for m in c.get('volumeMounts', [])
                  if m.get('mountPath') == '/data'), None)
    require(mount and mount.get('readOnly') is True, 'Reader API volume mount is not read-only')
    require(reader['metadata'].get('labels', {}).get('operator-lab/run') == run_id and
            reader['spec'].get('nodeSelector', {}).get('kubernetes.io/hostname') == node,
            'Reader actual labels or scheduler affinity differ from authored probe')
    reader_statuses = reader.get('status', {}).get('containerStatuses', [])
    require(len(reader_statuses) == 1 and
            verify_image_id(reader_statuses[0].get('imageID'), image_binding) and
            reader['spec']['containers'][0].get('image') == IMAGE,
            'Actual reader image or imageID is not pinned/bound to the amd64 leaf')
    prefix = ['exec', '-n', NAMESPACE, reader_name, '-c', 'reader', '--']
    stat_script = "import json,os; s=os.stat('/data/%s'); print(json.dumps({'ro':bool(os.statvfs('/data').f_flag & os.ST_RDONLY),'uid':os.getuid(),'dev':s.st_dev,'ino':s.st_ino,'size':s.st_size,'mtime_ns':s.st_mtime_ns}))" % (run_id + '.jsonl')
    before = json.loads(command(base, prefix + ['python3', '-c', stat_script]))
    require(before.get('ro') is True and type(before.get('uid')) is int and before['uid'] > 0,
            'Actual reader mount is not independently read-only/non-root')
    data = command(base, prefix + ['cat', '/data/' + run_id + '.jsonl'], binary=True)
    after = json.loads(command(base, prefix + ['python3', '-c', stat_script]))
    require(before == after and len(data) == before['size'], 'Reader data changed during independent capture')
    data_path = base / f'lvms02-master-{index}-data.jsonl'
    pvc = oc_json(base, ['get', 'pvc', pvc_name, '-n', NAMESPACE, '-o', 'json'])
    pvc_captured_utc = dt.datetime.now(dt.timezone.utc).isoformat()
    pv_name = pvc['spec']['volumeName']
    require(pv_name, 'Created PVC is not bound to a PV')
    pv = oc_json(base, ['get', 'pv', pv_name, '-o', 'json'])
    pv_captured_utc = dt.datetime.now(dt.timezone.utc).isoformat()
    sc = oc_json(base, ['get', 'storageclass', 'lvms-labvg', '-o', 'json'])
    sc_captured_utc = dt.datetime.now(dt.timezone.utc).isoformat()
    contract_identity = running_capture['contract']
    capture = {'schema': 'lvms-volume-identity-capture-v1', 'captured_at': reader_captured_utc,
               'pvc': pvc, 'pv': pv, 'storage_class': sc, 'pod': reader}
    identity = volume_identity.evaluate(contract_identity, running_capture['capture'], capture)
    require(identity.get('verdict') == 'Observed',
            'PVC/PV/SC identity changed or current RO reader is not a valid consumer')
    require(running['metadata']['labels'].get('operator-lab/run') == run_id and
            running['metadata']['uid'] == writer['metadata']['uid'],
            'Running writer API snapshot is not the same actual writer Pod')
    image_status = running['status']['containerStatuses'][0]
    require(verify_image_id(image_status.get('imageID'), image_binding),
            'Captured writer imageID is neither pinned index nor bound amd64 leaf')
    # Finish fallible live reads before publishing exclusive artifacts. Retries
    # reuse existing bytes only when they still match this same completed run.
    save_or_match_regular(base / log_name, logs, 'Writer log')
    receipt = capture_witness(logs, witness_path, receipt_path, run_id)
    save_or_match_regular(data_path, data, 'Reader data')
    contract = {'run_id': run_id, 'duration_seconds': 30, 'interval_seconds': 1}
    window = data_window.evaluate(contract, data_path, witness_path, logs, receipt)
    require(window['assessment'] == 'Observed' and window['timing_verdict'] == 'Not graded',
            'Finite data window did not verify naturally: ' + json.dumps(window.get('problems', [])))
    evidence = {'contract': contract_identity, 'capture': running_capture['capture'],
                'desired_pod_spec': next(p['spec'] for p in rendered(index, plan, source_dir)['items']
                                         if p['kind'] == 'Pod' and p['metadata']['name'] == writer_name),
                'run_id': run_id, 'data_path': str(data_path), 'witness_path': str(witness_path)}
    artifact = {'schema': 'lvms02-node-capture-v1', 'run_id': run_id, 'node': node,
                'writer_terminal_pod': writer, 'writer_running_pod': running, 'reader_pod': reader,
                'writer_image_id': image_status.get('imageID'),
                'reader_image_ids': [x.get('imageID') for x in reader_statuses],
                'pvc': pvc, 'pv': pv, 'storage_class': sc, 'reader_mount_before': before,
                'reader_mount_after': after, 'data_window': window, 'data_sha256': bytes_hash(data_path),
                'writer_log_sha256': bytes_hash(base / log_name), 'witness_receipt': receipt,
                'raw_capture_times_utc': {'writer_running': running_capture['raw_capture_times_utc'],
                    'writer_terminal_observed_utc': writer_terminal_observed_utc,
                    'reader_pod_captured_utc': reader_captured_utc, 'pvc_captured_utc': pvc_captured_utc,
                    'pv_captured_utc': pv_captured_utc, 'storage_class_captured_utc': sc_captured_utc},
                'volume_contract': contract_identity, 'current_reader_volume_capture': capture,
                'running_volume_capture': running_capture['capture'],
                'post_writer_volume_identity': identity,
                'workload_image_binding': image_binding,
                'platform_receipt_filename': platform_name,
                'platform_receipt_sha256': fresh['platform']['receipt_sha256'],
                'provisioning_entry': evidence, 'timing_verdict': 'Not graded'}
    park.save_exclusive(base / f'lvms02-master-{index}-capture.json', artifact)
    return artifact


def validate_saved_capture(base, index, artifact, image_binding, expected_run_id):
    node = NODES[index]
    entry = artifact.get('provisioning_entry', {})
    run_id = entry.get('run_id')
    require(artifact.get('schema') == 'lvms02-node-capture-v1' and
            artifact.get('node') == node and run_id == expected_run_id and
            artifact.get('run_id') == run_id,
            'Saved node capture does not bind its node and unique run ID')
    running_capture = artifact.get('running_volume_capture')
    current_capture = artifact.get('current_reader_volume_capture')
    require(isinstance(running_capture, dict) and isinstance(current_capture, dict) and
            running_capture.get('pod') == artifact.get('writer_running_pod') and
            current_capture.get('pod') == artifact.get('reader_pod') and
            current_capture.get('pvc') == artifact.get('pvc') and
            current_capture.get('pv') == artifact.get('pv') and
            current_capture.get('storage_class') == artifact.get('storage_class') and
            entry.get('capture') == running_capture,
            'Saved raw writer/reader/volume captures do not match their declared provenance')
    writer = artifact.get('writer_terminal_pod', {})
    termination = writer.get('status', {}).get('containerStatuses', [{}])[0].get('state', {}).get('terminated')
    require(writer.get('status', {}).get('phase') == 'Succeeded' and termination and
            termination.get('exitCode') == 0 and writer.get('metadata', {}).get('uid') ==
            artifact['writer_running_pod'].get('metadata', {}).get('uid') and
            writer.get('spec', {}).get('nodeName') == node and
            verify_image_id(artifact.get('writer_image_id'), image_binding) and
            artifact.get('writer_image_id') == artifact['writer_running_pod'].get('status', {}).get(
                'containerStatuses', [{}])[0].get('imageID') and
            all(verify_image_id(s.get('imageID'), image_binding)
                for s in writer.get('status', {}).get('containerStatuses', [])),
            'Saved writer did not naturally succeed as the captured writer on the selected node')
    reader = artifact['reader_pod']
    require(reader.get('status', {}).get('phase') == 'Running' and
            any(c.get('type') == 'Ready' and c.get('status') == 'True'
                for c in reader.get('status', {}).get('conditions', [])) and
            reader.get('spec', {}).get('nodeName') == node and
            reader.get('spec', {}).get('nodeSelector', {}).get('kubernetes.io/hostname') == node and
            artifact.get('reader_mount_before', {}).get('ro') is True and
            artifact.get('reader_mount_after') == artifact.get('reader_mount_before') and
            artifact['reader_mount_before'].get('uid', 0) > 0,
            'Saved independent reader is not an unchanged actual read-only mount proof')
    mount = next((m for c in reader.get('spec', {}).get('containers', [])
                  for m in c.get('volumeMounts', []) if m.get('mountPath') == '/data'), None)
    actual_reader_ids = [status.get('imageID') for status in reader.get('status', {}).get('containerStatuses', [])]
    require(mount and mount.get('readOnly') is True and
            reader.get('spec', {}).get('containers', [{}])[0].get('image') == IMAGE and
            artifact.get('reader_image_ids') == actual_reader_ids and
            verify_image_id(artifact.get('writer_image_id'), image_binding) and
            all(verify_image_id(value, image_binding) for value in artifact.get('reader_image_ids', [])) and
            bool(artifact.get('reader_image_ids')),
            'Saved actual Pod mount/image proof differs from the pinned workload binding')
    log_name = f'lvms02-master-{index}-writer.log'
    raw_log = park.read_plain_bytes(base / log_name, 'Saved finite writer log')
    data_path = Path(entry.get('data_path', ''))
    witness_path = Path(entry.get('witness_path', ''))
    require(data_path.parent == base and witness_path.parent == base,
            'Saved per-node data/witness paths escaped the private run directory')
    require(sha(raw_log) == artifact.get('writer_log_sha256') and
            bytes_hash(data_path) == artifact.get('data_sha256'),
            'Saved raw writer/data files differ from the capture hashes')
    receipt = artifact.get('witness_receipt')
    persisted_receipt = park.read_json(base / f'lvms02-master-{index}-witness-receipt.json',
                                       'Saved witness receipt')
    require(receipt == persisted_receipt, 'Saved witness receipt changed')
    window = data_window.evaluate({'run_id': run_id, 'duration_seconds': 30, 'interval_seconds': 1},
                                  data_path, witness_path, raw_log, receipt)
    require(window.get('assessment') == 'Observed' and window.get('timing_verdict') == 'Not graded',
            'Re-evaluated finite writer window is not Observed: ' + json.dumps(window.get('problems', [])))
    identity = volume_identity.evaluate(artifact['volume_contract'], running_capture, current_capture)
    require(identity.get('verdict') == 'Observed' and
            identity == artifact.get('post_writer_volume_identity'),
            'Re-evaluated PVC/PV/SC/CSI/placement identity differs from saved capture')
    return entry


def aggregate(base, plan, archive_name, platform_name, source_dir):
    check_start_intent(base, plan, archive_name, platform_name, source_dir)
    fresh = preflight(base, plan, archive_name, platform_name)
    captures = {NODES[i]: park.read_json(base / f'lvms02-master-{i}-capture.json', 'LVMS-02 node capture')
                for i in (1, 2)}
    initial = park.read_json(base / 'primary-initial-volume-identity.json', 'Original baseline volume capture')
    contract = park.read_json(base / 'primary-initial-volume-contract.json', 'Original baseline volume contract')
    baseline_identity = volume_identity.evaluate(contract, initial, initial)
    require(baseline_identity.get('verdict') == 'Observed', 'Original baseline volume identity is incomplete')
    b = baseline_identity['before']
    node_entries = {name: validate_saved_capture(base, index, captures[name],
                                                  fresh['workload_image_binding'],
                                                  plan['run'] + '-p' + str(index))
                    for index, name in NODES.items()}
    evidence = {'schema': provisioning.INPUT_SCHEMA,
                'baseline': {'pv_uid': b['pv_uid'], 'volume_handle': b['volume_handle'],
                             'storage_class_uid': b['storage_class_uid']},
                'expected_image': IMAGE,
                'nodes': node_entries}
    result = provisioning.evaluate(evidence)
    require(result.get('assessment') == 'Observed', 'Two-node provisioning aggregation is not Observed')
    park.save_exclusive(base / 'lvms02-assessment.json', result)
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--state-dir', type=Path, required=True)
    p.add_argument('--primary-archive', required=True, help='Direct filename of the actual full final RO archive')
    p.add_argument('--platform-receipt', required=True, help='Fresh three-node HA platform receipt filename')
    p.add_argument('--index', type=int, choices=(1, 2))
    action = p.add_mutually_exclusive_group()
    action.add_argument('--apply', action='store_true', help='Create uniquely named resources once for --index')
    action.add_argument('--capture', action='store_true', help='Capture a naturally completed probe for --index')
    action.add_argument('--evaluate', action='store_true', help='Aggregate both node captures')
    args = p.parse_args(argv)
    os.umask(0o077)
    try:
        base = args.state_dir.resolve()
        plan = park.validate_plan(base, park.read_json(base / 'plan.json', 'Plan'))
        source_dir = Path(__file__).resolve().parent
        require(not (args.apply or args.capture) or args.index is not None,
                '--index 1 or 2 is required for per-node actions')
        intent_path = base / 'lvms02-start-intent.json'
        if not os.path.lexists(intent_path):
            frozen = start_intent(base, plan, args.primary_archive, args.platform_receipt, source_dir)
            park.save_exclusive(intent_path, frozen)
        if args.evaluate:
            result = aggregate(base, plan, args.primary_archive, args.platform_receipt, source_dir)
        elif args.capture:
            result = capture_index(base, plan, args.index, args.primary_archive, args.platform_receipt, source_dir)
        else:
            check_start_intent(base, plan, args.primary_archive, args.platform_receipt, source_dir)
            if args.apply:
                result = create_index(base, plan, args.index, args.primary_archive,
                                      args.platform_receipt, source_dir, True)
            elif args.index:
                result = create_index(base, plan, args.index, args.primary_archive,
                                      args.platform_receipt, source_dir, False)
            else:
                result = {str(i): create_index(base, plan, i, args.primary_archive,
                                               args.platform_receipt, source_dir, False)
                          for i in (1, 2)}
        print(json.dumps(result, sort_keys=True, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({'assessment': 'Blocked', 'problem': str(exc)}), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
