#!/usr/bin/env python3
"""Bind public SSH host keys from a trusted libvirt serial log to one domain UUID.

This utility is offline: it does not connect to SSH, libvirt, or a cluster, and
it writes only public keys. Existing trust is never rotated implicitly.
"""
import argparse
import base64
import binascii
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import uuid


BEGIN = "LAB_PUBLIC_SSH_HOSTKEY_BEGIN"
END = "LAB_PUBLIC_SSH_HOSTKEY_END"
ALGORITHMS = {"ssh-ed25519", "ssh-rsa", "ecdsa-sha2-nistp256"}
UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
ALIAS_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$")
METADATA = {"domain_uuid", "boot_id", "hostname"}


class ValidationError(Exception):
    """Serial evidence or requested binding failed validation."""


def _uuid(value, label):
    if not isinstance(value, str) or not UUID_RE.fullmatch(value):
        raise ValidationError(f"{label} must be a canonical UUID")
    try:
        return str(uuid.UUID(value))
    except ValueError as exc:
        raise ValidationError(f"{label} must be a valid UUID") from exc


def _alias(value):
    if not isinstance(value, str) or len(value) > 253 or not ALIAS_RE.fullmatch(value):
        raise ValidationError("alias must be a lowercase DNS hostname")
    return value


def _read_ssh_string(blob, offset):
    if len(blob) - offset < 4:
        raise ValueError("truncated length")
    size = int.from_bytes(blob[offset:offset + 4], "big")
    start = offset + 4
    end = start + size
    if end > len(blob):
        raise ValueError("truncated value")
    return blob[start:end], end


def _positive_mpint(value):
    if not value:
        return False
    if value[0] == 0:
        if len(value) == 1 or value[1] < 0x80:
            return False
    elif value[0] >= 0x80:
        return False
    return any(value)


def _validate_wire_key(algorithm, encoded):
    try:
        blob = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValidationError("public key has invalid base64") from exc
    if not blob or base64.b64encode(blob).decode("ascii") != encoded:
        raise ValidationError("public key base64 is not canonical")

    try:
        wire_algorithm, offset = _read_ssh_string(blob, 0)
        if wire_algorithm.decode("ascii") != algorithm:
            raise ValidationError("public key wire algorithm does not match its label")
        if algorithm == "ssh-ed25519":
            key, offset = _read_ssh_string(blob, offset)
            valid = len(key) == 32 and offset == len(blob)
        elif algorithm == "ssh-rsa":
            exponent, offset = _read_ssh_string(blob, offset)
            modulus, offset = _read_ssh_string(blob, offset)
            valid = (
                offset == len(blob)
                and _positive_mpint(exponent)
                and int.from_bytes(exponent, "big") > 1
                and _positive_mpint(modulus)
            )
        else:
            curve, offset = _read_ssh_string(blob, offset)
            point, offset = _read_ssh_string(blob, offset)
            valid = curve == b"nistp256" and len(point) == 65 and point[0] == 4 and offset == len(blob)
            if valid:
                p = 0xFFFFFFFF00000001000000000000000000000000FFFFFFFFFFFFFFFFFFFFFFFF
                b = 0x5AC635D8AA3A93E7B3EBBD55769886BC651D06B0CC53B0F63BCE3C3E27D2604B
                x = int.from_bytes(point[1:33], "big")
                y = int.from_bytes(point[33:65], "big")
                valid = x < p and y < p and (y * y - (x * x * x - 3 * x + b)) % p == 0
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValidationError("public key has malformed SSH wire data") from exc
    if not valid:
        raise ValidationError("public key has an invalid SSH wire value")
    fingerprint = "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode("ascii").rstrip("=")
    return blob, fingerprint


def _parse_key_line(line):
    if any(ord(char) < 32 or ord(char) == 127 for char in line):
        raise ValidationError("public key line contains control characters")
    fields = line.split()
    if len(fields) < 2:
        raise ValidationError("public key line is malformed")
    algorithm = fields[0]
    if algorithm not in ALGORITHMS:
        raise ValidationError("public key uses an unsupported algorithm")
    blob, fingerprint = _validate_wire_key(algorithm, fields[1])
    return {"algorithm": algorithm, "encoded": fields[1], "fingerprint": fingerprint, "blob": blob}


def _parse_block(lines):
    values = {}
    keys = {}
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        if any(ord(char) < 32 and char != "\t" for char in raw) or "\x7f" in raw:
            raise ValidationError("serial block contains control characters")
        if "=" in line and line.split("=", 1)[0] in METADATA:
            name, value = line.split("=", 1)
            if name in values or not value or value != value.strip() or any(c.isspace() for c in value):
                raise ValidationError("serial block has malformed or duplicate metadata")
            values[name] = value
            continue
        key = _parse_key_line(line)
        if key["algorithm"] in keys:
            raise ValidationError("serial block has duplicate key algorithms")
        keys[key["algorithm"]] = key

    if set(values) != METADATA:
        raise ValidationError("serial block is missing required boot metadata")
    domain_uuid = _uuid(values["domain_uuid"], "serial domain_uuid")
    boot_id = _uuid(values["boot_id"], "serial boot_id")
    hostname = values["hostname"]
    if not ALIAS_RE.fullmatch(hostname) or len(hostname) > 253:
        raise ValidationError("serial hostname is not a safe DNS hostname")
    if not keys:
        raise ValidationError("serial block contains no public host keys")
    return {"domain_uuid": domain_uuid, "boot_id": boot_id, "hostname": hostname, "keys": keys}


def latest_complete_block(text):
    if not isinstance(text, str):
        raise ValidationError("serial log must be text")
    blocks = []
    current = None
    for raw in text.splitlines():
        line = raw.strip()
        if line == BEGIN:
            if current is not None:
                raise ValidationError("serial log contains a nested incomplete host-key block")
            current = []
        elif line == END:
            if current is None:
                raise ValidationError("serial log contains an unmatched host-key block end")
            blocks.append(current)
            current = None
        elif current is not None:
            current.append(raw)
    if current is not None:
        raise ValidationError("serial log ends with an incomplete host-key block")
    if not blocks:
        raise ValidationError("serial log contains no complete public host-key block")
    return _parse_block(blocks[-1]), len(blocks)


def _known_hosts_content(alias, block):
    lines = [f"{alias} {algorithm} {key['encoded']}" for algorithm, key in sorted(block["keys"].items())]
    return "\n".join(lines) + "\n"


def _write_or_match(path, content):
    path = Path(path)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    try:
        descriptor = os.open(path, flags, 0o600)
    except FileExistsError:
        read_flags = os.O_RDONLY
        if hasattr(os, "O_NOFOLLOW"):
            read_flags |= os.O_NOFOLLOW
        try:
            with os.fdopen(os.open(path, read_flags), "r", encoding="ascii", newline="") as stream:
                info = os.fstat(stream.fileno())
                if not stat.S_ISREG(info.st_mode) or (info.st_mode & 0o777) != 0o600:
                    raise ValidationError("existing known_hosts must be a regular mode-0600 file")
                existing = stream.read()
        except ValidationError:
            raise
        except (OSError, UnicodeError) as exc:
            raise ValidationError("unable to safely inspect existing known_hosts") from exc
        if existing != content:
            raise ValidationError("existing known_hosts differs; refusing blind key rotation")
        return "identical"
    except OSError as exc:
        raise ValidationError("unable to create known_hosts safely") from exc

    try:
        with os.fdopen(descriptor, "w", encoding="ascii", newline="") as stream:
            os.fchmod(stream.fileno(), 0o600)
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        try:
            path.unlink()
        except OSError:
            pass
        raise
    return "written"


def bind(serial_text, expected_domain_uuid, alias):
    expected = _uuid(expected_domain_uuid, "expected domain UUID")
    safe_alias = _alias(alias)
    block, complete_count = latest_complete_block(serial_text)
    if block["domain_uuid"].lower() != expected.lower():
        raise ValidationError("latest complete serial block domain UUID does not match expected domain")
    return safe_alias, block, complete_count


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial-log", required=True, help="trusted per-domain hypervisor serial log")
    parser.add_argument("--expected-domain-uuid", required=True, help="expected libvirt domain UUID")
    parser.add_argument("--alias", required=True, help="safe lowercase DNS alias for known_hosts")
    parser.add_argument("--output-known-hosts", required=True, help="known_hosts path to create or verify")
    args = parser.parse_args(argv)

    try:
        try:
            serial_text = Path(args.serial_log).read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            raise ValidationError("unable to read trusted serial log") from exc
        alias, block, complete_count = bind(serial_text, args.expected_domain_uuid, args.alias)
        status = _write_or_match(args.output_known_hosts, _known_hosts_content(alias, block))
        receipt = {
            "status": status,
            "alias": alias,
            "domain_uuid": block["domain_uuid"],
            "boot_id": block["boot_id"],
            "hostname": block["hostname"],
            "complete_blocks_seen": complete_count,
            "keys": [
                {"algorithm": key["algorithm"], "fingerprint": key["fingerprint"]}
                for _, key in sorted(block["keys"].items())
            ],
        }
        print(json.dumps(receipt, sort_keys=True, separators=(",", ":")))
        return 0
    except ValidationError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
