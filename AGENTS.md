# Project working rules

- Read CURRENT-STATE.md first when present. Consult historical handoffs only for a specific unresolved question. Verify live state before relying on checkpoints.
- Use GLM 5.3 as the default planner/coordinator. Use DeepSeek V4.1 Flash for most bounded parallel subagents and mechanical checks; Muse Spark Open for code-heavy subagents; GPT-6.1 Sol Medium for integration and judgment; GPT-6 Astra Low only for a named difficult decision requiring escalation; GPT-6 Luna High for routine extraction or summaries.
- Use up to six concurrent helpers for genuinely independent work; prefer two to four unless the task clearly justifies more. Avoid nested delegation.
- Give helpers fresh, focused context when supported: task, relevant paths, constraints and expected result. Request concise findings with file references. Do not copy the whole chat or full logs.
- Use deterministic scripts for waiting, polling and extraction. Do not spend LLM turns reconsidering unchanged state. Batch independent reads and keep raw evidence private.
- Run meaningful checks after changes; repeat only for changed inputs, failures or new concerns. Avoid duplicate reviews and broad benchmarks.
- Maintain a small milestone checkpoint with observations, completed work, blockers and next action. Never include credentials. Escalate a focused question after an unproductive approach instead of retrying broadly.
- Deliver source through private GitHub PRs linked from Jira; no ZIP uploads. Preserve credentials, permissions and unrelated settings. Merge only when requested.
- Preserve the smaller lab and auto-stop timer. Stop idle compute when work ends, but do not interrupt active installation for a quiet status check. Record interventions separately from baseline results. Claim cost savings only when measured.
- Update Jira OCPEDGE-3187 and the hosted dashboard at meaningful milestones and periodically during active work. If Jira write permission is unavailable, record that limitation in the checkpoint instead of retrying indefinitely.
- About halfway through a workday, if substantial progress has not been made toward that day’s goals, use Astra Low to re-evaluate progress and strategy, then record the resulting decision and next action in the checkpoint.
