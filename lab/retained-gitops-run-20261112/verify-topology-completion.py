"""Verify a fresh topology candidate while leaving the full case verdict pending."""
import base64
import datetime as dt
import glob
import importlib.util
import json
from pathlib import Path

from common import HERE, ROOT, host_python, save


def read(name):
    return json.loads((HERE / name).read_text())


now = dt.datetime.now(dt.timezone.utc)
marker = read("first-mutation.json")
events = read("case-events-progress.json")
confirmation = read("topology-confirmation-result.json")
candidate = read("topology-convergence-candidate.json")
assert marker["run"] == "gitops-full-20261112" and marker["prior_observation_interrupted"] is False
assert events["run"] == marker["run"] and events["first_mutation_utc"] == marker["first_mutation_utc"]
assert confirmation["confirmation_exit_code"] == 0
assert confirmation["first_mutation_utc"] == marker["first_mutation_utc"]
assert confirmation["normal_certificate_rotation_unchanged"] is True
assert confirmation["confirmed_utc"] == events["confirmed_utc"] == candidate["confirmed_utc"]
assert candidate["first_mutation_utc"] == marker["first_mutation_utc"] and candidate["interventions_during_topology"] == []
confirmed = dt.datetime.fromisoformat(confirmation["confirmed_utc"].replace("Z", "+00:00"))
converged = dt.datetime.fromisoformat(candidate["observed_utc"].replace("Z", "+00:00"))
elapsed = (converged - confirmed).total_seconds()
assert 0 <= elapsed <= 1800 and candidate["original_deadline_utc"] == events["convergence_deadline_utc"]
verification_elapsed = (now - confirmed).total_seconds()
assert 0 <= verification_elapsed <= 1800, "final topology evidence verification exceeded the original 1800-second deadline"
assert (converged - dt.datetime.fromisoformat(candidate["stable_since_utc"].replace("Z", "+00:00"))).total_seconds() >= 0
assert (converged - dt.datetime.fromisoformat(candidate["stable_since_utc"].replace("Z", "+00:00"))).total_seconds() >= 30

qualification = read("latest-platform-qualification.json")
assert qualification["snapshot_prerequisites_pass"] is True and qualification["expected_nodes"] == 3 and qualification["failures"] == []
stamp = dt.datetime.fromisoformat(qualification["observed_utc"].replace("Z", "+00:00"))
assert stamp.tzinfo and 0 <= (now - stamp).total_seconds() < 600
post = Path(qualification["snapshot"])
pre_topology = Path(read("pre-topology-capture.json")["snapshot"])
pre_add = Path(marker["gates"]["qualification"]["snapshot"])
evaluator_path = ROOT / "repos/transition-readiness/lab/check-gitops-01-convergence.py"
spec = importlib.util.spec_from_file_location("gitops_01_convergence", evaluator_path)
evaluator = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(evaluator)
cco_completion = evaluator.check_pinned_cco_completion(post, now)


def resource(snapshot, name):
    return json.loads((snapshot / (name + ".json")).read_text())


def selected(data, name, namespace):
    matches = [x for x in data["items"] if x["metadata"]["name"] == name and x["metadata"].get("namespace") == namespace]
    assert len(matches) == 1, f"expected one {namespace}/{name}"
    return matches[0]


# The fresh SNO snapshot is the original baseline. Both later snapshots must retain
# its cluster ID/version and the pinned non-HA fixture's object identity and spec.
cluster_versions = [resource(path, "clusterversion") for path in (pre_add, pre_topology, post)]
cluster_ids = {x["spec"]["clusterID"] for x in cluster_versions}
assert len(cluster_ids) == 1 and all(x["status"]["history"] == cluster_versions[0]["status"]["history"] for x in cluster_versions)
for kind, name, namespace in (
    ("argocds", "operator-lab", "operator-lab-gitops"),
    ("applications", "operator-lab-http", "operator-lab-gitops"),
    ("deployments", "operator-lab-http", "operator-lab-app"),
):
    objects = [selected(resource(path, kind), name, namespace) for path in (pre_add, pre_topology, post)]
    assert len({x["metadata"]["uid"] for x in objects}) == 1, f"{kind} UID changed"
    assert all(x["spec"] == objects[0]["spec"] for x in objects), f"{kind} spec changed"
    if kind == "argocds":
        assert objects[-1]["spec"]["ha"]["enabled"] is False
    if kind == "applications":
        assert objects[-1]["spec"].get("syncPolicy") == objects[0]["spec"].get("syncPolicy")

etcd = read("latest-etcd-health.json")
assert etcd["status"] == "Passed" and etcd["members"] == etcd["voters"] == etcd["healthy_endpoints"] == 3 and etcd["learners"] == 0
etcd_at = dt.datetime.fromisoformat(etcd["observed_utc"].replace("Z", "+00:00"))
assert converged <= etcd_at <= now and (now - etcd_at).total_seconds() < 600
fixture = read("resumed-fixture-qualification.json")
assert fixture["status"] == "Passed" and fixture["ha_enabled"] is False
assert fixture["revision"] == "96585cb6460c3f85142197a808fe51c577525e97"
fixture_at = dt.datetime.fromisoformat(fixture["observed_utc"].replace("Z", "+00:00"))
assert fixture_at.tzinfo and 0 <= (now - fixture_at).total_seconds() < 600
assert fixture["application_sync"] == "Synced" and fixture["application_health"] == "Healthy"
assert fixture["immutable_image_verified"] is True and fixture["positive_arbitrary_uid"] is True
receipt_pairs = {(x["node"], x["signer"]) for x in confirmation["native_approval_receipts"]}
expected_receipts = {(n, signer) for n in ("master-1", "master-2") for signer in ("client", "serving")}
assert receipt_pairs == expected_receipts and len(confirmation["native_approval_receipts"]) == len(expected_receipts)
assert confirmation["native_enrollment_operator_approvals"] == len(confirmation["native_approval_receipts"])
host_receipts = sorted(glob.glob(str(HERE / "topology-watch-host-*.json")))
assert host_receipts, "no owned host HTTP/resource proof from the convergence watch"
host_observation = json.loads(Path(host_receipts[-1]).read_text())
resource = host_observation["resource"]
resource_at = dt.datetime.fromisoformat(resource["observed_utc"].replace("Z", "+00:00"))
assert 0 <= (now - resource_at).total_seconds() < 90
assert resource["host_floor_breached"] is False and resource["host_available_mib"] >= 4096 and resource["host_free_gib"] >= 40
plan = read("prepared-inputs.json")["plan"]
assert resource["pool_identity_verified"] is True and resource["pool_free_gib"] >= 40
assert resource.get("pool_filesystem_uuid", plan["pool_filesystem_uuid"]) == plan["pool_filesystem_uuid"]
assert host_observation["http_samples"] >= 600
http_proof = read("http-start-receipt.json")
assert http_proof["exit"] == 0

# Timestamp completion of all offline verification, preserving the original clock.
now = dt.datetime.now(dt.timezone.utc)
verification_elapsed = (now - confirmed).total_seconds()
assert 0 <= verification_elapsed <= 1800, 'Final verification exceeded original deadline'
result = {
    "status": "Observed within original convergence deadline",
    "topology_candidate": "verified; full case verdict pending terminal gates",
    "verified_utc": now.isoformat(),
    "first_mutation_utc": marker["first_mutation_utc"],
    "confirmed_utc": confirmation["confirmed_utc"],
    "converged_utc": candidate["observed_utc"],
    "elapsed_seconds": elapsed,
    "candidate_elapsed_seconds": elapsed,
    "final_verification_elapsed_seconds": verification_elapsed,
    "within_original_1800_second_limit": elapsed <= 1800 and verification_elapsed <= 1800,
    "cluster_id": next(iter(cluster_ids)),
    "cco_completion": cco_completion,
    "snapshot": str(post),
    "native_enrollment_operator_approvals": len(confirmation["native_approval_receipts"]),
    "normal_certificate_rotation_unchanged": confirmation["normal_certificate_rotation_unchanged"],
    "gitops_configuration": "Pinned non-HA fixture; original SNO, pre-topology, and post-topology UIDs/specs preserved",
    "full_GITOPS_01_status": "Pending continuous full-window HTTP evaluation and all final gates",
    "availability": "Not graded; the owned full-window HTTP record and missed slots require terminal evaluation",
    "interventions_during_topology": [],
}
save("topology-completion-verified.json", result)

# Update only convergence fields anchored to the immutable marker. Never write a
# full-case verdict here; that verdict belongs to the terminal full-window review.
events["topology_candidate_observed_utc"] = candidate["observed_utc"]
events["converged_utc"] = now.isoformat()
events["topology_verification"] = "candidate verified; full GITOPS-01 pending terminal HTTP and final gates"
save("case-events-progress.json", events)
payload = base64.b64encode(json.dumps(events).encode()).decode()
host_script = "import base64,json,os,pathlib; p=pathlib.Path('/home/ec2-user/gitops-full-gobase-20261112/case-events-progress.json'); old=json.loads(p.read_text()); new=json.loads(base64.b64decode(" + repr(payload) + ")); assert old['run']==new['run'] and old['first_mutation_utc']==new['first_mutation_utc'] and old['confirmed_utc']==new['confirmed_utc']; tmp=p.with_suffix('.verified.tmp'); fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600); f=os.fdopen(fd,'w'); json.dump(new,f,indent=2); f.flush(); os.fsync(f.fileno()); f.close(); os.replace(tmp,p)"
host_python(host_script, 45)
print({k: result[k] for k in ("status", "verified_utc", "candidate_elapsed_seconds", "final_verification_elapsed_seconds", "within_original_1800_second_limit", "full_GITOPS_01_status")})
