"""Strict SSH transport for the private fresh-run source bundle."""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import time
import uuid
from pathlib import Path


def _required_dir(var: str) -> Path:
    raw = os.environ.get(var)
    if not raw:
        raise RuntimeError(f"Required environment variable is missing: {var}")
    path = Path(raw)
    if not path.is_absolute() or path.is_symlink() or not path.is_dir():
        raise RuntimeError(f"{var} must name an existing absolute directory")
    return path.resolve(strict=True)


ROOT = _required_dir("GITOPS_PROJECT_ROOT")
HERE = _required_dir("GITOPS_RUN_DIR")
if not (ROOT / "repos" / "transition-readiness").is_dir():
    raise RuntimeError("GITOPS_PROJECT_ROOT is not the workspace root")
if not HERE.is_relative_to(ROOT / "lab" / "private"):
    raise RuntimeError("GITOPS_RUN_DIR must remain under the workspace private lab directory")
here_stat = HERE.stat()
if here_stat.st_uid != os.getuid() or stat.S_IMODE(here_stat.st_mode) & 0o077:
    raise RuntimeError("GITOPS_RUN_DIR must be owned by the current user and owner-only")


def _private_file(path: Path, label: str, *, nonempty: bool = True) -> Path:
    if path.is_symlink() or not path.is_file():
        raise RuntimeError(f"Required private {label} is missing or not a regular file")
    info = path.stat()
    if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise RuntimeError(f"Required private {label} must be owner-only")
    if nonempty and info.st_size == 0:
        raise RuntimeError(f"Required private {label} is empty")
    return path.resolve(strict=True)


def ssh_config_path(path: Path) -> str:
    """Quote one path as an OpenSSH configuration value."""
    value = os.fspath(path)
    if not isinstance(value, str):
        raise TypeError("SSH configuration path must be text")
    if not value or any(char in value for char in ("\r", "\n", "\0")):
        raise ValueError("SSH configuration path must be nonempty and contain no CR, LF, or NUL")
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


binding_path = _private_file(HERE / "ssh-binding.json", "SSH binding")
binding = json.loads(binding_path.read_text())
required = {"host", "user", "host_key_alias", "identity_file", "known_hosts_file"}
if not isinstance(binding, dict) or set(binding) != required:
    raise RuntimeError("ssh-binding.json must contain exactly the required SSH binding fields")
if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}", str(binding["host"])):
    raise RuntimeError("SSH host must be a DNS name or IPv4 literal")
if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_-]{0,63}", str(binding["user"])):
    raise RuntimeError("SSH user has an invalid format")
if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,252}", str(binding["host_key_alias"])):
    raise RuntimeError("SSH host-key alias has an invalid format")
identity = _private_file(Path(binding["identity_file"]), "SSH identity")
known_hosts = _private_file(Path(binding["known_hosts_file"]), "pinned known-hosts file")
if not Path(binding["identity_file"]).is_absolute() or not Path(binding["known_hosts_file"]).is_absolute():
    raise RuntimeError("SSH identity and known-hosts paths must be absolute")
ssh = shutil.which("ssh")
if not ssh:
    raise RuntimeError("OpenSSH client was not found")

LOG_DIR = HERE / "transport-logs"
if LOG_DIR.is_symlink():
    raise RuntimeError("Private transport log directory is invalid")
LOG_DIR.mkdir(mode=0o700, exist_ok=True)
log_stat = LOG_DIR.stat()
if not LOG_DIR.is_dir() or log_stat.st_uid != os.getuid():
    raise RuntimeError("Private transport log directory is invalid")
os.chmod(LOG_DIR, 0o700)


def _write_log(record: dict) -> None:
    name = dt.datetime.now(dt.timezone.utc).strftime("ssh-%Y%m%dT%H%M%S-") + uuid.uuid4().hex + ".json"
    path = LOG_DIR / name
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    fd = os.open(path, flags, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(record, stream, indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())


def _normalise_output(value: str | bytes | None) -> str:
    """Normalize captured output without retaining it in transport logs."""
    if value is None:
        return ""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return value


def _output_digest(value: str) -> str:
    """Hash output for evidence without persisting its contents."""
    return hashlib.sha256(value.encode()).hexdigest()


def run(command: str, timeout: int = 150) -> subprocess.CompletedProcess:
    """Run a remote shell command with pinned identity and host-key checking."""
    if not isinstance(command, str) or not command or timeout <= 0:
        raise ValueError("A nonempty command and positive timeout are required")
    argv = [
        ssh, "-F", "/dev/null", "-T", "-i", str(identity),
        "-o", "IdentitiesOnly=yes",
        "-o", "BatchMode=yes",
        "-o", "PasswordAuthentication=no",
        "-o", "KbdInteractiveAuthentication=no",
        "-o", "StrictHostKeyChecking=yes",
        "-o", "GlobalKnownHostsFile=/dev/null",
        "-o", "UserKnownHostsFile=" + ssh_config_path(known_hosts),
        "-o", "HostKeyAlias=" + binding["host_key_alias"],
        "-o", "CheckHostIP=no",
        "-o", "UpdateHostKeys=no",
        "-o", "CanonicalizeHostname=no",
        "-o", "ConnectTimeout=10",
        binding["user"] + "@" + binding["host"], "bash", "-s",
    ]
    started = dt.datetime.now(dt.timezone.utc)
    tick = time.monotonic()
    command_hash = hashlib.sha256(command.encode()).hexdigest()
    try:
        result = subprocess.run(argv, input=command, text=True, capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        stdout = _normalise_output(exc.stdout)
        stderr = _normalise_output(exc.stderr)
        _write_log({
            "started_utc": started.isoformat(), "finished_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
            "elapsed_seconds": time.monotonic() - tick, "host_key_alias": binding["host_key_alias"],
            "command_sha256": command_hash, "status": "timeout", "timeout_seconds": timeout,
            "stdout_bytes": len(stdout.encode()), "stderr_bytes": len(stderr.encode()),
            "stdout_sha256": _output_digest(stdout), "stderr_sha256": _output_digest(stderr),
        })
        raise
    _write_log({
        "started_utc": started.isoformat(), "finished_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "elapsed_seconds": time.monotonic() - tick, "host_key_alias": binding["host_key_alias"],
        "command_sha256": command_hash, "returncode": result.returncode,
        "stdout_bytes": len(result.stdout.encode()), "stderr_bytes": len(result.stderr.encode()),
        "stdout_sha256": _output_digest(result.stdout), "stderr_sha256": _output_digest(result.stderr),
    })
    return result
