# Operator transition test matrix

Draft, October 28, 2026. Scope: Virtualization, LVMS, SR-IOV, Local Storage, and GitOps installed on the SNO that will transition to three-node compact HA. Evidence and source revisions are in [the operator audit](https://redhat.atlassian.net/browse/OCPEDGE-3183). All cases below are **not run**.

## Run contract

Use one provision-and-transition harness with per-operator setup, probes, assertions, and diagnostics. The first run must preserve the configured operator behavior and observe natural reconciliation. Operator restarts, drain-policy changes, and enabling GitOps HA belong to separate cases after baseline results are captured.

Record these inputs before implementation is bound to a release:

| Input | Required value |
| --- | --- |
| Platform | Exact OpenShift payload digest, feature gates, supported transition entrypoint and preconditions |
| Operators | Catalog image digest, package/channel, installed CSV, operand image digests, matching source revisions |
| Topology fixture | Initial node and two added control-plane nodes; roles, labels, taints, schedulability and readiness timeline |
| Workload configuration | Exact CRs, VM image, Git revision, storage modes/selectors, NIC model/firmware and policies |
| Time limits | Per-operator convergence deadline and allowed workload interruption; not yet agreed |
| Intervention policy | Whether automatic recovery is required; any permitted restart/manual recovery and its reporting |
| Environment | Virtualization capacity, separate LVMS/LSO test disks, SR-IOV PF/VF resources and traffic peer |

Do not treat a missing deadline as an infinite wait or choose one silently. Exploratory runs may collect durations without a pass/fail claim for the recovery-time criterion. Data mismatch, unintended device consumption, and incorrect node placement are failures regardless of recovery speed.

## Common phases and evidence

1. **SNO baseline:** install operators and representative workloads; wait for healthy configured state. Capture CR spec/status, pod placement, replicas, PDBs, PV/PVC identifiers, storage/device assignments and application revision. Start timestamped workload probes before changing topology.
2. **Node addition:** record both new-node joins independently, including creation, labels, taints, readiness, daemon rollout and operator responses. Keep probes running. Capture behavior before the topology status changes; node-driven controllers may already adapt.
3. **Transition:** validate the chosen release's platform preconditions, invoke its supported transition path, and timestamp the invocation and Infrastructure status changes. Preserve operator logs, events and probe output through API interruptions. No direct API patch is assumed interchangeable with the supported entrypoint.
4. **HA convergence:** verify the intended node shape and platform transition completion, then evaluate each operator and workload independently. Exercise new work as well as pre-existing work. Collect data before cleanup or recovery.
5. **Separate follow-ups:** run explicit configuration changes or controlled restarts only after recording baseline results. Tag each intervention and elapsed recovery time. Do not convert an assisted recovery into an unassisted pass.

Use an off-cluster collector where practical, with buffered in-workload records for guest and storage probes. Capture probe cadence, timeouts, sample gaps, largest outage and cumulative failed duration. A missing probe result is unknown availability, not success. A healthy ClusterOperator or CSV is insufficient evidence of workload continuity.

## Virtualization cases

| Case | Setup and action | Required observations and proposed acceptance |
| --- | --- | --- |
| VIRT-01 | Persistent VM on initial node; guest heartbeat and sequence/checksum workload throughout all phases | VM identity, guest uptime/reboots, heartbeat gaps and data integrity. HCO/KubeVirt and operands converge within agreed limits; report any VM restart explicitly. |
| VIRT-02 | Observe role-label counts and HCO desired state at each new-node join and topology switch | Record changes to HCO HA status, KubeVirt placement/replicas, actual pods and PDBs. Detect unschedulable replicas and premature placement changes; compare with the target-version contract. |
| VIRT-03 | Dedicated placement variant with supported compact-node roles; separate label-only and Ready-only changes | Verify intended behavior for schedulable nodes and worker-label assumptions. Treat a configuration outside product support as an exploratory result. Restore fixture before another case. |

Requires virtualization-capable nodes, enough allocatable CPU/memory, and a persistent disk for the guest. A local-volume VM proves persistence/continuity, not migration. Live migration is an extension requiring an independently qualified storage/network fixture.

## LVMS cases

| Case | Setup and action | Required observations and proposed acceptance |
| --- | --- | --- |
| LVMS-01 | Existing bound PVC with synchronous sequence writes and independent checksum verification across transition | Original PV/PVC UIDs and volume identity retained; previously acknowledged data intact; correct node affinity and mount behavior. Record I/O errors and latency gaps. |
| LVMS-02 | Allocate explicit empty disks to LVMS on eligible added nodes; create new PVC consumers constrained to each node after convergence | VG-manager and CSI readiness, per-node VG status/capacity, successful binding and read/write on each eligible node. Use scheduler constraints compatible with WaitForFirstConsumer, not a preassigned pod nodeName. |
| LVMS-03 | Excluded-node or unavailable-device fixture, separate from healthy baseline | Only selected devices/nodes consumed. No false claim of usable capacity on excluded/unusable devices; clear target-version status. Existing volume/data remains intact. |

Capture LVMCluster, LVMVolumeGroup, LVMVolumeGroupNodeStatus, CSI resources, PVC/PV data, node labels/taints and daemon logs. Keep allocations disjoint from LSO. Do not delete/recreate an existing volume to obtain a passing result.

## SR-IOV cases

| Case | Setup and action | Required observations and proposed acceptance |
| --- | --- | --- |
| SRIOV-01 | Existing VF pod exchanging sequenced traffic with a reachable peer; preserve initial disableDrain setting through transition | Loss/latency/outage intervals, pod restarts, node drains/reboots, daemon and policy status. Existing network attachment continues or recovers within agreed limits. |
| SRIOV-02 | Matching hardware and placement/policy selectors on added nodes; schedule new VF workloads after convergence | SriovNetworkNodeState inventory and sync status, expected VF resources and allocatable counts, successful attachment and traffic on each eligible new node. Excluded nodes remain excluded. |
| SRIOV-03 | After baseline, explicitly apply the agreed HA-era drain policy and a supported isolated configuration change | Verify configuration is observed and actual drain/reboot behavior matches the chosen policy. Measure workload effects separately; baseline must not depend on this intervention. |

Requires compatible PFs/VFs, firmware/drivers, a traffic peer and explicit device/policy allocation. A fixture without hardware is blocked for these cases, not passed or silently skipped.

## Local Storage cases

| Case | Setup and action | Required observations and proposed acceptance |
| --- | --- | --- |
| LSO-01 | Existing LocalVolume-backed PV/PVC with durable sequence/checksum workload | Bound PV/PVC identity, contents, path and hostname affinity preserved; no unintended replacement or migration of the local volume. |
| LSO-02 | Separate LocalVolumeSet/discovery fixture with matching disks on added nodes | Discovery results and new PVs reflect eligible devices/nodes; bind and use each new PV; no LVMS-owned or excluded disk consumed. Also test explicit-path LocalVolume behavior separately. |
| LSO-03 | Observe transition without operator restart; after baseline capture, perform a controlled operator restart | Record leader Lease, acquisition delay, logs and provisioning recovery before/after restart. Establish whether retained SNO election timing has an observable effect; do not presume restart is required. |

Capture LocalVolume, LocalVolumeSet, discovery results, PV/PVC identity and affinity, diskmaker/provisioner placement, events and leader Lease. Disk selection must be explicit enough to prevent overlap with LVMS.

## GitOps cases

| Case | Setup and action | Required observations and proposed acceptance |
| --- | --- | --- |
| GITOPS-01 | Healthy SNO-compatible ArgoCD configuration; pinned Git revision and a managed application; leave ha.enabled unchanged | CR configuration remains intentional, source access works, controller recovers and application returns to expected Sync/Health state. Record actual workload availability separately. |
| GITOPS-02 | After transition, introduce a controlled drift in a test-owned resource, then reconcile the pinned desired state | Detect drift, restore expected spec and verify workload health within the agreed deadline. Avoid operator installation or transition resources as the drift target. |
| GITOPS-03 | Separate post-transition case explicitly enabling HA once three suitable hosts are schedulable | Redis HA replicas satisfy hostname anti-affinity, services are ready and application synchronization still works. Configuration change and any downtime are reported separately from baseline transition. |

Keep GitOps responsible only for its test application in the initial batch, so it cannot revert the harness's cluster or operator changes. Record ArgoCD and Application specs/status, source revision, controller/Redis logs and pod placement.

## CI integration and failure handling

Proposed first batch: Virtualization, LVMS and GitOps, subject to capacity. LSO can join only after disk isolation is verified; otherwise give it a separate storage fixture. SR-IOV uses a hardware-qualified lane. Every lane should reuse the same transition entrypoint and evidence format.

Expose setup, start-probes, checkpoint, assert-after and collect-diagnostics hooks for each operator. Produce a JUnit result per case plus a run manifest and timestamped artifacts. Distinguish Passed, Failed, Blocked and Not run. A platform transition failure blocks post-transition assertions; preserve any operator/workload failures already observed instead of overwriting them.

For a batch failure, collect evidence first, then reproduce with the same operator/bundle/configuration on an isolated fresh fixture. Save both results. Do not assume the first unhealthy operator caused the platform failure.

## Next implementation decisions

The useful next deliverable is a runnable baseline harness for the selected release, reusing the available topology-transition CI steps. Release-specific qualification, hardware readiness and recovery limits remain open. Cloud authentication was verified November 4; lab installation and live testing remain pending. The follow-up tasks OCPEDGE-3185 through OCPEDGE-3189 are assigned to Geri Peterson. This draft does not establish a release commitment.

Deliverable for [OCPEDGE-3184](https://redhat.atlassian.net/browse/OCPEDGE-3184), published November 4, 2026. All 15 cases remain not run.
