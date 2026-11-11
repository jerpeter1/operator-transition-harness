# Controlled SNO client and serving credential recovery — executed scope

Prepared November 11, 2026 after [automatic API/KCM recovery](sno-automatic-recovery-results-20261111.md).
**Executed November 11; repair, fresh qualification and clean parking passed.** See [execution results](sno-controlled-kubelet-recovery-results-20261111.md). The text below preserves the prepared procedure; actual-source binding and observations are recorded in the results. This is a bespoke lab
repair derived from the inspected source and runtime paths, not a claim of a
vendor-approved OpenShift repair procedure. It preserves the independent
key-possession gate rather than relaxing it for ordinary bootstrap CSRs.

## Exact scope for authorization

One SNO-only window, at most **60 minutes** including parking; both staged guests
remain off. Permit generation of **two distinct RSA-2048 private keys on SNO**,
two corresponding public CSRs, creation and approval of **at most one new client
CSR and one new serving CSR for existing master-0**, installation of the two
validated issued credentials, and **one bounded kubelet stop/start**. Prepare
and validate issuance while kubelet remains running. Stop it only for the final
store recheck and two atomic symlink replacements. No recorded pending CSR is
approved, deleted or modified. No private key leaves SNO.

Start only the existing smaller host/SNO, allow the previously observed built-in
certificate recovery, retain the auto-stop timer and verify clean parking. Make
no further repair if a gate fails. Normal controller actions may process other
requests; record them separately from the two explicit approvals.

## Evidence and source gates before any credential creation

The payload binds hyperkube image digest
`sha256:5265308626976fc5b8c709d767526824ce8da93ba2af27481aceac45b44b985c`
to source [45f8abebafb080978a1d422f78c49ef4e9ba80e7](https://github.com/openshift/kubernetes/tree/45f8abebafb080978a1d422f78c49ef4e9ba80e7).
That image is the captured running KCM signer binary. **The installed guest
kubelet binary is not yet independently bound to this source.** During the
authorized preflight, capture its detailed version/build identity (including
`kubelet --version=raw` if supported) and package provenance. Require its embedded
GitCommit to match the inspected revision; otherwise stop before generating keys
or creating CSRs. Do not substitute the displayed v1.37.1 string or the payload
image annotation for proof of the installed kubelet build.

The candidate source establishes these conditional installation rules:

- [Startup client path](https://github.com/openshift/kubernetes/blob/45f8abebafb080978a1d422f78c49ef4e9ba80e7/cmd/kubelet/app/server.go#L1043)
  calls bootstrap configuration loading before constructing its client manager.
  [Bootstrap validity checks](https://github.com/openshift/kubernetes/blob/45f8abebafb080978a1d422f78c49ef4e9ba80e7/pkg/kubelet/certificate/bootstrap/bootstrap.go#L232)
  inspect the effective kubeconfig and every supplied certificate's expiry.
- [File-store loading](https://github.com/openshift/kubernetes/blob/45f8abebafb080978a1d422f78c49ef4e9ba80e7/staging/src/k8s.io/client-go/util/certificate/certificate_store.go#L61)
  prefers the current combined PEM, then explicit paths and fallback files.
  The combined file contains certificate(s) followed by private key; normal
  writes use 0600. A missing current link may invoke interrupted-update recovery.
- [Serving-manager selection](https://github.com/openshift/kubernetes/blob/45f8abebafb080978a1d422f78c49ef4e9ba80e7/pkg/kubelet/kubelet.go#L951)
  requires effective server TLS bootstrap and its rotation feature gate. Its
  [client/server stores](https://github.com/openshift/kubernetes/blob/45f8abebafb080978a1d422f78c49ef4e9ba80e7/pkg/kubelet/certificate/kubelet.go)
  use the corresponding `kubelet-client` and `kubelet-server` prefixes. A serving
  SAN/template mismatch can trigger new rotation immediately.
- The [signer path](https://github.com/openshift/kubernetes/blob/45f8abebafb080978a1d422f78c49ef4e9ba80e7/pkg/controller/certificates/signer/signer.go#L157)
  checks approval, signer, subject and usages; the reviewed signing path does not
  require the administrator requester to pretend to be the certificate subject.
  Runtime admission/RBAC and actual issuance still must succeed independently.

Recheck the existing cluster ID, Node UID/machine identity, domain UUID/disks,
allocations, strict SSH, synchronized clocks, normal API TLS and current signer
chains. The verified recovery TLS route may be used for read-only observation if
normal serving leaves expired again; do not create/approve requests until normal
API TLS/readiness and KCM authentication are restored. No TLS bypass or signer
repair is included.

Inspect effective flags/configuration and public kubeconfig references without
exporting credentials. Require client rotation enabled, cert directory
`/var/lib/kubelet/pki`, client certificate **and key** references to
`kubelet-client-current.pem`, and no embedded client credential taking precedence.
Require server TLS bootstrap/rotation manager selection and no conflicting
explicit serving-file configuration. Both current paths must be ordinary
symlinks to the preserved expected store; interrupted `*-updated.pem` state or
unexpected files stops this scope. Capture ownership/mode/SELinux metadata and
systemd stop behavior, including stop hooks/propagation. Stop if stopping kubelet
would intentionally stop CRI-O, static pods or other services. Do not assume the
unit semantics from generic Kubernetes instructions.

Derive the serving DNS/IP template from the configured node name/address
selection and freshly verified guest NIC/MAC, hostname, address/route and network
configuration. Reconcile it with the API Node addresses and prior domain NIC.
The old SANs or a stale Node object alone are insufficient. Require exactly the
expected master-0 DNS name and independently verified SNO internal IP, with no
extra names, IPs, email or URI SANs. If the effective address template differs,
stop rather than broadening SANs.

## Generate and independently bind both keys

Create a new root-owned 0700 recovery directory on SNO under the existing kubelet
PKI directory, with a unique run ID and overwrite refusal. Use umask 077. Generate
separate RSA-2048 keys into new 0600 files using `openssl genpkey`; never write
keys to terminal output, transfer archives or controller evidence. Use minimal
explicit OpenSSL request configurations rather than inheriting host defaults.

| Role | Subject | Kubernetes signer/usages |
| --- | --- | --- |
| Client | CN=`system:node:master-0`, sole O=`system:nodes`, no other subject fields or SANs | `kubernetes.io/kube-apiserver-client-kubelet`; digital signature, key encipherment, client auth |
| Serving | Same CN/O, only the verified DNS/IP SAN set | `kubernetes.io/kubelet-serving`; digital signature, key encipherment, server auth |

For each role, collect only its public CSR and public-key derivation over strict
SSH. Independently derive SPKI DER from the guest-held private key **in place**
and hash it. Compare it with SPKI extracted from the CSR, verify the CSR's own
signature, and require the two roles' keys to differ.

The controller then generates a fresh unpredictable 32-byte nonce. Its signed
envelope binds run ID, role, cluster ID, Node UID/name and the CSR DER digest.
Have SNO sign the exact envelope locally using that role's private key via
`openssl dgst -sha256 -sign`; transfer only the signature. Verify it using the
CSR public key. Reject replayed/different envelopes and cross-role signatures.
Record this separately acquired possession proof, not merely a copied CSR hash.

## Create and approve exactly the two controlled requests

Use the existing administrator identity, without impersonation or RBAC changes.
Create new names `sno-credential-recovery-<run-id>-client` and `...-serving`, with
only their validated public request bytes, exact signer/usages and
`expirationSeconds: 86400`. The API records the real administrator requestor;
the node CN/O are the requested certificate subject. Do not forge bootstrapper
username/groups. A name collision is a refusal, not permission to replace it. The pinned
[normal client approver](https://github.com/openshift/kubernetes/blob/45f8abebafb080978a1d422f78c49ef4e9ba80e7/pkg/controller/certificates/approver/sarapprove.go#L62)
can approve a matching client request after a SubjectAccessReview of its real
requestor, including an authorized administrator. Thus **creation itself may
trigger approval/issuance**; the complete independent key proof must precede
creation, not merely manual approval. This is distinct from the KCM recovery
controller, which was not itself a CSR approver.

Refetch each object and bind its UID, resourceVersion, full request bytes/digest,
role SPKI, signer, usages, requested lifetime, creation time and actual requestor
to the private plan and nonce evidence. Preserve all existing requests unchanged. For a manual approval, require the
controlled object still pending/unissued with no unexpected conditions. If an
existing controller already approved/issued this exact controlled request,
record and corroborate that action against the known policy/actor, skip manual
approval and apply all issuance checks below. An unexplained approval, denied or
failed request is a stop, not permission to use it. Never issue a second approval
to an already processed object.

Approve through a resourceVersion-protected update of **that exact object's
approval subresource**, preserving its UID/spec and adding only an Approved=True
condition with an explicit controlled-recovery reason/time. The intended CLI is:

```sh
oc --kubeconfig="$EXISTING_ADMIN_KUBECONFIG" replace \
  --raw="/apis/certificates.k8s.io/v1/certificatesigningrequests/$CONTROLLED_CSR/approval" \
  -f "$VALIDATED_APPROVAL_OBJECT"
```

The approval object is a fresh validated API snapshot retaining its UID and
resourceVersion, not a recreated manifest without concurrency binding. A
[resource-version conflict](https://kubernetes.io/docs/reference/using-api/api-concepts/#resource-versions)
or changed identity/request/status stops that approval; do not refetch-and-approve
blindly, use force, or fall back to bulk/name-only approval. Approval/issuance is
irreversible; deleting a CSR is not credential revocation.

Allow at most five minutes for each issued response within the overall window.
Validate request/issued SPKI equality against the independently proven key,
exact subject, usages/EKU, SANs, current NotBefore/NotAfter and issuer chain
against the actual API client or kubelet-serving trust bundle. Require at least
12 hours remaining and a lifetime consistent with the 24-hour request and signer
policy. Do not append expired historical certificates to a combined PEM. If one
request fails, preserve the issued credential and stop without approving any
additional request or modifying either current store.

## Install while kubelet is briefly stopped

Before stopping, have both issued credentials and matching keys fully validated
on SNO. Build two new combined PEM files there, leaf first and corresponding
private key last, 0600 root-owned, without overwriting old files. Verify both
pairs locally, fsync files, restore/verify their normal SELinux labels using the
existing path policy only. Record old current-link targets and metadata in a
guest-local 0700 backup directory; retain all original target files unchanged.
Recheck for competing automatic rotation before stopping; if a current store
already recovered or changed unexpectedly, stop for review rather than overwrite.

Reserve five minutes for the install/start segment and at least 15 minutes for
parking. Stop only kubelet with the inspected unit semantics. Do not stop CRI-O
or static pods. Require kubelet fully inactive before replacing either link,
and recheck both original targets and absence of interrupted-update links.
Keep normal API observation active. Do not start this segment after minute 35.

Use **two atomic symlink replacements while kubelet is stopped**, not a claim of
an atomic pair transaction. Create unique temporary symlinks to the validated
absolute new combined-file paths on the same filesystem; `os.replace` each over
its corresponding current symlink, with no missing-current gap, then fsync the
directory and validate both resulting pairs, targets and metadata. Never replace
an unexpected ordinary file or edit kubeconfig/bootstrap/rotation settings.

If either replacement fails before startup, keep kubelet stopped, restore **both
prior symlink targets** using the same atomic method, validate original state,
then start kubelet once and stop this repair. This restores the prior expired
credential state; it does not undo issuance or claim a healthy rollback. If even
restoration/startup fails, preserve evidence and report the exact condition; no
forced shutdown or wider repair is included.

Otherwise start kubelet once with both new pairs selected. If startup succeeds
but later health checks fail, do not repeatedly restart or restore expired
credentials. Capture the precise blocker and park according to the remaining
budget. Guest OS crashes or power loss can interrupt this two-link sequence;
preserve the recovery journal/targets and do not improvise on a later boot.

## Prove consumption, qualify and park

Client: require fresh node Lease and heartbeat/Ready evidence with the same Node
UID, plus successful API audit requests as `system:node:master-0` carrying an
X509SHA256 credential ID matching the newly issued client leaf. Mere file
presence or stale Ready=True is insufficient.

Serving: perform a trusted TLS handshake to the actual kubelet serving port using
the existing API kubelet-serving CA and verified hostname/IP. Require the served
leaf to match the issued serving certificate exactly, with valid chain, usage
and SANs. Do not bypass verification or approve a new unbound manager request
if immediate rotation selects another key. Observe both credential proofs and
advancing health at least 60 seconds apart.

If the time budget permits, rerun the established SNO prerequisites and pinned
exploratory GitOps fixture/HTTP qualification, reporting each actual result.
Do not claim full recovery merely from API/kubelet certificate success. Record
manual recovery separately from baseline transition results. All transition
cases, new-node approvals, HA routing and topology confirmation remain outside
this scope.

End work by minute 45; reserve the final 15 minutes for clean SNO shutdown and
AWS stopped verification. Keep staged guests off, retain auto-stop, preserve
evidence privately and record remaining certificate lifetimes before parking.
No resize, rebuild, provisioning rerun, CA/key export, policy relaxation,
etcd restore or signer Secret deletion is authorized by this proposal.

## Offline preparation checks and limits

The standalone [cryptographic/store fixtures](../lab/sno_recovery_crypto_fixture_test.go)
exercise independent SPKI/nonce proof, cross-role/replay rejection, combined PEM
loading with Go TLS, client/server chain and SAN checks, wrong-key rejection,
0600 files and restoration after a failed second link replacement. These use
disposable local keys only; they do not prove live admission/RBAC, actual guest
build/configuration, SELinux, unit behavior or signer issuance. Those remain
mandatory execution preflight gates. No lab start, new live key, CSR, approval,
file installation or service action occurred during this preparation.
