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
import re
import subprocess
import time
import uuid

PROFILE = 'microshift-dev'
REGION = 'us-west-2'
RUN = 'gitops-full-20261112'
TAGS = {'Name': RUN, 'Project': 'layered-operators-topology-testing',
        'Run': RUN, 'ManagedBy': 'operator-transition-harness',
        'Purpose': 'fresh-qualification-preserve-prior-disks'}


def tags_for_run(run):
    return dict(TAGS, Name=run, Run=run)


def validate_run(run):
    require(isinstance(run, str) and len(run) <= 253 and bool(run),
            'Run must be a nonempty DNS-safe name')
    labels = run.split('.')
    require(all(0 < len(label) <= 63 and
                re.fullmatch(r'[a-z0-9](?:[a-z0-9-]*[a-z0-9])?', label)
                for label in labels), 'Run must be DNS-safe and cannot contain path syntax')
    return run


def validate_attachment_device(device, root_device_name=None):
    require(isinstance(device, str) and re.fullmatch(r'/dev/sd[f-z]', device),
            'Attachment device must be one of /dev/sdf through /dev/sdz')
    require(device != root_device_name, 'Attachment device must not be the original root device')
    return device


def validate_attachment_slot(device, root_device_name, mappings, owned_volume_id=None):
    validate_attachment_device(device, root_device_name)
    for mapping in mappings:
        if mapping.get('DeviceName') == device:
            mapped_volume = mapping.get('Ebs', {}).get('VolumeId')
            require(owned_volume_id is not None and mapped_volume == owned_volume_id,
                    'Attachment device is already occupied')
    return device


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


def verify_volume(volume, intent, root_volume, expected_tags=None):
    require(volume['VolumeId'] != root_volume, 'Target must differ from original root volume')
    require(volume.get('Encrypted') is True and volume.get('Size') == 200 and
            volume.get('VolumeType') == 'gp3', 'Owned volume geometry/encryption mismatch')
    require(volume.get('AvailabilityZone') == intent['availability_zone'], 'Volume zone mismatch')
    require(not volume.get('SnapshotId') and not volume.get('MultiAttachEnabled'),
            'Fresh volume must have no snapshot or multi-attach state')
    tags = {tag['Key']: tag['Value'] for tag in volume.get('Tags', [])}
    expected_tags = TAGS if expected_tags is None else expected_tags
    require(all(tags.get(key) == value for key, value in expected_tags.items()), 'Volume ownership tags mismatch')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--project-root', type=Path, default=Path(__file__).resolve().parents[4])
    parser.add_argument('--run', default=RUN, help='DNS-safe unique private run identity (default: historical run)')
    parser.add_argument('--attachment-device', default='/dev/sdf',
                        help='unused guest attachment slot /dev/sdf through /dev/sdz')
    parser.add_argument('--provision', action='store_true')
    args = parser.parse_args(argv)
    run = validate_run(args.run)
    device = validate_attachment_device(args.attachment_device)
    tags = tags_for_run(run)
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
    validate_attachment_device(device, binding['root_device_name'])
    # Refuse a conflicting slot before creating a volume. A completed prior
    # create receipt permits only resuming that exact owned attachment.
    prior_created = state / 'volume-created.json'
    owned_id = json.loads(prior_created.read_text())['VolumeId'] if prior_created.exists() else None
    validate_attachment_slot(device, binding['root_device_name'],
                             instance['BlockDeviceMappings'], owned_id)
    intent_file = state / 'storage-intent.json'
    expected = {'run': run, 'instance_id': instance_id, 'availability_zone': binding['availability_zone'],
                'root_volume_id': root_volume, 'size_gib': 200, 'volume_type': 'gp3',
                'encrypted': True, 'attachment_device': device, 'tags': tags}
    if intent_file.exists():
        intent = json.loads(intent_file.read_text())
        require(all(intent.get(key) == value for key, value in expected.items()), 'Existing storage intent differs')
    else:
        intent = dict(expected, client_token=str(uuid.uuid4()), recorded_utc=dt.datetime.now(dt.timezone.utc).isoformat())
        write_new(intent_file, intent)
    create = ['create-volume', '--availability-zone', intent['availability_zone'], '--size', '200',
              '--volume-type', 'gp3', '--iops', '3000', '--throughput', '125', '--encrypted',
              '--client-token', intent['client_token'], '--tag-specifications',
              json.dumps([{'ResourceType': 'volume', 'Tags': [{'Key': k, 'Value': v} for k, v in tags.items()]}])]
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
                       'root_volume_id': root_volume, 'run': run}
        if attempted.exists():
            require(json.loads(attempted.read_text()) == fingerprint, 'Create attempt does not match persisted intent')
        else:
            existing = aws(['describe-volumes', '--filters', 'Name=tag:Run,Values=' + run,
                            'Name=tag:Project,Values=' + tags['Project']], state)['Volumes']
            require(not existing, 'Existing run volume has no matching create receipt; inspect it before proceeding')
            write_new(attempted, fingerprint)
        # The persisted client token makes a transport-uncertain create idempotent.
        created = aws(create, state)
        verify_volume(created, intent, root_volume, tags)
        write_new(volume_file, created)
    volume_id = created['VolumeId']
    for _ in range(12):
        volume = aws(['describe-volumes', '--volume-ids', volume_id], state)['Volumes'][0]
        verify_volume(volume, intent, root_volume, tags)
        if volume['State'] in ('available', 'in-use'):
            break
        time.sleep(5)
    else:
        raise RuntimeError('Owned volume not ready; inspect the same volume, do not create another')
    device = intent['attachment_device']
    validate_attachment_slot(device, binding['root_device_name'],
                             instance['BlockDeviceMappings'], volume_id)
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
        validate_attachment_slot(device, binding['root_device_name'], current['BlockDeviceMappings'])
        receipt = aws(attach, state)
        write_new(state / ('volume-attach-' + str(time.time_ns()) + '.json'), receipt)
    for _ in range(12):
        volume = aws(['describe-volumes', '--volume-ids', volume_id], state)['Volumes'][0]
        verify_volume(volume, intent, root_volume, tags)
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
