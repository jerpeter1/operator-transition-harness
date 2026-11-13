# Controlled enrollment of staged guests — executed scope

Prepared and authorized November 11, 2026. Both existing staged guests are now controlled-enrolled across bounded attempts. [Remaining-node completion](remaining-control-plane-enrollment-results-20261111.md) records a healthy three-control-plane/three-voter snapshot, pinned GitOps checks and clean parking; [earlier first-node results](staged-node-enrollment-psi-results-20261111.md) preserve the partial checkpoint. The text below records the authorized conditional method. No HA routing change or topology confirmation was performed.

## Why this path

Trusted SSH access to master-1/master-2 was established from independently read public host keys on their preserved, shut-off disks. The earlier native pending CSR keys were not found persisted; the reviewed rotation manager retains a new key in memory until issuance. A parked guest must not be assumed to retain that key. Request self-signatures and guest SSH identity cannot independently bind an old request to a current kubelet key. Another boot only to rediscover that limitation adds little.

The proposed alternative generates distinct client and serving keys on each intended guest and independently verifies public-key hashes and signed, fresh nonce envelopes before creating four exact administrator-requested CSRs. This extends the successful cryptographic method, but the SNO installation script must not be copied unchanged: new nodes lack an existing API Node UID and may have absent credential-store links.

The source evidence for the recovered SNO is [the exact inspected manager](https://github.com/openshift/kubernetes/blob/d2b770f4c94636a992534a8d3156b6b2d8e82ac3/staging/src/k8s.io/client-go/util/certificate/certificate_manager.go) and [bootstrap path](https://github.com/openshift/kubernetes/blob/d2b770f4c94636a992534a8d3156b6b2d8e82ac3/pkg/kubelet/certificate/bootstrap/bootstrap.go). **Neither binds the staged guests' actual binaries yet.** Each guest must pass its own actual-build/source/configuration review before key generation.

## Bounded attempt

Use one 60-minute window, retaining the same smaller host, three installed guests/disks/allocations and existing auto-stop. First installation must begin by minute30, second by minute35; end work by minute45 and reserve15minutes for clean parking. Do not reset the deadline on retries. No provisioning rerun or resize.

Start trusted HTTP observation before the first staging mutation, recording its UTC timestamp separately from any later topology clock. Use the pinned body and trust, one-second cadence and five-second timeout. Capture host memory/disk/CPU/PSI, guest pressure, Node/Lease, CSR and controller/etcd evidence at bounded 60-second intervals; preserve failed captures and interruptions. This is assisted enrollment evidence, not transition execution or a passing availability case.

Freshly verify strict SSH and host/guest/domain/disk/machine/NIC identity, synchronized clocks, auto-stop, normal API/signer trust and SNO/GitOps prerequisites. Start the existing staged guests without changing their configuration. Bind each actual kubelet build and exact source selection, effective flags, client kubeconfig references, selected stores, serving SAN template, SELinux policy and service-stop behavior.

**This scope requires an existing kubeconfig referencing the expected client/key files with no embedded credential override.** If missing or conflicting, stop before key generation and prepare a separate exact bootstrap-file path; do not silently create/edit kubeconfigs or copy SNO credentials. Current credential links may be valid expected symlinks or verified absent. Unexpected regular/broken links, interrupted-update state or unreviewed configuration refuses installation. Journal the actual prior state. Before runtime mutation, adapt and validate restoration for absent links as well as existing ones; an originally absent path must remain absent after a pre-start partial failure. No claim of an executable new-node installer is made by this preparation document.

At most four RSA-2048 keys, two per guest, remain only on the originating guests. Each fresh nonce envelope binds run, cluster, intended node, domain/disk/machine/SSH identity, role and CSR DER digest. Keys must differ across roles and guests. Before creating each API CSR, verify request signature, independently derived guest SPKI and fresh signed possession proof. Bind SANs to current configuration/NIC/routes rather than old API requests. Capture and pin the first API Node UID after registration; reject a replacement or duplicate identity.

Create at most four exact new administrator CSRs, requesting 86,400-second validity with the existing client/serving signer and exact subject/usages. Require the established automatic client approval and corroborate the actor; absence of automatic approval stops the attempt. No manual client approval fallback. At most two operator approvals are permitted, solely for the exact serving objects, with fresh UID/spec/resourceVersion compare-and-swap. No old pending request is manually approved, modified or deleted. Do not broaden the old join plan to accept unbound requests. Normal controller processing is recorded separately.

Validate both issued pairs for a guest before selecting either. Perform one planned kubelet stop/start per guest, with root-owned0600 combined PEMs, policy labels, file flushes and independently verified key/chain/identity. Replace two current links individually while stopped; this is not an atomic pair. Preserve CRI-O/static workloads. Before startup, a partial failure restores the actual prior state and preserves the issued keys/evidence; it does not revoke certificates or establish a healthy rollback. After startup failure, preserve evidence and park rather than adding unbounded repairs.

Enroll sequentially. Before the second guest's installation, prove first-node native client fingerprint use in successful node API audit, exact trusted serving leaf, unchanged newly pinned Node UID, correctly owned advancing Lease and pressure-free Ready heartbeat within600seconds. Require settled controller/etcd reconciliation and successful resource captures. If the first node cannot pass, do not enroll the second to conceal the failure.

## Capacity and controller boundary

Nominal allocation leaves only1,560MiB after the planning4GiB reserve; it is not a runtime capacity pass. Require measured host MemAvailable at least4,096MiB and root free space at least40GiB, no new host/guest OOM and no guest memory/disk/PID pressure before further approvals/installations. Missing resource evidence blocks progress. Preserve evidence on a threshold breach, stop new enrollment changes, allow active reconciliation only to the bounded work deadline, then park gracefully. Do not force-stop or interrupt an active installation for a quiet status check.

**Registration can trigger etcd scaling and other controller changes before topology confirmation.** Sequential enrollment provides an observation gate, not reversibility. This consequent reconciliation is part of the proposed assisted enrollment boundary and needs to be included in the user's decision. HAProxy absence does not by itself forbid this bounded enrollment, but HA routing and full three-node capacity remain separate prerequisites for any later topology action.

After success, require exactly three intended Ready schedulable pressure-free control planes, at least two credential/Lease observations60seconds apart per guest, fresh platform/GitOps captures, etcd membership/quorum evidence and measured runtime headroom. Record incomplete outcomes honestly. Shut down all guests cleanly, verify host stopped, retain disks and timer. No HAProxy/DNS transition configuration, topology confirmation, warning bypass or merge is included.

## Observer correction delivered with preparation

The bounded join observer used a120-second Ready heartbeat threshold despite the established600-second qualification policy and five-minute kubelet report interval. It now uses600seconds. Eight focused tests pass, including five-minute/600-second acceptance, stale/future rejection, pressure and unschedulable rejection, bounded polling and failed setup. Its [source hash binding](gitops-01-source-bindings.json) is updated. Any later host deployment must use the new matching runner hash; old installed copies are not silently trusted. This observer change neither issues credentials nor establishes live node readiness.

## Completed enrollment and next boundary

Both staged guests are enrolled. Across their authorized bounded attempts, actual controlled totals are four guest-local keys, four administrator CSRs, two automatic client approvals, two protected serving approvals and one planned kubelet stop/start per guest. Fresh three-node/three-voter/GitOps prerequisites passed before clean parking. No gate or cutoff was waived; the first partial window held its cutoff and remaining enrollment used a fresh authorized window.

Start all three enrolled guests at the next boot after bringing up only the existing autostart network. HA routing/DNS qualification and pinned topology-schema/preview work remain; topology confirmation and merging stay closed.
