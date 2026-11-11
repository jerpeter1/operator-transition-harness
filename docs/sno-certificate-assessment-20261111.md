# SNO certificate assessment: API serving certificate blocks access

The authorized SNO-only diagnostic window ran on November 11, 2026, from
14:52:32 UTC until compute was verified stopped at 14:57:56 UTC. **No manual CSR
approval, certificate repair, service restart or topology action occurred.**
Both staged guests stayed shut off. Current SNO/GitOps health remains unqualified;
all 15 transition cases remain Not run.

The window followed the [reviewed procedure](sno-certificate-recovery-procedure-20261111.md).
Normal boot and automatic controller certificate behavior were authorized. The
API's expired serving certificate prevented a fresh authenticated API snapshot,
so automatic CSR approval/issuance and current pending requests are unknown.
The five pending requests recorded November 5 remain historical observations.

## Observed evidence

| Finding | Result and limit |
| --- | --- |
| Preserved SNO identity | Domain UUID and disk-source bindings match the prior capture; runtime-only disk indices excluded. Strict existing SSH trust succeeded. Guest machine-ID hash matches the November 5 Node machineID. This binds the guest to the prior node evidence, not a current pending CSR key |
| Clock and services | Host and guest report synchronized UTC. Kubelet and CRI-O became active during normal startup; kubelet reports v1.37.1. Exact downstream source revision remains unbound |
| API endpoint | Existing CLI credentials and TLS verification failed because the served leaf expired November 6 at 01:52:52 UTC. A separate TLS verification attempt and offline verification against the existing admin trust bundle independently report leaf expiry |
| API certificate source | Served public fingerprint matches the mounted external-loadbalancer serving certificate. The current API manifest references static-pod revision 10 |
| Configured CSR signer | Current KCM manifest revision 8 and configuration map its signing-cert argument to the mounted CSR signer public certificate. Valid November 5 18:54:14 through December 5 18:54:15 UTC, CA constraints/key usage present. OpenSSL verifies its chain against both the mounted API client trust bundle and revision-10 kubelet-serving trust bundle |
| KCM client certificate | Mounted controller client leaf expired November 6 at 01:52:52 UTC; verification against the mounted API client trust bundle reports leaf expiry. Signer public-chain validity does not prove that the controller can authenticate or issue requests |
| SNO kubelet client/serving certs | Current symlinks still resolve to November 5 files, both expired November 5 at 20:28:24 UTC. The old client certificate no longer builds a chain to the captured current API client trust bundle. No replacement current kubelet certificate was observed |
| Existing admin client certificate | Public client leaf remains time-valid until November 2036. Authentication/authorization could not be tested past the API server TLS failure |
| Health evidence | Fresh node heartbeat, Node UID/API identity, CSR state, operator health and GitOps state could not be captured. Old Ready=True and 600/600 fixture results cannot establish current health |

The first startup capture was taken before kubelet/CRI-O activation. A later
bounded service capture established both active; the initial inactive result was
startup timing, not a service repair. A failed NetworkManager wait-online unit
was observed despite synchronized clocks and successful strict guest SSH; it was
not changed or assigned as the certificate failure's cause.

The public inventory was refined from first-certificate extraction to parsing
every certificate block in the selected files and kubeconfig public fields:
551 blocks including duplicate historical revisions. Full-bundle verification
found the current CSR signer's issuer and validated the chain; the old first
certificate in a bundle was not treated as proof that the whole bundle expired.
Certificate dates, request names, public fingerprints and chain composition
cannot establish possession of a current pending private key.

## Decision and next action

**This is broader certificate recovery, not an approval-only SNO fix.** The
mounted CSR signer public chain passes, but API serving TLS and the mounted KCM
client certificate are expired. Per Phase A's stop condition, evidence was
preserved and the lab parked rather than bypassing TLS or attempting repair.

No exact manual CSR approval can be proposed from this window: the current
request set was inaccessible and independent candidate-key binding remains
unresolved. The next bounded work is to bind the installed release's certificate
recovery-controller behavior and prepare an API/KCM certificate-recovery scope.
Review whether a longer normal recovery observation is warranted before
proposing service or certificate mutations; this brief stop-on-TLS-failure window
does not prove automatic recovery cannot succeed. Any new start or repair must
be presented with its exact scope and evidence requirements. Preserve existing
identity, trust policy, allocations, disks and timer; do not rerun provisioning.

## Validation and preservation

Public certificate chain checks ran locally after shutdown. Two CSR signer
checks passed; API and KCM client checks returned the expected expiry failure;
old SNO client chain validation failed. Strict SSH and machine-ID/UUID/disk
comparisons corroborated the existing guest identity. No new HTTP acceptance or
transition test ran.

Raw private captures, configured-path mapping, command statuses and public-only
chain checks are retained in the workspace's private diagnostic directory with
0700 directories and 0600 files. No private keys, complete kubeconfigs, tokens,
host addresses, UUIDs or raw logs are included in this report. Clean shutdown
completed for SNO, both other guests remained off, the auto-stop timer was active,
and AWS confirmed stopped on the same smaller r7i.2xlarge host. No force-stop,
resize, rebuild, HA routing mutation or topology confirmation occurred.
