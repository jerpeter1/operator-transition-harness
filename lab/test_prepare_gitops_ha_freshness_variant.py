import base64
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest

import prepare_gitops_ha_freshness_variant as variant


class ProspectiveHAGate(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.run = Path(self.temp.name)
        self.evaluator = self.run / 'evaluator.py'
        self.evaluator.write_text('# fixed evaluator fixture\n')
        self.originals = {'original_evidence': ('gitops-02-evidence.json', {'pre': {'unchanged': True}}),
                          'original_result': ('gitops-02-result.json', {'status': 'Blocked', 'blockers': ['restored must be an object']})}
        bundle = {'protocol': variant.PROTOCOL, 'artifacts': {}}
        for key, (name, value) in self.originals.items():
            raw = self.write(name, value)
            bundle['artifacts'][key] = {'sha256': variant.sha(raw), 'base64': base64.b64encode(raw).decode()}
        raw = self.write(variant.EVIDENCE, bundle)
        self.result = {'protocol': variant.PROTOCOL, 'status': 'Observed', 'blockers': [],
                       'evidence_sha256': variant.sha(raw),
                       'evaluator_sha256': variant.sha(self.evaluator.read_bytes()),
                       **{key + '_sha256': entry['sha256'] for key, entry in bundle['artifacts'].items()}}
        self.write(variant.RESULT, self.result)
        self.base = (Path(__file__).parent / 'retained-gitops-run-20261112' / 'enable-gitops-ha.py').read_bytes()
        self.write_bytes('enable-gitops-ha.py', self.base)
        self.ingress = (Path(__file__).parent / 'retained-gitops-run-20261112' / 'qualify-ingress-ha.py').read_bytes()
        self.write_bytes('qualify-ingress-ha.py', self.ingress)
        self.write('generated-source-manifest.json', {'run': 'unit-run', 'files': {
            'enable-gitops-ha.py': variant.sha(self.base), 'qualify-ingress-ha.py': variant.sha(self.ingress)}})

    def write_bytes(self, name, raw):
        path = self.run / name
        path.write_bytes(raw)
        path.chmod(0o600)
        return raw

    def write(self, name, value):
        return self.write_bytes(name, (json.dumps(value, indent=2) + '\n').encode())

    def test_preserves_remote_mutation_and_original_blocked_record(self):
        originals = {name: (self.run / name).read_bytes() for name, _ in self.originals.values()}
        output, declaration = variant.prepare(self.run, evaluator=self.evaluator)
        self.assertEqual(variant.remote_payload(output.read_text()), variant.remote_payload(self.base.decode()))
        self.assertIn(variant.RESULT, output.read_text())
        self.assertNotIn(variant.OLD_GATE, output.read_text())
        self.assertEqual(declaration['base_source_sha256'], variant.sha(self.base))
        variant.validate_variant(output, self.run, self.evaluator)
        self.assertEqual(output.stat().st_mode & 0o777, 0o600)
        self.assertEqual((self.run / 'enable-gitops-ha.py').read_bytes(), self.base)
        for name, raw in originals.items():
            self.assertEqual((self.run / name).read_bytes(), raw)
        with self.assertRaises(FileExistsError):
            variant.prepare(self.run, evaluator=self.evaluator)

    def test_refuses_unversioned_or_blocked_result(self):
        for change in [{'protocol': 'v1'}, {'status': 'Blocked'}, {'blockers': ['unproven']},
                       {'evidence_sha256': '0' * 64}, {'evaluator_sha256': '0' * 64}]:
            with self.subTest(change=change):
                self.write(variant.RESULT, {**self.result, **change})
                with self.assertRaises(ValueError):
                    variant.prepare(self.run, evaluator=self.evaluator)
                self.assertFalse((self.run / 'cases').exists())

    def test_ingress_gate_has_unchanged_remote_selection_and_restoration(self):
        output, declaration = variant.prepare(self.run, evaluator=self.evaluator, phase='ingress')
        self.assertEqual(variant.remote_payload(output.read_text()), variant.remote_payload(self.ingress.decode()))
        self.assertEqual(declaration['base_source_file'], 'qualify-ingress-ha.py')
        variant.validate_variant(output, self.run, self.evaluator)
        self.assertEqual((self.run / 'qualify-ingress-ha.py').read_bytes(), self.ingress)

    def test_refuses_changed_original_or_frozen_source(self):
        self.write('gitops-02-result.json', {'status': 'Observed'})
        with self.assertRaises(ValueError):
            variant.prepare(self.run, evaluator=self.evaluator)
        self.write('gitops-02-result.json', self.originals['original_result'][1])
        self.write_bytes('enable-gitops-ha.py', self.base + b'\n# changed\n')
        with self.assertRaises(ValueError):
            variant.prepare(self.run, evaluator=self.evaluator)

    def test_refuses_tampered_variant_and_assessment_after_preparation(self):
        output, _ = variant.prepare(self.run, evaluator=self.evaluator)
        raw = output.read_bytes()
        output.write_bytes(raw + b'\n# changed\n')
        with self.assertRaises(ValueError):
            variant.validate_variant(output, self.run, self.evaluator)
        output.write_bytes(raw)
        self.write(variant.RESULT, {**self.result, 'status': 'Blocked'})
        with self.assertRaises(ValueError):
            variant.validate_variant(output, self.run, self.evaluator)

    def test_refuses_public_input_and_symlinked_cases_directory(self):
        (self.run / variant.RESULT).chmod(0o644)
        with self.assertRaises(ValueError):
            variant.prepare(self.run, evaluator=self.evaluator)
        (self.run / variant.RESULT).chmod(0o600)
        outside = self.run / 'outside'
        outside.mkdir()
        (self.run / 'cases').symlink_to(outside, target_is_directory=True)
        with self.assertRaises(ValueError):
            variant.prepare(self.run, evaluator=self.evaluator)
        self.assertEqual(list(outside.iterdir()), [])


if __name__ == '__main__':
    unittest.main()
