#!/usr/bin/env python3
"""Render pinned LVMS OLM inputs or check a manual InstallPlan offline.

This module never applies a resource or approves a plan. Runtime capture must
still verify the installed CSV and actual operator/operand image IDs.
"""
import argparse
import binascii
import base64
from io import BytesIO
import gzip
import hashlib
import json
from pathlib import Path
import re
import zlib


def binding(path=None):
    path = path or Path(__file__).parents[1] / 'fixtures/lvms-data/release-candidate.json'
    value = json.loads(Path(path).read_text())
    for key in ('catalog_image', 'bundle_image', 'operator_image'):
        if not re.fullmatch(r'[^\s]+@sha256:[0-9a-f]{64}', value[key]):
            raise ValueError('Immutable image reference required: ' + key)
    if value['package'] != 'lvms-operator' or value['installation_namespace'] != 'openshift-lvm-storage':
        raise ValueError('Unexpected operator binding')
    return value


def render(candidate):
    ns = candidate['installation_namespace']
    return {'apiVersion': 'v1', 'kind': 'List', 'items': [
        {'apiVersion': 'v1', 'kind': 'Namespace',
         'metadata': {'name': ns, 'annotations': {'workload.openshift.io/allowed': 'management'}}},
        {'apiVersion': 'operators.coreos.com/v1', 'kind': 'OperatorGroup',
         'metadata': {'name': 'operator-lab-lvms', 'namespace': ns},
         'spec': {'targetNamespaces': [ns]}},
        {'apiVersion': 'operators.coreos.com/v1alpha1', 'kind': 'CatalogSource',
         'metadata': {'name': 'operator-lab-lvms-catalog', 'namespace': 'openshift-marketplace'},
         'spec': {'sourceType': 'grpc', 'image': candidate['catalog_image'],
                  'displayName': 'Pinned LVMS lab catalog', 'publisher': 'Operator lab',
                  'grpcPodConfig': {'securityContextConfig': 'restricted'}}},
        {'apiVersion': 'operators.coreos.com/v1alpha1', 'kind': 'Subscription',
         'metadata': {'name': 'operator-lab-lvms', 'namespace': ns},
         'spec': {'name': candidate['package'], 'channel': candidate['channel'],
                  'source': 'operator-lab-lvms-catalog', 'sourceNamespace': 'openshift-marketplace',
                  'startingCSV': candidate['csv'], 'installPlanApproval': 'Manual'}}]}


MAX_BUNDLE_CONFIGMAP_INPUT_BYTES = 4 * 1024 * 1024
MAX_CSV_MANIFEST_BYTES = 2 * 1024 * 1024
CSV_BINARY_DATA_SUFFIX = '.clusterserviceversion.yaml'


def resolve_csv_manifest(resource, candidate, *, bundle_configmaps=None, catalog_uid=None,
                         parse_manifest=json.loads):
    """Validate an inline CSV or resolve its native bundle ConfigMap reference.

    ``bundle_configmaps`` maps ``(namespace, name)`` to captured ConfigMap API
    objects. ``parse_manifest`` defaults to JSON for local callers and may be
    supplied as ``yaml.safe_load`` when the decoded bundle CSV is YAML.
    """
    if resource.get('sourceName') != 'operator-lab-lvms-catalog' or \
            resource.get('sourceNamespace') != 'openshift-marketplace':
        raise ValueError('CSV resolved from an unexpected catalog')

    manifest = resource['manifest']
    if not isinstance(manifest, (str, bytes)):
        raise ValueError('InstallPlan CSV manifest must be text or bytes')
    try:
        parsed_manifest = parse_manifest(manifest)
    except Exception as exc:
        raise ValueError('InstallPlan CSV manifest is malformed') from exc
    if not isinstance(parsed_manifest, dict):
        raise ValueError('InstallPlan CSV manifest must decode to an object')

    cm_uid = None
    cm_resource_version = None
    is_configmap_reference = parsed_manifest.get('kind') == 'ConfigMap'
    if not is_configmap_reference:
        csv = parsed_manifest
        decoded_bytes = manifest.encode('utf-8') if isinstance(manifest, str) else manifest
    else:
        # OLM's bundle lookup resource.manifest uses a flat reference object,
        # not a Kubernetes object with a metadata wrapper.
        ref_name = parsed_manifest.get('name')
        ref_namespace = parsed_manifest.get('namespace')
        if not isinstance(ref_name, str) or not ref_name or \
                not isinstance(ref_namespace, str) or not ref_namespace:
            raise ValueError('CSV ConfigMap reference identity is missing')
        if (parsed_manifest.get('catalogSourceName') != 'operator-lab-lvms-catalog' or
                parsed_manifest.get('catalogSourceNamespace') != 'openshift-marketplace'):
            raise ValueError('CSV ConfigMap reference catalog differs from the pinned catalog')
        if not isinstance(catalog_uid, str) or not catalog_uid:
            raise ValueError('Bound CatalogSource UID is required for native CSV references')
        configmaps = bundle_configmaps if isinstance(bundle_configmaps, dict) else {}
        configmap = configmaps.get((ref_namespace, ref_name))
        if not isinstance(configmap, dict):
            raise ValueError('Referenced bundle ConfigMap capture is missing')
        metadata = configmap.get('metadata')
        if not isinstance(metadata, dict) or metadata.get('name') != ref_name or \
                metadata.get('namespace') != ref_namespace or ref_namespace != 'openshift-marketplace':
            raise ValueError('Referenced bundle ConfigMap identity differs')
        cm_uid = metadata.get('uid')
        cm_resource_version = metadata.get('resourceVersion')
        if not isinstance(cm_uid, str) or not cm_uid or \
                not isinstance(cm_resource_version, str) or not cm_resource_version:
            raise ValueError('Referenced bundle ConfigMap UID/resourceVersion is missing')
        labels = metadata.get('labels')
        annotations = metadata.get('annotations')
        if not isinstance(labels, dict) or labels.get('olm.managed') != 'true':
            raise ValueError('Referenced ConfigMap is not marked as OLM managed')
        if not isinstance(annotations, dict) or \
                annotations.get('olm.sourceImage') != candidate['bundle_image'] or \
                annotations.get('olm.contentEncoding') != 'gzip+base64':
            raise ValueError('Referenced ConfigMap source image differs from the pinned bundle')
        if (annotations.get('operators.operatorframework.io.bundle.package.v1') != 'lvms-operator' or
                annotations.get('operators.operatorframework.io.bundle.channel.default.v1') != 'stable-5.0'):
            raise ValueError('Referenced ConfigMap package/default channel differs')
        owners = metadata.get('ownerReferences')
        catalog_owners = [owner for owner in owners if isinstance(owner, dict) and
                          owner.get('kind') == 'CatalogSource'] if isinstance(owners, list) else []
        if len(catalog_owners) != 1 or \
                catalog_owners[0].get('name') != 'operator-lab-lvms-catalog' or \
                catalog_owners[0].get('uid') != catalog_uid:
            raise ValueError('Referenced ConfigMap is not owned by the bound CatalogSource')
        binary_data = configmap.get('binaryData')
        if not isinstance(binary_data, dict):
            raise ValueError('Referenced ConfigMap binaryData is missing')
        keys = [key for key in binary_data if isinstance(key, str) and key.endswith(CSV_BINARY_DATA_SUFFIX)]
        if len(keys) != 1:
            raise ValueError('Expected exactly one bundle CSV binaryData entry')
        encoded = binary_data[keys[0]]
        if not isinstance(encoded, str) or len(encoded.encode('utf-8')) > MAX_BUNDLE_CONFIGMAP_INPUT_BYTES:
            raise ValueError('Encoded bundle CSV exceeds the 4-MiB input limit')
        try:
            inner_ascii = base64.b64decode(encoded, validate=True).decode('ascii')
            compressed = base64.b64decode(inner_ascii, validate=True)
        except (binascii.Error, ValueError, UnicodeDecodeError) as exc:
            raise ValueError('Bundle CSV binaryData base64 encoding is malformed') from exc
        if not compressed.startswith(b'\x1f\x8b'):
            raise ValueError('Bundle CSV binaryData is not gzip data')
        try:
            with gzip.GzipFile(fileobj=BytesIO(compressed), mode='rb') as stream:
                decoded_bytes = stream.read(MAX_CSV_MANIFEST_BYTES + 1)
        except (OSError, EOFError, zlib.error) as exc:
            raise ValueError('Bundle CSV gzip stream is malformed or truncated') from exc
        if len(decoded_bytes) > MAX_CSV_MANIFEST_BYTES:
            raise ValueError('Decoded bundle CSV exceeds the 2-MiB output limit')
        try:
            csv = parse_manifest(decoded_bytes)
        except Exception as exc:
            raise ValueError('Decoded bundle CSV manifest is malformed') from exc
        if not isinstance(csv, dict):
            raise ValueError('Decoded bundle CSV must be an object')
    if is_configmap_reference:
        if csv.get('kind') != 'ClusterServiceVersion':
            raise ValueError('Resolved bundle object is not a ClusterServiceVersion')
        csv_metadata = csv.get('metadata')
        if not isinstance(csv_metadata, dict) or csv_metadata.get('name') != candidate['csv']:
            raise ValueError('Resolved CSV name differs from the pinned candidate')
    else:
        csv_metadata = csv.get('metadata')
        if not isinstance(csv_metadata, dict):
            raise ValueError('Inline CSV manifest metadata is missing')
    csv_annotations = csv_metadata.get('annotations')
    if not isinstance(csv_annotations, dict) or \
            csv_annotations.get('containerImage') != candidate['operator_image']:
        raise ValueError('Resolved CSV operator image differs from the pinned candidate')

    return csv, {'bundle_configmap_uid': cm_uid,
                 'bundle_configmap_resource_version': cm_resource_version,
                 'csv_manifest_sha256': hashlib.sha256(decoded_bytes).hexdigest()}


def check_plan(plan, candidate, *, bundle_configmaps=None, catalog_uid=None,
               parse_manifest=json.loads):
    problems = []
    csv_evidence = None
    try:
        if plan['metadata']['namespace'] != candidate['installation_namespace']:
            problems.append('InstallPlan namespace differs')
        if not plan['metadata'].get('uid') or not plan['metadata'].get('resourceVersion'):
            problems.append('InstallPlan identity/resourceVersion missing')
        if plan['spec']['approval'] != 'Manual' or plan['spec']['approved'] is not False:
            problems.append('Plan must be unapproved and Manual')
        if plan['spec']['clusterServiceVersionNames'] != [candidate['csv']]:
            problems.append('Plan requests another CSV or extra dependency')
        lookups = plan['status']['bundleLookups']
        if len(lookups) != 1 or lookups[0]['path'] != candidate['bundle_image']:
            problems.append('Resolved bundle graph differs from immutable binding')
        steps = plan['status']['plan']
        csv_steps = [step['resource'] for step in steps
                     if step['resource']['kind'] == 'ClusterServiceVersion']
        if len(csv_steps) != 1 or csv_steps[0]['name'] != candidate['csv']:
            problems.append('CSV installation steps differ')
        else:
            resource = csv_steps[0]
            _, csv_evidence = resolve_csv_manifest(
                resource, candidate, bundle_configmaps=bundle_configmaps,
                catalog_uid=catalog_uid, parse_manifest=parse_manifest)
    except (KeyError, TypeError, ValueError, IndexError):
        problems.append('InstallPlan evidence is missing or malformed')
    return {'schema': 'lvms-install-plan-check-v1',
            'assessment': 'Blocked' if problems else 'Eligible manual plan',
            'problems': problems,
            'csv_evidence': csv_evidence if not problems else None,
            'scope': 'Offline plan binding only; does not apply, approve or establish installed health'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--binding', type=Path)
    parser.add_argument('--check-plan', type=Path)
    args = parser.parse_args()
    candidate = binding(args.binding)
    result = check_plan(json.loads(args.check_plan.read_text()), candidate) if args.check_plan else render(candidate)
    print(json.dumps(result, indent=2))
    return 2 if result.get('assessment') == 'Blocked' else 0


if __name__ == '__main__':
    raise SystemExit(main())
