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
