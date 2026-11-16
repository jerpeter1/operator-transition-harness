#!/usr/bin/env python3
"""Launch once and inspect the original LVMS external observation on Linux.

No added-node, disk, CSR or topology mutation is performed. The fixed main clock
cannot be reset; preserve any launch intent when a result is uncertain.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import lvms_park_setup as park
from check_lvms_io_observation import evaluate
from lvms_observer_binding import bind_baseline, capture_process, validate_capture


def validate_launch(base, plan, receipt, timer, now):
    park.require(receipt.get('qualification_pass') is True and receipt.get('run') == plan['run'],
                 'Fresh primary setup qualification is required')
    age = (now - dt.datetime.fromisoformat(receipt['observed_utc'])).total_seconds()
    park.require(0 <= age <= 300, 'Primary setup qualification is stale')
    park.require(timer['remaining_seconds'] >= 10800 + 1200,
                 'Full natural observation plus parking reserve does not fit')
    for name in ('first-mutation.json', 'primary-observation-launch-intent.json',
                 'primary-observation.jsonl', 'primary-observation-contract.json'):
        park.require(not os.path.lexists(base / name), 'Existing main action; inspect instead of restarting: ' + name)
    return True


def contract_for(run, source_dir):
    sources = {n: hashlib.sha256((source_dir / n).read_bytes()).hexdigest()
               for n in ('lvms_io_observer.py', 'lvms_data_probe.py')}
    return {'run_id': run, 'duration_seconds': 10800, 'interval_seconds': 1,
            'timeout_seconds': 5, 'max_in_flight': 6, 'sequence_offset': 0,
            'observer_source_sha256': sources['lvms_io_observer.py'],
            'source_files_sha256': sources}


def archive(base, plan, output, through_sequence=None):
    oc = ['oc', '--kubeconfig=' + str(base / 'install/auth/kubeconfig'), '--request-timeout=20s']
    pods = park.json_command(oc + ['get', 'pods', '-n', 'operator-lab-lvms', '-o', 'json'])['items']
    selected = [p for p in pods if p['metadata'].get('labels', {}).get('app') == 'lvms-reader'
                and p['metadata']['labels'].get('operator-lab/run') == plan['run']
                and not p['metadata'].get('deletionTimestamp')]
    park.require(len(selected) == 1, 'Independent reader is ambiguous')
    pod = selected[0]
    park.require(pod['spec']['nodeName'] == 'master-0' and pod['status']['phase'] == 'Running',
                 'Independent reader is not running on the original node')
    container = pod['spec']['containers'][0]
    mount = next(m for m in container['volumeMounts'] if m['name'] == 'data')
    park.require(container['name'] == 'reader' and mount['mountPath'] == '/data' and mount['readOnly'] is True,
                 'Independent reader must retain its read-only data mount')
    prefix = oc + ['exec', '-n', 'operator-lab-lvms', pod['metadata']['name'], '-c', 'reader', '--', 'python3']
    proof = park.json_command(prefix + ['-c', "import json,os;print(json.dumps({'readonly':bool(os.statvfs('/data').f_flag & os.ST_RDONLY),'uid':os.getuid()}))"])
    park.require(proof['readonly'] is True and proof['uid'] > 0, 'Actual independent data mount is not read-only')
    command = prefix + ['/probe/lvms_record_archive.py', '--data-dir', '/data', '--run-id', plan['run']]
    if through_sequence is not None:
        command += ['--through-sequence', str(through_sequence)]
    raw = park.command(command, timeout=90).encode()
    fd = os.open(output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(raw); stream.flush(); os.fsync(stream.fileno())
    park.save_exclusive(output.with_suffix('.binding.json'), {'pod_uid': pod['metadata']['uid'],
        'readonly_mount': proof, 'archive_sha256': hashlib.sha256(raw).hexdigest()})
    return raw


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--action', choices=('start', 'baseline', 'final'), required=True)
    parser.add_argument('--setup-receipt')
    parser.add_argument('--window', type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    base = args.state_dir.resolve()
    plan = park.validate_plan(base, park.read_json(base / 'plan.json', 'Plan'))
    source_dir = Path(__file__).resolve().parent
    observation = base / 'primary-observation.jsonl'
    contract_path = base / 'primary-observation-contract.json'
    now = dt.datetime.now(dt.timezone.utc)
    if args.action == 'start':
        park.require(args.setup_receipt is not None and args.window is not None, '--setup-receipt and --window are required for launch')
        window_path = args.window.resolve()
        park.require(window_path.is_relative_to(base), 'Window must be in the same private run')
        window = park.read_json(window_path, 'Fresh cloud window')
        parking = dt.datetime.fromisoformat(window['parking_start_utc'])
        deadline = dt.datetime.fromisoformat(window['deadline_utc'])
        started = dt.datetime.fromisoformat(window['started_utc'])
        park.require(started <= now and parking <= started + dt.timedelta(minutes=210) and
                     parking < deadline <= started + dt.timedelta(minutes=225) and
                     (parking - now).total_seconds() >= 11100,
                     'Full observation does not fit before declared parking')
        import check_lvms_volume_identity as identity
        receipt, digest, capture_name = park.validate_setup_receipt(base, args.setup_receipt, plan['run'], now)
        timer = park.capture_timer(now, 12000)
        validate_launch(base, plan, receipt, timer, now)
        summary = park.validate_setup_identity(base, receipt, capture_name, identity)
        live = park.revalidate_live_identity(base, plan, summary, identity)
        future = [node[key] for node in plan['nodes'][1:]
                  for key in ('disk_path', 'nvram_path', 'media_path', 'serial_log')]
        future += [plan['pool_root'] + '/master-' + str(i) + '-lvms-data.qcow2' for i in (1,2)]
        probe = 'import json,os,sys;print(json.dumps({p:os.path.lexists(p) for p in json.loads(sys.argv[1])}))'
        absence = park.json_command(['sudo','python3','-c',probe,json.dumps(future)])
        park.require(set(absence) == set(future) and not any(absence.values()),
                     'Added-node resource or symlink exists before baseline')
        for name in park.domain_names(plan):
            park.require(park.domain_state(name) == ('running' if name == plan['nodes'][0]['name'] else 'shut off'),
                         'Unexpected guest power state before main observation')
        service = park.json_command(['oc', '--kubeconfig=' + str(base / 'install/auth/kubeconfig'),
            '--request-timeout=20s', 'get', 'service', 'lvms-io', '-n', 'operator-lab-lvms', '-o', 'json'])
        park.require(service['spec']['type'] == 'NodePort' and service['spec']['ports'][0]['nodePort'] == 30112 and
                     service['spec']['selector'] == {'app': 'lvms-io', 'operator-lab/run': plan['run']},
                     'Primary service origin or selector changed')
        contract = contract_for(plan['run'], source_dir)
        intent = {'at': now.isoformat(), 'setup_receipt_sha256': digest, 'live_identity': live,
                  'timer': timer, 'window': window, 'contract': contract, 'scope': 'Start original external observation only; no first mutation'}
        park.save_exclusive(base / 'primary-observation-launch-intent.json', intent)
        park.save_exclusive(contract_path, contract)
        command = [sys.executable, '-u', str(source_dir / 'lvms_io_observer.py'),
                   '--url', 'http://' + plan['nodes'][0]['ip'] + ':30112', '--run-id', plan['run'],
                   '--output', str(observation), '--duration', '10800', '--interval', '1',
                   '--timeout', '5', '--max-in-flight', '6', '--sequence-offset', '0']
        with (base / 'primary-observation.stdout').open('xb') as stdout, (base / 'primary-observation.stderr').open('xb') as stderr:
            proc = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=stdout, stderr=stderr, start_new_session=True)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if observation.exists() and observation.read_bytes().endswith(b'\n'):
                header = json.loads(observation.read_bytes().splitlines()[0])
                capture = capture_process(header, source_dir, observation)
                proof = validate_capture(contract, header, capture, source_dir, observation, dt.datetime.now(dt.timezone.utc))
                park.require(proof['pid'] == proc.pid, 'Launched observer process differs')
                park.save_exclusive(base / 'primary-observation-launch.json', {'at':dt.datetime.now(dt.timezone.utc).isoformat(), 'process':proof, 'command':command})
                print(json.dumps({'started':True, 'pid':proc.pid, 'duration_seconds':10800}));return
            park.require(proc.poll() is None, 'Original observer terminated; preserve launch evidence')
            time.sleep(0.1)
        raise ValueError('Observer launch uncertain; inspect original process, never restart')
    contract = park.read_json(contract_path, 'Main observation contract')
    park.require(contract == contract_for(plan['run'], source_dir), 'Main observation source or contract changed')
    stamp = now.strftime('%Y%m%dT%H%M%S%fZ')
    output = base / ('primary-' + args.action + '-archive-' + stamp + '.jsonl')
    raw = archive(base, plan, output, through_sequence=600 if args.action == 'baseline' else None)
    if args.action == 'baseline':
        result = bind_baseline(contract, observation, output, source_dir,
                               base / ('primary-baseline-binding-' + stamp + '.json'))
    else:
        result = evaluate(contract, observation.read_bytes(), raw)
        park.save_exclusive(base / ('primary-final-observation-' + stamp + '.json'), result)
    print(json.dumps(result))
    if result.get('assessment', result.get('baseline', {}).get('assessment')) != 'Observed':
        raise SystemExit(2)


if __name__ == '__main__':
    main()
