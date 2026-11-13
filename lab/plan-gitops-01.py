#!/usr/bin/env python3
"""Read-only preparation assessment; never authorizes or mutates a cluster."""
import argparse
import datetime as dt
import json
import math
import os
from pathlib import Path
import re
import xml.etree.ElementTree as ET


def _exit_ok(capture):
    return isinstance(capture, dict) and type(capture.get('exit_code')) is int and capture['exit_code'] == 0


def _memory_mib(xml_memory):
    if xml_memory is None or not xml_memory.text or not xml_memory.text.strip():
        raise ValueError('SNO XML has no memory allocation')
    try:
        amount = int(xml_memory.text.strip())
    except ValueError as exc:
        raise ValueError('SNO XML memory allocation is malformed') from exc
    unit = xml_memory.get('unit', 'KiB')
    factors = {'KiB': 1 / 1024, 'MiB': 1, 'GiB': 1024, 'bytes': 1 / (1024 * 1024)}
    if amount <= 0 or unit not in factors:
        raise ValueError('SNO XML memory allocation has invalid value or unknown unit')
    return int(amount * factors[unit])


def _positive_number(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        raise ValueError(f'{field} must be a finite positive number')
    return value


def assess(inventory, plan, contract):
    if not all(isinstance(value, dict) for value in (inventory, plan, contract)):
        raise ValueError('inventory, plan, and contract must be JSON objects')
    memory_text = inventory.get('memory')
    if not isinstance(memory_text, str):
        raise ValueError('host memory capture is missing or malformed')
    memory_values = re.findall(r'^MemTotal:\s+(\d+)\s+kB\s*$', memory_text, re.MULTILINE)
    if len(memory_values) != 1:
        raise ValueError('host memory capture must contain exactly one valid MemTotal row')
    memory_mib = int(memory_values[0]) // 1024
    sno_xml_capture = inventory.get('sno_xml')
    if not _exit_ok(sno_xml_capture) or not isinstance(sno_xml_capture.get('stdout'), str) or not sno_xml_capture['stdout'].strip():
        raise ValueError('SNO XML command failed or returned no data')
    domain = ET.fromstring(sno_xml_capture['stdout'])
    if domain.tag != 'domain':
        raise ValueError('SNO XML root must be a libvirt domain')
    domain_name = domain.findtext('name')
    if not isinstance(domain_name, str) or not domain_name.strip():
        raise ValueError('SNO XML has no domain name')
    try:
        observed_vcpus = int(domain.findtext('vcpu'))
    except (TypeError, ValueError) as exc:
        raise ValueError('SNO XML vCPU allocation is missing or malformed') from exc
    if observed_vcpus <= 0:
        raise ValueError('SNO XML vCPU allocation must be positive')
    observed_memory_mib = _memory_mib(domain.find('memory'))
    existing = plan.get('existing_sno')
    added = plan.get('added_nodes')
    if not isinstance(existing, dict) or not isinstance(added, list):
        raise ValueError('plan must bind existing_sno and an added_nodes list')
    if len(added) != 2 or any(not isinstance(node, dict) or not isinstance(node.get('name'), str) or not node['name'] for node in added) or len({node['name'] for node in added}) != 2:
        raise ValueError('Exactly two distinct added nodes are required')
    try:
        expected_vcpus = existing['vcpus']
        expected_memory = existing['memory_mib']
        if type(expected_vcpus) is not int or type(expected_memory) is not int or expected_vcpus <= 0 or expected_memory <= 0:
            raise ValueError
        for node in added:
            for key in ('vcpus', 'memory_mib', 'boot_disk_gib'):
                if type(node.get(key)) is not int or node[key] <= 0:
                    raise ValueError
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError('plan guest sizes must be positive integers') from exc
    if any(node['vcpus'] < 4 or node['memory_mib'] < 16384 or node['boot_disk_gib'] < 120 for node in added):
        raise ValueError('Added-node plan is below the selected control-plane fixture sizes')
    policy = plan.get('planning_policy')
    if not isinstance(policy, dict):
        raise ValueError('planning_policy must be an object')
    memory_reserve = policy.get('host_memory_reserve_mib')
    disk_reserve = policy.get('host_disk_free_reserve_gib')
    cpu_ratio_limit = _positive_number(policy.get('maximum_vcpu_ratio'), 'maximum_vcpu_ratio')
    if type(memory_reserve) is not int or memory_reserve < 0 or not isinstance(disk_reserve, (int, float)) or isinstance(disk_reserve, bool) or not math.isfinite(disk_reserve) or disk_reserve < 0:
        raise ValueError('host reserve values must be finite and non-negative')
    guest_memory = existing['memory_mib'] + sum(node['memory_mib'] for node in added)
    guest_cpu = existing['vcpus'] + sum(node['vcpus'] for node in added)
    cpu_count = inventory.get('cpu_count')
    if type(cpu_count) is not int or cpu_count <= 0:
        raise ValueError('host cpu_count must be a positive integer')
    disk = inventory.get('disk')
    if not isinstance(disk, dict):
        raise ValueError('host disk capture is missing')
    free_bytes = disk.get('free')
    if isinstance(free_bytes, bool) or not isinstance(free_bytes, (int, float)) or not math.isfinite(free_bytes) or free_bytes < 0:
        raise ValueError('host disk free bytes must be finite and non-negative')
    free_gib = free_bytes / 2**30
    new_disk_gib = sum(node['boot_disk_gib'] for node in added)
    domains = inventory.get('domains')
    domains_ok = _exit_ok(domains) and isinstance(domains.get('stdout'), str)
    domain_names = domains['stdout'].split() if domains_ok else []
    expected_name = existing.get('name')
    sno_binding_matches = (
        domains_ok and len(domain_names) == 1 and domain_names[0] == domain_name and
        (expected_name is None or expected_name == domain_name)
    )
    autostop = inventory.get('autostop')
    haproxy_installed = inventory.get('haproxy_installed')
    haproxy_active = inventory.get('haproxy_active')
    checks = {
        'memory_planning_fit': guest_memory + memory_reserve <= memory_mib,
        'cpu_planning_fit': guest_cpu / cpu_count <= cpu_ratio_limit,
        'new_disk_planning_fit': new_disk_gib + disk_reserve <= free_gib,
        'existing_sno_binding': sno_binding_matches and
            observed_vcpus == expected_vcpus and observed_memory_mib == expected_memory,
        'existing_guest_kvm': domain.get('type') == 'kvm',
        'no_added_domains': domains_ok and len(domain_names) == 1 and sno_binding_matches,
        'autostop_preserved': _exit_ok(autostop) and isinstance(autostop.get('stdout'), str) and autostop['stdout'].strip() == 'active',
        'contract_agreed': contract.get('mode') == 'exploratory' and contract.get('convergence_seconds') == 1800 and contract.get('outage_limit_seconds') is None,
    }
    blockers = [key for key, good in checks.items() if not good]
    blockers += [
        'SNO is parked: collect fresh SNO/GitOps/probe baseline before any future node-addition authorization.',
        'HA routing is not installed/qualified: validate gateway DNS, TLS-preserving API/ingress/MCS forwarding and backends before topology confirmation.',
        'Three-node runtime capacity remains unqualified; arithmetic fit is not a load or HA-capacity pass.',
        'Each new node and signer needs an out-of-band verified public-key pin before CSR approval; the example pins are deliberately unbound.',
        'Node addition and topology confirmation require separate explicit authorizations; both remain false.',
    ]
    return {
        'case': 'GITOPS-01', 'generated_at': dt.datetime.now(dt.timezone.utc).isoformat(),
        'status': 'Blocked', 'node_addition_ready': False, 'topology_confirmation_ready': False,
        'transition_case_status': 'Not run', 'host_inventory_observed_at': inventory['observed_at'],
        'contract': {'mode': contract['mode'], 'convergence_seconds': contract['convergence_seconds'],
                     'clock_starts': contract['convergence_clock_starts'], 'outage_limit_seconds': None},
        'planning_checks': checks,
        'capacity': {'host_memory_mib': memory_mib, 'guest_memory_mib': guest_memory,
                     'host_memory_reserve_mib': memory_reserve,
                     'memory_margin_after_reserve_mib': memory_mib - guest_memory - memory_reserve,
                     'host_cpus': cpu_count, 'guest_vcpus': guest_cpu,
                     'vcpu_ratio': guest_cpu / cpu_count, 'host_disk_free_gib': round(free_gib, 1),
                     'added_disk_virtual_gib': new_disk_gib, 'runtime_qualified': False,
                     'disk_note': 'New disks plus 40-GiB host reserve fit now; unexpected existing thin-disk growth is not fully reserved. Monitor physical free space in any later staged run.'},
        'routing': {'haproxy_installed': _exit_ok(haproxy_installed),
                    'haproxy_active': _exit_ok(haproxy_active) and isinstance(haproxy_active.get('stdout'), str) and haproxy_active['stdout'].strip() == 'active',
                    'verified_for_ha': False, 'required_ports': plan['routing_required_ports']},
        'blockers': blockers,
        'scope': 'Preparation assessment only. No new VM, CSR approval, DNS change or topology transition was executed.',
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host-inventory', type=Path, required=True)
    parser.add_argument('--plan', type=Path, default=Path(__file__).with_name('gitops-01-plan.json'))
    parser.add_argument('--contract', type=Path, default=Path(__file__).with_name('gitops-01-contract.json'))
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    try:
        result = assess(json.loads(args.host_inventory.read_text()), json.loads(args.plan.read_text()), json.loads(args.contract.read_text()))
        descriptor = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, 'w') as stream:
            json.dump(result, stream, indent=2)
            stream.write('\n')
    except (OSError, ValueError, KeyError, TypeError, ET.ParseError) as exc:
        parser.exit(1, f'Cannot assess readiness: {exc}\n')
    print(json.dumps(result, indent=2))
    return 2  # An assessment is not permission and never emits an executable-ready verdict.


if __name__ == '__main__':
    raise SystemExit(main())
