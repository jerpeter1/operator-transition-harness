# Resumed GitOps qualification — November 12, 2026

The resumed platform and separate GitOps behavior checks completed. The full original GITOPS-01 remains **not established**, because earlier provisioning coverage was interrupted. The project goal remains open.

- Supported topology convergence: 1259.126 seconds within the original 1,800-second limit; no topology repair. Both topologies reached HA with the required controller completion conditions.
- Native enrollment: two authorized nodes, two client and two serving approvals; actual serving certificates verified. Normal rotation unchanged.
- GITOPS-02: automatic replica-drift restoration in 7.632 seconds.
- GITOPS-03: separate HA enablement observed in 174.527 seconds. Three ready Redis replicas on distinct hosts, three ready proxy replicas, full proxy ownership chain and service endpoint UIDs verified, pinned Application reconciled. Only the intended ArgoCD HA setting changed.
- Post-HA platform snapshot: three Ready control planes and three healthy etcd voting endpoints; pinned immutable application image, restricted-v2, and positive arbitrary UID verified.
- Original two-hour HTTP observation completed naturally: 7198 requests, 6925 successful, 273 failed, 2 missed slots. Failed status counts: {'503': 273}. Availability is not graded; missing slots are unknown.
- Separate HA-case HTTP interval: 175 expected samples, 0 failed, 0 missed. Its bounded secondary probe was intentionally stopped after final case capture; it did not reset the original two-hour observation.
- Resource observations: 260 samples; minimum host available memory 4253.9 MiB; minimum free disk 106.96 GiB; 0 observed host-floor breaches and 0 host OOM-kill delta. Some guest metrics were unavailable during startup/reboots; this is not full combined-operator or stress qualification.
- Compute verified stopped at 2026-11-12T15:04:39.467422+00:00; fresh guests shut down gracefully, retained guests/disks preserved, auto-stop preserved. No forced shutdown and no measured-savings claim.

The pinned platform is 5.1.0-0.nightly-2026-11-04-060553 with GitOps 1.22.3. This remains the previously authorized exploratory combination, not established declared 5.1 support. Earlier failures, assistance and interrupted observations are unchanged.

The adjacent JSON contains exact times, per-case HTTP intervals, scope limits and hashes of the private supporting evidence. Raw captures and credentials remain private. Source is delivered through private draft PR1; no merge.
