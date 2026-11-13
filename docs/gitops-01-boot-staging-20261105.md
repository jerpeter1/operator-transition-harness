# Boot staging completed; guest joining remains unqualified

> Historical boot-stage result. The [later trusted diagnosis](gitops-01-diagnostics-20261105.md) found pending CSRs and an expired SNO client certificate; current health is unqualified.

The user authorized **boot staging only**. Both new guests installed and booted
from disk on November 5, 2026. The guarded playbook ended at its default post-boot
checkpoint at 19:08:55 UTC (2:08:55 PM Eastern). No later CSR approval, etcd-wait,
HAProxy, DNS-transition or topology-confirmation phase ran. All **15 transition
cases remain Not run**; this is not GITOPS-01 execution or convergence.

The post-stage cluster still had **one registered node**, both Infrastructure
topologies SingleReplica, and **zero pending CSRs**. Do not describe the guests as
joined nodes or as waiting for two known approvals. Bootstrap/CSR creation still
needs diagnosis.

| Evidence | Observed result |
| --- | --- |
| Host/SNO | Same r7i.2xlarge; SNO UUID/disks and 8-vCPU / 24-GiB allocation preserved |
| New guests | Two intended control planes, each 4 vCPU / 16 GiB / 120-GiB disk |
| Acceleration | Explicit KVM/host-model; live QMP enabled for all three domains |
| Guest identity | Hypervisor agent reports intended hostnames, installed vda filesystems, RHCOS 10.2.20261027-0 matching SNO |
| Platform/GitOps | Fresh pre/post SNO snapshots passed; pinned Application Synced/Healthy, non-HA ArgoCD and Ready fixture preserved |
| Boot headroom | 19 whole captures succeeded; minimum host available memory 26,923 MiB and root free space 312.7 GiB |
| Limits | Host PSI path unavailable, failed component recorded; nominal RAM margin after a 4-GiB reserve remains only 1,560 MiB; full three-control-plane demand unqualified |
| Parking | All three guests shut down cleanly; AWS host verified stopped; no forced shutdown, disk deletion or auto-stop change |

The ISO came from the qualified release's immutable machine-os-images component,
not an arbitrary cache. Exact component digest, ISO SHA-256 and guarded source
commit `c11eec1fcf88d6fc4164a8467dff75761cd5d9c1` are in the
[sanitized result](gitops-01-boot-staging-20261105.json) and source bindings.
New-node DHCP/DNS records were added as part of staging; HA gateway routing remains
unqualified. No image-policy, TLS-trust or guest-agent policy override was applied.

Before use, the boot path was changed to refuse domain/disk/DHCP/DNS collisions
instead of deleting targets, verify explicit ISO bytes, require dependencies,
enforce healthy operator captures, force KVM/host-model, and install offline
without the unsigned-image override. The installer came from signed official
repositories; controller dependencies were installed privately. Focused media and
secure-path checks, dynamic collision and failed/malformed/empty/unhealthy-operator
tests, controller connection and complete playbook syntax passed.

Attempt 1 stopped **before VM creation** because the hypervisor resolver did not
resolve api-int, while guest-network DNS did. Its evidence was preserved and
absence of targets independently confirmed. Attempt 2 bound only the host health
probe to the discovered SNO address with curl `--resolve`, retaining hostname/SNI
and cluster CA verification. This changed no resolver or trust policy. The
original 40-minute total installation deadline remained; attempt 2 completed in
about 4 minutes 32 seconds. This source correction is recorded separately from
the successful fresh platform baseline.

The strict-TLS off-cluster probe recorded **1,274 / 1,274 expected responses**:
zero request failures, content mismatches or missed schedule slots; maximum
sample-start gap 1.000806 seconds. Of these, 484 samples fall in the two-attempt
role interval. The observer was intentionally interrupted after staging, so its
planned 3,600-second window is **incomplete**. Raw interruption metadata remains;
there is no full-window acceptance or outage SLA claim. Earlier completed 600/600
fixture qualification remains separate. The topology-convergence clock never
started.

Guest metadata worked, but existing agent policy denied execution and file reads.
No override was enabled; serial evidence supplied no usable key fingerprints.
Independent client/serving CSR SPKI pins remain unbound. The next bounded step is
trusted guest diagnostics/public-key handoff and bootstrap diagnosis. One possible
reviewed method is read-only offline inspection of public SSH host keys from the
parked disks, then authenticated diagnosis; this was **not performed** here.
Do not enable agent commands, disable host-key verification, trust API CSRs alone,
or approve requests merely because a hostname matches.

Keep CSR approvals and topology confirmation separately gated. Preserve the new
guests/disks and **do not rerun provisioning** as a resume. Reverify current host,
guest/key identity and fresh health after any restart. Raw XML, serial, CSR, HTTP
and capture receipts remain private. Results/source are delivered through private
draft PR #1, separate toolbox PR #2 and dashboard PR #3, linked from OCPEDGE-3187;
no ZIP upload or merge. Declared GitOps support for this nightly remains
unestablished; exploratory use was explicitly authorized.
