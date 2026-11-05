# November 5 qualification checkpoint

Status: **SNO snapshot prerequisites passed; exploratory GitOps fixture ready; HTTP observation passed.**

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

The initial compatibility gate was retained until the user explicitly authorized
an exploratory GitOps 1.22.3 installation on this same 5.1 nightly. This does not
establish declared compatibility or production support. The idle guest had been
cleanly shut down while awaiting that decision, then restarted with its identity,
resources and KVM preserved. This occurred before fixture deployment/probing.

The manual InstallPlan `install-f57j2` was inspected and approved only after it
resolved exactly `openshift-gitops-operator.v1.22.3`; its CSV reached Succeeded.
Effective operator Deployment configuration suppresses the default ArgoCD instance.
Only the dedicated non-HA instance was created. Its AppProject permits one private
repository, one workload namespace and the four required resource kinds; no
cluster-scoped resources are permitted. The read-only deploy key is scoped to the
existing private repository, and its private half remains in private local storage
and a lab Secret. GitHub SSH keys were obtained from official HTTPS metadata;
SSH and TLS verification remained enabled.

The Application reached Synced/Healthy at full Git commit
`96585cb6460c3f85142197a808fe51c577525e97`. The running workload image matches its
pinned digest. Admission used `restricted-v2`, with a non-root assigned UID,
ALL capabilities dropped, privilege escalation disabled and the exact planned
resource settings. The HTTP/TLS/body preflight passed. The ten-minute off-cluster
observation passed: 600/600 HTTP 200 responses with the expected body hash, zero
failed samples, zero missed schedule slots, and a complete uninterrupted window.
TLS validation used the public cluster ingress CA. A fresh post-install SNO
prerequisite snapshot also passed. All 15 transition cases remain **Not run**.

Observed current SNO usage after installation was 2740m CPU (36%) and 18356 MiB
memory (80%). This is one observation, not an HA or combined-operator capacity
qualification. `binding.json` records actual operand image IDs and source revision
labels from the immutable installed operator image; the earlier local audit
checkout was not assumed to match it.

Validation: the original 28 baseline/SNO/KVM/probe test methods passed; eight new
HTTP observation-checker tests and five affected SNO qualifier tests passed. A
real two-second loopback probe produced eight successful samples that the new
checker accepted. Fixture YAML parses; its fixed-body hash matches the recorded
expectation. These local checks do not substitute for live fixture acceptance.

Next milestone, after accepting the observation and saving fresh platform health:
define recovery/outage acceptance limits and transition readiness for the next
operator case. No node addition, transition, HA enablement, drift injection,
rebuild, resize, automatic recovery override or merge belongs to this run.

Source remains in private draft PR #1; recovery safeguards remain separately in
draft PR #2. Both link to OCPEDGE-3187. No source ZIP or raw capture is uploaded
to Jira, and no merge is performed.

After the observation and evidence archive completed, the guest shut down cleanly
and AWS confirmed the existing host stopped. The four-hour auto-stop configuration
was preserved; no forced shutdown was used.
