"""test_s_gpu_lock_dir.py: the GPU lock folder a profile names (gpu.lock_dir): setup makes it, doctor checks it,
and the lock's message names it, on the system Python (3.9).

    scripts/run-tests.sh test_s_gpu_lock_dir

- setup makes the folder the profile's gpu.lock_dir names, 0700, with every missing folder above it (each 0700),
  so a profile copied into a fresh home works; one that is there already is checked and never changed; a model
  process can then take the lock there;
- setup refuses (exit 3, nothing made) a lock folder that is a home folder or holds one, lies in another account's
  home folder or in a system folder, or, under the test hooks, in the account's own home outside HOME; /usr/local,
  /tmp and the per-user temp folders stay allowed;
- a lock folder setup can't make or write is a problem (exit 1) naming gpu.lock_dir;
- doctor fails when the folder is missing and no model process could make it (its parent gone), isn't writable,
  or holds a gpu.lock that can't be opened, each with the fix; it warns when the folder is missing but a model
  process would make it, and says only info on a profile that runs no model;
- the lock's own error, when the folder's parent is missing, names gpu.lock_dir and `hayfind setup`;
- setup, doctor and a model process use one path, `..` included: setup makes the folders that path goes
  through, and refuses it by where it resolves (links, then each `..`);
- a folder that is there but another account owns, or other accounts may write in (0777, 1777, 0770), is a
  setup problem (exit 1) left as it is, and a doctor warning with `chmod 700` as the fix.

Every run is a subprocess on this interpreter with a temp HOME and temp state; tmutil and launchctl are stand-ins.
No folder outside the temp tree is ever made: the refusals of the account's own home are checked in this process
without making anything. stdlib only; runs on /usr/bin/python3 3.9 and the venv (test_v_setup_pins_and_lock).
"""
from __future__ import annotations

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from _harness import SRC, require_temp_home   # noqa: E402

require_temp_home("test_s_gpu_lock_dir")

from test_s_doctor import Doctor, tools                         # noqa: E402
from hayfind import setup as S                                  # noqa: E402

TAKE_LOCK = r"""import sys
sys.path.insert(0, sys.argv[1])
from hayfind import common as C, gpu
try:
    g = gpu.GpuLock("embed", [])
    print("held" if g.acquire(0) else "busy", C.GPU.lock)
    g.release()
except FileNotFoundError as e:
    print("FileNotFoundError", e)
"""


def mode(p):
    return stat.S_IMODE(os.stat(p).st_mode)


class LockWorld(Doctor):
    def lock_profile(self, lock_dir, **extra):
        data = tools()
        data["gpu"] = {"lock_dir": lock_dir}
        data.update(extra)
        return self.profile(data)

    def take_lock(self, prof):
        """A model process taking the lock under this profile, in a child: ("held"|"busy", lock path) or
        ("FileNotFoundError", its message)."""
        env = self.env(HAYFIND_PROFILE=prof, HAYFIND_HOME=self.state)
        r = subprocess.run([sys.executable, "-I", "-B", "-c", TAKE_LOCK, str(SRC)], env=env, capture_output=True,
                           text=True, timeout=60, cwd=self.root, stdin=subprocess.DEVNULL)
        return r.stdout.strip().split(" ", 1), r


class TestSetupMakesTheLockFolder(unittest.TestCase):
    def setUp(self):
        self.w = LockWorld(self)

    def test_setup_makes_it_0700_with_every_missing_folder_above_it(self):
        w = self.w
        prof = w.lock_profile("~/gpu-parent/deeper/gpu")
        lock = os.path.join(w.home, "gpu-parent", "deeper", "gpu")
        (word, _), _ = w.take_lock(prof)
        self.assertEqual(word, "FileNotFoundError", "before setup no model process can take the lock")
        r = w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("GPU lock folder %s: made (0700, with 2 missing folder(s) above it)" % lock, r.stdout)
        for p in (os.path.join(w.home, "gpu-parent"), os.path.join(w.home, "gpu-parent", "deeper"), lock):
            self.assertEqual(mode(p), 0o700, p)
        (word, path), r2 = w.take_lock(prof)
        self.assertEqual((word, path), ("held", os.path.join(lock, "gpu.lock")), r2.stdout + r2.stderr)
        r = w.setup("--no-deploy", HAYFIND_PROFILE=prof)                  # again: there, checked
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("GPU lock folder %s: there" % lock, r.stdout)
        rc, c, out = w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual(rc, 0, json.dumps(out, indent=1))
        self.assertEqual(c["gpu_lock"]["level"], "ok", c["gpu_lock"])
        self.assertIn("gpu.lock_dir", c["gpu_lock"]["message"])

    def test_one_that_is_there_is_checked_never_changed(self):
        w = self.w
        lock = os.path.join(w.home, "locks")
        os.mkdir(lock, 0o755)
        os.chmod(lock, 0o755)
        prof = w.lock_profile("~/locks")
        r = w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(mode(lock), 0o755, "an existing lock folder keeps its mode")
        self.assertEqual(os.listdir(lock), [])

    def test_no_lock_dir_means_the_state_folders_run(self):
        w = self.w
        prof = w.profile(tools())
        r = w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn("GPU lock folder", r.stdout)
        self.assertEqual(mode(os.path.join(w.state, "run")), 0o700)
        rc, c, out = w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual(rc, 0, json.dumps(out, indent=1))
        self.assertEqual(c["gpu_lock"]["level"], "ok", c["gpu_lock"])
        self.assertIn("run/", c["gpu_lock"]["message"])

    def test_plan_names_it_and_makes_nothing(self):
        w = self.w
        prof = w.lock_profile("~/gpu-parent/gpu")
        before = w.listing()
        r = w.setup("--plan", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("GPU lock folder %s (the profile's gpu.lock_dir): made 0700"
                      % os.path.join(w.home, "gpu-parent", "gpu"), r.stdout)
        self.assertEqual(w.listing(), before)

    def test_a_file_in_the_way_is_a_problem(self):
        w = self.w
        with open(os.path.join(w.home, "afile"), "w") as f:
            f.write("x")
        prof = w.lock_profile("~/afile/gpu")
        r = w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("gpu.lock_dir", r.stdout)
        self.assertIn("isn't a folder", r.stdout)

    def test_a_folder_it_cant_write_is_a_problem(self):
        w = self.w
        lock = os.path.join(w.home, "ro")
        os.mkdir(lock, 0o500)
        self.addCleanup(os.chmod, lock, 0o700)
        if os.access(lock, os.W_OK):
            self.skipTest("this account writes a 0500 folder (root)")
        prof = w.lock_profile("~/ro")
        r = w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("isn't writable by this account", r.stdout)
        self.assertIn("gpu.lock_dir", r.stdout)


class TestSetupRefusesALockFolder(unittest.TestCase):
    def setUp(self):
        self.w = LockWorld(self)
        self.fake_users = os.path.realpath(tempfile.mkdtemp(prefix="hf-users-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.fake_users, True)
        for n in ("alice", "Shared"):
            os.mkdir(os.path.join(self.fake_users, n))

    def problem(self, path, **env):
        e = {"HOME": self.w.home}
        e.update(env)
        with mock.patch.object(S, "USERS", self.fake_users):
            return S.lock_dir_problem(path, e)

    def test_system_folders_are_refused(self):
        for p in ("/System/hf", "/Library/hayfind/gpu", "/usr/share/hf", "/bin/hf", "/sbin/hf", "/etc/hf",
                  "/private/etc/hf", "/var/db/hf", "/private/var/db/hf", "/Applications/hf", "/cores/hf", "/dev/hf"):
            with self.subTest(p=p):
                self.assertRegex(self.problem(p) or "", "a system folder")

    def test_temp_folders_and_usr_local_stay_allowed(self):
        for p in ("/usr/local/var/hayfind/gpu", "/tmp/hf-lock-test/gpu", "/private/tmp/hf-x",
                  "/private/var/folders/zz/hf", "/var/tmp/hf-x", os.path.join(self.w.home, "gpu")):
            with self.subTest(p=p):
                self.assertIsNone(self.problem(p))

    def test_a_home_folder_or_one_holding_it_is_refused(self):
        for p in ("/", "/Users", os.path.dirname(self.w.home), self.w.home):
            with self.subTest(p=p):
                self.assertIn("or holds it", self.problem(p) or "")

    def test_another_accounts_home_is_refused_and_shared_is_not(self):
        alice = os.path.join(self.fake_users, "alice", "gpu")
        self.assertIn("another account's home folder", self.problem(alice) or "")
        self.assertIsNone(self.problem(os.path.join(self.fake_users, "Shared", "gpu")))

    def test_the_test_hooks_never_make_one_in_the_accounts_own_home(self):
        inside = os.path.join(S.account_home(), ".hf-never-made-by-a-test", "gpu")
        self.assertIn("test hooks", self.problem(inside, HAYFIND_FAKE_MODELS="1") or "")
        self.assertIsNone(self.problem(inside))                     # outside the test hooks: the account's own home
        with self.assertRaises(S.SetupError) as cm:
            with mock.patch.object(S, "USERS", self.fake_users):
                S.check_lock_dir(inside, {"HOME": self.w.home, "HAYFIND_FAKE_MODELS": "1"})
        self.assertEqual(cm.exception.code, S.EXIT_REFUSED)
        self.assertIn("gpu.lock_dir", str(cm.exception))
        self.assertFalse(os.path.lexists(os.path.dirname(inside)))

    def test_setup_refuses_before_anything_is_made(self):
        w = self.w
        for p in ("/Library/hayfind-test-lock/gpu", "/var/db/hayfind-test-lock"):
            with self.subTest(p=p):
                prof = w.lock_profile(p)
                before = w.listing()
                for args in (("--no-deploy",), ("--plan",)):
                    r = w.setup(*args, HAYFIND_PROFILE=prof)
                    self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
                    self.assertIn("gpu.lock_dir", r.stderr)
                    self.assertIn("a system folder", r.stderr)
                    self.assertFalse(os.path.exists(w.state))
                    self.assertEqual(w.listing(), before)
                self.assertFalse(os.path.lexists(p))


class TestDoctorChecksTheLockFolder(unittest.TestCase):
    def setUp(self):
        self.w = LockWorld(self)

    def ready(self, lock_dir, **extra):
        prof = self.w.lock_profile(lock_dir, **extra)
        r = self.w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return prof

    def test_a_missing_folder_whose_parent_is_gone_fails(self):
        w = self.w
        prof = self.ready("~/gpu-parent/gpu")
        shutil.rmtree(os.path.join(w.home, "gpu-parent"))
        rc, c, out = w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual(rc, 3, json.dumps(out, indent=1))
        g = c["gpu_lock"]
        self.assertEqual(g["level"], "fail", g)
        self.assertIn("gpu.lock_dir", g["message"])
        self.assertIn("every search by meaning fails", g["message"])
        self.assertIn("hayfind setup", g["hint"])
        r = w.setup("--no-deploy", HAYFIND_PROFILE=prof)                  # the fix the hint names
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rc, c, out = w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual((rc, c["gpu_lock"]["level"]), (0, "ok"), json.dumps(out, indent=1))

    def test_a_missing_folder_a_model_process_would_make_warns(self):
        w = self.w
        prof = self.ready("~/gpu-parent/gpu")
        os.rmdir(os.path.join(w.home, "gpu-parent", "gpu"))
        rc, c, out = w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual(rc, 0, json.dumps(out, indent=1))
        self.assertEqual(c["gpu_lock"]["level"], "warn", c["gpu_lock"])
        self.assertIn("first model process makes it", c["gpu_lock"]["message"])

    def test_a_folder_it_cant_write_fails(self):
        w = self.w
        prof = self.ready("~/gpu-parent/gpu")
        lock = os.path.join(w.home, "gpu-parent", "gpu")
        os.chmod(lock, 0o500)
        self.addCleanup(os.chmod, lock, 0o700)
        if os.access(lock, os.W_OK):
            self.skipTest("this account writes a 0500 folder (root)")
        rc, c, out = w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual(rc, 3, json.dumps(out, indent=1))
        self.assertEqual(c["gpu_lock"]["level"], "fail", c["gpu_lock"])
        self.assertIn("isn't writable", c["gpu_lock"]["message"])

    def test_a_lock_it_cant_open_fails(self):
        w = self.w
        prof = self.ready("~/gpu-parent/gpu")
        lock = os.path.join(w.home, "gpu-parent", "gpu", "gpu.lock")
        with open(lock, "w"):
            pass
        os.chmod(lock, 0)
        self.addCleanup(os.chmod, lock, 0o600)
        if os.access(lock, os.R_OK | os.W_OK):
            self.skipTest("this account opens a 000 file (root)")
        rc, c, out = w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual(rc, 3, json.dumps(out, indent=1))
        self.assertIn("can't open", c["gpu_lock"]["message"])

    def test_a_profile_that_runs_no_model_says_info_only(self):
        w = self.w
        prof = self.ready("~/gpu-parent/gpu", tier="exact", models={"embedder": None, "reranker": None})
        shutil.rmtree(os.path.join(w.home, "gpu-parent"))
        rc, c, out = w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual(c["gpu_lock"]["level"], "info", c["gpu_lock"])
        self.assertEqual(rc, 0, json.dumps(out, indent=1))

    def test_doctor_writes_nothing(self):
        w = self.w
        prof = self.ready("~/gpu-parent/gpu")
        shutil.rmtree(os.path.join(w.home, "gpu-parent"))
        before = w.listing()
        w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual(w.listing(), before)


class TestTheLocksMessage(unittest.TestCase):
    def test_a_missing_parent_names_gpu_lock_dir_and_setup(self):
        w = LockWorld(self)
        prof = w.lock_profile("~/gpu-parent/gpu")
        os.mkdir(w.state, 0o700)
        (word, msg), r = w.take_lock(prof)
        self.assertEqual(word, "FileNotFoundError", r.stdout + r.stderr)
        self.assertIn("gpu.lock_dir", msg)
        self.assertIn("`hayfind setup --no-deploy` makes", msg)
        self.assertIn(os.path.join(w.home, "gpu-parent"), msg)
        self.assertFalse(os.path.exists(os.path.join(w.home, "gpu-parent")), "the lock never makes the parent")



class TestOnePathForTheLock(unittest.TestCase):
    """Setup, doctor and every model process use the lock folder by the same path, `..` and all."""

    def setUp(self):
        self.w = LockWorld(self)

    def test_a_dotdot_path_is_made_where_the_lock_looks(self):
        w = self.w
        prof = w.lock_profile("~/a/../gpu")
        spelled = os.path.join(w.home, "a", "..", "gpu")
        (word, _), _ = w.take_lock(prof)
        self.assertEqual(word, "FileNotFoundError", "before setup no model process can take the lock")
        r = w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("GPU lock folder %s: made (0700, with 1 missing folder(s) above it)" % spelled, r.stdout)
        for p in (os.path.join(w.home, "a"), os.path.join(w.home, "gpu")):
            self.assertEqual(mode(p), 0o700, p)
        rc, c, out = w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual(rc, 0, json.dumps(out, indent=1))
        self.assertEqual(c["gpu_lock"]["level"], "ok", c["gpu_lock"])
        (word, path), r2 = w.take_lock(prof)
        self.assertEqual(word, "held", r2.stdout + r2.stderr)
        self.assertEqual(os.path.realpath(path), os.path.join(w.home, "gpu", "gpu.lock"))
        r = w.setup("--no-deploy", HAYFIND_PROFILE=prof)                  # again: there, checked
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("GPU lock folder %s: there" % spelled, r.stdout)

    def test_a_dotdot_path_whose_folder_is_there_is_checked(self):
        w = self.w
        os.mkdir(os.path.join(w.home, "gpu"), 0o777)
        os.chmod(os.path.join(w.home, "gpu"), 0o777)
        prof = w.lock_profile("~/a/../gpu")
        r = w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("writable by other accounts", r.stdout)
        self.assertEqual(mode(os.path.join(w.home, "gpu")), 0o777, "never changed")

    def test_a_dotdot_path_into_a_system_folder_is_refused_before_anything_is_made(self):
        w = self.w
        up = "../" * (len(os.path.realpath(w.home).strip("/").split("/")) + 3)
        prof = w.lock_profile("~/a/" + up + "Library/hayfind-test-lock/gpu")
        before = w.listing()
        r = w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("a system folder", r.stderr)
        self.assertEqual(w.listing(), before)
        self.assertFalse(os.path.lexists(os.path.join(w.home, "a")))
        self.assertFalse(os.path.lexists("/Library/hayfind-test-lock"))


class TestASharedLockFolder(unittest.TestCase):
    """A lock folder that is there but other accounts may write in, or another account owns: setup says it is a
    problem (exit 1) and leaves it as it is; doctor warns with the fix."""

    def setUp(self):
        self.w = LockWorld(self)

    def shared(self, perm):
        """~/shared-gpu made with mode `perm` (each one the owner can still remove)."""
        lock = os.path.join(self.w.home, "shared-gpu")
        os.mkdir(lock)
        os.chmod(lock, perm)
        return lock

    def test_setup_says_it_is_a_problem_and_changes_nothing(self):
        w = self.w
        for perm, word in ((0o777, "writable by other accounts (mode 0777)"),
                           (0o1777, "writable by other accounts (mode 1777)"),
                           (0o770, "writable by other accounts (mode 0770)")):
            with self.subTest(perm=oct(perm)):
                lock = self.shared(perm)
                prof = w.lock_profile("~/shared-gpu")
                r = w.setup("--no-deploy", HAYFIND_PROFILE=prof)
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertIn(word, r.stdout)
                self.assertIn("gpu.lock_dir", r.stdout)
                self.assertIn("chmod 700", r.stdout)
                self.assertEqual(stat.S_IMODE(os.stat(lock).st_mode), perm, "never changed")
                self.assertEqual(os.listdir(lock), [])
                os.chmod(lock, 0o700)
                os.rmdir(lock)

    def test_doctor_warns_with_the_fix(self):
        w = self.w
        prof = w.lock_profile("~/shared-gpu")
        r = w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        lock = os.path.join(w.home, "shared-gpu")
        os.chmod(lock, 0o777)
        self.addCleanup(os.chmod, lock, 0o700)
        rc, c, out = w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual(rc, 0, json.dumps(out, indent=1))
        g = c["gpu_lock"]
        self.assertEqual(g["level"], "warn", g)
        self.assertIn("writable by other accounts", g["message"])
        self.assertIn("chmod 700 %s" % lock, g["hint"])
        self.assertEqual(mode(lock), 0o777, "doctor changes nothing")
        os.chmod(lock, 0o700)
        rc, c, out = w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual((rc, c["gpu_lock"]["level"]), (0, "ok"), json.dumps(out, indent=1))

    def test_another_accounts_folder_is_named(self):
        lock = self.shared(0o700)
        me = os.getuid()
        self.assertIsNone(S.shared_lock_dir(lock))
        with mock.patch.object(S.os, "getuid", return_value=me + 1):
            self.assertIn("owned by another account (uid %d)" % me, S.shared_lock_dir(lock) or "")
            said = []
            why = S.make_lock_dir(lock, said.append)
        self.assertIn("owned by another account", why or "")
        self.assertEqual(said, [])

    def test_a_folder_setup_makes_is_its_own(self):
        w = self.w
        prof = w.lock_profile("~/p/gpu")
        r = w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIsNone(S.shared_lock_dir(os.path.join(w.home, "p", "gpu")))


if __name__ == "__main__":
    unittest.main()
