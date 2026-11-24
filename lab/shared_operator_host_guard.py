"""Build deterministic, reviewed host programs from exact retained-lab pins."""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Mapping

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


def build_programs(policy: HostGuardPolicy) -> dict[str, bytes]:
    """No runtime action. The exact rendered bytes belong in a signed plan."""
    body = json.dumps(policy.payload(), sort_keys=True, separators=(",", ":"))
    source = Path(__file__).with_name("ocpedge_host_guard_program.py").read_text()
    return {
        phase: (f"exec /usr/bin/python3 - <<'OCPEDGE_HOST_GUARD'\n{source}\n"
                f"raise SystemExit(main(json.loads({body!r}), {phase!r}))\nOCPEDGE_HOST_GUARD\n").encode()
        for phase in ("preflight", "safe_stop")
    }
