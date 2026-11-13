# Minimal GitOps HTTP fixture

This fixture is for SNO workload observations before any node addition. It does
not implement GITOPS-01/02/03 or establish a topology-transition verdict.

`app/app.yaml` contains only a ConfigMap, one Deployment, a Service, and an edge-TLS
Route. The HTTP body is exactly `operator-transition-harness gitops fixture v1`
followed by a newline; its SHA-256 is
`caca1e3d4ec63e9e388b25784ad9af21e7ce341bbb0054b86f8b7cb3daf1d34c`.
The amd64 UBI 9 HTTP Server image was resolved on November 5, 2026 to
`sha256:d82852c28f42e29fe472f5fdfc11c9c3348e80c3493b2db543882b59691671dd`.
Its image labels identify source revision
`f80cf9fab53ea61065b07f3e43781f8bc2116876`. This metadata does not prove startup
under the cluster's restricted SCC; that requires the live checks below.

## Setup gates

1. Verify the existing host/guest identity, actual KVM, auto-stop timer, routing,
   resource headroom, and fresh pinned-release SNO prerequisite checks. Allow at
   most 60 minutes and one evidence-backed repair. Record repairs separately.
   Do not invoke the transition playbook as a qualification command.
2. Read the live `openshift-gitops-operator` PackageManifest in `redhat-operators`.
   Record its default channel/current CSV, catalog digest, Kubernetes minimum,
   declared OpenShift compatibility and matching available source references.
   Stop if compatibility with the actual installed release cannot be established.
3. Install with manual InstallPlan approval, inspecting the resolved plan before
   approval. On a fresh installation set `DISABLE_DEFAULT_ARGOCD_INSTANCE=true`
   in Subscription `spec.config.env` before approving it. Never use that flag to
   remove an existing instance. Reuse a suitable existing non-HA instance instead
   of applying the dedicated-instance configuration over unrelated resources.
4. For a fresh fixture, server-dry-run then apply `bootstrap.yaml` after the
   operator CRDs exist. The dedicated instance has HA disabled, no public UI
   Route, and explicit component resource settings. The workload namespace's
   managed-by label enables the operator's namespace access; the AppProject
   separately permits only this repository, destination, and four resource kinds.

## Private source access and exact revision

Create one read-only deploy key scoped to this private repository. Store its
private half in private local storage and an ArgoCD repository Secret in
`operator-lab-gitops`. Use label
`argocd.argoproj.io/secret-type: repository`, repository URL
`git@github.com:jerpeter1/operator-transition-harness.git`, and Secret keys
`type: git`, `url`, and `sshPrivateKey`. Do not commit the Secret, private key, or
generated credential manifest. Verify GitHub's SSH host keys against its official
HTTPS metadata; do not disable SSH host verification. Retain the deploy key only
while the fixture needs it and remove it during explicit fixture teardown.

Push the fixture commit to the private PR branch without merging. Replace
`__GIT_REVISION__` in `application.yaml.template` with that full commit SHA in a
private temporary file, then server-dry-run and apply that file. Do not point the
Application at a moving branch. Only `app/` is reconciled; bootstrap resources,
credentials, operators, and cluster configuration remain outside its source path.
Automated synchronization/self-heal is enabled; automatic pruning is disabled.

## Live acceptance and evidence

Allow 30 minutes total for operator/ArgoCD installation and fixture readiness.
Require the Application's observed revision to equal the exact commit and its
Sync/Health to be Synced/Healthy; verify the ready Deployment, running image ID,
restricted SCC annotation, non-root assigned UID, and applied security settings.
Record installed CSV/operand digests, resource requests, conditions and pod
placement. Do not loosen SCC admission or enable HA to obtain a result.

Use the Route's HTTPS URL from the hypervisor, outside the cluster. Validate TLS
using the cluster's public ingress CA; do not disable certificate verification.
Run `lab/probe-http.py` for 600 seconds with interval 1, timeout 5, and the expected
body hash above. Keep its JSONL private and evaluate the raw samples as well as
the summary: a completed probe alone is not a passing observation. Failed
requests, unexpected bodies, missing samples and incomplete windows prevent
acceptance. This is a sampled observation, not a recovery-time SLA or proof of
continuous availability between samples.

Capture fresh platform evidence after installation and retain all diagnostics
before recovery. Keep all 15 transition cases Not run. Publish only reviewed,
sanitized results through the private draft PR linked from OCPEDGE-3187; never
upload source ZIPs or raw captures to Jira. Update the milestone checkpoint and
stop idle compute while preserving the four-hour auto-stop backstop.
