"""Build deterministic, reviewed host programs from exact retained-lab pins."""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Mapping

import ocpedge_host_guard_program as guard
import shared_operator_lab_transport as transport


@dataclass(frozen=True)
class HostGuardPolicy:
    lab: transport.LabBinding
    may_run: tuple[str, ...]
    inactive_pins: Mapping[str, Mapping[str, str]]

    def payload(self) -> dict:
        self.lab.validate()
        if (not isinstance(self.may_run, tuple) or not self.may_run
                or not set(self.may_run) <= set(self.lab.guest_uuids) or len(set(self.may_run)) != len(self.may_run)
                or set(self.inactive_pins) != set(self.lab.guest_uuids)):
            raise ValueError("host power/configuration scope does not bind all retained guests")
        domains = {}
        for guest, pins in self.inactive_pins.items():
            if set(pins) != {"xml_sha256", "block_map_sha256"} or not all(
                transport._matches(transport._SHA, digest) for digest in pins.values()
            ):
                raise ValueError("each guest must bind both inactive XML and the block map")
            domains[guest] = dict(pins)
        return {"instance_id": self.lab.instance_id, "timer_sha256": self.lab.timer_sha256,
                "may_run": sorted(self.may_run), "domains": domains}


def pins_from_historical_receipt(raw: bytes, *, receipt_sha256: str, lab: transport.LabBinding) -> dict:
    """Import candidate pins from verified retained evidence, not a fresh host claim."""
    lab.validate()
    if transport._sha(raw) != receipt_sha256:
        raise ValueError("historical host receipt differs from independently supplied pin")
    snapshot = transport._json(raw)
    timer = snapshot["auto_stop_timer"]
    if timer.get("unit_sha256") != lab.timer_sha256 or timer.get("active") is not True:
        raise ValueError("historical timer source does not match the retained policy")
    pins = {}
    for name, row in snapshot["domains"].items():
        guest = row["uuid"]
        if guest in pins or row["state"] != "shut off":
            raise ValueError("historical domain identity is duplicate or not stopped")
        inactive = row["xml"]["inactive"]
        xml = inactive["xml"].encode()
        root = guard.ET.fromstring(xml)
        if (root.findtext("uuid", "").lower() != guest or root.findtext("name") != name
                or guard.sha(xml) != inactive["sha256"]):
            raise ValueError("historical inactive XML identity or hash differs")
        recorded = row["disk_sources"]
        pool_paths = {(disk["pool"], disk["volume"]): disk["path"] for disk in recorded if disk["type"] == "volume"}
        normalized = guard.disk_sources(xml, lambda pool, volume: pool_paths[(pool, volume)])
        if normalized != recorded:
            raise ValueError("historical disk map does not match retained inactive XML")
        pins[guest] = {"xml_sha256": guard.sha(xml), "block_map_sha256": guard.sha(guard.canonical(normalized))}
    if set(pins) != set(lab.guest_uuids):
        raise ValueError("historical receipt does not cover the exact retained domains")
    return pins


def build_programs(policy: HostGuardPolicy) -> dict[str, bytes]:
    """No runtime action. The exact rendered bytes belong in a signed plan."""
    body = json.dumps(policy.payload(), sort_keys=True, separators=(",", ":"))
    source = Path(__file__).with_name("ocpedge_host_guard_program.py").read_text()
    return {
        phase: (f"exec /usr/bin/python3 - <<'OCPEDGE_HOST_GUARD'\n{source}\n"
                f"raise SystemExit(main(json.loads({body!r}), {phase!r}))\nOCPEDGE_HOST_GUARD\n").encode()
        for phase in ("preflight", "safe_stop")
    }
