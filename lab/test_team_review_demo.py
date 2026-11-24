#!/usr/bin/env python3
"""Focused tests for team_review_demo entrypoint."""
import json, hashlib, tempfile, shutil, unittest
from pathlib import Path
import xml.etree.ElementTree as ET

import team_review_demo as demo
import shared_operator_reporting as reporting

class TeamReviewDemoTests(unittest.TestCase):
    def test_demo_runs_and_produces_deterministic_outputs(self):
        with tempfile.TemporaryDirectory() as td:
            out1 = Path(td) / "out1"
            summary1 = demo.run_demo(out1)
            self.assertEqual(summary1["recorded"]["overall"], "Blocked")
            self.assertEqual(summary1["recorded"]["summary"], {"Passed":1,"Failed":0,"Blocked":1,"Not run":3,"cleanup_failed":0,"safe_stop_failed":0})
            # verify preserved original ids
            self.assertEqual(summary1["recorded"]["attempt_id"], "shared-live-20261119-attempt-001")
            self.assertEqual(summary1["recorded"]["result_sha256"], "7883295793ea28c25fe65d799d960156ef6e68f6134a1a9296349dc6d4192891")
            # synthetic smoke preserves injected failure after platform block
            self.assertEqual(summary1["synthetic_smoke"]["overall"], "Failed")
            smk = json.loads((out1/"synthetic-smoke"/"result.json").read_text())
            gitops = next(c for c in smk["cases"] if c["case_id"]=="GITOPS-01")
            outs = [a["outcome"] for a in gitops["assertions"]]
            self.assertIn("Failed", outs)
            self.assertEqual(outs[-1], "Blocked")
            # all-present via live_attempt present selector: all five Passed
            self.assertEqual(summary1["all_present"]["overall"], "Passed")
            # Real lifecycle sequencer runs all seven offline scenarios.
            expected_lifecycle = {
                "all-present": "Passed",
                "mixed": "Failed",
                "transition-fails": "Failed",
                "stop-fails": "Failed",
                "park": "Passed",
                "missing-probe": "Blocked",
                "witnessed-local": "Passed",
            }
            self.assertEqual(set(summary1["lifecycle"]), set(expected_lifecycle))
            self.assertEqual({k: v["overall"] for k, v in summary1["lifecycle"].items()}, expected_lifecycle)
            for scenario, expected in expected_lifecycle.items():
                manifest_path = out1/"lifecycle"/scenario/"lifecycle-manifest.json"
                manifest = json.loads(manifest_path.read_text())
                self.assertEqual(manifest["overall"], expected)
                self.assertFalse(manifest["runtime_allowed"])
                self.assertEqual(manifest["scenario"], scenario)
                self.assertTrue((out1/"lifecycle"/scenario/"execution-plan.json").is_file())
            self.assertEqual(summary1["all_present"]["summary"], {"Passed":5,"Failed":0,"Blocked":0,"Not run":0,"cleanup_failed":0,"safe_stop_failed":0})
            all_result=json.loads((out1/"all-present"/"result.json").read_text())
            self.assertTrue(all_result["attempt_id"].startswith("synthetic-"))
            self.assertNotEqual(all_result["attempt_id"], summary1["recorded"]["attempt_id"])
            self.assertTrue((out1/"index.html").exists())
            self.assertTrue((out1/"summary.json").exists())
            self.assertTrue((out1/"junit.xml").exists())
            html_text = (out1/"index.html").read_text()
            self.assertIn("Shared Lifecycle Sequencer", html_text)
            self.assertIn("transition-fails", html_text)
            self.assertIn("witnessed-local", html_text)
            self.assertIn("2026-11-19", html_text)
            self.assertIn("SYNTHETIC", html_text)
            self.assertIn("RECORDED", html_text)
            self.assertIn("not transition qualification", html_text.lower())
            self.assertIn("re-export", html_text.lower())
            self.assertIn("7883295793ea28c25fe65d799d960156ef6e68f6134a1a9296349dc6d4192891", html_text)
            self.assertIn("relative", html_text.lower())
            self.assertIn("viewport", html_text.lower())
            self.assertNotIn("/Volumes/Projects", html_text)
            self.assertNotIn("/private/", html_text)
            rec = json.loads((out1/"recorded"/"result.json").read_text())
            reporting.validate_result(rec)
            # JUnit counts derive from testcase children
            root = ET.parse(out1/"junit.xml").getroot()
            self.assertEqual(root.tag, "testsuite")
            tests = int(root.get("tests")); fails=int(root.get("failures")); skipped=int(root.get("skipped"))
            actual_tests=len(root.findall("testcase"))
            actual_fails=sum(1 for tc in root.findall("testcase") if tc.find("failure") is not None)
            actual_skipped=sum(1 for tc in root.findall("testcase") if tc.find("skipped") is not None)
            self.assertEqual(tests, actual_tests)
            self.assertEqual(fails, actual_fails)
            self.assertEqual(skipped, actual_skipped)
            self.assertEqual(tests, 15)  # 5+5+5
            # distinct mode classes/names
            names=[tc.get("name") for tc in root.findall("testcase")]
            self.assertEqual(len(set(names)), len(names))
            classes=[tc.get("classname") for tc in root.findall("testcase")]
            self.assertTrue(any("recorded" in c for c in classes))
            # full-tree determinism
            out2 = Path(td) / "out2"
            summary2 = demo.run_demo(out2)
            tree1 = {p.relative_to(out1).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in out1.rglob("*") if p.is_file()}
            tree2 = {p.relative_to(out2).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in out2.rglob("*") if p.is_file()}
            self.assertEqual(tree1, tree2)
            for mode in ("recorded", "synthetic-smoke", "all-present"):
                manifest = json.loads((out1/mode/"run-manifest.json").read_text())
                result = json.loads((out1/mode/"result.json").read_text())
                self.assertEqual(manifest["result_sha256"], reporting.result_sha256(result))
                for artifact in manifest["artifacts"].values():
                    self.assertEqual(hashlib.sha256((out1/mode/artifact["path"]).read_bytes()).hexdigest(), artifact["sha256"])
            # HTML artifact links are relative and resolve after relocating the bundle.
            import re
            for href in re.findall(r"href=['\"]([^'\"]+)", html_text):
                self.assertFalse(href.startswith(("http:", "https:", "/")), href)
                self.assertTrue((out1/href).is_file(), href)
            for p in out1.rglob("*"):
                if p.is_file():
                    self.assertNotIn("/Volumes/Projects", p.read_text(errors="ignore"))
            # verifier notes present
            prov=json.loads((out1/"recorded"/"provenance.json").read_text())
            self.assertIn("Window15", prov["caveat"])
            historical=prov["recorded_original"]["historical_verification"]
            self.assertFalse(historical["performed_by_current_demo"])
            self.assertEqual(historical["original_manifest_file_hashes_verified"],12)
            self.assertIn("does not recheck", html_text)

    def test_refuse_overwrite(self):
        with tempfile.TemporaryDirectory() as td:
            out = Path(td)/"out"
            demo.run_demo(out)
            with self.assertRaisesRegex(ValueError, "already exists"):
                demo.run_demo(out)

    def test_malformed_and_missing_fixture_via_temp_copy(self):
        # copy fixtures to temp and patch FIXTURES_DIR to avoid rewriting real repo
        with tempfile.TemporaryDirectory() as td:
            tmp_fix = Path(td)/"fixtures"
            shutil.copytree(demo.FIXTURES_DIR, tmp_fix)
            orig = demo.FIXTURES_DIR
            try:
                demo.FIXTURES_DIR = tmp_fix
                target = tmp_fix / "gitops_pass.json"
                target.unlink()
                with self.assertRaisesRegex(ValueError, "missing fixture"):
                    demo.run_demo(Path(td)/"out1")
                target.write_text("{ not json }", encoding="utf-8")
                with self.assertRaisesRegex(ValueError, "malformed fixture"):
                    demo.run_demo(Path(td)/"out2")
                # recorded fixture missing
                target.write_text('{"schema":"gitops-readonly-observation-v1","expected_revision":"a","observed_revision":"a","workload_before_sync":"Synced","workload_before_health":"Healthy","platform_available":true,"platform_revision_matches":true,"workload_after_sync":"Synced","workload_after_health":"Healthy","observed_revision_digest":"'+'a'*64+'"}', encoding="utf-8")
                (tmp_fix/"recorded_result.json").unlink()
                with self.assertRaisesRegex(ValueError, "missing fixture"):
                    demo.run_demo(Path(td)/"out3")
            finally:
                demo.FIXTURES_DIR = orig

    def test_source_revision_includes_producer_code(self):
        r1 = demo._source_revision()
        self.assertRegex(r1, r"^[0-9a-f]{64}$")
        # includes smoke/live_attempt
        self.assertEqual(r1, demo._source_revision())
        with tempfile.TemporaryDirectory() as td:
            copied=Path(td)/"fixtures"
            shutil.copytree(demo.FIXTURES_DIR,copied)
            from unittest.mock import patch
            with patch.object(demo,"FIXTURES_DIR",copied):
                before=demo._source_revision()
                target=copied/"gitops_pass.json"
                target.write_bytes(target.read_bytes()+b" ")
                self.assertNotEqual(before,demo._source_revision())

    def test_recorded_tampering_fails_before_publishing_any_artifact(self):
        with tempfile.TemporaryDirectory() as td:
            tmp_fix=Path(td)/"fixtures"
            shutil.copytree(demo.FIXTURES_DIR, tmp_fix)
            raw=json.loads((tmp_fix/"recorded_result.json").read_text())
            raw["attempt_id"]="shared-live-20261119-attempt-002"
            (tmp_fix/"recorded_result.json").write_text(json.dumps(raw))
            from unittest.mock import patch
            with patch.object(demo,"FIXTURES_DIR",tmp_fix):
                with self.assertRaisesRegex(ValueError,"verified original object digest"):
                    demo.run_demo(Path(td)/"out")
            self.assertFalse((Path(td)/"out").exists())

    def test_recorded_preserves_original_ids(self):
        raw = json.loads((demo.FIXTURES_DIR/"recorded_result.json").read_text())
        self.assertEqual(raw["attempt_id"], "shared-live-20261119-attempt-001")
        self.assertEqual(raw["controller_revision"], "7dcf5699c49444921358794dd0781f62d5d8a431dc8d722e38136bb56f5db010")
        with tempfile.TemporaryDirectory() as td:
            out=Path(td)/"out"
            s=demo.run_demo(out)
            self.assertEqual(s["recorded"]["attempt_digest"], "37e3f4bfbeee75567b7920ee95ae0e79e58ab5f2c21c33eaa116a0d5ca117bc6")

if __name__ == "__main__":
    unittest.main()
