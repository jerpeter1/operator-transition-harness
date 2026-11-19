# Shared Virtualization, reporting, and offline smoke — November 19, 2026

## Scope

This milestone advances OCPEDGE-3253 and OCPEDGE-3257 through an offline,
source-only vertical slice. It does **not** start the lab and performs no cloud,
SSH, Kubernetes, libvirt, subprocess, guest, host, or cluster operation. A
passing offline Virtualization observation is not a live qualification, and the
intentionally failed smoke result is not a GitOps regression result.

## Implementation

### Shared-controller hardening

`lab/shared_operator_contract.py` now requires each observation to return the
exact assertion ID and scope list declared by the attempt manifest. An adapter
cannot invent, omit, reorder, or silently relabel assertions. A mismatch blocks
the case and still invokes diagnostics and safe stop. Each operator also binds
its adapter source digest, so the controller, adapters, and inputs are all part
of the immutable attempt snapshot.

### Virtualization read-only adapter

`lab/virtualization_readonly_adapter.py` implements the four shared hooks from
recorded input only:

- VM identity continuity;
- heartbeat freshness;
- restart accounting;
- data-integrity digest comparison;
- HCO HA detection;
- HCO replica readiness;
- PDB disruption-budget comparison;
- placement spread across the declared topology values;
- role/readiness variants.

The diagnostics hook returns a deterministic allowlisted summary. Safe stop and
cleanup are explicit no-ops for this read-only adapter.

### Per-case reporting

`lab/shared_operator_reporting.py` validates the shared result envelope and
renders:

- one JUnit `<testcase>` per operator case;
- stable `operator.<name>` class names and case IDs;
- case and assertion properties;
- `failure` for Failed cases;
- `skipped` for Blocked and Not-run cases;
- a deterministic run manifest with the result SHA-256, attempt digest,
  controller revision, per-case summary, and artifact digests.

Report output refuses to overwrite an existing directory.

### Offline smoke demonstration

`lab/shared_operator_smoke.py` builds an immutable offline attempt, executes
one common controller, and writes the reports below. The synthetic failure
implementation is isolated in `lab/gitops_offline_smoke_adapter.py` so its
source digest binds only that adapter:

- `attempt.json`
- `result.json`
- `junit.xml`
- `run-manifest.json`
- the two bound input fixtures
- the two bound adapter source files

The smoke uses the real read-only Virtualization adapter and a clearly labeled
synthetic GitOps failure adapter. The synthetic failure deliberately produces:

- an earlier workload failure;
- a later platform failure;
- a later assertion blocked by that platform failure;
- successful diagnostics;
- no cleanup failure.

This exercises fail-closed reporting without pretending that a real GitOps
adapter or live cluster run exists.

## Smoke result

- Attempt: `shared-offline-smoke-20261119-attempt-001`
- Overall: **Failed**, by design for the injected failure
- Summary: **1 Passed**, **1 Failed**, **0 Blocked**, **0 Not run**
- Result SHA-256: `1c1fe1baf846935299bc38c922a9e89d9ac15d0a8cc90ba1af5a12543578aeea`
- Attempt digest: `7e5ddb922fc39c76dfeced8b7c4b6e81f2541eaf80e2c91786007484c227f172`
- Controller revision: `470d4be78360b7936705e927c5e76de18f4e6cc569b15c27b6853e4bcdbcd3cf`
- JUnit SHA-256: `1fbda356562781634e0537fc5a5b2b51c2d125dabc7a10f540525a5ef3ddd123`
- Virtualization adapter source SHA-256: `7a1c2b694cfcec157a7a905c4b8c44fb592866f53b01b00e3780ff604a9895fd`
- Synthetic GitOps smoke adapter source SHA-256: `e682ff8f0fe891351021f42d5bd734b48bb246f7ea31a565e8d0be5b43b2d60c`

The Virtualization case passes all nine read-only assertions. The synthetic
GitOps case records `workload_before=Failed`, `platform_condition=Failed`, and
`workload_after=Blocked`, while diagnostics pass.

## Verification

Combined relevant offline suites pass **94/94**:

```text
/opt/anaconda3/bin/pytest -q lab/test_shared_operator_contract.py lab/test_virtualization_readonly_adapter.py lab/test_shared_operator_reporting.py lab/test_shared_operator_smoke.py lab/test_lvms_offline_rehearsal.py lab/test_lvms_resource_gap_decision.py lab/test_lvms_evidence_mirror.py lab/test_lvms_evidence_chain.py
```

The deterministic smoke command is:

```text
python3 lab/shared_operator_smoke.py --output /path/to/empty/report/directory
```

## Next actions

1. Implement the real Local Storage read-only adapter behind the same
   four-hook interface.
2. Implement the SR-IOV read-only adapter with explicit hardware-missing
   Blocked behavior.
3. Add a real operator-batch dry-run selector before requesting any live
   smoke-run authorization.
4. Keep the lab stopped; this milestone does not authorize runtime.
