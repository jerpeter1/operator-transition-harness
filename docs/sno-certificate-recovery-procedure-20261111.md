# SNO certificate recovery preparation

Prepared November 11, 2026. **Procedure for review; recovery not executed.**
AWS read-only inspection on November 11 confirmed the existing r7i.2xlarge host
is stopped. Guest and certificate observations below remain dated November 5.
Current SNO/GitOps health is unqualified; all 15 transition cases remain Not run.

## Evidence and decision

The [trusted diagnosis](gitops-01-diagnostics-20261105.md) established an expired
master-0 kubelet client certificate and a fresh bootstrapper-authenticated client
CSR. The persisted client key's public fingerprint differs from that request.
Neither its self-signature nor its API identity fields independently bind it to
the current SNO process. The original issuer name is known, but current signer
validity, complete chains and broader certificate validity are not established.

Red Hat's [4.20 recovery procedure](https://docs.redhat.com/en/documentation/openshift_container_platform/4.20/html/backup_and_restore/control-plane-backup-and-restore#recovering-from-expired-control-plane-certificates)
describes reviewing and approving pending bootstrapper CSRs and, where needed,
serving CSRs. This is reference guidance: the lab uses a 5.1 nightly and the
exact release/downstream revision and applicable behavior must be checked.
The documented recovery pattern supports investigation; it does not authorize
blanket approval or prove that one approval repairs this lab.

## Phase A: bounded diagnostic window

Proposed window: at most 60 minutes, including parking. Reserve the final 15
minutes for evidence capture and clean shutdown. Start only the existing host
and SNO guest; keep master-1/master-2 shut off. Starting SNO allows normal
controllers to write and rotate certificates automatically, so this is an
observational window with lifecycle changes, not an offline read-only operation.
It can also trigger automatic CSR approval and issuance. Before starting, retain
the last available private CSR/certificate snapshot and explicitly include that
automatic behavior in the window's authorization. A fresh API snapshot is not
available while the cluster is stopped; take one as soon as the API responds and
compare changes. If automatic issuance is outside the approved scope, do not
boot or disable controllers to make this procedure fit; resolve that scope first.

Before boot, verify the existing host identity/type, SNO domain UUID and disk
bindings against private acquisition records, all guest power states, and the
existing auto-stop timer. Preserve allocations, disk contents and timer policy.
Use strict SSH with the established host trust. Record any network-daemon
activation separately as an intervention. Stop on identity or trust mismatch.

Capture the following privately with UTC timestamps and explicit command exit
status. Use 0700 directories and 0600 files. Publish only sanitized findings;
never export private keys, tokens, full kubeconfigs or unrestricted Secret data.

| Check | Required evidence and decision |
| --- | --- |
| Time and release | Host/guest UTC clock, synchronization, exact release image and kubelet build; resolve clock errors before interpreting validity |
| Existing-node identity | Expected domain UUID/disk, established SSH host identity, guest hostname/machine identity, configured kubelet paths and arguments, Node UID/provider identity and addresses; reconcile against the prior private capture |
| Public certificate inventory | Public certs from configured kubelet client/serving and bootstrap/admin credentials, API serving chain, relevant controller signer/CA bundles and etcd/static-pod public certificates; capture subject, issuer, serial, validity, public fingerprint and usage |
| Chain validation | Verify signatures and chain linkage against the actual configured trust bundles at current UTC; distinguish expired historical CA members from the active signing chain; check CA constraints and key usages, not issuer names alone |
| Signer operation | Current controller/signer conditions and bounded logs, active public signer metadata and newly issued cert evidence if available; do not fetch or print signing private keys |
| API health | TLS-verified API readiness, fresh node heartbeat/lease and operator conditions; an old Ready=True record is insufficient |
| Current requests | Full private CSR object snapshots including name, UID, resourceVersion, creation time, signer, requestor/groups, usages, decoded subject/SANs, request fingerprint and approval/issuance status |

Compare newly captured state with the old observations without reusing old CSR
names or pins. Do not restart kubelet, delete certificate files or CSRs, create
requests, change clocks, replace trust bundles or approve anything in Phase A.
If admin TLS/authentication fails, preserve bounded public metadata and stop;
do not bypass TLS or improvise credential recovery.

## Phase B: select and authorize an exact mutation

Phase A must produce a short decision record: active signer/chain usable or
blocked, exact existing-node identity verified or blocked, API usable or blocked,
and candidate recovery action with its evidence and limits.

For a proposed existing-SNO CSR approval, require all of the following:

1. A current pending request for master-0 with expected signer, subject, groups,
   usages and (for serving) exact expected SANs; no unexpected identity fields.
2. Independent corroboration that this running, trusted SNO holds the candidate
   key. A CSR self-signature, bootstrapper identity, old issued key, or copied API
   fingerprint alone does not satisfy this gate. Pending keys might exist only
   in memory; do not inspect process memory or instrument kubelet to obtain one.
3. A valid active signer chain and verified API access. Expired historical
   certificates alone do not justify replacing active trust material.
4. A named request/UID/fingerprint, precise intended command and maximum scope,
   evidence preservation steps, failure criteria and separate user authorization.

If key corroboration cannot be obtained through an established method, stop at
that specific decision. Propose a separately reviewed recovery method with its
explicit trust model and bounded changes; do not silently waive the requirement
or adapt the two-new-node approver. Certificate/key deletion, service restarts,
new credential generation, signer repair and serving approvals each require an
explicitly described authorization scope. No bulk approval is permitted.

Immediately before any authorized approval, refetch and compare UID, request
bytes/fingerprint and pending state. Any changed or superseded request requires
re-evaluation. Approval is not reversible; do not claim rollback by deleting the
CSR. On unexpected issuance or identity mismatch, preserve evidence and stop
further action rather than broadening the repair.

## Verification and parking

After an authorized action, verify issuance, current validity and chain, the
issued public key's match to the approved request, and trusted SSH evidence that
the existing SNO loaded the expected certificate. Require fresh kubelet
authentication, advancing heartbeat/lease, API readiness and operator stability.
Then rerun the established SNO prerequisites and GitOps qualification, including
new HTTP evidence; historical 600/600 is not a current pass.

Before parking, inspect remaining leaf/signer lifetimes and rotation status.
Record the minimum lifetime and evidence of successful rotation; if the intended
off interval exceeds it, document the unresolved restart risk. Preserve the
auto-stop timer rather than disabling it to wait for renewal. Use deterministic
bounded polling, finish with clean guest shutdown and verify AWS stopped. If a
clean stop fails, record and escalate the specific condition; do not force-stop
or restore old XML over written disks without authorization.

Record recovery interventions separately from baseline measurements. Do not
start the convergence clock, approve new guests, change HA routing or confirm
topology during this procedure. No resize, rebuild, provisioning rerun, etcd
restore, policy relaxation or private-key export is included.

## Current next action

Phase A and the subsequent automatic API/KCM recovery observation completed;
see [results](sno-automatic-recovery-results-20261111.md). The lab is parked and
SNO kubelet credentials remain gated. The next proposed manual mutation is the
[controlled paired kubelet credential scope](sno-controlled-kubelet-recovery-20261111.md),
with two independently proven guest-held keys and explicit build/configuration
preflight. It requires authorization for generation, controlled CSR creation/
approval, store installation and the bounded kubelet stop/start. No old pending
request approval is implied by the completed diagnostic/automatic scopes.
