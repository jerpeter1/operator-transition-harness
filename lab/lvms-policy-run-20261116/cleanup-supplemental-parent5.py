"""Separate bounded continuation after the original Window05 coordinator held.

The original coordinator result and outcome remain immutable and Blocked. This
parent validates their hashes, the saved identity diagnostic, and its own
launch binding before the fresh full HA/runtime preflight. The original failure
remains unclassified and consistent with transient readiness; it does not
prove a readiness-only cause or uninterrupted continuity.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import traceback

os.umask(0o077)
BASE = Path('/home/ec2-user/lvms-full-20261116-policy1')
WINDOW = BASE / 'case-window-05'
EXEC = WINDOW / 'supplemental-cleanup05-execution-v1'
SOURCE = WINDOW / 'cleanup-source-v1'
SUPPLEMENTAL_SOURCE = WINDOW / 'supplemental-cleanup05-source-v1'
LAUNCH_BINDING = SUPPLEMENTAL_SOURCE / 'launch-binding.json'
FROZEN = BASE / 'case-negative-window03-v3'
OUTCOME = BASE / 'cleanup05-supplemental-parent-outcome.json'
RESULT = EXEC / 'result.json'
POLL_SECONDS = 5
REQUIRED = {
    'lvms03_cleanup_successor_window05.py', 'lvms03_supplemental_offline.py',
    'lvms_resume_guest_map.py', 'check-cleanup-live5.py',
    'create-cleanup-readers5.py', 'check-cleanup-original-data5.py',
    'check-cleanup-added-readonly5.py', 'mint-cleanup-continuity5.py',
    'cleanup-recovery5.py', 'cleanup-coordinator5.py',
}


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def file_sha(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'Expected regular nonlink file: {path.name}')
    return sha(path.read_bytes())


def read_json(path: Path) -> dict:
    if path.is_symlink() or not path.is_file():
        raise ValueError(f'Missing regular receipt: {path.name}')
    value = json.loads(path.read_bytes())
    if not isinstance(value, dict):
        raise ValueError(f'Receipt is not a JSON object: {path.name}')
    return value


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def parse_time(value: str) -> dt.datetime:
    parsed = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ValueError('Naive window timestamp refused')
    return parsed.astimezone(dt.timezone.utc)


def require(ok: bool, message: str) -> None:
    if not ok:
        raise ValueError(message)


def atomic_json(path: Path, value: dict) -> None:
    tmp = path.with_name(path.name + '.tmp')
    with tmp.open('x') as stream:
        json.dump(value, stream, indent=2, sort_keys=True)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(tmp, path)


def source_snapshot(window: dict) -> dict:
    manifest_path = SOURCE / 'source-manifest.json'
    raw = manifest_path.read_bytes()
    require(sha(raw) == window['cleanup_source_manifest_sha256'],
            'Window-bound cleanup source manifest changed')
    manifest = json.loads(raw)
    hashes = manifest.get('files_sha256')
    require(isinstance(hashes, dict) and REQUIRED.issubset(hashes),
            'Cleanup source manifest lacks required transaction programs')
    actual = {p.name for p in SOURCE.glob('*.py') if p.is_file() and not p.is_symlink()}
    require(actual == set(hashes), 'Cleanup source directory differs from its manifest')
    checked = {}
    for name, expected in hashes.items():
        require(Path(name).name == name and name.endswith('.py'),
                'Unsafe cleanup manifest filename')
        path = SOURCE / name
        checked[name] = file_sha(path)
        require(checked[name] == expected, 'Cleanup source hash changed: ' + name)
    frozen_manifest = FROZEN / 'source-manifest.json'
    require(file_sha(frozen_manifest) ==
            '122310f3e06cb4cdf172bce7f031da54e6833130971247129229188d5d0e0fcf',
            'Frozen Window03 source manifest changed')
    frozen_hashes = json.loads(frozen_manifest.read_bytes())['files_sha256']
    for name, expected in frozen_hashes.items():
        require(Path(name).name == name and file_sha(FROZEN / name) == expected,
                'Frozen Window03 source changed: ' + name)
    return {'manifest_sha256': sha(raw), 'files_sha256': checked,
            'frozen_manifest_sha256': file_sha(frozen_manifest)}


def validate_supplemental_launch(window: dict) -> dict:
    manifest_path = SUPPLEMENTAL_SOURCE / 'source-manifest.json'
    launch_path = LAUNCH_BINDING
    manifest_raw = manifest_path.read_bytes()
    binding = read_json(launch_path)
    require(sha(manifest_raw) == binding.get('source_manifest_sha256'),
            'Supplemental parent manifest does not match its launch binding')
    manifest = json.loads(manifest_raw)
    files = manifest.get('files_sha256')
    expected_name = 'cleanup-supplemental-parent5.py'
    require(manifest.get('schema') == 'lvms05-supplemental-cleanup-source-manifest-v1' and
            isinstance(files, dict) and set(files) == {expected_name},
            'Supplemental parent source manifest has unexpected entries')
    parent_path = SUPPLEMENTAL_SOURCE / expected_name
    parent_hash = file_sha(parent_path)
    require(parent_hash == files[expected_name], 'Supplemental parent source hash changed')
    worker_path = EXEC / 'worker.py'
    require(file_sha(worker_path) == parent_hash,
            'Launched supplemental worker differs from its separately manifested source')
    launch_record = read_json(EXEC / 'launch.json')
    old_result_path = WINDOW / 'cleanup05-execution' / 'result.json'
    old_outcome_path = BASE / 'lvms03-window05-outcome.json'
    summary_path = WINDOW / 'identity-stability-qualified-summary.json'
    summary = read_json(summary_path)
    directory_name = summary.get('receipt_directory')
    require(isinstance(directory_name, str) and Path(directory_name).name == directory_name,
            'Identity stability receipt directory is not a safe direct name')
    diagnostic_dir = WINDOW / directory_name
    diagnostic_result_path = diagnostic_dir / 'result.json'
    review_path = BASE / 'supplemental05-source-review.json'
    review = read_json(review_path)
    stability_source_sha = review.get('stability_source_sha256')
    summary_hash = file_sha(summary_path)
    diagnostic_hash = file_sha(diagnostic_result_path)
    result = read_json(diagnostic_result_path)
    hashes = {'window_sha256': file_sha(WINDOW / 'window.json'),
        'original_coordinator_result_sha256': file_sha(old_result_path),
        'original_outcome_sha256': file_sha(old_outcome_path),
        'stability_summary_sha256': summary_hash,
        'stability_result_sha256': diagnostic_hash,
        'stability_source_sha256': stability_source_sha,
        'source_manifest_sha256': sha(manifest_raw),
        'parent_source_sha256': parent_hash,
        'worker_sha256': file_sha(worker_path),
        'focused_source_review_sha256': file_sha(review_path)}
    require(binding.get('schema') == 'lvms05-supplemental-cleanup-launch-v1' and
            binding.get('run') == window['run'] and binding.get('window_id') == window['window_id'] and
            all(binding.get(key) == value for key, value in hashes.items()),
            'Supplemental launch binding does not pin current window, blocked originals, stability gate, and source')
    require(review.get('review_complete') is True and
            review.get('parent_source_sha256') == parent_hash and
            review.get('stability_source_sha256') == stability_source_sha and
            launch_record.get('source_sha256') == parent_hash and
            launch_record.get('window_sha256') == hashes['window_sha256'] and
            launch_record.get('source_manifest_sha256') == hashes['source_manifest_sha256'] and
            launch_record.get('prior_blocked_result_sha256') == hashes['original_coordinator_result_sha256'] and
            launch_record.get('stability_summary_sha256') == summary_hash and
            launch_record.get('stability_result_sha256') == diagnostic_hash and
            launch_record.get('stability_source_sha256') == stability_source_sha,
            'Supplemental launch record/source review differs from the bound parent source and stability gate')
    failure_interpretation = binding.get('original_failure_interpretation')
    require(failure_interpretation ==
            'Unclassified; consistent with transient readiness; not proven readiness-only or uninterrupted continuity.',
            'Original coordinator failure interpretation was overstated')
    old_result = read_json(old_result_path)
    old_outcome = read_json(old_outcome_path)
    require(old_result.get('assessment') == 'Blocked' and old_result.get('exit') == 2 and
            old_result.get('phase') == 'fresh-runtime-before' and old_result.get('receipts') == [] and
            old_outcome.get('assessment') == 'Blocked' and
            old_outcome.get('original_lvms03_assessment') == 'Blocked' and
            old_outcome.get('phase') == 'fresh-runtime-before',
            'Prior Window05 coordinator did not hold before any reader or cleanup mutation')
    require(review.get('stability_source_sha256') and
            summary.get('verdict') == 'Observed' and summary.get('problems') == [] and
            summary.get('errors') == {} and summary.get('host_boot_id') == window.get('host_boot_id') and
            isinstance(summary.get('stability_seconds'), (int, float)) and
            not isinstance(summary.get('stability_seconds'), bool) and summary['stability_seconds'] >= 120 and
            isinstance(summary.get('stable_sample_count'), int) and summary['stable_sample_count'] >= 3 and
            summary.get('stability_source_sha256') == stability_source_sha,
            'Saved readiness/identity stability summary is incomplete or not bound to the reviewed source')
    require(result.get('schema') == 'lvms05-volume-diagnostic-v2' and
            result.get('host_boot_id') == window.get('host_boot_id') and
            result.get('producer_sha256') == stability_source_sha and
            result.get('errors') == {} and result.get('identity', {}).get('verdict') == 'Observed' and
            result.get('identity', {}).get('problems') == [] and
            result.get('identity', {}).get('differences') == summary.get('differences') and
            result.get('stable_sample_count') == summary.get('stable_sample_count') and
            result.get('sampled_stability_seconds', 0) >= 120,
            'Qualified identity result does not match the stability summary/source/window')
    identity = result['identity']
    before_identity = dict(identity.get('before', {})); after_identity = dict(identity.get('after', {}))
    before_identity.pop('pod_uid', None); after_identity.pop('pod_uid', None)
    differences = identity.get('differences', [])
    require(len(differences) == 1 and differences[0].get('field') == 'pod_uid' and
            differences[0].get('allowed_replacement') is True and
            before_identity == after_identity and
            identity.get('before', {}).get('pvc_uid') == identity.get('after', {}).get('pvc_uid') and
            identity.get('before', {}).get('pv_uid') == identity.get('after', {}).get('pv_uid') and
            identity.get('before', {}).get('storage_class_uid') == identity.get('after', {}).get('storage_class_uid') and
            identity.get('before', {}).get('volume_handle') == identity.get('after', {}).get('volume_handle') and
            identity.get('after', {}).get('pod_ready') is True and
            identity.get('after', {}).get('pod_phase') == 'Running',
            'Stability result permits only the exact Pod UID replacement with unchanged volume identity')

    # Every successful qualification round contains all four raw API captures and
    # the actual comparison capture; bind them to the successful result before use.
    round_values = {}
    for key in ('pvc', 'pv', 'storage_class', 'pods'):
        raw_path = diagnostic_dir / (key + '-raw.json')
        raw_receipt = read_json(raw_path)
        require(raw_receipt.get('exit') == 0,
                'Qualified stability round lacks successful ' + key + ' API capture')
        try:
            round_values[key] = json.loads(raw_receipt['stdout'])
        except (KeyError, json.JSONDecodeError) as exc:
            raise ValueError('Qualified stability ' + key + ' API capture is malformed') from exc
    capture = read_json(diagnostic_dir / 'capture.json')
    captured_pod = capture.get('pod', {})
    captured_pod_uid = captured_pod.get('metadata', {}).get('uid')
    require(all(capture.get(key) == round_values[key] for key in ('pvc', 'pv', 'storage_class')) and
            captured_pod_uid == identity.get('after', {}).get('pod_uid') and
            any(pod == captured_pod for pod in round_values['pods'].get('items', [])),
            'Qualified actual capture does not match its four saved API responses')
    pod_items = round_values['pods'].get('items', [])
    pods = result.get('pods', [])
    raw_by_name = {p.get('metadata', {}).get('name'): p for p in pod_items}
    require({pod.get('app') for pod in pods} == {'lvms-io', 'lvms-reader'} and
            all(pod.get('phase') == 'Running' and any(c.get('type') == 'Ready' and c.get('status') == 'True'
                for c in pod.get('conditions', [])) and pod.get('uid') for pod in pods),
            'Both original LVMS deployments lack naturally Ready current owned Pod identities')
    for pod in pods:
        actual = raw_by_name.get(pod['name'], {})
        meta = actual.get('metadata', {})
        owners = meta.get('ownerReferences', [])
        require(meta.get('uid') == pod['uid'] and
                meta.get('labels', {}).get('operator-lab/run') == window['run'] and
                meta.get('labels', {}).get('app') == pod['app'] and
                len(owners) == 1 and owners[0].get('kind') == 'ReplicaSet' and
                owners[0].get('controller') is True and
                actual.get('status', {}).get('phase') == 'Running' and
                any(c.get('type') == 'Ready' and c.get('status') == 'True'
                    for c in actual.get('status', {}).get('conditions', [])),
                'Stability Pod is not the naturally owned Ready current workload Pod')
    return {'source_manifest_sha256': hashes['source_manifest_sha256'],
        'parent_source_sha256': parent_hash, 'launch_binding_sha256': file_sha(launch_path),
        'old_result_sha256': hashes['original_coordinator_result_sha256'],
        'old_outcome_sha256': hashes['original_outcome_sha256'],
        'stability_summary_sha256': summary_hash, 'stability_result_sha256': diagnostic_hash,
        'stability_source_sha256': stability_source_sha, 'diagnostic_verdict': summary['verdict'],
        'diagnostic_only_allowed_difference': 'pod_uid replacement',
        'original_failure_interpretation': failure_interpretation}

def window_guard(window: dict, phase: str, reserve_seconds: int = 0) -> None:
    require(Path('/proc/sys/kernel/random/boot_id').read_text().strip() == window['host_boot_id'],
            'Current host boot differs from the reviewed Window05 host boot')
    stamp = now()
    if phase == 'prepare':
        require(stamp < parse_time(window['preparation_cutoff_utc']),
                'Window05 preparation cutoff reached')
    elif phase == 'mutation':
        require((parse_time(window['preparation_cutoff_utc']) - stamp).total_seconds() >= 375,
                'Mutation lacks the protected six-minute stop reserve plus fifteen seconds')
    elif phase == 'after':
        cutoff = parse_time(window['deadline_utc']) - dt.timedelta(minutes=10)
        require((cutoff - stamp).total_seconds() >= reserve_seconds,
                'Window05 protected read-only aftercheck cutoff/reserve reached')
    elif phase == 'deadline':
        require(stamp < parse_time(window['deadline_utc']), 'Window05 deadline reached')
    else:
        raise ValueError('Unknown phase guard')


def resource_guard(window: dict) -> dict:
    """Fail closed on a missing/stale sample, a floor breach, or an OOM delta."""
    breach_files = list(WINDOW.glob('resource-observer-*/resource-floor-breach.json'))
    require(not breach_files, 'Resource observer recorded a host-floor breach')
    candidates = sorted(WINDOW.glob('resource-observer-*/resource-latest.json'),
                        key=lambda p: p.stat().st_mtime, reverse=True)
    require(bool(candidates), 'No Window05 resource observation is available')
    sample_path = candidates[0]
    sample = read_json(sample_path)
    observed = parse_time(sample['observed_utc'])
    age = (now() - observed).total_seconds()
    require(0 <= age <= 120, 'Latest Window05 resource observation is stale')
    require(sample.get('host_boot_id') == window['host_boot_id'] and
            sample.get('pool_identity_verified') is True and
            sample.get('host_floor_breached') is False and
            sample.get('host_oom_kill_delta_since_sampling_start') == 0 and
            sample.get('host_available_mib', 0) >= 4096 and
            sample.get('host_free_gib', 0) >= 40 and sample.get('pool_free_gib', 0) >= 40,
            'Latest Window05 resource observation failed a protected floor')
    return {'filename': str(sample_path.relative_to(WINDOW)),
            'sha256': file_sha(sample_path), 'age_seconds': age,
            'host_available_mib': sample['host_available_mib'],
            'host_free_gib': sample['host_free_gib'], 'pool_free_gib': sample['pool_free_gib'],
            'host_oom_kill_delta_since_sampling_start': sample['host_oom_kill_delta_since_sampling_start']}


def ready_reader_matches(pod: dict, expected: dict) -> bool:
    """Check the actual API Pod shape against the exact server-previewed Pod."""
    conditions = [c for c in pod.get('status', {}).get('conditions', [])
                  if c.get('type') == 'Ready']
    containers = pod.get('status', {}).get('containerStatuses', [])
    return bool(pod.get('metadata', {}).get('uid')) and \
        pod.get('metadata', {}).get('namespace') == 'operator-lab-lvms' and \
        pod.get('status', {}).get('phase') == 'Running' and \
        len(conditions) == 1 and conditions[0].get('status') == 'True' and \
        pod.get('spec', {}).get('nodeName') == expected['spec']['nodeSelector']['kubernetes.io/hostname'] and \
        pod.get('spec', {}).get('automountServiceAccountToken') is False and \
        len(containers) == 1 and containers[0].get('ready') is True and \
        bool(containers[0].get('imageID')) and \
        pod.get('spec', {}).get('containers') == expected['spec']['containers'] and \
        pod.get('spec', {}).get('volumes') == expected['spec']['volumes']


def healthy_restored_cluster(cluster: dict) -> bool:
    conditions = cluster.get('status', {}).get('conditions', [])
    volume_groups = [c for c in conditions if c.get('type') == 'VolumeGroupsReady']
    resources = [c for c in conditions if c.get('type') == 'ResourcesAvailable']
    return cluster.get('status', {}).get('state') == 'Ready' and \
        cluster.get('status', {}).get('ready') is True and \
        len(volume_groups) == 1 and volume_groups[0].get('status') == 'True' and \
        volume_groups[0].get('reason') == 'VGsReady' and \
        len(resources) == 1 and resources[0].get('status') == 'True' and \
        resources[0].get('reason') == 'ResourcesAvailable'


class Coordinator:
    def __init__(self):
        self.window = read_json(WINDOW / 'window.json')
        require(self.window.get('schema') == 'lvms-ha-followon-window-v1' and
                self.window.get('window_id') == 'case-window-05' and
                self.window.get('run') == 'lvms-full-20261116-policy1',
                'Unexpected Window05 identity')
        self.sources = source_snapshot(self.window)
        self.supplemental_binding = validate_supplemental_launch(self.window)
        self.steps = []
        self.receipts = []
        self.phase = 'initializing'
        self.started = now().isoformat()
        self.plan = read_json(BASE / 'plan.json')
        self.intent = read_json(BASE / 'lvms03-start-intent.json')

    def snapshot(self, assessment='Running', error=None, exit_code=None):
        value = {'schema': 'lvms05-supplemental-cleanup-execution-v1',
                 'assessment': assessment, 'phase': self.phase,
                 'stage': self.phase,
                 'started_utc': self.started, 'updated_utc': now().isoformat(),
                 'window_sha256': file_sha(WINDOW / 'window.json'),
                 'window_id': self.window['window_id'], 'run': self.window['run'],
                 'original_lvms03_assessment': 'Blocked',
                 'original_coordinator_assessment': 'Blocked',
                 'original_coordinator_result_sha256': self.supplemental_binding['old_result_sha256'],
                 'original_window05_outcome_sha256': self.supplemental_binding['old_outcome_sha256'],
                 'original_failure_interpretation': self.supplemental_binding['original_failure_interpretation'],
                 'sources': self.sources, 'supplemental_parent': self.supplemental_binding,
                 'steps': self.steps, 'receipts': self.receipts}
        if error:
            value['error'] = error
        if exit_code is not None:
            value['exit'] = exit_code
        return value

    def save(self):
        atomic_json(EXEC / 'latest.json', self.snapshot())

    def finish(self, assessment: str, exit_code: int, error: str | None = None):
        value = self.snapshot(assessment, error, exit_code)
        if not RESULT.exists():
            with RESULT.open('x') as stream:
                json.dump(value, stream, indent=2, sort_keys=True)
                stream.write('\n')
        atomic_json(EXEC / 'latest.json', value)

    def invoke(self, name: str, args: list[str], timeout: int, guard: str,
               script: Path | None = None) -> dict:
        if guard == 'mutation':
            window_guard(self.window, 'mutation')
            resource = resource_guard(self.window)
            timeout = min(timeout, int((parse_time(self.window['preparation_cutoff_utc']) - now()).total_seconds()) - 375)
        elif guard == 'prepare':
            window_guard(self.window, 'prepare')
            resource = resource_guard(self.window)
            timeout = min(timeout, int((parse_time(self.window['preparation_cutoff_utc']) - now()).total_seconds()))
        elif guard == 'after':
            window_guard(self.window, 'after', reserve_seconds=120)
            resource = resource_guard(self.window)
            timeout = min(timeout, int((parse_time(self.window['deadline_utc']) - dt.timedelta(minutes=10) - now()).total_seconds()) - 120)
        else:
            window_guard(self.window, 'deadline')
            resource = resource_guard(self.window)
            timeout = min(timeout, int((parse_time(self.window['deadline_utc']) - now()).total_seconds()))
        require(timeout > 0, 'No bounded subprocess time remains')
        if script is None:
            script = Path(args[1])
        entry = {'name': name, 'started_utc': now().isoformat(), 'argv': args,
                 'script': str(script), 'script_sha256': file_sha(script),
                 'guard': guard, 'resource_sample': resource}
        try:
            proc = subprocess.run(args, cwd=str(BASE), capture_output=True, text=True,
                                  timeout=timeout, check=False)
        except subprocess.TimeoutExpired as exc:
            stamp = now().strftime('%Y%m%dT%H%M%S%fZ')
            out = EXEC / f'{name}-{stamp}.stdout'
            err = EXEC / f'{name}-{stamp}.stderr'
            stdout = exc.stdout.decode(errors='replace') if isinstance(exc.stdout, bytes) else (exc.stdout or '')
            stderr = exc.stderr.decode(errors='replace') if isinstance(exc.stderr, bytes) else (exc.stderr or '')
            out.write_text(stdout); err.write_text(stderr)
            entry.update({'completed_utc': now().isoformat(), 'timed_out': True,
                          'stdout_filename': out.name, 'stdout_sha256': file_sha(out),
                          'stderr_filename': err.name, 'stderr_sha256': file_sha(err)})
            self.steps.append(entry); self.save()
            raise ValueError(f'{name} timed out; any one-shot intent is retained and will not be replayed') from exc
        stamp = now().strftime('%Y%m%dT%H%M%S%fZ')
        out = EXEC / f'{name}-{stamp}.stdout'
        err = EXEC / f'{name}-{stamp}.stderr'
        out.write_text(proc.stdout)
        err.write_text(proc.stderr)
        entry.update({'completed_utc': now().isoformat(), 'exit_code': proc.returncode,
                      'stdout_filename': out.name, 'stdout_sha256': file_sha(out),
                      'stderr_filename': err.name, 'stderr_sha256': file_sha(err)})
        self.steps.append(entry)
        self.save()
        require(proc.returncode == 0,
                f'{name} refused with exit {proc.returncode}: {proc.stderr[-500:]}')
        try:
            value = json.loads(proc.stdout)
        except json.JSONDecodeError as exc:
            raise ValueError(f'{name} did not return a JSON object') from exc
        entry['result'] = value
        return value

    def record_receipt(self, parent: Path, name: str, expected_schema: str | None = None,
                       expected_assessment: str | None = None) -> dict:
        require(Path(name).name == name, 'Receipt must be a direct filename')
        path = parent / name
        value = read_json(path)
        if expected_schema:
            require(value.get('schema') == expected_schema,
                    f'{name}: unexpected schema')
        if expected_assessment:
            require(value.get('assessment') == expected_assessment,
                    f'{name}: unexpected assessment')
        entry = {'filename': str(path.relative_to(BASE)), 'sha256': file_sha(path),
                 'schema': value.get('schema'), 'assessment': value.get('assessment'),
                 'observed_utc': value.get('observed_utc')}
        self.receipts.append(entry)
        self.save()
        return value

    def wait_recovery(self) -> dict:
        self.phase = 'waiting-for-qualified-ha'
        result_path = WINDOW / 'await-resumed-ha' / 'result.json'
        launch_path = WINDOW / 'await-resumed-ha' / 'launch.json'
        require(launch_path.is_file(), 'Official bounded recovery worker was not launched')
        launch = read_json(launch_path)
        recovery = SOURCE / 'cleanup-recovery5.py'
        require(launch.get('source_filename') == 'cleanup-recovery5.py' and
                launch.get('source_sha256') == file_sha(recovery) and
                launch.get('window_sha256') == file_sha(WINDOW / 'window.json'),
                'Recovery worker launch does not bind reviewed source/window')
        deadline = parse_time(self.window['preparation_cutoff_utc']) - dt.timedelta(minutes=10)
        polls = 0
        while now() < deadline:
            polls += 1
            resource_guard(self.window)
            if result_path.is_file():
                result = read_json(result_path)
                self.steps.append({'name': 'await-resumed-ha', 'polls': polls,
                                   'launch_filename': str(launch_path.relative_to(BASE)),
                                   'launch_sha256': file_sha(launch_path),
                                   'result_filename': str(result_path.relative_to(BASE)),
                                   'result_sha256': file_sha(result_path), 'result': result})
                self.save()
                require(result.get('exit') == 0, 'Fresh HA recovery did not qualify')
                return result
            time.sleep(min(POLL_SECONDS, max(1, (deadline-now()).total_seconds())))
        raise ValueError('Bounded recovery polling ended before qualified HA result')

    def wait_readers_ready(self, names: list[str], preview: dict, expected_uids: dict[str, str]) -> None:
        require(len(names) == 2 and len(set(names)) == 2, 'Expected exactly two unique cleanup readers')
        desired = {x['metadata']['name']: x for x in preview['server_previews']}
        require(set(names) == set(desired), 'Created readers differ from the exact preview')
        oc = ['oc', '--kubeconfig=' + str(BASE / 'install/auth/kubeconfig'),
              '--request-timeout=15s']
        deadline = min(now() + dt.timedelta(minutes=10),
                       parse_time(self.window['preparation_cutoff_utc']) - dt.timedelta(minutes=1))
        attempt = 0
        while now() < deadline:
            attempt += 1
            result = subprocess.run(oc + ['get', 'pods', '-n', 'operator-lab-lvms', '-o', 'json'],
                                    capture_output=True, text=True, timeout=25, check=False)
            stamp = now().strftime('%Y%m%dT%H%M%S%fZ')
            stdout = EXEC / f'reader-ready-{attempt:03d}-{stamp}.stdout'
            stderr = EXEC / f'reader-ready-{attempt:03d}-{stamp}.stderr'
            stdout.write_text(result.stdout); stderr.write_text(result.stderr)
            poll = {'name': 'reader-ready-poll', 'attempt': attempt,
                    'started_utc': stamp, 'exit_code': result.returncode,
                    'stdout_filename': stdout.name, 'stdout_sha256': file_sha(stdout),
                    'stderr_filename': stderr.name, 'stderr_sha256': file_sha(stderr),
                    'resource_sample': resource_guard(self.window)}
            self.steps.append(poll); self.save()
            if result.returncode == 0:
                try:
                    pods = json.loads(result.stdout)['items']
                    by_name = {pod['metadata']['name']: pod for pod in pods}
                    selected = {name: by_name[name] for name in names if name in by_name}
                    if len(selected) == 2:
                        ready = True
                        for name, pod in selected.items():
                            expected = desired[name]
                            require(pod['metadata'].get('uid') == expected_uids.get(name),
                                    'Cleanup reader name was replaced after its one-shot create')
                            require(pod.get('spec', {}).get('containers') == expected['spec']['containers'] and
                                    pod.get('spec', {}).get('volumes') == expected['spec']['volumes'] and
                                    pod.get('spec', {}).get('nodeName') ==
                                        expected['spec']['nodeSelector']['kubernetes.io/hostname'] and
                                    pod.get('spec', {}).get('automountServiceAccountToken') is False,
                                    'Cleanup reader immutable placement/image/volume security differs from server preview')
                            ready = ready and ready_reader_matches(pod, expected)
                        if ready:
                            receipt = {'schema': 'lvms05-cleanup-readers-ready-v1',
                                       'assessment': 'Observed', 'observed_utc': now().isoformat(),
                                       'window_sha256': file_sha(WINDOW / 'window.json'),
                                       'pods': selected}
                            path = WINDOW / 'cleanup05-readers-ready.json'
                            with path.open('x') as stream: json.dump(receipt, stream, indent=2)
                            self.record_receipt(WINDOW, path.name, receipt['schema'], 'Observed')
                            return
                except (KeyError, TypeError, json.JSONDecodeError):
                    pass
            time.sleep(min(POLL_SECONDS, max(1, (deadline-now()).total_seconds())))
        raise ValueError('The two exact cleanup readers did not both reach Running/Ready')

    def poll_restored_cluster(self) -> dict:
        self.phase = 'waiting-for-restored-spec-and-ready'
        oc = ['oc', '--kubeconfig=' + str(BASE / 'install/auth/kubeconfig'),
              '--request-timeout=15s']
        deadline = parse_time(self.window['deadline_utc']) - dt.timedelta(minutes=10)
        attempt = 0
        while now() < deadline:
            window_guard(self.window, 'after', reserve_seconds=120)
            resource = resource_guard(self.window)
            attempt += 1
            proc = subprocess.run(oc + ['get', 'lvmcluster', 'operator-lab', '-n',
                                        'openshift-lvm-storage', '-o', 'json'],
                                  capture_output=True, text=True, timeout=25, check=False)
            stamp = now().strftime('%Y%m%dT%H%M%S%fZ')
            out = EXEC / f'restored-cluster-{attempt:03d}-{stamp}.stdout'
            err = EXEC / f'restored-cluster-{attempt:03d}-{stamp}.stderr'
            out.write_text(proc.stdout); err.write_text(proc.stderr)
            if proc.returncode == 0:
                cluster = json.loads(proc.stdout)
                exact = cluster.get('metadata', {}).get('uid') == self.intent['cluster_uid'] and \
                    cluster.get('spec') == self.intent['initial_spec']
                ready = healthy_restored_cluster(cluster)
                self.steps.append({'name': 'restored-cluster-poll', 'attempt': attempt,
                    'exit_code': 0, 'stdout_filename': out.name, 'stdout_sha256': file_sha(out),
                    'stderr_filename': err.name, 'stderr_sha256': file_sha(err),
                    'exact_original_spec': exact, 'ready': ready,
                    'resource_sample': resource})
                self.save()
                if exact and ready:
                    receipt = {'schema': 'lvms05-cleanup-restored-cluster-v1',
                               'assessment': 'Observed', 'observed_utc': now().isoformat(),
                               'uid': cluster['metadata']['uid'], 'spec': cluster['spec'],
                               'state': cluster['status']['state'],
                               'conditions': cluster['status']['conditions'],
                               'raw_sha256': file_sha(out)}
                    path = WINDOW / 'cleanup05-restored-cluster.json'
                    with path.open('x') as stream: json.dump(receipt, stream, indent=2)
                    self.record_receipt(WINDOW, path.name, receipt['schema'], 'Observed')
                    return cluster
            else:
                self.steps.append({'name': 'restored-cluster-poll', 'attempt': attempt,
                    'exit_code': proc.returncode, 'stdout_filename': out.name,
                    'stdout_sha256': file_sha(out), 'stderr_filename': err.name,
                    'stderr_sha256': file_sha(err), 'resource_sample': resource})
                self.save()
            time.sleep(min(POLL_SECONDS, max(1, (deadline-now()).total_seconds())))
        raise ValueError('Restored singleton did not return to exact original Ready spec')

    def run(self) -> None:
        require(not RESULT.exists() and not OUTCOME.exists(),
                'Supplemental parent result/outcome already exists; refusing replay')
        for name in ('cleanup05-readers-apply-intent.json',
                     'lvms03-cleanup-successor05-apply-intent.json',
                     'lvms03-cleanup-successor05-apply-result.json'):
            require(not (WINDOW / name).exists(), 'Prior one-shot mutation marker exists: ' + name)
        reader_names = {'reader-' + self.plan['run'] + '-p1-cleanup05',
                        'reader-' + self.plan['run'] + '-p2-cleanup05'}
        self.phase = 'preflight-no-prior-cleanup-mutations'
        oc = ['oc', '--kubeconfig=' + str(BASE / 'install/auth/kubeconfig'), '--request-timeout=15s']
        pods_result = subprocess.run(oc + ['get', 'pods', '-n', 'operator-lab-lvms', '-o', 'json'],
                                      capture_output=True, text=True, timeout=25, check=False)
        require(pods_result.returncode == 0, 'Current pod inventory failed before any mutation')
        pods_out = EXEC / 'preflight-pods.stdout'; pods_err = EXEC / 'preflight-pods.stderr'
        pods_out.write_text(pods_result.stdout); pods_err.write_text(pods_result.stderr)
        pods = json.loads(pods_result.stdout).get('items', [])
        require(not (reader_names & {p.get('metadata', {}).get('name') for p in pods}),
                'A supplemental cleanup reader name already exists')
        self.steps.append({'name':'preflight-no-prior-cleanup-mutations','argv':oc+['get','pods','-n','operator-lab-lvms','-o','json'],
            'exit_code':pods_result.returncode,'stdout_filename':pods_out.name,'stdout_sha256':file_sha(pods_out),
            'stderr_filename':pods_err.name,'stderr_sha256':file_sha(pods_err),
            'reader_names_absent':sorted(reader_names)})
        self.save()
        self.phase = 'awaiting-qualified-ha'
        self.save()
        self.wait_recovery()
        platform_script = FROZEN.parent / 'case-post-v6' / 'lvms_platform_capture.py'
        fresh = self.invoke('platform-before-runtime', ['python3', str(platform_script),
            '--state-dir', str(BASE), '--expected-nodes', '3', '--phase',
            'lvms-cleanup05-supplemental-ha', '--require-ha'], 420, 'prepare', platform_script)
        fresh_path = Path(fresh['snapshot'])
        require(fresh_path.parent == BASE, 'Fresh HA snapshot did not use the expected state root')
        self.record_receipt(BASE, fresh_path.name + '-qualification.json')
        platform_before = fresh_path.name + '-qualification.json'
        self.phase = 'fresh-runtime-before'
        runtime_script = SOURCE / 'check-cleanup-live5.py'
        runtime_out = self.invoke('runtime-before', ['python3', str(runtime_script),
            '--phase', 'before', '--platform-receipt', platform_before], 600, 'prepare', runtime_script)
        runtime_name = runtime_out['receipt']
        self.record_receipt(WINDOW, runtime_name, 'lvms-ha-cleanup-runtime-v1', 'Observed')

        self.phase = 'readers-preview'
        readers_script = SOURCE / 'create-cleanup-readers5.py'
        preview_out = self.invoke('readers-preview', ['python3', str(readers_script),
            '--runtime-receipt', runtime_name], 180, 'prepare', readers_script)
        preview_name = preview_out['preview']
        preview = self.record_receipt(WINDOW, preview_name,
                                      'lvms05-supplemental-readers-preview-v1')
        window_guard(self.window, 'prepare'); resource_guard(self.window)
        require(not (WINDOW / 'cleanup05-readers-apply-intent.json').exists(),
                'Reader one-shot intent exists; no reader apply replay')
        apply_out = self.invoke('readers-apply', ['python3', str(readers_script),
            '--runtime-receipt', runtime_name, '--apply', '--preview', preview_name],
            180, 'mutation', readers_script)
        created = read_json(WINDOW / 'cleanup05-readers-created.json')
        expected_uids = {}
        for index, name in enumerate(created['created'], 1):
            applied_pod = read_json(WINDOW / f'cleanup05-reader-{index}-apply.stdout')
            require(applied_pod.get('kind') == 'Pod' and applied_pod.get('metadata', {}).get('name') == name and
                    applied_pod.get('metadata', {}).get('uid'),
                    'One-shot reader create output does not bind exact Pod name/UID')
            expected_uids[name] = applied_pod['metadata']['uid']
        self.receipts.append({'filename': str((WINDOW/'cleanup05-readers-created.json').relative_to(BASE)),
                              'sha256': file_sha(WINDOW/'cleanup05-readers-created.json'),
                              'schema': None, 'assessment': apply_out.get('assessment')})
        self.save()
        self.phase = 'readers-ready'
        self.wait_readers_ready(created['created'], preview, expected_uids)

        # The reader wait may outlive the runtime's five-minute freshness window.
        # Re-capture platform and runtime once now; this also feeds fresh boot IDs to mint.
        platform_script = FROZEN.parent / 'case-post-v6' / 'lvms_platform_capture.py'
        platform_before = self.invoke('platform-before-readonly', ['python3', str(platform_script),
            '--state-dir', str(BASE), '--expected-nodes', '3', '--phase',
            'lvms-cleanup05-before', '--require-ha'], 420, 'prepare', platform_script)
        platform_before_path = Path(platform_before['snapshot'])
        self.record_receipt(BASE, platform_before_path.name + '-qualification.json')
        runtime_out = self.invoke('runtime-before-readonly', ['python3', str(runtime_script),
            '--phase', 'before', '--platform-receipt', platform_before_path.name + '-qualification.json'],
            600, 'prepare', runtime_script)
        runtime_name = runtime_out['receipt']
        self.record_receipt(WINDOW, runtime_name, 'lvms-ha-cleanup-runtime-v1', 'Observed')

        self.phase = 'pre-cleanup-readonly-evidence'
        orig_script = SOURCE / 'check-cleanup-original-data5.py'
        orig_out = self.invoke('original-data-before', ['python3', str(orig_script),
            '--phase', 'before'], 420, 'prepare', orig_script)
        original_name = orig_out['receipt']
        self.record_receipt(BASE, original_name, 'lvms-postcase-original-data-v1', 'Observed')
        added_script = SOURCE / 'check-cleanup-added-readonly5.py'
        added_out = self.invoke('added-ro-before', ['python3', str(added_script),
            '--phase', 'before'], 420, 'prepare', added_script)
        added_name = added_out['receipt']
        self.record_receipt(WINDOW, added_name, expected_assessment='Observed')
        runtime_value = read_json(WINDOW / runtime_name)
        runtime_age = (now() - parse_time(runtime_value['observed_utc'])).total_seconds()
        if not (0 <= runtime_age <= 180):
            platform_script = FROZEN.parent / 'case-post-v6' / 'lvms_platform_capture.py'
            fresh = self.invoke('platform-before-continuity', ['python3', str(platform_script),
                '--state-dir', str(BASE), '--expected-nodes', '3', '--phase',
                'lvms-cleanup05-continuity-refresh', '--require-ha'], 420, 'prepare', platform_script)
            fresh_path = Path(fresh['snapshot'])
            self.record_receipt(BASE, fresh_path.name + '-qualification.json')
            runtime_out = self.invoke('runtime-before-continuity', ['python3', str(runtime_script),
                '--phase', 'before', '--platform-receipt', fresh_path.name + '-qualification.json'],
                600, 'prepare', runtime_script)
            runtime_name = runtime_out['receipt']
            self.record_receipt(WINDOW, runtime_name, 'lvms-ha-cleanup-runtime-v1', 'Observed')
        self.phase = 'minting-fresh-continuity'
        mint_script = SOURCE / 'mint-cleanup-continuity5.py'
        minted = self.invoke('mint-continuity', ['python3', str(mint_script),
            '--runtime-receipt', runtime_name, '--original-receipt', original_name,
            '--added-receipt', added_name], 120, 'prepare', mint_script)
        continuity_name = minted['receipt']
        self.record_receipt(WINDOW, continuity_name, 'lvms05-cleanup-continuity-v1')

        self.phase = 'cleanup-preview'
        successor = SOURCE / 'lvms03_cleanup_successor_window05.py'
        successor_args = ['python3', str(successor), '--state-dir', str(BASE),
            '--window-dir', str(WINDOW), '--continuity-receipt', continuity_name,
            '--supplemental-receipt', 'lvms03-supplemental-offline-followup-v1.json',
            '--source-dir', str(FROZEN)]
        cleanup_preview = self.invoke('cleanup-preview', successor_args, 600, 'prepare', successor)
        preview_name = cleanup_preview['preview_filename']
        self.record_receipt(WINDOW, preview_name, 'lvms05-cleanup-preview-v1')
        window_guard(self.window, 'prepare'); resource_guard(self.window)
        apply_intent = WINDOW / 'lvms03-cleanup-successor05-apply-intent.json'
        require(not apply_intent.exists(), 'Cleanup one-shot apply intent exists; no replay')
        self.phase = 'cleanup-apply'
        applied = self.invoke('cleanup-apply', successor_args + ['--apply', '--preview', preview_name],
                              600, 'mutation', successor)
        require(applied.get('assessment') == 'CleanupApplied' and
                applied.get('original_spec_restored') is True,
                'Cleanup successor did not confirm exact one-shot patch/readback')

        self.poll_restored_cluster()
        self.phase = 'fresh-platform-after'
        platform_script = FROZEN.parent / 'case-post-v6' / 'lvms_platform_capture.py'
        fresh_platform = self.invoke('platform-after', ['python3', str(platform_script),
            '--state-dir', str(BASE), '--expected-nodes', '3', '--phase',
            'lvms-cleanup05-after', '--require-ha'], 420, 'after', platform_script)
        platform_path = Path(fresh_platform['snapshot'])
        require(platform_path.parent == BASE, 'Fresh platform receipt is not directly under the state root')
        self.record_receipt(BASE, platform_path.name + '-qualification.json')

        self.phase = 'post-cleanup-observations'
        runtime_after = self.invoke('runtime-after', ['python3', str(runtime_script),
            '--phase', 'after', '--platform-receipt', platform_path.name + '-qualification.json'],
            600, 'after', runtime_script)
        self.record_receipt(WINDOW, runtime_after['receipt'], 'lvms-ha-cleanup-runtime-v1', 'Observed')
        orig_after = self.invoke('original-data-after', ['python3', str(orig_script),
            '--phase', 'after'], 420, 'after', orig_script)
        self.record_receipt(BASE, orig_after['receipt'], 'lvms-postcase-original-data-v1', 'Observed')
        added_after = self.invoke('added-ro-after', ['python3', str(added_script),
            '--phase', 'after'], 420, 'after', added_script)
        self.record_receipt(WINDOW, added_after['receipt'], expected_assessment='Observed')

        self.phase = 'complete'
        outcome = {'schema': 'lvms05-supplemental-parent-outcome-v1', 'assessment': 'SupplementalCleanupObserved',
                   'run': self.window['run'], 'window_id': self.window['window_id'],
                   'window_sha256': file_sha(WINDOW/'window.json'),
                   'original_lvms03_assessment': 'Blocked',
                   'original_coordinator_assessment': 'Blocked',
                   'original_coordinator_result_sha256': self.supplemental_binding['old_result_sha256'],
                   'original_window05_outcome_sha256': self.supplemental_binding['old_outcome_sha256'],
                   'original_failure_interpretation': self.supplemental_binding['original_failure_interpretation'],
                   'cleanup_assessment': 'SupplementalCleanupObserved', 'original_spec_restored': True,
                   'pre_cleanup_readers': created['created'], 'receipts': self.receipts,
                   'steps': self.steps, 'sources': self.sources,
                   'completed_utc': now().isoformat(),
                   'timing_verdict': 'Not graded'}
        with OUTCOME.open('x') as stream:
            json.dump(outcome, stream, indent=2, sort_keys=True)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        self.finish('SupplementalCleanupObserved', 0)


def main() -> int:
    coordinator = None
    try:
        coordinator = Coordinator()
        coordinator.run()
        print(json.dumps({'assessment': 'SupplementalCleanupObserved', 'result': str(RESULT),
                          'outcome': str(OUTCOME)}))
        return 0
    except Exception as exc:
        error = f'{type(exc).__name__}: {exc}'
        if coordinator is not None:
            coordinator.finish('Blocked', 2, error)
            if not OUTCOME.exists():
                outcome = {'schema': 'lvms05-supplemental-parent-outcome-v1', 'assessment': 'Blocked',
                    'run': coordinator.window.get('run'), 'window_id': coordinator.window.get('window_id'),
                    'window_sha256': file_sha(WINDOW/'window.json'),
                    'original_lvms03_assessment': 'Blocked',
                    'original_coordinator_assessment': 'Blocked',
                    'original_coordinator_result_sha256': coordinator.supplemental_binding['old_result_sha256'],
                    'original_window05_outcome_sha256': coordinator.supplemental_binding['old_outcome_sha256'],
                    'original_failure_interpretation': coordinator.supplemental_binding['original_failure_interpretation'],
                    'cleanup_assessment': 'Blocked', 'phase': coordinator.phase,
                    'reason': error, 'receipts': coordinator.receipts, 'steps': coordinator.steps,
                    'sources': coordinator.sources, 'updated_utc': now().isoformat(),
                    'timing_verdict': 'Not graded'}
                with OUTCOME.open('x') as stream:
                    json.dump(outcome, stream, indent=2, sort_keys=True)
                    stream.write('\n')
        elif EXEC.is_dir() and not RESULT.exists():
            atomic_json(EXEC/'latest.json', {'schema': 'lvms05-supplemental-cleanup-execution-v1',
                'assessment': 'Blocked', 'original_lvms03_assessment': 'Blocked',
                'updated_utc': now().isoformat(), 'error': error,
                'traceback': traceback.format_exc()})
            atomic_json(RESULT, {'schema': 'lvms05-supplemental-cleanup-execution-v1',
                'assessment': 'Blocked', 'exit': 2, 'original_lvms03_assessment': 'Blocked',
                'updated_utc': now().isoformat(), 'error': error,
                'traceback': traceback.format_exc()})
        print(json.dumps({'assessment': 'Blocked', 'error': error}), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
