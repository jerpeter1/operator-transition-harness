"""Disposable filesystem tests; AST import excludes the live execution entry point."""
import ast
import os
import pathlib
import tempfile
import unittest
from unittest.mock import patch

SOURCE = pathlib.Path(__file__).with_name("controlled_kubelet_store.py")
tree = ast.parse(SOURCE.read_text())
tree.body = [node for node in tree.body
             if not (isinstance(node, ast.If)
                     and isinstance(node.test, ast.Compare)
                     and isinstance(node.test.left, ast.Name)
                     and node.test.left.id == "__name__")]
namespace = {"__name__": "guest_install_fixture"}
exec(compile(tree, str(SOURCE), "exec"), namespace)

# The host fixture has no SELinux; stand in only for policy-label reads/commands.
def fake_xattr(dirfd, name, symlink=False):
    return "fixture-label:" + name

namespace["_xattr_at"] = fake_xattr
namespace["_run"] = lambda *args, **kwargs: b""


def make_case(existing_client, existing_serving):
    temp = tempfile.TemporaryDirectory()
    pki = pathlib.Path(temp.name) / "pki"
    pki.mkdir()
    originals = {}
    role_paths = {
        "client": ("kubelet-client-current.pem", "kubelet-client-updated.pem"),
        "serving": ("kubelet-server-current.pem", "kubelet-server-updated.pem"),
    }
    for role, (current, updated) in role_paths.items():
        if (role == "client" and existing_client) or (role == "serving" and existing_serving):
            target = role + "-prior.pem"
            (pki / target).write_bytes(("prior-" + role).encode())
            os.chmod(pki / target, 0o600)
            (pki / current).symlink_to(target)
        originals[role] = namespace["snapshot_link"](
            os.open(pki, os.O_RDONLY | os.O_DIRECTORY),
            str(pki / current), str(pki / updated), str(pki))
    return temp, pki, role_paths, originals


class InstallerFilesystemTests(unittest.TestCase):
    def exercise_pair(self, existing_client, existing_serving):
        temp, pki, role_paths, originals = make_case(existing_client, existing_serving)
        dirfd = os.open(pki, os.O_RDONLY | os.O_DIRECTORY)
        installed = {}
        before_targets = {role: (pki / f"{role}-prior.pem").read_bytes()
                          for role, exists in (("client", existing_client), ("serving", existing_serving)) if exists}
        try:
            for role, (current, _updated) in role_paths.items():
                combined = role + ".combined.pem"
                (pki / combined).write_bytes(("new-" + role).encode())
                info = namespace["_atomic_link"](dirfd, current, combined, "fixture-install-" + role,
                                                   str(pki), owner=(os.getuid(), os.getgid()))
                installed[role] = {"target": combined, "inode": info.st_ino, "device": info.st_dev}
            outcomes, restored = namespace["restore_both"](
                dirfd, originals, installed, "fixture-restore", str(pki))
            self.assertTrue(restored, outcomes)
            self.assertEqual(set(outcomes.values()),
                             {"removed_owned_install" if not originals[role]["state"] == "symlink"
                              else "restored_symlink" for role in role_paths})
            for role, (current, updated) in role_paths.items():
                actual = namespace["snapshot_link"](dirfd, str(pki / current), str(pki / updated), str(pki))
                if originals[role]["state"] == "absent":
                    self.assertFalse(os.path.lexists(pki / current))
                else:
                    self.assertEqual(actual["state"], "symlink")
                    self.assertEqual(actual["link_target"], originals[role]["link_target"])
                    for field in ("uid", "gid", "mode"):
                        self.assertEqual(actual["link_stat"][field], originals[role]["link_stat"][field])
                    self.assertEqual(actual["link_context"], originals[role]["link_context"])
                    self.assertEqual((pki / f"{role}-prior.pem").read_bytes(), before_targets[role])
        finally:
            os.close(dirfd)
            temp.cleanup()

    def test_all_absent_existing_combinations_restore(self):
        for client in (False, True):
            for serving in (False, True):
                with self.subTest(client=client, serving=serving):
                    self.exercise_pair(client, serving)

    def test_partial_restore_attempts_both_even_if_one_competing_writer(self):
        temp, pki, paths, originals = make_case(False, True)
        dirfd = os.open(pki, os.O_RDONLY | os.O_DIRECTORY)
        try:
            installed = {}
            for role, (current, _updated) in paths.items():
                combined = role + ".combined.pem"
                (pki / combined).write_bytes(b"new-" + role.encode())
                info = namespace["_atomic_link"](dirfd, current, combined, "fixture-install-" + role,
                                                   str(pki), owner=(os.getuid(), os.getgid()))
                installed[role] = {"target": combined, "inode": info.st_ino, "device": info.st_dev}
            # Simulate a competing writer replacing client link after our install.
            (pki / "kubelet-client-current.pem").unlink()
            (pki / "kubelet-client-current.pem").symlink_to("other-writer.pem")
            outcomes, restored = namespace["restore_both"](dirfd, originals, installed,
                                                            "fixture-partial", str(pki))
            self.assertFalse(restored)
            self.assertTrue(outcomes["client"].startswith("refused:"))
            self.assertEqual(outcomes["serving"], "restored_symlink")
            self.assertEqual(os.readlink(pki / "kubelet-client-current.pem"), "other-writer.pem")
            self.assertEqual(os.readlink(pki / "kubelet-server-current.pem"), "serving-prior.pem")
        finally:
            os.close(dirfd)
            temp.cleanup()

    def test_competing_link_refuses_absent_path_removal(self):
        temp, pki, paths, originals = make_case(False, False)
        dirfd = os.open(pki, os.O_RDONLY | os.O_DIRECTORY)
        try:
            current = paths["client"][0]
            (pki / "client.combined.pem").write_bytes(b"new")
            info = namespace["_atomic_link"](dirfd, current, "client.combined.pem", "fixture-owned",
                                               str(pki), owner=(os.getuid(), os.getgid()))
            owned = {"target": "client.combined.pem", "inode": info.st_ino, "device": info.st_dev}
            (pki / current).unlink()
            (pki / current).symlink_to("competitor.pem")
            with self.assertRaisesRegex(RuntimeError, "competing or invalid writer"):
                namespace["restore_one"](dirfd, originals["client"], owned,
                                          "fixture-refuse", str(pki))
            self.assertEqual(os.readlink(pki / current), "competitor.pem")
        finally:
            os.close(dirfd)
            temp.cleanup()

    def test_absolute_original_target_is_restored_exactly(self):
        temp, pki, paths, _ = make_case(False, False)
        dirfd = os.open(pki, os.O_RDONLY | os.O_DIRECTORY)
        try:
            current, updated = paths["client"]
            target = pki / "prior-absolute.pem"
            target.write_bytes(b"original")
            os.symlink(str(target), pki / current)
            original = namespace["snapshot_link"](dirfd, str(pki / current), str(pki / updated), str(pki))
            (pki / "client.combined.pem").write_bytes(b"new")
            info = namespace["_atomic_link"](dirfd, current, "client.combined.pem", "fixture-absolute",
                                               str(pki), owner=(os.getuid(), os.getgid()))
            owned = {"target": "client.combined.pem", "inode": info.st_ino, "device": info.st_dev}
            namespace["restore_one"](dirfd, original, owned, "fixture-absolute-restore", str(pki))
            self.assertEqual(os.readlink(pki / current), str(target))
            self.assertEqual(target.read_bytes(), b"original")
        finally:
            os.close(dirfd)
            temp.cleanup()

    def test_inactive_service_state_is_observed_without_error(self):
        class Result:
            returncode = 3
            stdout = b"inactive\n"
        with patch.object(namespace["subprocess"], "run", return_value=Result()):
            self.assertEqual(namespace["_service_state"]("kubelet"), "inactive")

    def test_broken_target_and_regular_current_are_rejected(self):
        temp, pki, paths, _originals = make_case(False, False)
        dirfd = os.open(pki, os.O_RDONLY | os.O_DIRECTORY)
        try:
            current, updated = paths["client"]
            (pki / current).write_text("not a symlink")
            with self.assertRaisesRegex(RuntimeError, "not a symlink"):
                namespace["snapshot_link"](dirfd, str(pki / current), str(pki / updated), str(pki))
            (pki / current).unlink()
            (pki / current).symlink_to("missing-target.pem")
            with self.assertRaises(FileNotFoundError):
                namespace["snapshot_link"](dirfd, str(pki / current), str(pki / updated), str(pki))
        finally:
            os.close(dirfd)
            temp.cleanup()


if __name__ == "__main__":
    unittest.main(verbosity=2)
