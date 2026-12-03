"""_state_folder_make_checks.py: the folders hayfind makes inside the state folder, and its one wording for a missing
state folder. test_s_state_folder_make (/usr/bin/python3) and test_v_state_folder_make (the venv) run these checks,
each on its own interpreter.

Only `hayfind setup` makes the state folder (0700, excluded from Time Machine before anything lands in it), and it
leaves each folder in it 0700. Every other place that makes a folder inside it goes through
hayfind.statefolder.make(), and the job's shell programs through their state_dir function:

- HelperChecks: make() never makes the state folder (without one it raises Missing, a FileNotFoundError whose text is
  the one wording), makes each missing folder below it 0700 whatever the umask, closes one it finds open to other
  accounts and leaves the state folder itself and a link as they are; a folder outside the state folder is made with
  its parents, as before.
- MakerChecks: each place that makes a folder inside the state folder, called in a child on this interpreter: with
  the state folder missing under a missing folder it makes nothing (the ones that would make a folder in it refuse
  with the one wording; notify falls back to the logs folder outside it, the plug-in deploy switch to none); with the
  state folder there, every folder it makes is 0700 under the umasks 022 and 277, and every folder it uses that was
  left open is 0700 afterwards (but the GPU lock folder, which a model process only makes when it isn't there).
- RefusalChecks: `hayfind pages`, `hayfind collect`, the re-derive steps and deploy.sh refuse without a state folder
  in that one wording and make nothing; collect.run() and derived.open_store() raise it too.
- JobScriptChecks (stdlib file only): run_job.sh, job_steps.sh and deploy.sh share one state_dir function, which
  makes each folder 0700 one level at a time and never the state folder; job_steps.sh without a state folder makes
  nothing, and with one makes stores/ and stores/raw/ 0700 for the copy fallback.

Every child gets its own HOME, the tests' fixture profile with its invented overlay (no plug-in folders, page fetching
on with curl /usr/bin/false, the GPU lock in its default place), fake models, no launchd, no autodeploy. Every path
and value is invented. stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from pathlib import Path

from _harness import LIBEXEC, PKG, SRC, require_temp_home  # noqa: E402
from _state_folder_sweep import profile as fixture_profile  # noqa: E402

require_temp_home("_state_folder_make_checks")

TIMEOUT = 120
SENTENCE = "%s doesn't exist: `hayfind setup` creates it, with its Time Machine exclusion"
JOB_SCRIPTS = ("run_job.sh", "job_steps.sh", "deploy.sh")


def tree(prefix):
    return os.path.realpath(tempfile.mkdtemp(prefix=prefix, dir="/tmp"))


def remove(path):
    """rmtree after opening every folder to its owner again (a test leaves some 0500 under umask 277)."""
    for d, subs, _ in os.walk(path):
        for s in subs:
            p = os.path.join(d, s)
            if not os.path.islink(p):
                try:
                    os.chmod(p, 0o700)
                except OSError:
                    pass
    shutil.rmtree(path, ignore_errors=True)


def mode(path):
    return stat.S_IMODE(os.lstat(str(path)).st_mode)


def child_env(base, home):
    """The environment of a child whose state folder is `home`: its own HOME, the fixture profile, page fetching on
    (curl /usr/bin/false), the GPU lock in its default place, fake models, no launchd, no autodeploy."""
    e = dict(os.environ)
    for k in ("HAYFIND_GPU_DIR", "HAYFIND_VENV_PYTHON", "HAYFIND_PROFILE"):
        e.pop(k, None)
    user = os.path.join(base, "user")
    os.makedirs(user, mode=0o700, exist_ok=True)
    e.update({"HOME": user, "HAYFIND_HOME": home, "HAYFIND_PROFILE": fixture_profile(base, fetch=True),
              "HAYFIND_NO_LAUNCHD": "1", "HAYFIND_NO_AUTODEPLOY": "1", "HAYFIND_FAKE_MODELS": "1",
              "HAYFIND_DRY_MAIL": "1", "HAYFIND_FAKE_BATTERY": "0", "PYTHONDONTWRITEBYTECODE": "1"})
    return e

# ------------------------------------------------------------------ the helper itself


class HelperChecks(object):
    def setUp(self):
        from hayfind import statefolder
        self.SF = statefolder
        self.tmp = tree("hf-sfh-")
        self.addCleanup(remove, self.tmp)
        self.home = os.path.join(self.tmp, "a", "state")

    def make_home(self, m=0o700):
        os.makedirs(self.home)
        os.chmod(self.home, m)

    def under_umask(self, mask, fn, *args):
        old = os.umask(mask)
        try:
            return fn(*args)
        finally:
            os.umask(old)

    def test_the_wording(self):
        self.assertEqual(self.SF.missing_text("/x/state"), SENTENCE % "/x/state")

    def test_without_the_state_folder_nothing_is_made(self):
        for path in (os.path.join(self.home, "run"), os.path.join(self.home, "run", "code-inuse"), self.home):
            with self.subTest(path=path):
                with self.assertRaises(self.SF.Missing) as cm:
                    self.SF.make(path, self.home)
                self.assertIsInstance(cm.exception, FileNotFoundError)
                self.assertEqual(str(cm.exception), SENTENCE % self.home)
                self.assertFalse(os.path.lexists(os.path.join(self.tmp, "a")), "a folder was made")
        os.mkdir(os.path.join(self.tmp, "a"))
        with self.assertRaises(self.SF.Missing):
            self.SF.make(Path(self.home) / "logs", Path(self.home))
        self.assertEqual(os.listdir(os.path.join(self.tmp, "a")), [])

    def test_each_folder_made_is_0700_whatever_the_umask(self):
        self.make_home()
        for mask in (0o000, 0o022, 0o077, 0o277, 0o777):
            with self.subTest(umask=oct(mask)):
                leaf = os.path.join(self.home, "m%o" % mask, "x", "y")
                got = self.under_umask(mask, self.SF.make, leaf, self.home)
                self.assertEqual(got, Path(leaf))
                for p in (os.path.join(self.home, "m%o" % mask), os.path.join(self.home, "m%o" % mask, "x"), leaf):
                    self.assertEqual(mode(p), 0o700, p)
        self.assertEqual(mode(self.home), 0o700)

    def test_a_folder_found_open_is_closed_and_the_state_folder_is_left(self):
        self.make_home(0o750)
        run = os.path.join(self.home, "run")
        os.mkdir(run)
        os.chmod(run, 0o755)
        self.SF.make(os.path.join(run, "code-inuse"), self.home)
        self.assertEqual((mode(run), mode(os.path.join(run, "code-inuse"))), (0o700, 0o700))
        self.assertEqual(mode(self.home), 0o750, "the state folder is setup's")
        os.chmod(run, 0o711)
        self.SF.make(run, self.home)
        self.assertEqual(mode(run), 0o700)

    def test_a_link_is_left_as_it_is(self):
        self.make_home()
        elsewhere = os.path.join(self.tmp, "elsewhere")
        os.mkdir(elsewhere)
        os.chmod(elsewhere, 0o755)
        os.symlink(elsewhere, os.path.join(self.home, "run"))
        self.SF.make(os.path.join(self.home, "run", "x"), self.home)
        self.assertTrue(os.path.islink(os.path.join(self.home, "run")))
        self.assertEqual(mode(elsewhere), 0o755)
        self.assertEqual(mode(os.path.join(elsewhere, "x")), 0o700)

    def test_a_file_in_the_way_is_an_error(self):
        self.make_home()
        with open(os.path.join(self.home, "run"), "w") as f:
            f.write("x")
        for path in (os.path.join(self.home, "run"), os.path.join(self.home, "run", "x")):
            with self.subTest(path=path):
                with self.assertRaises(OSError):
                    self.SF.make(path, self.home)
        self.assertTrue(os.path.isfile(os.path.join(self.home, "run")))

    def test_the_state_folder_itself_is_left_as_it_is(self):
        self.make_home(0o750)
        self.assertEqual(self.SF.make(self.home, self.home), Path(self.home))
        self.assertEqual(mode(self.home), 0o750)

    def test_a_folder_outside_the_state_folder_is_made_with_its_parents(self):
        out = os.path.join(self.tmp, "o", "p", "q")
        self.assertEqual(self.SF.make(out, self.home), Path(out))
        self.assertTrue(os.path.isdir(out))
        self.assertEqual(mode(out), 0o700)
        self.assertFalse(os.path.lexists(os.path.join(self.tmp, "a")))
        self.make_home()
        beside = os.path.join(self.home, "..", "beside")             # climbs out of it: made as written, as before
        self.assertEqual(self.SF.make(beside, self.home), Path(beside))
        self.assertTrue(os.path.isdir(os.path.join(self.tmp, "a", "beside")))

# ------------------------------------------------------------------ the places that make a folder in it

# What a child runs once the state folder is as the test left it: the umask, then one call. A call ends in "ok",
# or in the type and text of what it raised.
CHILD = r'''
import json, os, sys
os.umask(int(sys.argv[3], 8))
sys.path.insert(0, sys.argv[1])
out = {"ok": True}
try:
    exec(sys.argv[2], {"SRC_DB": sys.argv[4]})
except BaseException as e:
    out = {"ok": False, "type": type(e).__name__, "missing": isinstance(e, FileNotFoundError), "text": str(e)}
print(json.dumps(out))
'''

# name: (the call, the folders it makes or uses below the state folder, what it does without the state folder:
#        "refuses" = raises the wording, "fnf" = raises its own FileNotFoundError, "ok" = goes on outside it)
CALLS = {
    "collect lock": ("from hayfind import collect\ncollect._lock()", ("run",), "refuses"),
    "re-derive staging": ("from hayfind import derived\nderived._Staging().__enter__()",
                          ("run", "staging", "staging/rederive-*"), "refuses"),
    "report pdf": ("from hayfind import report\nreport.write_pdf({'at': '2026-01-01'})", ("reports",), "refuses"),
    "store copy": ("from hayfind.readers import apple\napple.copy_store(SRC_DB, 'notes.sqlite')", ("stores",),
                   "refuses"),
    "raw copy": ("from hayfind.readers import apple\napple._cp_raw(SRC_DB)", ("stores", "stores/raw"), "refuses"),
    "pages folders": ("from hayfind import fetch, common as C\nfetch._mkdir_private(C.P.pages / '.incoming')",
                      ("pages", "pages/.incoming"), "refuses"),
    "pages lock": ("from hayfind import fetch\nfetch._lock()", ("run",), "refuses"),
    "gpu lock folder": ("from hayfind import gpu\ngpu._gpu_dir()", ("run",), "fnf"),
    "alert state": ("from hayfind import notify\nnotify._state_dir()", ("state",), "ok"),
    "alert log": ("from hayfind import notify\nnotify._log_file()", ("logs",), "ok"),
    "attachments": ("from hayfind import notify\nnotify.save_attachments([('a.txt', b'x', 'text/plain')])",
                    ("state", "state/attachments"), "ok"),
    "plug-in deploy marker": ("from hayfind import links\nlinks.use_deploy()", ("run", "run/code-inuse"), "ok"),
}


class MakerChecks(object):
    def setUp(self):
        self.tmp = tree("hf-sfm-")
        self.addCleanup(remove, self.tmp)
        import sqlite3
        self.src_db = os.path.join(self.tmp, "src.sqlite")
        db = sqlite3.connect(self.src_db)
        db.execute("CREATE TABLE t(x)")
        db.commit()
        db.close()

    def run_call(self, name, base, home, umask="022"):
        r = subprocess.run([sys.executable, "-I", "-B", "-c", CHILD, str(SRC), CALLS[name][0], umask, self.src_db],
                           env=child_env(base, home), capture_output=True, text=True, timeout=TIMEOUT,
                           stdin=subprocess.DEVNULL, cwd=base)
        lines = r.stdout.strip().splitlines()
        self.assertTrue(lines, "%s: %s%s" % (name, r.stdout, r.stderr))
        return json.loads(lines[-1])

    def new_base(self, name):
        base = os.path.join(self.tmp, re.sub(r"[^a-z0-9]+", "-", name))
        os.mkdir(base)
        return base

    def deploy_for_marker(self, home):
        """The state folder's deploy as the plug-in deploy switch reads it: code -> code-<stamp>/ with a
        DEPLOYED.json naming one copied plug-in folder (invented)."""
        code = os.path.join(home, "code-20260101-000000-1")
        os.makedirs(os.path.join(code, "plugins", "p1"))
        with open(os.path.join(code, "DEPLOYED.json"), "w") as f:
            json.dump({"plugins": {"/x/invented-plugins": "plugins/p1"}}, f)
        os.symlink("code-20260101-000000-1", os.path.join(home, "code"))

    def paths(self, home, rels):
        out = []
        for rel in rels:
            if rel.endswith("*"):
                found = sorted(Path(home).glob(rel))
                self.assertTrue(found, rel)
                out += [str(p) for p in found]
            else:
                out.append(os.path.join(home, rel))
        return out

    def test_without_the_state_folder_nothing_is_made(self):
        for name, (_, _, without) in sorted(CALLS.items()):
            with self.subTest(call=name):
                base = self.new_base(name)
                home = os.path.join(base, "gone", "state")
                got = self.run_call(name, base, home)
                self.assertFalse(os.path.lexists(os.path.join(base, "gone")), "%s made a folder: %s" % (name, got))
                if without == "refuses":
                    self.assertEqual((got["ok"], got.get("missing"), got.get("text")),
                                     (False, True, SENTENCE % home), name)
                elif without == "fnf":
                    self.assertEqual((got["ok"], got.get("missing")), (False, True), name)
                else:
                    self.assertTrue(got["ok"], "%s: %s" % (name, got))

    def check_made(self, umask):
        for name, (_, rels, _) in sorted(CALLS.items()):
            with self.subTest(call=name, umask=umask):
                base = self.new_base("%s-%s" % (name, umask))
                home = os.path.join(base, "state")
                os.mkdir(home, 0o700)
                if name == "plug-in deploy marker":
                    self.deploy_for_marker(home)
                got = self.run_call(name, base, home, umask)
                for p in self.paths(home, rels):
                    self.assertTrue(os.path.isdir(p), "%s didn't make %s: %s" % (name, p, got))
                    self.assertEqual(mode(p), 0o700, "%s: %s (%s)" % (name, p, got))
                self.assertEqual(mode(home), 0o700)

    def test_each_folder_made_in_it_is_0700(self):
        self.check_made("022")

    def test_each_folder_made_in_it_is_0700_under_a_umask_that_takes_the_owners_bits(self):
        self.check_made("277")

    def test_a_folder_it_uses_that_was_left_open_is_closed(self):
        """All but the GPU lock folder, which a model process only makes when it isn't there: one that is there is
        setup's to make and doctor's to check (its gpu_lock check warns when other accounts may write in it)."""
        for name, (_, rels, _) in sorted(CALLS.items()):
            with self.subTest(call=name):
                base = self.new_base("open-" + name)
                home = os.path.join(base, "state")
                os.mkdir(home, 0o700)
                if name == "plug-in deploy marker":
                    self.deploy_for_marker(home)
                for rel in rels:
                    if not rel.endswith("*"):
                        os.makedirs(os.path.join(home, rel), exist_ok=True)
                        os.chmod(os.path.join(home, rel), 0o755)
                got = self.run_call(name, base, home)
                for p in self.paths(home, rels):
                    self.assertEqual(mode(p), 0o755 if name == "gpu lock folder" else 0o700,
                                     "%s: %s (%s)" % (name, p, got))

# ------------------------------------------------------------------ the one wording


class RefusalChecks(object):
    def setUp(self):
        self.tmp = tree("hf-sfr-")
        self.addCleanup(remove, self.tmp)
        self.home = os.path.join(self.tmp, "gone", "state")

    def cmd(self, argv, **extra):
        e = child_env(self.tmp, self.home)
        e.update(extra)
        return subprocess.run(argv, env=e, capture_output=True, text=True, timeout=TIMEOUT,
                              stdin=subprocess.DEVNULL, cwd=self.tmp)

    def refused(self, r, prefix, code):
        self.assertEqual(r.returncode, code, r.stdout + r.stderr)
        self.assertIn("%s: %s" % (prefix, SENTENCE % self.home), r.stderr.splitlines(), r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        self.assertFalse(os.path.lexists(os.path.join(self.tmp, "gone")), "a folder was made")

    def test_pages_refuses_in_the_one_wording(self):
        for sub in (["fetch"], ["fetch", "--all"], ["sync"], ["list"], ["refetch", "https://example.org/a"]):
            with self.subTest(sub=sub):
                r = self.cmd([sys.executable, "-I", "-B", str(LIBEXEC / "hayfind"), "pages"] + sub)
                self.refused(r, "pages", 3)

    def test_collect_refuses_in_the_one_wording(self):
        for args in ([], ["--source", "files"], ["--all"]):
            with self.subTest(args=args):
                r = self.cmd([sys.executable, "-I", "-B", str(LIBEXEC / "hayfind"), "collect"] + args)
                self.refused(r, "collect", 3)

    def test_the_re_derive_steps_refuse_in_the_one_wording(self):
        for cmd in (["check"], ["sample"], ["gate"], ["decide"], ["apply"], ["forget"]):
            with self.subTest(cmd=cmd):
                r = self.cmd([sys.executable, "-I", "-B", str(LIBEXEC / "hayfind-run"), "derived"] + cmd)
                self.refused(r, "derived", 3)

    def test_deploy_refuses_in_the_one_wording(self):
        r = self.cmd(["/bin/bash", str(LIBEXEC / "deploy.sh")])
        self.refused(r, "deploy", 1)

    def test_the_functions_behind_them_raise_it_too(self):
        for call in ("from hayfind import collect\ncollect.run(['files'])",
                     "from hayfind import derived\nderived.open_store()"):
            with self.subTest(call=call):
                r = self.cmd([sys.executable, "-I", "-B", "-c", CHILD, str(SRC), call, "022", "/nonexistent"])
                got = json.loads(r.stdout.strip().splitlines()[-1])
                self.assertEqual((got["ok"], got.get("missing"), got.get("text")), (False, True, SENTENCE % self.home))
                self.assertFalse(os.path.lexists(os.path.join(self.tmp, "gone")))

# ------------------------------------------------------------------ the job's shell programs

STATE_DIR_FN = re.compile(r"^state_dir\(\) \{\n.*?^\}\n", re.M | re.S)

STUB_CLI = r'''
import json, os, sys
a = sys.argv[1:]
with open(os.environ["_STUB_CALLS"], "a") as f:
    f.write(json.dumps(a) + "\n")
sys.exit(0)
'''

STUB_TIERS = r'''
def select(profile, vec_dir=None, embedders=None, rerankers=None):
    return {"exact_only": False, "main": "fake-emb", "main_from": "record", "next": None, "challenger": None}
def index_peak_gib(key):
    return None
'''

STUB_DERIVED = "def main(argv):\n    return 0\n"


class JobScriptChecks(object):
    def setUp(self):
        self.tmp = tree("hf-sfj-")
        self.addCleanup(remove, self.tmp)

    def fn(self, script):
        m = STATE_DIR_FN.search((LIBEXEC / script).read_text(encoding="utf-8"))
        self.assertIsNotNone(m, "%s has no state_dir function" % script)
        return m.group(0)

    def test_the_three_programs_share_one_state_dir(self):
        texts = {s: self.fn(s) for s in JOB_SCRIPTS}
        self.assertEqual(len(set(texts.values())), 1, texts)
        for s in JOB_SCRIPTS:
            src = (LIBEXEC / s).read_text(encoding="utf-8")
            self.assertNotRegex(src, r'mkdir -p "\$H', "%s makes a folder in the state folder with its parents" % s)

    def bash(self, home, body, umask="022"):
        script = "set -u\nH=%s\n%sumask %s\n%s\n" % (json.dumps(home), self.fn("job_steps.sh"), umask, body)
        return subprocess.run(["/bin/bash", "-c", script], capture_output=True, text=True, timeout=TIMEOUT,
                              env={"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"})

    def test_state_dir_makes_each_folder_0700_and_never_the_state_folder(self):
        home = os.path.join(self.tmp, "gone", "state")
        r = self.bash(home, 'state_dir "$H/stores" "$H/stores/raw"; echo "rc=$?"')
        self.assertIn("rc=1", r.stdout, r.stderr)
        self.assertFalse(os.path.lexists(os.path.join(self.tmp, "gone")))
        home = os.path.join(self.tmp, "state")
        os.mkdir(home, 0o750)
        for umask in ("022", "277"):
            with self.subTest(umask=umask):
                sub = "u" + umask
                r = self.bash(home, 'state_dir "$H/%s" "$H/%s/raw"; echo "rc=$?"' % (sub, sub), umask)
                self.assertIn("rc=0", r.stdout, r.stderr)
                for p in (os.path.join(home, sub), os.path.join(home, sub, "raw")):
                    self.assertEqual(mode(p), 0o700, p)
        os.mkdir(os.path.join(home, "run"))
        os.chmod(os.path.join(home, "run"), 0o755)
        r = self.bash(home, 'state_dir "$H/run"; echo "rc=$?"')
        self.assertEqual((r.stdout.strip(), mode(os.path.join(home, "run"))), ("rc=0", 0o700), r.stderr)
        for bad in ('"$H"', '"$H/"', '"%s"' % os.path.join(self.tmp, "beside"), '"$H/x/y"'):
            with self.subTest(arg=bad):
                r = self.bash(home, 'state_dir %s; echo "rc=$?"' % bad)
                self.assertIn("rc=1", r.stdout, r.stderr)
        self.assertFalse(os.path.lexists(os.path.join(self.tmp, "beside")))
        self.assertFalse(os.path.lexists(os.path.join(home, "x")))
        self.assertEqual(mode(home), 0o750, "the state folder is setup's")

    def world(self):
        """A made-up deploy outside the state folder: the package files the job and its alerts need, a stub command
        line that records its calls outside the state folder, stub tiers and derived modules, a stub freshness
        check and venv."""
        pkg = Path(self.tmp) / "code-1" / "hayfind"
        (pkg / "libexec").mkdir(parents=True)
        for f in ("__init__.py", "config.py", "registry.py", "notify.py", "scheduler.py", "statefolder.py"):
            if (PKG / f).exists():                      # statefolder.py: what notify needs since it makes folders
                shutil.copy2(str(PKG / f), str(pkg / f))
        for f in ("job_steps.sh", "hayfind-run"):
            shutil.copy2(str(LIBEXEC / f), str(pkg / "libexec" / f))
        (pkg / "libexec" / "freshness_check.sh").write_text("#!/bin/bash\nexit 0\n")
        (pkg / "libexec" / "hayfind").write_text(STUB_CLI)
        (pkg / "tiers.py").write_text(STUB_TIERS)
        (pkg / "derived.py").write_text(STUB_DERIVED)
        venv = Path(self.tmp) / "venv" / "python"
        venv.parent.mkdir()
        venv.write_text("#!/bin/bash\nexit 0\n")
        venv.chmod(0o755)
        for d in ("user", "gpu"):
            os.mkdir(os.path.join(self.tmp, d), 0o700)
        prof = os.path.join(self.tmp, "profile.json")
        with open(prof, "w") as f:
            json.dump({"contract": "profile", "contract_version": 1}, f)
        return pkg / "libexec" / "job_steps.sh", prof

    def job_steps(self, home, umask=0o022, **extra):
        script, prof = self.world()
        e = {"HOME": os.path.join(self.tmp, "user"), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
             "HAYFIND_HOME": home, "HAYFIND_PROFILE": prof, "HAYFIND_FAKE_MODELS": "1", "HAYFIND_DRY_MAIL": "1",
             "HAYFIND_GPU_DIR": os.path.join(self.tmp, "gpu"),
             "HAYFIND_VENV_PYTHON": os.path.join(self.tmp, "venv", "python"),
             "HAYFIND_FAKE_NOW": "10:00", "HAYFIND_FAKE_IDLE": "3600", "HAYFIND_FAKE_BATTERY": "0",
             "HAYFIND_FAKE_THERMAL": "nominal", "HAYFIND_FAKE_PRESSURE": "normal", "HAYFIND_FAKE_FREE_GIB": "48",
             "HAYFIND_FAKE_PEAK_GIB": "4", "HAYFIND_FAKE_SEARCH": "0", "HAYFIND_NOTES_DB": "/nonexistent/a.sqlite",
             "HAYFIND_REM_DIR": "/nonexistent/stores", "STUB_MODELS_RC": "1", "_HAYFIND_WATCH_POLL_S": "0.05",
             "_STUB_CALLS": os.path.join(self.tmp, "calls.jsonl")}
        e.update(extra)
        old = os.umask(umask)
        try:
            return subprocess.run(["/bin/bash", str(script)], env=e, capture_output=True, text=True, timeout=TIMEOUT,
                                  stdin=subprocess.DEVNULL, cwd=self.tmp)
        finally:
            os.umask(old)

    def test_job_steps_without_the_state_folder_makes_nothing(self):
        home = os.path.join(self.tmp, "gone", "state")
        r = self.job_steps(home)
        self.assertFalse(os.path.lexists(os.path.join(self.tmp, "gone")), r.stdout + r.stderr)

    def test_run_job_without_the_state_folder_makes_nothing(self):
        home = os.path.join(self.tmp, "gone", "state")
        e = {"HOME": self.tmp, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8", "HAYFIND_HOME": home,
             "HAYFIND_PROFILE": "/nonexistent/profile.json", "HAYFIND_FAKE_MODELS": "1", "HAYFIND_DRY_MAIL": "1"}
        r = subprocess.run(["/bin/bash", str(LIBEXEC / "run_job.sh")], env=e, capture_output=True, text=True,
                           timeout=TIMEOUT, stdin=subprocess.DEVNULL, cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(os.path.lexists(os.path.join(self.tmp, "gone")))

    def test_job_steps_makes_its_folders_0700(self):
        home = os.path.join(self.tmp, "state")
        os.makedirs(os.path.join(home, "state"), mode=0o700)
        os.chmod(home, 0o700)
        open(os.path.join(home, "state", "apple-raw"), "w").close()      # the copy fallback, as by hand
        r = self.job_steps(home)
        for rel in ("run", "logs", "run/code-inuse", "stores", "stores/raw"):
            p = os.path.join(home, rel)
            self.assertTrue(os.path.isdir(p), "%s: %s" % (rel, r.stdout + r.stderr))
            self.assertEqual(mode(p), 0o700, rel)
        with open(os.path.join(self.tmp, "calls.jsonl")) as f:
            self.assertIn(["collect", "--incremental"], [json.loads(l) for l in f])
