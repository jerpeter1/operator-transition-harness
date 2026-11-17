# Retained LVMS pool capacity proposal — November 17, 2026

**Authorized 300 GiB target; the volume and filesystem growth have been applied and verified.** The lab
is stopped. The proposed change grows only the existing encrypted LVMS pool
`vol-0feed281b9c216829` from **200 to 300 GiB**, followed by extending its existing
XFS filesystem. Its volume ID and filesystem UUID remain the required identities.
All five disks are retained. The smaller host, native timer, 3,000 IOPS and
125 MiB/s throughput remain unchanged.

Window07's actual pre-boot resource sample recorded 41.42 GiB free. The first
floor breach recorded 39.135 GiB at 09:04:36 UTC against the unchanged 40 GiB
minimum. A separate read-only capacity check after graceful shutdown measured
34.724 GiB free. Adding 100 GiB provides room above that floor for the next cold
start; actual free space must be measured afterward. It does not guarantee that
readiness will pass. The readiness samples also recorded API timeouts.

The incremental storage estimate is **USD 8.00 per full month**, prorated for the
period retained, before tax or account discounts. AWS Price List API verification
for Oregon returned SKU `BB8UJWJ4XPFJB95G`, usage
`USW2-EBS:VolumeUsage.gp3`, USD 0.08/GB-month, effective November 1 and published
November 14, 2026. See [AWS EBS pricing](https://aws.amazon.com/ebs/pricing/).
AWS does not support reducing an EBS volume's size in place; see
[Elastic Volumes](https://docs.aws.amazon.com/ebs/latest/userguide/ebs-modify-volume.html).

## Concrete action and guards

The read-only `lab/lvms_pool_growth_plan.py` preview has checked the live stopped
instance, exact five-volume attachment set, original encrypted 200 GiB gp3 pool,
and the closed Window07 stop/capacity receipts. Four focused tests reject changed
host state, disk sets, geometry, performance, attachment, boot or stop evidence.
The saved private preview identifies the exact capacity-only cloud command and
filesystem mount point. This program has no apply mode.

After explicit approval:

1. Recheck those same conditions and save a one-shot growth intent.
2. Increase only this volume's size to 300 GiB and preserve the provider response
   and modification status. Do not replay an uncertain modification.
3. Use a bounded host-only session with all six guests off. Re-identify the exact
   whole-disk EBS serial and XFS UUID, reject partitions or unexpected mounts,
   and capture existing VM file identities before extending the filesystem.
4. Extend only that existing XFS filesystem, then verify its UUID, capacity,
   retained files, all disks and timer. See [AWS filesystem extension guidance](https://docs.aws.amazon.com/ebs/latest/userguide/recognize-expanded-volume-linux.html).
5. Record growth as a separate intervention. Prepare and test the subsequent
   resume/park validators for the explicit approved geometry before starting
   guests, then repeat the required fresh HA, volume and data checks.

Current resume validators intentionally enforce the original 200 GiB geometry.
They must remain frozen with their original observations. A separately versioned
successor must admit only this approved retained-pool growth, preserving the
200 GiB blank-disk admission guard and every unrelated disk rule. The original
volume binding must not be edited to pretend the larger disk existed earlier.

The 40 GiB floor stays in force. This proposal deletes no retained data, replaces
no disk, formats nothing and resizes no guest virtual disk. Cleanup and the
original resource-coverage decision remain outstanding. No original observer or
writer will be replayed.

## Offline preparation while approval is pending

A separate `lab/lvms_retained_pool_geometry.py` checker now validates only the
proposed retained-pool geometry and receipt links. Focused offline checks pass,
using the exact original binding and explicitly synthetic future growth facts.
It requires the exact proposed volume, original binding hash, growth receipt and
authorization hash, unchanged filesystem identity, 300 GiB whole-disk geometry,
gp3 performance and attachment, and bounded before/after filesystem sizes. It
rejects root ancestry, partitions, unexpected mounts, malformed identifiers and
changed receipt links. The existing blank-disk guard's source hash is unchanged
and still rejects a 300 GiB blank disk. No current controller calls this new
checker, and it is not evidence of authorization or a live growth operation.

The next bounded attempt should use one host boot with two separately sealed
phases. The first phase keeps all six guests off and performs only the approved
capacity change and filesystem extension. A failure or insufficient remaining
readiness time closes the window. Guest continuation requires a verified growth
receipt, fresh resource sample and the separately tested geometry-aware start
and shutdown paths. The second phase performs the required fresh HA, policy,
volume and all-three-data checks before and after the exact cleanup operation.

Window07 must remain a closed, unqualified guest epoch in this history. Its
physical identity and resource-hold records can connect the prior host evidence,
but cannot supply the missing HA/runtime/data proof or uninterrupted content
continuity since Window06. Fresh checks establish the next window's state; they
do not retroactively qualify Window07 or fill the original resource-sampling gap.

The separate `lab/lvms_closed_unqualified_epoch07.py` adapter and its pinned input
inventory now reproduce Window07's physical closure from the actual retained
records. Seven focused tests pass. The adapter rechecks all 190 manifested files,
joins the validated 03–06 history and both retrieval boots, and preserves explicit
`runtime_qualified=false`, `new_data_proof=false` and `cleanup_applied=false`
outputs. The compressed archive remains a pinned owner-verified handoff reference;
the adapter explicitly reports that it rechecks the uncompressed files rather
than re-reading the compressed archive. It changes no historical validator and
has no current live controller caller.

The stopped capacity inventory records allocated guest OS images of approximately
56.46, 51.37 and 47.64 GiB. The separate diagnostic backup occupies 5.75 GiB;
relocating that backup alone would leave about 40.47 GiB free before another
cold start, providing insufficient headroom above the retained 40 GiB floor.
