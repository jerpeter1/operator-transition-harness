# LVMS approved nightly policy and successor verification

The first LVMS fresh-SNO setup did not reach Kubernetes bootstrap. The guest's
`machine-config-daemon-pull.service` repeatedly rejects the pinned machine-config
image with “A signature was required, but no signature exists.” No LVMS operator,
PVC or live case has run; all three cases remain Not run. This is a setup failure,
not an LVMS operator verdict.

The new builder omitted the broad experimental image-policy-disable option used
by the earlier GitOps builder. The current guest retains signature enforcement;
neither policy nor trust was weakened to investigate. Read-only diagnosis used
the exact retained libvirt UUID, a trusted VM-display SSH fingerprint, a matching
public-key scan and strict SSH. Earlier trust files and private keys are intact.

## Approved scope and preserved proposal

`fixtures/lvms-data/nightly-policy-proposal.json` enumerates **197 exact image
digests** from the already pinned payload:

`registry.ci.openshift.org/ocp/release-5@sha256:7ff38a397758086946e04ec5805dfe1f975bb005bb5853aeed50821fca5a6f1c`

The proposal generator adds Docker policy exceptions for those complete
`quay.io/openshift-release-dev/ocp-v5.0-art-dev@sha256:…` references only. It
preserves the captured default, atomic policies, general Docker scopes, signature
public keys and identity rules. It does not use the broad experimental disable
flag. Digest integrity remains checked, but these listed images would not need a
signature on the isolated LVMS test guests. All unlisted references retain their
existing policy. Exact-digest scopes and most-specific matching are supported by
the [containers/image policy specification](https://github.com/containers/image/blob/main/docs/containers-policy.json.5.md).

The full proposed policy and master MachineConfig are retained privately as
`lab/private/lvms-full-20261116/exact-digest-policy-proposal.json`; the reviewable
source and allowlist are in private draft PR4. On November 16 the user explicitly
answered **Allow pinned digests** for exactly these 197 digests on the three
isolated LVMS guests. The original proposal's false authorization/application
fields are preserved as historical review evidence; a separate owner-only receipt
records the approval and proposal/policy hashes. The AWS host, old guests,
credentials and unrelated rules/settings remain outside the exception's scope.

The clean `lvms-full-20261116-policy1` successor uses a separate encrypted pool,
preserving the failed setup and GitOps pools read-only. Its image built
successfully, and the actual Agent ISO contains exactly the approved MC. At its
natural halt, the stopped disk's final-master boot artifact verified with all
197 exceptions in both effective Ignition policy and full rendered master MC.
The lifecycle gate was restored to normal before installed-OS startup. Actual
guest policy-engine and platform qualification remain; all LVMS cases are Not run.

The first verifier refused an empty default `replace.verification` object as an
active replacement. Its source/refusal were preserved. The corrected v2 checks
for an actual replacement source and passed seven focused tests. Re-reading the
same disk produced the same artifact hash and a successful proof; no guest
configuration was repaired or rewritten during that check.

## Required successor gates

1. Preserve the failed setup's OS disk, NVRAM, source, policy and raw diagnostics.
   Park it cleanly; no forced repair or hidden retry.
2. Prepare the approved clean successor fixture with a custom master
   MachineConfig containing the complete preserved policy plus exact exceptions.
   Keep the broad disable flag unset.
3. Before the final installed master OS starts, prove that its **resolved outer
   Ignition** contains the exact approved policy, not merely an extra manifest
   or emptied encapsulated MC. Verify the full rendered master policy at
   `/etc/mcs-machine-config-content.json`; the firstboot encapsulated MC
   intentionally has empty Ignition. Verify the two added guests receive the
   same persistent master policy. The final SNO config is generated during
   bootstrap, so the live installer must run first under the inspection gate.
4. Semantic/byte comparison before activation must show no rule changes outside
   the enumerated digests. After the final OS starts and before LVMS
   qualification, check an allowed digest and unlisted digest in the protected
   repository with the actual guest policy implementation.
5. Requalify resource/storage admission and the fresh SNO. Record the policy
   exception as authorized fixture configuration before any LVMS baseline.

No waiting process, timeout or source test constitutes a completed installation.
The active LVMS goal remains incomplete. The first failed setup and eventual
successor must remain separately identifiable.

## Pinned bootstrap-path evidence

The payload metadata pins MCO to `e7ff4302a433956ae22365aa73aa683d3707fb5c`.
At that revision, the [bootstrap server](https://github.com/openshift/machine-config-operator/blob/e7ff4302a433956ae22365aa73aa683d3707fb5c/pkg/server/bootstrap_server.go#L100)
parses the master MachineConfig's Ignition into the returned outer configuration.
The [encapsulation appender](https://github.com/openshift/machine-config-operator/blob/e7ff4302a433956ae22365aa73aa683d3707fb5c/pkg/server/server.go#L133)
empties only the copy embedded for firstboot MCD. This confirms the normal MCO
serialization behavior at the payload's exact revision.

The same payload pins assisted-service to
`e600c61b3bae4ac873fa3d1ac6632dfd5a3b6ab4`. Its
[single-control-plane branch](https://github.com/openshift/assisted-service/blob/e600c61b3bae4ac873fa3d1ac6632dfd5a3b6ab4/internal/ignition/installmanifests.go#L297)
uses `create single-node-ignition-config`, then
[renames the BIP bootstrap artifact and writes version-only master/worker files](https://github.com/openshift/assisted-service/blob/e600c61b3bae4ac873fa3d1ac6632dfd5a3b6ab4/internal/ignition/installmanifests.go#L545).
This is a distinct generation route. Normal MCO behavior alone cannot prove that
the Agent SNO installed-OS Ignition receives the proposed policy.

The exact installer path is now located: custom `openshift/*.yaml` manifests
feed bootstrap MCC; BIP fetches local MCS `original-master.ign`, and its
[master-update template](https://github.com/openshift/installer/blob/970dca4c46db1c163cec79146dd6e4b3de0b6b5c/data/data/bootstrap/bootstrap-in-place/files/opt/openshift/bootstrap-in-place/master-update.fcc#L4)
merges that into `master.ign`, which
[coreos-installer consumes before a normal reboot](https://github.com/openshift/installer/blob/970dca4c46db1c163cec79146dd6e4b3de0b6b5c/data/data/bootstrap/bootstrap-in-place/files/usr/local/bin/install-to-disk.sh.template#L18).
The failed guest's bootkube unit has the final post-BIP description from that
template. This confirms the observed failure was final OS firstboot, not the
initial bootstrap environment.

## Declared pre-baseline inspection intervention

For the successor's initial SNO only, set libvirt `on_reboot` and `on_crash` to
`destroy`, leaving `on_poweroff=destroy` and all hardware unchanged. The pinned
final installation's normal reboot then leaves the VM off before installed-OS
startup. Observe the actual lifecycle event, classify any earlier halt, and
inspect only the stopped successor disk with `guestfish --ro`. Do not open a
running successor disk. Earlier Agent transitions are not assumed identical.

`lab/lvms_policy_artifact.py` resolves embedded data-URL Ignition merges and
checks the exact policy, preserved rules, full rendered master MC and final
post-reboot bootkube unit. External unresolved configuration, conflicting policy
files or missing evidence block progression. Restore original reboot/crash
`restart` behavior only after that proof, before starting the final OS and before
any baseline. No guest OS service, permission or broad-policy flag is changed.
Record this as a setup intervention, separately from baseline results. The
setup source snapshot is in `lab/lvms-policy-run-20261116/`.

Approval and a verified ISO extra manifest are not successful installed-OS or
LVMS results; actual final artifact and runtime evidence remain required.
