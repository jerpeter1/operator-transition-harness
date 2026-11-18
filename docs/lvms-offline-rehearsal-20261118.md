# LVMS offline rehearsal — November 18, 2026

## Scope

This is the first offline rehearsal recommended by
[`lvms-day-review-20261118.md`](lvms-day-review-20261118.md). It performs
source and behavioral checks only. No cloud, SSH, guest, host, cluster, or
network operation was started.

## Completed offline checks

- Added `lab/lvms_offline_rehearsal.py` and
  `lab/test_lvms_offline_rehearsal.py`.
- The new behavioral suite now executes the cleanup contract rather than
  searching controller source text for expected strings.
- Coverage:
  - harmless Kubernetes `resourceVersion` churn is tolerated;
  - changed UID, name, full spec, or owned class is rejected;
  - server dry-run UID/name/spec binding is checked with an injected runner;
  - the exact removal restores the original singleton spec;
  - historical-window joins reject missing, fabricated, mismatched, or broken
    prestart links;
  - parking rejects running guests, insufficient timer budget, and intent
    collisions;
  - resource, timer, certificate, and CNI failures classify as a new-window
    blocker rather than an automatic retry;
  - an immutable offline-attempt configuration validates all referenced files
    and rejects live mode, hash drift, and path escapes.
- Result: **27/27 tests passed**.
- The preserved Window14–Window18 source-stage tests were also replayed:
  **40/40 tests passed**.
- Window18 source manifests were independently rechecked:
  - cleanup source: 41/41 files match;
  - HA source: 46/46 files match.
- The preserved historical chain through Window14, the source manifests,
  evidence archives, growth receipt, and accepted resource-gap decision remain
  reproducible from local evidence.

## Offline rehearsal gap

The local evidence mirror does **not** contain the Window15–Window18 receipt
bodies. In particular:

- `case-window-15/`, `case-window-16/`, and `case-window-17/` are absent;
- `case-window-18/` is absent;
- `lvms03-window18-outcome.json` is absent locally;
- the Window18 outcome and stop-result hashes are present only as claims in
  preserved transport logs;
- `lvms-window15/16/17/18-authorization.sha256` are absent locally.

The successful Window18 outcome is written at the run-root path
`lvms03-window18-outcome.json`, not
`case-window-18/lvms03-window18-outcome.json`. The completion document and
handoff path have been corrected accordingly. The local mirror therefore
supports the historical source chain but cannot independently revalidate the
final Window15–Window18 receipt bodies without a separately authorized
host-only retrieval or a formal unavailable-evidence record.

A transport-log timestamp review also indicates that the remote Window18 run
ended around 05:38 UTC. The previously recorded 15:33 UTC completion timestamp
is not independently supported by the preserved receipt bodies and should not
be treated as a verified completion time.

## Additional rehearsal findings

- The `lvms_platform_capture.py` bypass keyed on `lvms-cleanup13-` phases was
  also used by later Window18 recovery, before, and after checks. Any future
  audit must treat non-empty `ignored_failures` as invalid unless an explicit
  per-attempt opt-in and user approval are bound to that attempt.
- The original Window18 stable-patch test was textual and contained a vacuous
  assertion. The new behavioral suite replaces that coverage.
- Future controllers should use one immutable attempt configuration and one
  versioned controller rather than cloning a controller for every retry.

## Command

```text
/opt/anaconda3/bin/pytest -q lab/test_lvms_offline_rehearsal.py
```

## Next action

1. Keep the lab stopped.
2. Add a mirror-manifest and complete evidence-chain validator for the local
   LVMS evidence root.
3. Decide whether to authorize a separate host-only retrieval of the missing
   Window15–Window18 receipts or formally record them as unavailable.
4. Do not start another paid runtime window until the offline rehearsal and
   preservation gap are closed.

## User-directed closure — November 18, 2026

The user subsequently directed the project to move on without retrieving the missing Window15–Window18 receipt bodies. The final disposition is recorded in `lab/private/lvms-full-20261116-policy1/lvms-window15-18-unavailable-evidence.json`; qualification reproducibility remains **UNVERIFIABLE**.
