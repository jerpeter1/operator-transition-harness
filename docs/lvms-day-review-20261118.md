# LVMS day review — November 18, 2026

## Scope

This review covers the LVMS work completed on November 18, 2026, especially the Window14–Window18 sequence and the final Window18 cleanup. It is a process review, not a new runtime qualification claim.

## Main finding

The next run should start only after a **complete offline rehearsal**, not after fixing the latest blocker. Window14–Window18 required repeated orchestration and evidence-binding repairs:

- stale coordinator filenames,
- outdated boot identities,
- historical-baseline joins,
- inconsistent cleanup-patch handling,
- and repeated source/window rebinding after small fixes.

These are distinguishable from LVMS behavior and should be caught before paid runtime.

## What worked

- Window18 completed the exact owned-class cleanup.
- The original singleton spec was restored and returned to Ready.
- Fresh post-cleanup platform, runtime, original-data, and added-volume checks were observed.
- All six guests were gracefully shut down.
- The host was stopped and verified stopped.
- LVMS-01 final-audit source provenance was reconciled.
- The original LVMS-01 resource gap is now explicitly accepted by the user.

## Recommendations for the next run

1. **Parallelize preparation, not cluster mutation.**
   Use three independent preparation tracks:
   - Evidence: validate the complete historical chain, baseline hashes, boot identities, and receipt availability.
   - Controller and tests: exercise resume, readiness, preview, apply, and parking, including failure paths.
   - Research: investigate certificate lifetime, CNI/CSI readiness, and cleanup-patch behavior from preserved logs and source.

   Keep one coordinator responsible for integration and all live mutations.

2. **Replace source-text checks with behavioral integration tests.**
   The stable-patch tests should exercise the actual preview/apply path with recorded fixtures and mocked external calls. They should prove:
   - harmless resource-version churn is tolerated,
   - changed UID, name, spec, or owned class is rejected,
   - and the historical join used by the cleanup consumer is correct.

3. **Sequence experiments around explicit gates.**
   - Resolve acceptance criteria and authorization while stopped.
   - Validate every source manifest, entrypoint, historical join, and shutdown path offline.
   - Check capacity, certificate validity, and remaining timer budget before guest startup.
   - Start resource observation before workload activity.
   - Require fresh readiness and data proofs.
   - Perform the exact cleanup, post-checks, evidence sealing, and graceful shutdown.

4. **Stop cloning a new controller for every retry.**
   Use a tested common controller plus an immutable per-attempt configuration containing:
   - window identity,
   - baseline references,
   - deadlines,
   - and authorization receipts.

   Preserve all historical versions.

5. **Make waiting productive and retries conditional.**
   During boot and readiness waits:
   - research recorded certificate and CNI/CSI failures,
   - prepare negative fixtures,
   - reconcile source hashes,
   - and draft evidence summaries.

   After a blocker, require a specific hypothesis, a changed input, and a passing regression test before another attempt.

6. **Use one authoritative, compact handoff.**
   Record each attempt’s:
   - phase reached,
   - blocker,
   - mutation status,
   - intervention,
   - evidence manifest,
   - shutdown proof,
   - and next action.

   Retrieve and verify closure evidence before stopping the host where safe.

## Current decision

The original LVMS-01 resource gap is accepted. The user stated on November 18, 2026 that the disclosed **5,409.407-second gap** is fine.

Decision record:
`lab/private/lvms-full-20261116-policy1/lvms01-resource-gap-decision.json`

No separate resource study is required.

## Next-run planning

With the resource-gap decision resolved, the next run can be planned using the recommendations above. No compute restart is required for this review.

## User-directed closure — November 18, 2026

The user subsequently directed the project to move on without retrieving the missing Window15–Window18 receipt bodies. The final disposition is recorded in `lab/private/lvms-full-20261116-policy1/lvms-window15-18-unavailable-evidence.json`; qualification reproducibility remains **UNVERIFIABLE**.
