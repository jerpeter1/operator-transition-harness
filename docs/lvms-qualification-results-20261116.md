# LVMS exploratory qualification — November 16–17, 2026

At **01:44 UTC November 17**, the original LVMS-01 observation and its final audit
are **Observed**. The first added-node probe is also Observed; LVMS-02 is
**Incomplete** because its second probe has not run, and LVMS-03 is **Not run**.
All six guests and the cloud host are stopped. A separate HA continuation is
being prepared for the remaining cases; the original observation stays frozen.

The user chose **measure durations without a timing verdict**. No convergence,
recovery or availability SLA is asserted. Corruption, changed volume identity,
incorrect placement and unintended disk use fail. Resource coverage is explicitly
partial, and acceptance of that limitation remains pending.

## Verified results

| Component | Actual result |
| --- | --- |
| Original observation | One natural 10,800-second window, 22:21:08.793014–01:21:08.793114 UTC. All 10,800 slots recorded: 10,524 acknowledged, 276 transport failures, zero missed slots. No restart, replacement or synthetic finish. |
| Full original data | The single full independent kernel-read-only archive verified 10,554 canonical records: 10,524 acknowledged main-run records plus 30 separately numbered setup records. Zero missing or altered acknowledged records. |
| Final LVMS-01 audit | Raw observation/archive, original PVC/PV/CSI identity and placement, pinned runtime images, three-node HA, exact three healthy etcd voters, all guest/host disk maps and immutable sampled-resource evidence re-evaluated successfully. The saved assessment also passed its own raw-input revalidation. |
| Baseline provenance | Exact original first-600 prefix and read-only archive re-evaluated; original launch/process/source/file binding, first-mutation marker and both added-node boots agree. No live-process requirement was fabricated after the observer exited. |
| First added-node probe | Actual Running/Ready writer, natural thirty-second completion, independent Ready read-only reader, durable witness and data verification on the first added node. Its raw capture re-evaluated successfully before parking. |
| Remaining cases | Second added-node server preview passed, but no apply began because its full operational reserve no longer fit. No negative class or LVMS-03 intent was created. This cutoff is not a timing verdict. |
| Final parking data check | All 10,524 original acknowledged records independently read again after the first added-node probe; zero missing or altered records. This separate parking check did not replace the original final archive. |
| Parking | All six guests gracefully off; cloud host independently observed stopped at 01:44:05.911762 UTC, before the fixed 01:47:56 deadline. Small host and native four-hour timer configuration preserved. |

The failed-request group covers slots 5,844–6,119. Its first request began at
23:58:32.793318 UTC and its last finished at 00:03:07.801386 UTC. Adjacent successful
acknowledgements finished at 23:58:31.850535 and 00:03:08.861025 UTC: a measured
**277.010490-second gap**. Transport timeouts/refusals overlapped the original
node's native HA reboot. This correlation does not establish the sole cause or
exact service outage interval. No agent restart, repair, drain, uncordon or
status patch was used to recover the baseline.

## Resource limitation and declared interventions

Continuous resource sampling began **5,409.407 seconds after the original
observation**. Phase capacity checks cannot fill that first ninety-minute gap.
The captured portion has 180 valid host samples, no internal sampling gap, no
observed host OOM kill and no sampled floor breach. Minima were 5,607.97 MiB host
available memory, 103.08 GiB root free and 75.43 GiB pool free. Seven guest samples
were unavailable around native reboots; guest metrics remain supplemental.
**Overall completion is not claimed while the resource-gap decision is pending.**

The initial LVMS-02 server preview exposed a response-format bug: the cluster
client emitted concatenated JSON objects for a List. No resource had been
created. All eight proposed object identities and every apply intent were proven
absent before the refused start intent was preserved under a distinct name. A
new source version strictly decodes either form and binds the original v5 audit
explicitly; original source, audit and clock files were not changed. Both server
previews then passed, and the first actual probe qualified.

Graceful ACPI shutdown exceeded the harness's 120-second operational wait. That
refusal is retained. A proposed guest-native alternative stopped at its identity
precheck and issued no power commands. The original graceful requests completed
later; all-six-off metadata and an explicit recovery receipt were then captured.
No destroy or forced shutdown was used.

A closed private copy of 525 evidence files was independently hash-verified
locally before cloud stop. VM disks, join media and installation secrets were
excluded. Raw evidence and credentials remain private; source and this report are
in [draft PR #4](https://github.com/jerpeter1/operator-transition-harness/pull/4).
The [dashboard](https://operator-lab-progress.red-hat-ente-1378.chatgpt.site) retains
GitOps results and reports LVMS separately. New live results have not been posted
to Jira; the earlier authorized readiness comment remains separate.

## Remaining work

Resume only the same retained HA cluster in a distinct bounded window, verify
current storage/guest identities, runtime/policy, HA and original acknowledged
data, then run the second added-node probe and missing-mandatory-device case.
Preserve the first probe's evidence and never rerun its writer to recreate it.
Remove only the exact owned negative class after independent proof, finish the
case audit/report, and cleanly stop idle compute again. No new three-hour clock
can replace or fill gaps in LVMS-01.

All guests share one hypervisor. These are bounded exploratory observations,
not host-failure HA, stress-capacity or production-support qualification. No
whole-OS-image bit-for-bit continuity claim is made for the planned HA resume;
its guard must bind actual offline file/storage identity and require fresh live
and independently read data proof before continuation.
