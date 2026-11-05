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

## Remaining integration

Two KVM guests have since completed boot staging. Read the [measured checkpoint](docs/gitops-01-boot-staging-20261105.md): the cluster still has one registered node and no pending CSR was observed; trusted guest key handoff/bootstrap diagnosis remain blocked. Preserve the guests and do not rerun provisioning.

GITOPS-01 has an agreed exploratory 30-minute convergence contract, scoped CSR
validator, bounded join observer and offline convergence/HTTP summaries. Read the
[blocked preparation and staged procedure](docs/gitops-01-readiness.md) and
[sanitized host assessment](docs/gitops-01-readiness-20261105.json). The join
observer defaults read-only; its explicit approval option can write certificates
only under the independently pinned identity policy. No live transition has run.

Operator fixtures/version bindings, per-operator lifecycle hooks and assertions,
remaining operator integration, per-case JUnit, live transition testing, and CI
integration remain to be completed. Distinguish Passed, Failed, Blocked and Not
run. Preserve failure evidence before any assisted recovery, including controller
restarts, ingress resets or manual topology-status changes.
