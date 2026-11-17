# LVMS exploratory qualification — November 16–17, 2026

At **03:06:40 UTC November 17**, all six guests and the cloud host are stopped,
before the fixed 03:14 deadline. LVMS-01 and LVMS-02 are **Observed**. LVMS-03's
original evaluator remains **Blocked** because the response omitted a separate
`status.ready` field. A distinct, source-bound offline supplemental audit has now
verified every negative-case check using the declared predicate “explicit failure
corroborated; `ready` absent.” It preserves the original Blocked result. Cleanup
and the original resource-sampling-gap decision remain outstanding; overall
completion is not claimed.

The user chose **measure durations without a timing verdict**. No convergence,
recovery or availability SLA is asserted. Corruption, changed volume identity,
incorrect placement and unintended disk use fail. Resource coverage is explicitly
partial, and acceptance of that limitation remains pending.

## Verified results

| Component | Actual result |
| --- | --- |
| Original observation | One natural 10,800-second window, 22:21:08.793014–01:21:08.793114 UTC. All 10,800 slots recorded: 10,524 acknowledged, 276 transport failures, zero missed slots. No restart, replacement or synthetic finish. |
| Full original data | The single full independent kernel-read-only archive verified 10,554 canonical records: 10,524 acknowledged main-run records plus 30 separately numbered setup records. Zero missing or altered acknowledged records. |
| Final LVMS-01 audit | Raw observation/archive, original PVC/PV/CSI identity and placement, pinned runtime images, three-node HA, exact three healthy etcd voters, all guest/host disk maps and immutable sampled-resource evidence re-evaluated successfully. The saved assessment also passed its own raw-input revalidation. |
| Baseline provenance | Exact original first-600 prefix and read-only archive re-evaluated; original launch/process/source/file binding, first-mutation marker and both added-node boots agree. No live-process requirement was fabricated after the observer exited. |
| Added-node probes (LVMS-02) | Both actual writers were Running/Ready, naturally completed thirty seconds, and had independent Ready read-only readers and verified durable witnesses/data. The aggregate re-evaluated Observed at 02:41:59 UTC. Their PVC/PV/CSI identities are distinct from each other and the original volume. |
| Missing mandatory device (LVMS-03) | Exactly one owned, non-default missing-path class was added to the existing singleton on master-2. Target status is Failed with the exact missing-path reason; aggregate state is Failed with VolumeGroupsReady=False/VGsFailed. The separate ready key is absent. The original evaluator reports Blocked before its later checks. A separate supplemental audit verifies all checks without claiming the absent field is boolean false; the original result stays unchanged. Cleanup is pending. |
| Post-negative data integrity | At 02:55 UTC all 10,524 original acknowledged records and both added-node thirty-record files were independently read again through kernel-read-only, non-root readers. Zero missing or altered records; original and added PVC/PV/CSI identities remain preserved. This does not replace the original final archive or complete the other negative-case checks. |
| Parking | Window03 all six guests gracefully off; cloud host independently observed stopped at 03:06:40.903813 UTC, before 03:14:05.278140. All five attached EBS volumes, smaller host type and native four-hour timer configuration are preserved. The negative-class desired state remains retained for guarded cleanup. |

The failed-request group covers slots 5,844–6,119. Its first request began at
23:58:32.793318 UTC and its last finished at 00:03:07.801386 UTC. Adjacent successful
acknowledgements finished at 23:58:31.850535 and 00:03:08.861025 UTC: a measured
**277.010490-second gap**. Transport timeouts/refusals overlapped the original
node's native HA reboot. This correlation does not establish the sole cause or
exact service outage interval. No agent restart, repair, drain, uncordon or
status patch was used to recover the baseline.

## Resource limitation and declared interventions

Continuous resource sampling began **5,409.407 seconds after the original
observation**. Phase capacity checks cannot fill that first ninety-minute gap.
The captured portion has 180 valid host samples, no internal sampling gap, no
observed host OOM kill and no sampled floor breach. Minima were 5,607.97 MiB host
available memory, 103.08 GiB root free and 75.43 GiB pool free. Seven guest samples
were unavailable around native reboots; guest metrics remain supplemental.
**Overall completion is not claimed while the resource-gap decision is pending.**

The initial LVMS-02 server preview exposed a response-format bug: the cluster
client emitted concatenated JSON objects for a List. No resource had been
created. All eight proposed object identities and every apply intent were proven
absent before the refused start intent was preserved under a distinct name. A
new source version strictly decodes either form and binds the original v5 audit
explicitly; original source, audit and clock files were not changed. Both server
previews then passed, and the first actual probe qualified.

Graceful ACPI shutdown exceeded the harness's 120-second operational wait. That
refusal is retained. A proposed guest-native alternative stopped at its identity
precheck and issued no power commands. The original graceful requests completed
later; all-six-off metadata and an explicit recovery receipt were then captured.
No destroy or forced shutdown was used.

The earlier Window02 copy preserved 525 files. The closed Window03 copy preserved
2,704 files (564,137,098 uncompressed bytes), with every file hash independently
verified locally before cloud stop and again during safe extraction for offline review. VM disks, join media and installation secrets were
excluded. Raw evidence and credentials remain private; source and this report are
in [draft PR #4](https://github.com/jerpeter1/operator-transition-harness/pull/4).
The [dashboard](https://operator-lab-progress.red-hat-ente-1378.chatgpt.site) retains
GitOps results and reports LVMS separately. New live results have not been posted
to Jira; the earlier authorized readiness comment remains separate.

## Separate HA continuation and declared guard corrections

Window03 resumed only the same retained three guests. Before boot, the guard
verified all six domain identities, nineteen backing-file identities, the root
filesystem and three retained pool EBS/filesystem bindings. Prior pools remained
read-only; the current pool remained writable. A new resource stream began before
these boots and is separate from the original gap. Exact three-node HA and three
healthy etcd voters qualified at 02:36:04 UTC. Fresh policies, operator/workload
images, host/guest disk maps and original volume identity also qualified.

The host restart changed the current pool's Linux device number. The guard
accepted it only through the same EBS volume, filesystem UUID and retained file
inodes. No old receipt was refreshed to hide a mismatch. The first probe's finite
reader ended during shutdown, so one supplemental restricted read-only Pod read
the same existing volume; the original writer, failed reader and capture remain
preserved. The first writer was never replayed.

Read-only guards exposed and preserved several implementation refusals: a trailing
newline convention in a firewall comparison; an earlier-stage rule expecting no
added-node thin volumes; fresh verifier timestamps in an otherwise identical
saved-result comparison; and an omitted audit-binding field in a preaction start
intent. Each successor is separate, tested and bounded. Preaction intent migration
occurred only after proving no class/apply intent/resources existed. Original
LVMS-01, LVMS-02 captures and clocks remain unchanged.

The stop guard also encountered ctime changes on the three read-only ISO paths.
All other immutable metadata matched, and all three complete ISO hashes matched
their original boot/join receipts. It accepts only that declared metadata variation,
with hashes rechecked around stop. It does not make a whole-OS bit-for-bit claim.

## Remaining work

The separately versioned offline evaluator has now verified the complete saved
negative-case capture: exact expected failure, unchanged original three-node class,
unchanged protected disk and raw LVM reports, no negative-class LogicalVolume/PVC/PV,
and three published CSIStorageCapacity rows explicitly reporting zero capacity.
It validates frozen source/helper paths and hashes, the original Blocked/raw/intent/
apply chain, and the intent-pinned preview and Node identity. Its distinct result is
`SupplementalObserved`; it never substitutes absent `ready` for a proven false value
or rewrites the original result. Five focused tests pass, including rejection of
null/true/string/numeric values and duplicate readiness conditions.

A cleanup-only successor still needs fresh boot/platform, ownership, original
volume, protected disk/LVM and no-consumer checks plus an exact guarded preview/
removal. Preserve the frozen original module and all original receipts. Do not
monkeypatch it or fabricate an original-format Observed result to unlock cleanup.

Resolve the original resource-sampling-gap decision before claiming overall
completion. No new three-hour clock can replace or fill LVMS-01's missing series.
All guests share one hypervisor. These are exploratory observations, not host-failure
HA, stress-capacity or production-support qualification.
