# GITOPS-02 offline drift evaluator

`lab/check-gitops-02-drift.py` evaluates an offline, exploratory observation of
one controlled replica-count drift and automatic Argo CD restoration. It does
not create the drift, force a sync, restore the Deployment, or inspect a live
cluster. It does not claim a deadline pass, availability result, outage SLA, or
overall GITOPS-01 result.

The fixed contract in `lab/gitops-02-contract.json` pins the Application commit
and complete Application spec, including `selfHeal: true` and `prune: false`. It
also pins the fixture Deployment spec, including its digest-pinned image, pod
template, security settings, selector and original replica count.

## Evidence JSON

Create a private JSON file with this shape. `pre` and `restored` contain their
Application snapshots; each timestamp is the UTC time the corresponding
resource capture completed. The drift patch receipt must bind to the same
Deployment UID across all three Deployment snapshots.

```json
{
  "pre": {
    "captured_utc": "2026-11-11T21:00:00Z",
    "deployment": {"metadata": {}, "spec": {}, "status": {}},
    "application": {"metadata": {}, "spec": {}, "status": {}}
  },
  "drift": {
    "captured_utc": "2026-11-11T21:00:15Z",
    "deployment": {"metadata": {}, "spec": {}, "status": {}}
  },
  "restored": {
    "deployment_captured_utc": "2026-11-11T21:00:40Z",
    "application_captured_utc": "2026-11-11T21:00:45Z",
    "deployment": {"metadata": {}, "spec": {}, "status": {}},
    "application": {"metadata": {}, "spec": {}, "status": {}}
  },
  "events": {
    "interventions": [],
    "drift_patch_receipt": {
      "resource": "apps/v1/deployments/operator-lab-app/operator-lab-http",
      "uid": "deployment-uid-from-live-capture",
      "started_utc": "2026-11-11T21:00:10Z",
      "finished_utc": "2026-11-11T21:00:11Z",
      "exit_code": 0,
      "patch": {"spec": {"replicas": 2}}
    }
  }
}
```

The evaluator requires the pinned desired selector and pod template in all three
Deployment captures; API-defaulted spec fields may be present. After removing
`spec.replicas`, the full observed Deployment specs must match across all phases,
and the immediately patched replica count must be 2. It checks matching UID,
strictly increasing generation, and at
restoration `observedGeneration >= metadata.generation` with one desired,
observed, ready, updated, and available replica. The Application must remain at
the same pinned source revision and exact contract spec, Synced and Healthy,
with automated self-healing enabled and pruning disabled. The post Application
must show an automated `OperationState` that started after observed drift,
succeeded, used the pinned revision, and contains one successful Deployment
resource trace. Any listed intervention, including a manual restore or force
sync, blocks the automatic-reconciliation observation.

The report records elapsed seconds from the drift snapshot to the restored
Deployment snapshot. The result is `Observed` or `Blocked`; no deadline limit is
invented or graded. Without continuous HTTP observation, this evidence says
nothing about workload availability during the drift interval.

## Invocation

```sh
python3 lab/check-gitops-02-drift.py \
  --evidence PRIVATE_GITOPS_02_EVIDENCE.json \
  --output NEW_PRIVATE_GITOPS_02_REPORT.json
```

The output is created with mode `0600`; an existing output path is never
overwritten. Synthetic coverage is in
`lab/test_check_gitops_02_drift.py` and can be run with:

```sh
python3 -m unittest repos/transition-readiness/lab/test_check_gitops_02_drift.py
```
