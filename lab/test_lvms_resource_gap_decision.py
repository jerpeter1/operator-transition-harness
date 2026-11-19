import copy
import datetime as dt
import unittest
import lvms_resource_gap_decision as subject


class ResourceGapDecisionTests(unittest.TestCase):
    def setUp(self):
        self.now = dt.datetime(2026, 11, 18, 6, 0, tzinfo=dt.timezone.utc)
        self.accept = {
            'schema': subject.SCHEMA,
            'run': subject.RUN,
            'gap_seconds': subject.GAP_SECONDS,
            'decision': 'accept_disclosed_gap',
            'decided_utc': '2026-11-18T05:55:00+00:00',
            'rationale': 'User accepts the disclosed leading resource gap.',
            'user_gap_accepted': True,
            'separate_study_required': False
        }
        self.study = copy.deepcopy(self.accept)
        self.study['decision'] = 'require_separate_study'
        self.study['rationale'] = 'User requires a separate fully sampled study.'
        self.study['user_gap_accepted'] = False
        self.study['separate_study_required'] = True

    def test_accepts_only_an_explicit_exact_gap_decision(self):
        clean = subject.validate_decision(self.accept, now=self.now)
        self.assertEqual(clean['decision'], 'accept_disclosed_gap')
        self.assertTrue(clean['user_gap_accepted'])
        self.assertFalse(clean['separate_study_required'])

    def test_accepts_require_study_without_gap_acceptance(self):
        clean = subject.validate_decision(self.study, now=self.now)
        self.assertEqual(clean['decision'], 'require_separate_study')
        self.assertFalse(clean['user_gap_accepted'])
        self.assertTrue(clean['separate_study_required'])

    def test_pending_or_unknown_choice_is_not_a_decision(self):
        pending = subject.decision_request()
        with self.assertRaisesRegex(ValueError, 'exact schema'):
            subject.validate_decision(pending)
        wrong = copy.deepcopy(self.accept)
        wrong['decision'] = 'infer_from_cleanup'
        with self.assertRaisesRegex(ValueError, 'Unknown resource-gap decision'):
            subject.validate_decision(wrong)

    def test_wrong_gap_run_flags_or_timestamp_refuses(self):
        cases = [
            ('gap_seconds', 5409.0),
            ('run', 'other-run'),
            ('user_gap_accepted', False),
            ('separate_study_required', True),
            ('decided_utc', '2026-11-18T07:00:00'),
        ]
        for field, value in cases:
            wrong = copy.deepcopy(self.accept)
            wrong[field] = value
            with self.assertRaises(ValueError):
                subject.validate_decision(wrong, now=self.now)

    def test_extra_fields_and_bad_rationale_refuse(self):
        extra = copy.deepcopy(self.accept)
        extra['inferred_from_cleanup'] = True
        with self.assertRaises(ValueError):
            subject.validate_decision(extra)
        empty = copy.deepcopy(self.accept)
        empty['rationale'] = '  '
        with self.assertRaises(ValueError):
            subject.validate_decision(empty)


if __name__ == '__main__':
    unittest.main()
