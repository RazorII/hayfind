"""_autodeploy_checks.py: the command line redeploys before a command from a work tree, from an installed wheel
only after an upgrade, and never from the deployed copy. test_s_autodeploy_work_tree (/usr/bin/python3) and
test_v_autodeploy_work_tree (the venv's Python, the one a uv tool runs on) both run these.

- running_from_deploy() is false only for src/hayfind in a git work tree of hayfind (a .git folder, or the file a
  linked worktree leaves, and a pyproject.toml whose [project] table names the project hayfind beside src/, the
  tree's own pyproject.toml among them, either quote and a comment after the name too); an installed wheel (the
  uv tool's site-packages, a venv's, a venv's inside a checkout), the deployed copy in the state folder, an
  unpacked source archive (no .git), another project's src/ (one that depends on hayfind, or names hayfind only
  in another table, included), a checkout without a pyproject.toml and one whose pyproject.toml isn't UTF-8 each
  have no work tree to redeploy from, and an installed copy is judged without reading a file;
- so maybe_autodeploy runs deploy.sh from a work tree as before (once per command, the package's own deploy.sh,
  asked to record the commit); from an installed wheel only when the deployed copy's __init__.py holds an older
  __version__ (a plain upgrade) or tells none, whatever the command but mcp (search, show, mark, history and
  collect among them), once for this version within the hour, and not at all while it holds this one; from the
  deployed copy never, whatever version it holds; the excluded commands and HAYFIND_NO_AUTODEPLOY=1 deploy
  nothing in either place, without reading a file, and a state folder with no deployed code deploys nothing
  (_autodeploy_upgrade_checks.py holds the order of versions, the hour between tries and mcp);
- end to end, with copies of the package in three layouts (the uv tool's site-packages run through a console
  script like uv's, a work tree, and the deployed copy run as the jobs run it) whose deploy.sh is a stand-in that
  records its run and sleeps 2 s: at the same version only the work tree's runs, and maybe_autodeploy returns in
  well under a second from the installed copy while the work tree's takes the stand-in's 2 s (the timing check);
  after the installed copy's version changed, its first command waits for the stand-in, run from the installed
  copy;
- with each copy's own deploy.sh: once the installed copy's package changed in place at the same version, its
  command deploys nothing and the state's code link stays where setup's deploy put it, while the same change in a
  work tree is deployed; once its version changed (an upgrade), its first command deploys it, from the installed
  copy, and the next one finds nothing to do, in well under a second, without running deploy.sh again even with
  the record of the try gone.

The in-process cases replace cli.HERE and subprocess.run; the others run children on this interpreter with a temp
HOME and state folder and no profile. stdlib only; runs on /usr/bin/python3 3.9 and on the venv's Python.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

from _harness import PKG, require_temp_home   # noqa: E402

require_temp_home("_autodeploy_checks")

from hayfind import cli                 # noqa: E402
from hayfind import common as C         # noqa: E402

# The commands that never deploy first, and some that do from a work tree (what a stranger runs at the prompt,
# what an app starts, what a job runs).
EXCLUDED = ("deploy", "selftest", "calibrate-reword", "migrate", "setup", "doctor", "mcp")
EVERYDAY = ("search", "show", "mark", "history", "status", "collect", "pages", "report", "gc", "jobmeta")
PYPROJECT = '[project]\nname = "hayfind"\ndynamic = ["version"]\n'
OTHER_PYPROJECT = '[project]\nname = "another-tool"\n'
# pyproject.toml texts that name the project hayfind, as TOML allows writing it
NAMED_HAYFIND = ('[project]\nname = "hayfind"  # the distribution\n',
                 "[project]\nname = 'hayfind'\n",
                 '[project]\nname="hayfind"\n',
                 '[build-system]\nrequires = [\n  "a-backend==1.0",\n]\n\n[project]  # the metadata\n'
                 'name = "hayfind"\n',
                 '# name = "other"\n[project]\ndescription = "x"\nname = "hayfind"\n')
# and ones that don't: a project that depends on hayfind or shares the start of its name, hayfind named only in
# another table, or only in a comment
NOT_HAYFIND = ('[project]\nname = "hayfind-addon"\ndependencies = ["hayfind"]\n',
               '[project]\nname = "hayfind2"\n',
               '[project]\nname = "another-tool"\n\n[tool.example]\nname = "hayfind"\n',
               '[tool.example]\nname = "hayfind"\n',
               '[project]\n# name = "hayfind"\nname = "another-tool"\n',
               '[project.urls]\nname = "hayfind"\n',
               'name = "hayfind"\n')
SLEEP_S = 2
# A stand-in for deploy.sh in a copy of the package: it records that it ran, whether it was asked to record the
# commit and which package it sits in, then takes SLEEP_S seconds, and changes nothing.
DEPLOY_STANDIN = ('#!/bin/bash\n'
                  'printf "deploy git=%s from=%s\\n" "${_HAYFIND_DEPLOY_GIT:-}" '
                  '"$(cd "$(/usr/bin/dirname "$0")/.." && pwd -P)" >> "$CALLS_DIR/deploy.txt"\n'
                  '/bin/sleep ' + str(SLEEP_S) + '\n')
# A deploy.sh that records its run (and the package it sits in) and then runs the package's own, kept beside it
# as deploy-real.sh, so a test can count the real deploy's runs (Layouts.count_deploys).
COUNTING_DEPLOY = ('#!/bin/bash\n'
                   'printf "deploy from=%s\\n" "$(cd "$(/usr/bin/dirname "$0")/.." && pwd -P)" '
                   '>> "$CALLS_DIR/deploy.txt"\n'
                   'exec /bin/bash "$(/usr/bin/dirname "$0")/deploy-real.sh" "$@"\n')
# A console script like the one uv writes into a tool's bin/: the package from the tool's site-packages.
CONSOLE_SCRIPT = ('import sys\n'
                  'sys.path.insert(0, sys.argv.pop(1))\n'
                  'from hayfind.cli import main\n'
                  'if __name__ == "__main__":\n'
                  '    sys.exit(main())\n')
# maybe_autodeploy timed on its own, in a child importing the package from the folder it is given.
TIMED = ('import json, sys, time\n'
         'sys.path.insert(0, sys.argv[1])\n'
         'from hayfind import cli\n'
         't = time.monotonic()\n'
         'cli.maybe_autodeploy(sys.argv[2])\n'
         'print(json.dumps({"elapsed": time.monotonic() - t, "here": str(cli.HERE)}))\n')
DEPLOYED = "code-20260101-000000-1"


def temp_root(case, prefix):
    root = Path(os.path.realpath(tempfile.mkdtemp(prefix=prefix, dir="/tmp")))
    case.addCleanup(shutil.rmtree, str(root), True)
    return root


def make_tree(root, git="file", pyproject=PYPROJECT):
    """A checkout's layout under root: src/ with the checkout's .git ("dir", "file" or None) and pyproject.toml
    (text, bytes or None) beside it. Returns where its package sits, src/hayfind (not made)."""
    (root / "src").mkdir(parents=True)
    if git == "dir":
        (root / ".git").mkdir()
    elif git == "file":                     # a linked worktree's, or a separate git folder's
        (root / ".git").write_text("gitdir: %s\n" % (root.parent / "git-data"), encoding="utf-8")
    if isinstance(pyproject, bytes):
        (root / "pyproject.toml").write_bytes(pyproject)
    elif pyproject is not None:
        (root / "pyproject.toml").write_text(pyproject, encoding="utf-8")
    return root / "src" / "hayfind"


def deployed_here():
    """Where the deployed copy's package sits in this test's state folder."""
    return Path(os.path.realpath(str(C.HOME))) / DEPLOYED / "hayfind"


def write_exec(path, text):
    with open(str(path), "w") as f:
        f.write(text)
    os.chmod(str(path), 0o755)


class Calls(object):
    """subprocess.run's stand-in: records each argv and env and runs nothing."""

    def __init__(self):
        self.seen = []

    def __call__(self, argv, *a, **kw):
        self.seen.append(([str(x) for x in argv], dict(kw.get("env") or {})))
        return subprocess.CompletedProcess(argv, 0, "", "")

    def argvs(self):
        return [s[0] for s in self.seen]

    def deploys(self):
        return [s for s in self.seen if s[0][-1].endswith("deploy.sh")]


class WhereItRuns(object):
    def setUp(self):
        self.root = temp_root(self, "hf-aw-")

    def judged(self, here):
        with mock.patch.object(cli, "HERE", Path(here)):
            return cli.running_from_deploy()

    def test_a_git_work_tree_of_hayfind_is_the_one_place_to_redeploy_from(self):
        self.assertFalse(self.judged(make_tree(self.root / "clone", git="dir")))
        self.assertFalse(self.judged(make_tree(self.root / "linked", git="file")))

    def test_the_trees_own_pyproject_names_a_work_tree(self):
        own = PKG.parent.parent / "pyproject.toml"
        self.assertTrue(own.is_file(), own)
        self.assertFalse(self.judged(make_tree(self.root / "own", git="dir", pyproject=own.read_bytes())))

    def test_the_project_name_is_read_from_the_project_table(self):
        for i, text in enumerate(NAMED_HAYFIND):
            self.assertFalse(self.judged(make_tree(self.root / ("named-%d" % i), pyproject=text)), text)
        for i, text in enumerate(NOT_HAYFIND):
            self.assertTrue(self.judged(make_tree(self.root / ("other-%d" % i), pyproject=text)), text)

    def test_an_installed_wheel_is_not(self):
        for rel in ("tools/hayfind/lib/python3.14/site-packages/hayfind",       # the uv tool's
                    "env/lib/python3.9/site-packages/hayfind"):                 # a venv's
            self.assertTrue(self.judged(self.root / rel), rel)
        make_tree(self.root / "checkout")             # a venv inside a checkout of hayfind: still not src/
        self.assertTrue(self.judged(self.root / "checkout" / ".venv" / "lib" / "python3.14" / "site-packages"
                                    / "hayfind"))

    def test_the_deployed_copy_is_not(self):
        self.assertTrue(self.judged(deployed_here()))

    def test_a_copy_that_isnt_a_git_work_tree_of_hayfind_is_not(self):
        cases = (("archive", None, PYPROJECT),              # an unpacked source archive: no .git
                 ("other", "dir", OTHER_PYPROJECT),         # another project's src/
                 ("bare", "file", None),                    # no pyproject.toml
                 ("latin", "dir", b'[project]\nname = "hayfind"\n# caf\xe9\n'))     # not UTF-8
        for name, git, pyproject in cases:
            self.assertTrue(self.judged(make_tree(self.root / name, git=git, pyproject=pyproject)), name)

    def test_an_installed_copy_is_judged_without_reading_a_file(self):
        here = self.root / "tools" / "hayfind" / "lib" / "python3.14" / "site-packages" / "hayfind"

        def refuse(*a, **kw):
            raise AssertionError("a file was read to judge an installed copy")
        with mock.patch("builtins.open", refuse), mock.patch.object(Path, "exists", refuse), \
                mock.patch.object(Path, "is_file", refuse), mock.patch.object(Path, "read_text", refuse):
            self.assertTrue(self.judged(here))


def write_version(code, version, quote='"'):
    """A deployed copy's __init__.py in code/hayfind/ holding `version`, as the package's own is written."""
    (code / "hayfind").mkdir(parents=True, exist_ok=True)
    (code / "hayfind" / "__init__.py").write_text('"""hayfind."""\n__version__ = %s%s%s\n' % (quote, version, quote),
                                                  encoding="utf-8")


def this_version():
    import hayfind
    return hayfind.__version__


INSTALLED = "tools/hayfind/lib/python3.14/site-packages/hayfind"     # under a temp root: the uv tool's


def autodeploy_calls(code, here, cmds, **env):
    """maybe_autodeploy(cmd) for each command, run as if from `here` with `code` as the state's code link, the
    state/ folder beside it and HAYFIND_NO_AUTODEPLOY unset unless env sets it; subprocess.run is a Calls, which
    is returned."""
    fake = Calls()
    e = dict((k, v) for k, v in os.environ.items() if k != "HAYFIND_NO_AUTODEPLOY")
    e.update(env)
    with mock.patch.dict(os.environ, e, clear=True), mock.patch.object(C.P, "code", code), \
            mock.patch.object(C.P, "state", Path(code).parent / "state"), \
            mock.patch.object(cli, "HERE", Path(here)), mock.patch.object(cli.subprocess, "run", fake):
        for cmd in cmds:
            cli.maybe_autodeploy(cmd)
    return fake


class TheAutomaticDeploy(object):
    def setUp(self):
        self.root = temp_root(self, "hf-ad-")
        write_version(self.root / "code", this_version())   # a deployed copy of this version: a deploy needs one

    def run_cmds(self, here, cmds, **env):
        return autodeploy_calls(self.root / "code", here, cmds, **env)

    def test_a_work_tree_redeploys_as_before(self):
        here = make_tree(self.root / "wt")
        fake = self.run_cmds(here, ["search"])
        self.assertEqual(len(fake.seen), 1, fake.argvs())
        argv, env = fake.seen[0]
        self.assertEqual(argv, ["/bin/bash", str(cli.LIBEXEC / "deploy.sh")])
        self.assertEqual(env.get("_HAYFIND_DEPLOY_GIT"), "1")
        fake = self.run_cmds(here, EVERYDAY)
        self.assertEqual((len(fake.deploys()), len(fake.seen)), (len(EVERYDAY), len(EVERYDAY)))

    def test_an_installed_wheel_deploys_nothing_at_the_deployed_version(self):
        for rel in (INSTALLED, "env/lib/python3.9/site-packages/hayfind"):
            self.assertEqual(self.run_cmds(self.root / rel, EVERYDAY + EXCLUDED).argvs(), [], rel)
        write_version(self.root / "code", this_version(), quote="'")
        self.assertEqual(self.run_cmds(self.root / INSTALLED, EVERYDAY).argvs(), [])

    def test_the_deployed_copy_never_deploys(self):
        self.assertEqual(self.run_cmds(deployed_here(), EVERYDAY).argvs(), [])
        write_version(self.root / "code", "0.0.1")            # whatever version the code link's copy holds
        self.assertEqual(self.run_cmds(deployed_here(), EVERYDAY).argvs(), [])

    def test_a_copy_that_isnt_a_work_tree_deploys_nothing_at_the_deployed_version(self):
        self.assertEqual(self.run_cmds(make_tree(self.root / "archive", git=None), EVERYDAY).argvs(), [])

    def test_in_a_work_tree_the_exclusions_still_hold(self):
        here = make_tree(self.root / "wt")
        self.assertEqual(self.run_cmds(here, EXCLUDED).argvs(), [])
        self.assertEqual(self.run_cmds(here, EVERYDAY, HAYFIND_NO_AUTODEPLOY="1").argvs(), [])
        shutil.rmtree(str(self.root / "code"))
        self.assertEqual(self.run_cmds(here, EVERYDAY).argvs(), [])
        (self.root / "code").mkdir()
        self.assertEqual(len(self.run_cmds(here, ["gc"]).deploys()), 1)       # the control: it deploys


class AfterAnUpgrade(object):
    """An installed wheel whose deployed copy holds an older version (a plain upgrade) runs deploy.sh first."""

    def setUp(self):
        self.root = temp_root(self, "hf-au-")
        self.code = self.root / "code"
        self.installed = self.root / INSTALLED

    def run_cmds(self, here, cmds, **env):
        return autodeploy_calls(self.code, here, cmds, **env)

    def test_an_older_deployed_version_is_redeployed_from_the_installed_copy(self):
        write_version(self.code, "0.0.1")
        fake = self.run_cmds(self.installed, ["search"])
        self.assertEqual(len(fake.seen), 1, fake.argvs())
        argv, env = fake.seen[0]
        self.assertEqual(argv, ["/bin/bash", str(cli.LIBEXEC / "deploy.sh")])
        self.assertEqual(env.get("_HAYFIND_DEPLOY_GIT"), "1")
        stamp = self.root / "state" / "autodeploy-tried"
        self.assertEqual(stamp.read_text(encoding="utf-8"), this_version() + "\n")
        fake = self.run_cmds(self.installed, EVERYDAY)        # tried once: not again within the hour
        self.assertEqual(fake.argvs(), [])
        stamp.unlink()
        write_version(self.code, this_version() + ".1")       # a newer one deployed: left alone
        self.assertEqual(self.run_cmds(self.installed, EVERYDAY).argvs(), [])
        self.assertFalse(stamp.exists())

    def test_a_deployed_copy_that_tells_no_version_is_redeployed(self):
        (self.code / "hayfind").mkdir(parents=True)          # no __init__.py
        self.assertEqual(len(self.run_cmds(self.installed, ["search"]).deploys()), 1)
        init = self.code / "hayfind" / "__init__.py"
        for data in (b'"""hayfind."""\n', b'__version__ = "caf\xe9"\n', b'version = "%s"\n' % this_version().encode()):
            init.write_bytes(data)
            (self.root / "state" / "autodeploy-tried").unlink()   # each a first try
            self.assertEqual(len(self.run_cmds(self.installed, ["search"]).deploys()), 1, data)
        shutil.rmtree(str(self.code))                         # no deployed copy at all: nothing to redeploy
        self.assertEqual(self.run_cmds(self.installed, EVERYDAY).argvs(), [])

    def test_the_switch_and_the_exclusions_stop_it_without_a_read(self):
        write_version(self.code, "0.0.1")

        def refuse(*a, **kw):
            raise AssertionError("a file was read: %r" % (a[:1],))
        with mock.patch("builtins.open", refuse), mock.patch.object(Path, "exists", refuse):
            self.assertEqual(self.run_cmds(self.installed, EVERYDAY, HAYFIND_NO_AUTODEPLOY="1").argvs(), [])
            self.assertEqual(self.run_cmds(self.installed, EXCLUDED).argvs(), [])
        self.assertEqual(len(self.run_cmds(self.installed, ["gc"]).deploys()), 1)   # the control: it deploys

    def test_the_stand_in_deploy_runs_once_the_installed_version_changed(self):
        w = Layouts(self)
        init = w.installed / "__init__.py"
        text = init.read_text(encoding="utf-8")
        old = '__version__ = "%s"' % this_version()
        self.assertIn(old, text)
        init.write_text(text.replace(old, '__version__ = "9.9.9"'), encoding="utf-8")
        got = w.timed(w.site, "search")
        self.assertEqual(got["here"], str(w.installed))
        self.assertGreaterEqual(got["elapsed"], SLEEP_S, got)
        self.assertEqual(w.lines(), ["deploy git=1 from=%s" % w.installed])

    def test_a_version_bump_of_the_installed_copy_is_deployed_once(self):
        w = Layouts(self, real=True)
        w.count_deploys(w.installed)
        r = w.deploy(w.installed)                      # setup's deploy, from the installed wheel
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        first = w.code_link()
        ran = ["deploy from=%s" % w.installed]
        self.assertEqual(w.lines(), ran)
        init = w.installed / "__init__.py"
        text = init.read_text(encoding="utf-8")
        old = '__version__ = "%s"' % this_version()
        self.assertIn(old, text)
        init.write_text(text.replace(old, '__version__ = "9.9.9"'), encoding="utf-8")
        got = w.timed(w.site, "search")                # the first command after the upgrade deploys it
        self.assertEqual(got["here"], str(w.installed))
        second = w.code_link()
        self.assertNotEqual(second, first)
        with open(str(w.state / "code" / "DEPLOYED.json"), encoding="utf-8") as f:
            dep = json.load(f)
        self.assertEqual(dep["source"], str(w.installed))
        self.assertIn('__version__ = "9.9.9"', (w.state / "code" / "hayfind" / "__init__.py").read_text(
            encoding="utf-8"))
        self.assertEqual(w.lines(), ran * 2)
        (w.state / "state" / "autodeploy-tried").unlink()     # the version alone must stop the next one
        got = w.timed(w.site, "search")                # the next one has nothing to do, at once
        self.assertEqual(w.code_link(), second)
        self.assertLess(got["elapsed"], 1.0, got)
        self.assertEqual(w.lines(), ran * 2)           # deploy.sh didn't run again


class Layouts(object):
    """Copies of the package under one temp root: installed in a uv tool's site-packages (with a console script),
    in a work tree, and (unless real) deployed in the state folder (code -> code-<stamp>); a temp HOME, no profile.
    Each copy's deploy.sh is the stand-in, or with real=True its own."""

    def __init__(self, case, real=False):
        self.root = temp_root(case, "hf-al-")
        self.home = self.root / "h"
        self.state = self.root / "st"
        self.calls_dir = self.root / "calls"
        for d in (self.home, self.state, self.calls_dir):
            d.mkdir(mode=0o700)
        tool = self.root / "tools" / "hayfind"
        self.site = tool / "lib" / ("python%d.%d" % sys.version_info[:2]) / "site-packages"
        self.installed = self.copy(self.site / "hayfind", real)
        (tool / "bin").mkdir()
        self.script = tool / "bin" / "hayfind"
        write_exec(self.script, CONSOLE_SCRIPT)
        self.work = self.copy(make_tree(self.root / "wt"), real)
        if not real:
            self.copy(self.state / DEPLOYED / "hayfind", real)
            os.symlink(DEPLOYED, str(self.state / "code"))

    def copy(self, dest, real):
        shutil.copytree(str(PKG), str(dest), ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
        if not real:
            write_exec(dest / "libexec" / "deploy.sh", DEPLOY_STANDIN)
        return dest

    def env(self):
        return {"HOME": str(self.home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
                "HAYFIND_HOME": str(self.state), "HAYFIND_FAKE_MODELS": "1", "HAYFIND_DRY_MAIL": "1",
                "HAYFIND_NO_LAUNCHD": "1", "HAYFIND_FAKE_MEMSIZE_GB": "16", "PYTHONDONTWRITEBYTECODE": "1",
                "_HAYFIND_SELFHEAL_TRIES": "1", "CALLS_DIR": str(self.calls_dir)}

    def run(self, argv):
        return subprocess.run([sys.executable, "-I", "-B"] + [str(a) for a in argv], env=self.env(),
                              capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL,
                              cwd=str(self.root))

    def timed(self, root, cmd):
        r = self.run(["-c", TIMED, root, cmd])
        if r.returncode != 0:
            raise AssertionError(r.stdout + r.stderr)
        return json.loads(r.stdout.strip().splitlines()[-1])

    def count_deploys(self, pkg):
        """Put COUNTING_DEPLOY in front of the package's own deploy.sh (with real=True), so lines() counts its runs."""
        libexec = pkg / "libexec"
        os.rename(str(libexec / "deploy.sh"), str(libexec / "deploy-real.sh"))
        write_exec(libexec / "deploy.sh", COUNTING_DEPLOY)

    def deploy(self, pkg):
        return subprocess.run(["/bin/bash", str(pkg / "libexec" / "deploy.sh")], env=self.env(),
                              capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)

    def lines(self):
        p = self.calls_dir / "deploy.txt"
        return p.read_text(encoding="utf-8").splitlines() if p.exists() else []

    def code_link(self):
        return os.readlink(str(self.state / "code"))

    def code_folders(self):
        return sorted(n for n in os.listdir(str(self.state)) if n.startswith("code-"))


class EachLayout(object):
    """Children on copies of the package whose deploy.sh is the stand-in."""

    def setUp(self):
        self.w = Layouts(self)

    def test_only_the_work_tree_runs_deploy_sh(self):
        runs = (("installed", [self.w.script, self.w.site]),
                ("deployed", [self.w.state / "code" / "hayfind" / "libexec" / "hayfind"]),
                ("work tree", [self.w.work / "libexec" / "hayfind"]))
        for name, argv in runs:
            r = self.w.run(argv + ["jobmeta", "get", "no-such-key"])
            self.assertEqual(r.returncode, 1, "%s: %s" % (name, r.stdout + r.stderr))
            self.assertEqual(r.stdout, "", name)
        self.assertEqual(self.w.lines(), ["deploy git=1 from=%s" % self.w.work])

    def test_at_the_deployed_version_the_installed_command_doesnt_wait_for_deploy_sh(self):
        got = self.w.timed(self.w.site, "search")
        self.assertEqual(got["here"], str(self.w.installed))
        self.assertLess(got["elapsed"], 1.0, got)
        self.assertEqual(self.w.lines(), [])
        got = self.w.timed(self.w.state / DEPLOYED, "search")
        self.assertEqual(got["here"], str(self.w.state / DEPLOYED / "hayfind"))
        self.assertLess(got["elapsed"], 1.0, got)
        self.assertEqual(self.w.lines(), [])
        got = self.w.timed(self.w.work.parent, "search")      # the control: the same measure sees a deploy
        self.assertEqual(got["here"], str(self.w.work))
        self.assertGreaterEqual(got["elapsed"], SLEEP_S, got)
        self.assertEqual(self.w.lines(), ["deploy git=1 from=%s" % self.w.work])


class WithTheRealDeploy(object):
    """Each copy's own deploy.sh, into a state folder setup's deploy from the installed copy made."""

    def test_a_change_at_the_same_version_installed_deploys_nothing_while_a_work_tree_edit_is_deployed(self):
        w = Layouts(self, real=True)
        r = w.deploy(w.installed)                      # setup's deploy, from the installed wheel
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        first = w.code_link()
        self.assertEqual(w.code_folders(), [first])
        for pkg in (w.installed, w.work):              # the same change in both, the version kept: in place, an edit
            (pkg / "edit-marker.txt").write_text("changed\n", encoding="utf-8")
        got = w.timed(w.site, "search")
        self.assertEqual(got["here"], str(w.installed))
        self.assertLess(got["elapsed"], 1.0, got)
        self.assertEqual((w.code_link(), w.code_folders()), (first, [first]))
        got = w.timed(w.work.parent, "search")         # the control: from the work tree the change is deployed
        self.assertEqual(got["here"], str(w.work))
        self.assertNotEqual(w.code_link(), first)
        self.assertEqual(len(w.code_folders()), 2)
        with open(str(w.state / "code" / "DEPLOYED.json"), encoding="utf-8") as f:
            dep = json.load(f)
        self.assertEqual(dep["source"], str(w.work))
        self.assertIn("hayfind/edit-marker.txt", dep["sources"])
