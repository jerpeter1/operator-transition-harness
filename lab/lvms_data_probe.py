#!/usr/bin/env python3
"""Small fsync-before-ack PVC workload and independent JSONL verifier.

The writer's stdout is an acknowledgement stream, not proof that a remote
collector durably captured it. Put stdout capture on independent host storage.
"""
import argparse
import datetime as dt
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import time
import uuid

SCHEMA = "lvms-data-record-v1"
ACK_SCHEMA = "lvms-data-ack-v1"


def utc_now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")


def record_for(run_id, sequence):
    payload = hashlib.sha256(f"{run_id}:{sequence}".encode()).hexdigest()
    body = {"schema": SCHEMA, "run_id": run_id, "sequence": sequence, "payload": payload}
    return dict(body, checksum_sha256=hashlib.sha256(canonical(body)).hexdigest())


def fsync_directory(path):
    fd = os.open(str(Path(path)), os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_all(fd, value):
    view = memoryview(value)
    while view:
        count = os.write(fd, view)
        if count <= 0:
            raise OSError("write returned no progress")
        view = view[count:]


def create_new(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    fsync_directory(path.parent)
    return fd


def emit_error(error, restart_id):
    item = {"event": "io_error", "observed_at": utc_now(), "restart_id": restart_id,
            "error_type": type(error).__name__, "error": str(error)}
    print(json.dumps(item, sort_keys=True), file=sys.stderr, flush=True)


def write_probe(data_path, run_id, duration, interval, ack_path=None):
    restart_id = str(uuid.uuid4())
    data_fd = ack_fd = None
    started = time.monotonic()
    sequence = 0
    try:
        if ack_path and Path(ack_path).absolute() == Path(data_path).absolute():
            raise ValueError("data and acknowledgement paths must differ")
        # Refuse known collisions before creating either side of the pair.
        if os.path.lexists(data_path) or (ack_path and os.path.lexists(ack_path)):
            raise FileExistsError("data or acknowledgement path already exists")
        data_fd = create_new(data_path)
        if ack_path:
            ack_fd = create_new(ack_path)
        while True:
            now = time.monotonic()
            if now - started >= duration:
                break
            sequence += 1
            record = record_for(run_id, sequence)
            record["written_at"] = utc_now()
            line = canonical(record) + b"\n"
            try:
                write_all(data_fd, line)
                os.fsync(data_fd)
                ack = {"schema": ACK_SCHEMA, "run_id": run_id, "sequence": sequence,
                       "checksum_sha256": record["checksum_sha256"],
                       "acknowledged_at": utc_now(), "restart_id": restart_id}
                ack_line = canonical(ack) + b"\n"
                if ack_fd is not None:
                    write_all(ack_fd, ack_line)
                    os.fsync(ack_fd)
                sys.stdout.buffer.write(ack_line)
                sys.stdout.buffer.flush()
            except OSError as exc:
                emit_error(exc, restart_id)
                raise
            remaining = duration - (time.monotonic() - started)
            if remaining <= 0:
                break
            time.sleep(min(interval, remaining))
        return sequence
    except OSError as exc:
        if data_fd is None:
            emit_error(exc, restart_id)
        raise
    finally:
        if data_fd is not None:
            os.close(data_fd)
        if ack_fd is not None:
            os.close(ack_fd)


def read_jsonl(path, kind):
    items, issues, torn_tail = _read_jsonl_prefix(path, kind)
    if issues:
        raise ValueError(issues[0])
    if torn_tail:
        raise ValueError(f"{kind} final line is incomplete JSON")
    return items


def _read_jsonl_prefix(path, kind, *, require_final_newline=False):
    """Return complete object rows and distinguish malformed lines from a torn EOF row."""
    items = []
    issues = []
    torn_tail = False
    with open(path, "rb") as stream:
        lines = stream.readlines()
    for index, line in enumerate(lines):
        line_number = index + 1
        terminated = line.endswith(b"\n")
        final_line = index == len(lines) - 1
        if not line:
            continue
        try:
            item = json.loads(line)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            message = f"{kind} line {line_number} is invalid JSON: {exc}"
            if final_line and not terminated:
                torn_tail = True
            else:
                issues.append(message)
            continue
        if not isinstance(item, dict):
            issues.append(f"{kind} line {line_number} is not an object")
            continue
        items.append(item)
        if final_line and not terminated and require_final_newline:
            torn_tail = True
    return items, issues, torn_tail


def aware_timestamp(value):
    if not isinstance(value, str):
        return None
    try:
        result = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return result if result.tzinfo is not None else None


def verify(data_path, ack_path, run_id=None, high_water=None):
    data, data_parse_issues, data_torn_tail = _read_jsonl_prefix(data_path, "data")
    acks, witness_parse_issues, witness_torn_tail = _read_jsonl_prefix(
        ack_path, "witness", require_final_newline=True)
    data_by_seq = {}
    errors = []
    evidence_issues = ["data evidence: " + item for item in data_parse_issues]
    evidence_issues.extend("witness evidence: " + item for item in witness_parse_issues)
    if witness_torn_tail:
        evidence_issues.append("witness acknowledgement stream has an unterminated invalid final line")
    restarts = set()
    inferred_run_id = run_id
    previous_data_seq = 0
    for line_number, item in enumerate(data, 1):
        seq = item.get("sequence")
        if type(seq) is not int or seq < 1:
            errors.append(f"data line {line_number}: invalid sequence")
            continue
        if seq <= previous_data_seq:
            errors.append(f"data sequence order regressed at sequence {seq}")
        previous_data_seq = seq
        if seq in data_by_seq:
            errors.append(f"data line {line_number}: duplicate sequence {seq}")
        data_by_seq[seq] = item
        item_run_id = item.get("run_id")
        if not isinstance(item_run_id, str) or not item_run_id:
            errors.append(f"data sequence {seq}: run_id missing or invalid")
        elif inferred_run_id is None:
            inferred_run_id = item_run_id
        elif item_run_id != inferred_run_id:
            errors.append(f"data sequence {seq}: run_id mismatch (differs from the run)")
        expected = record_for(item.get("run_id"), seq)
        if any(item.get(k) != expected[k] for k in ("schema", "run_id", "sequence", "payload", "checksum_sha256")):
            errors.append(f"data sequence {seq}: content/checksum mismatch")
        written_at = aware_timestamp(item.get("written_at"))
        if written_at is None:
            evidence_issues.append(f"data sequence {seq}: written_at timestamp missing or invalid")
    ack_by_seq = {}
    previous_ack_seq = 0
    ack_timestamps_by_restart = {}
    for line_number, ack in enumerate(acks, 1):
        seq = ack.get("sequence")
        if type(seq) is not int or seq < 1:
            errors.append(f"witness line {line_number}: invalid sequence")
            continue
        if seq <= previous_ack_seq:
            evidence_issues.append(f"witness acknowledgement order is not strictly increasing at sequence {seq}")
        previous_ack_seq = seq
        if seq in ack_by_seq:
            errors.append(f"witness line {line_number}: duplicate acknowledgement {seq}")
        ack_by_seq[seq] = ack
        if ack.get("schema") != ACK_SCHEMA:
            errors.append(f"witness sequence {seq}: schema mismatch")
        ack_run_id = ack.get("run_id")
        if not isinstance(ack_run_id, str) or not ack_run_id:
            errors.append(f"witness sequence {seq}: run_id missing or invalid")
        elif inferred_run_id is None:
            inferred_run_id = ack_run_id
        elif ack_run_id != inferred_run_id:
            errors.append(f"witness sequence {seq}: run_id mismatch (differs from the run)")
        if isinstance(ack.get("restart_id"), str):
            restarts.add(ack["restart_id"])
        acknowledged_at = aware_timestamp(ack.get("acknowledged_at"))
        if acknowledged_at is None:
            evidence_issues.append(f"witness sequence {seq}: acknowledged_at timestamp missing or invalid")
        elif isinstance(ack.get("restart_id"), str):
            previous_time = ack_timestamps_by_restart.get(ack["restart_id"])
            if previous_time is not None and acknowledged_at < previous_time:
                evidence_issues.append(f"witness time regressed within restart {ack['restart_id']}")
            ack_timestamps_by_restart[ack["restart_id"]] = acknowledged_at
        record = data_by_seq.get(seq)
        # Data may be ordered after acknowledgements only in malformed evidence;
        # resolve again below after the full data index is available.
        if record and ack.get("checksum_sha256") != record.get("checksum_sha256"):
            errors.append(f"witness sequence {seq}: checksum differs from data")
        if record and acknowledged_at is not None:
            written_at = aware_timestamp(record.get("written_at"))
            if written_at is not None and acknowledged_at < written_at:
                errors.append(f"witness sequence {seq}: acknowledgement predates data write")
    for seq, ack in ack_by_seq.items():
        record = data_by_seq.get(seq)
        if record is None:
            errors.append(f"acknowledged sequence {seq}: data missing")
        elif ack.get("checksum_sha256") != record.get("checksum_sha256"):
            message = f"witness sequence {seq}: checksum differs from data"
            if message not in errors:
                errors.append(message)
    observed_high = max(ack_by_seq, default=0)
    if high_water is not None and (type(high_water) is not int or high_water <= 0):
        raise ValueError("high-water mark must be a positive integer")
    boundary = observed_high if high_water is None else high_water
    if boundary < observed_high:
        errors.append("explicit high-water mark is below a captured acknowledgement")
    for seq in range(1, boundary + 1):
        if seq not in data_by_seq:
            errors.append(f"acknowledged high-water sequence {seq}: data missing")
    witness_gaps = [seq for seq in range(1, boundary + 1) if seq not in ack_by_seq]
    unack_tail = sorted(seq for seq in data_by_seq if seq > boundary)
    verified_records = sum(
        1 for seq in range(1, boundary + 1)
        if seq in data_by_seq and data_by_seq[seq].get("checksum_sha256") == record_for(
            data_by_seq[seq].get("run_id"), seq)["checksum_sha256"]
    )
    problems = list(errors)
    problems.extend(evidence_issues)
    if witness_gaps:
        problems.append("witness acknowledgement gaps: " + ",".join(map(str, witness_gaps)))
    if boundary == 0:
        problems.append("no acknowledged records were captured")
    torn_data_after_hwm = data_torn_tail and verified_records == boundary and boundary > 0 and not errors
    if data_torn_tail:
        if torn_data_after_hwm:
            problems.append("unterminated invalid data tail follows the verified acknowledged high-water mark")
        else:
            evidence_issues.append("data evidence has an unterminated invalid final line")
            problems.append(evidence_issues[-1])
    assessment = "Failed" if errors else (
        "Blocked" if witness_gaps or boundary == 0 or evidence_issues else "Passed")
    result = {"schema": "lvms-data-verification-v1", "run_id": inferred_run_id, "verified_at": utc_now(),
              "acknowledged_high_water": boundary, "data_records": len(data),
              "witness_records": len(acks), "witness_gaps": witness_gaps,
              "unacknowledged_tail_sequences": unack_tail,
              "data_torn_tail": data_torn_tail,
              "unacknowledged_torn_tail": torn_data_after_hwm,
              "witness_torn_tail": witness_torn_tail,
              "restart_ids": sorted(restarts), "errors": errors,
              "assessment": assessment, "acknowledged_records": boundary,
              "verified_records": verified_records, "problems": problems,
              "witness_complete": (not witness_gaps and boundary > 0 and
                                   not witness_torn_tail and not witness_parse_issues),
              "status": "FAIL" if assessment == "Failed" else
                        ("INCOMPLETE_WITNESS" if assessment == "Blocked" else "PASS")}
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    writer = commands.add_parser("write", help="write a finite fsync-before-ack workload")
    writer.add_argument("--data", required=True, help="new data JSONL path on the PVC")
    writer.add_argument("--run-id", required=True)
    writer.add_argument("--duration", type=float, required=True, help="bounded seconds")
    writer.add_argument("--interval", type=float, default=1.0, help="seconds between records")
    writer.add_argument("--ack-file", help="optional new JSONL witness path; keep off the PVC")
    reader = commands.add_parser("verify", help="independently check data against captured acknowledgements")
    reader.add_argument("--data", required=True)
    reader.add_argument("--witness", required=True, help="captured acknowledgement JSONL")
    reader.add_argument("--run-id")
    reader.add_argument("--high-water", type=int,
                        help="captured acknowledged sequence; gaps remain incomplete witness coverage")
    args = parser.parse_args(argv)
    try:
        if args.command == "write":
            if (not args.run_id.strip() or not math.isfinite(args.duration)
                    or not math.isfinite(args.interval) or args.duration <= 0 or args.interval <= 0):
                raise ValueError("run-id must be nonempty and duration/interval must be positive")
            started_at = utc_now()
            started_clock = time.monotonic()
            count = write_probe(args.data, args.run_id, args.duration, args.interval, args.ack_file)
            terminal = {"event": "writer_finished", "run_id": args.run_id,
                              "records": count, "started_at": started_at,
                              "requested_duration_seconds": args.duration,
                              "requested_interval_seconds": args.interval,
                              "elapsed_seconds": time.monotonic() - started_clock,
                              "finished_at": utc_now()}
            # Keep all normal protocol frames on one ordered stream. Separate
            # stdout/stderr pipes can be multiplexed out of order by pod logs.
            sys.stdout.buffer.write(canonical(terminal) + b"\n")
            sys.stdout.buffer.flush()
            return 0
        result = verify(args.data, args.witness, args.run_id, args.high_water)
        print(json.dumps(result, sort_keys=True, indent=2))
        return 0 if result["assessment"] == "Passed" else 1
    except (OSError, ValueError) as exc:
        print(json.dumps({"event": "probe_error", "observed_at": utc_now(),
                          "error_type": type(exc).__name__, "error": str(exc)}, sort_keys=True), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
