# Full fresh GitOps qualification rerun plan

Status: this historical plan was executed by the fresh November 12 run. See the
[final results](gitops-serial-transition-progress-20261112.md) for the full
GITOPS-01 pass, separate drift/HA assessments, disclosed interventions and clean
parking. The planning rationale below is retained as written.

The resumed run proved native topology convergence and separate drift/HA behavior,
but its HTTP evaluator reports that observation did not span the original first
provisioning mutation. Its completed two-hour window also contains two unknown
sampling gaps. Preserve those findings; a new fully observed attempt remains
required. This document is a plan, not an executed run or a passing result.

Use genuinely fresh OS installations on the same three retained guest domains,
UUIDs, hostnames, MACs and address bindings. Reused virtual hardware is inherited
infrastructure; the new test must be described that way, not as newly created VMs.
Never copy UUIDs to replacement domains or reuse old approval receipts. The scoped
standard enrollment authorization stays limited to the same two added guests,
with new current-boot serial/SSH, kubelet journal, CSR signature/identity and issued
certificate evidence. Normal certificate rotation remains unchanged.

1. Preserve current guest XML, disks, NVRAM, plan, certificates and raw results
   offline. Verify all six retained/current guests are off before fixture work.
2. Prepare an isolated storage pool with explicit ownership and empty-device
   verification; preserve the existing root disk and all existing guest disks.
   Measured root free space is 106.91 GiB; current fresh guest disks allocate
   approximately 124.77 GiB. Another comparable disk set plus the 40-GiB free-space
   floor does not fit on the existing root filesystem. Keep the same smaller
   compute profile; do not silently overwrite disks, extend the stop timer or
   change network/security/credential settings to make a run fit.
3. Provision only the fresh SNO initially. Added domains remain off and their old
   disks stay untouched. Bind the exact pinned release, installer, GitOps bundle,
   application revision and immutable image. Verify fresh cluster/machine identity,
   one registered Ready node, one healthy etcd voter, and the GitOps fixture.
4. Start trusted continuous HTTP/resource observation and accept 600 healthy
   baseline samples before ANY addition-specific new disk/NVRAM creation/reset,
   attachment, domain redefinition, media preparation/deployment, network change
   or boot. Fsync first_mutation_utc before the earliest such operation. Shared
   passive storage/network preparation is separately recorded fixture setup.
5. Install the two added nodes onto blank disks with no backing files or inherited
   OS state. Retain guest identity/address bindings; verify new boot, machine,
   Node and CSR identities against the new cluster. Keep original disks detached.
6. Preserve uninterrupted observation through native enrollment, exact three-voter
   qualification, supported CLI confirmation, original 1,800-second convergence
   deadline, final platform/GitOps/image/security checks, and complete HTTP review.
   Failed responses remain failures and missing slots remain unknown; no outage
   SLA was agreed. No drain repair, forced uncordon or manual topology status patch.
7. Run the separately scoped drift and HA cases after baseline evidence is fixed.
   Collect final evidence, stop owned observers and guests gracefully, verify AWS
   stopped, and publish source through private draft PRs. Detailed Jira results
   remain restricted to Red Hat Employee comments.

Before starting compute, implement and review retained-domain/offline-state,
new-disk, exact-volume/device, free-space and ownership guards. Replace the old
"domain must be absent" predicate with exact retained-domain verification, not
an unconditional bypass. Monitor free space in both root and the new storage
pool. Budget installation plus the full observation within the preserved four-hour
window; do not start a late mutation that cannot finish within that window.
