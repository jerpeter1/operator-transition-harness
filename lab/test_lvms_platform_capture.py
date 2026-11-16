import copy
import tempfile
import unittest
from pathlib import Path

from lvms_platform_capture import (DEFAULT_SNO_RECEIPT, exact_etcd,
                                   validate_sno_receipt_name,
                                   validate_sno_receipt_target,
                                   prepare_sno_receipt_target)


class ExactDatabaseEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.nodes = [{'hostname': 'master-0', 'ip': '192.168.112.80'},
                      {'hostname': 'master-1', 'ip': '192.168.112.81'}]
        self.members = {'members': [{'ID': i + 1, 'name': node['hostname'],
            'clientURLs': ['https://' + node['ip'] + ':2379']} for i, node in enumerate(self.nodes)]}
        self.health = [{'endpoint': 'https://' + n['ip'] + ':2379', 'health': True} for n in self.nodes]

    def test_exact_healthy_voters_match_planned_nodes(self):
        self.assertEqual(exact_etcd(self.members, self.health, self.nodes), [])

    def test_learner_duplicate_or_wrong_endpoint_cannot_satisfy_count(self):
        learner = copy.deepcopy(self.members); learner['members'][1]['isLearner'] = True
        duplicate = copy.deepcopy(self.members); duplicate['members'][1]['ID'] = 1
        for members, health in ((learner, self.health), (duplicate, self.health),
                                (self.members, self.health[:1]),
                                (self.members, [self.health[0], self.health[0]])):
            with self.subTest(members=members, health=health):
                self.assertTrue(exact_etcd(members, health, self.nodes))

    def test_missing_membership_is_not_healthy(self):
        self.assertTrue(exact_etcd({}, [], self.nodes))


class SnoReceiptPathTests(unittest.TestCase):
    def test_default_and_custom_names_are_validated_without_side_effects(self):
        self.assertEqual(validate_sno_receipt_name(
            DEFAULT_SNO_RECEIPT, custom=False, require_sno=True),
            'sno-platform-qualified.json')
        self.assertEqual(validate_sno_receipt_name(
            'resume-sno-qualified.json', custom=True, require_sno=True),
            'resume-sno-qualified.json')

    def test_custom_name_requires_sno_qualification(self):
        with self.assertRaisesRegex(ValueError, '--require-sno'):
            validate_sno_receipt_name('resume-sno-qualified.json',
                                      custom=True, require_sno=False)

    def test_non_sno_capture_does_not_reserve_sno_receipt(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            (base / DEFAULT_SNO_RECEIPT).write_text('{}')
            self.assertIsNone(prepare_sno_receipt_target(
                base, DEFAULT_SNO_RECEIPT, require_sno=False))
            with self.assertRaisesRegex(ValueError, 'already exists'):
                prepare_sno_receipt_target(
                    base, DEFAULT_SNO_RECEIPT, require_sno=True)

    def test_absolute_nested_dot_and_non_json_names_are_rejected(self):
        for name in ('/tmp/receipt.json', 'nested/receipt.json',
                     'nested\\receipt.json', '.', '..', 'receipt.txt'):
            with self.subTest(name=name):
                with self.assertRaises(ValueError):
                    validate_sno_receipt_name(name, custom=True, require_sno=True)

    def test_existing_file_and_symlink_targets_are_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            existing = base / 'existing.json'
            existing.write_text('{}')
            with self.assertRaisesRegex(ValueError, 'already exists'):
                validate_sno_receipt_target(base, existing.name)

            symlink = base / 'linked.json'
            symlink.symlink_to(base / 'missing.json')
            with self.assertRaisesRegex(ValueError, 'symlink'):
                validate_sno_receipt_target(base, symlink.name)

    def test_new_default_or_custom_target_is_returned(self):
        with tempfile.TemporaryDirectory() as directory:
            base = Path(directory)
            self.assertEqual(validate_sno_receipt_target(
                base, DEFAULT_SNO_RECEIPT), base / DEFAULT_SNO_RECEIPT)
            self.assertEqual(validate_sno_receipt_target(
                base, 'resume-sno-qualified.json'),
                base / 'resume-sno-qualified.json')


if __name__ == '__main__':
    unittest.main()
