#!/usr/bin/env python3
"""Reproducible team-review demo with sanitized recorded and synthetic evidence.

No cloud, cluster, SSH, subprocess, or network operation. Writes deterministic
sanitized HTML+JSON+JUnit bundle to a new directory with relative links.
"""
from __future__ import annotations

import argparse
import hashlib
import html
import json
import tempfile
from pathlib import Path
from typing import Any

import shared_operator_contract as contract
import shared_operator_lifecycle as lifecycle
import shared_operator_live_attempt as live_attempt
import shared_operator_reporting as reporting
import shared_operator_smoke as smoke
import gitops_readonly_adapter as gitops_adapter
import sr_iov_readonly_adapter as sr_iov_adapter
import storage_readonly_adapter as storage_adapter
import virtualization_readonly_adapter as virt_adapter

LAB = Path(__file__).resolve().parent
FIXTURES_DIR = LAB / "team_review_fixtures"

DEMO_SCHEMA = "team-review-demo-v3"
RECORDED_DATE = "2026-11-19"  # date-only; original precise window not re-asserted as verified
DEMO_GENERATED_AT = "2026-11-24"  # deterministic authoring date, not execution/publication time
BUILD_MARKER = "2026-11-24-deterministic"
RECORDED_FIXTURE = "recorded_result.json"

PROVENANCE_SOURCE_PR = "PR4"
PROVENANCE_SOURCE_COMMIT = "7974d18"
PROVENANCE_SOURCE_DOC = "docs/shared-five-operator-live-qualification-20261119.md"
PROVENANCE_NOTE = "Re-export of sanitized recorded result; NOT original manifest/receipts."
RECORDED_DIGEST_EXPECTED = "7883295793ea28c25fe65d799d960156ef6e68f6134a1a9296349dc6d4192891"

def _source_revision() -> str:
    # explicit content digest of all executed producer code, not git revision
    h = hashlib.sha256()
    producer_files = sorted([
        "team_review_demo.py",
        "shared_operator_contract.py",
        "shared_operator_reporting.py",
        "shared_operator_lifecycle.py",
        "shared_operator_live_attempt.py",
        "shared_operator_live_collector.py",
        "shared_operator_phases.py",
        "operator_lifecycle_evidence.py",
        "operator_probe_capture.py",
        "lvms_data_probe.py",
        "shared_operator_smoke.py",
        "virtualization_readonly_adapter.py",
        "storage_readonly_adapter.py",
        "sr_iov_readonly_adapter.py",
        "gitops_readonly_adapter.py",
        "gitops_offline_smoke_adapter.py",
        "absent_operator_source.py",
    ])
    for name in producer_files:
        p = LAB / name
        if p.is_file():
            h.update(name.encode())
            h.update(b"\x00")
            h.update(p.read_bytes())
            h.update(b"\x00")
    if FIXTURES_DIR.is_dir():
        for p in sorted(FIXTURES_DIR.iterdir()):
            if p.is_file():
                h.update(p.name.encode())
                h.update(b"\x00")
                h.update(p.read_bytes())
                h.update(b"\x00")
    return h.hexdigest()

def _fail(msg: str) -> None:
    raise ValueError(msg)

def _ensure_new_empty(output: Path) -> None:
    if output.exists():
        _fail(f"output directory already exists: {output} (refusing overwrite)")
    if not output.parent.exists():
        _fail(f"parent directory does not exist: {output.parent}")

def _load_fixture(name: str) -> bytes:
    p = FIXTURES_DIR / name
    if not p.is_file():
        _fail(f"missing fixture: {name}")
    raw = p.read_bytes()
    if not raw.strip():
        _fail(f"fixture is empty: {name}")
    try:
        json.loads(raw)
    except Exception as exc:
        _fail(f"malformed fixture {name}: {exc}")
    return raw

def _sanitize_check_text(text: str) -> None:
    lowered = text.lower()
    for pat in ["BEGIN PRIVATE", "BEGIN RSA", "password"]:
        if pat.lower() in lowered:
            _fail(f"output contains forbidden pattern: {pat}")
    if "/Volumes/Projects" in text or "/private/" in text:
        _fail("output contains private absolute path")

def _write_json(path: Path, obj: Any) -> None:
    raw = json.dumps(obj, indent=2, sort_keys=True).encode() + b"\n"
    _sanitize_check_text(raw.decode())
    path.write_bytes(raw)

def _load_recorded_result() -> dict[str, Any]:
    raw = _load_fixture(RECORDED_FIXTURE)
    obj = json.loads(raw)
    reporting.validate_result(obj)
    if reporting.result_sha256(obj) != RECORDED_DIGEST_EXPECTED:
        _fail("recorded result differs from verified original object digest")
    _sanitize_check_text(raw.decode())
    return obj

def _provenance(recorded: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema": "team-review-demo-provenance-v1",
        "recorded_original": {
            "attempt_id": recorded["attempt_id"],
            "attempt_digest": recorded["attempt_digest"],
            "controller_revision": recorded["controller_revision"],
            "canonical_result_sha256": RECORDED_DIGEST_EXPECTED,
            "disk_result_bytes_sha256": "be5d6a9a9c9534fdcb011f991a6494089761317ce6792800a9b80a81af40de44",
            "observed_date": RECORDED_DATE,
            "capture_at": "2026-11-19T18:07:25Z",
            "mode": "offline",
            "runtime_allowed": False,
            "source_doc": PROVENANCE_SOURCE_DOC,
            "source_pr": PROVENANCE_SOURCE_PR,
            "source_commit": PROVENANCE_SOURCE_COMMIT,
            "historical_verification": json.loads(_load_fixture("recorded_verification_summary.json")),
        },
        "note": PROVENANCE_NOTE,
        "original_evidence_completeness": "LVMS Complete for read-only scope (original result); demo export completeness unavailable original private raw receipts",
        "caveat": "Window15-18 receipt bodies unavailable; qualification reproducibility UNVERIFIABLE. Original live evidence not rewritten. Re-export is new demo manifest, not live manifest.",
        "source_alias_gap": "Original manifest references virtualization_absent_source.py/local_storage_absent_source.py aliases absent on disk; Original source bytes were stored under one shared absence role. This demo does not include original source/input bodies and is not an exact replay of that source tree.",
    }


def _run_all_present_via_live_attempt(output_dir: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    # Build live-collection summary that exercises repaired present selector for all 5 adapters
    # This demos wiring via shared_operator_live_attempt, not direct adapter dict.
    fixtures = {
        "gitops": _load_fixture("gitops_pass.json"),
        "virtualization": _load_fixture("virtualization_pass.json"),
        "lvms_storage": _load_fixture("lvms_pass.json"),
        "local_storage": _load_fixture("local_storage_pass.json"),
        "sr_iov": _load_fixture("sr_iov_pass.json"),
    }
    # Validate each fixture via its adapter (malformed detection)
    gitops_adapter.validate_record(json.loads(fixtures["gitops"]))
    virt_adapter.validate_record(json.loads(fixtures["virtualization"]))
    storage_adapter.validate_record(json.loads(fixtures["lvms_storage"]))
    storage_adapter.validate_record(json.loads(fixtures["local_storage"]))
    sriov_rec = sr_iov_adapter.validate_record(json.loads(fixtures["sr_iov"]))
    summary = {
        "schema": live_attempt.SUMMARY_SCHEMA,
        "presence": {
            "gitops": {"status": "present", "reason": "synthetic present for wiring demo"},
            "lvms": {"status": "present", "reason": "synthetic present for wiring demo"},
            "virtualization": {"status": "present", "reason": "synthetic present for wiring demo"},
            "local_storage": {"status": "present", "reason": "synthetic present for wiring demo"},
            "sr_iov": {"status": "present", "reason": "SYNTHETIC present hardware/traffic fixture; not observed hardware"},
        },
        "records": {
            "gitops": gitops_adapter.validate_record(json.loads(fixtures["gitops"])),
            "lvms_storage": storage_adapter.validate_record(json.loads(fixtures["lvms_storage"])),
            "virtualization": virt_adapter.validate_record(json.loads(fixtures["virtualization"])),
            "local_storage": storage_adapter.validate_record(json.loads(fixtures["local_storage"])),
            "sr_iov": sriov_rec,
        },
    }
    result, manifest = live_attempt.run_live_attempt(summary, output_dir, run_id="synthetic-team-review-all-present-20261124", attempt_id="synthetic-team-review-all-present-20261124-attempt-001")
    return result, manifest

def _build_html(source_revision: str, recorded_manifest: dict, smoke_manifest: dict, all_present_manifest: dict,
                lifecycle_manifests: dict[str, dict[str, Any]]) -> str:
    def esc(s): return html.escape(str(s))
    # LVMS excerpt (sanitized summary) - static sanitized numbers
    lvms_excerpt = "LVMS continuity (sanitized summary): 10,554 files, 2,627,820 bytes, before/after SHA fd00ebe1... (sanitized excerpt, not raw receipt)"
    lines = []
    lines.append("<!doctype html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width, initial-scale=1'><title>Team Review Demo — Transition Readiness</title>")
    lines.append("<style>body{font-family:system-ui,sans-serif;max-width:900px;margin:2rem auto;padding:0 1rem;overflow-wrap:break-word}pre{white-space:pre-wrap;word-break:break-word;background:#f6f6f6;padding:0.5rem;overflow-x:auto}table{border-collapse:collapse;width:100%}th,td{border:1px solid #ccc;padding:0.4rem;text-align:left} .badge{display:inline-block;padding:0.2rem 0.5rem;border-radius:4px;font-weight:600} .passed{background:#d4edda} .failed{background:#f8d7da} .blocked{background:#ffeeba} .notrun{background:#e2e3e5} .synthetic{border:1px dashed #888;padding:0.5rem} .recorded{border:1px solid #2c7;padding:0.5rem}</style></head><body>")
    lines.append(f"<h1>Team Review Demo</h1><p>Demo authored: {esc(DEMO_GENERATED_AT)} &mdash; Build marker: <code>{esc(BUILD_MARKER)}</code> &mdash; Source revision (content digest): <code>{esc(source_revision[:12])}</code> ({esc(source_revision)})</p>")
    lines.append(f"<p>Provenance: {esc(PROVENANCE_SOURCE_DOC)} via {esc(PROVENANCE_SOURCE_PR)} commit {esc(PROVENANCE_SOURCE_COMMIT)} &mdash; Historical reported IDs shown as reported field only, not asserted as verified.</p>")
    lines.append("<p><strong>Purpose:</strong> Five-operator harness preview; not transition qualification.</p>")

    # 5-minute script
    lines.append("<section><h2>Five-minute demo script</h2><ol>")
    lines.append("<li><strong>0:00–0:45</strong> Question/limits: five operators, harness vs qualification.</li>")
    lines.append("<li><strong>0:45–2:00</strong> Recorded Nov19 sanitized summary: LVMS Passed, SR-IOV Blocked, 3 Not run; Window15-18 receipts unavailable → UNVERIFIABLE.</li>")
    lines.append("<li><strong>2:00–3:30</strong> Synthetic smoke: injected GitOps failure preserved after platform block; JUnit/JSON/HTML agree (Failed).</li>")
    lines.append("<li><strong>3:30–4:15</strong> All-present wiring via live_attempt present selector: all five real adapters Passed on synthetic fixtures; not live qualification.</li>")
    lines.append("<li><strong>4:15–5:00</strong> Questions &amp; next case.</li>")
    lines.append("</ol></section>")

    lines.append("<section><h2>Three review questions</h2><ol>")
    lines.append("<li>Acceptance: Which observable invariant is missing before you trust your operator’s transition result?</li>")
    lines.append("<li>Evidence: Can you distinguish real transition pass vs read-only vs synthetic vs missing without asking author?</li>")
    lines.append("<li>Priority: Which remaining operator/case should get next bounded live window, and why?</li>")
    lines.append("</ol></section>")

    # Recorded
    lines.append("<section class='recorded'><h2>1) Recorded &mdash; November 19 2026 (RECORDED, reconstructed sanitized summary)</h2>")
    lines.append(f"<p>Date: <strong>{esc(RECORDED_DATE)}</strong> (date-only) &mdash; Overall: <span class='badge blocked'>{esc(recorded_manifest['overall'])}</span> &mdash; Summary: {esc(str(recorded_manifest['summary']))}</p>")
    lines.append("<p><strong>Re-export of sanitized recorded result — NOT original manifest/receipts.</strong> Preserved attempt_id <code>shared-live-20261119-attempt-001</code> controller_revision <code>7dcf5699c494</code> attempt_digest <code>37e3f4bfbeee</code>. Canonical result_sha256 <code>7883295793ea28c25fe65d799d960156ef6e68f6134a1a9296349dc6d4192891</code> (disk bytes <code>be5d6a9a9c9534fdcb011f991a6494089761317ce6792800a9b80a81af40de44</code>) preserved from the recorded result. A separate historical private-inventory check recorded November 24 at 15:00:31 UTC verified 12 original manifested file hashes; this demo does not recheck those private artifacts. Capture <code>2026-11-19T18:07:25Z</code> mode <code>offline runtime_allowed false</code> — read-only replay, not live transition.</p>")
    lines.append("<p>Export gap: original manifest artifact aliases <code>virtualization_absent_source.py/local_storage_absent_source.py</code> absent on disk; original source bytes were stored under one shared absence role. This demo exports the result, not the original source tree.</p>")
    lines.append("<p>Artifacts: ")
    for rel in ["result.json","junit.xml","run-manifest.json","provenance.json","historical-verification.json"]:
        lines.append(f"<a href='recorded/{rel}'>{rel}</a> ")
    lines.append("</p>")
    lines.append("<table><tr><th>Case</th><th>Operator</th><th>Verdict</th></tr>")
    for c in recorded_manifest["cases"]:
        lines.append(f"<tr><td>{esc(c['case_id'])}</td><td>{esc(c['operator'])}</td><td>{esc(c['verdict'])}</td></tr>")
    lines.append("</table>")
    lines.append(f"<pre>{esc(lvms_excerpt)}</pre>")
    lines.append("<p><em>Caveat:</em> Window15-18 receipt bodies unavailable; LVMS evidence chain cannot be independently verified for full qualification.</p></section>")

    # Smoke
    lines.append("<section class='synthetic'><h2>2) Synthetic Smoke &mdash; SYNTHETIC (expected Failed)</h2>")
    lines.append(f"<p>Overall: <span class='badge failed'>{esc(smoke_manifest['overall'])}</span> &mdash; Summary: {esc(str(smoke_manifest['summary']))} &mdash; Result SHA: <code>{esc(smoke_manifest['result_sha256'])}</code></p>")
    lines.append("<p>Artifacts: ")
    for rel in ["result.json","junit.xml","run-manifest.json","attempt.json","gitops-failure.json"]:
        lines.append(f"<a href='synthetic-smoke/{rel}'>{rel}</a> ")
    lines.append("</p>")
    lines.append("<table><tr><th>Case</th><th>Operator</th><th>Verdict</th></tr>")
    for c in smoke_manifest["cases"]:
        lines.append(f"<tr><td>{esc(c['case_id'])}</td><td>{esc(c['operator'])}</td><td>{esc(c['verdict'])}</td></tr>")
    lines.append("</table><p>Injected GitOps workload_before Failed, platform_condition Failed, workload_after Blocked preserved; JUnit failure + skipped counts must match.</p></section>")

    # Lifecycle matrix
    lines.append("<section class='synthetic'><h2>4) Shared Lifecycle Sequencer &mdash; SYNTHETIC</h2>")
    lines.append("<p>Runs the real offline lifecycle sequencer for seven scenarios. No credentials, cluster, cloud, SSH, or runtime authorization are used.</p>")
    lines.append("<table><tr><th>Scenario</th><th>Overall</th><th>Operation</th><th>Evidence</th><th>Safety</th><th>Cleanup</th><th>Manifest</th></tr>")
    for scenario, manifest in lifecycle_manifests.items():
        lines.append(f"<tr><td>{esc(scenario)}</td><td>{esc(manifest['overall'])}</td><td>{esc(manifest['operation_verdict'])}</td><td>{esc(manifest['evidence_outcome'])}</td><td>{esc(manifest['safety_outcome'])}</td><td>{esc(manifest['cleanup_outcome'])}</td><td><a href='lifecycle/{esc(scenario)}/lifecycle-manifest.json'>lifecycle-manifest.json</a></td></tr>")
    lines.append("</table></section>")

    # All-present
    lines.append("<section class='synthetic'><h2>3) All-Present Wiring via live_attempt present selector — SYNTHETIC</h2>")
    lines.append(f"<p>Overall: <span class='badge blocked'>{esc(all_present_manifest['overall'])}</span> &mdash; Summary: {esc(str(all_present_manifest['summary']))} &mdash; Result SHA: <code>{esc(all_present_manifest['result_sha256'])}</code></p>")
    lines.append("<p>All five real adapters wired via <code>shared_operator_live_attempt</code> present selector (not direct adapter dict). Not live qualification.</p>")
    lines.append("<p>Artifacts: ")
    for rel in ["result.json","junit.xml","run-manifest.json","attempt.json","live-collected-summary.json"]:
        lines.append(f"<a href='all-present/{rel}'>{rel}</a> ")
    lines.append("</p>")
    lines.append("<table><tr><th>Case</th><th>Operator</th><th>Verdict</th></tr>")
    for c in all_present_manifest["cases"]:
        lines.append(f"<tr><td>{esc(c['case_id'])}</td><td>{esc(c['operator'])}</td><td>{esc(c['verdict'])}</td></tr>")
    lines.append("</table></section>")

    lines.append("<h2>Run</h2><pre>python3 lab/team_review_demo.py --output NEWDIR</pre><p>Relative links ensure relocation to Site dist/demo works.</p>")
    lines.append("<h2>Limitations</h2><ul><li>Recorded is reconstructed sanitized summary, not original receipts; Window15-18 unavailable.</li><li>Synthetic sections labeled SYNTHETIC.</li><li>No live cluster used.</li></ul>")
    lines.append(f"<footer><p>Source revision (content digest): {esc(source_revision)} &mdash; Schema: {esc(DEMO_SCHEMA)} &mdash; History: <a href='summary.json'>summary.json</a> &amp; <a href='junit.xml'>junit.xml</a></p></footer></body></html>")
    ht = "\n".join(line.rstrip() for line in lines) + "\n"
    _sanitize_check_text(ht)
    return ht

def run_demo(output: Path) -> dict[str, Any]:
    _ensure_new_empty(output)
    for name in ["gitops_pass.json", "virtualization_pass.json", "lvms_pass.json", "local_storage_pass.json", "sr_iov_pass.json"]:
        _load_fixture(name)
    recorded_result = _load_recorded_result()
    source_revision = _source_revision()
    output.mkdir(parents=True, exist_ok=False)
    recorded_dir = output / "recorded"
    recorded_dir.mkdir()
    provenance = _provenance(recorded_result)
    recorded_manifest = reporting.write_reports(
        recorded_result, recorded_dir,
        attempt_manifest=json.dumps({"note": "Re-export demo manifest for sanitized recorded result; original live manifest not copied (private refs)", "source": PROVENANCE_SOURCE_DOC, "re_export": True}, indent=2, sort_keys=True).encode()+b"\n",
        extra_artifacts={"provenance": {"path": "provenance.json", "bytes": json.dumps(provenance, indent=2, sort_keys=True).encode()+b"\n"}, "historical_verification": {"path":"historical-verification.json", "bytes": _load_fixture("recorded_verification_summary.json")}},
    )
    # duplicate provenance at top-level for clarity also? keep inside recorded
    smoke_dir = output / "synthetic-smoke"
    smoke_result, smoke_manifest = smoke.run_smoke(smoke_dir)
    all_present_dir = output / "all-present"
    all_present_dir.mkdir()
    _, all_present_manifest = _run_all_present_via_live_attempt(all_present_dir)
    lifecycle_root = output / "lifecycle"
    lifecycle_root.mkdir()
    lifecycle_manifests: dict[str, dict[str, Any]] = {}
    for scenario in lifecycle.SCENARIOS:
        lifecycle_manifests[scenario] = lifecycle.run_lifecycle(lifecycle_root / scenario, scenario)
    html_text = _build_html(source_revision, recorded_manifest, smoke_manifest, all_present_manifest,
                            lifecycle_manifests)
    (output / "index.html").write_text(html_text, encoding="utf-8")
    summary = {
        "schema": DEMO_SCHEMA,
        "authored_on": DEMO_GENERATED_AT,
        "build_marker": BUILD_MARKER,
        "observed_at": RECORDED_DATE,
        "recorded_date": RECORDED_DATE,
        "source_revision": source_revision,
        "provenance": provenance,
        "recorded": {"overall": recorded_manifest["overall"], "summary": recorded_manifest["summary"], "result_sha256": recorded_manifest["result_sha256"], "attempt_id": recorded_result["attempt_id"], "attempt_digest": recorded_result["attempt_digest"], "controller_revision": recorded_result["controller_revision"], "re_export": True},
        "synthetic_smoke": {"overall": smoke_manifest["overall"], "summary": smoke_manifest["summary"], "result_sha256": smoke_manifest["result_sha256"]},
        "all_present": {"overall": all_present_manifest["overall"], "summary": all_present_manifest["summary"], "result_sha256": all_present_manifest["result_sha256"]},
        "lifecycle": {
            scenario: {
                "overall": manifest["overall"],
                "operation_verdict": manifest["operation_verdict"],
                "evidence_outcome": manifest["evidence_outcome"],
                "safety_outcome": manifest["safety_outcome"],
                "cleanup_outcome": manifest["cleanup_outcome"],
                "attempt_id": manifest["attempt_id"],
            }
            for scenario, manifest in lifecycle_manifests.items()
        },
        "limitations": "Recorded is reconstructed sanitized summary (LVMS Passed, SR-IOV Blocked, 3 Not run), not transition qualification. Window15-18 receipts unavailable. Synthetic sections labeled SYNTHETIC.",
    }
    _write_json(output / "summary.json", summary)
    # combined JUnit: derive counts from testcase children
    import xml.etree.ElementTree as ET
    combined_tests = []
    for label, p in [("recorded", recorded_dir/"junit.xml"), ("synthetic-smoke", smoke_dir/"junit.xml"), ("all-present", all_present_dir/"junit.xml")]:
        root = ET.parse(p).getroot()
        for tc in root.findall("testcase"):
            tc.set("name", f"{label}-{tc.get('name')}")
            # ensure classname distinct includes mode
            cls = tc.get("classname") or ""
            if label not in cls:
                tc.set("classname", f"{cls}.{label}" if cls else label)
            combined_tests.append(tc)
    failures = sum(1 for tc in combined_tests if tc.find("failure") is not None)
    skipped = sum(1 for tc in combined_tests if tc.find("skipped") is not None)
    suite = ET.Element("testsuite", {"name": "team-review-demo", "tests": str(len(combined_tests)), "failures": str(failures), "skipped": str(skipped), "errors": "0"})
    # verify totals equal sum actual
    assert int(suite.get("tests")) == len(combined_tests)
    assert int(suite.get("failures")) + int(suite.get("skipped")) <= int(suite.get("tests"))
    for tc in combined_tests:
        suite.append(tc)
    ET.indent(suite, space="  ")
    (output / "junit.xml").write_bytes(ET.tostring(suite, encoding="utf-8", xml_declaration=True))
    for p in output.rglob("*"):
        if p.is_file():
            txt = p.read_text(encoding="utf-8", errors="ignore")
            if "/Volumes/Projects" in txt or "/private/tmp" in txt:
                _fail(f"output contains private path: {p}")
    return summary

def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path, help="new empty output directory")
    args = parser.parse_args()
    summary = run_demo(args.output)
    print(json.dumps({"output": str(args.output.resolve()), "summary": summary}, indent=2, sort_keys=True))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
