# GITOPS-02 causal-freshness v2 reassessment

`lab/check-gitops-02-freshness.py` reads a versioned bundle of four base64
artifacts, verifies each decoded JSON byte string against its SHA-256, and
writes a new report without altering the original collector evidence or v1
`Blocked` result. The bundle protocol is
`gitops-02-causal-freshness-v2`; the artifacts are `original_evidence`,
`original_result`, `restoration_capture`, and `audit_capture`. Each entry has
exactly `base64` and lowercase-hex `sha256` fields. Decoded size limits are
16 MiB for original evidence and restoration, 2 MiB for the original result,
and 8 MiB for audit data; the bundle file is limited to 64 MiB.

The v2 evaluator requires the original collector's 600-second timeout and
missing-restoration result to remain unchanged. It confirms the same successful
automated operation is present in the original observations, then evaluates a
separate fresh read-only Deployment/Application capture using the v1
identity, spec, generation, health, pinned revision, automated sync, trace,
patch-receipt, and no-intervention checks. A whole-second operation start may
share the original drift capture's UTC second bucket only when it is a distinct
operation after the old pre-operation; otherwise the strict after-drift rule
still applies. Operation completion must be after the patch and no later than
the restoration capture.

The audit artifact must cover all three guests for its declared window and
contain exactly one authenticated `patch` event by the pinned Argo CD
application-controller service account to the fixture Deployment, completed
with HTTP 200 in the automated operation's second-precision interval. Its
request must follow the drift patch and precede the full restoration capture.
The event corroborates an automated controller write; it does not prove that
this event alone wrote generation 3. The output reports the later full read-only
capture as an upper bound on restoration time, never as the exact restoration
instant. Audit-policy/file-tail coverage is not treated as exhaustive, and the
report makes no deadline, availability, SLA, topology, or GITOPS-01 claim.

Kubernetes `metav1.Time.MarshalJSON` serializes through `time.RFC3339`, which
has whole-second precision; see the
[upstream implementation](https://github.com/kubernetes/apimachinery/blob/master/pkg/apis/meta/v1/time.go).
V2 permits the matching whole-second bucket only for the new-operation
comparison and keeps all captured timestamps and source artifact bytes intact.

Run the focused tests with:

```sh
python3 -m unittest lab.test_check_gitops_02_freshness
```

The CLI accepts `--evidence`, optional `--contract` (defaulting to the v1
contract), and a new exclusive `--output` path. The report records the exact
input bundle hash, evaluator hash, and hashes of the original evidence/result
and new restoration/audit artifacts.
