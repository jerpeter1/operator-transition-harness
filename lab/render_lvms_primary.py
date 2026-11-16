#!/usr/bin/env python3
"""Render a restart-tolerant PVC service for an external fixed-clock observer.

The finite writer fixture remains useful for separately scoped post-transition
provisioning probes. LVMS-01 instead uses a Deployment and immutable operation
files, so normal node/pod restarts record interruptions without resetting the
external observer or overwriting acknowledged data.
"""
import argparse
import copy
import hashlib
import json
from pathlib import Path

from render_lvms_fixture import render as finite_fixture


def render(run_id, hostnames, device_paths, probe_source, server_source, archive_source):
    if not server_source.strip() or not archive_source.strip():
        raise ValueError('Pinned server or record archive source is missing')
    original = finite_fixture(run_id, hostnames, device_paths, 10800, probe_source)['items']
    wanted = [copy.deepcopy(item) for item in original
              if item['kind'] in ('Namespace', 'LVMCluster', 'PersistentVolumeClaim')]
    ns = 'operator-lab-lvms'
    program = {'lvms_data_probe.py': probe_source,
               'lvms_io_server.py': server_source,
               'lvms_record_archive.py': archive_source}
    digest = hashlib.sha256(json.dumps(program, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    config_name = 'lvms-io-program-' + run_id
    wanted.append({'apiVersion': 'v1', 'kind': 'ConfigMap', 'immutable': True,
        'metadata': {'name': config_name, 'namespace': ns,
                     'annotations': {'operator-lab/program-sha256': digest}}, 'data': program})
    writer_template = next(copy.deepcopy(o['spec']) for o in original
                           if o['kind'] == 'Pod' and o['metadata']['name'] == 'lvms-writer')
    writer_template['restartPolicy'] = 'Always'
    writer_template['volumes'][1]['configMap']['name'] = config_name
    container = writer_template['containers'][0]
    container['name'] = 'io'
    container['command'] = ['python3', '-u', '/probe/lvms_io_server.py', '--data-dir', '/data',
                            '--run-id', run_id, '--host', '0.0.0.0', '--port', '8080']
    container['ports'] = [{'name': 'io', 'containerPort': 8080}]
    container['resources'] = {'requests': {'cpu': '50m', 'memory': '64Mi'},
                              'limits': {'cpu': '250m', 'memory': '256Mi'}}
    container['readinessProbe'] = {'httpGet': {'path': '/health', 'port': 'io'},
                                   'periodSeconds': 2, 'timeoutSeconds': 2, 'failureThreshold': 3}

    def deployment(name, pod_spec):
        labels = {'app': name, 'operator-lab/run': run_id}
        return {'apiVersion': 'apps/v1', 'kind': 'Deployment',
                'metadata': {'name': name, 'namespace': ns},
                'spec': {'replicas': 1, 'strategy': {'type': 'Recreate'},
                         'selector': {'matchLabels': labels},
                         'template': {'metadata': {'labels': labels,
                             'annotations': {'operator-lab/program-sha256': digest}}, 'spec': pod_spec}}}

    wanted.append(deployment('lvms-io', writer_template))
    reader_template = next(copy.deepcopy(o['spec']) for o in original
                           if o['kind'] == 'Pod' and o['metadata']['name'] == 'lvms-reader')
    reader_template['restartPolicy'] = 'Always'
    reader_template['volumes'][1]['configMap']['name'] = config_name
    wanted.append(deployment('lvms-reader', reader_template))
    wanted.append({'apiVersion': 'v1', 'kind': 'Service',
                   'metadata': {'name': 'lvms-io', 'namespace': ns},
                   'spec': {'type': 'NodePort', 'selector': {'app': 'lvms-io', 'operator-lab/run': run_id},
                            'ports': [{'name': 'io', 'port': 8080, 'targetPort': 'io'}]}})
    return {'apiVersion': 'v1', 'kind': 'List', 'items': wanted}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--hostname', action='append', required=True)
    parser.add_argument('--device-path', action='append', required=True)
    args = parser.parse_args()
    directory = Path(__file__).parent
    print(json.dumps(render(args.run_id, args.hostname, args.device_path,
                            (directory / 'lvms_data_probe.py').read_text(),
                            (directory / 'lvms_io_server.py').read_text(),
                            (directory / 'lvms_record_archive.py').read_text()), indent=2))


if __name__ == '__main__':
    main()
