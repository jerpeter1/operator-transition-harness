# LVMS exploratory qualification execution plan

Current setup is blocked by an unsigned nightly image. See the
[exact-digest policy proposal](lvms-nightly-policy-blocker-20261116.md). No
exception is authorized/applied; no LVMS operator or live case has run.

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

Prepare one new encrypted 200-GiB gp3 pool in an unused attachment slot. No
existing volume is resized, overwritten or deleted. Reserve at least 40 GiB
pool/root free during the run, with fresh per-phase checks, and 4 GiB observed
host available memory. Preserve old guest disks and NVRAM; mount the immediately
preceding pool read-only for identity verification. Fresh OS roots are separate
120-GiB virtual disks; each LVMS data disk is a separate 10-GiB virtual disk with
unique serial/backing identity. Thin provisioning is not extra physical capacity.
Use one 1-GiB PVC and a small restricted workload initially. Reassess measured
capacity before additions or separate-case fixtures.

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
   the explicit node/device-selected LVMCluster and qualify CSI/VG status. Verify
   storage class, WFFC-compatible scheduling, bound PVC identity and restricted
   image/UID/mount permissions with a separate setup probe. Capture immutable
   baseline identities. A setup-only park/resume before the main observation is
   permitted and must retain the same installed SNO/PVC, requalifying fresh
   health after resume; it cannot interrupt or reset an active case.
3. **LVMS-01:** declare one 10,800 s writer observation before launch. Capture
   acknowledgements durably to independent host storage using the replay-aware
   witness ingester. Require at least 600 durable baseline records plus an
   independent read/checksum verification before first addition-specific
   mutation. Fsync that marker before creating/staging the first added resource.
   Monitor resource floors and storage/probe state throughout. Every added node
   must enroll with fresh identity/CSR proof, and exact 1→2→3 etcd voters/healthy
   endpoints must be checked independently. No broad CSR approvals, operator
   repair, forced drain/uncordon or topology status patch. Invoke only the
   payload-matched supported topology command after its live preview passes.
   Record actual convergence duration without a timing verdict. Verify PV/PVC/
   CSI identity, hostname affinity, mount placement and all acknowledged bytes.
   Let the original observation finish naturally; a stopped/restarted workload
   or lost witness coverage remains visible and cannot be relabeled continuous.
4. **LVMS-02:** after baseline convergence evidence is fixed, create separately
   named PVCs and constrained consumers on each eligible added node. Keep WFFC
   scheduling; never set pod `nodeName`. Verify real read/write, per-node device
   and VG/CSI capacity, unique PV/CSI handles and correct affinity. Preserve the
   original LVMS-01 volume/data. Use bounded read-only polling; a timeout is an
   operational stop/insufficient evidence, never a timing failure or pass.
   Complete and freeze LVMS-01's original natural observation before introducing
   separately scoped provisioning or negative fixtures. A clean park/resume of
   the same HA cluster in a separate post-transition window is permitted for
   LVMS-02/03, after fresh platform/database and original-volume data checks.
   This cannot fill any gap or reset a clock in LVMS-01.
5. **LVMS-03:** prepare an explicitly separate excluded-node or unavailable-device
   fixture after healthy baseline. Pin selectors and exact expected target-version
   status before mutation. Verify no excluded/protected disk is consumed and no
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

The durable writer/verifier, replay-aware fsynced witness ingester, volume identity
component checker, pinned restricted fixture renderer, release candidate and
isolated initial-SNO setup generator are implemented locally. They still require
runtime qualification. The full transition controller, per-node provisioning and
negative-fixture assertions remain to integrate before live case launch.

The setup generator copies only reviewed storage/initial-SNO helpers. It does not
copy a GitOps installer, HTTP acceptance, completed authorization, approver or
topology confirmer. No LVMS case has run yet, and the twelve non-GitOps matrix
cases remain unrun. Completion must be audited against every phase above.

The LVMS setup image deliberately contains no custom public-SSH-key MachineConfig.
Once the API is qualified, the temporary public-key reader can bind only the
existing ed25519 `.pub` file to the authenticated Node UID/system UUID/boot ID.
Its single-file hostPath is read-only, it has no API token, and it changes no SCC,
RBAC, Node configuration or prior trust file. It requires the existing
administrative SCC's SELinux context; the normal data Pods remain restricted-v2.
Before guest commands, strict SSH must independently match the guest UUID/boot ID.
No keyscan trust-on-first-use, private-key export or post-install observer
MachineConfig/reboot is needed.
