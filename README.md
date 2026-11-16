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

LVMS is the next selected operator. The [November 16 readiness packet](docs/lvms-readiness-20261116.md)
documents the disk-isolation gates and durable workload contract. Its offline
`lab/check_lvms_devices.py` checks supplied device evidence only. The
[LVMS execution plan](docs/lvms-execution-plan-20261116.md) binds an immutable
release candidate and durable-data fixture. The first setup's unsigned-image
failure is preserved. The user approved exactly197digest exceptions only on the
three isolated LVMS guests. The clean successor's actual final-master boot policy
is verified, and normal reboot behavior was restored before its installed OS
started. Runtime policy-engine checks and initial platform/operator qualification
passed. The primary PVC passed 30/30 setup acknowledgements with independent
read-only byte verification and unchanged volume identity. All six guests and
the small cloud host are stopped with a full OS/data/NVRAM checkpoint. All three
LVMS live cases remain **Not run**. The primary LVMS-01 contract uses an
external fixed-clock 10,800-second observer against a restart-tolerant PVC HTTP
service; finite writer probes are reserved for separate short post-case checks.
Durations are measured without a timing verdict. Data corruption, changed
volume identity, incorrect placement, and unintended disk consumption fail
regardless of duration.

The fixture predeclares a run-bound Node admission label so added disks can be
qualified blank before LVMS can consume them. `lvms_observer_binding.py` binds
and rechecks the original live observer; the added-node probe renderer creates
separate claims without changing the original class selector. The
[LVMS-03 preview](docs/lvms-negative-fixture-20261116.md) adds a missing-path class
to the existing singleton. These are preparation components requiring live
qualification, not completed case results.
