#!/usr/bin/env python3
"""Validate the initial declared window and exec its already-guarded deadline.

This wrapper performs local, read-only validation and receipt creation. It does
not start a host, connect to a cloud API, or contact a guest.
"""
import argparse
import datetime as dt
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import stat
import subprocess
import sys
import time


OLD_RUN = "gitops-full-20261112"
PRIVATE_ROOT = Path("lab/private")
REPOSITORY_LAB = Path("repos/transition-readiness/lab")
WINDOW_WAIT_SECONDS = 60
WINDOW_POLL_SECONDS = 1
MAX_WINDOW_AGE_SECONDS = 90
NO_INITIAL_ARTIFACTS = (
    "first-mutation.json", "http-process.json", "boot-sno.json", "compute-final.json",
    "initial-window-guard-launch.json", "setup-window-retired.json",
)


class LaunchError(ValueError):
    """A declared-window precondition or integrity check failed."""


def _protocol_module(project_root):
    path = Path(project_root) / REPOSITORY_LAB / "observation_protocol.py"
    if path.is_symlink() or not path.is_file():
        raise LaunchError("Workspace observation protocol source is missing or unsafe")
    spec = importlib.util.spec_from_file_location("launch_deadline_observation_protocol", path)
    if spec is None or spec.loader is None:
        raise LaunchError("Cannot load observation protocol validator")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _load_json(path, label):
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise LaunchError(label + " must be a regular file")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise LaunchError(label + " is missing or malformed") from exc
    if not isinstance(value, dict):
        raise LaunchError(label + " must contain a JSON object")
    return value


def _safe_file_path(state_dir, name):
    if not isinstance(name, str):
        raise LaunchError("Generated source manifest contains an invalid path")
    relative = PurePosixPath(name)
    if relative.is_absolute() or not relative.parts or any(part in ("", ".", "..") for part in relative.parts):
        raise LaunchError("Generated source manifest contains an unsafe path")
    path = Path(state_dir).joinpath(*relative.parts)
    if path.is_symlink() or not path.is_file():
        raise LaunchError("Generated source file is missing or unsafe: " + name)
    return path


def _validate_generated_sources(state_dir, protocol, manifest, protocol_module):
    if (manifest.get("run") != protocol["run"] or manifest.get("source_only") is not True
            or manifest.get("observation_protocol_sha256") != protocol_module.protocol_sha256(protocol)):
        raise LaunchError("Generated source manifest does not bind the declared run and protocol")
    files = manifest.get("files")
    if not isinstance(files, dict) or "deadline.py" not in files or "park.py" not in files:
        raise LaunchError("Generated source hash map must include deadline.py and park.py")
    for name, expected in files.items():
        if not isinstance(expected, str) or len(expected) != 64 or any(c not in "0123456789abcdef" for c in expected):
            raise LaunchError("Generated source hash is invalid: " + str(name))
        path = _safe_file_path(state_dir, name)
        if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
            raise LaunchError("Generated source hash changed: " + name)
    return files


def _state_context(project_root, state_dir):
    project_root = Path(project_root).resolve(strict=True)
    state_dir = Path(state_dir)
    if state_dir.is_symlink() or not state_dir.is_dir():
        raise LaunchError("Run state directory must be an existing real directory")
    state_dir = state_dir.resolve(strict=True)
    private_root = (project_root / PRIVATE_ROOT).resolve(strict=True)
    metadata = state_dir.stat()
    if (state_dir.parent != private_root or not state_dir.is_relative_to(private_root)
            or metadata.st_uid != os.getuid()
            or stat.S_IMODE(metadata.st_mode) != 0o700):
        raise LaunchError("Run state directory must be owned by this user, mode 0700, and under lab/private")
    protocol_path = state_dir / "run-protocol.json"
    protocol_module = _protocol_module(project_root)
    try:
        protocol = protocol_module.load_protocol(protocol_path)
    except (OSError, ValueError) as exc:
        raise LaunchError("Run protocol failed strict declaration validation") from exc
    if protocol["run"] == OLD_RUN or state_dir.name != protocol["run"]:
        raise LaunchError("Initial wrapper requires a new isolated run directory")
    manifest = _load_json(state_dir / "generated-source-manifest.json", "Generated source manifest")
    files = _validate_generated_sources(state_dir, protocol, manifest, protocol_module)
    for name in NO_INITIAL_ARTIFACTS:
        artifact = state_dir / name
        if artifact.exists() or artifact.is_symlink():
            raise LaunchError("Initial-only launch refused because artifact already exists: " + name)
    return project_root, state_dir, protocol, protocol_module, manifest, files


def validate_initial_window(project_root, state_dir, *, now=None):
    """Purely validate identity, timing, source binding, and initial-only state."""
    now = now or dt.datetime.now(dt.timezone.utc)
    if not isinstance(now, dt.datetime) or now.tzinfo is None or now.utcoffset() is None:
        raise LaunchError("Current time must be timezone-aware")
    now = now.astimezone(dt.timezone.utc)
    project_root, state_dir, protocol, protocol_module, manifest, files = _state_context(
        project_root, state_dir)
    window_path = state_dir / "window.json"
    if window_path.is_symlink() or not window_path.is_file():
        raise LaunchError("Initial start-host window is missing or unsafe")
    window_raw = window_path.read_bytes()
    try:
        window = json.loads(window_raw)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise LaunchError("Initial start-host window is malformed") from exc
    if not isinstance(window, dict):
        raise LaunchError("Initial start-host window must be an object")
    intent = _load_json(state_dir / "start-intent.json", "Initial start intent")
    host = _load_json(state_dir / "host-binding.json", "Host binding")
    volume = _load_json(state_dir / "volume-binding.json", "Volume binding")
    instance_id = window.get("instance_id")
    if (not isinstance(instance_id, str) or not instance_id
            or intent.get("instance_id") != instance_id
            or host.get("instance_id") != instance_id
            or ("instance_id" in volume and volume.get("instance_id") != instance_id)):
        raise LaunchError("Window, start intent, host, and volume instance identities differ")
    started = protocol_module._aware_datetime(window.get("started_utc"), "window started_utc")
    intent_started = protocol_module._aware_datetime(intent.get("started_utc"), "start intent started_utc")
    if started != intent_started:
        raise LaunchError("Initial window start differs from its start intent")
    age = (now - started).total_seconds()
    if age < 0 or age >= MAX_WINDOW_AGE_SECONDS:
        raise LaunchError("Initial start-host window is future-dated or older than 90 seconds")
    if protocol_module._aware_datetime(window.get("parking_start_utc"), "parking_start_utc") != started + dt.timedelta(minutes=210):
        raise LaunchError("Initial window parking time must be exactly 210 minutes after start")
    if protocol_module._aware_datetime(window.get("deadline_utc"), "deadline_utc") != started + dt.timedelta(minutes=225):
        raise LaunchError("Initial window deadline must be exactly 225 minutes after start")
    return {
        "project_root": project_root,
        "state_dir": state_dir,
        "protocol": protocol,
        "manifest": manifest,
        "files": files,
        "window": window,
        "window_raw_sha256": hashlib.sha256(window_raw).hexdigest(),
        "protocol_sha256": protocol_module.protocol_sha256(protocol),
        "started_utc": started.isoformat(),
    }


def wait_for_initial_window(state_dir, *, clock=None, sleep=None):
    """Wait read-only for start-host to publish its first window.json."""
    clock = clock or time.monotonic
    sleep = sleep or time.sleep
    deadline = clock() + WINDOW_WAIT_SECONDS
    path = Path(state_dir) / "window.json"
    while True:
        if path.exists() or path.is_symlink():
            if path.is_symlink() or not path.is_file():
                raise LaunchError("Initial start-host window must be a regular file")
            return
        remaining = deadline - clock()
        if remaining <= 0:
            raise TimeoutError("Initial start-host window did not appear within 60 seconds")
        sleep(min(WINDOW_POLL_SECONDS, remaining))


def process_start_string(pid=None):
    """Return a local OS process-start identifier for this PID."""
    pid = os.getpid() if pid is None else pid
    proc_stat = Path("/proc") / str(pid) / "stat"
    if proc_stat.is_file():
        raw = proc_stat.read_text()
        close_paren = raw.rfind(")")
        fields = raw[close_paren + 2:].split() if close_paren >= 0 else []
        if len(fields) > 19 and fields[19].isdigit():
            return "proc-start-ticks:" + fields[19]
        raise LaunchError("Cannot read this process start tick from /proc")
    try:
        result = subprocess.run(["ps", "-o", "lstart=", "-p", str(pid)],
                                capture_output=True, text=True, check=True, timeout=5)
    except (OSError, subprocess.SubprocessError) as exc:
        raise LaunchError("Cannot obtain this process start identifier") from exc
    value = result.stdout.strip()
    if not value:
        raise LaunchError("This process start identifier is empty")
    return "ps-lstart:" + value


def _write_launch_receipt(state_dir, evidence, *, pid, proc_start, now, source_sha256):
    path = Path(state_dir) / "initial-window-guard-launch.json"
    if path.exists() or path.is_symlink():
        raise LaunchError("Initial window guard receipt already exists; inspect before retrying")
    record = {
        "run": evidence["protocol"]["run"],
        "pid": pid,
        "proc_start_string": proc_start,
        "window_raw_sha256": evidence["window_raw_sha256"],
        "protocol_sha256": evidence["protocol_sha256"],
        "source_sha256": source_sha256,
        "started_utc": now.astimezone(dt.timezone.utc).isoformat(),
        "window_started_utc": evidence["started_utc"],
        "deadline_utc": evidence["window"]["deadline_utc"],
        "execution": "execv guarded deadline.py; no host or guest operations in wrapper",
    }
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError as exc:
        raise LaunchError("Initial window guard receipt already exists; inspect before retrying") from exc
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(record, stream, sort_keys=True)
        stream.flush()
        os.fsync(stream.fileno())
    return path


def launch_declared_deadline(project_root, state_dir, *, wait_fn=wait_for_initial_window,
                             exec_fn=os.execv, clock=None, pid_fn=os.getpid,
                             proc_start_fn=process_start_string):
    """Validate the current start-host window, write receipt, and replace self."""
    clock = clock or (lambda: dt.datetime.now(dt.timezone.utc))
    project_root, state_dir, *_ = _state_context(project_root, state_dir)
    wait_fn(state_dir)
    evidence = validate_initial_window(project_root, state_dir, now=clock())
    deadline = state_dir / "deadline.py"
    source_sha256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    pid = pid_fn()
    _write_launch_receipt(state_dir, evidence, pid=pid,
                          proc_start=proc_start_fn(pid), now=clock(),
                          source_sha256=source_sha256)
    os.environ["GITOPS_PROJECT_ROOT"] = str(project_root)
    os.environ["GITOPS_RUN_DIR"] = str(state_dir)
    exec_fn(sys.executable, [sys.executable, str(deadline)])
    return {"run": evidence["protocol"]["run"], "receipt": str(state_dir / "initial-window-guard-launch.json"),
            "deadline": str(deadline), "exec_requested": True}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--state-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    print(json.dumps(launch_declared_deadline(args.project_root, args.state_dir), sort_keys=True))


if __name__ == "__main__":
    main()
