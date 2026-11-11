# Controlled SNO kubelet recovery results — November 11, 2026

The authorized client and serving credential repair succeeded. Fresh SNO snapshot prerequisites and the exploratory GitOps fixture passed; the complete 600-second trusted HTTP observation passed **600/600**, with zero failures or missed slots. All 15 topology transition cases remain **Not run**; the convergence clock has not started.

## Repair and source evidence

The installed kubelet embeds `d2b770f4c94636a992534a8d3156b6b2d8e82ac3`. Its exact source was fetched and reviewed before generating keys: four certificate manager/store/bootstrap files match the prepared candidate byte for byte; relevant server/kubelet callsites match, with remaining changes outside recovery. The original `45f8abeb...` payload/KCM signer binding remains separate. [Structured results](sno-controlled-kubelet-recovery-results-20261111.json) include exact source files, hashes and links.

Strict identity, clock, allocation, effective configuration, independent serving SAN, SELinux/store and service-stop gates passed. Two distinct RSA-2048 keys were generated only on SNO. Independent public-key matching and fresh role/cluster/Node/CSR-bound nonce possession proofs preceded creation of exactly two administrator-requested CSRs. Keys were never exported.

The existing `system:serviceaccount:kube-system:certificate-controller` automatically approved the controlled client request; its actor is corroborated by pinned source, effective controller settings and successful API audit. Exactly one operator approval was made for the serving request, protected by fresh UID, spec and resourceVersion. No recorded old pending request was manually modified, approved or deleted. Normal controller requests are separate; seven requests were pending in the final capture.

Both issued credentials passed key, subject, usage, SAN, validity and chain checks. One kubelet stop/start installed two individually atomic current-link replacements while stopped; the pair itself is not atomic. Root ownership, 0600 and policy SELinux labels were verified. CRI-O stayed active and existing API/etcd static container identities were preserved at installation. The prepared restoration path was not used. Original target contents and inodes remain unchanged.

Exact new client fingerprints appeared in successful allowed native node API audit requests (80 and 6 matches), and trusted kubelet TLS handshakes served the exact issued serving leaf in two observations **244.204465 seconds apart**. Node identity matched and its Lease advanced. Heartbeat ages met the established 600-second snapshot policy. Final selected leaves were rechecked before parking. This establishes consumption, not continuous availability.

## Fresh qualification

The `qualified-snapshot-20261111T164825Z` snapshot passed prerequisites against pinned release `sha256:7ff38a397758086946e04ec5805dfe1f975bb005bb5853aeed50821fca5a6f1c`: healthy operators/pools, completed release, one schedulable Ready control-plane node without pressure, None/SingleReplica/OVN, and matching MutableTopology DevPreview configuration.

GitOps CSV `openshift-gitops-operator.v1.22.3` was Succeeded. The Application freshly reconciled Synced/Healthy at `96585cb6460c3f85142197a808fe51c577525e97`; the Ready HTTP pod used the pinned digest and restricted-v2 SCC. This is the previously approved exploratory configuration; declared 5.1 support remains unestablished.

The single full HTTP observation ran from 16:44:41 through 16:54:41 UTC with trusted TLS and the pinned body hash: 600 successes, zero failures, zero missed slots, complete and uninterrupted; maximum sample-start gap 1.009383353 seconds. Unsampled intervals remain unknown. The final eight API captures succeeded at 16:54:47 UTC, with no unhealthy cluster operators and CVO Available=True, Failing=False, Progressing=False.

## Interventions and observation limits

This is an assisted lab repair, distinct from earlier automatic API/KCM recovery and from an unmodified baseline. Normal controllers subsequently rolled API pods and resolved transient refusals/401 responses and GitOps webhook unavailability without further manual repair. An unsuccessful initial HTTP preflight did not run a full observation.

A read-only consumption verifier initially imposed an overstrict 120-second heartbeat threshold; integrated proof uses the established 600-second policy and retains sparse audit/log rotation and API timeout limits. Qualification wrappers were corrected to preserve route-discovery failures and remove a stale sequential-HTTP reserve before successful snapshot capture. These observer changes are recorded separately from cluster behavior. One ordinary API sample during installation succeeded; this does not establish an outage bound. Three offline disposable crypto/store fixtures passed during preparation; independent focused execution review passed.

## Parking and next boundary

The same smaller host and auto-stop timer were preserved. Both staged guests stayed off; SNO shut down cleanly and the host was verified **stopped at 16:57:49 UTC**, within the original 60-minute window. Primary parking and the deadline watcher overlapped during graceful shutdown; no force or test interruption occurred. No cost-saving amount is claimed.

New kubelet credentials expire November 12 at 16:15:52 UTC. Earlier API/KCM leaves expire November 12 at 03:29:06 UTC (November 11 at 10:29:06 p.m. Eastern); expiry continues while parked, so a later boot needs fresh verification.

No transition, node-join approval, topology mutation, HA change, resize, rebuild, provisioning rerun, trust/RBAC change or merge occurred. Staged-node key binding, HA/capacity prerequisites and transition execution remain outstanding. Dashboard v12 remains the dated November 5 publication. Raw evidence stays private; source is delivered through the existing private draft PR linked to OCPEDGE-3187.
