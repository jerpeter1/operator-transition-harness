"""Finite, plan-bound lab transport and independently observed safety finalizer.

The runner consumes already reviewed phase programs and trusted transport
configuration. It never provisions credentials, creates approval, or chooses
new infrastructure. Importing this module performs no I/O to lab resources.
"""
from __future__ import annotations

import base64
from dataclasses import asdict, dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import time
from typing import Callable, Mapping

import shared_operator_phases as phases
import shared_operator_reporting as reporting

PHASES = ("preflight", *phases.WORK, "diagnose", "export_evidence", "safe_stop")
MAX_PROGRAM = 256 * 1024
MAX_RECEIPT = 4 * 1024 * 1024
_SHA = re.compile(r"[a-f0-9]{64}\Z")
_INSTANCE = re.compile(r"i-(?:[a-f0-9]{8}|[a-f0-9]{17})\Z")
_REGION = re.compile(r"[a-z]{2}(?:-[a-z0-9]+)+-[0-9]+\Z")
_VOLUME = re.compile(r"vol-(?:[a-f0-9]{8}|[a-f0-9]{17})\Z")
_UUID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}\Z")


def _sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _json_bytes(obj: object) -> bytes:
    return (json.dumps(obj, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n").encode()


def _require(condition: bool, problem: str) -> None:
    if not condition:
        raise ValueError(problem)


def _unique(items: list[tuple[str, object]]) -> dict:
    out: dict = {}
    for key, value in items:
        _require(key not in out, "duplicate receipt field")
        out[key] = value
    return out


def _json(raw: bytes) -> dict:
    _require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_RECEIPT, "receipt size is not allowed")
    value = json.loads(raw, object_pairs_hook=_unique)
    _require(isinstance(value, dict), "receipt must be an object")
    return value


def _matches(pattern: re.Pattern, text: object) -> bool:
    return isinstance(text, str) and bool(pattern.fullmatch(text))


def _seconds(deadline: float, clock: Callable[[], float]) -> float:
    wait = deadline - clock()
    if not math.isfinite(wait) or wait <= 0:
        raise TimeoutError("lab operation budget exhausted")
    return wait


@dataclass(frozen=True)
class LabBinding:
    instance_id: str
    region: str
    instance_type: str
    guest_uuids: tuple[str, ...]
    retained_volumes: tuple[str, ...]
    timer_sha256: str

    def validate(self) -> None:
        _require(_matches(_INSTANCE, self.instance_id) and _matches(_REGION, self.region)
                 and isinstance(self.instance_type, str) and bool(re.fullmatch(r"[a-z0-9]+\.[a-z0-9]+", self.instance_type))
                 and _matches(_SHA, self.timer_sha256), "invalid retained host or timer binding")
        for values, regex in ((self.guest_uuids, _UUID), (self.retained_volumes, _VOLUME)):
            _require(isinstance(values, tuple) and bool(values) and all(_matches(regex, s) for s in values)
                     and len(values) == len(set(values)), "missing or duplicate guest/volume identities")


class SealedTransport:
    """Dispatch only exact reviewed phase bytes through the pinned SSH port."""

    def __init__(self, plan: phases.Plan, lab: LabBinding, programs: Mapping[str, bytes],
                 ssh: Callable[..., subprocess.CompletedProcess], *, clock=time.monotonic):
        plan.validate()
        lab.validate()
        _require(plan.mode == "live" and plan.target == lab.instance_id, "transport requires matching live target")
        self.programs = dict(programs)
        _require(plan.inputs_sha256 == inputs_digest(lab, self.programs), "phase programs or lab binding changed")
        self.plan, self.lab, self.ssh, self.clock = plan, lab, ssh, clock

    def run(self, phase: str, ctx: phases.Context) -> bytes:
        _require(ctx.plan.digest == self.plan.digest and phase in PHASES, "out-of-plan phase or identity")
        remain = min(_seconds(ctx.deadline, self.clock), ctx.timeout_seconds)
        # The remote foreground phase has its own deadline, shorter than SSH's
        # client bound. Sealed programs must not spawn detached/daemon work
        # except explicitly bounded, independently supervised probes.
        remote_seconds = math.floor(remain) - 3
        if remote_seconds < 1:
            raise TimeoutError("no safe remote phase time remains")
        script = self.programs[phase].decode("utf-8")
        # Only server-built identity values enter this shell; phase code is
        # byte-bound to the signed plan, not supplied at request/dispatch time.
        prefix = (
            f"export OCPEDGE_ATTEMPT='{ctx.plan.attempt_id}' OCPEDGE_TARGET='{ctx.plan.target}' "
            f"OCPEDGE_PLAN_SHA256='{ctx.plan.digest}' OCPEDGE_DISPOSITION='{ctx.plan.disposition}' "
            f"OCPEDGE_REMOTE_SECONDS='{remote_seconds}'\n"
            f"exec /usr/bin/timeout -k 1s {remote_seconds}s /bin/bash -s <<'OCPEDGE_SEALED_PHASE'\n"
        )
        result = self.ssh(prefix + script + "\nOCPEDGE_SEALED_PHASE\n", timeout=remain)
        _seconds(ctx.deadline, self.clock)
        _require(result.returncode == 0, "sealed lab phase did not exit successfully")
        raw = result.stdout.encode("utf-8") if isinstance(result.stdout, str) else result.stdout
        response = _json(raw)
        _require((response.get("attempt_id"), response.get("target"), response.get("plan_sha256"), response.get("phase"))
                 == (ctx.plan.attempt_id, ctx.plan.target, ctx.plan.digest, phase), "phase response scope mismatch")
        return raw


def inputs_digest(lab: LabBinding, programs: Mapping[str, bytes]) -> str:
    """Digest the exact phase program set and retained infrastructure scope."""
    lab.validate()
    _require(set(programs) == set(PHASES), "phase program set must be exact")
    for raw in programs.values():
        _require(isinstance(raw, bytes) and 0 < len(raw) <= MAX_PROGRAM and b"\x00" not in raw
                 and b"OCPEDGE_SEALED_PHASE" not in raw, "invalid sealed phase program")
        raw.decode("utf-8", errors="strict")
    return _sha(_json_bytes({"schema": "ocpedge-phase-inputs-v1", "lab": asdict(lab),
                            "programs": {name: _sha(raw) for name, raw in programs.items()}}))


class BoundEC2:
    """Fixed-argv EC2 client. Injections are trusted executor wiring, not plan fields."""

    def __init__(self, lab: LabBinding, aws: Path, *, run=subprocess.run, clock=time.monotonic):
        lab.validate()
        _require(aws.is_absolute(), "trusted AWS CLI must be absolute")
        self.lab, self.aws, self.run, self.clock = lab, aws, run, clock

    def call(self, operation: str, deadline: float) -> bytes:
        _require(operation in {"describe-instances", "stop-instances"}, "AWS operation not allowed")
        command = [str(self.aws), "ec2", operation, "--instance-ids", self.lab.instance_id,
                   "--region", self.lab.region, "--output", "json", "--no-cli-pager"]
        remaining = _seconds(deadline, self.clock)
        result = self.run(command, capture_output=True, timeout=min(remaining, 15), check=False)
        _seconds(deadline, self.clock)
        _require(result.returncode == 0, "EC2 API call failed")
        _json(result.stdout)
        return result.stdout

    def instance_state(self, raw: bytes) -> str:
        reservations = _json(raw)["Reservations"]
        instances = [item for reservation in reservations for item in reservation["Instances"]]
        _require(len(instances) == 1, "expected exactly one EC2 instance observation")
        instance = instances[0]
        volumes = [item["Ebs"]["VolumeId"] for item in instance["BlockDeviceMappings"] if "Ebs" in item]
        _require(instance["InstanceId"] == self.lab.instance_id and instance["InstanceType"] == self.lab.instance_type
                 and sorted(volumes) == sorted(self.lab.retained_volumes), "retained instance shape or attached volumes changed")
        return instance["State"]["Name"]


def _verify_guests(raw: bytes, plan: phases.Plan, lab: LabBinding, park_body: bytes | None) -> None:
    obj = _json(raw)
    _require((obj.get("attempt_id"), obj.get("target"), obj.get("plan_sha256"), obj.get("phase"), obj.get("disposition"))
             == (plan.attempt_id, plan.target, plan.digest, "safe_stop", plan.disposition), "wrong host safety receipt scope")
    domains = obj["domains"]
    _require(isinstance(domains, dict) and set(domains) == set(lab.guest_uuids), "complete exact guest inventory required")
    _require(all(item.get("state") == "shut off" and item.get("autostart") is False
                 and item.get("method") in {"graceful", "already-off"} for item in domains.values()),
             "guest shutdown is incomplete, forced or unverifiable")
    first, last = obj["timer_before"], obj["timer_after"]
    for timer in (first, last):
        _require(timer.get("active") is True and timer.get("unit_sha256") == lab.timer_sha256
                 and timer.get("target_service") == "lab-autostop.service" and _matches(_UUID, timer.get("boot_id"))
                 and type(timer.get("next_mono_us")) is int and type(timer.get("observed_mono_us")) is int
                 and 0 < timer["observed_mono_us"] < timer["next_mono_us"], "native auto-stop timer is unverified")
    _require(first["boot_id"] == last["boot_id"] and first["next_mono_us"] == last["next_mono_us"]
             and first["observed_mono_us"] < last["observed_mono_us"], "native auto-stop timer or host epoch changed")
    if plan.disposition == "park":
        _require(isinstance(park_body, bytes) and obj.get("park_sha256") == _sha(park_body), "park checkpoint body is missing or changed")
        park = _json(park_body)
        _require((park.get("attempt_id"), park.get("plan_sha256"), park.get("host_boot_id"))
                 == (plan.attempt_id, plan.digest, last["boot_id"]), "park checkpoint belongs to another attempt or host epoch")
    else:
        _require(park_body is None, "plain stop does not consume a park checkpoint")


def complete_stop(
    ctx: phases.Context, cloud: BoundEC2, host_receipt: bytes, export: Callable[[str, bytes], None],
    *, park_body: bytes | None = None, sleep=time.sleep,
) -> phases.SafetyReceipt:
    """Graceful cloud stop only after exact guest/timer proof; independently observe it."""
    _require(ctx.plan.mode == "live" and ctx.plan.target == cloud.lab.instance_id, "cloud stop outside live plan")
    _verify_guests(host_receipt, ctx.plan, cloud.lab, park_body)
    export_failed = False

    def retain(name: str, raw: bytes) -> None:
        nonlocal export_failed
        try:
            export(name, raw)
        except Exception:
            # Do not keep billable compute running solely because evidence
            # storage failed. A closure with a missing body never receives Pass.
            export_failed = True

    retain("host-guest-stop.json", host_receipt)
    if park_body is not None:
        retain("park-checkpoint.json", park_body)
    overall = ctx.deadline
    before = cloud.call("describe-instances", overall)
    _require(cloud.instance_state(before) == "running", "host changed state before planned stop")
    retain("cloud-before-stop.json", before)
    requested = cloud.call("stop-instances", overall)
    changes = _json(requested)["StoppingInstances"]
    _require(len(changes) == 1 and changes[0]["InstanceId"] == cloud.lab.instance_id
             and changes[0]["CurrentState"]["Name"] in ("stopping", "stopped"), "EC2 stop response scope or state mismatch")
    retain("cloud-stop-request.json", requested)
    while True:
        observed = cloud.call("describe-instances", overall)
        value = cloud.instance_state(observed)
        if value == "stopped":
            break
        _require(value in {"running", "stopping"}, "unexpected instance state; no stopped proof")
        sleep(min(2, _seconds(overall, cloud.clock)))
    retain("cloud-stopped.json", observed)
    fields = {"attempt_id": ctx.plan.attempt_id, "target": ctx.plan.target, "disposition": ctx.plan.disposition}
    final = _json_bytes({"schema": "ocpedge-live-safety-v1", **fields, "plan_sha256": ctx.plan.digest,
                         "guest_stop_sha256": _sha(host_receipt), "stopped_observation_sha256": _sha(observed),
                         "cloud_stop_request_sha256": _sha(requested), "cloud_before_sha256": _sha(before),
                         "park_sha256": _sha(park_body) if park_body is not None else None})
    retain("safety-receipt.json", final)
    _seconds(overall, cloud.clock)
    _require(not export_failed, "host stopped but required safety evidence export failed")
    return phases.SafetyReceipt(**fields, receipt_sha256=_sha(final))


def backend_source_digest() -> str:
    """Pin the dispatch/approval and established SSH implementations together."""
    root = Path(__file__).resolve().parent
    names = ("shared_operator_lab_transport.py", "shared_operator_approval.py", "shared_operator_phases.py",
             "serial_ssh_transport.py", "operator_probe_capture.py", "operator_lifecycle_evidence.py",
             "shared_operator_live_cases.py", "shared_operator_reporting.py", "lvms_data_probe.py",
             "virtualization_readonly_adapter.py", "storage_readonly_adapter.py")
    return _sha(_json_bytes({name: _sha((root / name).read_bytes()) for name in names}))


class PrivateArtifacts:
    """Exclusive, owner-only evidence writes with fsync and byte readback."""

    def __init__(self, directory: Path):
        _require(directory.is_absolute(), "trusted artifact directory must be absolute")
        self.directory = directory

    def __call__(self, name: str, raw: bytes) -> None:
        _require(bool(re.fullmatch(r"[a-z0-9][a-z0-9.-]{0,127}", name)) and isinstance(raw, bytes)
                 and 0 < len(raw) <= MAX_RECEIPT, "invalid evidence name or bytes")
        dir_fd = os.open(self.directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            info = os.fstat(dir_fd)
            _require(info.st_uid == os.getuid() and stat.S_IMODE(info.st_mode) == 0o700,
                     "artifact directory must be owner-only")
            fd = os.open(name, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dir_fd)
            with os.fdopen(fd, "w+b") as file:
                file.write(raw)
                file.flush()
                os.fsync(file.fileno())
                file.seek(0)
                _require(file.read(len(raw) + 1) == raw, "artifact readback mismatch")
            os.fsync(dir_fd)
        finally:
            os.close(dir_fd)


class ApprovedLabBackend:
    """Join sealed pinned-SSH phases and independent cloud safety observation.

    Trusted wiring supplies the application receipt validator and private evidence
    store. Nothing here starts a stopped host or waives per-case acceptance.
    """

    mode = "live"

    def __init__(self, transport: SealedTransport, cloud: BoundEC2,
                 observe_phase: Callable[[str, bytes, phases.Context], str] | None,
                 export: Callable[[str, bytes], None], *, sleep=time.sleep):
        _require(transport.lab == cloud.lab, "host and cloud ports are not bound to the same lab")
        self.transport, self.cloud, self.observe_phase, self.export = transport, cloud, observe_phase, export
        self.sleep = sleep
        self.source_sha256 = backend_source_digest()
        self.admitted_host = False
        self.preflight_timer: dict | None = None
        self.exported: dict[str, str] = {}
        self.export_error = False

    def _retain(self, filename: str, raw: bytes) -> None:
        _require(filename not in self.exported, "evidence name reused")
        self.export(filename, raw)
        self.exported[filename] = _sha(raw)

    def _save_observation(self, filename: str, raw: bytes) -> bool:
        try:
            self._retain(filename, raw)
            return True
        except Exception:
            self.export_error = True
            return False

    def _preflight(self, ctx: phases.Context) -> str:
        cloud = self.cloud.call("describe-instances", ctx.deadline)
        if self.cloud.instance_state(cloud) != "running":
            return "Blocked"
        raw = self.transport.run("preflight", ctx)
        state = _json(raw)
        timer = state.get("timer", {})
        remaining = timer.get("remaining_seconds")
        if (state.get("instance_id") != self.cloud.lab.instance_id or timer.get("active") is not True
                or timer.get("unit_sha256") != self.cloud.lab.timer_sha256
                or timer.get("target_service") != "lab-autostop.service"
                or not _matches(_UUID, timer.get("boot_id"))
                or type(timer.get("next_mono_us")) is not int
                or type(timer.get("observed_mono_us")) is not int
                or not 0 < timer["observed_mono_us"] < timer["next_mono_us"]
                or type(remaining) not in (int, float) or not math.isfinite(remaining)
                or remaining < ctx.plan.window_seconds
                or (timer["next_mono_us"] - timer["observed_mono_us"]) / 1_000_000 < ctx.plan.window_seconds):
            return "Blocked"
        if not self._save_observation("cloud-preflight.json", cloud) or not self._save_observation("host-preflight.json", raw):
            return "Blocked"
        self.preflight_timer = timer
        self.admitted_host = True
        return "Passed"

    def execute(self, phase: str, ctx: phases.Context) -> str | phases.Evidence | phases.SafetyReceipt:
        if phase == "setup":
            verdict = self._preflight(ctx)
            if verdict != "Passed":
                return verdict
        if not self.admitted_host:
            return "Not run"
        if phase == "cleanup":
            # Transport refuses remote cleanup after shutdown. Record the
            # retained-resource preservation, not deletion or operator teardown.
            self._retain("local-finalization.json", _json_bytes({
                "scope": "No remote cleanup; retained resources left intact",
                "plan_sha256": ctx.plan.digest,
                "safety_receipt_sha256": self.exported["safety-receipt.json"],
            }))
            return "Passed"
        if phase == "safe_stop":
            # Reserve part of this phase for independent cloud stop and its
            # verification; the host guest shutdown must not spend that time.
            host_budget = min(_seconds(ctx.deadline, self.transport.clock), ctx.timeout_seconds) / 2
            host_ctx = phases.Context(ctx.plan, self.transport.clock() + host_budget, host_budget)
            raw = self.transport.run(phase, host_ctx)
            proof = _json(raw)
            before = proof["timer_before"]
            baseline = self.preflight_timer
            _require(baseline is not None and before["boot_id"] == baseline["boot_id"]
                     and before["next_mono_us"] == baseline["next_mono_us"]
                     and before["observed_mono_us"] > baseline["observed_mono_us"],
                     "safe-stop host epoch or timer differs from admission")
            park = None
            if ctx.plan.disposition == "park":
                park = base64.b64decode(proof["park_body_b64"], validate=True)
            return complete_stop(ctx, self.cloud, raw, self._retain, park_body=park, sleep=self.sleep)
        raw = self.transport.run(phase, ctx)
        if not self._save_observation(f"phase-{phase}.json", raw):
            return "Failed"
        if self.observe_phase is None:
            return "Blocked"
        verdict = self.observe_phase(phase, raw, ctx)
        if phase == "export_evidence" and verdict == "Passed" and not self.export_error:
            sealed = _json_bytes({"schema": "ocpedge-live-prestop-v1", "plan_sha256": ctx.plan.digest,
                                  "artifacts": self.exported})
            self._retain("prestop-manifest.json", sealed)
            return phases.Evidence(_sha(sealed))
        return "Failed" if phase == "export_evidence" and verdict == "Passed" else verdict

    def finalize(self, run: dict) -> dict:
        """Seal per-case reports after lifecycle safety/cleanup outcomes exist."""
        if self.observe_phase is None:
            raise ValueError("trusted case observer must be installed before finalization")
        try:
            result = self.observe_phase.finalize(run)
        except Exception as exc:
            run["reporting_outcome"] = "Failed"
            run["reporting_error"] = type(exc).__name__
            if run.get("overall") != "Failed":
                run["overall"] = "Failed"
            return run
        run["reporting_outcome"] = "Passed"
        run["case_result_sha256"] = reporting.result_sha256(result)
        return run

    def run(self, approval: phases.ConsumeApproval) -> dict:
        """The one live entrypoint in this backend; checks approval before any I/O."""
        if self.observe_phase is None:
            raise ValueError("trusted case observer must be installed before dispatch")
        run = phases.execute(self.transport.plan, self, consume_approval=approval, clock=self.transport.clock)
        return self.finalize(run)
