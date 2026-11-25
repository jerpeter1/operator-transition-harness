# OCPEDGE-3187 Local Storage read-only discovery — November 25, 2026

**Disposition: blocked; no Local Storage install or transition was authorized or run.**

## Scope and safety

- The retained host `i-05679c215e5176bbb` (`r7i.2xlarge`) was started for one read-only Local Storage discovery window.
- The retained 300 GiB XFS pool was mounted, the existing `gobasebm` network and isolated proxy were started, and the three existing `gobase_master_*` guests were started.
- The API readiness gate observed **3/3 nodes Ready**.
- The reviewed host guard gracefully shut down the three admitted guests; the three old `ostest` guests remained already off.
- AWS independently observed the exact host **stopped** with the exact five retained volumes.
- No force, destroy, deletion, credential change, access change, operator installation, repair, or topology mutation occurred.

## Observed release and operator readiness

- Cluster payload: `5.1.0-0.nightly-2026-11-04-060553` / `sha256:7ff38a397758086946e04ec5805dfe1f975bb005bb5853aeed50821fca5a6f1c`.
- Nodes observed: **3**.
- Nodes advertising `devices.kubevirt.io/kvm`: **0**.
- The Red Hat catalog source was connected, but its index image reference remained mutable and unpinned.
- The Local Storage package-manifest candidate remained **Unverified**.
- No matching Local Storage subscription was observed in the expected namespace.
- Therefore this window does **not** qualify a Local Storage release, disk, PV/PVC fixture, or transition case.

## Implementation finding

The discovery source incorrectly passed the `openshift-marketplace` namespace to the cluster-scoped `packagemanifests.packages.operators.coreos.com` resource. That caused each package-manifest read to fail and every candidate to be reported as Unverified. The source now omits the namespace for package manifests, and the focused test asserts that no `-n` argument is sent for that resource.

A third read-only window captured bounded stderr and showed that the retained cluster still reported `the server doesn't have a resource type "packagemanifests" in group "packages.operators.coreos.com"` immediately after the three-node API-readiness gate. The source now retries each package-manifest read up to three times within the existing bounded deadline and exports every failed attempt's private stderr. This covers a slow package-server/API-discovery path without treating persistent unavailability as a pass. The guarded suite is now **201/201 passed**. A future read-only discovery window can use the corrected path and bounded retries; the earlier reports remain faithful records of their pre-fix behavior and must not be rewritten.

## OLM/API diagnostic

A separate read-only diagnostic window captured `oc api-resources`, the `v1.packages.operators.coreos.com` APIService, all CSVs, OLM deployments/pods, catalog sources, and subscriptions. The package-server manager and both `packageserver` replicas were Ready, but the APIService remained **Unavailable** with `FailedDiscoveryCheck`: the API server timed out connecting to `https://10.133.0.34:5443/apis/packages.operators.coreos.com/v1`. This explains why `packagemanifests` remained absent even though the catalog source was READY and the package-server pods were running. The diagnostic did not mutate the cluster.

## Host disk inventory

The host inventory observed five retained EBS volumes:

| Volume | Size | Filesystem | Current host use |
| --- | ---: | --- | --- |
| `vol-07d7dd7f0e30e6ec9` | 400 GiB | XFS root | Host root |
| `vol-0feed281b9c216829` | 300 GiB | XFS | Current retained LVMS pool |
| `vol-01d1c97c421826640` | 200 GiB | XFS | Retained unrelated volume, unmounted |
| `vol-02f0cb57ffb7fd959` | 200 GiB | XFS | Retained GitOps read-only volume, unmounted |
| `vol-0b1cdbb6963a71b25` | 200 GiB | XFS | Retained prior-LVMS read-only volume, unmounted |

The three 200 GiB volumes are not attached to the current `gobase_master_*` domains, but they are retained for prior purposes and contain existing XFS filesystems. They are **not unclaimed disks** for a new Local Storage fixture. Repurposing or deleting any one of them requires an explicit, separately authorized storage decision.

## Acceptance impact

- OCPEDGE-3254 Local Storage remains blocked by:
  - an unverified catalog candidate,
  - no observed installed subscription/CSV,
  - no unclaimed distinct disk,
  - no bound PV/PVC fixture.
- OCPEDGE-3253 Virtualization remains blocked by zero KVM-advertising nodes.
- OCPEDGE-3255 SR-IOV remains blocked by missing qualified hardware/peer evidence.
- No operator transition case is Passed from this window.

## Bounded package-server repair attempts

Two later bounded windows attempted a narrowly scoped OLM recovery. No operator installation or topology transition was requested or executed.

1. The bound kubeconfig was confirmed to have permission to patch the `packageserver` deployment. `oc rollout restart deployment/packageserver` returned success, but `oc rollout status` timed out waiting for the deployment spec update to be observed. The `v1.packages.operators.coreos.com` APIService remained **Unavailable** with `FailedDiscoveryCheck`.
2. A second window attempted to delete the `packageserver` pods. The `oc delete pod -l app=packageserver` command timed out after 120 seconds and did not write a completion receipt, so the exact pod state at timeout is unknown. The host was still safely stopped through the reviewed guard.

Both windows used the retained host, existing pool/network/proxy/guests, and native auto-stop timer. All current guests were gracefully shut down, old guests remained off, and AWS independently verified the exact host stopped with all five retained volumes. No force, destroy, deletion of cloud resources, credential change, access change, operator installation, or topology transition occurred.

Because two targeted OLM restart paths did not restore the APIService, do not continue blind repair attempts. The next action requires a platform/network owner to diagnose API-server-to-service connectivity or a separately reviewed recovery plan.

## Network and certificate diagnostic

A final read-only diagnostic captured API-server and OVN pod placement, the `packageserver` deployment, redacted `packageserver-service-cert` metadata, and the APIService. Observed state:

- OpenShift API server pods are Running on all three master nodes.
- OVN-Kubernetes control-plane and node pods are Running on all three nodes.
- The `packageserver` deployment reports **2/2 ready and available** replicas.
- The `packageserver-service-cert` Secret exists and contains the expected TLS keys; only metadata was retained.
- The `v1.packages.operators.coreos.com` APIService still reports `FailedDiscoveryCheck` and times out to a Ready package-server endpoint.

This narrows the failure to the API-server-to-service network path or a platform-level aggregated-API issue; it is not explained by missing package-server replicas, missing endpoints, missing certificate Secret, or an OLM network policy that blocks TCP 5443. A platform/network owner should diagnose the API-server-to-service path before any further repair.

## Evidence

Private receipts are retained under `lab/private/ocpedge-3187-local-storage-discovery-20261125/`. The remote evidence archive, discovery report, host inventory, host preflight, guest-stop receipt, cloud stop request, and independent stopped observation are owner-only. No raw cluster receipt, kubeconfig, SSH key, or cloud credential is published here.

Next action: choose whether to add a separately authorized Local Storage disk, explicitly repurpose a retained volume, or defer Local Storage. Do not silently use any retained 200 GiB volume.
