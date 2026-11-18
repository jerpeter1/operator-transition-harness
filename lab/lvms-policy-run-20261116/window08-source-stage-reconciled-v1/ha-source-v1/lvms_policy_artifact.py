#!/usr/bin/env python3
"""Verify the approved exact-digest policy in final SNO boot Ignition offline.

Resolve embedded data-URL merges only. Refuse external/replace configurations,
append operations and conflicting duplicate policy files. This gate does not
modify an image, boot a guest or establish a live policy-engine/case result.
"""
import argparse
import base64
import copy
import gzip
import hashlib
import json
from pathlib import Path
import re
import urllib.parse

POLICY = '/etc/containers/policy.json'
FULL_MC = '/etc/mcs-machine-config-content.json'
POST_REBOOT = 'Description=Bootkube - bootstrap in place post reboot'
EXACT = re.compile(r'^quay\.io/openshift-release-dev/ocp-v5\.0-art-dev@sha256:[0-9a-f]{64}$')
MAX_RESOURCE = 256 * 1024 * 1024


def require(value, message):
    if not value:
        raise ValueError(message)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()


def resource(value):
    require(isinstance(value, dict), 'Missing resource object')
    source = value.get('source')
    require(isinstance(source, str) and source.startswith('data:') and ',' in source,
            'Resource is not an embedded data URL')
    header, encoded = source.split(',', 1)
    raw = base64.b64decode(encoded, validate=True) if header.endswith(';base64') else urllib.parse.unquote_to_bytes(encoded)
    require(len(raw) <= MAX_RESOURCE, 'Resource exceeds bound')
    compression = value.get('compression', '')
    require(compression in ('', 'gzip'), 'Unknown resource compression')
    if compression == 'gzip':
        import io
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as stream:
            raw = stream.read(MAX_RESOURCE + 1)
        require(len(raw) <= MAX_RESOURCE, 'Expanded resource exceeds bound')
    return raw


def configs(config, depth=0):
    require(depth <= 8 and isinstance(config, dict), 'Invalid or deeply nested Ignition')
    ignition = config['ignition']
    require(str(ignition['version']).startswith('3.'), 'Unsupported Ignition version')
    composition = ignition.get('config', {})
    replacement = composition.get('replace') or {}
    require(isinstance(replacement, dict) and not replacement.get('source'),
            'Ignition replacement requires independent resolution')
    for item in composition.get('merge', []):
        yield from configs(json.loads(resource(item)), depth + 1)
    yield config


def files_at(config, path):
    return [item for cfg in configs(config) for item in cfg.get('storage', {}).get('files', [])
            if item.get('path') == path]


def verify_files(config, expected):
    found = files_at(config, POLICY)
    require(bool(found), 'Exact policy missing from resolved outer Ignition')
    for file in found:
        require(file.get('mode') == 420 and not file.get('append'), 'Policy mode/append differs')
        raw = resource(file['contents'])
        require(raw == expected, 'Outer policy bytes differ from approved bytes')
    return len(found)


def verify_approval(proposal, authorization, base):
    require(authorization['authorized'] is True and authorization['image_count'] == 197,
            'Explicit exact197digest authorization missing')
    require(proposal['image_count'] == proposal['changed_scope_count'] == 197,
            'Proposal is not the approved197scope change')
    require(proposal['payload_digest'] == authorization['payload_digest'], 'Payload authorization differs')
    require(sha(canonical(base)) == proposal['base_policy_sha256'], 'Original policy binding differs')
    reconstructed = copy.deepcopy(base)
    scopes = []
    for change in proposal['changes']:
        scope = change['scope']
        require(isinstance(scope, str) and EXACT.fullmatch(scope) and scope not in scopes,
                'Exception must be a distinct exact approved payload digest')
        before = reconstructed['transports']['docker'].get(scope)
        require(before == change['before'] and change['after'] == [{'type': 'insecureAcceptAnything'}],
                'Proposal change differs from exact exception')
        reconstructed['transports']['docker'][scope] = change['after']
        scopes.append(scope)
    require(len(scopes) == 197 and set(scopes) == set(authorization['allowed_scopes']), 'Authorized scopes differ')
    require(reconstructed == proposal['policy'], 'Proposal changes unrelated policy rules')
    expected = (json.dumps(reconstructed, indent=2, sort_keys=True) + '\n').encode()
    require(sha(expected) == proposal['proposed_policy_sha256'] == authorization['proposed_policy_sha256'],
            'Approved policy hash differs')
    return expected


def evaluate(ignition, proposal, authorization, base):
    try:
        expected = verify_approval(proposal, authorization, base)
        count = verify_files(ignition, expected)
        units = [u for cfg in configs(ignition) for u in cfg.get('systemd', {}).get('units', [])
                 if u.get('name') == 'bootkube.service' and u.get('contents')]
        require(units and all(POST_REBOOT in u['contents'] for u in units),
                'Boot configuration is not unambiguous final BIP post-reboot master')
        embedded = files_at(ignition, FULL_MC)
        require(len(embedded) == 1 and not embedded[0].get('append'), 'Full persistent rendered MC missing/ambiguous')
        mc = json.loads(resource(embedded[0]['contents']))
        require(mc['kind'] == 'MachineConfig' and mc['metadata']['name'].startswith('rendered-master-'),
                'Embedded config is not rendered master MC')
        mc_count = verify_files(mc['spec']['config'], expected)
        return {'schema': 'lvms-installed-policy-artifact-v1', 'assessment': 'Verified',
                'approved_image_count': 197, 'policy_sha256': sha(expected),
                'resolved_outer_policy_files': count, 'persistent_master_policy_files': mc_count,
                'rendered_master_name': mc['metadata']['name'], 'problems': [],
                'scope': 'Final boot artifact policy only; no activation, live engine or LVMS result'}
    except (ValueError, KeyError, TypeError, AttributeError, OSError, EOFError) as exc:
        return {'schema': 'lvms-installed-policy-artifact-v1', 'assessment': 'Blocked',
                'problems': [str(exc)], 'scope': 'Boot artifact only; no guest started'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('ignition', 'proposal', 'authorization', 'base-policy'):
        parser.add_argument('--' + name, type=Path, required=True)
    args = parser.parse_args()
    proposal_raw = args.proposal.read_bytes()
    authorization = json.loads(args.authorization.read_bytes())
    require(sha(proposal_raw) == authorization['proposal_sha256'], 'Proposal file changed since authorization')
    raw = args.ignition.read_bytes()
    result = evaluate(json.loads(raw), json.loads(proposal_raw), authorization,
                      json.loads(args.base_policy.read_bytes()))
    result['ignition_sha256'] = sha(raw)
    print(json.dumps(result, indent=2))
    return 0 if result['assessment'] == 'Verified' else 2


if __name__ == '__main__':
    raise SystemExit(main())
