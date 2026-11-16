# LVMS setup blocked by unsigned nightly images

The first LVMS fresh-SNO setup has not reached Kubernetes bootstrap. The guest's
`machine-config-daemon-pull.service` repeatedly rejects the pinned machine-config
image with “A signature was required, but no signature exists.” No LVMS operator,
PVC or live case has run; all three cases remain Not run. This is a setup failure,
not an LVMS operator verdict.

The new builder omitted the broad experimental image-policy-disable option used
by the earlier GitOps builder. The current guest retains signature enforcement;
neither policy nor trust was weakened to investigate. Read-only diagnosis used
the exact retained libvirt UUID, a trusted VM-display SSH fingerprint, a matching
public-key scan and strict SSH. Earlier trust files and private keys are intact.

## Concrete proposal, not authorized or applied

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
source and allowlist are in private draft PR4. Both `authorized` and `applied`
are false. Only the three isolated control-plane guests are proposed targets;
the AWS host, old guests, credentials and unrelated settings are outside scope.

## Required gates after an explicit user decision

1. Preserve the failed setup's OS disk, NVRAM, source, policy and raw diagnostics.
   Park it cleanly; no forced repair or hidden retry.
2. On approval, prepare a clean successor fixture with a custom master
   MachineConfig containing the complete preserved policy plus exact exceptions.
   Keep the broad disable flag unset.
3. Before boot, prove that the **outer installed-OS/SNO bootstrap Ignition**
   contains the exact proposed policy, not merely an extra manifest or
   encapsulated MachineConfig. Verify the persistent rendered master policy and
   that both added guests receive the same policy. The manifest alone is not
   sufficient proof of the Agent/SNO rendering path.
4. Check an allowed digest and an unlisted digest in the protected repository
   with the actual policy implementation. Semantic comparison must show no
   changes outside the enumerated digest keys.
5. Requalify resource/storage admission and the fresh SNO. Record the policy
   exception as authorized fixture configuration before any LVMS baseline.

No waiting process, timeout or source test constitutes a completed installation.
The active LVMS goal remains incomplete. The first failed setup and eventual
successor must remain separately identifiable.
