#!/usr/bin/env python3
"""Pure admission checks for a future paired added-node boot.

This module validates supplied observations only. It performs no file, guest,
network, storage, enrollment, or topology operations and does not prove a boot.
"""
import datetime as dt
import re

from boot_added import (MIN_REMAINING_SECONDS,
                       RUN, validate_observation_budget,
                       validate_pre_add_receipts, validate_resource_observation,
                       validate_plan)
from safe_storage import GuardError


HEX64 = re.compile(r'^[0-9a-f]{64}$')
PAIR_INDICES = (1, 2)
GIB = 1024 ** 3
PATH_KEYS = ('disk_path', 'nvram_path', 'media_path', 'serial_log')
INTENT_KEYS = (
    'pair_intent', 'pair_result',
    'boot-added-master-1-intent', 'boot-added-master-1',
    'boot-added-master-2-intent', 'boot-added-master-2',
)


def require(value, message):
    if not value:
        raise GuardError(message)


def _utc(value, label):
    require(isinstance(value, str), label + ' must be a timestamp')
    parsed = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    require(parsed.tzinfo is not None and parsed.utcoffset() is not None,
            label + ' must include a timezone')
    return parsed.astimezone(dt.timezone.utc)


def _absent(observation, label):
    require(isinstance(observation, dict)
            and observation.get('exists') is False
            and observation.get('is_symlink') is False,
            label + ' must be explicitly observed absent and not a symlink')


def _validate_target(plan, index, observation):
    node = plan['nodes'][index]
    binding = plan['retained_bindings'][index]
    label = 'master-' + str(index)
    require(isinstance(observation, dict)
            and type(observation.get('index')) is int and observation['index'] == index
            and observation.get('domain_state') == 'shut off'
            and observation.get('autostart_disabled') is True,
            label + ' must be the exact retained guest, off with autostart disabled')
    require(observation.get('uuid') == node['uuid']
            and observation.get('hostname') == node['hostname']
            and observation.get('ip') == node['ip']
            and isinstance(observation.get('mac'), str)
            and observation['mac'].lower() == node['mac'].lower()
            and observation.get('guest_disk_serial') == binding['guest_disk_serial'],
            label + ' retained identity/address/storage binding changed')
    require(observation.get('inactive_xml_sha256') == binding['xml_sha256'],
            label + ' original inactive domain XML hash changed')
    require(observation.get('old_disk_present') is True
            and observation.get('old_disk_virtual_size_bytes') == node['disk_gib'] * GIB
            and observation.get('old_disk_actual_size') == binding.get('old_disk_actual_size')
            and observation.get('old_nvram_sha256') == binding['old_nvram_sha256'],
            label + ' old disk or NVRAM preservation proof mismatch')
    paths = observation.get('new_paths')
    require(isinstance(paths, dict) and set(paths) == set(PATH_KEYS),
            label + ' must report every new media/disk/NVRAM/log path')
    for key in PATH_KEYS:
        require(isinstance(paths[key], dict) and node.get(key) == paths[key].get('path'),
                label + ' observed path differs from the immutable plan')
        _absent(paths[key], label + ' ' + key)


def _validate_media(plan, plan_sha256, marker_sha256, media):
    require(isinstance(media, dict) and all(type(key) is int for key in media)
            and set(media) == set(PAIR_INDICES),
            'Both staged media identity receipts are required')
    for index in PAIR_INDICES:
        node = plan['nodes'][index]
        receipt = media[index]
        require(isinstance(receipt, dict)
                and receipt.get('run') == RUN
                and receipt.get('plan_sha256') == plan_sha256
                and receipt.get('first_mutation_sha256') == marker_sha256
                and type(receipt.get('node_index')) is int and receipt['node_index'] == index
                and receipt.get('hostname') == node['hostname']
                and receipt.get('disk_serial') == plan['retained_bindings'][index]['guest_disk_serial']
                and receipt.get('ip') == node['ip']
                and isinstance(receipt.get('mac'), str)
                and receipt['mac'].lower() == node['mac'].lower()
                and isinstance(receipt.get('source'), str) and receipt['source']
                and isinstance(receipt.get('sha256'), str)
                and HEX64.fullmatch(receipt['sha256']),
                'Staged media receipt does not bind exact plan, marker, and retained guest identity')


def admit_paired_boot(*, plan, plan_sha256, marker_sha256, marker, baseline,
                      platform, etcd, http_header, http_proof, window, resource,
                      host, targets, media, artifacts, now):
    """Return a bounded paired-boot admission summary from typed observations.

    The caller must later implement exclusive durable intent, actual path and
    media-byte hashing, resource/clock rechecks immediately before mutation,
    paired staging/boot, and partial-failure capture. This function does none.
    """
    validate_plan(plan)
    require(plan.get('addition_protocol') == 'paired-v1',
            'Plan must explicitly opt in to paired-v1')
    require(isinstance(plan_sha256, str) and HEX64.fullmatch(plan_sha256),
            'External plan digest is missing or invalid')
    require(isinstance(marker_sha256, str) and HEX64.fullmatch(marker_sha256),
            'First-mutation marker digest is invalid')
    require(isinstance(now, dt.datetime) and now.tzinfo is not None and now.utcoffset() is not None,
            'Admission time must be timezone-aware')
    now = now.astimezone(dt.timezone.utc)

    # The only pre-add cluster state accepted here is the initial qualified SNO.
    first_mutation = validate_pre_add_receipts(
        marker, baseline, platform, etcd, plan=plan, plan_sha256=plan_sha256,
        index=1, now=now)
    validate_observation_budget(http_header, http_proof, window, first_mutation, now=now)
    validate_resource_observation(resource, now=now)

    require(isinstance(host, dict) and host.get('autostop_timer_active') is True,
            'Host auto-stop timer must be observed active')
    host_observed = _utc(host.get('observed_utc'), 'host observation')
    require(0 <= (now - host_observed).total_seconds() < 90,
            'Host auto-stop observation is stale or from the future')
    require(resource.get('host_available_mib', 0) >= 2 * 16384 + 4096,
            'Fresh resource observation must prove memory for both guests plus 4 GiB reserve')
    deadline = _utc(window.get('deadline_utc'), 'lab parking deadline')
    require((deadline - now).total_seconds() >= MIN_REMAINING_SECONDS,
            'Less than 30 minutes remain before the preserved parking deadline')
    require(isinstance(targets, dict) and all(type(key) is int for key in targets)
            and set(targets) == set(PAIR_INDICES),
            'Both target observations for exact indices 1 and 2 are required')
    for index in PAIR_INDICES:
        _validate_target(plan, index, targets[index])
    _validate_media(plan, plan_sha256, marker_sha256, media)

    require(isinstance(artifacts, dict) and set(artifacts) == set(INTENT_KEYS),
            'All pair and legacy per-node intent/result observations are required')
    for key in INTENT_KEYS:
        _absent(artifacts[key], key + ' artifact')

    return {
        'admitted': True,
        'protocol': 'paired-v1',
        'target_indices': [1, 2],
        'first_mutation_utc': marker['first_mutation_utc'],
        'plan_sha256': plan_sha256,
        'marker_sha256': marker_sha256,
        'scope': 'Admission only; no durable intent, resource creation, or guest boot performed.',
    }
