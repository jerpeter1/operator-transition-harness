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

The [November 12 resumed-run report](docs/gitops-resumed-qualification-20261112.md)
records supported topology convergence inside its original 1,800-second clock,
separate GitOps drift restoration, and separate GitOps HA observations. The full
original GITOPS-01 remains incomplete: the probe did not span the original first
provisioning mutation, and its two-hour record contains two unknown sampling gaps
and recorded HTTP failures. These results do not establish an availability SLA or
production support for the exploratory release combination.

A [fresh full-case rerun](docs/gitops-full-fresh-rerun-plan-20261112.md) uses fresh
OS installations on the exact retained virtual hardware, with old disks and
NVRAM preserved. Initial SNO installation is in progress as of November 12. No
new full-case pass is claimed. The [retained-hardware helpers](lab/fresh-retained-run/README.md)
are guarded, run-specific source; they do not authorize unattended execution.

Twelve other operator-matrix cases, remaining operator lifecycle integration,
per-case JUnit, and repeatable CI integration remain unrun or incomplete. Preserve
failed, assisted, interrupted and unknown evidence separately from passing
observations. Local tests validate the harness; they do not prove live operator
qualification.
