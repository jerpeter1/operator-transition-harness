#!/usr/bin/env python3
"""Build a sanitized project record; optionally serve read-only local AWS status."""
import argparse
import base64
import copy
import datetime as dt
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import hashlib
import json
import math
import os
from pathlib import Path
from pathlib import PurePosixPath
import re
import stat
import subprocess
import threading
import time
import urllib.request
from lvms_summary import read_summary

ROOT = Path(__file__).resolve().parent
LOCK = threading.Lock()
CACHE = {'at': 0, 'data': None}
TASK_DETAILS = {
    '3182': 'Agreed five-operator scope recorded.',
    '3183': 'Pinned-source audit delivered; installed GitOps source now bound separately.',
    '3184': '15-case transition matrix delivered. Latest qualification records 0 transition passes, 2 separate behavior observations, 1 incomplete original case, and 12 other cases unrun.',
    '3185': 'Nov 11 platform snapshot passed at 22:08 UTC: three Ready control planes, three healthy etcd voters, and HA topology. The host and guests were cleanly stopped at 22:20 UTC, then the host restarted for fresh-fixture preparation. The original GITOPS-01 deadline failed; a fresh continuous baseline remains needed.',
    '3186': 'GITOPS-01: exploratory 30-minute convergence limit agreed; outages measured without an outage SLA. Other operator contracts remain open.',
    '3187': 'GITOPS-02 automatic drift restoration was observed in 9.608 seconds. GITOPS-03 HA behavior was observed with three Redis replicas on distinct hosts and three ready proxy replicas. Separate HTTP intervals were 10/10 and 296/296; behavior observations only, no outage SLA.',
    '3188': 'Original GITOPS-01 remains incomplete: its 1,800-second deadline failed, and stable completion was verified at 3,189 seconds after assisted corrections. Two separate behavior observations were recorded; 12 other transition-matrix cases remain unrun. A fresh continuous SNO-to-HA fixture is next.',
    '3189': 'Repeatable CI integration remains to do.',
}
TASK_TITLES = ['Confirm operator scope', 'Audit transition-sensitive behavior', 'Draft transition matrix',
               'Provision and qualify the lab', 'Bind releases and acceptance criteria',
               'Implement shared harness', 'Execute operator transition baseline', 'Integrate repeatable CI']


def _utc(value, label):
    if not isinstance(value, str):
        raise ValueError(label + ' must be a timestamp')
    parsed = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None or parsed.utcoffset() != dt.timedelta(0):
        raise ValueError(label + ' must include UTC timezone')
    return parsed.astimezone(dt.timezone.utc)


_PROTOCOL_KEYS = {
    'schema_version', 'run', 'remote_root', 'storage_root', 'duration_seconds',
    'interval_seconds', 'timeout_seconds', 'max_in_flight', 'baseline_seconds',
    'node_admission_reserve_seconds', 'topology_pipeline_reserve_seconds',
    'topology_confirmation_reserve_seconds', 'convergence_seconds',
    'post_observation_reserve_seconds',
}
_PROTOCOL_FIXED = {
    'schema_version': 1, 'interval_seconds': 1, 'timeout_seconds': 5,
    'max_in_flight': 6, 'baseline_seconds': 600,
    'node_admission_reserve_seconds': 3600,
    'topology_pipeline_reserve_seconds': 2400,
    'topology_confirmation_reserve_seconds': 1900,
    'convergence_seconds': 1800, 'post_observation_reserve_seconds': 1200,
}
_LEGACY_RUN = 'gitops-full-20261112'


def _json_without_duplicate_keys(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError('duplicate JSON key')
        value[key] = item
    return value


def _read_private_json(path):
    path = Path(path)
    metadata = path.lstat()
    if (stat.S_ISLNK(metadata.st_mode) or not stat.S_ISREG(metadata.st_mode)
            or stat.S_IMODE(metadata.st_mode) != 0o600):
        raise ValueError('private JSON must be regular, non-symlink, mode 0600')
    with path.open('r', encoding='utf-8') as stream:
        value = json.load(stream, object_pairs_hook=_json_without_duplicate_keys)
    if not isinstance(value, dict):
        raise ValueError('private JSON must be an object')
    return value


def _validated_source_protocol(run_directory):
    """Validate a declared run without importing or executing generated runtime code."""
    run_directory = Path(run_directory)
    directory_metadata = run_directory.lstat()
    if stat.S_ISLNK(directory_metadata.st_mode) or not stat.S_ISDIR(directory_metadata.st_mode):
        raise ValueError('run directory must be a regular directory')
    protocol = _read_private_json(run_directory / 'run-protocol.json')
    if set(protocol) != _PROTOCOL_KEYS:
        raise ValueError('protocol schema mismatch')
    if (any(type(protocol[key]) is not int for key in _PROTOCOL_FIXED)
            or type(protocol.get('duration_seconds')) is not int
            or protocol['duration_seconds'] not in (7200, 10800)):
        raise ValueError('unsupported protocol values')
    if any(protocol[key] != expected for key, expected in _PROTOCOL_FIXED.items()):
        raise ValueError('protocol reserve mismatch')
    run = protocol.get('run')
    if (not isinstance(run, str)
            or not re.fullmatch(r'gitops-full-[0-9]{8}(?:-[a-z0-9]+)?', run)
            or run != run_directory.name):
        raise ValueError('protocol run mismatch')
    if run == _LEGACY_RUN and protocol['duration_seconds'] != 7200:
        raise ValueError('historical run cannot declare 10800 seconds')
    expected_remote = ('/home/ec2-user/gitops-full-gobase-20261112'
                       if run == _LEGACY_RUN else '/home/ec2-user/' + run)
    expected_storage = '/var/lib/libvirt/images/' + run
    if (protocol.get('remote_root') != expected_remote
            or protocol.get('storage_root') != expected_storage):
        raise ValueError('protocol roots do not match run')
    canonical = json.dumps(protocol, sort_keys=True, separators=(',', ':'),
                           ensure_ascii=False).encode('utf-8')
    protocol_sha = hashlib.sha256(canonical).hexdigest()

    source = _read_private_json(run_directory / 'generated-source-manifest.json')
    if (source.get('run') != run
            or source.get('observation_protocol_sha256') != protocol_sha
            or source.get('source_only') is not True
            or not isinstance(source.get('source_inputs'), dict)
            or not isinstance(source.get('files'), dict)
            or not source['files']):
        raise ValueError('generated source manifest does not bind protocol')

    for name, digest in source['source_inputs'].items():
        relative = Path(name) if isinstance(name, str) else Path('/')
        if (not isinstance(name, str) or relative.is_absolute() or not relative.parts
                or '..' in relative.parts or not isinstance(digest, str)
                or not re.fullmatch(r'[0-9a-f]{64}', digest)):
            raise ValueError('generated source input manifest is invalid')
    for name, digest in source['files'].items():
        relative = Path(name) if isinstance(name, str) else Path('/')
        if (not isinstance(name, str) or relative.is_absolute() or not relative.parts
                or '..' in relative.parts or not isinstance(digest, str)
                or not re.fullmatch(r'[0-9a-f]{64}', digest)):
            raise ValueError('generated source file manifest is invalid')
        cursor = run_directory
        for part in relative.parts:
            cursor = cursor / part
            metadata = cursor.lstat()
            if stat.S_ISLNK(metadata.st_mode):
                raise ValueError('generated source path contains a symlink')
        if (not stat.S_ISREG(metadata.st_mode) or stat.S_IMODE(metadata.st_mode) != 0o600
                or hashlib.sha256(cursor.read_bytes()).hexdigest() != digest):
            raise ValueError('generated source file differs from manifest')
    return {'run': run, 'duration_seconds': protocol['duration_seconds'],
            'protocol_sha256': protocol_sha}


def _http_start_evidence(run_directory, protocol_context):
    """Validate the launch receipt or the narrowly typed existing-worker recovery."""
    run_directory = Path(run_directory)

    def raw(name):
        relative = PurePosixPath(name)
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('unsafe HTTP evidence path')
        path = run_directory.joinpath(*relative.parts)
        cursor = run_directory
        for part in relative.parts:
            cursor = cursor / part
            metadata = cursor.lstat()
            if stat.S_ISLNK(metadata.st_mode):
                raise ValueError('HTTP evidence path contains a symlink')
        if (not stat.S_ISREG(metadata.st_mode) or stat.S_IMODE(metadata.st_mode) != 0o600
                or metadata.st_uid != os.getuid()):
            raise ValueError('HTTP evidence must be owner-only')
        return path.read_bytes()

    def read(name):
        value = json.loads(raw(name), object_pairs_hook=_json_without_duplicate_keys)
        if not isinstance(value, dict):
            raise ValueError('HTTP evidence must be an object')
        return value

    def sha(data):
        return hashlib.sha256(data).hexdigest()

    def canonical(value):
        return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()

    launch_bytes = raw('http-start-receipt.json')
    launch = json.loads(launch_bytes, object_pairs_hook=_json_without_duplicate_keys)
    if not isinstance(launch, dict):
        raise ValueError('HTTP launch receipt must be an object')
    acceptance_path = run_directory / 'http-start-recovery-acceptance.json'
    mode = 'original-launch'
    acceptance_sha = None
    if type(launch.get('exit')) is int and launch['exit'] == 0:
        if acceptance_path.exists() or (run_directory / 'source-revisions/http-start-proof-failure.json').exists():
            raise ValueError('mixed original and recovered HTTP evidence')
        processes = []
        for line in launch.get('stdout', '').splitlines():
            try:
                item = json.loads(line)
            except (TypeError, ValueError):
                continue
            if isinstance(item, dict) and isinstance(item.get('http_process'), dict):
                processes.append(item['http_process'])
        if len(processes) != 1:
            raise ValueError('HTTP process proof is ambiguous')
        proof = processes[0]
        verifier_exit = 0
    else:
        if (type(launch.get('exit')) is not int or launch['exit'] != 1
                or re.search(r"ModuleNotFoundError: No module named ['\"]protocol_binding['\"]\s*$",
                             launch.get('stderr', '')) is None):
            raise ValueError('HTTP launch failure is not the accepted known failure')
        acceptance_bytes = raw('http-start-recovery-acceptance.json')
        accepted = json.loads(acceptance_bytes, object_pairs_hook=_json_without_duplicate_keys)
        if not isinstance(accepted, dict):
            raise ValueError('typed HTTP recovery acceptance is missing')
        verifier_exit = accepted.get('ownership_verification_exit')
        checks = {
            'original_receipt_sha256': 'http-start-receipt.json',
            'original_manifest_sha256': 'source-revisions/before-http-recovery-support/generated-source-manifest.json',
            'launch_source_sha256': 'source-revisions/before-http-recovery-support/start-http.py',
            'fixture_snapshot_sha256': 'source-revisions/before-http-recovery-support/fixture-ready.json',
            'window_sha256': 'window.json',
            'verification_receipt_sha256': 'http-start-existing-worker-verification.json',
            'verifier_source_sha256': 'source-revisions/http-start-existing-worker-verifier.py',
        }
        for field, name in checks.items():
            if accepted.get(field) != sha(raw(name)):
                raise ValueError('typed recovery hash mismatch')
        if (accepted.get('schema') != 'http-start-recovery-v1'
                or accepted.get('run') != protocol_context['run']
                or type(accepted.get('original_launcher_exit')) is not int
                or accepted['original_launcher_exit'] != 1
                or type(verifier_exit) is not int or verifier_exit != 0
                or accepted.get('declaration_sha256') != protocol_context['protocol_sha256']):
            raise ValueError('typed recovery declaration mismatch')
        if raw('http-start-receipt.json') != raw('source-revisions/http-start-proof-failure.json'):
            raise ValueError('canonical failed launch receipt was changed')
        if raw('window.json') != raw('source-revisions/before-http-recovery-support/window.json'):
            raise ValueError('recovery changed the original window')
        manifest = read('source-revisions/before-http-recovery-support/generated-source-manifest.json')
        if (manifest.get('run') != protocol_context['run']
                or manifest.get('observation_protocol_sha256') != protocol_context['protocol_sha256']
                or not isinstance(manifest.get('files'), dict)
                or manifest['files'].get('start-http.py') != accepted.get('launch_source_sha256')):
            raise ValueError('archived HTTP source graph does not bind launch')
        root = run_directory.parents[2]
        verifier = root / 'repos/transition-readiness/lab/http_start_evidence.py'
        if (not verifier.is_file() or verifier.is_symlink()
                or sha(verifier.read_bytes()) != accepted.get('verifier_source_sha256')):
            raise ValueError('recovery verifier source is not the reviewed public source')
        verification = read('http-start-existing-worker-verification.json')
        observed = verification.get('output')
        if (verification.get('exit') != 0 or not isinstance(observed, dict)
                or observed.get('live_process_verified') is not True
                or observed.get('other_guests_off') is not True
                or observed.get('worker_restarted') is not False
                or observed.get('clock_reset') is not False):
            raise ValueError('existing HTTP worker verification failed')
        proof = observed.get('proof')
        if (not isinstance(proof, dict) or read('http-process.json') != proof
                or accepted.get('proof_sha256') != sha(canonical(proof))):
            raise ValueError('recovered HTTP proof is not bound')
        header_raw = base64.b64decode(observed.get('raw_header_base64', ''), validate=True)
        if (accepted.get('raw_header_sha256') != observed.get('raw_header_sha256')
                or observed.get('raw_header_sha256') != sha(header_raw)):
            raise ValueError('recovered HTTP header hash mismatch')
        header = json.loads(header_raw, object_pairs_hook=_json_without_duplicate_keys)
        fixture = read('fixture-ready.json')
        archived_fixture = read('source-revisions/before-http-recovery-support/fixture-ready.json')
        if (fixture != archived_fixture or header.get('expected_status') != 200
                or header.get('started_utc') != proof.get('started_utc')
                or header.get('url') != fixture.get('url')
                or header.get('expected_body_sha256') != fixture.get('expected_body_sha256')):
            raise ValueError('recovered HTTP header or fixture differs')
        protocol = read('run-protocol.json')
        if (header.get('type') != 'start' or header.get('model') != 'fixed-cadence-bounded'
                or header.get('duration_seconds') != protocol_context['duration_seconds']
                or header.get('interval_seconds') != 1 or header.get('timeout_seconds') != 5
                or header.get('max_in_flight') != 6
                or proof.get('observation_protocol_sha256') != protocol_context['protocol_sha256']
                or proof.get('duration_seconds') != protocol_context['duration_seconds']
                or proof.get('model') != 'fixed-cadence-bounded'
                or proof.get('max_in_flight') != 6):
            raise ValueError('recovered HTTP proof differs from declaration')
        if (type(proof.get('pid')) is not int or proof['pid'] <= 0
                or not str(proof.get('proc_start_ticks', '')).isdigit()
                or proof.get('url') != fixture.get('url')
                or proof.get('expected_sha256') != fixture.get('expected_body_sha256')
                or any(re.fullmatch(r'[0-9a-f]{64}', str(proof.get(key))) is None
                       for key in ('probe_script_sha256', 'proc_cmdline_sha256'))
                or _utc(proof['started_utc'], 'HTTP process start')
                > _utc(proof['proof_observed_utc'], 'HTTP proof time')):
            raise ValueError('recovered HTTP process identity differs')
        process_started = observed.get('process_started_unix_seconds')
        header_at = _utc(header['started_utc'], 'HTTP header start').timestamp()
        if (type(process_started) not in (int, float) or not math.isfinite(process_started)
                or abs(process_started - header_at) >= 3):
            raise ValueError('recovered process birth does not match header')
        launch_records = []
        for line in launch.get('stdout', '').splitlines():
            try:
                item = json.loads(line)
            except (TypeError, ValueError):
                continue
            if isinstance(item, dict) and isinstance(item.get('http_tls_body_preflight'), dict):
                launch_records.append(item['http_tls_body_preflight'])
        if (len(launch_records) != 1 or launch_records[0].get('ok') is not True
                or launch_records[0].get('http_status') != 200
                or launch_records[0].get('body_sha256') != fixture.get('expected_body_sha256')
                or _utc(launch_records[0]['finished_utc'], 'HTTP preflight finish')
                > _utc(header['started_utc'], 'HTTP header start')
                or _utc(launch['observed_utc'], 'HTTP launcher time')
                > _utc(observed['verified_utc'], 'HTTP verification time')
                or _utc(observed['verified_utc'], 'HTTP verification time')
                > _utc(accepted['accepted_utc'], 'HTTP recovery acceptance time')):
            raise ValueError('recovery evidence is out of order')
        transport_name = accepted.get('verification_transport_receipt', '')
        if (not isinstance(transport_name, str) or not transport_name.startswith('transport-logs/ssh-')
                or len(PurePosixPath(transport_name).parts) != 2):
            raise ValueError('verification transport receipt is missing')
        transport = read(transport_name)
        if (accepted.get('verification_transport_sha256') != sha(raw(transport_name))
                or transport.get('returncode') != 0
                or json.loads(transport.get('stdout_tail', 'null')) != observed
                or transport.get('command_sha256') != accepted.get('verification_command_sha256')
                or re.fullmatch(r'[0-9a-f]{64}', str(transport.get('command_sha256'))) is None):
            raise ValueError('verification transport did not bind the existing worker')
        if (run_directory / 'http-continuous.jsonl').exists():
            if sha(raw('http-continuous.jsonl').splitlines()[0]) != sha(header_raw):
                raise ValueError('collected HTTP header differs from recovered header')
        if (run_directory / 'first-mutation.json').exists():
            marker = read('first-mutation.json')
            if _utc(accepted['accepted_utc'], 'HTTP recovery acceptance') > _utc(
                    marker['first_mutation_utc'], 'first mutation'):
                raise ValueError('HTTP recovery was accepted after first mutation')
        mode = 'verified-existing-worker'
        acceptance_sha = sha(acceptance_bytes)

    proof = proof
    if (type(proof.get('duration_seconds')) is not int
            or proof['duration_seconds'] != protocol_context['duration_seconds']
            or proof.get('model') != 'fixed-cadence-bounded'
            or proof.get('observation_protocol_sha256') != protocol_context['protocol_sha256']
            or type(proof.get('max_in_flight')) is not int or proof['max_in_flight'] != 6):
        raise ValueError('HTTP worker declaration differs')
    started = _utc(proof.get('started_utc'), 'HTTP worker start')
    provenance = {
        'status': 'Verified', 'mode': mode, 'original_launcher_exit': launch['exit'],
        'ownership_verification_exit': verifier_exit,
        'receipt_sha256': sha(launch_bytes), 'recovery_acceptance_sha256': acceptance_sha,
        'proof_sha256': sha(canonical(proof)),
        'harness_interventions': ([] if mode == 'original-launch' else [{
            'kind': 'pre-mutation HTTP ownership metadata recovery', 'original_launcher_exit': 1,
            'ownership_verification_exit': 0, 'worker_restarted': False, 'clock_reset': False}]),
    }
    return proof, provenance, started


def _same_counts(source, overall):
    expected = {
        'samples': overall['samples'],
        'failed_requests': overall['failed_samples'],
        'successful_requests': overall['successful_samples'],
        'reported_missed_schedule_slots': overall['missed_schedule_slots'],
        'content_mismatches': 0,
    }
    if (not isinstance(source, dict)
            or any(source.get(key) != value for key, value in expected.items())
            or source.get('requested_window_complete') is not False):
        raise ValueError('Per-case HTTP source totals differ from the visible broader probe')


def _validate_case_http_interval(record, case, status, overall):
    if (record.get('case') != case or record.get('case_evidence_status') != status
            or record.get('availability_verdict') != 'Not graded'
            or record.get('overall_gitops_01_verdict') != 'Not established'
            or record.get('coverage') != 'Complete scheduled sampling'):
        raise ValueError(case + ' per-case HTTP evidence is missing or contradictory')
    interval = record['case_interval']
    probe = record['probe_span']
    sampling = record['sampling']
    requests = record['case_requests']
    first, last = _utc(interval['start_utc'], case + ' interval start'), _utc(interval['end_utc'], case + ' interval end')
    if last <= first or not math.isclose(interval['duration_seconds'], (last - first).total_seconds(), abs_tol=0.001):
        raise ValueError(case + ' interval duration is inconsistent')
    if (not probe.get('spans_entire_case_interval')
            or _utc(probe['started_utc'], case + ' probe start') > first
            or _utc(probe['finished_utc'], case + ' probe finish') < last
            or probe.get('requested_window_complete') is not False
            or probe.get('interrupted') is not True
            or probe.get('observation_complete') is not False
            or probe.get('requested_duration_seconds') != 10800):
        raise ValueError(case + ' HTTP probe did not span its interval or broader probe claims completion')
    expected = (1, 5, 200)
    actual = (sampling.get('interval_seconds'), sampling.get('timeout_seconds'), sampling.get('expected_http_status'))
    slots = sampling.get('expected_slots_in_case_interval')
    if (actual != expected or type(slots) is not int or slots < 1
            or sampling.get('slots_with_request_started_in_interval') != slots
            or sampling.get('requests_starting_in_case_interval') != slots
            or sampling.get('missing_scheduled_slots') != 0
            or sampling.get('missing_slots_outside_observed_probe_span') != 0
            or sampling.get('missing_slots_inside_observed_probe_span') != 0
            or requests.get('failed_requests') != 0
            or requests.get('content_mismatches') != 0
            or requests.get('failure_sample_windows') != []):
        raise ValueError(case + ' HTTP interval sampling counts are incomplete')
    _same_counts(record.get('source_probe_totals'), overall)
    return {
        'samples': slots, 'expected_slots': slots,
        'failed_requests': 0, 'content_mismatches': 0,
        'missing_scheduled_slots': 0, 'coverage': 'Complete scheduled sampling',
        'availability': 'Not graded',
        'observed_at': interval['end_utc'],
    }


def latest_qualification_record(project_root):
    """Allowlist the latest sanitized qualification summary; reject scope inflation."""
    path = project_root / 'lab/gitops-qualification-results.json'
    if not path.exists():
        return None
    source = json.loads(path.read_text())
    if (source.get('goal_complete') is not False
            or source.get('status') != 'Existing HA fixture qualified and separate GitOps drift/HA behavior observed; full original GITOPS-01 remains incomplete'
            or source.get('source_pr') != 'https://github.com/jerpeter1/operator-transition-harness/pull/1'
            or source.get('source_delivery') != 'Private draft; unmerged; no source ZIP uploads'):
        raise ValueError('Latest qualification summary is missing or implies overall goal completion')

    qualification = source['qualification']
    pool = qualification['master_pool']
    etcd = qualification['etcd']
    if (qualification['version'] != '5.1.0-0.nightly-2026-11-04-060553'
            or qualification['payload_digest'] != 'sha256:7ff38a397758086946e04ec5805dfe1f975bb005bb5853aeed50821fca5a6f1c'
            or qualification['retained_cluster_and_node_identities_verified'] is not True
            or qualification['ready_schedulable_pressure_free_controlplanes'] != 3
            or qualification['healthy_operators_completed_release'] is not True
            or pool != {'machineCount': 3, 'readyMachineCount': 3, 'updatedMachineCount': 3,
                        'unavailableMachineCount': 0, 'degradedMachineCount': 0}
            or qualification['topology_spec_and_status'] != 'HighlyAvailable / HighlyAvailable'
            or (etcd['voters'], etcd['learners'], etcd['healthy_endpoints']) != (3, 0, 3)
            or qualification['api_backend_paths_verified'] != 3
            or qualification['ingress_backend_paths_verified'] != 2
            or qualification['known_route_dns_verified_from_all_guests'] is not True):
        raise ValueError('Latest platform snapshot contradicts pinned health or HA gates')
    snapshot_at = _utc(qualification['snapshot_finished_utc'], 'platform snapshot time')

    compute = source['compute_final_state']
    stopped_at = _utc(compute['observed_utc'], 'compute stop time')
    if (compute['host_state'] != 'stopped' or compute['guests'] != 'all3 clean shutdown'
            or compute['forced_shutdown'] is not False or compute['autostop'] != 'preserved'
            or stopped_at < snapshot_at):
        raise ValueError('Final compute state is not a clean stopped snapshot')

    overall_http = source['qualification_http']
    probe_started = _utc(overall_http['started_utc'], 'broader HTTP start')
    probe_finished = _utc(overall_http['finished_utc'], 'broader HTTP finish')
    if (probe_finished <= probe_started
            or (overall_http['samples'], overall_http['successful_samples'], overall_http['failed_samples'],
                overall_http['missed_schedule_slots']) != (4397, 4363, 34, 20)
            or overall_http['successful_samples'] + overall_http['failed_samples'] != overall_http['samples']
            or overall_http['planned_window_complete'] is not False
            or overall_http['intentional_stop_after_test_completion'] is not True
            or overall_http['availability'] != 'Not graded'):
        raise ValueError('Broader HTTP failures or interrupted 10,800-second plan are missing')

    original = source['GITOPS-01']
    confirmed = _utc(original['confirmed_utc'], 'GITOPS-01 confirmation')
    deadline = _utc(original['original_deadline_utc'], 'GITOPS-01 deadline')
    stable = _utc(original['verified_stable_utc'], 'GITOPS-01 stable verification')
    elapsed = (stable - confirmed).total_seconds()
    if (original['status'] != 'Full original case not established'
            or 'assisted corrections' not in original['topology_segment']
            or original['within_original_1800_second_limit'] is not False
            or not math.isclose((deadline - confirmed).total_seconds(), 1800, abs_tol=0.001)
            or not math.isclose(original['verification_elapsed_seconds'], elapsed, abs_tol=0.001)
            or elapsed <= 1800
            or original['infrastructure_completion_condition'] != {'status': 'Unknown', 'reason': 'TransitionStatusUnknown'}
            or 'No continuous fresh one-node baseline' not in original['missing_scope']):
        raise ValueError('GITOPS-01 contradicts its failed deadline or missing continuous baseline')
    original_http = original['http']
    reasons = original_http['failure_reasons']
    if (original_http['planned_duration_seconds'] != 2400
            or original_http['planned_window_complete'] is not True
            or original_http['sample_coverage'] != 'Incomplete;11missedslotsunknownavailability'
            or original_http['availability'] != 'Not graded'
            or (original_http['samples'], original_http['successful_samples'], original_http['failed_samples'],
                original_http['missed_schedule_slots'], original_http['response_content_mismatches'])
                != (2389, 2357, 32, 11, 0)
            or sum(item['count'] for item in reasons) != original_http['failed_samples']):
        raise ValueError('Original GITOPS-01 HTTP failures or incomplete coverage are missing')

    case02 = source['GITOPS-02']
    if (case02.get('status') != 'Observed' or case02.get('outcome') != 'AutomatedDriftRestored'
            or case02.get('deadline_verdict') != 'Not graded'
            or case02.get('availability_verdict') != 'Not evaluated'
            or case02.get('restoration_elapsed_seconds') != 9.607726
            or not math.isclose((_utc(case02['restored_utc'], 'GITOPS-02 restore')
                                 - _utc(case02['drift_observed_utc'], 'GITOPS-02 drift')).total_seconds(),
                                case02['restoration_elapsed_seconds'], abs_tol=0.001)):
        raise ValueError('GITOPS-02 is not a separately observed automatic restoration')
    case02_http = _validate_case_http_interval(case02['http_case_interval'], 'GITOPS-02', 'Observed', overall_http)

    case03 = source['GITOPS-03']
    if (case03.get('case') != 'GITOPS-03' or case03.get('status') != 'Observed expected HA behavior'
            or case03.get('failures') != [] or case03.get('availability_verdict') != 'Not graded'
            or case03.get('elapsed_seconds') != 295.519995
            or case03.get('patch_started_utc') != '2026-11-11T22:03:40.480005+00:00'
            or (case03.get('redis_ready_replicas'), case03.get('redis_distinct_ready_hosts'),
                case03.get('haproxy_ready_replicas')) != (3, 3, 3)
            or case03.get('required_hostname_anti_affinity_verified') is not True
            or case03.get('service_endpoint_ownership_verified') is not True
            or case03.get('only_ha_enabled_changed') is not True
            or case03.get('pinned_application_synced_healthy_after_change') is not True
            or case03.get('operator_version') != '1.22.3'
            or case03.get('compatibility') != 'Previously approved exploratory OpenShift 5.1 nightly; declaredsupport remainsunestablished'):
        raise ValueError('GITOPS-03 placement or exploratory behavior evidence is incomplete')
    case03_http = _validate_case_http_interval(case03['http_case_interval'], 'GITOPS-03',
                                               'Observed expected HA behavior', overall_http)
    if case03_http['samples'] != 296 or case02_http['samples'] != 10:
        raise ValueError('Per-case HTTP sample counts differ from the validated intervals')

    record_at = _utc(source['recorded_utc'], 'qualification record time')
    if record_at < stopped_at or record_at < probe_finished:
        raise ValueError('Qualification record predates completed evidence or clean parking')
    remaining = source['remaining']
    if remaining != [
            'Execute fulloriginalGITOPS01 on an isolatedfreshSNO fixture with continuousobservations before nodeaddition',
            'Keepcurrentcluster/domains/disks/networkofflineandretained whilefreshfixtureusesdistinctidentity/subnet/paths on same smallerhost',
            'RoutineJirasynchronization pending',
            'Permanentinternalfirewallrules await explicit userauthorization; onlytemporary5400s rules were used']:
        raise ValueError('Fresh-fixture work is missing from the remaining scope')

    return {
        'observed_at': source['recorded_utc'],
        'snapshot_at': qualification['snapshot_finished_utc'],
        'version': qualification['version'],
        'ready_controlplanes': 3,
        'etcd_voters': 3,
        'etcd_healthy_endpoints': 3,
        'topology': 'HighlyAvailable / HighlyAvailable',
        'scope': 'Bounded exploratory fixture on one shared hypervisor; not host-failure HA, stress-capacity qualification, or product support certification.',
        'compute_state_at_snapshot_end': 'stopped',
        'compute_stop_observed_at': compute['observed_utc'],
        'original_case': {
            'status': 'Incomplete · original deadline failed',
            'confirmed_at': original['confirmed_utc'],
            'deadline_at': original['original_deadline_utc'],
            'stable_at': original['verified_stable_utc'],
            'verification_elapsed_seconds': round(elapsed, 3),
            'within_1800_second_limit': False,
            'assisted': True,
            'missing_scope': 'No continuous fresh one-node baseline through original node enrollment; the topology-segment observation does not replace the original case.',
            'http': {
                'samples': original_http['samples'], 'successful_samples': original_http['successful_samples'],
                'failed_samples': original_http['failed_samples'], 'missed_schedule_slots': original_http['missed_schedule_slots'],
                'sample_coverage': 'Incomplete', 'availability': 'Not graded',
            },
        },
        'drift_case': {
            'status': 'Behavior observed', 'outcome': 'Automatic drift restoration observed',
            'restoration_elapsed_seconds': case02['restoration_elapsed_seconds'], 'http': case02_http,
        },
        'ha_case': {
            'status': 'Behavior observed', 'redis_ready_replicas': 3, 'redis_distinct_ready_hosts': 3,
            'required_hostname_anti_affinity': True, 'haproxy_ready_replicas': 3,
            'service_endpoint_ownership': True, 'application_reconciled_healthy': True,
            'operator_version': case03['operator_version'], 'http': case03_http,
        },
        'broader_http': {
            'started_at': overall_http['started_utc'], 'finished_at': overall_http['finished_utc'],
            'requested_duration_seconds': 10800, 'samples': overall_http['samples'],
            'successful_samples': overall_http['successful_samples'], 'failed_samples': overall_http['failed_samples'],
            'missed_schedule_slots': overall_http['missed_schedule_slots'],
            'planned_window_complete': False, 'availability': 'Not graded',
        },
        'case_counts': {'behavior_observations': 2, 'incomplete': 1, 'other_matrix_cases_unrun': 12,
                        'completed_transition_passes': 0, 'matrix_total': 15},
        'goal_complete': False,
        'report_url': 'https://github.com/jerpeter1/operator-transition-harness/blob/codex/operator-baseline-evidence/docs/gitops-qualification-results-20261111.md',
        'source_pr': source['source_pr'],
        'next': 'Continue the separate fresh SNO fixture and complete the full continuous GITOPS-01 sequence; preserve the prior HA and drift/HA behavior evidence as separate dated results.',
    }


def fresh_run_record(project_root):
    """Allowlist the current fresh-install phase without inferring cluster health."""
    path = project_root / 'lab/gitops-fresh-run.json'
    if not path.exists():
        return None
    source = json.loads(path.read_text())
    recorded_at = _utc(source['recorded_utc'], 'fresh-run record time')
    booted_at = _utc(source['initial_guest_booted_utc'], 'fresh initial guest boot time')
    phases = {
        'Fresh single-node installation started': {
            'installation_complete': False,
            'gitops_baseline_qualified': False,
            'added_guests_created': 0,
            'new_initial_guest_running': True,
            'next': 'Verify fresh installation and GitOps baseline, start continuous workload observations, then add control-plane nodes and invoke the pinned topology transition.',
        },
        'Fresh platform qualified; pinned GitOps installation started': {
            'installation_complete': True,
            'gitops_baseline_qualified': False,
            'added_guests_created': 0,
            'new_initial_guest_running': True,
            'next': 'Finish the pinned GitOps installation and qualify the application, start continuous workload observations, then add the control-plane nodes and invoke the pinned topology transition.',
        },
        'Fresh GitOps baseline qualified; continuous observation active': {
            'installation_complete': True,
            'gitops_baseline_qualified': True,
            'added_guests_created': 0,
            'new_initial_guest_running': True,
            'next': 'Record the single-node workload baseline, add the two control-plane nodes under continuous observation, then invoke and evaluate the pinned topology transition.',
        },
        'First added control-plane guest installed; enrollment awaiting certificate verification': {
            'installation_complete': True,
            'gitops_baseline_qualified': True,
            'added_guests_created': 1,
            'new_initial_guest_running': True,
            'next': 'Resolve the certificate-verification decision for the first new control-plane guest, then continue observed node enrollment and the pinned topology transition.',
        },
        'Fresh run parked at certificate-verification gate': {
            'installation_complete': True,
            'gitops_baseline_qualified': True,
            'added_guests_created': 1,
            'new_initial_guest_running': False,
            'next': 'Choose the enrollment verification method, then resume the retained single-node fixture and repeat continuous observations before continuing node enrollment.',
        },
        'Resumed SNO qualified; standard enrollment authorized': {
            'installation_complete': True,
            'gitops_baseline_qualified': True,
            'added_guests_created': 1,
            'new_initial_guest_running': True,
            'next': 'Finish the first 600-sample HTTP baseline while the 7,200-second observation continues; then enroll the first authorized node, verify two-node health, and continue toward the second node and topology transition.',
        },
        'Three control planes enrolled; topology confirmation pending': {
            'installation_complete': True,
            'gitops_baseline_qualified': True,
            'added_guests_created': 2,
            'new_initial_guest_running': True,
            'next': 'Preflight the pinned topology command and its confirmation effect; then invoke it and grade the original 1,800-second convergence deadline while the continuous workload observation continues.',
        },
        'Topology transition in progress': {
            'installation_complete': True,
            'gitops_baseline_qualified': True,
            'added_guests_created': 2,
            'new_initial_guest_running': True,
            'next': 'Monitor topology convergence through the original 1,800-second deadline and capture the supported completion conditions; preserve the interrupted earlier provisioning interval as separate history.',
        },
    }
    expected = phases.get(source.get('phase'))
    if (expected is None or booted_at > recorded_at
            or source.get('retained_cluster_offline') is not True
            or source.get('new_initial_guest_running') is not expected['new_initial_guest_running']
            or type(source.get('added_guests_created')) is not int
            or source.get('added_guests_created') != expected['added_guests_created']
            or source.get('installation_complete') is not expected['installation_complete']
            or source.get('gitops_baseline_qualified') is not expected['gitops_baseline_qualified']
            or source.get('continuous_transition_case_complete') is not False
            or source.get('profile') != 'Original single-node profile retained: 24 GiB, 8 vCPU, 120 GiB thin disk'
            or source.get('next') != expected['next']):
        raise ValueError('Fresh-run phase contradicts retained-cluster or lifecycle gates')
    result = {
        'stage': source['phase'],
        'recorded_at': source['recorded_utc'],
        'initial_guest_booted_at': source['initial_guest_booted_utc'],
        'initial_guest_running': source['new_initial_guest_running'],
        'added_guests_created': source['added_guests_created'],
        'installation_complete': source['installation_complete'],
        'gitops_baseline_qualified': source['gitops_baseline_qualified'],
        'continuous_transition_case_complete': False,
        'next': source['next'],
    }
    if source['phase'] == 'Resumed SNO qualified; standard enrollment authorized':
        authorization_path = project_root / 'lab/private/gitops-resume-20261112/enrollment-authorization.json'
        if not authorization_path.exists():
            raise ValueError('Resumed-run enrollment authorization record is missing')
        authorization = json.loads(authorization_path.read_text())
        authorized_at = _utc(authorization['recorded_utc'], 'enrollment authorization time')
        qualified_at = _utc(source['resumed_sno_qualification_utc'], 'resumed SNO qualification time')
        etcd_at = _utc(source['resumed_etcd_health_utc'], 'resumed etcd health time')
        observation_started = _utc(source['continuous_observation_started_utc'], 'continuous observation start time')
        if (authorized_at > recorded_at or qualified_at > recorded_at or etcd_at < qualified_at
                or observation_started < etcd_at
                or authorization.get('scope') != 'Only two new gobase control-plane nodes'
                or authorization.get('user_answer') != 'Allow standard enrollment for these two nodes'
                or authorization.get('normal_certificate_rotation') != 'unchanged'
                or authorization.get('old_requests') != 'Never approve pre-shutdown requests'
                or authorization.get('original_case') != 'Interrupted earlier observation preserved; no retroactive continuity claim'
                or source.get('resumed_etcd_members') != 1
                or source.get('resumed_etcd_voters') != 1
                or source.get('resumed_etcd_healthy_endpoints') != 1
                or source.get('continuous_observation_seconds') != 7200
                or source.get('first_baseline_samples_required') != 600
                or source.get('first_baseline_complete') is not False
                or source.get('first_added_guest_running') is not False
                or source.get('second_added_guest_created') is not False
                or source.get('new_nodes_registered') != 0
                or source.get('csr_approvals_issued') != 0):
            raise ValueError('Resumed-run qualification or enrollment authorization is inconsistent')
        result.update({
            'enrollment_authorized': True,
            'enrollment_scope': 'Two fresh control-plane nodes',
            'resumed_sno_qualified_at': source['resumed_sno_qualification_utc'],
            'resumed_etcd_health_at': source['resumed_etcd_health_utc'],
            'resumed_etcd_voters': 1,
            'continuous_observation_started_at': source['continuous_observation_started_utc'],
            'continuous_observation_seconds': 7200,
            'first_baseline_samples_required': 600,
            'first_baseline_complete': False,
            'first_added_guest_running': False,
            'second_added_guest_created': False,
            'new_nodes_registered': 0,
            'csr_approvals_issued': 0,
        })
    elif source['phase'] == 'Three control planes enrolled; topology confirmation pending':
        result.update(_three_node_enrollment_record(project_root, source, recorded_at))
    elif source['phase'] == 'Topology transition in progress':
        result.update(_three_node_enrollment_record(project_root, source, recorded_at, topology_in_progress=True))
        result.update(_topology_transition_record(project_root, source, recorded_at))
    return result


def _three_node_enrollment_record(project_root, source, recorded_at, topology_in_progress=False):
    """Validate the three-node checkpoint against its sanitized private receipts."""
    resume_root = project_root / 'lab/private/gitops-resume-20261112'

    def receipt(name):
        path = resume_root / name
        if not path.exists():
            raise ValueError('Three-node enrollment evidence is missing: ' + name)
        return json.loads(path.read_text())

    authorization = receipt('enrollment-authorization.json')
    authorized_at = _utc(authorization['recorded_utc'], 'enrollment authorization time')
    if (authorized_at > recorded_at
            or authorization.get('scope') != 'Only two new gobase control-plane nodes'
            or authorization.get('user_answer') != 'Allow standard enrollment for these two nodes'
            or authorization.get('method') != 'Verified guest identity, current native kubelet request journal, subject and signature; independent guest SPKI pin exception'
            or authorization.get('normal_certificate_rotation') != 'unchanged'
            or authorization.get('old_requests') != 'Never approve pre-shutdown requests'
            or authorization.get('original_case') != 'Interrupted earlier observation preserved; no retroactive continuity claim'):
        raise ValueError('Three-node enrollment scope or authorization is inconsistent')

    platform = receipt('latest-platform-qualification.json')
    etcd = receipt('latest-etcd-health.json')
    ready = receipt('three-node-health-ready.json')
    baseline = receipt('resume-baseline-ready.json')
    consumed = {node: receipt('serving-consumed-' + node + '.json') for node in ('master-1', 'master-2')}
    plan = receipt('prepared-inputs.json').get('plan', {})
    plan_nodes = plan.get('nodes', [])
    expected_hosts = ('master-0', 'master-1', 'master-2')
    by_hostname = {node.get('hostname'): node for node in plan_nodes if isinstance(node, dict)}
    if (len(plan_nodes) != 3 or set(by_hostname) != set(expected_hosts)
            or any(not isinstance(by_hostname[name].get('uuid'), str) or not by_hostname[name]['uuid']
                   for name in expected_hosts)
            or len({by_hostname[name]['uuid'] for name in expected_hosts}) != 3):
        raise ValueError('Three-node enrollment plan is not bound to exactly three planned guests')

    def observed(value, label):
        stamp = value.get('observed_utc')
        if _utc(stamp, label + ' observation time') > recorded_at:
            raise ValueError(label + ' observation is newer than the root record')
        return stamp

    platform_at = observed(platform, 'latest platform')
    etcd_at = observed(etcd, 'latest etcd')
    ready_at = observed(ready, 'three-node readiness')
    baseline_at = observed(baseline, 'first workload baseline')
    serving_at = {node: observed(value, node + ' serving certificate') for node, value in consumed.items()}
    if (platform.get('snapshot_prerequisites_pass') is not True or platform.get('failures') != []
            or platform.get('expected_nodes') != 3
            or etcd.get('status') != 'Passed'
            or (etcd.get('members'), etcd.get('voters'), etcd.get('learners'), etcd.get('healthy_endpoints')) != (3, 3, 0, 3)
            or not isinstance(etcd.get('member_names'), list)
            or len(etcd['member_names']) != 3
            or set(etcd['member_names']) != set(expected_hosts)
            or ready.get('status') != 'Passed' or ready.get('nodes') != 3
            or ready.get('etcd_voters') != 3 or ready.get('no_force_uncordon') is not True
            or baseline.get('fresh600accepted') is not True):
        raise ValueError('Three-node platform, etcd, health, or baseline evidence is incomplete')

    for node, value in consumed.items():
        if (value.get('status') != 'Passed' or value.get('node') != node
                or value.get('tls_chain_hostname_time_verified') is not True
                or not isinstance(value.get('issued_and_live_leaf_sha256'), str)
                or len(value['issued_and_live_leaf_sha256']) != 64):
            raise ValueError(node + ' serving certificate consumption is not verified')

    client_signer = 'kubernetes.io/kube-apiserver-client-kubelet'
    serving_signer = 'kubernetes.io/kubelet-serving'
    for node in ('master-1', 'master-2'):
        reviews = [json.loads(path.read_text()) for path in resume_root.glob('native-csr-review-' + node + '-*.json')]
        approved_client = [review for review in reviews
                           if review.get('mode') == 'approved' and review.get('signer') == client_signer]
        approved_serving = [review for review in reviews
                            if review.get('mode') == 'approved' and review.get('signer') == serving_signer]
        if (len(approved_client) != 1 or len(approved_serving) != 1
                or approved_client[0].get('node') != node
                or approved_serving[0].get('node') != node
                or approved_serving[0].get('name') != consumed[node].get('csr')):
            raise ValueError(node + ' source CSR approvals do not match the authorized node scope')
        sans = approved_serving[0].get('servingSans')
        if (sans != {'dns': [node], 'ip': [by_hostname[node].get('ip')]}
                or not isinstance(by_hostname[node].get('ip'), str)):
            raise ValueError(node + ' serving CSR SANs differ from its approved plan identity')

    if (source.get('registered_ready_controlplanes') != 3
            or source.get('healthy_etcd_voters') != 3
            or source.get('native_client_approvals') != 2
            or source.get('native_serving_approvals') != 2
            or source.get('new_nodes_registered') != 2
            or source.get('topology_confirmed') is not topology_in_progress
            or source.get('topology_cli_invoked') is not topology_in_progress
            or source.get('continuous_transition_case_complete') is not False
            or source.get('first_baseline_complete') is not True
            or source.get('continuous_observation_seconds') != 7200
            or source.get('continuous_observation_complete') is not False
            or source.get('latest_platform_qualification_utc') != platform_at
            or source.get('latest_etcd_health_utc') != etcd_at
            or source.get('three_node_health_ready_utc') != ready_at
            or source.get('first_baseline_ready_utc') != baseline_at
            or source.get('serving_master_1_consumed_utc') != serving_at['master-1']
            or source.get('serving_master_2_consumed_utc') != serving_at['master-2']
            or (topology_in_progress and source.get('topology_transition_in_progress') is not True)):
        raise ValueError('Three-node root summary contradicts verified receipts or pending topology gates')

    observation_started = _utc(source['continuous_observation_started_utc'], 'continuous observation start time')
    if observation_started > recorded_at:
        raise ValueError('Continuous observation start is newer than the root record')
    return {
        'enrollment_authorized': True,
        'enrollment_scope': 'Two fresh control-plane nodes',
        'registered_ready_controlplanes': 3,
        'healthy_etcd_voters': 3,
        'native_client_approvals': 2,
        'native_serving_approvals': 2,
        'new_nodes_registered': 2,
        'topology_confirmation_pending': not topology_in_progress,
        'resumed_sno_qualified_at': platform_at,
        'latest_etcd_health_at': etcd_at,
        'three_node_health_ready_at': ready_at,
        'serving_master_1_consumed_at': serving_at['master-1'],
        'serving_master_2_consumed_at': serving_at['master-2'],
        'continuous_observation_started_at': source['continuous_observation_started_utc'],
        'continuous_observation_seconds': 7200,
        'first_baseline_complete': True,
    }


def _topology_transition_record(project_root, source, recorded_at):
    """Allow an invoked transition only when the exact confirmed command is recorded."""
    path = project_root / 'lab/private/gitops-resume-20261112/topology-confirmation-result.json'
    if not path.exists():
        raise ValueError('Topology confirmation receipt is missing')
    receipt = json.loads(path.read_text())
    events = receipt.get('events', {})
    confirmed_value = receipt.get('confirmed_utc')
    confirmed_at = _utc(confirmed_value, 'topology confirmation time')
    finished_value = receipt.get('command_finished_utc')
    finished_at = _utc(finished_value, 'topology command finish time')
    deadline_value = events.get('convergence_deadline_utc')
    deadline_at = _utc(deadline_value, 'topology convergence deadline')
    expected_deadline = confirmed_at + dt.timedelta(seconds=1800)
    command = receipt.get('command')
    expected_command_suffix = [
        'adm', 'transition', 'topology',
        '--control-plane=HighlyAvailable', '--infrastructure=HighlyAvailable', '--confirm',
    ]
    if (receipt.get('confirmation_exit_code') != 0
            or not isinstance(command, list) or command[-len(expected_command_suffix):] != expected_command_suffix
            or events.get('confirmed_utc') != confirmed_value
            or events.get('interventions') != []
            or receipt.get('interventions_during_topology') != []
            or receipt.get('native_enrollment_operator_approvals') != 4
            or receipt.get('enrollment_method_exception_authorized') is not True
            or receipt.get('normal_certificate_rotation_unchanged') is not True
            or receipt.get('prior_observation_interrupted') is not True
            or receipt.get('full_original_case_verdict') != 'Earlier provisioning observation interrupted; resumed continuous membership transition graded separately'
            or confirmed_at > finished_at or finished_at > recorded_at
            or not math.isclose((deadline_at - confirmed_at).total_seconds(), 1800, abs_tol=0.001)
            or not math.isclose((deadline_at - expected_deadline).total_seconds(), 0, abs_tol=0.001)
            or confirmed_at < _utc(source['latest_platform_qualification_utc'], 'pre-transition platform snapshot')
            or confirmed_at < _utc(source['latest_etcd_health_utc'], 'pre-transition etcd health')):
        raise ValueError('Topology confirmation receipt or original deadline is inconsistent')
    if (source.get('topology_confirmation_exit_code') != 0
            or source.get('topology_confirmed_utc') != confirmed_value
            or source.get('topology_convergence_deadline_utc') != deadline_value
            or source.get('topology_confirmed') is not True
            or source.get('topology_cli_invoked') is not True
            or source.get('topology_transition_in_progress') is not True
            or source.get('continuous_transition_case_complete') is not False):
        raise ValueError('Topology progress summary contradicts its confirmed command receipt')
    return {
        'topology_confirmation_pending': False,
        'topology_transition_in_progress': True,
        'topology_confirmation_exit_code': 0,
        'topology_confirmed_at': confirmed_value,
        'topology_deadline_at': deadline_value,
        'pre_transition_snapshot_at': source['latest_platform_qualification_utc'],
    }


def now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def revision(data):
    payload = {k: v for k, v in data.items() if k not in ('revision', 'mode')}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


def aws(*args):
    result = subprocess.run(['aws', *args, '--profile', 'microshift-dev', '--region', 'us-west-2', '--output', 'json'],
                            capture_output=True, text=True, timeout=20)
    if result.returncode:
        raise RuntimeError('AWS read failed')
    return json.loads(result.stdout)


def refresh_host(base):
    """Refresh host state and, independently, allowlisted attached-volume facts."""
    result = copy.deepcopy(base)
    try:
        stack = aws('cloudformation', 'describe-stacks', '--stack-name', 'geri-operator-lab-small')['Stacks'][0]
        instance = next(x['OutputValue'] for x in stack['Outputs'] if x['OutputKey'] == 'InstanceId')
        host = aws('ec2', 'describe-instances', '--instance-ids', instance)['Reservations'][0]['Instances'][0]
        state = host['State']['Name']
    except (RuntimeError, OSError, subprocess.TimeoutExpired, KeyError, IndexError, ValueError, StopIteration):
        result['host']['error'] = True
        result['revision'] = revision(result)
        return result

    previous_host = result['host']
    updated_host = copy.deepcopy(previous_host)
    updated_host.update({'state': state, 'observed_at': now(),
                         'checks': 'Host stopped; runtime health checks do not apply.' if state == 'stopped'
                         else 'Infrastructure state verified; no cluster-health inference.'})
    updated_host.pop('error', None)
    result['host'] = updated_host
    try:
        root_device = host['RootDeviceName']
        mappings = host['BlockDeviceMappings']
        volume_ids = [row['Ebs']['VolumeId'] for row in mappings if row.get('Ebs', {}).get('VolumeId')]
        root_ids = [row['Ebs']['VolumeId'] for row in mappings
                    if row.get('DeviceName') == root_device and row.get('Ebs', {}).get('VolumeId')]
        if not volume_ids or len(volume_ids) != len(set(volume_ids)) or len(root_ids) != 1:
            raise ValueError('Attached storage mapping is incomplete')
        volumes = aws('ec2', 'describe-volumes', '--volume-ids', *volume_ids)['Volumes']
        by_id = {volume['VolumeId']: volume for volume in volumes}
        if set(by_id) != set(volume_ids) or any(type(by_id[key].get('Size')) is not int
                                                or type(by_id[key].get('Encrypted')) is not bool
                                                for key in volume_ids):
            raise ValueError('Attached volume details are incomplete')
        root = by_id[root_ids[0]]
        additional = [by_id[key] for key in volume_ids if key != root_ids[0]]
        updated_host.update({
            'root_storage_gib': root['Size'],
            'root_storage_encrypted': root['Encrypted'],
            'additional_storage_gib': sum(volume['Size'] for volume in additional),
            'additional_storage_encrypted': all(volume['Encrypted'] for volume in additional),
            'storage_observed_at': now(),
        })
        updated_host.pop('storage_error', None)
    except (RuntimeError, OSError, subprocess.TimeoutExpired, KeyError, IndexError, ValueError, StopIteration):
        updated_host['storage_error'] = True
    result['revision'] = revision(result)
    return result


def current_case_stage_records(run_directory, protocol_context):
    """Read allowlisted case stages without executing code from the private run."""
    run_directory = Path(run_directory)
    stages = {
        'gitops_02_original': {'status': 'Pending', 'stage': 'Original result unavailable'},
        'gitops_02_freshness_v2': {'status': 'Pending', 'stage': 'Versioned reassessment unavailable'},
        'gitops_03': {'status': 'Pending', 'stage': 'Separate HA behavior evidence pending'},
        'gitops_01_terminal': {'status': 'Pending', 'stage': 'Original observation/evaluation pending',
                               'availability_verdict': 'Not graded'},
        'project_baseline_complete': False,
    }
    if (not isinstance(protocol_context, dict)
            or protocol_context.get('run') != run_directory.name
            or protocol_context.get('duration_seconds') != 10800):
        return stages

    def raw(name):
        relative = PurePosixPath(name)
        if relative.is_absolute() or '..' in relative.parts or not relative.parts:
            raise ValueError('unsafe stage evidence path')
        path = run_directory.joinpath(*relative.parts)
        cursor = run_directory
        for part in relative.parts:
            cursor = cursor / part
            metadata = cursor.lstat()
            if stat.S_ISLNK(metadata.st_mode):
                raise ValueError('stage evidence path contains a symlink')
        if not stat.S_ISREG(metadata.st_mode) or stat.S_IMODE(metadata.st_mode) != 0o600:
            raise ValueError('stage evidence must be owner-only')
        return path.read_bytes()

    def private_json(name):
        value = json.loads(raw(name), object_pairs_hook=_json_without_duplicate_keys)
        if not isinstance(value, dict):
            raise ValueError('stage evidence must be an object')
        return value

    def sha(data):
        return hashlib.sha256(data).hexdigest()

    def artifact(bundle, name):
        entry = bundle.get('artifacts', {}).get(name)
        if not isinstance(entry, dict) or set(entry) != {'base64', 'sha256'}:
            raise ValueError('versioned artifact is malformed')
        decoded = base64.b64decode(entry['base64'], validate=True)
        if sha(decoded) != entry['sha256']:
            raise ValueError('versioned artifact hash mismatch')
        value = json.loads(decoded, object_pairs_hook=_json_without_duplicate_keys)
        if not isinstance(value, dict):
            raise ValueError('versioned artifact must be an object')
        return decoded, value

    try:
        original = private_json('gitops-02-result.json')
        if original.get('case') == 'GITOPS-02' and original.get('status') == 'Blocked':
            blockers = original.get('blockers')
            if not isinstance(blockers, list) or not all(isinstance(item, str) for item in blockers):
                raise ValueError('original v1 blockers are malformed')
            stages['gitops_02_original'] = {
                'status': 'Blocked', 'stage': 'Original v1 result remains blocked',
                'blockers': blockers[:4], 'availability_verdict': original.get('availability_verdict'),
                'deadline_verdict': original.get('deadline_verdict'),
            }

        bundle_bytes = raw('gitops-02-freshness-v2-evidence.json')
        bundle = json.loads(bundle_bytes, object_pairs_hook=_json_without_duplicate_keys)
        if not isinstance(bundle, dict) or bundle.get('protocol') != 'gitops-02-causal-freshness-v2':
            raise ValueError('versioned evidence protocol mismatch')
        assessment = json.loads(raw('gitops-02-freshness-v2-result.json'),
                                object_pairs_hook=_json_without_duplicate_keys)
        if not isinstance(assessment, dict):
            raise ValueError('versioned result must be an object')
        workspace = run_directory.parents[2]
        evaluator = workspace / 'repos/transition-readiness/lab/check-gitops-02-freshness.py'
        if evaluator.is_symlink() or not evaluator.is_file():
            raise ValueError('reviewed public evaluator is unavailable')
        evaluator_sha = sha(evaluator.read_bytes())
        original_evidence, _ = artifact(bundle, 'original_evidence')
        original_result, original_result_value = artifact(bundle, 'original_result')
        restoration_capture, _ = artifact(bundle, 'restoration_capture')
        audit_capture, _ = artifact(bundle, 'audit_capture')
        if (assessment.get('case') != 'GITOPS-02'
                or assessment.get('protocol') != 'gitops-02-causal-freshness-v2'
                or assessment.get('status') != 'Observed'
                or assessment.get('outcome') != 'AutomaticRestorationObservedWithAuditCorroboration'
                or assessment.get('blockers') != []
                or assessment.get('evidence_sha256') != sha(bundle_bytes)
                or assessment.get('evaluator_sha256') != evaluator_sha
                or assessment.get('original_evidence_sha256') != sha(original_evidence)
                or assessment.get('original_result_sha256') != sha(original_result)
                or assessment.get('restoration_capture_sha256') != sha(restoration_capture)
                or assessment.get('audit_capture_sha256') != sha(audit_capture)
                or raw('gitops-02-evidence.json') != original_evidence
                or raw('gitops-02-result.json') != original_result
                or original_result_value.get('case') != 'GITOPS-02'
                or original_result_value.get('status') != 'Blocked'
                or assessment.get('original_result_status') != 'Blocked'
                or assessment.get('original_result_blockers') != original_result_value.get('blockers')
                or assessment.get('availability_verdict') != 'Not evaluated'
                or assessment.get('deadline_verdict') != 'Not graded'
                or assessment.get('deadline_pass_claimed') is not False
                or assessment.get('outage_sla_claimed') is not False):
            raise ValueError('versioned assessment hashes or claims do not validate')
        restored_at = _utc(assessment['restored_utc'], 'versioned restoration time')
        if restored_at > dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=60):
            raise ValueError('versioned restoration time is in the future')
        stages['gitops_02_freshness_v2'] = {
            'status': 'Observed',
            'stage': 'Separate causal-freshness reassessment observed; original v1 remains blocked',
            'protocol': assessment['protocol'], 'restored_at': restored_at.isoformat(),
            'restoration_timing_basis': assessment.get('restoration_timing_basis'),
            'restoration_observed_upper_bound_seconds': assessment.get('restoration_observed_upper_bound_seconds'),
            'availability_verdict': 'Not evaluated', 'deadline_verdict': 'Not graded',
            'outage_sla_claimed': False, 'evidence_sha256': assessment['evidence_sha256'],
            'evaluator_sha256': assessment['evaluator_sha256'],
            'original_evidence_sha256': assessment['original_evidence_sha256'],
            'original_result_sha256': assessment['original_result_sha256'],
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError, json.JSONDecodeError):
        pass

    try:
        patch = private_json('gitops-03-patch.json')
        evidence = private_json('gitops-03-evidence.json')
        ha_result = json.loads(raw('gitops-03-result.json'), object_pairs_hook=_json_without_duplicate_keys)
        if not isinstance(ha_result, dict):
            raise ValueError('HA result must be an object')
        started = _utc(patch['patch_started_utc'], 'HA patch start')
        finished = _utc(patch['patch_finished_utc'], 'HA patch finish')
        captured = _utc(evidence['capture_finished_utc'], 'HA evidence capture finish')
        elapsed = (captured - started).total_seconds()
        if (patch.get('case') != 'GITOPS-03' or evidence.get('patch_exit_code') != 0
                or patch.get('patch_exit_code') != 0 or patch.get('interventions') != []
                or evidence.get('interventions') != [] or finished < started or captured < finished
                or evidence.get('patch_started_utc') != patch.get('patch_started_utc')
                or evidence.get('patch_finished_utc') != patch.get('patch_finished_utc')
                or ha_result.get('case') != 'GITOPS-03'
                or ha_result.get('status') != 'Observed expected HA behavior'
                or ha_result.get('failures') != []
                or ha_result.get('availability_verdict') != 'Not graded'
                or type(ha_result.get('elapsed_seconds')) not in (int, float)
                or abs(ha_result['elapsed_seconds'] - elapsed) > 0.001):
            raise ValueError('HA result does not match patch and capture receipts')
        stages['gitops_03'] = {
            'status': 'Observed', 'stage': 'Separate HA behavior observed',
            'patch_started_at': patch['patch_started_utc'], 'observed_at': evidence['capture_finished_utc'],
            'elapsed_seconds': elapsed, 'availability_verdict': 'Not graded',
            'scope': 'Separate HA behavior; does not establish the GITOPS-01 full-case result.',
        }
        try:
            http_result = private_json('gitops-03-http-result.json')
            interval = http_result.get('case_interval', {})
            sampling = http_result.get('sampling', {})
            requests = http_result.get('case_requests', {})
            if (http_result.get('case') == 'GITOPS-03'
                    and http_result.get('case_evidence_status') == ha_result.get('status')
                    and interval.get('start_utc') == patch.get('patch_started_utc')
                    and _utc(interval['end_utc'], 'HA HTTP case interval end') <= captured
                    and sampling.get('expected_slots_in_case_interval') == sampling.get('requests_starting_in_case_interval')
                    and sampling.get('missing_scheduled_slots') == 0
                    and requests.get('failed_requests') == 0
                    and requests.get('content_mismatches') == 0
                    and http_result.get('availability_verdict') == 'Not graded'):
                stages['gitops_03']['http_sampling'] = {
                    'coverage': http_result.get('coverage'),
                    'requests': sampling.get('requests_starting_in_case_interval'),
                    'failed_requests': requests.get('failed_requests'),
                    'missing_slots': sampling.get('missing_scheduled_slots'),
                    'observation_complete': http_result.get('probe_span', {}).get('observation_complete'),
                    'availability_verdict': 'Not graded',
                }
        except (OSError, ValueError, KeyError, TypeError, AttributeError, json.JSONDecodeError):
            pass
    except (OSError, ValueError, KeyError, TypeError, AttributeError, json.JSONDecodeError):
        pass

    try:
        terminal = json.loads(raw('gitops-01-result.json'), object_pairs_hook=_json_without_duplicate_keys)
        if (not isinstance(terminal, dict) or terminal.get('case') != 'GITOPS-01'
                or terminal.get('run') != protocol_context['run']
                or terminal.get('availability_verdict') != 'Not graded'
                or terminal.get('outage_sla_claimed') is True
                or terminal.get('status') not in ('Passed', 'Incomplete')):
            raise ValueError('terminal result claims are invalid')
        if terminal['status'] == 'Passed':
            completion = private_json('http-natural-completion.json')
            raw_bytes = raw('http-continuous.jsonl')
            summary = completion.get('summary')
            end = _utc(summary['finished_utc'], 'natural HTTP finish')
            rows = [json.loads(line, object_pairs_hook=_json_without_duplicate_keys)
                    for line in raw_bytes.splitlines()]
            header = rows[0]
            raw_summary = rows[-1]
            samples = [row for row in rows if row.get('type') == 'sample']
            natural_end = (_utc(header['started_utc'], 'natural HTTP start')
                           + dt.timedelta(seconds=10800))
            success_evidence = terminal.get('evidence')
            success_http = success_evidence.get('http') if isinstance(success_evidence, dict) else None
            success_convergence = success_evidence.get('convergence') if isinstance(success_evidence, dict) else None
            if (summary.get('observation_complete') is not True or summary.get('interrupted') is not False
                    or summary.get('considered_slots') != 10800 or end < natural_end
                    or summary.get('type') != 'summary' or summary.get('model') != 'fixed-cadence-bounded'
                    or header.get('type') != 'start' or header.get('model') != 'fixed-cadence-bounded'
                    or header.get('duration_seconds') != 10800 or raw_summary != summary
                    or len(samples) != 10800
                    or any(type(row.get('scheduled_slot')) is not int for row in samples)
                    or [row['scheduled_slot'] for row in samples] != list(range(10800))
                    or completion.get('sha256') != sha(raw_bytes)
                    or terminal.get('failures') != []
                    or not isinstance(success_http, dict)
                    or success_http.get('coverage') != 'Complete sampled window'
                    or success_http.get('issues') != []
                    or success_http.get('content_mismatches') != 0
                    or not isinstance(success_convergence, dict)
                    or success_convergence.get('converged') is not True):
                raise ValueError('terminal success is not bound to the original complete HTTP window')
        stages['gitops_01_terminal'] = {
            'status': terminal['status'], 'stage': 'Original GITOPS-01 terminal result recorded',
            'observed_at': terminal.get('evaluated_utc'), 'availability_verdict': 'Not graded',
            'http_samples': (terminal.get('evidence', {}).get('http', {}).get('samples')
                             if isinstance(terminal.get('evidence'), dict) else None),
            'http_issues': (terminal.get('evidence', {}).get('http', {}).get('issues')
                            if isinstance(terminal.get('evidence'), dict) else None),
            'outage_sla_claimed': False,
            'scope': 'Original full-window result only; does not complete the 15-case project matrix.',
        }
    except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError, json.JSONDecodeError):
        pass
    return stages


def active_attempt_record(run_directory, *, now_at=None):
    """Allowlist current fresh-SNO progress without copying installer logs or results."""
    run_directory = Path(run_directory)
    now_at = now_at or dt.datetime.now(dt.timezone.utc)
    record = {
        'run': run_directory.name,
        'stage': 'Unknown · verification needed',
        'observed_at': None,
        'deadline_at': None,
        'added_node_provisioning_not_started': None,
        'scope': 'Current attempt stage only; no full-case qualification claim.',
    }
    try:
        declaration_path = run_directory / 'run-protocol.json'
        source_manifest_path = run_directory / 'generated-source-manifest.json'
        declared_source = (declaration_path.exists() or declaration_path.is_symlink()
                           or source_manifest_path.exists() or source_manifest_path.is_symlink())
        protocol_context = None
        terminal_passed = False
        if run_directory.name == _LEGACY_RUN and not declared_source:
            # Preserve the original unmanifested run's existing receipt contract.
            pass
        else:
            protocol_context = _validated_source_protocol(run_directory)
            case_stages = current_case_stage_records(run_directory, protocol_context)
            record['case_stages'] = case_stages
            terminal_passed = (
                case_stages['gitops_01_terminal']['status'] == 'Passed'
                and case_stages['gitops_02_freshness_v2']['status'] == 'Observed'
                and case_stages['gitops_02_original']['status'] == 'Blocked'
                and case_stages['gitops_03']['status'] == 'Observed'
            )
            if terminal_passed:
                record['activity'] = 'Historical terminal run; not active work'
                record.update({
                    'stage': ('Recorded GitOps qualification: GITOPS-01 passed; GITOPS-02 v2 and '
                              'GITOPS-03 observed; 12 other matrix cases remain unrun'),
                    'observed_at': case_stages['gitops_01_terminal']['observed_at'],
                    'added_node_provisioning_not_started': False,
                })
                record['scope'] = (
                    'Recorded GitOps qualification: GITOPS-01 Passed; separate GITOPS-02 v2 and GITOPS-03 '
                    'behavior observed; original GITOPS-02 v1 remains Blocked. 12 other matrix cases remain '
                    'unrun; overall project baseline remains incomplete.'
                )
            else:
                record['scope'] = (
                    'Current attempt stage only; no full-case qualification claim. '
                    'GITOPS-02 original v1: ' + case_stages['gitops_02_original']['status'] +
                    '; separate v2: ' + case_stages['gitops_02_freshness_v2']['status'] +
                    '. GITOPS-03: ' + case_stages['gitops_03']['status'] +
                    '. GITOPS-01: ' + case_stages['gitops_01_terminal']['status'] +
                    ', availability ' + case_stages['gitops_01_terminal'].get('availability_verdict', 'Not graded') +
                    '. Overall project baseline remains incomplete.'
                )
        prepared = (_read_private_json(run_directory / 'prepared-inputs.json')
                    if protocol_context else
                    json.loads((run_directory / 'prepared-inputs.json').read_text()))
        plan = prepared['plan']
        expected_run = protocol_context['run'] if protocol_context else _LEGACY_RUN
        if (prepared.get('prepared') is not True or plan.get('run') != expected_run
                or plan.get('fixture_model') != 'Fresh OS installations on exact retained virtual hardware'
                or prepared.get('guest_definitions_changed') is not False
                or prepared.get('addition_resources_created') is not False):
            return record
        if (protocol_context and plan.get('observation_protocol_sha256')
                != protocol_context['protocol_sha256']):
            return record
        boot = (_read_private_json(run_directory / 'boot-sno.json')
                if protocol_context else json.loads((run_directory / 'boot-sno.json').read_text()))
        if any(boot.get(key) is not True for key in (
                'new_sno_running', 'domain_uuid_bound', 'fresh_os_on_retained_hardware',
                'added_guest_definitions_unchanged', 'old_disks_untouched')):
            return record
        window = (_read_private_json(run_directory / 'window.json')
                  if protocol_context else json.loads((run_directory / 'window.json').read_text()))
        deadline = _utc(window['deadline_utc'], 'fresh SNO deadline')
        started = _utc(window['started_utc'], 'fresh SNO window start')
        if deadline <= started:
            return record
        record['deadline_at'] = window['deadline_utc']

        def receipt(name):
            if protocol_context:
                return _read_private_json(run_directory / name)
            value = json.loads((run_directory / name).read_text())
            if not isinstance(value, dict):
                raise ValueError(name + ' must contain an object')
            return value

        def exact_healthy_600(value):
            return (value.get('accepted') is True and value.get('complete') is True
                    and all(type(value.get(key)) is int and value[key] == expected
                            for key, expected in (
                                ('window_seconds', 600), ('expected_slots', 600),
                                ('recorded_samples', 600), ('failed_samples', 0),
                                ('missing_slots', 0), ('duplicate_slots', 0))))

        def phase_time(value, label):
            stamp = _utc(value, label)
            if stamp > now_at:
                raise ValueError(label + ' is in the future')
            return stamp

        def phase_receipt(name):
            path = run_directory / name
            if not path.exists():
                if protocol_context and path.is_symlink():
                    raise ValueError(name + ' is not a regular receipt')
                return None
            if path.is_symlink() or not path.is_file():
                raise ValueError(name + ' is not a regular receipt')
            return receipt(name)

        def bound_http_process():
            nonlocal http_provenance
            start_receipt = phase_receipt('http-start-receipt.json')
            if start_receipt is None:
                return None
            if protocol_context and protocol_context['run'] != _LEGACY_RUN:
                try:
                    proof, provenance, started_at = _http_start_evidence(run_directory, protocol_context)
                except (OSError, ValueError, KeyError, TypeError, AttributeError, json.JSONDecodeError):
                    return None
                http_provenance = provenance
                return proof
            if type(start_receipt.get('exit')) is not int or start_receipt['exit'] != 0:
                return None
            processes = []
            for line in start_receipt.get('stdout', '').splitlines():
                try:
                    value = json.loads(line)
                except (TypeError, ValueError):
                    continue
                if isinstance(value, dict) and isinstance(value.get('http_process'), dict):
                    processes.append(value['http_process'])
            if len(processes) != 1:
                return None
            proof = processes[0]
            expected_duration = protocol_context['duration_seconds'] if protocol_context else 7200
            if (type(proof.get('duration_seconds')) is not int
                    or proof['duration_seconds'] != expected_duration
                    or proof.get('model') != 'fixed-cadence-bounded'):
                return None
            if (protocol_context
                    and (proof.get('observation_protocol_sha256') != protocol_context['protocol_sha256']
                         or type(proof.get('max_in_flight')) is not int
                         or proof['max_in_flight'] != 6)):
                return None
            return proof

        http_provenance = None

        def valid_observation_budget(budget, marker, proof):
            if not isinstance(budget, dict) or not isinstance(marker.get('gates'), dict):
                return False
            baseline_gate = marker['gates'].get('baseline')
            window_gate = marker['gates'].get('window')
            if not isinstance(baseline_gate, dict) or not isinstance(window_gate, dict):
                return False
            try:
                started_at = _utc(proof['started_utc'], 'HTTP start')
                baseline_at = _utc(baseline_gate['window_started_utc'], 'baseline start')
                parking_at = _utc(window_gate['parking_start_utc'], 'parking start')
                checked_at = _utc(marker['first_mutation_utc'], 'first mutation')
            except (KeyError, TypeError, ValueError):
                return False
            if started_at != baseline_at:
                return False
            duration = protocol_context['duration_seconds']
            end_at = started_at + dt.timedelta(seconds=duration)
            cutoff = end_at - dt.timedelta(seconds=3600 + 120)
            reserve_end = end_at + dt.timedelta(seconds=1200)
            expected = {
                'basis': 'original-declared-http-header',
                'original_http_started_utc': started_at.isoformat(),
                'observation_end_utc': end_at.isoformat(),
                'post_reserve_end_utc': reserve_end.isoformat(),
                'parking_start_utc': parking_at.isoformat(),
                'first_node_health_cutoff_utc': cutoff.isoformat(),
                'checked_utc': checked_at.isoformat(),
                'legacy_duration_from_mutation_gate_would_refuse':
                    (parking_at - checked_at).total_seconds() <= duration,
            }
            return budget == expected

        # Once present, the first-mutation marker is authoritative. A malformed
        # marker must not fall back to an earlier phase or imply no additions.
        marker_path = run_directory / 'first-mutation.json'
        if marker_path.exists() or marker_path.is_symlink():
            if marker_path.is_symlink() or not marker_path.is_file():
                return record
            marker = receipt('first-mutation.json')
            baseline = marker.get('gates', {}).get('baseline') if isinstance(marker.get('gates'), dict) else None
            if (marker.get('run') != plan.get('run') or marker.get('prior_observation_interrupted') is not False
                    or not isinstance(baseline, dict) or not exact_healthy_600(baseline)):
                return record
            if protocol_context:
                process_proof = bound_http_process()
                if (marker.get('observation_protocol_sha256') != protocol_context['protocol_sha256']
                        or process_proof is None):
                    return record
                gates = marker.get('gates')
                if not isinstance(gates, dict):
                    return record
                evidence_binding = gates.get('http_start_evidence')
                budget = gates.get('observation_budget')
                if http_provenance and http_provenance['mode'] == 'verified-existing-worker':
                    if evidence_binding != http_provenance or not valid_observation_budget(
                            budget, marker, process_proof):
                        return record
                elif evidence_binding is not None and evidence_binding != http_provenance:
                    return record
                if budget is not None and not valid_observation_budget(budget, marker, process_proof):
                    return record
                if http_provenance:
                    record['http_start_mode'] = http_provenance['mode']
                    record['http_observation_started_at'] = process_proof.get('started_utc')
                    if budget is not None:
                        record['observation_budget_basis'] = budget.get('basis')
            mutated = phase_time(marker.get('first_mutation_utc'), 'first mutation time')
            baseline_at = phase_time(baseline.get('observed_utc'), 'accepted baseline time')
            if baseline_at > mutated:
                return record
            if not terminal_passed:
                record.update({
                    'stage': 'Node-addition phase started; qualification pending',
                    'observed_at': mutated.isoformat(),
                    'added_node_provisioning_not_started': False,
                })

            def phase_stamp(value, label):
                stamp = phase_time(value, label)
                if stamp < mutated:
                    raise ValueError(label + ' predates the first mutation')
                return stamp

            def try_phase(builder):
                try:
                    return builder()
                except (OSError, ValueError, KeyError, TypeError, AttributeError):
                    return None

            def attempt_incomplete():
                outcome_path = run_directory / 'attempt-outcome.json'
                if not outcome_path.exists():
                    return None
                if outcome_path.is_symlink() or not outcome_path.is_file():
                    return None
                outcome = receipt('attempt-outcome.json')
                if (outcome.get('run') != plan.get('run')
                        or outcome.get('first_mutation_utc') != marker.get('first_mutation_utc')
                        or outcome.get('status') != 'Incomplete'
                        or outcome.get('stage') != 'Before topology confirmation'
                        or outcome.get('third_node_boot_attempted') is not False
                        or outcome.get('topology_confirmation_invoked') is not False
                        or outcome.get('no_case_clock_reset') is not True
                        or outcome.get('topology_repairs_applied') is not False
                        or type(outcome.get('http_observation_complete')) is not bool
                        or outcome.get('state_receipt') != 'pre-topology-cutoff-state.json'):
                    return None

                outcome_at = phase_stamp(outcome.get('observed_utc'), 'attempt outcome time')
                state_path = run_directory / 'pre-topology-cutoff-state.json'
                if (state_path.is_symlink() or not state_path.is_file()
                        or (run_directory / 'boot-added-master-2.json').exists()
                        or (run_directory / 'boot-added-master-2.json').is_symlink()
                        or (run_directory / 'topology-confirmation-result.json').exists()
                        or (run_directory / 'topology-confirmation-result.json').is_symlink()):
                    return None
                state = receipt('pre-topology-cutoff-state.json')
                state_at = phase_stamp(state.get('observed_utc'), 'pre-topology cutoff state time')
                paths = state.get('new_node2_paths_exist')
                if (state_at > outcome_at
                        or state.get('node2_state') != 'shut off'
                        or state.get('retained_node2_xml_unchanged') is not True
                        or not isinstance(paths, dict)
                        or set(paths) != {'disk_path', 'nvram_path', 'media_path', 'serial_log'}
                        or any(paths.get(key) is not False for key in (
                            'disk_path', 'nvram_path', 'media_path', 'serial_log'))
                        or state.get('node2_boot_intent_absent') is not True
                        or state.get('topology_confirmation_absent') is not True):
                    return None
                if outcome['http_observation_complete'] is False:
                    if outcome.get('http_completion_receipt') is not None:
                        return None
                    return outcome_at, False

                def original_http_end():
                    expected_duration = protocol_context['duration_seconds'] if protocol_context else 7200
                    if protocol_context:
                        proof = bound_http_process()
                        if proof is None:
                            raise ValueError('declared HTTP process proof is invalid')
                    else:
                        # Keep the historical run's start-proof contract unchanged.
                        start_receipt = phase_receipt('http-start-receipt.json')
                        if start_receipt is None or start_receipt.get('exit') != 0:
                            raise ValueError('original HTTP start receipt missing')
                        processes = []
                        for line in start_receipt.get('stdout', '').splitlines():
                            try:
                                value = json.loads(line)
                            except (TypeError, ValueError):
                                continue
                            if isinstance(value, dict) and isinstance(value.get('http_process'), dict):
                                processes.append(value['http_process'])
                        if len(processes) != 1:
                            raise ValueError('original HTTP process binding is ambiguous')
                        proof = processes[0]
                        if (type(proof.get('duration_seconds')) is not int
                                or proof['duration_seconds'] != expected_duration
                                or proof.get('model') != 'fixed-cadence-bounded'):
                            raise ValueError('original HTTP plan does not match')
                    return (_utc(proof.get('started_utc'), 'original HTTP start')
                            + dt.timedelta(seconds=expected_duration), proof)

                try:
                    expected_http_end, process_proof = original_http_end()
                except (OSError, ValueError, KeyError, TypeError, AttributeError):
                    return None
                try:
                    outcome_http_end = _utc(outcome.get('original_http_end_utc'), 'original HTTP end')
                except (ValueError, TypeError, AttributeError):
                    return None
                if outcome_http_end != expected_http_end or outcome.get('http_completion_receipt') != 'http-natural-completion.json':
                    return None
                completion_path = run_directory / 'http-natural-completion.json'
                raw_path = run_directory / 'http-continuous.jsonl'
                if (completion_path.is_symlink() or not completion_path.is_file()
                        or raw_path.is_symlink() or not raw_path.is_file()):
                    return None
                completion = receipt('http-natural-completion.json')
                summary = completion.get('summary')
                if (not isinstance(summary, dict)
                        or summary.get('type') != 'summary'
                        or summary.get('model') != 'fixed-cadence-bounded'
                        or summary.get('observation_complete') is not True
                        or summary.get('interrupted') is not False
                        or type(summary.get('considered_slots')) is not int
                        or summary['considered_slots'] != (protocol_context['duration_seconds']
                                                           if protocol_context else 7200)):
                    return None
                try:
                    summary_finished = phase_time(summary.get('finished_utc'), 'original HTTP finish')
                    completion_at = phase_time(completion.get('observed_utc'), 'HTTP completion receipt time')
                except (ValueError, TypeError, AttributeError):
                    return None
                if (summary_finished < expected_http_end or completion_at < summary_finished
                        or completion_at > outcome_at):
                    return None
                raw = raw_path.read_bytes()
                if hashlib.sha256(raw).hexdigest() != completion.get('sha256'):
                    return None
                try:
                    raw_summary = json.loads(raw.splitlines()[-1])
                except (ValueError, IndexError):
                    return None
                if raw_summary != summary:
                    return None
                if protocol_context:
                    try:
                        rows = [json.loads(line) for line in raw.splitlines()]
                        header = rows[0]
                        header_started = _utc(header.get('started_utc'), 'HTTP header start')
                    except (ValueError, IndexError, TypeError, AttributeError):
                        return None
                    samples = [row for row in rows if row.get('type') == 'sample']
                    expected_duration = protocol_context['duration_seconds']
                    if (header.get('type') != 'start'
                            or header.get('model') != 'fixed-cadence-bounded'
                            or type(header.get('duration_seconds')) is not int
                            or header['duration_seconds'] != expected_duration
                            or type(header.get('interval_seconds')) not in (int, float)
                            or header['interval_seconds'] != 1
                            or type(header.get('timeout_seconds')) not in (int, float)
                            or header['timeout_seconds'] != 5
                            or type(header.get('max_in_flight')) is not int
                            or header['max_in_flight'] != 6
                            or header_started != _utc(process_proof.get('started_utc'), 'HTTP process start')
                            or header.get('url') != process_proof.get('url')
                            or header.get('expected_body_sha256') != process_proof.get('expected_sha256')
                            or len(samples) != expected_duration
                            or any(type(row.get('scheduled_slot')) is not int for row in samples)
                            or [row['scheduled_slot'] for row in samples] != list(range(expected_duration))):
                        return None
                return outcome_at, True

            incomplete = try_phase(attempt_incomplete)
            if incomplete is not None:
                stamp, observation_complete = incomplete
                if not terminal_passed:
                    record.update({
                        'stage': ('Attempt incomplete before topology confirmation; original observation complete'
                                  if observation_complete else
                                  'Attempt incomplete before topology confirmation; observation pending'),
                        'observed_at': stamp.isoformat(),
                    })
                return record

            def topology_verified():
                verified = phase_receipt('topology-completion-verified.json')
                confirmed = phase_receipt('topology-confirmation-result.json')
                if verified is None or confirmed is None:
                    return None
                if (verified.get('status') != 'Observed within original convergence deadline'
                        or verified.get('within_original_1800_second_limit') is not True
                        or verified.get('interventions_during_topology') != []
                        or verified.get('first_mutation_utc') != marker.get('first_mutation_utc')
                        or type(confirmed.get('confirmation_exit_code')) is not int
                        or confirmed.get('confirmation_exit_code') != 0
                        or confirmed.get('first_mutation_utc') != marker.get('first_mutation_utc')
                        or confirmed.get('interventions_during_topology') != []):
                    return None
                confirmed_at = phase_stamp(confirmed.get('confirmed_utc'), 'topology confirmation time')
                verified_confirmed_at = phase_stamp(verified.get('confirmed_utc'), 'verified confirmation time')
                converged_at = phase_stamp(verified.get('converged_utc'), 'topology convergence time')
                verified_at = phase_stamp(verified.get('verified_utc'), 'topology verification time')
                if (verified_confirmed_at != confirmed_at or converged_at < confirmed_at
                        or verified_at < converged_at):
                    return None
                return verified_at

            stamp = try_phase(topology_verified)
            if stamp is not None:
                if terminal_passed:
                    record.update({'observed_at': case_stages['gitops_01_terminal']['observed_at']})
                else:
                    record.update({'stage': 'Topology converged; full observation pending',
                                   'observed_at': stamp.isoformat()})
                return record

            def topology_confirmed():
                confirmed = phase_receipt('topology-confirmation-result.json')
                if (confirmed is None or type(confirmed.get('confirmation_exit_code')) is not int
                        or confirmed['confirmation_exit_code'] != 0
                        or confirmed.get('first_mutation_utc') != marker.get('first_mutation_utc')
                        or confirmed.get('interventions_during_topology') != []):
                    return None
                confirmed_at = phase_stamp(confirmed.get('confirmed_utc'), 'topology confirmation time')
                finished_at = phase_stamp(confirmed.get('command_finished_utc'), 'topology command finish time')
                if finished_at < confirmed_at:
                    return None
                return max(confirmed_at, finished_at)

            stamp = try_phase(topology_confirmed)
            if stamp is not None:
                if not terminal_passed:
                    record.update({'stage': 'Topology transition confirmed; convergence pending',
                                   'observed_at': stamp.isoformat()})
                return record

            def enrolled_node(index):
                node = 'master-' + str(index)
                enrollment = phase_receipt('native-enrollment-ready-' + node + '.json')
                serving = phase_receipt('serving-consumed-' + node + '.json')
                if (enrollment is None or serving is None
                        or enrollment.get('status') != 'Passed'
                        or enrollment.get('node') != node
                        or enrollment.get('normal_rotation_unchanged') is not True
                        or serving.get('status') != 'Passed' or serving.get('node') != node
                        or serving.get('tls_chain_hostname_time_verified') is not True):
                    return None
                return [phase_stamp(enrollment.get('observed_utc'), node + ' enrollment time'),
                        phase_stamp(serving.get('observed_utc'), node + ' serving time')]

            def healthy_topology(count):
                label = 'three-node' if count == 3 else 'two-node'
                ready = phase_receipt(label + '-health-ready.json')
                platform = phase_receipt('latest-platform-qualification.json')
                etcd = phase_receipt('latest-etcd-health.json')
                if (ready is None or platform is None or etcd is None
                        or ready.get('status') != 'Passed'
                        or type(ready.get('nodes')) is not int or ready['nodes'] != count
                        or type(ready.get('etcd_voters')) is not int or ready['etcd_voters'] != count
                        or ready.get('no_force_uncordon') is not True
                        or platform.get('snapshot_prerequisites_pass') is not True
                        or platform.get('failures') != []
                        or type(platform.get('expected_nodes')) is not int
                        or platform['expected_nodes'] != count
                        or etcd.get('status') != 'Passed'
                        or any(type(etcd.get(key)) is not int or etcd[key] != expected
                               for key, expected in (('members', count), ('voters', count),
                                                     ('learners', 0), ('healthy_endpoints', count)))):
                    return None
                names = etcd.get('member_names')
                expected_names = {'master-' + str(index) for index in range(count)}
                if (not isinstance(names, list) or len(names) != count
                        or any(not isinstance(name, str) for name in names)
                        or set(names) != expected_names):
                    return None
                stamps = [phase_stamp(ready.get('observed_utc'), label + ' readiness time'),
                          phase_stamp(platform.get('observed_utc'), label + ' platform time'),
                          phase_stamp(etcd.get('observed_utc'), label + ' etcd time')]
                return stamps

            def three_node_qualified():
                health = healthy_topology(3)
                if health is None:
                    return None
                node1 = enrolled_node(1)
                node2 = enrolled_node(2)
                if node1 is None or node2 is None:
                    return None
                return max(health + node1 + node2)

            stamp = try_phase(three_node_qualified)
            if stamp is not None:
                if not terminal_passed:
                    record.update({'stage': 'Three control planes qualified; topology pending',
                                   'observed_at': stamp.isoformat()})
                return record

            def two_node_qualified():
                health = healthy_topology(2)
                node1 = enrolled_node(1)
                if health is None or node1 is None:
                    return None
                return max(health + node1)

            stamp = try_phase(two_node_qualified)
            if stamp is not None:
                if not terminal_passed:
                    record.update({'stage': 'Two control planes qualified; third node pending',
                                   'observed_at': stamp.isoformat()})
                return record

            def first_node_enrolled():
                stamps = enrolled_node(1)
                return max(stamps) if stamps is not None else None

            stamp = try_phase(first_node_enrolled)
            if stamp is not None:
                if not terminal_passed:
                    record.update({'stage': 'First added node certificates verified; platform checks pending',
                                   'observed_at': stamp.isoformat()})
            return record

        # The first workload baseline is a separate phase and requires both
        # the accepted sample receipt and current pinned, non-HA fixture proof.
        baseline_path = run_directory / 'baseline-http-first600.json'
        if baseline_path.exists():
            baseline = receipt('baseline-http-first600.json')
            fixture = receipt('current-fixture-ready.json')
            if (exact_healthy_600(baseline) and fixture.get('ready') is True
                    and fixture.get('ha_enabled') is False
                    and fixture.get('application_revision') == '96585cb6460c3f85142197a808fe51c577525e97'
                    and fixture.get('expected_body_sha256') == 'caca1e3d4ec63e9e388b25784ad9af21e7ce341bbb0054b86f8b7cb3daf1d34c'):
                baseline_at = phase_time(baseline.get('observed_utc'), 'first baseline time')
                fixture_at = phase_time(fixture.get('observed_utc'), 'fixture qualification time')
                record.update({
                    'stage': 'First baseline accepted; additions pending',
                    'observed_at': max(baseline_at, fixture_at).isoformat(),
                    'added_node_provisioning_not_started': True,
                })
                return record

        # Prefer the latest timestamp among the actual SNO and single-node
        # qualification receipts; never stamp this phase with collection time.
        sno_path = run_directory / 'fresh-sno-ready.json'
        if sno_path.exists():
            sno = receipt('fresh-sno-ready.json')
            platform = receipt('latest-platform-qualification.json')
            etcd = receipt('latest-etcd-health.json')
            if (sno.get('status') == 'Passed' and type(sno.get('nodes')) is int and sno['nodes'] == 1
                    and type(sno.get('etcd_voters')) is int and sno['etcd_voters'] == 1
                    and platform.get('snapshot_prerequisites_pass') is True
                    and platform.get('failures') == []
                    and type(platform.get('expected_nodes')) is int and platform['expected_nodes'] == 1
                    and etcd.get('status') == 'Passed'
                    and all(type(etcd.get(key)) is int and etcd[key] == expected for key, expected in (
                        ('members', 1), ('voters', 1), ('learners', 0), ('healthy_endpoints', 1)))):
                stamps = [phase_time(sno.get('observed_utc'), 'fresh SNO qualification time'),
                          phase_time(platform.get('observed_utc'), 'single-node platform time'),
                          phase_time(etcd.get('observed_utc'), 'single-voter etcd time')]
                record.update({
                    'stage': 'Fresh SNO qualified; GitOps baseline pending',
                    'observed_at': max(stamps).isoformat(),
                    'added_node_provisioning_not_started': True,
                })
                return record

        latest = json.loads((run_directory / 'latest-install.json').read_text())
        observed = _utc(latest['observed_utc'], 'fresh SNO installer observation')
        record['observed_at'] = latest['observed_utc']
        age = (now_at - observed).total_seconds()
        if latest.get('same_process') is not True or latest.get('domain_state') != 'running':
            return record
        result = latest.get('result')
        if isinstance(result, dict):
            if type(result.get('exit')) is int and result['exit'] == 0:
                finished = _utc(result['finished_utc'], 'fresh SNO installer completion')
                if finished > observed + dt.timedelta(seconds=60) or finished > now_at + dt.timedelta(seconds=60):
                    return record
                record['stage'] = 'SNO installed; qualification pending'
                record['observed_at'] = result['finished_utc']
                record['added_node_provisioning_not_started'] = True
            return record
        process_state = latest.get('process_state')
        if (-60 <= age < 180 and 'result' not in latest
                and isinstance(process_state, str) and len(process_state) == 1 and process_state != 'Z'):
            record['stage'] = 'Fresh SNO installing'
            record['added_node_provisioning_not_started'] = True
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return record
    return record


def jira_statuses(previous):
    tasks = []
    for n, title in zip(range(3182, 3190), TASK_TITLES):
        key = 'OCPEDGE-' + str(n)
        request = urllib.request.Request('https://redhat.atlassian.net/rest/api/2/issue/' + key + '?fields=status',
                                         headers={'Accept': 'application/json'})
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                status = json.load(response)['fields']['status']['name']
        except (OSError, ValueError, KeyError):
            return {'observed_at': previous.get('jira', {}).get('observed_at'), 'error': True}, previous.get('tasks', [])
        tasks.append({'key': key, 'title': title, 'status': status, 'detail': TASK_DETAILS[str(n)]})
    return {'observed_at': now()}, tasks


def enrollment_record(project_root):
    """Allowlist the latest staged enrollment facts and reject scope inflation."""
    latest_path = project_root / 'lab/remaining-control-plane-enrollment-results.json'
    staged_path = project_root / 'lab/staged-node-enrollment-psi-results.json'
    if not latest_path.exists():
        return None
    latest = json.loads(latest_path.read_text())
    staged = json.loads(staged_path.read_text())
    cumulative = latest['cumulative_staged_enrollment']
    qualification = latest['final_qualification']
    pool = qualification['master_pool']
    etcd = latest['etcd']
    http = latest['http_observation']
    compute = latest['compute_final_state']
    proof = latest['remaining_guest_proof']
    staged_enrollment = staged['controlled_enrollment']

    if (latest['status'] != 'Completed: remaining master-2 enrolled; final healthy three-control-plane/three-voter snapshot; cleanly parked'
            or cumulative['completed_guests'] != ['master-1', 'master-2']
            or cumulative['registered_controlplanes_total'] != 3
            or qualification['snapshot_prerequisites_pass'] is not True
            or qualification['registered_fresh_ready_schedulable_pressure_free_controlplanes'] != 3
            or not qualification['retained_cluster_and_node_identities_preserved']
            or not qualification['healthy_operators_completed_pinned_release']
            or pool != {'machineCount': 3, 'readyMachineCount': 3, 'updatedMachineCount': 3,
                        'unavailableMachineCount': 0, 'degradedMachineCount': 0}
            or etcd['status'] != 'Passed' or (etcd['members'], etcd['voters'], etcd['learners'], etcd['healthy_endpoints']) != (3, 3, 0, 3)
            or cumulative['controlled_guest_local_keys'] != 4 or cumulative['controlled_admin_csrs'] != 4
            or cumulative['protected_operator_serving_approvals'] != 2 or cumulative['manual_client_approvals'] != 0
            or cumulative['kubelet_stop_start_cycles'] != 2
            or proof['new_exact_admin_csrs'] != 2 or proof['protected_operator_serving_approvals'] != 1
            or proof['client_autoapproval_actor'] != 'system:serviceaccount:kube-system:certificate-controller'
            or proof['operator_client_approvals'] != 0 or proof['kubelet_stop_start_cycles'] != 1
            or proof['private_key_export'] is not False
            or staged_enrollment['enrolled_guests'] != ['master-1']
            or staged_enrollment['operator_generated_guest_local_keys'] != 2
            or staged_enrollment['new_exact_administrator_csrs'] != 2
            or staged_enrollment['client_automatic_approval_actor'] != 'system:serviceaccount:kube-system:certificate-controller'
            or staged_enrollment['protected_operator_serving_approvals'] != 1
            or staged_enrollment['operator_client_approvals'] != 0
            or staged_enrollment['planned_kubelet_stop_start_cycles'] != 1
            or staged_enrollment['private_key_export'] is not False
            or staged['transition_cases'] != 'All15 Not run'
            or staged['convergence_clock_started'] is not False
            or staged['ha_routing_qualified'] is not False):
        raise ValueError('Enrollment binding is inconsistent with the three-control-plane/CSR evidence')
    if (latest['transition_cases'] != 'All15 Not run' or latest['convergence_clock_started'] is not False
            or latest['ha_routing_or_dns_change'] is not False or latest['ha_routing_qualified'] is not False
            or qualification['infrastructure_topology_status'] != {
                'controlPlaneTopology': 'SingleReplica', 'infrastructureTopology': 'SingleReplica', 'platform': 'None'}
            or qualification['infrastructure_topology_spec'] != {
                'controlPlaneTopology': None, 'infrastructureTopology': None}):
        raise ValueError('Enrollment binding cannot imply HA, topology confirmation, or transition completion')
    counts = (http['samples'], http['successful_samples'], http['failed_samples'], http['missed_schedule_slots'])
    if (counts != (675, 675, 0, 0) or http['planned_window_complete'] is not False
            or http['intentional_parking_boundary_stop'] is not True or http['availability'] != 'Not graded'
            or compute['host_state'] != 'stopped' or compute['forced_shutdown'] is not False
            or not latest['finished_utc']):
        raise ValueError('Enrollment HTTP or parked-host evidence is inconsistent')

    return {
        'observed_at': latest['finished_utc'],
        'status': 'Historical enrollment snapshot',
        'ready_controlplanes': 3, 'etcd_voters': 3,
        'etcd_observed_at': etcd['observed_utc'],
        'enrolled_nodes': [
            {'name': 'master-1', 'state': 'Enrolled · at Nov 11 snapshot'},
            {'name': 'master-2', 'state': 'Enrolled · at Nov 11 snapshot'},
        ],
        'controlled_keys': cumulative['controlled_guest_local_keys'],
        'controlled_csrs': cumulative['controlled_admin_csrs'],
        'protected_serving_approvals': cumulative['protected_operator_serving_approvals'],
        'manual_client_approvals': cumulative['manual_client_approvals'],
        'stop_start_cycles': cumulative['kubelet_stop_start_cycles'],
        'http': {'samples': http['samples'], 'successful_samples': http['successful_samples'],
                 'failed_samples': http['failed_samples'], 'missed_schedule_slots': http['missed_schedule_slots'],
                 'planned_window_complete': False, 'availability': 'Not graded',
                 'first_sample_at': http['first_sample_utc'], 'last_sample_at': http['last_sample_utc']},
        'topology': 'SingleReplica · platform None; topology spec fields absent',
        'next': 'Qualify HA routing and DNS, then review the pinned topology schema before any convergence evaluation.',
        'transition_cases': '0 / 15 · Not run',
        'boundary': 'Three-node platform and exploratory GitOps snapshot passed before shutdown. HA routing, full combined-operator capacity, topology transition, and the 30-minute convergence case remain unqualified.',
    }


def project_record(project_root, previous):
    """Allowlist facts from reviewable bindings; never copy raw logs or credentials."""
    path = project_root / 'repos/operator-transition-harness/fixtures/gitops-http/binding.json'
    binding = json.loads(path.read_text())
    fixture = binding['fixture']
    observation = fixture['http_observation']
    if not isinstance(observation, dict):
        raise ValueError('GitOps HTTP observation has not been recorded')
    passed = (observation.get('acceptance') == 'pass' and observation.get('observation_complete') is True
              and observation.get('samples') == 600 and observation.get('successful_samples') == 600
              and observation.get('failed_samples') == 0 and observation.get('missed_schedule_slots') == 0)
    if observation.get('acceptance') == 'pass' and not passed:
        raise ValueError('Inconsistent passing HTTP evidence; refusing publication')
    data = {
        'schema_version': 2, 'mode': 'published-snapshot', 'generated_at': now(),
        'project': {'observed_at': binding['observed_utc'], 'milestone': 'SNO + exploratory GitOps fixture qualification complete',
                    'next': 'Agree recovery/outage limits, qualify HA capacity and routing, and validate identity-scoped node joining before any node addition. Bind the remaining operator fixtures.',
                    'scope': 'Historical qualification evidence. Current cluster health requires a new observation. A sampled HTTP observation is not a recovery SLA or a transition verdict.'},
        'host': copy.deepcopy(previous.get('host', {'state': 'Unknown', 'observed_at': None, 'checks': 'AWS has not been checked.'})),
        'sno': {'state': 'Prerequisites passed', 'detail': 'Same 8-vCPU / 24-GiB / 120-GiB SNO preserved. Fresh prerequisite snapshots passed before and after GitOps installation. Two added control planes remain planned; HA routing and combined-operator capacity are unqualified.'},
        'kvm': 'Guest KVM enabled and verified Nov 5; deeper guest VM execution unqualified.',
        'autostop': 'Four-hour safeguard preserved; verified active before clean shutdown.',
        'old_stack': {'state': 'DELETE_COMPLETE', 'observed_at': '2026-11-04T21:25:55Z'},
        'qualification': {'status': 'Passed snapshot', 'detail': 'Pinned release completed; healthy operators/pools, fresh Ready heartbeat, required topology and feature gates.'},
        'gitops': {'status': 'Synced / Healthy', 'detail': 'GitOps 1.22.3 · non-HA · pinned revision/image · restricted-v2 · non-root.',
                   'compatibility': binding['compatibility']['status'] + '. Installed image/source revisions are bound in the private qualification report.'},
        'http': {'samples': observation['samples'], 'successful_samples': observation['successful_samples'],
                 'failed_samples': observation['failed_samples'], 'missed_schedule_slots': observation['missed_schedule_slots'],
                 'finished_at': observation['finished_utc'], 'status': 'Passed' if passed else 'Not accepted',
                 'detail': ('10 minutes · verified TLS · 0 failures · 0 missed slots. Expected body hash matched.' if passed else 'Observation not accepted; inspect the private evidence.')},
        'platform': binding['platform'],
        'transitions': {'completed': 0, 'total': 15, 'detail': 'Transition cases not run. The successful fixture observation is separate.'},
        'jira': copy.deepcopy(previous.get('jira', {'observed_at': None})), 'tasks': copy.deepcopy(previous.get('tasks', [])),
        'operators': [
            {'name': 'Virtualization', 'fixture_status': 'Unqualified fixture', 'fixture_passed': False, 'detail': 'Guest KVM is enabled; deeper guest VM execution still needs qualification.'},
            {'name': 'LVMS', 'fixture_status': 'Unqualified fixture', 'fixture_passed': False, 'detail': 'Isolated disks and existing/new-node PVC behavior remain to be validated.'},
            {'name': 'SR-IOV', 'fixture_status': 'Fixture blocked', 'fixture_passed': False, 'detail': 'No guest PF interfaces advertised; qualified PF/VF hardware and traffic peer needed.'},
            {'name': 'Local Storage', 'fixture_status': 'Unqualified fixture', 'fixture_passed': False, 'detail': 'Disjoint test disks, PV identity and node affinity checks remain open.'},
            {'name': 'GitOps', 'fixture_status': 'Fixture passed · exploratory' if passed else 'Observation not accepted', 'fixture_passed': passed,
             'detail': 'Non-HA Application Synced/Healthy; 600/600 sampled HTTP responses passed. Transition, drift and HA cases remain unrun.' if passed else 'HTTP acceptance must pass before fixture qualification.'},
        ],
    }
    for operator in data['operators']:
        operator.update(cases_completed=0, cases_total=3)
    preparation_path = project_root / 'lab/gitops-01-readiness.json'
    if preparation_path.exists():
        preparation = json.loads(preparation_path.read_text())
        if (preparation['status'] != 'Blocked' or preparation['transition_case_status'] != 'Not run'
                or preparation['node_addition_ready'] is not False
                or preparation['topology_confirmation_ready'] is not False
                or preparation['contract']['convergence_seconds'] != 1800
                or preparation['contract']['outage_limit_seconds'] is not None):
            raise ValueError('Preparation binding is inconsistent; cannot imply transition readiness')
        capacity = preparation['capacity']
        data['preparation'] = {
            'status': 'Blocked before execution', 'observed_at': preparation['host_inventory_observed_at'],
            'contract': 'Exploratory · 30-minute convergence from confirmed CLI invocation · outages measured, no outage SLA',
            'capacity': f"Planning only: {capacity['guest_memory_mib']:,} MiB guest RAM on {capacity['host_memory_mib']:,} MiB host; {capacity['memory_margin_after_reserve_mib']:,} MiB left after 4-GiB host reserve. Three-node runtime remains unqualified.",
            'blockers': ['Fresh running SNO/GitOps baseline and independently verified node key pins',
                         'Independent guest key binding and separate staging / CSR / confirmation permissions',
                         'Three-node runtime capacity and HA gateway/DNS/routing qualification'],
            'boundary': 'No nodes added, CSR approvals, network changes or topology transition. Separate staging and confirmation authorizations remain closed.',
        }
        data['project']['next'] = 'Review blocked GITOPS-01 preparation. Decide whether to authorize boot staging only, then independently bind guest keys and qualify capacity/routing; CSR approval and topology confirmation stay separately gated.'
    stage_path = project_root / 'lab/gitops-01-staging.json'
    if stage_path.exists():
        stage = json.loads(stage_path.read_text())
        nodes = stage['nodes']
        if (stage['case_status'] != 'Not run' or type(stage['csr_approvals_issued']) is not int or stage['csr_approvals_issued'] != 0
                or stage['topology_confirmed'] is not False or len(nodes) != 2
                or [node['name'] for node in nodes] != ['master-1', 'master-2']
                or any(type(node['created']) is not bool or node['state'] not in ('Not created', 'Running', 'Shut off') for node in nodes)
                or any(node['created'] == (node['state'] == 'Not created') for node in nodes)
                or not isinstance(stage['blockers'], list)):
            raise ValueError('Boot-stage binding cannot imply a transition or approval verdict')
        if stage['status'] not in ('Boot staged; join gated', 'Blocked'):
            raise ValueError('Unknown boot-stage result')
        if stage['status'] == 'Boot staged; join gated' and not all(node['created'] and node['kvm_verified'] for node in nodes):
            raise ValueError('Boot-stage result lacks both created KVM guests')
        data['preparation'] = {
            'status': stage['status'], 'observed_at': stage['observed_at'], 'staging': True,
            'contract': 'Exploratory · 30-minute convergence starts only at confirmed CLI invocation · outages measured, no outage SLA',
            'capacity': stage['resource_scope'], 'detail': stage['detail'],
            'blockers': stage['blockers'],
            'boundary': 'CSR approval commands issued: 0. Topology confirmation: not invoked. HA gateway routing is unqualified. All 15 transition cases remain Not run.',
        }
        if 'http' in stage:
            probe = stage['http']
            fields = ('recorded_samples', 'successful_samples', 'failed_requests', 'content_mismatches', 'missed_schedule_slots')
            if (any(type(probe[key]) is not int or probe[key] < 0 for key in fields)
                    or probe['successful_samples'] + probe['failed_requests'] != probe['recorded_samples']
                    or probe['content_mismatches'] > probe['failed_requests']):
                raise ValueError('Inconsistent stage HTTP observation')
            data['preparation']['detail'] += f" Boot HTTP: {probe['successful_samples']:,}/{probe['recorded_samples']:,} expected recorded responses; {probe['failed_requests']} failures, {probe['content_mismatches']} content mismatches, {probe['missed_schedule_slots']} missed slots. " + probe['closure'] + '.'
        data['new_nodes'] = [{'state': ('Created · parked' if node['state'] == 'Shut off' else 'Created · running')
                               if node['created'] else 'Not created'} for node in nodes]
        data['project']['next'] = stage['next_action']
        data['sno']['detail'] = 'Existing 8-vCPU / 24-GiB SNO preserved. ' + stage['topology_detail']
    diagnostic_path = project_root / 'lab/gitops-01-diagnostics.json'
    if diagnostic_path.exists():
        diagnostic = json.loads(diagnostic_path.read_text())
        cluster = diagnostic['cluster']
        handoff = diagnostic['ssh_handoff']
        pending = diagnostic['pending_csrs']
        if (diagnostic['status'] != 'Diagnosis complete; recovery blocked'
                or diagnostic['case_status'] != 'Not run'
                or type(diagnostic['csr_approvals_issued']) is not int or diagnostic['csr_approvals_issued'] != 0
                or diagnostic['topology_confirmed'] is not False
                or cluster['current_health_qualified'] is not False
                or cluster['registered_nodes'] != 1
                or diagnostic['sno_client_certificate']['expired_at_observation'] is not True
                or handoff['status'] != 'Verified' or handoff['guests'] != 2
                or any(handoff[field] is not True for field in ('read_only_offline', 'strict_authenticated_access', 'disk_stats_unchanged'))
                or type(pending['total']) is not int or pending['total'] != 5
                or pending['per_node'] != {'master-0': 1, 'master-1': 2, 'master-2': 2}
                or pending['independent_pending_key_binding'] != 'Unestablished'
                or not diagnostic['observed_at'] or not diagnostic['blockers']):
            raise ValueError('Diagnostic binding is incomplete or implies unauthorized qualification')
        data['project']['observed_at'] = diagnostic['observed_at']
        data['project']['milestone'] = 'Trusted guest diagnosis complete; certificate recovery blocked'
        data['project']['next'] = diagnostic['next_action']
        data['sno'] = {'state': 'Recovery blocked', 'detail': diagnostic['detail']}
        data['qualification'] = {'status': 'Current health unqualified',
                                'detail': 'Expired SNO kubelet client certificate. Last Ready heartbeat: ' + cluster['ready_heartbeat_utc'] + '. Earlier prerequisite passes remain historical.'}
        historical_gitops = next(operator for operator in data['operators'] if operator['name'] == 'GitOps')
        historical_gitops['fixture_status'] = 'Historical fixture pass · exploratory'
        historical_gitops['detail'] = 'Earlier non-HA Application was Synced/Healthy; 600/600 HTTP responses passed. Current health unqualified; transition cases Not run.'
        data['gitops']['status'] = 'Current health unqualified'
        data['gitops']['detail'] = 'Earlier pinned non-HA fixture passed. No fresh Synced/Healthy or HTTP verdict during certificate failure.'
        data['preparation'].update(status=diagnostic['status'], observed_at=diagnostic['observed_at'], diagnostics=True,
                                   detail=diagnostic['detail'], blockers=diagnostic['blockers'],
                                   boundary='CSR approval commands issued: 0. No recovery, policy change or topology confirmation. All 15 transition cases remain Not run.')
        data['diagnostics'] = {'ssh_handoff': '2/2 verified with strict SSH', 'pending_client_csrs': pending['total'],
                               'sno_certificate_expiry': diagnostic['sno_client_certificate']['not_after_utc'],
                               'ready_heartbeat': cluster['ready_heartbeat_utc'], 'observed_at': diagnostic['observed_at']}
        for task in data['tasks']:
            if task['key'] == 'OCPEDGE-3185':
                task['detail'] = TASK_DETAILS['3185']
    enrollment = enrollment_record(project_root)
    if enrollment:
        data['enrollment'] = enrollment
        data.pop('preparation', None)
        data.pop('diagnostics', None)
        data['project']['observed_at'] = enrollment['observed_at']
        data['project']['milestone'] = 'Historical three-control-plane enrollment snapshot recorded Nov 11'
        data['project']['next'] = enrollment['next']
        data['qualification'] = {'status': 'Passed dated Nov 11 snapshot · current host reported separately',
                                 'detail': 'Three fresh Ready control planes; healthy completed pinned release and master pool. This dated snapshot is not live health.'}
        data['gitops'] = {'status': 'Synced / Healthy at Nov 11 snapshot',
                          'detail': 'Exploratory non-HA Application · pinned revision and image · restricted-v2. Declared 5.1 support remains unestablished.',
                          'compatibility': data['gitops']['compatibility']}
        data['new_nodes'] = enrollment['enrolled_nodes']
        data['sno'] = {'state': 'Three control planes enrolled · Nov 11 snapshot',
                       'detail': 'Existing cluster and node identities preserved. At the Nov 11 snapshot, all three guests and the host were cleanly stopped; the host later restarted for fresh-fixture preparation.'}
        data['enrollment']['http']['historical_fixture'] = {
            'samples': data['http']['samples'], 'successful_samples': data['http']['successful_samples'],
            'finished_at': data['http']['finished_at'], 'status': data['http']['status']}
        for task in data['tasks']:
            if task['key'] in ('OCPEDGE-3185', 'OCPEDGE-3187', 'OCPEDGE-3188'):
                task['detail'] = TASK_DETAILS[task['key'].removeprefix('OCPEDGE-')]
    latest = latest_qualification_record(project_root)
    if latest:
        data['latest_qualification'] = latest
        data.pop('preparation', None)
        data.pop('diagnostics', None)
        data['project'].update(
            observed_at=latest['observed_at'],
            milestone='HA platform snapshot and two separate GitOps behavior observations',
            next=latest['next'],
            scope=latest['scope'])
        data['qualification'] = {
            'status': 'Passed dated HA platform snapshot',
            'detail': 'Three Ready control planes, three healthy etcd voters, and HighlyAvailable topology were verified at the dated snapshot. Host and guests were cleanly stopped at 22:20 UTC; the host later restarted for fresh-fixture preparation. Current host state is reported separately.'}
        data['gitops'] = {
            'status': '2 behavior observations · original case incomplete',
            'detail': 'GITOPS-02 drift restoration and GITOPS-03 HA placement were observed separately. The original continuous GITOPS-01 case did not meet its deadline.',
            'compatibility': data['gitops']['compatibility']}
        data['sno'] = {
            'state': 'HA platform snapshot · historical',
            'detail': 'Three-node HA platform snapshot completed Nov 11. Host and all three guests were cleanly stopped at 22:20 UTC; the host has since restarted for fresh-fixture preparation. This dated snapshot does not establish current cluster health.'}
        data['new_nodes'] = [{'name': node['name'], 'state': 'Enrolled · at Nov 11 snapshot'}
                             for node in data.get('new_nodes', [])]
        data['transitions'] = {
            'completed': 0, 'total': 15, 'behavior_observations': 2, 'incomplete_cases': 1,
            'other_matrix_cases_unrun': 12,
            'detail': '0 transition passes · 2 separate behavior observations · 1 original case incomplete · 12 other matrix cases unrun.'}
        data['operators'] = [
            {**operator, 'fixture_passed': False,
             'fixture_status': ('2 behavior observations · original case incomplete'
                                if operator['name'] == 'GitOps' else operator['fixture_status']),
             'detail': ('GITOPS-02 drift restoration and GITOPS-03 HA placement were observed; full GITOPS-01 remains incomplete. No transition pass or availability SLA is claimed.'
                        if operator['name'] == 'GitOps' else operator['detail']),
             'cases_completed': 0, 'cases_total': 3}
            for operator in data['operators']]
        for task in data['tasks']:
            if task['key'] in ('OCPEDGE-3185', 'OCPEDGE-3187', 'OCPEDGE-3188'):
                task['detail'] = TASK_DETAILS[task['key'].removeprefix('OCPEDGE-')]
    fresh_run = fresh_run_record(project_root)
    if fresh_run:
        data['fresh_run'] = fresh_run
        data['project']['next'] = fresh_run['next']
        if latest:
            data['latest_qualification']['next'] = fresh_run['next']
    prior_lvms = previous.get('lvms')
    try:
        current_lvms = read_summary(project_root)
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        if prior_lvms is not None:
            data['lvms'] = copy.deepcopy(prior_lvms)
        data['lvms_unavailable'] = True
    else:
        if current_lvms is not None:
            data['lvms'] = current_lvms
        elif prior_lvms is not None:
            data['lvms'] = copy.deepcopy(prior_lvms)
        if current_lvms is not None:
            data['lvms_unavailable'] = False
    data['revision'] = revision(data)
    return data


def status(force=False):
    with LOCK:
        if not force and CACHE['data'] and time.monotonic() - CACHE['at'] < 55:
            return CACHE['data']
        base = json.loads((ROOT / 'dist/status.json').read_text())
        data = refresh_host(base)
        data['mode'] = 'local-live'
        CACHE.update(at=time.monotonic(), data=data)
        return data


class Handler(SimpleHTTPRequestHandler):
    def do_GET(self):
        if self.path.split('?')[0] != '/api/status':
            return super().do_GET()
        payload = json.dumps(status(force='force=1' in self.path)).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--snapshot', action='store_true')
    parser.add_argument('--project-root', type=Path, default=ROOT.parents[1])
    args = parser.parse_args()
    if args.snapshot:
        destination = ROOT / 'dist/status.json'
        previous = json.loads(destination.read_text())
        data = project_record(args.project_root, previous)
        data['jira'], data['tasks'] = jira_statuses(previous)
        data = refresh_host(data)
        data['revision'] = revision(data)
        temporary = destination.with_suffix('.tmp')
        temporary.write_text(json.dumps(data, indent=2) + '\n')
        temporary.replace(destination)
        print('Sanitized project record updated. AWS verified:', not data['host'].get('error'), '; Jira verified:', not data['jira'].get('error'))
    else:
        print(f'Local monitor: http://127.0.0.1:{args.port}', flush=True)
        ThreadingHTTPServer(('127.0.0.1', args.port), partial(Handler, directory=str(ROOT / 'dist'))).serve_forever()
