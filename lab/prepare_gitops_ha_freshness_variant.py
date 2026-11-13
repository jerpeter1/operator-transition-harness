#!/usr/bin/env python3
"""Prepare a separate GITOPS-03 gate for the explicit v2 drift reassessment.

This writes source only. It never changes the frozen run manifest or contacts a
host. The original v1 Blocked result remains in place. Every other HA gate and
the complete remote mutation payload are preserved from the verified run source.
"""
import argparse
import ast
import base64
import hashlib
import json
import os
from pathlib import Path
import stat

PROTOCOL = 'gitops-02-causal-freshness-v2'
EVIDENCE = 'gitops-02-freshness-v2-evidence.json'
RESULT = 'gitops-02-freshness-v2-result.json'
BASE_FILES = {'enable': 'enable-gitops-ha.py', 'ingress': 'qualify-ingress-ha.py'}
OLD_GATE = "drift=json.loads((HERE/'gitops-02-result.json').read_text());assert drift['status']=='Observed' and not drift['blockers']"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def private_bytes(path):
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600:
        raise ValueError('Expected an owned, regular mode-0600 input: ' + path.name)
    return path.read_bytes()


def validate_assessment(directory, evaluator):
    raw = private_bytes(directory / EVIDENCE)
    result = json.loads(private_bytes(directory / RESULT))
    bundle = json.loads(raw)
    if (bundle.get('protocol') != PROTOCOL or result.get('protocol') != PROTOCOL
            or result.get('status') != 'Observed' or result.get('blockers') != []
            or result.get('evidence_sha256') != sha(raw)
            or result.get('evaluator_sha256') != sha(evaluator.read_bytes())):
        raise ValueError('A matching, versioned Observed reassessment is required')
    for key, filename in [('original_evidence', 'gitops-02-evidence.json'),
                          ('original_result', 'gitops-02-result.json')]:
        entry = bundle['artifacts'][key]
        original = private_bytes(directory / filename)
        if (base64.b64decode(entry['base64'], validate=True) != original
                or entry['sha256'] != sha(original)
                or result.get(key + '_sha256') != sha(original)):
            raise ValueError('Original drift artifact changed: ' + filename)
    if json.loads(private_bytes(directory / 'gitops-02-result.json')).get('status') != 'Blocked':
        raise ValueError('The original v1 Blocked result must remain intact')
    return {'evidence_sha256': sha(raw), 'result_sha256': sha(private_bytes(directory / RESULT)),
            'evaluator_sha256': sha(evaluator.read_bytes())}


def remote_payload(source):
    tree = ast.parse(source)
    values = [ast.get_source_segment(source, node.value) for node in tree.body
              if isinstance(node, ast.Assign)
              and any(isinstance(target, ast.Name) and target.id == 's' for target in node.targets)]
    if len(values) != 1 or not isinstance(values[0], str):
        raise ValueError('Expected exactly one existing remote HA payload')
    return values[0]


def validate_variant(path, directory, evaluator):
    path, directory = Path(path), Path(directory)
    declaration = json.loads(private_bytes(path.parent / 'declaration.json'))
    expected = validate_assessment(directory, Path(evaluator))
    base_name = declaration.get('base_source_file')
    if base_name not in BASE_FILES.values():
        raise ValueError('Unknown prospective HA phase')
    if (declaration.get('protocol') != 'gitops-03-from-causal-freshness-v2'
            or declaration.get('variant_source_sha256') != sha(private_bytes(path))
            or declaration.get('preparer_sha256') != sha(Path(__file__).read_bytes())
            or declaration.get('base_source_sha256') != sha(private_bytes(directory / base_name))
            or any(declaration.get(key) != value for key, value in expected.items())):
        raise ValueError('Prospective HA variant declaration or assessment changed')


def prepare(directory, *, evaluator=None, phase='enable'):
    directory = Path(directory).resolve(strict=True)
    evaluator = Path(evaluator or Path(__file__).with_name('check-gitops-02-freshness.py')).resolve(strict=True)
    assessment = validate_assessment(directory, evaluator)
    manifest = json.loads(private_bytes(directory / 'generated-source-manifest.json'))
    if phase not in BASE_FILES:
        raise ValueError('Unknown prospective HA phase')
    base_name = BASE_FILES[phase]
    base = private_bytes(directory / base_name)
    if sha(base) != manifest['files'][base_name]:
        raise ValueError('Frozen HA source differs from its manifest')
    source = base.decode()
    if source.count(OLD_GATE) != 1:
        raise ValueError('Expected HA drift gate changed')
    # A visible, narrowly scoped successor; never overwrite the frozen script.
    prefix = ('import sys\n'
              f'sys.path.insert(0, {str(Path(__file__).resolve().parent)!r})\n'
              f'sys.path.insert(0, {str(directory)!r})\n'
              'from prepare_gitops_ha_freshness_variant import validate_assessment,validate_variant\n'
              f'validate_variant(__file__, {str(directory)!r}, {str(evaluator)!r})\n')
    gate = (f'validate_assessment(HERE, __import__("pathlib").Path({str(evaluator)!r}))\n'
            f'drift=json.loads((HERE/{RESULT!r}).read_text());'
            f'assert drift["protocol"]=={PROTOCOL!r} and drift["status"]=="Observed" and not drift["blockers"]')
    variant = prefix + source.replace(OLD_GATE, gate, 1)
    compile(variant, 'enable-gitops-ha-freshness-v2.py', 'exec')
    if remote_payload(variant) != remote_payload(source):
        raise ValueError('Remote HA mutation payload changed')
    folder = 'gitops03-causal-freshness-v2' + ('-ingress' if phase == 'ingress' else '')
    destination = directory / 'cases' / folder
    destination.parent.mkdir(mode=0o700, exist_ok=True)
    parent_info = destination.parent.lstat()
    if (not stat.S_ISDIR(parent_info.st_mode) or parent_info.st_uid != os.getuid()
            or stat.S_IMODE(parent_info.st_mode) != 0o700):
        raise ValueError('Cases directory must be an owned, regular mode-0700 directory')
    destination.mkdir(mode=0o700)
    output = destination / base_name.replace('.py', '-freshness-v2.py')
    receipt = {'protocol': 'gitops-03-from-causal-freshness-v2',
               'source_only': True, 'run': manifest['run'],
               'phase': phase, 'base_source_file': base_name,
               'original_v1_result_preserved': True, 'frozen_graph_changed': False,
               'base_source_sha256': sha(base), 'variant_source_sha256': sha(variant.encode()),
               'remote_payload_sha256': sha(remote_payload(source).encode()),
               'preparer_sha256': sha(Path(__file__).read_bytes()), **assessment}
    for path, content in [(output, variant.encode()),
                          (destination / 'declaration.json', (json.dumps(receipt, indent=2) + '\n').encode())]:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'wb') as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
    return output, receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-directory', type=Path, required=True)
    parser.add_argument('--phase', choices=sorted(BASE_FILES), default='enable')
    args = parser.parse_args()
    output, receipt = prepare(args.run_directory, phase=args.phase)
    print(json.dumps({'output': str(output), **receipt}))


if __name__ == '__main__':
    main()
