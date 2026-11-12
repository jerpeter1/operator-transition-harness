# Fresh GitOps attempt — November 12, 18:33 UTC

Qualification remains in progress; no full-case pass is established.

The fresh single-node cluster and pinned GitOps/application fixture qualified.
The original two-hour HTTP observer started at17:46UTC and accepted600 healthy
baseline samples before the immutable first addition marker at17:59:08UTC.
At18:25:40 it had2380 successful samples, zero failed samples and zero missing
slots through the most recent sample. The full observation is not complete.

The first added control plane booted18:06:37 and its current native client and
serving certificates were verified, issued and consumed by18:11:31. During native
etcd rollout, its database service was temporarily absent, causing quorum/read
timeouts. By18:26 both members reported a common leader without intervention.
The API on master0 had already fallen back from revision7 to6 and continues to
report Degraded/Progressing, although both current API pods are available.

The first20-minute intermediate readiness wait failed. Its actual terminal result
and final observation are preserved. A read-only extension retains identical
readiness requirements and ends at the fixed18:43UTC deadline. The third node
remains off until those requirements pass; its original latest boot cutoff is
18:46UTC. No clock was reset, no manual topology repair was made, and no topology
confirmation has occurred. If the gate does not recover, this attempt is
Incomplete before topology confirmation, not a GitOps convergence failure.

A boot guard initially rejected a hostname/domain filename mismatch before any
added disk/domain/boot mutation. The helper expectation was corrected to match
the reviewed plan, old source/error evidence preserved, and40 focused guard tests
passed. This harness correction is disclosed separately from baseline behavior.

The exact-two/all-operators-stable plateau is additional harness sequencing; the
original full test requires both additions and final exact-three/HA qualification.
Reference two-node-toolbox provisioning starts both additions before joint health
qualification. That supports reviewing sequencing for a future protocol, but does
not prove that adding a third node cures this observed API revision failure.
The live gate has therefore not been weakened to obtain a pass.

Dashboard version25 now publishes evidence-derived enrollment/platform/topology
phases automatically. The existing workspace audience remains unchanged. Detailed
Jira results have not been newly posted because the desktop remains locked.
Source remains in private draft PRs; nothing has been merged. Drift/GitOps-HA
cases and final full-window evaluation remain pending for this fresh attempt.
