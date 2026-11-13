#!/usr/bin/env python3
"""Continue the existing guarded installer into setup, then park before baseline."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from prepare_proxy_ca_precheck import generated_runtime, _read_json, _aware, ProxyPrecheckError

INTENT = "serial-setup-finish-intent.json"
SCRIPTS = ("bind-sno-key.py", "await-sno-platform.py", "continue-gitops-setup.py", "park-prebaseline-setup.py")


def install_deadline(launch, parking):
    """Keep the launch-relative cutoff and the 30-minute park reserve absolute."""
    started = _aware(launch.get("started_utc"), "installer launch time")
    park = _aware(parking, "parking_start_utc")
    return min(started + dt.timedelta(seconds=6300), park - dt.timedelta(seconds=1800))


def validate_install_observation(value, launch, now):
    if not isinstance(value, dict):
        raise ProxyPrecheckError("Installer observation is not an object")
    observed = _aware(value.get("observed_utc"), "installer observation time")
    age = (now.astimezone(dt.timezone.utc) - observed).total_seconds()
    if age > 150 or age < -5:
        raise ProxyPrecheckError("Installer observation is stale; inspect the existing observer, do not restart it")
    if value.get("host_available_mib", 0) < 4096 or value.get("host_free_gib", 0) < 40:
        raise ProxyPrecheckError("Installer observation is below the host resource floor")
    result = value.get("result")
    if result is not None:
        if not isinstance(result, dict) or result.get("exit") != 0:
            raise ProxyPrecheckError("Original installer ended unsuccessfully; preserve and inspect its result")
        return result
    if value.get("same_process") is not True or value.get("process_state") == "Z":
        raise ProxyPrecheckError("Original installer waiter is no longer live and has no result")
    if not launch.get("pid") or not launch.get("proc_start_ticks"):
        raise ProxyPrecheckError("Original installer launch identity is incomplete")
    return None


def _valid_identity(path):
    if not path.exists():
        return False
    receipt = _read_json(path, "SNO SSH identity receipt")
    binding = receipt.get("public_key_binding")
    guest = receipt.get("guest_identity")
    fields = {}
    if isinstance(guest, str):
        for line in guest.splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                fields[key] = value
    if (receipt.get("strict_ssh_exit") != 0 or receipt.get("private_key_exported") is not False
            or receipt.get("ssh_policy_weakened") is not False or not isinstance(binding, dict)
            or not binding.get("boot_id") or not isinstance(binding.get("keys"), list)
            or not binding["keys"] or binding.get("hostname") != "master-0"
            or not isinstance(binding.get("domain_uuid"), str)
            or fields.get("hostname") != "master-0"
            or fields.get("uuid", "").lower() != binding["domain_uuid"].lower()
            or fields.get("boot_id") != binding.get("boot_id")):
        raise ProxyPrecheckError("Existing SNO identity receipt is invalid; inspect rather than rebinding")
    return True


def _write_private_exclusive(path, content):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(content if isinstance(content, bytes) else content.encode("utf-8"))
        stream.flush(); os.fsync(stream.fileno())


def _save_phase_output(state_dir, name, stdout, stderr):
    for stream_name, value in (("stdout", stdout), ("stderr", stderr)):
        if value is None:
            value = b"" if isinstance(stdout, bytes) or isinstance(stderr, bytes) else ""
        _write_private_exclusive(state_dir / ("setup-" + name + "." + stream_name + ".log"), value)


def _verify_remote_install(common, run, launch, result):
    root = "/home/ec2-user/" + run
    script = ("import json,pathlib,subprocess\n"
              f"b=pathlib.Path({root!r});launch=json.loads((b/'install-wait-launch.json').read_text());"
              f"result=json.loads((b/'install-wait-result.json').read_text());"
              f"assert launch=={launch!r} and result=={result!r},'remote installer receipts differ';"
              "assert subprocess.check_output(['systemctl','is-active','lab-autostop.timer'],text=True).strip()=='active';"
              "assert subprocess.check_output(['sudo','virsh','domstate','gobase_master_0'],text=True).strip().lower()=='running';"
              "print(json.dumps({'launch':launch,'result':result,'timer_active':True,'sno_running':True}))")
    checked = common.host_python(script, timeout=45)
    if (checked.get("launch") != launch or checked.get("result") != result
            or checked.get("timer_active") is not True or checked.get("sno_running") is not True):
        raise ProxyPrecheckError("Remote installer/host revalidation did not pass")


def finish_setup(project_root, state_dir, *, clock=None, sleep=None, read_json=None,
                 runner=None, printer=print):
    clock = clock or (lambda: dt.datetime.now(dt.timezone.utc))
    sleep = sleep or time.sleep
    read_json = read_json or _read_json
    runner = runner or subprocess.run
    project_root = Path(project_root).resolve(strict=True)
    with generated_runtime(project_root, state_dir) as (protocol, common):
        state_dir = Path(common.HERE).resolve(strict=True)
        if protocol.get("duration_seconds") != 10800:
            raise ProxyPrecheckError("Setup continuation requires the declared 10,800-second run")
        if any((state_dir / name).exists() for name in ("first-mutation.json", "http-process.json", "http-start-receipt.json")):
            raise ProxyPrecheckError("Setup continuation must finish before baseline or first mutation")
        intent_path = state_dir / INTENT
        if intent_path.exists() or intent_path.is_symlink():
            raise ProxyPrecheckError("Setup continuation intent already exists; inspect before retrying")
        launch = read_json(state_dir / "install-wait-launch.json", "Installer launch")
        boot = read_json(state_dir / "boot-sno.json", "Fresh SNO boot receipt")
        if (boot.get("new_sno_running") is not True or boot.get("domain_uuid_bound") is not True
                or boot.get("native_autostop_active") is not True):
            raise ProxyPrecheckError("Fresh SNO boot identity or native auto-stop receipt is incomplete")
        parking = read_json(state_dir / "window.json", "Run window").get("parking_start_utc")
        deadline = install_deadline(launch, parking)
        now = clock().astimezone(dt.timezone.utc)
        if now >= deadline:
            raise TimeoutError("Original installer observation cutoff reached; installer was not restarted")
        intent = {"run": protocol["run"], "pid": launch["pid"], "proc_start_ticks": launch["proc_start_ticks"],
                  "started_utc": now.isoformat(), "installer_deadline_utc": deadline.isoformat(),
                  "scope": "Continue existing install and setup only; no baseline or added-node mutation."}
        fd = os.open(intent_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(intent, f, sort_keys=True); f.flush(); os.fsync(f.fileno())
        result = None
        while result is None:
            now = clock().astimezone(dt.timezone.utc)
            if now >= deadline:
                raise TimeoutError("Installer observation cutoff reached; existing installation remains untouched")
            observation = read_json(state_dir / "latest-install.json", "Latest installer observation")
            result = validate_install_observation(observation, launch, now)
            if result is None:
                sleep(min(15, (deadline - now).total_seconds()))
        _verify_remote_install(common, protocol["run"], launch, result)
        fd = os.open(state_dir / "install-wait-result.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(result, f, sort_keys=True); f.flush(); os.fsync(f.fileno())
        precheck = read_json(state_dir / "proxy-ca-precheck-intent.json", "Proxy CA precheck intent")
        ca_deadline = _aware(precheck.get("deadline_utc"), "proxy CA precheck deadline")
        binding_path = state_dir / "proxy-ca-binding.json"
        while not binding_path.exists():
            now = clock().astimezone(dt.timezone.utc)
            if now >= ca_deadline:
                raise TimeoutError("Existing proxy binding did not finish by its original deadline")
            sleep(min(15, (ca_deadline - now).total_seconds()))
        binding = read_json(binding_path, "Proxy CA binding receipt")
        if binding.get("config_bytes_preserved") is not True or binding.get("permissions_preserved") is not True:
            raise ProxyPrecheckError("Proxy binding did not preserve configuration bytes and permissions")
        reserve_end = _aware(parking, "parking_start_utc") - dt.timedelta(seconds=1800)
        phases = []
        for name in SCRIPTS:
            if name == "bind-sno-key.py" and _valid_identity(state_dir / "sno-ssh-identity.json"):
                phases.append((name, "skipped-valid-receipt")); continue
            remaining = (reserve_end - clock().astimezone(dt.timezone.utc)).total_seconds()
            if remaining <= 0:
                raise TimeoutError("Setup reached the required 30-minute automatic-parking reserve")
            timeout = min({"bind-sno-key.py": 180, "await-sno-platform.py": 1700,
                           "continue-gitops-setup.py": 5400, "park-prebaseline-setup.py": 900}[name], remaining)
            if timeout <= 0:
                raise TimeoutError("No setup time remains before the automatic-parking reserve")
            printer("Running " + name)
            try:
                completed = runner([sys.executable, str(state_dir / name)], capture_output=True,
                                   text=True, timeout=timeout)
            except subprocess.TimeoutExpired as exc:
                _save_phase_output(state_dir, name,
                                   exc.stdout if exc.stdout is not None else exc.output,
                                   exc.stderr)
                raise TimeoutError("Setup step timed out; its partial private output was retained: " + name) from exc
            _save_phase_output(state_dir, name, completed.stdout, completed.stderr)
            phases.append((name, "passed" if completed.returncode == 0 else "failed"))
            printer(name + ": " + phases[-1][1])
            if completed.returncode:
                raise ProxyPrecheckError("Setup step failed; retain its private output and inspect before retrying: " + name)
        return phases


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-root", type=Path, required=True)
    parser.add_argument("--state-dir", type=Path, required=True)
    args = parser.parse_args(argv)
    finish_setup(args.project_root, args.state_dir)


if __name__ == "__main__":
    main()
