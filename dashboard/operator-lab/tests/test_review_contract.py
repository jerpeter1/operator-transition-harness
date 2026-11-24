import copy
import json
from pathlib import Path
import unittest

from review_contract import (
    ReviewContractError, effective_review, safe_review_url, validate_review,
)

ROOT = Path(__file__).resolve().parents[1]
REVIEW = json.loads((ROOT / 'dist/review.json').read_text())


class ReviewContractTests(unittest.TestCase):
    def test_bundled_team_review_contract_is_valid(self):
        reviewed = validate_review(REVIEW)
        self.assertEqual(reviewed['schema'], 'team-review-v1')
        self.assertEqual(reviewed['revision'], REVIEW['revision'])
        self.assertEqual(len(reviewed['coverage']), 5)
        self.assertIsNotNone(reviewed['reviewed_at'])
        self.assertIsNotNone(reviewed['published_at'])
        runs = {run['id']: run for run in reviewed['runs']}
        self.assertIsNone(runs['lvms-exploratory-closure']['observed_at'])
        self.assertEqual(runs['ocpedge-3187-discovery-20261124-001']['result'], 'Blocked')

    def test_rejects_nonpositive_revision_and_missing_independent_timestamps(self):
        bad_revision = copy.deepcopy(REVIEW)
        bad_revision['revision'] = 0
        with self.assertRaises(ReviewContractError):
            validate_review(bad_revision)
        bad_reviewed_at = copy.deepcopy(REVIEW)
        del bad_reviewed_at['reviewed_at']
        with self.assertRaises(ReviewContractError):
            validate_review(bad_reviewed_at)

    def test_rejects_wrong_coverage_and_untrusted_urls(self):
        bad_coverage = copy.deepcopy(REVIEW)
        bad_coverage['coverage'].pop()
        with self.assertRaises(ReviewContractError):
            validate_review(bad_coverage)
        bad_url = copy.deepcopy(REVIEW)
        bad_url['feedback']['url'] = 'https://example.com/OCPEDGE-3187'
        with self.assertRaises(ReviewContractError):
            validate_review(bad_url)
        self.assertTrue(safe_review_url('https://github.com/jerpeter1/operator-transition-harness/pull/6'))
        self.assertFalse(safe_review_url('https://github.com/other/project/pull/6'))

    def test_rejects_invalid_milestones_and_non_string_text_lists(self):
        missing = copy.deepcopy(REVIEW)
        del missing['milestones']
        with self.assertRaises(ReviewContractError):
            validate_review(missing)
        too_many = copy.deepcopy(REVIEW)
        too_many['milestones'] = [copy.deepcopy(REVIEW['milestones'][0]) for _ in range(11)]
        with self.assertRaises(ReviewContractError):
            validate_review(too_many)
        bad_blocked = copy.deepcopy(REVIEW)
        bad_blocked['blocked'] = [1]
        with self.assertRaises(ReviewContractError):
            validate_review(bad_blocked)
        bad_question = copy.deepcopy(REVIEW)
        bad_question['feedback']['questions'] = [None]
        with self.assertRaises(ReviewContractError):
            validate_review(bad_question)

    def test_higher_revision_wins_and_rollback_retains_newer_stored_review(self):
        older = copy.deepcopy(REVIEW)
        newer = copy.deepcopy(REVIEW)
        newer['revision'] = REVIEW['revision'] + 1
        newer['reviewed_at'] = '2026-11-24T15:00:00Z'
        self.assertEqual(effective_review(newer, older)['revision'], REVIEW['revision'] + 1)
        self.assertEqual(effective_review(older, newer)['revision'], REVIEW['revision'] + 1)

    def test_same_revision_must_have_canonical_content(self):
        mismatched = copy.deepcopy(REVIEW)
        mismatched['status'] = 'tampered'
        with self.assertRaises(ReviewContractError):
            effective_review(REVIEW, mismatched)
        reordered = {
            key: REVIEW[key] for key in reversed(REVIEW)
        }
        self.assertEqual(effective_review(REVIEW, reordered), REVIEW)


if __name__ == '__main__':
    unittest.main()
