"""test_s_deploy_plugins.py: what deploy.sh copies out of a synced folder, on the system Python (3.9).

    scripts/run-tests.sh test_s_deploy_plugins

- a package outside the owner's layout deploys alone (no tests, legacy scripts or helpers), with DEPLOYED.json
  naming its source;
- every folder the profile's plugin_paths names, into code/plugins/<id>/ (bytecode, Finder files and hidden
  files left out), mapped in DEPLOYED.json's "plugins"; a change in one redeploys; a folder that can't be listed
  aborts the deploy and keeps the current code;
- DEPLOY_FILES, the deploy hook: a plug-in module's literal {path in code/: source file}, read with ast and never
  run; a path that isn't plain or lies in hayfind/ or plugins/, a missing source, two modules naming one path
  or a value that isn't a literal each abort the deploy;
- run from a deploy, deploy.sh deploys from the package that deploy was made from, while it is there, and plans
  from the profile's own plug-in folders even where the deploy's config maps them to its copies: repeated runs
  are up to date, and a change in a folder reaches the next copy;
- the git commit is recorded only when the caller asks (_HAYFIND_DEPLOY_GIT=1), never by a job's run.

Each case copies the package into a temp tree and runs its deploy.sh with a temp HOME and state folder.
stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from _harness import PKG, require_temp_home   # noqa: E402

require_temp_home("test_s_deploy_plugins")


class Tree(object):
    def __init__(self, case):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="hf-dp-", dir="/tmp"))
        case.addCleanup(shutil.rmtree, self.root, True)
        self.home = os.path.join(self.root, "h")
        self.state = os.path.join(self.root, "st")
        self.pkg = os.path.join(self.root, "src", "hayfind")
        for d in (self.home, self.state):
            os.mkdir(d, 0o700)
        shutil.copytree(str(PKG), self.pkg, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
        self.prof = os.path.join(self.root, "profile.json")
        self.profile([])

    def profile(self, plugin_paths):
        with open(self.prof, "w") as f:
            json.dump({"contract": "profile", "contract_version": 1, "plugin_paths": plugin_paths}, f)

    def env(self, **kw):
        e = {"HOME": self.home, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
             "HAYFIND_HOME": self.state, "HAYFIND_PROFILE": self.prof, "HAYFIND_FAKE_MODELS": "1",
             "_HAYFIND_SELFHEAL_TRIES": "1", "PYTHONDONTWRITEBYTECODE": "1"}
        e.update(kw)
        return e

    def deploy(self, script=None, **env):
        return subprocess.run(["/bin/bash", script or os.path.join(self.pkg, "libexec", "deploy.sh")],
                              env=self.env(**env), capture_output=True, text=True, timeout=300,
                              stdin=subprocess.DEVNULL)

    @property
    def code(self):
        return os.path.join(self.state, "code")

    def deployed(self):
        with open(os.path.join(self.code, "DEPLOYED.json")) as f:
            return json.load(f)

    def link(self):
        return os.readlink(self.code)

    def plugin(self, name, files):
        d = os.path.join(self.root, name)
        for rel, text in files.items():
            p = os.path.join(d, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w") as f:
                f.write(text)
        return d


def slot(folder):
    return "plugins/" + hashlib.sha256(folder.encode("utf-8")).hexdigest()[:12]


class TestPackageOnly(unittest.TestCase):
    def test_the_package_alone_and_its_source(self):
        t = Tree(self)
        r = t.deploy()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(sorted(os.listdir(t.code)), ["DEPLOYED.json", "SOURCES.sha256", "hayfind"])
        dep = t.deployed()
        self.assertEqual(dep["source"], t.pkg)
        self.assertEqual(dep["plugins"], {})
        self.assertIsNone(dep["git"])
        self.assertTrue(all(s.startswith("hayfind/") for s in dep["sources"]), dep["sources"])
        self.assertIn("hayfind/launchd/index.plist.in", dep["sources"])
        self.assertIn("deploy: up to date", t.deploy().stdout)

    def test_the_state_folder_is_never_made(self):
        t = Tree(self)
        os.rmdir(t.state)
        r = t.deploy()
        self.assertEqual(r.returncode, 1)
        self.assertIn("hayfind setup", r.stderr)
        self.assertFalse(os.path.exists(t.state))


class TestPlugins(unittest.TestCase):
    def test_plugin_folders_are_copied_and_mapped(self):
        t = Tree(self)
        d = t.plugin("plug", {"mod.py": "X = 1\n", "sub/data.txt": "data\n", ".hidden": "h\n",
                              "__pycache__/mod.cpython-39.pyc": "pyc", ".DS_Store": "x", "old.pyc": "pyc"})
        t.profile([d])
        r = t.deploy()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        dep = t.deployed()
        self.assertEqual(dep["plugins"], {d: slot(d)})
        copy = os.path.join(t.code, slot(d))
        got = sorted(os.path.relpath(os.path.join(dp, n), copy) for dp, _, fns in os.walk(copy) for n in fns)
        self.assertEqual(got, ["mod.py", "sub/data.txt"])
        first = t.link()
        self.assertIn("up to date", t.deploy().stdout)
        with open(os.path.join(d, "mod.py"), "w") as f:
            f.write("X = 2\n")
        r = t.deploy()
        self.assertIn("deployed code-", r.stdout)
        self.assertNotEqual(t.link(), first)
        with open(os.path.join(t.code, slot(d), "mod.py")) as f:
            self.assertEqual(f.read(), "X = 2\n")

    def test_a_folder_that_cant_be_listed_keeps_the_current_code(self):
        t = Tree(self)
        self.assertEqual(t.deploy().returncode, 0)
        first = t.link()
        t.profile([os.path.join(t.root, "missing")])
        with open(os.path.join(t.pkg, "probe.txt"), "w") as f:
            f.write("changed\n")
        r = t.deploy()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("can't be listed", r.stderr)
        self.assertEqual(t.link(), first)


class TestDeployHook(unittest.TestCase):
    def test_deploy_files_are_copied_and_never_run(self):
        t = Tree(self)
        helper = os.path.join(t.root, "outside", "helper.py")
        os.makedirs(os.path.dirname(helper))
        with open(helper, "w") as f:
            f.write("# a helper\n")
        d = t.plugin("plug", {"mod.py": "raise SystemExit('a plug-in module ran')\n"
                                        "DEPLOY_FILES = {'vendor/helper.py': %r, 'extra/one.txt': '~/one.txt'}\n" % helper,
                              "_private.py": "DEPLOY_FILES = {'never/read.txt': '/nonexistent/x'}\n",
                              "test_mod.py": "DEPLOY_FILES = {'never/read2.txt': '/nonexistent/x'}\n"})
        with open(os.path.join(t.home, "one.txt"), "w") as f:
            f.write("one\n")
        t.profile([d])
        r = t.deploy()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(t.code, "vendor", "helper.py")) as f:
            self.assertEqual(f.read(), "# a helper\n")
        self.assertTrue(os.path.isfile(os.path.join(t.code, "extra", "one.txt")))
        self.assertFalse(os.path.exists(os.path.join(t.code, "never")))
        self.assertIn("vendor/helper.py", t.deployed()["sources"])
        with open(helper, "w") as f:
            f.write("# changed\n")
        self.assertIn("deployed code-", t.deploy().stdout)                 # a hooked file's change redeploys

    def test_bad_entries_abort_the_deploy(self):
        for value in ("{'../x': %(s)r}", "{'/abs': %(s)r}", "{'hayfind/x.py': %(s)r}", "{'plugins/x': %(s)r}",
                      "{'DEPLOYED.json': %(s)r}", "{'a//b': %(s)r}", "{'./a': %(s)r}", "{'a': 'relative/src'}",
                      "{'a': '/nonexistent/src'}", "{'a': 1}", "['a']", "dict(a=%(s)r)", "{'a\\tb': %(s)r}"):
            with self.subTest(value=value):
                t = Tree(self)
                self.assertEqual(t.deploy().returncode, 0)
                first = t.link()
                src = os.path.join(t.root, "src.txt")
                with open(src, "w") as f:
                    f.write("s\n")
                d = t.plugin("plug", {"mod.py": "DEPLOY_FILES = %s\n" % (value % {"s": src})})
                t.profile([d])
                r = t.deploy()
                self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
                self.assertEqual(t.link(), first)

    def test_two_modules_naming_one_path_abort(self):
        t = Tree(self)
        src = os.path.join(t.root, "src.txt")
        with open(src, "w") as f:
            f.write("s\n")
        d = t.plugin("plug", {"a.py": "DEPLOY_FILES = {'vendor/x': %r}\n" % src,
                              "b.py": "DEPLOY_FILES = {'vendor/x': %r}\n" % src})
        t.profile([d])
        r = t.deploy()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("names too", r.stderr)
        self.assertFalse(os.path.exists(t.code))


class TestFromADeploy(unittest.TestCase):
    def test_a_deploy_redeploys_from_its_source(self):
        t = Tree(self)
        self.assertEqual(t.deploy().returncode, 0)
        deployed = os.path.join(t.code, "hayfind", "libexec", "deploy.sh")
        r = t.deploy(deployed)
        self.assertIn("up to date", r.stdout, r.stderr)
        with open(os.path.join(t.pkg, "probe.txt"), "w") as f:
            f.write("new\n")
        r = t.deploy(deployed)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("deployed code-", r.stdout)
        self.assertTrue(os.path.isfile(os.path.join(t.code, "hayfind", "probe.txt")))
        self.assertEqual(t.deployed()["source"], t.pkg)
        shutil.rmtree(os.path.join(t.root, "src"))                         # the source is gone: itself
        r = t.deploy(os.path.join(t.code, "hayfind", "libexec", "deploy.sh"))
        self.assertIn("up to date", r.stdout, r.stderr)

    def test_a_deploy_plans_from_the_profiles_folders_not_its_own_copies(self):
        # A deploy's config may answer plugin_paths with the deploy's own copies (so its jobs load those). The
        # deploy.sh in that deploy, which the index job runs whenever the package sits in a protected folder, must
        # still plan from the profile's folders: from the copies it would deploy on every run, alternating the
        # slots, one copy behind the folder, and restart the server each time.
        t = Tree(self)
        remap_plugin_paths(t.pkg)
        d = t.plugin("plug", {"mod.py": "X = 1\n"})
        t.profile([d])
        self.assertEqual(t.deploy().returncode, 0)
        first = t.link()
        self.assertEqual(self.deployed_plugin_paths(t), [os.path.join(t.state, first, slot(d))])   # the remap is on
        deployed = os.path.join(t.code, "hayfind", "libexec", "deploy.sh")
        for _ in range(2):
            r = t.deploy(deployed)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("up to date", r.stdout, r.stdout + r.stderr)
            self.assertEqual(t.link(), first)
            self.assertEqual(t.deployed()["plugins"], {d: slot(d)})
        with open(os.path.join(d, "mod.py"), "w") as f:
            f.write("X = 2\n")
        r = t.deploy(deployed)
        self.assertIn("deployed code-", r.stdout, r.stdout + r.stderr)
        self.assertEqual(t.deployed()["plugins"], {d: slot(d)})
        with open(os.path.join(t.code, slot(d), "mod.py")) as f:
            self.assertEqual(f.read(), "X = 2\n")
        r = t.deploy(os.path.join(t.code, "hayfind", "libexec", "deploy.sh"))
        self.assertIn("up to date", r.stdout, r.stdout + r.stderr)

    def deployed_plugin_paths(self, t):
        code = ("import json, sys\nsys.path.insert(0, sys.argv[1])\nfrom hayfind import config as P\n"
                "print(json.dumps(P.load().path_list('plugin_paths')))")
        r = subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", code, os.path.realpath(t.code)], env=t.env(),
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return json.loads(r.stdout)


# What a deploy's config does with plugin_paths once it maps them to the deploy's copies, put into a package copy
# whose config.py doesn't do it yet.
REMAP = '''

def _test_deployed_copies():
    root = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
    try:
        with open(os.path.join(root, "DEPLOYED.json"), encoding="utf-8") as f:
            found = json.load(f).get("plugins") or {}
    except (OSError, ValueError):
        found = {}
    return {k: os.path.join(root, v) for k, v in found.items() if os.path.isdir(os.path.join(root, v))}


_test_path_list = Profile.path_list


def _test_remapped(self, key, env=None):
    out = _test_path_list(self, key, env)
    if key == "plugin_paths":
        copies = _test_deployed_copies()
        out = [copies.get(os.path.abspath(x), x) for x in out]
    return out


Profile.path_list = _test_remapped
'''


def remap_plugin_paths(pkg):
    p = os.path.join(pkg, "config.py")
    with open(p, encoding="utf-8") as f:
        text = f.read()
    if "def deployed_plugins(" not in text:
        with open(p, "a", encoding="utf-8") as f:
            f.write(REMAP)


GIT = "/usr/bin/git"


def have_git():
    """git without a dialog: the developer tools are installed."""
    try:
        return subprocess.run(["/usr/bin/xcode-select", "-p"], capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


class TestGitProvenance(unittest.TestCase):
    """deploy.sh reads the package's commit only when its caller asks (setup and `hayfind deploy`, from a
    terminal). A job never asks, and nothing in its environment could tell it apart once lockf has run."""

    def setUp(self):
        if not have_git():
            self.skipTest("no developer tools: /usr/bin/git would ask to install them")
        self.t = Tree(self)
        genv = {"HOME": self.t.home, "PATH": "/usr/bin:/bin", "GIT_CONFIG_NOSYSTEM": "1",
                "GIT_CONFIG_GLOBAL": "/dev/null"}
        for args in (["init", "-q"], ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q",
                                      "--allow-empty", "-m", "a commit"]):
            r = subprocess.run([GIT, "-C", self.t.root] + args, env=genv, capture_output=True, text=True, timeout=60)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        r = subprocess.run([GIT, "-C", self.t.root, "rev-parse", "--short", "HEAD"], env=genv, capture_output=True,
                           text=True, timeout=60)
        self.head = r.stdout.strip()
        self.assertTrue(self.head)
        # A state folder of its own, outside the work tree.
        self.state = os.path.realpath(tempfile.mkdtemp(prefix="hf-dg-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.state, True)

    def deploy(self, **env):
        e = self.t.env(HAYFIND_HOME=self.state, **env)
        del e["HAYFIND_FAKE_MODELS"]                    # the fake hooks never read git: run as a real deploy does
        r = subprocess.run(["/bin/bash", os.path.join(self.t.pkg, "libexec", "deploy.sh")], env=e,
                           capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("deploy: deployed code-", r.stdout)
        with open(os.path.join(self.state, "code", "DEPLOYED.json")) as f:
            return json.load(f)["git"]

    def change(self, n):
        with open(os.path.join(self.t.pkg, "probe.txt"), "w") as f:
            f.write("%d\n" % n)

    def test_only_a_caller_that_asks_gets_the_commit(self):
        self.assertIsNone(self.deploy())
        self.change(1)
        self.assertIsNone(self.deploy(XPC_SERVICE_NAME="io.github.razorii.hayfind.index"))
        self.change(2)
        self.assertIsNone(self.deploy(XPC_SERVICE_NAME="0"))                 # what lockf hands its child
        self.change(3)
        self.assertEqual(self.deploy(_HAYFIND_DEPLOY_GIT="1"), self.head)


if __name__ == "__main__":
    unittest.main()
