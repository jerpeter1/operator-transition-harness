# Remaining control-plane enrollment completed — November 11, 2026

**master-2 is enrolled.** Final checks found three intended fresh Ready, schedulable, pressure-free control planes, three healthy etcd voters with no learners, healthy operators and a fully updated master pool. The pinned exploratory GitOps fixture passed. All three guests shut down cleanly; AWS was verified **stopped at 18:56:33 UTC**.

The fresh bounded attempt ran from 18:25:49 to 18:56:33 UTC, within its original 60 minutes. All 15 topology transition cases remain **Not run**; the convergence clock has not started. No HA routing change or topology confirmation occurred. [Sanitized structured results](remaining-control-plane-enrollment-results-20261111.json) retain the exact limits and observations. [Earlier first-node enrollment](staged-node-enrollment-psi-results-20261111.md) remains separate historical evidence.

## Fresh startup and identity gates

Both existing voters, master-0 and master-1, started together. Their Node UIDs, machine IDs and system UUIDs matched the retained bindings; current correctly owned Leases and Ready heartbeats were fresh. PSI remained enabled without another boot-setting change. The smaller host, all domain/disk identities and allocations, KVM acceleration and active auto-stop were preserved.

Two startup corrections preceded guest boot: the identity comparison ignored only libvirt's generated disk-source index after exact persistent attribute/path matching; an inactive existing bridge was brought up through its existing autostart network, with persistent XML and autostart unchanged. No network was redefined or policy changed, and the deadline was not reset.

Authentication initially reported its service endpoint unavailable during cold startup. Read-only pod/operator captures showed reconciliation; the global gate cleared normally before remaining-guest boot or new credentials. No workload restart or patch was used to make it pass. Fresh two-node/etcd/GitOps prerequisites and trusted HTTP/body checks passed before master-2 booted.

The remaining guest then passed strict SSH, domain/disk/machine/NIC, synchronized-clock, actual-source/configuration, serving SAN, unit-stop and selected-store gates. Its installed kubelet again matched inspected source `d2b770f4c94636a992534a8d3156b6b2d8e82ac3`. The existing root-owned 0600 kubeconfig referenced the expected client/key current file; no kubeconfig was created or edited. The initial absent PKI store was initialized with native root/0755 behavior and existing policy labels through the verified parent directory binding.

## Exact controlled credentials and consumption

Only master-2 received new controlled credentials in this attempt. Two distinct RSA-2048 private keys stayed on that guest. Independent SPKI matching and fresh 32-byte nonce signatures bound run, cluster, node, domain/disk/machine/SSH/NIC identity, role and CSR digest before two exact administrator CSRs were created.

The client request was automatically approved by the audited `system:serviceaccount:kube-system:certificate-controller`. Exactly one operator serving approval used fresh UID/spec/resourceVersion compare-and-swap. No manual client approval or old pending request modification occurred. Both issued roles passed subject, key, usages, SANs, validity and actual trust-chain checks before installation. Exact validity is recorded in the JSON.

Installation ran **18:43:17.370–18:43:18.111 UTC**, with one planned kubelet stop/start, two individually atomic current-link replacements, root:root 0600 combined files and verified policy labels. The pair is not atomic. CRI-O stayed active; no workload containers existed on the unjoined guest at the stop. Restoration was prepared but not used. Existing voters' selected credentials were not rewritten by this procedure.

Exact native client audit fingerprints, trusted TLS serving the issued serving leaf, selected-leaf equality, new Node UID/machine/domain binding and a correctly owned advancing Lease prove consumption across **60.809862 seconds**. Ready heartbeat age met the established 600-second policy. Final capture rechecked the selected pair and the same exact issued CSR UIDs/specs. These observations establish credential use, not continuous API availability.

Across both staged guests' authorized attempts, totals are four controlled guest-local keys, four exact administrator CSRs, two automatic client approvals, two protected operator serving approvals and one planned kubelet stop/start per guest. Earlier existing-SNO recovery is separate; no private key, token or full kubeconfig was exported.

## Final three-node qualification

The `qualified-snapshot-20261111T185302Z` snapshot passed against the pinned release digest `sha256:7ff38a397758086946e04ec5805dfe1f975bb005bb5853aeed50821fca5a6f1c`, with completed release history and unchanged cluster identity. All three control planes were fresh Ready, schedulable and free of memory/disk/PID pressure. The master pool reported **3 machines, 3 ready, 3 updated, 0 unavailable and 0 degraded**. Operators were Available=True, Progressing=False and Degraded=False; CVO was healthy.

Etcd checks at 18:53:00 and 18:53:19 UTC found **3 healthy voting members, 0 learners and 3 healthy endpoints**. Native controllers performed the control-plane/etcd expansion and rollouts; no extra manual repair was used. Topology status remained **SingleReplica**, platform None; the captured spec has no explicit topology fields. This is a three-node prerequisite snapshot, not an HA routing or topology-transition result. Bind the pinned schema before using future convergence checks that assume spec fields.

GitOps 1.22.3 CSV was Succeeded. The non-HA Application freshly reconciled Synced/Healthy at `96585cb6460c3f85142197a808fe51c577525e97`; the Ready HTTP pod retained its pinned image/content and restricted-v2 SCC. This is the approved exploratory configuration; declared 5.1 support remains unestablished.

Across 14 runtime captures, minimum host available memory was **14063.2 MiB** and minimum root free space **282.8 GiB**, above the 4 GiB/40 GiB floors. No new OOM or final node pressure was observed. This is bounded observed headroom with the three control planes and existing fixture, not a stress test or full combined-operator capacity verdict. No cost-saving amount is claimed.

The trusted probe recorded **675/675 expected responses**, zero failures and zero missed slots, with a maximum recorded start gap of **1.002135 seconds**. The background wrapper restored SIGINT handling, so intentional parking produced an interrupted summary. Its planned 2,700-second window is **incomplete** and availability remains **Not graded**; no SLA or transition acceptance is inferred.

Final CSR capture recorded **36 total objects and 11 pending** under the report's unsigned/not-denied definition. Both new controlled requests remained issued with identical UIDs/specs. These counts do not independently bind pending keys; no old pending request is approved by this result, and parked native in-memory key pins must not be reused.

## Source, parking and next boundary

The [published store module](../lab/controlled_kubelet_store.py) is unchanged and its executable AST matches the live template. Its six focused filesystem tests previously passed; no unchanged fixture suite or broad benchmark was rerun. Fresh live source/configuration/identity, crypto/nonce, actor/issuance/chain, SELinux/store, native audit/TLS, Node/Lease, three-voter/pool/GitOps/resource checks provide this attempt's validation. Raw operational identities, plans and receipts stay private.

All guests shut down cleanly, AWS stopped at 18:56:33 UTC, and the smaller host/timer/disks/allocations were preserved. No force, rebuild, resize, provisioning rerun, HA/DNS configuration, trust/RBAC policy change, bulk approval or merge occurred.

**Next startup should bring up all three enrolled guests.** Etcd now uses a two-of-three quorum, and full platform health requires all three. Enumerate/activate only the existing autostart network before VM starts; preserve its definition and autostart. The old SNO-only and two-voter startup procedures are no longer the current resume.

Remaining work is HA routing/DNS qualification, the pinned topology schema/preview and later explicitly scoped transition execution. All 15 cases remain Not run; no 1,800-second convergence clock began. Known earlier API/KCM leaves expire November 12 at 03:29:06 UTC, while expiry continues when parked; verify current certificates and health at the next boot. Node-pair validity is in the structured results. Dashboard v12 remains the dated November 5 publication. Source/results use the existing private draft PR linked from OCPEDGE-3187.
