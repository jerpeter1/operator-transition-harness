# LVMS-01 resource-gap decision request

## Exact fact

The original LVMS-01 resource series has a disclosed leading gap of **5,409.407 seconds**. The recorded portion contains 180 valid samples, no sampled OOM increment, and no sampled host/pool floor breach. Later windows cannot fill or replace that missing interval.

## Required user decision

Choose exactly one:

1. **Accept the disclosed gap.**
   - Records `user_gap_accepted: true`.
   - Records `separate_study_required: false`.
   - Permits the final qualification assessment to treat the original resource coverage limitation as accepted and disclosed.

2. **Require a separate fully sampled study.**
   - Records `user_gap_accepted: false`.
   - Records `separate_study_required: true`.
   - Requires a new, separately authorized study; that study cannot retroactively repair the original series or claim continuity with it.

## Non-negotiable limits

- Cleanup success does not imply gap acceptance.
- Elapsed time does not imply consent.
- A later resource series cannot fill the original gap.
- The decision must be explicit and must name the exact 5,409.407-second gap.
- The pending request itself is not a decision.
