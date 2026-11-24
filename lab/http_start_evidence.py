#!/usr/bin/env python3
"""Resolve an actual launch result or a separately verified existing-worker recovery.

The original launch receipt is never rewritten. Recovery is restricted to the
known post-launch proof-import failure and is bound to immutable launch evidence,
an independently rechecked live worker, and the exact original header and clock.
"""
import argparse
import base64
import datetime as dt
import hashlib
import importlib
import inspect
import json
import math
import os
from pathlib import Path, PurePosixPath
import re
import sys

from observation_protocol import protocol_sha256, validate_header, validate_launch_budget

ACCEPTANCE = 'http-start-recovery-acceptance.json'
VERIFICATION = 'http-start-existing-worker-verification.json'
SNAPSHOT = 'source-revisions/before-http-recovery-support'
VERIFIER = 'source-revisions/http-start-existing-worker-verifier.py'


def require(value, message):
    if not value:
        raise ValueError(message)


def digest(value):
    return hashlib.sha256(value).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()


def raw(p, name):
    p = Path(p).resolve(strict=True)
    rel = PurePosixPath(name)
    require(not rel.is_absolute() and '..' not in rel.parts, 'Unsafe HTTP evidence path')
    path = p / name
    require(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(p),
            'HTTP evidence missing or unsafe: ' + name)
    st = path.stat()
    require(st.st_uid == os.getuid() and st.st_mode & 0o077 == 0,
            'HTTP evidence must remain owner-only: ' + name)
    return path.read_bytes()


def read(p, name):
    value = json.loads(raw(p, name))
    require(isinstance(value, dict), 'HTTP evidence must be an object: ' + name)
    return value


def aware(value):
    result = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    require(result.tzinfo is not None, 'HTTP evidence timestamp needs timezone')
    return result


def records(value):
    out = []
    for line in value.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            out.append(item)
    return out


def context(directory):
    p = Path(directory).resolve(strict=True)
    require(not Path(directory).is_symlink() and p.stat().st_uid == os.getuid()
            and p.stat().st_mode & 0o077 == 0, 'Unsafe HTTP run directory')
    binding = importlib.import_module('protocol_binding')
    protocol = binding.verify(p)
    require(protocol['run'] == p.name, 'HTTP evidence run differs')
    return p, protocol, read(p, 'http-start-receipt.json')


def check_proof(proof, protocol, fixture):
    require(isinstance(proof, dict) and type(proof.get('pid')) is int and proof['pid'] > 0,
            'HTTP worker identity missing')
    require(str(proof.get('proc_start_ticks', '')).isdigit(), 'HTTP worker start ticks missing')
    require(proof.get('observation_protocol_sha256') == protocol_sha256(protocol)
            and proof.get('duration_seconds') == protocol['duration_seconds']
            and proof.get('model') == 'fixed-cadence-bounded' and proof.get('max_in_flight') == 6,
            'HTTP worker declaration differs')
    require(proof.get('url') == fixture['url']
            and proof.get('expected_sha256') == fixture['expected_body_sha256'],
            'HTTP worker fixture differs')
    for key in ('probe_script_sha256', 'proc_cmdline_sha256'):
        require(isinstance(proof.get(key), str) and re.fullmatch('[0-9a-f]{64}', proof[key]),
                'HTTP worker source/argv digest missing')
    require(aware(proof['started_utc']) <= aware(proof['proof_observed_utc']),
            'HTTP worker proof predates its start')


def known_failure(receipt):
    require(type(receipt.get('exit')) is int and receipt['exit'] == 1,
            'Recovery requires the actual failed launcher result')
    require(re.search(r"ModuleNotFoundError: No module named ['\"]protocol_binding['\"]\s*$",
                      receipt.get('stderr', '')) is not None,
            'Unexpected launch failure; no recovery acceptance')


def validate_execution_identity(argv, remote_root, fixture):
    probe = remote_root.rstrip('/') + '/probe-http.py'
    if argv.count(probe) != 1:
        raise ValueError('Expected the exact original probe path once')
    for flag, value in {
        '--output': remote_root.rstrip('/') + '/http-continuous.jsonl',
        '--url': fixture['url'], '--expected-sha256': fixture['expected_body_sha256'],
    }.items():
        if argv.count(flag) != 1:
            raise ValueError('Missing or duplicate worker identity flag: ' + flag)
        index = argv.index(flag)
        if index + 1 >= len(argv) or argv[index + 1] != value:
            raise ValueError('Worker execution identity differs: ' + flag)

def _is_hex64(value):
    return isinstance(value, str) and re.fullmatch('[0-9a-f]{64}', value) is not None

def _canonical_stdout(observed):
    return json.dumps(observed, sort_keys=True, separators=(',', ':')).encode()

def _validate_transport_matches_observed(transport, observed):
    if not isinstance(transport, dict):
        raise ValueError('Transport record must be an object')
    if 'stdout_tail' in transport or 'stderr_tail' in transport:
        tail = transport.get('stdout_tail')
        if not isinstance(tail, str):
            raise ValueError('stdout_tail must be text')
        try:
            parsed = json.loads(tail)
        except ValueError:
            raise ValueError('stdout_tail is not valid JSON')
        if parsed != observed:
            raise ValueError('Transport stdout_tail does not match observed output')
        if 'stdout_sha256' in transport:
            if transport['stdout_sha256'] != hashlib.sha256(tail.encode()).hexdigest():
                raise ValueError('Transport stdout_sha256 does not match stdout_tail')
        if 'stdout_bytes' in transport:
            if transport['stdout_bytes'] != len(tail.encode()):
                raise ValueError('Transport stdout_bytes does not match stdout_tail')
        return True
    sha = transport.get('stdout_sha256')
    nbytes = transport.get('stdout_bytes')
    if not _is_hex64(sha):
        raise ValueError('Transport stdout_sha256 missing or malformed')
    if type(nbytes) is not int or nbytes < 0:
        raise ValueError('Transport stdout_bytes missing or malformed')
    exp = _canonical_stdout(observed)
    if nbytes != len(exp) or sha != hashlib.sha256(exp).hexdigest():
        # allow trailing newline variant for robustness without weakening binding
        alt = exp + b'\n'
        if nbytes != len(alt) or sha != hashlib.sha256(alt).hexdigest():
            raise ValueError('Transport stdout hash/length does not match observed output')
    for k in ('stderr_sha256', 'stderr_bytes'):
        if k in transport:
            if k.endswith('sha256'):
                if not _is_hex64(transport[k]):
                    raise ValueError('Transport stderr_sha256 malformed')
            elif type(transport[k]) is not int or transport[k] < 0:
                raise ValueError('Transport stderr_bytes malformed')
    return True

def _transport_matches_for_search(transport, observed):
    if type(transport.get('returncode')) is not int or transport['returncode'] != 0:
        return False
    if not _is_hex64(transport.get('command_sha256')):
        return False
    try:
        _validate_transport_matches_observed(transport, observed)
        return True
    except ValueError:
        return False


def resolve_http_start(directory):
    p, protocol, launch = context(directory)
    fixture = read(p, 'fixture-ready.json')
    mode = 'original-launch'
    acceptance_sha = None
    if type(launch.get('exit')) is int and launch['exit'] == 0:
        require(not (p / 'source-revisions/http-start-proof-failure.json').exists(),
                'An archived failed launcher cannot become an original successful launch')
        require(not (p / ACCEPTANCE).exists(), 'Mixed successful-launch and recovery evidence')
        matches = [r['http_process'] for r in records(launch.get('stdout', '')) if 'http_process' in r]
        require(len(matches) == 1, 'Expected exactly one original worker proof')
        proof = matches[0]
    else:
        known_failure(launch)
        mode = 'verified-existing-worker'
        accepted = read(p, ACCEPTANCE)
        require(accepted.get('schema') == 'http-start-recovery-v1'
                and accepted.get('run') == protocol['run']
                and type(accepted.get('original_launcher_exit')) is int
                and accepted['original_launcher_exit'] == 1
                and type(accepted.get('ownership_verification_exit')) is int
                and accepted['ownership_verification_exit'] == 0,
                'Typed successful ownership recovery missing')
        checks = {
            'original_receipt_sha256': 'http-start-receipt.json',
            'original_manifest_sha256': SNAPSHOT + '/generated-source-manifest.json',
            'launch_source_sha256': SNAPSHOT + '/start-http.py',
            'fixture_snapshot_sha256': SNAPSHOT + '/fixture-ready.json',
            'window_sha256': 'window.json',
            'verification_receipt_sha256': VERIFICATION,
            'verifier_source_sha256': VERIFIER,
        }
        for field, name in checks.items():
            require(accepted.get(field) == digest(raw(p, name)), 'Recovery hash differs: ' + field)
        require(raw(p, 'http-start-receipt.json') == raw(p, 'source-revisions/http-start-proof-failure.json'),
                'Original failed launch receipt changed')
        require(raw(p, 'window.json') == raw(p, SNAPSHOT + '/window.json'), 'Original HTTP window changed')
        require(accepted['verifier_source_sha256'] == digest(Path(__file__).read_bytes()),
                'Recovery verifier source differs')
        manifest = read(p, SNAPSHOT + '/generated-source-manifest.json')
        require(manifest.get('run') == protocol['run']
                and manifest.get('observation_protocol_sha256') == protocol_sha256(protocol)
                and manifest['files']['start-http.py'] == accepted['launch_source_sha256'],
                'Original launcher source provenance differs')
        require(accepted.get('declaration_sha256') == protocol_sha256(protocol), 'Recovery declaration differs')
        v = read(p, VERIFICATION)
        require(type(v.get('exit')) is int and v['exit'] == 0, 'Actual verification command failed')
        observed = v['output']
        require(observed.get('live_process_verified') is True and observed.get('other_guests_off') is True
                and observed.get('worker_restarted') is False and observed.get('clock_reset') is False,
                'Existing worker was not independently verified')
        proof = observed['proof']
        require(read(p, 'http-process.json') == proof
                and accepted.get('proof_sha256') == digest(canonical(proof)), 'Recovered worker proof differs')
        header_raw = base64.b64decode(observed['raw_header_base64'], validate=True)
        require(accepted.get('raw_header_sha256') == observed.get('raw_header_sha256') == digest(header_raw),
                'Original raw HTTP header differs')
        header = json.loads(header_raw)
        validate_header(protocol, header, declared_sha256=protocol_sha256(protocol))
        original_fixture = read(p, SNAPSHOT + '/fixture-ready.json')
        require(header.get('expected_status') == 200
                and header['started_utc'] == proof['started_utc'] and header['url'] == original_fixture['url'] == fixture['url']
                and header['expected_body_sha256'] == original_fixture['expected_body_sha256'] == fixture['expected_body_sha256'],
                'Recovery changed HTTP start or fixture')
        process_start = observed.get('process_started_unix_seconds')
        require(type(process_start) in (int, float) and math.isfinite(process_start)
                and abs(process_start - aware(header['started_utc']).timestamp()) < 3,
                'Verified process was not born at the original HTTP start')
        preflights = [r['http_tls_body_preflight'] for r in records(launch.get('stdout', ''))
                      if 'http_tls_body_preflight' in r]
        require(len(preflights) == 1 and preflights[0].get('ok') is True
                and preflights[0].get('http_status') == 200
                and preflights[0].get('body_sha256') == fixture['expected_body_sha256'],
                'Original pre-launch TLS/body check missing')
        require(aware(preflights[0]['finished_utc']) <= aware(header['started_utc'])
                <= aware(launch['observed_utc']) <= aware(observed['verified_utc']) <= aware(accepted['accepted_utc']),
                'Recovery evidence is out of order')
        require((aware(launch['observed_utc']) - aware(header['started_utc'])).total_seconds() < 10,
                'Failure is not bound to this original launch')
        transport_name = accepted.get('verification_transport_receipt', '')
        require(transport_name.startswith('transport-logs/ssh-') and len(PurePosixPath(transport_name).parts) == 2,
                'Verification transport receipt is missing')
        require(accepted.get('verification_transport_sha256') == digest(raw(p, transport_name)),
                'Verification transport digest differs')
        transport = read(p, transport_name)
        require(type(transport.get('returncode')) is int and transport['returncode'] == 0,
                'Actual ownership verification transport did not succeed')
        require(transport.get('command_sha256') == accepted.get('verification_command_sha256')
                and _is_hex64(transport.get('command_sha256')),
                'Actual ownership verification transport did not succeed')
        require(_validate_transport_matches_observed(transport, observed),
                'Actual ownership verification transport did not succeed')
        if (p / 'http-continuous.jsonl').exists():
            require(digest(raw(p, 'http-continuous.jsonl').splitlines()[0]) == digest(header_raw),
                    'Collected observation has another header')
        if (p / 'first-mutation.json').exists():
            require(aware(accepted['accepted_utc']) <= aware(read(p, 'first-mutation.json')['first_mutation_utc']),
                    'Ownership recovery was not accepted before first mutation')
        acceptance_sha = digest(raw(p, ACCEPTANCE))
    check_proof(proof, protocol, fixture)
    validate_launch_budget(protocol, proposed_start_utc=proof['started_utc'],
                           parking_start_utc=read(p, 'window.json')['parking_start_utc'])
    interventions = [] if mode == 'original-launch' else [{
        'kind': 'pre-mutation HTTP ownership metadata recovery', 'original_launcher_exit': 1,
        'ownership_verification_exit': 0, 'worker_restarted': False, 'clock_reset': False}]
    return {'proof': proof, 'provenance': {
        'status': 'Verified', 'mode': mode, 'original_launcher_exit': launch['exit'],
        'ownership_verification_exit': 0, 'receipt_sha256': digest(raw(p, 'http-start-receipt.json')),
        'recovery_acceptance_sha256': acceptance_sha, 'proof_sha256': digest(canonical(proof)),
        'harness_interventions': interventions}}


def write_new(p, name, data):
    path = p / name
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())


def create_recovery_acceptance(project_root, directory):
    root = Path(project_root).resolve(strict=True)
    p = Path(directory).resolve(strict=True)
    require(p.parent == root / 'lab/private', 'Recovery must remain in this private project run')
    os.environ.update(GITOPS_PROJECT_ROOT=str(root), GITOPS_RUN_DIR=str(p))
    sys.path.insert(0, str(p))
    p, protocol, launch = context(p)
    known_failure(launch)
    require(not (p / ACCEPTANCE).exists() and not (p / 'first-mutation.json').exists(),
            'Recovery acceptance must be unique and precede first mutation')
    folder = p / SNAPSHOT
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name in ('generated-source-manifest.json', 'start-http.py', 'fixture-ready.json', 'window.json'):
        target = SNAPSHOT + '/' + name
        if not (p / target).exists():
            write_new(p, target, raw(p, name))
        else:
            require(raw(p, target) == raw(p, name), 'Original launch snapshot differs')
    write_new(p, VERIFIER, Path(__file__).read_bytes())
    proof = read(p, 'http-process.json')
    expected = digest((root / 'repos/transition-readiness/lab/probe-http.py').read_bytes())
    script = f'''import pathlib,json,datetime,hashlib,base64,os,subprocess
{inspect.getsource(validate_execution_identity)}
b=pathlib.Path({protocol['remote_root']!r})
from protocol_binding import verify
from observation_protocol import validate_header,validate_process_argv
d=verify(b);proof=json.loads((b/'http-process.json').read_text());assert proof=={proof!r}
pid=int((b/'http.pid').read_text());assert pid==proof['pid']
st=pathlib.Path('/proc/'+str(pid)+'/stat').read_text().split();assert st[2]!='Z' and st[21]==proof['proc_start_ticks']
cmd=pathlib.Path('/proc/'+str(pid)+'/cmdline').read_bytes();assert hashlib.sha256(cmd).hexdigest()==proof['proc_cmdline_sha256']
argv=[a.decode() for a in cmd.split(bytes([0])) if a];validate_process_argv(d,argv)
validate_execution_identity(argv,str(b),{read(p, 'fixture-ready.json')!r})
assert hashlib.sha256((b/'probe-http.py').read_bytes()).hexdigest()==proof['probe_script_sha256']=={expected!r}
header=(b/'http-continuous.jsonl').read_bytes().splitlines()[0];h=json.loads(header);validate_header(d,h,declared_sha256=proof['observation_protocol_sha256']);assert h['started_utc']==proof['started_utc'] and h['expected_status']==200
boot=int(next(l.split()[1] for l in pathlib.Path('/proc/stat').read_text().splitlines() if l.startswith('btime ')));process_start=boot+int(st[21])/os.sysconf('SC_CLK_TCK');assert abs(process_start-datetime.datetime.fromisoformat(h['started_utc'].replace('Z','+00:00')).timestamp())<3
assert not(b/'first-mutation.json').exists()
for name in ['gobase_master_1','gobase_master_2','ostest_master_0','ostest_master_1','ostest_master_2']:
 assert subprocess.check_output(['sudo','virsh','domstate',name],text=True,timeout=10).strip()=='shut off'
print(json.dumps({{'verified_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),'proof':proof,'process_started_unix_seconds':process_start,'raw_header_base64':base64.b64encode(header).decode(),'raw_header_sha256':hashlib.sha256(header).hexdigest(),'live_process_verified':True,'other_guests_off':True,'worker_restarted':False,'clock_reset':False}}, sort_keys=True, separators=(',', ':')))
'''
    common = importlib.import_module('common')
    observed = common.host_python(script, 90)
    matches = []
    for path in sorted((p / 'transport-logs').glob('ssh-*.json'), key=lambda f: f.stat().st_mtime_ns, reverse=True):
        item = read(p, 'transport-logs/' + path.name)
        if _transport_matches_for_search(item, observed):
            matches.append(path)
            break
    require(len(matches) == 1, 'Actual verification transport receipt unavailable')
    transport_name = 'transport-logs/' + matches[0].name
    write_new(p, VERIFICATION, canonical({'exit': 0, 'output': observed}))
    accepted = {'schema': 'http-start-recovery-v1', 'run': protocol['run'],
                'original_launcher_exit': 1, 'ownership_verification_exit': 0,
                'accepted_utc': dt.datetime.now(dt.timezone.utc).isoformat(),
                'declaration_sha256': protocol_sha256(protocol),
                'proof_sha256': digest(canonical(proof)), 'raw_header_sha256': observed['raw_header_sha256'],
                'verification_transport_receipt': transport_name,
                'verification_transport_sha256': digest(raw(p, transport_name)),
                'verification_command_sha256': read(p, transport_name)['command_sha256']}
    for field, name in {
        'original_receipt_sha256': 'http-start-receipt.json',
        'original_manifest_sha256': SNAPSHOT + '/generated-source-manifest.json',
        'launch_source_sha256': SNAPSHOT + '/start-http.py',
        'fixture_snapshot_sha256': SNAPSHOT + '/fixture-ready.json', 'window_sha256': 'window.json',
        'verification_receipt_sha256': VERIFICATION, 'verifier_source_sha256': VERIFIER,
    }.items():
        accepted[field] = digest(raw(p, name))
    write_new(p, ACCEPTANCE, canonical(accepted))
    return resolve_http_start(p)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--project-root', type=Path, required=True)
    parser.add_argument('--state-dir', type=Path, required=True)
    args = parser.parse_args()
    result = create_recovery_acceptance(args.project_root, args.state_dir)
    print(json.dumps({'mode': result['provenance']['mode'],
                      'original_launcher_exit': result['provenance']['original_launcher_exit'],
                      'started_utc': result['proof']['started_utc'], 'worker_restarted': False}))


if __name__ == '__main__':
    main()
