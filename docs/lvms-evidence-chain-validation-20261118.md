# LVMS evidence-chain validation — November 18, 2026

## Scope

This validation is offline only. It reads the preserved local LVMS evidence
mirror and does not contact AWS, SSH, Kubernetes, libvirt, or the stopped lab.

## Validator

- Source: `lab/lvms_evidence_mirror.py`
- Chain validator: `lab/lvms_evidence_chain.py`
- Tests: `lab/test_lvms_evidence_mirror.py` and
  `lab/test_lvms_evidence_chain.py`
- Result: **13/13 focused tests passed**

The validator now checks:

- a deterministic local mirror manifest;
- exact file sets, sizes, and SHA-256 values;
- path escapes and symlinks;
- source-stage manifests and reviews for Window05–Window18;
- all seven preserved case archives and their receipts;
- explicit Window09–Window18 gaps and the missing Window15–Window18 bodies.

## Full local run

- Evidence root:
  `lab/private/lvms-full-20261116-policy1`
- Manifest:
  `lab/private/lvms-full-20261116-policy1.mirror-manifest.json`
- Report:
  `lab/private/lvms-full-20261116-policy1.evidence-chain-report.json`
- Files covered: **28,991**
- Bytes covered: **4,031,530,880**
- Mirror-manifest SHA-256:
  `6381c906d10e9c4dad26e0956f7e0bc094ca0d40b3c3537bfd8b00e8cbd6384a`
- Report SHA-256:
  `10da4f50f4d46cfc9e8b64372ff002dd242952e63d4099c6d15c5185dda4f810`

## Result

```text
integrity: FAIL
completeness: INCOMPLETE
gap_accounting: PASS
qualification_reproducibility: UNVERIFIABLE
live_state: NOT_CHECKED
runtime_authorized: false
```

All seven preserved archives passed. The explicit Window15–Window18
preservation gaps are accounted for, but they still make the local evidence
set incomplete. A second run using the saved mirror manifest as the provided
baseline reproduced the same result.

## New integrity finding

The full run found one source-closure failure:

- Window: **Window08 HA source stage**
- File: `park-final-ha-window08-v3.py`
- Manifest hash:
  `aa9fe7e317ef5e098c43fd198b566bc8509a5e8af297b0477d43fa0f9dce9aed`
- Current preserved-file hash:
  `efc2795f43f6ad339879f96334e4e2ca88c02bf56124212b2af834f5847ea981`
- Preserved transport log:
  `transport-logs/ssh-20261117T220028-ee089848b53749d8b639106a7372e4ff.json`

That transport log records the later update to the current file hash at
2026-11-17 22:00 UTC. The Window08 source manifest was not updated to bind
that later file version. This is a real source-closure mismatch, not a runtime
failure and not an LVMS behavior result.

The post-manifest intervention is now recorded separately at:

`lab/private/lvms-full-20261116-policy1.window08-source-drift-reconciliation.json`

SHA-256:

`fd793207276c5bdf2f3148598b59de278397098053752095cb64f922193de857`

That record does **not** repair the source closure or turn the integrity result
into a pass. It preserves the provenance of the later update and keeps the
historical manifest and file unchanged.

## Next action

1. Keep the lab stopped.
2. Reconcile the Window08 source drift by either:
   - sealing a new source-stage manifest for the updated file with an explicit
     source-change receipt, or
   - recording the later file update as a known post-manifest intervention
     with its transport-log provenance.
3. Re-run the evidence-chain validator.
4. Do not treat the current local mirror as fully reproducible until the
   Window08 mismatch and Window15–Window18 receipt gaps are closed.

## Reconciliation update

A separate reviewed Window08 source stage was added without changing the
historical stage:

- Original historical stage: `window08-source-stage`
- Authoritative reconciled stage:
  `window08-source-stage-reconciled-v1`
- Changed file: `ha-source-v1/park-final-ha-window08-v3.py`
- Old manifest hash: `aa9fe7e317ef5e098c43fd198b566bc8509a5e8af297b0477d43fa0f9dce9aed`
- Preserved/reconciled hash: `efc2795f43f6ad339879f96334e4e2ca88c02bf56124212b2af834f5847ea981`
- Reviewed change receipt:
  `window08-source-stage-reconciled-v1/source-change-receipt.json`
- Receipt SHA-256:
  `a8584b8141902ab320f32623ce1921b3c5055f9d24d07df2cb666127b1bf8071`

The original stage remains unchanged and is recorded as historical drift. The
reconciled stage binds the preserved file, updated manifest, transport log,
and review receipt.

After reconciliation, the full local validator result is:

```text
integrity: PASS
completeness: INCOMPLETE
gap_accounting: PASS
qualification_reproducibility: UNVERIFIABLE
live_state: NOT_CHECKED
runtime_authorized: false
```

Updated mirror coverage:

- Files: **29,063**
- Bytes: **4,032,911,562**
- Mirror-manifest SHA-256:
  `aaf16c2808cecdc7e50ce86901ef4cdf420f5b4561b272ccdadf4a9077dca043`

The remaining blocker is the absent Window15–Window18 receipt bodies. A
bounded local search found no copies in the mirror, archives, Git history,
site checkouts, checkpoints, deliverables, or agent session transcripts. Only
transport-log hash claims and partial receipt inventories remain.

Local Time Machine snapshots exist through 2026-11-18 11:57 local time.
Direct snapshot access is denied by macOS privacy/permissions, and the APFS
snapshot cannot be mounted from the current process. No snapshot data was
recovered.

## User-directed unavailable-evidence disposition

The user explicitly chose to move on without retrieving the missing
Window15–Window18 receipt bodies. The formal disposition is:

`lab/private/lvms-full-20261116-policy1/lvms-window15-18-unavailable-evidence.json`

SHA-256:

`f99fb958f763ba8f66ea05b99c855266f0f1b5d276170ad9066a96c1f1c092d0`

The regenerated evidence-chain result is:

```text
integrity: PASS
completeness: COMPLETE_WITH_UNAVAILABLE_EVIDENCE
gap_accounting: PASS
qualification_reproducibility: UNVERIFIABLE
live_state: NOT_CHECKED
runtime_authorized: false
```

Updated coverage:

- Files: **29,064**
- Bytes: **4,032,914,790**
- Mirror-manifest SHA-256:
  `9a21c80c24a66148617dacf3e9aa43112c2156085fa45f42462e68d31ccb10c6`
- Report SHA-256:
  `34dc96eb6d43e9d71a0da2e1536427d72fef8320cb96aa62232d2e2a5b282d5f`

The disposition does not convert transport-log claims into verified file
bodies and does not change qualification reproducibility from
**UNVERIFIABLE**.
