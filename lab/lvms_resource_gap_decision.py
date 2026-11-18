"""Validate the explicit user decision for the original LVMS-01 resource gap.

This module never infers acceptance from elapsed time, later samples, or cleanup
success.  A valid decision must name the exact original gap and choose one of
the two supported outcomes.  A pending request is intentionally not a decision.
"""
from __future__ import annotations

import datetime as dt
import json
import math

SCHEMA = 'lvms-resource-gap-decision-v1'
REQUEST_SCHEMA = 'lvms-resource-gap-decision-request-v1'
RUN = 'lvms-full-20261116-policy1'
GAP_SECONDS = 5409.407
DECISIONS = {'accept_disclosed_gap', 'require_separate_study'}
REQUIRED_KEYS = {
    'schema', 'run', 'gap_seconds', 'decision', 'decided_utc',
    'rationale', 'user_gap_accepted', 'separate_study_required'
}


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _timestamp(value, label: str) -> dt.datetime:
    require(isinstance(value, str), label + ' must be an ISO-8601 string')
    try:
        parsed = dt.datetime.fromisoformat(value.replace('Z', '+00:00'))
    except ValueError as exc:
        raise ValueError(label + ' is not a valid ISO-8601 timestamp') from exc
    require(parsed.tzinfo is not None and parsed.utcoffset() is not None,
            label + ' must include a timezone')
    return parsed.astimezone(dt.timezone.utc)


def decision_request() -> dict:
    """Return the pending decision request without treating it as a decision."""
    return {
        'schema': REQUEST_SCHEMA,
        'run': RUN,
        'gap_seconds': GAP_SECONDS,
        'status': 'Pending user decision',
        'options': [
            {
                'decision': 'accept_disclosed_gap',
                'meaning': 'Accept the disclosed leading gap in the original LVMS-01 resource series.'
            },
            {
                'decision': 'require_separate_study',
                'meaning': 'Require a separate fully sampled resource study; it cannot replace the original series.'
            }
        ],
        'limits': [
            'Later resource samples cannot fill or replace the original gap.',
            'Cleanup success does not imply gap acceptance.',
            'Elapsed time does not imply user consent.'
        ]
    }


def validate_decision(record: dict, *, now: dt.datetime | None = None) -> dict:
    """Validate and return only the explicit allowlisted decision fields."""
    require(isinstance(record, dict), 'Decision must be a JSON object')
    require(set(record) == REQUIRED_KEYS, 'Decision fields do not match the exact schema')
    require(record['schema'] == SCHEMA, 'Unknown resource-gap decision schema')
    require(record['run'] == RUN, 'Decision belongs to another run')
    require(type(record['gap_seconds']) in (int, float) and
            math.isfinite(record['gap_seconds']) and
            math.isclose(record['gap_seconds'], GAP_SECONDS, rel_tol=0.0, abs_tol=1e-9),
            'Decision does not name the exact original resource gap')
    decision = record['decision']
    require(decision in DECISIONS, 'Unknown resource-gap decision')
    decided = _timestamp(record['decided_utc'], 'Decision time')
    if now is not None:
        require(decided <= now.astimezone(dt.timezone.utc) + dt.timedelta(seconds=60),
                'Decision time is in the future')
    rationale = record['rationale']
    require(isinstance(rationale, str) and rationale.strip() and len(rationale) <= 1000,
            'Decision rationale must be nonempty text of at most 1000 characters')
    accepted = record['user_gap_accepted']
    separate = record['separate_study_required']
    require(type(accepted) is bool and type(separate) is bool,
            'Gap acceptance and separate-study flags must be booleans')
    if decision == 'accept_disclosed_gap':
        require(accepted is True and separate is False,
                'Accepting the disclosed gap requires acceptance and no separate study')
    else:
        require(accepted is False and separate is True,
                'Requiring a study must reject gap acceptance and require a separate study')
    return {
        'schema': SCHEMA,
        'run': RUN,
        'gap_seconds': GAP_SECONDS,
        'decision': decision,
        'decided_utc': record['decided_utc'],
        'rationale': rationale.strip(),
        'user_gap_accepted': accepted,
        'separate_study_required': separate
    }


def load_decision(path) -> dict:
    value = json.loads(Path(path).read_bytes())
    return validate_decision(value)
