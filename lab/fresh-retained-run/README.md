# Fresh OS qualification on retained virtual hardware

This source prepares genuinely fresh OS disks while preserving the previous
qualified fixture's disks, NVRAM and exact virtual hardware identities. It does
not establish a new qualification result. Added-node execution is a separately
gated phase after a healthy SNO and continuous 600-sample baseline.

- `cloud_storage.py` defaults to an AWS permission dry-run. `--provision` creates
  one tagged, encrypted 200-GiB gp3 volume and attaches it while the bound smaller
  host is stopped. A durable token and create-attempt record prevent duplicate
  volume creation after uncertain transport. Root, instance type, zone and
  attachment identity are checked. No instance start, formatting or deletion.
- `safe_storage.py` provides pure tested kernel-device and domain XML guards.
  Physical EBS volume serials and guest-visible disk serials are distinct. Domain
  transformations retain UUID, resources, guest disk serial and NIC bindings;
  only new disk, NVRAM, install media and serial-log paths change.
- `mount_storage.py` runs on the bound host. It identifies the exact new volume
  by serial, excludes the original root, requires a blank whole disk and uses
  no force-format option. A durable XFS UUID intent permits safe remount without
  reformatting. Both the owned device's mountpoint and the mounted source must
  match. Existing disks and fstab are untouched.
- `init_retained.py` records exact original guest XML and old storage/NVRAM
  bindings, then prepares only the fresh SNO inputs using existing private
  registry/access configuration. It does not create fresh added-node resources.
- `boot_sno.py` verifies the mounted pool, all retained guests off, exact SNO
  identity, original XML hash and resource budget. It stages a blank no-backing
  disk and fresh Agent media for the SNO only, then verifies that added guest
  definitions and old NVRAM remain unchanged. Exclusive intent prevents blind
  reruns after a partial attempt.

- `boot_added.py` accepts only retained plan index 1 or 2. Before any new disk,
  media copy, NVRAM creation or domain redefine/boot, it requires the durable
  first-mutation marker, the exact healthy 600-sample baseline, current platform
  and exact etcd membership evidence, original observer PID/source bindings,
  marker-bound join media, owned storage and resource floors. It requires at
  least an hour left in the original HTTP window and preserves old disks/NVRAM.
  Separate exclusive intent and result receipts prevent a blind repeat after
  uncertain transport. A boot receipt proves boot only, not node enrollment.

- `resume_sno.py --snapshot` binds a cleanly parked setup to all six inactive
  domain definitions, the existing SNO disk/NVRAM, old data, exact XFS volume,
  public proxy trust and host boot identity. `--boot` accepts only a new bounded
  host window and different host boot ID; it mounts the recorded filesystem
  without formatting and starts the same installed SNO. It requires no first
  mutation, HTTP probe, join media or added-node resources. This is a setup-only
  resume, never a way to split an active case or reset a test clock.
- `rollover_setup_window.py` defaults read-only and verifies the actual EC2 host
  is stopped, an all-off pre-baseline snapshot exists, and the original deadline
  guard has an observed terminal result. `--archive` preserves only an allowlist
  of setup/window/observer records. It never starts compute or changes timers.

The host retains its four-hour auto-stop. Do not start or reconfigure either added
guest, create its new disk/NVRAM, or stage its media until continuous HTTP/resource
observation is healthy and the first-mutation marker has been fsynced. Retained
hardware is explicitly inherited infrastructure; old OS state is not reused.

All runtime bindings, cloud identifiers, XML, registry configuration, SSH keys and
raw observations remain under `lab/private`. Source is delivered through private
draft PR1; no merge or source ZIP. Read the full rerun plan under `docs/` before
execution. This directory is run-specific source, not an unattended installer.

Focused checks from the repository root:

```sh
python3 -m unittest discover -s lab/fresh-retained-run -p 'test_*.py'
```

AWS reference: [volume creation](https://docs.aws.amazon.com/cli/latest/reference/ec2/create-volume.html),
[attachment](https://docs.aws.amazon.com/cli/latest/reference/ec2/attach-volume.html),
and [NVMe volume identity](https://docs.aws.amazon.com/ebs/latest/userguide/identify-nvme-ebs-device.html).
