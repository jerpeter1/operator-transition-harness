# Team review hub

This checkout was retrieved from the existing hosted Site version 51 (source `fa5b6c4`) on November 24, 2026, without overwriting the older dirty local dashboard checkout. Its audience remains **workspace_all**. Site access does not imply access to the private GitHub source repository.

## Data ownership

- `dist/review.json` is the sanitized reviewed project record. A positive monotonic review revision binds its purpose, milestones, evidence dates, limitations, coverage, demo and feedback questions. Same-revision content changes are rejected. Change the revision for a subsequent reviewed milestone.
- `auto_update.py` is the observational writer. It reads the effective hosted review before upload, preserves the newest reviewed revision and never uses host freshness as project-evidence freshness. Its two-minute cadence and existing authentication are unchanged.
- `worker/handler.mjs` validates the same contract, overlays the effective reviewed record on old stored snapshots, rejects lossy/stale review writes and preserves the authenticated writer boundary. A newer reviewed record persists through the next accepted collector upload; a rollback must not be treated as permission to regress it.
- `published_at`, `reviewed_at`, each run's `observed_at`, host `observed_at`, and Jira `observed_at` are independent. Null observation time means unavailable, not now. The November19 milestone timestamp is not an individual sample time.
- Historical exploratory LVMS closure is not reproducible qualification: Window15–18 final receipt bodies are unavailable. The November19 read-only continuity observation does not repair that gap.

## Local verification

```sh
python3 -m unittest discover -s tests -p 'test_*.py' -q
python3 scripts/build-worker.py
node --test tests/worker.test.mjs tests/refresh.test.cjs tests/built-worker.test.mjs
```

The packaging test imports the actual generated Worker, exercises the real fetch handler, rejects an old writer, performs two observational refreshes, advances the bundled reviewed milestone and retains it across a rollback after persistence. Tests use only local fake storage/tokens; no cloud or cluster is used.

## Demo provenance

The canonical demo source is `lab/team_review_demo.py` in private PR6. Generate its deterministic report into a **new** directory, then copy only the sanitized generated artifact tree into `dist/demo/` before building. The hosted button opens that precomputed report; it does not run Python in a browser or launch the lab. The command and source PR explain how reviewers reproduce it locally.

The recorded summary, synthetic injected failure and synthetic all-present route are visibly distinct. Intentional overall **Failed** is retained for the injected-failure scenario. Neither synthetic pass nor expected demonstration failure is a live transition verdict.

## Publication and review gates

Publish only from tested source through the existing Sites source workflow. Preserve credentials, Site identity and audience. GitHub delivery is a private PR, never a source ZIP upload; no automatic merge.

No team announcement, reviewer assignment or access grant is part of publication. Non-owner Site/repository access and feedback must be confirmed by a real reviewer. Feedback intake records case/run, impact, proposed acceptance test, owner and disposition. Empty intake is not received feedback.
