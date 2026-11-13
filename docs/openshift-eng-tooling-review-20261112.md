# OpenShift Engineering tooling review — November 12, 2026

Reviewed current upstream source through GitHub and pinned files, without running
upstream deployment, recovery, or test commands against the lab. Recommendations
below are source-review findings, not tested integrations or new qualification
results. The current smaller host, release digest, certificate scope, auto-stop,
and existing guarded toolbox checkout remain unchanged.

## Most useful code

| Priority | Reference | Project use and limits |
| --- | --- | --- |
| High | [Toolbox installation task](https://github.com/openshift-eng/two-node-toolbox/blob/0d6fea533267062e638f2528f95c8846492d5d87/deploy/openshift-clusters/roles/dev-scripts/install-dev/tasks/create.yml) | New async/poll handling keeps installation running on the hypervisor across short SSH reconnects and still checks the final result. Defaults are 14,400 seconds and 60-second polling; poll=0 is rejected. Adapt this for future provisioning with a budget shorter than the lab stop deadline; it does not restore missing observation coverage. |
| High | [Edge test-binary extractor](https://github.com/openshift-eng/edge-tooling/blob/774d6a8273af95a94503dc888a15a155c97e5b1b/openshift-tests/scripts/utils/extract-tests-binary.sh) | Reads the cluster's desired release image, resolves its tests image, and extracts the matching openshift-tests binary. Reuse this approach for release-matched CI tests, recording the resolved image digest and binary hash. It does not replace the custom operator transition contracts. |
| High | [Edge test runners and captures](https://github.com/openshift-eng/edge-tooling/blob/774d6a8273af95a94503dc888a15a155c97e5b1b/openshift-tests/README.md) | Existing single/suite runners, JUnit output, per-run summaries, and selected CEO/OVN/Machine API/libvirt captures can inform the shared harness. They target TNF. Select individual captures appropriate to the current three-node lab; do not run recovery, upgrade, fencing, or full conformance suites as part of a quiet check. |
| Medium | [Component readiness report](https://github.com/openshift-eng/edge-tooling/blob/774d6a8273af95a94503dc888a15a155c97e5b1b/ci-tooling/readiness-report/README.md) | Reads Sippy topology comparisons, deduplicates regressed tests, and joins triage/Jira information. Useful as a separate dashboard context panel for known release regressions. Explicitly select the intended release; the documented default is 5.0, while this lab is a pinned 5.1 nightly. Missing views are not passing results. Aggregate CI trends do not establish this lab's acceptance. |
| Medium | [CI test mapping](https://github.com/openshift-eng/ci-test-mapping/blob/8146612be54b6158be05d5433e15d27f7ae66263/README.md) | Provides stable test identities, component ownership, capability tags, and a local mapping mode. Use these conventions when exporting the 15-case matrix to CI: one result for every executed case, stable names, and separate outcomes for skipped/unrun/incomplete. Mapping alone neither executes a test nor registers our local results with Sippy. |
| Later | [Operator payload builder](https://github.com/openshift-eng/two-node-toolbox/blob/0d6fea533267062e638f2528f95c8846492d5d87/helpers/operator-payload/README.md) | New tooling builds local operator images and creates a custom release with oc adm release new. Useful for future platform-operator fixes and A/B regression diagnosis. Builds check out requested branches and push images: use isolated pinned source checkouts and record all digests. This release-payload mechanism is not a replacement for GitOps's separately pinned OLM bundle/CSV/catalog workflow. |
| Later | [Standard HA configuration](https://github.com/openshift-eng/two-node-toolbox/blob/0d6fea533267062e638f2528f95c8846492d5d87/config/config_ha_example.sh) | New ha-ipi/ha-agent targets, merged November 12 in PR121, provide a distinct HA-starting fixture. The example is three 32-GiB masters plus two workers: masters alone exceed our 64-GiB host. It is also a different topology from the current compact three-node fixture. Do not apply its defaults to the smaller lab. |

## Keep the baseline independent of automatic repair

The upstream SNO-to-three-node role is useful orchestration documentation, but its
complete workflow is unsuitable as an unattended baseline runner:

- [Node joining](https://github.com/openshift-eng/two-node-toolbox/blob/0d6fea533267062e638f2528f95c8846492d5d87/deploy/openshift-clusters/roles/mutable-topology/sno-to-3node/tasks/wait-nodes.yml) approves every condition-free pending CSR and checks a node
  count, rather than binding each request to the two authorized guest identities.
- [Topology handling](https://github.com/openshift-eng/two-node-toolbox/blob/0d6fea533267062e638f2528f95c8846492d5d87/deploy/openshift-clusters/roles/mutable-topology/sno-to-3node/tasks/topology.yml) can patch Infrastructure.status manually after its
  five-minute reconciliation wait. Our original 1,800-second deadline and actual
  controller completion proof must remain authoritative.
- [MCO rollout](https://github.com/openshift-eng/two-node-toolbox/blob/0d6fea533267062e638f2528f95c8846492d5d87/deploy/openshift-clusters/roles/mutable-topology/sno-to-3node/tasks/mco-rollout.yml) enables drain auto-fix by default. The called poller can
  uncordon nodes, write lastAppliedDrain, and restart the machine-config controller.
- [Ingress reconfiguration](https://github.com/openshift-eng/two-node-toolbox/blob/0d6fea533267062e638f2528f95c8846492d5d87/deploy/openshift-clusters/roles/mutable-topology/sno-to-3node/tasks/ingress-reconfigure.yml) can restart the ingress operator and delete the
  default IngressController. These are interventions, not evidence that an
  untouched operator adapted correctly.

Retain our explicit identity-scoped enrollment and separate diagnostic/recovery
paths. Any future recovery experiment must retain the baseline failure and
record the intervention separately. Our local toolbox checkout includes project
safety patches on top of upstream ad0fd96c704883a8fbeac9c55c4bb3d527457155;
its differences from current main are not all upstream deletions.

Edge's [capture stopper](https://github.com/openshift-eng/edge-tooling/blob/774d6a8273af95a94503dc888a15a155c97e5b1b/openshift-tests/scripts/captures/stop-all-captures.sh) uses recorded numeric PIDs/process groups and may
escalate to SIGKILL. Before reusing that lifecycle here, preserve our current
PID/start-time/command ownership checks and graceful, bounded cleanup.

## Adoption order

1. Finish the authorized current qualification without changing its pinned inputs.
2. Incorporate release-matched binary extraction and a small set of read-only
   captures into the shared harness; keep raw evidence private and publish only
   allowlisted summaries.
3. Add stable JUnit case names and component/capability metadata for later CI.
4. Add separately dated Sippy context to the dashboard if the required 5.1 views
   exist; never merge external CI results with this lab's pass/fail counts.
5. Evaluate the installation reconnect fix in the next fresh provisioning run.
   Reserve custom payloads and a differently sized HA fixture for later cases.

Also screened ofcir (CI metal pooling) and ship-status-dash (SHIP component
monitoring). Neither offers a sufficiently direct benefit to replace the current
small lab lifecycle or dashboard. edge-tooling's Assisted Installer/DU SNO guide
is a provisioning reference, not the current gobase installation contract.

No upstream code was installed or executed, and no test verdict was changed.
