"""Watch the fresh topology transition against its immutable 1800-second clock."""
import datetime as dt
import json
import time

from common import HERE, api, host_python, save


def read(name):
    return json.loads((HERE / name).read_text())


confirmation = read("topology-confirmation-result.json")
assert confirmation["confirmation_exit_code"] == 0
marker = read("first-mutation.json")
events = read("case-events-progress.json")
assert confirmation["first_mutation_utc"] == marker["first_mutation_utc"] == events["first_mutation_utc"]
assert confirmation["confirmed_utc"] == events["confirmed_utc"]
confirmed = dt.datetime.fromisoformat(confirmation["confirmed_utc"].replace("Z", "+00:00"))
deadline = confirmed + dt.timedelta(seconds=1800)
assert dt.datetime.fromisoformat(events["convergence_deadline_utc"].replace("Z", "+00:00")) == deadline
assert not confirmation["interventions_during_topology"]

host_check = r'''import datetime as dt,hashlib,json,pathlib
b=pathlib.Path('/home/ec2-user/gitops-full-gobase-20261112');now=dt.datetime.now(dt.timezone.utc)
def load(n):return json.loads((b/n).read_text())
proof=load('http-process.json');proc=pathlib.Path('/proc/'+str(proof['pid']));stat=(proc/'stat').read_text().split();cmd=(proc/'cmdline').read_bytes()
assert stat[2]!='Z' and stat[21]==str(proof['proc_start_ticks']) and hashlib.sha256(cmd).hexdigest()==proof['proc_cmdline_sha256']
args=[x.decode() for x in cmd.split(bytes([0])) if x];assert str(b/'probe-http.py') in args
for flag,value in [('--url',proof['url']),('--duration','7200'),('--interval','1'),('--timeout','5'),('--max-in-flight','6'),('--expected-sha256',proof['expected_sha256'])]:assert args[args.index(flag)+1]==value
assert hashlib.sha256((b/'probe-http.py').read_bytes()).hexdigest()==proof['probe_script_sha256']
rows=[json.loads(x) for x in (b/'http-continuous.jsonl').read_text().splitlines()];h=rows[0];samples=[x for x in rows if x.get('type')=='sample']
assert h['type']=='start' and h['model']==proof['model']=='fixed-cadence-bounded' and h['max_in_flight']==proof['max_in_flight']==6 and h['duration_seconds']==7200
assert h['expected_body_sha256']==proof['expected_sha256']
assert len(samples)>=600 and [x['sequence'] for x in samples]==list(range(len(samples)))
slots=[x['scheduled_slot'] for x in samples]
assert all(type(x) is int and x>=0 for x in slots) and slots==sorted(set(slots))
assert all(x['scheduled_slot']==int(x['start_offset_seconds']//h['interval_seconds']) for x in samples)
assert (now-dt.datetime.fromisoformat(samples[-1]['finished_utc'].replace('Z','+00:00'))).total_seconds()<10
assert all(x['ok'] and x['body_sha256']==proof['expected_sha256'] for x in samples[-5:])
r=load('resource-latest.json');stamp=dt.datetime.fromisoformat(r['observed_utc'].replace('Z','+00:00'))
assert 0<=(now-stamp).total_seconds()<90 and r['host_floor_breached'] is False and r['host_available_mib']>=4096 and r['host_free_gib']>=40
plan=load('plan.json');assert r['pool_identity_verified'] is True and r['pool_free_gib']>=40 and r.get('pool_filesystem_uuid',plan['pool_filesystem_uuid'])==plan['pool_filesystem_uuid']
assert not (b/'resource-floor-breach.json').exists()
print(json.dumps({'observed_utc':now.isoformat(),'http_samples':len(samples),'http_last_slot':samples[-1]['scheduled_slot'],'resource':r}))
'''

last_state = None
attempt = 0
stable_since = None
last_observed = None
pending = ["not yet sampled"]
while dt.datetime.now(dt.timezone.utc) < deadline:
    attempt += 1
    result = api({
        "infra": ["get", "infrastructure", "cluster", "-o", "json"],
        "operators": ["get", "co", "-o", "json"],
        "nodes": ["get", "nodes", "-o", "json"],
        "pools": ["get", "mcp", "-o", "json"],
        "apps": ["get", "applications", "-A", "-o", "json"],
        "argocds": ["get", "argocds", "-A", "-o", "json"],
        "config_operator": ["get", "config.operator.openshift.io", "cluster", "-o", "json"],
    })
    save("topology-watch-%03d.json" % attempt, result)
    pending = []
    if any(c["exit"] != 0 for c in result["captures"].values()):
        pending.extend(k + ":capture failed" for k, c in result["captures"].items() if c["exit"] != 0)
    else:
        d = {k: json.loads(c["stdout"]) for k, c in result["captures"].items()}
        infra = d["infra"]
        for key in ("controlPlaneTopology", "infrastructureTopology"):
            if infra["spec"].get(key) != "HighlyAvailable" or infra["status"].get(key) != "HighlyAvailable":
                pending.append(key + ":not HA")
        for co in d["operators"]["items"]:
            conditions = {x["type"]: x for x in co["status"].get("conditions", [])}
            if any(conditions.get(k, {}).get("status") != v for k, v in (("Available", "True"), ("Progressing", "False"), ("Degraded", "False"))):
                pending.append(co["metadata"]["name"] + ":unsettled")
        cco = {x["type"]: x for x in d["config_operator"]["status"].get("conditions", [])}
        if any(cco.get(k, {}).get("reason") != "TopologyTransitionComplete" or cco.get(k, {}).get("status") != v for k, v in (("TopologyTransitionControllerUpgradeable", "True"), ("TopologyTransitionControllerProgressing", "False"))):
            pending.append("CCO:completion/soak pending")
        nodes = d["nodes"]["items"]
        if len(nodes) != 3:
            pending.append("node count differs")
        for node in nodes:
            conditions = {x["type"]: x["status"] for x in node["status"].get("conditions", [])}
            if any(conditions.get(k) != v for k, v in (("Ready", "True"), ("MemoryPressure", "False"), ("DiskPressure", "False"), ("PIDPressure", "False"))) or node.get("spec", {}).get("unschedulable", False):
                pending.append(node["metadata"]["name"] + ":not Ready/schedulable")
        masters = [x for x in d["pools"]["items"] if x["metadata"]["name"] == "master"]
        if len(masters) != 1:
            pending.append("master MCP missing/duplicate")
        else:
            status = masters[0]["status"]
            if any(status.get(k) != 3 for k in ("machineCount", "readyMachineCount", "updatedMachineCount")) or any(status.get(k, 0) != 0 for k in ("unavailableMachineCount", "degradedMachineCount")):
                pending.append("master MCP unsettled")
        apps = [x for x in d["apps"]["items"] if x["metadata"]["name"] == "operator-lab-http" and x["metadata"]["namespace"] == "operator-lab-gitops"]
        argocds = [x for x in d["argocds"]["items"] if x["metadata"]["name"] == "operator-lab" and x["metadata"]["namespace"] == "operator-lab-gitops"]
        if len(apps) != 1 or apps[0].get("status", {}).get("sync", {}).get("status") != "Synced" or apps[0].get("status", {}).get("sync", {}).get("revision") != "96585cb6460c3f85142197a808fe51c577525e97" or apps[0].get("status", {}).get("health", {}).get("status") != "Healthy":
            pending.append("pinned Application not Synced/Healthy")
        if len(argocds) != 1 or argocds[0].get("spec", {}).get("ha", {}).get("enabled") is not False:
            pending.append("ArgoCD changed from pinned non-HA configuration")
    try:
        host_result = host_python(host_check, 45)
    except Exception as exc:
        pending.append("owned HTTP/resource proof failed: " + str(exc))
    else:
        save("topology-watch-host-%03d.json" % attempt, host_result)
    now = dt.datetime.now(dt.timezone.utc)
    last_observed = now
    if pending:
        stable_since = None
    elif stable_since is None:
        stable_since = now
    state = json.dumps(sorted(pending))
    if state != last_state:
        print(json.dumps({"observed_utc": now.isoformat(), "pending": pending, "stable_since_utc": stable_since.isoformat() if stable_since else None}), flush=True)
        last_state = state
    if now >= deadline:
        pending.append("original 1800-second deadline expired during gate observation")
        break
    if not pending and stable_since is not None and (now - stable_since).total_seconds() >= 30:
        break
    time.sleep(min(20, max(0, (deadline - dt.datetime.now(dt.timezone.utc)).total_seconds())))

if pending or stable_since is None or last_observed is None or last_observed >= deadline or (last_observed - stable_since).total_seconds() < 30:
    timeout = {"deadline_utc": deadline.isoformat(), "pending": pending or ["stable completion did not persist for 30 seconds before deadline"], "status": "Failed original 1800-second convergence deadline"}
    save("topology-convergence-timeout.json", timeout)
    raise SystemExit("Original topology convergence deadline expired; preserve diagnostics before recovery")

candidate = {
    "observed_utc": last_observed.isoformat(),
    "candidate_written_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
    "confirmed_utc": confirmation["confirmed_utc"],
    "first_mutation_utc": marker["first_mutation_utc"],
    "elapsed_seconds": (last_observed - confirmed).total_seconds(),
    "original_deadline_utc": deadline.isoformat(),
    "stable_since_utc": stable_since.isoformat(),
    "scope": "Fresh first mutation through native enrollment and topology transition; full case verdict remains pending continuous full-window HTTP evaluation and final gates.",
    "interventions_during_topology": [],
}
save("topology-convergence-candidate.json", candidate)
print("Topology completion candidate observed within the original 1800-second window; full case verdict remains pending.", flush=True)
