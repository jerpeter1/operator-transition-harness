"""Strict allowlist for the dated LVMS dashboard record."""
import datetime as dt
import json
import math
import re
from pathlib import Path


SCHEMA = 'lvms-dashboard-v1'
RUN = 'lvms-full-20261116-policy1'
SOURCE_PR = 'https://github.com/jerpeter1/operator-transition-harness/pull/4'
CASE_STATUSES = {'Not run', 'In progress', 'Observed', 'Incomplete'}
RESOURCE_COVERAGE = {'Full', 'Partial', 'Unknown'}

_SENSITIVE = re.compile(
    r'(?:\b[0-9a-f]{8}-[0-9a-f-]{27,}\b|\b(?:\d{1,3}\.){3}\d{1,3}\b|'
    r'\b(?:[0-9a-f]{32}|[0-9a-f]{40}|[0-9a-f]{64})\b|'
    r'\b(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\b|\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b|'
    r'\b[A-Za-z0-9+/=_-]{40,}\b|sha256:|-----BEGIN|\b(?:token|password|secret|credential|private.?key)\b|'
    r'/home/|/var/|/etc/|AKIA[0-9A-Z]{16})', re.I)


def _count(value, name, maximum=10_000_000):
    if type(value) is not int or value < 0 or value > maximum:
        raise ValueError('Invalid ' + name)
    return value


def _duration(value, name, maximum=10800):
    if type(value) not in (int, float) or not math.isfinite(value) or value < 0 or value > maximum:
        raise ValueError('Invalid ' + name)
    return value


def _boolean(value, name):
    if type(value) is not bool:
        raise ValueError('Invalid ' + name)
    return value


def _time(value):
    if not isinstance(value, str):
        raise ValueError('Invalid LVMS observation time')
    try:
        parsed = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError as error:
        raise ValueError('Invalid LVMS observation time') from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError('LVMS observation time requires a timezone')
    if parsed > dt.datetime.now(dt.timezone.utc) + dt.timedelta(seconds=60):
        raise ValueError('LVMS observation time is in the future')
    return parsed


def _safe_text(value, name, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or _SENSITIVE.search(value):
        raise ValueError('Invalid sanitized ' + name)
    return value.strip()


def _proofs(value, required, label):
    if not isinstance(value, dict) or set(value) != set(required):
        raise ValueError('Invalid ' + label + ' proof fields')
    return {key: _boolean(value[key], label + ' proof') for key in required}


def validate_summary(source):
    """Return only safe, typed fields. Unknown source fields are never copied."""
    if not isinstance(source, dict) or source.get('schema') != SCHEMA:
        raise ValueError('Unknown LVMS summary schema')
    if source.get('run') != RUN or source.get('source_pr') != SOURCE_PR:
        raise ValueError('LVMS run or source PR does not match the reviewed record')
    observed = source.get('observed_at')
    _time(observed)
    stage = _safe_text(source.get('stage'), 'stage', 160)
    next_step = _safe_text(source.get('next'), 'next step', 280)
    if source.get('timing_verdict') != 'Not graded':
        raise ValueError('LVMS timing verdict must remain Not graded')

    io = source.get('io_observation')
    io_keys = {'requested_seconds', 'observed_seconds', 'samples', 'successful_samples',
               'failed_samples', 'missed_slots', 'natural_completion', 'full_ro_archive'}
    if not isinstance(io, dict) or set(io) != io_keys or io.get('requested_seconds') != 10800:
        raise ValueError('Invalid original IO observation')
    io_clean = {
        'requested_seconds': 10800,
        'observed_seconds': _count(io['observed_seconds'], 'observed duration', 10800),
        'samples': _count(io['samples'], 'sample count'),
        'successful_samples': _count(io['successful_samples'], 'successful sample count'),
        'failed_samples': _count(io['failed_samples'], 'failed sample count'),
        'missed_slots': _count(io['missed_slots'], 'missed slot count'),
        'natural_completion': _boolean(io['natural_completion'], 'natural completion'),
        'full_ro_archive': _boolean(io['full_ro_archive'], 'full read-only archive'),
    }
    if io_clean['samples'] != io_clean['successful_samples'] + io_clean['failed_samples']:
        raise ValueError('LVMS IO sample counts do not reconcile')
    scheduled_slots = io_clean['samples'] + io_clean['missed_slots']
    if scheduled_slots > 10800:
        raise ValueError('LVMS IO scheduled slots exceed the 10,800-second window')
    if io_clean['natural_completion'] and (io_clean['observed_seconds'] != 10800 or scheduled_slots != 10800):
        raise ValueError('Natural completion requires all 10,800 scheduled slots and seconds')
    if io_clean['full_ro_archive'] and not io_clean['natural_completion']:
        raise ValueError('Full read-only archive cannot precede natural completion')

    health = source.get('ha_health')
    health_keys = {'expected_nodes', 'ready_nodes', 'expected_voters', 'healthy_voters'}
    if not isinstance(health, dict) or set(health) != health_keys:
        raise ValueError('Invalid LVMS HA health counts')
    health_clean = {key: _count(health[key], key, 3) for key in health_keys}
    if (health_clean['expected_nodes'] != 3 or health_clean['expected_voters'] != 3
            or health_clean['ready_nodes'] > 3 or health_clean['healthy_voters'] > 3):
        raise ValueError('LVMS HA health must describe the three-node fixture')

    cases = source.get('cases')
    if not isinstance(cases, dict) or set(cases) != {'01', '02', '03'}:
        raise ValueError('LVMS case set must be exactly 01, 02, and 03')
    required_proofs = {
        '01': ('full_natural_10800', 'full_ro_archive', 'same_volume', 'ha', 'disk_identity'),
        '02': ('added_node_1_probe', 'added_node_2_probe', 'unique_volume_handles'),
        '03': ('missing_path_failure', 'no_unintended_disk', 'cleanup_restored'),
    }
    clean_cases = {}
    for case_id, proof_fields in required_proofs.items():
        case = cases[case_id]
        if not isinstance(case, dict) or set(case) != {'status', 'proof'}:
            raise ValueError('Invalid LVMS-' + case_id + ' case record')
        status = case['status']
        if status not in CASE_STATUSES:
            raise ValueError('Unknown LVMS case status')
        proof = _proofs(case['proof'], proof_fields, 'LVMS-' + case_id)
        if status == 'Observed' and not all(proof.values()):
            raise ValueError('LVMS-' + case_id + ' cannot be Observed without all concrete proof')
        clean_cases[case_id] = {'status': status, 'proof': proof}
    if clean_cases['01']['status'] == 'Observed' and not (
            io_clean['natural_completion'] and io_clean['full_ro_archive']):
        raise ValueError('LVMS-01 requires natural completion and the full archive')
    if clean_cases['01']['status'] == 'Observed' and (
            health_clean['ready_nodes'] != 3 or health_clean['healthy_voters'] != 3):
        raise ValueError('LVMS-01 requires the recorded three-node HA health gate')
    if (clean_cases['01']['proof']['full_natural_10800'] != io_clean['natural_completion']
            or clean_cases['01']['proof']['full_ro_archive'] != io_clean['full_ro_archive']):
        raise ValueError('LVMS-01 proof does not match the original IO/archive summary')
    if clean_cases['02']['status'] == 'Observed' and clean_cases['01']['status'] != 'Observed':
        raise ValueError('LVMS-02 cannot be Observed before LVMS-01')
    if clean_cases['03']['status'] == 'Observed' and clean_cases['02']['status'] != 'Observed':
        raise ValueError('LVMS-03 cannot be Observed before LVMS-02')

    resource = source.get('resource_coverage')
    if not isinstance(resource, dict) or set(resource) != {'coverage', 'gap_seconds', 'note', 'user_gap_accepted'}:
        raise ValueError('Invalid LVMS resource coverage record')
    coverage = resource['coverage']
    if coverage not in RESOURCE_COVERAGE:
        raise ValueError('Unknown LVMS resource coverage')
    gap = _duration(resource['gap_seconds'], 'resource gap')
    note = _safe_text(resource['note'], 'resource note', 300)
    accepted = _boolean(resource['user_gap_accepted'], 'user gap acceptance')
    if coverage == 'Full' and gap != 0:
        raise ValueError('Full resource coverage requires a zero-second gap')
    if coverage == 'Partial' and gap == 0:
        raise ValueError('Partial resource coverage requires an explicit gap')
    if accepted and coverage != 'Partial':
        raise ValueError('User gap acceptance applies only to partial resource coverage')

    goal = _boolean(source.get('operator_goal_complete'), 'operator goal completion')
    all_observed = all(clean_cases[key]['status'] == 'Observed' for key in ('01', '02', '03'))
    if goal and not (all_observed and (coverage == 'Full' or accepted)):
        raise ValueError('LVMS operator goal completion exceeds observed cases or resource acceptance')

    completeness = source.get('evidence_completeness', {
        'disposition': 'Not reviewed', 'qualification_reproducibility': 'UNVERIFIABLE',
        'missing_receipt_bodies': ['Not independently inventoried'],
        'note': 'Historical completion is not independently reproducible without a receipt inventory.'})
    if not isinstance(completeness, dict) or set(completeness) != {
            'disposition', 'qualification_reproducibility', 'missing_receipt_bodies', 'note'}:
        raise ValueError('Invalid evidence completeness')
    if completeness['qualification_reproducibility'] != 'UNVERIFIABLE':
        raise ValueError('No verified receipt inventory supports reproducible qualification')
    missing = completeness['missing_receipt_bodies']
    if not isinstance(missing, list) or not missing or len(missing) > 10:
        raise ValueError('Missing receipt inventory required')
    completeness = {
        'disposition': _safe_text(completeness['disposition'], 'disposition', 120),
        'qualification_reproducibility': 'UNVERIFIABLE',
        'missing_receipt_bodies': [_safe_text(v, 'missing receipt', 120) for v in missing],
        'note': _safe_text(completeness['note'], 'evidence completeness', 300),
    }

    return {
        'schema': SCHEMA, 'run': RUN, 'source_pr': SOURCE_PR,
        'observed_at': observed, 'stage': stage, 'next': next_step,
        'timing_verdict': 'Not graded', 'io_observation': io_clean,
        'ha_health': health_clean, 'cases': clean_cases,
        'resource_coverage': {'coverage': coverage, 'gap_seconds': gap,
                              'note': note, 'user_gap_accepted': accepted},
        'operator_goal_complete': goal,
        'completion_scope': 'Historical exploratory closure only; not reproducible transition qualification',
        'evidence_completeness': completeness,
    }


def read_summary(project_root):
    """Read the sole approved summary path; return None for absence, never raw errors."""
    path = Path(project_root) / 'lab/lvms-dashboard.json'
    if not path.exists():
        return None
    if path.is_symlink() or not path.is_file():
        raise ValueError('LVMS summary is not a regular file')
    return validate_summary(json.loads(path.read_text()))
