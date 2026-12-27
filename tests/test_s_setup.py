"""test_s_setup.py: `hayfind setup` and the launchd jobs it renders, on the system Python (3.9).

    scripts/run-tests.sh test_s_setup

- the state folder: refused in a cloud-synced folder (a link into one included, and its name in any letter case
  on a case-insensitive volume), in ~/Downloads, at or above the home folder, or with a socket path over 103
  bytes; made 0700 and excluded from Time Machine before anything lands in it; refused when the exclusion
  doesn't take;
- the profile: written only when there is none, never over one; the tier from the tier table, tier 0 with a
  note when it can't be read;
- the three jobs rendered from the templates: plutil -lint, no owner string, /bin/bash first for the index and
  freshness jobs (whose scripts run only /usr/bin/python3), the venv's Python with the home folder and the
  offline variables for the server, every 900 s for the index job, logs in ~/Library/Logs/hayfind, a
  non-default HAYFIND_HOME and HAYFIND_PROFILE written into each;
- nothing is loaded unless asked, and then only through the launchctl stand-in; the real launchctl and tmutil
  are refused as stand-ins, and so is the account's own home under the test hooks.

Every run is a subprocess on this interpreter with a temp HOME and temp state; tmutil and launchctl are stand-ins
that log their calls. test_v_setup runs the same tests on the venv's Python. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import os
import plistlib
import pwd
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from _harness import LEGACY, LIBEXEC, PKG, require_temp_home, stub_module   # noqa: E402

require_temp_home("test_s_setup")

from hayfind import config        # noqa: E402
from hayfind import labels        # noqa: E402
from hayfind import setup as S    # noqa: E402

ACCOUNT = pwd.getpwuid(os.getuid())
TMUTIL = r'''#!/bin/bash
echo "$1 $2 entries=$(/bin/ls -A "$2" 2>/dev/null | /usr/bin/wc -l | /usr/bin/tr -d ' ')" >> "$CALLS_DIR/tmutil.txt"
case "$1" in
  addexclusion) exit "${STUB_ADD_RC:-0}" ;;
  isexcluded) if [ -n "${STUB_NOT_EXCLUDED:-}" ]; then echo "[Included]    $2"; else echo "[Excluded]    $2"; fi ;;
esac
'''
LAUNCHCTL = r'''#!/bin/bash
echo "$*" >> "$CALLS_DIR/launchctl.txt"
case "$1" in
  print) [ "${STUB_LOADED:-0}" = 1 ] && [ ! -e "$CALLS_DIR/out-${2##*/}" ] && { echo "state = running"; exit 0; }
         exit 113 ;;
  bootout) : > "$CALLS_DIR/out-${2##*/}"; exit 0 ;;
  bootstrap) rm -f "$CALLS_DIR/out-$(basename "$3" .plist)"; exit 0 ;;
  *) exit 0 ;;
esac
'''


def write_exec(path, text):
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, 0o755)


def legacy_owner_strings():
    """The old jobs' labels and their label prefix, read from the legacy plists when this tree has them (never
    written in this file)."""
    out = set()
    d = LEGACY / "launchd"
    for p in (sorted(d.glob("*.plist")) if d.is_dir() else []):
        with open(str(p), "rb") as f:
            lab = plistlib.load(f).get("Label") or ""
        if lab:
            out.add(lab)
            out.add(lab.rsplit(".", 1)[0])
    return out


MEMSIZE_GB = "64"            # the memory a setup here sees: tier 3 (large), the legacy test profile's tier


class World(object):
    """A temp tree: a fake HOME, stand-ins that log to calls/, and a short root (socket paths)."""

    def __init__(self, case, copy_package=False):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="hf-su-", dir="/tmp"))
        case.addCleanup(shutil.rmtree, self.root, True)
        self.libexec = str(LIBEXEC)
        if copy_package:                    # the package in the temp tree too, so no path names the account
            pkg = os.path.join(self.root, "src", "hayfind")
            shutil.copytree(str(PKG), pkg, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
            self.libexec = os.path.join(pkg, "libexec")
        self.home = os.path.join(self.root, "h")
        self.calls = os.path.join(self.root, "calls")
        self.bin = os.path.join(self.root, "bin")
        for d in (self.home, self.calls, self.bin):
            os.mkdir(d, 0o700)
        self.tmutil = os.path.join(self.bin, "tm-stand-in")
        self.launchctl = os.path.join(self.bin, "lc-stand-in")
        write_exec(self.tmutil, TMUTIL)
        write_exec(self.launchctl, LAUNCHCTL)
        self.state = os.path.join(self.home, ".hayfind")            # the default state home

    def env(self, **kw):
        # A measured memory (MEMSIZE_GB) unless a test names its own, so no setup here reads this Mac's memory
        # and the tier it picks is the same on every machine (pass HAYFIND_FAKE_MEMSIZE_GB=None for the real one).
        e = {"HOME": self.home, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
             "PYTHONDONTWRITEBYTECODE": "1", "HAYFIND_FAKE_MODELS": "1", "HAYFIND_DRY_MAIL": "1",
             "HAYFIND_NO_AUTODEPLOY": "1", "HAYFIND_NO_LAUNCHD": "1", "CALLS_DIR": self.calls,
             "_HAYFIND_TMUTIL": self.tmutil, "_HAYFIND_LAUNCHCTL": self.launchctl,
             "HAYFIND_FAKE_MEMSIZE_GB": MEMSIZE_GB}
        e.update(kw)
        return {k: v for k, v in e.items() if v is not None}

    def setup(self, *args, **env):
        return subprocess.run([sys.executable, "-I", "-B", os.path.join(self.libexec, "hayfind"), "setup"] + list(args),
                              env=self.env(**env), capture_output=True, text=True, timeout=300,
                              stdin=subprocess.DEVNULL, cwd=self.root)

    def lines(self, name):
        p = os.path.join(self.calls, name)
        if not os.path.exists(p):
            return []
        with open(p) as f:
            return f.read().splitlines()

    def listing(self):
        out = []
        for dp, dns, fns in os.walk(self.root):
            for n in dns + fns:
                out.append(os.path.relpath(os.path.join(dp, n), self.root))
        return sorted(out)

    def plists(self, state=None):
        d = os.path.join(state or self.state, "launchd")
        out = {}
        for n in sorted(os.listdir(d)):
            with open(os.path.join(d, n), "rb") as f:
                out[n[:-len(".plist")]] = plistlib.load(f)
        return out


def mode(p):
    return stat.S_IMODE(os.stat(p).st_mode)


class TestStateFolder(unittest.TestCase):
    def test_made_0700_and_excluded_from_time_machine_before_anything_lands(self):
        w = World(self)
        r = w.setup("--no-deploy")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        tm = w.lines("tmutil.txt")
        self.assertEqual(tm[0], "addexclusion %s entries=0" % w.state)
        self.assertTrue(tm[1].startswith("isexcluded %s" % w.state), tm)
        self.assertEqual(mode(w.state), 0o700)
        for d in S.STATE_DIRS:
            self.assertEqual(mode(os.path.join(w.state, d)), 0o700, d)
        self.assertTrue(os.path.isdir(os.path.join(w.home, "Library", "Logs", "hayfind")))

    def test_refused_when_the_exclusion_doesnt_take(self):
        w = World(self)
        r = w.setup("--no-deploy", STUB_NOT_EXCLUDED="1")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("not excluded", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(w.state, "run")))
        r = w.setup("--no-deploy", STUB_ADD_RC="1")
        self.assertEqual(r.returncode, 3)
        self.assertIn("addexclusion failed", r.stderr)

    def test_refused_in_a_synced_folder(self):
        w = World(self)
        link = os.path.join(w.root, "docs-link")
        os.makedirs(os.path.join(w.home, "Documents"))
        os.symlink(os.path.join(w.home, "Documents"), link)
        for rel in ("Library/Mobile Documents/com~apple~CloudDocs/hf", "Library/CloudStorage/Provider-x/hf",
                    "Documents/hf", "Desktop/hf", "Dropbox/hf", "Dropbox (Team)/hf", "OneDrive - Org/hf",
                    "Google Drive/hf", "Box/hf"):
            with self.subTest(rel=rel):
                state = os.path.join(w.home, rel)
                r = w.setup("--no-deploy", HAYFIND_HOME=state)
                self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
                self.assertIn("synced", r.stderr)
                self.assertFalse(os.path.exists(state))
        r = w.setup("--no-deploy", HAYFIND_HOME=os.path.join(link, "hf"))      # a link into one
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertFalse(os.path.exists(os.path.join(link, "hf")))
        self.assertEqual(w.lines("tmutil.txt"), [])

    def test_refused_in_a_synced_folder_named_in_other_letter_case(self):
        # APFS ignores letter case by default: ~/documents is ~/Documents there, whether or not it exists yet.
        w = World(self)
        if not S.ignores_case(w.root):
            self.skipTest("this volume tells letter case apart")
        for made in (False, True):
            if made:
                for rel in ("Documents", "Library/Mobile Documents/com~apple~CloudDocs", "Dropbox"):
                    os.makedirs(os.path.join(w.home, rel), exist_ok=True)
            for rel in ("documents/hf", "DESKTOP/hf", "library/mobile documents/com~apple~CloudDocs/hf",
                        "LIBRARY/CloudStorage/x/hf", "dropbox/hf", "dropbox (team)/hf", "onedrive - org/hf",
                        "google drive/hf"):
                with self.subTest(rel=rel, made=made):
                    state = os.path.join(w.home, rel)
                    r = w.setup("--no-deploy", HAYFIND_HOME=state)
                    self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
                    self.assertIn("synced", r.stderr)
                    self.assertFalse(os.path.exists(state))
        self.assertEqual(w.lines("tmutil.txt"), [])
        self.assertEqual(w.setup("--no-deploy", HAYFIND_HOME=os.path.join(w.home, "documentsx")).returncode, 0)

    def test_refused_in_downloads(self):
        # macOS protects ~/Downloads: under launchd, without Full Disk Access, the jobs couldn't reach the state.
        w = World(self)
        names = ["Downloads/hf"] + (["downloads/hf"] if S.ignores_case(w.root) else [])
        for rel in names:
            with self.subTest(rel=rel):
                state = os.path.join(w.home, rel)
                r = w.setup("--no-deploy", HAYFIND_HOME=state)
                self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
                self.assertIn("macOS protects", r.stderr)
                self.assertFalse(os.path.exists(state))
        self.assertEqual(w.lines("tmutil.txt"), [])

    def test_refused_at_or_above_the_home_folder(self):
        # A state folder that is the home folder, or holds it, would be made 0700 and excluded from Time Machine.
        w = World(self)
        with open(os.path.join(w.home, "a-file-of-theirs.txt"), "w") as f:
            f.write("theirs\n")
        before = (stat.S_IMODE(os.stat(w.home).st_mode), sorted(os.listdir(w.home)),
                  stat.S_IMODE(os.stat(w.root).st_mode), sorted(os.listdir(w.root)))
        for state in (w.home, w.home + "/", w.root, os.path.join(w.home, "..")):
            with self.subTest(state=state):
                r = w.setup("--no-deploy", HAYFIND_HOME=state)
                self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
                self.assertIn("home folder", r.stderr)
        self.assertEqual(w.lines("tmutil.txt"), [])
        # The root, and the home folder in other letter case, checked in this process by the same check.
        env = {"HOME": w.home}
        for state in ["/"] + ([w.home.upper()] if S.ignores_case(w.root) else []):
            with self.subTest(state=state):
                with self.assertRaises(S.SetupError) as cm:
                    S.check_state_place(state, env)
                self.assertEqual(cm.exception.code, S.EXIT_REFUSED)
                self.assertIn("home folder", str(cm.exception))
        self.assertEqual((stat.S_IMODE(os.stat(w.home).st_mode), sorted(os.listdir(w.home)),
                          stat.S_IMODE(os.stat(w.root).st_mode), sorted(os.listdir(w.root))), before)
        self.assertTrue(S.holds_home(ACCOUNT.pw_dir, {"HOME": w.home}))        # the account's own home, too
        self.assertTrue(S.holds_home(os.path.dirname(ACCOUNT.pw_dir), {"HOME": w.home}))
        self.assertIsNone(S.holds_home(os.path.join(w.home, ".hayfind"), {"HOME": w.home}))

    def test_refused_with_a_socket_path_over_103_bytes(self):
        w = World(self)
        state = os.path.join(w.root, "s" * (103 - len(w.root) - 1 - len("/run/server-direct.sock")))
        self.assertEqual(S.socket_too_long(state), None)
        long_state = state + "x"
        self.assertEqual(S.socket_too_long(long_state), 104)
        r = w.setup("--no-deploy", HAYFIND_HOME=long_state)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("103", r.stderr)
        self.assertFalse(os.path.exists(long_state))
        self.assertEqual(w.setup("--no-deploy", HAYFIND_HOME=state).returncode, 0)

    def test_plan_writes_nothing(self):
        w = World(self)
        before = w.listing()
        r = w.setup("--plan", "--load", "all")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("nothing is written", r.stdout)
        self.assertEqual(w.listing(), before)


class TestProfile(unittest.TestCase):
    def test_written_only_when_absent(self):
        w = World(self)
        prof = os.path.join(w.home, ".config", "hayfind", "profile.json")
        r = w.setup("--no-deploy", HAYFIND_FAKE_MEMSIZE_GB="16")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(mode(prof), 0o600)
        p = config.load(prof, env={"HOME": w.home})
        self.assertIn(p.get("tier"), config.TIERS)
        self.assertEqual(p.warnings, ())
        mine = json.dumps({"contract": "profile", "contract_version": 1, "tier": "large",
                           "launchd": {"label_prefix": "org.example.mine"}})
        with open(prof, "w") as f:
            f.write(mine)
        r = w.setup("--no-deploy")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(prof) as f:
            self.assertEqual(f.read(), mine)                      # kept as it was
        self.assertEqual(sorted(w.plists()), sorted(labels.all_labels("org.example.mine")))

    def test_a_named_profile_is_read_never_written_and_a_link_is_never_followed(self):
        w = World(self)
        named = os.path.join(w.root, "p", "profile.json")
        r = w.setup("--no-deploy", HAYFIND_PROFILE=named)          # named and missing: an error, nothing made
        self.assertNotEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn(named, r.stderr)
        self.assertFalse(os.path.exists(named))
        self.assertFalse(os.path.exists(w.state))
        with self.assertRaises(S.SetupError) as cm:                # setup itself, without the command line
            S.run(type("A", (), {"plan": True, "load": None, "unload": False, "venv": False})(),
                  env=w.env(HAYFIND_PROFILE=named), say=lambda *_: None)
        self.assertEqual(cm.exception.code, S.EXIT_USAGE)
        os.makedirs(os.path.dirname(named))
        with open(named, "w") as f:
            f.write('{"contract": "profile", "contract_version": 1}')
        r = w.setup("--no-deploy", HAYFIND_PROFILE=named)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(named) as f:
            self.assertEqual(f.read(), '{"contract": "profile", "contract_version": 1}')
        self.assertFalse(os.path.exists(os.path.join(w.home, ".config", "hayfind", "profile.json")))
        dangling = os.path.join(w.root, "dangling.json")
        os.symlink(os.path.join(w.root, "nowhere.json"), dangling)
        self.assertFalse(S.write_profile(dangling, {"contract": "profile"}))
        self.assertFalse(os.path.exists(os.path.join(w.root, "nowhere.json")))

    def test_a_prefix_for_a_new_profile(self):
        w = World(self)
        r = w.setup("--no-deploy", "--prefix", "org.example.test-home")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(sorted(w.plists()), sorted(labels.all_labels("org.example.test-home")))
        self.assertEqual(w.setup("--no-deploy", "--prefix", "org.example.other").returncode, 2)
        self.assertEqual(w.setup("--no-deploy", "--prefix", "nodots").returncode, 2)


class FakeTiers(object):
    def __init__(self, answer=None, fail=None):
        self.answer, self.fail, self.asked = answer, fail, []

    def pick(self, memsize_bytes):
        self.asked.append(memsize_bytes)
        if self.fail:
            raise self.fail
        return self.answer


class TestTier(unittest.TestCase):
    def test_the_tier_table_picks(self):
        t = FakeTiers({"tier": 1, "name": "small", "embedder": "an-embedder", "reranker": None, "dtype": "float16",
                       "reranker_min_free_gib": None})
        c = S.choose_tier(16 << 30, t)
        self.assertEqual(t.asked, [16 << 30])
        self.assertEqual((c["tier"], c["name"], c["embedder"], c["note"]), (1, "small", "an-embedder", None))
        prof = S.initial_profile(c)
        self.assertEqual(config.loads(json.dumps(prof)).get("models.embedder"), "an-embedder")
        c = S.choose_tier(64 << 30, FakeTiers({"tier": 3, "name": "odd", "embedder": "e", "reranker": "r",
                                               "reranker_min_free_gib": 24}))
        self.assertEqual(c["name"], "large")
        self.assertNotIn("memory", S.initial_profile(c), "the floor is left to the contract's null rule")

    def test_tier_0_with_a_note_when_the_table_cant_be_read(self):
        for tiers, mem in ((None, 16 << 30), (FakeTiers(fail=KeyError("x")), 16 << 30),
                           (FakeTiers({"tier": 7}), 16 << 30), (FakeTiers({"tier": True}), 16 << 30),
                           (FakeTiers({"tier": 1, "name": "small"}), None)):
            with self.subTest(tiers=tiers, mem=mem):
                c = S.choose_tier(mem, tiers)
                self.assertEqual((c["tier"], c["name"], c["embedder"], c["reranker"]), (0, "exact", None, None))
                self.assertTrue(c["note"])
                config.loads(json.dumps(S.initial_profile(c)))
        with stub_module("hayfind.tiers", None):                   # the module can't be imported: lazily, tier 0
            c = S.choose_tier(16 << 30)
        self.assertEqual(c["tier"], 0)
        self.assertIn("tier table", c["note"])

    def test_memsize_stand_in(self):
        # setup's memory is tiers.memsize_bytes: one hook, HAYFIND_FAKE_MEMSIZE_GB, for setup and models show.
        with mock.patch.dict(os.environ, {"HAYFIND_FAKE_MODELS": "1", "HAYFIND_FAKE_MEMSIZE_GB": "16"}):
            self.assertEqual(S.memsize(), 16 << 30)
        with mock.patch.dict(os.environ, {"HAYFIND_FAKE_MODELS": "1", "HAYFIND_FAKE_MEMSIZE_GB": "lots"}):
            self.assertIsNone(S.memsize())


class TestRendered(unittest.TestCase):
    def setUp(self):
        self.w = World(self, copy_package=True)

    def lint(self, path):
        r = subprocess.run(["/usr/bin/plutil", "-lint", path], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_the_three_jobs(self):
        w = self.w
        venv = os.path.join(w.state, "venv", "bin")              # with a venv, the server job runs on it
        os.makedirs(venv)
        write_exec(os.path.join(venv, "python"), "#!/bin/sh\nexit 0\n")
        r = w.setup("--no-deploy")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        d = os.path.join(w.state, "launchd")
        self.assertEqual(mode(d), 0o700)
        owner = {ACCOUNT.pw_name} | legacy_owner_strings()
        for n in os.listdir(d):
            p = os.path.join(d, n)
            self.lint(p)
            self.assertEqual(mode(p), 0o600)
            with open(p, encoding="utf-8") as f:
                text = f.read()
            for s in owner:
                self.assertNotIn(s, text)
            self.assertNotIn("@", text.replace("&#64;", ""))      # every placeholder filled
        jobs = w.plists()
        index, server, fresh = (jobs[labels.label(k)] for k in labels.KINDS)
        logs = os.path.join(w.home, "Library", "Logs", "hayfind")
        for job, kind in ((index, "index"), (server, "server"), (fresh, "freshness")):
            self.assertEqual(job["Label"], labels.label(kind))
            self.assertEqual(job["WorkingDirectory"], w.home)
            self.assertFalse(job["RunAtLoad"])
            for key in ("StandardOutPath", "StandardErrorPath"):
                self.assertEqual(os.path.dirname(job[key]), logs, (kind, key))
            env = job["EnvironmentVariables"]
            for k, v in (("HF_HUB_OFFLINE", "1"), ("TRANSFORMERS_OFFLINE", "1"), ("HF_HUB_DISABLE_TELEMETRY", "1"),
                         ("DO_NOT_TRACK", "1"), ("TOKENIZERS_PARALLELISM", "false"), ("ORT_DISABLE_TELEMETRY", "1")):
                self.assertEqual(env[k], v, (kind, k))
            self.assertNotIn("HAYFIND_HOME", env)                 # the defaults: nothing to say
            self.assertNotIn("HAYFIND_PROFILE", env)
            self.assertTrue(env["PATH"].startswith("/usr/bin:/bin:/usr/sbin:/sbin"), env["PATH"])
        self.assertEqual(index["StartInterval"], 900)
        self.assertNotIn("StartCalendarInterval", index)
        for job, script in ((index, "run_job.sh"), (fresh, "freshness_check.sh")):
            args = job["ProgramArguments"]
            self.assertEqual(args[0], "/bin/bash")
            self.assertEqual(len(args), 2)
            self.assertEqual(args[1], os.path.join(w.libexec, script))
        self.assertEqual(index["StandardErrorPath"], os.path.join(logs, "launchd.err.log"))
        self.assertEqual(server["ProgramArguments"], [os.path.join(w.state, "venv", "bin", "python"), "-I", "-B",
                                                      os.path.join(w.state, "code", "hayfind", "libexec", "hayfind-run"),
                                                      "server", "serve", "--launchd"])
        self.assertEqual(server["Sockets"], {"Listener": {"SockPathName": os.path.join(w.state, "run", "server.sock"),
                                                          "SockPathMode": 0o600}})
        self.assertEqual(server["ProcessType"], "Interactive")
        self.assertEqual(server["EnvironmentVariables"]["PATH"], "/usr/bin:/bin:/usr/sbin:/sbin")
        self.assertEqual(fresh["StartCalendarInterval"], {"Hour": 17, "Minute": 45})

    def test_the_job_scripts_read_only_on_the_system_python(self):
        """The index and freshness jobs run bash, and everything they read runs on /usr/bin/python3: no other
        interpreter appears in run_job.sh or freshness_check.sh, and job_steps.sh runs collect on $PY, the
        system Python, isolated (-I -B)."""
        for name in ("run_job.sh", "freshness_check.sh"):
            for n, line in enumerate((LIBEXEC / name).read_text(encoding="utf-8").splitlines(), 1):
                code = line.split("#", 1)[0] if not line.lstrip().startswith("#") else ""
                for word in code.replace('"', " ").replace("(", " ").split():
                    if "python" in word and not word.startswith("-"):
                        self.assertIn(word, ("/usr/bin/python3", "$PY"), "%s:%d %s" % (name, n, line))
        steps = (LIBEXEC / "job_steps.sh").read_text(encoding="utf-8")
        self.assertIn("\nPY=/usr/bin/python3\n", steps)
        runs = [ln for ln in steps.splitlines() if ln.startswith("run collect")]
        self.assertTrue(runs)
        for line in runs:
            self.assertIn('"$PY" -I -B "$CLI"', line)

    def test_a_non_default_home_and_profile_go_into_every_job(self):
        w = self.w
        state = os.path.join(w.root, "st")
        prof = os.path.join(w.root, "prof.json")
        with open(prof, "w") as f:
            f.write('{"contract": "profile", "contract_version": 1}')
        r = w.setup("--no-deploy", HAYFIND_HOME=state, HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for label, job in w.plists(state).items():
            env = job["EnvironmentVariables"]
            self.assertEqual((env["HAYFIND_HOME"], env["HAYFIND_PROFILE"]), (state, prof), label)
        server = w.plists(state)[labels.label("server")]
        self.assertEqual(server["Sockets"]["Listener"]["SockPathName"], os.path.join(state, "run", "server.sock"))
        self.assertEqual(S.non_default_env({"HOME": w.home, "HAYFIND_HOME": os.path.join(w.home, ".hayfind"),
                                            "HAYFIND_PROFILE": "~/.config/hayfind/profile.json"}), {})

    def test_the_jobs_run_the_deployed_copy_when_the_package_is_protected_or_deployed(self):
        w = self.w
        state = os.path.join(w.root, "st")
        self.assertEqual(S.jobs_package(state, {"HOME": w.home}), str(S.PKG))
        docs = os.path.join(w.home, "Documents")
        os.symlink(os.path.dirname(os.path.realpath(str(S.PKG))), docs)    # the package seen inside ~/Documents
        self.assertEqual(S.jobs_package(state, {"HOME": w.home}), os.path.join(state, "code", "hayfind"))
        os.unlink(docs)
        deployed_state = os.path.dirname(os.path.dirname(os.path.realpath(str(S.PKG))))
        self.assertEqual(S.jobs_package(deployed_state, {"HOME": w.home}),
                         os.path.join(deployed_state, "code", "hayfind"))

    def test_render_refuses_an_unknown_placeholder_and_kind(self):
        with self.assertRaises(ValueError):
            S.render("hourly", "/tmp/x", {"HOME": "/tmp/h"})
        with self.assertRaises(S.SetupError):
            S._fill({"a": ["@NOPE@"]}, {"LABEL": "x"})


class TestLoading(unittest.TestCase):
    def test_nothing_is_loaded_unless_asked(self):
        w = World(self)
        self.assertEqual(w.setup("--no-deploy").returncode, 0)
        self.assertEqual(w.lines("launchctl.txt"), [])
        self.assertFalse(os.path.exists(os.path.join(w.home, "Library", "LaunchAgents")))

    def test_load_installs_and_bootstraps_through_the_stand_in(self):
        w = World(self)
        r = w.setup("--no-deploy", "--load", "server")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        la = os.path.join(w.home, "Library", "LaunchAgents")
        server = labels.label("server")
        self.assertEqual(os.listdir(la), [server + ".plist"])
        self.assertEqual(mode(os.path.join(la, server + ".plist")), 0o644)
        dom = "gui/%d" % os.getuid()
        self.assertEqual(w.lines("launchctl.txt"), ["print %s/%s" % (dom, server),
                                                    "bootstrap %s %s" % (dom, os.path.join(la, server + ".plist"))])
        os.unlink(os.path.join(w.calls, "launchctl.txt"))
        r = w.setup("--no-deploy", "--load", "all", STUB_LOADED="1")       # loaded already: out, then in
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(sorted(os.listdir(la)), sorted(l + ".plist" for l in labels.all_labels()))
        calls = w.lines("launchctl.txt")      # bootstrapped once launchd no longer lists the old job
        self.assertEqual([c.split()[0] for c in calls], ["print", "bootout", "print", "bootstrap"] * 3)
        os.unlink(os.path.join(w.calls, "launchctl.txt"))
        r = w.setup("--no-deploy", "--unload", STUB_LOADED="1")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(os.listdir(la), [])
        self.assertEqual([c.split()[0] for c in w.lines("launchctl.txt")],
                         ["print", "bootout", "print"] * 4)        # the one-shot job too

    def test_the_real_tools_are_never_stand_ins(self):
        w = World(self)
        link = os.path.join(w.root, "lc")
        os.symlink("/bin/launchctl", link)
        for var, val in (("_HAYFIND_LAUNCHCTL", "/bin/launchctl"), ("_HAYFIND_LAUNCHCTL", link),
                         ("_HAYFIND_LAUNCHCTL", "launchctl"), ("_HAYFIND_TMUTIL", "/usr/bin/tmutil"),
                         ("_HAYFIND_TMUTIL", "tmutil"), ("_HAYFIND_LAUNCHCTL", "no-such-tool-for-a-test"),
                         ("_HAYFIND_LAUNCHCTL", "sub/lc"), ("_HAYFIND_TMUTIL", "-x")):
            with self.subTest(var=var, val=val):
                r = w.setup("--plan", "--load", "all", **{var: val})
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("refused", r.stderr)
        self.assertFalse(os.path.exists(w.state))
        r = w.setup("--no-deploy", "--load", "all", _HAYFIND_LAUNCHCTL=None)   # unnamed: /usr/bin/false, a failure
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("bootstrap exited 1", r.stdout)

    def test_the_account_home_is_refused_under_the_test_hooks(self):
        w = World(self)
        prof = os.path.join(w.root, "p.json")
        with open(prof, "w") as f:
            f.write('{"contract": "profile", "contract_version": 1}')
        r = w.setup("--plan", HOME=ACCOUNT.pw_dir, HAYFIND_HOME=os.path.join(w.root, "st"), HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("account's own home", r.stderr)


class TestDeployStep(unittest.TestCase):
    def test_setup_deploys_the_package_and_records_its_source(self):
        w = World(self)
        r = w.setup()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        code = os.path.join(w.state, "code")
        self.assertTrue(os.path.islink(code))
        with open(os.path.join(code, "DEPLOYED.json")) as f:
            dep = json.load(f)
        self.assertEqual(dep["source"], os.path.realpath(str(PKG)))
        self.assertEqual(dep["plugins"], {})
        self.assertTrue(os.path.isfile(os.path.join(code, "hayfind", "setup.py")))
        self.assertTrue(os.path.isfile(os.path.join(code, "hayfind", "launchd", "server.plist.in")))
        self.assertIn("up to date", w.setup().stdout)


if __name__ == "__main__":
    unittest.main()
