"""Bounded two-certificate kubelet installation template.

The reviewed private enrollment runner supplies the plan to execute_plan(). This module has no CLI. Importing this file has
no side effects; live service/filesystem mutation is only in execute_plan().

originals schema (one object per role, role keys client and serving):
  {"state":"absent", "path":"/var/lib/kubelet/pki/kubelet-client-current.pem",
   "updated_path":"...-updated.pem"}
or
  {"state":"symlink", "path":"...", "updated_path":"...-updated.pem",
   "link_target":"kubelet-client-<generation>.pem",
   "link_stat":{"uid":0,"gid":0,"mode":511,"inode":123,"device":456},
   "link_context":"system_u:object_r:...:s0",
   "target_stat":{"uid":0,"gid":0,"mode":384,"size":1234,"inode":789,
                   "device":456,"regular":true},
   "target_sha256":"...", "target_context":"system_u:object_r:...:s0"}
The target must be a regular, non-symlink basename in the pinned PKI directory.
The separate kubeconfig binding is {path, sha256, client_certificate, client_key};
references must resolve to the two expected current-link paths and the kubeconfig
must have no embedded/alternate credentials. configuration_hashes maps each
reviewed source/config path to its SHA-256 digest.
"""
import datetime as dt
import hashlib
import json
import os
import pathlib
import re
import stat
import subprocess
import time

PKI = "/var/lib/kubelet/pki"
ROLE_FILES = {
    "client": ("kubelet-client-current.pem", "kubelet-client-updated.pem"),
    "serving": ("kubelet-server-current.pem", "kubelet-server-updated.pem"),
}


def _fail(message):
    raise RuntimeError(message)


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _utc():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _run(args, timeout=20, input_bytes=None):
    result = subprocess.run(args, capture_output=True, timeout=timeout, input=input_bytes)
    if result.returncode:
        _fail("command failed: " + str(args[0]))
    return result.stdout


def _safe_regular_bytes(path):
    """Read a reviewed file without following its final path component."""
    fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            _fail("reviewed input is not a regular file: " + str(path))
        chunks = []
        while True:
            block = os.read(fd, 1024 * 1024)
            if not block:
                break
            chunks.append(block)
        return b"".join(chunks)
    finally:
        os.close(fd)


def _pki_fd(pki_path=PKI):
    info = os.lstat(pki_path)
    if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
        _fail("PKI path is not a real directory")
    return os.open(pki_path, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW)


def _name(path, pki_path=None):
    if os.path.isabs(path):
        if pki_path is None or os.path.dirname(path) != pki_path:
            _fail("expected a direct child of the pinned PKI directory")
        name = os.path.basename(path)
    else:
        name = path
    if name != os.path.basename(name) or name in ("", ".", ".."):
        _fail("expected a direct child of the pinned PKI directory")
    return name


def _xattr_at(dirfd, name, symlink=False):
    flags = os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW
    if symlink:
        # SELinux labels on symlinks are read through the pinned directory fd.
        pinned_path = "/proc/self/fd/" + str(dirfd) + "/" + name
        return os.getxattr(pinned_path, "security.selinux", follow_symlinks=False).decode().rstrip("\0")
    fd = os.open(name, flags, dir_fd=dirfd)
    try:
        return os.getxattr(fd, "security.selinux").decode().rstrip("\0")
    finally:
        os.close(fd)


def _target_snapshot(dirfd, target_name):
    target_name = _name(target_name)
    fd = os.open(target_name, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW, dir_fd=dirfd)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            _fail("credential target is not a regular file")
        chunks = []
        while True:
            block = os.read(fd, 1024 * 1024)
            if not block:
                break
            chunks.append(block)
        return {
            "target_stat": {"uid": info.st_uid, "gid": info.st_gid,
                            "mode": stat.S_IMODE(info.st_mode), "size": info.st_size,
                            "inode": info.st_ino, "device": info.st_dev,
                            "regular": True},
            "target_sha256": _sha(b"".join(chunks)),
            "target_context": _xattr_at(dirfd, target_name),
        }
    finally:
        os.close(fd)


def snapshot_link(dirfd, path, updated_path, pki_path=PKI):
    """Return a tagged absent/symlink state; reject broken or transitional slots."""
    name, updated = _name(path, pki_path), _name(updated_path, pki_path)
    try:
        os.stat(updated, dir_fd=dirfd, follow_symlinks=False)
    except FileNotFoundError:
        pass
    else:
        _fail("credential updated link exists; interrupted rotation state")
    try:
        link_info = os.stat(name, dir_fd=dirfd, follow_symlinks=False)
    except FileNotFoundError:
        return {"state": "absent", "path": os.path.join(pki_path, name),
                "updated_path": os.path.join(pki_path, updated)}
    if not stat.S_ISLNK(link_info.st_mode):
        _fail("credential current path is not a symlink")
    target = os.readlink(name, dir_fd=dirfd)
    target_name = _name(target, pki_path)
    result = {
        "state": "symlink", "path": os.path.join(pki_path, name),
        "updated_path": os.path.join(pki_path, updated), "link_target": target,
        "link_stat": {"uid": link_info.st_uid, "gid": link_info.st_gid,
                      "mode": stat.S_IMODE(link_info.st_mode), "inode": link_info.st_ino,
                      "device": link_info.st_dev},
        "link_context": _xattr_at(dirfd, name, symlink=True),
    }
    result.update(_target_snapshot(dirfd, target_name))
    return result


def _assert_same(expected, actual, label):
    if expected != actual:
        _fail(label + " differs from the reviewed snapshot")


def _atomic_link(dirfd, current_name, target, token, pki_path=PKI, owner=(0, 0)):
    _name(target, pki_path)
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", token):
        _fail("unsafe temporary link token")
    temp = "." + current_name + "." + token + ".tmp"
    try:
        os.stat(temp, dir_fd=dirfd, follow_symlinks=False)
    except FileNotFoundError:
        pass
    else:
        _fail("temporary link path already exists")
    os.symlink(target, temp, dir_fd=dirfd)
    replaced = False
    installed_info = None
    try:
        os.chown(temp, owner[0], owner[1], dir_fd=dirfd, follow_symlinks=False)
        os.replace(temp, current_name, src_dir_fd=dirfd, dst_dir_fd=dirfd)
        replaced = True
        installed_info = os.stat(current_name, dir_fd=dirfd, follow_symlinks=False)
        os.fsync(dirfd)
    except BaseException as exc:
        if replaced:
            # Let the caller journal and restore the exact inode even when the
            # directory flush failed after rename.
            exc.installed_link = installed_info
        else:
            try:
                os.unlink(temp, dir_fd=dirfd)
                os.fsync(dirfd)
            except OSError:
                pass
        raise
    return installed_info


def _current_owned_install(dirfd, name, installed):
    try:
        info = os.stat(name, dir_fd=dirfd, follow_symlinks=False)
        target = os.readlink(name, dir_fd=dirfd)
    except OSError:
        return False
    return (stat.S_ISLNK(info.st_mode) and target == installed["target"]
            and info.st_dev == installed["device"] and info.st_ino == installed["inode"])


def _assert_restored(original, actual, label):
    if original["state"] == "absent":
        _assert_same(original, actual, label)
        return
    for key in ("state", "path", "updated_path", "link_target", "link_context",
                "target_stat", "target_sha256", "target_context"):
        _assert_same(original[key], actual[key], label + " " + key)
    for key in ("uid", "gid", "mode"):
        _assert_same(original["link_stat"][key], actual["link_stat"][key],
                     label + " link metadata " + key)


def restore_one(dirfd, original, installed, token, pki_path=PKI):
    """Restore one path only if it is unchanged original or our exact installed link."""
    name = _name(original["path"], pki_path)
    updated_path = original["updated_path"]
    try:
        current = snapshot_link(dirfd, original["path"], updated_path, pki_path)
    except Exception as exc:
        _fail("competing or invalid writer at " + name + ": " + str(exc))
    if current == original:
        return "already_original"
    # Target evidence is checked independently before touching the link.
    if original["state"] == "symlink":
        target_now = _target_snapshot(dirfd, _name(original["link_target"], pki_path))
        expected_target = {key: original[key] for key in ("target_stat", "target_sha256", "target_context")}
        _assert_same(expected_target, target_now, "original target")
    if not _current_owned_install(dirfd, name, installed):
        _fail("competing writer at " + name + "; refusing restoration")
    if original["state"] == "absent":
        os.unlink(name, dir_fd=dirfd)
        os.fsync(dirfd)
        return "removed_owned_install"
    _atomic_link(dirfd, name, original["link_target"], token, pki_path,
                 (original["link_stat"]["uid"], original["link_stat"]["gid"]))
    # Restore and verify the policy label of the link; target metadata is untouched.
    _run(["chcon", "-h", original["link_context"], os.path.join(pki_path, name)])
    check_link = snapshot_link(dirfd, original["path"], updated_path, pki_path)
    # A recreated symlink necessarily gets a new inode; all restorable metadata,
    # target identity/content and labels must still match the original.
    _assert_restored(original, check_link, "restored link")
    return "restored_symlink"


def restore_both(dirfd, originals, installed_by_role, token, pki_path=PKI):
    """Best-effort independent restoration followed by a two-path verification."""
    outcomes = {}
    for role, original in originals.items():
        installed = installed_by_role.get(role)
        try:
            if installed is None:
                actual = snapshot_link(dirfd, original["path"], original["updated_path"], pki_path)
                _assert_same(original, actual, role + " untouched path")
                outcomes[role] = "already_original"
            else:
                outcomes[role] = restore_one(dirfd, original, installed,
                                             token + "-" + role, pki_path)
        except Exception as exc:
            outcomes[role] = "refused: " + str(exc)
    verified = True
    for role, original in originals.items():
        try:
            actual = snapshot_link(dirfd, original["path"], original["updated_path"], pki_path)
            _assert_restored(original, actual, role + " final restoration")
        except Exception as exc:
            verified = False
            outcomes[role + "_verification"] = "failed: " + str(exc)
    return outcomes, verified


def _journal(folder, result, phase):
    result["phase"] = phase
    result["updated_utc"] = _utc()
    temp = folder / (".installation-journal." + str(os.getpid()) + ".tmp")
    data = (json.dumps(result, sort_keys=True, indent=2) + "\n").encode()
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW, 0o600)
    try:
        os.fchown(fd, 0, 0)
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb", closefd=False) as stream:
            stream.write(data)
            stream.flush()
            os.fsync(fd)
    finally:
        os.close(fd)
    os.replace(temp, folder / "installation-journal.json")
    dfd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC | os.O_NOFOLLOW)
    try:
        os.fsync(dfd)
    finally:
        os.close(dfd)


def _service_state(unit):
    # systemctl is-active returns nonzero for ordinary inactive/failed states;
    # keep those as observations instead of treating the expected stop as an error.
    result = subprocess.run(["systemctl", "is-active", unit], capture_output=True, timeout=10)
    state = result.stdout.decode(errors="replace").strip()
    if state in ("active", "inactive", "failed", "activating", "deactivating", "unknown"):
        return state
    _fail("could not determine service state for " + unit)


def _running_container_ids():
    raw = json.loads(_run(["crictl", "ps", "-o", "json"]))
    return sorted(row["id"] for row in raw.get("containers", [])
                  if row.get("state") == "CONTAINER_RUNNING")


def _identity_and_hash_preflight(plan):
    if os.geteuid() != 0:
        _fail("installer requires uid 0")
    now = dt.datetime.now(dt.timezone.utc).timestamp()
    if now >= float(plan["latest_install_start_timestamp"]):
        _fail("latest installation start time has passed")
    if os.uname().release != plan["kernel_release"]:
        _fail("kernel release changed")
    if os.uname().nodename != plan["node_name"]:
        _fail("node name changed")
    machine_id = _safe_regular_bytes("/etc/machine-id").strip()
    if _sha(machine_id) != plan["machine_id_hash"]:
        _fail("machine identity changed")
    raw_version = _run(["kubelet", "--version=raw"]).decode(errors="strict")
    if "GitCommit:\"" + plan["actual_git_commit"] + "\"" not in raw_version:
        _fail("kubelet source commit differs")
    for path, digest in plan["configuration_hashes"].items():
        if _sha(_safe_regular_bytes(path)) != digest:
            _fail("reviewed source/config hash changed: " + path)
    # The kubeconfig is a separate binding and cannot be hidden in the generic map.
    binding = plan["kubeconfig"]
    content = _safe_regular_bytes(binding["path"])
    if plan["configuration_hashes"].get(binding["path"]) != binding["sha256"]:
        _fail("kubeconfig must also be present in configuration_hashes")
    if _sha(content) != binding["sha256"]:
        _fail("kubeconfig changed")
    text = content.decode("utf-8")
    if re.search(r"(?m)^\s*(client-certificate-data|client-key-data|token|tokenFile|exec|auth-provider)\s*:", text):
        _fail("kubeconfig contains embedded or alternate credentials")
    refs = {}
    for key, value in re.findall(r"(?m)^\s*(client-certificate|client-key)\s*:\s*([^\s#]+)", text):
        refs[key] = value.strip("\"'")
    expected = {"client-certificate": binding["client_certificate"],
                "client-key": binding["client_key"]}
    if refs != expected:
        _fail("kubeconfig client file references differ")
    if not os.path.isabs(expected["client-certificate"]) or not os.path.isabs(expected["client-key"]):
        _fail("kubeconfig references must be absolute")
    if _service_state("kubelet") != "active" or _service_state("crio") != "active":
        _fail("kubelet and CRI-O must both be active before installation")
    unit = _run(["systemctl", "cat", "kubelet"])
    if _sha(unit) != plan["kubelet_unit_hash"]:
        _fail("kubelet stop semantics binding changed")


def _stage_pair(folder, role, data, dirfd, run_id):
    key_path = data["guest_key_path"]
    key = _safe_regular_bytes(key_path)
    key_info = os.stat(key_path, follow_symlinks=False)
    if (not stat.S_ISREG(key_info.st_mode) or key_info.st_uid != 0 or key_info.st_gid != 0
            or stat.S_IMODE(key_info.st_mode) != 0o600):
        _fail("guest private key must be root-owned mode 0600")
    cert = data["certificate_pem"].encode()
    if b"PRIVATE KEY" in cert:
        _fail("certificate field contains private key material")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", run_id):
        _fail("unsafe run id for combined credential filename")
    # Current credential symlinks resolve inside the pinned PKI directory. Stage
    # the verified pair as a direct child so the installed link can stay basename-only.
    combined_name = "kubelet-" + role + "-" + run_id + ".combined.pem"
    combined = pathlib.Path(PKI) / combined_name
    fd = os.open(combined_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC | os.O_NOFOLLOW,
                 0o600, dir_fd=dirfd)
    try:
        os.fchown(fd, 0, 0)
        os.fchmod(fd, 0o600)
        payload = cert.rstrip() + b"\n" + key
        with os.fdopen(fd, "wb", closefd=False) as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(fd)
    finally:
        os.close(fd)
    _run(["restorecon", "-F", str(combined)])
    _run(["matchpathcon", "-V", str(combined)])
    _run(["openssl", "x509", "-in", str(combined), "-noout", "-checkend", "0"])
    pub = _run(["openssl", "x509", "-in", str(combined), "-pubkey", "-noout"])
    der = _run(["openssl", "pkey", "-pubin", "-outform", "DER"], input_bytes=pub)
    cert_spki = _sha(der)
    if cert_spki != data["spki_sha256"]:
        _fail("combined certificate SPKI does not match issued role")
    key_der = _run(["openssl", "pkey", "-in", str(combined), "-pubout", "-outform", "DER"])
    if _sha(key_der) != cert_spki:
        _fail("combined certificate and private key do not match")
    _run(["openssl", "pkey", "-in", str(combined), "-noout", "-check"])
    info = os.stat(combined, follow_symlinks=False)
    if info.st_uid != 0 or info.st_gid != 0 or stat.S_IMODE(info.st_mode) != 0o600:
        _fail("combined PEM ownership/mode changed")
    return combined


def execute_plan(plan):
    folder = pathlib.Path(plan["directory"])
    result = {"started_utc": _utc(), "roles": {}, "service_actions": [],
              "plan_run_id": plan["run_id"], "node_name": plan["node_name"]}
    dirfd = -1
    stop_attempted = False
    stop_done = False
    start_attempted = False
    try:
        _identity_and_hash_preflight(plan)
        if folder.is_symlink() or not folder.is_dir():
            _fail("journal directory must be an existing real directory")
        folder_info = folder.stat()
        pki_info = os.lstat(PKI)
        if folder_info.st_uid != 0 or stat.S_IMODE(folder_info.st_mode) != 0o700 or folder_info.st_dev != pki_info.st_dev:
            _fail("journal directory must be root-owned mode 0700 on the PKI filesystem")
        _run(["restorecon", "-F", str(folder)])
        dirfd = _pki_fd()
        for role, (current, updated) in ROLE_FILES.items():
            actual = snapshot_link(dirfd, os.path.join(PKI, current), os.path.join(PKI, updated))
            _assert_same(plan["originals"][role], actual, role + " original link")
            entry = {"original": actual, "installed": None, "combined": None}
            result["roles"][role] = entry
        _journal(folder, result, "preflight_passed")
        for role, data in plan["roles"].items():
            combined = _stage_pair(folder, role, data, dirfd, plan["run_id"])
            result["roles"][role]["combined"] = str(combined)
            _journal(folder, result, "staged_" + role)
        os.fsync(dirfd)
        # Close race between preparation and the single planned service stop.
        _identity_and_hash_preflight(plan)
        for role, (current, updated) in ROLE_FILES.items():
            actual = snapshot_link(dirfd, os.path.join(PKI, current), os.path.join(PKI, updated))
            _assert_same(plan["originals"][role], actual, role + " link before stop")
        before_ids = _running_container_ids()
        result["running_container_ids_before_stop"] = before_ids
        _journal(folder, result, "both_pairs_staged_before_stop")
        stop_attempted = True
        _run(["systemctl", "stop", "kubelet"], timeout=205)
        stop_done = True
        if _service_state("kubelet") != "inactive":
            _fail("kubelet did not become inactive")
        result["service_actions"].append("stop kubelet")
        _journal(folder, result, "kubelet_stopped")
        if _service_state("crio") != "active" or _running_container_ids() != before_ids:
            _fail("CRI-O or a previously running workload container changed during stop")
        # Recheck both slots while stopped; never replace over a concurrent update.
        for role, (current, updated) in ROLE_FILES.items():
            actual = snapshot_link(dirfd, os.path.join(PKI, current), os.path.join(PKI, updated))
            _assert_same(plan["originals"][role], actual, role + " link while stopped")
        for role, (current, _updated) in ROLE_FILES.items():
            combined = result["roles"][role]["combined"]
            original = result["roles"][role]["original"]
            link_owner = (original.get("link_stat", {}).get("uid", 0), original.get("link_stat", {}).get("gid", 0))
            try:
                entry = _atomic_link(dirfd, current, os.path.basename(combined),
                                     plan["run_id"] + "-install-" + role, owner=link_owner)
            except Exception as install_exc:
                partial = getattr(install_exc, "installed_link", None)
                if partial is not None:
                    result["roles"][role]["installed"] = {"target": os.path.basename(combined),
                                                           "inode": partial.st_ino, "device": partial.st_dev}
                raise
            result["roles"][role]["installed"] = {"target": os.path.basename(combined),
                                                   "inode": entry.st_ino, "device": entry.st_dev}
            _journal(folder, result, "installed_" + role)
        for role, (current, updated) in ROLE_FILES.items():
            actual = snapshot_link(dirfd, os.path.join(PKI, current), os.path.join(PKI, updated))
            installed = result["roles"][role]["installed"]
            if not _current_owned_install(dirfd, current, installed):
                _fail(role + " link changed after installation")
            _run(["restorecon", "-F", os.path.join(PKI, current)])
            _run(["matchpathcon", "-V", os.path.join(PKI, current)])
            # Validate link target's combined credential pair and policy label again.
            _run(["matchpathcon", "-V", result["roles"][role]["combined"]])
        _journal(folder, result, "both_links_validated_before_start")
        start_attempted = True
        _run(["systemctl", "start", "kubelet"], timeout=35)
        result["service_actions"].append("start kubelet")
        for _ in range(18):
            if _service_state("kubelet") == "active":
                result["finished_utc"] = _utc()
                _journal(folder, result, "kubelet_started_with_both_pairs")
                return result
            time.sleep(2)
        _fail("kubelet did not become active; preserving installed state for parking")
    except BaseException as exc:
        result["error"] = str(exc)
        # Once start was attempted, preserve the evidence and leave repair/restart to
        # the bounded operator process. Before that boundary, attempt both restorations.
        if stop_attempted and not start_attempted and dirfd >= 0:
            originals = {role: plan["originals"][role] for role in ROLE_FILES}
            installed = {role: result.get("roles", {}).get(role, {}).get("installed")
                         for role in ROLE_FILES}
            restore_results, restored_both = restore_both(
                dirfd, originals, installed, plan["run_id"] + "-restore")
            result["restoration"] = restore_results
            result["restored_both_prior_links"] = restored_both
            try:
                _journal(folder, result, "prestart_failure_restored" if restored_both else "prestart_failure_restore_incomplete")
            except Exception as journal_exc:
                result["journal_error"] = str(journal_exc)
            if restored_both and _service_state("kubelet") in ("inactive", "failed"):
                try:
                    start_attempted = True
                    _run(["systemctl", "start", "kubelet"], timeout=35)
                    result["service_actions"].append("start kubelet with verified restored links")
                except Exception as restart_exc:
                    result["rollback_start_error"] = str(restart_exc)
        try:
            _journal(folder, result, "failed_evidence_preserved")
        except Exception as journal_exc:
            result["journal_error"] = str(journal_exc)
        raise
    finally:
        if dirfd >= 0:
            os.close(dirfd)

