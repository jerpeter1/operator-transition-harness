# LVMS fixture readiness — November 16, 2026

LVMS is the next operator selected by the user. This milestone prepares the
LVMS-01 existing-volume continuity fixture; all three LVMS cases remain **Not
run**. GitOps results and its frozen evidence stay unchanged.

## Verified state and immediate boundary

Read-only AWS verification on November 16 confirmed the retained host is stopped
and remains r7i.2xlarge. Private PRs 1 and 3 remain open, draft and unmerged at
their delivered heads. No host start, operator installation, disk allocation or
topology mutation occurred during this readiness milestone.

The existing cluster has already transitioned to three control planes. Installing
LVMS there could qualify a fixture, but cannot establish LVMS-01 continuity from
a single-node baseline. Plan a separate fresh SNO fixture on retained hardware,
preserving all old disks, NVRAM and prior evidence. Do not reuse the run-specific
GitOps execution authorization or assume its catalog compatibility exception
applies to LVMS.

## Readiness gates

| Gate | Current evidence / required next input |
| --- | --- |
| Release binding | LVMS installed CSV, bundle/catalog digests, actual operand digests and matching source commit are absent. Resolve against the selected payload before installation; audit source is not a release binding. |
| Device isolation | No dedicated LVMS guest-disk/backing map exists. Bind each node name and guest UUID to canonical device identity, stable by-id path and unique host backing identity. Exclude OS, old retained disks/NVRAM, host root, backing-pool devices and all LSO allocations. |
| Blank devices | Fresh read-only host and guest evidence must show whole writable test disks, no signatures, partitions, holders or mounts. Unknown is Blocked. Never use forced wipe or broad device discovery to make the fixture fit. |
| Resource budget | GitOps headroom is historical. Account for operator, CSI/VG-manager and one small storage workload in the 64-GiB host budget before boot. Preserve smaller instance and four-hour auto-stop. Storage backing capacity and guest disk capacity are separate measurements. |
| Fresh baseline | New SNO must be healthy and pinned before LVMS/PVC/workload qualification. Start durable probes before adding either control plane. Preserve natural reconciliation. |
| Timing | No LVMS recovery/outage acceptance limit is agreed. Report exploratory durations without a timing pass. An operational timeout and parking reserve must be explicit before any run; do not copy the GitOps 1,800-second limit silently. |

## Device evidence checker

`lab/check_lvms_devices.py` checks a normalized private inventory offline. It has
no cloud, SSH, device-write or installation capability. Specify the freshness
bound explicitly:

```sh
python3 lab/check_lvms_devices.py /PRIVATE/inventory.json --max-age-seconds 300
```

Here 300 seconds is a caller-selected example, not a project acceptance limit.
The result is **Blocked** (exit 2) or **Eligible snapshot** (exit 0). Neither
authorizes allocation or passes a case. Recheck identities at actual use.

Inventory schema `lvms-device-inventory-v1` contains `captured_at` with timezone,
`protected_backing_ids`, and exactly three `nodes`. Each node has `node`,
`guest_uuid`, `role` (`initial` once, `addition` twice),
`protected_device_ids`, and nonempty `devices`. Each device has `canonical_id`,
`path`, `backing_id`, `owner` equal to `lvms-test`, `whole_disk` true,
`read_only` false, positive integer `size_bytes`, and empty lists for
`mountpoints`, `signatures`, `holders`, and `partitions`.

The later setup integration adds explicit `--stage sno` for a one-initial-node
snapshot before additions. That result is labeled SNO-only; the default
three-node check still requires the initial node and both additions. Neither
stage counts as a live-case result.

This is a normalized evidence consistency check, not independent discovery or
attestation. A reviewer must derive canonical identities from fresh libvirt XML,
host backing paths/filesystem identity, guest serial/WWN and alias resolution,
and read-only block/signature/LVM inventory. Retain raw command output, command
exit status and capture timestamps privately. Missing or failed captures cannot
be normalized as empty lists. Different aliases of one disk must resolve to
one canonical ID. Shared pool filesystem use is not itself shared guest-disk
ownership; unique backing identity and pool capacity both need review. This
checker does not parse CR selectors, verify source hashes or prove the mapper
correct. No inventory has yet passed against this stopped lab.

## LVMS-01 workload and evaluator contract to implement next

1. Pin an image that runs under restricted-v2 with an arbitrary user ID and
   writes to the bound PVC. Record PVC/PV UIDs, CSI volumeHandle, StorageClass,
   node affinity, filesystem identity and mount placement before transition.
2. Write deterministic records containing run ID, monotonic sequence and content
   checksum. Flush and fsync each record before acknowledging it to an independent
   off-volume witness. Fsync new directory entries. Never acknowledge before
   durable write. Preserve exact records and I/O exceptions.
3. Run an independent reader against a captured acknowledged high-water mark.
   Every acknowledged record must be readable and match its expected checksum.
   An unacknowledged tail after interruption is not evidence of acknowledged data
   loss; a missing/mismatched acknowledged record is a failure. Preserve witness
   interruption separately; it creates unknown coverage, not a clean pass.
4. Capture probe timestamps, restart identity, read/write errors and latency gaps
   continuously from qualified SNO through independent node joins and supported
   topology convergence. Local storage must retain its hostname affinity; do not
   require migration to another node or delete/recreate the volume to recover.
5. Compare post-transition identities and acknowledged contents to the baseline.
   Platform failure blocks remaining assertions but cannot erase observed data
   corruption, wrong placement or unintended disk consumption.

LVMS-02 follows with explicit empty devices and WaitForFirstConsumer-compatible
consumers constrained to each eligible added node, without pod `nodeName`.
LVMS-03 uses a separately scoped excluded-node/unavailable-device fixture after
healthy baseline evidence. Neither is implied by LVMS-01 readiness.

Next action: resolve the immutable release candidate and design the private
device map and durable probe. Keep compute stopped until the fixture, capacity
and bounded execution plan are concrete. All twelve non-GitOps cases remain unrun.
