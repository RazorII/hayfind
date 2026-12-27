"""_state_folder_sweep.py: no command but `hayfind setup` makes the state folder; test_s_state_folder_sweep
(/usr/bin/python3) and test_v_state_folder_sweep (the venv) run it, each on its own interpreter.

Only `hayfind setup` makes the state folder (0700, excluded from Time Machine before anything lands in it). The
commands and their options are read from the command line's own argument parsers, never from a list kept here: the
subcommands cli.parser() builds and every subcommand under them; for a command that hands its arguments on (one
whose only argument is the rest of the line), the parser of the program it hands them to, found by running it
with that parser's parse_args stopped (collect, pages, report; embed and replay, which go to the venv, where the
interpreter can import them). Each command then runs with the state folder missing under a missing folder: once
with what it requires, once with each of its options alone (an option with choices once for each choice), and once
with all of them (the first of each mutually exclusive group); a positional with choices runs once for each choice.
The whole plan runs twice: with page fetching off and with it on. None may make the state folder, anything in it or
the missing folder above it, and argparse must take every command line built (so each run reaches the command
itself). `setup` is left out: it is the command that makes the state folder.

The values an option or positional gets come from its type and choices, from BY_TYPE, or by its name from VALUES (a
time where a command wants HH:MM, the invented benchmark files calibrate-reword measures, and so on); the options
themselves always come from the parsers, so an option added later is run too. selftest runs on a tree of one module and no
tests (its hidden --engine), since its own run is the whole suite. Every run gets its own HOME and a profile made
from the tests' fixture and invented overlay, with no plug-in folders, page fetching off (or on, with curl
/usr/bin/false, so no run can reach the network) and the GPU lock in its default place (the state folder's run/),
and on /usr/bin/python3 no venv; on the venv the venv is the one running
the tests (HAYFIND_VENV_PYTHON), so embed, replay and gc's embed step run too. Fake models, no launchd, no
autodeploy, on battery never. Every path and value here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from _harness import LIBEXEC, SRC, require_temp_home  # noqa: E402

require_temp_home("_state_folder_sweep")

TESTS = Path(__file__).resolve().parent
FIXTURE = TESTS / "fixtures" / "profile-legacy.template.json"
OVERLAY = TESTS / "fixtures" / "profile-test-overlay.json"
SKIPPED = ("setup",)                 # the command that makes the state folder
TIMEOUT = 120

# Values by the option's or positional's dest, where a placeholder wouldn't get past the command's own checks
# ("{tmp}" is the run's own folder, "{q}" and "{r}" the invented benchmark files, "{engine}" selftest's tree).
VALUES = {"deadline": "23:59", "since": "2026-01-01", "until": "2026-01-02", "started": "2026-01-01T00:00:00+00:00",
          "ended": "2026-01-01T00:05:00+00:00", "stats": "{}", "queries": "{q}", "reword": "{r}",
          "pdf": "{tmp}/out/report.pdf", "engine": "{engine}", "url": "http://127.0.0.1:9/invented",
          "source": "files", "model": "main", "tier": "small", "ref": "last", "query": "invented words",
          "value": "1", "timeout": "1", "wait_gpu": "0.01", "max_minutes": "0.01", "minutes": "0.01",
          "settings": "index=on", "setting": "names.search=on", "name": "chats", "old": "{tmp}/was", "new": "{tmp}"}
# The same by the name of the option's own type, where two commands share a dest: first `pause`'s `until`.
BY_TYPE = {"pause_for": "1h", "schedule_pair": "big=night"}
# Options that a command takes only behind its positionals.
LAST = ("--apply",)
# A command whose own run, with nothing more, would run for long: what it gets besides.
BASE_EXTRA = {("selftest",): ("--engine",)}

# The child that reads the parsers: argparse's parse_args stopped, os.execve stopped (embed and replay exec the
# venv), each pass-through command run once to find the parser it hands its arguments to.
ENUMERATE = r'''
import argparse, importlib, json, os, sys
sys.path.insert(0, sys.argv[1])


class Grab(BaseException):
    pass


caught = []


def grab(self, args=None, namespace=None):
    caught.append(self)
    raise Grab()


def execve(path, argv, env):
    caught.append(list(argv))
    raise Grab()


from hayfind import cli


def describe(p):
    out = {"actions": [], "groups": [], "subs": {}, "subs_required": False}
    for act in p._actions:
        if isinstance(act, (argparse._HelpAction, argparse._VersionAction, cli.PrintVersion)):
            continue
        if isinstance(act, argparse._SubParsersAction):
            out["subs_required"] = bool(act.required)
            for name, sp in act.choices.items():
                out["subs"][name] = describe(sp)
            continue
        out["actions"].append({
            "opts": list(act.option_strings), "dest": act.dest,
            "nargs": act.nargs if isinstance(act.nargs, (int, str)) or act.nargs is None else str(act.nargs),
            "choices": [str(c) for c in act.choices] if act.choices is not None else None,
            "type": getattr(act.type, "__name__", None), "required": bool(act.required),
            "flag": act.nargs == 0})
    for g in p._mutually_exclusive_groups:
        out["groups"].append([a.dest for a in g._group_actions])
    pos = [a for a in out["actions"] if not a["opts"]]
    out["passthrough"] = len(pos) == 1 and pos[0]["nargs"] == argparse.REMAINDER and not out["subs"]
    return out


tree = describe(cli.parser())
argparse.ArgumentParser.parse_args = grab
os.execve = execve
for name, node in tree["subs"].items():
    if not node["passthrough"]:
        continue
    del caught[:]
    try:
        cli.main([name])
    except Grab:
        pass
    if caught and isinstance(caught[0], list):
        argv = caught[0]                                   # <venv> [its flags] <hayfind-run> NAME ARGS...
        run = next(i for i in range(1, len(argv)) if not argv[i].startswith("-"))
        node["venv"] = argv[run + 1:]
        del caught[:]
        try:
            mod = importlib.import_module("hayfind." + node["venv"][0])
            mod.main([])
        except Grab:
            pass
        except ImportError as e:
            node["inner_error"] = "%s: %s" % (type(e).__name__, e)
    if caught and not isinstance(caught[0], list):
        node["inner"] = describe(caught[0])
print(json.dumps(tree))
'''


def benchmark_files(folder):
    """An invented model benchmark: 30 questions, each with its rewrite, and one-hot query vectors."""
    prompt, vecs, reword = "query: ", {}, {}

    def key(t):
        return hashlib.sha1((prompt + chr(0) + t).encode()).hexdigest()
    for i in range(30):
        q, w = "invented question %d" % i, "invented rewrite %d" % i
        vecs[key(q)] = [1.0 if j == i else 0.0 for j in range(32)]
        vecs[key(w)] = [1.0 if j == i else (0.05 if j == 31 else 0.0) for j in range(32)]
        reword[q] = {"rewrite": w}
    paths = os.path.join(folder, "q.json"), os.path.join(folder, "r.json")
    for path, obj in zip(paths, (vecs, reword)):
        with open(path, "w") as f:
            json.dump(obj, f)
    return paths


def profile(folder, fetch=False):
    """The tests' fixture with its invented overlay, its roots in `folder`, no plug-in folders, page fetching off (on
    with `fetch`, curl then /usr/bin/false, so nothing reaches the network) and no gpu.lock_dir (the lock's default
    place is the state folder's run/)."""
    root, projects = os.path.join(folder, "root"), os.path.join(folder, "projects")
    for d in (root, projects):
        os.makedirs(d, mode=0o700, exist_ok=True)
    text = FIXTURE.read_text(encoding="utf-8")
    for k, v in (("{ROOT}", root), ("{PROJECTS}", projects)):
        text = text.replace(k, json.dumps(v)[1:-1])
    prof = json.loads(text)

    def merge(base, over):
        for k, v in over.items():
            if isinstance(v, dict) and isinstance(base.get(k), dict):
                merge(base[k], v)
            else:
                base[k] = v
    merge(prof, json.loads(OVERLAY.read_text(encoding="utf-8")))
    prof["plugin_paths"] = []
    prof.setdefault("pages", {})["fetch"] = bool(fetch)
    if fetch:
        prof.setdefault("tools", {})["curl"] = "/usr/bin/false"
    prof.get("gpu", {}).pop("lock_dir", None)
    path = os.path.join(folder, "profile.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(prof, f, indent=1)
    os.chmod(path, 0o600)
    return path


def value(act, fill):
    if act["choices"]:
        return act["choices"][0]
    if act["type"] in BY_TYPE:
        return BY_TYPE[act["type"]]
    if act["dest"] in VALUES:
        v = VALUES[act["dest"]]
        for k, x in fill.items():
            v = v.replace("{%s}" % k, x)
        return v
    if act["type"] in ("int", "float"):
        return "1"
    return "x"


def argvs(node, prefix, fill, path=()):
    """[(path, argv)]: every command line the sweep runs for `node` and the commands under it."""
    if node.get("inner"):                               # a pass-through command: as it is, and its program's lines
        return [(path, list(prefix))] + argvs(node["inner"], prefix, fill, path)
    acts = node["actions"]
    pos = [a for a in acts if not a["opts"] and a["nargs"] != "..."]
    for a in pos:
        if a["choices"] and len(a["choices"]) > 1:      # one command per choice
            out = []
            for i, c in enumerate(a["choices"]):
                one = dict(node, actions=[dict(x, choices=[c]) if x is a else x for x in acts])
                if i:
                    one["subs"] = {}
                out += argvs(one, prefix, fill, path + (c,))
            return out
    opts = [a for a in acts if a["opts"]]
    extra = BASE_EXTRA.get(tuple(path), ())

    def args(a):
        return [a["opts"][0]] + ([] if a["flag"] else [value(a, fill)])

    def pos_args(full):
        return [value(a, fill) for a in pos if full or a["nargs"] not in ("?", "*")]

    base = [x for a in opts if a["required"] or a["opts"][0] in extra for x in args(a)]
    loose = [a for a in opts if not (a["required"] or a["opts"][0] in extra)]
    out = []
    if not node["subs"] or not node["subs_required"]:
        out.append((path, prefix + base + pos_args(False)))
        for a in loose:
            out.append((path, prefix + base + (pos_args(False) + args(a) if a["opts"][0] in LAST else
                                               args(a) + pos_args(False))))
            for c in (a["choices"] or [])[1:]:          # an option's other choices, each alone
                out.append((path, prefix + base + [a["opts"][0], c] + pos_args(False)))
        later = {d for g in node["groups"] for d in g[1:]}
        if loose or len(pos_args(True)) > len(pos_args(False)):
            out.append((path, prefix + base + [x for a in loose if a["dest"] not in later for x in args(a)]
                        + pos_args(True)))
    for name, sub in node["subs"].items():
        out += argvs(sub, prefix + base + pos_args(False) + [name], fill, path + (name,))
    return out


def unique(plan):
    seen, out = set(), []
    for path, argv in plan:
        if tuple(argv) not in seen:
            seen.add(tuple(argv))
            out.append((path, argv))
    return out


class StateFolderSweepChecks(object):
    """The sweep, on this interpreter; `venv` True where it is the venv."""
    venv = False

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-sw-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.q, self.r = benchmark_files(self.tmp)
        self.profile = profile(self.tmp)
        os.makedirs(os.path.join(self.tmp, "fetch-on"), mode=0o700)
        self.profile_fetch = profile(os.path.join(self.tmp, "fetch-on"), fetch=True)
        self.engine = os.path.join(self.tmp, "eng", "root")
        os.makedirs(os.path.join(self.engine, "hayfind"), mode=0o700)
        with open(os.path.join(self.engine, "hayfind", "invented.py"), "w") as f:
            f.write("X = 1\n")
        self.n = 0

    def env(self, run, prof=None):
        e = dict(os.environ)
        for k in ("HAYFIND_GPU_DIR", "HAYFIND_VENV_PYTHON", "HAYFIND_PROFILE"):
            e.pop(k, None)
        e.update({"HAYFIND_HOME": os.path.join(run, "gone", "state"), "HAYFIND_PROFILE": prof or self.profile,
                  "HOME": os.path.join(run, "home"), "HAYFIND_NO_LAUNCHD": "1", "HAYFIND_NO_AUTODEPLOY": "1",
                  "HAYFIND_FAKE_MODELS": "1", "HAYFIND_DRY_MAIL": "1", "HAYFIND_FAKE_BATTERY": "0",
                  "PYTHONDONTWRITEBYTECODE": "1"})
        if self.venv:
            e["HAYFIND_VENV_PYTHON"] = sys.executable
        return e

    def new_run(self):
        self.n += 1
        run = os.path.join(self.tmp, "run-%d" % self.n)
        os.makedirs(os.path.join(run, "home"), mode=0o700)
        os.makedirs(os.path.join(run, "out"), mode=0o700)
        return run

    def tree(self):
        run = self.new_run()
        e = self.env(run)
        e["HAYFIND_VENV_PYTHON"] = sys.executable                # so embed and replay reach their exec
        r = subprocess.run([sys.executable, "-I", "-B", "-c", ENUMERATE, str(SRC)], env=e, capture_output=True,
                           text=True, timeout=TIMEOUT, stdin=subprocess.DEVNULL, cwd=run)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(os.path.lexists(os.path.join(run, "gone")), "reading the parsers made the state folder")
        return json.loads(r.stdout.strip().splitlines()[-1])

    def plan(self):
        tree = self.tree()
        fill = {"q": self.q, "r": self.r, "engine": self.engine, "tmp": "{tmp}"}
        out = []
        for name, node in tree["subs"].items():
            if name in SKIPPED:
                continue
            out += argvs(node, [name], fill, (name,))
        return tree, unique(out)

    def one(self, path, argv, prof=None):
        run = self.new_run()
        argv = [a.replace("{tmp}", run) for a in argv]
        own = shutil.copy(prof, os.path.join(run, "profile.json")) if prof else None    # a command may change it
        try:
            r = subprocess.run([sys.executable, "-I", "-B", str(LIBEXEC / "hayfind")] + argv, env=self.env(run, own),
                               capture_output=True, text=True, errors="replace",     # connect --mcpb prints a zip
                               timeout=TIMEOUT, stdin=subprocess.DEVNULL, cwd=run)
            rc, err = r.returncode, r.stderr
        except subprocess.TimeoutExpired:
            rc, err = None, "timed out after %d s" % TIMEOUT
        made = sorted(os.path.relpath(os.path.join(d, n), run) for d, ds, fs in os.walk(os.path.join(run, "gone"))
                      for n in ds + fs)
        if os.path.lexists(os.path.join(run, "gone")):
            made.insert(0, "gone")
        home = os.path.join(run, "home")
        elsewhere = sorted(os.path.relpath(os.path.join(d, n), home) for d, ds, fs in os.walk(home) for n in ds + fs)
        return {"path": list(path), "argv": argv, "rc": rc, "err": err[-600:], "made": made, "home": elsewhere,
                "fetch": prof == self.profile_fetch}

    def test_no_command_makes_the_state_folder(self):
        tree, plan = self.plan()
        self.assertIn("setup", tree["subs"])
        runs = [(p, a, prof) for prof in (self.profile, self.profile_fetch) for p, a in plan]
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda pap: self.one(*pap), runs))
        made = [(r["argv"], r["rc"], r["made"], "fetch on" if r["fetch"] else "fetch off") for r in results
                if r["made"]]
        refused = [(r["argv"], r["err"]) for r in results
                   if r["rc"] == 2 and ("error: argument" in r["err"] or "error: the following" in r["err"]
                                        or "invalid choice" in r["err"] or "unrecognized arguments" in r["err"])]
        hung = [r["argv"] for r in results if r["rc"] is None]
        ran = {tuple(r["path"][:1]) for r in results}
        sys.stderr.write("state-folder sweep (%s): %d runs of %d commands, page fetching off and on\n"
                         % ("venv" if self.venv else "stdlib", len(results), len({tuple(r["path"]) for r in results})))
        for r in results:                               # and what each made in its own HOME, which isn't checked
            last = (r["err"].strip().splitlines() or [""])[-1][:160] if r["rc"] else ""
            sys.stderr.write("  %s rc=%s %s%s%s\n" % ("on " if r["fetch"] else "off", r["rc"], " ".join(r["argv"]),
                                                    "  [HOME: %s]" % ", ".join(r["home"][:6]) if r["home"] else "",
                                                    "  | %r" % last if last else ""))
        self.assertEqual(made, [], "a command made the state folder or a folder above it")
        self.assertEqual(refused, [], "argparse refused a command line the sweep built")
        self.assertEqual(hung, [])
        self.assertEqual(ran, {(n,) for n in tree["subs"] if n not in SKIPPED})
        self.assertGreater(len(results), 120)
        self.assertEqual(sum(1 for r in results if r["fetch"]), len(plan))

    def test_the_parsers_are_read_whole(self):
        tree = self.tree()
        passthrough = {n for n, node in tree["subs"].items() if node["passthrough"]}
        self.assertGreaterEqual(len(passthrough), 5)
        for name in passthrough:
            node = tree["subs"][name]
            with self.subTest(command=name):
                if "venv" in node and not self.venv:
                    self.assertTrue(node.get("inner") or node.get("inner_error"), node)
                else:
                    self.assertTrue(node.get("inner"), node)
                    inner = node["inner"]
                    self.assertTrue(inner["actions"] or inner["subs"], inner)
