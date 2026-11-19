# LVMS negative fixture — November 16, 2026

## Preview-only input and output

`lab/lvms_negative_fixture.py` reads two actual captured JSON objects: the
existing healthy `LVMCluster` and one selected core/v1 `Node`. It emits a JSON
Patch preview only. It has no apply mode, guest command, cloud action, or second
`LVMCluster` path. The output tests the captured LVMCluster UID, resourceVersion,
and complete original `spec` before appending one `lvms03-missing` DeviceClass.

The temporary class is non-default, limited to the node whose
`kubernetes.io/hostname` label exactly matches its Node name, and has only the
mandatory path `/dev/disk/by-id/lvms03-intentionally-absent`. Force wipe is
explicitly false. No thin-pool configuration is needed for this DeviceClass.
The renderer rejects unhealthy pre-state, a wrong namespace or malformed
identity, a mismatched node hostname label, a duplicate temporary class, or a
conflicting configured device path. It does not prove the path is absent on the
node; collect independent node device/path evidence before considering the
preview for application. Run only after LVMS-02's admitted-node observations
are complete and frozen, with the predeclared label gate and original class
selector preserved. Never apply the output during LVMS-01's natural window.

Before applying any preview, bind the selected Node UID/boot identity to the
frozen post-LVMS-02 cluster and revalidate that identity immediately before the
update. Verify the path is absent rather than a dangling symlink. Capture raw
StorageClass, LVMVolumeGroup, TopoLVM LogicalVolume, PV/PVC and per-node VG
inventories; none may already use the temporary class/name. Existing orphaned
resources are a blocker, not a fixture to adopt. Preserve the original class,
selector, volume identities and acknowledged data for before/after comparison.

For the live observation, the Failed status is only one assertion. Capture
`vgs`/`lvs` reports and protected-disk state from the target node, plus CSI capacity
objects if the driver publishes them. Verify no temporary VG/devices or positive
usable capacity is reported and no protected disk changed. Record unavailable
capacity-publication evidence explicitly; a missing capture is not proof of zero.
The preview renderer does not implement these assertions or produce a case verdict.

## Pinned expected observation

The source pin is lvm-operator commit
[`4db2e53f9857b96a3d0289eff0da60d978b6abd9`](https://github.com/openshift/lvm-operator/commit/4db2e53f9857b96a3d0289eff0da60d978b6abd9).
Its `DeviceSelector` JSON keys are `paths`, `optionalPaths`, and
`forceWipeDevicesAndDestroyAllData`. All `paths` must resolve on each selected
node ([pinned type source](https://github.com/openshift/lvm-operator/blob/4db2e53f9857b96a3d0289eff0da60d978b6abd9/api/v1alpha1/lvmcluster_types.go#L289)).

For a missing mandatory path, the pinned resolver uses `filepath.EvalSymlinks`;
the mandatory-path verifier returns a resolution error before device discovery.
The VG manager writes the VG status as `Failed` with the returned text in
`reason`; it changes that to `Degraded` only when the VG already has devices.
For this new class there should be no devices, and `excluded` should not list
the absent path because it contains devices actually discovered and filtered.
See the [pinned resolver](https://github.com/openshift/lvm-operator/blob/4db2e53f9857b96a3d0289eff0da60d978b6abd9/internal/controllers/symlink-resolver/resolver.go#L1),
[mandatory-path verifier](https://github.com/openshift/lvm-operator/blob/4db2e53f9857b96a3d0289eff0da60d978b6abd9/internal/controllers/vgmanager/devices.go#L84),
[VG reconciliation](https://github.com/openshift/lvm-operator/blob/4db2e53f9857b96a3d0289eff0da60d978b6abd9/internal/controllers/vgmanager/controller.go#L209),
[VG status writer](https://github.com/openshift/lvm-operator/blob/4db2e53f9857b96a3d0289eff0da60d978b6abd9/internal/controllers/vgmanager/status.go#L74),
and [`VGStatus` fields](https://github.com/openshift/lvm-operator/blob/4db2e53f9857b96a3d0289eff0da60d978b6abd9/api/v1alpha1/lvmvolumegroupnodestatus_types.go#L69).

The exact per-node status source is
`LVMVolumeGroupNodeStatus.spec.nodeStatus[]`; the class entry fields include
`name`, `status`, `reason`, `devices`, and `excluded`. The aggregate view is
`LVMCluster.status.deviceClassStatuses[]`, with `name` and `nodeStatus[]`;
each node item has `node` plus the inline VG status fields. Expected new-class
entry: `name: lvms03-missing`, `status: Failed`, `reason` containing
`failed to resolve symlink to determine available or setup path`, and no
consumed devices.

At aggregate level expect
`LVMCluster.status.conditions[type=VolumeGroupsReady]` to be `status: False`,
`reason: VGsFailed`, `message: One or more VGs are failed`; then
`LVMCluster.status.state: Failed` and `ready: false`. The resource-reconciliation
condition may remain available. These values follow the pinned
[readiness aggregation](https://github.com/openshift/lvm-operator/blob/4db2e53f9857b96a3d0289eff0da60d978b6abd9/internal/controllers/lvmcluster/status.go#L79)
and [readiness translation](https://github.com/openshift/lvm-operator/blob/4db2e53f9857b96a3d0289eff0da60d978b6abd9/internal/controllers/lvmcluster/status.go#L140).

Only one LVMCluster is supported: duplicate creation is rejected by the
[webhook](https://github.com/openshift/lvm-operator/blob/4db2e53f9857b96a3d0289eff0da60d978b6abd9/api/v1alpha1/lvmcluster_webhook.go#L116),
and the [controller checks the singleton invariant](https://github.com/openshift/lvm-operator/blob/4db2e53f9857b96a3d0289eff0da60d978b6abd9/internal/controllers/lvmcluster/controller.go#L156).
The isolated negative case therefore appends a temporary class to the existing
singleton after healthy baseline evidence is frozen; it must preserve and
recheck the original PVC/PV identity and data.

## Cleanup gate

There is no cleanup-patch generator. Pinned admission allows removing a
non-default DeviceClass and does not check for LogicalVolumes or PVCs. On the
next reconcile, removing a class requests deletion of its generated StorageClass
and LVMVolumeGroup API object without first checking LogicalVolumes. Physical VG
cleanup is handled separately by the VG manager, which has a retained-user-LV
check in its [delete path](https://github.com/openshift/lvm-operator/blob/4db2e53f9857b96a3d0289eff0da60d978b6abd9/internal/controllers/vgmanager/controller.go#L578).
Do not use class-removal admission alone as evidence that cleanup is safe; inspect
the pinned [class-removal admission](https://github.com/openshift/lvm-operator/blob/4db2e53f9857b96a3d0289eff0da60d978b6abd9/api/v1alpha1/lvmcluster_webhook.go#L332)
and [orphan-class cleanup](https://github.com/openshift/lvm-operator/blob/4db2e53f9857b96a3d0289eff0da60d978b6abd9/internal/controllers/lvmcluster/controller.go#L366).

Before cleanup, independently re-evaluate a fresh raw
TopoLVM `LogicalVolumeList` showing no item with
`spec.deviceClass: lvms03-missing` (the pinned TopoLVM API defines that field),
and verify there is no PVC or PV using generated StorageClass
`lvms-lvms03-missing`. Preserve the original class and PVC. This preview tool
intentionally does not emit a delete patch; no cleanup action is implied by the
LVMS observation. The TopoLVM API pin comes from the lvm-operator replacement
in its [`go.mod`](https://github.com/openshift/lvm-operator/blob/4db2e53f9857b96a3d0289eff0da60d978b6abd9/go.mod#L54);
`spec.deviceClass` is defined by [TopoLVM source](https://github.com/openshift/topolvm/blob/4afd98d12a23/api/v1/logicalvolume_types.go#L13).
