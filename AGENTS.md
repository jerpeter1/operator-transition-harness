# Project working rules

- Read CURRENT-STATE.md first when present. Consult historical handoffs only for a specific unresolved question. Verify live state before relying on checkpoints.
- Use Sol Medium for integration and judgment; Luna High for bounded searches, mechanical work and focused checks; Astra Low for a named difficult decision requiring escalation.
- Normally use one helper. Use a second only for independent work that justifies the overhead; two concurrent helpers is the ceiling. Avoid nested delegation.
- Give helpers fresh, focused context when supported: task, relevant paths, constraints and expected result. Request concise findings with file references. Do not copy the whole chat or full logs.
- Use deterministic scripts for waiting, polling and extraction. Do not spend LLM turns reconsidering unchanged state. Batch independent reads and keep raw evidence private.
- Run meaningful checks after changes; repeat only for changed inputs, failures or new concerns. Avoid duplicate reviews and broad benchmarks.
- Maintain a small milestone checkpoint with observations, completed work, blockers and next action. Never include credentials. Escalate a focused question after an unproductive approach instead of retrying broadly.
- Deliver source through private GitHub PRs linked from Jira; no ZIP uploads.
- Post non-final progress updates to Jira and the dashboard at meaningful milestones or long-running waits; never present partial evidence as final qualification. Record the update cadence and audience explicitly.
- Near the midpoint of a workday, if substantial progress toward the day’s goals has not been made, use GPT-6 Astra Low to re-evaluate progress and strategy before continuing. Record the decision and next action in the checkpoint. Preserve credentials, permissions and unrelated settings. Merge only when requested.
- Preserve the smaller lab and auto-stop timer. Stop idle compute when work ends, but do not interrupt active installation for a quiet status check. Record interventions separately from baseline results. Claim cost savings only when measured.
