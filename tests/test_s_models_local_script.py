"""scripts/models-local.sh, the real-model gate, run under its test hooks: nothing real is installed or loaded.

The gate installs a release's wheel into a sealed throwaway home and runs tests/models against it, once as it is
and once with the network denied. Here it runs under HAYFIND_FAKE_MODELS=1, where it reaches uname, sysctl, uv
and sandbox-exec only through stand-ins (_HAYFIND_UNAME, _HAYFIND_SYSCTL, _HAYFIND_UV, _HAYFIND_SANDBOX_EXEC)
and takes a stand-in account home (_HAYFIND_ACCOUNT_HOME): its own install of hayfind, uv's managed Python,
uv's cache and a Hugging Face cache, all made here, a few bytes each. PYTHON is a stand-in too: it plays pytest
(the count, each pass's exit and its junit report, from files the test writes) and hands anything else to the
Python running this file, so the gate's helper runs on it. The installed `hayfind` is a stand-in the uv
stand-in puts in the test home. Every stand-in records its call and its environment.

Checked: the refusals (off Apple silicon, Rosetta, no --wheel or --tier, a wheel that isn't a release's, a test
home at the account's home, in hayfind's state folder (named or through a link), whose parent isn't there or
that isn't empty, --gpu-lock-dir without --share-gpu-lock or naming a folder that isn't another hayfind's lock
folder, a link leaving the home, a model missing from the cache, a real tool under the hooks: uv at every place
setup.py's UV_PLACES names and on PATH); every variable the gate seals points inside the test home;
what goes into the home and what stays out; a change to the account's own install fails the run; the verdicts
(a skip, fewer run than collected, none collected, a test without the marker, a failure, the network-denied pass
alone failing: exit 1; all passed: 0); the network-denied pass runs, under the sandbox with the network rules;
a process left running from the test home fails the run and is stopped, and a process listing that fails or
doesn't show the run's own processes fails it too; the home is removed unless --keep; the script's git mode;
the script refuses every uv the package's own hooks refuse; tests/models stays out of both suites.

    scripts/run-tests.sh test_s_models_local_script
"""
from __future__ import annotations

import ast
import atexit
import json
import os
import pwd
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from _harness import PKG  # (the import refuses a real HOME)

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "models-local.sh"
MODELS_DIR = ROOT / "tests" / "models"
VERSION = "1.2.3"
PY_VERSION = "3.14.8"
REV_SMALL = "a" * 40
REV_MEDIUM = "b" * 40
SEALED = ("HOME", "HAYFIND_HOME", "HAYFIND_PROFILE", "UV_TOOL_DIR", "UV_TOOL_BIN_DIR", "UV_PYTHON_INSTALL_DIR",
          "UV_CACHE_DIR", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "HF_HOME", "HF_HUB_CACHE")
COLLECTED = "test_models_real.py::test_one\ntest_models_real.py::test_two\n\n%s\n"
JUNIT = ('<?xml version="1.0" encoding="utf-8"?><testsuites><testsuite name="pytest" tests="%d" skipped="%d" '
         'failures="%d" errors="%d"/></testsuites>\n')

COUNTER = 'n=$(( $(cat "$B/cfg/%s-calls" 2>/dev/null || echo 0) + 1 )); echo "$n" > "$B/cfg/%s-calls"\n'

PYTHON_STANDIN = r"""#!/bin/bash
# PYTHON for the gate: pytest is played here (the count, each run's exit and junit report); anything else is
# the real Python.
B="$(cat @STUBS@/current)"
if [ "$1" = -B ] && [ "$2" = -m ] && [ "$3" = pytest ]; then
  @COUNTER@
  echo "pytest $n $*" >> "$B/calls.log"
  /usr/bin/env > "$B/env-pytest-$n.txt"
  if [ -f "$B/cfg/touch-$n" ]; then
    /bin/bash "$B/cfg/touch-$n"
  fi
  if [[ " $* " == *" --collect-only "* ]]; then
    cat "$B/cfg/collect.txt"
    exit "$(cat "$B/cfg/collect-rc")"
  fi
  prev=""
  for a in "$@"; do
    if [ "$prev" = --junitxml ]; then
      if [ -f "$B/cfg/junit-$n.xml" ]; then cp "$B/cfg/junit-$n.xml" "$a"; else cp "$B/cfg/junit.xml" "$a"; fi
    fi
    prev="$a"
  done
  if [ -f "$B/cfg/pytest-rc-$n" ]; then exit "$(cat "$B/cfg/pytest-rc-$n")"; fi
  exit "$(cat "$B/cfg/pytest-rc")"
fi
exec "@REAL_PYTHON@" "$@"
"""

SANDBOX_STANDIN = r"""#!/bin/bash
# sandbox-exec for the gate: records the rules, then runs the command (nothing is denied here).
B="$(cat @STUBS@/current)"
[ "$1" = -p ] || { echo "sandbox stand-in: no -p" >&2; exit 64; }
@COUNTER@
printf '%s' "$2" > "$B/sandbox-rules-$n.sb"
shift 2
echo "sandbox $n $*" >> "$B/calls.log"
exec "$@"
"""

UV_STANDIN = r"""#!/bin/bash
# uv for the gate: `tool install` puts the hayfind stand-in into the test home, as uv would, with the per-minor
# link uv makes beside the managed Python. The command is a hard link to the shared stand-in, never a copy.
B="$(cat @STUBS@/current)"
echo "uv $*" >> "$B/calls.log"
/usr/bin/env > "$B/env-uv.txt"
if [ -f "$B/cfg/uv-rc" ]; then exit "$(cat "$B/cfg/uv-rc")"; fi
if [ "$1" = tool ] && [ "$2" = install ]; then
  /bin/mkdir -p "$UV_TOOL_DIR/hayfind/bin" "$UV_TOOL_BIN_DIR"
  /bin/ln "@STUBS@/hayfind-template" "$UV_TOOL_DIR/hayfind/bin/hayfind"
  /bin/ln -s "$UV_TOOL_DIR/hayfind/bin/hayfind" "$UV_TOOL_BIN_DIR/hayfind"
  /bin/ln -s "$UV_PYTHON_INSTALL_DIR/cpython-@PY@-macos-aarch64-none" "$UV_PYTHON_INSTALL_DIR/cpython-3.14-macos-aarch64-none"
  if [ -f "$B/cfg/uv-link-out" ]; then /bin/ln -s "$(cat "$B/cfg/uv-link-out")" "$UV_TOOL_DIR/hayfind/out"; fi
  exit 0
fi
exit 64
"""

HAYFIND_STANDIN = r"""#!/bin/bash
# The installed hayfind, played: records each call and its environment.
B="$(cat @STUBS@/current)"
@COUNTER@
echo "hayfind $*" >> "$B/calls.log"
/usr/bin/env > "$B/env-hayfind-$n.txt"
if [ "$1" = setup ] && [ -f "$B/cfg/setup-rc" ]; then exit "$(cat "$B/cfg/setup-rc")"; fi
exit 0
"""

UNAME_STANDIN = r"""#!/bin/bash
B="$(cat @STUBS@/current)"
case "$1" in
  -s) cat "$B/cfg/uname-s" ;;
  -m) cat "$B/cfg/uname-m" ;;
  *) exit 64 ;;
esac
"""

SYSCTL_STANDIN = r"""#!/bin/bash
[ "$1 $2" = "-n sysctl.proc_translated" ] || exit 64
cat "$(cat @STUBS@/current)/cfg/translated"
"""


def write_exec(p, text):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(text, encoding="utf-8")
    p.chmod(0o755)


def real_git():
    found = shutil.which("git", path="/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin")
    if not found:
        raise unittest.SkipTest("no git here")
    return found


def links_out(folder):
    """Links under folder that resolve outside it."""
    folder = os.path.realpath(str(folder))
    out = []
    for dp, dns, fns in os.walk(folder):
        for n in dns + fns:
            p = os.path.join(dp, n)
            if os.path.islink(p) and not (os.path.realpath(p) + os.sep).startswith(folder + os.sep):
                out.append(os.path.relpath(p, folder))
    return out


_SHARED = {}


def shared():
    """The stand-ins and the scratch checkout holding the gate, made once a process: macOS checks a program the
    first time it runs, about a third of a second each, so the worlds share them. Each stand-in finds the world
    a test runs in through the file `current` beside it."""
    if not _SHARED:
        top = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-mls-", dir="/tmp")))
        atexit.register(shutil.rmtree, str(top), True)
        stubs, repo = top / "stubs", top / "repo"
        for name, text in (("python-standin", PYTHON_STANDIN), ("sandbox-standin", SANDBOX_STANDIN),
                           ("uv-standin", UV_STANDIN), ("hayfind-template", HAYFIND_STANDIN),
                           ("uname-standin", UNAME_STANDIN), ("sysctl-standin", SYSCTL_STANDIN),
                           ("betterleaks", "#!/bin/bash\nexit 0\n")):
            counter = COUNTER % ((name.split("-")[0],) * 2)
            write_exec(stubs / name, text.replace("@COUNTER@", counter).replace("@STUBS@", str(stubs))
                       .replace("@REAL_PYTHON@", sys.executable).replace("@PY@", PY_VERSION))
        write_exec(repo / "scripts" / "models-local.sh", SCRIPT.read_text(encoding="utf-8"))
        (repo / "tests" / "models").mkdir(parents=True)
        shutil.copy(str(MODELS_DIR / "pytest.ini"), str(repo / "tests" / "models" / "pytest.ini"))
        subprocess.run([real_git(), "init", "-q", str(repo)], check=True, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, env={"PATH": "/usr/bin:/bin", "HOME": str(top)})
        _SHARED.update(stubs=stubs, repo=repo)
    return _SHARED


def processes_with(mark):
    """The pids of this account's processes whose command line holds `mark` (pgrep runs inside a sandbox)."""
    out = subprocess.run(["/usr/bin/pgrep", "-U", str(os.getuid()), "-l", "-f", "--", "."], stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, universal_newlines=True).stdout
    found = []
    for ln in out.splitlines():
        pid, _, cmd = ln.strip().partition(" ")
        if pid.isdigit() and int(pid) != os.getpid() and mark in cmd:
            found.append(int(pid))
    return found


def stop_processes_with(mark):
    for pid in processes_with(mark):
        try:
            os.kill(pid, 9)
        except OSError:
            pass


def read_env(path):
    out = {}
    for ln in Path(path).read_text(encoding="utf-8").splitlines():
        k, sep, v = ln.partition("=")
        if sep:
            out[k] = v
    return out


class World(object):
    """A stand-in account home, a wheel, the stand-ins' settings and their records, beside the shared checkout
    holding the gate and the shared stand-ins."""

    def __init__(self):
        sh = shared()
        self.base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-ml-", dir="/tmp")))
        self.repo, self.stubs, self.cfg = sh["repo"], sh["stubs"], self.base / "cfg"
        self.acct = self.base / "acct"
        self.home = self.base / "th"
        self.cfg.mkdir()
        (self.base / "caller").mkdir()
        self.set(**{"uname-s": "Darwin", "uname-m": "arm64", "translated": "0", "collect-rc": "0", "pytest-rc": "0",
                    "collect.txt": COLLECTED % "8 tests collected in 0.01s", "junit.xml": JUNIT % (8, 0, 0, 0)})
        self.make_account()
        self.wheel = self.base / ("hayfind-%s-py3-none-any.whl" % VERSION)
        self.make_wheel(self.wheel)

    # -- the stand-in account home: its own install, uv's Python and cache, the hub

    def make_account(self):
        a = self.acct
        store = a / ".local" / "share" / "uv" / "python"
        cp = store / ("cpython-%s-macos-aarch64-none" % PY_VERSION)
        (cp / "bin").mkdir(parents=True)
        (cp / "bin" / "python3.14").write_text("not a real python\n", encoding="utf-8")
        os.symlink("python3.14", str(cp / "bin" / "python3"))
        os.symlink(str(cp), str(store / "cpython-3.14-macos-aarch64-none"))
        tool = a / ".local" / "share" / "uv" / "tools" / "hayfind"
        (tool / "bin").mkdir(parents=True)
        (tool / "bin" / "hayfind").write_text("the account's own hayfind\n", encoding="utf-8")
        (a / ".local" / "bin").mkdir(parents=True)
        os.symlink("../share/uv/tools/hayfind/bin/hayfind", str(a / ".local" / "bin" / "hayfind"))
        rec = tool / "lib" / "python3.14" / "site-packages" / "hayfind-0.0.0.dist-info"
        rec.mkdir(parents=True)
        (rec / "RECORD").write_text("hayfind/__init__.py,sha256=x,10\n", encoding="utf-8")
        uv = a / ".cache" / "uv"
        (uv / "archive-v0" / "abc").mkdir(parents=True)
        (uv / "archive-v0" / "abc" / "file.txt").write_text("cached\n", encoding="utf-8")
        (uv / "archive-v0" / "env1" / "bin").mkdir(parents=True)
        os.symlink(str(store / "cpython-3.14-macos-aarch64-none" / "bin" / "python3"),
                   str(uv / "archive-v0" / "env1" / "bin" / "python"))
        (uv / "wheels-v8").mkdir()
        os.symlink("../archive-v0/abc", str(uv / "wheels-v8" / "abc"))
        hub = self.hub = a / ".cache" / "huggingface" / "hub"
        self.make_model("org/small-model", REV_SMALL, shards=0)
        self.make_model("org/medium-model", REV_MEDIUM, shards=2)
        self.make_model("org/unrelated-model", "c" * 40, shards=0)
        (hub / "blobs" / "ab").mkdir(parents=True, exist_ok=True)

    def make_model(self, repo, rev, shards):
        m = self.hub / ("models--" + repo.replace("/", "--"))
        snap = m / "snapshots" / rev
        (snap / "1_Pooling").mkdir(parents=True)
        (m / "blobs").mkdir()
        wide = self.hub / "blobs" / rev[:2]
        wide.mkdir(parents=True, exist_ok=True)

        def blob(name, text, via_store=False):
            h = "%s%02d" % (rev[:6], len(list((m / "blobs").iterdir())))
            if via_store:                       # a big file: the model's blob links into the hub-wide store
                (wide / (h + "w")).write_text(text, encoding="utf-8")
                os.symlink("../../blobs/%s/%sw" % (rev[:2], h), str(m / "blobs" / h))
            else:
                (m / "blobs" / h).write_text(text, encoding="utf-8")
            depth = "../" * (len(Path(name).parts) + 1)
            os.symlink("%sblobs/%s" % (depth, h), str(snap / name))

        blob("config.json", '{"model_type": "x"}\n')
        blob(os.path.join("1_Pooling", "config.json"), '{"pooling": "last"}\n')
        if shards:
            names = ["model-%05d-of-%05d.safetensors" % (i + 1, shards) for i in range(shards)]
            blob("model.safetensors.index.json", json.dumps({"weight_map": {"w%d" % i: n for i, n in enumerate(names)}}))
            for n in names:
                blob(n, "weights\n", via_store=True)
        else:
            blob("model.safetensors", "weights\n", via_store=True)

    def make_wheel(self, path, version=VERSION, meta_version=None):
        tiers = {"contract": "tiers", "version": 1,
                 "tiers": [{"tier": 1, "name": "small", "embedder": "small-embedder", "reranker": None},
                           {"tier": 2, "name": "medium", "embedder": "medium-embedder", "reranker": None}],
                 "models": {"small-embedder": {"index_peak_gib": 3.2, "download": {"repo": "org/small-model",
                                                                                  "revision": REV_SMALL}},
                            "medium-embedder": {"index_peak_gib": 12.7, "download": {"repo": "org/medium-model",
                                                                                    "revision": REV_MEDIUM}}}}
        with zipfile.ZipFile(str(path), "w") as z:
            z.writestr("hayfind/__init__.py", '__version__ = "%s"\n' % version)
            z.writestr("hayfind/setup.py", 'VENV_PYTHON_VERSION = "%s"\n' % PY_VERSION)
            z.writestr("hayfind/tiers.json", json.dumps(tiers))
            z.writestr("hayfind-%s.dist-info/METADATA" % version,
                       "Metadata-Version: 2.4\nName: hayfind\nVersion: %s\n" % (meta_version or version))

    # -- running the gate

    def set(self, **files):
        for name, text in files.items():
            (self.cfg / name).write_text(text, encoding="utf-8")

    def env(self, **extra):
        e = {"PATH": "%s:/usr/bin:/bin:/usr/sbin:/sbin" % self.stubs, "HOME": str(self.base / "caller"),
             "LANG": "en_US.UTF-8", "HAYFIND_FAKE_MODELS": "1", "_HAYFIND_ACCOUNT_HOME": str(self.acct),
             "_HAYFIND_UNAME": str(self.stubs / "uname-standin"), "_HAYFIND_SYSCTL": str(self.stubs / "sysctl-standin"),
             "_HAYFIND_UV": str(self.stubs / "uv-standin"), "_HAYFIND_SANDBOX_EXEC": str(self.stubs / "sandbox-standin"),
             "PYTHON": str(self.stubs / "python-standin")}
        e.update(extra)
        return {k: v for k, v in e.items() if v is not None}

    def gate(self, *args, **kw):
        (self.stubs / "current").write_text(str(self.base), encoding="utf-8")
        argv = [str(self.repo / "scripts" / "models-local.sh")] + [str(a) for a in args]
        return subprocess.run(argv, env=self.env(**kw.get("env", {})), cwd=str(self.base), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True, timeout=300)

    def run(self, *extra, **kw):
        """The gate as the release runs it, on the stand-in caches, into self.home."""
        return self.gate("--wheel", self.wheel, "--tier", kw.pop("tier", "small"), "--home", self.home,
                         "--python-from", self.acct / ".local" / "share" / "uv" / "python",
                         "--uv-cache-from", self.acct / ".cache" / "uv", "--hub-from", self.hub, *extra, **kw)

    def calls(self, prefix=""):
        p = self.base / "calls.log"
        lines = p.read_text(encoding="utf-8").splitlines() if p.exists() else []
        return [ln for ln in lines if ln.startswith(prefix)]

    def snapshot(self, folder):
        """Every entry under folder, with a link's text or a file's bytes: to prove nothing there changed."""
        out = {}
        for dp, dns, fns in os.walk(str(folder)):
            for n in dns + fns:
                p = os.path.join(dp, n)
                st = os.lstat(p)
                out[os.path.relpath(p, str(folder))] = (os.readlink(p) if stat.S_ISLNK(st.st_mode) else
                                                        Path(p).read_bytes() if stat.S_ISREG(st.st_mode) else "dir",
                                                        st.st_mode)
        return out

    def close(self):
        for dp, dns, _fns in os.walk(str(self.base)):
            for n in dns:
                p = os.path.join(dp, n)
                if not os.path.islink(p):
                    os.chmod(p, 0o700)
        shutil.rmtree(str(self.base), ignore_errors=True)


class Base(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)

    def assertRefused(self, res, code, words):
        self.assertEqual(res.returncode, code, res.stdout + res.stderr)
        self.assertIn(words, res.stderr)
        self.assertEqual(self.w.calls("uv"), [], "uv ran after a refusal")
        self.assertEqual(self.w.calls("pytest"), [], "pytest ran after a refusal")


class TestRefusals(Base):
    def test_off_apple_silicon_nothing_runs(self):
        for key, value in (("uname-m", "x86_64"), ("uname-s", "Linux")):
            w = World()
            self.addCleanup(w.close)
            w.set(**{key: value})
            res = w.run()
            self.assertEqual(res.returncode, 1, res.stderr)
            self.assertIn("Apple silicon", res.stderr)
            self.assertFalse(w.home.exists())
            self.assertEqual(w.calls(), [])

    def test_under_rosetta_nothing_runs(self):
        self.w.set(translated="1")
        res = self.w.run()
        self.assertRefused(res, 1, "Rosetta")
        self.assertFalse(self.w.home.exists())

    def test_without_a_wheel_or_a_tier_it_is_a_usage_error(self):
        for args in (("--tier", "small"), ("--wheel", self.w.wheel), ("--wheel", self.w.wheel, "--tier", "large"),
                     ("--wheel", self.w.base / "nowhere.whl", "--tier", "small"), ("--wheel",)):
            res = self.w.gate(*args)
            self.assertEqual(res.returncode, 2, (args, res.stderr))
        self.assertEqual(self.w.calls(), [])

    def test_a_wheel_that_is_not_a_release_wheel_is_refused(self):
        other = self.w.base / "hayfind.zip"
        shutil.copy(str(self.w.wheel), str(other))
        res = self.w.gate("--wheel", other, "--tier", "small")
        self.assertRefused(res, 2, "isn't a hayfind wheel")
        wrong = self.w.base / "w" / ("hayfind-%s-py3-none-any.whl" % VERSION)
        wrong.parent.mkdir()
        self.w.make_wheel(wrong, meta_version="9.9.9")
        res = self.w.gate("--wheel", wrong, "--tier", "small")
        self.assertRefused(res, 1, "METADATA says version 9.9.9")
        self.assertFalse(self.w.home.exists())

    def test_a_home_at_the_account_home_is_refused(self):
        before = self.w.snapshot(self.w.acct)
        res = self.w.gate("--wheel", self.w.wheel, "--tier", "small", "--home", self.w.acct)
        self.assertRefused(res, 3, "the account's home folder or holds it")
        self.assertEqual(self.w.snapshot(self.w.acct), before)
        res = self.w.gate("--wheel", self.w.wheel, "--tier", "small", "--home", self.w.base, "--keep")
        self.assertRefused(res, 3, "the account's home folder or holds it")
        real = pwd.getpwuid(os.getuid()).pw_dir
        res = self.w.gate("--wheel", self.w.wheel, "--tier", "small", "--home", real, "--keep")
        self.assertRefused(res, 3, "the account's home folder or holds it")

    def test_a_home_inside_the_state_folder_or_the_accounts_folders_is_refused(self):
        for rel in (".hayfind/test", ".hayfind", ".cache/test", ".local/share/test", "Library/test"):
            res = self.w.gate("--wheel", self.w.wheel, "--tier", "small", "--home", self.w.acct / rel)
            self.assertRefused(res, 3, "which a test home never may")
            self.assertFalse((self.w.acct / rel).exists(), rel)

    def test_a_home_inside_a_linked_state_folder_is_refused(self):
        elsewhere = self.w.base / "state-real"
        elsewhere.mkdir()
        os.symlink(str(elsewhere), str(self.w.acct / ".hayfind"))
        for home in (elsewhere / "th", elsewhere):
            res = self.w.gate("--wheel", self.w.wheel, "--tier", "small", "--home", home)
            self.assertRefused(res, 3, "which a test home never may")
        self.assertEqual(os.listdir(str(elsewhere)), [])

    def test_a_home_whose_parent_is_not_there_is_refused(self):
        res = self.w.gate("--wheel", self.w.wheel, "--tier", "small", "--home", self.w.base / "a" / "b" / "th")
        self.assertRefused(res, 3, "parent folder %s isn't there" % (self.w.base / "a" / "b"))
        self.assertFalse((self.w.base / "a").exists())

    def test_a_gpu_lock_folder_must_be_another_hayfinds_and_there(self):
        other = self.w.base / "other"
        folders = {}
        for name, mode, lock in (("run", 0o700, "file"), ("empty", 0o700, None), ("open", 0o770, "file"),
                                 ("lock-link", 0o700, "link")):
            d = folders[name] = other / name
            d.mkdir(parents=True)
            os.chmod(str(d), mode)
            if lock == "file":
                (d / "gpu.lock").write_text("", encoding="utf-8")
            elif lock == "link":
                os.symlink(str(other / "run" / "gpu.lock"), str(d / "gpu.lock"))
        os.symlink(str(folders["run"]), str(other / "link"))
        before = self.w.snapshot(other)
        for lock_dir, words in ((other / "rnu", "isn't a folder that is there"), (other / "link", "is a link"),
                                (folders["empty"], "holds no gpu.lock file"),
                                (folders["lock-link"], "holds no gpu.lock file"),
                                (folders["open"], "writable by other accounts (mode 0770)")):
            res = self.w.run("--gpu-lock-dir", lock_dir, "--share-gpu-lock")
            self.assertRefused(res, 3, words)
            self.assertFalse(self.w.home.exists(), lock_dir)
        self.assertEqual(self.w.snapshot(other), before, "a refused run made or changed a lock folder")

    def test_the_uv_on_path_and_the_packages_places_are_refused_under_the_hooks(self):
        onpath = self.w.base / "bin" / "uv"
        write_exec(onpath, "#!/bin/bash\nexit 0\n")
        res = self.w.run(env={"_HAYFIND_UV": str(onpath),
                              "PATH": "%s:%s:/usr/bin:/bin:/usr/sbin:/sbin" % (onpath.parent, self.w.stubs)})
        self.assertRefused(res, 2, "_HAYFIND_UV is the real uv")
        for p in ("/opt/homebrew/bin/uv", "/usr/local/bin/uv"):     # where this Mac has one
            if os.path.isfile(p) and os.access(p, os.X_OK):
                res = self.w.run(env={"_HAYFIND_UV": p})
                self.assertRefused(res, 2, "_HAYFIND_UV is the real uv")

    def test_a_home_that_is_not_empty_is_refused(self):
        self.w.home.mkdir()
        (self.w.home / "keep.txt").write_text("mine\n", encoding="utf-8")
        res = self.w.run()
        self.assertRefused(res, 3, "isn't empty")
        self.assertEqual(sorted(os.listdir(str(self.w.home))), ["keep.txt"])

    def test_a_gpu_lock_folder_is_named_only_with_sharing(self):
        for args in (("--gpu-lock-dir", self.w.base / "lock"), ("--share-gpu-lock",),
                     ("--gpu-lock-dir", "lock", "--share-gpu-lock")):
            res = self.w.run(*args)
            self.assertEqual(res.returncode, 2, (args, res.stderr))
        self.assertEqual(self.w.calls(), [])

    def test_a_link_leaving_the_home_is_refused(self):
        cp = self.w.acct / ".local" / "share" / "uv" / "python" / ("cpython-%s-macos-aarch64-none" % PY_VERSION)
        os.symlink("/usr/bin", str(cp / "lib-out"))
        res = self.w.run()
        self.assertRefused(res, 3, "lead out of it")
        self.assertIn("lib-out", res.stderr)
        self.assertFalse(self.w.home.exists(), "the refused home was left behind")

    def test_a_hub_link_leaving_the_cache_is_refused(self):
        snap = self.w.hub / "models--org--small-model" / "snapshots" / REV_SMALL
        os.symlink("/usr/bin/true", str(snap / "tokenizer.json"))
        res = self.w.run()
        self.assertRefused(res, 3, "absolute")

    def test_a_link_the_install_makes_out_of_the_home_is_refused(self):
        self.w.set(**{"uv-link-out": str(self.w.base / "caller")})
        res = self.w.run()
        self.assertEqual(res.returncode, 3, res.stderr)
        self.assertIn("the install made lead out", res.stderr)
        self.assertEqual(self.w.calls("pytest"), [])

    def test_a_model_missing_from_the_cache_stops_naming_it(self):
        shutil.rmtree(str(self.w.hub / "models--org--medium-model"))
        res = self.w.run(tier="medium")
        self.assertRefused(res, 1, "medium-embedder (org/medium-model at revision %s)" % REV_MEDIUM)
        self.assertIn("never downloads", res.stderr)
        self.assertFalse(self.w.home.exists())

    def test_a_missing_weights_shard_stops_naming_it(self):
        snap = self.w.hub / "models--org--medium-model" / "snapshots" / REV_MEDIUM
        os.unlink(str(snap / "model-00002-of-00002.safetensors"))
        res = self.w.run(tier="medium")
        self.assertRefused(res, 1, "model-00002-of-00002.safetensors")

    def test_the_hooks_take_stand_ins_only(self):
        res = self.w.run(env={"_HAYFIND_UNAME": "/usr/bin/uname"})
        self.assertRefused(res, 2, "the real uname")
        res = self.w.run(env={"_HAYFIND_ACCOUNT_HOME": None})
        self.assertRefused(res, 2, "_HAYFIND_ACCOUNT_HOME")
        res = self.w.run(env={"_HAYFIND_ACCOUNT_HOME": pwd.getpwuid(os.getuid()).pw_dir})
        self.assertRefused(res, 2, "the account's real home")
        res = self.w.run(env={"_HAYFIND_UV": "uv-standin"})
        self.assertRefused(res, 2, "absolute path")


class TestSealedHome(Base):
    def test_every_sealed_variable_points_inside_the_home(self):
        res = self.w.run("--keep")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        home = os.path.realpath(str(self.w.home))
        envs = [self.w.base / "env-uv.txt"] + sorted(self.w.base.glob("env-hayfind-*.txt")) + \
            sorted(self.w.base.glob("env-pytest-*.txt"))
        self.assertEqual(len(envs), 1 + 2 + 3)          # uv; setup and the closing server stop; count, two passes
        for p in envs:
            env = read_env(p)
            for var in SEALED:
                self.assertIn(var, env, (p.name, var))
                self.assertTrue((os.path.realpath(env[var]) + os.sep).startswith(home + os.sep), (p.name, var))
            self.assertEqual([k for k in env if k == "HAYFIND_FAKE_MODELS" or k.startswith("_HAYFIND_")], [], p.name)
            for var, value in (("UV_OFFLINE", "1"), ("HF_HUB_OFFLINE", "1"), ("HAYFIND_NO_LAUNCHD", "1")):
                self.assertEqual(env.get(var), value, (p.name, var))
        bin_ = read_env(self.w.base / "env-pytest-2.txt")["HAYFIND_MODELS_BIN"]
        self.assertEqual(bin_, os.path.join(home, ".local", "bin", "hayfind"))
        self.assertTrue(os.path.realpath(bin_).startswith(home + os.sep))
        self.assertEqual(links_out(home), [])

    def test_what_goes_into_the_home_and_what_stays_out(self):
        res = self.w.run("--keep")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        home = self.w.home
        store = home / ".local" / "share" / "uv" / "python"
        cp = store / ("cpython-%s-macos-aarch64-none" % PY_VERSION)
        self.assertTrue(cp.is_dir() and not cp.is_symlink())
        self.assertEqual(os.readlink(str(cp / "bin" / "python3")), "python3.14")
        # the account's per-minor link isn't cloned; the one there is the uv stand-in's, inside the home
        self.assertEqual(os.readlink(str(store / "cpython-3.14-macos-aarch64-none")), str(cp))
        uv = home / ".cache" / "uv"
        self.assertEqual((uv / "archive-v0" / "abc" / "file.txt").read_text(encoding="utf-8"), "cached\n")
        self.assertFalse(os.path.lexists(str(uv / "archive-v0" / "env1" / "bin" / "python")))
        self.assertEqual(os.readlink(str(uv / "wheels-v8" / "abc")), "../archive-v0/abc")
        hub = home / ".cache" / "huggingface" / "hub"
        snap = hub / "models--org--small-model" / "snapshots" / REV_SMALL
        self.assertEqual((snap / "model.safetensors").read_text(encoding="utf-8"), "weights\n")
        self.assertEqual((snap / "1_Pooling" / "config.json").read_text(encoding="utf-8"), '{"pooling": "last"}\n')
        self.assertTrue(os.readlink(str(snap / "config.json")).startswith("../../blobs/"))
        self.assertFalse((hub / "models--org--unrelated-model").exists())
        self.assertFalse((hub / "models--org--medium-model").exists())
        self.assertIn("1 link(s) leading out of it left out", res.stdout)
        prof = json.loads((home / ".config" / "hayfind" / "profile.json").read_text(encoding="utf-8"))
        self.assertEqual((prof["tier"], prof["models"]), ("small", {"embedder": "small-embedder", "reranker": None}))
        self.assertEqual(prof["gpu"]["lock_dir"], os.path.join(str(home), ".hayfind", "run"))
        self.assertEqual(prof["tools"]["betterleaks"], str(self.w.stubs / "betterleaks"))
        self.assertEqual(prof["notify"]["backend"], "log")
        self.assertEqual(stat.S_IMODE(os.stat(str(home)).st_mode), 0o700)
        self.assertEqual(self.w.calls("uv"), ["uv tool install --offline --python 3.14 %s" % self.w.wheel])
        self.assertEqual(self.w.calls("hayfind")[:1], ["hayfind setup --root %s --venv" % (home / "corpus")])
        for ln in self.w.calls("pytest"):
            self.assertIn("--noconftest -c tests/models/pytest.ini", ln)
            self.assertIn("-m models tests/models", ln)

    def test_a_shared_gpu_lock_folder_is_the_profiles(self):
        lock = self.w.base / "other-hayfind" / "run"
        lock.mkdir(parents=True)
        os.chmod(str(lock), 0o700)
        (lock / "gpu.lock").write_text("", encoding="utf-8")
        os.symlink(str(lock.parent), str(self.w.base / "alias"))
        before = self.w.snapshot(lock)
        res = self.w.run("--keep", "--gpu-lock-dir", "%s/" % (self.w.base / "alias" / "run"), "--share-gpu-lock")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        prof = json.loads((self.w.home / ".config" / "hayfind" / "profile.json").read_text(encoding="utf-8"))
        self.assertEqual(prof["gpu"]["lock_dir"], str(lock))         # resolved
        self.assertEqual(self.w.snapshot(lock), before, "the gate changed the other hayfind's lock folder")

    def test_the_medium_tier_takes_its_own_model(self):
        res = self.w.run("--keep", tier="medium")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        hub = self.w.home / ".cache" / "huggingface" / "hub"
        snap = hub / "models--org--medium-model" / "snapshots" / REV_MEDIUM
        for n in ("model.safetensors.index.json", "model-00001-of-00002.safetensors", "model-00002-of-00002.safetensors"):
            self.assertTrue((snap / n).is_file(), n)
        self.assertFalse((hub / "models--org--small-model").exists())
        self.assertEqual(links_out(self.w.home), [])

    def test_a_changed_account_install_fails_the_run(self):
        live = self.w.acct / ".local" / "share" / "uv" / "tools" / "hayfind" / "bin" / "hayfind"
        self.w.set(**{"touch-2": "echo changed >> '%s'\n" % live})
        res = self.w.run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("the account's own install changed during the run: hayfind command: sha256", res.stderr)
        w = World()
        self.addCleanup(w.close)
        store = w.acct / ".local" / "share" / "uv" / "python"
        w.set(**{"touch-3": "ln -sfn '%s' '%s'\n" % (w.home, store / "cpython-3.14-macos-aarch64-none")})
        res = w.run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("uv python store: cpython-3.14-macos-aarch64-none", res.stderr)

    def test_the_account_install_is_untouched_by_a_run(self):
        before = self.w.snapshot(self.w.acct)
        res = self.w.run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(self.w.snapshot(self.w.acct), before)


class TestVerdicts(Base):
    def verdict(self, code, words, pytest_calls=3, **files):
        self.w.set(**files)
        res = self.w.run()
        self.assertEqual(res.returncode, code, res.stdout + res.stderr)
        self.assertIn(words, res.stdout if code == 0 else res.stderr)
        self.assertEqual(len(self.w.calls("pytest")), pytest_calls)
        self.assertFalse(self.w.home.exists())
        return res

    def test_all_passed_passes(self):
        res = self.verdict(0, "the real-model gate passed on the small tier")
        self.assertIn("the models tests: 8 of 8 ran and passed, none skipped", res.stdout)
        self.assertIn("the network-denied pass: 8 of 8 ran and passed, none skipped", res.stdout)

    def test_a_skip_fails(self):
        self.verdict(1, "the models tests failed: 1 skipped", pytest_calls=2, **{"junit.xml": JUNIT % (8, 1, 0, 0)})

    def test_fewer_run_than_collected_fails(self):
        self.verdict(1, "7 of the 8 collected tests ran", pytest_calls=2, **{"junit.xml": JUNIT % (7, 0, 0, 0)})

    def test_none_collected_fails(self):
        self.verdict(1, "no models test was collected", pytest_calls=1,
                     **{"collect.txt": "\nno tests collected in 0.00s\n", "collect-rc": "5"})

    def test_a_test_without_the_marker_fails(self):
        self.verdict(1, "1 test(s) in tests/models lack the models marker", pytest_calls=1,
                     **{"collect.txt": COLLECTED % "8/9 tests collected (1 deselected) in 0.01s"})

    def test_a_failure_fails(self):
        self.verdict(1, "1 failed, 0 errors", pytest_calls=2, **{"junit.xml": JUNIT % (8, 0, 1, 0), "pytest-rc": "1"})

    def test_an_error_fails(self):
        self.verdict(1, "0 failed, 1 errors", pytest_calls=2, **{"junit.xml": JUNIT % (8, 0, 0, 1), "pytest-rc": "1"})

    def test_no_report_fails(self):
        self.w.set(**{"junit-2.xml": "not xml"})
        res = self.w.run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("pytest wrote no report", res.stderr)

    def test_the_network_denied_pass_failing_alone_fails(self):
        self.verdict(1, "the network-denied pass failed: 1 skipped", pytest_calls=3,
                     **{"junit-3.xml": JUNIT % (8, 1, 0, 0)})


class TestNetworkDeniedPass(Base):
    def test_it_runs_under_the_sandbox_with_the_network_rules(self):
        res = self.w.run()
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        calls = self.w.calls("sandbox")
        self.assertEqual(len(calls), 3, calls)          # the install, the setup and the second pass
        self.assertTrue(calls[0].startswith("sandbox 1 %s tool install --offline" % (self.w.stubs / "uv-standin")))
        self.assertIn(" setup --root ", calls[1])
        self.assertIn(" -m pytest --noconftest -c tests/models/pytest.ini ", calls[2])
        self.assertIn("models-offline.xml", calls[2])
        pytest_calls = self.w.calls("pytest")
        self.assertEqual(len(pytest_calls), 3)
        self.assertNotIn("models-offline.xml", pytest_calls[1])
        self.assertIn("models-offline.xml", pytest_calls[2])
        for n in (1, 2, 3):
            rules = (self.w.base / ("sandbox-rules-%d.sb" % n)).read_text(encoding="utf-8")
            self.assertIn("(deny network*)", rules)
            self.assertIn("(allow network* (local unix-socket))", rules)
            self.assertIn("(allow network* (remote unix-socket))", rules)
            self.assertIn('(deny network-outbound (remote unix-socket (path-literal "/private/var/run/mDNSResponder")))',
                          rules)
            self.assertEqual(re.findall(r"\(allow (?!default|network\* \((local|remote) unix-socket\))", rules), [])

    def test_no_sandbox_runs_one_pass_and_says_so(self):
        res = self.w.run("--no-sandbox")
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertEqual(self.w.calls("sandbox"), [])
        self.assertEqual(len(self.w.calls("pytest")), 2)
        self.assertIn("no network-denied pass of its own", res.stdout)


class TestCleanup(Base):
    def test_a_home_it_made_is_removed_unless_kept(self):
        res = self.w.run()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertFalse(self.w.home.exists())
        w = World()
        self.addCleanup(w.close)
        res = w.run("--keep")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue((w.home / ".gate" / "models.xml").is_file())
        self.assertIn("kept the test home", res.stdout)

    def test_an_empty_home_given_is_emptied_and_kept(self):
        self.w.home.mkdir()
        res = self.w.run()
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue(self.w.home.is_dir())
        self.assertEqual(os.listdir(str(self.w.home)), [])

    def test_the_default_home_is_a_new_folder_under_tmp_and_goes_too(self):
        res = self.w.gate("--wheel", self.w.wheel, "--tier", "small",
                          "--python-from", self.w.acct / ".local" / "share" / "uv" / "python",
                          "--uv-cache-from", self.w.acct / ".cache" / "uv", "--hub-from", self.w.hub)
        self.assertEqual(res.returncode, 0, res.stderr)
        made = re.search(r"test home: (\S+) \(made: 1\)", res.stdout).group(1)
        self.assertTrue(made.startswith("/private/tmp/hfm-"), made)
        self.assertFalse(os.path.exists(made))

    def test_the_account_folders_are_the_default_sources(self):
        res = self.w.gate("--wheel", self.w.wheel, "--tier", "small", "--home", self.w.home, "--keep")
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertTrue((self.w.home / ".cache" / "huggingface" / "hub" / "models--org--small-model").is_dir())

    def test_a_process_left_in_the_test_home_fails_the_run_and_is_stopped(self):
        mark = os.path.join(str(self.w.home), ".hayfind", "x", "linger.py")
        self.addCleanup(stop_processes_with, mark)
        self.w.set(**{"touch-2": 'mkdir -p "$HAYFIND_HOME/x"\n'
                                 'printf "import time\\ntime.sleep(120)\\n" > "$HAYFIND_HOME/x/linger.py"\n'
                                 'nohup "%s" -I -B "$HAYFIND_HOME/x/linger.py" > /dev/null 2>&1 &\n'
                                 'sleep 0.5\n' % sys.executable})
        res = self.w.run()
        self.assertEqual(res.returncode, 1, res.stdout + res.stderr)
        self.assertIn("processes of the test home were still running after the server stopped", res.stderr)
        self.assertEqual(processes_with(mark), [], "the leftover process outlived the gate")
        self.assertFalse(self.w.home.exists())

    def test_a_process_listing_that_fails_or_misses_this_run_fails_it(self):
        for name, text, words in (
                ("pgrep-fails", '#!/bin/bash\necho "pgrep: no process list" >&2\nexit 3\n', "exited 3"),
                ("pgrep-blind", "#!/bin/bash\nexit 1\n", "doesn't show this run's own processes")):
            w = World()
            self.addCleanup(w.close)
            standin = w.base / name
            write_exec(standin, text)
            res = w.run(env={"_HAYFIND_PGREP": str(standin)})
            self.assertEqual(res.returncode, 1, (name, res.stdout + res.stderr))
            self.assertIn(words, res.stderr)
            self.assertIn("couldn't check for processes of the test home left running", res.stderr)
            self.assertEqual(len(w.calls("pytest")), 3, name)       # every pass passed: only the check failed
            self.assertFalse(w.home.exists(), name)
        res = self.w.run(env={"_HAYFIND_PGREP": "pgrep"})
        self.assertRefused(res, 2, "_HAYFIND_PGREP must name a program by its absolute path")

    def test_a_failed_setup_still_cleans_up(self):
        self.w.set(**{"setup-rc": "1"})
        res = self.w.run()
        self.assertEqual(res.returncode, 1)
        self.assertIn("hayfind setup exited 1", res.stderr)
        self.assertFalse(self.w.home.exists())
        self.assertIn("hayfind server stop", self.w.calls("hayfind"))


class TestTheFiles(unittest.TestCase):
    def test_the_script_is_executable_in_git(self):
        rel = "scripts/models-local.sh"
        out = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-s", rel], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, universal_newlines=True, env={"PATH": "/usr/bin:/bin"})
        if out.returncode == 0 and out.stdout.strip():
            self.assertTrue(out.stdout.startswith("100755 "), out.stdout)
        else:                                            # not a checkout: the file's own mode
            self.assertTrue(os.stat(str(SCRIPT)).st_mode & 0o111)

    def test_the_models_tests_stay_out_of_both_suites(self):
        tests = sorted(p.name for p in MODELS_DIR.glob("test_*.py"))
        self.assertEqual(tests, ["test_models_real.py"])
        src = (MODELS_DIR / tests[0]).read_text(encoding="utf-8")
        self.assertIsNone(re.search(r'^SUITE = ', src, re.M))
        tree = ast.parse(src)
        names = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name.startswith("test_")]
        self.assertTrue(1 <= len(names) <= 9, names)
        self.assertIn("pytestmark = pytest.mark.models", src)
        ini = (MODELS_DIR / "pytest.ini").read_text(encoding="utf-8")
        self.assertIn("models: needs the real models; never run in CI", ini)
        self.assertIn("--strict-markers", ini)
        self.assertIn("-p no:cacheprovider", ini)
        runner = (ROOT / "scripts" / "run-tests.sh").read_text(encoding="utf-8")
        self.assertIn("for p in tests/test_*.py; do", runner)

    def test_the_script_names_every_place_the_package_finds_uv(self):
        tree = ast.parse((PKG / "setup.py").read_text(encoding="utf-8"))
        places = [ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                  and any(getattr(t, "id", None) == "UV_PLACES" for t in n.targets)]
        self.assertEqual(len(places), 1)
        lines = SCRIPT.read_text(encoding="utf-8").splitlines()
        hooked = [ln for ln in lines if "standin UV " in ln]
        real = [ln for ln in lines if ln.strip().startswith("for p in ") and "/uv" in ln]
        self.assertEqual((len(hooked), len(real)), (1, 1))
        for p in places[0]:
            word = '"$pw/%s"' % p[2:] if p.startswith("~/") else p
            self.assertIn(word, hooked[0], "the hooks don't refuse %s" % p)
            self.assertIn(word, real[0], "the gate doesn't look for uv at %s" % p)
        self.assertIn('"$(command -v uv || true)"', hooked[0])


if __name__ == "__main__":
    unittest.main()
