"""test_s_standins.py: under fake models nothing in this tree reaches a tool that would change the real Mac.

    scripts/run-tests.sh test_s_standins

HAYFIND_FAKE_MODELS=1 marks a test run. Then launchctl, tmutil, the agent installer, uv and the OWNER file are
only ever reached through a stand-in the test names (_HAYFIND_LAUNCHCTL, _HAYFIND_TMUTIL, _HAYFIND_INSTALL_AGENT,
_HAYFIND_UV, _HAYFIND_OWNER_FILE). One it doesn't name is /usr/bin/false, or for the OWNER file a path that never
exists. A stand-in is used by the absolute path it resolves to: a bare name goes through PATH first (type -P,
shutil.which), so `launchctl` alone is the real launchctl. A stand-in that is the real launchctl, tmutil or uv is
refused (install.sh) or replaced (the freshness check, client.launchctl); install.sh also refuses a stand-in that
resolves to no absolute path, a relative OWNER file, an agent installer named like the real one, and an installer or
OWNER file in a migration folder (the configured vault's, or the one in the account's own home). It refuses --remove
and --agent without their stand-ins, and refuses to run at all under the test hooks while $HOME is the account's
own home folder, where the real LaunchAgents folder and hq launcher are. The harness itself refuses a HOME that is
unset or the account's own, and install's selftest gives each test file a temp HOME. A state home counts as temp
only in the system's temp folders, tempfile's or one the runner names (_HAYFIND_TEST_TEMP_ROOTS), which the harness
refuses when it is the root, the account's home or a folder above it, or a live state folder.

Every probe stays safe even if the rule it checks were missing: the scripts are traced (bash -x) through --help or
an early exit, so no action runs; the refusal probes run only after the trace has shown that the stand-ins are not
the real tools; client.launchctl's subprocess call is mocked. run_suite.sh puts every test process under its
live-state sandbox too.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import os
import pwd
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import _harness  # noqa: E402
from _harness import LIBEXEC, require_temp_home  # noqa: E402
import _owner  # noqa: E402

if not os.environ.get("HAYFIND_HOME"):
    _T = os.path.realpath(tempfile.mkdtemp(prefix="hf-si-", dir="/tmp"))
    import atexit
    atexit.register(shutil.rmtree, _T, True)
    for _var, _sub in (("HAYFIND_HOME", "home"), ("HAYFIND_PROJECTS", "projects"), ("HAYFIND_REM_DIR", "rem"),
                       ("HAYFIND_GPU_DIR", "gpu")):
        os.makedirs(os.path.join(_T, _sub), mode=0o700)
        os.environ[_var] = os.path.join(_T, _sub)
    os.environ["HAYFIND_NOTES_DB"] = os.path.join(_T, "notes", "NoteStore.sqlite")
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
os.environ["HAYFIND_NO_AUTODEPLOY"] = "1"
os.environ["HAYFIND_NO_LAUNCHD"] = "1"
require_temp_home("test_s_standins")

from hayfind import client  # noqa: E402
from hayfind import cmd_admin  # noqa: E402

ACCOUNT_HOME = pwd.getpwuid(os.getuid()).pw_dir
TOOLS = ("TMUTIL", "UV", "INSTALL_AGENT", "LAUNCHCTL", "OWNER_FILE")
REAL = {"LAUNCHCTL": "/bin/launchctl", "TMUTIL": "/usr/bin/tmutil"}
STANDIN_VARS = ("_HAYFIND_TMUTIL", "_HAYFIND_UV", "_HAYFIND_INSTALL_AGENT", "_HAYFIND_LAUNCHCTL", "_HAYFIND_OWNER_FILE")
_ASSIGN = re.compile(r"^\++ (%s)=(.*)$" % "|".join(TOOLS + ("LOCALHOST", "MIG")))
UV_CANDIDATES = ("/opt/homebrew/bin/uv", "/usr/local/bin/uv", os.path.join(ACCOUNT_HOME, ".local", "bin", "uv"),
                 os.path.join(ACCOUNT_HOME, ".cargo", "bin", "uv"))


def _unquote(v):
    if len(v) >= 2 and v[0] == v[-1] == "'":
        return v[1:-1].replace("'\\''", "'")
    return v


def traced(stderr):
    """{variable: last value assigned} from a `bash -x` trace."""
    out = {}
    for line in stderr.splitlines():
        m = _ASSIGN.match(line)
        if m:
            out[m.group(1)] = _unquote(m.group(2))
    return out


class _Tree(object):
    """A temp tree under /tmp: a fake account home and a state home."""

    def __init__(self, case):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="hf-si-", dir="/tmp"))
        case.addCleanup(shutil.rmtree, self.root, True)
        for sub in ("home", "state"):
            os.mkdir(os.path.join(self.root, sub), 0o700)
        self.home = os.path.join(self.root, "home")
        self.agents = os.path.join(self.home, "Library", "LaunchAgents")
        os.makedirs(self.agents)
        with open(os.path.join(self.agents, "x.plist"), "w") as f:
            f.write("<plist/>")

    def env(self, **kw):
        e = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8", "PYTHONDONTWRITEBYTECODE": "1",
             "HOME": self.home, "HAYFIND_HOME": os.path.join(self.root, "state"),
             "HAYFIND_FAKE_MODELS": "1",
             "HAYFIND_DRY_MAIL": "1", "HAYFIND_NO_AUTODEPLOY": "1", "HAYFIND_NO_LAUNCHD": "1",
             "_HAYFIND_LOCALHOSTNAME": "test"}
        e.update(kw)
        return {k: v for k, v in e.items() if v is not None}

    def listing(self):
        out = []
        for dp, dns, fns in os.walk(self.root):
            for n in sorted(dns + fns):
                out.append(os.path.relpath(os.path.join(dp, n), self.root))
        return sorted(out)


def run(argv, env, timeout=60):
    return subprocess.run(argv, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)


@_owner.needs_owner
class TestInstallStandIns(unittest.TestCase):
    """The owner's install.sh, private since the split: run from a copy of the package (_owner.install_sh)."""

    def setUp(self):
        self.INSTALL = _owner.install_sh()

    def trace_help(self, t, **env):
        r = run(["/bin/bash", "-x", self.INSTALL, "--help"], t.env(**env))
        return r, traced(r.stderr)

    def assert_safe(self, values):
        """Stop before any probe that would act if a stand-in were the real tool."""
        for name in TOOLS:
            v = values.get(name)
            if v is None or os.path.realpath(v) in REAL.values() or v.endswith("/install-agent.sh") \
                    or "_Migration" in v:
                self.fail("unsafe to probe further: %s resolves to %r under the test hooks" % (name, v))

    def test_an_unnamed_stand_in_is_never_the_real_tool(self):
        t = _Tree(self)
        r, values = self.trace_help(t)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        for name in ("TMUTIL", "UV", "INSTALL_AGENT", "LAUNCHCTL"):
            self.assertEqual(values.get(name), "/usr/bin/false", name)
        owner = values.get("OWNER_FILE")
        self.assertIsNotNone(owner)
        self.assertFalse(os.path.lexists(owner), owner)
        self.assertNotIn("_Migration", owner)

    def test_a_named_stand_in_is_used(self):
        t = _Tree(self)
        stub = os.path.join(t.root, "stub")
        r, values = self.trace_help(t, _HAYFIND_LAUNCHCTL=stub, _HAYFIND_TMUTIL=stub, _HAYFIND_UV=stub,
                                    _HAYFIND_INSTALL_AGENT=stub, _HAYFIND_OWNER_FILE=stub)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        for name in TOOLS:
            self.assertEqual(values.get(name), stub, name)

    def test_a_stand_in_that_is_the_real_tool_is_refused(self):
        t = _Tree(self)
        link = os.path.join(t.root, "lc")
        os.symlink("/bin/launchctl", link)
        for var, val in (("_HAYFIND_LAUNCHCTL", "/bin/launchctl"), ("_HAYFIND_LAUNCHCTL", link),
                         ("_HAYFIND_TMUTIL", "/usr/bin/tmutil")):
            with self.subTest(var=var, val=val):
                r = run(["/bin/bash", self.INSTALL, "--help"], t.env(**{var: val}))
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("refused", r.stderr)
                self.assertNotIn("usage", r.stdout.lower())

    def test_the_account_home_is_refused_under_the_test_hooks(self):
        t = _Tree(self)
        r = run(["/bin/bash", self.INSTALL, "--help"], t.env(HOME=ACCOUNT_HOME))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("own home", r.stderr)
        r = run(["/bin/bash", self.INSTALL, "--help"], t.env(HOME=ACCOUNT_HOME, HAYFIND_FAKE_MODELS=None))
        self.assertEqual(r.returncode, 0, "outside the test hooks --help just prints: " + r.stderr[-500:])

    def refused(self, t, **env):
        r = run(["/bin/bash", "-x", self.INSTALL, "--help"], t.env(**env))
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr[-3000:])
        self.assertNotIn("usage", r.stdout.lower())
        return r, traced(r.stderr)

    def test_a_bare_name_is_resolved_first_and_the_real_tool_refused(self):
        t = _Tree(self)
        cases = [("_HAYFIND_LAUNCHCTL", "launchctl", "LAUNCHCTL", "/bin/launchctl"),
                 ("_HAYFIND_TMUTIL", "tmutil", "TMUTIL", "/usr/bin/tmutil")]
        uv = shutil.which("uv", path="/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin")
        if uv:
            cases.append(("_HAYFIND_UV", "uv", "UV", uv))
        for var, val, name, real in cases:
            with self.subTest(var=var, val=val):
                r, values = self.refused(t, **{var: val})
                self.assertIn("refused", r.stderr)
                self.assertEqual(values.get(name), real, "the bare name was resolved before the check")

    def test_the_real_uv_is_refused(self):
        t = _Tree(self)
        real = [p for p in UV_CANDIDATES if os.path.exists(p)]
        if not real:
            self.skipTest("no uv on this Mac")
        for p in real:
            with self.subTest(uv=p):
                r, _ = self.refused(t, _HAYFIND_UV=p)
                self.assertIn("the uv stand-in is the real uv", r.stderr)

    def test_a_stand_in_that_resolves_to_no_absolute_path_is_refused(self):
        t = _Tree(self)
        for var, val in (("_HAYFIND_LAUNCHCTL", "no-such-tool-for-a-test"), ("_HAYFIND_INSTALL_AGENT", "sub/agent"),
                         ("_HAYFIND_TMUTIL", "-x"), ("_HAYFIND_OWNER_FILE", "OWNER")):
            with self.subTest(var=var, val=val):
                r, _ = self.refused(t, **{var: val})
                self.assertIn("refused", r.stderr)

    def test_a_bare_stand_in_on_path_runs_by_its_absolute_path(self):
        t = _Tree(self)
        bindir = os.path.join(t.home, ".local", "bin")          # on install.sh's own PATH, under the temp HOME
        os.makedirs(bindir)
        stub = os.path.join(bindir, "lc-stand-in")
        with open(stub, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(stub, 0o755)
        r, values = self.trace_help(t, _HAYFIND_LAUNCHCTL="lc-stand-in")
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertEqual(values.get("LAUNCHCTL"), stub)

    def test_an_installer_named_like_the_real_one_is_refused(self):
        t = _Tree(self)
        named = os.path.join(t.root, "install-agent.sh")
        with open(named, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(named, 0o755)
        link = os.path.join(t.root, "agent-link")
        os.symlink(named, link)
        for val, says in ((named, "named like the real one"), (link, "resolves to one named like the real one")):
            with self.subTest(val=val):
                r, _ = self.refused(t, _HAYFIND_INSTALL_AGENT=val)
                self.assertIn(says, r.stderr)

    def test_stand_ins_in_a_migration_folder_are_refused(self):
        t = _Tree(self)
        r, values = self.trace_help(t)                         # the default documents tree, under the temp HOME
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        mig = values["MIG"]
        self.assertTrue(mig.startswith(t.home + "/"), mig)
        os.makedirs(mig)
        agent, owner = os.path.join(mig, "agent-stub"), os.path.join(mig, "OWNER")
        for p in (agent, owner):
            with open(p, "w") as f:
                f.write("#!/bin/sh\nexit 0\n")
            os.chmod(p, 0o755)
        outside = os.path.join(t.root, "agent-outside")
        os.symlink(agent, outside)
        account_mig = ACCOUNT_HOME + mig[len(t.home):]          # the one under the account's home, never opened
        for env in ({"_HAYFIND_INSTALL_AGENT": agent}, {"_HAYFIND_OWNER_FILE": owner},
                    {"_HAYFIND_INSTALL_AGENT": outside},
                    {"_HAYFIND_OWNER_FILE": os.path.join(account_mig, "no-such-file-for-a-test")},
                    {"_HAYFIND_INSTALL_AGENT": os.path.join(account_mig, "no-such-tool-for-a-test")}):
            with self.subTest(env=sorted(env)):
                r, _ = self.refused(t, **env)
                self.assertIn("in a migration folder", r.stderr)

    def test_remove_needs_its_stand_in(self):
        t = _Tree(self)
        self.assert_safe(self.trace_help(t)[1])
        before = t.listing()
        r = run(["/bin/bash", self.INSTALL, "--remove"], t.env())
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertIn("refused: --remove", r.stderr)
        self.assertEqual(t.listing(), before)

    def test_agent_needs_both_stand_ins(self):
        t = _Tree(self)
        self.assert_safe(self.trace_help(t)[1])
        stub = os.path.join(t.root, "stub-agent")
        for extra in ({}, {"_HAYFIND_INSTALL_AGENT": stub}, {"_HAYFIND_OWNER_FILE": stub}):
            with self.subTest(extra=sorted(extra)):
                before = t.listing()
                r = run(["/bin/bash", self.INSTALL, "--agent", "all"], t.env(**extra))
                self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
                self.assertIn("refused: --agent", r.stderr)
                self.assertEqual(t.listing(), before)


class TestFreshnessStandIn(unittest.TestCase):
    """The freshness check exits early when the state folder is gone, before it asks launchctl anything."""

    SCRIPT = str(LIBEXEC / "freshness_check.sh")

    def trace(self, t, **env):
        r = run(["/bin/bash", "-x", self.SCRIPT, "--job"],
                t.env(HAYFIND_HOME=os.path.join(t.root, "gone"), **env), timeout=120)
        return r, traced(r.stderr)

    def test_an_unnamed_stand_in_is_never_the_real_launchctl(self):
        t = _Tree(self)
        r, values = self.trace(t)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertIn("state folder gone", r.stdout)
        self.assertEqual(values.get("LAUNCHCTL"), "/usr/bin/false")
        self.assertFalse([ln for ln in r.stderr.splitlines() if re.match(r"^\++ /bin/launchctl\b", ln)])

    def test_a_stand_in_that_is_the_real_launchctl_is_not_used(self):
        t = _Tree(self)
        link = os.path.join(t.root, "lc")
        os.symlink("/bin/launchctl", link)
        for val in ("/bin/launchctl", link):
            with self.subTest(val=val):
                r, values = self.trace(t, _HAYFIND_LAUNCHCTL=val)
                self.assertEqual(r.returncode, 0, r.stderr[-2000:])
                self.assertEqual(values.get("LAUNCHCTL"), "/usr/bin/false")

    def test_a_named_stand_in_is_used(self):
        t = _Tree(self)
        stub = os.path.join(t.root, "stub")
        r, values = self.trace(t, _HAYFIND_LAUNCHCTL=stub)
        self.assertEqual(values.get("LAUNCHCTL"), stub)

    def test_a_bare_name_is_resolved_first(self):
        t = _Tree(self)
        for val, want in (("launchctl", "/usr/bin/false"), ("true", "/usr/bin/true"),
                          ("no-such-tool-for-a-test", "/usr/bin/false"), ("sub/lc", "/usr/bin/false"),
                          ("-x", "/usr/bin/false")):
            with self.subTest(val=val):
                r, values = self.trace(t, _HAYFIND_LAUNCHCTL=val)
                self.assertEqual(r.returncode, 0, r.stderr[-2000:])
                self.assertEqual(values.get("LAUNCHCTL"), want)
                self.assertFalse([ln for ln in r.stderr.splitlines() if re.match(r"^\++ (/bin/)?launchctl\b", ln)])


class TestClientStandIn(unittest.TestCase):
    def argv_of_launchctl(self, fake, env):
        calls = []

        def fake_run(argv, **kw):
            calls.append(list(argv))
            return subprocess.CompletedProcess(argv, 1, "", "")
        with mock.patch.object(client.C, "FAKE_MODELS", fake), mock.patch.dict(os.environ, env), \
                mock.patch.object(client.subprocess, "run", fake_run):
            for k in STANDIN_VARS:
                if k not in env:
                    os.environ.pop(k, None)
            client.launchctl("print", "gui/0/x")
        self.assertEqual(len(calls), 1)
        return calls[0]

    def test_without_a_stand_in_nothing_real_runs(self):
        self.assertEqual(self.argv_of_launchctl(True, {})[0], "/usr/bin/false")

    def test_a_stand_in_that_is_the_real_launchctl_is_not_used(self):
        self.assertEqual(self.argv_of_launchctl(True, {"_HAYFIND_LAUNCHCTL": "/bin/launchctl"})[0], "/usr/bin/false")

    def test_a_named_stand_in_is_used(self):
        self.assertEqual(self.argv_of_launchctl(True, {"_HAYFIND_LAUNCHCTL": "/x/stub"})[0], "/x/stub")

    def test_outside_the_test_hooks_it_is_the_real_one(self):
        self.assertEqual(self.argv_of_launchctl(False, {})[0], "/bin/launchctl")   # mocked: nothing runs

    def test_a_bare_name_is_resolved_through_path_first(self):
        d = os.path.realpath(tempfile.mkdtemp(prefix="hf-si-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, d, True)
        stub = os.path.join(d, "lc-stand-in")
        with open(stub, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(stub, 0o755)
        path = d + ":/usr/bin:/bin:/usr/sbin:/sbin"
        for val, want in (("launchctl", "/usr/bin/false"), ("lc-stand-in", stub),
                          ("no-such-tool-for-a-test", "/usr/bin/false"), ("sub/lc", "/usr/bin/false")):
            with self.subTest(val=val):
                self.assertEqual(self.argv_of_launchctl(True, {"_HAYFIND_LAUNCHCTL": val, "PATH": path})[0], want)


class TestHarnessHome(unittest.TestCase):
    """The tests themselves refuse the account's own home, and install's selftest gives each file a temp one. A
    state home must sit in a temp folder: the system's, tempfile's or one the runner names in
    _HAYFIND_TEST_TEMP_ROOTS, never the root, the account's home or a folder above it, or a live state folder."""

    def test_the_account_home_or_no_home_is_refused(self):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-si-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, tmp, True)
        for home in (ACCOUNT_HOME, ACCOUNT_HOME + "/", None):
            with self.subTest(home=home), mock.patch.dict(os.environ):
                if home is None:
                    os.environ.pop("HOME", None)
                else:
                    os.environ["HOME"] = home
                with self.assertRaises(SystemExit):
                    _harness.require_temp_home("test")
        with mock.patch.dict(os.environ, {"HOME": tmp}):
            _harness.require_temp_home("test")                 # a temp HOME passes

    def test_the_selftest_gives_every_test_file_a_temp_home(self):
        base = os.path.realpath(tempfile.mkdtemp(prefix="hf-si-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, base, True)
        env = cmd_admin._tree(base)
        self.assertIn("HOME", env)
        self.assertTrue(env["HOME"].startswith(base + "/"), env["HOME"])
        self.assertTrue(os.path.isdir(env["HOME"]))
        self.assertNotEqual(os.path.realpath(env["HOME"]), os.path.realpath(ACCOUNT_HOME))

    # The temp folders a state home must be in: the system's, tempfile's and the runner's named ones, nothing of the
    # account's own unless the runner names it. INVENTED is a made-up folder outside every system temp folder.
    INVENTED = "/hf-invented-temp-root"

    def test_without_the_variable_no_folder_of_the_account_is_temp(self):
        roots = _harness.temp_roots({}, tmpdir="/tmp")
        self.assertEqual(roots[:len(_harness.SYSTEM_TEMP_ROOTS)], _harness.SYSTEM_TEMP_ROOTS)
        for p in (os.path.join(ACCOUNT_HOME, "hf-work", "home"), os.path.join(ACCOUNT_HOME, "x"), ACCOUNT_HOME,
                  os.path.join(self.INVENTED, "a", "home")):
            with self.subTest(path=p):
                self.assertFalse(_harness.is_temp(p, roots))
        self.assertTrue(_harness.is_temp("/tmp/hf-si/home", roots))
        self.assertTrue(_harness.is_temp("/private/var/folders/x/home", roots))

    def test_a_folder_the_runner_names_is_temp_and_one_beside_it_is_not(self):
        named = os.path.join(self.INVENTED, "a")
        other = os.path.join(self.INVENTED, "c")
        roots = _harness.temp_roots({_harness.TEMP_ROOTS_VAR: os.pathsep.join(("", named, other, ""))}, tmpdir="/tmp")
        self.assertIn(named, roots)
        self.assertIn(other, roots)
        self.assertTrue(_harness.is_temp(os.path.join(named, "t1", "home"), roots))
        self.assertTrue(_harness.is_temp(os.path.join(other, "home"), roots))
        self.assertFalse(_harness.is_temp(os.path.join(self.INVENTED, "b", "home"), roots))   # beside it
        self.assertFalse(_harness.is_temp(os.path.join(self.INVENTED, "a2", "home"), roots))  # a longer name
        self.assertFalse(_harness.is_temp(named, roots))                                     # the folder itself
        in_home = os.path.join(ACCOUNT_HOME, "hf-work")                    # a folder of the account's, once named
        roots = _harness.temp_roots({_harness.TEMP_ROOTS_VAR: in_home}, tmpdir="/tmp")
        self.assertTrue(_harness.is_temp(os.path.join(in_home, "t1", "home"), roots))
        self.assertFalse(_harness.is_temp(os.path.join(ACCOUNT_HOME, "hf-other", "home"), roots))

    def test_the_root_the_home_a_folder_above_it_or_a_live_home_is_refused(self):
        live = os.path.join(self.INVENTED, "live")
        refused = ("/", ACCOUNT_HOME, ACCOUNT_HOME + "/", os.path.dirname(ACCOUNT_HOME), "relative/runs", live,
                   os.path.join(live, "runs"), self.INVENTED, _harness.LIVE_HOMES[-1])
        for root in refused:
            for value in (root, os.pathsep.join(("/tmp", root))):
                with self.subTest(value=value):
                    with self.assertRaises(SystemExit) as cm:
                        _harness.temp_roots({_harness.TEMP_ROOTS_VAR: value}, tmpdir="/tmp",
                                            live_homes=(live, _harness.LIVE_HOMES[-1]))
                    self.assertIn(_harness.TEMP_ROOTS_VAR, str(cm.exception))
        for i, live_home in enumerate(_harness.LIVE_HOMES):                      # the harness's own live homes too
            with self.subTest(live_home=i), self.assertRaises(SystemExit):
                _harness.temp_roots({_harness.TEMP_ROOTS_VAR: live_home}, tmpdir="/tmp")

    def test_the_tempfile_folder_is_temp_unless_it_is_the_home_or_above(self):
        tmp = tempfile.gettempdir()
        self.assertTrue(_harness.is_temp(os.path.join(tmp, "hf-si", "home")))
        roots = _harness.temp_roots({}, tmpdir=self.INVENTED)
        self.assertTrue(_harness.is_temp(os.path.join(self.INVENTED, "hf-si", "home"), roots))
        for tmpdir in (ACCOUNT_HOME, "/", os.path.dirname(ACCOUNT_HOME), "relative", _harness.LIVE_HOMES[-1]):
            with self.subTest(tmpdir=tmpdir):
                roots = _harness.temp_roots({}, tmpdir=tmpdir)                   # left out, not an error
                self.assertEqual(roots, _harness.SYSTEM_TEMP_ROOTS)
                self.assertFalse(_harness.is_temp(os.path.join(ACCOUNT_HOME, "hf-work", "home"), roots))

    def test_every_temp_root_in_use_passes_the_harness_check(self):
        for root in _harness.TEMP_ROOTS:
            with self.subTest(root=root):
                self.assertIsNone(_harness.unsafe_root(root))
        self.assertTrue(_harness.is_temp(os.environ["HAYFIND_HOME"]))      # this file's own state home

    def _import_harness(self, value):
        """Import _harness in a child with a temp HOME and _HAYFIND_TEST_TEMP_ROOTS at `value` (None: unset);
        (exit code, stdout, stderr), stdout the TEMP_ROOTS it built, one per line."""
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-si-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, tmp, True)
        env = {"HOME": tmp, "PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"}
        for k in ("_HAYFIND_TEST_LIVE_HOMES", "PYTHONPYCACHEPREFIX", "TMPDIR"):
            if os.environ.get(k):
                env[k] = os.environ[k]
        if value is not None:
            env[_harness.TEMP_ROOTS_VAR] = value
        code = ("import sys; sys.path.insert(0, %r); import _harness; print('\\n'.join(_harness.TEMP_ROOTS))"
                % str(_harness.HERE))
        r = subprocess.run([sys.executable, "-B", "-c", code], env=env, cwd=tmp, capture_output=True, text=True,
                           timeout=120)
        return r.returncode, r.stdout.splitlines(), r.stderr

    def test_the_harness_reads_the_runner_variable_on_import(self):
        named = os.path.join(self.INVENTED, "runs")
        rc, roots, err = self._import_harness(named)
        self.assertEqual(rc, 0, err)
        self.assertIn(named, roots)
        rc, roots, err = self._import_harness(None)
        self.assertEqual(rc, 0, err)
        self.assertNotIn(named, roots)
        self.assertEqual(tuple(roots[:len(_harness.SYSTEM_TEMP_ROOTS)]), _harness.SYSTEM_TEMP_ROOTS)
        for bad in ("/", ACCOUNT_HOME):
            with self.subTest(bad="root" if bad == "/" else "account home"):
                rc, roots, err = self._import_harness(bad)
                self.assertEqual(rc, 1)
                self.assertEqual(roots, [])
                self.assertIn(_harness.TEMP_ROOTS_VAR, err)


if __name__ == "__main__":
    unittest.main()
