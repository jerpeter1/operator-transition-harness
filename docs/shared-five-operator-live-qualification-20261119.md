# Shared five-operator live qualification — November 19, 2026

## Scope and authorization

The user authorized restarting the retained lab and directed the project to write more code, test it on live infrastructure, and iterate. This run used the exact retained smaller host, its existing guests and disks, and read-only OpenShift observation. No operator was installed, no cluster resource was applied, no CSR was approved, no workload was created, no drain or upgrade was performed, and no credential or permission was changed.

The qualification is **live read-only**, not a full five-operator transition regression. The overall result is correctly **Blocked** because SR-IOV hardware/resources are unavailable and three selected operators are not installed.

## Infrastructure recovery and interventions

All interventions are recorded separately from the baseline observations.

- The exact retained host `i-05679c215e5176bbb` was verified stopped and then started at `2026-11-19T17:38:38Z`.
- The retained 300 GiB XFS pool, UUID `d393b43f-74f5-4258-a062-0ec58abafaf6`, was mounted at the predeclclared path after exact device/UUID checks.
- The retained `gobasebm` network was activated. Its persistent definition and UUID were unchanged; autostart remained disabled.
- Only the three current `gobase_master_0..2` guests were started. The three older `ostest_master_0..2` guests remained shut off.
- The retained isolated `gobase-proxy.service` was started. The unrelated old `haproxy.service` was not restarted, enabled, or modified.
- Historical, source-scoped, runtime-only firewall rules were restored for the three current guest IPs to the API VIP on ports 6443 and 22623, with a four-hour timeout. Permanent firewall rules were verified unchanged.
- Kubelet client and serving certificates were read on all three guests and remain valid through December 17, 2026.
- After scoped connectivity restoration, all three guest-to-API `/readyz` checks returned HTTP 200.

Live receipts are under:

`/Volumes/Projects/Layered Operators Topology Testing/lab/private/shared-operator-live-20261119/`

## Cluster health

Final read-only observation at `2026-11-19T18:28:26Z`:

- Nodes: **3/3 Ready** with fresh heartbeats and fresh Node Leases.
- ClusterOperators: **36/36 Available**, **0 Degraded**, **0 Progressing**.
- ClusterVersion: `5.1.0-0.nightly-2026-11-04-060553`, Available and not progressing.
- LVMS CSV: `lvms-operator.v5.0.0`, phase `Succeeded`.
- LVMCluster: `openshift-lvm-storage/operator-lab`, Ready.
- StorageClass: `lvms-labvg`.
- Pods observed: 225 across all namespaces.
- The current LVMS reader and I/O pods reached Running and Ready after recovery.

## Live LVMS evidence

The live resource snapshot and independent read-only reader capture bind:

- PVC: `operator-lab-lvms/continuity`
- PVC UID: `6cf220a7-ba44-49c8-948d-3e9da1617294`
- PV: `pvc-6cf220a7-ba44-49c8-948d-3e9da1617294`
- PV UID: `4471742d-c7b8-4cfa-85c1-01a7efdd6f49`
- CSI driver: `topolvm.io`
- CSI handle: `50d3fcb8-8ad8-4356-942c-0e5995f8f290`
- Required node affinity: `master-0`
- Reader pod UID: `d9af0967-c955-4c02-a100-a8015ba4cad7`

Two independent read-only aggregate passes over the continuity volume produced:

- files: **10,554**
- payload bytes: **2,627,820**
- before SHA-256: `fd00ebe1b0ab846b7492550c3290b50caaf77bd336681f02286637a4e858a8f3`
- after SHA-256: `fd00ebe1b0ab846b7492550c3290b50caaf77bd336681f02286637a4e858a8f3`

This exactly matches the preserved historical archive:

`/Volumes/Projects/Layered Operators Topology Testing/lab/private/lvms-full-20261116-policy1/closed-window03-evidence/primary-final-archive-20261117T012126545560Z.jsonl`

That archive has file SHA-256 `3b4a5c2d373b6e8d0ec6f3ba1ec6eb7c71c822f2be7ba516432246ec4915dd82` and is bound by its adjacent binding record to the same reader pod UID and read-only mount.

## Presence-driven five-operator attempt

The live collector classified the actual cluster:

| Operator | Presence | Result |
| --- | --- | --- |
| GitOps | CRDs/resources absent | **Not run** |
| LVMS | Installed and healthy | **Passed** |
| Virtualization | CRDs/resources absent | **Not run** |
| Local Storage | Resources absent | **Not run** |
| SR-IOV | CRDs/hardware unavailable | **Blocked** |

The presence-driven attempt selected all five operators in one immutable attempt, but executed only the available LVMS and SR-IOV adapters. Absence records and source bindings explain each Not-run case; no passing observation was synthesized.

Result:

- Overall: **Blocked**
- Summary: **1 Passed**, **0 Failed**, **1 Blocked**, **3 Not run**, **0 cleanup failures**, **0 safe-stop failures**
- Attempt: `shared-live-20261119-attempt-001`
- Attempt digest: `37e3f4bfbeee75567b7920ee95ae0e79e58ab5f2c21c33eaa116a0d5ca117bc6`
- Result SHA-256: `7883295793ea28c25fe65d799d960156ef6e68f6134a1a9296349dc6d4192891`
- Controller revision: `7dcf5699c49444921358794dd0781f62d5d8a431dc8d722e38136bb56f5db010`
- JUnit SHA-256: `410a5acd0ea967ccaab956bde4620deab375c0488fbb5db4443a35c0ba4453b3`
- JUnit: 5 tests, 0 failures, 4 skipped, 0 errors

Report directory:

`/Volumes/Projects/Layered Operators Topology Testing/lab/private/shared-operator-live-20261119/live-report/`

Key artifacts include `attempt.json`, `result.json`, `junit.xml`, `run-manifest.json`, the collected summary, the real LVMS input, the SR-IOV missing-hardware input, absence inputs, and source-bound adapters.

## Source and offline verification

The integrated source adds:

- real read-only adapters for GitOps, Virtualization, LVMS/Local Storage, and SR-IOV;
- a real-snapshot live collector;
- a presence-driven five-operator live attempt runner;
- deterministic JUnit and run-manifest reporting;
- safe-stop and cleanup failure promotion;
- duplicate-key and hidden-input rejection;
- an offline GitHub Actions workflow with socket and subprocess guards.

Verification:

- Combined relevant offline suites: **141/141 passed**.
- Offline CI shard: **89 unique tests selected** across 9 modules (88 executed and passed locally; the gitignored live-evidence integration test skips on hosts without preserved evidence, as on GitHub-hosted runners). Overlapping discovery patterns are deduplicated, and `--min-tests` fails the job if selection shrinks.
- Live presence-driven attempt: **Blocked by absent SR-IOV and three Not-run operators**, with LVMS Passed.

## Follow-on collector capability

After the live run, the collector was extended to derive real Virtualization and Local Storage records when those resources are installed. It now binds VM/PVC/PV identities, affinity, and spec digests from captured resources, while preserving Not run for absent CRDs and `absent_unhealthy` for incomplete required evidence. This capability was not exercised by the live run because those resources were absent; it is covered by 11 compact offline fixture tests.

## Limitations

- This is not a full five-operator live transition regression.
- GitOps, Virtualization, and Local Storage were not installed in this cluster and are correctly Not run.
- SR-IOV CRDs/hardware are unavailable and are correctly Blocked.
- No new volume provisioning or application I/O was attempted.
- No operator transition mutation was performed.
- The old `ostest` HAProxy configuration and guests remain untouched.
- The live result is separate from the intentionally Failed offline smoke, which uses a synthetic GitOps failure to prove reporting semantics.
