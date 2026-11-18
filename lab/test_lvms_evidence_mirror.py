#!/usr/bin/env python3
"""Focused unit tests for lvms_evidence_mirror with synthetic fixtures."""
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path

import lvms_evidence_mirror as uut


def write(root: Path, rel: str, data: bytes):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


class MirrorTests(unittest.TestCase):
    def test_deterministic_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            r = Path(td)
            write(r, "a/b.txt", b"hello")
            write(r, "a/c.txt", b"world")
            m1 = uut.build_manifest(r)
            m2 = uut.build_manifest(r)
            self.assertEqual(m1, m2)
            self.assertEqual([f["path"] for f in m1["files"]], sorted(f["path"] for f in m1["files"]))
            # check size/hash
            b = [f for f in m1["files"] if f["path"] == "a/b.txt"][0]
            self.assertEqual(b["size"], 5)
            self.assertEqual(b["sha256"], hashlib.sha256(b"hello").hexdigest())
            self.assertFalse(b["symlink"])

    def test_detect_missing_extra_changed(self):
        with tempfile.TemporaryDirectory() as td:
            r = Path(td)
            write(r, "a.txt", b"one")
            write(r, "b.txt", b"two")
            manifest = uut.build_manifest(r)
            # unchanged should validate
            self.assertTrue(uut.validate(r, manifest)["ok"])
            # missing
            (r / "b.txt").unlink()
            v = uut.validate(r, manifest)
            self.assertFalse(v["ok"])
            self.assertIn("b.txt", v["missing"])
            # restore, then changed
            write(r, "b.txt", b"TWO")
            v = uut.validate(r, manifest)
            self.assertEqual(len(v["changed"]), 1)
            self.assertEqual(v["changed"][0]["path"], "b.txt")
            # extra
            write(r, "extra.txt", b"x")
            v = uut.validate(r, manifest)
            self.assertIn("extra.txt", v["extra"])

    def test_reject_symlinks(self):
        with tempfile.TemporaryDirectory() as td:
            r = Path(td)
            write(r, "real.txt", b"data")
            manifest = uut.build_manifest(r)
            # create symlink on live fs
            os.symlink(r / "real.txt", r / "link.txt")
            v = uut.validate(r, manifest)
            self.assertFalse(v["ok"])
            self.assertIn("link.txt", v["symlink_violations"])
            # also manifest containing symlink entry is tolerated at build but flagged at validate
            m2 = uut.build_manifest(r)
            self.assertTrue(any(f["symlink"] for f in m2["files"]))

    def test_reject_path_escapes_in_manifest(self):
        with tempfile.TemporaryDirectory() as td:
            r = Path(td)
            write(r, "ok.txt", b"ok")
            manifest = uut.build_manifest(r)
            # inject evil path
            evil = dict(manifest)
            evil["files"] = list(manifest["files"]) + [{"path": "../evil.txt", "size": 0, "sha256": "a"*64, "symlink": False}]
            v = uut.validate(r, evil)
            self.assertFalse(v["ok"])
            self.assertTrue(v["path_escape_violations"])
            # absolute path
            evil2 = dict(manifest)
            evil2["files"] = list(manifest["files"]) + [{"path": "/etc/passwd", "size": 0, "sha256": "a"*64, "symlink": False}]
            self.assertFalse(uut.validate(r, evil2)["ok"])

    def test_allowlist_for_window15_18_gaps(self):
        with tempfile.TemporaryDirectory() as td:
            r = Path(td)
            write(r, "present.txt", b"keep")
            # expected manifest has 3 files, 2 are known gaps
            exp = {
                "schema": uut.SCHEMA,
                "files": [
                    {"path": "present.txt", "size": 4, "sha256": hashlib.sha256(b"keep").hexdigest(), "symlink": False},
                    {"path": "case-window-18/lvms-final-ha-stop-window18-v3-result.json", "size": 10, "sha256": "b"*64, "symlink": False},
                    {"path": "lvms03-window18-outcome.json", "size": 10, "sha256": "c"*64, "symlink": False},
                ]
            }
            # without allowlist -> fail
            self.assertFalse(uut.validate(r, exp)["ok"])
            # with explicit allowlist -> ok (missing are allowed)
            allow = ["case-window-18/lvms-final-ha-stop-window18-v3-result.json", "lvms03-window18-outcome.json"]
            v = uut.validate(r, exp, allow_missing=allow)
            self.assertTrue(v["ok"])
            self.assertEqual(set(v["allowed_missing"]), set(allow))
            # prefix allowlist: case-window-15/* should allow any file under that dir
            exp2 = {
                "schema": uut.SCHEMA,
                "files": [
                    {"path": "present.txt", "size": 4, "sha256": hashlib.sha256(b"keep").hexdigest(), "symlink": False},
                    {"path": "case-window-15/foo.json", "size": 5, "sha256": "d"*64, "symlink": False},
                ]
            }
            v2 = uut.validate(r, exp2, allow_missing=["case-window-15"])
            self.assertTrue(v2["ok"])

    def test_allowlist_does_not_hide_changed(self):
        with tempfile.TemporaryDirectory() as td:
            r = Path(td)
            write(r, "a.txt", b"orig")
            exp = {
                "schema": uut.SCHEMA,
                "files": [
                    {"path": "a.txt", "size": 4, "sha256": hashlib.sha256(b"different").hexdigest(), "symlink": False},
                ]
            }
            v = uut.validate(r, exp, allow_missing=["a.txt"])
            # changed file must still fail even if allowlisted (allowlist only for missing)
            self.assertFalse(v["ok"])
            self.assertEqual(len(v["changed"]), 1)

    def test_empty_root(self):
        with tempfile.TemporaryDirectory() as td:
            r = Path(td)
            m = uut.build_manifest(r)
            self.assertEqual(m["files"], [])
            self.assertTrue(uut.validate(r, m)["ok"])


if __name__ == "__main__":
    unittest.main()
