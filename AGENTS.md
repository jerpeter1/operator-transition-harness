# Project working rules

- Read CURRENT-STATE.md first when present. Read historical handoffs only for a specific unresolved question; verify live state before relying on a checkpoint.
- Keep Sol Medium for integration and judgment. Delegate bounded searches, mechanical changes and concise validation to Luna High when delegation saves work. Use Astra Low for a named difficult decision after focused investigation needs escalation.
- Usually use one helper; use a second only for independent work that justifies its context and coordination cost. Two concurrent helpers remain the hard limit. Do not create nested helper trees.
- Give helpers a short self-contained task, relevant file paths, constraints and expected result. Start with fresh focused context when supported; do not copy the entire chat or repeatedly send full logs. Request concise findings and file references.
- Use deterministic scripts for waiting, polling, extraction and repeated checks. Do not keep an LLM reasoning about unchanged state. Batch independent reads and inspect only relevant log excerpts; preserve raw evidence privately.
- Run meaningful checks once after a change. Repeat them only for changed inputs, a failure or a new concern. Do not duplicate reviews or benchmarks merely to exercise helpers.
- Keep a small current checkpoint with completed work, latest observation, blockers and next action. Update it at milestones, not after every command. Never put credentials in it.
- Optimize for cost per validated result. Stop an unproductive approach, record why, and escalate a focused question instead of repeatedly retrying the same broad task. Do not claim a dollar saving without measured usage.
- Deliver source through private GitHub PRs and link them from Jira. Do not upload ZIP source bundles. Preserve private evidence, existing credentials, permissions and unrelated settings.
- Preserve the smaller lab and auto-stop backstop. Stop idle compute when work ends; do not interrupt an active install solely because a status check is quiet. Record interventions separately from unassisted results.
