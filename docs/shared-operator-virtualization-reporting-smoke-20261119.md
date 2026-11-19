# Shared five-operator offline harness — November 19, 2026

## Scope

This milestone completes the five-operator offline harness for **OCPEDGE-3253**
and **OCPEDGE-3257** as a pure source-and-tests vertical slice. It does **not**
start the lab and performs no cloud, SSH, Kubernetes, libvirt, subprocess,
guest, host, or cluster operation. A passing offline adapter observation is not
a live qualification, and the intentionally failed smoke result is not a
production GitOps regression.

All five supported operators are exercised by one shared controller:

- **GitOps** — synthetic injected failure (reporting demonstration)
- **Virtualization** — read-only VM identity, heartbeat, restart, data integrity, HCO HA/replicas/PDB/placement/roles
- **LVMS Storage** — read-only volume identity, data integrity, node affinity, discovery, disjoint ownership, restart comparison
- **Local Storage** — same storage contract as LVMS, independent fixture and case
- **SR-IOV** — read-only hardware-presence gate; missing hardware is `Unknown`/`Blocked`, never `Passed`

A reusable read-only live collector is also provided for future host-only use
(see `lab/shared_operator_live_collector.py`). It is not executed here.

## Implementation

### Shared-controller contract

`lab/shared_operator_contract.py` (`operator-transition-attempt-v1`) defines:

- immutable attempt identity (run/attempt/controller revision)
- controller and per-operator adapter source SHA-256 binding
- per-operator hook names, input references, and assertion declarations
- deadline/operation/safe-stop/diagnostic reserve validation
- explicit offline/live authorization

Observations must return the exact declared `(id, scope)` list in order.
Injected, omitted, reordered, or relabeled assertions cause the case to be
marked `Blocked` with diagnostics still invoked. The raw and snapshot digests
are hash-bound; file drift after load cannot silently change a run.

### Operator adapters (read-only, offline)

Each adapter implements the four hooks `observe → diagnose → safe_stop → cleanup`
from recorded input only:

- `lab/virtualization_readonly_adapter.py` — nine assertions (see schema `virtualization-readonly-observation-v1`)
- `lab/storage_readonly_adapter.py` — six assertions, shared by LVMS and Local Storage (`storage-readonly-observation-v1`)
- `lab/sr_iov_readonly_adapter.py` — five assertions; `hardware_present=false` returns `Unknown` for all assertions, which the controller maps to `Blocked` (`sr-iov-readonly-observation-v1`)
- `lab/gitops_readonly_adapter.py` — three assertions derived from real ArgoCD/Application state (`gitops-readonly-observation-v1`); the smoke run uses the isolated synthetic failure adapter `lab/gitops_offline_smoke_adapter.py` (`gitops-offline-smoke-failure-v1`) to prove failure semantics without pretending to be a live GitOps qualification
- `lab/gitops_offline_smoke_adapter.py` — synthetic failure used only by the offline smoke (retained for reporting-demonstration purposes)

Every adapter validates exact top-level keys, rejects unknown fields,
duplicate JSON keys, and malformed digests, and returns deterministic diagnostics
that never include Secrets.

### Per-case reporting

`lab/shared_operator_reporting.py` validates the shared result envelope and
renders:

- one JUnit `<testcase>` per operator case (`operator.<name>` classname)
- stable case IDs, verdicts, platform condition, evidence completeness, hook outcomes
- per-assertion properties
- `<failure>` for `Failed`, `<skipped>` for `Blocked`/`Not run`
- a deterministic `run-manifest.json` binding `attempt_digest`, `controller_revision`, `result_sha256`, and every artifact SHA-256

Report output refuses to overwrite an existing directory; manifests reject path
escapes and duplicate roles.

### Offline smoke

`lab/shared_operator_smoke.py` builds an immutable offline attempt, binds all
five operators via distinct adapter source paths (so each digest is auditable),
executes one shared controller, and writes deterministic reports:

- `attempt.json` — full immutable attempt manifest
- `result.json` — per-case verdicts and assertion outcomes
- `junit.xml` — per-case JUnit
- `run-manifest.json` — digest-bound manifest
- five input fixtures (virtualization, gitops-failure, lvms-storage, local-storage, sr-iov-missing)
- five adapter source snapshots (virtualization, gitops synthetic, lvms storage, local storage, sr-iov)

The synthetic GitOps failure deliberately produces an earlier workload failure,
a later platform failure, and a later assertion `Blocked` by that platform
failure, with diagnostics still `Passed`. This exercises fail-closed semantics.

### Reusable live collector

`lab/shared_operator_live_collector.py` translates already-captured read-only
snapshots into the exact adapter schemas without performing any live cluster
call in this environment.  It supports both the legacy `capture.tsv` directory
(produced by `lab/collect-cluster-evidence.sh`) and the live
`live-cluster-resource-snapshot-v2.json` + `lvms-continuity-data-read-result.json`
pair from November 19, 2026.  It provides:

- `build_virtualization_record`, `build_storage_record`, `build_sr_iov_record`, `build_gitops_record` — pure, validated builders
- `collect_from_live_snapshot(snapshot_json, continuity_json)` — derives real
  adapter records from the live snapshot and continuity read result; LVMS
  PV/PVC UIDs and the continuity aggregate SHA-256 are taken directly from the
  captures and never synthesized, while missing SR-IOV hardware maps to
  `hardware_present=false` (Blocked, never Passed)
- `collect_from_snapshot(path, continuity_path?)` — dispatcher that accepts
  either a legacy directory or a live snapshot file; legacy directories retain
  SR-IOV Blocked semantics and require the live pair for real LVMS digests
- `write_fixture` / `write_all_fixtures` — deterministic fixture writers that refuse to overwrite

Live capture itself (read-only `oc` commands) remains a separate, explicitly
authorized host-only step.  LVMS is reported as installed and healthy only when
the CSV is Succeeded, the LVMCluster is Ready, and PVC/PV captures are Bound;
GitOps/Virtualization/Local Storage absence maps to `Not run` at the controller
level, while SR-IOV absence or hardware unavailability maps to `Blocked`.  No
synthetic UIDs or digests are emitted — missing evidence raises instead of
passing.  The collector is exercised by compact-fixture offline unit tests
here.

## Smoke result

- Attempt: `shared-offline-smoke-20261119-attempt-001`
- Overall: **Failed**, by design (injected GitOps failure)
- Summary: **3 Passed**, **1 Failed**, **1 Blocked**, **0 Not run**, **cleanup_failed 0**
- Result SHA-256: `c52e0032778b451842c327e0b279a742f40345d65b3ed30c1e9916c92763737d`
- Attempt digest: `01fb55d23fa997f5af4145a1c9119cad59eee6f7fb32d20ade0c38cbf5cb2bfa`
- Controller revision: `470d4be78360b7936705e927c5e76de18f4e6cc569b15c27b6853e4bcdbcd3cf`
- JUnit SHA-256: `9fcbe8014bbfa6a0a8d0e289f4bcf53769e82136f42a3ecf4519a68a1bd698ce`
- Virtualization adapter source SHA-256: `7a1c2b694cfcec157a7a905c4b8c44fb592866f53b01b00e3780ff604a9895fd`
- Storage adapter source SHA-256: `77a21daeb00091fe375d3233ac2889268b530143b72dfa2b8b9340d7dbf0b037`
- SR-IOV adapter source SHA-256: `f240a9694f69342cef28c7cd3f53c3ca02aa03cc35cfc40703e0e7ce6e47e73b`
- Synthetic GitOps smoke adapter SHA-256: `e682ff8f0fe891351021f42d5bd734b48bb246f7ea31a565e8d0be5b43b2d60c`

Per-case:

| Case | Operator | Verdict | Platform | Evidence | Assertions |
|------|----------|---------|----------|----------|------------|
| VIRT-01 | virtualization | Passed | Passed | Complete | 9 Passed |
| GITOPS-01 | gitops (synthetic) | Failed | Failed | Complete | Failed, Failed, Blocked |
| LVMS-01 | lvms | Passed | Not checked | Complete | 6 Passed |
| LSTR-01 | local_storage | Passed | Not checked | Complete | 6 Passed |
| SRIOV-01 | sr_iov | Blocked | Not checked | Unknown | 5 Unknown |

VIRT-01 passes all nine read-only assertions. LVMS-01 and LSTR-01 each pass
their six storage assertions from independent fixtures. SRIOV-01 is `Blocked`
because `hardware_present=false` surfaces as `Unknown` at the adapter and
`Blocked` at the controller — absence is never a pass. The synthetic GitOps
case records `workload_before=Failed`, `platform_condition=Failed`, and
`workload_after=Blocked` while diagnostics remain `Passed`.

## Verification

Combined relevant offline suites pass **111/111**:

```text
python3 -m unittest lab.test_shared_operator_contract lab.test_shared_operator_reporting lab.test_shared_operator_smoke lab.test_virtualization_readonly_adapter lab.test_storage_and_sr_iov_readonly_adapters lab.test_gitops_readonly_adapter lab.test_shared_operator_live_collector lab.test_lvms_offline_rehearsal lab.test_lvms_resource_gap_decision lab.test_lvms_evidence_mirror lab.test_lvms_evidence_chain
```

Offline shared-operator shard (63 tests) via the CI helper:

```text
python3 .github/scripts/run_offline_unittest.py --pattern 'test_shared_operator_*.py' --pattern 'test_*readonly_adapter*.py' --require-module test_shared_operator_contract --require-module test_shared_operator_reporting --require-module test_shared_operator_smoke --require-module test_virtualization_readonly_adapter --summary-json /tmp/summary.json
```

The deterministic smoke command (offline, no cluster):

```text
python3 lab/shared_operator_smoke.py --output /path/to/empty/report/directory
```

Expected smoke artifact set (14 files):

```
attempt.json  gitops-failure.json  gitops_smoke_adapter.py  junit.xml
local-storage.json  local_storage_adapter.py  lvms-storage.json  lvms_storage_adapter.py
result.json  run-manifest.json  sr-iov-missing.json  sr_iov_adapter.py
virtualization.json  virtualization_adapter.py
```

CI (`offline-shared-operator-tests.yml`) additionally asserts that every
supported operator is exercised and that summary/JUnit counts agree with the
per-case verdicts; outbound networking is blocked for the duration of the run.

## Next actions

1. Use `shared_operator_live_collector` on a freshly captured snapshot to
   generate live-ready fixtures, then run a dry-run operator-batch selector
   before requesting any live smoke-run authorization.
2. Keep the lab stopped; this milestone does not authorize runtime.

## Reusable modules added in this milestone

- `lab/storage_readonly_adapter.py` + `fixtures/shared-operator-smoke/lvms-storage.json` + `local-storage.json`
- `lab/sr_iov_readonly_adapter.py` + `fixtures/shared-operator-smoke/sr-iov-missing.json`
- `lab/gitops_readonly_adapter.py` (real, reusable) — synthetic adapter retained for failure-demonstration
- `lab/shared_operator_live_collector.py` — read-only snapshot-to-fixture helper
- Tests: `lab/test_storage_and_sr_iov_readonly_adapters.py`, `lab/test_gitops_readonly_adapter.py`, `lab/test_shared_operator_live_collector.py`
- CI patterns updated to include `*readonly_adapter` tests and `*live_collector`
