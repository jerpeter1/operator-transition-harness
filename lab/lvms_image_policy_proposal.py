#!/usr/bin/env python3
"""PROPOSAL ONLY: retain policy and enumerate exact unsigned-nightly digests.

No registry, host, guest or cluster call is made. The result requires explicit
user authorization and outer-OS Ignition / persistent-MC proof before boot.
Broad image-policy disable flags are deliberately not part of this proposal.
"""
import argparse
import base64
import copy
import hashlib
import json
from pathlib import Path
import re

PAYLOAD_DIGEST = 'sha256:7ff38a397758086946e04ec5805dfe1f975bb005bb5853aeed50821fca5a6f1c'
PAYLOAD_VERSION = '5.1.0-0.nightly-2026-11-04-060553'
CI_DIGEST = re.compile(r'^quay\.io/openshift-release-dev/ocp-v5\.0-art-dev@sha256:[0-9a-f]{64}$')


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':')).encode()


def propose(base_policy, release):
    if release['digest'] != PAYLOAD_DIGEST or release['metadata']['version'] != PAYLOAD_VERSION:
        raise ValueError('Release metadata is not the explicitly pinned payload')
    if not isinstance(base_policy, dict) or not isinstance(base_policy.get('default'), list):
        raise ValueError('Original default policy is missing')
    transports = base_policy.get('transports')
    if not isinstance(transports, dict) or not isinstance(transports.get('docker'), dict):
        raise ValueError('Original Docker policy scopes are missing')
    images = set()
    for tag in release['references']['spec']['tags']:
        reference = tag['from']
        if reference['kind'] != 'DockerImage' or not CI_DIGEST.fullmatch(reference['name']):
            raise ValueError('Payload reference is not a pinned image in the expected CI repository')
        images.add(reference['name'])
    if not images:
        raise ValueError('No immutable payload component images')
    policy = copy.deepcopy(base_policy)
    docker = policy['transports']['docker']
    changes = []
    for image in sorted(images):
        before = docker.get(image)
        after = [{'type': 'insecureAcceptAnything'}]
        if before != after:
            changes.append({'scope': image, 'before': before, 'after': after})
            docker[image] = copy.deepcopy(after)
    reconstructed = copy.deepcopy(policy)
    for change in changes:
        if change['before'] is None:
            del reconstructed['transports']['docker'][change['scope']]
        else:
            reconstructed['transports']['docker'][change['scope']] = change['before']
    if reconstructed != base_policy:
        raise ValueError('Proposal changes a policy outside its enumerated exact digests')
    raw = (json.dumps(policy, indent=2, sort_keys=True) + '\n').encode()
    machine_config = {'apiVersion': 'machineconfiguration.openshift.io/v1', 'kind': 'MachineConfig',
        'metadata': {'name': '99-master-lvms-pinned-nightly-image-policy',
                     'labels': {'machineconfiguration.openshift.io/role': 'master'},
                     'annotations': {'operator-lab/payload-digest': PAYLOAD_DIGEST}},
        'spec': {'config': {'ignition': {'version': '3.4.0'}, 'storage': {'files': [{
            'path': '/etc/containers/policy.json', 'mode': 420, 'overwrite': True,
            'contents': {'source': 'data:application/json;base64,' + base64.b64encode(raw).decode()}}]}}}}
    return {'schema': 'lvms-exact-digest-policy-proposal-v1', 'authorized': False, 'applied': False,
            'payload_digest': PAYLOAD_DIGEST, 'payload_version': PAYLOAD_VERSION,
            'image_count': len(images), 'changed_scope_count': len(changes), 'changes': changes,
            'base_policy_sha256': hashlib.sha256(canonical(base_policy)).hexdigest(),
            'proposed_policy_sha256': hashlib.sha256(raw).hexdigest(),
            'preserved': ['default', 'atomic scopes', 'general Docker scopes',
                          'signature public keys and identity rules', 'all unrelated policy entries'],
            'required_before_boot': ['Explicit user approval', 'Exact policy in rendered OUTER OS/SNO Ignition',
                                     'Identical policy in persistent rendered master MachineConfig',
                                     'Actual policy-engine allowed/unlisted-digest checks',
                                     'Fresh resource/admission and source/hash gates'],
            'policy': policy, 'machine_config': machine_config}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-policy', type=Path, required=True)
    parser.add_argument('--release-info', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(propose(json.loads(args.base_policy.read_text()),
                             json.loads(args.release_info.read_text())), indent=2))


if __name__ == '__main__':
    main()
