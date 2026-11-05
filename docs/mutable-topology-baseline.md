# SNO to three-node transition safety

The mutable-topology role has three recovery actions disabled by default. Keep the baseline run unassisted: collect evidence first, then run any explicitly permitted recovery as a separate intervention.

| Variable | Default | Behavior when enabled |
| --- | --- | --- |
| `sno_allow_unfiltered_csr_approval` | `false` | Approves every pending CSR returned by the API without checking requester or node identity. The default fails when pending CSRs exist. |
| `sno_allow_manual_topology_status_patch` | `false` | Patches both Infrastructure topology status fields if CCO does not reconcile them during the Phase 8 observation window. The default stops and preserves the unreconciled state. |
| `sno_allow_ingress_reset` | `false` | Deletes the ingress-operator pod and default IngressController when its configured replicas are still `1`, allowing recreation with HA defaults. The default stops before either deletion. |

## Review and recovery

For pending CSRs, inspect each request's requester, signer, usages, subject and node identity. Approve only requests whose identity and purpose have been verified, using the individual CSR name. The toolbox does not implement an identity-scoped automatic approval policy. Setting `sno_allow_unfiltered_csr_approval=true` is a broad recovery override and must be reported as an intervention, not as an unassisted pass.

If CCO has not reconciled topology status in Phase 8, preserve the Infrastructure resource, CCO logs, events and workload probes before deciding on recovery. Setting `sno_allow_manual_topology_status_patch=true` applies the status patch after the wait expires; this is not evidence that CCO reconciled successfully.

If the IngressController still has `spec.replicas=1`, review the current resource and desired configuration before allowing its reset. Setting `sno_allow_ingress_reset=true` permits deletion of both the ingress-operator pod and the default IngressController so the operator can recreate them.

Pass an explicit override to the deployment command only for a separately recorded recovery, for example:

```sh
make sno-to-3node EXTRA_ARGS="-e sno_allow_manual_topology_status_patch=true"
```

Replace the variable with the single recovery gate being approved. Do not combine overrides without a reason recorded in the run evidence.

## Staging and drain repair

`stop_before_transition_confirm=true` stops only in Phase 8, after node provisioning and join, etcd checks, load-balancer setup, DNS transition and the topology preflight. It stops before the `oc adm transition topology ... --confirm` command. Earlier phases may already have changed cluster and host state; this flag is not a dry run or rollback point. It is not used when the role detects that the cluster is already highly available.

MCO drain repair is a separate behavior controlled by `sno_auto_fix_drain`, which defaults to `true`. It can intervene during rollout polling, independently of the three recovery gates above. For an unassisted baseline observation, set `sno_auto_fix_drain=false` and record the setting. A drain repair must be reported separately from the topology or operator result.

## Local guard tests

Run the isolated Ansible tests from the toolbox repository root. They use a fake `oc` executable and do not access a cluster:

```sh
python3 hack/test-sno-transition-guards.py
```

Ansible must be available on `PATH`. To select a particular executable, set `SNO_TEST_ANSIBLE_PLAYBOOK`:

```sh
SNO_TEST_ANSIBLE_PLAYBOOK=/path/to/ansible-playbook python3 hack/test-sno-transition-guards.py
```

The suite covers the default-deny gates, scoped CSR failures, staging collisions,
cluster-operator capture/health checks, and secure boot-path requirements.

## Node-addition authorization boundary

`sno_allow_node_addition` defaults to false. The first task denies entry before
preflight itself, which can repair DNS, and before ignition or VM creation. When
the boot checkpoint is enabled, a read-only target collision guard also runs
before preflight and refuses existing target domains, boot-disk files, or
conflicting DHCP/DNS reservations. It never deletes or reuses them.
`stop_before_transition_confirm` remains a separate Phase 8 stop and must never
be used to qualify an unchanged SNO. Explicit node-addition permission is a
necessary gate, not evidence that capacity, routing, CSR identities or workload
readiness passed. The baseline runbook must verify those separately.

The `sno_vm_vcpus`, `sno_vm_ram_mb`, and `sno_vm_disk_gb` variables describe
**each added VM**. They do not describe or resize the existing SNO.

`sno_allow_topology_confirmation` also defaults to false and is checked immediately
before the CLI `--confirm` invocation. Node-addition permission does not authorize
confirmation. Keep both gates false for read-only preparation. Do not bypass the
entry gate with task-selection flags. A whole-playbook rerun is not a safe resume;
review actual guest and network state before any continuation.

`sno_stop_after_node_boot=true` now ends after boot and before the role's CSR
approval, etcd wait or network transition. Cluster controllers remain active.
This checkpoint permits independent guest-key binding without a provisioning
rerun. Staging requires a preinstalled `coreos-installer`, explicitly bound ISO
path and SHA-256, strict MCS CA validation, and KVM-backed guests; installation
uses the ISO's local payload with `--offline`. Cluster operator capture and
structure failures always stop preflight, and degraded operators stop unless
`sno_allow_transition_with_warnings=true` is explicitly set. A separately
authorized standalone bounded join observer in harness PR #1
creates no guests and changes no networking/topology.

The optional `sno_use_identity_csr_join=true` path requires private regular
mode-0600 runner/approver/plan files, reviewed SHA-256 pins for both executable
sources, an existing SNO node name, and a new private evidence directory. File
bindings are checked before provisioning; actual plan/key validation occurs
immediately before approval, after keys can be obtained from verified guests.
Missing or unbound keys fail closed. The runner defaults read-only when invoked
standalone; the authorized role path explicitly requests scoped approval. It
polls every 60 seconds within the configured join timeout, and never falls back
to broad approval. Preserve all partial receipts on failure or timeout. Installing
these source files is a separate controlled preparation step, not an implicit
download of executable code by the transition role.

The host MCS health probe uses the discovered SNO address with curl `--resolve`,
while preserving the api-int hostname/SNI and cluster CA verification. This avoids
requiring the hypervisor resolver to know api-int before HA DNS work. The separate
libvirt DNS check still validates guest-network api-int resolution. A successful
health probe does not qualify the hypervisor resolver or HA gateway routing.
