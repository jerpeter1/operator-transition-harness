# Project working rules

- Read CURRENT-STATE.md first when present. Consult historical handoffs only for a specific unresolved question. Verify live state before relying on checkpoints.
- Use GPT-6.2 Sol Medium as the default coordinator and integration owner for a three-working-day trial starting November 24, 2026; count actual project workdays, not calendar days. Use GLM 5.3 for bounded planning, analysis, and implementation with explicit acceptance criteria; DeepSeek V4.1 Flash for mechanical checks and focused parallel tasks; Muse Spark Open for code-heavy helpers; GPT-6.2 Astra Low only for a named difficult decision or stalled-progress review. Do not silently change the active chat model; project configuration sets defaults, while explicit chat selections must be verified separately.
- Use up to six concurrent helpers for genuinely independent work; prefer two to four with disjoint write scopes. Avoid nested delegation. The coordinator owns critical-path integration and live mutations; helpers do not independently operate the lab.
- Give helpers fresh, focused context when supported: task, relevant paths, constraints and expected result. Request concise findings with file references. Do not copy the whole chat or full logs.
- Use deterministic scripts for waiting, polling and extraction. Do not spend LLM turns reconsidering unchanged state. Batch independent reads and keep raw evidence private.
- Run meaningful checks after changes; repeat only for changed inputs, failures or new concerns. Avoid duplicate reviews and broad benchmarks.
- Maintain a small milestone checkpoint with observations, completed work, blockers and next action. Never include credentials. Escalate a focused question after an unproductive approach instead of retrying broadly.
- Deliver source through private GitHub PRs linked from Jira; no ZIP uploads.
- Post non-final progress updates to Jira and the dashboard at meaningful milestones or long-running waits; never present partial evidence as final qualification. Record the update cadence and audience explicitly.
- Near the midpoint of a workday, if substantial progress toward the day’s goals has not been made, use GPT-6.2 Astra Low to re-evaluate progress and strategy before continuing. Record the decision and next action in the checkpoint. Preserve credentials, permissions and unrelated settings. Merge only when requested.
- Preserve the smaller lab and auto-stop timer. Stop idle compute when work ends, but do not interrupt active installation for a quiet status check. Record interventions separately from baseline results. Claim cost savings only when measured.

## Delivery and feedback workflow

- Begin each workday with independently closable outcomes, named owners, dependencies, and observable acceptance criteria against the real project objective. Include a team-reviewable increment; do not substitute a small contract-only milestone for a full-day delivery objective.
- Require integrated-path checks before completion: exercise present and absent operator routes, changed producer/consumer contracts, real entrypoints, and failure/cleanup paths. Passing component tests or a large test count alone is not acceptance.
- Separate implemented capability, synthetic demonstration, recorded live observation, and live transition qualification. Label evidence dates, scope, missing data, interventions, and Not run/Blocked states; never turn missing evidence into a pass.
- Before closing a live window, export and independently verify required receipt bodies, manifests, and sanitized demo artifacts where safe. Safety shutdown takes priority; explicitly record any export gap rather than claiming complete evidence.
- Persist each helper's changed paths, patch/commit reference, checks, findings and disposition before closing it. Keep raw logs and credentials private.
- Report meaningful progress and decision points without prompting. Batch Jira/dashboard updates at milestones or a bounded long-running update, not every small patch. State the audience; preserve existing access and never message a team channel or widen sharing without authorization.
- Demo the project through a sanitized, reproducible entrypoint with no credentials or cloud mutation. Keep recorded replay, synthetic failure injection, and live execution visibly separate; provide a short script and specific feedback questions.
- Track the three-workday trial by accepted deliverables, user redirections, escaped integration defects, evidence-export completeness, and actual model/compute cost when measured. Use unknown for missing cost data; review after the third active workday rather than assuming savings.
