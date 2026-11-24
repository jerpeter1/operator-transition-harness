# Team review launch plan — November 24, 2026

## Outcome, not activity

By the end of today's implementation, a teammate should be able to open one existing workspace-accessible URL, understand the project's purpose and actual status in under a minute, watch or run a five-minute demonstration without AWS/cluster credentials, and leave feedback tied to a specific case or decision. This is a reviewable engineering preview, not a claim that the five-operator transition baseline is complete.

This document is the implementation plan. Items below are not complete merely because they are planned. Coordinator/workflow configuration and the two integration repairs are the foundation work in this change; dashboard redesign, demo packaging and team distribution remain execution milestones unless separately recorded as accepted.

## Foundation verification

The implementation branch passes 110 shared-harness tests and 14 producer/consumer checks under the network/subprocess guard. The full eight-test transport suite also passes locally (it includes local Bash/OpenSSH configuration-parser checks, not remote connections). The exact CI smoke entrypoint and report/hash/JUnit assertions pass; the injected synthetic failure remains visible. Hosted CI is confirmed separately in the PR. All-five-present coverage uses synthetic records; the collector keeps installed GitOps without paired evidence explicitly unavailable, rather than manufacturing a before/after pass. No new live qualification is claimed.

## What was verified while planning

- Hosted Site `appgprj_6aeb57771be0819188053f2d4b42bebb`, version 51, is active with `workspace_all` access. Preserve that audience. It does not establish that any particular teammate can access the Site or the private GitHub repository; a non-owner check is required.
- At approximately 09:20 EST on November 24 the rendered page had a fresh November 24 generation/host timestamp, but the main project-evidence stamp was November 11 and the prominent "Current attempt" described November 12 GitOps work. It contained multiple historical sections before the latest overall project state, a 3/8 planning-deliverables metric, no demo entrypoint, and no focused feedback path.
- Its LVMS card said the operator goal was complete without exposing the final Window15–18 receipt-body limitation. The final recorded disposition is exploratory closure with qualification reproducibility UNVERIFIABLE. New November19 continuity evidence must not retroactively replace those missing receipts.
- November19 shared live observation was read-only: LVMS Passed, SR-IOV Blocked, GitOps/Virtualization/Local Storage Not run. This is distinct from earlier GitOps transition evidence and is not a five-operator transition pass.
- Current work uses private stacked PRs. Reviewers must see the dependency chain and scope; no merges are authorized by this plan.

## Concrete dashboard repair scope discovered in the audit

The active local updater reconstructs a full status document from an old local `dist/status.json` every 120 seconds; it refreshes host/observational fields but carries forward old project narrative. The inspected worker source stores whole-document PUTs and serves stored status ahead of bundled assets. A UI-only redeploy therefore cannot be assumed to fix the displayed status, and a one-off curated status write can be superseded by the next collector upload. The rendered page and the updater's saved last-published receipt agree on the stale narrative; the deployed worker source still needs to be retrieved through the Sites source workflow before editing.

First implementation files in the authoritative dashboard checkout:

- `auto_update.py`: isolate collector-owned fields and preserve reviewed revision/limitations.
- `worker/handler.mjs`: validate the same contract as the client; reject regressive/lossy updates; preserve authentication and URL validation.
- `monitor.py`: stop presenting old terminal GitOps runs as an active attempt; preserve original observation date.
- `lvms_summary.py` and the approved local LVMS summary: carry evidence completeness and the unavailable-receipt disposition.
- `dist/app.js`, `dist/index.html`, `dist/style.css`: new hierarchy and demo/feedback entrypoints; no generic green completion state.
- `scripts/build-worker.py`: regenerate embedded assets from the same tested commit; validate the built worker as well as source.
- Regression suites: `test_auto_update.py`, `test_monitor.py`, `test_lvms_summary.py`, `worker.test.mjs`, `refresh.test.cjs`. Add two successive collector refreshes after a reviewed milestone, an old-schema writer, and a deploy/refresh sequence to prove the newer reviewed state survives.

Preserve unrelated local edits; local Site checkouts are not automatically the latest hosted source. Retrieve the existing version51 source via the supported Site workflow, inspect the pending report-URL security patch, and bring forward only reviewed changes. Do not disable the updater, erase stored status, or weaken authentication as a shortcut.

Jira was read live during planning: OCPEDGE-3187 is In Progress; 3249–3251 are Closed; 3252–3257 remain To Do despite implementation milestones. Reconcile each against its actual acceptance criteria, split implementation from live qualification where necessary, and add independently closable dashboard/demo/feedback work instead of changing every status to Done. Proposed additions: reviewed-status data contract, team review hub, credential-free demo, and first feedback triage. Creating those items and assigning reviewers is an implementation step, not a claim this plan already performed it.

## Working model and responsibilities

- **Sol Medium — coordinator/integration owner:** scope, dependency order, acceptance, authoritative evidence and live mutation decisions. Three actual project-working-day trial beginning today; no assumed calendar end date.
- **Muse — bounded implementation:** disjoint harness, dashboard and demo patches. No independent cluster mutation.
- **DeepSeek — bounded verification/data preparation:** schema checks, link checks, fixture validation and targeted tests.
- **GLM — bounded analysis/planning:** specific alternatives or a constrained implementation, with acceptance criteria; not the sole final acceptance authority.
- **Astra Low — escalation only:** named hard decision or midpoint review if measurable progress stalls.
- Prefer 2–4 independent workers, maximum 6. Persist each worker's patch/checks/disposition. Do not keep agents busy with work that does not advance an outcome.

## Today's implementation sequence

Timeboxes below are planning limits after kickoff, not measured effort or promises. Acceptance is based on results, not elapsed time. A failed block gets a specific changed hypothesis and regression test before retrying.

| Milestone | Work and owner | Dependencies | Acceptance / review artifact |
| --- | --- | --- | --- |
| 0. Trustworthy foundation — this change | Sol integrates two Muse repairs; project-only model defaults and consistent instructions | Existing clean harness branch and private PR base | Present/absent paths execute correctly; redacted transport receipts work with downstream evidence validators; focused and integrated CI green; private PR; no security regression |
| 1. Authoritative review data — first implementation block, target 45–60 min | Sol defines reviewed project record; worker updates collector/worker boundary and tests | Milestone 0; read current hosted source, not stale local copies | A refreshed host observation cannot replace a reviewed verdict or project milestone; original evidence dates remain visible; missing-receipt caveat and November19 scope shown; reload/redeploy tests pass |
| 2. Review hub preview — parallel UI block, target 60–90 min | Muse builds against the agreed data contract; Sol reviews hierarchy | Stable contract from milestone 1; existing Site source | First screen answers purpose, status, recent change, next action, and feedback needed; case-level matrix; one primary demo button; historical detail behind links; desktop/mobile/keyboard check |
| 3. Reproducible demo — parallel with hub, target 60–90 min | Separate worker implements wrapper/fixtures/runbook; DeepSeek verifies | Milestone 0; no shared UI write scope | One documented standard-library command runs without credentials/network; deterministic sanitized report; recorded and synthetic modes visibly distinct; failure injection demonstrably fails; fresh-directory rerun works |
| 4. Publish and invite review — integration block, target 30–45 min | Sol integrates and publishes through existing Sites workflow; Geri chooses distribution channel/recipients | Milestones 1–3; CI + evidence acceptance | Private source PR linked from Jira; Site audience unchanged; non-owner access check; short announcement draft with 3 questions and versioned demo; send only after channel/recipient authorization |
| 5. Feedback to action — remainder of day | Sol/Geri triage actual replies | Team distribution completed | Feedback attached to specific cases/decisions, converted into bounded Jira work with owners and acceptance criteria; distinguish received feedback from requested feedback |

**First team-feedback checkpoint:** show the review-hub preview as soon as the first coherent demo and accurate summary exist. Do not wait for all operators, live hardware, perfect visual polish or a full regression baseline. If there is no substantive artifact by the workday midpoint, apply the existing named Astra Low strategy review rule.

## Proposed dashboard: a review hub, not a monitoring dump

Navigation: **Overview · Demo · Coverage & evidence · Decisions · History**.

### First screen (the 60-second read)

1. **Why this exists:** "Can layered operators and their workloads survive an OpenShift SNO-to-three-node topology transition? We are building a repeatable harness that preserves failures, evidence and intervention history."
2. **Overall state:** "Engineering preview — shared harness implemented; full five-operator transition baseline incomplete." Do not use a single green "complete" badge.
3. **What changed:** three dated, reviewable increments linked to their private PR and evidence summary. Separate source-ready/CI-verified from live-qualified.
4. **Now / next / blocked:** one active outcome, next integration step, and genuine dependencies. Lab stopped is operational state, not inherently a project blocker.
5. Primary action **Run the demo**; secondary action **Give feedback**. Show demo type and last evidence date before activation.
6. **Decision needed:** one concrete question requiring operator-owner input rather than a generic comment box.

### Coverage matrix

Rows: GitOps, LVMS, Virtualization, Local Storage, SR-IOV. Columns: implementation, offline integration, dated live observation, transition qualification, evidence completeness, next gap. Each cell has a human-readable state and evidence link. Separate case/run identities prevent a later read-only pass from replacing an earlier failed or unavailable transition result. Unknown, Blocked, Not run, and unverified remain distinct.

Do not sum unit tests, Jira closures, observations and transition passes into one completion percentage. A progress numerator is valid only with an explicit stable denominator and scope.

### Evidence and history

Expand-on-demand run details: source commit, scenario, observed time, result, what was actually exercised, intervention, evidence completeness, limitations, and sanitized report. Raw credentials, unrestricted logs, host connection details and private evidence paths never enter browser assets. Move old infrastructure snapshots, cost calculator and provenance detail out of the default reading path. Cost remains an estimate unless connected to actual measured spend.

### Freshness and data ownership

Maintain separately: `published_at`, `reviewed_at`, `observed_at` per run, `host_observed_at`, and `jira_observed_at`. Updating one must not refresh the others. The reviewed milestone/verdict record has a monotonic revision and provenance; the background collector owns only explicitly allowlisted observational fields. Reject an update that silently drops reviewed fields, evidence limitations or a newer review revision. Test old and new payloads plus collector refresh/redeployment ordering.

No new database or auth system is necessary for today's preview. Use static sanitized review data and the existing authenticated Site; Jira remains the feedback/action system. Preserve the worker's authenticated writer, existing audience, current auto-stop behavior and unrelated settings.

## Five-minute demo contract

The demo must work while the lab is stopped. It must not launch cloud resources, perform a transition, or replay historical mutations.

1. **0:00–0:45 — explain the question and limits.** Show five operators and the difference between implementation, observation and qualification.
2. **0:45–2:00 — recorded evidence walkthrough.** Replay a sanitized, dated November19 summary: LVMS continuity observed; three operators Not run; SR-IOV Blocked. Explain why this is not a full transition pass. Allow opening the corresponding source-bound result and a small readable evidence excerpt.
3. **2:00–3:30 — synthetic failure demonstration.** Run the existing offline shared-operator smoke through a friendly wrapper. Label it SYNTHETIC throughout. Show that a workload failure survives a later platform block and that JUnit/reporting agree. The expected overall Failed is the demonstration succeeding, not a hidden green pass.
4. **3:30–4:15 — capability wiring demonstration.** Use compact synthetic all-present records to show all five real adapters are reached; never label that live qualification.
5. **4:15–5:00 — request a decision.** Show the remaining coverage and the three review questions below.

Implementation: add a documented `python3 lab/team_review_demo.py --output <new-directory>` entrypoint with standard-library dependencies, sanitized fixtures and deterministic outputs. The exact command is planned, not yet delivered. Existing foundation: `python3 lab/shared_operator_smoke.py --output <new-directory>` creates the synthetic reporting demonstration today. Outputs include a readable static HTML report plus JSON/JUnit, with a scenario label, source revision and limitations; refuse overwrites. No remote media, credentials, cloud controls or external runtime dependencies. CI executes the same entrypoint and checks verdicts, report safety, determinism and missing/malformed inputs. Source is delivered by private PR, not ZIP upload.

Optional live work is a separate bounded window **after** integrated acceptance. It is not a prerequisite for the first team review, and does not imply authorization to install operators, change hardware or expand storage. If live infrastructure is used, preserve the smaller lab/timer and export evidence before graceful shutdown where safe.

## Feedback loop and launch packet

Use the existing Site as the front door and OCPEDGE-3187 plus focused subtasks as the action record. Avoid creating another disconnected knowledge store today. Suggested first reviewers: Gregory and one operator owner selected by Geri; those names are proposals, not invitations or access grants.

Three questions:

1. **Acceptance:** Which observable invariant or failure condition is missing before you would trust your operator's topology-transition result?
2. **Evidence:** Can you distinguish a real transition pass, a read-only observation, a synthetic demonstration and missing evidence without asking the author?
3. **Priority:** Which one remaining operator/case should receive the next bounded live window, and why?

Each feedback item records case/run, question or observed issue, impact, proposed acceptance test, owner, and disposition. Do not mark a Jira item complete because code exists when its declared acceptance requires live evidence.

### Announcement draft — do not send automatically

> The layered-operator topology project is ready for an engineering-preview review. The review hub summarizes what is implemented, what has actually been observed, and the remaining qualification gaps. A five-minute demo shows the recorded LVMS continuity result and a clearly labeled synthetic failure/reporting scenario; it does not claim a complete five-operator transition baseline. Please review the acceptance criteria, clarity of the evidence labels, and which case should run next. Links: [existing dashboard](https://operator-lab-progress.red-hat-ente-1378.chatgpt.site/), [OCPEDGE-3187](https://redhat.atlassian.net/browse/OCPEDGE-3187), and the implementation PR linked there.

Before sending: replace preview claims with actually accepted milestones, verify the demo link and non-owner access, confirm channel/recipients, and state the reviewed source revision. This plan does not authorize sending a message or widening access.

## End-of-day acceptance checklist

- [x] One URL gives a correct 60-second overview and explicit incomplete baseline.
- [x] Current milestones survive background refresh and redeploy; evidence timestamps are not laundered by a fresh host heartbeat.
- [x] Five-operator matrix separates implementation, observation, transition and evidence completeness.
- [x] Five-minute demo works without lab access and labels synthetic/recorded data throughout.
- [x] New present-route and producer/consumer regressions run in CI.
- [ ] Private PR and Jira references resolve for intended reviewers; no unrequested merge or audience expansion.
- [ ] At least one non-owner confirms access and can explain status correctly; if unavailable, record the check as pending, not passed.
- [ ] Feedback request is distributed only after authorization; actual feedback and next actions are captured distinctly from outreach.
- [ ] Lab state is checked if used and idle compute stopped; required evidence exports checked.
- [x] Trial metrics recorded; unknown costs remain unknown.

## Trial measurement

Use `coordinator-trial.json` for three actual working-day entries. Record accepted deliverables with artifacts, corrective user redirections, escaped integration defects, evidence-export successes/gaps, measured model spend and measured compute runtime/cost. Do not compare raw token counters or wall-clock session spans as if they were billing. Day 1 is November24; subsequent dates are filled only when work occurs. After day3 compare results and supervision burden before retaining or revising the coordinator assignment.


## Implementation checkpoint — November 24, 2026, engineering preview published

Milestones1–3 are owner-accepted within preview scope. Private PR6 code commit `9a4deae` is pushed, not merged. Final dashboard CI `45427920544` and shared/demo CI `45427920471` passed. The earlier dashboard CI `45424925032` failure is preserved: legacy monitor tests relied on external workspace files; seven synthetic, repository-local fixtures and an isolated-checkout check resolved it without weakening negative assertions. Final local dashboard suite:71 Python tests, zero skips;27 Node source/renderer/packaged tests. Shared/demo suite:116 unique guarded tests.

Existing Site version54 is deployed, source `89474870b0d14208e6c4b31e731bfd7837e32d25`; workspace_all audience and access-policy revision2 unchanged. First engineering-preview publication occurred November24 at15:36:05.682029UTC (version53). Reviewrevision2 corrects publication metadata to that verified time; original review/run evidence dates and verdicts are unchanged. Owner desktop/mobile/keyboard/browser and demo entrypoint checks performed; this is not a non-owner access check.

The final reviewed record survived two actual scheduled collector publications and independent hosted readbacks after redeployment. Credential/configuration/permission/cadence hashes unchanged. No live lab window, timer action or new transition qualification; therefore no new live evidence-export requirement arose. Historical Window15–18 receipt-body and absence-source-alias export gaps remain explicit, not repaired by this preview.

Milestone4 is partial: source and Site published, but non-owner Site/private-repository access, action-time confirmation for Jira UI submissions and authorized recipients/channel remain pending. Milestone5 is not started: no actual feedback received or invented. Native Atlassian integration is disabled by administrator; Jira descriptions were read in browser and reconciliation/launch-work proposals prepared. No new Jira comment, subtask, issue closure, access grant or team announcement was submitted in this increment. The existing Jira comment already links PR6.

Remaining unchecked checklist items are genuine gates, not implied passes. Trial day1 updated; costs and comparative savings remain unknown. Full launch goal remains active.
