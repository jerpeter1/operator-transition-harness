# LVMS exploratory qualification — November 16–17, 2026

The cloud host is **stopped**, independently verified at **09:11:30 UTC November
17** after Window07. All six guests stopped gracefully. Window07 held on the
unchanged storage-headroom floor before any cleanup preview or apply. LVMS-01 and LVMS-02 are **Observed**. LVMS-03's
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
| Latest read-only checks | Window06 passed seven stable identity/readiness samples over 123.537 seconds, fresh three-node HA, exact three healthy etcd voters, runtime policies/images and disk/volume checks. At 06:35:59/06:36:04, independent kernel-read-only checks verified all 10,524 original records and both thirty-record added files. No corruption or changed volume identity was observed. |
| Cleanup | Window06 stopped at preview on a platform-receipt hash-key mismatch, after the earlier dependency issue was passed. No cleanup patch/apply intent occurred. The missing-path class remains present. A separate v3 also corrects the distinction between expected owned configuration objects and allocated storage, and handles the known class defaults. Full offline guarded preview, modeled apply and replay-protection checks pass; live cleanup is still outstanding. |
| Latest runtime | Window06 full runtime verifier passed at 06:35:33 UTC, including all three guest policies, images, host/guest disks and known CSI identities. Window05 did not re-read contents; Window06 now supplies the latest complete content proof. |
| Parking | Window06 all six guests gracefully off; cloud host independently observed stopped at 06:44:43.995166 UTC, before 07:04:18.815616. All five attached EBS volumes, smaller host type and native four-hour timer configuration are preserved. |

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

## Window04 cleanup-only continuation

The first parent held before mutation at a guard that combines original-volume
identity with consumer readiness. The failed capture was not retained, so its
cause remains unclassified, consistent with transient readiness. A complete saved
04:29 diagnostic subsequently verified the original PVC/PV/StorageClass/CSI
identities, with only the permitted consumer Pod UID replacement. Both original
Deployment Pods became Ready naturally. This does not reconstruct the earlier
failed capture or prove uninterrupted continuity.

A separately reviewed parent preserved that Blocked outcome and first required
fresh full HA and the unchanged runtime guard to pass. It then created only two
restricted read-only Pods on the existing added-node PVCs, verified their actual
created UIDs and Ready specifications, and read all three existing datasets.
The original observer and finite writers were not replayed. The cleanup preview
then failed while dynamically importing the frozen v5 auditor's dependencies.
No removal patch or cleanup apply intent was created. The original and separate
parent results remain Blocked, and the adverse desired class remains preserved.

The offline v2 successor uses an explicitly hash-verified dependency context for
later audit calls and restores the previous import context. An isolated
`python -I` regression reproduces v1's missing import and verifies the complete
v5 dependency chain with v2. This is source validation, not a live cleanup result.

Two parking previews also refused before shutdown intent because the bookkeeping
incorrectly treated the fifth, unrelated retained attachment as run-owned storage.
The final stop source pins all five unchanged attachments and exactly three owned
pool mounts. Checks against the actual prestart records pass and a substituted
fifth volume is rejected. Graceful shutdown then completed without force.

The closed Window04 delta contains 543 files, 103,855,867 uncompressed bytes; every
hash was verified before cloud stop and after safe extraction. Its archive SHA256
is `de6d882e59812d6d48e4eb020a369111039d81de49c3027aac4180ad73f96b72`.
It references the immutable closed Window03 archive. Independent local copies
combine both sets for offline review; original archives and extractions remain
unchanged. Native four-hour timer settings and all retained storage are preserved.

## Window05 closure and readiness observations

The initial Window05 parent held at the combined original-volume and consumer-
readiness guard after a successful cluster snapshot. A first focused diagnostic
was incomplete because API requests timed out. Its original failed capture is
unavailable, so its cause remains unclassified. No new reader or cleanup mutation
was made. A separate bounded read-only sampler later saved seven complete,
consistent identity comparisons and naturally Ready original workloads over
122.923 seconds. This is a sampled readiness gate, not proof of uninterrupted
availability or a reconstruction of the earlier refusal.

The separately reviewed continuation was not launched: its staging check refused
an already-existing, byte-identical qualified summary before creating the worker
directory. Partial source/manifest/review/binding artifacts and the refusal are
preserved. No cleanup patch occurred. A final official HA capture and the unchanged
full runtime verifier then passed at 05:46:10 UTC before graceful parking.

**Window05 data contents were not re-read.** Runtime, volume identities and sampled
readiness do not substitute for reading the acknowledged records. The latest full
historical content proof is Window04's 10,524/30/30 checks. A future cleanup epoch
must independently verify all three datasets before removal and again afterward.

The closed Window05 delta contains 371 files and 70,632,655 uncompressed bytes.
Every file hash was checked locally before cloud stop and after safe extraction.
One 26,348,244-byte event snapshot exceeded the old individual-file copy limit;
its size and the total were measured, then the individual cap increased from 25
to 32 MiB with the total cap unchanged. The archive SHA256 is
`8c690b8b37f429c99d66042ecd7f163bde5097273a482079b363754a01bfca6d`.
An explicit closure record binds the latest retained negative-class spec, absent
reader/cleanup intents, and absence of the supplemental worker; it does not claim
that no background writes could have occurred. All guests and the host were stopped
before the fixed deadline, with storage and the native timer preserved.

## Window06 closure and fresh data proof

Window06 passed its initial sampled identity/readiness gate with seven consistent
samples spanning 123.537 seconds, followed by fresh three-node HA and exact healthy
etcd membership. Fresh runtime, pinned policy, guest/storage identities and the
original PVC/PV/CSI binding passed. Two new, one-shot read-only readers for the
existing added volumes became Ready. Before cleanup, all 10,524 acknowledged
original records and both 30-record added files verified without changed or missing
records. No writer or observation clock was replayed.

Cleanup preview then returned Blocked with `KeyError: platform_receipt_sha256`.
The continuity validator stores its checked hash map by filename-field key, while a
later platform comparison asked for a digest-field key. The used source, result and
outcome remain immutable. No cleanup apply intent or removal patch occurred, and no
post-removal proof is claimed. A separately versioned v2 corrects the one lookup;
a focused regression reproduces the old failure and reaches the next live-cluster
boundary with v2. A separate test validates the exact Window06 producer receipt and
loads the real guarded context with isolated source bindings and filesystem/clock
adapters. All 26 focused checks pass in separate processes, preserving each frozen
source copy’s import origin. Those initial checks did not cover the complete preview path. The subsequent
full hybrid regressions described below now cover that path without rewriting
the frozen source or any original observation.

All six guests stopped gracefully; the host was verified stopped at
06:44:43.995166 UTC, before the fixed 07:04:18.815616 deadline. All five EBS disks
and the native timer were preserved. The closed delta contains 445 files and
90,205,902 uncompressed bytes, independently verified before host stop and after
safe extraction. Archive SHA256:
`248097a07662ead09717de90c8671e060c5097cfcc70b223c5dfa504837be35e`.
The continuation's 43 resource samples had a maximum internal gap of 30.0302
seconds, minimum pool free space of 41.431 GiB, and no sampled host-floor breach or
OOM delta. This separate series does not fill the original observation's resource
gap. Durations remain ungraded.

## Offline evidence gap and host-only retrieval intervention

The next offline check validates the exact saved continuity receipt and constructs
the complete guarded context. Its real prerequisite audit then refuses four
missing local OCI source files before reaching the current-cluster checks. A
fail-closed regression preserves that stop. Three immutable public blobs were
recovered with their original hashes; a reconstructed request-provenance candidate
did not match its original digest and was rejected. Original bindings remain
unchanged. A dependency inventory also found a missing pre-mutation platform receipt.

A separate host-only retrieval intervention started at 07:17:24 UTC. The initial
process cached the prior network address and ended at its protected startup limit.
A separate continuation then refused its protected work reserve before remote work.
No original files were copied. Fresh read-only checks confirmed all six guests
remained off with unchanged UUIDs/XML, disabled autostart, three unmounted pools and
the unchanged native timer. The host was verified stopped at 07:26:16.594384 UTC,
before the fixed 07:32:24.092004 deadline, retaining all five disks. This intervention
is separate from the LVMS cases and supplies no new data-integrity or qualification
verdict. The previous source, failures and raw receipts remain preserved.

The separately reviewed v2 loads the pinned connection only after the address
update and verifies its address before connecting. After the old window expired,
it copied all five literal originals; each matched its independently recorded
hash. The host was verified stopped at 07:33:17.131776 UTC, before v2's fixed
07:47:28.883319 deadline. All six guests remained off, all three pools unmounted,
and all five disks and the native timer were preserved. Restored dependencies and
copy provenance stay private and separate from the unchanged closed Window06
archive. Live guarded cleanup remains outstanding.

## Offline cleanup preparation after retrieval

The new v3 preserves the existing context, freshness, disk, guest, volume and
one-shot mutation guards. It admits the exact generated, owned LVMVolumeGroup
configuration objects whose UIDs/specs match the saved case; these objects do not
prove physical allocation. Six focused checks reject changed ownership, identity,
namespace, spec, unexpected objects and invalid class defaults. Four full hybrid
regressions exercise real guards, preview serialization, a modeled successful
apply and an atomic resource-version race that retains the immutable apply intent.
They combine recorded Window06 observations with explicitly historical Window03
fields omitted by the collector, and are not live Window06 success evidence.

A separate host adapter validates the closed Window03–06 physical identity chain
and both intervening host-only retrieval events. Its 17 checks cover exact source,
boot, stop, retained volume, filesystem and VM bindings plus tampering and omitted
interventions. It grants no guest, data-content or current-health verdict. A narrow
Window06 runtime binder re-evaluates pinned historical node, guest, CSI, operator,
image and volume observations against that host epoch; seven focused checks pass.
Historical evaluation uses the saved clock and retains its before-cleanup scope.

The Window07 controller composes those facts with the unchanged Window04/05 guest
validators and a fresh current-window proof. Five complete offline regressions
pass for preview, modeled apply, an atomic race, failed guest SSH and malformed
guest output. Full raw guest responses are saved before parsing or validation.
Seven further integration checks reject tampered history and disconnected joins
through the actual Window07 consumer. Current Window07 I/O in these
tests is explicitly synthetic, derived from recorded observations; historical
Window03–06 bytes remain unchanged. No Window07 guest start or live cleanup result
is claimed. The next live attempt must still recheck HA, every volume identity,
all three data sets before and after exact removal, then park the lab.

## Window07 — resource-floor hold and closure

The sealed source was delivered in private PR #4 at `614e0bb`. The same smaller
host started at 08:54:30 UTC with a fixed 09:39:30 deadline. Exact source and five
original metadata hashes verified, and both actual attachment JSON inputs were
found. A resource sample preceded the three planned guest boots; no old guest
started. The readiness worker began sampling the original identities, then saw
API timeouts. It did not produce a qualified two-minute gate or full HA result.

At 09:04:36 UTC, current-pool free space measured 39.135 GiB, below the unchanged
40 GiB floor. Host available memory was 20,921.9 MiB, host-root free space was
102.425 GiB, and sampled OOM delta was zero. Both workers ended with held/Blocked
results. No cleanup preview, apply intent, patch or new data-read proof occurred.
The missing-path class remains. Earlier Window06 remains the latest complete
runtime and all-three-data proof; Window07 is not a qualification pass.

All six guests stopped gracefully. The verified closed copy contains 190 files,
2,514,259 uncompressed bytes; archive SHA256
`29223f86b5c657483533150a1000a19a8359224bb8b5e47b585c867ee22f70c3`,
manifest SHA256 `cff34b7f530bbd4d0add7527305e0df9f08a0675110d29f8b92ea3927f8b0ca2`.
It includes full new captures, the closed-history sidecar, five restored originals
and both actual attachment inputs. A separate after-stop read-only capacity
receipt measured 34.724 GiB free on the same 200 GiB pool. The cloud host was
independently verified stopped at 09:11:30.643272 UTC, retaining all five disks,
smaller host type and native timer, before the fixed deadline. No disk growth,
file deletion or floor relaxation occurred.

A [concrete 200-to-240 GiB retained-pool proposal](lvms-pool-growth-proposal-20261117.md)
is prepared with a read-only, live-checked preview and four passing guard tests.
It requires explicit approval because it adds a recurring storage charge and EBS
capacity cannot be reduced in place. Growth would be a separate intervention,
with geometry-aware successor validation required before another guest start.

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

The implemented cleanup successor still needs a successful fresh live preview,
exact guarded removal, restored three-node Ready state and post-cleanup data proof.
A new bounded attempt must bind the latest closed stop and disk evidence; the
Window04–06 code, windows and results remain immutable. Preserve every original receipt. Do not
monkeypatch it or fabricate an original-format Observed result to unlock cleanup.

Resolve the original resource-sampling-gap decision before claiming overall
completion. No new three-hour clock can replace or fill LVMS-01's missing series.
All guests share one hypervisor. These are exploratory observations, not host-failure
HA, stress-capacity or production-support qualification.

## Subsequent offline preparation

While storage approval remains pending, a separate retained-pool geometry checker
passed twelve offline checks using synthetic future growth facts and the exact
original binding. The frozen blank-disk admission guard is unchanged. A separate
Window07 closure adapter passed seven checks over the actual records, including
all 190 manifested file hashes and the preceding host-history joins. Its outputs
explicitly retain Window07's unqualified runtime/data scope and no-cleanup state.
Neither component is connected to a live controller or represents approval,
growth, a new qualification, or a correction to an original result. The lab
remains stopped; the capacity proposal remains unapplied.
