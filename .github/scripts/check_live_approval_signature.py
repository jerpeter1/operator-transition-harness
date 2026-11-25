#!/usr/bin/env python3
"""Real OpenSSH verification smoke with an isolated ephemeral test signer only."""
from dataclasses import replace
import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lab"))
import shared_operator_approval as auth
from shared_operator_phases import Plan


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="ocpedge-approval-test-") as work:
        root = Path(work)
        key = root / "ephemeral-test-key"
        message = root / "message"
        claims = root / "claims"
        claims.mkdir(mode=0o700)
        command = "/usr/bin/ssh-keygen"
        subprocess.run([command, "-q", "-t", "ed25519", "-N", "", "-f", str(key)], check=True, timeout=5)
        signer_principal = "fixture-approver@example.test"
        plan = Plan("live", "fixture-attempt-001", "synthetic-target", "a" * 64, "b" * 64,
                    ("VIRT-01", "LSTR-01"), "stop", 60, 10, 15)
        payload = auth.approval_bytes(plan, principal=signer_principal, not_before=100, expires_at=300)
        message.write_bytes(payload)
        subprocess.run([command, "-Y", "sign", "-f", str(key), "-n", auth.NAMESPACE, str(message)],
                       check=True, timeout=5, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        signers = root / "allowed_signers"
        signers.write_bytes(signer_principal.encode() + b" " + key.with_suffix(".pub").read_bytes())
        signer = auth.Signer(signer_principal, signers, hashlib.sha256(signers.read_bytes()).hexdigest())
        signature = message.with_suffix(".sig").read_bytes()
        signed = auth.SignedApproval(payload, signature, signer, claims, lambda: 110)
        changed = replace(plan, target="wrong-target")
        wrong_target = replace(signed, message=auth.approval_bytes(changed, principal=signer_principal,
                                                                   not_before=100, expires_at=300))
        if wrong_target.consume(changed, 110) is not None or any(claims.iterdir()):
            raise SystemExit("wrong-target signature passed or consumed the attempt")
        if signed.consume(plan, 110) is None or signed.consume(plan, 110) is not None:
            raise SystemExit("single-use valid approval failed verification smoke")
        print("Ephemeral OpenSSH fixture signature verified; wrong scope and replay rejected; no lab transport.")


if __name__ == "__main__":
    main()
