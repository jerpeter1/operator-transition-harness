# November 5 qualification checkpoint

Status: **SNO snapshot prerequisites passed; GitOps fixture blocked at compatibility gate.**

The existing smaller AWS host and same SNO guest were restarted without changing
size, disk identity, memory, CPU allocation, trust policy, or transition settings.
The guest retained 8 vCPU, 24 GiB RAM, a 120 GiB boot disk, and enabled KVM verified
through live QMP. Host storage had approximately 345 GiB free; guest storage had
approximately 87 GiB free. The four-hour auto-stop timer remained active.

Normal API serving certificates expired during the stopped interval. Existing
localhost recovery access validated against its configured CA and recovery SNI.
Built-in regeneration acquired its lease and rotated certificates automatically;
normal API access and kubelet communication recovered. **No repair attempt or TLS
verification bypass was used.** Public-certificate metadata and diagnostics were
archived privately before considering any repair.

A first fresh capture returned persisted `Ready=True` state with an old heartbeat.
The qualifier now rejects such evidence. A subsequent capture with a fresh Ready
heartbeat passed, and a final pre-install capture passed again: completed pinned
release, healthy ClusterOperators/MachineConfigPools, one schedulable Ready node
without pressure, None platform, SingleReplica topology, OVN and version-matched
MutableTopology under DevPreviewNoUpgrade. API and application DNS resolved for
this SNO. These checks do not qualify HA routing, transition capacity, nested
Virtualization workloads or SR-IOV.

The recovered catalog resolves `latest` to
`openshift-gitops-operator.v1.22.3`. The
[published Red Hat compatibility matrix](https://access.redhat.com/support/policy/updates/openshift_operators)
lists OpenShift 4.18–4.22 and 5.0 for GitOps 1.22; it does not list the lab's
5.1 nightly. The PackageManifest supplies no declaration covering 5.1. This is
an unestablished compatibility binding, not a demonstrated runtime failure.
Resolved candidate/catalog/image inputs are in `binding.json`; candidate image
references are distinct from observed installed operands.

No Subscription/InstallPlan was created or approved. No deploy key, repository
Secret, ArgoCD instance, Application or workload was created. Restricted-SCC
startup, exact-revision Synced/Healthy state and the ten-minute HTTP observation
remain **Not run**. All 15 operator transition cases remain **Not run**.

Validation: the original 28 baseline/SNO/KVM/probe test methods passed; eight new
HTTP observation-checker tests and five affected SNO qualifier tests passed. A
real two-second loopback probe produced eight successful samples that the new
checker accepted. Fixture YAML parses; its fixed-body hash matches the recorded
expectation. These local checks do not substitute for live fixture acceptance.

Next decision: retain the compatibility gate and obtain a declared compatible
operator binding, or explicitly authorize an unsupported exploratory GitOps
1.22.3 installation on this existing 5.1 nightly. Preserve the current lab and
source either way. Do not rebuild or resize to work around the gate silently.

Source remains in private draft PR #1; recovery safeguards remain separately in
draft PR #2. Both link to OCPEDGE-3187. No source ZIP or raw capture is uploaded
to Jira, and no merge is performed.
