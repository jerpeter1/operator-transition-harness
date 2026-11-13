# Existing-fixture GitOps qualification and behavior tests — November 11, 2026

The existing three-node fixture reached verified healthy HA state, and the separate GitOps drift and HA enablement observations met their behavior checks. **The full original GITOPS-01 one-node-to-HA case is not established.** The goal remains active for a fresh fixture covering that sequence.

## Results

| Observation | Result |
| --- | --- |
| Existing HA platform | Three fresh Ready schedulable pressure-free control planes; healthy operators/CVO/completed pinned release; master pool3 ready / 3 updated; three healthy etcd voters/no learners |
| API/ingress routing | Each of3 API backends verified;2 Ready ingress backend paths independently served trustedTLS fixture/body, OAuth health and console; real route DNS verified from all guests |
| GITOPS-01 topology segment | Confirmed 2026-11-11T21:08:05.166080+00:00; original30-minute deadline **failed**. Healthy state verified 2026-11-11T22:01:14.166672+00:00 (3189.0s later), after recorded assistance. Historical node enrollment was already assisted/separately observed, so this cannot be a full unassisted case pass |
| GITOPS-02 drift | One controlled replicas1→2 patch; automatic pinned-revision sync restored1Ready replica in **9.608s**. Same Deployment identity/spec and Application policy retained; no force sync/manual restore. Deadline and availability are ungraded |
| GITOPS-03 explicit HA | Only ha.enabled false→true. Three Ready Redis replicas on distinct Ready hosts with required hostname anti-affinity; three Ready proxy replicas; expected ArgoCD ownership/selectors/Ready service endpoints; pinned Application freshly Synced/Healthy. Verified after **295.5s**; no outage SLA |

GitOps 1.22.3 remains the user-approved exploratory installation on the pinned OpenShift 5.1 nightly. Declared compatibility is unestablished. All 19 observed operand and init-container image rows have runtime digests and requested references matching the installed CSV relatedImages. The HTTP workload retained its pinned image/content and restricted-v2 policy.

The evaluator-defined drift interval had **10/10 scheduled HTTP samples** and the complete HA enablement interval had **296/296**; both had zero failed requests, zero content mismatches and zero missed slots. These are complete scheduled observations for those two distinct cases, with availability still ungraded. They do not remove the broader record's 34 failures or establish full GITOPS-01 continuity.

## Measured interruptions and corrections

The naturally completed 2,400-second topology HTTP window recorded **2,357 successful responses / 2,389 requests**,32 failures(29 HTTP 503,3 request failures),11 missed slots and zero successful-response content mismatches. Coverage is incomplete at those missing slots, and availability remains **Not graded**. The broader qualification probe recorded 4,397 requests / 34 failures and was intentionally stopped after the tests; its original 10,800-second plan was not completed. Neither record is an SLA or a continuous-availability pass.

The routing qualification initially missed guest→host API reachability and specific stale SNO route aliases. Scoped temporary internal firewall rules restored guest API access; API and ingress backend checks now require actual readiness;12 stale aliases for four lab services were removed and the exact existing DNS process hosts cache reloaded. These are harness corrections, not proof of a GitOps operator defect. No guest MCS filter was weakened: release-pinned OVN intentionally blocks installed-guest MCS egress.

Host memory crossed the4 GiB reserve floor before correction. A runtime-only 24 → 20 GiB balloon target on the original guest restored headroom; persistent 24 GiB maximum and current allocation, disk/identity bindings, the smaller cloud host and the timer were preserved. Post-correction minimum host available memory was4536.3MiB; no kernel OOM was observed. This is bounded fixture evidence, not combined-operator or stress capacity qualification.

## Parking and remaining work

All three guests shut down cleanly; AWS was verified stopped at **2026-11-11T22:20:24.274205+00:00**, without force. The smaller host, disks, cluster identities and auto-stop were retained. Current ArgoCD HA configuration is retained. Temporary firewall rules were not made permanent; explicit user authorization for persistence remains pending. Next startup must establish authorized internal API/MCS reachability before bringing up all three enrolled guests, then recheck certificates and measured headroom.

Keep this fixture offline while creating a separate fresh SNO fixture on the same host with distinct cluster identity, subnet and artifact paths. Start continuous observations before node addition, preserve the original scope and clocks, and retain this failed/assisted attempt separately. Other operator cases remain unrun. Routine Jira synchronization is pending; source/results are delivered through the existing private draft PR, with no merge or source ZIP upload.

[Structured sanitized results](gitops-qualification-results-20261111.json). Private raw captures, per-case records and HTTP logs remain under the private run directory.

Validation: 33 focused evaluator and HTTP-summary checks passed, plus collector shell syntax and diff checks. The reported drift and HA outcomes also passed the live resource, identity, placement, endpoint, image/content/security and platform checks described above.
