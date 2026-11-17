"""Read-only proposal for one retained LVMS pool expansion. No apply mode."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess

INSTANCE = 'i-05679c215e5176bbb'
VOLUME = 'vol-0feed281b9c216829'
VOLUMES = {'vol-01d1c97c421826640', 'vol-02f0cb57ffb7fd959',
           'vol-07d7dd7f0e30e6ec9', 'vol-0b1cdbb6963a71b25', VOLUME}
BOOT = '27e2a924-96e9-4f65-8533-868248e731ad'
STOP_SHA = '066e9226dd8b7fc721d5f37aed8c77338e8c91c79e37093783f2296c9ada2065'
FS_UUID = 'd393b43f-74f5-4258-a062-0ec58abafaf6'
POOL = '/var/lib/libvirt/images/lvms-full-20261116-policy1'
PREFIX = ['aws', '--profile', 'microshift-dev', '--region', 'us-west-2', 'ec2']


def require(ok, message):
    if not ok:
        raise ValueError(message)


def build_plan(instance, volume, stopped, capacity):
    require(instance.get('InstanceId') == INSTANCE and instance.get('InstanceType') == 'r7i.2xlarge'
            and instance.get('State', {}).get('Name') == 'stopped', 'Same smaller host must be stopped')
    require({x['Ebs']['VolumeId'] for x in instance.get('BlockDeviceMappings', [])} == VOLUMES,
            'Exact five retained volumes required')
    attachments = volume.get('Attachments', [])
    require(volume.get('VolumeId') == VOLUME and volume.get('Size') == 200 and
            volume.get('VolumeType') == 'gp3' and volume.get('Iops') == 3000 and
            volume.get('Throughput') == 125 and volume.get('Encrypted') is True and
            len(attachments) == 1 and attachments[0].get('InstanceId') == INSTANCE and
            attachments[0].get('State') == 'attached', 'Original encrypted pool geometry/attachment differs')
    require(stopped.get('state') == 'stopped' and stopped.get('instance_id') == INSTANCE and
            stopped.get('all_six_guests_previously_verified_off') is True and
            stopped.get('before_fixed_deadline') is True and stopped.get('stop_result_sha256') == STOP_SHA and
            set(stopped.get('retained_volume_ids', [])) == VOLUMES, 'Window07 stop receipt differs')
    require(capacity.get('schema') == 'lvms07-stopped-pool-capacity-v1' and
            capacity.get('all_six_domains_off') is True and capacity.get('host_boot_id') == BOOT and
            capacity.get('pool_root') == POOL and
            0 < capacity.get('pool_available_bytes', 0) < 40 * 1024**3 and
            199 * 1024**3 < capacity.get('pool_total_bytes', 0) <= 200 * 1024**3,
            'Closed capacity evidence does not show the same pool below its floor')
    return {'schema': 'lvms-retained-pool-growth-proposal-v1', 'status': 'Awaiting explicit approval',
            'instance_id': INSTANCE, 'volume_id': VOLUME, 'old_size_gib': 200, 'target_size_gib': 240,
            'type': 'gp3', 'iops': 3000, 'throughput_mib_s': 125, 'filesystem_uuid': FS_UUID,
            'pool_mountpoint': POOL, 'minimum_free_gib': 40,
            'observed_free_gib_after_stop': capacity['pool_available_bytes'] / 1024**3,
            'estimated_extra_storage_usd_per_month': 3.20,
            'price_basis': 'AWS Oregon gp3 SKU BB8UJWJ4XPFJB95G, USD0.08/GB-Mo; effective 2026-11-01, published 2026-11-14',
            'cloud_command_after_approval': PREFIX + ['modify-volume', '--volume-id', VOLUME, '--size', '240'],
            'filesystem_command_after_approval_and_fresh_guards': ['sudo', 'xfs_growfs', '-d', POOL],
            'required_execution_order': [
                'Recheck exact stopped instance, five volume IDs and unchanged original pool geometry; save one-shot intent',
                'Request only 200-to-240 GiB capacity growth; preserve native cloud response and modification status',
                'Use a separately bounded host-only window with all six guests off and native timer unchanged',
                'Identify only the same encrypted whole-disk EBS serial and XFS UUID; reject partitions, unexpected mounts or changed VM files',
                'Grow only that existing XFS filesystem; record before/after capacity, UUID, volume and VM-file identities',
                'Park the host or continue only with a separately sealed successor that explicitly validates the approved 240 GiB geometry'],
            'limits': ['EBS size cannot be reduced in place; recurring storage charge continues while retained',
                       'No disk deletion, disk replacement, new volume, guest image resize, formatting, performance change or threshold relaxation',
                       'Original 200 GiB bindings and all baseline evidence remain immutable; growth is a separate intervention',
                       'Readiness, data/identity proofs, cleanup and the original resource-coverage decision remain outstanding'],
            'source_sha256': hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--state-dir', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    def aws(argv):
        return json.loads(subprocess.run(PREFIX + argv, check=True, capture_output=True, text=True, timeout=90).stdout)
    instance = aws(['describe-instances', '--instance-ids', INSTANCE])['Reservations'][0]['Instances'][0]
    volume = aws(['describe-volumes', '--volume-ids', VOLUME])['Volumes'][0]
    base = args.state_dir.resolve()
    stop_path = base / 'case-window-07/cloud-stopped.json'
    capacity_path = base / 'case-window-07/stopped-pool-capacity.json'
    value = build_plan(instance, volume, json.loads(stop_path.read_bytes()), json.loads(capacity_path.read_bytes()))
    value['input_sha256'] = {str(p.relative_to(base)): hashlib.sha256(p.read_bytes()).hexdigest()
                             for p in (stop_path, capacity_path)}
    with args.output.open('x') as stream:
        json.dump(value, stream, sort_keys=True, indent=2)
        stream.write('\n')
    print(json.dumps({'status': value['status'], 'proposal': str(args.output), 'no_mutations': True}))


if __name__ == '__main__':
    main()
