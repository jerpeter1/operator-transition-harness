#!/usr/bin/env python3
"""Prepare an isolated encrypted volume for retained-hardware fresh qualification.

Default mode is a permission dry-run. --provision creates/attaches only the
owned volume while the bound smaller instance is stopped. It never starts an
instance, formats a device, changes permissions, or deletes any volume.
"""
import argparse
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import time
import uuid

PROFILE = 'microshift-dev'
REGION = 'us-west-2'
RUN = 'gitops-full-20261112'
TAGS = {'Name': RUN, 'Project': 'layered-operators-topology-testing',
        'Run': RUN, 'ManagedBy': 'operator-transition-harness',
        'Purpose': 'fresh-qualification-preserve-prior-disks'}


def write_new(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as stream:
        json.dump(value, stream, indent=2)
        stream.write('\n')
        stream.flush()
        os.fsync(stream.fileno())
    directory = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def aws(args, state, *, dry_run=False):
    result = subprocess.run(['aws', '--profile', PROFILE, '--region', REGION, 'ec2'] + args +
                            ['--output', 'json', '--no-cli-pager'], capture_output=True,
                            text=True, timeout=40)
    if dry_run:
        if result.returncode and 'DryRunOperation' in result.stderr:
            return {'authorized': True, 'mutation': False}
        raise RuntimeError('Permission dry-run failed; no mutation attempted')
    if result.returncode:
        file = state / ('aws-error-' + str(time.time_ns()) + '.json')
        write_new(file, {'operation': args[0], 'exit': result.returncode, 'stderr': result.stderr})
        raise RuntimeError('EC2 operation failed; inspect private error receipt')
    return json.loads(result.stdout)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def verify_volume(volume, intent, root_volume):
    require(volume['VolumeId'] != root_volume, 'Target must differ from original root volume')
    require(volume.get('Encrypted') is True and volume.get('Size') == 200 and
            volume.get('VolumeType') == 'gp3', 'Owned volume geometry/encryption mismatch')
    require(volume.get('AvailabilityZone') == intent['availability_zone'], 'Volume zone mismatch')
    require(not volume.get('SnapshotId') and not volume.get('MultiAttachEnabled'),
            'Fresh volume must have no snapshot or multi-attach state')
    tags = {tag['Key']: tag['Value'] for tag in volume.get('Tags', [])}
    require(all(tags.get(key) == value for key, value in TAGS.items()), 'Volume ownership tags mismatch')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--project-root', type=Path, default=Path(__file__).resolve().parents[4])
    parser.add_argument('--provision', action='store_true')
    args = parser.parse_args()
    os.umask(0o077)
    state = args.state_dir.resolve()
    private_root = (args.project_root / 'lab/private').resolve()
    require(state != private_root and state.is_relative_to(private_root), 'Use a private run-state directory')
    binding = json.loads((state / 'host-binding.json').read_text())
    instance_id = binding['instance_id']
    instance = aws(['describe-instances', '--instance-ids', instance_id], state)['Reservations'][0]['Instances'][0]
    require(instance['InstanceType'] == binding['instance_type'] == 'r7i.2xlarge', 'Smaller host changed')
    require(instance['State']['Name'] == 'stopped', 'Host must remain stopped during cloud storage preparation')
    require(instance['Placement']['AvailabilityZone'] == binding['availability_zone'], 'Host zone changed')
    require(instance['RootDeviceName'] == binding['root_device_name'], 'Root device name changed')
    root_map = lambda mappings: next(row['Ebs']['VolumeId'] for row in mappings
                                    if row['DeviceName'] == binding['root_device_name'])
    root_volume = root_map(binding['block_devices'])
    require(root_map(instance['BlockDeviceMappings']) == root_volume, 'Original root volume changed')
    intent_file = state / 'storage-intent.json'
    expected = {'run': RUN, 'instance_id': instance_id, 'availability_zone': binding['availability_zone'],
                'root_volume_id': root_volume, 'size_gib': 200, 'volume_type': 'gp3',
                'encrypted': True, 'attachment_device': '/dev/sdf', 'tags': TAGS}
    if intent_file.exists():
        intent = json.loads(intent_file.read_text())
        require(all(intent.get(key) == value for key, value in expected.items()), 'Existing storage intent differs')
    else:
        intent = dict(expected, client_token=str(uuid.uuid4()), recorded_utc=dt.datetime.now(dt.timezone.utc).isoformat())
        write_new(intent_file, intent)
    create = ['create-volume', '--availability-zone', intent['availability_zone'], '--size', '200',
              '--volume-type', 'gp3', '--iops', '3000', '--throughput', '125', '--encrypted',
              '--client-token', intent['client_token'], '--tag-specifications',
              json.dumps([{'ResourceType': 'volume', 'Tags': [{'Key': k, 'Value': v} for k, v in TAGS.items()]}])]
    aws(create + ['--dry-run'], state, dry_run=True)
    if not args.provision:
        print('Storage permission check passed; no volume created or attached; compute remains stopped.')
        return
    volume_file = state / 'volume-created.json'
    if volume_file.exists():
        created = json.loads(volume_file.read_text())
    else:
        attempted = state / 'volume-create-attempt.json'
        fingerprint = {'client_token': intent['client_token'], 'instance_id': instance_id,
                       'root_volume_id': root_volume, 'run': RUN}
        if attempted.exists():
            require(json.loads(attempted.read_text()) == fingerprint, 'Create attempt does not match persisted intent')
        else:
            existing = aws(['describe-volumes', '--filters', 'Name=tag:Run,Values=' + RUN,
                            'Name=tag:Project,Values=' + TAGS['Project']], state)['Volumes']
            require(not existing, 'Existing run volume has no matching create receipt; inspect it before proceeding')
            write_new(attempted, fingerprint)
        # The persisted client token makes a transport-uncertain create idempotent.
        created = aws(create, state)
        verify_volume(created, intent, root_volume)
        write_new(volume_file, created)
    volume_id = created['VolumeId']
    for _ in range(12):
        volume = aws(['describe-volumes', '--volume-ids', volume_id], state)['Volumes'][0]
        verify_volume(volume, intent, root_volume)
        if volume['State'] in ('available', 'in-use'):
            break
        time.sleep(5)
    else:
        raise RuntimeError('Owned volume not ready; inspect the same volume, do not create another')
    device = intent['attachment_device']
    for mapping in instance['BlockDeviceMappings']:
        if mapping['DeviceName'] == device:
            require(mapping['Ebs']['VolumeId'] == volume_id, 'Attachment device is already occupied')
    attachments = volume.get('Attachments', [])
    if attachments:
        require(len(attachments) == 1 and attachments[0]['InstanceId'] == instance_id and
                attachments[0]['Device'] == device, 'Volume attached elsewhere')
    else:
        require(volume['State'] == 'available', 'New volume is not available')
        attach = ['attach-volume', '--volume-id', volume_id, '--instance-id', instance_id, '--device', device]
        aws(attach + ['--dry-run'], state, dry_run=True)
        # Recheck stopped/root/attachment conditions immediately before mutation.
        current = aws(['describe-instances', '--instance-ids', instance_id], state)['Reservations'][0]['Instances'][0]
        require(current['State']['Name'] == 'stopped' and root_map(current['BlockDeviceMappings']) == root_volume,
                'Host state/root volume changed before attachment')
        require(not any(row['DeviceName'] == device for row in current['BlockDeviceMappings']), 'Attachment slot changed')
        receipt = aws(attach, state)
        write_new(state / ('volume-attach-' + str(time.time_ns()) + '.json'), receipt)
    for _ in range(12):
        volume = aws(['describe-volumes', '--volume-ids', volume_id], state)['Volumes'][0]
        verify_volume(volume, intent, root_volume)
        attachments = volume.get('Attachments', [])
        if (len(attachments) == 1 and attachments[0]['InstanceId'] == instance_id and
                attachments[0]['Device'] == device and attachments[0]['State'] == 'attached'):
            break
        time.sleep(5)
    else:
        raise RuntimeError('Attachment not confirmed; inspect existing volume')
    output = {'observed_utc': dt.datetime.now(dt.timezone.utc).isoformat(), 'volume_id': volume_id,
              'instance_id': instance_id, 'root_volume_id': root_volume,
              'availability_zone': intent['availability_zone'], 'size_gib': 200,
              'encrypted': True, 'type': 'gp3', 'device_hint': device,
              'cloud_attachment_verified': True, 'formatted': False}
    target = state / 'volume-binding.json'
    if target.exists():
        old = json.loads(target.read_text())
        require(all(old[key] == output[key] for key in output if key != 'observed_utc'), 'Existing volume binding differs')
    else:
        write_new(target, output)
    print('Owned encrypted 200-GiB volume attached; original root unchanged; compute still stopped; no formatting performed.')


if __name__ == '__main__':
    main()
