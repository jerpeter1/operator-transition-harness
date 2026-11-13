# Proposed SNO automatic certificate-recovery observation

Prepared November 11, 2026 after the [certificate assessment](sno-certificate-assessment-20261111.md).
**Approved and executed; [results](sno-automatic-recovery-results-20261111.md).**
The remainder preserves the reviewed scope. The lab is stopped after the run. This scope
replaces Phase A's stop-on-normal-API-TLS-failure rule only for the bounded run
below. It permits observing built-in recovery through a separately verified
recovery TLS identity; it does not permit skipping certificate verification.

## Installed source binding and lifetime finding

The immutable installed payload digest is
`sha256:7ff38a397758086946e04ec5805dfe1f975bb005bb5853aeed50821fca5a6f1c`.
Its release metadata's component image digests match both the November 5
Deployment captures and November 11 static-pod container references.

| Component | Payload-declared source revision | Vendored library-go dependency |
| --- | --- | --- |
| API operator | [cc0ed4791d5802e613e33e89b97c9b18b1786a8a](https://github.com/openshift/cluster-kube-apiserver-operator/tree/cc0ed4791d5802e613e33e89b97c9b18b1786a8a) | `v0.0.0-20261030161254-298cf2d19148` |
| KCM operator | [c5551c1428d12edd17eb97d80cca43ee45b113cc](https://github.com/openshift/cluster-kube-controller-manager-operator/tree/c5551c1428d12edd17eb97d80cca43ee45b113cc) | `v0.0.0-20261016185738-b2ae89191cc2` |

This binds the recovery operator source through payload build annotations and
observed image digests. It is not a reproducible-build attestation and does not
bind the separate kubelet binary's downstream source. Review uses the vendored
files at these exact operator commits, not unrelated local dependency versions
or current upstream main.

The API operator's [rotation configuration](https://github.com/openshift/cluster-kube-apiserver-operator/blob/cc0ed4791d5802e613e33e89b97c9b18b1786a8a/pkg/operator/certrotationcontroller/certrotationcontroller.go#L123)
unconditionally divides its development rotation day by 60. Its default
`monthPeriod = 30 * rotationDay` is therefore **12 hours**, used by external and
internal API serving leaves and the KCM client leaf. The ShortCertRotation
feature is a separate override; the earlier capture has that feature disabled.
ConfigurablePKI can also affect effective policy; live issued cert metadata must
be checked rather than assuming source defaults are every certificate's lifetime.
The November 5-to-6 API/KCM leaves have about 12 hours of validity, consistent with this default.

This adds a distinct cause to the earlier initial-signer rollover explanation:
parking a development build also leaves deliberately short-lived API/KCM leaves
to expire. Preserving disks keeps identity; it does not cause expiry or pause
time. Even successful recovery would not make multi-day parking safe for these
leaves. Do not lengthen validity, change feature gates or alter this nightly to
avoid the issue within this scope.

## What built-in recovery can change

The pinned API [static-pod template](https://github.com/openshift/cluster-kube-apiserver-operator/blob/cc0ed4791d5802e613e33e89b97c9b18b1786a8a/bindata/assets/kube-apiserver/pod.yaml#L189)
contains `kube-apiserver-cert-regeneration-controller`; the captured current
manifest contains that container with the matching image. Its
[command](https://github.com/openshift/cluster-kube-apiserver-operator/blob/cc0ed4791d5802e613e33e89b97c9b18b1786a8a/pkg/cmd/certregenerationcontroller/cmd.go#L133)
runs expired-only certificate rotation and a client CA-bundle controller. That
rotation includes the expired API serving and KCM client leaf resources.
Certificate synchronization then makes API resources available in the mounted
certificate tree. The [CA-bundle controller](https://github.com/openshift/cluster-kube-apiserver-operator/blob/cc0ed4791d5802e613e33e89b97c9b18b1786a8a/pkg/cmd/certregenerationcontroller/cabundlesyncer.go#L25)
explains its role in restoring KCM/scheduler client trust.

The pinned KCM [recovery command](https://github.com/openshift/cluster-kube-controller-manager-operator/blob/c5551c1428d12edd17eb97d80cca43ee45b113cc/pkg/cmd/recoverycontroller/cmd.go#L128)
rotates expired signer material and [syncs CSR CA/signer resources](https://github.com/openshift/cluster-kube-controller-manager-operator/blob/c5551c1428d12edd17eb97d80cca43ee45b113cc/pkg/cmd/recoverycontroller/csrcontroller.go#L168).
These operations are not CSR approval or direct CSR signing. No newer opt-in
`node-cert-recovery` approver is wired into this reviewed pinned recovery path;
do not import that behavior from upstream main or enable a new policy switch.
Other normal controllers may process pending requests automatically after boot;
the run must record that rather than promising zero automatic approvals.

Both recovery commands need an authenticated API connection and initial feature
gate observation, which has a one-minute startup timeout. The library rotation
controller has periodic reconciliation; KCM's wrapper also has a three-minute
wait for an old listener. These are implementation details, **not recovery SLAs**.
The short prior diagnostic window did not capture these controllers' logs or
establish why normal serving certificates had not yet recovered.

## Exact proposed run

Total wall-clock limit: **60 minutes**, measured from host start request.
Observation ends by minute 45; reserve 15 minutes for clean parking. Finish
earlier on success or a precise blocker. Keep both staged guests off throughout.

1. Preserve the last private evidence and start only the same smaller host.
   Recheck established strict SSH, host identity, auto-stop, domain UUID/disk
   bindings and allocations. Confirm both new guests are off. Abort on mismatch.
2. Start only the existing SNO. Normal controller writes, certificate/key
   regeneration, CA-bundle synchronization and automatic processing of existing
   requests are included. Staged guests being off does not guarantee that an old
   request cannot be processed by another controller. Record actual effects.
3. Reconfirm synchronized host/guest clocks, actual current manifests/images and
   the public recovery certificate/trust anchor over established strict SSH.
   Compare against the trusted November 11 capture. A different unexpected root,
   identity, image or invalid recovery chain stops the run; do not accept a root
   obtained only from an unverified network response.
4. Try normal API TLS and the recovery SNI identity separately. The captured
   `localhost-recovery` leaf and its root are valid through November 2036; offline
   signature/path, hostname and server-purpose verification passed. This proves
   the captured certificate, not that a live recovery endpoint will answer.
   Verify the live endpoint against that trusted root before any authenticated
   request. Failure to establish this trusted route within five minutes after
   SNO starts is a blocker; capture logs and park.
5. Use the existing admin kubeconfig in place on the hypervisor. Its public client
   leaf is time-valid through 2036, but live authorization remains untested.
   A session-only command may override **server, SNI and public CA path**, leaving
   credential material in the original kubeconfig. The intended read pattern is:

   ```sh
   oc --kubeconfig="$EXISTING_ADMIN_KUBECONFIG" \
     --server="https://$VERIFIED_SNO_ADDRESS:6443" \
     --tls-server-name=localhost-recovery \
     --certificate-authority="$VERIFIED_PUBLIC_RECOVERY_CA" \
     --request-timeout=10s get --raw='/readyz?verbose'
   ```

   These variables refer to privately verified existing paths/address; do not
   change persisted kubeconfig, DNS, trust policy or credentials. No insecure
   flag is permitted. If the SNI route cannot be verified or admin authorization
   fails, stop; do not substitute a token or repair authentication in this run.
6. Once authenticated, capture fresh CSRs, nodes/leases, operator status,
   infrastructure, feature gates/PKI public policy and relevant pod status.
   Capture only selected public certificate fields for named resources; never
   fetch a complete Secret object into evidence. Retain private UTC start/end
   times, command exit status and failed captures explicitly.
7. Observe every 60 seconds with deterministic bounded polling. Track API/KCM
   served and mounted public fingerprints/validity, controller restart counts,
   fresh CSR approval/issuance conditions and normal API TLS. Use strict guest
   SSH plus `crictl` to capture bounded logs for the actual API regeneration,
   API/KCM cert-syncer and KCM recovery containers; kubelet log streaming may be
   unavailable because its own serving certificate expired. Do not restart or
   manually invoke those containers. Capture logs initially, on material change
   and at the stop decision; keep raw logs private.
8. If normal API TLS succeeds, verify current serving chain/name, fresh KCM
   client certificate and evidence it is loaded/authenticating. Preserve current
   CSR/node/lease state. Two observations at least 60 seconds apart establish
   the recovery result's immediate stability, not full platform qualification.
   If SNO kubelet still needs approval, stop at that named blocker without
   approval. Fresh SNO/GitOps qualification remains a subsequent gate.
9. Stop observation after 15 consecutive minutes with no material recovery
   progress, or at minute 45 regardless of progress. Progress means changed
   relevant certificate state, successful normal TLS/authentication, or a
   substantive controller reconciliation change, not repeated errors/new log
   timestamps. Capture the precise blocker and preserve evidence. Cleanly shut
   down SNO, confirm both other guests remain off, stop AWS and verify stopped.
   Preserve the timer. A failed graceful stop requires reporting the specific
   condition; forced shutdown is not part of this approval.

## Boundaries and review result

This run allows the existing controllers' automatic certificate mutations and
ordinary boot/parking only. It includes no operator-issued CSR approval, Secret
deletion, certificate/key replacement, service restart, manual recovery-controller
launch, ConfigMap opt-in, trust-policy exception, clock change, etcd restore,
resize, rebuild, provisioning rerun, HA routing or topology confirmation.
Do not run the toolbox `refresh-certificates.sh`: it deletes signer Secrets and
needs API access; that is a different mutation from the proposed observation.

Manual SNO approval remains blocked until a current candidate and independent
key-possession evidence are reviewed. An approval cannot be rolled back by
deleting its CSR. If built-in recovery stalls, the deliverable is a precise
failure and a separately reviewed next action, not expanded repair authority.

Public source metadata and complete certificate-bundle checks were reviewed
offline; payload image digests were matched to captured manifests. No cluster
start or recovery command ran during this preparation. Execution requires
approval of this **60-minute SNO-only automatic-recovery observation**, including
its explicit continuation past normal API serving-certificate expiry using the
verified recovery identity.
