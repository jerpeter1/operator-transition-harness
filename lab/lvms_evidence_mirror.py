#!/usr/bin/env python3
"""Offline evidence mirror / chain validator for the LVMS run.

No cloud, SSH, or subprocess side effects.  Generates a deterministic
manifest for a supplied evidence root (relative POSIX path, size, SHA-256,
symlink state), validates exact file sets and hashes, rejects path escapes
and symlinks, detects missing/extra/changed files, and supports an explicit
allowlist for known-missing Window15-Window18 receipt gaps.

Manifest schema: lvms-evidence-mirror-v1
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

SCHEMA = "lvms-evidence-mirror-v1"
DEFAULT_EXCLUDED_DIRECTORIES = frozenset({"__pycache__", ".pytest_cache", ".git"})
DEFAULT_EXCLUDED_FILE_NAMES = frozenset({".DS_Store"})
DEFAULT_EXCLUDED_SUFFIXES = frozenset({".pyc"})
# Explicit allowlist candidates documented in CURRENT-STATE.md gap:
KNOWN_GAP_ALLOWLIST = frozenset({
    "lvms03-window18-outcome.json",
    "case-window-18/lvms-final-ha-stop-window18-v3-result.json",
    "case-window-15",
    "case-window-16",
    "case-window-17",
    "case-window-18",
    "lvms-window15-authorization.sha256",
    "lvms-window16-authorization.sha256",
    "lvms-window17-authorization.sha256",
    "lvms-window18-authorization.sha256",
})

_HASH_RE = re.compile(r"^[0-9a-f]{64}$")


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _is_safe_rel_posix(path_str: str) -> bool:
    # Reject absolute, backslash, .. segments, empty, or "." components that escape.
    if not path_str or path_str.startswith("/") or "\\" in path_str:
        return False
    parts = path_str.split("/")
    for p in parts:
        if p in ("", ".", ".."):
            return False
    # Also reject any residual ".." after normalisation
    if ".." in path_str:
        return False
    return True


@dataclass(frozen=True)
class ManifestEntry:
    path: str  # posix relative
    size: int
    sha256: str
    symlink: bool = False

    def to_dict(self):
        return {"path": self.path, "size": self.size, "sha256": self.sha256, "symlink": self.symlink}


def _excluded(rel: str, name: str, is_dir: bool) -> bool:
    if is_dir and name in DEFAULT_EXCLUDED_DIRECTORIES:
        return True
    if not is_dir and (name in DEFAULT_EXCLUDED_FILE_NAMES or Path(name).suffix in DEFAULT_EXCLUDED_SUFFIXES):
        return True
    return False


def build_manifest(evidence_root: Path) -> dict:
    """Walk evidence_root, return deterministic deterministic manifest dict.

    Generated caches (``__pycache__``, pytest caches, bytecode, and Finder
    metadata) are excluded explicitly and recorded in the manifest.  Symlink
    entries are recorded as violations rather than followed.
    """
    root = Path(evidence_root)
    if not root.is_dir():
        raise ValueError(f"evidence root is not a directory: {root}")
    # Resolve root once to detect escapes via symlink traversal
    root_resolved = root.resolve()

    entries: list[ManifestEntry] = []
    # Walk deterministically sorted
    for dirpath, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        dirnames.sort()
        filenames.sort()
        cur = Path(dirpath)
        # Detect symlink dirs: os.walk with followlinks=False already won't descend,
        # but we record a violation entry if dir itself is symlink
        # Check each dir entry for symlink
        # We need to inspect dirnames list items that are symlinks and record + prune
        for d in list(dirnames):
            p = cur / d
            rel = p.relative_to(root).as_posix()
            if _excluded(rel, d, True):
                dirnames.remove(d)
                continue
            if p.is_symlink():
                entries.append(ManifestEntry(path=rel, size=0, sha256="", symlink=True))
                dirnames.remove(d)  # don't descend

        for fname in filenames:
            p = cur / fname
            rel = p.relative_to(root).as_posix()
            if _excluded(rel, fname, False):
                continue
            if p.is_symlink():
                # Record symlink file as violation entry
                entries.append(ManifestEntry(path=rel, size=0, sha256="", symlink=True))
                continue
            # Ensure file is inside resolved root (defend against symlink parent trick)
            try:
                # lstat already confirmed not symlink; check resolved parent inside root
                resolved = p.resolve()
                # commonpath check
                if os.path.commonpath([str(root_resolved), str(resolved)]) != str(root_resolved):
                    entries.append(ManifestEntry(path=rel, size=0, sha256="", symlink=True))
                    continue
            except Exception:
                pass
            st = p.stat()
            entries.append(ManifestEntry(path=rel, size=st.st_size, sha256=_sha256_file(p), symlink=False))

    entries.sort(key=lambda e: e.path)
    manifest = {
        "schema": SCHEMA,
        "excluded_directories": sorted(DEFAULT_EXCLUDED_DIRECTORIES),
        "excluded_file_names": sorted(DEFAULT_EXCLUDED_FILE_NAMES),
        "excluded_suffixes": sorted(DEFAULT_EXCLUDED_SUFFIXES),
        "files": [e.to_dict() for e in entries],
        "file_count": len(entries),
        "total_bytes": sum(e.size for e in entries if not e.symlink),
    }
    # Deterministic manifest hash (over canonical JSON of files array)
    manifest["manifest_sha256"] = hashlib.sha256(
        json.dumps(manifest["files"], sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return manifest


def manifest_to_bytes(manifest: dict) -> bytes:
    return json.dumps(manifest, sort_keys=True, separators=(",", ":"), allow_nan=False).encode() + b"\n"


def save_manifest(manifest: dict, dest: Path) -> None:
    dest.write_bytes(manifest_to_bytes(manifest))


def load_manifest(path: Path) -> dict:
    data = json.loads(Path(path).read_bytes())
    if data.get("schema") != SCHEMA:
        raise ValueError(f"unexpected manifest schema: {data.get('schema')}")
    if not isinstance(data.get("files"), list):
        raise ValueError("manifest files must be a list")
    expected_hash = hashlib.sha256(
        json.dumps(data["files"], sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    if data.get("manifest_sha256") != expected_hash:
        raise ValueError("manifest_sha256 does not match its files array")
    return data


def _allowlisted(path: str, allowlist: Iterable[str]) -> bool:
    if allowlist is None:
        return False
    for a in allowlist:
        if a.endswith("/*"):
            if path == a[:-2] or path.startswith(a[:-2] + "/"):
                return True
        elif path == a or path.startswith(a + "/"):
            # also treat directory allowlist as prefix
            return True
    return False


def validate(
    evidence_root: Path,
    expected_manifest: dict,
    allow_missing: Iterable[str] | None = None,
    strict_symlinks: bool = True,
) -> dict:
    """Validate live evidence_root against expected_manifest.

    Returns dict with keys:
      ok, missing, extra, changed, symlink_violations, path_escape_violations,
      allowed_missing (subset of missing that was allowlisted)
    ok is True only if no non-allowed violations remain.
    """
    allow_missing = set(allow_missing or [])
    # Validate manifest safety first
    path_escape_violations: list[str] = []
    expected_by_path: dict[str, dict] = {}
    for ent in expected_manifest.get("files", []):
        p = ent.get("path", "")
        if not isinstance(p, str) or not _is_safe_rel_posix(p):
            path_escape_violations.append(p)
            continue
        if p in expected_by_path:
            path_escape_violations.append(f"duplicate:{p}")
            continue
        expected_by_path[p] = ent
        # also validate hash shape if not symlink
        if not ent.get("symlink"):
            sha = ent.get("sha256", "")
            if not isinstance(sha, str) or not _HASH_RE.match(sha):
                path_escape_violations.append(f"bad-hash:{p}")

    if path_escape_violations:
        return {
            "ok": False,
            "missing": [],
            "extra": [],
            "changed": [],
            "symlink_violations": [],
            "path_escape_violations": path_escape_violations,
            "allowed_missing": [],
        }

    live_manifest = build_manifest(evidence_root)
    live_by_path = {e["path"]: e for e in live_manifest["files"]}

    # Live symlink/path-escape violations
    symlink_violations = [e["path"] for e in live_manifest["files"] if e["symlink"]]
    # Also any live path failing safety (should not happen since we generate from FS, but check)
    live_path_escapes = [p for p in live_by_path if not _is_safe_rel_posix(p)]

    missing: list[str] = []
    changed: list[dict] = []
    for path, exp in expected_by_path.items():
        live = live_by_path.get(path)
        if live is None:
            missing.append(path)
        else:
            # live symlink already flagged; treat as changed too if expected was regular
            if live["symlink"] != exp.get("symlink", False):
                changed.append({"path": path, "reason": "symlink_state_changed", "expected": exp, "actual": live})
            elif live["symlink"]:
                continue  # both symlink - not expected but pass
            elif live["size"] != exp["size"] or live["sha256"] != exp["sha256"]:
                changed.append({"path": path, "reason": "hash_or_size_mismatch", "expected": exp, "actual": live})

    extra = [p for p in live_by_path if p not in expected_by_path and p not in symlink_violations]

    allowed_missing: list[str] = []
    disallowed_missing: list[str] = []
    for m in missing:
        if _allowlisted(m, allow_missing):
            allowed_missing.append(m)
        else:
            disallowed_missing.append(m)

    ok = not disallowed_missing and not extra and not changed and not symlink_violations and not live_path_escapes and not path_escape_violations
    # strict_symlinks: if True, any symlink is failure; if False, symlinks only fail if not allowlisted (not used)
    if strict_symlinks and symlink_violations:
        ok = False

    return {
        "ok": ok,
        "missing": missing,
        "extra": extra,
        "changed": changed,
        "symlink_violations": symlink_violations,
        "path_escape_violations": path_escape_violations + live_path_escapes,
        "allowed_missing": allowed_missing,
        "disallowed_missing": disallowed_missing,
        "live_manifest": live_manifest,
    }


# Convenience for window gaps: helper to create allowlist from known set
def default_window_gap_allowlist() -> set[str]:
    return set(KNOWN_GAP_ALLOWLIST)
