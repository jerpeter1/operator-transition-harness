# LVMS durable data probe

The immutable [release candidate](release-candidate.json) and
[execution plan](../../docs/lvms-execution-plan-20261116.md) bind the next
exploratory fixture. All LVMS cases remain unrun. The user selected duration
measurement without a timing verdict.

`lab/lvms_data_probe.py` is a Python standard-library-only, bounded workload
and independent verifier for an LVMS PVC continuity exercise. It needs no root
access and creates files with mode `0600`, suitable for a restricted-v2 pod
running under an arbitrary UID when the mounted directory is writable by that
UID (for example through the selected CSI filesystem's ownership behavior).
The fixture still needs validation against the actual pinned image, SCC, PVC
and mount permissions before a live run.

## Writer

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

## Independent verification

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
