"""Verify and consume a human-signed approval for one exact live plan.

There is no approval issuer or lab transport here. Deployment must provision
trusted signer pins and one durable, private claim directory outside caller
control; a workspace or per-invocation registry cannot establish uniqueness.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import time
from typing import Callable

from shared_operator_phases import Approval, Plan

NAMESPACE = "ocpedge-3187-live-window"
SCHEMA = "ocpedge-3187-live-approval-v1"
_MAX_SIGNED_BYTES = 16_384
_PRINCIPAL = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.@-]{0,127}\Z")
_SHA = re.compile(r"[0-9a-f]{64}\Z")


def approval_bytes(plan: Plan, *, principal: str, not_before: int, expires_at: int) -> bytes:
    """Build exact bytes for the approver to inspect and sign independently."""
    plan.validate()
    if (plan.mode != "live" or not isinstance(principal, str) or not _PRINCIPAL.fullmatch(principal)
            or type(not_before) is not int or type(expires_at) is not int or not_before < 0
            or not plan.window_seconds <= expires_at - not_before <= 86_400):
        raise ValueError("invalid live approval scope, signer or validity interval")
    return (json.dumps({"schema": SCHEMA, "issue": "OCPEDGE-3187", "principal": principal,
                        "not_before": not_before, "expires_at": expires_at, "plan_sha256": plan.digest,
                        "attempt_id": plan.attempt_id, "execution_plan": asdict(plan)}, sort_keys=True, separators=(",", ":")) + "\n").encode()


@dataclass(frozen=True)
class Signer:
    """Trusted deployment settings, never drawn from the approval payload."""
    principal: str
    allowed_signers: Path
    allowed_signers_sha256: str
    verifier: Path = Path("/usr/bin/ssh-keygen")

    def verify(self, message: bytes, signature: bytes) -> bool:
        if (not _PRINCIPAL.fullmatch(self.principal) or not self.allowed_signers.is_absolute()
                or not _SHA.fullmatch(self.allowed_signers_sha256) or not self.verifier.is_absolute()
                or not 0 < len(signature) <= _MAX_SIGNED_BYTES):
            return False
        try:
            # Verify using the pinned bytes, not a symlink/raceable source path.
            with self.allowed_signers.open("rb") as source:
                signers = source.read(_MAX_SIGNED_BYTES + 1)
            if not 0 < len(signers) <= _MAX_SIGNED_BYTES or hashlib.sha256(signers).hexdigest() != self.allowed_signers_sha256:
                return False
            with tempfile.TemporaryDirectory(prefix="ocpedge-signature-") as work:
                signers_path = Path(work) / "allowed-signers"
                signature_path = Path(work) / "approval.sig"
                signers_path.write_bytes(signers)
                signature_path.write_bytes(signature)
                result = subprocess.run(
                    [str(self.verifier), "-Y", "verify", "-f", str(signers_path), "-I", self.principal,
                     "-n", NAMESPACE, "-s", str(signature_path)],
                    input=message, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                    timeout=5, check=False,
                )
                return result.returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False


def _claim(directory: Path, attempt_id: str, payload_digest: str) -> bool:
    """One durable, fail-closed claim per attempt, including after process exit."""
    if not directory.is_absolute():
        return False
    dir_fd = None
    try:
        dir_fd = os.open(directory, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        info = os.fstat(dir_fd)
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o700:
            return False
        key = hashlib.sha256(attempt_id.encode()).hexdigest() + ".used"
        file_fd = os.open(key, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=dir_fd)
        with os.fdopen(file_fd, "wb") as entry:
            entry.write((payload_digest + "\n").encode())
            entry.flush()
            os.fsync(entry.fileno())
        os.fsync(dir_fd)
        return True
    except OSError:
        # An already-created marker is intentionally never removed, even on an
        # uncertain write. Retry requires a new attempt and explicit approval.
        return False
    finally:
        if dir_fd is not None:
            os.close(dir_fd)


@dataclass(frozen=True)
class SignedApproval:
    message: bytes
    signature: bytes
    signer: Signer
    claim_directory: Path
    wall_clock: Callable[[], float] = time.time

    def consume(self, plan: Plan, now: float) -> Approval | None:
        """Implements the shared sequencer's trusted ConsumeApproval port."""
        if (not isinstance(self.message, bytes) or not 0 < len(self.message) <= _MAX_SIGNED_BYTES
                or not isinstance(self.signature, bytes) or not 0 < len(self.signature) <= _MAX_SIGNED_BYTES
                or type(now) not in (int, float) or not math.isfinite(now)):
            return None
        try:
            parsed = json.loads(self.message)
            not_before, expires_at = parsed["not_before"], parsed["expires_at"]
            expected = approval_bytes(plan, principal=self.signer.principal, not_before=not_before, expires_at=expires_at)
        except (ValueError, TypeError, KeyError, RecursionError):
            return None
        # Exact bytes also reject extra fields, duplicate keys and alternate encodings.
        if self.message != expected or not not_before <= now <= expires_at - plan.window_seconds:
            return None
        if not self.signer.verify(self.message, self.signature):
            return None
        verified_at = self.wall_clock()
        if (type(verified_at) not in (int, float) or not math.isfinite(verified_at)
                or not now <= verified_at <= expires_at - plan.window_seconds):
            return None
        if not _claim(self.claim_directory, plan.attempt_id, hashlib.sha256(self.message).hexdigest()):
            return None
        claimed_at = self.wall_clock()
        if (type(claimed_at) not in (int, float) or not math.isfinite(claimed_at)
                or not verified_at <= claimed_at <= expires_at - plan.window_seconds):
            return None
        return Approval(plan.digest, plan.attempt_id, expires_at)
