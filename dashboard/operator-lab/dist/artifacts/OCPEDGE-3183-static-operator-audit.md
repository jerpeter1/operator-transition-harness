# Operator topology transition audit

October 28, 2026. Initial static audit of the five agreed operators. The main test requirement is to observe **node addition separately from the Infrastructure topology switch**: these operators do not all derive behavior from the same signal.

The inspected default-branch revisions are pinned below. They are development snapshots, not verified contents of a selected OpenShift payload or operator bundle. No live transition, compilation, or unit tests were run. No defect is classified as reproduced. This audit covers operator orchestration paths; it is not a complete audit of KubeVirt, CSI, NIC drivers, Redis, or other operands.

## Source revisions

| Operator | Repository | Commit |
| --- | --- | --- |
| Virtualization | kubevirt/hyperconverged-cluster-operator | `54c05719dc6375c8e0099323aaf90e91428ce8d8` |
| LVMS | openshift/lvm-operator | `4bb08cf667fecdeee786a4ae9c2d511520a1c5c6` |
| SR-IOV | openshift/sriov-network-operator | `0bddefab59a87480c6775ef81f9132d99558582a` |
| Local Storage | openshift/local-storage-operator | `178d8cddaa1168dd84d8057e0245f74a2aff592b` |
| GitOps | redhat-developer/gitops-operator | `f8d28471cde9c7ffcdca5682d55cdb341153eb60` |

The agreed catalog package mapping is recorded in [OCPEDGE-3182](https://redhat.atlassian.net/browse/OCPEDGE-3182). The supplied inventory does not establish installation usage or transition risk. Source inspection used text searches and call-path reads.

## Virtualization

**Confirmed:** the HCO node controller watches node creation, deletion, and label changes. It recomputes node information and sends an event to HCO when that information changes. Control-plane HA is calculated from node-role counts; infrastructure HA is calculated from at least two worker-labeled nodes. The counting function does not check Ready conditions or schedulability. KubeVirt desired configuration consumes these values.

Evidence: [node controller](https://github.com/kubevirt/hyperconverged-cluster-operator/blob/54c05719dc6375c8e0099323aaf90e91428ce8d8/controllers/nodes/nodes_controller.go#L145), [event predicates](https://github.com/kubevirt/hyperconverged-cluster-operator/blob/54c05719dc6375c8e0099323aaf90e91428ce8d8/controllers/nodes/predicates.go#L17), [node counting](https://github.com/kubevirt/hyperconverged-cluster-operator/blob/54c05719dc6375c8e0099323aaf90e91428ce8d8/pkg/internal/nodeinfo/nodeinfo.go#L35), [KubeVirt desired state](https://github.com/kubevirt/hyperconverged-cluster-operator/blob/54c05719dc6375c8e0099323aaf90e91428ce8d8/controllers/handlers/kubevirt.go#L298).

**Implication:** the historical startup-only topology concern cannot be carried forward as a current HCO defect. This revision has a dynamic path, but its node-role assumptions need testing on compact clusters. HA-related desired state can change during node addition, before Infrastructure reports HA. Whether that causes a failure is untested.

Test VM guest heartbeat and persistent data, HCO/KubeVirt reconciliation, actual operand replicas and PDBs at each phase. Compare schedulable compact nodes with and without worker labels where the target configuration permits it. Check label changes and Ready-only changes separately. Do not infer live-migration readiness from node count; migration needs a separate compatible storage/network fixture.

## LVMS

**Confirmed:** the LVMCluster controller owns DaemonSets and Deployments and watches per-node volume-group status. Its node-selection helper combines device-class selectors and checks tolerations. VG-manager desired pods carry affinity and tolerations. Generated StorageClasses default to WaitForFirstConsumer, with an explicit configuration override available in this revision.

Evidence: [controller watches](https://github.com/openshift/lvm-operator/blob/4bb08cf667fecdeee786a4ae9c2d511520a1c5c6/internal/controllers/lvmcluster/controller_watches.go#L70), [node selection](https://github.com/openshift/lvm-operator/blob/4bb08cf667fecdeee786a4ae9c2d511520a1c5c6/internal/controllers/lvmcluster/selector/selector.go#L15), [VG-manager placement](https://github.com/openshift/lvm-operator/blob/4bb08cf667fecdeee786a4ae9c2d511520a1c5c6/internal/controllers/lvmcluster/resource/vgmanager.go#L113), [StorageClass construction](https://github.com/openshift/lvm-operator/blob/4bb08cf667fecdeee786a4ae9c2d511520a1c5c6/internal/controllers/lvmcluster/resource/topolvm_storageclass.go#L129).

**Implication:** prioritize new-node eligibility, provisioning, and existing data over an assumed topology-triggered replica change. The absence of a direct Node watch in the LVMCluster controller is not evidence that new nodes are unsupported: DaemonSet scheduling and per-node status provide other reconciliation paths.

Use explicitly allocated test disks. Confirm original PVC/PV identity, data checksums, and node placement survive; then provision a new volume on each eligible added node. Include excluded-node and missing-device cases with expected status defined for the chosen version. Local storage is not made replicated by the cluster transition.

## SR-IOV Network Operator

**Confirmed:** the node-policy controller watches node creation/deletion and label changes. The daemon has a separate SriovOperatorConfig reconciler that copies `spec.disableDrain` into runtime state. This is a configuration input, not an automatic SNO-to-HA decision in the inspected path.

Evidence: [node event handling](https://github.com/openshift/sriov-network-operator/blob/0bddefab59a87480c6775ef81f9132d99558582a/controllers/sriovnetworknodepolicy_controller.go#L175), [drain configuration reconciliation](https://github.com/openshift/sriov-network-operator/blob/0bddefab59a87480c6775ef81f9132d99558582a/pkg/daemon/config.go#L30), [configuration API](https://github.com/openshift/sriov-network-operator/blob/0bddefab59a87480c6775ef81f9132d99558582a/api/v1/sriovoperatorconfig_types.go#L56).

**Implication:** preserve and record the initial drain policy during the baseline transition. A later drain-policy change is a separate test action with its own disruption measurement. New-node discovery requires both daemon placement eligibility and matching policy/device hardware.

Measure traffic from an existing VF workload throughout the transition. Verify per-node discovery, policy synchronization, allocatable resources, and a newly scheduled VF workload on each eligible added node. Use a separate hardware-capable CI lane unless the shared fixture demonstrably meets these requirements.

## Local Storage Operator

**Confirmed:** when leader election is enabled, startup reads control-plane topology and selects SNO leader-election settings for SingleReplica. Those settings are passed into manager construction. The bundled deployment enables leader election. Separately, LocalVolumeSet reconciliation reloads node configuration and checks node selectors; PV construction assigns hostname-based node affinity.

Evidence: [topology-dependent election defaults](https://github.com/openshift/local-storage-operator/blob/178d8cddaa1168dd84d8057e0245f74a2aff592b/pkg/utils/leaderelection.go#L14), [startup read](https://github.com/openshift/local-storage-operator/blob/178d8cddaa1168dd84d8057e0245f74a2aff592b/cmd/local-storage-operator/main.go#L109), [manager options](https://github.com/openshift/local-storage-operator/blob/178d8cddaa1168dd84d8057e0245f74a2aff592b/cmd/local-storage-operator/main.go#L162), [bundle flag](https://github.com/openshift/local-storage-operator/blob/178d8cddaa1168dd84d8057e0245f74a2aff592b/config/manifests/stable/local-storage-operator.clusterserviceversion.yaml#L483), [node selection](https://github.com/openshift/local-storage-operator/blob/178d8cddaa1168dd84d8057e0245f74a2aff592b/pkg/diskmaker/controllers/lvset/reconcile.go#L169), [PV affinity](https://github.com/openshift/local-storage-operator/blob/178d8cddaa1168dd84d8057e0245f74a2aff592b/pkg/common/provisioner_utils.go#L81).

**Implication:** this is a concrete startup-time topology dependency, but retaining SNO election timings is not by itself a functional defect or proof a restart is required. Compare normal convergence without intervention against a separate controlled post-transition operator restart. Record lease timing, leader acquisition, and provisioning recovery.

Test LocalVolume explicit paths and LocalVolumeSet discovery as separate fixtures. Preserve bound PV identity, hostname affinity, and contents. Confirm only intended devices on eligible new nodes become PVs. LVMS and LSO must have disjoint device allocations when co-installed.

## OpenShift GitOps

**Confirmed:** the included Argo CD operator reconciles Redis HA using the ArgoCD CR's `spec.ha.enabled` and Redis enablement. The desired Redis HA StatefulSet uses a default of three replicas and required pod anti-affinity by hostname.

Evidence: [HA StatefulSet and anti-affinity](https://github.com/redhat-developer/gitops-operator/blob/f8d28471cde9c7ffcdca5682d55cdb341153eb60/argocd-operator/controllers/argocd/statefulset.go#L94), [HA enablement handling](https://github.com/redhat-developer/gitops-operator/blob/f8d28471cde9c7ffcdca5682d55cdb341153eb60/argocd-operator/controllers/argocd/statefulset.go#L455), [replica helper](https://github.com/redhat-developer/gitops-operator/blob/f8d28471cde9c7ffcdca5682d55cdb341153eb60/argocd-operator/controllers/argoutil/redis.go#L77), [default replica count](https://github.com/redhat-developer/gitops-operator/blob/f8d28471cde9c7ffcdca5682d55cdb341153eb60/argocd-operator/common/defaults.go#L197).

**Implication:** a healthy SNO baseline should use a configuration that can schedule on one node. Preserve it through transition and verify application synchronization. Explicitly enabling HA afterward is a separate configuration-conversion test. Requiring Redis HA to be fully ready on the initial one-node fixture would invalidate that baseline.

Verify Git source access, sync to a pinned revision, drift correction, controller recovery, and application workload health. After an explicit HA change, verify replicas actually schedule on distinct eligible hosts. The inspected paths do not establish that Infrastructure topology should change the user's HA setting.

## Proposed risk assessment and execution order

Risk here means potential transition impact based on inspected mechanisms, not reproduced failures or installation frequency. All ratings remain provisional until target-version validation.

| Operator | Proposed risk | Reason | First discriminating test |
| --- | --- | --- | --- |
| Virtualization | High | Dynamic role counts influence desired configuration while VMs are running | Observe node-addition stages and VM continuity without restarting HCO |
| LVMS | High | Device eligibility and local persistent data must remain correct as nodes join | Existing-volume integrity plus new-node provisioning |
| SR-IOV | High | Hardware reconfiguration and drain policy can disrupt live network workloads | VF traffic plus new-node policy convergence |
| Local Storage | High | Local data/device selection plus a confirmed startup topology dependency | Bound-volume integrity, new PV discovery, then separate restart comparison |
| GitOps | Medium | User-selected HA placement and reconciliation recovery | Preserve non-HA configuration through transition, then explicitly enable HA |

Start with Virtualization, LVMS, and GitOps on a resource-qualified shared fixture. Add LSO when disk separation is verified. Prepare SR-IOV hardware in parallel as scheduling work, without assuming a shared lane. This is a proposed execution order within the agreed five-operator scope, not a scope reduction or staffing commitment.

The [transition test matrix](https://redhat.atlassian.net/browse/OCPEDGE-3184) defines the next implementation work. Before running it, map these source revisions to the selected payload/bundles and settle recovery deadlines and the intervention policy.

Deliverable for [OCPEDGE-3183](https://redhat.atlassian.net/browse/OCPEDGE-3183), published November 4, 2026. Findings retain their October 28 source snapshot.
