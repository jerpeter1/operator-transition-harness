#!/usr/bin/env python3
"""Read one guest's PUBLIC SSH key through an authenticated Kubernetes node.

The fresh LVMS image has no custom serial-key MachineConfig. This narrow,
temporary administrative Pod reads only the existing ed25519 .pub file through
a read-only hostPath. It changes no Node configuration, SCC, RBAC or old trust.
Node UID/system UUID/boot ID must match before and after capture. No private key
is mounted. Normal workload Pods use restricted-v2 separately.
"""
import base64
import hashlib
import re
import struct

from render_lvms_fixture import IMAGE

DEFAULT_NAMESPACE = 'openshift-lvm-storage'
ADMIN_NAMESPACE = 'openshift-machine-config-operator'
ALLOWED_NAMESPACES = frozenset((DEFAULT_NAMESPACE, ADMIN_NAMESPACE))


def bind_console(expected, scanned_public_key, trusted_fingerprint, console_sha256, captured_domain_uuid):
    """Compare an untrusted scan with a fingerprint read on the bound VM display.

    The caller must supply the independently observed console fingerprint;
    never fill it from the scan. The console capturer must verify libvirt UUID
    before capture. This constructs a NEW trust line; it never rotates a file.
    """
    if captured_domain_uuid.lower() != expected['uuid'].lower():
        raise ValueError('Console belongs to a different domain UUID')
    if not re.fullmatch(r'[0-9a-f]{64}', console_sha256):
        raise ValueError('Original trusted console image hash required')
    fields = scanned_public_key.strip().split()
    if len(fields) != 3 or fields[1] != 'ssh-ed25519':
        raise ValueError('Expected one scanned ed25519 host key')
    raw = base64.b64decode(fields[2], validate=True)
    if len(raw) != 51 or raw[:4] != struct.pack('>I', 11) or raw[4:15] != b'ssh-ed25519' or raw[15:19] != struct.pack('>I', 32):
        raise ValueError('Malformed ed25519 host key')
    fingerprint = 'SHA256:' + base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip('=')
    if fingerprint != trusted_fingerprint:
        raise ValueError('Untrusted scan does not match the independently trusted VM display')
    alias = expected['run'] + '-' + expected['hostname']
    if not re.fullmatch(r'[a-z0-9-]+', alias):
        raise ValueError('Invalid new trust alias')
    return {'schema': 'lvms-console-hostkey-binding-v1', 'guest_uuid': expected['uuid'],
            'console_sha256': console_sha256, 'fingerprint': fingerprint, 'alias': alias,
            'known_hosts_line': alias + ' ssh-ed25519 ' + fields[2] + '\n',
            'scope': 'New public trust pinned to independently observed hypervisor console; no TOFU or old trust rotation'}


def render(node_name, run, namespace=DEFAULT_NAMESPACE):
    if not re.fullmatch(r'master-[012]', node_name) or not re.fullmatch(r'lvms-full-[0-9]{8}(?:-[a-z0-9]+)?', run):
        raise ValueError('Explicit retained LVMS node/run required')
    if namespace not in ALLOWED_NAMESPACES:
        raise ValueError('Public host-key reader namespace is not allowlisted')
    return {'apiVersion': 'v1', 'kind': 'Pod',
            'metadata': {'name': 'public-hostkey-' + node_name,
                         'namespace': namespace,
                         'labels': {'operator-lab/run': run}},
            'spec': {'nodeName': node_name, 'restartPolicy': 'Never',
                     'automountServiceAccountToken': False, 'enableServiceLinks': False,
                     'securityContext': {'runAsNonRoot': True, 'runAsUser': 1001,
                                         'seccompProfile': {'type': 'RuntimeDefault'},
                                         'seLinuxOptions': {'type': 'spc_t'}},
                     'containers': [{'name': 'public-key', 'image': IMAGE,
                         'command': ['python3', '-c',
                                     "import sys;sys.stdout.write(open('/public/hostkey.pub').read())"],
                         'securityContext': {'privileged': False, 'allowPrivilegeEscalation': False,
                                             'readOnlyRootFilesystem': True, 'capabilities': {'drop': ['ALL']}},
                         'resources': {'requests': {'cpu': '10m', 'memory': '32Mi'},
                                       'limits': {'cpu': '100m', 'memory': '128Mi'}},
                         'volumeMounts': [{'name': 'public-key', 'mountPath': '/public/hostkey.pub', 'readOnly': True}]}],
                     'volumes': [{'name': 'public-key', 'hostPath': {
                         'path': '/etc/ssh/ssh_host_ed25519_key.pub', 'type': 'File'}}]}}


def bind(expected, before, after, pod, public_log):
    """Return a new public trust line only after node/Pod/key binding checks."""
    node = expected['hostname']
    uuid = expected['uuid'].lower()
    namespace = expected.get('namespace', DEFAULT_NAMESPACE)
    if namespace not in ALLOWED_NAMESPACES:
        raise ValueError('Public host-key reader namespace is not allowlisted')
    if before['metadata']['name'] != node or after['metadata']['name'] != node:
        raise ValueError('Unexpected Kubernetes node')
    if not before['metadata']['uid'] or before['metadata']['uid'] != after['metadata']['uid']:
        raise ValueError('Node UID changed during key capture')
    for capture in (before, after):
        if capture['status']['nodeInfo']['systemUUID'].lower() != uuid:
            raise ValueError('Node system UUID differs from retained guest')
    boot = before['status']['nodeInfo']['bootID']
    if not boot or boot != after['status']['nodeInfo']['bootID']:
        raise ValueError('Node boot changed during key capture')
    if (pod['metadata']['name'] != 'public-hostkey-' + node or
            pod['metadata']['namespace'] != namespace or
            not pod['metadata']['uid'] or pod['spec']['nodeName'] != node or
            pod['status']['phase'] != 'Succeeded'):
        raise ValueError('Public-key reader did not complete on the pinned node')
    statuses = pod['status']['containerStatuses']
    desired = render(node, expected['run'], namespace)['spec']
    container = pod['spec']['containers'][0]
    if (len(pod['spec']['containers']) != 1 or len(pod['spec']['volumes']) != 1 or
            pod['spec']['volumes'][0]['hostPath'] != desired['volumes'][0]['hostPath'] or
            container['command'] != desired['containers'][0]['command'] or
            container['volumeMounts'] != desired['containers'][0]['volumeMounts'] or
            pod['spec']['automountServiceAccountToken'] is not False):
        raise ValueError('Public-key reader source or read-only mount differs')
    if (len(statuses) != 1 or statuses[0]['name'] != 'public-key' or
            statuses[0]['restartCount'] != 0 or
            statuses[0]['state']['terminated']['exitCode'] != 0 or
            pod['spec']['containers'][0]['image'] != IMAGE):
        raise ValueError('Public-key reader image or completion differs')
    lines = public_log.strip().splitlines()
    if len(lines) != 1:
        raise ValueError('Expected one public key line')
    fields = lines[0].split()
    if len(fields) < 2 or fields[0] != 'ssh-ed25519':
        raise ValueError('Expected native ed25519 public key')
    raw = base64.b64decode(fields[1], validate=True)
    if len(raw) != 51 or raw[:4] != struct.pack('>I', 11) or raw[4:15] != b'ssh-ed25519' or raw[15:19] != struct.pack('>I', 32):
        raise ValueError('Malformed ed25519 wire key')
    alias = expected['run'] + '-' + node
    if not re.fullmatch(r'[a-z0-9-]+', alias):
        raise ValueError('Invalid new trust alias')
    return {'schema': 'lvms-public-hostkey-binding-v1', 'hostname': node,
            'namespace': namespace,
            'guest_uuid': uuid, 'node_uid': before['metadata']['uid'], 'boot_id': boot,
            'reader_pod_uid': pod['metadata']['uid'], 'alias': alias,
            'known_hosts_line': alias + ' ssh-ed25519 ' + fields[1] + '\n',
            'fingerprint': 'SHA256:' + base64.b64encode(hashlib.sha256(raw).digest()).decode().rstrip('='),
            'scope': 'New public host-key binding via authenticated node; never replaces existing trust'}
