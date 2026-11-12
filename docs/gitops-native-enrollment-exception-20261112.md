# Scoped native node enrollment — November 12, 2026

The user explicitly answered **“Allow standard enrollment for these two nodes”** to the request to verify each native certificate request against the guest identity, local kubelet log, subject and signature instead of a separately captured key fingerprint.

This exception applies only to the two new control-plane nodes in the isolated gobase fixture. The existing independent-key approver remains unchanged. Native kubelet key generation and normal certificate rotation remain unchanged; no private key is exported or replaced. This method must not be described as establishing an independent guest public-key fingerprint.

Before any approval, bind the retained domain UUID and trusted SSH host identity to the intended node, use the current boot and kubelet process journal to identify the current request, verify its signature, exact subject, signer, requester, usages and permitted addresses, and preserve request UID/spec/resourceVersion preconditions during approval. Pre-shutdown requests are ineligible because their unissued keys were held in memory.

The November 11 observation is interrupted and retained as incomplete. The resumed run must use separate evidence and fresh continuous observations; it cannot establish coverage across the shutdown. No node registration, three-node capacity, transition completion, support compatibility or availability verdict follows from this authorization.

## Serving request verification

The pinned kubelet source at Kubernetes commit `d2b770f4c94636a992534a8d3156b6b2d8e82ac3`, `pkg/kubelet/certificate/kubelet.go`, derives serving SANs from the Node addresses and does not invent an FQDN. The live first target emitted exactly `DNS:master-1` and its planned InternalIP. The observed node requester groups are `system:nodes` and `system:authenticated`; the native ECDSA request uses digital signature and server auth. The pinned certificate manager adds key encipherment for RSA requests.

The separate approver derives the allowed SANs from a UUID-bound Node and the trusted guest address, rejects additional addresses, verifies the previous issued bootstrap client certificate against the authenticated API's public client-CA ConfigMap, and compares ordered public certificate fingerprints against the guest's native current client certificate chain. Only certificate PEM blocks are collected; private-key contents are not exported. Current boot, process and request provenance are rechecked before a UID/spec/resourceVersion-protected approval. This is the scoped standard native method, not independent key pinning.
