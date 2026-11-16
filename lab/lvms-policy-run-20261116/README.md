# Approved LVMS policy successor setup source

Snapshot of the orchestration used for `lvms-full-20261116-policy1`. This is
pre-baseline setup, not a live LVMS case or a reusable execution authorization.
Private host/storage/SSH bindings, proposal, approval receipt, install configs,
pull secret, keys and raw evidence are deliberately absent. Each script requires
its original owner-only run context and guards existing intents instead of
restarting an uncertain operation. Preserve the failed setup and old pools.

The workflow provisions separate owned storage through the existing cloud helper,
starts the smaller host, verifies all guests off and old pools read-only, builds
an Agent image with the approved custom master MC, and verifies the ISO's actual
extra manifest separately. A declared lifecycle gate sets only the initial SNO's
`on_reboot` and `on_crash` to `destroy`. The pinned BIP final installation uses a
normal reboot, allowing read-only boot-artifact inspection before final OS boot.
Classify earlier halts; do not assume every Agent transition has the same path.
Restore the original lifecycle settings before the final master starts and before
any LVMS baseline. No OS service/permission change or broad image-policy bypass.

`lvms_policy_artifact.py` verifies embedded final Ignition merges and the full
rendered master MC against the approved policy. `lvms_setup_reboot_gate.py` makes
the narrow lifecycle change. The gate does not establish actual policy-engine
behavior, platform health, operator qualification or any LVMS result. Run those
checks before starting the separately planned cases. Source snapshot does not
contain a claim that the final artifact has already qualified.

The first artifact check refused an empty Go-default `replace.verification`
object as if it were an actual replacement. That refusal and source v1 are
preserved. The separately staged v2 only treats a replacement as active when it
has a source; actual replacements/external merges still fail closed. Seven
focused tests include the production-shaped empty resource. The same disk boot
artifact was then read again and verified as the final master, with all 197
exceptions in both effective policy and full rendered master MC. The original
lifecycle behavior was restored before final OS startup. The read-only installer
waiter now follows that same installation; runtime qualification/cases remain.

The existing isolated HAProxy API health check still pinned the previous cluster's
public CA. The direct API verified against the new installer CA and canonical
server name. `bind-current-api-ca.py` preserves the old public certificate, pins
the current fixture CA atomically, preserves configuration bytes and ownership/
permissions, validates HAProxy configuration and reloads only the isolated lab
proxy. Canonical API access then succeeded. Required TLS verification remains;
no guest image-signature rule, global trust store or original proxy configuration
is changed. This is a declared pre-baseline fresh-fixture trust binding.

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

Runtime continuation source now preserves the initial native wait timeout and
follows the same installation separately. Positive and unlisted-unsigned OCI
engine checks completed, with raw outputs private and a corrected phrase-only
classification receipt. `attach-initial-lvms-disk.py`,
`capture-initial-disk-inventory.py` and `lvms-olm-setup.py` are prepared guarded
next steps, still unexecuted at this checkpoint. Pure device/selected-wait receipt
checks each pass eight focused tests. All three LVMS cases remain Not run.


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


## Original LVMS-01 observation and first addition — 22:58 UTC

The resumed initial node passed fresh platform, policy, used-disk identity and
independent data checks. The original 10,800-second observation started at
22:21:08.793014 UTC. Its first 600 slots and independent read-only archive passed
before the first mutation marker and either join ISO existed. The original
process remains active; this checkpoint does not claim a completed LVMS-01 case.

Both offline join ISOs bind the actual cached CoreOS image, strict live MCS CA,
rendered machine configuration and approved 197-digest policy. The first added
guest booted at 22:42:49 UTC. Its client and serving CSRs were separately reviewed
against the trusted public console key, current guest UUID/boot/kubelet process,
journal-created request and API identity; the serving review also checked the
issued client chain. It became Ready at 22:53:29 UTC. Fresh inspection proved its
separate 10-GiB disk blank and protected 14 existing backings before guarded
admission to the original singleton. The third guest remains off while the
platform converges to a healthy two-node prefix.

The admission guard initially refused the API's omitted `default: false` field.
The pinned Go API declares this boolean with `omitempty`. A separate staged
controller now accepts only an absent value or literal false and rejects true,
null and other types. Four focused checks pass. Failed previews wrote no Node
labels. The active observation source bundle was preserved unchanged.

`lvms_added_probes.py` prepares LVMS-02 only after the original full natural
observation, independent archive, original volume identity and fresh three-voter
HA evidence qualify. Each added node gets a separate finite writer and independent
read-only reader. The second apply revalidates the first probe's raw saved data,
log, durable witness and volume evidence; consumed platform snapshots require
hash bindings. Eleven focused controller checks pass. This source has not been
staged or exercised live; LVMS-02 and LVMS-03 remain Not run. Durations have no
pass/fail timing threshold.
