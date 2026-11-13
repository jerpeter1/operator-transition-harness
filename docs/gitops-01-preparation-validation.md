# GITOPS-01 preparation validation — November 5, 2026

All verification below is offline/synthetic or read-only host inventory. It is
not GITOPS-01 execution. All 15 transition cases remain **Not run**.

| Focused check | Result |
| --- | --- |
| OpenSSL CSR identity/CAS/report safety | 16 tests passed |
| Host planning/fail-closed capture assessment | 9 tests passed |
| Offline convergence receipts/platform/GitOps continuity | 10 tests passed |
| Bounded node join, stale evidence, timeout and failed setup | 6 tests passed |
| Exploratory HTTP failures, content mismatch, gaps and failed setup | 6 tests passed |
| Added toolbox authorization/identity-binding/boot-stop checks | 6 distinct checks passed |
| Complete guarded playbook syntax | Passed with ansible.posix 2.1.0 installed privately |
| Dashboard generator/refresh | 7 Python + 3 JavaScript tests passed |
| Dashboard publication and visible refresh | Version 10 succeeded; blocked panel and unchanged-refresh response verified |

The new harness checks cover wrong keys, subjects, SANs, signers, usages, stale
requests, failed retrieval, CSR replacement races, partial approval receipts,
unbound identity plans, failed setup, timeouts, missing/failed/stale captures,
changed identity/spec/revision, unwanted ArgoCD HA and truncated HTTP evidence.
Guard tests use mocked `oc`; no real node CSR was approved. The full old harness
suite was not rerun because its executable inputs were unchanged.

The complete playbook syntax check initially lacked ansible.posix; installing the
pinned 2.1.0 collection into private workspace storage resolved the controller-only
dependency. The syntax check does not connect to a host. No lab package install,
network change, provisioning, topology transition or recovery override occurred.

The observed host inventory fits the selected guest allocation only as a planning
calculation (1,560 MiB after a 4-GiB host reserve); runtime capacity is unqualified.
HAProxy is absent. Actual key pins are deliberately unbound. These remain live
prerequisites for a separately authorized staging milestone. Convergence-only
reports explicitly exclude pod security/image and HTTP body acceptance; those
observations must be preserved separately before any overall case verdict.
