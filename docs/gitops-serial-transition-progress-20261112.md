# Fresh GitOps qualification results — November 12 run, finalized November 13

The fresh GITOPS-01 evaluator returned **Passed** at November 13 00:34:16 UTC.
Topology completion was verified in 1,374.576569 seconds against the original
1,800-second limit. The original three-hour HTTP observation ended naturally with
10,800 scheduled samples, 10,641 successes, 159 failures and zero missing slots.
Availability is **Not graded**; these measured failures remain in the evidence.
This was an intervened harness execution, with the recoveries disclosed below.

| Case | Final assessment | Evidence and limits |
| --- | --- | --- |
| GITOPS-01: fresh single-node to three-node transition | Passed under the agreed exploratory contract | Original 30-minute convergence limit met; natural 10,800-second observation complete; immutable image, content, security, platform/database and observed resource-floor gates passed. No uptime SLA. |
| GITOPS-02: automatic drift correction | Original v1 Blocked; separate causal-freshness-v2 Observed | Single replica change restored automatically. Original result and timestamps retained. Combined versioned evidence addresses same-second operation timestamps; audit corroboration does not establish the exact generation writer. |
| GITOPS-03: redundant GitOps components | Observed expected HA behavior | Completed in 197.254836 seconds; three Ready Redis replicas on distinct suitable guests and three Ready proxy replicas; case HTTP 197/197 successful with zero missing slots. |

Clean parking completed at 00:37:21 UTC. All three fresh guests shut down normally;
the three retained guests remained off. Independent AWS readback at 00:38:27
confirmed the host stopped, and the local guard had exited with “Fresh run already
parked.” No force was used. Retained hardware, disks/NVRAM, the smaller host and
native four-hour auto-stop safeguard were preserved. Twelve other operator matrix
cases remain unrun; this result completes the current exploratory GitOps scope,
not the overall five-operator baseline.

The original installer completed at21:10:56UTC. Single-node platform and exact
one-voter qualification passed at21:12; GitOps1.22.3 and its immutable restricted-v2
fixture qualified at21:17. Setup parked cleanly. The same installed single-node
cluster resumed and requalified at21:33 with retained hardware identities and old
disks preserved. The smaller host and native four-hour safeguard remain unchanged.

The declared 10,800-second observer started once at November 12
21:33:59.053849 UTC and finished naturally at November 13 00:33:59.054159 UTC.
The first 600 scheduled baseline samples succeeded before any addition mutation.
The complete record contains 10,800 samples: 10,641 successful and 159 failed
(150 HTTP 503, one HTTP 502 and eight transport failures), with zero content
mismatches or missing schedule slots. First failure was observed at 23:08:25 and
last at 23:19:07 on November 12. Failure sample windows do not establish exact
continuous outage durations or causes. No observer restart or clock reset occurred.
Availability remains Not graded; no outage SLA is claimed.

First mutation was recorded at22:15:56.400250UTC, before addition media preparation.
The first added guest booted at22:16:27.956412. Its current native client request
was verified and approved; issued/live serving certificate chain, hostname and
time verification passed at22:21:02. Native enrollment remains limited to the two
authorized retained additions using fresh guest identity, local request journal,
subject/signature and issued-certificate consumption evidence. Normal rotation
remains unchanged. The initial two-node service checks stabilized, but a broader
snapshot at22:39:23
captured ClusterVersion Failing=True. It cleared naturally at22:39:27. A fresh read
confirmed recovery; only the read-only health qualification was repeated, retaining
its failed predecessor and the original deadline. The new platform snapshot passed
at22:42:29 and exact two-voter health passed at22:42:30. No installation, enrollment
or monitoring restart occurred.

The final added guest booted at22:42:48.632183, only after that actual two-node
proof. Its native client and issued/live serving certificates verified at22:47:27.
Three-node service health stabilized at22:56:31. A fresh platform snapshot passed
at22:57:48, and exact three-member/voter/healthy-endpoint checks with zero learners
passed at22:57:49 and22:58:13. The pinned non-HA fixture, routing and supported CLI
preview also passed. Earlier incomplete API reads and the failed ClusterVersion
snapshot remain preserved. No manual platform repair occurred.

Confirmation stopped twice before invoking the topology command: the local
run-specific execution-authorization record was absent, then the lab host lacked
the two canonical serving-certificate-consumption records already verified locally.
The first record was created at its actual time from standing user authorization;
the original acceptance contract was unchanged. The exact serving records were
staged owner-only with hash and no-overwrite checks, without new approvals. Failed
outputs and both metadata recovery receipts are retained. These operational
metadata corrections are additional to the two pre-mutation interventions below.

The single actual confirmed invocation succeeded at23:01:37.259760UTC. Its original
final-verification deadline is23:31:37.259760UTC. The stable candidate was observed at23:24:13.236797, and all fresh final platform,
exact database and pinned non-HA fixture checks completed at23:24:31.836329. Final
verification elapsed1,374.576569seconds from the original confirmation. No second
confirmed invocation, operator repair or clock reset occurred. At23:05:09 the
resource observer reported about7GiB available host memory,105GiB root free and
97GiB test-pool free, verified pool identity, no host OOM delta and no floor breach.

Two pre-mutation harness interventions are explicitly part of this execution:

- The HTTP launcher failed during post-launch ownership recording. Its actual
  failed receipt remains exit1. A separate typed acceptance binds independently
  verified evidence to the same existing process, original header, source,
  arguments, run and clock. No observer restart or clock reset occurred. Original
  failed and interim bookkeeping records remain archived. Consumers explicitly
  validate the recovered-worker path rather than rewriting the launch outcome.
- An incorrect mutation-time gate budgeted another full observation from the
  mutation. It was corrected before mutation to use the original observation end
  plus the unchanged1,200-second reserve against unchanged parking. The marker
  records that the old gate would have refused. All admission, health and original
  1,800-second convergence limits remain unchanged. This is an intervened harness
  execution, not an identical unmodified run.

The reviewed90-file source graph was applied before first mutation. Eight focused
recovery checks, ten observation-protocol checks and seventeen generator checks
passed. The actual recovery creator and first-mutation gate also completed. Raw
identity and transport evidence stays private.

The original convergence watcher, fresh post-transition capture, exact database
check, pinned fixture and final completion verification completed within the same
original 30-minute deadline. Native
configuration rollout advanced through all three nodes; the original node's daemon
log recorded a normal update and uncordon at23:22. A corrected read-only application
capture showed one Ready replica and a Ready endpoint on an added node, with no
application or GitOps PDB. These observations do not establish the cause of every
earlier failed request. No drain, PDB or application repair was applied.

After recording valid topology verification, the final controller exited1 because
its remote event-file update emitted no JSON reply for the transport helper to parse.
The failed exit is preserved. Independent readback at23:26:18 verified identical local
and host event values and each writer's expected byte hash; their only serialization
difference is a final newline. Neither the original proof nor its timestamp was
rewritten. The future producer now emits and validates a small JSON write receipt;
the active frozen source graph remains unchanged.

Separate GITOPS-02 began after verified topology completion with fresh runtime and
healthy recent HTTP checks. Its single controlled replica patch restored automatically, but the original collector
could not order a whole-second operation start after the fractional patch timestamp.
It reached its600-second collection bound, omitted the restored snapshot and exited0;
the unchanged v1 evaluator returned Blocked (exit2). Those artifacts remain intact.

A separate versioned causal-freshness assessment uses the original successful patch,
consecutive Deployment generations1→2→3 and replicas1→2→1, unchanged UID/spec and
Application UID, a distinct automated successful operation at the pinned revision,
a fresh full healthy capture and one authenticated controller patch as corroboration.
Its hash-bound assessment reports Observed. The automated operation reports
23:27:20–23:27:26 at whole-second precision. The full healthy restoration capture
was taken at 23:45:32, giving an upper bound of 1,091.562975 seconds from the patch;
this does not establish an exact six-second restoration time. It does not claim
exact attribution of
the generation3 write: audit bodies/UID/resourceVersion are absent, audit metadata
was redacted, and writer coverage is not exhaustive. No timestamp was rewritten,
no drift was repeated, and no audit setting, forced sync or manual restore changed.

Fifteen v1/v2 evaluator checks and six prospective HA-gate checks passed. Separate
HA source variants explicitly require this versioned assessment while preserving
the original Blocked result, every other gate and each remote operation expression.
The active90-file graph remains unchanged.

The explicit HA variant passed routing qualification and preserved/restored the
original proxy configuration. A separate trusted probe and fresh resource checks
passed before the HA patch at November13 00:03:50.745164. Expected HA behavior was
observed in197.254836seconds:3Ready Redis replicas on distinct suitable hosts,
3Ready proxy replicas, required placement and endpoint ownership, fresh pinned
Application reconciliation, and final platform/image/content/security checks.
The HA case's complete evaluator-defined HTTP interval contained197/197 scheduled
samples, zero failures, content mismatches or missing slots. Its broader dedicated
probe recorded221/221 successful samples and was intentionally stopped after case
verification; the planned1,800-second probe window is interrupted, not complete.
Neither observation establishes a host-failure guarantee or outage SLA.

Six focused receipt-preservation and normal-parking checks passed for the final
collection wrapper. After the original natural observation end, the wrapper ran
successfully, the frozen full evaluator returned Passed with no failed gates, and
the parking wrapper completed successfully. Both collection archives report zero
immutable-receipt conflicts and an unchanged raw HTTP record. Where collected JSON
values and types were identical but formatting differed, original canonical bytes
were retained and both serializations archived. Legitimate latest-observation
metadata advanced; no verdict or substantive receipt was normalized.

The full evaluator assessed 139 resource samples in the transition interval:
minimum host available memory 4,337.6484375 MiB, root free space 104.9124374 GiB and
test-pool free space 67.1144371 GiB. These exceed the agreed observed floors;
they do not establish capacity under combined load. A separate post-HA runtime
check at 00:26:30 passed with no failures or OOM evidence.

Future-run source now checks explicit owner-only, current-run/protocol-bound execution
authorization before host startup and stages verified serving-consumption records
with exclusive writes, exact hashes and refusal to replace differing records. Twenty-one
focused generator checks passed, including execution of the generated local receipt
gate, remote hash decoder and actual remote event-bookkeeping snippet. This successor source is not applied to the active
90-file graph; current-run metadata corrections remain separately disclosed.
No drain repair, forced uncordon or status patch was used. The dashboard consumes
validated terminal evidence through its automatic publisher. Detailed lab evidence
and private source links are recorded only in Red Hat Employee restricted Jira
comments; the public project retains a high-level summary.

The earlier fresh7,200-second observation completed naturally with7,200 successful
responses and no missing slots, but its overall case remains Incomplete before
topology confirmation. Prior resumed observations remain separately scoped. No
physical-host HA, production-support, combined-load or measured-savings claim is
made. Source is delivered through the existing private draft PR without merging.

The post-parking integrity audit verified all 90 frozen source hashes, original
GITOPS-02 evidence/result hashes, decoded v2 bundle artifacts and evaluator identity,
the independently recounted 197/197 HA interval, original natural HTTP raw hash,
and both collection archives. Re-evaluation in memory returned Passed with no
failed gates; the canonical GITOPS-01 result bytes stayed unchanged. Current-run
contracts and terminal artifacts are present. Per-case JUnit and repeatable CI
remain broader harness integration deliverables, not claims of this exploratory
run. Private raw evidence and the audit record are retained locally.
