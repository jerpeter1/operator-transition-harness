# Approved LVMS successor setup — November 16

The unsigned nightly component blocked final-master firstboot in the original
setup. The user approved exceptions for only the 197 pinned payload digests on
the three isolated LVMS guests. The historical proposal remains unchanged;
owner-only approval and execution receipts bind its exact bytes and policy hash.
No broad experimental bypass, registry credential change or extra signature
exception was introduced.

A clean successor uses separate encrypted storage on the same smaller host.
The failed setup and prior GitOps disks/NVRAM remain preserved, with both pools
mounted read-only. Retained CPU, memory, UUID and NIC identities remain bound.
The native four-hour timer is unchanged. Only the initial guest has booted.

The Agent image built successfully, and its actual extra manifest matched the
approved MC. A declared lifecycle inspection gate stopped the VM on a natural
guest-requested shutdown before final-master startup. Read-only boot-disk
inspection verified the same complete approved policy in effective Ignition and
`/etc/mcs-machine-config-content.json`. The artifact hash is
`94294720470158011284f89966598983b4e22c1c80cb003da61a66758e2c86f1`, policy hash
`ff6c1d618a2f5cef9b5e3b41ebff031391e8ded762f4631ca313c659d537234f`.
Normal reboot/crash behavior was restored before final OS boot.

The first verifier refused a default empty replacement resource. Its refusal
and v1 source were preserved. The corrected verifier checks for an actual source,
still refuses unresolved replacement/external configuration, and passes seven
focused checks including that production shape. The repeated read had the same
artifact hash; no guest configuration or disk data was rewritten to obtain proof.

The isolated API proxy still trusted the previous cluster's public CA. A direct
API request verified the current installer CA, canonical TLS server name and
pinned release. Rebinding only that public-CA file preserved its prior bytes,
configuration bytes, owner and mode. The proxy reload restored canonical access
with required TLS verification. This pre-baseline setup intervention is separate
from operator results. Other signature rules and the original proxy are unchanged.

The installed OS has started cluster services, and the same bounded installer
waiter is following it. This is **not** a completed SNO qualification or an LVMS
result. Actual guest engine checks are now confirmed below. Full platform/exact-etcd
qualification, LVMS setup, all three cases, audit, reporting and clean parking
remain required. No data observation or topology mutation has begun. The user
contract measures durations without timing verdicts.

Setup source is in `lab/lvms-policy-run-20261116/`; credentials, raw boot configs,
keys, approval inputs and raw evidence remain private. No merge requested.

A completed online hypervisor backup of the new initial OS disk enabled read-only
extraction of its SSH public host key. The backup did not pause/restart the guest,
pivot its disk or change its source/configuration. Strict SSH then matched the
expected hardware UUID and boot ID, and verified the actual policy hash above.
Only the public key was extracted; the temporary backup and raw diagnostics stay
private on the owned encrypted pool. Prior disks were untouched.

The guest then exposed a separate setup omission: finite bridge access had not
been restored after the host restart. Only initial-node /32 to private-bridge /32
TCP 6443 and 22623 runtime rules were added, expiring before the stop deadline;
permanent rules were unchanged. The guest reached the API and registered naturally
without restart. Native bootstrap approved its CSRs. At 19:01 UTC the node was
still NotReady while platform/network startup continued. These are setup
interventions, separate from all three LVMS cases, which remain Not run.

The actual guest engine accepted the approved MCO digest (exit 0, 1.816 seconds)
and rejected an existing unlisted OCI signature-storage image manifest because
no signature existed (exit 125, 0.995 seconds). Registry manifest bytes were
independently fetched and content-digest checked first; this was not a nonexistent
reference/404 test. Neither image was executed, and policy hash/guest boot remained
unchanged. The original classifier missed the exact error wording; its false
summary and raw outputs remain preserved, with a separate corrected classification
that did not replay either pull. A broad repository metadata query timed out; a
bounded two-tag lookup supplied the immutable negative reference.

The original native install wait ended with exit 6 at its internal 40-minute
initialize limit, which spanned the connection outage. That result is preserved.
A separately bound native read-only wait follows the same running installation,
without restarting it. The node became Ready; database/static-pod replacement
and internal certificate errors then resolved naturally. At 19:26 UTC a direct
database capture showed exactly one expected member and one healthy endpoint;
overall platform convergence remained incomplete.

Prepared storage orchestration remains unexecuted: the disk helper can select an
independent successful native followup receipt without overwriting the first;
eight focused checks cover alternate receipt identity/failure/path guards. The
new pure inventory composer and eight focused checks bind independently captured
host volume/file/domain identities to guest blankness, actual root filesystem,
protected aliases, timestamps and boot identity. Optical media are permitted; a
third disk, root alias or /boot-only root claim fails. The run collector preserves
unique raw captures. Guarded OLM creation and exact-plan approval are staged source
only; no operator installation, data disk attachment or LVMS case is claimed.

The same installation completed at 19:29:10 UTC. A fresh read-only platform/SNO
and exact-one-voter capture passed at 19:29:19. The separate followup waited
1146.739 seconds; that is not total installation duration and has no timing verdict.
Only the initial new 10-GiB fixture disk was attached at 19:31:37, without restart
or old disk writes. Its blankness/identity qualified with 12 protected backings.
Earlier collector refusals are preserved: a retained libvirt storage-pool reference
needed explicit resolution to its file, and this RHCOS root uses composefs over
the protected XFS /sysroot. Eleven focused inventory checks cover these layouts.

The exact pinned Manual plan install-jdsl8 was approved after a fresh blank-disk
capture and full platform/ownership gates. Its CSV was stored via a catalog-owned
ConfigMap, rather than inline. The separately staged checker resolves the flat
reference, verifies source image/package/channel/encoding and owner UID, and
strictly bounds two-layer base64/gzip decoding. Nine focused checks pass; the
actual plan qualified before approval. Original refusal/source remain preserved.
The plan completed and LVMS 5.0.0 installed successfully. At 19:56:34 UTC its
operator runtime qualified with the exact pinned running image, current Deployment,
CSV/ReplicaSet/Pod ownership chain and zero manager restarts. An initial checker
held only the core fieldRef apiVersion=v1 default; its source and blocked capture
are preserved. The narrow default normalization passes six focused checks.

This is operator setup, not an LVMS case result. No LVMCluster, primary PVC,
Node admission or observation had begun at this checkpoint. Primary setup source
is prepared with fresh blank-disk/operator gates, restricted Pod server previews,
immutable selector and source, and no force wiping. All three cases remain Not run.


## Qualified primary setup and clean stop — 21:09 UTC

The initial Node was admitted only after fresh disk/host/guest checks. The single
LVMCluster consumed only its new 10-GiB disk. Its original PVC/PV/StorageClass,
CSI handle and node affinity were captured for later comparison. The initial
external setup observer completed once: 30/30 requests acknowledged, with all
bytes verified through the separate read-only reader. This is preparation; the
main 10,800-second clock has not started and LVMS-01/02/03 remain **Not run**.

The first independent reader exposed an XFS/CSI sharing constraint. Its PVC
publish request now uses the normal read-write default while the container's
data mount remains read-only. Actual mount flags proved the writer read-write,
the reader read-only, and both on the same filesystem. Failed Pod events, the
original renderer and a refused default-field comparison are preserved. Seven
renderer checks cover the corrected sharing behavior.

The public-host-key capture was qualified in the existing machine-config
administration namespace without changing admission, SCC, RBAC or namespace
labels. The nonprivileged helper reads only the public key file through a
read-only mount, with no token or private key. Its initial result exactly matched
the independently trusted key. The completed helper was deleted by bound UID and
spec; evidence remains private. This is administration instrumentation, separate
from case results.

The initial SNO shut down gracefully; all six guests stayed off. Checkpoint
capture first refused an unprivileged protected-path metadata read, then a
300-second full OS hash timed out. Neither attempt restarted a guest or changed
permissions. Separate recovery allowed 600 seconds for that same full read-only
hash. The completed checkpoint covers the full OS and data qcow2 files and all
six NVRAM files, with unchanged XML, file metadata and mount mappings. It and the
exact EBS serial/UUID/mount inventory were downloaded and verified privately.
The same small cloud host was then stopped normally and confirmed stopped.
The four-hour native safeguard was unchanged throughout.

Next work is a guarded LVMS-specific resume and case controller. It must restore
narrow, expiring connectivity before guest boot; verify retained disk hashes and
volume identity; and freshly qualify platform, LVMS and independent data reads.
The first 600 successful observation slots and live process binding must precede
all added-node resources. Durations will be measured without timing verdicts.


## First resume window held before storage mounts — 21:50 UTC

The same small host restarted with its original SSH trust and native stop timer.
All six guests remained off. The read-only preview first required an existing
host receipt to be staged, then exposed a reader bug that stripped XML trailing
newlines before comparing raw hashes. The actual saved and current guest
definitions matched byte-for-byte. A separate reader version fixed that bug and
passed the preview; failed previews and both exact source versions are retained.

The one-shot apply then refused unprivileged directory iteration on the protected
empty pool mountpoint. An independent check proved all three pools unmounted and
all six guests off. No guest boot, storage mount, case observation or topology
mutation occurred. The original intent and logs were preserved, and the idle host
was stopped normally. Recovery will use a privileged read-only directory probe
with unchanged permissions and a separately bound recovery intent; it has not
been run. All three LVMS cases remain Not run.

The initial build cache received an additional independent check in this window:
its ISO hash exactly matched the pinned installer's CoreOS stream metadata.
This created no join media or guest resources.
