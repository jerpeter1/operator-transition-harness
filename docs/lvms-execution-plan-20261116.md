# LVMS exploratory qualification execution plan

> Progress update: see [the dated live results](lvms-qualification-results-20261116.md). The implementation checkpoints below retain their original preparation dates; the original three-hour LVMS-01 observation and audit are now Observed, one added-node probe qualified, and the lab is parked before a separate HA continuation.

The first unsigned-image-blocked setup is preserved. The user approved only the
197 pinned-digest exceptions on the three isolated LVMS guests. The clean
successor's Agent manifest and actual final-master boot policy are verified. Its
[declared pre-finalboot inspection gate](lvms-nightly-policy-blocker-20261116.md)
was restored to normal before final OS startup. Runtime policy-engine and
platform qualification remain required. No LVMS
operator/application case has run; all three live cases are **Not run**.

The active user goal is to bring LVMS to the same exploratory qualification and
testing completeness as GitOps. This requires actual LVMS-01 continuity across
a fresh SNO-to-three-node transition, separately scoped LVMS-02 new-node
provisioning and LVMS-03 exclusion/unavailable-device observations, preserved raw
evidence, an integrity audit, reporting and clean parking. Source tests and
fixture preparation do not complete any live case.

The user chose **measure durations without a timing verdict** on November 16.
There is no convergence/recovery/outage timing acceptance threshold. Data
corruption, changed volume identity, incorrect placement and unintended disk
consumption fail regardless of elapsed time. Operational cutoffs below stop work
within the lab's original timer; they do not become timing-SLA criteria.

## Release and resource binding

`fixtures/lvms-data/release-candidate.json` binds the existing exploratory 5.1
nightly payload to the immutable Red Hat v5.0 catalog, stable-5.0 channel,
LVMS 5.0.0 CSV/bundle/operator and upstream source revision
`4db2e53f9857b96a3d0289eff0da60d978b6abd9`. The bundle label declares v5.0-v5.1;
this does not establish runtime or production qualification. The actual running
CSV and image IDs still require capture. Install into the bundle's suggested
`openshift-lvm-storage` namespace with manual InstallPlan approval after checking
the exact bundle/image graph; do not approve unrelated upgrades.

The exact operator source expects PV affinity key `topology.topolvm.io/node`,
whose value identifies the Kubernetes node. The checker binds that LVMS-specific
key and CSI driver `topolvm.io`; a generic hostname-only fixture cannot qualify
this component. Source references: [PV handler at the bound operator commit](https://github.com/openshift/lvm-operator/blob/4db2e53f9857b96a3d0289eff0da60d978b6abd9/internal/controllers/persistent-volume/controller.go#L64-L75)
and [topology key at its pinned TopoLVM commit](https://github.com/openshift/topolvm/blob/4afd98d12a23feb18b53bc45935f0ec62c197872/constants.go#L10-L40).

Keep r7i.2xlarge, existing node UUID/MAC/CPU/RAM/address bindings and four-hour
OnBoot timer. The host-only inspection verified all six guests off and about
104.9 GiB root free. Guest XML points to the preserved completed GitOps pool.
Both inspection windows ended with AWS stopped. A quoting failure in the first
local SSH invocation was corrected against the same host/pinned key, before any
remote command; this is preparation history, not a baseline test intervention.

The failed fresh-SNO setup used a new encrypted 200-GiB gp3 pool in an unused
attachment slot. Preserve that pool with the failed setup evidence; do not
resize, overwrite, or silently reuse it as successor storage. For a clean
successor, recheck available host and pool capacity before deciding whether
additional capacity is needed; do not automatically allocate another 200-GiB
volume. Reserve at least 40 GiB pool/root free during any run, with fresh
per-phase checks, and 4 GiB observed host available memory. Preserve old guest
disks and NVRAM; mount the immediately preceding pool read-only for identity
verification. Fresh OS roots are separate 120-GiB virtual disks; each LVMS data
disk is a separate 10-GiB virtual disk with unique serial/backing identity. Thin
provisioning is not extra physical capacity. Use one 1-GiB PVC and a small
restricted workload initially. Reassess measured capacity before additions or
separate-case fixtures.

## Execution phases

1. **Fresh setup:** generate an isolated `lvms-full-20261116` setup bundle and
   verify its hashes. Bind fresh cloud state, previous plan/XML and old owned
   storage. Prepare only the SNO. No added-node new disk, NVRAM, media or boot
   before the observed baseline. Build the pinned installer image, boot and
   qualify one Ready node/one healthy etcd voter. The build worker has a 3,600 s
   operational cap. Stop preparing at 210 minutes of host uptime and aim for AWS
   stopped by 225 minutes, leaving the native four-hour backstop unchanged.
2. **LVMS setup:** attach only a new, explicitly owned blank SNO data disk. Verify
   real guest by-id resolution, whole-device signature/holder/mount inventory,
   and separation from OS/retained/LSO devices. Install the pinned operator, apply
   the explicit node/device-selected LVMCluster and qualify CSI/VG status. Its
   immutable selector must include the run-bound data-admission label from the
   start. Label only the initial node after its blank disk qualifies; keep future
   nodes unlabeled until their own fresh guest/host inventory qualifies. Verify
   storage class, WFFC-compatible scheduling, bound PVC identity and restricted
   image/UID/mount permissions with a separate setup probe. Capture immutable
   baseline identities. A setup-only park/resume before the main observation is
   permitted and must retain the same installed SNO/PVC, requalifying fresh
   health after resume; it cannot interrupt or reset an active case.
3. **LVMS-01:** start one external observer on a fixed 10,800 s clock against
   the restart-tolerant PVC-backed HTTP service. The service creates one
   immutable deterministic file per sequence and acknowledges only after file
   and directory fsync. Natural pod/node restarts can interrupt requests or
   service availability, but never reset the observer clock; retain every
   scheduled slot and failed request. Before the first topology mutation,
   require all of the first 600 scheduled slots to be healthy acknowledged
   baseline records, independently archive those records through the read-only
   reader, and require `lab/check_lvms_io_observation.py --baseline-slots 600`
   to return `Observed`. Run `lab/lvms_observer_binding.py` on the actual Linux
   host to bind that raw baseline to the original PID/start ticks, host boot,
   command, observer/dependency bytes and writable evidence inode. Preserve its
   exclusive receipt, then use `--revalidate` immediately before the earliest
   mutation. This prerequisite does not replace fresh platform/etcd/device/
   volume/capacity, timer and untouched-added-path checks. The complete mutation
   ordering and Linux-host qualification still require live proof.
   Monitor resource floors and
   storage/probe state throughout. Each newly booted node remains outside the
   original class selector until fresh blank disk/guest/backing identity checks
   pass (`check_lvms_devices.py --stage addition`). Preview the exact Node UID/
   resourceVersion-bound label patch with `lvms_node_admission.py`, then record
   its actual application as a declared transition step. Do not alter the class's
   immutable selector or accept post-consumption evidence as prior blankness.
   Every added node must enroll with fresh
   identity/CSR proof, and exact 1→2→3 etcd voters/healthy
   endpoints must be checked independently. No broad CSR approvals, operator
   repair, forced drain/uncordon or topology status patch. Invoke only the
   payload-matched supported topology command after its live preview passes.
   Measure actual convergence and recovery durations without timing verdicts.
   Corruption, changed volume identity, incorrect placement or unintended disk
   consumption fail regardless of duration. Verify PV/PVC/CSI identity,
   hostname affinity, mount placement and all acknowledged bytes. Let the
   original observer finish naturally; interruptions and lost samples remain
   visible and cannot be relabeled continuous or restart the clock.
4. **LVMS-02:** after baseline convergence evidence is fixed, create separately
   named PVCs and constrained consumers on each eligible added node using
   `render_lvms_new_node_probe.py`. Its output omits the original LVMCluster,
   class selector and primary claim. Keep WFFC
   scheduling; never set pod `nodeName`. Verify real read/write, per-node device
   and VG/CSI capacity, unique PV/CSI handles and correct affinity. Preserve the
   original LVMS-01 volume/data. Use bounded read-only polling; a timeout is an
   operational stop/insufficient evidence, never a timing failure or pass.
   Complete and freeze LVMS-01's original natural observation before introducing
   separately scoped provisioning or negative fixtures. A clean park/resume of
   the same HA cluster in a separate post-transition window is permitted for
   LVMS-02/03, after fresh platform/database and original-volume data checks.
   This cannot fill any gap or reset a clock in LVMS-01.
5. **LVMS-03:** after LVMS-02 is frozen, use the separately named missing-path
   DeviceClass preview described in [the pinned negative-fixture plan](lvms-negative-fixture-20261116.md).
   The pinned operator supports one LVMCluster; never create a second instance.
   Preserve the original class/selector/PVC. Independently prove the fixed path
   absent before mutation, pin the target node and expected Failed VG/aggregate
   status, and record the exact guarded update result. Verify no excluded/protected disk is consumed and no
   false usable capacity appears, while original volume contents/identity persist.
   Do not force-wipe disks, delete/recreate the baseline PVC, or conflate this
   deliberate adverse configuration with the natural baseline.
6. **Close and audit:** preserve failed receipts, probe gaps/errors, command exits,
   intervals, identities, source/input hashes and all interventions. Re-evaluate
   from raw inputs. Produce separate case results, limits and completion mapping.
   Cleanly shut down guests, verify all retained/fresh guests off and AWS stopped.
   Deliver source/report via private draft PR4, restricted Jira results and an
   accurate dashboard update. Merge only when requested.

## Current implementation boundaries

The finite writer and `lab/check_lvms_data_window.py` remain available for
separately scoped short post-case provisioning probes. LVMS-01 uses the external
fixed-clock observer and restart-tolerant PVC HTTP service rendered by
`lab/render_lvms_primary.py`; its read-only PVC archive and
`lab/check_lvms_io_observation.py` verifier are separate from that finite writer
path. The LVMS-01 checker returns an observation component result, not a case
verdict, and does not grade timing. These components, the volume identity checker, pinned
restricted fixture renderer, release candidate and isolated initial-SNO setup
generator still require runtime qualification. The full transition controller,
per-node provisioning and negative-fixture assertions remain to integrate
before live case launch.

The setup generator copies only reviewed storage/initial-SNO helpers. It does not
copy a GitOps installer, HTTP acceptance, completed authorization, approver or
topology confirmer. No LVMS case has run yet, and the twelve non-GitOps matrix
cases remain unrun. Completion must be audited against every phase above.

The failed setup's SSH trust used the current run-specific console path. After
binding the retained libvirt UUID, the trusted hypervisor display supplied the
guest host-key fingerprint; an independent public-key scan had to match that
exact fingerprint before `lab/lvms_public_hostkey.py` wrote a new trust line.
Strict SSH then independently matched the guest UUID and boot ID. Existing trust
files and private keys were preserved. The API-bound read-only public-key reader
is an unused alternative; it was not deployed. No custom public-SSH-key
MachineConfig, trust-on-first-use, private-key export, or post-install
observer-driven reboot was used. Normal data Pods remain restricted-v2.


The setup is now parked with full OS/data/NVRAM hashes and a verified 30/30
setup write/read check. All three live cases remain Not run.
`lvms_primary_observation.py` prepares a single 10,800-second external clock,
a separately captured read-only baseline archive and live process binding, and
final natural-window evaluation. `lvms_boot_added.py` prepares serial, marker-bound
creation of each retained join guest with distinct OS/data disks, old NVRAM
preserved and no automatic CSR approval or LVMS admission. The inventory composer
can protect an already admitted running prefix without pretending those guests
are stopped. These new orchestration paths have focused offline checks; they
have not been exercised in the lab. Fresh resume, joined-node identity/admission,
topology, final data audit and reporting remain required.


The offline controller review now includes a distinct receipt for each fresh SNO
check, a one-shot resume with full stopped-disk verification and narrowly scoped
connectivity restored before boot, and marker-bound join media using the actual
successful initial-build ISO. MCS policy verification checks both the actual
served Ignition and the current rendered master configuration. The MCS request
uses the explicit Ignition format header documented by the
[upstream MCO project](https://github.com/openshift/machine-config-operator/blob/main/docs/HACKING.md);
that general documentation is not evidence about the pinned payload's runtime.

Added-node admission rechecks host backing and both domain views immediately
before its guarded label patch. Topology confirmation requires each reported
LVMS device to match its admitted guest path, then reads back the requested
infrastructure state after the native command. Full convergence and the natural
observation window remain separate requirements. No new controller is yet live
qualified, and all three LVMS cases remain Not run.
