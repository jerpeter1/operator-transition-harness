# Team Review Demo

One-command, credential-free, offline reproducible demo.

```bash
python3 lab/team_review_demo.py --output NEWDIR
```

`NEWDIR` must not already exist; tool refuses overwrite. Run uses relative asset links so Site `dist/demo` relocation works.

## What it shows

1. **Recorded — 2026-11-19** — re-export of sanitized `lab/team_review_fixtures/recorded_result.json` (copied from live-report/result.json, `validate_result`+sensitive scan, preserved attempt_id `shared-live-20261119-attempt-001` controller_revision `7dcf5699c494` attempt_digest `37e3f4bfbeee`). LVMS **Passed**, SR-IOV **Blocked**, 3 Not run. Overall **Blocked**. Canonical result_sha256 `7883295793ea28c25fe65d799d960156ef6e68f6134a1a9296349dc6d4192891` vs disk bytes `be5d6a9a9c9534fdcb011f991a6494089761317ce6792800a9b80a81af40de44` preserved from the original result. A historical independent private-inventory check recorded November 24 at 15:00:31 UTC verified all 12 original manifested file hashes. This demo does not recheck or distribute those private files; it includes a clearly attributed sanitized verification summary and verifies the new re-export files. Capture `2026-11-19T18:07:25Z` mode offline runtime_allowed false — read-only replay, not live transition. NOT transition qualification.
2. **Synthetic Smoke** — `lab/shared_operator_smoke.py` synthetic GitOps failure, preserved after platform block (Failed→Blocked).
3. **All-Present Wiring** — via `shared_operator_live_attempt` present selector (not direct adapter dict), all 5 Passed using SYNTHETIC inputs and a distinct synthetic attempt identity. No live qualification.
4. **Shared Lifecycle Sequencer** — runs the real offline `shared_operator_lifecycle` entrypoint for all seven scenarios: `all-present`, `mixed`, `transition-fails`, `stop-fails`, `park`, `missing-probe`, and `witnessed-local`. The demo exposes each scenario’s overall, operation, evidence, safety, and cleanup outcome and links to its lifecycle manifest. These are synthetic sequencer demonstrations, not runtime actions or live qualification.

Evidence completeness: original LVMS Complete for read-only scope; demo export completeness unavailable original private raw receipts. Window15-18 receipt bodies unavailable → UNVERIFIABLE. Original source-alias export gap: two absence aliases were not exported separately; their bytes were stored once under a shared source role. This demo re-exports the result, not the original private source/input tree.

## Outputs (deterministic, sanitized)

`index.html` (viewport, overflow pre-wrap, relative links, LVMS excerpt `10,554 files 2,627,820 bytes fd00ebe1…` sanitized, 5-min script + 3 questions), `summary.json`, `junit.xml`, `recorded/|synthetic-smoke/|all-present/` each with result/junit/manifest, and `lifecycle/<scenario>/` with the real sequencer’s execution plan, phase receipts, safety evidence, observation export where available, and lifecycle manifest.

## Entrypoints

Real adapters via smoke + live_attempt, plus the real offline lifecycle sequencer; no network.

## Testing

CI guarded: `python3 ../.github/scripts/run_offline_unittest.py` + `python3 team_review_demo.py --output NEWDIR` deterministic.
