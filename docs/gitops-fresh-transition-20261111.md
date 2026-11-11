# Fresh GitOps transition fixture: execution and provenance

**Updated:** 2026-11-11 UTC
**Status:** Initial Agent ISO built successfully; the fresh SNO guest has booted and installation is progressing. API readiness was reported at 23:00 UTC. The SNO health gate, GitOps baseline, and full GITOPS-01 transition verdict are not yet established.

## Scope and isolation

This is a new `gobase` cluster on the preserved libvirt host. The three original `ostest` guests remain offline with their existing disks and identities retained. The new fixture uses separately staged cluster inputs, domain identity, network, boot disk, NVRAM, and artifacts. The install configuration preserves the original resource profile and uses distinct cluster, service, and machine networks. No prior fixture setup or destructive host-wide configuration workflow was rerun.

The planned SNO profile is 24 GiB RAM, 8 vCPUs, and a 120 GiB thin boot disk. The two additional control-plane guests are each staged at 16 GiB RAM, 4 vCPUs, and a separate 120 GiB thin boot disk. Domain XML enables `freePageReporting`; QEMU advertised support. This is a configuration/provenance record only: reclaimed memory and cost savings have not been measured or claimed.

## Execution record

| UTC time | Observation |
|---|---|
| 22:43:29 | New libvirt network activated with autostart disabled. The retained network definition was unchanged, all original guests were off, and fresh cluster DNS names resolved through the new bridge. |
| 22:45:32–22:48:04 | Pinned Agent installer built `agent.x86_64.iso`; process exit code 0. Installer output recorded 1 control-plane replica, 0 arbiter replicas, and 0 worker replicas, consumed the install config, extra manifests, and Agent config, and wrote the ISO. |
| 22:48:04 | ISO build completed. SHA-256: `37535b5e130bc5953bafe0c62c370b559720e0abc1ed89f14e697275d4ef7854`. |
| 22:49:57 | Fresh internal proxy was active. API readiness returned HTTP 200 with CA and hostname verification; ingress readiness returned HTTP 200. Listeners were limited to the new internal bridge. Temporary 90-minute rules permitted only the new network to reach the host API and machine-config service. No permanent firewall or public-zone setting changed. |
| 22:51:02 | Fresh SNO guest booted from the verified ISO. Its domain/boot identity was bound and the old guests remained offline. Native host auto-stop remained active; guest autostart is disabled. |

The receipts establish successful ISO creation and guest boot only. They do not establish installation completion or cluster readiness.

## Pinned source behavior

Inputs and tooling were pinned to installer commit `970dca4c46db1c163cec79146dd6e4b3de0b6b5c`, OpenShift nightly `5.1-nightly-Nov-4`, and `oc` commit `2f55121aecb29c388ce2f8a6aab1705d911c494a`.

- The installer reads extra YAML/YML manifests from `openshift/` and embeds them into the Agent image's extra-manifest path. The custom MachineConfig was staged there before image generation. See [ExtraManifests loader](https://github.com/openshift/installer/blob/970dca4c46db1c163cec79146dd6e4b3de0b6b5c/pkg/asset/agent/manifests/extramanifests.go#L12-L61) and [Agent ignition embedding](https://github.com/openshift/installer/blob/970dca4c46db1c163cec79146dd6e4b3de0b6b5c/pkg/asset/agent/image/ignition.go#L326-L337).
- For `controlPlane.replicas: 1`, the pinned Agent installer requires zero total compute replicas; for `none` platform it requires OVNKubernetes. The built image reported this SNO shape. See [pinned SNO validation](https://github.com/openshift/installer/blob/970dca4c46db1c163cec79146dd6e4b3de0b6b5c/pkg/asset/agent/installconfig.go#L296-L321).
- `OPENSHIFT_INSTALL_EXPERIMENTAL_DISABLE_IMAGE_POLICY=true` was set only for ISO creation. Pinned source passes this value into the Assisted Service container started from the ISO, for install-time image-policy validation. The pinned hook does not add a persistent cluster manifest. See [environment handling](https://github.com/openshift/installer/blob/970dca4c46db1c163cec79146dd6e4b3de0b6b5c/pkg/asset/agent/image/ignition.go#L432-L478) and [Assisted Service unit](https://github.com/openshift/installer/blob/970dca4c46db1c163cec79146dd6e4b3de0b6b5c/data/data/agent/systemd/units/assisted-service.service.template#L17-L22).
- The pinned `oc adm node-image create` add-nodes workflow is **worker-only**. The pinned installer explicitly sets expected master count to zero and treats every host in the add-nodes config as a worker. Its flags do not select a node role. Do not use that path or a worker-role patch for the planned control-plane expansion. See [pinned add-nodes workflow](https://github.com/openshift/installer/blob/970dca4c46db1c163cec79146dd6e4b3de0b6b5c/pkg/asset/agent/image/ignition.go#L206-L223) and [pinned `oc` flags/config handling](https://github.com/openshift/oc/blob/2f55121aecb29c388ce2f8a6aab1705d911c494a/pkg/cli/admin/nodeimage/create.go#L51-L70).
- The source-backed SNO control-plane expansion path stages a native RHCOS ISO with ignition that merges the fresh SNO Machine Config Server's `config/master` ignition. The reference transition source retrieves the MCS CA, builds `master.ign` carrying that CA and the MCS merge URL, embeds it into an auto-install ignition, then runs `coreos-installer iso ignition embed` and installs from that ignition. See the prior toolbox implementation at commit [`ad0fd96`](https://github.com/openshift-eng/two-node-toolbox/tree/ad0fd96c704883a8fbeac9c55c4bb3d527457155/deploy/openshift-clusters/roles/mutable-topology/sno-to-3node): [MCS ignition generation](https://github.com/openshift-eng/two-node-toolbox/blob/ad0fd96c704883a8fbeac9c55c4bb3d527457155/deploy/openshift-clusters/roles/mutable-topology/sno-to-3node/tasks/ignition.yml#L1-L39), [master ignition template](https://github.com/openshift-eng/two-node-toolbox/blob/ad0fd96c704883a8fbeac9c55c4bb3d527457155/deploy/openshift-clusters/roles/mutable-topology/sno-to-3node/templates/master.ign.j2#L1-L21), [auto-install ignition template](https://github.com/openshift-eng/two-node-toolbox/blob/ad0fd96c704883a8fbeac9c55c4bb3d527457155/deploy/openshift-clusters/roles/mutable-topology/sno-to-3node/templates/auto-install.ign.j2#L1-L25), and [per-node ISO embedding and boot sequence](https://github.com/openshift-eng/two-node-toolbox/blob/ad0fd96c704883a8fbeac9c55c4bb3d527457155/deploy/openshift-clusters/roles/mutable-topology/sno-to-3node/tasks/boot-nodes.yml#L44-L130). The historical auto-install template includes an `--insecure` flag; do not copy that setting. The currently checked-out hardened source instead verifies MCS health with the extracted CA and uses the offline install mode. This is method evidence, not qualification of the current SNO or authorization to run the toolbox role unchanged; its surrounding automation uses shared/global paths and destructive VM operations. Adapt only the isolated ignition and ISO steps for the fresh domains after the baseline and probes are active.

## Required sequence before adding any node

1. Wait for the initial SNO installation to complete and verify cluster health.
2. Apply the planned GitOps configuration to this fresh cluster and capture its baseline.
3. Start the full-scope continuous probes and preserve their original clocks and sampling windows.
4. Confirm the probes are active, then start the original one-node-to-HA GITOPS-01 transition and its 1,800-second clock at the confirmation point.
5. Only after the initial SNO, GitOps baseline, and probes are established, stage each additional control-plane guest using fresh MCS `config/master` ignition embedded into a native RHCOS installation ISO. `oc adm node-image create` is not the control-plane enrollment path for this pin.

Until these steps complete, the original GITOPS-01 case remains ungraded. The earlier existing-fixture topology segment and the successful fresh ISO build are not a substitute for the full transition case.

## Receipt provenance

This note was written from the sanitized receipts `prepared-inputs.json`, `network-activation.json`, `latest-build.json`, `domain-staged.json`, `proxy-setup.json`, and `boot-sno.json` in the private run directory. Credentials, node addresses, MAC addresses, UUIDs, raw cloud telemetry, and raw logs are intentionally omitted.

The day-one public-key evidence MachineConfig is checked in as `fixtures/gitops-http/public-hostkey-evidence-machineconfig.yaml`; its decoded script and unit match the executed ISO inputs. `lab/bind-serial-ssh-hostkeys.py` verifies the trusted serial block against the expected domain UUID and refuses implicit host-key rotation. Its ten focused tests cover malformed and mismatched evidence, incomplete latest records, and existing trust.
