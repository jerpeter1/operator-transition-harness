# Operator transition evidence harness

Read-only evidence capture, snapshot prerequisite checks, and workload observations
for an OpenShift SNO-to-HA operator regression baseline.

This repository is under development. No live operator or topology-transition
verdict is established by the source or its local tests.

## Capture and evaluate

Run the collector on the lab host with the intended `KUBECONFIG` set:

```sh
bash lab/collect-cluster-evidence.sh /path/to/NEW_PRIVATE_SNAPSHOT
```

Each command receives a timestamp and exit status. Failed captures become
`.partial` files. Existing snapshot directories are never overwritten. The
collector does not fetch Secret objects or export kubeconfig. Resource specs,
status and events can still contain operational details: keep the entire snapshot
private until reviewed. Missing CRDs are absent evidence, not a passing operator
result.

Evaluate a snapshot against your exact release pin:

```sh
python3 lab/check-baseline.py /path/to/SNAPSHOT --digest sha256:YOUR_64_HEX_DIGEST --nodes 1
python3 lab/qualify-sno.py /path/to/SNAPSHOT --digest sha256:YOUR_64_HEX_DIGEST
```

The baseline checks fresh successful captures, Ready nodes, the release digest,
and stable ClusterVersion/ClusterOperator/MachineConfigPool conditions. The SNO
checker additionally requires a completed release, schedulable control plane,
a recent Ready heartbeat, no node pressure, None platform, SingleReplica topology, OVN, and MutableTopology
enabled for the actual installed version under DevPreviewNoUpgrade. Both are
snapshot checks. Neither qualifies capacity, hardware, API/ingress routing,
transition readiness, operator continuity or production support.

## Observe an HTTP workload

Once a representative test application is reachable, record the expected body
hash and start this off-cluster probe before adding nodes:

```sh
python3 lab/probe-http.py --url http://TEST_APPLICATION/ --output /path/to/NEW_PROBE.jsonl --duration 3600 --expected-sha256 EXPECTED_BODY_SHA256
```

For fixed scheduled sampling while a slow request is still in flight, add
`--max-in-flight 6`. This opt-in protocol uses bounded concurrency, records each
scheduled slot, reports unsampled slots explicitly, and holds natural completion
through the requested duration. The transition and separate-case HTTP summaries
validate that protocol independently. Existing default sequential records retain
their original interpretation; earlier gaps are never retroactively filled.

The default cadence is one second with a five-second request timeout. The probe
records status, body hash, elapsed time, timestamps and sample gaps; it does not
store bodies or follow redirects. Its summary reports observations, not an outage
SLA or a passing transition. Missing samples mean unknown availability. HTTP does
not replace disk integrity, guest-VM or SR-IOV traffic probes.

Accept a completed observation only after checking its raw samples and window:

```sh
python3 lab/check-http-observation.py --input /path/to/NEW_PROBE.jsonl --duration 600 --interval 1 --expected-sha256 EXPECTED_BODY_SHA256
```

The checker rejects failed requests, unexpected content, missing or out-of-order
samples, malformed/truncated evidence, mismatched settings and incomplete windows.
A pass covers the sampled observation only. Unsampled periods remain unknown;
this is not a transition verdict or recovery SLA.

The [minimal GitOps HTTP fixture](fixtures/gitops-http/README.md) provides a pinned
image, fixed response, restricted-SCC security settings and a constrained
AppProject. Its source and local validation do not establish live qualification.

## Check actual KVM acceleration

On the hypervisor, check the libvirt domain after boot or a host-side VM change:

```sh
python3 lab/check-kvm.py sno-guest
```

The read-only check confirms the named domain's XML type is `kvm` and QMP reports
`present=true` and `enabled=true`. It exits nonzero on mismatches or command and
parse errors. Its scope is actual L2 KVM acceleration only; it does not qualify
nested guest VM execution, SR-IOV, capacity or cluster health. It does not change
the domain definition or permissions.

## Validate locally

Python 3.10+ is required. Runtime scripts use the standard library. Tests use a
temporary loopback HTTP server and do not contact a cluster:

```sh
python3 -m unittest lab/test_check_baseline.py lab/test_qualify_sno.py lab/test_probe_http.py lab/test_check_kvm.py lab/test_check_http_observation.py
```

## Qualification status and remaining integration

The [fresh November 12 run, finalized November 13](docs/gitops-serial-transition-progress-20261112.md)
records GITOPS-01 **Passed** under the agreed exploratory contract. Topology
completion was verified in 1,374.576569 seconds against the original 1,800-second
limit. The original three-hour HTTP observation ended naturally: 10,800 samples,
10,641 successful, 159 failed, no missing slots. Availability is Not graded.
The report discloses harness interventions and preserves failed receipts.

GITOPS-02 v1 remains **Blocked** because its collector rejected same-second
operation ordering. A separate versioned causal-freshness-v2 assessment is
**Observed**, with raw inputs/timestamps unchanged and audit limitations explicit.
GITOPS-03 separately **Observed expected HA behavior** in 197.254836 seconds;
its complete case HTTP interval was 197/197 successful. This is exploratory
qualification of the pinned fixture; physical-host failure, combined-load capacity
and production support remain unqualified. The lab is cleanly stopped.

The [resumed-run report](docs/gitops-resumed-qualification-20261112.md) and
[full-case rerun plan](docs/gitops-full-fresh-rerun-plan-20261112.md) remain dated
history. Earlier incomplete/assisted attempts are not overwritten by the fresh
result. The [retained-hardware helpers](lab/fresh-retained-run/README.md) are
guarded, run-specific source; they do not authorize unattended execution.

Twelve other operator-matrix cases, remaining operator lifecycle integration,
per-case JUnit, and repeatable CI integration remain unrun or incomplete. Preserve
failed, assisted, interrupted and unknown evidence separately from passing
observations. Local tests validate the harness; they do not prove live operator
qualification.

The first shared five-operator contract slice is implemented in
[shared_operator_contract.py](lab/shared_operator_contract.py). It uses one
immutable per-attempt configuration and one common controller-facing hook
interface for GitOps, LVMS, Virtualization, Local Storage, and SR-IOV. The
[contract report](docs/shared-five-operator-contract-20261119.md) records the
offline-only result semantics and verification; it does not authorize a live
smoke run.

A following offline slice adds the
[Virtualization read-only adapter, per-case JUnit/run-manifest reporting, and an
injected-failure smoke demonstration](docs/shared-operator-virtualization-reporting-smoke-20261119.md).
That smoke is intentionally Failed and is not a live GitOps regression result.
 A separate [live read-only qualification](docs/shared-five-operator-live-qualification-20261119.md)
used the retained cluster and reported LVMS Passed, SR-IOV Blocked, and the three
absent operators Not run; the live overall result is Blocked, not a false pass.

LVMS qualification is complete within its documented exploratory scope, with a user-directed unavailable-evidence disposition. The supported LVMS-01 and LVMS-02 results and the accepted 5,409.407-second resource gap are preserved. The reported LVMS-03 cleanup, post-checks, and graceful shutdown are bound to transport-log hash claims, but the final Window15–Window18 receipt bodies are absent from the local mirror and are formally recorded as unavailable. The current evidence chain has integrity **PASS**, completeness **COMPLETE_WITH_UNAVAILABLE_EVIDENCE**, gap accounting **PASS**, qualification reproducibility **UNVERIFIABLE**, live state **NOT_CHECKED**, and runtime authorization **false**. The [qualified completion report](docs/lvms-qualification-completion-20261118.md), [offline rehearsal](docs/lvms-offline-rehearsal-20261118.md), and [evidence-chain validation](docs/lvms-evidence-chain-validation-20261118.md) record the exact scope and limitations.

The fixture predeclares a run-bound Node admission label so added disks can be
qualified blank before LVMS can consume them. `lvms_observer_binding.py` binds
and rechecks the original live observer; the added-node probe renderer creates
separate claims without changing the original class selector. The
[LVMS-03 preview](docs/lvms-negative-fixture-20261116.md) adds a missing-path class
to the existing singleton. These are preparation components requiring live
qualification, not completed case results.
