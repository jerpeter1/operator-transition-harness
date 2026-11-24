# Team-review launch reconciliation — November 24, 2026

Audience: existing workspace review hub and private implementation PR. No outreach sent; no issue statuses or assignments changed by this draft.

## Jira acceptance review

Read the actual descriptions of OCPEDGE-3252–3257 in Jira on November 24, 2026. Existing state: all six To Do; parent OCPEDGE-3187 In Progress. 3249–3251 remain Closed; their closure does not establish receipt reproducibility. Do not mass-close based on source or test counts.

| Issue | Implemented increment | Acceptance gap / proposed disposition |
| --- | --- | --- |
| OCPEDGE-3252 shared controller | Immutable source/input-bound attempts, read-only adapters, deadlines, diagnostic/safe-stop/cleanup result semantics | Original description additionally requires setup/start-probes/checkpoint/assert-after/authorization and shutdown/parking lifecycle coverage. Read-only four-hook adapters alone do not close this. Keep open; distinguish controller/reporting capability from transition lifecycle orchestration. |
| OCPEDGE-3253 Virtualization | VM identity/heartbeat/restarts/data/HCO/replica/PDB/placement/role/readiness read-only checks; present/absent synthetic routes | No recorded live Virtualization transition; lifecycle hooks and live variants remain. Keep open. |
| OCPEDGE-3254 Local Storage | PV/PVC identity, affinity, data/spec read-only checks and real present-route wiring | New-node discovery/provisioning on disks disjoint from LVMS and controlled-restart comparison not qualified. Keep open. |
| OCPEDGE-3255 SR-IOV | Adapter checks, synthetic route, explicit Blocked when hardware/peer missing | Existing VF traffic continuity, new-node allocation/traffic, drain-policy variant require qualified hardware/peer. Keep open/Blocked dependency, never a pass. |
| OCPEDGE-3256 smoke batch | Credential-free injected failure/diagnostics/reporting demo and all-present synthetic route | Does not prove live setup/probes/checkpoint/shutdown or original raw evidence export. Keep open; scope offline demonstration as independently reviewable increment. |
| OCPEDGE-3257 reporting | Deterministic per-case JUnit/run manifest; preserved early failure + later platform block | Candidate for independent source/reporting acceptance, but verify all declared missing-sample/unknown-availability and producer/consumer paths before a human-authorized workflow transition. No automatic Done. |

## Independently closable launch work (prepared for Jira creation)

These are proposals, not created issue IDs or completed review assignments.

| Work | Owner | Dependency | Observable acceptance |
| --- | --- | --- | --- |
| Reviewed-status ownership | Coordinator | PR6 integration repairs; authoritative Site source | Two collector refreshes and deployment ordering cannot replace reviewed revision, limitations or evidence dates; stale/lossy writer rejected; source and packaged Worker tests pass. |
| Team review hub | Coordinator; bounded UI helper | Reviewed record | First screen purpose/status/recent/next/decision, five-operator implementation/offline/observation/qualification/evidence matrix, desktop/mobile/keyboard checked, audience unchanged. |
| Credential-free demo | Coordinator; bounded demo helper | Real shared entrypoints | Standard-library new-directory command, recorded summary vs synthetic failure/all-present visibly distinct, failure/JUnit/hash agreement, deterministic artifacts, CI runs same entrypoint. |
| First reviewer access + feedback triage | Geri selects reviewer/channel; coordinator captures feedback | Published hub/private PR | Non-owner verifies Site + repo access and explains status; authorized distribution only; actual feedback becomes case/run + impact + acceptance test + named owner + disposition. Pending until real feedback exists. |

## Launch packet — draft, not sent

The layered-operator topology project has an engineering-preview review hub. It separates implemented harness capability, recorded read-only observations, synthetic demonstrations and incomplete transition qualification. The five-minute demo runs without cluster credentials. Please answer:

1. Which observable invariant or failure condition is missing for your operator?
2. Can you distinguish transition qualification, read-only observation, synthetic demonstration and missing evidence?
3. Which one operator/case should get the next separately authorized bounded live window, and why?

Before sending: use the accepted Site version and implementation commit; confirm non-owner Site and private-repository access; Geri chooses channel/recipients. No team message or new sharing is authorized by the implementation request.

## Feedback intake

No actual feedback received in this increment. Record each real reply with case/run, question/issue, impact, proposed acceptance test, owner, disposition and source/date. Do not invent reviewers, feedback or acceptance.
