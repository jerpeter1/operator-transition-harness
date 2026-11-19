"""Bounded, one-shot coordinator for the Window08 cleanup transaction.

This program is copied to case-window-08/cleanup08-execution/worker.py by the
window launcher. It uses only the reviewed adjacent cleanup-source-v1 programs
and records every subprocess input, output, source hash, and result receipt.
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

# Window08 300-GiB growth gate — must be present before any live mutation; not a separate previous boot
GROWTH_RECEIPT = 'lvms-retained-pool-growth-window08-receipt.json'
GROWTH_HOST_BOOT = '1ee01b00-bae0-447d-92fb-f916ba41cfb1'
def _require_growth_gate():
    p = BASE / GROWTH_RECEIPT if 'BASE' in globals() else Path('/home/ec2-user/lvms-full-20261116-policy1') / GROWTH_RECEIPT
    if not p.is_file() or p.is_symlink():
        raise ValueError('Window08 growth receipt missing: ' + GROWTH_RECEIPT)
    import json as _js
    r = _js.loads(p.read_bytes())
    if r.get('host_boot_id') != GROWTH_HOST_BOOT or r.get('new_size_gib') != 300 or r.get('old_size_gib') != 200:
        raise ValueError('Window08 growth receipt must bind 200→300 on host ' + GROWTH_HOST_BOOT + ' (same as current Window08 boot)')
    # Also require closed unqualified Window07 epoch still pinned
    q = (BASE / 'lvms-policy-run-20261116/closed-window07-inputs-v1.json') if 'BASE' in globals() else None
    if q is not None and q.is_file():
        import hashlib as _hl
        if _hl.sha256(q.read_bytes()).hexdigest() != 'e69c594d0fdfbdb071267469a0f9fefbf6b068bfd0652c8d8ec37e72c1c59f6b':
            raise ValueError('Closed Window07 inputs hash changed for Window08')

BASE = Path('/home/ec2-user/lvms-full-20261116-policy1')
WINDOW = BASE / 'case-window-08'
EXEC = WINDOW / 'cleanup08-execution'
SOURCE = WINDOW / 'cleanup-source-v1'
FROZEN = BASE / 'case-negative-window03-v3'
OUTCOME = BASE / 'lvms03-window08-outcome.json'
RESULT = EXEC / 'result.json'
POLL_SECONDS = 5
REQUIRED = {
    'lvms03_cleanup_successor_window08.py', 'lvms03_supplemental_offline.py',
    'lvms_resume_guest_map.py', 'check-cleanup-live8.py',
    'create-cleanup-readers8.py', 'check-cleanup-original-data8.py',
    'check-cleanup-added-readonly8.py', 'mint-cleanup-continuity8.py',
    'cleanup-recovery8.py', 'cleanup-coordinator8.py',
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
    copied_worker = EXEC / 'worker.py'
    if copied_worker.exists():
        require(file_sha(copied_worker) == checked['cleanup-coordinator8.py'],
                'Running coordinator copy differs from the reviewed adjacent source')
    return {'manifest_sha256': sha(raw), 'files_sha256': checked,
            'frozen_manifest_sha256': file_sha(frozen_manifest)}


def window_guard(window: dict, phase: str, reserve_seconds: int = 0) -> None:
    require(Path('/proc/sys/kernel/random/boot_id').read_text().strip() == window['host_boot_id'],
            'Current host boot differs from the reviewed Window08 host boot')
    stamp = now()
    if phase == 'prepare':
        require(stamp < parse_time(window['preparation_cutoff_utc']),
                'Window08 preparation cutoff reached')
    elif phase == 'mutation':
        require((parse_time(window['preparation_cutoff_utc']) - stamp).total_seconds() >= 375,
                'Mutation lacks the protected six-minute stop reserve plus fifteen seconds')
    elif phase == 'after':
        cutoff = parse_time(window['deadline_utc']) - dt.timedelta(minutes=10)
        require((cutoff - stamp).total_seconds() >= reserve_seconds,
                'Window08 protected read-only aftercheck cutoff/reserve reached')
    elif phase == 'deadline':
        require(stamp < parse_time(window['deadline_utc']), 'Window08 deadline reached')
    else:
        raise ValueError('Unknown phase guard')


def resource_guard(window: dict) -> dict:
    """Fail closed on a missing/stale sample, a floor breach, or an OOM delta."""
    breach_files = list(WINDOW.glob('resource-observer-*/resource-floor-breach.json'))
    require(not breach_files, 'Resource observer recorded a host-floor breach')
    candidates = sorted(WINDOW.glob('resource-observer-*/resource-latest.json'),
                        key=lambda p: p.stat().st_mtime, reverse=True)
    require(bool(candidates), 'No Window08 resource observation is available')
    sample_path = candidates[0]
    sample = read_json(sample_path)
    observed = parse_time(sample['observed_utc'])
    age = (now() - observed).total_seconds()
    require(0 <= age <= 120, 'Latest Window08 resource observation is stale')
    require(sample.get('host_boot_id') == window['host_boot_id'] and
            sample.get('pool_identity_verified') is True and
            sample.get('host_floor_breached') is False and
            sample.get('host_oom_kill_delta_since_sampling_start') == 0 and
            sample.get('host_available_mib', 0) >= 4096 and
            sample.get('host_free_gib', 0) >= 40 and sample.get('pool_free_gib', 0) >= 40,
            'Latest Window08 resource observation failed a protected floor')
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
                self.window.get('window_id') == 'case-window-08' and
                self.window.get('run') == 'lvms-full-20261116-policy1',
                'Unexpected Window08 identity')
        self.sources = source_snapshot(self.window)
        self.steps = []
        self.receipts = []
        self.phase = 'initializing'
        self.started = now().isoformat()
        self.plan = read_json(BASE / 'plan.json')
        self.intent = read_json(BASE / 'lvms03-start-intent.json')

    def snapshot(self, assessment='Running', error=None, exit_code=None):
        value = {'schema': 'lvms03-window08-cleanup-execution-v1',
                 'assessment': assessment, 'phase': self.phase,
                 'stage': self.phase,
                 'started_utc': self.started, 'updated_utc': now().isoformat(),
                 'window_sha256': file_sha(WINDOW / 'window.json'),
                 'window_id': self.window['window_id'], 'run': self.window['run'],
                 'original_lvms03_assessment': 'Blocked',
                 'original_blocked_result_sha256': file_sha(BASE / 'lvms03-case-result-20261117T025309132797Z.json'),
                 'sources': self.sources, 'steps': self.steps, 'receipts': self.receipts}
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
        recovery = SOURCE / 'cleanup-recovery8.py'
        require(launch.get('source_filename') == 'cleanup-recovery8.py' and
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
                            receipt = {'schema': 'lvms07-cleanup-readers-ready-v1',
                                       'assessment': 'Observed', 'observed_utc': now().isoformat(),
                                       'window_sha256': file_sha(WINDOW / 'window.json'),
                                       'pods': selected}
                            path = WINDOW / 'cleanup08-readers-ready.json'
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
                    receipt = {'schema': 'lvms07-cleanup-restored-cluster-v1',
                               'assessment': 'Observed', 'observed_utc': now().isoformat(),
                               'uid': cluster['metadata']['uid'], 'spec': cluster['spec'],
                               'state': cluster['status']['state'],
                               'conditions': cluster['status']['conditions'],
                               'raw_sha256': file_sha(out)}
                    path = WINDOW / 'cleanup08-restored-cluster.json'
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
        require(not RESULT.exists() and not (WINDOW / 'cleanup08-readers-apply-intent.json').exists(),
                'Coordinator/reader one-shot marker exists; refusing replay')
        self.phase = 'awaiting-qualified-ha'
        self.save()
        ha = self.wait_recovery()
        platform_before = ha['platform_receipt']
        old_platform = read_json(BASE / platform_before)
        age = (now() - parse_time(old_platform['observed_utc'])).total_seconds()
        if not (0 <= age <= 180):
            platform_script = FROZEN.parent / 'case-post-v6' / 'lvms_platform_capture.py'
            fresh = self.invoke('platform-before-runtime', ['python3', str(platform_script),
                '--state-dir', str(BASE), '--expected-nodes', '3', '--phase',
                'lvms-cleanup08-recovery-refresh', '--require-ha'], 420, 'prepare', platform_script)
            fresh_path = Path(fresh['snapshot'])
            self.record_receipt(BASE, fresh_path.name + '-qualification.json')
            platform_before = fresh_path.name + '-qualification.json'
        self.phase = 'fresh-runtime-before'
        runtime_script = SOURCE / 'check-cleanup-live8.py'
        runtime_out = self.invoke('runtime-before', ['python3', str(runtime_script),
            '--phase', 'before', '--platform-receipt', platform_before], 600, 'prepare', runtime_script)
        runtime_name = runtime_out['receipt']
        self.record_receipt(WINDOW, runtime_name, 'lvms-ha-cleanup-runtime-v1', 'Observed')

        self.phase = 'readers-preview'
        readers_script = SOURCE / 'create-cleanup-readers8.py'
        preview_out = self.invoke('readers-preview', ['python3', str(readers_script),
            '--runtime-receipt', runtime_name], 180, 'prepare', readers_script)
        preview_name = preview_out['preview']
        preview = self.record_receipt(WINDOW, preview_name,
                                      'lvms08-supplemental-readers-preview-v1')
        window_guard(self.window, 'prepare'); resource_guard(self.window)
        require(not (WINDOW / 'cleanup08-readers-apply-intent.json').exists(),
                'Reader one-shot intent exists; no reader apply replay')
        apply_out = self.invoke('readers-apply', ['python3', str(readers_script),
            '--runtime-receipt', runtime_name, '--apply', '--preview', preview_name],
            180, 'mutation', readers_script)
        created = read_json(WINDOW / 'cleanup08-readers-created.json')
        expected_uids = {}
        for index, name in enumerate(created['created'], 1):
            applied_pod = read_json(WINDOW / f'cleanup08-reader-{index}-apply.stdout')
            require(applied_pod.get('kind') == 'Pod' and applied_pod.get('metadata', {}).get('name') == name and
                    applied_pod.get('metadata', {}).get('uid'),
                    'One-shot reader create output does not bind exact Pod name/UID')
            expected_uids[name] = applied_pod['metadata']['uid']
        self.receipts.append({'filename': str((WINDOW/'cleanup08-readers-created.json').relative_to(BASE)),
                              'sha256': file_sha(WINDOW/'cleanup08-readers-created.json'),
                              'schema': None, 'assessment': apply_out.get('assessment')})
        self.save()
        self.phase = 'readers-ready'
        self.wait_readers_ready(created['created'], preview, expected_uids)

        # The reader wait may outlive the runtime's five-minute freshness window.
        # Re-capture platform and runtime once now; this also feeds fresh boot IDs to mint.
        platform_script = FROZEN.parent / 'case-post-v6' / 'lvms_platform_capture.py'
        platform_before = self.invoke('platform-before-readonly', ['python3', str(platform_script),
            '--state-dir', str(BASE), '--expected-nodes', '3', '--phase',
            'lvms-cleanup08-before', '--require-ha'], 420, 'prepare', platform_script)
        platform_before_path = Path(platform_before['snapshot'])
        self.record_receipt(BASE, platform_before_path.name + '-qualification.json')
        runtime_out = self.invoke('runtime-before-readonly', ['python3', str(runtime_script),
            '--phase', 'before', '--platform-receipt', platform_before_path.name + '-qualification.json'],
            600, 'prepare', runtime_script)
        runtime_name = runtime_out['receipt']
        self.record_receipt(WINDOW, runtime_name, 'lvms-ha-cleanup-runtime-v1', 'Observed')

        self.phase = 'pre-cleanup-readonly-evidence'
        orig_script = SOURCE / 'check-cleanup-original-data8.py'
        orig_out = self.invoke('original-data-before', ['python3', str(orig_script),
            '--phase', 'before'], 420, 'prepare', orig_script)
        original_name = orig_out['receipt']
        self.record_receipt(BASE, original_name, 'lvms-postcase-original-data-v1', 'Observed')
        added_script = SOURCE / 'check-cleanup-added-readonly8.py'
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
                'lvms-cleanup08-continuity-refresh', '--require-ha'], 420, 'prepare', platform_script)
            fresh_path = Path(fresh['snapshot'])
            self.record_receipt(BASE, fresh_path.name + '-qualification.json')
            runtime_out = self.invoke('runtime-before-continuity', ['python3', str(runtime_script),
                '--phase', 'before', '--platform-receipt', fresh_path.name + '-qualification.json'],
                600, 'prepare', runtime_script)
            runtime_name = runtime_out['receipt']
            self.record_receipt(WINDOW, runtime_name, 'lvms-ha-cleanup-runtime-v1', 'Observed')
        self.phase = 'minting-fresh-continuity'
        mint_script = SOURCE / 'mint-cleanup-continuity8.py'
        minted = self.invoke('mint-continuity', ['python3', str(mint_script),
            '--runtime-receipt', runtime_name, '--original-receipt', original_name,
            '--added-receipt', added_name], 120, 'prepare', mint_script)
        continuity_name = minted['receipt']
        self.record_receipt(WINDOW, continuity_name, 'lvms08-cleanup-continuity-v1')

        self.phase = 'cleanup-preview'
        successor = SOURCE / 'lvms03_cleanup_successor_window08.py'
        successor_args = ['python3', str(successor), '--state-dir', str(BASE),
            '--window-dir', str(WINDOW), '--continuity-receipt', continuity_name,
            '--supplemental-receipt', 'lvms03-supplemental-offline-followup-v1.json',
            '--source-dir', str(FROZEN)]
        cleanup_preview = self.invoke('cleanup-preview', successor_args, 600, 'prepare', successor)
        preview_name = cleanup_preview['preview_filename']
        self.record_receipt(WINDOW, preview_name, 'lvms07-cleanup-preview-v1')
        window_guard(self.window, 'prepare'); resource_guard(self.window)
        apply_intent = WINDOW / 'lvms03-cleanup-successor08-apply-intent.json'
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
            'lvms-cleanup08-after', '--require-ha'], 420, 'after', platform_script)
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
        outcome = {'schema': 'lvms03-window08-outcome-v1', 'assessment': 'CleanupObserved',
                   'run': self.window['run'], 'window_id': self.window['window_id'],
                   'window_sha256': file_sha(WINDOW/'window.json'),
                   'original_lvms03_assessment': 'Blocked',
                   'original_blocked_result_sha256': file_sha(BASE/'lvms03-case-result-20261117T025309132797Z.json'),
                   'cleanup_assessment': 'CleanupObserved', 'original_spec_restored': True,
                   'pre_cleanup_readers': created['created'], 'receipts': self.receipts,
                   'steps': self.steps, 'sources': self.sources,
                   'completed_utc': now().isoformat(),
                   'timing_verdict': 'Not graded'}
        with OUTCOME.open('x') as stream:
            json.dump(outcome, stream, indent=2, sort_keys=True)
            stream.write('\n')
            stream.flush()
            os.fsync(stream.fileno())
        self.finish('CleanupObserved', 0)


def main() -> int:
    coordinator = None
    try:
        coordinator = Coordinator()
        coordinator.run()
        print(json.dumps({'assessment': 'CleanupObserved', 'result': str(RESULT),
                          'outcome': str(OUTCOME)}))
        return 0
    except Exception as exc:
        error = f'{type(exc).__name__}: {exc}'
        if coordinator is not None:
            coordinator.finish('Blocked', 2, error)
            if not OUTCOME.exists():
                outcome = {'schema': 'lvms03-window08-outcome-v1', 'assessment': 'Blocked',
                    'run': coordinator.window.get('run'), 'window_id': coordinator.window.get('window_id'),
                    'window_sha256': file_sha(WINDOW/'window.json'),
                    'original_lvms03_assessment': 'Blocked',
                    'original_blocked_result_sha256': file_sha(BASE/'lvms03-case-result-20261117T025309132797Z.json'),
                    'cleanup_assessment': 'Blocked', 'phase': coordinator.phase,
                    'reason': error, 'receipts': coordinator.receipts, 'steps': coordinator.steps,
                    'sources': coordinator.sources, 'updated_utc': now().isoformat(),
                    'timing_verdict': 'Not graded'}
                with OUTCOME.open('x') as stream:
                    json.dump(outcome, stream, indent=2, sort_keys=True)
                    stream.write('\n')
        elif EXEC.is_dir() and not RESULT.exists():
            atomic_json(EXEC/'latest.json', {'schema': 'lvms03-window08-cleanup-execution-v1',
                'assessment': 'Blocked', 'original_lvms03_assessment': 'Blocked',
                'updated_utc': now().isoformat(), 'error': error,
                'traceback': traceback.format_exc()})
            atomic_json(RESULT, {'schema': 'lvms03-window08-cleanup-execution-v1',
                'assessment': 'Blocked', 'exit': 2, 'original_lvms03_assessment': 'Blocked',
                'updated_utc': now().isoformat(), 'error': error,
                'traceback': traceback.format_exc()})
        print(json.dumps({'assessment': 'Blocked', 'error': error}), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
