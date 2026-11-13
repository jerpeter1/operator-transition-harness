# Resumed GitOps transition status — November 12, 2026

**Status recorded at 13:57 UTC:** topology confirmation was invoked once and returned exit 0 at 13:46:42.641212 UTC. Its original 1,800-second deadline is 14:16:42.641212 UTC. The convergence watch is still running. At the latest supplied platform observation, 13:55 UTC, master-1's drain had completed and master-2's native machine configuration rollout was still in progress. The topology transition is not yet a pass.

## Verified milestones

- The retained SNO resumed at 12:45 UTC and qualified at 12:55:41 UTC. The API leaf recovered automatically; no manual repair was performed. Exact single-voter etcd health passed at 12:55:42 UTC.
- A fresh, trusted HTTP observation began at 12:55:43.818902 UTC. Its first 600-sample segment passed at 13:06:08 UTC with no failures, missed slots, duplicates, or content mismatches. The 13:42:43 UTC observation had 2,820 successful samples and zero failures, missed slots, or mismatches. The latest supplied observation, 13:55:50.822948 UTC, had 3,605 successful samples, zero failures and content mismatches, but **two missed schedule slots**. Those slots are unknown availability intervals. The planned 7,200-second window is incomplete; no SLA or full-window result is claimed.
- Both authorized added nodes enrolled through current native kubelet CSRs. Their client and serving certificates were issued and each serving certificate was verified as consumed over trusted TLS. No private key was exported. Native operator approvals were limited to the two authorized nodes; normal certificate rotation was unchanged.
- Three-node platform qualification and exactly three healthy etcd voters/endpoints, with zero learners, passed at 13:42:29 UTC. The pinned GitOps fixture passed post-enrollment checks at 13:42:39 UTC; its application revision and non-HA ArgoCD configuration remain pinned.
- The confirmed topology command returned exit 0 at 13:46:42.641212 UTC. Convergence evidence remains pending under the original deadline. At 13:55 UTC master-2 was still rolling out; no manual repair or topology status patch was performed.

## Scope and limitations

The November 11 provisioning observation was interrupted by parking. This resumed run observes the retained SNO through native joining and the topology transition, but does not manufacture continuity across that interruption. The original full case remains unestablished until its remaining gates and observations complete.

The 7,200-second HTTP interval is still in progress. The 3,605-sample observation includes two missed slots and must retain those unknown intervals; the earlier 2,820-sample, zero-miss observation is separately dated 13:42:43 UTC. The three-node transition has not yet met the 1,800-second convergence verdict. The latest supplied host sample, 13:55:38 UTC, showed 4,802.25 MiB available, above the 4,096-MiB floor, no recorded floor breach, zero guest OOM kills, and 131.16 GiB root free. This is a sampled observation, not a three-node capacity verdict.

Earlier results remain separate and unchanged: the prior topology attempt exceeded its 1,800-second limit and required assisted corrections; GITOPS-02 drift and GITOPS-03 HA observations were separate; the earlier broad probe recorded 34 failures and 20 missed slots. Twelve other operator cases remain unrun. No result here erases or relabels those outcomes.

The run-specific source is under `lab/resumed-gitops-run/` and is delivered through [private PR 1](https://github.com/jerpeter1/operator-transition-harness/pull/1). Its hash manifest covers the delivered Python files. All 28 runtime source copies match the private run version except `remote.py`, which is a safe external binding adapter; the offline routing test is a new file. The delivered routing source contains the checks used during live qualification: HAProxy command replies, exact backend-set validation, observed temporary selection states, and post-restoration verification. Its focused tests execute only those embedded helpers with fixtures; they do not connect to the private runtime. No credentials, binding files, private keys, or raw runtime receipts are included.

The source has compile checks and an offline routing-helper test. Those checks do not establish a live source execution or change the transition verdict. Compute and observer shutdown remain governed by the private run's deadline and parking procedure.
