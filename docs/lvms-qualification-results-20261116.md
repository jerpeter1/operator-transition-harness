# LVMS exploratory qualification — November 16, 2026

Status at **2026-11-17 00:38 UTC**: the three-node HA platform has qualified;
LVMS-01's original three-hour observation remains active. LVMS-02 and LVMS-03
have not run. This is a progress record, not a completed qualification.

The user chose **measure durations without a timing verdict**. Convergence,
request interruption and recovery durations receive no timing pass or failure.
Data corruption, changed volume identity, incorrect placement and unintended disk
use remain failures. All guests share one small hypervisor; this does not qualify
host-failure resilience, production capacity or product support.

## Actual observations

| Component | Evidence established so far |
| --- | --- |
| Pinned software | Approved pinned nightly payload, LVMS 5.0.0 CSV/operator provenance, actual workload images and current runtime qualified. The approved image-policy exception covers only 197 exact payload digests on the three isolated guests. |
| Pre-mutation baseline | First 600 scheduled operations acknowledged; independent kernel-read-only archive and original Linux process/source/evidence-file binding qualified before the first transition action. |
| Enrollment and disks | Added nodes enrolled separately with narrowly reviewed CSRs. Each blank 10-GiB data disk qualified before admission; OS and retained disks remained outside LVMS selection. |
| Native HA | One native topology confirmation at 23:43 UTC; full three-node HA platform qualification captured at 00:04:56 UTC and completed at 00:05:06 UTC. Three Ready nodes and exactly three healthy etcd voters. |
| Original observation | Started 22:21:08.793014 UTC; natural finish due 01:21:08.793014 UTC. At 00:31:36 UTC: 7,828 recorded requests, 7,552 acknowledged, 276 failed, zero missed slots. The clock has not been restarted or replaced. |
| Independent interim data check | Fixed prefix through sequence 7,851: all 7,575 acknowledged records archived through the actual non-root, kernel-read-only reader; zero missing or altered records. This is an interim prefix check, not the required full final archive. |
| Resource coverage | **Partial.** The continuous sampler started 5,409.372585 seconds after the original observation. Earlier phase capacity checks cannot fill that gap. User acceptance of this limitation remains pending. |

The contiguous failed-request group covers slots 5,844 through 6,119. The first
failed request began at 23:58:32.793318 UTC, and the last finished at
00:03:07.801386 UTC. The adjacent successful acknowledgements finished at
23:58:31.850535 and 00:03:08.861025 UTC, a gap of **277.010490 seconds**. These
requests reported transport timeouts or connection refusal. The interval overlaps
the original node's native HA reboot; correlation alone does not establish the
sole cause or exact service outage duration. No agent restart, repair, drain,
uncordon or topology-status patch was used to recover it.

During the sampled interruption interval, host available memory remained above
9,879 MiB, root free space above 103 GiB and pool free space above 77 GiB. No
sampled host resource floor breach or host kernel OOM kill was observed. These
facts describe actual samples and do not establish continuous resource coverage
for the missing first ninety minutes.

## Remaining completion gates

1. Preserve the original natural 10,800-second finish, all scheduled slots and
   the single full independent final read-only archive. Re-evaluate acknowledged
   bytes, current HA, original volume identity, runtime images, all three actual
   guest/host disk maps and immutable resource evidence.
2. Only after that audit is frozen, run the separately named thirty-second
   provisioning probe on each added node, including actual Running/Ready writer
   evidence, durable acknowledgements, independent read-only data and unique
   PVC/PV/CSI identity with correct placement.
3. Only after both provisioning probes qualify, exercise one missing mandatory
   device path on a non-default class in the existing singleton, prove the
   expected failure without disk consumption or false usable capacity, then
   remove only that exact owned class and confirm the original spec is restored.
4. Preserve source/raw evidence and interventions separately, finish reporting,
   cleanly stop all guests and verify the cloud host stopped within the unchanged
   window. The original auto-stop timer remains unchanged.

A separate immutable follow-on source bundle contains the final audit and case
controllers; the running observer's original source remains untouched. **60
focused offline checks pass**, including binding a guest's current boot identity
to current Node status across natural HA reboots. Passing source checks do not
complete a live case.

Source is delivered in [private draft PR #4](https://github.com/jerpeter1/operator-transition-harness/pull/4).
The [dashboard](https://operator-lab-progress.red-hat-ente-1378.chatgpt.site)
shows LVMS independently and retains the completed GitOps evidence. New live
results have not been posted to Jira; the earlier authorized readiness update
remains separate. No merge has been requested.
