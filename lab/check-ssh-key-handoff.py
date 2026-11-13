#!/usr/bin/env python3
"""Validate an offline SSH host-key capture and write a private handoff bundle.

This tool never contacts a host, reads private keys, approves CSRs, or changes
trust. It validates evidence collected elsewhere and emits only public host keys
plus an allowlisted, private evidence summary.
"""
import argparse
import base64
import binascii
import hashlib
import json
import os
from pathlib import Path
import re
import sys


NAMES = ("master-1", "master-2")
EXPECTED_FIELDS = {"name", "domain", "uuid", "disk"}
OBSERVED_REQUIRED_FIELDS = {
    "name", "domain", "uuid", "disk", "state_before", "state_after",
    "read_only", "mount_options", "capture_exit", "disk_stat_before",
    "disk_stat_after", "public_key",
}
PRIVATE_KEY_MARKER = re.compile(
    r"-----BEGIN [^-\r\n]*PRIVATE KEY-----|OPENSSH PRIVATE KEY",
    re.IGNORECASE,
)
SCOPE = "Offline public SSH host-key handoff only; does not authorize CSR approval."


class ValidationError(Exception):
    """Input evidence failed a handoff validation guard."""


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValidationError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _load_json(path, label):
    try:
        with Path(path).open("r", encoding="utf-8") as stream:
            return json.load(stream, object_pairs_hook=_unique_object)
    except ValidationError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValidationError(f"unable to read {label} JSON") from exc


def _nonempty_string(value, label):
    if not isinstance(value, str) or not value or value != value.strip():
        raise ValidationError(f"{label} must be a nonempty trimmed string")
    if any(ord(char) < 32 for char in value):
        raise ValidationError(f"{label} contains a control character")
    return value


def _node_list(document, label):
    if not isinstance(document, dict) or not isinstance(document.get("nodes"), list):
        raise ValidationError(f"{label} must be an object containing a nodes array")
    nodes = document["nodes"]
    if len(nodes) != 2 or any(not isinstance(node, dict) for node in nodes):
        raise ValidationError(f"{label} must contain exactly two node objects")
    by_name = {}
    for node in nodes:
        name = node.get("name")
        if not isinstance(name, str) or name not in NAMES:
            raise ValidationError(f"{label} contains an unexpected node name")
        if name in by_name:
            raise ValidationError(f"{label} contains duplicate node names")
        by_name[name] = node
    if set(by_name) != set(NAMES):
        raise ValidationError(f"{label} must contain master-1 and master-2")
    return by_name


def _validate_expected(document):
    by_name = _node_list(document, "expected")
    identities = {}
    for name in NAMES:
        node = by_name[name]
        if set(node) != EXPECTED_FIELDS:
            raise ValidationError(f"expected {name} must contain only name/domain/uuid/disk")
        identities[name] = {
            field: _nonempty_string(node[field], f"expected {name} {field}")
            for field in ("name", "domain", "uuid", "disk")
        }
    for field in ("domain", "uuid", "disk"):
        if len({identities[name][field] for name in NAMES}) != 2:
            raise ValidationError(f"expected {field} values must be distinct")
    return identities


def _parse_public_key(value, name):
    if not isinstance(value, str) or not value:
        raise ValidationError(f"{name} public_key must be a nonempty string")
    if PRIVATE_KEY_MARKER.search(value):
        raise ValidationError(f"{name} capture contains private-key text")

    effective_lines = []
    for raw_line in value.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        effective_lines.append(line)
    if len(effective_lines) != 1:
        raise ValidationError(f"{name} must contain exactly one public-key line")

    fields = effective_lines[0].split()
    if len(fields) < 2 or fields[0] != "ssh-ed25519":
        raise ValidationError(f"{name} public key must be ssh-ed25519")
    encoded = fields[1]
    try:
        blob = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValidationError(f"{name} public key has invalid base64") from exc

    # RFC 4251 strings are a 32-bit big-endian length followed by that many bytes.
    def read_string(data, offset):
        if len(data) - offset < 4:
            raise ValueError("truncated SSH string length")
        length = int.from_bytes(data[offset:offset + 4], "big")
        start = offset + 4
        end = start + length
        if end > len(data):
            raise ValueError("truncated SSH string")
        return data[start:end], end

    try:
        algorithm, offset = read_string(blob, 0)
        key, offset = read_string(blob, offset)
    except ValueError as exc:
        raise ValidationError(f"{name} public key has malformed SSH blob") from exc
    if offset != len(blob):
        raise ValidationError(f"{name} public key SSH blob has trailing bytes")
    if algorithm != b"ssh-ed25519" or len(key) != 32:
        raise ValidationError(f"{name} public key SSH blob is not a valid Ed25519 key")

    canonical = f"ssh-ed25519 {encoded}"
    fingerprint = "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode("ascii").rstrip("=")
    return canonical, encoded, fingerprint


def validate(expected_document, observed_document):
    expected = _validate_expected(expected_document)
    observed = _node_list(observed_document, "observed")
    result_nodes = []
    fingerprints = set()
    for name in NAMES:
        node = observed[name]
        for field in OBSERVED_REQUIRED_FIELDS:
            if field not in node:
                raise ValidationError(f"observed {name} is missing {field}")
        identity = {field: node.get(field) for field in EXPECTED_FIELDS}
        for field, value in identity.items():
            _nonempty_string(value, f"observed {name} {field}")
            if value != expected[name][field]:
                raise ValidationError(f"observed {name} {field} does not match expected identity")

        if node["state_before"] != "shut off" or node["state_after"] != "shut off":
            raise ValidationError(f"observed {name} disk was not shut off before and after capture")
        if node["read_only"] is not True:
            raise ValidationError(f"observed {name} capture was not read-only")
        if node["mount_options"] != "ro,norecovery":
            raise ValidationError(f"observed {name} mount options must be ro,norecovery")
        if type(node["capture_exit"]) is not int or node["capture_exit"] != 0:
            raise ValidationError(f"observed {name} capture did not exit successfully")
        before = node["disk_stat_before"]
        after = node["disk_stat_after"]
        if not isinstance(before, dict) or not isinstance(after, dict) or before != after:
            raise ValidationError(f"observed {name} disk metadata changed during capture")
        if set(before) != {"size", "mtime", "inode"} or any(
            type(before[field]) is not int or before[field] <= 0
            for field in ("size", "mtime", "inode")
        ):
            raise ValidationError(f"observed {name} disk metadata must have positive size/mtime/inode integers")

        canonical, encoded, fingerprint = _parse_public_key(node["public_key"], name)
        if fingerprint in fingerprints:
            raise ValidationError("guest host keys must be distinct")
        fingerprints.add(fingerprint)
        result_nodes.append({
            **identity,
            "state_before": node["state_before"],
            "state_after": node["state_after"],
            "read_only": True,
            "mount_options": "ro,norecovery",
            "capture_exit": 0,
            "disk_stat_before": before,
            "disk_stat_after": after,
            "host_key_algorithm": "ssh-ed25519",
            "host_key_fingerprint": fingerprint,
            "public_key": canonical,
            "known_hosts_entry": f"{name} ssh-ed25519 {encoded}",
        })
    return {"scope": SCOPE, "nodes": result_nodes}


def _write_new_file(path, content):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(path, flags, 0o600)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(path, 0o600)
    except BaseException:
        try:
            path.unlink()
        except OSError:
            pass
        raise


def write_bundle(output_dir, handoff):
    output_dir = Path(output_dir)
    output_dir.mkdir(mode=0o700, parents=False, exist_ok=False)
    os.chmod(output_dir, 0o700)
    known_hosts = "\n".join(node["known_hosts_entry"] for node in handoff["nodes"]) + "\n"
    summary = {"scope": handoff["scope"], "nodes": handoff["nodes"]}
    created = []
    try:
        known_hosts_path = output_dir / "known_hosts"
        _write_new_file(known_hosts_path, known_hosts)
        created.append(known_hosts_path)
        summary_path = output_dir / "sanitized-handoff.json"
        _write_new_file(
            summary_path,
            json.dumps(summary, sort_keys=True, indent=2) + "\n",
        )
        created.append(summary_path)
    except BaseException:
        # Do not leave a partial handoff that could be mistaken for a valid one.
        for path in created:
            try:
                path.unlink()
            except FileNotFoundError:
                pass
        try:
            output_dir.rmdir()
        except OSError:
            pass
        raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected", required=True, help="private expected-identity JSON")
    parser.add_argument("--observed", required=True, help="private offline-capture JSON")
    parser.add_argument("--output-dir", required=True, help="new private output directory")
    args = parser.parse_args(argv)
    try:
        handoff = validate(_load_json(args.expected, "expected"), _load_json(args.observed, "observed"))
        write_bundle(args.output_dir, handoff)
    except (ValidationError, OSError) as exc:
        print(f"SSH key handoff rejected: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({"status": "validated", "output_dir": str(args.output_dir), "scope": SCOPE}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
