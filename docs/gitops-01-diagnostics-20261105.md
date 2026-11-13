# Trusted guest diagnosis completed; certificate recovery blocked

Read-only diagnosis on November 5 established strict SSH access to both staged
guests without changing guest-agent policy or accepting an unverified host key.
It also found an expired SNO kubelet client certificate. **Current platform and
GitOps health are unqualified. All 15 transition cases remain Not run.**

The final read-only API capture began at **21:19:15 UTC**. It contained one
registered node, master-0, with a cached Ready=True condition whose last heartbeat
was **19:15:49 UTC**. The cached operator conditions did not report unhealthy
operators, but those records do not establish fresh health. Both Infrastructure
topologies remained SingleReplica. The qualification controller never obtained a
passing fresh snapshot; captures that failed during OpenShift Route discovery
were preserved privately. Its 60-second polling was stopped early once a precise
certificate blocker was proven, within the one-hour diagnostic limit.

| Finding | Evidence and limit |
| --- | --- |
| Trusted guest access | Two distinct Ed25519 PUBLIC host keys read from the preserved, shut-off disks with guestfish read-only, explicit qcow2 and XFS `ro,norecovery`; expected domain UUID/disk bindings and before/after size, mtime and inode matched |
| SSH validation | Both guests authenticated with strict host-key checking against that offline handoff; existing hypervisor client key used in place, no private key exported |
| Guest bootstrap | Kubelet and CRI-O active; first-boot image pull completed successfully; no current image-signature rejection was observed |
| SNO certificate | Trusted existing SNO SSH exposed public certificate metadata: subject system:node:master-0; validity 18:46:47–20:28:24 UTC on November 5; expired at inspection; kubelet logs report no valid client certificate and anonymous registration failures |
| Pending client CSRs | Five: master-0 has one fresh request; master-1 and master-2 each have one stale and one fresh request. All use the kube-apiserver-client-kubelet signer and node-bootstrapper service account |
| Request timing | Stale new-guest requests were created at 19:11:11 UTC, four seconds after the earlier zero-pending snapshot at 19:11:07 UTC. Fresh requests were created at 21:07:51–52 UTC after restart |
| Key binding | All five requests have different public SPKIs; request self-signatures verified. API request contents are not independent proof that a guest currently holds that pending key |
| Safety boundary | Zero CSR approval commands; no certificate repair, provisioning rerun, guest-agent override, SSH/TLS bypass, image-policy relaxation, HA gateway mutation or topology confirmation |
| Parking | All three guests shut down cleanly; AWS host verified stopped at 21:20:30 UTC; disks and four-hour auto-stop preserved |

The latest persisted SNO client key's derived public SPKI differs from its fresh
pending request. The new guests have no issued client certificate/key at the
inspected configured store paths. Do not reuse stale request pins after restart,
substitute SSH keys for kubelet CSR keys, or manufacture serving-key pins before
those keys exist.

Upstream Kubernetes v1.37.1's certificate manager generates the pending client key
in memory, waits for issuance, then writes the certificate and private key to its
file store. Thus the observed lack of a persisted pending key is consistent with
that flow. No ordinary read-only endpoint exporting an independently corroborated
pending key was found in that path. Sources: [certificate manager](https://raw.githubusercontent.com/kubernetes/kubernetes/v1.37.1/staging/src/k8s.io/client-go/util/certificate/certificate_manager.go),
[file store](https://raw.githubusercontent.com/kubernetes/kubernetes/v1.37.1/staging/src/k8s.io/client-go/util/certificate/certificate_store.go),
and [kubelet wiring](https://raw.githubusercontent.com/kubernetes/kubernetes/v1.37.1/pkg/kubelet/certificate/kubelet.go).
The cluster reported v1.37.1, but the downstream kubelet source revision has not
been bound to this upstream tag; treat this as explanatory source evidence.
No process-memory inspection or instrumentation was attempted.

The signing chain and other certificate lifetimes were **not fully assessed**.
An expired leaf does not prove that approving one CSR will recover the platform.
The next scope should first prepare a bounded SNO recovery procedure, inspect
signer/chain validity and exact existing-node identity, and present the proposed
mutation for separate authorization. Recover and freshly requalify SNO/GitOps
before choosing any new-node approval path. The existing two-node approver is
not an existing-SNO recovery mechanism; its independent client/serving pin gates
remain closed. No repair attempt was used in this diagnostic milestone.

## Source and validation

[`check-ssh-key-handoff.py`](../lab/check-ssh-key-handoff.py) validates separately
collected private expected/observed identity JSON and emits a new private
`known_hosts` bundle. It makes no live calls and cannot itself attest that a
capture was read-only; the operator must preserve that acquisition evidence.
Inputs require exactly master-1/master-2, matching domain/UUID/disk, shut-off
before/after, `read_only: true`, `mount_options: ro,norecovery`, successful capture,
unchanged positive size/mtime/inode, and exactly one distinct valid Ed25519 public
key per guest. Private-key markers and duplicate JSON keys are rejected.

```sh
python3 lab/check-ssh-key-handoff.py --expected PRIVATE_EXPECTED.json \
  --observed PRIVATE_CAPTURE.json --output-dir NEW_PRIVATE_DIRECTORY
python3 -m unittest discover -s lab -p 'test_check_ssh_key_handoff.py'
```

The 0700 output directory contains 0600 `known_hosts` and
`sanitized-handoff.json`. **Both are private**: the latter retains identity and
public-key acquisition evidence despite its filename. No raw handoff bundle,
UUID, disk path, host address or key material is included in the public-facing
[diagnostic binding](gitops-01-diagnostics-20261105.json).
Focused tests cover failed setup, timeout/failed capture, incomplete evidence,
identity/state/stat mismatch, malformed/private/duplicate keys, duplicate JSON
and output permissions. The actual handoff passed and both strict SSH sessions
succeeded. No new HTTP acceptance observation ran during this diagnosis.

The earlier complete 600/600 fixture observation remains historical. The boot
probe's 1274/1274 recorded successes remain an intentionally incomplete
3600-second observation, with no transition/outage SLA. Full three-node capacity,
HA routing and all transition cases remain unqualified.

Intervention recorded separately: the first SNO start found the libvirt bridge
absent. Read-only network discovery activated the existing modular daemon and
its autostart network; the subsequent start succeeded without changing XML,
autostart or policy. The same r7i.2xlarge, SNO 8-vCPU/24-GiB allocation and two
4-vCPU/16-GiB guests were preserved. Raw logs and captures remain private.
