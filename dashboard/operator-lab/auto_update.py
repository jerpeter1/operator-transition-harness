#!/usr/bin/env python3
"""Publish allowlisted observations without an agent or source deployment.

Runs once per launchd interval. It never starts compute or changes the cluster.
Credentials stay in an ignored mode-0600 file, never in the payload or logs.
"""
import argparse
import copy
import datetime as dt
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import tempfile
import urllib.error
import urllib.request

import monitor
import review_contract


def timestamp(value):
    return monitor._utc(value, 'evidence time')


def count(value):
    if type(value) is not int or value < 0:
        raise ValueError('Invalid count')
    return value


def evidence(run):
    """Independent receipt allowlist; never redate the reviewed checkpoint."""
    output, errors = {}, []
    names = {'topology': 'topology-completion-verified.json',
             'drift': 'gitops-02-result.json', 'http': 'http-current-summary.json',
             'ha': 'gitops-03-result.json'}
    for kind, name in names.items():
        path = run / name
        if not path.exists():
            continue
        try:
            x = json.loads(path.read_text())
            if kind == 'topology':
                elapsed = (timestamp(x['converged_utc']) - timestamp(x['confirmed_utc'])).total_seconds()
                assert x['status'] == 'Observed within original convergence deadline'
                assert x['within_original_1800_second_limit'] is True and 0 < elapsed <= 1800
                assert abs(elapsed - x['elapsed_seconds']) < .001
                assert timestamp(x['verified_utc']) >= timestamp(x['converged_utc'])
                assert x['interventions_during_topology'] == []
                assert 'Not established' in x['full_GITOPS_01_status']
                c = x['cco_completion']
                assert c['verified'] is True
                for key in ('controlPlaneTopology', 'infrastructureTopology'):
                    assert c[key] == {'spec': 'HighlyAvailable', 'status': 'HighlyAvailable'}
                for key, status in [('TopologyTransitionControllerUpgradeable', 'True'),
                                    ('TopologyTransitionControllerProgressing', 'False')]:
                    assert c['configOperatorConfig'][key] == {'status': status, 'reason': 'TopologyTransitionComplete'}
                output[kind] = {'origin_run': run.name, 'observed_at': x['verified_utc'], 'elapsed_seconds': elapsed,
                                'confirmed_at': x['confirmed_utc'], 'converged_at': x['converged_utc']}
            elif kind == 'drift':
                assert x['case'] == 'GITOPS-02' and x['status'] == 'Observed'
                assert x['outcome'] == 'AutomatedDriftRestored' and x['blockers'] == []
                assert x['deadline_pass_claimed'] is False and x['outage_sla_claimed'] is False
                elapsed = (timestamp(x['restored_utc']) - timestamp(x['drift_observed_utc'])).total_seconds()
                assert elapsed >= 0 and abs(elapsed - x['restoration_elapsed_seconds']) < .001
                output[kind] = {'origin_run': run.name, 'observed_at': x['restored_utc'], 'elapsed_seconds': elapsed}
            elif kind == 'http':
                samples, good, bad, missing = [count(x[k]) for k in (
                    'samples', 'successful_samples', 'failed_samples', 'missing_slots_through_last_sample')]
                assert samples == good + bad and x['availability'].startswith('Not graded')
                assert timestamp(x['started_utc']) <= timestamp(x['last_sample_finished_utc']) <= timestamp(x['observed_utc'])
                assert type(x['planned_window_complete']) is bool
                output[kind] = {'origin_run': run.name, 'observed_at': x['observed_utc'], 'samples': samples,
                                'successful_samples': good, 'failed_samples': bad, 'missed_slots': missing,
                                'last_sample_at': x['last_sample_finished_utc'],
                                'planned_window_complete': x['planned_window_complete']}
            else:
                assert x['case'] == 'GITOPS-03' and x['status'] == 'Observed expected HA behavior'
                assert x['failures'] == [] and x['availability_verdict'] == 'Not graded'
                # Reuse the existing offline evaluator, including exact ownership,
                # anti-affinity, selectors and Application checks, before summarizing.
                evaluator = run.parents[2] / 'repos/transition-readiness/lab/check-gitops-ha.py'
                spec = importlib.util.spec_from_file_location('ha_evaluator', evaluator)
                module = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(module)
                record = json.loads((run / 'gitops-03-evidence.json').read_text())
                assert module.evaluate(record) == x
                observed = record['capture_finished_utc']
                timestamp(observed)
                output[kind] = {'origin_run': run.name, 'observed_at': observed,
                                'redis_replicas': 3, 'redis_hosts': 3, 'proxy_replicas': 3}
            assert timestamp(output[kind]['observed_at']) <= dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=60)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, AssertionError):
            output.pop(kind, None)
            errors.append(kind)
    return output, errors


def collect(base, run, previous=None, active_run=None, project_root=None, bundled_review=None, server_review=None):
    data = copy.deepcopy(base)
    observed, errors = evidence(run)
    # Retain a prior validated section on incomplete/invalid writes. Do not turn
    # the retained observation into a new claim by advancing its timestamp.
    prior = (previous or {}).get('automatic', {}).get('observations', {})
    for kind in prior:
        if kind not in observed:
            retained = copy.deepcopy(prior[kind])
            retained.setdefault('origin_run', 'gitops-resume-20261112')
            observed[kind] = retained
    # The reviewed record is authoritative and survives every collector refresh.
    if bundled_review is None:
        bundled_review = review_contract.load_review(monitor.ROOT / 'dist/review.json')
    previous_review = (previous or {}).get('review')
    local_review = review_contract.effective_review(bundled_review, previous_review)
    data['review'] = review_contract.effective_review(local_review, server_review)
    data = monitor.refresh_host(data)
    project_root = Path(project_root) if project_root is not None else run.parent
    prior_lvms = (previous or {}).get('lvms', base.get('lvms'))
    try:
        lvms = monitor.read_summary(project_root)
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        lvms = None
        errors.append('lvms')
        data['lvms_unavailable'] = True
    else:
        data['lvms_unavailable'] = False
    if lvms is not None:
        data['lvms'] = lvms
    elif prior_lvms is not None:
        data['lvms'] = copy.deepcopy(prior_lvms)
    if active_run is not None:
        data['active_attempt'] = monitor.active_attempt_record(active_run)
    data['mode'] = 'automatic-feed'
    data['generated_at'] = monitor.now()
    data['automatic'] = {'collected_at': data['generated_at'], 'interval_seconds': 120,
                         'observations': observed, 'invalid_sections': errors}
    if data.get('review') is not None:
        # A reviewed status is an observation envelope, not a copy of the old
        # narrative document. Collector-owned sections are explicitly allowlisted.
        allowed = {'schema_version', 'revision', 'generated_at', 'mode', 'review',
                   'host', 'automatic', 'lvms', 'lvms_unavailable', 'active_attempt',
                   'tasks', 'jira', 'operators', 'transitions'}
        data = {key: copy.deepcopy(value) for key, value in data.items() if key in allowed}
    data['revision'] = monitor.revision(data)
    return data


def atomic_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, prefix='.' + path.name)
    try:
        with os.fdopen(fd, 'w') as stream:
            json.dump(data, stream, indent=2)
            stream.write('\n')
        os.replace(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def fetch_effective_review(config):
    """Read the server's effective review before any status publication."""
    url = config['url']
    if url != 'https://operator-lab-progress.red-hat-ente-1378.chatgpt.site':
        raise ValueError('Unrecognized destination')
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    opener = urllib.request.build_opener(NoRedirect)
    request = urllib.request.Request(url + '/review.json', headers={
        'OAI-Sites-Authorization': 'Bearer ' + config['site_token']})
    try:
        with opener.open(request, timeout=30) as response:
            return review_contract.validate_review(json.load(response))
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return None
        raise


def publish(data, config):
    url = config['url']
    if url != 'https://operator-lab-progress.red-hat-ente-1378.chatgpt.site':
        raise ValueError('Unrecognized destination')
    # No redirect handling: credentials must never follow a redirect elsewhere.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    opener = urllib.request.build_opener(NoRedirect)
    headers = {'Content-Type': 'application/json', 'Authorization': 'Bearer ' + config['write_token'],
               'OAI-Sites-Authorization': 'Bearer ' + config['site_token']}
    request = urllib.request.Request(url + '/api/status', json.dumps(data).encode(), headers, method='PUT')
    with opener.open(request, timeout=30) as response:
        receipt = json.load(response)
        if not isinstance(receipt, dict) or receipt.get('revision') != data['revision']:
            raise ValueError('PUT receipt revision mismatch')
    request = urllib.request.Request(url + '/api/status', headers={'OAI-Sites-Authorization': headers['OAI-Sites-Authorization']})
    with opener.open(request, timeout=30) as response:
        receipt = json.load(response)
        if (not isinstance(receipt, dict) or receipt.get('revision') != data['revision'] or
                receipt.get('review') != data['review']):
            raise ValueError('Published status read-back mismatch')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-root', type=Path, required=True)
    parser.add_argument('--config', type=Path, required=True)
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    private = args.project_root / 'lab/private/dashboard-updater'
    private.mkdir(parents=True, exist_ok=True)
    with (private / 'update.lock').open('w') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        if args.config.stat().st_mode & 0o077:
            raise ValueError('Updater credentials must be mode 0600')
        config = json.loads(args.config.read_text())
        run = args.project_root / config['run_directory']
        private_root = (args.project_root / 'lab/private').resolve()
        if not run.resolve().is_relative_to(private_root):
            raise ValueError('Evidence must stay under lab/private')
        active_run = None
        if 'active_directory' in config:
            active_directory = config['active_directory']
            if not isinstance(active_directory, str) or not active_directory:
                raise ValueError('Active evidence directory must be a private path')
            active_run = (args.project_root / active_directory).resolve()
            if active_run == private_root or not active_run.is_relative_to(private_root):
                raise ValueError('Active evidence must stay under lab/private')
        collector = run / 'summarize-active-http.py'
        if config.get('refresh_http') and collector.exists():
            # Read-only owned probe query; failure leaves dated evidence intact.
            try:
                subprocess.run([os.sys.executable, str(collector)], cwd=run,
                               capture_output=True, timeout=65, check=True)
            except (OSError, subprocess.SubprocessError):
                pass
        previous_path = private / 'last-published.json'
        previous = json.loads(previous_path.read_text()) if previous_path.exists() else None
        base = json.loads((monitor.ROOT / 'dist/status.json').read_text())
        server_review = fetch_effective_review(config)
        data = collect(base, run, previous, active_run, args.project_root,
                       server_review=server_review)
        # Jira states are independent observations and do not change verdicts.
        jira_at = (previous or {}).get('jira', {}).get('observed_at')
        if not jira_at or (timestamp(data['generated_at']) - timestamp(jira_at)).total_seconds() >= 900:
            data['jira'], data['tasks'] = monitor.jira_statuses(previous or base)
        elif previous:
            data['jira'], data['tasks'] = previous['jira'], previous['tasks']
        data['revision'] = monitor.revision(data)
        if not args.dry_run:
            publish(data, config)
            atomic_json(previous_path, data)
        atomic_json(private / 'latest-attempt.json', {'observed_at': monitor.now(),
                    'published_and_read_back': not args.dry_run, 'revision': data['revision'],
                    'invalid_sections': data['automatic']['invalid_sections']})
        print('Dashboard record verified.' if not args.dry_run else 'Dashboard collection checked; no publication.')


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        # Never log request headers, config contents, or private evidence.
        code = getattr(error, 'code', None)
        print('Dashboard update failed (' + type(error).__name__ +
              (', HTTP ' + str(code) if type(code) is int else '') +
              '); last published evidence retained.', flush=True)
        raise SystemExit(1)
