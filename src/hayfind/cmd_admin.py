"""cmd_admin.py: the job and maintenance commands (split from cli.py).

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import argparse
import errno
import fcntl
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from hayfind import common as C
from hayfind.cli import LIBEXEC, ROOT, EXIT_OK, EXIT_USAGE, EXIT_NO_INDEX, EXIT_SERVER, die, venv_python, code_file
from hayfind.cli import EXIT_REFUSED
from hayfind import schema
from hayfind import cmd_search

# Modules that only run on the venv: the selftest doesn't py_compile them with /usr/bin/python3.
VENV_MODULES = {"models", "embed", "server", "replay"}
# The test profile the selftest renders for every test file: the tests' public fixture, its {ROOT} and {PROJECTS}
# set to the file's own temp folders.
TEST_PROFILE_FIXTURE = ("fixtures", "profile-legacy.template.json")
OVERLAY_VAR = "_HAYFIND_SELFTEST_OVERLAY"     # a JSON file of values put over the fixture (a test hook)
# Without it, the tests' own invented values (what pytest's conftest puts over the fixture): the fixture names no
# zone and no skipped project, so the tests need one overlay or the other.
TEST_OVERLAY = ("fixtures", "profile-test-overlay.json")

# ------------------------------------------------------------------ selftest

# A test file's temp tree: (variable, folder) for every state path; the second is the files root (ROOT_VAR).
TREE_VARS = (("HAYFIND_HOME", "home"), ("HAYFIND_FIRST_ROOT", "root"),
             ("HAYFIND_PROJECTS", "projects"), ("HAYFIND_REM_DIR", "rem"),
             ("HAYFIND_GPU_DIR", "gpu"))
ROOT_VAR = TREE_VARS[1][0]


def _tree(base):
    """A test file's own temp tree: a fake HOME (the tests refuse the account's own) and every state path."""
    t = Path(tempfile.mkdtemp(prefix="t", dir=str(base)))
    (t / "user").mkdir(mode=0o700)
    env = {"HOME": str(t / "user")}
    for var, sub in TREE_VARS:
        (t / sub).mkdir(mode=0o700)
        env[var] = str(t / sub)
    (t / "notes").mkdir(mode=0o700)
    env["HAYFIND_NOTES_DB"] = str(t / "notes" / "NoteStore.sqlite")
    return env


def _merge(base, over):
    """`over` merged into `base` key by key (objects deeply; lists and anything else replace), as profiles merge."""
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(base.get(k), dict):
            _merge(base[k], v)
        else:
            base[k] = v
    return base


def selftest_profile(tests, tree_env, overlay=None):
    """The profile one test file runs under, as a dict: the tests' fixture (tests/fixtures/
    profile-legacy.template.json) with {ROOT} and {PROJECTS} set to the file's own temp folders, else a bare
    profile; then `overlay`'s values on top; then that file's root and transcripts folder again, and no plug-in
    folders, so a value carried over from another profile can point at nothing outside the file's tree."""
    fx = tests.joinpath(*TEST_PROFILE_FIXTURE)
    root, projects = tree_env[ROOT_VAR], tree_env["HAYFIND_PROJECTS"]
    prof = {"contract": "profile", "contract_version": 1}
    if fx.is_file():
        text = fx.read_text(encoding="utf-8")
        for k, v in (("{ROOT}", root), ("{PROJECTS}", projects)):
            text = text.replace(k, json.dumps(v)[1:-1])
        prof = json.loads(text)
    if overlay:
        _merge(prof, json.loads(json.dumps(overlay)))
    prof["roots"] = [root]
    prof.setdefault("readers", {}).setdefault("convo", {})["projects"] = projects
    prof["plugin_paths"] = []
    return prof


def _read_overlay(path, named_by=OVERLAY_VAR):
    """The overlay file as a JSON object; ValueError naming what is wrong (and what named the file)."""
    try:
        with open(str(Path(path).expanduser()), encoding="utf-8") as f:
            v = json.load(f)
    except (OSError, ValueError) as e:
        raise ValueError("the overlay %s (%s) can't be read: %s" % (path, named_by, e))
    if not isinstance(v, dict):
        raise ValueError("the overlay %s (%s) holds no JSON object" % (path, named_by))
    return v


def cmd_selftest(a):
    """The package's stdlib modules compile on /usr/bin/python3 (isolated, into a bytecode folder inside the
    selftest's own temp folder, never beside the sources), then every test file runs in its own temp tree
    under its own test profile (selftest_profile: never the caller's HAYFIND_PROFILE, whose plug-in folders and
    paths belong to another home), with the values of the JSON file _HAYFIND_SELFTEST_OVERLAY names on top, else
    those of the tests' invented overlay (tests/fixtures/profile-test-overlay.json), as under pytest; unlike
    pytest's conftest, a named overlay wins whole and gets no zone from the invented one.
    The root holds hayfind/ (src/ in a work tree, code-<stamp>/ deployed); the tests are root/tests, else the
    work tree's tests/ beside src/. A deploy or an installed wheel holds no tests: there only the modules are
    compiled, and the verdict says so ("compiled N modules; no tests in this install") instead of PASSED."""
    root = Path(a.engine).resolve() if a.engine else ROOT
    tests = root / "tests" if (root / "tests").is_dir() else root.parent / "tests"
    overlay = None
    invented = tests.joinpath(*TEST_OVERLAY)
    try:
        if os.environ.get(OVERLAY_VAR):
            overlay = _read_overlay(os.environ[OVERLAY_VAR])
        elif invented.is_file():
            overlay = _read_overlay(invented, "the tests' invented values")
    except ValueError as e:
        return die(EXIT_USAGE, "selftest: %s" % e)
    base = Path(tempfile.mkdtemp(prefix="ls-st-", dir="/tmp"))
    os.chmod(str(base), 0o700)
    pyc = base / "pyc"
    common = {"HAYFIND_FAKE_MODELS": "1", "HAYFIND_DRY_MAIL": "1", "HAYFIND_NO_AUTODEPLOY": "1",
              "HAYFIND_NO_LAUNCHD": "1", "PYTHONPYCACHEPREFIX": str(pyc), "PYTHONDONTWRITEBYTECODE": "1",
              "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "TOKENIZERS_PARALLELISM": "false"}
    results, ok, compiled_only = [], True, False
    try:
        stdlib_mods = sorted(p for p in (root / "hayfind").rglob("*.py") if p.stem not in VENV_MODULES)
        stdlib_mods += sorted(p for p in tests.glob("*.py") if not p.name.startswith("test_v_"))
        env = dict(os.environ, **common)
        env.pop("HAYFIND_PROFILE", None)
        # Isolated (-I -B: no PYTHON* variable, user site-packages or working folder on sys.path), with a bytecode
        # folder of its own inside base, since py_compile writes bytecode even under -B.
        r = subprocess.run(["/usr/bin/python3", "-I", "-B", "-X", "pycache_prefix=%s" % pyc, "-c",
                            "import py_compile, sys\nbad = 0\nfor f in sys.argv[1:]:\n"
                            "    try:\n        py_compile.compile(f, doraise=True)\n"
                            "    except py_compile.PyCompileError as e:\n        bad += 1; print(e.msg)\n"
                            "sys.exit(1 if bad else 0)"] + [str(p) for p in stdlib_mods],
                           capture_output=True, text=True, env=env, cwd=str(root))
        results.append(("py_compile (/usr/bin/python3, %d modules)" % len(stdlib_mods), r.returncode == 0,
                        (r.stdout + r.stderr).strip()))
        ok &= r.returncode == 0
        plans = [("/usr/bin/python3", p) for p in sorted(tests.glob("test_s_*.py"))]
        if not a.quick:
            vpy = venv_python()
            for p in sorted(tests.glob("test_v_*.py")):
                plans.append((str(vpy) if vpy.exists() else None, p))
        compiled_only = not plans
        if compiled_only:
            results.append(("no test files in %s: the modules were compiled only" % tests, True, ""))
        for py, test in plans:
            if py is None:
                results.append((test.name, False, "no venv at %s: run `hayfind setup --venv`" % venv_python()))
                ok = False
                continue
            env = dict(os.environ, **common)
            env.update(_tree(base))
            prof = Path(env["HAYFIND_HOME"]).parent / "profile.json"
            fd = os.open(str(prof), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(selftest_profile(tests, env, overlay), f, indent=1)
            env["HAYFIND_PROFILE"] = str(prof)
            env["PYTHONPATH"] = os.pathsep.join((str(root), str(tests)))
            t0 = time.time()
            try:
                r = subprocess.run([py, "-m", "unittest", test.stem], capture_output=True, text=True, env=env,
                                   cwd=str(tests), timeout=a.timeout)
                tail = [ln for ln in r.stderr.strip().splitlines() if ln.startswith(("Ran ", "OK", "FAILED"))]
                good = r.returncode == 0
                detail = " · ".join(tail) + " (%.0f s)" % (time.time() - t0)
                if not good:
                    detail += "\n" + r.stderr.strip()[-3000:]
            except subprocess.TimeoutExpired:
                good, detail = False, "timed out after %d s" % a.timeout
            results.append(("%s (%s)" % (test.name, "venv" if py != "/usr/bin/python3" else "stdlib"), good, detail))
            ok &= good
    finally:
        shutil.rmtree(str(base), ignore_errors=True)
    for name, good, detail in results:
        print("%s %s  %s" % ("✓" if good else "✗", name, detail if (detail and (not good or "Ran" in detail)) else ""))
    if ok and compiled_only:
        print("selftest: compiled %d module%s; no tests in this install" % (len(stdlib_mods),
                                                                          "" if len(stdlib_mods) == 1 else "s"))
    else:
        print("selftest: %s" % ("PASSED" if ok else "FAILED"))
    return EXIT_OK if ok else 1

# ------------------------------------------------------------------ the rest

def cmd_server(a):
    from hayfind import client
    if a.action == "start":
        try:
            r = client.request("ping")
        except client.ServerError as e:
            return die(EXIT_SERVER, str(e))
        print(json.dumps(r, ensure_ascii=False))
        return EXIT_OK if r.get("ok") else EXIT_SERVER
    if a.action == "stop":
        if client.use_launchd():
            info = client.agent_info() or {}
            if info.get("state") != "running":
                print("server: not running (launchd agent idle)")
                return EXIT_OK
        try:
            r = client.request("shutdown", timeout_s=30, spawn=False)
        except client.ServerError:
            print("server: not running")
            return EXIT_OK
        print("server: asked to exit")
        return EXIT_OK
    # status
    out = {"launchd": client.agent_info() if client.use_launchd() else None}
    if not client.use_launchd() or (out["launchd"] or {}).get("state") == "running":
        try:
            out["server"] = client.request("status", timeout_s=10, spawn=False)
        except client.ServerError as e:
            out["server"] = {"ok": False, "error": str(e)}
    print(json.dumps(out, ensure_ascii=False, indent=1))
    return EXIT_OK


def _flock_free(path):
    try:
        fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o600)
    except OSError:
        return True
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError as e:
        return e.errno not in (errno.EWOULDBLOCK, errno.EAGAIN)
    finally:
        os.close(fd)


def cmd_gpu(a):
    if a.action == "owner":
        o = cmd_search.gpu_holder()
        print(json.dumps(o) if o else "free")
        return EXIT_OK
    try:
        from hayfind import gpu as gpu_lock
        return EXIT_OK if gpu_lock.wait_free(a.timeout) else 1
    except ImportError:
        pass
    t0 = time.time()
    while not _flock_free(C.GPU.lock):
        if a.timeout is not None and time.time() - t0 > a.timeout:
            return 1
        time.sleep(5)
    return EXIT_OK


def cmd_wait_ac(a):
    try:
        dl = C.parse_deadline(a.deadline)
    except ValueError as e:
        return die(EXIT_USAGE, str(e))
    return EXIT_OK if C.wait_ac("wait-ac", dl) else 1


def cmd_deploy(a):
    """deploy.sh, asked to record the package's git commit (a terminal run; the jobs never ask)."""
    return subprocess.call(["/bin/bash", str(LIBEXEC / "deploy.sh")], env=dict(os.environ, _HAYFIND_DEPLOY_GIT="1"))


def prune(dirpath, older_than_s, pattern="*", keep=()):
    n = 0
    if not dirpath.is_dir():
        return 0
    cut = time.time() - older_than_s
    for p in dirpath.glob(pattern):
        if p.name in keep:
            continue
        try:
            if p.lstat().st_mtime >= cut:
                continue
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(str(p))
            else:
                p.unlink()
            n += 1
        except OSError:
            continue
    return n


def cmd_gc(a):
    rc = 0
    py = venv_python()
    if py.exists():
        env = dict(os.environ, HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
        rc = subprocess.call([str(py), "-I", "-B", str(code_file("hayfind-run")), "embed", "gc"], cwd=str(Path.home()),
                             env=env)
    st = prune(C.P.staging, 6 * 3600)                 # a run deletes its own; a leftover means a crash
    lg = prune(C.P.logs, 60 * 86400, "*.log") + prune(C.P.logs, 60 * 86400, "*.jsonl")
    print("gc: embed gc exit %d · %d staging leftovers · %d old logs removed" % (rc, st, lg))
    return EXIT_OK if rc == 0 else 1


def cmd_calibrate(a):
    """Measure the reword threshold from a model benchmark's files, which the caller names: --queries (the main
    model's cached query vectors, as searchlog.calibrate reads them) and --reword (each question with its
    rewrite). No folder is assumed, so without both it says so in one line and the default threshold stands
    (exit 0). --write keeps the threshold in the state folder's state/, and only `hayfind setup` makes the state
    folder: without one it refuses (exit 3), as a search does, and makes nothing."""
    from hayfind import searchlog
    if not a.queries or not a.reword:
        print("calibrate-reword: name both files, --queries (the benchmark's cached query vectors) and --reword "
              "(its question rewrites); the %.2f default stands" % C.REWORD_SIM_DEFAULT)
        return EXIT_OK
    q, rw = Path(a.queries).expanduser(), Path(a.reword).expanduser()
    if not q.is_file() or not rw.is_file():
        print("calibrate-reword: the model benchmark's cached files are missing (%s, %s); the %.2f default stands"
              % (q, rw, C.REWORD_SIM_DEFAULT))
        return EXIT_OK
    try:
        res = searchlog.calibrate(q, rw)
    except ValueError as e:
        return die(1, "calibrate-reword: %s" % e)
    if a.write:
        if not C.HOME.is_dir():      # only `hayfind setup` makes the state folder
            return die(EXIT_NO_INDEX, "%s doesn't exist: `hayfind setup` creates it, with its Time Machine "
                                      "exclusion" % C.HOME)
        searchlog.write_calibration(res)
    print("reword threshold %.2f: %.0f%% of %d question↔rewrite pairs reach it, %.2f%% of %d random pairs%s"
          % (res["threshold"], 100 * res["rewrite_pass"], res["n_pairs"], 100 * res["random_pass"], res["n_random"],
             " · written to state/%s" % searchlog.CALIBRATION if a.write else " (not written: --write)"))
    return EXIT_OK


def cmd_record_run(a):
    """job_steps.sh's runs row (kind job)."""
    try:
        stats = json.loads(a.stats or "{}")
    except ValueError:
        return die(EXIT_USAGE, "--stats takes JSON")
    try:
        db = C.open_index()
    except FileNotFoundError as e:
        return die(EXIT_NO_INDEX, str(e))
    except schema.SchemaError as e:
        return die(EXIT_REFUSED, "record-run refused: %s" % " ".join(str(e).split()))
    try:
        with db:
            db.execute("INSERT OR REPLACE INTO runs(run_id, kind, started, ended, ok, stats) VALUES (?, ?, ?, ?, ?, ?)",
                       (a.run_id, a.kind, a.started, a.ended or C.now_iso(), a.ok, json.dumps(stats)))
    finally:
        db.close()
    return EXIT_OK


def cmd_jobmeta(a):
    """job_steps.sh's once-a-day stamps in index.db meta."""
    try:
        db = C.open_index(readonly=(a.action == "get"))
    except FileNotFoundError:
        return 1 if a.action == "get" else die(EXIT_NO_INDEX, "no index yet")
    except schema.SchemaError as e:
        return die(EXIT_REFUSED, "jobmeta refused: %s" % " ".join(str(e).split()))
    try:
        if a.action == "get":
            v = C.meta_get(db, a.key)
            if v is not None:
                print(v)
            return EXIT_OK
        with db:
            C.meta_set(db, a.key, a.value or "")
        return EXIT_OK
    finally:
        db.close()

# ------------------------------------------------------------------ the subcommands


def register(sub):
    s = sub.add_parser("selftest")
    s.add_argument("--quick", action="store_true", help="stdlib tests only")
    s.add_argument("--engine", help=argparse.SUPPRESS)
    s.add_argument("--timeout", type=int, default=1800, help=argparse.SUPPRESS)

    for name in ("collect", "pages", "embed", "report", "replay"):
        s = sub.add_parser(name, add_help=False)
        s.add_argument("rest", nargs=argparse.REMAINDER)

    s = sub.add_parser("server")
    s.add_argument("action", choices=("start", "stop", "status"))
    s = sub.add_parser("gpu")
    s.add_argument("action", choices=("owner", "wait-free"))
    s.add_argument("--timeout", type=float)
    s = sub.add_parser("wait-ac")
    s.add_argument("--deadline")
    sub.add_parser("deploy")
    sub.add_parser("gc")
    s = sub.add_parser("calibrate-reword")
    s.add_argument("--write", action="store_true")
    s.add_argument("--queries")
    s.add_argument("--reword")
    s = sub.add_parser("record-run")
    s.add_argument("--run-id", required=True)
    s.add_argument("--kind", required=True, choices=tuple(C.STAT_KEYS))
    s.add_argument("--started", required=True)
    s.add_argument("--ended")
    s.add_argument("--ok", type=int, required=True, choices=(0, 1))
    s.add_argument("--stats")
    s = sub.add_parser("jobmeta")
    s.add_argument("action", choices=("get", "set"))
    s.add_argument("key")
    s.add_argument("value", nargs="?")
    return {"selftest": cmd_selftest, "server": cmd_server, "gpu": cmd_gpu, "wait-ac": cmd_wait_ac,
            "deploy": cmd_deploy, "gc": cmd_gc, "calibrate-reword": cmd_calibrate, "record-run": cmd_record_run,
            "jobmeta": cmd_jobmeta}
