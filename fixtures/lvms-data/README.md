# LVMS durable data probe

The immutable [release candidate](release-candidate.json) and
[execution plan](../../docs/lvms-execution-plan-20261116.md) bind the next
exploratory fixture. Setup is stopped at the unsigned-image signature gate; the
exact-197-digest exception is pending approval, no application is authorized,
and all LVMS cases remain **Not run**. The user selected duration measurement
without a timing verdict.

`lab/lvms_data_probe.py` is a Python standard-library-only, bounded workload
and independent verifier for an LVMS PVC continuity exercise. It needs no root
access and creates files with mode `0600`, suitable for a restricted-v2 pod
running under an arbitrary UID when the mounted directory is writable by that
UID (for example through the selected CSI filesystem's ownership behavior).
The fixture still needs validation against the actual pinned image, SCC, PVC
and mount permissions before a live run.

## Primary LVMS-01 observation

`lab/render_lvms_primary.py` renders a restart-tolerant PVC-backed HTTP service
for the primary LVMS-01 observation. Run `lab/lvms_io_observer.py` outside the
cluster against its Service for one fixed 10,800-second window. The external
observer owns the clock and its independently fsynced sample file; a Deployment
restart or natural node restart can interrupt requests but cannot restart or
reset that clock. The service accepts deterministic per-sequence records,
publishes each as a separate immutable file, fsyncs the file and directory, and
only then acknowledges the request. Preserve every scheduled slot, response,
failure, and restart interval. There is no timing verdict: measure durations,
while data corruption, changed volume identity, incorrect placement, or
unintended disk use fail regardless of duration.

Before the first topology mutation, require all of the first 600 scheduled slots
to be healthy acknowledged baseline records and independently read back and
verify those PVC records. Persist that verification marker before staging any
added resource. Keep the 10,800-second observer running to its natural end; do
not restart its clock after a workload or node restart.

Use a new private host directory for this run; the paths below are examples and
must not overwrite existing evidence. Create it mode 0700, then create the fixed
contract once before launch, binding the run, observer schedule, and actual
observer source bytes:

```sh
mkdir -m 700 /host-witness
python3 - <<'PY'
import hashlib, json, os
from pathlib import Path
directory = Path('/host-witness')
contract = {
    'run_id': 'lvms-full-20261116',
    'duration_seconds': 10800,
    'interval_seconds': 1,
    'sequence_offset': 0,
    'observer_source_sha256': hashlib.sha256(
        Path('lab/lvms_io_observer.py').read_bytes()).hexdigest(),
}
path = directory / 'lvms-contract.json'
fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
with os.fdopen(fd, 'w') as stream:
    stream.write(json.dumps(contract, sort_keys=True) + '\n')
    stream.flush()
    os.fsync(stream.fileno())
dirfd = os.open(directory, os.O_RDONLY)
os.fsync(dirfd)
os.close(dirfd)
PY
```

The read-only reader Deployment mounts the same PVC read-only and has the
immutable archive program mounted at `/probe`. Capture the first-600 prefix
through that reader and complete the independent baseline check before staging
the first added resource:

```sh
umask 077
set -o noclobber
oc -n operator-lab-lvms exec deployment/lvms-reader -- \
  python3 -u /probe/lvms_record_archive.py \
  --data-dir /data --run-id lvms-full-20261116 --through-sequence 600 \
  > /host-witness/lvms-baseline-prefix.jsonl \
  2> /host-witness/lvms-baseline-prefix.stderr
```

Retain stdout, stderr and the exit status on independent host storage. Capture
the observer's current JSONL snapshot as well, then evaluate both using the
fixed contract before mutation:

```sh
python3 lab/check_lvms_io_observation.py \
  --contract /host-witness/lvms-contract.json \
  --observation /host-witness/lvms-baseline-observation.jsonl \
  --archive /host-witness/lvms-baseline-prefix.jsonl \
  --baseline-slots 600
```

The checker requires an unfinished original observation, all first 600
acknowledgements, and independently read-back deterministic bytes for those
sequences. Retain its result as the baseline marker before mutation. The
baseline result does not establish that the observer process, PID or source
remained unchanged, or that mutation ordering was correct; preserve those as
separate controller evidence. A prefix snapshot is baseline evidence only and
cannot replace the final full-window archive.

After the observer finishes naturally and in-flight requests have drained,
capture the complete PVC directory through the same read-only reader:

```sh
oc -n operator-lab-lvms exec deployment/lvms-reader -- \
  python3 -u /probe/lvms_record_archive.py \
  --data-dir /data --run-id lvms-full-20261116 \
  > /host-witness/lvms-final-archive.jsonl \
  2> /host-witness/lvms-final-archive.stderr
```

The archive is read-only: it emits bounded file bytes, names, sizes and hashes
to stdout, reports unreadable entries, and refuses a directory that changes
during capture. Run the primary observation checker in full-window mode against
the fixed contract, final external observation and final archive. Do not pass
`--baseline-slots`; full-window mode rejects a prefix archive:

```sh
python3 lab/check_lvms_io_observation.py \
  --contract /host-witness/lvms-contract.json \
  --observation /host-witness/lvms-observation.jsonl \
  --archive /host-witness/lvms-final-archive.jsonl
```

The checker independently derives acknowledgement and failure counts, validates
the natural 10,800-second window, and compares every acknowledged operation
with immutable PVC bytes. `Observed` is an observation component result only;
it is not an LVMS case verdict and assigns no availability, recovery or
convergence timing grade. The separately scoped finite writer below uses
`lab/check_lvms_data_window.py`; that checker does not assess LVMS-01.

## Finite writer for separate post-case probes

`lab/render_lvms_fixture.py` and the `write` command below are a separate,
finite workload for short provisioning probes after the primary observation.
Each invocation has an explicit duration and unique run ID and paths. It is not
the LVMS-01 continuous observer workload, and its restart behavior cannot be
used to fill gaps in that primary observation.

Use a unique run ID and new paths for each invocation. `--data` must be on the
PVC. The writer creates it exclusively, fsyncs its parent directory, appends a
deterministic record, fsyncs the data file, then emits the acknowledgement. It
may also persist the same acknowledgements in a new `--ack-file`; keep that
path on independently managed host storage, never on the PVC being evaluated.

```sh
python3 lab/lvms_data_probe.py write \
  --data /mnt/lvms/probe-run-UNIQUE.jsonl \
  --ack-file /host-witness/probe-run-UNIQUE.jsonl \
  --run-id lvms-01-UNIQUE --duration 3600 --interval 1
```

JSONL acknowledgements go to stdout, followed by one final `writer_finished`
control frame after natural completion. When using `oc exec` or pod logs, capture
the raw stream privately and pass it through `lvms_witness.py` to persist only
acknowledgements on independent host storage. The optional `--ack-file` already
contains acknowledgements only. The probe's successful `write(2)`, file fsync and flush to its
stdout pipe establish local data durability and an acknowledgement emission;
they do **not** prove the remote collector persisted that acknowledgement.
Keep the collector's exit status, timestamps, interruption/restart identity,
and exact captured bytes as separate evidence. An I/O error is reported with a
timestamp and writer restart ID on stderr and exits nonzero; partial trailing
JSONL after a crash is not silently accepted by the verifier.

The duration is a hard upper bound on the loop's scheduling period, not a
latency acceptance limit. Each record carries a UTC write timestamp and a
content checksum. Each acknowledgement carries a UTC acknowledgement timestamp
and a per-process restart UUID. A restarted invocation must use new output paths
and a new run ID; compare/aggregate those invocation artifacts explicitly.

## Finite writer verification

Run the reader outside the pod against a copied PVC data file and captured
witness. Pass `--high-water` when a collector or run record independently
captured the acknowledged high-water sequence. It asserts data durability for
every sequence through that mark; missing sequences or checksum mismatches
fail. A gap in captured acknowledgement lines is reported as
`INCOMPLETE_WITNESS` and exit 1, even when the corresponding data still exists.
Without an explicit mark, the maximum sequence present in the witness is used.

```sh
python3 lab/lvms_data_probe.py verify \
  --data /review/pvc-copy/probe-run-UNIQUE.jsonl \
  --witness /host-witness/probe-run-UNIQUE.jsonl \
  --run-id lvms-01-UNIQUE --high-water 3599
```

For a complete finite writer window, use `lab/check_lvms_data_window.py` with
its explicit contract, captured writer snapshot, witness, and ingestion receipt.
This evaluates acknowledged bytes and natural writer completion only; it does
not qualify topology or replace the primary LVMS-01 observation checker.

The JSON result exposes `assessment` (`Passed`, `Failed`, or `Blocked`),
`acknowledged_records`, `verified_records`, `problems`, and
`witness_complete`, as well as legacy-readable `status` (`PASS`,
`INCOMPLETE_WITNESS`, or `FAIL`). It lists witness gaps, any unacknowledged
data tail, and observed writer restart IDs. Zero acknowledgements are Blocked.
An unacknowledged tail after the high-water mark is reported but is not data
loss. An explicit high-water mark is a claim from the independent capture
process; this tool cannot establish that the collector's claim is truthful.
The verifier does not establish CSI/PV identity, node placement, device
isolation, application-level consistency, or the storage backend's behavior
beyond the bytes it can read.

`lab/lvms_witness.py` ingests full read-only log snapshots to an independent
fsynced witness. Replayed identical prefixes are accepted without duplication;
changed history, gaps and truncated snapshots are refused. Its receipt binds
snapshot/witness hashes and captured high-water count. Fetch errors and receipt
timestamps must be retained by the controller. An ingestion receipt does not
prove that a full observation window completed.

All normal protocol frames use the same ordered stdout stream. A valid final
`writer_finished` receipt is
retained separately from acknowledged records; it must match the run/count and
be last. Pod logs also include stderr; unexpected I/O error records are refused and their original log snapshot
must remain in diagnostics. The renderer includes an independent read-only
reader on the same local volume so the file can still be checked after the
finite writer container exits.

`lab/render_lvms_fixture.py` renders an explicit-device LVMCluster, immutable
probe ConfigMap, 1-GiB PVC and immutable-image restricted writer Pod. It never
applies resources. Verify the actual installed CRD, generated storage class,
namespace SCC and by-id paths before use. The writer has restartPolicy Never;
recreating/restarting it is not transparent continuous coverage.

## Local focused checks

```sh
python3 lab/test_lvms_data_probe.py
```
