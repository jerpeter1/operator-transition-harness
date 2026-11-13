# Separate exploratory GitOps HA enablement observation

`lab/check-gitops-ha.py` evaluates GITOPS-03 after platform convergence and the
non-HA baseline have been captured. It does not enable HA, mutate resources,
restart controllers, or establish a full GITOPS-01 result.

The only intended ArgoCD spec change is `ha.enabled: false -> true`. Preserve the
same ArgoCD UID and all other settings. Record the pre-change Application and
ArgoCD, exact successful patch response, patch start/end, and subsequent capture
start/end. Keep HTTP observations and resource/headroom checks separate; no
outage SLA or arbitrary convergence deadline is inferred.

The private input object contains these fields:

- `before_argocd`, `patched_argocd`, `after_argocd` and `before_application`,
  `application`: complete non-secret resource objects.
- `patch_started_utc`, `patch_finished_utc`, `capture_started_utc`,
  `capture_finished_utc`, `patch_exit_code`, `interventions`.
- `nodes`: fresh NodeList; `statefulset`: Redis HA StatefulSet;
  `haproxy_deployment`: Redis HA proxy Deployment.
- `redis_pods` and `haproxy_pods`: lists containing exactly the three respective
  Ready pods. Filter fresh all-namespace pod captures by namespace and the exact
  operator-managed component labels.
- `services` and `endpointslices`: fresh lists, with metadata and owner references.

The evaluator requires three Ready schedulable hosts with distinct hostname
labels; three Redis replicas placed one per host under required hostname
anti-affinity; ArgoCD ownership of HA resources; expected selectors; ready
StatefulSet and proxy Deployment generations/replicas; and Ready endpoints bound
to the observed Services and exact pods. Both the baseline and subsequent
Application must be Synced/Healthy at the pinned fixture revision, with a fresh
post-change reconciliation. An assisted recovery or unrelated spec change blocks
this behavior observation.

```sh
python3 lab/check-gitops-ha.py PRIVATE_HA_OBSERVATION.json
python3 -m unittest lab/test_check_gitops_ha.py
```

A successful evaluator result describes the evidence supplied. A live case also
requires verified capture receipts, observed platform stability, measured
headroom, workload image/content/security checks and the separate HTTP record.
It is not a product-support certification, outage SLA, Redis failover test, or
proof of continuity during historical node enrollment.
