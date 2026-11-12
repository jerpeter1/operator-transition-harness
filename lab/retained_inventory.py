"""Build a bounded retained-hardware inventory from supplied observations.

This module deliberately performs no I/O. Callers must collect and normalize
the live facts elsewhere; this function only validates those facts and emits a
credential-free plan plus a detached receipt.

Observation schema (per integer node index): ``name``, ``uuid``, ``hostname``,
``mac``, ``bridge``, ``vcpus``, ``memory_mib``, ``cpu_profile``, ``state``
(must be ``shut off``), ``autostart_enabled`` (must be false), ``paths`` with
``disk_path``, ``nvram_path``, ``serial_log``, ``media_path``, and ``disk``
with ``format``, ``virtual_size_bytes``, ``actual_size_bytes``, ``serial``;
also ``nvram_sha256`` and ``xml_sha256``. ``offline_guests`` must name the
three old ostest guests and ``all_off`` must be true. Boot receipts are
``{index: {"booted": bool, "current_plan_sha256": hex_digest}}`` for all
three indices. Hashes are evidence supplied by a read-only collector, not
proof of actual use by this module. CPU profiles are supplied separately as
trusted canonical CPU XML or SHA-256 values because source plans do not carry
CPU XML.
"""

from __future__ import annotations

import copy
import datetime as dt
import hashlib
import ipaddress
import json
import re
from collections.abc import Mapping


NODE_COUNT = 3
DISK_SIZE_BYTES = 120 * 1024**3
OLD_GUESTS = ("ostest_master_0", "ostest_master_1", "ostest_master_2")
PATH_KEYS = ("disk_path", "nvram_path", "serial_log", "media_path")
HEX64 = re.compile(r"^[0-9a-f]{64}$")


class InventoryError(ValueError):
    """Raised when supplied inventory facts do not form a safe binding."""


def canonical_sha256(value: object) -> str:
    """Return the SHA-256 of canonical JSON for a JSON-compatible value."""
    try:
        encoded = json.dumps(value, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise InventoryError("value is not canonical-JSON serializable") from exc
    return hashlib.sha256(encoded).hexdigest()


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise InventoryError(message)


def _digest(value: object, field: str) -> str:
    _require(isinstance(value, str) and HEX64.fullmatch(value) is not None,
             f"{field} must be a lowercase SHA-256 hex digest")
    return value


def _node_list(plan: Mapping, field: str) -> list:
    nodes = plan.get("nodes")
    _require(isinstance(nodes, list) and len(nodes) == NODE_COUNT,
             f"{field} must contain exactly three nodes")
    return nodes


def _identity(node: Mapping, bridge: object, label: str) -> tuple:
    fields = ("name", "uuid", "hostname", "mac", "ip", "vcpus", "memory_mib")
    for field in fields:
        _require(field in node and node[field] is not None,
                 f"{label} is missing {field}")
    _require(isinstance(node["vcpus"], int) and not isinstance(node["vcpus"], bool),
             f"{label} vcpus must be an integer")
    _require(isinstance(node["memory_mib"], int) and not isinstance(node["memory_mib"], bool),
             f"{label} memory_mib must be an integer")
    _require(isinstance(node["ip"], str), f"{label} ip must be a string")
    try:
        ipaddress.IPv4Address(node["ip"])
    except ipaddress.AddressValueError as exc:
        raise InventoryError(f"{label} ip must be a valid IPv4 address") from exc
    return tuple(node[field] for field in fields) + (bridge,)


def _strict_index_map(value: object, field: str) -> dict:
    _require(isinstance(value, Mapping), f"{field} must be a mapping")
    # Reject string keys instead of silently normalizing "0" to 0.
    _require(all(type(key) is int for key in value) and set(value.keys()) == set(range(NODE_COUNT)),
             f"{field} must contain exactly integer indices 0, 1, and 2")
    return dict(value)


def build_inventory(*, initial_plan: Mapping, current_plan: Mapping,
                    domain_observations: Mapping, current_boot_receipts: Mapping,
                    trusted_cpu_profiles: Mapping, now_utc: dt.datetime) -> tuple[dict, dict]:
    """Validate supplied evidence and return ``(credential_free_plan, receipt)``.

    The initial plan is the trusted Nov 11 identity and network plan. The
    current plan supplies the new resource paths for guests with a verified
    boot receipt; an unbooted guest binds to its old resource paths from
    ``retained_bindings``. The output contains no source-plan extras, avoiding
    accidental copying of pull secrets, keys, or other credentials.
    """
    _require(isinstance(initial_plan, Mapping) and isinstance(current_plan, Mapping),
             "plans must be mappings")
    _require(isinstance(now_utc, dt.datetime) and now_utc.tzinfo is not None and
             now_utc.utcoffset() == dt.timedelta(0), "now_utc must be timezone-aware UTC")
    initial_nodes = _node_list(initial_plan, "initial_plan")
    current_nodes = _node_list(current_plan, "current_plan")
    trusted_cpus = _strict_index_map(trusted_cpu_profiles, "trusted_cpu_profiles")
    _require(all(isinstance(value, str) and
                 (value.strip().startswith("<cpu") or HEX64.fullmatch(value) is not None)
                 for value in trusted_cpus.values()),
             "trusted CPU profiles must be nonempty canonical XML or SHA-256 strings")
    bindings = current_plan.get("retained_bindings")
    _require(isinstance(bindings, list) and len(bindings) == NODE_COUNT,
             "current_plan must contain exactly three retained_bindings")
    bridge = initial_plan.get("bridge")
    _require(isinstance(bridge, str) and bridge and current_plan.get("bridge") == bridge,
             "bridge identity changed")
    shared_network_fields = ("cluster", "base_domain", "machine_cidr", "cluster_cidr",
                             "service_cidr", "network", "bridge", "gateway")
    for field in shared_network_fields:
        if field in initial_plan and field in current_plan:
            _require(initial_plan[field] == current_plan[field],
                     f"shared network binding {field} changed")

    identities = []
    for index, (initial, current) in enumerate(zip(initial_nodes, current_nodes)):
        _require(isinstance(initial, Mapping) and isinstance(current, Mapping) and
                 isinstance(bindings[index], Mapping), f"node {index} plan entries must be mappings")
        before = _identity(initial, bridge, f"initial node {index}")
        after = _identity(current, current_plan["bridge"], f"current node {index}")
        _require(before == after, f"node {index} trusted identity or hardware profile changed")
        _require(all(node.get("cpu_profile", trusted_cpus[index]) == trusted_cpus[index]
                     for node in (initial, current)),
                 f"node {index} plan CPU profile differs from trusted CPU evidence")
        identities.append(before)
        _require(initial.get("disk_gib") == 120 and current.get("disk_gib") == 120,
                 f"node {index} plan disk geometry must be 120 GiB")

    plan_hash = canonical_sha256(current_plan)
    receipts = _strict_index_map(current_boot_receipts, "current_boot_receipts")
    boots = {}
    for index, receipt in receipts.items():
        _require(isinstance(receipt, Mapping), f"boot receipt {index} must be a mapping")
        booted = receipt.get("booted")
        _require(type(booted) is bool, f"boot receipt {index} booted must be a bool")
        _require(receipt.get("current_plan_sha256") == plan_hash,
                 f"boot receipt {index} is not bound to current_plan")
        boots[index] = booted

    _require(isinstance(domain_observations, Mapping), "domain_observations must be a mapping")
    observations = _strict_index_map({key: value for key, value in domain_observations.items()
                                      if type(key) is int}, "domain_observations")
    # This attempt has exactly nodes 0 and 1 booted and node 2 still unbooted.
    _require(boots == {0: True, 1: True, 2: False},
             "boot receipts must prove nodes 0 and 1 booted and node 2 unbooted")

    offline = domain_observations.get("offline_guests") if isinstance(domain_observations, Mapping) else None
    _require(isinstance(offline, Mapping) and set(offline) == set(OLD_GUESTS) and
             all(type(offline[name]) is bool and offline[name] is True for name in OLD_GUESTS),
             "all three old ostest guests must be observed off")
    _require(type(domain_observations.get("all_off")) is bool and
             domain_observations["all_off"] is True,
             "all six guests must be observed off")

    output_nodes = []
    node_proofs = []
    for index, (initial, current, binding) in enumerate(zip(initial_nodes, current_nodes, bindings)):
        observation = observations[index]
        _require(isinstance(observation, Mapping), f"domain observation {index} must be a mapping")
        expected_identity = identities[index]
        observed_identity = tuple(observation.get(key) for key in
                                  ("name", "uuid", "hostname", "mac", "ip", "vcpus", "memory_mib")) + (observation.get("bridge"),)
        _require(observed_identity == expected_identity,
                 f"node {index} observed identity or hardware profile mismatch")
        _require(observation.get("cpu_profile") == trusted_cpus[index],
                 f"node {index} observed CPU profile differs from trusted CPU evidence")
        _require(observation.get("state") == "shut off" and
                 type(observation.get("autostart_enabled")) is bool and
                 observation["autostart_enabled"] is False,
                 f"node {index} must be off with autostart disabled")

        paths = observation.get("paths")
        _require(isinstance(paths, Mapping) and all(isinstance(paths.get(k), str) and paths[k]
                                                   for k in PATH_KEYS),
                 f"node {index} must provide all four observed paths")
        if boots[index]:
            selected = {key: current.get(key) for key in PATH_KEYS}
        else:
            selected = {"disk_path": binding.get("old_root_disk"),
                        "nvram_path": binding.get("old_nvram"),
                        "serial_log": binding.get("old_serial_log"),
                        "media_path": binding.get("old_media")}
        _require(all(isinstance(selected.get(k), str) and selected[k] for k in PATH_KEYS),
                 f"node {index} selected generation paths are incomplete")
        _require(dict((key, paths[key]) for key in PATH_KEYS) == selected,
                 f"node {index} observed paths do not match its boot-generation binding")

        disk = observation.get("disk")
        _require(isinstance(disk, Mapping) and disk.get("format") == "qcow2" and
                 type(disk.get("virtual_size_bytes")) is int and
                 disk["virtual_size_bytes"] == DISK_SIZE_BYTES and
                 type(disk.get("actual_size_bytes")) is int and disk["actual_size_bytes"] >= 0,
                 f"node {index} disk must be qcow2, exactly 120 GiB, with nonnegative actual size")
        trusted_serials = {initial.get("disk_serial"), current.get("disk_serial"),
                           binding.get("guest_disk_serial")}
        trusted_serials.discard(None)
        _require(len(trusted_serials) <= 1, f"node {index} trusted disk serial bindings disagree")
        trusted_serial = next(iter(trusted_serials), None)
        _require(disk.get("serial") == trusted_serial,
                 f"node {index} observed disk serial does not match trusted binding")

        nvram_hash = _digest(observation.get("nvram_sha256"), f"node {index} nvram_sha256")
        xml_hash = _digest(observation.get("xml_sha256"), f"node {index} xml_sha256")
        old_nvram_hash = binding.get("old_nvram_sha256")
        if not boots[index] and old_nvram_hash is not None:
            _require(nvram_hash == _digest(old_nvram_hash, f"node {index} old_nvram_sha256"),
                     f"node {index} retained NVRAM hash changed")

        output_node = {key: copy.deepcopy(initial[key]) for key in
                       ("name", "uuid", "hostname", "mac", "ip", "vcpus", "memory_mib", "disk_gib")}
        output_node["cpu_profile"] = copy.deepcopy(trusted_cpus[index])
        output_node.update(copy.deepcopy(selected))
        output_nodes.append(output_node)
        node_proofs.append({"index": index, "booted_from_current_plan": boots[index],
                            "paths": copy.deepcopy(selected), "xml_sha256": xml_hash,
                            "nvram_sha256": nvram_hash, "disk_format": "qcow2",
                            "disk_virtual_size_bytes": DISK_SIZE_BYTES,
                            "disk_actual_size_bytes": disk["actual_size_bytes"],
                            "disk_serial": trusted_serial, "state": "shut off",
                            "autostart_enabled": False})

    output = {key: copy.deepcopy(initial_plan[key]) for key in
              ("cluster", "base_domain", "machine_cidr", "cluster_cidr", "service_cidr",
               "network", "bridge", "gateway")
              if key in initial_plan}
    output["nodes"] = output_nodes
    timestamp = now_utc.isoformat().replace("+00:00", "Z")
    inventory = {"schema": "retained-inventory-v1", "observed_utc": timestamp,
                 "initial_plan_sha256": canonical_sha256(initial_plan),
                 "current_plan_sha256": plan_hash, "all_six_guests_off": True,
                 "old_ostest_guests_off": list(OLD_GUESTS), "nodes": node_proofs}
    output["retained_inventory"] = inventory
    receipt = {"schema": "retained-inventory-receipt-v1", "observed_utc": timestamp,
               "inventory_sha256": canonical_sha256(inventory),
               "output_plan_sha256": canonical_sha256(output),
               "initial_plan_sha256": inventory["initial_plan_sha256"],
               "current_plan_sha256": plan_hash}
    return output, receipt
