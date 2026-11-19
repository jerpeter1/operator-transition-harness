# Shared five-operator harness contract — November 19, 2026

## Scope

This is the first offline slice for **OCPEDGE-3252**. It defines a common
controller-facing contract for GitOps, LVMS, Virtualization, Local Storage, and
SR-IOV. It does **not** start the lab, contact a cluster, implement live
operator adapters, authorize a smoke run, or change any sealed LVMS evidence.

The implementation and focused tests are:

- `lab/shared_operator_contract.py`
- `lab/test_shared_operator_contract.py`

## Contract

### One controller, immutable attempts

Every attempt uses `operator-transition-attempt-v1` and the common
`shared-operator-controller-v1` identity. The manifest binds:

- a unique run and attempt identity;
- the controller source SHA-256;
- every operator case, adapter source, hook name, input reference, and assertion;
- operation, safe-stop, diagnostic, and deadline reserves;
- explicit offline/live mode and authorization receipts.

The loader rejects unknown fields, duplicate JSON keys, path escapes, hash
drift, insufficient reserves, and live mode without explicit authorization. It
returns a deeply immutable configuration and an in-memory snapshot of every
referenced file. Execution uses that snapshot, so later file drift cannot
silently change an in-flight attempt. A retry must create a new attempt
identity and digest while preserving the original evidence.

### Operator hooks

Each selected operator adapter supplies four injectable hooks:

1. `observe`
2. `diagnose`
3. `safe_stop`
4. `cleanup`

An operator with an incomplete adapter is reported as **Not run**; it is never
silently omitted. The contract supports all five operator names, but a smoke
batch may initially select only a subset.

### Result semantics

The shared result envelope keeps these concepts separate:

- case verdict: **Passed**, **Failed**, **Blocked**, or **Not run**;
- platform condition;
- evidence completeness;
- diagnostics outcome;
- safe-stop outcome;
- cleanup outcome;
- individual assertion outcomes.

A workload failure remains **Failed** even if a later platform failure blocks
subsequent assertions. Assertions after a platform failure become **Blocked**.
Missing or unknown samples remain **Unknown** and never become a pass. Cleanup
failure is recorded separately and does not erase an earlier workload failure.

Diagnostics and safe-stop hooks still execute after an observation failure.
Cleanup runs only after safe-stop succeeds or is explicitly not required.

## Offline verification

- New focused contract tests: **16/16 passed**.
- Combined relevant offline suites: **68/68 passed**, covering the new contract,
  LVMS offline rehearsal, resource-gap decision, mirror, and evidence chain.

Commands:

```text
/opt/anaconda3/bin/pytest -q lab/test_shared_operator_contract.py
/opt/anaconda3/bin/pytest -q lab/test_lvms_offline_rehearsal.py lab/test_lvms_resource_gap_decision.py lab/test_lvms_evidence_mirror.py lab/test_lvms_evidence_chain.py lab/test_shared_operator_contract.py
```

## Next actions

1. Add real operator adapters behind the four-hook interface, starting with
   Virtualization read-only observation and diagnostics.
2. Add the per-case JUnit and run-manifest reporter against this result
   envelope.
3. Select a small offline/dry-run operator batch before requesting any live
   smoke-run authorization.

Completion of this contract is not runtime authorization. Hardware availability,
disjoint storage ownership, explicit user approval, and a bounded runtime window
remain prerequisites for any later live run.

## Follow-on — completed November 19, 2026

The next three milestones after this contract slice have been delivered in the
same branch without live runtime:

- **Virtualization adapter + reporting + smoke** — `lab/virtualization_readonly_adapter.py`,
  `lab/shared_operator_reporting.py`, `lab/shared_operator_smoke.py` (two-operator smoke, 1 Passed/1 Failed)
- **Five-operator offline harness** — `lab/storage_readonly_adapter.py`,
  `lab/sr_iov_readonly_adapter.py`, `lab/gitops_readonly_adapter.py` (real),
  updated smoke exercising all five operators (3 Passed/1 Failed/1 Blocked), and
  `lab/shared_operator_live_collector.py` as a reusable read-only snapshot-to-fixture helper
- **Docs and CI** — `docs/shared-operator-virtualization-reporting-smoke-20261119.md`
  updated to the five-operator result (111/111 relevant suites, Result SHA-256
  `c52e0032778b451842c327e0b279a742f40345d65b3ed30c1e9916c92763737d`)

Combined relevant offline suites now pass **111/111** including the 63-test
offline shared-operator shard and the preserved LVMS offline rehearsal,
resource-gap, mirror, and evidence-chain suites. See the updated smoke report
for the current verification commands. No live run was authorized or performed.

The original 16-test contract slice remains unchanged; this note records its
continuation, not a replacement. Completion of the contract does not authorize
runtime.
