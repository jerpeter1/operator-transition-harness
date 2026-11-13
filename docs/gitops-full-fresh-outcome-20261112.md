# Fresh GitOps attempt outcome — November12

**GITOPS-01 remains Incomplete before topology confirmation.** No third-node boot
or topology confirmation occurred. Native API recovery and the remaining
verification steps consumed the admission budget. The exact-two-voter check
finished at 18:45:52UTC; the queued controller then reached its 18:46 cutoff
without starting a boot. This is not a
failed 1,800-second topology deadline: that clock never started.

The original HTTP observer completed naturally from 17:46:00.102004 to
19:46:00.102829UTC. Independent raw-record review verifies all 7,200 requests
successful, zero failed requests, zero content mismatches and zero missing slots.
The observer was not restarted or intentionally stopped. This proves the HTTP
observation component for partial onboarding; it cannot replace the missing
three-node/topology test. Availability has no agreed outage-SLA verdict.

The recorded resource series contains 256 samples, maximum gap 30.029235seconds,
with all recorded host/pool floors passing and zero OOM increase. Minimum host
available memory was 21,033.289MiB; root free space 105.955GiB and owned-pool free
space 135.138GiB. Samples span 17:38:14 to19:45:51UTC; these are periodic observations,
not proof of every instant or of stress/combined-load/production capacity.

The first 600 baseline, fresh first-added-node boot, native client/serving issuance
and consumption, and eventual exact-two platform/voter checks passed. Native API
fallback/retry, guard-only preboot path correction, expired observation waits and
sampled-history completion are preserved in the progress record. No manual
topology repair or case-clock reset occurred. Fresh 02drift and 03ArgoHA remain unrun;
previous resumed-case results are separate evidence.

Final evidence was collected, all six guests shut down cleanly, and read-only
offline inventory capture succeeded. Cloud STOPPED was verified at 19:49:27UTC;
no force was used and the old deadline guard exited. The next 10,800-second serial
namespace retains all final acceptance gates. A separate owned encrypted 200-GiB
volume was subsequently attached while compute stayed stopped; no formatting,
guest boot or cluster installation has started.
Raw observations and receipts remain in the private runtime directory; only code
and these summaries are delivered through the private draft PR.
