"""Validation and precedence for the authoritative team-review record.

The collector may refresh host observations, but it must never launder a fresh
timestamp into a reviewed verdict.  A review is identified by its monotonically
increasing positive revision; the same revision must always have the same
content, and a newer revision wins over an older one.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
from pathlib import Path


class ReviewContractError(ValueError):
    pass


_COVERAGE_OPERATORS = ('GitOps', 'LVMS', 'Virtualization', 'Local Storage', 'SR-IOV')
_COVERAGE_FIELDS = (
    'operator', 'implementation', 'offline_integration', 'live_observation',
    'observed_at', 'transition_qualification', 'evidence_completeness',
    'next_gap', 'url',
)
_RUN_FIELDS = (
    'id', 'observed_at', 'time_precision', 'kind', 'result', 'scope',
    'interventions', 'evidence_completeness', 'limitations', 'url',
)
_STRING_FIELDS = (
    'purpose', 'status', 'now', 'next', 'decision',
)
_MILESTONE_FIELDS = ('date', 'title', 'scope', 'url')
_DEMO_FIELDS = (
    'url', 'kind', 'source_revision', 'last_evidence_date', 'command', 'source_url',
)


def _object(value, name):
    if type(value) is not dict:
        raise ReviewContractError(f'{name} must be an object')
    return value


def _array(value, name, *, nonempty=False):
    if type(value) is not list or (nonempty and not value):
        raise ReviewContractError(f'{name} must be a nonempty array')
    return value


def _string(value, name, *, nonempty=False):
    if type(value) is not str or (nonempty and not value.strip()):
        raise ReviewContractError(f'{name} must be a string')
    return value


def _timestamp(value, name):
    parsed = dt.datetime.fromisoformat(_string(value, name).replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ReviewContractError(f'{name} must include a timezone')
    return parsed


def safe_review_url(value):
    """Allow only the project's private GitHub PRs and Jira issue links."""
    if type(value) is not str or len(value) > 2048:
        return False
    if value == '/demo/index.html':
        return True
    if value.startswith('https://github.com/jerpeter1/operator-transition-harness/pull/'):
        suffix = value[len('https://github.com/jerpeter1/operator-transition-harness/pull/'):]
        return suffix.isdigit() and int(suffix) > 0 and '?' not in value and '#' not in value
    if value.startswith('https://redhat.atlassian.net/browse/OCPEDGE-'):
        suffix = value[len('https://redhat.atlassian.net/browse/OCPEDGE-'):]
        return suffix.isdigit() and int(suffix) > 0 and '?' not in value and '#' not in value
    return False


def _url(value, name):
    if not safe_review_url(value):
        raise ReviewContractError(f'{name} is not an allowed review URL')
    return value


def validate_review(value):
    """Return a detached validated review, or raise ReviewContractError."""
    record = copy.deepcopy(_object(value, 'review'))
    if record.get('schema') != 'team-review-v1':
        raise ReviewContractError('Unsupported review schema')
    if type(record.get('revision')) is not int or record['revision'] <= 0:
        raise ReviewContractError('Review revision must be a positive integer')
    reviewed_at = _timestamp(record.get('reviewed_at'), 'reviewed_at')
    published_at = _timestamp(record.get('published_at'), 'published_at')
    # These are deliberately independent. Do not infer one from the other.
    del reviewed_at, published_at
    for field in _STRING_FIELDS:
        _string(record.get(field), field, nonempty=True)
    for field in ('blocked', 'limitations'):
        values = _array(record.get(field), field, nonempty=(field == 'limitations'))
        for index, value in enumerate(values):
            _string(value, f'{field}[{index}]', nonempty=True)

    provenance = _object(record.get('provenance'), 'provenance')
    for field in ('source_revision', 'plan', 'source_pr'):
        _string(provenance.get(field), f'provenance.{field}', nonempty=True)
    _url(provenance['source_pr'], 'provenance.source_pr')

    coverage = _array(record.get('coverage'), 'coverage', nonempty=True)
    if len(coverage) != 5:
        raise ReviewContractError('Review coverage must contain exactly five rows')
    operators = []
    for index, row in enumerate(coverage):
        row = _object(row, f'coverage[{index}]')
        for field in _COVERAGE_FIELDS:
            if field == 'operator':
                operators.append(_string(row.get(field), f'coverage[{index}].operator', nonempty=True))
            else:
                _string(row.get(field), f'coverage[{index}].{field}', nonempty=True)
        _url(row['url'], f'coverage[{index}].url')
    if set(operators) != set(_COVERAGE_OPERATORS):
        raise ReviewContractError('Review coverage operators do not match the five required operators')

    runs = _array(record.get('runs'), 'runs', nonempty=True)
    for index, run in enumerate(runs):
        run = _object(run, f'runs[{index}]')
        for field in _RUN_FIELDS:
            if field == 'observed_at':
                if run.get(field) is not None:
                    _timestamp(run[field], f'runs[{index}].observed_at')
                continue
            _string(run.get(field), f'runs[{index}].{field}', nonempty=True)
        _url(run['url'], f'runs[{index}].url')

    milestones = _array(record.get('milestones'), 'milestones', nonempty=True)
    if len(milestones) > 10:
        raise ReviewContractError('Review milestones exceed ten rows')
    for index, milestone in enumerate(milestones):
        milestone = _object(milestone, f'milestones[{index}]')
        for field in _MILESTONE_FIELDS:
            _string(milestone.get(field), f'milestones[{index}].{field}', nonempty=True)
        _url(milestone['url'], f'milestones[{index}].url')

    demo = _object(record.get('demo'), 'demo')
    for field in _DEMO_FIELDS:
        _string(demo.get(field), f'demo.{field}', nonempty=True)
    _url(demo['url'], 'demo.url')
    _url(demo['source_url'], 'demo.source_url')

    feedback = _object(record.get('feedback'), 'feedback')
    _url(feedback.get('url'), 'feedback.url')
    _string(feedback.get('audience'), 'feedback.audience', nonempty=True)
    for field in ('questions', 'fields'):
        values = _array(feedback.get(field), f'feedback.{field}', nonempty=True)
        for index, value in enumerate(values):
            _string(value, f'feedback.{field}[{index}]', nonempty=True)
    _array(feedback.get('received'), 'feedback.received')

    history = _array(record.get('history'), 'history', nonempty=True)
    for index, item in enumerate(history):
        item = _object(item, f'history[{index}]')
        _string(item.get('title'), f'history[{index}].title', nonempty=True)
        _string(item.get('detail'), f'history[{index}].detail', nonempty=True)
        _url(item.get('url'), f'history[{index}].url')
    return record


def load_review(path):
    path = Path(path)
    try:
        value = json.loads(path.read_text())
    except FileNotFoundError:
        return None
    return validate_review(value)


def effective_review(bundled=None, stored=None):
    """Select the highest valid review and reject same-revision tampering."""
    bundled_review = validate_review(bundled) if bundled is not None else None
    stored_review = validate_review(stored) if stored is not None else None
    if bundled_review is None:
        return stored_review
    if stored_review is None:
        return bundled_review
    if bundled_review['revision'] == stored_review['revision']:
        if bundled_review != stored_review:
            raise ReviewContractError('Review revision content mismatch')
        return bundled_review
    return bundled_review if bundled_review['revision'] > stored_review['revision'] else stored_review
