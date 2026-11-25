# OCPEDGE-3187 release-readiness decision — November 24, 2026

**Disposition: Blocked; no operator transition is authorized or qualified.**

`lab/shared_operator_release_readiness.py` turns the immutable `ocpedge-retained-release-discovery-v1` report into a deterministic, fail-closed decision packet. It validates the exact report contract, requires runtime mutation to remain unauthorized, and evaluates each operator’s catalog candidate, installed CSV/operand images, hardware inventory, and independently supplied fixture evidence.

A positive result means only that the evidence is sufficient to request a separately authorized transition. It is never a transition result. Missing or malformed evidence remains `Blocked`.

## Current retained-lab decision

- Overall: **Blocked**.
- Payload: `5.1.0-0.nightly-2026-11-04-060553` / `sha256:7ff38a397758086946e04ec5805dfe1f975bb005bb5853aeed50821fca5a6f1c`.
- Nodes observed: **3**.
- Nodes advertising `devices.kubevirt.io/kvm`: **0**.

| Operator | Status | Blocking reasons | Next action |
| --- | --- | --- | --- |
| Virtualization | Blocked | Catalog candidate unverified; installed CSV/operand images not observed; zero KVM-advertising nodes; fixture evidence missing | Capture a fully digest-pinned candidate, observe a successful installed CSV and operand images, qualify an accelerated guest on a KVM-advertising node, and bind fixture evidence |
| Local Storage | Blocked | Catalog candidate unverified; installed CSV/operand images not observed; fixture evidence missing | Capture a fully digest-pinned candidate, observe a successful installed CSV and operand images, and bind a distinct disk/PV/PVC fixture |
| SR-IOV | Blocked | Catalog candidate unverified; installed CSV/operand images not observed; fixture evidence missing | Capture a fully digest-pinned candidate, observe a successful installed CSV and operand images, and bind a qualified VF/peer fixture |

## Evidence

The private decision packet and receipt are retained under `lab/private/ocpedge-3187-discovery-20261124/`. No raw cluster receipt, kubeconfig, SSH key, or cloud credential is published here. The evaluator is covered by deterministic offline tests for:

- The current unverified discovery shape.
- A future fully verified report plus complete fixture evidence.
- Missing fixture evidence.
- Malformed fixture evidence.
- Strict report-contract rejection.

No live lab action is required for this decision.

## Offline CLI

Run the evaluator against a private discovery report and optional fixture-evidence JSON:

```sh
python3 lab/shared_operator_release_readiness.py \
  --report /private/discovery-report.json \
  --fixtures /private/operator-fixtures.json \
  --output /private/release-readiness-decision.json
```

The report and optional fixture input are parsed with duplicate-key rejection. A new `--output` file is created exclusively with mode `0600`; omit `--output` to print the decision JSON to stdout. The CLI never queries a cluster, starts a host, or authorizes a transition.
