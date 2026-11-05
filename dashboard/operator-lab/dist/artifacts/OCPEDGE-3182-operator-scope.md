# Initial operator transition testing scope

Decision confirmed October 28, 2026. Deliverable published November 4, 2026 for [OCPEDGE-3182](https://redhat.atlassian.net/browse/OCPEDGE-3182), under [OCPEDGE-3088](https://redhat.atlassian.net/browse/OCPEDGE-3088). Owner: Geri Peterson.

The initial test scope is five Red Hat operators installed on a Single Node OpenShift cluster that grows to three-node compact HA. Both control-plane and infrastructure topology move from SingleReplica to HighlyAvailable.

| Operator | Red Hat catalog package |
| --- | --- |
| OpenShift Virtualization | kubevirt-hyperconverged |
| Logical Volume Manager Storage | lvms-operator |
| SR-IOV Network Operator | sriov-network-operator |
| Local Storage Operator | local-storage-operator |
| OpenShift GitOps | openshift-gitops-operator |

All five packages were present in the supplied operator inventory under redhat-operators. The inventory establishes membership and descriptions; it contains no SNO usage counts or test results. The initial selection is agreed. Quantitative usage ranking and release-specific qualification remain tracked by OCPEDGE-3186.

## Test boundary

Observe existing workload continuity and data integrity, reconciliation during each node addition, and behavior through the supported topology transition. Test new workload placement and provisioning after convergence. Capture baseline results before operator restarts, drain-policy changes or explicit GitOps HA enablement.

Virtualization needs a qualified virtualization fixture. LVMS and Local Storage need separate, explicitly allocated disks. SR-IOV needs supported PF/VF hardware and a traffic peer; absent hardware makes its cases blocked. GitOps begins with a healthy SNO-compatible configuration.

Core platform transition implementation, medium/low-risk catalog expansion and certified/community operator coverage are outside this initial batch. The inclusion of GitOps is part of the agreed scope regardless of its provisional Medium risk rating. Execution order and batching depend on fixture qualification.

## Completion and follow-up

This deliverable completes initial inventory review and scope selection only. It does not establish a regression baseline, usage ranking, supported release combination, or release commitment.

- [Static audit and source evidence](https://redhat.atlassian.net/browse/OCPEDGE-3183)
- [Draft 15-case test matrix](https://redhat.atlassian.net/browse/OCPEDGE-3184)
- [Release bindings and acceptance criteria](https://redhat.atlassian.net/browse/OCPEDGE-3186)
- [Baseline execution](https://redhat.atlassian.net/browse/OCPEDGE-3188)
