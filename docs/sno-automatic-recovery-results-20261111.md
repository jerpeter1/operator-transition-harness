# Automatic API/KCM recovery succeeded; SNO kubelet remains gated

The approved [automatic-recovery observation](sno-automatic-recovery-scope-20261111.md)
completed November 11, 2026. **Normal API serving TLS/readiness and KCM client
authentication recovered through existing controllers.** No manual certificate
repair, CSR approval, Secret deletion or service restart occurred. SNO kubelet
credentials remain expired; current platform/GitOps health is unqualified and
all 15 transition cases remain Not run.

The window started at **15:20:14 UTC** and compute was verified stopped at
**15:38:07 UTC**, within the original 60-minute limit. Both staged guests stayed
off. The same smaller host, guest identities/disks/allocations and auto-stop
timer were preserved; SNO shut down cleanly without forced power-off.

## Observed recovery

| Evidence | Result and limit |
| --- | --- |
| Trust and existing identity | Strict established host/guest SSH, expected domain UUID/disk/resource bindings, synchronized clocks, matching machine identity and expected static-pod images verified before authenticated API access |
| Trusted recovery route | At 15:26:23 UTC, live recovery TLS verified against the previously trusted public recovery CA using `localhost-recovery` SNI. Protected admin CSR/node/lease reads succeeded with existing credentials in place. No persisted kubeconfig, CA, DNS or trust-policy change |
| Automatic renewal | API regeneration logs record certificate-resource updates around 15:29:06 UTC; KCM recovery logs record client-certificate synchronization around 15:29:18 UTC. No operator-issued mutation was used |
| Normal API | Normal endpoint TLS and verbose readiness passed in eight captured observations from 15:29:23 through 15:36:23 UTC; several pairs are more than 60 seconds apart. The renewed external serving leaf's chain, server purpose and hostname also verify offline against existing admin trust |
| Renewed KCM credential | Mounted client certificate points to the expected public path in the current KCM kubeconfig; the new leaf verifies against the captured API client trust bundle. KCM leader Lease renewal is fresh from 15:30:23 onward |
| Exact loaded-credential proof | Fifty successful, allowed, completed API audit Lease-update events by `system:kube-controller-manager` carry a credential ID matching the renewed KCM leaf's exact SHA-256 fingerprint. Matching events span over 147 seconds. This directly corroborates authentication using the renewed certificate; it is stronger than only seeing a new file or fresh Lease |
| Effective lifetime policy | Fresh API read reports PKI certificate management `Default` and ShortCertRotation disabled for the installed nightly. Both renewed API/KCM leaves are valid November 11 15:29:05 through November 12 03:29:06 UTC, consistent with the source-bound development default of roughly 12 hours |

The [pinned operator source](sno-automatic-recovery-source-bindings-20261111.json)
matches the captured recovery container images. This run demonstrates automatic
API/KCM recovery in this lab; it does not establish a recovery SLA, production
support or an operator topology-transition result. Normal running controllers
and their automatic writes are recorded as recovery activity, separate from
baseline transition measurements.

## Remaining SNO blocker

The last captured API state at 15:36:23 UTC has one registered node and **six
pending client CSRs**. Five are unchanged from November 5: one SNO request and
two per staged guest. One additional SNO bootstrapper request was created at
15:29:11 UTC on November 11. Historical issued requests' captured statuses did
not change, and no newly approved/issued request was observed in these captures.
This is an observation of the captured request set, not a guarantee about unseen
or deleted requests between samples.

The SNO kubelet client and serving symlinks still resolve to leaves that expired
November 5 at 20:28:24 UTC. The freshly read Node retains its prior UID and
machineID, but its cached Ready=True heartbeat is still November 5 19:15:49 UTC.
That stale record does not establish a healthy running kubelet. The current
candidate's independent private-key possession remains unestablished. A fresh
self-signed CSR, a trusted guest identity, or the earlier persisted key alone
does not satisfy that separate gate. Parking also means a pending in-memory key
must not be assumed to survive the next boot.

**Next bounded work:** prepare an existing-SNO kubelet credential-recovery path
with an explicit trust model and independently verifiable guest-held key binding,
then obtain authorization for the exact mutation. Do not approve the recorded
requests later without fresh state, reuse old pins or adapt the two-new-node
approver. Requalify SNO and GitOps after kubelet recovery before any new-node
approval or topology work. No HTTP acceptance observation ran in this window;
the earlier 600/600 fixture result remains historical.

Renewed API/KCM leaves expire at **03:29:06 UTC November 12 (10:29:06 p.m. Eastern
November 11)**. Their successful recovery does not extend their lifetime while
parked. Preserve existing policy; no validity extension or feature change was
made.

## Observation interventions and verification

The first boot reached SSH before NTP and kubelet/CRI-O startup completed. The
observer's startup guard stopped prematurely and parked cleanly at 15:22:55 UTC,
before authenticated API calls. That attempt and its scripts/evidence were
preserved separately. One targeted retry waited for clock and service readiness
within the startup bound and retained the original window/deadline. This was an
observer correction, not a guest repair or baseline pass.

The observer's additional generic leader-acquisition log marker was absent from
bounded samples even after the Lease advanced. Log sampling was corrected to
handle both output streams, then selected API audit evidence established exact
credential use. After that success decision, the local observer was deliberately
interrupted through its `finally` clean-parking handler to avoid idle compute.
Its raw exit 130 and placeholder stop label were retained as instrumentation
artifacts alongside the independent evidence-based decision; they are not
reported as a recovery failure. No lab service was interrupted for this check.

Verification includes trusted live recovery TLS and protected API reads, stable
normal API readiness, two renewed public-certificate chain checks, fresh KCM
Lease observations, exact audit credential matching, pending-request comparisons,
identity/allocation checks and final clean parking/AWS stopped confirmation.
Raw logs, public CSR analysis, selected audit events and observer artifacts remain
private in 0700 directories with 0600 files. No private keys, tokens, complete
kubeconfigs, raw audit logs or source archives were exported into this report.
Source/results are delivered through the existing private draft PR linked from
Jira; no merge, resize, rebuild, provisioning rerun, HA routing or topology
confirmation occurred.
