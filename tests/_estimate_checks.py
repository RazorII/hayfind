"""_estimate_checks.py: hayfind.estimate, the count of the files in the chosen folders and the measured sample.
test_s_estimate (/usr/bin/python3) and test_v_estimate (the venv) both run them, each on its own interpreter.

What they hold the module to:
  * the counter: the numbers of an invented tree with left-out rows, a marker file, folders on the deny list, a package
    and files that aren't downloaded; it opens no file; a folder that can't be listed has a state and no number;
  * the sampler opens files in ticked folders only and never one in a place on the deny list, by whatever spelling or
    link, and its temporary folder is gone after success, an error, Ctrl-C, the time limit and a killed caller; one
    that both programs' end left behind goes with the next sample, setup or job;
  * the estimate gives no time before a sample has been taken, and says why;
  * the one-shot job: who started it decides what it looks at, and for an app that is no place macOS asks about, by no
    link either; its plist, its file (0600, no file's name), its time limit, and that it goes away by itself;
  * setup: what it prints before the first index, where no folder's name can fake a line.

The sampler's child is this file (--child), with a stand-in for the model and an audit hook that writes down everything
it opens or lists. Every name and path here is invented, and nothing runs on the account's own home.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import plistlib
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import types
import unicodedata
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = "/System/Volumes/Data"
E_ACUTE = chr(0xe9)
TEXT = "Invented words about a garden with apples and pears. " * 8
WAIT_S = 60
O_EVTONLY = 0x8000
STUBBORN = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print(1, flush=True); time.sleep(600)"


def child(mode, log):
    """The sampler's child with a stand-in model. `log` gets a line of JSON per opened or listed path."""
    f = os.open(log, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)

    def note(kind, what):                                # no buffer, whose lock a thread stopped in here would keep
        os.write(f, (json.dumps([kind, what]) + "\n").encode("utf-8"))

    def hook(event, args):
        if event in ("open", "os.scandir", "os.listdir") and args and isinstance(args[0], (str, bytes)):
            if event == "open" and isinstance(args[2], int) and args[2] & O_EVTONLY:
                event = "looked"                         # asks for a name as the disk holds it, and can't read
            note(event, os.fsdecode(args[0]))
    note("pid", os.getpid())
    from _harness import SRC as _src, stub_module                              # noqa: F401  (puts the package on sys.path)
    from hayfind import common as C

    class Emb(object):
        def encode_docs(self, texts):
            if mode == "stubborn":                       # a converter that doesn't listen to SIGTERM
                p = subprocess.Popen([sys.executable, "-c", STUBBORN], stdout=subprocess.PIPE)
                p.stdout.readline()
                note("converter", p.pid)
            note("embed", len(texts))
            if mode == "error":
                raise OSError("invented")
            while mode in ("hang", "stubborn", "stuck") or mode in ("ends", "writes") and not removing:
                time.sleep(0.05)
            while mode == "writes":                      # it would write into the folder again
                note("went on", 1)
                time.sleep(0.05)
            time.sleep(0.001)

        def unload(self):
            note("unload", 1)
    removing = []                                        # "ends": the work is over once the folder is being removed;
    #                                                      "writes": it goes on then
    M = types.ModuleType("hayfind.models")
    M.exact_only = lambda: mode == "exact"
    M.resolve_key = lambda key: "invented"
    M.model_tag = lambda key: "invented@00000000"
    M.fake_models = lambda: mode != "no-weights"
    M.weights_present = lambda key: (False, "none")
    M.load_embedder = lambda key: Emb()
    M.sanity = lambda emb: (True, [])
    M.mps_flush = lambda: None
    with stub_module("hayfind.models", M):
        from hayfind import estimate as E, redact as X
        note("gpu", str(C.GPU_DIR))
        note("home", str(C.HOME))
        if mode == "no-scan":
            def broken(docs, staging):
                raise X.SecretScanError("invented")
            X.redact_docs = broken
        if mode == "talks":
            sys.stderr.write("invented words about a.md\n")
        if mode == "stuck":
            E.END_LIMIT_S = 2
            E.shutil = types.SimpleNamespace(rmtree=lambda *a, **k: time.sleep(600))
        if mode in ("ends", "writes"):
            rmtree = E.shutil.rmtree

            def slowly(*a, **k):
                time.sleep(0.5)
                removing.append(1)
                time.sleep(1.5)
                rmtree(*a, **k)
            E.shutil = types.SimpleNamespace(rmtree=slowly)
        pick = E._pick

        def picked(*a):
            import ctypes
            note("policy", ctypes.CDLL(None).getiopolicy_np(C.IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES,
                                                            C.IOPOL_SCOPE_PROCESS))
            return 1 / 0 if mode == "crash" else pick(*a)
        E._pick = picked
        sys.addaudithook(hook)
        return E.main(["sample"])


def parent(profile, folders, mode, log):
    """A caller of its own for the checks that end it from outside."""
    from _harness import SRC as _src                                           # noqa: F401
    from hayfind import config, estimate as E
    signal.signal(signal.SIGINT, signal.default_int_handler)     # a suite started in the background has it ignored
    prof = config.Profile(dict(json.loads(profile), locations=[{"path": f, "index": True} for f in json.loads(folders)]))
    with mock.patch.object(E, "sample_argv", lambda env: child_argv(mode, log)):
        print(json.dumps(E.take_sample(E.count(json.loads(folders), prof), prof)))
    return 0


def child_argv(mode, log):
    return [sys.executable, "-B", os.path.join(HERE, "_estimate_checks.py"), "--child", mode, log]


if __name__ == "__main__":
    sys.path.insert(0, HERE)
    sys.exit(child(*sys.argv[2:]) if sys.argv[1] == "--child" else parent(*sys.argv[2:]))

from _harness import LIBEXEC, SRC                                              # noqa: E402
from hayfind import common as C, config, denylist, estimate as E, guard, labels, locations as L   # noqa: E402
from hayfind import setup as S            # noqa: E402

LAUNCHCTL = r'''#!/bin/bash
echo "$*" >> "$CALLS_DIR/launchctl.txt"
name="${2##*/}"
case "$1" in
  print) [ -e "$CALLS_DIR/loaded-$name" ] || exit 113
         echo "state = $(/bin/cat "$CALLS_DIR/loaded-$name")"
         /usr/bin/grep -q running "$CALLS_DIR/loaded-$name" && ! /usr/bin/grep -q "not running" "$CALLS_DIR/loaded-$name" && echo "pid = 4242"
         exit 0 ;;
  bootout) /bin/rm -f "$CALLS_DIR/loaded-$name"; exit 0 ;;
  bootstrap) [ -z "${STUB_BOOTSTRAP_RC:-}" ] || exit "$STUB_BOOTSTRAP_RC"
             echo "not running" > "$CALLS_DIR/loaded-$(/usr/bin/basename "$3" .plist)"; exit 0 ;;
esac
'''


class World(object):
    """A home folder, a state folder and a temp folder of their own, and the environment that names them."""

    def __init__(self, case):
        self.case = case
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="hf-est-", dir="/tmp"))
        case.addCleanup(self.away)
        self.home = os.path.join(self.root, "h")
        self.state = os.path.join(self.home, ".hayfind")
        self.tmp = os.path.join(self.root, "tmp")
        self.calls = os.path.join(self.root, "calls")
        self.log = os.path.join(self.root, "opened.txt")
        for d in (self.home, self.state, self.tmp, self.calls):
            os.mkdir(d, 0o700)
        self.launchctl = os.path.join(self.root, "lc-stand-in")
        with open(self.launchctl, "w") as f:
            f.write(LAUNCHCTL)
        os.chmod(self.launchctl, 0o755)
        env = {k: v for k, v in os.environ.items() if "HAYFIND" not in k or "HAYFIND_TEST" in k}
        env.update(HOME=self.home, HAYFIND_HOME=self.state, HAYFIND_PROFILE=os.path.join(self.state, "profile.json"),
                   HAYFIND_FAKE_MODELS="1", HAYFIND_NO_LAUNCHD="1", TMPDIR=self.tmp, CALLS_DIR=self.calls,
                   _HAYFIND_LAUNCHCTL=self.launchctl, PYTHONDONTWRITEBYTECODE="1")
        self.data = dict(config.defaults(), contract_version=2, locations=[])
        self.data.pop("roots", None)
        for p in (mock.patch.dict(os.environ, env, clear=True), mock.patch.object(tempfile, "tempdir", self.tmp)):
            p.start()
            case.addCleanup(p.stop)
        self.save()
        # The guard takes the home folder when it is imported: this one stands beside it, as in the guard's own tests.
        for name, v in (("HOME_DIR", self.home), ("CRED_PATHS", guard.CRED_PATHS + guard.deny_paths(self.home)),
                        ("SAFARI", self.at(*denylist.SAFARI_DIR[2:].split("/")))):
            p = mock.patch.object(guard, name, v)
            p.start()
            case.addCleanup(p.stop)
        guard._KEPT.clear()
        case.addCleanup(guard._KEPT.clear)

    def away(self):
        for d, ds, _fs in os.walk(self.root):            # a folder nobody may list is only named by the one above it
            for x in ds:
                if not os.path.islink(os.path.join(d, x)):
                    os.chmod(os.path.join(d, x), 0o700)
        shutil.rmtree(self.root, True)

    def put(self, *names, **kw):
        out = []
        for n in names:
            p = os.path.join(self.home, n)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8") as f:
                f.write(kw.get("text", TEXT))
            out.append(p)
        return out[0]

    def at(self, *parts):
        return os.path.join(self.home, *parts)

    @property
    def profile(self):
        return config.Profile(self.data)

    def save(self):
        if self.data.get("locations") is not None:       # hayfind writes this list itself
            self.data["id_roots"] = [r["path"] for r in self.data["locations"] if r["index"]]
        with open(os.environ["HAYFIND_PROFILE"], "w", encoding="utf-8") as f:
            json.dump(self.data, f)

    def count(self, *folders, **kw):
        return E.count(list(folders), kw.pop("profile", self.profile), **kw)

    def sample(self, counts, mode="ok", listed=True, **kw):
        """A sample of `counts` with a profile that has its ticked folders too (each a profile can have: not one place
        under two spellings, say), or (`listed` False) with the profile as it is."""
        data = dict(self.data, locations=list(self.data["locations"]))
        for f in counts["folders"] if listed else ():
            row = {"path": f["path"], "index": True}
            if f["ticked"] and f["path"] not in [r["path"] for r in data["locations"]]:
                with contextlib.suppress(ValueError):
                    E._settings(data["locations"] + [row], self.profile, None)
                    data["locations"].append(row)
        with mock.patch.object(E, "sample_argv", lambda env: child_argv(mode, self.log)):
            return E.take_sample(counts, config.Profile(data), **kw)

    def noted(self, *kinds):
        with open(self.log, encoding="utf-8") as f:
            return [v for k, v in map(json.loads, f) if k in kinds]

    def opened(self):
        """What the child opened or listed below the home folder, as the disk spells it."""
        got = {os.path.realpath(p) for p in self.noted("open", "os.scandir", "os.listdir")}
        return {p[len(DATA):] if p.startswith(DATA) else p for p in got if (self.home + "/") in p + "/"}


@contextlib.contextmanager
def evicted(*paths):
    """The files and folders at `paths` look as macOS shows ones that lie only in iCloud."""
    inodes = {os.stat(p).st_ino for p in paths}
    was = C.is_dataless
    with mock.patch.object(C, "is_dataless", lambda st: was(st) or st.st_ino in inodes):
        yield


@contextlib.contextmanager
def opens():
    """Every path this process opens, by os.open, open() or io.open."""
    got, was, was_open = [], os.open, io.open

    def one(p, flags, *a, **k):
        if not flags & O_EVTONLY:                        # hayfind.locations asks for a name so: it can't read
            got.append(p)
        return was(p, flags, *a, **k)

    def two(p, *a, **k):
        got.append(p)
        return was_open(p, *a, **k)
    with mock.patch.object(os, "open", one), mock.patch.object(io, "open", two), mock.patch("builtins.open", two):
        yield got


class CountChecks(object):
    def setUp(self):
        self.w = World(self)

    def test_the_numbers_of_a_tree(self):
        w = self.w
        w.put("Docs/a.md", "Docs/b.txt", "Docs/sub/c.html", "Docs/pic.png", "Docs/.hidden.md", "Docs/sub/away.md")
        w.put("Docs/Private/p.md", "Docs/Marked/m.md", "Docs/Tool.app/Contents/readme.md", "Docs/node_modules/n.md")
        w.put("Docs/Local Storage/s.md")
        w.put("Docs/Marked/" + w.data["exclude"]["marker_file"], text="")
        w.data["locations"] = [{"path": w.at("Docs", "Private"), "index": False}]
        with evicted(w.at("Docs/sub/away.md")):
            got = w.count(w.at("Docs"))
        f = got["folders"][0]
        self.assertEqual((f["state"], f["documents"], f["not_downloaded"], f["too_big"]), (E.COUNTED, 4, 1, 0), f)
        self.assertEqual(f["files"], 5, f)               # with the picture, without the hidden one
        self.assertEqual({k: v[0] for k, v in f["kinds"].items()}, {"md": 1, "txt": 1, "html": 1})
        self.assertEqual(f["kinds"]["md"][1], len(TEXT))
        self.assertIsNone(E.said(f))
        self.assertEqual((got["total"]["documents"], got["total"]["counted"], got["total"]["not_counted"]), (4, 1, 0))

    def test_the_kinds_with_a_reader_of_their_own(self):
        """A package is one file, and nothing in it is another; a folder that only has such a name is a folder. No file
        is opened for it."""
        w = self.w
        w.put("Docs/a.csv", "Docs/b.xlsx", "Docs/c.pptx", "Docs/d.zip", "Docs/e.xyz", "Docs/~$b.xlsx")
        w.put("Docs/f.rtfd/TXT.rtf", "Docs/f.rtfd/more.md", "Docs/g.rtfd/plain.md")
        with opens() as got:
            f = w.count(w.at("Docs"))["folders"][0]
        self.assertEqual([p for p in got if str(p).startswith(w.at("Docs"))
                          and not os.path.isdir(str(p))], [])
        self.assertEqual({k: v[0] for k, v in f["kinds"].items()},
                         {"csv": 1, "sheet": 1, "slides": 1, "office": 1, "md": 1, "archive": 1})
        self.assertEqual(f["documents"], 6)

    def test_a_package_is_told_by_its_names_alone(self):
        from hayfind.readers import files
        self.w.put("Docs/a.pages/index.xml")
        with mock.patch.object(files, "_says_iwork", side_effect=AssertionError("it looked into the file")):
            self.assertTrue(files.holds_text(self.w.at("Docs/a.pages"), None, look=False))

    def test_every_kind_has_a_name_for_an_app(self):
        from hayfind import facts
        self.assertEqual({k for k, _name in facts._KINDS}, set(E.KINDS))
        self.assertEqual(facts._kinds_said({"txt": 3, "old_sheet": 1, "sheet": 2, "eml": 0, "archive": 1}),
                         "3 text, 3 spreadsheets, 1 archive")

    def test_what_the_suggestions_go_by(self):
        """Installers and photos by their names, and the git repositories a folder is or holds."""
        w = self.w
        w.put("Docs/a.md", "Docs/b.DMG", "Docs/c.pkg", "Docs/sub/d.dmg", "Docs/.e.dmg", "Docs/f.zip", "Docs/g.JPG",
              "Docs/sub/h.heic", "Docs/i.svg", "Docs/j.PY", "Docs/k.min.js", "Docs/py", "Docs/l.csv")
        # one repository, one inside it, one beside, and a .git that is a file
        w.put("Docs/one/.git/HEAD", "Docs/one/README.md", "Docs/one/src/deep/x.md", "Docs/one/lib/.git/HEAD",
              "Docs/one/lib/y.md", "Docs/Caf%s/.git/HEAD" % E_ACUTE, "Docs/Caf%s/n/z.md" % E_ACUTE, "Docs/onemore/o.md",
              "Docs/tree/.git", "Docs/tree/t.md")
        plain = ("dmg", "pkg", "photos", "code", "repository", "repositories", "in_repositories")
        got = w.count(w.at("Docs"), w.at("Docs/one"), w.at("Docs/one/src"))["folders"]
        self.assertEqual([[f[k] for k in plain] for f in got], [[2, 1, 2, 2, False, 2, 4], [0, 0, 0, 0, True, 0, 3],
                                                                [0, 0, 0, 0, False, 0, 0]])
        self.assertEqual([f["documents"] for f in got], [9, 3, 1])         # f.zip and l.csv too
        os.symlink(w.at("Docs/one"), w.at("Linked"))
        os.mkdir(w.at("Shut"), 0)
        got = w.count(w.at("Linked"), w.at("Shut"))["folders"]
        self.assertEqual([[f[k] for k in plain] for f in got], [[0, 0, 0, 0, True, 0, 3], [None] * 7])

    def test_source_code_is_nothing_a_person_wrote_as_a_text(self):
        from hayfind.readers import files
        self.assertEqual(E.CODE & {x.lstrip(".") for x in files.KIND}, set())
        self.assertEqual(E.CODE & set("tex sty cls bib ipynb md rmd html json xml yaml yml csv toml svg txt log pages "
                                      "docx png m4a".split()), set())
        self.assertLessEqual(set("py js ts c h swift sh sql css".split()), E.CODE)

    def test_the_names_left_out_are_noted(self):
        """Those for everywhere, those of a folder above and its own: a number says nothing once they change."""
        w = self.w
        w.put("Docs/In/a.md")
        w.data["exclude"] = {"patterns": ["*.bak"]}
        rows = w.data["locations"] = [{"path": "~/Docs", "index": True, "skip": ["x*"]},
                                      {"path": "~/Docs/In", "index": True, "skip": ["*.log"]},
                                      {"path": "~/Gone", "index": True}]
        f = w.count(*rows)["folders"]
        self.assertEqual([sorted(x.get("names", "-")) for x in f], [["*.bak", "x*"], ["*.bak", "*.log", "x*"], ["-"]])

    def test_a_link_has_the_names_of_where_it_leads(self):
        """Into another folder of the list, out of all of them, below a left-out one, or to a left-out one. The rules
        that go by what an index run found say the same, and they look at nothing."""
        w = self.w
        w.put("Real/in/a.md", "Docs/b.md", "Else/c.md", "Left/in/d.md", "Shut/e.md")
        for name, to in (("Link", "Real/in"), ("Docs/Away", "Else"), ("Docs/Below", "Left/in"), ("Docs/Same", "Shut")):
            os.symlink(w.at(to), w.at(name))
        w.data["exclude"] = {"patterns": ["*.bak"]}
        rows = w.data["locations"] = [{"path": "~/Real", "index": True, "skip": ["r-*"]},
                                      {"path": "~/Docs", "index": True, "skip": ["d-*"]},
                                      {"path": "~/Left", "index": False, "skip": ["l-*"]},
                                      {"path": "~/Shut", "index": False}] + [
            {"path": "~/" + p, "index": True, "skip": ["o-*"]} for p in ("Link", "Docs/Away", "Docs/Below", "Docs/Same")]
        w.save()
        names = {"~/Real": ["*.bak", "r-*"], "~/Docs": ["*.bak", "d-*"], "~/Link": ["*.bak", "o-*", "r-*"],
                 "~/Docs/Away": ["*.bak", "o-*"], "~/Docs/Below": ["*.bak", "o-*"]}
        got = {f["path"]: f for f in w.count(*[r for r in rows if r["index"]])["folders"]}
        self.assertEqual({p: sorted(f["names"]) for p, f in got.items() if "names" in f}, names)
        self.assertEqual((got["~/Docs/Same"]["state"], got["~/Docs/Below"]["state"]), (E.LEFT_OUT, E.COUNTED))
        s = L.settings(w.profile.get, None)
        run = L.Rules(s)
        told = L.Rules(s, disk=False, leads=run.leads())

        def no(*a, **k):
            raise AssertionError("looked at %r" % (a,))
        with contextlib.ExitStack() as shut:
            for name in ("stat", "lstat", "readlink", "scandir", "listdir", "open"):
                shut.enter_context(mock.patch.object(os, name, no))
            said = {p: sorted(E.names_at(told, config.expand(p))) for p in got}
        self.assertEqual({p: said[p] for p in names}, names)
        self.assertEqual({p: sorted(E.names_at(run, config.expand(p))) for p in got}, said)
        self.assertIs(told.read(config.expand("~/Docs/Same"), is_dir=True).yes, False)

    def test_counting_opens_nothing_and_leaves_no_trace(self):
        w = self.w
        w.put("Docs/a.md", "Docs/b.pdf", "Docs/sub/c.html")
        os.symlink(w.at("Docs/a.md"), w.at("Docs/link.md"))
        shut = w.at("Docs/shut")
        os.mkdir(shut, 0)
        logged = []
        with opens() as got, mock.patch.object(C, "log_event", lambda *a, **k: logged.append(a)):
            f = w.count(w.at("Docs"))["folders"][0]
        self.assertEqual((f["documents"], f["folders_unread"]), (4, 1))   # a link has a name of its own in the index
        self.assertEqual([p for p in got if str(p).startswith(w.at("Docs"))], [])
        self.assertEqual(logged, [])
        self.assertEqual(os.listdir(w.state), ["profile.json"])

    def test_a_folder_that_cant_be_listed_has_no_number(self):
        w = self.w
        w.put("Docs/a.md", "Shut/b.md")
        os.chmod(w.at("Shut"), 0)
        got = w.count(w.at("Docs"), w.at("Shut"))
        f = got["folders"][1]
        self.assertEqual(f["state"], E.NOT_ALLOWED)
        self.assertEqual([f[k] for k in E.NUMBERS], [None] * len(E.NUMBERS))
        self.assertEqual(E.said(f), "not counted: macOS didn't allow it")
        self.assertEqual((got["total"]["documents"], got["total"]["not_counted"]), (1, 1))
        alone = w.count(w.at("Shut"))
        self.assertIsNone(alone["total"]["documents"])
        self.assertEqual(E.estimate(alone)["why"], "not_counted")
        self.assertIsNone(E.estimate(f)["pieces"])
        w.put("Half/in/c.md")                            # nothing seen, and one folder in it can't be looked into
        os.chmod(w.at("Half/in"), 0)
        half = w.count(w.at("Half"))["folders"][0]
        self.assertEqual((half["state"], half["documents"]), (E.CANT_TELL, None))

    def test_the_listing_macos_refuses_is_not_allowed(self):
        w = self.w
        w.put("Docs/a.md")
        was = os.scandir

        def no(p="."):
            if os.path.realpath(str(p)) == w.at("Docs"):
                raise PermissionError(1, "Operation not permitted", p)
            return was(p)
        with mock.patch.object(os, "scandir", no):
            self.assertEqual(w.count(w.at("Docs"))["folders"][0]["state"], E.NOT_ALLOWED)

    def test_the_other_states(self):
        w = self.w
        w.put("Docs/a.md", "Marked/a.md", "file.md", "Cloud/a.md", ".ssh/a.md")
        w.put("Marked/" + w.data["exclude"]["marker_file"], text="")
        asked = [("Docs", E.COUNTED), ("Marked", E.LEFT_OUT), ("file.md", E.NO_FOLDER), ("Gone", E.MISSING),
                 (".ssh", E.REFUSED), (".SSH", E.REFUSED), (".hayfind", E.REFUSED), ("Cloud", E.NOT_DOWNLOADED)]
        with evicted(w.at("Cloud")):
            got = w.count(*[w.at(n) for n, _s in asked])["folders"]
        self.assertEqual([(os.path.basename(f["path"]), f["state"]) for f in got], asked)
        for f in got[1:]:
            self.assertIsNone(f["documents"])
            self.assertTrue(E.said(f).startswith("not counted"))
        self.assertEqual(sorted(set(E.STATES) - set(E.SAID)), [E.COUNTED])

    def test_no_0_where_something_was_not_seen(self):
        w = self.w
        w.put("Cloud/a/1.md", "Pics/p.png", "Pics/in/1.md", "Half/x.md", "Half/in/1.md", "None/p.png")
        for n in ("Pics/in", "Half/in"):
            os.chmod(w.at(n), 0)
        with evicted(w.at("Cloud/a")):
            got = w.count(*[w.at(n) for n in ("Cloud", "Pics", "Half", "None")])
        self.assertEqual([(f["state"], f["documents"], f["folders_unread"]) for f in got["folders"]],
                         [(E.NOT_DOWNLOADED, None, None), (E.CANT_TELL, None, None), (E.COUNTED, 1, 1),
                          (E.COUNTED, 0, 0)])
        self.assertEqual((got["total"]["documents"], got["total"]["not_counted"]), (1, 2))

    def test_what_the_rules_leave_out_is_not_opened(self):
        w, listed, was = self.w, [], os.scandir
        w.put("Library/Safari/a.md", ".aws/a.md", "Out/a.md")
        w.data["exclude"]["paths"] = [w.at("Out")]

        def one(p="."):
            listed.append(p)
            return was(p)
        with mock.patch.object(os, "scandir", one):
            got = w.count(w.at("Library/Safari"), w.at(".aws"), w.at("Out"))["folders"]
        self.assertEqual([f["state"] for f in got], [E.REFUSED, E.REFUSED, E.LEFT_OUT])
        self.assertEqual(E.said(got[0]), "not counted: hayfind never reads this folder")
        self.assertEqual(listed, [])

    def test_it_says_what_is_indexed_now(self):
        w = self.w
        w.put("Docs/In/a.md", "Docs/Out/a.md", "Other/a.md")
        w.data["locations"] = [{"path": "~/Docs", "index": True}, {"path": "~/Docs/Out", "index": False}]
        w.save()
        got = w.count("~/Docs", w.at("docs/In"), "~/Docs/Out", "~/Other", {"path": "~", "index": False}, "~/Gone")
        self.assertEqual([f["indexed"] for f in got["folders"]], [True, True, False, False, False, False])
        w.data.pop("locations")
        w.data.pop("id_roots")
        w.data.update(contract_version=1, roots=["~/Docs"])
        w.data["exclude"]["paths"] = ["~/Docs/Out"]
        self.assertEqual([f["indexed"] for f in w.count("~/Docs", "~/Docs/In", "~/Docs/Out", "~/Other")["folders"]],
                         [True, True, False, False])

    def test_no_listing_without_the_no_download_setting(self):
        w = self.w
        w.put("Docs/a.md")
        with mock.patch.object(C, "downloads_off", side_effect=RuntimeError("no")), \
                mock.patch.object(os, "scandir", side_effect=AssertionError("listed")):
            self.assertEqual(w.count(w.at("Docs"))["folders"][0]["state"], E.CANT_TELL)

    def test_the_no_download_setting_is_put_back(self):
        import ctypes
        libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib")

        def now():
            return libc.getiopolicy_np(C.IOPOL_TYPE_VFS_MATERIALIZE_DATALESS_FILES, C.IOPOL_SCOPE_PROCESS)
        was, seen = now(), []
        self.w.put("Docs/a.md")
        real = E._count_one
        with mock.patch.object(E, "_count_one", lambda *a: seen.append(now()) or real(*a)):
            self.w.count(self.w.at("Docs"))
        self.assertEqual((now(), seen), (was, [C.IOPOL_OFF]))

    def test_a_first_setup_has_no_profile_file_yet(self):
        w = self.w
        w.put("Docs/a.md")
        os.unlink(w.state + "/profile.json")
        with mock.patch.dict(os.environ, {"HOME": w.home}):
            os.environ.pop("HAYFIND_PROFILE", None)
            got = E.count([w.at("Docs")])["folders"][0]
        self.assertEqual((got["state"], got["documents"]), (E.COUNTED, 1))

    def test_a_link_is_noted_and_its_target_never(self):
        w = self.w
        w.put("Real/a.md", "Docs/b.md", ".ssh/c.md")
        os.symlink(w.at("Real"), w.at("Linked"))
        os.symlink(w.at(".ssh"), w.at("Innocent"))
        os.makedirs(w.at("Up"))
        os.symlink(w.at("Real"), w.at("Up/In"))
        got = w.count(w.at("Docs"), w.at("Linked"), w.at("Innocent"), w.at("Up/In"))["folders"]
        self.assertEqual([(f["state"], f["link"]) for f in got],
                         [(E.COUNTED, False), (E.COUNTED, True), (E.REFUSED, None), (E.COUNTED, True)])
        self.assertEqual(got[1]["documents"], 1)
        self.assertNotIn("Real", json.dumps(got))
        self.assertNotIn(".ssh", json.dumps(got))

    def test_overlapping_folders_count_once_in_the_total(self):
        w = self.w
        w.put("Docs/a.md", "Docs/In/b.md", "Docs/Out/c.md", "Else/d.md")
        got = w.count(w.at("Docs"), w.at("Docs/In"), {"path": w.at("Docs/Out"), "index": False}, w.at("Else"),
                      {"path": w.at("Docs") + "/", "index": True})
        self.assertEqual([f["documents"] for f in got["folders"]], [2, 1, 1, 1, 2])
        self.assertEqual(got["total"]["documents"], 3)

    def test_rows_keep_what_they_bring_back_or_leave_out(self):
        w = self.w
        w.put("Docs/a.md", "Docs/Skip/b.md", "Docs/draft-c.md")
        w.data["exclude"]["patterns"] = ["draft-*"]
        self.assertEqual(w.count(w.at("Docs"))["folders"][0]["documents"], 2)
        w.data["exclude"]["paths"] = [w.at("Docs/Skip")]
        self.assertEqual(w.count(w.at("Docs"))["folders"][0]["documents"], 1)

    def test_a_row_that_only_leaves_out_names_counts_and_stops_nothing(self):
        w = self.w
        w.put("Docs/a.md", "Docs/In/b.md", "Docs/In/draft-c.md")
        w.data["locations"] = [{"path": w.at("Docs"), "index": True}, {"path": w.at("Docs/In"), "skip": ["draft-*"]}]
        counts = w.count(w.at("Docs"), profile=config.Profile(dict(w.data, id_roots=[w.at("Docs")])))
        self.assertEqual([(f["state"], f["documents"]) for f in counts["folders"]], [(E.COUNTED, 2)])
        got = E._sample_profile(counts, config.Profile(w.data), None, w.at("state"))
        self.assertEqual(got["id_roots"], [w.at("Docs")])
        self.assertIn({"path": w.at("Docs/In"), "skip": ["draft-*"]}, got["locations"])

    def test_a_broken_folder_doesnt_stop_the_others(self):
        w = self.w
        w.put("A/a.md", "B/b.md")
        real = E._settled

        def one(f, rules, env):
            if f["path"].endswith("/A"):
                raise ValueError("invented")
            return real(f, rules, env)
        with mock.patch.object(E, "_settled", one):
            got = w.count(w.at("A"), w.at("B"))["folders"]
        self.assertEqual([f["state"] for f in got], [E.CANT_TELL, E.COUNTED])
        got = w.count("Docs", "/.nofollow" + w.at("A"), w.at("B"))["folders"]          # no row a profile could hold
        self.assertEqual([f["state"] for f in got], [E.CANT_TELL, E.REFUSED, E.COUNTED])


SAMPLE = {"version": 1, "at": 0, "embeds": True, "model": "m@1", "chars_per_s": 1000.0, "pieces_per_s": 1.0,
          "load_s": 10.0, "why": None, "kinds": {
              "md": {"files": 10, "pieces": 20, "chars": 10000, "bytes": 10000, "no_text": 0, "failed": 0, "read_s": 1.0},
              "pdf": {"files": 5, "pieces": 50, "chars": 50000, "bytes": 999, "no_text": 2, "failed": 0, "read_s": 5.0}}}


class EstimateChecks(object):
    def entry(self, **kinds):
        n = sum(v[0] for v in kinds.values())
        return {"state": E.COUNTED, "documents": n, "kinds": {k: list(v) for k, v in kinds.items()}}

    def test_no_time_before_a_sample(self):
        for sample in (None, E._none("not_ready"), dict(SAMPLE, kinds={})):
            got = E.estimate(self.entry(md=(10, 100)), sample)
            self.assertEqual((got["documents"], got["pieces"], got["seconds"], got["why"]), (10, None, None, "no_sample"))

    def test_by_kind_weighted_by_the_counts(self):
        # 100 Markdown files, ten times the sample's bytes: 200 pieces, 100,000 characters, 10 s of reading.
        # 20 PDFs, four times the sample's: 200 pieces, 200,000 characters, 20 s.
        got = E.estimate(self.entry(md=(100, 100000), pdf=(20, 5)), SAMPLE)
        self.assertEqual((got["pieces"], got["seconds"], got["why"]), (400, 100 + 200 + 10 + 20 + 10.0, None))

    def test_what_isnt_known_has_no_time(self):
        md = self.entry(md=(100, 100000))
        self.assertEqual(E.estimate(md, SAMPLE, "other@2")["why"], "other_model")
        slow = E.estimate(md, dict(SAMPLE, chars_per_s=None, why="busy"))
        self.assertEqual((slow["pieces"], slow["seconds"], slow["why"]), (200, None, "no_speed"))
        self.assertEqual(E.estimate(self.entry(md=(90, 9), eml=(10, 9)), SAMPLE)["why"], "kind")
        self.assertIsNone(E.estimate(self.entry(md=(99, 9), eml=(1, 9)), SAMPLE)["why"])
        few = self.entry(md=(990, 1000000), html=(10, 99000000))         # few files, but nearly all of the text
        self.assertEqual(E.estimate(few, SAMPLE)["why"], "kind")
        self.assertIsNone(E.estimate(self.entry(md=(990, 1000000), html=(10, 9000)), SAMPLE)["why"])
        reading = E.estimate(md, dict(SAMPLE, embeds=False, chars_per_s=None, load_s=None))
        self.assertEqual(reading["seconds"], 10.0)
        self.assertEqual(E.estimate(self.entry(), SAMPLE)["seconds"], 0.0)

    def test_the_words(self):
        for s, want in ((5, "a minute"), (300, "5 minutes"), (1300, "20 minutes"), (3400, "an hour"), (9000,
                        "2 and a half hours"), (10800, "3 hours"), (50000, "14 hours")):
            self.assertEqual(E.time_words(s), want)
        self.assertEqual([E.about(n) for n in (7, 123, 12345, 987654)], ["7", "120", "12,000", "990,000"])

    def test_the_spread_covers_every_group(self):
        for n in range(1, 60):
            self.assertEqual(sorted(E._spread(n)), list(range(n)))
        self.assertEqual(E._spread(8)[:4], [0, 4, 2, 6])


class SampleChecks(object):
    def setUp(self):
        self.w = World(self)

    def gone(self):
        self.assertEqual([n for n in os.listdir(self.w.tmp) if n.startswith(E._TEMP_PREFIX)], [])

    def test_numbers_only_and_nothing_left(self):
        w = self.w
        w.put(*["Docs/zebra-%d.md" % i for i in range(40)])
        w.put("Docs/yak.txt")
        counts = w.count(w.at("Docs"))
        got = w.sample(counts)
        self.assertEqual((got["why"], got["kinds"]["md"]["files"], got["kinds"]["txt"]["files"]), (None, 30, 1), got)
        self.assertGreater(got["chars_per_s"], 0)
        self.assertGreaterEqual(got["kinds"]["md"]["pieces"], 30)
        said = json.dumps(got)
        for word in ("zebra", "yak", "garden", w.home):
            self.assertNotIn(word, said)
        self.gone()
        self.assertEqual(w.noted("gpu"), [w.state + "/run"])            # the real lock
        self.assertNotEqual(w.noted("home"), [w.state])                 # and nothing else that is real
        self.assertEqual(len(w.noted("unload")), 1)
        self.assertEqual(sorted(os.listdir(w.state)), ["profile.json", "run"])
        self.assertEqual([n for n in os.listdir(w.state + "/run") if "gpu" not in n], [])
        guess = E.estimate(counts, got)
        self.assertGreater(guess["seconds"], 0)

    def test_a_kind_with_a_reader_of_its_own_is_read_too(self):
        """In the suite's sandbox the wall can't be put up: it's tried then, and counts as failed."""
        w = self.w
        w.put("Docs/a.csv", "Docs/b.csv", text="Bed;Plant\nNorth;quincewort\n")
        w.put("Docs/c.md")
        got = w.sample(w.count(w.at("Docs")))["kinds"]
        self.assertEqual(got["csv"]["files"] + got["csv"]["failed"], 2, got)
        if got["csv"]["files"]:
            self.assertGreaterEqual(got["csv"]["pieces"], got["csv"]["files"])

    def test_no_archive_is_opened_and_none_is_in_the_time(self):
        """How much is in one isn't counted, so the time is that of the other documents."""
        w = self.w
        w.put("Docs/a.md", "Docs/b.md")
        alone = w.count(w.at("Docs"))
        w.put(*["Docs/x%d.zip" % i for i in range(9)])
        counts = w.count(w.at("Docs"))
        got = w.sample(counts)
        self.assertEqual((sorted(got["kinds"]), [p for p in w.opened() if p.endswith(".zip")]), (["md"], []))
        self.assertEqual((E.archives(counts["folders"][0]), E.archives(alone["folders"][0])), (9, 0))
        with_them, without = E.estimate(counts, got), E.estimate(alone, got)
        self.assertIsNotNone(without["seconds"])                        # 0.0 where two files take no time
        self.assertEqual(with_them, dict(without, documents=11))

    def test_only_ticked_folders_are_opened(self):
        w = self.w
        w.put("Yes/a.md", "Yes/No/b.md", "Never/c.md", "Yes/Out/d.md", "Yes/away.md", "Yes/Marked/e.md")
        w.put("Yes/Marked/" + w.data["exclude"]["marker_file"], text="")
        os.symlink(w.at("Never/c.md"), w.at("Yes/link.md"))
        os.symlink(w.at("Never"), w.at("Yes/linkdir"))
        os.symlink(w.put("Apart/z.md"), w.at("Yes/apart.md"))           # and one nobody listed
        os.symlink(w.at("Apart"), w.at("Yes/apartdir"))
        w.data["exclude"]["paths"] = [w.at("Yes/Out")]
        w.data["locations"] = [{"path": w.at("Else"), "index": True}]
        w.put("Else/x.md")                               # indexed in the profile, not in this list
        got = w.sample(w.count(w.at("Yes"), {"path": w.at("Yes/No"), "index": False},
                               {"path": w.at("Never"), "index": False}))
        self.assertEqual(got["kinds"]["md"]["files"], 2, got)
        self.assertEqual({p for p in w.opened() if p.endswith(".md")}, {w.at("Yes/a.md"), w.at("Yes/away.md")})
        for no in ("Yes/No", "Never", "Yes/Out", "Else", "Apart"):
            self.assertNotIn(w.at(no), w.opened())

    def denied(self):
        """A document in every place of the deny list, below the home and, for the name rules, below a ticked folder."""
        w, out = self.w, []
        for p in denylist.CREDENTIAL_PATHS + [denylist.SAFARI_DIR]:
            rel = p[2:]
            if rel.startswith(".") and rel.endswith((".json", ".backup", "history", "rc", "-credentials")):
                out.append(w.put(rel))
            else:
                out.append(w.put(rel + "/note.md"))
        for n in sorted(denylist.BROWSER_STORE_DIRS) + ["My " + x for x in denylist.CREDENTIAL_NAME_PARTS]:
            out.append(w.put("Docs/%s/note.md" % n))
        for i, n in enumerate(sorted(denylist.BROWSER_PROFILE_MARKERS)):
            w.put("Docs/prof%d/%s" % (i, n))
            out.append(w.put("Docs/prof%d/note.md" % i))
        out.append(w.put(".hayfind/note.md"))
        return out

    def check_none_opened(self, counts, places):
        got = self.w.sample(counts)
        self.assertEqual(got["kinds"]["md"]["files"], 1, got)            # the one good document was read: it did work
        opened = self.w.opened()
        self.assertIn(self.w.at("Docs/good.md"), opened)
        self.assertEqual(sorted(opened & set(places)), [])
        homes = {os.path.dirname(p) for p in places if p.startswith(self.w.home + "/.ssh")}
        self.assertEqual(sorted(opened & homes), [])

    def test_a_place_on_the_deny_list_is_never_opened(self):
        w, places = self.w, self.denied()
        w.put("Docs/good.md")
        asked = [w.home, w.at("Docs")]                   # the home itself, and each place by its own name
        asked += [os.path.dirname(p) for p in places if not p.startswith(w.at("Docs"))]
        self.check_none_opened(w.count(*asked), places)

    def test_nor_through_a_link(self):
        w, places = self.w, self.denied()
        w.put("Docs/good.md")
        asked = [w.at("Docs")]
        for i, p in enumerate(places):
            os.symlink(os.path.dirname(p), w.at("Docs/dir%d" % i))
            os.symlink(p, w.at("Docs/file%d.md" % i))
            os.symlink(os.path.dirname(p), w.at("way%d" % i))
            asked.append(w.at("way%d" % i))
        w.put("Up/x.txt")
        os.symlink(w.home, w.at("Up/home"))
        asked += [w.at("Up/home/.ssh"), w.at("Up/home/Library/Keychains")]
        self.check_none_opened(w.count(*[a for a in asked if not a.startswith(w.at("way"))
                                         or os.path.realpath(a) != w.home]), places)

    def test_nor_in_another_spelling(self):
        w, places = self.w, self.denied()
        w.put("Docs/good.md")
        odd = w.put(".SSH/" + unicodedata.normalize("NFD", "caf" + E_ACUTE) + ".md")
        asked = [w.at("Docs")]
        homes = [os.path.dirname(p) for p in places if not p.startswith(w.at("Docs"))]
        # ~/.claude isn't on the list itself, one file in it is.
        for i, d in enumerate(d for d in homes if d not in (w.home, w.at(".claude"))):
            every = (d.upper().replace(w.home.upper(), w.home), DATA + d, DATA + DATA + d, d + "/", d + "/../" +
                     os.path.basename(d), "~" + d[len(w.home):], "/" + d, DATA.lower() + d, "/.nofollow" + d)
            asked += every if os.path.basename(d) in (".ssh", "Keychains") else [every[i % 9], every[(i + 4) % 9]]
        counts = w.count(*asked)
        self.assertEqual([f for f in counts["folders"][1:] if f["state"] not in (E.REFUSED, E.MISSING, E.LEFT_OUT)], [])
        self.check_none_opened(counts, places + [odd])

    def test_a_forged_count_changes_nothing(self):
        # The child judges by itself: a count that calls a denied place counted still opens nothing there.
        w = self.w
        places = [w.put(".ssh/note.md"), w.put("Docs/Cookies/note.md")]
        w.put("Docs/good.md")
        counts = w.count(w.at("Docs"))
        for p in places:
            counts["folders"].append(dict(counts["folders"][0], path=os.path.dirname(p)))
        self.check_none_opened(counts, places)

    def test_a_plug_ins_deny_list_holds_in_the_child(self):
        w = self.w
        w.put("Docs/good.md")
        place = w.put("Docs/InventedVault/note.md")
        w.put("plug/one.py", text="DENYLIST_EXTRA = {'CREDENTIAL_NAME_PARTS': ['inventedvault']}\n")
        w.data["plugin_paths"] = [w.at("plug")]
        w.save()
        self.check_none_opened(w.count(w.at("Docs")), [place])

    def test_a_pdf_without_text_is_noted(self):
        # A scan is counted like any PDF; only the sample can say how many of those it read held no text.
        from hayfind import redact as X
        from hayfind.readers import files

        def read(p, rel, st, ctx, *_a):
            if rel == "bad.pdf":
                raise ValueError("invented")
            ctx.stats["pdf_no_text"] += rel.startswith("scan")
            return types.SimpleNamespace(chunks=[types.SimpleNamespace(text=TEXT)] * (not rel.startswith("scan")))
        st = os.stat(self.w.put("x.pdf"))
        ctx = C.ScanCtx(full=True, known={}, stats=__import__("collections").Counter(), staging=None)
        names = ("scan1.pdf", "a.pdf", "bad.pdf", "scan2.pdf")
        with mock.patch.object(files, "read_doc", read), \
                mock.patch.object(X, "redact_docs", lambda docs, staging: (docs, {})):
            kinds, texts = E._read(None, [("pdf", n, n, st) for n in names], ctx, time.monotonic)
        got = kinds["pdf"]
        self.assertEqual((got["files"], got["no_text"], got["failed"], got["pieces"]), (3, 2, 1, 1))
        self.assertEqual(texts, [TEXT])

    def test_a_file_that_isnt_downloaded_isnt_picked(self):
        from pathlib import Path
        from hayfind.readers import files
        import collections
        import random
        w = self.w
        w.put("Docs/a.md", "Docs/b.md")
        rules = L.Rules(E._settings([{"path": w.at("Docs"), "index": True}], w.profile, None))
        ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path("/nonexistent"))
        with evicted(w.at("Docs/b.md")):
            got = E._pick(rules, ctx, random.Random(0))
        self.assertEqual([os.path.basename(p) for _k, _r, p, _s in got], ["a.md"])
        self.assertEqual(files.KIND[".md"], got[0][0])

    def test_no_sample_is_an_answer(self):
        w = self.w
        w.put("Docs/a.md")
        counts = w.count(w.at("Docs"))
        for mode, why in (("crash", "failed"), ("no-scan", "scan")):
            got = w.sample(counts, mode)
            self.assertEqual((got["kinds"], got["why"]), (None, why))
            self.assertEqual(E.estimate(counts, got)["why"], "no_sample")
            self.gone()
        for mode, why in (("error", "model"), ("no-weights", "no_model")):
            got = w.sample(counts, mode)
            self.assertEqual((got["kinds"]["md"]["files"], got["chars_per_s"], got["why"]), (1, None, why))
            self.assertEqual(E.estimate(counts, got)["why"], "no_speed")
            self.gone()
        got = w.sample(counts, "exact")
        self.assertEqual((got["embeds"], got["why"]), (False, None))
        self.assertIsNotNone(E.estimate(counts, got)["seconds"])
        self.assertEqual(w.sample(w.count(w.at("Gone")))["why"], "nothing")
        with mock.patch.dict(os.environ, HAYFIND_FAKE_MODELS="0"):
            w.data["locations"] = [{"path": w.at("Docs"), "index": True}]
            self.assertEqual(E.take_sample(counts, w.profile)["why"], "not_ready")

    def test_the_time_limit_ends_it(self):
        w = self.w
        w.put("Docs/a.md")
        t0 = time.monotonic()
        got = w.sample(w.count(w.at("Docs")), "hang", limit_s=6)
        self.assertLess(time.monotonic() - t0, 30)
        self.assertEqual(got["why"], "failed")
        self.gone()
        self.dead(w.noted("pid")[0])

    def dead(self, pid):
        end = time.monotonic() + WAIT_S
        while time.monotonic() < end:
            try:
                os.kill(pid, 0)
            except OSError:
                return
            time.sleep(0.05)
        self.fail("the child is still there")

    def outside(self, sig, mode="hang", gone=True):
        w = self.w
        w.put("Docs/a.md")
        p = subprocess.Popen([sys.executable, "-B", os.path.join(HERE, "_estimate_checks.py"), "--parent",
                              json.dumps(w.data), json.dumps([w.at("Docs")]), mode, w.log],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            end = time.monotonic() + WAIT_S
            while time.monotonic() < end and not (os.path.exists(w.log) and w.noted("embed")):
                time.sleep(0.05)
            self.assertTrue(os.path.exists(w.log) and w.noted("embed"))
            mine = [n for n in os.listdir(w.tmp) if n.startswith(E._TEMP_PREFIX)]
            self.assertEqual(len(mine), 1)
            folder = os.path.join(w.tmp, mine[0])
            self.assertEqual(stat.S_IMODE(os.stat(folder).st_mode), 0o700)
            self.assertEqual(stat.S_IMODE(os.stat(folder + "/profile.json").st_mode), 0o600)
            p.send_signal(sig)
            p.wait(WAIT_S)
        finally:
            p.kill()
            p.communicate()
        self.dead(w.noted("pid")[0])
        if gone:
            self.gone()

    def test_a_removal_that_hangs_doesnt_keep_the_child(self):
        self.outside(signal.SIGKILL, "stuck", gone=False)

    def test_a_converter_that_ignores_sigterm_ends_with_the_caller(self):
        self.outside(signal.SIGKILL, "stubborn")
        self.dead(self.w.noted("converter")[0])

    def test_the_works_end_doesnt_cut_the_removal_short(self):
        self.outside(signal.SIGKILL, "ends")

    def test_nothing_is_written_once_the_removal_began(self):
        self.outside(signal.SIGKILL, "writes")
        self.assertEqual(self.w.noted("went on"), [])

    def test_the_child_removes_its_folder_itself_when_it_is_done(self):
        """So nothing stays when the caller is killed between the child's end and its own removal."""
        w, there, run = self.w, [], S.run_held

        def held(*a):
            there.append(len(os.listdir(w.tmp)))
            out = run(*a)
            there.append(len(os.listdir(w.tmp)))
            return out
        w.put("Docs/a.md")
        counts = w.count(w.at("Docs"))
        with mock.patch.object(S, "run_held", held):
            self.assertEqual(w.sample(counts)["kinds"]["md"]["files"], 1)
            self.assertIsNone(w.sample(counts, "crash")["kinds"])
        self.assertEqual(there, [1, 0, 1, 0])

    def test_nothing_the_child_says_reaches_terminal(self):
        w = self.w
        w.put("Docs/a.md")
        p = subprocess.run([sys.executable, "-B", os.path.join(HERE, "_estimate_checks.py"), "--parent",
                            json.dumps(w.data), json.dumps([w.at("Docs")]), "talks", w.log], capture_output=True,
                           text=True, timeout=WAIT_S)
        self.assertEqual(json.loads(p.stdout)["kinds"]["md"]["files"], 1)
        self.assertNotIn("invented words", p.stdout + p.stderr)

    def test_the_child_fetches_nothing(self):
        w = self.w
        w.put("Docs/a.md")
        w.sample(w.count(w.at("Docs")))
        self.assertEqual(w.noted("policy"), [1])         # IOPOL_MATERIALIZE_DATALESS_FILES_OFF, before the walk

    def test_a_folder_the_profile_doesnt_have_is_not_read(self):
        w = self.w
        w.put("Docs/a.md", "Docs/Out/b.md", "Secret/s.md")
        w.data["locations"] = [{"path": "~/Docs", "index": True}, {"path": "~/Docs/Out", "index": False}]
        counts = w.count(*[w.at(n) for n in ("Docs", "Docs/Out", "Secret")])
        for f in counts["folders"]:                      # as a counts file somebody wrote would have it
            f.update(ticked=True, state=E.COUNTED, documents=1)
        got = w.sample(counts, listed=False)
        self.assertEqual(got["kinds"]["md"]["files"], 1)
        self.assertEqual({p for p in w.opened() if p.endswith(".md")}, {w.at("Docs/a.md")})
        w.data["locations"] = []
        self.assertEqual(w.sample(counts, listed=False)["why"], "nothing")

    def test_a_left_out_row_nobody_can_read_stops_it(self):
        """What it was to keep out can't be told, so nothing is looked at."""
        w = self.w
        w.put("Docs/a.md")
        counts = w.count(w.at("Docs"), {"path": "not/absolute", "index": False})
        self.assertEqual([f["state"] for f in counts["folders"]], [E.CANT_TELL] * 2)
        self.assertEqual(w.sample(counts)["why"], "nothing")

    def test_a_folder_that_became_a_link_since_is_not_read(self):
        w = self.w
        w.put("Docs/a.md", "Up/In/a.md", "More/b.md", "Secret/s.md", "Secret/In/s.md")
        counts = w.count(w.at("Docs"), w.at("Up/In"), w.at("More"))
        for n in ("Docs", "Up"):                         # the folder itself, and one above it
            os.rename(w.at(n), w.at("Was" + n))
            os.symlink(w.at("Secret"), w.at(n))
        got = w.sample(counts)
        self.assertEqual(got["kinds"]["md"]["files"], 1)
        self.assertEqual({p for p in w.opened() if p.endswith(".md")}, {w.at("More/b.md")})

    def test_gone_after_ctrl_c(self):
        self.outside(signal.SIGINT)

    def test_gone_after_the_caller_is_killed(self):
        self.outside(signal.SIGKILL)

    def test_a_leftover_is_swept(self):
        w = self.w
        p = subprocess.Popen(["/usr/bin/true"])
        p.wait()
        for pid in (p.pid, os.getpid()):
            os.mkdir(os.path.join(w.tmp, "%s%d-x" % (E._TEMP_PREFIX, pid)))
        os.mkdir(os.path.join(w.tmp, E._TEMP_PREFIX + "notes"))
        w.put("Docs/a.md")
        self.assertEqual(w.sample(w.count(w.at("Docs")))["why"], None)
        self.assertEqual(sorted(os.listdir(w.tmp)),
                         sorted(["%s%d-x" % (E._TEMP_PREFIX, os.getpid()), E._TEMP_PREFIX + "notes"]))

    def test_an_old_leftover_goes_whatever_its_number_says(self):
        w = self.w
        old, new = [os.path.join(w.tmp, "%s%d-%s" % (E._TEMP_PREFIX, os.getpid(), x)) for x in ("old", "new")]
        for p in (old, new):
            os.makedirs(p + "/state")
        for n in ("99999999999999999999-x", "\u00b2-x", "1x-x"):
            os.mkdir(os.path.join(w.tmp, E._TEMP_PREFIX + n))
        os.symlink(w.home, os.path.join(w.tmp, E._TEMP_PREFIX + "1-link"))
        os.utime(old, (1, time.time() - 2 * E.SAMPLE_LIMIT_S - 5))
        self.assertEqual(E.sweep_leftovers(), 1)
        self.assertEqual((os.path.exists(old), os.path.exists(new), len(os.listdir(w.tmp))), (False, True, 5))
        self.assertTrue(os.path.isdir(w.state))
        with mock.patch.object(tempfile, "tempdir", w.at("gone")):
            self.assertEqual(E.sweep_leftovers(), 0)

    def test_run_held_ends_the_whole_group(self):
        note = self.w.at("pids")
        code = ("import subprocess, sys, time; p = subprocess.Popen([sys.executable, '-c', %r], "
                "stdout=subprocess.PIPE); p.stdout.readline(); open(%r, 'w').write(str(p.pid)); "
                "print('answer', flush=True); time.sleep(%d)")
        for wait, limit, answer in ((0, WAIT_S, "answer\n"), (600, 4, None)):
            self.assertEqual(S.run_held([sys.executable, "-c", code % (STUBBORN, note, wait)],
                                        dict(os.environ), limit), answer)
            with open(note) as f:
                self.dead(int(f.read()))

    def test_run_held_ends_the_group_before_it_waits(self):
        """Once the program is waited for, its number may be another program's."""
        order, killpg, wait = [], os.killpg, subprocess.Popen.wait

        def kill(pgid, sig):
            order.append("kill")
            return killpg(pgid, sig)

        def waited(p, *a, **k):
            order.append("wait")
            return wait(p, *a, **k)
        for code, limit, answer in (("print(1)", WAIT_S, "1\n"), ("import time; time.sleep(600)", 1, None),
                                    ("raise SystemExit(3)", WAIT_S, None)):
            del order[:]
            with mock.patch.object(os, "killpg", kill), mock.patch.object(subprocess.Popen, "wait", waited):
                self.assertEqual(S.run_held([sys.executable, "-c", code], dict(os.environ), limit), answer)
            self.assertEqual(order, ["kill", "wait"], code)

    def test_run_held_waits_for_nobody_who_left_the_group(self):
        note = self.w.at("pids")
        code = ("import subprocess, sys; p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(20)'], "
                "start_new_session=True); open(%r, 'w').write(str(p.pid)); print('x' * 5000)" % note)
        t0 = time.monotonic()
        got = S.run_held([sys.executable, "-c", code], dict(os.environ), WAIT_S)
        took = time.monotonic() - t0
        with open(note) as f:
            os.kill(int(f.read()), signal.SIGKILL)
        self.assertEqual(got, "x" * 5000 + "\n")
        self.assertLess(took, 15)

    def test_the_child_refuses_any_other_folder(self):
        with mock.patch.object(E, "_end_with_the_caller", side_effect=AssertionError), \
                contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(E.sample_child(), 2)        # HAYFIND_HOME is the state folder here

    def test_the_child_of_an_install(self):
        w = self.w
        with mock.patch.dict(os.environ, HAYFIND_FAKE_MODELS="0", HAYFIND_FIRST_ROOT="/x", HAYFIND_GPU_DIR="/x",
                             _HAYFIND_UV="/x"):
            self.assertIsNone(E.sample_argv(None))
            os.makedirs(w.state + "/venv/bin")
            open(w.state + "/venv/bin/python", "w").close()
            self.assertEqual(E.sample_argv(None), [w.state + "/venv/bin/python", "-I", "-B",
                                                   str(LIBEXEC / "hayfind-run"), "estimate", "sample"])
            env = E._sample_env(None, "/t/f")
        self.assertEqual({k: v for k, v in env.items() if "HAYFIND" in k and "HAYFIND_TEST" not in k},
                         {"HAYFIND_HOME": "/t/f/state", "HAYFIND_PROFILE": "/t/f/profile.json"})
        self.assertEqual((env["HOME"], env["HF_HUB_OFFLINE"], env["TMPDIR"]), (w.home, "1", "/t/f/tmp"))


class JobChecks(object):
    def setUp(self):
        self.w = w = World(self)
        w.put("Projects/narwhal.md", "Documents/a.md", "Documents/In/b.md", "Desktop/c.md", "Downloads/d.md")
        w.put("Library/Mobile Documents/com~apple~CloudDocs/e.md")
        w.data["locations"] = [{"path": "~/Projects", "index": True}, {"path": "~/Documents/In", "index": True}]
        w.save()
        self.agents = w.at("Library/LaunchAgents")
        os.makedirs(self.agents)
        p = mock.patch.object(E, "_IN_JOB", True)        # as in the job's own process
        p.start()
        self.addCleanup(p.stop)
        self.label = labels.label("count")
        self.plist = os.path.join(self.agents, self.label + ".plist")

    def set_up(self):
        open(os.path.join(self.agents, labels.label("index") + ".plist"), "w").close()

    def states(self, got):
        return {f["path"]: (f["ticked"], f["state"], f["documents"]) for f in got["folders"]}

    def test_an_app_gets_only_what_is_indexed_and_open_already(self):
        touched, was = [], os.scandir

        def one(p="."):
            touched.append(os.path.realpath(str(p)))
            return was(p)
        self.w.data["locations"].append({"path": "~/Documents/Out", "index": False})
        self.w.data["exclude"]["paths"] = ["~/Desktop/x"]
        with mock.patch.object(os, "scandir", one):
            got = E.count_for_job(profile=self.w.profile)
        no = (False, E.NOT_ALLOWED, None)
        self.assertEqual(self.states(got), dict([(p, no) for p in E.NAMED], **{
            "~/Projects": (True, E.COUNTED, 1), "~/Documents/In": (True, E.NOT_ALLOWED, None)}))
        self.assertEqual((got["started_by"], got["total"]["documents"], got["total"]["not_counted"]), ("app", 1, 1))
        self.assertEqual({f["path"]: (f["only_person"], f["indexed"]) for f in got["folders"]},
                         dict([(p, (True, False)) for p in E.NAMED], **{
                             "~/Projects": (False, True), "~/Documents/In": (True, None)}))    # no run has looked
        self.assertEqual({E.said(f) for f in got["folders"]}, {None, E.SAID_TO_AN_APP})
        for p in ("Documents", "Desktop", "Downloads", "Library"):
            self.assertEqual([t for t in touched if t.startswith(self.w.at(p))], [])

    def test_a_link_into_a_place_macos_asks_about_and_a_folder_that_holds_one(self):
        w = self.w
        os.symlink(w.at("Documents/In"), w.at("Shortcut"))
        for row in ("~/Shortcut", "~", "~/DOCUMENTS/In", DATA + w.at("Documents/In"), "~/Projects/../Documents"):
            w.data["locations"] = [{"path": row, "index": True}]
            got = E.count_for_job(profile=w.profile)
            self.assertEqual(self.states(got)[row], (True, E.NOT_ALLOWED, None), row)

    def test_every_place_macos_asks_about_is_closed_to_an_app(self):
        for p in ("~/Documents", "~/Desktop", "~/Downloads", "~/Library/Mobile Documents", "~/Library/CloudStorage",
                  "~/Library/Containers", "~/Library/Group Containers", "/Volumes"):
            for row in (p, p + "/hf-invented/In"):
                self.w.data["locations"] = [{"path": row, "index": True}]
                f = [f for f in E.count_for_job(profile=self.w.profile)["folders"] if f["path"] == row][0]
                self.assertEqual((f["state"], f["only_person"], f["indexed"]), (E.NOT_ALLOWED, True, True), row)

    def touched(self):
        """What a count for an app opens or lists by its path."""
        got = []

        def noting(was):
            return lambda p=".", *a, **k: (got.append(p), was(p, *a, **k))[1]
        with mock.patch.object(os, "open", noting(os.open)), mock.patch.object(os, "scandir", noting(os.scandir)), \
                mock.patch.object(os, "listdir", noting(os.listdir)):
            counts = E.count_for_job(profile=self.w.profile)
        return counts, [p for p in got if isinstance(p, str)]

    def test_a_link_to_a_file_there_touches_nothing_there(self):
        w = self.w
        os.symlink(w.at("Documents/a.md"), w.at("Projects/l.md"))
        os.link(w.at("Documents/a.md"), w.at("Documents/z.md"))      # its folder would be listed for its name
        w.data["locations"] = [{"path": "~/Projects", "index": True}]
        was = guard.CRED_PATHS
        got, touched = self.touched()
        self.assertEqual(self.states(got)["~/Projects"], (True, E.COUNTED, 1))
        self.assertEqual([p for p in touched if w.at("Documents") in p], [])
        self.assertIs(guard.CRED_PATHS, was)

    def test_where_documents_itself_is_a_link(self):
        w = self.w
        os.mkdir(w.at("Big"))
        os.rename(w.at("Documents"), w.at("Big/Docs"))
        os.symlink("Big/Docs", w.at("Documents"))
        w.data["locations"] = [{"path": "~/Projects", "index": True}, {"path": "~/Big/Docs/In", "index": True}]
        got, touched = self.touched()
        self.assertEqual(self.states(got)["~/Big/Docs/In"], (True, E.NOT_ALLOWED, None))
        self.assertEqual([p for p in touched if w.at("Big/Docs") in p or w.at("Documents") in p], [])

    def test_only_the_jobs_process_counts_for_an_app(self):
        was = guard.CRED_PATHS
        with mock.patch.object(E, "_IN_JOB", False):
            with self.assertRaises(RuntimeError):
                E.count_for_job(E.APP, self.w.profile)
            self.assertIs(guard.CRED_PATHS, was)
            self.assertEqual(E.count_for_job(E.PERSON, self.w.profile)["started_by"], E.PERSON)
            self.assertEqual(E.main(["job", "--by", "app"]), 0)
        self.assertEqual(E.read_counts()["started_by"], E.APP)

    def test_a_person_isnt_asked_about_a_folder_they_didnt_choose(self):
        """One of the known folders is looked at when the settings have it, or when the count before did."""
        got = E.count_for_job(E.PERSON, self.w.profile)
        self.assertEqual(self.states(got), {
            "~/Projects": (True, E.COUNTED, 1), "~/Documents/In": (True, E.COUNTED, 1),
            "~/Documents": (False, E.NOT_ALLOWED, None), "~/Desktop": (False, E.NOT_ALLOWED, None),
            "~/Downloads": (False, E.NOT_ALLOWED, None), E.NAMED[3]: (False, E.NOT_ALLOWED, None)})
        self.assertEqual({f["path"] for f in got["folders"] if f["only_person"]}, set(E.NAMED))
        self.assertEqual(got["total"]["documents"], 2)
        self.w.data["locations"].append({"path": "~", "index": True})                # they lie in what was chosen
        got = self.states(E.count_for_job(E.PERSON, self.w.profile))
        self.assertEqual([got[p][1] for p in E.NAMED], [E.COUNTED] * 3 + [E.NOT_ALLOWED])   # ~/Library isn't in it

    def test_a_folder_left_out_since_the_last_index_run(self):
        """It may be a link to one of the known folders, so macOS isn't made to ask about them until a run has looked."""
        from hayfind import overview
        self.w.data["locations"] += [{"path": "~", "index": True}, {"path": "~/Away", "index": False}]
        os.mkdir(self.w.at("Away"))
        for leads, state in (({}, E.NOT_ALLOWED), ({L.mark(self.w.at("Away")): ""}, E.COUNTED)):
            with mock.patch.object(overview, "leads", lambda db: leads):
                got = self.states(E.count_for_job(E.PERSON, self.w.profile))
            self.assertEqual([got[p][1] for p in E.NAMED[:3]], [state] * 3)

    def test_a_persons_start_keeps_every_number(self):
        """The count before looked into all of them, so macOS has asked already."""
        def was(state, **more):
            return {"version": E.VERSION, "at": 1, "folders": [dict(E._no_numbers(
                {"path": p, "ticked": False, "skip": []}, state), **more) for p in E.NAMED]}
        for before, state in ((was(E.NOT_ALLOWED, only_person=True), E.NOT_ALLOWED), (was(E.MISSING), E.NOT_ALLOWED),
                              (was(E.NOT_ALLOWED), E.COUNTED), (was(E.COUNTED), E.COUNTED)):
            with mock.patch.object(E, "read_counts", lambda env=None: before):
                got = self.states(E.count_for_job(E.PERSON, self.w.profile))
            self.assertEqual([got[p][1] for p in E.NAMED], [state] * 4)
        with mock.patch.object(E, "read_counts", lambda env=None: before):
            got = E.count_for_job(E.PERSON, self.w.profile)
        self.assertEqual(self.states(got), {
            "~/Projects": (True, E.COUNTED, 1), "~/Documents/In": (True, E.COUNTED, 1),
            "~/Documents": (False, E.COUNTED, 2), "~/Desktop": (False, E.COUNTED, 1),
            "~/Downloads": (False, E.COUNTED, 1), E.NAMED[3]: (False, E.COUNTED, 1)})
        self.assertEqual(got["total"]["documents"], 2)
        self.assertEqual({f["only_person"] for f in got["folders"]}, {False})

    def test_the_default_is_the_narrow_kind(self):
        self.assertEqual(E.count_for_job(profile=self.w.profile)["started_by"], E.APP)
        self.assertEqual(E.count_for_job("somebody", self.w.profile)["started_by"], E.APP)
        self.set_up()
        self.assertEqual(E.start_count(), "started")
        with open(self.plist, "rb") as f:
            self.assertEqual(plistlib.load(f)["ProgramArguments"][-1], "app")

    def test_an_older_profile(self):
        self.w.data.pop("locations")
        self.w.data.update(contract_version=1, roots=["~/Projects"])
        self.assertEqual(self.states(E.count_for_job(profile=self.w.profile))["~/Projects"], (True, E.COUNTED, 1))

    def test_the_file_is_private_and_names_no_file(self):
        self.assertIsNone(E.read_counts())
        self.assertEqual(E.folder_in(None, "~/Projects")["state"], E.NOT_YET)
        self.assertIsNone(E.folder_in(None, "~/Projects")["documents"])
        E.run_job(E.PERSON)
        p = os.path.join(self.w.state, "run", E.COUNTS_FILE)
        self.assertEqual(stat.S_IMODE(os.stat(p).st_mode), 0o600)
        with open(p, encoding="utf-8") as f:
            text = f.read()
        self.assertNotIn("narwhal", text)
        self.assertNotIn(".md", text)
        got = E.read_counts()
        self.assertEqual(E.folder_in(got, self.w.at("Projects"))["documents"], 1)
        self.assertEqual(E.folder_in(got, "~/Elsewhere")["state"], E.NOT_YET)

    def test_the_pace_is_kept_as_numbers(self):
        self.assertIsNone(E.read_pace())
        E.keep_pace(E._none("failed"))
        self.assertIsNone(E.read_pace())
        E.keep_pace(SAMPLE)
        self.assertEqual(E.read_pace(), SAMPLE)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.w.state, "run", E.PACE_FILE)).st_mode), 0o600)

    def test_a_damaged_file_is_none(self):
        bad = [dict(SAMPLE, kinds={"md": v}) for v in ({}, 1, dict(SAMPLE["kinds"]["md"], files="5"),
                                                       dict(SAMPLE["kinds"]["md"], chars=-1),
                                                       dict(SAMPLE["kinds"]["md"], read_s=float("nan")))]
        for d in bad + [dict(SAMPLE, chars_per_s="9"), dict(SAMPLE, load_s=[]), dict(SAMPLE, kinds=[1])]:
            E._write(E.PACE_FILE, d, None)
            self.assertIsNone(E.read_pace(), d)
        for folders in ("x", [1], [{"path": 1, "state": E.COUNTED}], [{"path": "~/A", "state": "x"}]):
            E._write(E.COUNTS_FILE, {"version": E.VERSION, "folders": folders}, None)
            self.assertIsNone(E.read_counts(), folders)

    def test_the_job_sweeps_and_ends_in_time(self):
        left = os.path.join(self.w.tmp, E._TEMP_PREFIX + "1-x")
        os.mkdir(left)
        os.utime(left, (1, 1))
        E.run_job(E.APP)
        self.assertFalse(os.path.exists(left))
        self.assertEqual(signal.alarm(0), 0)
        code = ("import sys, time; sys.path.insert(0, %r); import _harness; from hayfind import estimate as E; "
                "E.JOB_LIMIT_S = 1; E.count_for_job = lambda *a, **k: time.sleep(%d); E.main(['job'])" % (HERE, WAIT_S))
        r = subprocess.run([sys.executable, "-B", "-c", code], capture_output=True, timeout=WAIT_S)
        self.assertEqual(r.returncode, -signal.SIGALRM, r.stderr)

    def lines(self):
        p = os.path.join(self.w.calls, "launchctl.txt")
        if not os.path.exists(p):
            return []
        with open(p) as f:
            return f.read().splitlines()

    def test_only_on_a_mac_that_is_set_up(self):
        self.assertEqual(E.start_count(E.PERSON), "not_set_up")
        self.assertEqual((self.lines(), os.listdir(self.agents)), ([], []))

    def test_an_app_starts_it_once_an_hour(self):
        self.set_up()
        self.assertEqual(E.start_count(now=10000), "started")
        self.assertEqual([x for x in self.lines() if x.startswith("bootstrap")],
                         ["bootstrap gui/%d %s" % (os.getuid(), self.plist)])
        for now in (10000, 13599, 6401):                 # a clock set back doesn't open the way
            self.assertEqual(E.start_count(now=now), "recent")
        self.assertEqual(E.start_count(E.PERSON, now=10001), "started")
        self.assertEqual(E.start_count(now=13600), "recent")             # a person's start counts too
        self.assertEqual(E.start_count(now=13601), "started")
        stamp = os.path.join(self.w.state, "run", E.STAMP_FILE)
        self.assertEqual(stat.S_IMODE(os.stat(stamp).st_mode), 0o600)

    def test_a_count_that_didnt_finish_isnt_started_again_at_once(self):
        """With `again` False. `before` is called ahead of a start, and only of one."""
        said = []

        def start(now, **kw):
            return E.start_count(E.PERSON, now=now, again=False, before=lambda: said.append(len(self.lines())), **kw)
        self.assertEqual((start(9999), said), ("not_set_up", []))
        self.set_up()
        self.assertEqual(start(10000.7), "started")
        self.assertEqual(len(said), 1)
        self.assertFalse([x for x in self.lines()[:said[0]] if x.startswith("bootstrap")])
        for now in (10001, 13599, 6402):
            self.assertEqual(start(now), "unfinished", now)
        with mock.patch.object(S, "job_listing", lambda *a: (True, "", 5)):
            self.assertEqual(start(10001), "running")
        self.assertEqual(len(said), 1)
        for at, want in ((9999, "unfinished"), (10000, "started")):                  # the numbers of the one before, its own
            with mock.patch.object(E, "read_counts", lambda env=None: {"at": at}):
                self.assertEqual(start(10002), want)
        self.assertEqual(start(13700), "started")
        self.assertEqual(len(said), 3)

    def test_a_clock_set_back_far(self):
        self.set_up()
        self.assertEqual(E.start_count(now=100000), "started")
        for now, said in ((1000, "recent"), (4599, "recent"), (4600, "started")):
            self.assertEqual(E.start_count(now=now), said, now)

    def test_two_starts_at_once_start_one_job(self):
        self.set_up()
        got, asked, second = [], [], threading.Event()

        def listing(_launchctl, _label):
            asked.append(1)
            if len(asked) == 1:
                second.wait(1.5)                         # as long as the other one could need to come this far
            second.set()
            return False, "", None
        with mock.patch.object(S, "job_listing", listing):
            both = [threading.Thread(target=lambda: got.append(E.start_count())) for _ in range(2)]
            for t in both:
                t.start()
            for t in both:
                t.join(WAIT_S)
        self.assertEqual(sorted(got), ["recent", "started"])
        self.assertEqual(len([x for x in self.lines() if x.startswith("bootstrap")]), 1)

    def test_a_stamp_that_is_a_link_is_refused(self):
        self.set_up()
        os.mkdir(os.path.join(self.w.state, "run"))
        stamp, other = os.path.join(self.w.state, "run", E.STAMP_FILE), self.w.at("Projects/other")
        with open(other, "w") as f:
            f.write("5")
        os.symlink(other, stamp)
        self.assertEqual([E.start_count(who) for who in (E.APP, E.PERSON)], ["failed"] * 2)
        self.assertIsNone(E.started_at())
        with open(other) as f:
            self.assertEqual(f.read(), "5")
        self.assertEqual((self.lines(), len(os.listdir(self.agents))), ([], 1))

    def test_no_start_that_nothing_would_clear_away(self):
        self.set_up()
        was = S.job_values
        with mock.patch.object(S, "job_values", lambda *a: dict(was(*a), SCRIPT=self.w.at("none/x.sh"))):
            self.assertEqual(E.start_count(E.PERSON), "failed")
        odd = self.w.at("st\x01ate")                     # a plist can't hold it
        os.mkdir(odd)
        with mock.patch.dict(os.environ, HAYFIND_HOME=odd):
            self.assertEqual(E.start_count(E.PERSON), "failed")
        with mock.patch.object(S, "bootstrap_job", side_effect=OSError):
            self.assertEqual(E.start_count(E.PERSON), "failed")
        self.assertEqual(os.listdir(self.agents), [labels.label("index") + ".plist"])

    def test_one_that_runs_is_left_alone(self):
        self.set_up()
        with open(os.path.join(self.w.calls, "loaded-" + self.label), "w") as f:
            f.write("running")
        self.assertEqual(E.start_count(E.PERSON), "running")
        self.assertEqual([x.split()[0] for x in self.lines()], ["print"])

    def test_a_failed_start_leaves_no_plist(self):
        self.set_up()
        with mock.patch.dict(os.environ, STUB_BOOTSTRAP_RC="78"):
            self.assertEqual(E.start_count(now=10000), "failed")
        self.assertFalse(os.path.exists(self.plist))
        self.assertEqual(E.start_count(now=10001), "recent")

    def test_the_plist(self):
        label, data = E.render_job(E.PERSON, self.w.state)
        d = plistlib.loads(data)
        self.assertEqual((label, d["Label"]), (self.label, self.label))
        self.assertEqual(d["ProgramArguments"][0], "/bin/bash")
        self.assertEqual(os.path.basename(d["ProgramArguments"][1]), "count_job.sh")
        self.assertEqual(d["ProgramArguments"][2:], [self.label, "person"])
        self.assertIs(d["RunAtLoad"], True)
        for k in ("StartInterval", "StartCalendarInterval", "KeepAlive", "WatchPaths"):
            self.assertNotIn(k, d)
        self.assertNotIn(b"@", data.replace(b"W3C@", b""))

    def script(self, *args, **env):
        return subprocess.run(["/bin/bash", str(LIBEXEC / "count_job.sh")] + list(args), capture_output=True, text=True,
                              env=dict(os.environ, **env), timeout=WAIT_S)

    def test_the_job_counts_and_goes_away(self):
        self.set_up()
        E.start_count()
        r = self.script(self.label, "app")
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertEqual(E.folder_in(E.read_counts(), "~/Projects")["documents"], 1)
        self.assertFalse(os.path.exists(self.plist))
        self.assertEqual(self.lines()[-1], "bootout gui/%d/%s" % (os.getuid(), self.label))
        self.assertTrue(os.path.exists(os.path.join(self.agents, labels.label("index") + ".plist")))

    def test_it_goes_away_after_a_failure_too(self):
        self.set_up()
        E.start_count()
        with open(os.environ["HAYFIND_PROFILE"], "w") as f:
            f.write("{")
        r = self.script(self.label, "app")
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn(self.w.home, r.stderr)
        self.assertFalse(os.path.exists(self.plist))
        self.assertTrue(self.lines()[-1].startswith("bootout "))

    def test_the_script_removes_only_a_count_job(self):
        self.set_up()
        for bad in ("", labels.label("index"), "../x.count", ".count", "a b.count"):
            self.assertEqual(self.script(bad, "app").returncode, 2, bad)
        self.assertEqual(self.lines(), [])
        self.assertEqual(os.listdir(self.agents), [labels.label("index") + ".plist"])


    def loaded(self, label, how="not running"):
        with open(os.path.join(self.w.calls, "loaded-" + label), "w") as f:
            f.write(how)

    def test_unload_leaves_no_job(self):
        self.set_up()
        for left in ("both", "launchd", "plist"):
            if left != "plist":
                self.loaded(self.label)
            if left != "launchd":
                open(self.plist, "w").close()
            self.loaded(labels.label("index"))
            self.assertEqual(S.unload_agents(self.w.state, self.w.launchctl, say=lambda _s: None, poll=0.01), [])
            self.assertEqual([n for n in os.listdir(self.w.calls) if n.startswith("loaded-")], [], left)
            self.assertEqual(os.listdir(self.agents), [], left)

    def test_doctor_names_a_job_that_hangs_around(self):
        from hayfind import doctor
        rows = []
        rep = types.SimpleNamespace(add=lambda *a: rows.append(a))

        def look():
            del rows[:]
            doctor.check_one_shot(rep, self.w.launchctl, None, None)
            return [r[:2] for r in rows]
        self.set_up()
        self.assertEqual(look(), [])
        E.start_count(E.PERSON)
        self.assertEqual(look(), [])                     # it may still be counting
        E.start_count(E.PERSON, now=time.time() - 2 * E.APP_EVERY_S)
        self.assertEqual(look(), [("warn", "job.count")])
        self.assertIn(self.label, rows[0][2])
        os.unlink(self.plist)                            # launchd alone still holds it
        self.assertEqual(look(), [("warn", "job.count")])
        os.unlink(os.path.join(self.w.calls, "loaded-" + self.label))
        self.assertEqual(look(), [])
        open(self.plist, "w").close()                    # or its plist alone is there, and nothing says since when
        os.unlink(os.path.join(self.w.state, "run", E.STAMP_FILE))
        self.assertEqual(look(), [("warn", "job.count")])

    def test_doctors_jobs_check_asks_about_it(self):
        from hayfind import doctor
        asked = []
        with mock.patch.object(doctor, "check_one_shot", lambda *a: asked.append(a)):
            doctor.check_jobs(types.SimpleNamespace(add=lambda *a: None), self.w.state, dict(os.environ),
                              labels.DEFAULT_PREFIX)
        self.assertEqual(len(asked), 1)


class SetupChecks(object):
    """What setup keeps of the estimate when it's run with options: no count, no text, and the leftovers go."""

    def setUp(self):
        self.w = World(self)

    def test_a_folders_name_fakes_no_line(self):
        name = "Evil\x1b[2K\r\nTicked: about\ta minute"
        self.w.put(name + "/x.md")
        self.assertEqual(S.roots_text([self.w.at(name)]),
                         ["  root %s: no Full Disk Access needed" % self.w.at("Evil[2K Ticked: about a minute")])
        self.assertEqual(S._one_line("a\udc80b").encode("utf-8"), b"a\\udc80b")


class CompareChecks(object):
    def test_the_real_time_comes_from_the_records(self):
        # Two documents of three pieces; ten seconds for 4 documents read; 6 pieces embedded in 12 s after a 5 s load.
        import sqlite3
        from pathlib import Path
        from hayfind import models as M
        w = World(self)
        folder = Path(w.at("vec"))
        folder.mkdir()
        for i, d in enumerate(({"chunks": 2, "embed_s": 4.0, "load_s": 5.0}, {"chunks": 4, "embed_s": 8.0},
                               {"chunks": 0, "embed_s": 0.0})):
            (folder / ("perf-%d.json" % i)).write_text(json.dumps(d), encoding="utf-8")
        (folder / "perf-9.json").write_text("{", encoding="utf-8")
        db = sqlite3.connect(w.at("index.db"))
        with db:
            db.execute("CREATE TABLE documents(doc_id, source)")
            db.execute("CREATE TABLE chunks(doc_id)")
            db.execute("CREATE TABLE runs(kind, started, ended, ok, stats)")
            db.executemany("INSERT INTO documents VALUES(?,?)", [
                ("file:a", "file"), ("file:b.zip", "file"), ("file:b.zip//x.md", "file"),
                ("file:b.zip//in.zip//x.md", "file"), ("convo:c//d", "convo")])
            db.executemany("INSERT INTO chunks VALUES(?)", [
                ("file:a",), ("file:a",), ("file:b.zip//x.md",), ("convo:c//d",)])
            day = "2026-01-02T10:00:%02d+00:00"
            db.executemany("INSERT INTO runs VALUES(?,?,?,?,?)", [
                ("collect", day % 0, day % 10, 1, '{"docs_changed": 4}'), ("collect", day % 0, day % 50, 1, "{}"),
                ("collect", day % 0, day % 50, 0, '{"docs_changed": 4}'), ("job", day % 0, day % 50, 1, "{}")])
        db.close()
        with mock.patch.object(C, "P", types.SimpleNamespace(index_db=Path(w.at("index.db")))), \
                mock.patch.multiple(M, vec_folder=lambda key: folder, exact_only=lambda: False,
                                    resolve_key=lambda key: key):
            self.assertEqual(E.real_work(), {"documents": 2, "pieces": 3, "read_s": 10.0, "embed_s": 11.0,
                                             "chunks_timed": 6})
        with mock.patch.object(C, "P", types.SimpleNamespace(index_db=Path(w.at("none.db")))), \
                mock.patch.object(M, "exact_only", lambda: True):
            self.assertEqual(E.real_work()["documents"], None)

    def test_side_by_side(self):
        w = World(self)
        w.put("Docs/a.md", "Docs/b.md")
        w.data["locations"] = [{"path": "~/Docs", "index": True}]
        w.save()
        real = {"documents": 2, "pieces": 4, "read_s": 1.0, "embed_s": 9.0, "chunks_timed": 4}
        sample = json.loads(json.dumps(SAMPLE))
        with mock.patch.object(E, "take_sample", lambda *a, **k: sample), \
                mock.patch.object(E, "real_work", lambda env: real), contextlib.redirect_stdout(io.StringIO()) as out:
            d = E.compare()
            E._print_compare(d)
        self.assertEqual((d["estimate"]["documents"], d["real_s"]), (2, 10.0))
        self.assertEqual(d["off_percent"], round(100 * (d["estimate"]["seconds"] - 10) / 10, 1))
        self.assertIn("off by: ", out.getvalue())
