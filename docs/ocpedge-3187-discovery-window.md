# OCPEDGE-3187 — decision packet: retained-lab discovery only

**Disposition: not authorized or run.** The retained November 19 observation did not have Virtualization or Local Storage installed, and the local inventory has no verified current bindings for those operators or SR-IOV. This work does not qualify nested guests, hardware or current package support. Do not run an installation or a transition on the strength of this packet.

## One decision, independent of transition approval

- **Maximum:** one 45-minute window on the existing smaller retained instance, starting from the first power-on request or, if already running, the first discovery action after checking that no unrelated authorized work is underway. Reserve the last 15 minutes for stop and verification. Do not extend or restart the window.
- **Power scope:** only the retained host and the existing discovery/SNO guest, if needed for the API. No added/test guest, larger host, new volume, storage growth, instance replacement or timer changes. Reverify exact retained instance/attachments and guest configuration; do not guess identities. When approved and otherwise safe, gracefully stop the active guest and observe the cloud instance `stopped` separately. If graceful stop cannot be proven, report the unresolved state and preserve the original timer; no force or escalation of scope.
- **Cluster scope:** read only. Bind the existing private `oc` and kubeconfig to the exact TLS server, cluster ID and completed platform payload. Read Red Hat catalog and package candidates, observe the corresponding subscriptions/installed CSVs and declared digests, and count node advertisements. No operator install or upgrade, guest workload, storage probe creation, VF configuration, repair, restart intervention, topology changes, or credential/access changes.
- **Evidence:** raw bounded GET responses, discovery summary, observed guest and cloud stop receipts, and the existing timer check go into an owner-only directory. Verify the manifest and receipt bodies before treating the window as observed. No Jira/Slack posting is included. Record unavailable evidence as unavailable, not as absence, compatibility, or qualification.

## Staged read entrypoint

`lab/shared_operator_release_discovery.py` has no power control. From a trusted execution context **after the discovery window is authorized**, supply an existing 0600 JSON binding (attempt, target TLS endpoint/context, cluster ID, payload digest, local `oc`/kubeconfig paths and file digests) and a fresh owner-only evidence directory. Run the survey with a process limit of at most five minutes:

```sh
python3 lab/shared_operator_release_discovery.py \
  --binding /private/reviewed-discovery-binding.json \
  --evidence-directory /private/discovery-evidence \
  --timeout-seconds 300
```

The context check only inspects a redacted local view, does not emit it, and refuses dynamic credential plugins or a proxy. The survey aborts on a different cluster or release and uses fixed `get` arguments after admission. A catalog candidate is not an installed CSV, a declared image is not an observed operand, and an advertised KVM resource is not proven guest acceleration. No action follows automatically from the report.

## Decision after the window

Use the captured immutable candidate, compatibility and device evidence to decide whether a later separately authorized operator-install/qualification program is viable. If no release-matched accelerated guest or correct Local Storage disk mapping can be established, keep the affected case blocked and identify the missing fixture or scope decision. SR-IOV requires its own usable VF and peer proof. None of OCPEDGE-3252–3257 is closed merely by this discovery.
