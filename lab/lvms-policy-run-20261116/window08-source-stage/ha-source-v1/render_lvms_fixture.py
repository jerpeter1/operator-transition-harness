#!/usr/bin/env python3
"""Render an explicitly pinned, restricted LVMS test workload; never apply it."""
import argparse
import copy
import hashlib
import json
from pathlib import Path
import re

ADMISSION_LABEL = 'operator-lab/lvms-data-admitted'

IMAGE = ('registry.access.redhat.com/ubi9/python-312@sha256:'
         'b93a97b7a4728f6cf2df2e760837a429290ba77f3d41cb495f5f3f7090a0ea7b')


def render(run_id, hostnames, device_paths, duration, source):
    if not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', run_id):
        raise ValueError('Use a unique DNS-safe run ID')
    if (len(hostnames) != 3 or len(set(hostnames)) != 3 or
            not all(re.fullmatch(r'[a-z0-9][a-z0-9.-]*', n) for n in hostnames)):
        raise ValueError('Exactly three explicit distinct hostnames required')
    if (len(device_paths) != 3 or len(set(device_paths)) != 3 or
            not all(re.fullmatch(r'/dev/disk/by-id/virtio-lvms-master-[012]-data', p)
                    for p in device_paths)):
        raise ValueError('Three isolated, stable LVMS disk paths required')
    if type(duration) is not int or not 600 <= duration <= 10800:
        raise ValueError('Workload scheduling period must be explicit, between 600 and 10800 seconds')
    if not source.strip():
        raise ValueError('Workload source is missing')
    ns = 'operator-lab-lvms'
    selector = {'nodeSelectorTerms': [{'matchExpressions': [
        {'key': 'kubernetes.io/hostname', 'operator': 'In', 'values': hostnames},
        {'key': ADMISSION_LABEL, 'operator': 'In', 'values': [run_id]}]}]}
    items = [
        {'apiVersion': 'v1', 'kind': 'Namespace', 'metadata': {'name': ns}},
        {'apiVersion': 'lvm.topolvm.io/v1alpha1', 'kind': 'LVMCluster',
         'metadata': {'name': 'operator-lab', 'namespace': 'openshift-lvm-storage'},
         'spec': {'storage': {'deviceClasses': [{
             'name': 'labvg', 'default': False, 'fstype': 'xfs',
             'nodeSelector': selector,
             'deviceSelector': {'optionalPaths': device_paths,
                                'forceWipeDevicesAndDestroyAllData': False},
             'thinPoolConfig': {'name': 'thin-pool-1', 'sizePercent': 80,
                                'overprovisionRatio': 1}}]}}},
        {'apiVersion': 'v1', 'kind': 'ConfigMap', 'immutable': True,
         'metadata': {'name': 'lvms-probe-' + run_id, 'namespace': ns,
                      'annotations': {'operator-lab/source-sha256': hashlib.sha256(source.encode()).hexdigest()}},
         'data': {'lvms_data_probe.py': source}},
        {'apiVersion': 'v1', 'kind': 'PersistentVolumeClaim',
         'metadata': {'name': 'continuity', 'namespace': ns},
         'spec': {'accessModes': ['ReadWriteOnce'], 'volumeMode': 'Filesystem',
                  'storageClassName': 'lvms-labvg',
                  'resources': {'requests': {'storage': '1Gi'}}}},
        {'apiVersion': 'v1', 'kind': 'Pod',
         'metadata': {'name': 'lvms-writer', 'namespace': ns,
                      'labels': {'app': 'lvms-writer', 'operator-lab/run': run_id}},
         'spec': {'restartPolicy': 'Never', 'automountServiceAccountToken': False,
                  'nodeSelector': {'kubernetes.io/hostname': hostnames[0]},
                  'securityContext': {'runAsNonRoot': True,
                                      'seccompProfile': {'type': 'RuntimeDefault'}},
                  'containers': [{
                      'name': 'writer', 'image': IMAGE, 'imagePullPolicy': 'IfNotPresent',
                      'command': ['python3', '-u', '/probe/lvms_data_probe.py', 'write',
                                  '--data', '/data/' + run_id + '.jsonl', '--run-id', run_id,
                                  '--duration', str(duration), '--interval', '1'],
                      'env': [{'name': 'PYTHONDONTWRITEBYTECODE', 'value': '1'}],
                      'resources': {'requests': {'cpu': '10m', 'memory': '32Mi'},
                                    'limits': {'cpu': '100m', 'memory': '128Mi'}},
                      'securityContext': {'allowPrivilegeEscalation': False,
                                          'readOnlyRootFilesystem': True,
                                          'capabilities': {'drop': ['ALL']}},
                      'volumeMounts': [{'name': 'data', 'mountPath': '/data'},
                                       {'name': 'probe', 'mountPath': '/probe', 'readOnly': True}]}],
                  'volumes': [{'name': 'data', 'persistentVolumeClaim': {'claimName': 'continuity'}},
                              {'name': 'probe', 'configMap': {'name': 'lvms-probe-' + run_id}}]}}
    ]
    # A same-node second XFS PVC publish cannot ask CSI for a read-only
    # filesystem mount while the writer already has that filesystem mounted
    # read-write (TopoLVM fails with "already mounted" in that case). Keep the
    # PVC volume source read-write so CSI reuses the shared filesystem mount;
    # the reader's container mount remains a read-only bind mount. The reader
    # never restarts or edits the writer file.
    reader = copy.deepcopy(items[-1])
    reader['metadata']['name'] = 'lvms-reader'
    reader['metadata']['labels']['app'] = 'lvms-reader'
    container = reader['spec']['containers'][0]
    container['name'] = 'reader'
    container['command'] = ['python3', '-u', '-c', 'import time; time.sleep(14400)']
    container['volumeMounts'][0]['readOnly'] = True
    reader['spec']['volumes'][0]['persistentVolumeClaim']['readOnly'] = False
    items.append(reader)
    return {'apiVersion': 'v1', 'kind': 'List', 'items': items}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--hostname', action='append', required=True)
    parser.add_argument('--device-path', action='append', required=True)
    parser.add_argument('--duration', type=int, required=True)
    args = parser.parse_args()
    source = Path(__file__).with_name('lvms_data_probe.py').read_text()
    print(json.dumps(render(args.run_id, args.hostname, args.device_path, args.duration, source), indent=2))


if __name__ == '__main__':
    main()
