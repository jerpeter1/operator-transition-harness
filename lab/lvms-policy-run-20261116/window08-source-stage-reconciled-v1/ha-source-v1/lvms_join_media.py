#!/usr/bin/env python3
"""Prepare offline RHCOS join ISOs after the durable LVMS first-mutation marker.

This helper creates media files only. It never creates guest disks/NVRAM, edits
domain XML, boots guests, approves CSRs, or changes cluster topology. The caller
must run it on the qualified hypervisor after the main observation has started.
"""
import argparse
import base64
import datetime as dt
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import uuid

PINNED_RELEASE = 'sha256:7ff38a397758086946e04ec5805dfe1f975bb005bb5853aeed50821fca5a6f1c'
PLATFORM_MAX_AGE = 300
BASELINE_MAX_AGE = 300
MCS_CA_NAME = 'machine-config-server-ca'
ROOT_BYTES = 120 * 1024 ** 3
DATA_BYTES = 10 * 1024 ** 3
ROOT_SERIAL = 'gobase-{hostname}-root'
MAC_RE = re.compile(r'[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}\Z')
SHA_RE = re.compile(r'[0-9a-f]{64}\Z')
CUSTOMIZE_FLAGS = ('--dest-device', '--dest-ignition', '--network-keyfile',
                   '--pre-install', '--installer-config', '--output')


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def file_digest(path, label):
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode), label + ' must be a regular file')
        digest = hashlib.sha256()
        size = 0
        while True:
            block = os.read(fd, 4 * 1024 * 1024)
            if not block:
                break
            digest.update(block)
            size += len(block)
        return digest.hexdigest(), size
    finally:
        os.close(fd)


def read_regular(path, label, mode=None):
    path = Path(path)
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode), label + ' must be a regular file')
        if mode is not None:
            require(stat.S_IMODE(info.st_mode) == mode, label + ' permissions differ')
        with os.fdopen(fd, 'rb', closefd=False) as stream:
            return stream.read()
    finally:
        os.close(fd)


def read_json(path, label):
    try:
        result = json.loads(read_regular(path, label))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError(label + ' is not valid JSON') from exc
    require(isinstance(result, dict), label + ' must be a JSON object')
    return result


def timestamp(value, label):
    try:
        result = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError(label + ' timestamp is malformed') from exc
    require(result.tzinfo is not None and result.utcoffset() is not None,
            label + ' timestamp must include a timezone')
    return result.astimezone(dt.timezone.utc)


def direct_name(value, label):
    require(isinstance(value, str) and value not in ('', '.', '..') and
            Path(value).name == value and not Path(value).is_absolute() and
            '/' not in value and '\\' not in value,
            label + ' must be a direct filename')
    return value


def validate_cache_binding(base, plan):
    """Bind the actual initial-build ISO by log, receipt, bytes and release."""
    build_path = base / 'build-result.json'
    build_raw = read_regular(build_path, 'Initial build result')
    build = json.loads(build_raw)
    require(build.get('exit') == 0, 'The initial pinned-release image build did not succeed')
    log_path = base / 'image-build.log'
    log_raw = read_regular(log_path, 'Initial image build log')
    binding_path = base / 'rhcos-cache-binding.json'
    binding_raw = read_regular(binding_path, 'Initial RHCOS cache binding', 0o600)
    binding = json.loads(binding_raw)
    require(binding.get('schema') == 'lvms-rhcos-cache-binding-v1' and
            binding.get('run') == plan['run'] and
            binding.get('build_result_sha256') == sha(build_raw) and
            binding.get('image_build_log_sha256') == sha(log_raw) and
            binding.get('pinned_release_digest') == PINNED_RELEASE,
            'RHCOS cache binding does not match the actual successful pinned build')
    cache_path = Path(binding.get('cache_path', ''))
    require(cache_path.is_absolute() and cache_path.is_file() and not cache_path.is_symlink(),
            'Bound cached RHCOS ISO is missing or unsafe')
    cache_sha, cache_size = file_digest(cache_path, 'Bound cached RHCOS ISO')
    require(binding.get('cache_iso_sha256') == cache_sha and
            binding.get('cache_iso_bytes') == cache_size,
            'Bound cached RHCOS ISO bytes changed')
    source_metadata = binding.get('source_metadata_identity', binding.get('source_metadata'))
    require(isinstance(source_metadata, dict) and
            source_metadata.get('installer_version_sha256') and
            source_metadata.get('build_worker_sha256') and
            binding.get('source_selection_evidence') and
            binding.get('source_release_digest') == PINNED_RELEASE,
            'Actual initial-build ISO selection/release metadata is missing')
    require(str(cache_path) in log_raw.decode('utf-8', 'replace'),
            'Initial build log does not name the cache ISO bound by metadata')
    return binding, sha(binding_raw), cache_path, cache_sha


def validate_customize_help(text, exit_code=0):
    require(exit_code == 0 and all(flag in text for flag in CUSTOMIZE_FLAGS),
            'Installed coreos-installer lacks a required supported ISO customization option')
    return {'help_sha256': sha(text.encode()), 'supported_flags': list(CUSTOMIZE_FLAGS)}


def inspect_coreos_installer(runner=subprocess.run):
    version = runner(['/usr/bin/coreos-installer', '--version'], capture_output=True,
                     text=True, timeout=15, check=False)
    require(version.returncode == 0 and version.stdout.strip(),
            'Installed coreos-installer version could not be read')
    help_result = runner(['/usr/bin/coreos-installer', 'iso', 'customize', '--help'],
                         capture_output=True, text=True, timeout=15, check=False)
    help_text = help_result.stdout + help_result.stderr
    capability = validate_customize_help(help_text, help_result.returncode)
    return {'version': version.stdout.strip(), 'version_sha256': sha(version.stdout.encode()),
            **capability}


def validate_plan(plan, base):
    require(plan.get('run') == base.name and re.fullmatch(r'lvms-full-[0-9]{8}(?:-[a-z0-9]+)?', base.name),
            'State directory/run identity differs')
    nodes = plan.get('nodes')
    require(isinstance(nodes, list) and len(nodes) == 3 and
            [n.get('hostname') for n in nodes] == ['master-0', 'master-1', 'master-2'],
            'Plan must retain the exact three-master order')
    require(plan.get('machine_cidr') == '192.168.112.0/24' and
            plan.get('gateway') == '192.168.112.1' and
            plan.get('cluster') == 'gobase' and plan.get('base_domain'),
            'Plan network/cluster identity differs from the qualified SNO')
    for i, node in enumerate(nodes):
        require(node.get('name') == 'gobase_master_' + str(i) and
                node.get('ip') == '192.168.112.' + str(80 + i),
                'Planned guest name/IP differs from the retained layout')
        try:
            uuid.UUID(node['uuid'])
        except (KeyError, ValueError, TypeError) as exc:
            raise ValueError('Planned guest UUID is missing or malformed') from exc
        require(isinstance(node.get('mac'), str) and MAC_RE.fullmatch(node['mac']),
                'Planned guest MAC is malformed')
        require(node.get('disk_path') and node.get('nvram_path') and node.get('media_path'),
                'Planned guest paths are incomplete')
    return nodes


def validate_platform(base, plan, marker, now):
    name = direct_name(marker.get('platform_receipt_filename'), 'Platform receipt filename')
    path = base / name
    raw = read_regular(path, 'Fresh one-node platform receipt', 0o600)
    require(sha(raw) == marker.get('platform_receipt_sha256'), 'Platform receipt differs from marker binding')
    receipt = json.loads(raw)
    plan_raw = read_regular(base / 'plan.json', 'Plan')
    require(receipt.get('schema') == 'lvms-platform-prerequisites-v1' and
            receipt.get('run') == plan['run'] and receipt.get('expected_nodes') == 1 and
            receipt.get('snapshot_prerequisites_pass') is True and receipt.get('failures') == [] and
            receipt.get('plan_sha256') == sha(plan_raw),
            'Fresh exact-one-node platform qualification is not passing')
    age = (now - timestamp(receipt.get('observed_utc'), 'Platform qualification')).total_seconds()
    require(0 <= age <= PLATFORM_MAX_AGE, 'Platform qualification is stale or from the future')
    snapshot = Path(receipt.get('snapshot', ''))
    require(snapshot.is_absolute() and snapshot.is_relative_to(base), 'Platform snapshot escapes the private run')
    hashes = receipt.get('snapshot_hashes')
    require(isinstance(hashes, dict) and hashes, 'Platform raw snapshot hashes are missing')
    for filename, digest in hashes.items():
        direct_name(filename, 'Platform snapshot filename')
        raw_file = read_regular(snapshot / filename, 'Platform raw evidence ' + filename)
        require(SHA_RE.fullmatch(digest or '') and sha(raw_file) == digest,
                'Platform raw snapshot evidence changed: ' + filename)
    expected_raw_sha = sha(json.dumps(hashes, sort_keys=True, separators=(',', ':')).encode())
    require(marker.get('platform_snapshot_sha256') in (None, expected_raw_sha),
            'Platform raw snapshot set differs from first-mutation marker')
    return {'receipt_sha256': sha(raw), 'observed_utc': receipt['observed_utc'],
            'snapshot_sha256': expected_raw_sha, 'receipt': receipt}


def load_module(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    require(spec is not None and spec.loader is not None, 'Required LVMS verifier is unavailable: ' + path.name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_live_runtime(base, plan, now, source_dir, previous=None):
    """Read and bind the native timer and all six retained guest identities."""
    park = load_module(source_dir / 'lvms_park_setup.py', 'lvms_park_setup_join_media')
    launch = read_json(base / 'primary-observation-launch-intent.json', 'Original observer launch intent')
    observation = read_regular(base / 'primary-observation.jsonl', 'Original live observer evidence', 0o600)
    require(observation.endswith(b'\n'), 'Original observation has a torn current record')
    header = json.loads(observation.splitlines()[0])
    started = timestamp(header.get('started_at'), 'Original observer start')
    observer_remaining = max(0.0, (started + dt.timedelta(seconds=10800) - now).total_seconds())
    timer = park.capture_timer(now, math.ceil(observer_remaining) + 900)
    launch_timer = launch.get('timer', {})
    require(timer.get('unit_sha256') == launch_timer.get('unit_sha256') and
            timer.get('on_boot_interval_us') == launch_timer.get('on_boot_interval_us'),
            'Native four-hour auto-stop timer differs from its original launch binding')
    snapshot = read_json(base / 'lvms-setup-parked-snapshot.json', 'Stopped setup snapshot')
    expected_states = {name: ('running' if name == plan['nodes'][0]['name'] else 'shut off')
                       for name in park.domain_names(plan)}
    expected_uuids = {node['name']: node['uuid'] for node in plan['nodes']}
    for name, proof in snapshot['inactive_domains'].items():
        expected_uuids[name] = proof['uuid']
    states, uuids = {}, {}
    for name in park.domain_names(plan):
        states[name] = park.domain_state(name)
        require(states[name] == expected_states[name],
                'Only the original SNO may run before added-node media staging')
        uuids[name] = park.command(['sudo', 'virsh', 'domuuid', name]).strip()
        require(uuids[name].lower() == expected_uuids[name].lower(),
                'Retained guest UUID differs before join-media mutation: ' + name)
        park.autostart_disabled(name)
    require(set(states) == set(park.domain_names(plan)) and set(uuids) == set(states),
            'All six retained guest state/UUID bindings are required')
    proof = {'timer_unit_sha256': timer['unit_sha256'],
        'timer_remaining_seconds': timer['remaining_seconds'],
        'timer_required_remaining_seconds': timer['required_remaining_seconds'],
        'domain_states': states, 'domain_uuids': uuids,
        'all_autostart_disabled': True, 'observed_utc': now.isoformat()}
    if previous is not None:
        require(previous.get('timer_unit_sha256') == proof['timer_unit_sha256'] and
                previous.get('domain_states') == states and previous.get('domain_uuids') == uuids and
                previous.get('all_autostart_disabled') is True,
                'Native timer or retained guest state/UUID changed after first marker')
    return proof


def validate_marker_and_baseline(base, plan, source_dir, now):
    marker_path = base / 'first-mutation.json'
    marker_raw = read_regular(marker_path, 'Durable first-mutation marker', 0o600)
    marker = json.loads(marker_raw)
    plan_raw = read_regular(base / 'plan.json', 'Plan')
    require(marker.get('schema') == 'lvms-first-mutation-v1' and marker.get('run') == plan['run'] and
            marker.get('plan_sha256') == sha(plan_raw), 'First-mutation marker does not bind this plan/run')
    first_mutation = timestamp(marker.get('first_mutation_utc'), 'First-mutation marker')
    require(first_mutation <= now, 'First-mutation marker is future-dated')
    baseline_name = direct_name(marker.get('baseline_receipt_filename'), 'Baseline receipt filename')
    archive_name = direct_name(marker.get('baseline_archive_filename'), 'Baseline archive filename')
    receipt_path, archive_path = base / baseline_name, base / archive_name
    receipt_raw = read_regular(receipt_path, 'Original observer baseline binding', 0o600)
    archive_raw = read_regular(archive_path, 'Independent read-only archive', 0o600)
    require(sha(receipt_raw) == marker.get('baseline_receipt_sha256') and
            sha(archive_raw) == marker.get('baseline_archive_sha256'),
            'Original observer baseline receipt/archive differs from marker binding')
    contract_path = base / 'primary-observation-contract.json'
    contract_raw = read_regular(contract_path, 'Main observation contract', 0o600)
    require(sha(contract_raw) == marker.get('main_observation_contract_sha256'),
            'Main observation contract differs from marker binding')
    contract = json.loads(contract_raw)
    require(contract.get('run_id') == plan['run'] and contract.get('duration_seconds') == 10800 and
            contract.get('interval_seconds') == 1 and contract.get('timeout_seconds') == 5 and
            contract.get('max_in_flight') == 6 and contract.get('sequence_offset') == 0,
            'Original LVMS observation contract changed')
    binding = read_json(receipt_path, 'Original observer baseline binding')
    age = (now - timestamp(binding.get('observed_at'), 'Baseline binding')).total_seconds()
    require(0 <= age <= BASELINE_MAX_AGE, 'Baseline binding is stale or from the future')
    revalidator = load_module(source_dir / 'lvms_observer_binding.py', 'lvms_observer_binding_runtime')
    proof = revalidator.revalidate_baseline(contract, base / 'primary-observation.jsonl',
        archive_path, source_dir, receipt_path, now=now)
    require(proof.get('baseline', {}).get('assessment') == 'Observed',
            'Raw original observer/archive no longer qualify')
    prefix_bytes = marker.get('main_observation_prefix_bytes')
    prefix_sha = marker.get('main_observation_prefix_sha256')
    observation = read_regular(base / 'primary-observation.jsonl', 'Original live observer evidence', 0o600)
    require(type(prefix_bytes) is int and 0 < prefix_bytes <= len(observation) and
            sha(observation[:prefix_bytes]) == prefix_sha,
            'Original observer prefix differs from the durable marker')
    platform = validate_platform(base, plan, marker, now)
    require(timestamp(binding.get('observed_at'), 'Baseline binding') <= first_mutation and
            timestamp(platform['observed_utc'], 'Platform qualification') <= first_mutation,
            'Original baseline/platform proof does not precede first mutation')
    return marker, {'baseline_receipt_sha256': sha(receipt_raw),
                    'baseline_archive_sha256': sha(archive_raw),
                    'baseline_revalidation': proof, 'platform': platform,
                    'marker_sha256': sha(marker_raw)}


def mark_first_mutation(base, baseline_receipt_name, baseline_archive_name,
                        platform_receipt_name, now=None, runner=subprocess.run):
    """Revalidate first gates, then exclusively/fsync the durable marker first."""
    now = now or dt.datetime.now(dt.timezone.utc)
    base = Path(base).resolve()
    plan = read_json(base / 'plan.json', 'Plan')
    nodes = validate_plan(plan, base)
    require(not os.path.lexists(base / 'first-mutation.json'),
            'First-mutation marker already exists; preserve it and inspect the same run')
    validate_marker_output_absence(base, runner)
    baseline_receipt_name = direct_name(baseline_receipt_name, 'Baseline receipt filename')
    baseline_archive_name = direct_name(baseline_archive_name, 'Baseline archive filename')
    platform_receipt_name = direct_name(platform_receipt_name, 'Platform receipt filename')
    plan_raw = read_regular(base / 'plan.json', 'Plan')
    contract_raw = read_regular(base / 'primary-observation-contract.json', 'Main observation contract', 0o600)
    contract = json.loads(contract_raw)
    require(contract.get('run_id') == plan['run'] and contract.get('duration_seconds') == 10800 and
            contract.get('interval_seconds') == 1 and contract.get('timeout_seconds') == 5 and
            contract.get('max_in_flight') == 6 and contract.get('sequence_offset') == 0,
            'Original LVMS observation contract differs from its natural schedule')
    source_dir = Path(__file__).resolve().parent
    binding_path, archive_path = base / baseline_receipt_name, base / baseline_archive_name
    binding_raw = read_regular(binding_path, 'Original observer baseline binding', 0o600)
    archive_raw = read_regular(archive_path, 'Independent read-only baseline archive', 0o600)
    binding = json.loads(binding_raw)
    require(binding.get('schema') == 'lvms-baseline-observer-binding-v1' and
            binding.get('run_id') == plan['run'] and
            binding.get('contract_sha256') == sha(json.dumps(contract, sort_keys=True, separators=(',', ':')).encode()),
            'Fresh original observer baseline binding does not match this run/contract')
    platform_name = platform_receipt_name
    platform_path = base / platform_name
    platform_raw = read_regular(platform_path, 'Fresh exact-one-node platform receipt', 0o600)
    platform_receipt = json.loads(platform_raw)
    platform_hashes = platform_receipt.get('snapshot_hashes')
    require(isinstance(platform_hashes, dict), 'Fresh platform receipt lacks raw snapshot hashes')
    platform_snapshot_sha = sha(json.dumps(platform_hashes, sort_keys=True, separators=(',', ':')).encode())
    prospective = {'platform_receipt_filename': platform_name,
        'platform_receipt_sha256': sha(platform_raw), 'platform_snapshot_sha256': platform_snapshot_sha}
    cache_binding, cache_binding_sha, cache_path, cache_sha = validate_cache_binding(base, plan)
    require(cache_binding.get('run') == plan['run'] and cache_sha == cache_binding.get('cache_iso_sha256'),
            'Initial RHCOS cache proof is inconsistent')
    installer = inspect_coreos_installer(runner)
    now = dt.datetime.now(dt.timezone.utc)
    platform_proof = validate_platform(base, plan, prospective, now)
    runtime_proof = validate_live_runtime(base, plan, now, source_dir)
    require(0 <= (now - timestamp(binding.get('observed_at'), 'Baseline binding')).total_seconds() <= BASELINE_MAX_AGE,
            'Original observer baseline binding is stale')
    revalidator = load_module(source_dir / 'lvms_observer_binding.py', 'lvms_observer_binding_marker')
    baseline_proof = revalidator.revalidate_baseline(contract, base / 'primary-observation.jsonl',
        archive_path, source_dir, binding_path, now=now)
    require(baseline_proof.get('baseline', {}).get('assessment') == 'Observed',
            'Raw original observer/archive does not currently qualify')
    observation = read_regular(base / 'primary-observation.jsonl', 'Original live observer evidence', 0o600)
    require(observation.endswith(b'\n'), 'Original observer evidence has a torn current record')
    first_mutation = dt.datetime.now(dt.timezone.utc)
    require(timestamp(binding.get('observed_at'), 'Baseline binding') <= first_mutation and
            timestamp(platform_proof['observed_utc'], 'Platform qualification') <= first_mutation,
            'Baseline/platform qualification must precede first mutation')
    marker = {'schema': 'lvms-first-mutation-v1', 'run': plan['run'],
        'plan_sha256': sha(plan_raw), 'first_mutation_utc': first_mutation.isoformat(),
        'baseline_receipt_filename': baseline_receipt_name,
        'baseline_receipt_sha256': sha(binding_raw),
        'baseline_archive_filename': baseline_archive_name,
        'baseline_archive_sha256': sha(archive_raw),
        'baseline_observed_utc': binding['observed_at'],
        'main_observation_contract_sha256': sha(contract_raw),
        'main_observation_prefix_sha256': sha(observation),
        'main_observation_prefix_bytes': len(observation),
        'platform_receipt_filename': platform_name,
        'platform_receipt_sha256': platform_proof['receipt_sha256'],
        'platform_observed_utc': platform_proof['observed_utc'],
        'platform_snapshot_sha256': platform_proof['snapshot_sha256'],
        'rhcos_cache_binding_sha256': cache_binding_sha,
        'rhcos_cache_iso_sha256': cache_sha,
        'coreos_installer_version_sha256': installer['version_sha256'],
        'coreos_installer_customize_help_sha256': installer['help_sha256'],
        'runtime_preflight': runtime_proof,
        'scope': 'Authorize post-marker offline join-media preparation; no disks, NVRAM, boot, CSR or topology action'}
    save_exclusive(base / 'first-mutation.json', marker)
    return marker


def public_key_from_install_config(path, yaml_loader=None):
    raw = read_regular(path, 'Initial public-key configuration', 0o600).decode('utf-8')
    if yaml_loader is None:
        try:
            import yaml
        except ImportError as exc:
            raise ValueError('PyYAML is required to read the native install-config.yaml') from exc
        yaml_loader = yaml.safe_load
    config = yaml_loader(raw)
    require(isinstance(config, dict), 'Native install-config.yaml must contain a mapping')
    key = config.get('sshKey')
    require(isinstance(key, str) and len(key.split()) >= 2 and
            key.split()[0] in ('ssh-ed25519', 'ssh-rsa', 'ecdsa-sha2-nistp256'),
            'Initial installation config does not contain one public SSH key')
    require('\n' not in key and '\r' not in key and not any(x in key.lower() for x in ('private', '-----begin')),
            'SSH input must be public-key material only')
    return key


def ca_from_cluster(base):
    kubeconfig = base / 'install/auth/kubeconfig'
    command = ['oc', '--kubeconfig=' + str(kubeconfig), '--request-timeout=20s',
               '-n', 'openshift-machine-config-operator', 'get', 'configmap', MCS_CA_NAME,
               '-o', 'json']
    result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=True)
    ca = json.loads(result.stdout).get('data', {}).get('ca-bundle.crt', '').strip()
    require(ca and '-----BEGIN CERTIFICATE-----' in ca and '-----END CERTIFICATE-----' in ca,
            'Current MCS CA bundle is missing or malformed')
    return ca


def fetch_and_verify_master_config(base, plan, ca_path, workdir, runner=subprocess.run):
    domain = plan['cluster'] + '.' + plan['base_domain']
    url = 'https://api-int.' + domain + ':22623/config/master'
    command = ['curl', '--fail', '--silent', '--show-error', '--max-time', '15',
               '--cacert', str(ca_path), '-H',
               'Accept: application/vnd.coreos.ignition+json; version=3.2.0', url]
    result = runner(command, capture_output=True, timeout=20, check=True)
    ignition_raw = result.stdout
    ignition = json.loads(ignition_raw)
    require(str(ignition.get('ignition', {}).get('version', '')).startswith('3.'),
            'MCS config/master did not return supported Ignition')
    tls = ignition.get('ignition', {}).get('security', {}).get('tls', {})
    require(not tls.get('insecureSkipVerify') and not ignition.get('ignition', {}).get('config', {}).get('replace'),
            'MCS Ignition has insecure TLS or replacement behavior')
    # Verify the normal MCS response's TLS/config behavior, then independently
    # bind its current master policy to the running primary's rendered MC.
    verifier = load_module(Path(__file__).with_name('lvms_policy_artifact.py'), 'lvms_policy_artifact_runtime')
    proposal_raw = read_regular(base / 'approved-proposal.json', 'Approved exact-digest proposal', 0o600)
    authorization_raw = read_regular(base / 'image-policy-authorization.json', 'Exact-digest approval', 0o600)
    proposal, authorization = json.loads(proposal_raw), json.loads(authorization_raw)
    require(sha(proposal_raw) == authorization.get('proposal_sha256') and
            authorization.get('authorized') is True and authorization.get('image_count') == 197,
            'Current approved exact-197 digest authorization is missing')
    base_policy = json.loads(read_regular(base / 'base-policy.json', 'Original image policy', 0o600))
    expected_policy = verifier.verify_approval(proposal, authorization, base_policy)
    mcs_policy_files = verifier.verify_files(ignition, expected_policy)
    require(mcs_policy_files == 1,
            'Live MCS config/master must contain one exact approved image-policy file')
    kubeconfig = base / 'install/auth/kubeconfig'
    oc = ['oc', '--kubeconfig=' + str(kubeconfig), '--request-timeout=20s']
    node_result = runner(oc + ['get', 'node', 'master-0', '-o', 'json'], capture_output=True,
                         text=True, timeout=30, check=True)
    node = json.loads(node_result.stdout)
    require(node.get('metadata', {}).get('name') == 'master-0' and
            node.get('status', {}).get('nodeInfo', {}).get('systemUUID', '').lower() ==
            plan['nodes'][0]['uuid'].lower(),
            'Current master-0 Node UUID differs from the retained SNO')
    annotations = node.get('metadata', {}).get('annotations', {})
    current = annotations.get('machineconfiguration.openshift.io/currentConfig')
    desired = annotations.get('machineconfiguration.openshift.io/desiredConfig')
    require(isinstance(current, str) and current.startswith('rendered-master-') and current == desired,
            'Running primary does not report one matching rendered-master current/desired config')
    mc_result = runner(oc + ['get', 'machineconfig', current, '-o', 'json'], capture_output=True,
                       text=True, timeout=30, check=True)
    machine_config = json.loads(mc_result.stdout)
    require(machine_config.get('metadata', {}).get('name') == current and
            machine_config.get('kind') == 'MachineConfig',
            'Current master MachineConfig name differs from Node currentConfig')
    policy_files = verifier.verify_files(machine_config.get('spec', {}).get('config', {}), expected_policy)
    require(policy_files == 1, 'Current rendered master must have one exact approved image-policy file')
    evaluation = {'assessment': 'Verified', 'approved_image_count': 197,
        'policy_sha256': sha(expected_policy), 'current_config': current,
        'mcs_policy_file_count': mcs_policy_files, 'current_policy_file_count': policy_files,
        'scope': 'Live MCS config/master policy plus current primary rendered-master policy; not a final boot-artifact proof'}
    target = workdir / 'mcs-master.ign'
    target.write_bytes(ignition_raw)
    os.chmod(target, 0o600)
    return url, ignition, target, sha(ignition_raw), evaluation


def data_url(raw, mime='text/plain;charset=utf-8'):
    return 'data:' + mime + ';base64,' + base64.b64encode(raw).decode('ascii')


def ssh_hostkey_console_script():
    """Emit only public keys in the established UUID/boot/hostname serial block."""
    return ('#!/usr/bin/bash\nset -eu\n'
        'echo LAB_PUBLIC_SSH_HOSTKEY_BEGIN\n'
        'printf "domain_uuid="; cat /sys/class/dmi/id/product_uuid\n'
        'printf "boot_id="; cat /proc/sys/kernel/random/boot_id\n'
        'printf "hostname="; hostname\n'
        'key=/etc/ssh/ssh_host_ed25519_key.pub\n'
        'test -r "$key"\ncat "$key"\n'
        'echo LAB_PUBLIC_SSH_HOSTKEY_END\n')


def ssh_hostkey_console_unit():
    return ('[Unit]\nDescription=Record public SSH host keys on trusted hypervisor serial\n'
        'After=sshd-keygen.target sshd.service\nWants=sshd-keygen.target\n'
        'ConditionPathExists=/etc/ssh/ssh_host_ed25519_key.pub\n'
        '[Service]\nType=oneshot\nExecStart=/usr/local/sbin/lvms-public-hostkey-evidence\n'
        'StandardOutput=tty\nStandardError=journal\nTTYPath=/dev/ttyS0\n'
        '[Install]\nWantedBy=multi-user.target\n')


def ignition_for(node, plan, ca, master_url, ssh_key):
    hostname = node['hostname']
    ca_b64 = base64.b64encode((ca.rstrip() + '\n').encode()).decode('ascii')
    master = {'ignition': {'version': '3.2.0',
        'security': {'tls': {'certificateAuthorities': [{'source': 'data:text/plain;charset=utf-8;base64,' + ca_b64}]}},
        'config': {'merge': [{'source': master_url}] }},
        'passwd': {'users': [{'name': 'core', 'sshAuthorizedKeys': [ssh_key]}]},
        'storage': {'files': [{'path': '/etc/hostname', 'mode': 420, 'overwrite': True,
            'contents': {'source': data_url((hostname + '\n').encode())}},
            {'path': '/usr/local/sbin/lvms-public-hostkey-evidence', 'mode': 493, 'overwrite': False,
             'contents': {'source': data_url(ssh_hostkey_console_script().encode())}}]},
        'systemd': {'units': [{'name': 'lvms-public-hostkey-console.service', 'enabled': True,
            'contents': ssh_hostkey_console_unit()}]}}
    return master


def network_keyfile(node, gateway, domain):
    mac = node['mac'].upper()
    return ('[connection]\nid=lvms-' + node['hostname'] + '\ntype=ethernet\n'
            'autoconnect=true\nautoconnect-priority=100\n\n[ethernet]\nmac-address=' + mac +
            '\n\n[ipv4]\nmethod=manual\naddress1=' + node['ip'] + '/24,' + gateway +
            '\ndns=' + gateway + ';\ndns-search=' + domain + ';\n\n[ipv6]\nmethod=disabled\n')


def preinstall_script(node, root_serial, data_serial):
    # The retained guest exposes its SCSI OS disk as /dev/sda and the LVMS data
    # disk by virtio serial. Verify both exact identities/geometries first.
    return ('#!/usr/bin/bash\nset -euo pipefail\n'
        'root=' + root_serial + '\ndata=' + data_serial + '\n'
        '[ "$(lsblk -dn -o TYPE | grep -cx disk)" = "2" ]\n'
        '[ -b /dev/sda ]\n'
        '[ "$(lsblk -dn -o SERIAL /dev/sda | tr -d "[:space:]")" = "$root" ]\n'
        '[ "$(blockdev --getsize64 /dev/sda)" = "' + str(ROOT_BYTES) + '" ]\n'
        'data_path=/dev/disk/by-id/virtio-$data\n[ -L "$data_path" ]\n'
        'data_device=$(readlink -f "$data_path")\n[ -b "$data_device" ]\n'
        '[ "$data_device" != /dev/sda ]\n'
        '[ "$(lsblk -dn -o SERIAL "$data_device" | tr -d "[:space:]")" = "$data" ]\n'
        '[ "$(blockdev --getsize64 "$data_device")" = "' + str(DATA_BYTES) + '" ]\n'
        '[ "$(tr "[:upper:]" "[:lower:]" </sys/class/dmi/id/product_uuid)" = "' +
        node['uuid'].lower() + '" ]\n')


def customize_args(cache, target, ign, keyfile, guard, installer_config, root_serial):
    return ['/usr/bin/coreos-installer', 'iso', 'customize', '--dest-device',
        '/dev/sda', '--dest-console', 'ttyS0,115200n8',
        '--dest-console', 'tty0', '--dest-ignition', str(ign), '--network-keyfile',
        str(keyfile), '--pre-install', str(guard), '--installer-config',
        str(installer_config), '--output', str(target), str(cache)]


def validate_marker_output_absence(base, runner=subprocess.run):
    # The marker is the only allowed first-mutation artifact before this helper.
    for name in ('join', 'join-media-receipt.json', 'join-media-intent.json'):
        require(not os.path.lexists(base / name), 'Existing join-media path; inspect it instead of retrying: ' + name)
    plan = read_json(base / 'plan.json', 'Plan')
    paths = []
    for node in plan['nodes'][1:]:
        for key in ('disk_path', 'nvram_path', 'media_path', 'serial_log'):
            paths.append(node[key])
    paths += [plan['pool_root'] + '/master-' + str(i) + '-lvms-data.qcow2' for i in (1,2)]
    code = 'import json,os,sys;print(json.dumps({p:os.path.lexists(p) for p in json.loads(sys.argv[1])}))'
    result = runner(['sudo', 'python3', '-c', code, json.dumps(paths)], capture_output=True,
                    text=True, timeout=30, check=True)
    present = json.loads(result.stdout)
    require(set(present) == set(paths) and not any(present.values()),
            'An added-node disk/NVRAM/media/log path already exists before media staging')


def stage(base, now=None, runner=subprocess.run):
    base = Path(base).resolve()
    plan = read_json(base / 'plan.json', 'Plan')
    nodes = validate_plan(plan, base)
    validate_marker_output_absence(base, runner)
    cache_binding, cache_binding_sha, cache, cache_sha = validate_cache_binding(base, plan)
    installer = inspect_coreos_installer(runner)
    now = dt.datetime.now(dt.timezone.utc)
    source_dir = Path(__file__).resolve().parent
    marker, gates = validate_marker_and_baseline(base, plan, source_dir, now)
    require(marker.get('rhcos_cache_binding_sha256') == cache_binding_sha,
            'RHCOS cache binding was not captured before and included in the first-mutation marker')
    require(marker.get('coreos_installer_version_sha256') == installer['version_sha256'] and
            marker.get('coreos_installer_customize_help_sha256') == installer['help_sha256'],
            'Supported offline coreos-installer version/help changed after first mutation')
    runtime = validate_live_runtime(base, plan, now, source_dir, marker.get('runtime_preflight'))

    join_dir = base / 'join'
    join_dir.mkdir(mode=0o700)
    marker_digest = gates['marker_sha256']
    intent = {'schema': 'lvms-join-media-intent-v1', 'run': plan['run'],
        'started_utc': now.isoformat(), 'first_mutation_marker_sha256': marker_digest,
        'plan_sha256': marker['plan_sha256'], 'cache_binding_sha256': cache_binding_sha,
        'cache_iso_sha256': cache_sha, 'scope': 'Prepare two offline RHCOS ISOs only'}
    save_exclusive(join_dir / 'join-media-intent.json', intent)
    ca = ca_from_cluster(base)
    ca_path = join_dir / 'mcs-ca.pem'
    save_bytes_exclusive(ca_path, ca.rstrip().encode() + b'\n')
    health = runner(['curl', '--fail', '--silent', '--show-error', '--max-time', '10',
        '--cacert', str(ca_path), '-o', '/dev/null', '-w', '%{http_code}',
        'https://api-int.' + plan['cluster'] + '.' + plan['base_domain'] + ':22623/healthz'],
        capture_output=True, text=True, timeout=15, check=False)
    require(health.returncode == 0 and health.stdout.strip() == '200',
            'Strict TLS MCS health check failed')
    master_url, master_ign, master_path, master_sha, policy_proof = fetch_and_verify_master_config(
        base, plan, ca_path, join_dir, runner=runner)
    ssh_key = public_key_from_install_config(base / 'source-inputs/install-config.yaml')
    installer_config = join_dir / 'installer-config.json'
    save_bytes_exclusive(installer_config, b'{"offline":true}\n')
    outputs = []
    for node in nodes[1:]:
        hostname = node['hostname']
        root_serial = ROOT_SERIAL.format(hostname=hostname)
        node_dir = join_dir / hostname
        node_dir.mkdir(mode=0o700)
        keyfile = node_dir / 'network.nmconnection'
        ign_path = node_dir / 'join.ign'
        guard = node_dir / 'pre-install.sh'
        data_serial = 'lvms-' + hostname + '-data'
        save_bytes_exclusive(keyfile, network_keyfile(node, plan['gateway'],
            plan['cluster'] + '.' + plan['base_domain']).encode())
        ignition = ignition_for(node, plan, ca, master_url, ssh_key)
        save_bytes_exclusive(ign_path, (json.dumps(ignition, separators=(',', ':')) + '\n').encode())
        save_bytes_exclusive(guard, preinstall_script(node, root_serial, data_serial).encode(), mode=0o700)
        target = join_dir / (hostname + '.iso')
        args = customize_args(cache, target, ign_path, keyfile, guard, installer_config, root_serial)
        result = runner(args, capture_output=True, text=True, timeout=900, check=False)
        save_bytes_exclusive(node_dir / 'coreos-installer.stdout', result.stdout.encode())
        save_bytes_exclusive(node_dir / 'coreos-installer.stderr', result.stderr.encode())
        require(result.returncode == 0 and target.is_file() and target.stat().st_size > 0,
                'Offline ISO customization failed; preserve the attempt and inspect the same work directory')
        output_sha, output_size = file_digest(target, 'Customized RHCOS ISO')
        outputs.append({'hostname': hostname, 'iso_filename': target.name,
            'path': str(target), 'sha256': output_sha, 'iso_sha256': output_sha,
            'iso_bytes': output_size, 'disk_serial': root_serial, 'disk_bytes': ROOT_BYTES,
            'root_disk_serial': root_serial, 'root_disk_bytes': ROOT_BYTES,
            'data_disk_serial': data_serial, 'data_disk_bytes': DATA_BYTES,
            'guest_uuid': node['uuid'], 'mac': node['mac'].lower(),
            'mac_sha256': sha(node['mac'].lower().encode()), 'ip': node['ip'],
            'ignition_sha256': sha(read_regular(ign_path, 'Join Ignition')),
            'network_keyfile_sha256': sha(read_regular(keyfile, 'Static network keyfile')),
            'preinstall_sha256': sha(read_regular(guard, 'Root-disk serial guard')),
            'public_hostkey_console_begin': 'LAB_PUBLIC_SSH_HOSTKEY_BEGIN',
            'public_hostkey_console_end': 'LAB_PUBLIC_SSH_HOSTKEY_END',
            'destination_device': '/dev/sda', 'destination_serial_guarded': True})

    require(file_digest(cache, 'Bound cached RHCOS ISO')[0] == cache_sha,
            'Initial cached ISO changed while preparing join media')
    receipt = {'schema': 'lvms-join-media-v1', 'run': plan['run'],
        'created_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
        'first_mutation_sha256': marker_digest, 'first_mutation_marker_sha256': marker_digest,
        'plan_sha256': marker['plan_sha256'],
        'baseline_receipt_sha256': gates['baseline_receipt_sha256'],
        'baseline_archive_sha256': gates['baseline_archive_sha256'],
        'platform_receipt_sha256': gates['platform']['receipt_sha256'],
        'platform_snapshot_sha256': gates['platform']['snapshot_sha256'],
        'cache_binding_sha256': cache_binding_sha, 'cache_iso_sha256': cache_sha,
        'pinned_release_digest': PINNED_RELEASE, 'mcs_ca_sha256': sha(ca.encode()),
        'mcs_config_master_sha256': master_sha, 'mcs_config_master_url': master_url,
        'policy_proof': {k: policy_proof[k] for k in ('assessment', 'approved_image_count',
            'policy_sha256', 'current_config', 'mcs_policy_file_count', 'current_policy_file_count')},
        'ssh_user_key_sha256': sha(ssh_key.encode()), 'outputs': outputs,
        'scope': 'Offline media only; no guest disks/NVRAM/domain definitions/boot/CSR/topology actions'}
    save_exclusive(base / 'join-media-receipt.json', receipt)
    return receipt


def save_exclusive(path, value):
    raw = (json.dumps(value, indent=2, sort_keys=True) + '\n').encode()
    save_bytes_exclusive(path, raw)


def save_bytes_exclusive(path, raw, mode=0o600):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    directory = os.open(Path(path).parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, required=True)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument('--mark', action='store_true', help='Revalidate gates and write the durable first-mutation marker')
    action.add_argument('--apply', action='store_true', help='Create exactly two offline RHCOS ISOs after the marker')
    parser.add_argument('--baseline-receipt')
    parser.add_argument('--baseline-archive')
    parser.add_argument('--platform-receipt')
    args = parser.parse_args()
    os.umask(0o077)
    try:
        if args.mark:
            if not all((args.baseline_receipt, args.baseline_archive, args.platform_receipt)):
                parser.error('--mark requires --baseline-receipt, --baseline-archive and --platform-receipt')
            marker = mark_first_mutation(args.state_dir, args.baseline_receipt,
                args.baseline_archive, args.platform_receipt)
            print(json.dumps({'assessment': 'Marked', 'first_mutation_utc': marker['first_mutation_utc'],
                'marker_sha256': sha(read_regular(Path(args.state_dir) / 'first-mutation.json', 'Marker')),
                'scope': marker['scope']}))
            return 0
        result = stage(args.state_dir)
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        print(json.dumps({'assessment': 'Blocked', 'problems': [str(exc)]}))
        return 2
    print(json.dumps({'assessment': 'Prepared', 'run': result['run'],
        'media_count': len(result['outputs']), 'iso_sha256': [row['iso_sha256'] for row in result['outputs']],
        'receipt': 'private join-media-receipt.json', 'scope': result['scope']}))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
