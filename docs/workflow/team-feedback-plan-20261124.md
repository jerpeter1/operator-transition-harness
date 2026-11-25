# Team review launch plan — November 24, 2026

## Outcome, not activity

By the end of today's implementation, a teammate should be able to open one existing workspace-accessible URL, understand the project's purpose and actual status in under a minute, watch or run a five-minute demonstration without AWS/cluster credentials, and leave feedback tied to a specific case or decision. This is a reviewable engineering preview, not a claim that the five-operator transition baseline is complete.

This document began as the implementation plan and retains the original full launch scope and historical planning context. It has now been reconciled against the completed implementation and authorized Jira actions recorded in the November 24 checkpoint below. Items are complete only where supported by source evidence; intended-reviewer source access, actual Slack distribution, non-owner comprehension and feedback remain pending. Coordinator/workflow configuration and the two integration repairs were foundation work; dashboard redesign, demo packaging, publication and Jira tracking were subsequently implemented, while team distribution and actual feedback remain unobserved.

## Foundation verification

The final implementation head passed 116 guarded shared/demo tests, 71 Python dashboard tests with zero skips, and 27 Node tests. The prior final-head hosted CI runs `45429376368` and `45429376532` both passed. The exact CI smoke entrypoint and report/hash/JUnit assertions pass; the injected synthetic failure remains visible. All-five-present coverage uses synthetic records; the collector keeps installed GitOps without paired evidence explicitly unavailable, rather than manufacturing a before/after pass. No new live qualification is claimed.

## What was verified while planning (historical context retained)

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

Jira was read live during planning: OCPEDGE-3187 was In Progress; 3249–3251 were Closed; 3252–3257 remained To Do despite implementation milestones. The original reconciliation instruction was to reconcile each item against its actual acceptance criteria, split implementation from live qualification where necessary, and add independently closable dashboard/demo/feedback work instead of changing every status to Done. Those proposed additions were subsequently implemented as authorized Jira actions; the current disposition is recorded in the checkpoint below.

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
| 4. Publish and invite review — integration block, target 30–45 min | Sol integrates and publishes through existing Sites workflow; user sends invitation from chat | Milestones 1–3; CI + evidence acceptance | Private source PR linked from Jira; Site audience unchanged; non-owner access check; short announcement draft with 3 questions and versioned demo; actual recipients/distribution remain unknown until independently observed |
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

Implementation: a documented `python3 lab/team_review_demo.py --output <new-directory>` entrypoint with standard-library dependencies, sanitized fixtures and deterministic outputs was delivered in the implementation branch. Existing foundation: `python3 lab/shared_operator_smoke.py --output <new-directory>` creates the synthetic reporting demonstration. Outputs include a readable static HTML report plus JSON/JUnit, with a scenario label, source revision and limitations; refuse overwrites. No remote media, credentials, cloud controls or external runtime dependencies. CI executes the same entrypoint and checks verdicts, report safety, determinism and missing/malformed inputs. Source is delivered by private PR, not ZIP upload.

Optional live work is a separate bounded window **after** integrated acceptance. It is not a prerequisite for the first team review, and does not imply authorization to install operators, change hardware or expand storage. If live infrastructure is used, preserve the smaller lab/timer and export evidence before graceful shutdown where safe.

## Feedback loop and launch packet

Use the existing Site as the front door and OCPEDGE-3187 plus focused subtasks as the action record. Avoid creating another disconnected knowledge store today. Suggested first reviewers: Gregory and one operator owner. Those names are proposals, not invitations or access grants; the user will send the invitation through Slack; actual recipients/distribution are unobserved.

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
- [ ] Private PR and authorized Jira references resolve for intended reviewers; no unrequested merge or audience expansion. PR6 remains unmerged. The repository remains personal/private, employee-wide repository access is not implemented, and intended-reviewer source access remains unconfirmed.
- [ ] At least one non-owner confirms access and can explain status correctly; if unavailable, record the check as pending, not passed.
- [ ] Feedback request distribution through Slack; the user owns sending the invitation supplied in chat; actual recipients/distribution, non-owner hub/PR comprehension and feedback are unobserved.
- **N/A for this preview release — conditional lab-use gate:** no new live window or lab use occurred. Any separately authorized future live window requires state/shutdown and evidence-export checks; historical Window15–18 missing receipts and source-alias export gaps remain.
- [x] Trial metrics recorded; unknown costs remain unknown.

## Trial measurement

Use `coordinator-trial.json` for three actual working-day entries. Record accepted deliverables with artifacts, corrective user redirections, escaped integration defects, evidence-export successes/gaps, measured model spend and measured compute runtime/cost. Do not compare raw token counters or wall-clock session spans as if they were billing. Day 1 is November24; subsequent dates are filled only when work occurs. After day3 compare results and supervision burden before retaining or revising the coordinator assignment.

## Requirement-level completion audit

This audit reconciles the original launch plan to the current source evidence without converting implementation into live qualification or outreach success.

| Requirement | Current disposition | Source evidence | Remaining user-owned gate |
| --- | --- | --- | --- |
| Foundation integration and regression evidence | Implemented in private PR6; not merged | Code commit `9a4deae`, prior checkpoint `1586893`, docs commit `6559791`; CI `45429376368` and `45429376532` passed | Intended non-owner reviewers must confirm private-repository access and review/merge decisions |
| Review hub and protected review data | Implemented and published on existing Site | Site version54 with existing `workspace_all` audience; reviewrevision2 survived scheduled publications at `15:42:38.854522` and `15:44:57.616862` UTC | Non-owner access and comprehension remain unconfirmed |
| Credential-free five-minute demo | Implemented as an offline, sanitized reproducible entrypoint | `lab/team_review_demo.py`; 116 guarded shared/demo tests; 71 Python tests, zero skips;27 Node tests | Non-owner review and actual team feedback remain pending |
| Jira action record | Authorized posting completed | Red Hat Employee–restricted milestone comment on existing parent OCPEDGE-3187; children OCPEDGE-3267–3270 created ToDo/unassigned with equally restricted acceptance comments | Ownership, review disposition and closure decisions remain with users |
| Repository access | User decision received: do not transfer the repository | Private personal-owned repository retained; no transfer, public fallback or write-grant fallback; employee-wide access not implemented | Intended reviewer source access remains unconfirmed; this original gate is not waived by the no-transfer decision |
| Team distribution and feedback | Not completed | Geri owns sending the Slack invitation supplied in chat; actual recipients/distribution and reply evidence remain unknown | Capture actual distribution, non-owner hub/PR comprehension and feedback; do not infer that outreach did or did not reach reviewers |
| New live qualification and evidence export | Not run; conditional release checklist is N/A | No new live window or lab use; historical Window15–18 receipt-body and source-alias gaps retained | Any future live window requires its own authorization, shutdown and export checks |
| Trial cost accounting | Unknown | No measured model or compute cost is available | Record actual costs if later measured; do not claim savings |

## Implementation checkpoint — November 24, 2026, engineering preview published

Milestones1–3 are owner-accepted within preview scope. Private PR6 code commit `9a4deae` is pushed, not merged; prior checkpoint `1586893` and documentation commit `6559791` are also pushed on that private, unmerged PR. The prior final-head CI runs `45429376368` and `45429376532` passed. The earlier dashboard CI `45424925032` failure is preserved as a historical repair record: legacy monitor tests relied on external workspace files; seven synthetic, repository-local fixtures and an isolated-checkout check resolved it without weakening negative assertions. Final local dashboard suite:71 Python tests, zero skips;27 Node source/renderer/packaged tests. Shared/demo suite:116 unique guarded tests.

Historical Site version54 was recorded as deployed with source `89474870b0d14208e6c4b31e731bfd7837e32d25`; the existing `workspace_all` audience and access-policy revision2 were unchanged for that publication. Site55 was subsequently deployed successfully; see the current no-transfer follow-up receipt below. First engineering-preview publication occurred November24 at15:36:05.682029UTC (version53). Reviewrevision2 corrects publication metadata to that verified time; original review/run evidence dates and verdicts are unchanged. Owner desktop/mobile/keyboard/browser and demo entrypoint checks performed; this is not a non-owner access check.

The final reviewrevision2 survived two actual scheduled collector publications at `15:42:38.854522` and `15:44:57.616862` UTC, with independent hosted readbacks after redeployment. Credential/configuration/permission/cadence hashes unchanged. No live lab window, timer action or new transition qualification occurred; therefore no new live evidence-export requirement arose for this release. Historical Window15–18 receipt-body and absence-source-alias export gaps remain explicit, not repaired by this preview.

Authorized Jira actions are now complete for the posted tracking set. A Red Hat Employee–restricted milestone comment was posted on existing parent OCPEDGE-3187; the parent issue itself was not made restricted. Children OCPEDGE-3267 (ownership), OCPEDGE-3268 (hub), OCPEDGE-3269 (demo) and OCPEDGE-3270 (access/feedback) were created as ToDo and unassigned, with restricted acceptance comments. Their generic titles remain under the same parent and project security level; no security setting was changed.

Milestone4 remains partial: source, Site and Jira tracking are delivered, but reviewer-access and outreach gates are not closed. The user decided, “Don't bother transferring it.” The repository therefore remains personal/private; no transfer, public fallback or write-grant fallback is authorized, and Red Hat Employee-wide access is not implemented. Intended-reviewer source access remains unconfirmed, so the original source-access gate is not waived by inference. Geri owns sending the Slack invitation supplied in chat, but actual recipients/distribution, non-owner hub/PR comprehension and feedback are unknown. Milestone5 is therefore not complete: no actual feedback has been observed or invented.

Remaining unchecked checklist items are genuine gates, not implied passes. Trial day1 was updated; costs and comparative savings remain unknown. The original full launch goal remains active, including intended reviewer access, user-owned distribution and real feedback triage. New live transition work remains separately authorized and is not a prerequisite for this preview launch.

CI follow-up: both runs for documentation checkpoint `65597914fa9e6eb100de5ab7b521c6137b01dac7` completed successfully: dashboard **45432058505**, shared/demo **45432058372**. Later documentation checkpoint `538a5c6` also completed successfully: dashboard **45432791714**, shared/demo **45432791439**. Executable code commit `9a4deae` remains unchanged. CI success does not establish intended-reviewer access, non-owner comprehension or feedback.


## No-transfer follow-up publication — November 24, 2026

Site **version55**, source `a7049a37a4d90a1cdbb40b444f91501b49709a0f`, deployment `appgdep_6b05b70cb5948191b06cedfe6af83c83` succeeded at **16:11:02.834344 UTC**. Reviewrevision3 records the no-transfer decision, completed Jira tracking, user-owned Slack invitation and feedback link OCPEDGE-3270. Existing workspace_all audience unchanged. First publication timestamp, recorded runs, limitations, coverage and demo digest unchanged. Local checks:71 Python tests, zero skips;28 Node tests. One initial UI test failed because it expected the former parent feedback URL; updated to assert the exact new3270 URL and added explicit no-transfer/distribution-unobserved rendering assertions. Scheduled-refresh and owner-browser follow-up are recorded separately; no non-owner acceptance inferred. A current read of3270 showed only the coordinator-authored acceptance comment and no reviewer reply.
