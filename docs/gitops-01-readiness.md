# GITOPS-01 preparation — blocked before execution

**Current follow-up:** [November 11 enrollment completion](remaining-control-plane-enrollment-results-20261111.md) records three healthy enrolled control planes/voters and pinned exploratory GitOps checks before clean parking. The November 5 preparation below is historical: boot staging and controlled key binding/enrollment have completed. The cached pre-transition Infrastructure object omits topology spec values because these API fields are optional; the pinned v5 API/CLI schema and installed CRD confirm that the fields are supported. Consult the active checkpoint for the current live qualification state.

**Later checkpoint:** boot staging was separately authorized and completed on
November 5. Read the [boot-stage result](gitops-01-boot-staging-20261105.md) before
using this historical preparation. The guests now exist; do not rerun their
provisioning. At that boot-stage milestone, CSR approval and topology confirmation remained separately closed.

Observed November 5, 2026. All 15 transition cases remain **Not run**. This
procedure is reviewable preparation, not permission to execute its mutating steps.
The existing SNO and non-HA ArgoCD fixture are preserved. GitOps 1.22.3 on this
5.1 nightly remains a user-approved exploratory configuration.

## Agreed contract

The user selected exploratory execution with a **1,800-second convergence limit**
and measured outages without an outage pass/fail claim. The clock starts at the
confirmed topology CLI invocation; record its UTC timestamp before invoking it.
Also record the first host/cluster mutation separately: node addition, DNS and
etcd changes can disrupt service before confirmation. HTTP observation must span
that entire interval through convergence. Failed requests, wrong content, missing
samples, and interruption are separate reported quantities. No continuous
availability or recovery SLA can be inferred from sampled requests.

Keep the existing Application at commit
`96585cb6460c3f85142197a808fe51c577525e97`, its pinned image/content, and
`ArgoCD.spec.ha.enabled=false`. Do not combine this case with HA enablement,
Git drift injection or another operator fixture. Any manual repair, broad CSR
approval, ingress reset, drain repair or topology-status patch makes the result
assisted and must be recorded separately; preserve evidence before intervention.

## Read-only observations and capacity

The hypervisor was briefly started for inventory, without starting the SNO or
creating nodes. AWS verified it stopped afterward. There is one existing domain,
with unchanged 8 vCPU / 24 GiB allocation and persistent KVM type. The four-hour
auto-stop was active. This is not a fresh running-cluster health observation.

| Item | Observed / proposed | Meaning |
| --- | --- | --- |
| Host | 8 CPUs, 63,000 MiB actual RAM | Same r7i.2xlarge |
| Existing SNO | 8 vCPU, 24,576 MiB, 120-GiB boot disk | Preserved |
| Each added node | 4 vCPU, 16,384 MiB, 120-GiB boot disk | Proposed only |
| Three guests total | 16 vCPU, 57,344 MiB RAM | CPU ratio 2:1; not a load test |
| Host memory reserve | 4,096 MiB | Planning policy, not a vendor qualification |
| Remaining RAM after reserve | 1,560 MiB | Tight margin; no runtime pass |
| Current root free space | 333.3 GiB | 240 GiB new virtual disks + 40 GiB reserve fit |
| HAProxy | Not installed / inactive | HA routing unqualified |

Thin disk growth, host overhead and actual three-node reconciliation remain to be
observed. The disk calculation does not reserve all possible growth of the
existing SNO disk. `sno_vm_*` means **each added VM**, not the existing SNO. The
previously mistaken 8-vCPU/24-GiB added-node values were corrected in the private
controller vars; no VM was resized or added. No cost-savings claim is made.

The repeatable read-only arithmetic assessment is:

```sh
python3 lab/plan-gitops-01.py --host-inventory PRIVATE_HOST_INVENTORY.json --output NEW_PRIVATE_ASSESSMENT.json
```

It intentionally always exits 2 with a blocked preparation verdict. Static fit
cannot authorize execution. Raw host identity, DNS, inventories and captures stay
private; `gitops-01-readiness-20261105.json` is the sanitized observation.

## Source and entrypoint boundaries

Payload: `sha256:7ff38a397758086946e04ec5805dfe1f975bb005bb5853aeed50821fca5a6f1c`.
Underlying toolbox commit: `ad0fd96c704883a8fbeac9c55c4bb3d527457155`.
Guarded PR #2 commit: `a6a82f83b0774e1f300cc2f8582481dad52972b4`.
Never assume the upstream commit contains local safeguards. CLI source commit:
`2f55121aecb29c388ce2f8a6aab1705d911c494a`; CCO source commit:
`25d3850c8799c11a0924dcc32576ae44d647ee9f`.

The [pinned CCO `go.mod`](https://github.com/openshift/cluster-config-operator/blob/25d3850c8799c11a0924dcc32576ae44d647ee9f/go.mod)
resolves `github.com/openshift/api` to
`v0.0.0-20261016190134-6a1201c52677`, full commit
`6a1201c52677cb1a3b54e27b24403b2d02e1d924`. Its [generated
MutableTopology Infrastructure CRD](https://github.com/openshift/api/blob/6a1201c52677cb1a3b54e27b24403b2d02e1d924/config/v1/zz_generated.featuregated-crd-manifests/infrastructures.config.openshift.io/MutableTopology.yaml)
and [API types](https://github.com/openshift/api/blob/6a1201c52677cb1a3b54e27b24403b2d02e1d924/config/v1/types_infrastructure.go)
define optional `spec.controlPlaneTopology` and `spec.infrastructureTopology`
fields gated by `MutableTopology`. Their absence in a pre-transition snapshot is
expected; it does not show that the API lacks the fields.

The [pinned CCO transition descriptor](https://github.com/openshift/cluster-config-operator/blob/25d3850c8799c11a0924dcc32576ae44d647ee9f/pkg/operator/topology_transition_controller/types.go#L59-L103)
supports the SNO-to-HA Compact transition on platform `None`. Preflight requires
three Ready, schedulable control-plane nodes that are workers, three etcd voting
members and quorum, stable etcd, and no separate infrastructure nodes. After it
updates both topology status fields, CCO waits at least five minutes and requires
all post-transition validators: three Ready/schedulable control planes, at least
two Ready workers, healthy three-member etcd, expected rendered master/worker
MachineConfigs, three ready master-pool machines, two ingress routers, and
three-node kube-apiserver and openshift-apiserver placement/readiness. The
[completion implementation](https://github.com/openshift/cluster-config-operator/blob/25d3850c8799c11a0924dcc32576ae44d647ee9f/pkg/operator/topology_transition_controller/topology_transition_controller.go#L279-L338)
then sets conditions on the cluster-scoped
`config.operator.openshift.io/cluster` Config resource:
`TopologyTransitionControllerUpgradeable=True` and
`TopologyTransitionControllerProgressing=False`, both with reason
`TopologyTransitionComplete`. These are distinct from `ClusterOperator/config-operator`
conditions (whose `Upgradeable` state may remain False for the cluster's feature
set). The convergence evaluator requires the exact Config conditions from a
successful `configoperator` capture no more than ten minutes old. The read-only
collector captures this resource as `configoperator`.

The pinned API documents
`Infrastructure.status.topologyTransitionStatus.conditions[TopologyTransitionCompleted]`
as `True` after both targets and post-checks pass. In this pinned CCO source,
however, the condition is initialized to `Unknown` and the completion path writes
the `Config` resource conditions above; no CCO code sets the Infrastructure
condition to `True`. The evaluator therefore records the Infrastructure condition
as observed (`True`, `False`, `Unknown`, or missing) but does not gate on it. Do
not patch this status condition. The reusable helper
`check_pinned_cco_completion(snapshot_dir, at_time)` in
`lab/check-gitops-01-convergence.py` validates fresh successful Infrastructure
and Config receipts, both spec/status topologies at HA, and the pinned CCO
operator Config conditions. It returns the observed Infrastructure completion
condition for a separate segment report; calling it does not create an overall
GITOPS-01 verdict.

GITOPS-01 retains its full SNO-to-HA scope. The offline evaluator still requires
the one-node SNO pre-snapshot and rejects any listed intervention; a separately
assisted node-addition step therefore cannot receive its unassisted `Converged`
verdict. A historical SNO snapshot plus later three-node topology snapshots also
cannot establish an uninterrupted run if there are unobserved intervals between
them. For a full exploratory record, the SNO snapshot must be fresh at first
mutation, the HTTP probe must span first mutation through convergence, and all
assistance must be recorded. The 1,800-second clock starts at the confirmed CLI
invocation; HTTP availability remains ungraded and sampled gaps remain unknown.
A topology-only segment may be reported as supplemental evidence, but it does
not replace or pass the original GITOPS-01 case.

The toolbox entrypoint is `deploy/openshift-clusters/scripts/sno-to-3node.sh`,
which calls `ansible-playbook sno-to-3node.yml` with `interactive_mode=false`.
PR #2 now denies role entry unless `sno_allow_node_addition=true`, before even
preflight DNS repair. A second default-deny gate immediately precedes CLI
confirmation and requires `sno_allow_topology_confirmation=true`.

The Phase 8 `stop_before_transition_confirm=true` is **after** ignition, VM
cleanup/creation/boot/join, etcd scaling, HAProxy and DNS changes. It is not a
read-only qualification mode. Do not invoke the role now, bypass its entry gate
with task selectors, or treat `--check` as proof of a mutation-free workflow.
Whole-playbook reruns are not a general resume: creation can delete named VM
domains/disks, and network setup can redefine libvirt networks and restart
NetworkManager/libvirtd. Preserve staged state and select a reviewed continuation.

In contrast, the pinned CLI source explicitly returns its preview before
`applyTransition` unless `--confirm` is set. The following command is a
read-only server validation; help alone proves only command availability:

```sh
OC_ENABLE_CMD_TRANSITION_TOPOLOGY=true oc --request-timeout=30s adm transition topology --control-plane=HighlyAvailable --infrastructure=HighlyAvailable
```

Its live readiness result has not been established. Three nodes, three voting
etcd members and stable operators are prerequisites before confirmation. No
`--allow-transition-with-warnings` baseline exception is allowed.

## Staged procedure for a separately authorized execution

1. Restore the existing host/guest and verify host identity, live KVM, timer,
   routing, disk space, payload and cluster identity. Collect a new private
   snapshot and run `check-baseline.py --nodes 1 --digest DIGEST` and
   `qualify-sno.py --digest DIGEST`; captures and Ready heartbeats must be at most
   ten minutes old. Require unchanged Application revision, Synced/Healthy,
   non-HA ArgoCD, Ready fixture replica, admitted restricted SCC, and exact image
   and ConfigMap content. The previous 600/600 observation is historical evidence.
2. Review the staged identity handoff **before** authorizing nodes. `docs/csr-identity-plan.example.json` deliberately has null
   cluster/key pins and refuses execution. Bind the actual ClusterVersion
   `spec.clusterID`, eligibility start, requesters/groups/usages, exact node
   names and serving SANs. Obtain each client and serving SPKI SHA-256 directly
   from the intended guest through verified hypervisor/console identity. Do not
   derive trust pins from the same untrusted API CSR being approved. Keys for
   different signers may differ. Keep private keys on their guests.
3. Start the existing off-cluster `probe-http.py` at 1-second cadence with
   5-second timeout, verified TLS and the contract's expected body hash. Use a
   sufficiently long bounded window to cover staging + confirmation + convergence;
   preserve interrupted logs. Record first mutation UTC. Capture resource use and
   free space every 60 seconds with bounded request timeouts; no catch-up bursts.
4. Obtain separate node-addition permission only after this review. Preserve
   `sno_stop_after_node_boot=true` and `stop_before_transition_confirm=true`, drain
   repair false, and all broad CSR/ingress/status overrides false. The new default
   boot checkpoint ends before role CSR approval, etcd wait, HAProxy and DNS
   transition. It does not freeze built-in cluster controllers. Through verified
   guest access, bind the actual client/serving keys after boot; never approve
   unknown keys merely because the hostname matches. Do not rerun VM provisioning
   to resume. Boot authorization does not authorize CSR approvals or confirmation.
5. With intended guest key pins independently bound, review a fresh CSR batch:
   `python3 lab/approve-node-csrs.py --plan PRIVATE_PLAN.json --report NEW_PRIVATE_REPORT.json`.
   Read-only is default; offline snapshots contain `clusterversion` and `items`.
   Only the separately authorized live `--approve` option writes. The standalone
   `join-node-csrs.py --plan PRIVATE_PLAN.json --existing-node SNO_NAME
   --evidence-dir NEW_PRIVATE_DIR` observes at 60-second cadence with a bounded
   deadline; adding explicit `--approve` authorizes only the validated CSR writes,
   with separate private receipts. It creates no VMs and changes no DNS/topology.
   It validates local plan bindings before any API call and independently requires
   three named fresh Ready schedulable pressure-free control planes. Empty CSR
   lists never establish node readiness. For reviewed role use, set
   `sno_use_identity_csr_join=true` and separately authorize
   `sno_allow_identity_csr_approval=true`; bind runner/approver paths and SHA-256 values,
   the private plan path, existing SNO node name and a new evidence directory.
   Install the reviewed runner, approver and private plan as regular mode-0600
   files in a private host directory before staging; the role verifies source
   hashes before provisioning and revalidates keys immediately before approval.
   Do not disable the boot checkpoint until independent identity binding and
   continuation authorization are recorded. It validates
   the entire pending batch, re-reads identity/UID/spec/resourceVersion before
   each write, and uses approval-subresource compare-and-swap. Unknown or stale
   identities refuse the batch. Successful partial writes remain receipts if a
   later race refuses; never describe that as atomic all-or-nothing approval.
6. Before confirmation, require three Ready schedulable control-plane nodes
   without pressure, live KVM for each, three voting etcd members and no unexpected
   pending CSR. Qualify memory/CPU/disk while all three run. HAProxy gateway must
   forward ports 6443, 80, 443, 22623 to all three intended backends, with health
   checks and TLS passthrough. Validate api, api-int and wildcard apps resolution
   from the hypervisor, guest networks and off-cluster probe location. Validate
   TLS identity, API access and actual Route response through the gateway.
   Preserve DNS/libvirt/HAProxy before and after configuration. No TLS bypass,
   trust-policy change or warning override. This routing is currently absent.
7. Preserve a successful read-only CLI preview and all staged evidence. Obtain
   separate confirmation permission. Record confirmation UTC immediately before
   the single confirmed CLI invocation. Do not rerun provisioning to reach it.
   Poll deterministically every 60 seconds to the **same 1,800-second deadline**,
   using bounded API calls; preserve all failures. Do not reset the clock on
   retries or continue mutating after the deadline. This confirmation step is
   deliberately not supplied as a copy/paste command in a preparation artifact.
8. Convergence requires fresh healthy platform evidence (`check-baseline.py
   --nodes 3 --digest DIGEST`), completed release history, matching cluster ID,
   Infrastructure spec **and** status both HighlyAvailable, three recent Ready
   schedulable pressure-free control planes, matching OVN/feature gate, stable
   master MCP and operators, and Application Synced/Healthy at the pinned commit.
   Require fixture Ready, unchanged image/content/security, non-HA ArgoCD and no
   intervention. Preserve capture receipts for GitOps resources too; missing or
   failed setup/capture is incomplete evidence, never a passing empty list.
   Evaluate recorded clocks and fresh collector snapshots offline with:
   `python3 lab/check-gitops-01-convergence.py --pre PRE_DIR --post POST_DIR
   --contract lab/gitops-01-contract.json --digest DIGEST --events PRIVATE_EVENTS.json
   --output NEW_PRIVATE_CONVERGENCE.json`. Use the unbound events example only as
   a schema; timestamps and exit code must come from actual controller receipts.
   This evaluates platform/GitOps convergence, not HTTP availability or the whole
   case. Review pod SCC, running image, ConfigMap and resource evidence separately;
   a missing security/content observation cannot become a complete passing case.
9. Preserve probe through convergence and evaluate HTTP separately:
   `python3 lab/summarize-transition-http.py --probe PRIVATE.jsonl --first-mutation UTC --converged UTC --output NEW_PRIVATE_SUMMARY.json`.
   It reports failed samples, content mismatches, gaps and observed failure
   sample windows with **availability Not graded**, never GITOPS-01 Pass. An
   incomplete window is unknown. The original `check-http-observation.py` still
   enforces a clean qualification window and must not grade exploratory outages.
10. Preserve diagnostics before any repair; at deadline report failed convergence
    or blocked/incomplete evidence, and keep assisted recovery separate. Keep
    active installation until its bounded deadline, then cleanly stop idle
    compute without deleting guests/disks or weakening the auto-stop. Update
    checkpoint/dashboard and link sanitized findings + private PRs from Jira.

## Historical blockers and decision — November 5

No authorization for nodes, scoped CSR approvals or confirmation is recorded.
The scoped validator, bounded join integration, offline convergence evaluator and
exploratory HTTP summarizer are delivered and tested without live mutations.
A fresh running baseline, verified per-signer guest key pins, three-node runtime
capacity and HA routing remain missing. The present read-only preparation cannot establish them without a
separately scoped mutating staging milestone. Review the corrected allocation and
these prerequisites before deciding whether to authorize **staging only**, keeping
confirmation stopped. No rebuild, resize, topology transition or recovery override
has been requested or performed in this goal.
