"""Turn captured workload bytes and an independent ACK witness into case evidence.

This is an offline consumer. It does not start a writer or attest where a file
was collected. The active run must independently bind the workload, witness
collector, high-water marks and capture phase before invoking this consumer.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile

import lvms_data_probe as probe
import operator_lifecycle_evidence as evidence

MAX_BYTES = 32 * 1024 * 1024
MAX_SEQUENCE = 100_000
IDENTITY = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}\Z")


class WorkloadIntegrityFailure(ValueError):
    """Available workload evidence contradicts the durable witness."""


@dataclass(frozen=True)
class Binding:
    attempt_id: str
    target: str
    case_id: str
    workload_uid: str
    probe_uid: str

    @property
    def run_id(self) -> str:
        if self.case_id not in {"VIRT-01", "LSTR-01", "SRIOV-01"} or not all(
            isinstance(x, str) and IDENTITY.fullmatch(x) for x in asdict(self).values()
        ):
            raise ValueError("invalid workload probe binding")
        # Domain separation prevents a witness from a different attempt/case
        # or a replacement workload being reused under the original identity.
        return "shared-workload-v1-" + hashlib.sha256(probe.canonical(asdict(self))).hexdigest()


def _read(path: Path) -> tuple[bytes, tuple[int, int]]:
    try:
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode) or not 0 < before.st_size <= MAX_BYTES:
                raise evidence.EvidenceUnavailable("capture must be a bounded, nonempty regular file")
            data = stream.read(MAX_BYTES + 1)
            after = os.fstat(stream.fileno())
            if (len(data) != before.st_size or before.st_size != after.st_size
                    or before.st_mtime_ns != after.st_mtime_ns or before.st_ctime_ns != after.st_ctime_ns):
                raise evidence.EvidenceUnavailable("capture changed during read")
            return data, (before.st_dev, before.st_ino)
    except OSError as exc:
        raise evidence.EvidenceUnavailable("capture could not be read") from exc


def _unique(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON field")
        result[key] = value
    return result


def _rows(raw: bytes, *, max_sequence: int) -> list[dict]:
    if not raw.endswith(b"\n"):
        raise evidence.EvidenceUnavailable("capture has incomplete final record")
    try:
        rows = [json.loads(line, object_pairs_hook=_unique) for line in raw.splitlines()]
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise evidence.EvidenceUnavailable("capture contains malformed JSON") from exc
    if (len(rows) > MAX_SEQUENCE or any(not isinstance(row, dict) or type(row.get("sequence")) is not int
            or not 1 <= row["sequence"] <= max_sequence for row in rows)):
        raise evidence.EvidenceUnavailable("capture sequence is outside its authorized bound")
    return rows


def capture(
    data: Path, witness: Path, binding: Binding, *, boundary: int, prefix_end: int,
) -> dict:
    """Verify exact captured bytes and produce the checkpoint/post probe body."""
    if (type(boundary) is not int or type(prefix_end) is not int
            or not 1 <= prefix_end <= boundary <= MAX_SEQUENCE):
        raise ValueError("invalid bound checkpoint prefix or witness high-water")
    run_id = binding.run_id
    data_raw, data_inode = _read(data)
    witness_raw, witness_inode = _read(witness)
    if data_inode == witness_inode:
        raise evidence.EvidenceUnavailable("data and witness captures must be distinct files")
    rows = _rows(data_raw, max_sequence=MAX_SEQUENCE)
    acks = _rows(witness_raw, max_sequence=boundary)
    # Gaps in the independent ACK witness are availability unknown, not loss
    # of acknowledged data. Do not let the writer's file fill missing ACKs.
    if [row["sequence"] for row in acks] != list(range(1, boundary + 1)):
        raise evidence.EvidenceUnavailable("acknowledgement witness does not cover the declared high-water")
    if any(not isinstance(row.get("restart_id"), str) or not IDENTITY.fullmatch(row["restart_id"]) for row in acks):
        raise evidence.EvidenceUnavailable("witness writer identity is missing or invalid")
    with tempfile.TemporaryDirectory(prefix="shared-workload-verify-") as private:
        data_snapshot, ack_snapshot = Path(private) / "data", Path(private) / "witness"
        data_snapshot.write_bytes(data_raw)
        ack_snapshot.write_bytes(witness_raw)
        assessment = probe.verify(data_snapshot, ack_snapshot, run_id=run_id, high_water=boundary)
    if assessment["assessment"] == "Failed":
        raise WorkloadIntegrityFailure("captured workload failed independent witness verification")
    if assessment["assessment"] != "Passed":
        raise evidence.EvidenceUnavailable("captured workload witness incomplete or unverifiable")
    prefix = hashlib.sha256()
    for record in rows[:prefix_end]:
        prefix.update(probe.canonical(record) + b"\n")
    return {
        "schema": "shared-workload-capture-v1", "binding": asdict(binding), "run_id": run_id,
        "data_sha256": hashlib.sha256(data_raw).hexdigest(),
        "witness_sha256": hashlib.sha256(witness_raw).hexdigest(),
        "probe": {"probe_uid": binding.probe_uid, "first_sequence": 1, "last_sequence": boundary,
                  "missing": 0, "prefix_end": prefix_end, "prefix_sha256": prefix.hexdigest()},
    }


def add_phase(
    case: evidence.CaseEvidence, phase: str, metadata: dict, sample_tick: int,
    data: Path, witness: Path, *, boundary: int,
) -> dict:
    """Verify and bind the raw pair before adding a workload case receipt."""
    if phase not in {"checkpoint", "assert_after"} or not isinstance(metadata, dict) or "probe" in metadata:
        raise ValueError("capture phase requires metadata without a caller-supplied probe")
    start = case.body("start_probes")
    setup = case.body("setup")
    if start.get("workload_uid") != setup.get("workload_uid") or start.get("first_sequence") != 1:
        raise evidence.EvidenceUnavailable("probe start is not bound to the setup workload")
    binding = Binding(case.attempt_id, case.target, case.case_id, setup.get("workload_uid"), start.get("probe_uid"))
    prefix_end = boundary if phase == "checkpoint" else case.body("checkpoint")["probe"]["prefix_end"]
    verified = capture(data, witness, binding, boundary=boundary, prefix_end=prefix_end)
    receipt = {"case_id": case.case_id, "attempt_id": case.attempt_id, "target": case.target,
               "phase": phase, "sample_tick": sample_tick,
               "captures": {"data_sha256": verified["data_sha256"], "witness_sha256": verified["witness_sha256"]},
               "body": {**metadata, "probe": verified["probe"]}}
    case.add(phase, receipt)
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("attempt-id", "target", "case-id", "workload-uid", "probe-uid"):
        parser.add_argument(f"--{key}", required=True)
    parser.add_argument("--run-id-only", action="store_true")
    parser.add_argument("--data", type=Path)
    parser.add_argument("--witness", type=Path)
    parser.add_argument("--boundary", type=int)
    parser.add_argument("--prefix-end", type=int)
    args = parser.parse_args()
    binding = Binding(args.attempt_id, args.target, args.case_id, args.workload_uid, args.probe_uid)
    if args.run_id_only:
        print(binding.run_id)
        return 0
    if any(getattr(args, field) is None for field in ("data", "witness", "boundary", "prefix_end")):
        parser.error("data, witness, boundary and prefix-end are required for capture verification")
    try:
        result = capture(args.data, args.witness, binding, boundary=args.boundary, prefix_end=args.prefix_end)
    except evidence.EvidenceUnavailable as exc:
        print(json.dumps({"assessment": "Blocked", "reason": str(exc)}))
        return 2
    except WorkloadIntegrityFailure as exc:
        print(json.dumps({"assessment": "Failed", "reason": str(exc)}))
        return 1
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
