# Fresh GitOps transition run source

This is a run-specific source bundle for the fresh Agent SNO and control-plane transition experiment. It is not a generic one-command CI workflow. The Python sources listed in `SOURCE-HASHES.txt` are byte-for-byte copies of the private run sources; the entries let reviewers verify their contents without copying private runtime evidence. `remote.py` is the transport-only replacement: it intentionally does not copy the original run's transport module or its host address.

The bundle contains source only. It excludes receipts, logs, install configuration, pull or registry credentials, kubeconfigs, SSH private keys, and host telemetry. Do not place generated evidence in this directory.

## Private runtime setup

Run these scripts from a separate owner-only directory under the workspace private lab area, with the copied source files and this `remote.py` available on `sys.path`. Set the required `GITOPS_PROJECT_ROOT` and `GITOPS_RUN_DIR` environment variables. The latter must name that private runtime directory; the adapter rejects a non-private directory or one outside the private lab area.

The runtime directory must contain a private `ssh-binding.json` with exactly these fields: `host`, `user`, `host_key_alias`, `identity_file`, and `known_hosts_file`. The identity and known-hosts paths must be absolute owner-only regular files. No example values are included. The adapter uses the specified host-key alias and known-hosts file with strict checking, ignores user SSH configuration, disables password authentication, and writes command-hash plus bounded output-tail records under owner-only `transport-logs`.

The run also depends on its private install inputs and receipts, the existing cloud credential profile when a host-lifecycle action is intentionally used, and the cluster credentials created by the install. Keep those inputs in their private runtime locations; this source bundle does not create or copy them.

## Execution boundary and evidence

The scripts retain the original run logic, gates, and evidence callbacks. The only transport adaptation is `remote.py`, which supplies `run`, `ROOT`, and `HERE` from the required environment and pinned SSH binding. Run from the private runtime copy so scripts that use their own directory for receipts continue to write only to private storage. Review the source and current run receipts before each action; this bundle is not an authorization to start infrastructure, install, boot nodes, or park the host.

The native CSR and enrollment-policy decision is currently **blocked pending the required approval decision**. This source includes no approval code or policy waiver. Do not report native enrollment as completed until the required native CSR path is approved, exercised, and independently evidenced.
