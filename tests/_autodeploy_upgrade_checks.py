"""_autodeploy_upgrade_checks.py: from an installed wheel, the command line deploys only toward a newer version,
tries once an hour at most, and never before mcp. test_s_autodeploy_after_upgrade (/usr/bin/python3) and
test_v_autodeploy_after_upgrade (the venv's Python, the one a uv tool runs on) both run these.

- the order of versions is PEP 440's for N(.N)*, an a, b or rc part, .postN and .devN: a deployed copy older than
  this package is redeployed (an earlier release, a pre-release or a dev release of this one, a shorter release),
  and one at the same version (1.0 and 1.0.0 are one) or newer is left alone (a post-release, a later dev or
  pre-release of the next one, 10.0.0 after 2.5.0), whatever the command; a deployed copy whose version line isn't
  such a version, or isn't a string, tells none and is redeployed; an installed version that can't be ordered
  never deploys;
- one try an hour: the try is written to the state folder's state/autodeploy-tried (this version) before deploy.sh
  runs, so after a deploy that failed, or one that left the versions apart, no command runs deploy.sh again
  within the hour, and the one after the hour does; a new installed version, a record for another version and
  one that can't be read don't hold a try back; a try that can't be written down isn't made; a work tree neither
  reads nor writes the record and redeploys before every command as before; the deployed copy, the switch, the
  excluded commands and a deployed copy at this version write none;
- mcp never deploys, from an installed wheel (where it reads no file either) or from a work tree;
- end to end, with copies of the package whose deploy.sh is a stand-in that records its run and sleeps 2 s (one
  that then fails, for a failed deploy): after an upgrade whose deploy failed, the first command waits for the
  stand-in and the next ones return in well under a second without running it, the installed command itself
  among them; an older installed command beside a newer deployed copy and mcp after an upgrade don't wait (the
  timing checks);
- with each copy's own deploy.sh, counted by a wrapper: a deploy that fails for real (the state's code is a
  folder, not the link) runs once, and the next commands neither run it nor say it failed; a newer work tree's
  deploy is left in place by an older installed command, and a newer installed version deploys over it.

The in-process cases replace cli.HERE, subprocess.run and the package's version; the others run children on this
interpreter with a temp HOME and state folder and no profile. stdlib only; runs on /usr/bin/python3 3.9 and on
the venv's Python.
"""
from __future__ import annotations

import io
import os
import subprocess
import sys
import time
from pathlib import Path
from unittest import mock

from _harness import require_temp_home   # noqa: E402

require_temp_home("_autodeploy_upgrade_checks")

import hayfind                           # noqa: E402
from hayfind import cli                  # noqa: E402
from hayfind import common as C          # noqa: E402

import _autodeploy_checks as A           # noqa: E402

HOUR_S = 3600
MINE = "2.5.0"                           # the installed package's version in the in-process cases
OLDER = ("2.4.9", "2.5.0rc1", "2.5.0b2", "2.5.0a1", "2.5.0.dev3", "2.5.0rc1.post1", "2.5.0a1.dev2", "1.99.99",
         "2", "0.0.1")
SAME_OR_NEWER = ("2.5.0", "2.5", "2.5.0.0", "2.5.0.post1", "2.5.0.post1.dev1", "2.5.1.dev0", "2.6.0a1", "2.10.0",
                 "10.0.0", "3")
# an installed pre-release or dev release against what may be deployed: (installed, deployed, deploys)
PRE_RELEASES = (("2.5.0rc2", "2.5.0rc1", 1), ("2.5.0rc2", "2.5.0rc2.dev1", 1), ("2.5.0rc2", "2.5.0", 0),
                ("2.5.0rc2", "2.5.0rc2", 0), ("2.5.0.dev2", "2.5.0.dev1", 1), ("2.5.0.dev2", "2.5.0a1", 0),
                ("2.5.0a1", "2.5.0.dev9", 1), ("2.5.0.post2", "2.5.0.post1", 1), ("2.5.0.post2", "2.5.1rc1", 0))
NOT_ORDERED = ("2.5.0+local", "latest", "2.5.0-1", "v2.5.0", "")
# version lines that tell no version: not one of the forms, or not a string literal
TELL_NONE = ('__version__ = "latest"\n', '__version__ = "2.5.0+abc"\n', "__version__ = VERSION\n",
             '__version__ = "2.6.0\n', "__version__ = '2.6.0\"\n")
FAILING_STANDIN = A.DEPLOY_STANDIN + "exit 1\n"


class Failing(A.Calls):
    """subprocess.run's stand-in for a deploy.sh that fails: records each argv and env, runs nothing, exit 1."""

    def __call__(self, argv, *a, **kw):
        self.seen.append(([str(x) for x in argv], dict(kw.get("env") or {})))
        return subprocess.CompletedProcess(argv, 1, "", "deploy: the stand-in refused\n")


class InProcess(object):
    def setUp(self):
        self.root = A.temp_root(self, "hf-ap-")
        self.code = self.root / "code"
        self.state = self.root / "state"
        self.stamp = self.state / "autodeploy-tried"
        self.installed = self.root / A.INSTALLED

    def run_cmds(self, cmds, here=None, version=MINE, fake=None, **env):
        """maybe_autodeploy(cmd) for each command, as if from `here` (the installed copy) at `version`, with the
        temp root's code/ and state/; returns (fake, what it wrote to stderr)."""
        fake = fake if fake is not None else A.Calls()
        err = io.StringIO()
        e = dict((k, v) for k, v in os.environ.items() if k != "HAYFIND_NO_AUTODEPLOY")
        e.update(env)
        with mock.patch.dict(os.environ, e, clear=True), mock.patch.object(C.P, "code", self.code), \
                mock.patch.object(C.P, "state", self.state), \
                mock.patch.object(cli, "HERE", Path(here if here is not None else self.installed)), \
                mock.patch.object(cli.subprocess, "run", fake), mock.patch.object(hayfind, "__version__", version), \
                mock.patch.object(sys, "stderr", err):
            for cmd in cmds:
                cli.maybe_autodeploy(cmd)
        return fake, err.getvalue()

    def deploys(self, cmds, **kw):
        return len(self.run_cmds(cmds, **kw)[0].deploys())

    def deployed_line(self, text):
        (self.code / "hayfind").mkdir(parents=True, exist_ok=True)
        (self.code / "hayfind" / "__init__.py").write_text('"""hayfind."""\n' + text, encoding="utf-8")

    def fresh(self):
        """Forget the last try, so the next command is a first try."""
        if self.stamp.exists():
            self.stamp.unlink()

    def age_stamp(self, seconds):
        t = time.time() + seconds
        os.utime(str(self.stamp), (t, t))


class OnlyTowardANewerVersion(InProcess):
    def test_an_older_deployed_copy_is_redeployed(self):
        for v in OLDER:
            self.fresh()
            A.write_version(self.code, v)
            self.assertEqual(self.deploys(["search"]), 1, v)

    def test_the_same_or_a_newer_deployed_version_is_left_alone(self):
        for v in SAME_OR_NEWER:
            A.write_version(self.code, v)
            self.assertEqual(self.run_cmds(A.EVERYDAY)[0].argvs(), [], v)
            A.write_version(self.code, v, quote="'")
            self.assertEqual(self.run_cmds(["search", "show"])[0].argvs(), [], v)
        self.deployed_line("__version__ = '2.5.1'  # a comment after it\n")
        self.assertEqual(self.run_cmds(["search"])[0].argvs(), [])
        self.assertFalse(self.stamp.exists())

    def test_pre_releases_and_dev_releases_take_their_places(self):
        for mine, deployed, want in PRE_RELEASES:
            self.fresh()
            A.write_version(self.code, deployed)
            self.assertEqual(self.deploys(["search"], version=mine), want, (mine, deployed))

    def test_a_deployed_version_line_that_tells_none_is_redeployed(self):
        for text in TELL_NONE:
            self.fresh()
            self.deployed_line(text)
            self.assertEqual(self.deploys(["search"]), 1, text)

    def test_an_installed_version_that_cant_be_ordered_never_deploys(self):
        for mine in NOT_ORDERED:
            A.write_version(self.code, "0.0.1")
            self.assertEqual(self.run_cmds(A.EVERYDAY, version=mine)[0].argvs(), [], mine)
            (self.code / "hayfind" / "__init__.py").unlink()      # one that tells none: still nothing
            self.assertEqual(self.run_cmds(["search"], version=mine)[0].argvs(), [], mine)
        self.assertFalse(self.stamp.exists())
        self.assertEqual(self.deploys(["search"]), 1)              # the control: an ordered version deploys


class OneTryAnHour(InProcess):
    def setUp(self):
        super(OneTryAnHour, self).setUp()
        A.write_version(self.code, "0.0.1")                        # an upgrade waiting to be deployed

    def test_a_failed_deploy_isnt_run_again_within_the_hour(self):
        fake, err = self.run_cmds(["search"], fake=Failing())
        self.assertEqual(len(fake.deploys()), 1)
        self.assertIn("deploy failed (1)", err)
        self.assertEqual(self.stamp.read_text(encoding="utf-8"), MINE + "\n")
        self.assertEqual(os.stat(str(self.state)).st_mode & 0o777, 0o700)
        fake, err = self.run_cmds(A.EVERYDAY * 3, fake=Failing())
        self.assertEqual((fake.argvs(), err), ([], ""))
        self.age_stamp(-(HOUR_S - 60))                             # within the hour still
        self.assertEqual(self.deploys(["search"], fake=Failing()), 0)
        self.age_stamp(-(HOUR_S + 1))                              # the hour is up: one more try
        fake, err = self.run_cmds(["search", "show", "mark"], fake=Failing())
        self.assertEqual(len(fake.deploys()), 1)
        self.assertEqual(err.count("deploy failed"), 1)
        self.age_stamp(HOUR_S + 60)                                # a clock set back: the record is stale too
        self.assertEqual(self.deploys(["search"], fake=Failing()), 1)

    def test_a_deploy_that_leaves_the_versions_apart_isnt_run_again_either(self):
        self.assertEqual(self.deploys(["search"]), 1)              # exit 0, the deployed copy still older
        self.assertEqual(self.run_cmds(A.EVERYDAY)[0].argvs(), [])

    def test_a_new_installed_version_is_tried_at_once(self):
        self.assertEqual(self.deploys(["search"], fake=Failing()), 1)
        self.assertEqual(self.deploys(["search"], fake=Failing()), 0)
        self.assertEqual(self.deploys(["search", "show"], version="2.5.1", fake=Failing()), 1)
        self.assertEqual(self.stamp.read_text(encoding="utf-8"), "2.5.1\n")

    def test_a_record_for_another_version_or_one_that_cant_be_read_holds_nothing_back(self):
        self.state.mkdir()
        for data in (b"2.4.0\n", b"\n", b"2.5.0\xff\n", b"2.5.0 2.5.0\n"):
            self.stamp.write_bytes(data)
            self.assertEqual(self.deploys(["search"], fake=Failing()), 1, data)
        self.assertEqual(self.stamp.read_text(encoding="utf-8"), MINE + "\n")

    def test_a_try_that_cant_be_written_down_isnt_made(self):
        self.state.write_text("a file where the state/ folder goes\n", encoding="utf-8")
        self.assertEqual(self.run_cmds(A.EVERYDAY)[0].argvs(), [])
        self.state.unlink()
        self.stamp.mkdir(parents=True)                             # the record's place is a folder
        self.assertEqual(self.run_cmds(A.EVERYDAY)[0].argvs(), [])
        self.stamp.rmdir()
        self.assertEqual(self.deploys(["search"]), 1)              # the control: it deploys

    def test_a_work_tree_ignores_the_record_and_redeploys_before_every_command(self):
        here = A.make_tree(self.root / "wt")
        self.assertEqual(self.deploys(A.EVERYDAY, here=here), len(A.EVERYDAY))
        self.assertFalse(self.stamp.exists())                      # and writes none
        self.assertEqual(self.deploys(["search"]), 1)              # the installed copy's try ...
        self.assertEqual(self.deploys(A.EVERYDAY, here=here, fake=Failing()), len(A.EVERYDAY))   # ... holds none

    def test_no_record_where_nothing_is_tried(self):
        self.assertEqual(self.run_cmds(A.EVERYDAY, here=A.deployed_here())[0].argvs(), [])
        self.assertEqual(self.run_cmds(A.EVERYDAY, HAYFIND_NO_AUTODEPLOY="1")[0].argvs(), [])
        self.assertEqual(self.run_cmds(A.EXCLUDED)[0].argvs(), [])
        A.write_version(self.code, MINE)
        self.assertEqual(self.run_cmds(A.EVERYDAY)[0].argvs(), [])
        self.assertFalse(self.state.exists())


class TheMcpServerStartsAtOnce(InProcess):
    def setUp(self):
        super(TheMcpServerStartsAtOnce, self).setUp()
        A.write_version(self.code, "0.0.1")

    def test_mcp_from_an_installed_wheel_never_deploys_and_reads_no_file(self):
        def refuse(*a, **kw):
            raise AssertionError("a file was read: %r" % (a[:1],))
        with mock.patch("builtins.open", refuse), mock.patch.object(Path, "exists", refuse), \
                mock.patch.object(os, "stat", refuse):
            self.assertEqual(self.run_cmds(["mcp"] * 3)[0].argvs(), [])
        self.assertFalse(self.stamp.exists())
        self.assertEqual(self.deploys(["search"]), 1)              # the control: another command deploys

    def test_mcp_from_a_work_tree_never_deploys_either(self):
        here = A.make_tree(self.root / "wt")
        self.assertEqual(self.deploys(["mcp"] * 3, here=here), 0)
        self.assertEqual(self.deploys(["search"], here=here), 1)    # the control: another command deploys


class EndToEnd(object):
    """Children on copies of the package whose deploy.sh is a stand-in that records its run and sleeps 2 s."""

    def setUp(self):
        self.w = A.Layouts(self)

    def bump(self, version):
        init = self.w.installed / "__init__.py"
        text = init.read_text(encoding="utf-8")
        old = '__version__ = "%s"' % A.this_version()
        self.assertIn(old, text)
        init.write_text(text.replace(old, '__version__ = "%s"' % version), encoding="utf-8")

    def test_after_a_failed_deploy_the_next_commands_dont_wait_for_deploy_sh(self):
        A.write_exec(self.w.installed / "libexec" / "deploy.sh", FAILING_STANDIN)
        self.bump("9.9.9")
        ran = ["deploy git=1 from=%s" % self.w.installed]
        got = self.w.timed(self.w.site, "search")                 # the upgrade's first command tries
        self.assertGreaterEqual(got["elapsed"], A.SLEEP_S, got)
        self.assertEqual(self.w.lines(), ran)
        for cmd in ("search", "show", "history"):                 # and the next ones don't wait
            got = self.w.timed(self.w.site, cmd)
            self.assertEqual(got["here"], str(self.w.installed))
            self.assertLess(got["elapsed"], 1.0, (cmd, got))
        r = self.w.run([self.w.script, self.w.site, "jobmeta", "get", "no-such-key"])
        self.assertEqual((r.returncode, r.stdout), (1, ""), r.stderr)
        self.assertNotIn("deploy failed", r.stderr)
        self.assertEqual(self.w.lines(), ran)

    def test_an_older_installed_command_beside_a_newer_deployed_copy_doesnt_wait(self):
        init = self.w.state / A.DEPLOYED / "hayfind" / "__init__.py"
        init.write_text('"""hayfind."""\n__version__ = "99.0.0"\n', encoding="utf-8")
        for cmd in ("search", "collect", "status"):
            got = self.w.timed(self.w.site, cmd)
            self.assertLess(got["elapsed"], 1.0, (cmd, got))
        self.assertEqual(self.w.lines(), [])
        self.assertFalse((self.w.state / "state" / "autodeploy-tried").exists())

    def test_mcp_after_an_upgrade_doesnt_wait_for_deploy_sh(self):
        self.bump("9.9.9")
        got = self.w.timed(self.w.site, "mcp")
        self.assertEqual(got["here"], str(self.w.installed))
        self.assertLess(got["elapsed"], 1.0, got)
        self.assertEqual(self.w.lines(), [])
        got = self.w.timed(self.w.site, "search")                 # the control: the same measure sees a deploy
        self.assertGreaterEqual(got["elapsed"], A.SLEEP_S, got)
        self.assertEqual(self.w.lines(), ["deploy git=1 from=%s" % self.w.installed])


class WithTheRealDeploy(object):
    """Each copy's own deploy.sh, its runs counted by a wrapper (Layouts.count_deploys)."""

    def bump(self, pkg, version):
        init = pkg / "__init__.py"
        text = init.read_text(encoding="utf-8")
        old = '__version__ = "%s"' % A.this_version()
        self.assertIn(old, text)
        init.write_text(text.replace(old, '__version__ = "%s"' % version), encoding="utf-8")

    def test_a_deploy_that_fails_runs_once_and_the_next_commands_say_nothing(self):
        w = A.Layouts(self, real=True)
        w.count_deploys(w.installed)
        A.write_version(w.state / "code", "0.0.1")                # the state's code is a folder: deploy.sh refuses
        self.bump(w.installed, "9.9.9")
        r = w.run([w.script, w.site, "jobmeta", "get", "no-such-key"])
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("hayfind: deploy failed (1)", r.stderr)
        self.assertIn("is not a symlink", r.stderr)
        ran = ["deploy from=%s" % w.installed]
        self.assertEqual(w.lines(), ran)
        for _ in range(3):
            r = w.run([w.script, w.site, "jobmeta", "get", "no-such-key"])
            self.assertEqual((r.returncode, r.stdout), (1, ""), r.stderr)
            self.assertNotIn("deploy failed", r.stderr)
            got = w.timed(w.site, "search")
            self.assertLess(got["elapsed"], 1.0, got)
        self.assertEqual(w.lines(), ran)
        self.assertFalse((w.state / "code").is_symlink())
        self.assertEqual(w.code_folders(), [])

    def test_an_older_installed_command_leaves_a_newer_work_tree_deploy_in_place(self):
        w = A.Layouts(self, real=True)
        w.count_deploys(w.installed)
        self.bump(w.work, "9.9.9")
        r = w.deploy(w.work)                                       # a newer deploy, from a work tree
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        first = w.code_link()
        for cmd in ("search", "show", "collect"):
            got = w.timed(w.site, cmd)
            self.assertEqual(got["here"], str(w.installed))
            self.assertLess(got["elapsed"], 1.0, (cmd, got))
        self.assertEqual((w.lines(), w.code_link()), ([], first))
        self.assertIn('__version__ = "9.9.9"', (w.state / "code" / "hayfind" / "__init__.py").read_text(
            encoding="utf-8"))
        self.bump(w.installed, "10.0.0")                           # the control: a newer install deploys over it
        w.timed(w.site, "search")
        self.assertEqual(w.lines(), ["deploy from=%s" % w.installed])
        self.assertNotEqual(w.code_link(), first)
        self.assertIn('__version__ = "10.0.0"', (w.state / "code" / "hayfind" / "__init__.py").read_text(
            encoding="utf-8"))
