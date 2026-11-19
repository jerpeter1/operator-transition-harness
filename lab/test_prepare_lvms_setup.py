import ast
import hashlib
import tempfile
from pathlib import Path
import unittest

from prepare_lvms_setup import build, sources


class SetupBundleTests(unittest.TestCase):
    def test_new_bundle_is_isolated_and_preserves_setup_guards(self):
        files = sources('lvms-full-20261116')
        self.assertEqual(set(files), {'safe_storage.py', 'mount_storage.py', 'init_retained.py',
                                      'boot_sno.py', 'build_image.py', 'lvms_host_preparation.py'})
        for source in files.values():
            ast.parse(source)
        init = files['init_retained.py']
        self.assertIn("BASE / 'prior-plan.json'", init)
        self.assertIn('xml == prior_xml', init)
        self.assertIn("old_media == original['media_path']", init)
        self.assertIn("/home/ec2-user/lvms-full-20261116", init)
        self.assertIn('Retained guest identity mismatch', init)
        self.assertIn('old_disks_untouched', files['boot_sno.py'])
        self.assertNotIn('transition', files['boot_sno.py'])

    def test_source_manifest_binds_actual_generated_bytes_and_refuses_reuse(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'lvms-full-20261116'
            manifest = build(path, path.name)
            for name, digest in manifest['files'].items():
                self.assertEqual(hashlib.sha256((path / name).read_bytes()).hexdigest(), digest)
            with self.assertRaises(ValueError):
                build(path, path.name)

    def test_gitops_identity_or_path_escape_is_rejected(self):
        for run in ('gitops-full-20261112', '../lvms-full-20261116', 'lvms-full-any'):
            with self.assertRaises(ValueError):
                sources(run)


if __name__ == '__main__':
    unittest.main()
