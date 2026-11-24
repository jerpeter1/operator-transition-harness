# OCPEDGE-3187 retained-lab discovery result — November 24, 2026

**Disposition: discovery observed; no operator or transition qualification.**

## Scope and safety

- The exact retained host `i-05679c215e5176bbb` (`r7i.2xlarge`) was started at `2026-11-24T21:12:41.168501+00:00` for one read-only discovery window.
- The existing `gobasebm` network, isolated proxy, retained 300 GiB XFS pool, and three existing `gobase_master_*` guests were activated. No guest, volume, credential, instance size, timer, or topology was added or changed.
- The three current guests reached API readiness with **3/3 nodes Ready**.
- The reviewed host guard gracefully shut down the three admitted guests; the three old `ostest` guests remained already off. All six domains were verified shut off with autostart disabled.
- The isolated proxy was stopped and no TCP 6443 listener remained.
- AWS independently observed the exact host **stopped** at `2026-11-24T21:33:35.709189+00:00` with the exact five retained volumes. Total window duration was `1254.541` seconds, within the 45-minute limit.
- No force, destroy, deletion, credential change, access change, operator installation, repair, or topology mutation occurred.

## Observed release and fixture readiness

- Cluster payload: `5.1.0-0.nightly-2026-11-04-060553` / `sha256:7ff38a397758086946e04ec5805dfe1f975bb005bb5853aeed50821fca5a6f1c`.
- Nodes observed: **3**.
- Nodes advertising `devices.kubevirt.io/kvm`: **0**.
- Red Hat catalog source was connected, but its index image reference remained mutable and unpinned.
- Virtualization, Local Storage, and SR-IOV package-manifest candidates were **Unverified**.
- No matching Virtualization, Local Storage, or SR-IOV subscription was observed in the expected namespace.
- Therefore the current fixtures do **not** qualify nested guest acceleration, a distinct Local Storage device, or a usable SR-IOV VF/peer. No transition case may be marked Passed from this discovery.

## Implementation finding

The retained host runs Python 3.9. The staged discovery source initially failed there because:

1. `shared_operator_phases.py` evaluated `Approval | None` as a runtime type alias.
2. `shared_operator_release_discovery.py` used `hashlib.file_digest`, which is unavailable before Python 3.11.

Both defects were fixed in source and covered by the existing focused tests. After the fixes, direct invocation of the reviewed `discover()` function completed on Python 3.9 and produced the report. The CLI retry still returned a generic `Unavailable` before evidence export, so CLI-specific failure handling remains an open implementation gap; the completed result above came from the direct function invocation with the same binding and private artifact sink.

## Evidence

Private receipt bodies and the closure manifest are retained under `lab/private/ocpedge-3187-discovery-20261124/` in the workspace. The report-bound raw receipt digests were independently verified after import. No raw receipt body, kubeconfig, SSH key, or cloud credential is published in this document or repository.

- Closure manifest SHA-256: `aed4d7025e0fbbf630f61d224d8594968965cd76ad8918221f9c860e919258d6`
- Discovery report SHA-256: `121cb51ce875db12a48293528c0a238072e9f9009ea623c214f3d7f00561b9cb`
- Host guest-stop receipt SHA-256: `cae35ace74d802c6ab548635815ebbc8ccac613690470825449280c1c0fc041b`
- Cloud stopped receipt SHA-256: `c88b2c24c27c70a54766d0c61dbbacf33386e2e8b714ec33cc2578846acba75a`

## Acceptance impact

- OCPEDGE-3252 reporting/safety semantics and Python 3.9 portability improved, but the trusted production approval registry and full live lifecycle remain open.
- OCPEDGE-3253 Virtualization remains blocked by zero KVM-advertising nodes and an unverified catalog candidate.
- OCPEDGE-3254 Local Storage remains blocked by an unverified candidate and no observed subscription or distinct device proof.
- OCPEDGE-3255 SR-IOV remains blocked by an unverified candidate and no qualified VF/peer.
- OCPEDGE-3256 live smoke remains not run for these operators.
- OCPEDGE-3257 reporting improved, but final report sealing is not live qualification.

Next source work: diagnose the remaining CLI-specific failure using the new bounded failure reason. The Python 3.9 hash/type-alias compatibility checks are now deterministic offline tests. Do not start another lab window solely for this source repair.
