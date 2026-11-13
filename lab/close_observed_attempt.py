#!/usr/bin/env python3
"""Close a completed original attempt, then run the preserved graceful park."""
import argparse
import ast
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import stat

from observation_protocol import load_protocol, protocol_sha256

OLD_RUN = "gitops-full-20261112"
EXPECTED_START = dt.datetime.fromisoformat("2026-11-12T17:46:00.102004+00:00")
EXPECTED_DURATION = 7200
EXPECTED_END = EXPECTED_START + dt.timedelta(seconds=EXPECTED_DURATION)
COMPLETION_DEADLINE = EXPECTED_END + dt.timedelta(minutes=5)
POLL_SECONDS = 5
PUBLIC_RUNTIME = Path("repos/transition-readiness/lab/retained-gitops-run-20261112")
REPOSITORY_LAB = Path("repos/transition-readiness/lab")
COLLECTOR = Path("repos/transition-readiness/lab/collect_retained_inventory.py")
COLLECTOR_SHA256 = "d0b84cd38538bfbc56a12a9b71643651a93cd1e701c8217d64d46d3c924cf5ee"


class CloseError(ValueError):
    """A close precondition or evidence check failed."""


def _aware(value, label):
    if not isinstance(value, str):
        raise CloseError(label + " must be an aware ISO-8601 timestamp")
    try:
        stamp = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise CloseError(label + " is not a valid ISO-8601 timestamp") from exc
    if stamp.tzinfo is None or stamp.utcoffset() is None:
        raise CloseError(label + " must include a timezone")
    return stamp.astimezone(dt.timezone.utc)


def validate_natural_completion(directory):
    """Validate the raw original observation, terminal receipt, and outcome."""
    directory = Path(directory)
    try:
        completion = json.loads((directory / "http-natural-completion.json").read_text())
        raw = (directory / "http-continuous.jsonl").read_bytes()
        outcome = json.loads((directory / "attempt-outcome.json").read_text())
        rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CloseError("Natural HTTP completion evidence is missing or malformed") from exc
    if len(rows) < 2:
        raise CloseError("Raw HTTP observation must contain a header and terminal summary")
    header, summary = rows[0], rows[-1]
    digest = hashlib.sha256(raw).hexdigest()
    if completion.get("sha256") != digest:
        raise CloseError("Natural completion receipt does not hash the preserved raw observation")
    if completion.get("summary") != summary:
        raise CloseError("Natural completion receipt summary differs from the raw terminal row")
    if (header.get("type"), header.get("model")) != ("start", "fixed-cadence-bounded"):
        raise CloseError("Raw HTTP header is not the original fixed-cadence observation")
    if _aware(header.get("started_utc"), "HTTP start") != EXPECTED_START:
        raise CloseError("Raw HTTP header does not match the original start time")
    for key, expected in (("duration_seconds", EXPECTED_DURATION),
                          ("interval_seconds", 1), ("timeout_seconds", 5)):
        value = header.get(key)
        if type(value) not in (int, float) or value != expected:
            raise CloseError("Raw HTTP header " + key + " differs from the original protocol")
    if type(header.get("max_in_flight")) is not int or header["max_in_flight"] != 6:
        raise CloseError("Raw HTTP header max_in_flight differs from the original protocol")
    if (summary.get("type") != "summary" or summary.get("model") != "fixed-cadence-bounded"
            or summary.get("observation_complete") is not True
            or summary.get("interrupted") is not False
            or summary.get("considered_slots") != EXPECTED_DURATION):
        raise CloseError("Raw terminal summary does not prove the full natural observation")
    finished = _aware(summary.get("finished_utc"), "HTTP summary finish")
    if finished < EXPECTED_END or finished > COMPLETION_DEADLINE:
        raise CloseError("HTTP summary finish is outside the original natural completion window")
    observed = _aware(completion.get("observed_utc"), "completion receipt observation")
    if observed < EXPECTED_END or observed > COMPLETION_DEADLINE:
        raise CloseError("Natural completion receipt is outside the original five-minute bound")
    if (outcome.get("run") != OLD_RUN or outcome.get("status") != "Incomplete"
            or outcome.get("stage") != "Before topology confirmation"
            or outcome.get("third_node_boot_attempted") is not False
            or outcome.get("topology_confirmation_invoked") is not False
            or outcome.get("no_case_clock_reset") is not True):
        raise CloseError("Attempt outcome does not preserve the observed incomplete pre-confirmation state")
    return {"sha256": digest, "started_utc": EXPECTED_START.isoformat(),
            "finished_utc": finished.isoformat(), "observed_utc": observed.isoformat(),
            "summary": summary, "outcome": outcome}


def wait_for_natural_completion(directory, *, clock=None, sleep=None):
    """Wait read-only for the original natural-end receipt, with a fixed bound."""
    clock = clock or (lambda: dt.datetime.now(dt.timezone.utc))
    sleep = sleep or time.sleep
    while True:
        path = Path(directory) / "http-natural-completion.json"
        if path.exists() or path.is_symlink():
            if path.is_symlink() or not path.is_file():
                raise CloseError("Natural completion receipt must be a regular file")
            return validate_natural_completion(directory)
        now = clock().astimezone(dt.timezone.utc)
        if now >= COMPLETION_DEADLINE:
            raise TimeoutError("Original natural-completion receipt was not present by the five-minute bound")
        sleep(min(POLL_SECONDS, max(0, (COMPLETION_DEADLINE - now).total_seconds())))


def _sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def verify_preserved_park(project_root, previous_run_dir):
    """Require both preserved park copies to match the public manifest hash."""
    project_root = Path(project_root)
    previous_run_dir = Path(previous_run_dir)
    runtime = project_root / PUBLIC_RUNTIME
    manifest = json.loads((runtime / "source-manifest.json").read_text())
    matches = [item for item in manifest.get("files", []) if item.get("file") == "park.py"]
    if len(matches) != 1:
        raise CloseError("Public source manifest must contain exactly one park.py hash")
    expected = matches[0].get("sha256")
    if not isinstance(expected, str) or len(expected) != 64:
        raise CloseError("Public source manifest park.py hash is invalid")
    for path in (runtime / "park.py", previous_run_dir / "park.py"):
        if path.is_symlink() or not path.is_file() or _sha256(path) != expected:
            raise CloseError("Preserved park.py differs from the source-manifest hash")
    return (runtime / "park.py").read_text()


def verify_inventory_collector(project_root):
    """Check the production collector hash and its expected CLI without running it."""
    path = Path(project_root) / COLLECTOR
    if path.is_symlink() or not path.is_file() or _sha256(path) != COLLECTOR_SHA256:
        raise CloseError("Read-only inventory collector is missing or differs from the reviewed source")
    try:
        tree = ast.parse(path.read_text(), filename=str(path))
    except (OSError, UnicodeError, SyntaxError) as exc:
        raise CloseError("Read-only inventory collector cannot be parsed") from exc
    options = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if node.func.attr != "add_argument":
            continue
        options.update(arg.value for arg in node.args
                       if isinstance(arg, ast.Constant) and isinstance(arg.value, str)
                       and arg.value.startswith("--"))
    required = {"--previous-run-dir", "--output-dir", "--project-root"}
    if not required.issubset(options):
        raise CloseError("Read-only inventory collector CLI does not match the close utility")
    return path


def preflight_close(project_root, previous_run_dir, next_run_dir):
    """Purely validate paths, source hashes, collector CLI, and rendered park."""
    project_root, previous_run_dir, next_run_dir, protocol = validate_run_directories(
        project_root, previous_run_dir, next_run_dir)
    source = verify_preserved_park(project_root, previous_run_dir)
    collector = verify_inventory_collector(project_root)
    collector_argv = [sys.executable, str(collector), "--previous-run-dir", str(previous_run_dir),
                      "--output-dir", str(next_run_dir), "--project-root", str(project_root)]
    rendered = render_park_source(source, collector_argv)
    return project_root, previous_run_dir, next_run_dir, protocol, source, rendered


def validate_run_directories(project_root, previous_run_dir, next_run_dir):
    project_root = Path(project_root).resolve(strict=True)
    previous_run_dir = Path(previous_run_dir)
    expected_previous = project_root / "lab" / "private" / OLD_RUN
    previous_run_dir = _private_directory(previous_run_dir, project_root, "Previous run directory")
    if previous_run_dir.resolve(strict=True) != expected_previous.resolve(strict=False):
        raise CloseError("Previous run directory must be the exact preserved private run")
    next_run_dir = Path(next_run_dir)
    next_run_dir = _private_directory(next_run_dir, project_root / "lab" / "private", "Next prepared run directory")
    protocol_path = next_run_dir / "run-protocol.json"
    if protocol_path.is_symlink() or not protocol_path.is_file():
        raise CloseError("Next prepared run must contain a regular run-protocol.json")
    try:
        protocol = load_protocol(protocol_path)
    except (OSError, ValueError) as exc:
        raise CloseError("Next run protocol failed declaration validation") from exc
    run = protocol.get("run")
    if (not isinstance(run, str) or not re.fullmatch(r"gitops-full-[0-9]{8}(?:-[a-z0-9]+)?", run)
            or run == OLD_RUN or type(protocol.get("duration_seconds")) is not int
            or protocol.get("duration_seconds") != 10800
            or protocol.get("remote_root") != "/home/ec2-user/" + run
            or protocol.get("storage_root") != "/var/lib/libvirt/images/" + run):
        raise CloseError("Next source must declare an isolated new 10,800-second run")
    manifest_path = next_run_dir / "generated-source-manifest.json"
    if manifest_path.is_symlink() or not manifest_path.is_file():
        raise CloseError("Next source manifest must be a regular file")
    try:
        manifest = json.loads(manifest_path.read_text())
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise CloseError("Next source folder lacks a valid generated source manifest") from exc
    if (manifest.get("run") != run or manifest.get("source_only") is not True
            or manifest.get("observation_protocol_sha256") != protocol_sha256(protocol)
            or not isinstance(manifest.get("files"), dict)):
        raise CloseError("Next source manifest does not bind a source-only bundle to its protocol")
    if next_run_dir.name != run:
        raise CloseError("Next source directory name must match its declared run")
    return project_root, previous_run_dir.resolve(strict=True), next_run_dir.resolve(strict=True), protocol


def _private_directory(path, root, label):
    path = Path(path)
    root = Path(root)
    if path.is_symlink() or not path.is_dir():
        raise CloseError(label + " must be an existing real directory")
    resolved = path.resolve(strict=True)
    try:
        inside = resolved.is_relative_to(root.resolve(strict=True))
    except OSError as exc:
        raise CloseError(label + " parent directory is missing") from exc
    metadata = resolved.stat()
    if (not inside or metadata.st_uid != os.getuid()
            or stat.S_IMODE(metadata.st_mode) != 0o700):
        raise CloseError(label + " must be owned by this user, mode 0700, and inside its allowed root")
    return resolved


def render_park_source(source, collector_argv):
    """Add the natural-proof guard and inventory hook without changing park logic."""
    if not isinstance(source, str):
        raise TypeError("source must be text")
    if (not isinstance(collector_argv, (list, tuple)) or not collector_argv
            or any(not isinstance(arg, str) for arg in collector_argv)):
        raise ValueError("collector_argv must be a nonempty sequence of strings")
    anchor = "args=['aws'"
    if source.count(anchor) != 1:
        raise CloseError("Preserved park source must contain exactly one AWS stop anchor")
    guard = ("# BEGIN close-observed-attempt natural-completion proof guard\n"
             "from remote import HERE as _close_here\n"
             "from close_observed_attempt import validate_natural_completion as _close_validate\n"
             "_close_validate(_close_here)\n"
             "# END close-observed-attempt natural-completion proof guard\n")
    argv = repr(list(collector_argv))
    hook = (
        "# BEGIN close-observed-attempt retained inventory collection\n"
        "import os\n"
        "try:\n"
        f" _inventory_result=subprocess.run({argv},capture_output=True,text=True,timeout=180)\n"
        " _inventory_receipt={'exit':_inventory_result.returncode,'stdout':_inventory_result.stdout,'stderr':_inventory_result.stderr,'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat()}\n"
        " with (HERE/'retained-inventory-collection.json').open('x') as _inventory_file:\n"
        "  json.dump(_inventory_receipt,_inventory_file);_inventory_file.flush();os.fsync(_inventory_file.fileno())\n"
        " if _inventory_result.returncode:\n"
        "  print('Read-only retained inventory collection failed; graceful AWS stop will proceed.',flush=True)\n"
        "except Exception as _inventory_exc:\n"
        " try:\n"
        "  _inventory_receipt={'exit':None,'stdout':'','stderr':str(_inventory_exc),'error':type(_inventory_exc).__name__,'observed_utc':dt.datetime.now(dt.timezone.utc).isoformat()}\n"
        "  with (HERE/'retained-inventory-collection.json').open('x') as _inventory_file:\n"
        "   json.dump(_inventory_receipt,_inventory_file);_inventory_file.flush();os.fsync(_inventory_file.fileno())\n"
        " except Exception:\n"
        "  pass\n"
        " print('Read-only retained inventory collection failed; graceful AWS stop will proceed: '+type(_inventory_exc).__name__,flush=True)\n"
        "# END close-observed-attempt retained inventory collection\n"
    )
    rendered = guard + source.replace(anchor, hook + anchor, 1)
    try:
        compile(rendered, "<rendered-preserved-park>", "exec")
    except SyntaxError as exc:
        raise CloseError("Rendered preserved park source is invalid") from exc
    return rendered


def execute_park_source(source, previous_run_dir):
    """Evaluate a verified in-memory park program using the preserved remote module."""
    previous_run_dir = Path(previous_run_dir)
    sys.path.insert(0, str(previous_run_dir.parents[1]))
    sys.path.insert(0, str(previous_run_dir))
    namespace = {"__name__": "__main__", "__file__": str(previous_run_dir / "park.py")}
    try:
        exec(compile(source, str(previous_run_dir / "park.py"), "exec"), namespace)
    except SystemExit as exc:
        if exc.code is None or exc.code == 0:
            return
        raise


def _create_intent(previous_run_dir, protocol, observed_utc):
    path = Path(previous_run_dir) / "close-attempt-intent.json"
    if path.exists() or path.is_symlink():
        raise CloseError("Close intent already exists; inspect prior close state before retrying")
    record = {"run": OLD_RUN, "next_run": protocol["run"],
              "created_utc": observed_utc.isoformat(),
              "original_http_end_utc": EXPECTED_END.isoformat(),
              "scope": "Validate original natural completion, collect retained inventory, gracefully park owned compute."}
    try:
        with path.open("x", encoding="utf-8") as stream:
            os.chmod(path, 0o600)
            json.dump(record, stream, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
    except FileExistsError as exc:
        raise CloseError("Close intent already exists; inspect prior close state before retrying") from exc
    return path


def close_observed_attempt(project_root, previous_run_dir, next_run_dir, *,
                           wait_fn=wait_for_natural_completion,
                           execute_fn=execute_park_source,
                           clock=None):
    clock = clock or (lambda: dt.datetime.now(dt.timezone.utc))
    project_root, previous_run_dir, next_run_dir, protocol, _source, rendered = preflight_close(
        project_root, previous_run_dir, next_run_dir)
    _create_intent(previous_run_dir, protocol, clock().astimezone(dt.timezone.utc))
    completion = wait_fn(previous_run_dir)
    verified = validate_natural_completion(previous_run_dir)
    if not isinstance(completion, dict) or completion.get("sha256") != verified["sha256"]:
        raise CloseError("Natural completion changed after validation")
    execute_fn(rendered, previous_run_dir)
    return {"intent": str(previous_run_dir / "close-attempt-intent.json"),
            "completion_sha256": completion["sha256"], "run": OLD_RUN,
            "next_run": protocol["run"]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--previous-run-dir", type=Path, required=True)
    parser.add_argument("--next-run-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    result = close_observed_attempt(args.project_root, args.previous_run_dir, args.next_run_dir)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
