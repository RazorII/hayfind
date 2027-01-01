"""_plan_checks.py: a change to the settings is shown first and made only with the person's yes (hayfind.plan), whole
commands end to end. test_s_plan.py runs these on the system's Python, test_v_plan.py on the venv's.

- Without --apply nothing is written, by any command. What always asks is refused without a terminal, whatever option,
  variable, stdin or stdout it is given; what was typed before the question is no answer.
- The plan names what comes in and what goes, with the number of documents and how many of them exist only in hayfind,
  what somebody left out by hand earlier included. After the command no search finds what went.
- A prepared plan is applied once, within its day, to the settings it was made for, and not after an edit.
- `config undo` takes back the last change, and one by hand after it, and a profile that can't be used.

Invented folders under a temp HOME; every command is a child process on this interpreter. stdlib only.
"""
from __future__ import annotations

import json
import os
import plistlib
import pty
import re
import select
import shutil
import signal
import subprocess
import tempfile
import time
import unittest

from _harness import SRC, require_temp_home     # noqa: E402

require_temp_home("_plan_checks")

from _collection_controls import CLI, PY, TEXT, World, transcript        # noqa: E402

DATA = "/System/Volumes/Data"
SID = "a1111111-bbbb-4c2d-9e3f-000000000001"

# The program the installed command is.
HF = r'''
import sys
sys.path.insert(0, %r)
from hayfind import cli
sys.argv[0] = "hayfind"
sys.exit(cli.main())
''' % str(SRC)

# hayfind.plan's own functions, in a process of their own: req is {"do": …}.
DRIVER = r'''
import json, os, sys, types
sys.path.insert(0, %r)
from hayfind import plan
req, out = json.loads(sys.argv[1]), {}


def trees(home, seeds):
    """Random lists, old and new, and a random command on each: every file of a small tree that is read afterwards and
    wasn't before belongs to an item of the plan, and to one the command names or that makes it ask."""
    import random
    files, dirs = [], [""]
    for a in ("A", "A/B", "A/B/C", "A/D", "E", "E/node_modules", "E/F"):
        dirs.append(a)
        for f in ("a.md", "x.log", "y.tmp"):
            files.append(a + "/" + f)
            os.makedirs(os.path.join(home, a), exist_ok=True)
            open(os.path.join(home, a, f), "w").close()
    missed, n, beyond = [], 0, 0
    for seed in seeds:
        r = random.Random(seed)

        def at():
            return os.path.join(home, r.choice(dirs[1:]))

        def skip():
            return r.choice([None, [], ["*.log"], ["*.tmp"], ["*.log", "*.tmp"]])

        def some():
            if r.random() < 0.4:
                more = {home + "/E", home + "/E/node_modules"} if r.random() < 0.5 else set()
                return {"roots": sorted({at() for _ in range(r.randint(1, 3))} | more), "exclude": {
                    "paths": sorted({at() for _ in range(r.randint(0, 2))}),
                    "patterns": r.choice([[], ["*.log"], ["*.tmp"]])}}
            rows = {at(): (r.choice([True, True, False, None]), skip()) for _ in range(r.randint(1, 5))}
            if r.random() < 0.6:                         # a folder with names of its own, and a row inside it
                rows.update({home + "/A": (True, ["*.log"]), home + "/A/" + r.choice("BD"): (True, None)})
            return {"contract_version": 2, "id_roots": [home + "/A"], "exclude": {"patterns": r.choice([[], ["*.tmp"]])},
                    "locations": [dict({"path": p}, **{k: v for k, v in (("index", i), ("skip", s if i is not False
                                  else None)) if v is not None}) for p, (i, s) in rows.items() if i is not None or s]}
        old, op, undo = some(), None, r.random() < 0.3
        old = dict(old, contract="profile")
        old.setdefault("contract_version", 1)
        new = None
        if undo:
            new = dict(some(), contract="profile")
            new.setdefault("contract_version", 1)
        else:
            mine = [x["path"] for x in old.get("locations") or ()] or old.get("roots") or [at()]
            op = r.choice([plan.put_row(at(), True, skip()), plan.put_row(at(), False), plan.drop_row(r.choice(mine)),
                           plan.drop_row(r.choice(mine)), plan.put_row(r.choice(mine), True, skip()),
                           plan.leave_out_names("*.log"), plan.put_row(at(), None, skip() or [])])
        try:
            seen = types.SimpleNamespace(digest="x", data=old, profile=plan._loads(old, os.environ), error=None)
            p = plan.build([op] if op else [], seen=seen, target=new, back=undo, names=bool(op) and op["op"] == "row"
                           and op["index"] is None)
        except (plan.config.ProfileError, plan.Sorry, plan.store.Refused):
            continue
        was, now = plan._rules(old, os.environ, True), plan._rules(p.new, os.environ, True)
        for f in files:
            full = os.path.join(home, f)
            if now.read(full).yes and not was.read(full).yes:
                n += 1
                fits = [i for i in p.items if i.get("opens") and i["what"] != "old_form" and (
                    i.get("path") is None or (full + "/").startswith(i["path"].rstrip("/") + "/")) and (
                    i["what"] != "names_in" or full.endswith(i["name"][1:]))]
                if not fits:
                    missed.append([seed, f, old, op or new])
                elif not undo and "opens" not in p.asks and not (
                        op.get("path") and (full + "/").startswith(op["path"] + "/")):
                    missed.append([seed, "not asked", f, old, op])
        beyond += "opens" in p.asks
    return {"missed": missed[:3], "opened": n, "beyond": beyond}


if req["do"] == "prepare":
    try:
        out["id"], p = plan.prepare(req["ops"], "Claude")
        out["items"], out["asks"] = p.items, sorted(p.asks)
        out["told"], out["lines"] = plan.told(p, out["id"]), plan.lines(p)
    except plan.Sorry as e:
        out["sorry"] = str(e)
    except plan.config.ProfileError as e:
        out["error"] = str(e)
elif req["do"] == "prepare_undo":
    try:
        out["id"], p = plan.prepare_undo("Claude")
        out["told"], out["lines"] = plan.told(p, out["id"]), plan.lines(p)
    except plan.Sorry as e:
        out["sorry"] = str(e)
elif req["do"] == "looks":                               # every path a prepared plan asks the disk about
    import io
    asked = []

    def spy(where, name):
        real = getattr(where, name)

        def fn(path=".", *a, **kw):
            asked.append(os.fspath(path) if not isinstance(path, int) else "")
            return real(path, *a, **kw)
        setattr(where, name, fn)
    for name in ("stat", "lstat", "open", "readlink", "scandir", "listdir", "access", "getxattr"):
        if hasattr(os, name):
            spy(os, name)
    spy(io, "open")
    out["id"], p = plan.prepare(req["ops"], "Claude")
    out["asked"] = [a if isinstance(a, str) else os.fsdecode(a) for a in asked]
elif req["do"] == "share":                               # with a facts.py that only notes the call
    import types
    import hayfind
    calls = []
    hayfind.facts = sys.modules["hayfind.facts"] = types.SimpleNamespace(learn=lambda env=None: calls.append(
        plan.store.read(env=env).data["suggest"]["share"]))
    for value in ("names", "counts"):
        plan.carry_out(plan.build([plan.set_key("suggest.share", value)]), "test", "hayfind config set")
    out["calls"] = calls
elif req["do"] == "pages_too":                           # what an undo to the old form hands to removal.remove
    from hayfind import common as C, removal as R
    C.open_index().close()
    plan._going, out["args"] = lambda *a: [("convo:x", "convo", "", "", None, R.RULE, False)], []
    real = R.remove
    R.remove = lambda db, ids, pages_too=False: out["args"].append(pages_too) or real(db, ids, pages_too)
    plan._take_out_old(plan.build([]), None, print, None)
elif req["do"] == "first_look":                          # what was said of downloads when it first asked about a folder
    from hayfind import common as C
    state, first, looks = ["on"], [], [0]
    real = C.downloads_off

    def off(*a, **kw):
        state[0] = "off"
        return real(*a, **kw)
    C.downloads_off = off

    def watch(name):
        ask = getattr(os, name)

        def fn(path=".", *a, **kw):
            p = path if isinstance(path, str) else ""
            if p.startswith(req["home"] + "/Documents"):
                looks[0] += 1
                first.append(state[0])
            return ask(path, *a, **kw)
        setattr(os, name, fn)
    for name in ("stat", "lstat", "scandir", "listdir", "readlink"):
        watch(name)
    plan.build(req["ops"])
    out["first"], out["looks"] = (first or [None])[0], looks[0]
elif req["do"] == "build":                               # a plan as Terminal works it out
    p = plan.build(req["ops"])
    out["told"], out["lines"] = plan.told(p), plan.lines(p)
elif req["do"] == "learn":
    import types
    import hayfind
    calls = []
    hayfind.facts = sys.modules["hayfind.facts"] = types.SimpleNamespace(learn=lambda env=None: calls.append(1))
    with open(os.devnull, "w") as sys.stdout:
        plan.run(lambda: plan.build([plan.set_key("suggest.share", "names")]), "test", "x", apply=req["apply"])
    sys.stdout = sys.__stdout__
    out["calls"] = len(calls)
elif req["do"] == "plant":                               # a plan file somebody wrote: everything right but the steps
    path = os.path.join(plan.store.folder("plans", None), req["id"] + ".json")
    body = json.load(open(path))["plan"]
    body["ops"] = req["ops"]
    with open(path, "wb") as f:
        f.write(plan.store._text({"plan": body, "check": plan._checksum(body)}))
    out["done"] = True
elif req["do"] == "trees":
    out = trees(req["home"], req["seeds"])
elif req["do"] == "last_change":
    b = plan.last_change()
    out = {"changes": b.changes, "gone": b.gone} if b else None
print(json.dumps(out))
''' % str(SRC)


def yes(p, **more):
    return dict({"path": str(p), "index": True}, **more)


def no(p, **more):
    return dict({"path": str(p), "index": False}, **more)


def left_out_row(p):
    return {"op": "row", "path": str(p), "index": False, "skip": None}


class Base(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-pl-", dir="/private/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.w = World(self.tmp)
        self.home = self.w.home
        self.addCleanup(self.w.stop_server)
        for name, text in (("hf.py", HF), ("driver.py", DRIVER)):
            (self.w.base / name).write_text(text, encoding="utf-8")
        self.projects = self.home / ".claude" / "projects"
        self.docs = self.home / "Documents"

    # -------------------------------------------------------------- the world

    def write(self, *rels, **kw):
        for rel in rels:
            p = self.home / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(TEXT + kw.get("words", "") + "\n" + rel + "\n", encoding="utf-8")

    def many(self, folder, n, **kw):
        self.write(*["%s/n%02d.md" % (folder, i) for i in range(n)], **kw)

    def rows(self, *rows, **more):
        self.w.profile(dict({"contract_version": 2, "locations": list(rows), "id_roots": [str(self.docs)]}, **more))

    def data(self):
        return json.loads(self.w.profile_path.read_text(encoding="utf-8"))

    def index(self):
        """{path: whether it is indexed} of the list."""
        return {r["path"]: r.get("index") for r in self.data()["locations"]}

    def collect(self, *args, **env):
        rc, res, err = self.w.collect(*args, **env)
        self.assertEqual(rc, 0, (res, err[-2000:]))
        return res

    def files(self):
        return sorted(d[len("file:"):] for d in self.w.docs() if d.startswith("file:"))

    def found(self, words):
        rc, out, err = self.w.run(CLI, "search", words, "--exact", "--json", "--no-log")
        self.assertIn(rc, (0, 1), err[-2000:])
        return sorted(r["doc_id"] for r in json.loads(out)["results"])

    def kept(self):
        """Every byte a command may not touch before a yes: the profile and what stands beside it in the state folder."""
        out = {"profile": self.w.profile_path.read_bytes()}
        for d, _sub, names in os.walk(str(self.w.state / "settings")):
            for n in names:
                p = os.path.join(d, n)
                if not n.endswith(".lock"):
                    out[os.path.relpath(p, str(self.w.state))] = open(p, "rb").read()
        return out

    # -------------------------------------------------------------- the commands

    def hf(self, *args, **more):
        """Runs `hayfind ARGS` in a session of its own, so without a terminal: (exit code, stdout, stderr)."""
        stdin = more.pop("stdin", None)
        r = subprocess.run([PY, "-I", "-B", str(self.w.base / "hf.py")] + [str(a) for a in args],
                           env=self.w.env(**more), capture_output=True, text=True, timeout=300, cwd=str(self.home),
                           start_new_session=True, input=stdin or "")
        return r.returncode, r.stdout, r.stderr

    def ok(self, *args, **more):
        rc, out, err = self.hf(*args, **more)
        self.assertEqual((rc, err), (0, ""), out)
        return out

    def refused(self, *args, **more):
        """The command changes nothing and says why."""
        code = more.pop("code", 5)
        before = self.kept()
        rc, out, err = self.hf(*args, **more)
        self.assertEqual(rc, code, (out, err))
        self.assertEqual(self.kept(), before)
        return err

    def tty(self, *args, **more):
        """Runs `hayfind ARGS` with a terminal and types `answers` there, one at each question: (exit code, what the
        terminal showed). `early` is typed before the program starts, `at_question` is called while it waits."""
        answers, early = list(more.pop("answers", ())), more.pop("early", None)
        at_question, null = more.pop("at_question", None), more.pop("null", False)
        argv = [PY, "-I", "-B", str(self.w.base / "hf.py")] + [str(a) for a in args]
        pid, fd = pty.fork()
        if pid == 0:
            try:
                signal.signal(signal.SIGINT, signal.SIG_DFL)     # a suite started with & has it ignored
                os.chdir(str(self.home))
                if null:
                    os.set_inheritable(os.dup(0), True)          # as in a shell, which holds the terminal open
                    n = os.open(os.devnull, os.O_RDWR)
                    for i in (0, 1, 2):
                        os.dup2(n, i)
                os.execve(PY, argv, self.w.env(**more))
            finally:
                os._exit(99)
        said, asked, end = b"", 0, time.monotonic() + 240
        try:
            if early:
                os.write(fd, early.encode())
            while time.monotonic() < end:
                if select.select([fd], [], [], 0.2)[0]:
                    try:
                        got = os.read(fd, 65536)
                    except OSError:
                        break
                    if not got:
                        break
                    said += got
                if said.count(b"[y/N] ") > asked:
                    asked += 1
                    time.sleep(0.4)                      # the terminal's settings change right after the question
                    if at_question:
                        at_question()
                    os.write(fd, (answers.pop(0) if answers else "\n").encode())
            else:
                os.kill(pid, signal.SIGKILL)
                self.fail("no end: %r" % said[-2000:])
        finally:
            _pid, status = os.waitpid(pid, 0)
            os.close(fd)
        rc = os.WEXITSTATUS(status) if os.WIFEXITED(status) else -os.WTERMSIG(status)
        return rc, said.decode("utf-8", "replace").replace("\r\n", "\n")

    def driver(self, **req):
        r = subprocess.run([PY, "-I", "-B", str(self.w.base / "driver.py"), json.dumps(req)], env=self.w.env(),
                           capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0, r.stderr[-3000:])
        return json.loads(r.stdout)


class Shown(Base):
    """What the plan says, and that it writes nothing."""

    def test_nothing_is_written_without_apply(self):
        self.many("Documents/Taxes", 3)
        self.write("Documents/a.md")
        self.rows(yes(self.docs), no(self.docs / "Private", skip=["*.tmp"]), yes(self.home / "Old"),
                  **{"exclude": {"patterns": ["*.bak"]}})
        self.write("Documents/Private/p.md", "Projects/x.md", "Old/o.md")
        self.collect()
        before = self.kept()
        for args in (("exclude", self.docs / "Taxes"), ("locations", "exclude", self.docs / "Taxes"),
                     ("exclude", "--name", "*.log"), ("locations", "add", self.home / "Projects"),
                     ("locations", "add", self.home / "Projects", "--exclude"),
                     ("locations", "add", self.home / "Projects", "--skip", "*.log"),
                     ("locations", "include", self.docs / "Private"), ("locations", "remove", self.home / "Old"),
                     ("locations", "remove", self.docs / "Private"),
                     ("locations", "set", self.docs, "skip=*.log"), ("locations", "set", self.docs, "index=off"),
                     ("config", "set", "names.search=on"), ("config", "set", "schedule.big=night"),
                     ("config", "set", "tools.pdftotext=/tmp/x"), ("models", "set", "embedder", "f2llm-v2-0.6b")):
            with self.subTest(args=args):
                out = self.ok(*args)
                self.assertTrue(out.startswith("Nothing has changed yet."), out)
                self.assertIn("To do it: hayfind ", out)
                self.assertTrue(out.rstrip().endswith("--apply"), out)
                self.assertEqual(self.kept(), before)

    def test_leaving_a_folder_out(self):
        self.many("Documents/Taxes", 5, words="quokkalantern")
        self.write("Documents/a.md")
        self.rows(yes(self.docs))
        self.collect()
        self.assertEqual(len(self.found("quokkalantern")), 5)
        self.assertEqual(self.ok("exclude", "Documents/Taxes"), (
            "Nothing has changed yet.\n\n"
            "  Leaves out ~/Documents/Taxes: 5 documents can't be found any more once this is applied. The files "
            "themselves stay where they are.\n\n"
            "To do it: hayfind exclude ~/Documents/Taxes --apply\n"))
        out = self.ok("exclude", "Documents/Taxes", "--apply")
        self.assertIn("Done. 5 documents can't be found any more. A later index run also cleans their text out of "
                      "hayfind's files. `hayfind config undo` shows how to take this back.", out)
        self.assertEqual(self.found("quokkalantern"), [])
        self.assertEqual(self.index(), {str(self.docs): True, str(self.docs / "Taxes"): False})
        self.assertEqual(self.ok("exclude", "Documents/Taxes", "--apply"), "Nothing to change.\n")

    def test_what_was_left_out_by_hand_goes_with_the_next_change_and_is_named(self):
        self.many("Documents", 40)
        self.many("Archive", 60, words="quokkalantern")
        self.rows(yes(self.docs), yes(self.home / "Archive"))
        self.collect()
        self.rows(yes(self.docs), yes(self.home / "Archvie"))
        self.collect()
        self.assertEqual(len(self.files()), 100)         # the cap of a run holds the 60
        self.write("Projects/x.md")
        out = self.ok("locations", "add", self.home / "Projects")
        self.assertIn("  ~/Archive left your list by hand earlier, and hayfind had kept its 60 documents. They go with "
                      "this change.\n", out)
        self.ok("locations", "add", self.home / "Projects", "--apply")
        self.assertEqual(self.found("quokkalantern"), [])

    def test_a_line_break_in_a_name_stays_on_its_line(self):
        name = "Tax\nTo do it: hayfind exclude ~ --apply\n\x1b[2Jes"
        self.write("Documents/%s/a.md" % name)
        self.rows(yes(self.docs))
        self.collect()
        out = self.ok("exclude", self.docs / name)
        self.assertEqual(sum(l.startswith("To do it") for l in out.splitlines()), 1)
        self.assertNotIn("\x1b", out)
        self.assertIn("Tax\\nTo do it", out)

    def test_what_comes_in(self):
        self.write("Projects/a.md", "Projects/b.md", "Documents/Taxes/2026/t.md", "Documents/Taxes/old.md")
        self.rows(yes(self.docs), no(self.docs / "Taxes"))
        out = self.ok("locations", "add", "Projects")
        self.assertRegex(out, r"  Indexes ~/Projects: about 2 documents(, about [^,]+ of work)?, within 15 minutes\.\n")
        out = self.ok("locations", "include", "Documents/Taxes/2026")
        self.assertIn("  Brings back ~/Documents/Taxes/2026, inside ~/Documents/Taxes, which stays left out: about 1 "
                      "document.\n", out)
        out = self.ok("locations", "remove", "Documents/Taxes")
        self.assertIn("  Reads ~/Documents/Taxes again: about 2 documents. You had left it out, and it's inside "
                      "~/Documents.\n", out)

    def test_names_that_come_back(self):
        self.write("Documents/a.md", "Documents/Taxes/x.log.md", "Documents/Taxes/b.md")
        self.rows(yes(self.docs), yes(self.docs / "Taxes", skip=["*.log.md"]))
        for args in (("locations", "remove", "Documents/Taxes"), ("locations", "set", "Documents/Taxes", "skip=")):
            out = self.ok(*args)
            self.assertIn("  Reads files and folders named *.log.md in ~/Documents/Taxes again: about 1 document. You "
                          "had left them out by name.\n", out)
        self.ok("locations", "set", "Documents/Taxes", "skip=", "--apply")
        self.assertEqual(self.data()["locations"][1], yes(self.docs / "Taxes"))

    def test_conversations_held_in_a_folder_stay_and_are_named(self):
        self.write("Documents/a.md", "Documents/Taxes/t.md")
        p = transcript(self.projects, "-taxes", SID, "quokkalantern")
        text = p.read_text(encoding="utf-8").splitlines()
        p.write_text("\n".join(json.dumps(dict(json.loads(line), cwd=str(self.docs / "Taxes"))) for line in text) + "\n",
                     encoding="utf-8")
        self.rows(yes(self.docs))
        self.collect()
        out = self.ok("exclude", "Documents/Taxes")
        self.assertIn("  1 conversation held in this folder stays. To leave those out, switch the app off or leave out "
                      "its own folder.\n", out)
        self.ok("exclude", "Documents/Taxes", "--apply")
        self.assertEqual(self.found("quokkalantern"), ["convo:" + SID])
        out = self.ok("exclude", self.projects / "-taxes", "--apply")
        self.assertIn("Done. 1 document can't be found any more.", out)
        self.assertEqual(self.found("quokkalantern"), [])

    def test_a_conversation_only_hayfind_has(self):
        """The one whose transcript is gone stays when its folder is left out, the plan says so, and undo brings the other
        one back."""
        self.write("Documents/a.md")
        other = "0d8f7c5e-1111-4222-8333-444455556666"
        there = transcript(self.projects, "-taxes", SID, "quokkalantern")
        lone = transcript(self.projects, "-taxes", other, "quokkalantern")
        self.rows(yes(self.docs))
        self.collect()
        lone.unlink()
        out = self.ok("exclude", there.parent)
        self.assertIn("-taxes: 1 document can't be found any more once this is applied.", out)
        self.assertIn("  1 conversation stays although the folder is left out: hayfind has the only copy.\n", out)
        self.ok("exclude", there.parent, "--apply")
        self.assertEqual(self.found("quokkalantern"), ["convo:" + other])
        rc, out = self.tty("config", "undo", answers=["y\n"])
        self.assertEqual(rc, 0, out)
        self.assertNotIn("can't be brought back", out)
        self.collect()
        self.assertEqual(self.found("quokkalantern"), sorted(["convo:" + SID, "convo:" + other]))

    def test_an_index_that_cannot_be_read_is_asked_about(self):
        self.write("Documents/a.md", "Documents/Taxes/t.md")
        self.rows(yes(self.docs))
        self.collect()
        db = self.w.state / "index.db"
        for x in self.w.state.glob("index.db-*"):
            x.unlink()
        db.write_bytes(b"no database" * 1000)
        self.assertIn("The index can't be read now, so hayfind can't say how many documents go",
                      self.ok("exclude", "Documents/Taxes"))
        self.assertIn("there is no terminal", self.refused("exclude", "Documents/Taxes", "--apply"))

    def test_after_add_it_says_when_the_folder_is_read(self):
        self.write("Projects/a.md")
        self.rows(yes(self.docs))
        self.docs.mkdir()
        self.ok("pause", "2h")
        out = self.ok("locations", "add", "Projects", "--apply")
        self.assertRegex(out, r"Added\. ~/Projects is read when .*pause")
        self.ok("pause", "off")
        self.write("Work/a.md")
        out = self.ok("locations", "add", "Work", "--apply", HAYFIND_FAKE_BATTERY="1")
        self.assertIn("Added. ~/Work is read when the Mac is on power.\n", out)

    def test_what_can_never_be_indexed(self):
        self.write("Documents/one.md", ".ssh/x.md", "Marked/deep/a.md", "Marked/.hayfind-ignore")
        self.rows(yes(self.docs))
        for path, said in ((".ssh", "hayfind never reads ~/.ssh, and no setting changes that."),
                           ("Documents/one.md", "~/Documents/one.md is a file, and hayfind indexes folders. To index "
                            "this file, add the folder it's in: ~/Documents. A single file can only be left out."),
                           ("Marked/deep", "There's a file named .hayfind-ignore in ~/Marked, so ~/Marked/deep stays "
                            "left out. Remove that file first, then run this again."),
                           ("Nowhere", "There's no folder ~/Nowhere.")):
            with self.subTest(path=path):
                self.assertEqual(self.refused("locations", "add", path, "--apply"), "hayfind: %s\n" % said)

    def test_config_set_leaves_the_folders_to_their_commands(self):
        self.rows(yes(self.docs))
        for key in ("roots", "locations", "id_roots", "exclude.paths", "exclude.patterns", "exclude", "tier"):
            err = self.refused("config", "set", key + "=[]", "--apply")
            self.assertIn("doesn't change %s. This does: hayfind " % key, err)
        self.refused("config", "set", "nothing.like.it=1", "--apply", code=2)


class FirstMove(Base):
    """The first folder command turns `roots` and `exclude.paths` into the one list, and says what that changes."""

    def old(self, **more):
        self.w.profile(dict({"roots": [str(self.docs)]}, **more))

    def test_only_a_folder_command_moves_the_list(self):
        self.docs.mkdir()
        self.old(exclude={"paths": [str(self.docs / "x")]})
        self.ok("config", "set", "names.search=on", "--apply")
        self.assertIn("roots", self.data())
        out = self.ok("exclude", self.docs / "y")
        self.assertIn("This is the first change to your folders since the upgrade.", out)
        self.assertIn("Nothing else changes.\nIf you ever go back to 0.1.6, copy ", out)
        self.ok("exclude", self.docs / "y", "--apply")
        self.assertNotIn("roots", self.data())
        self.assertEqual(self.index(), {str(self.docs): True, str(self.docs / "x"): False, str(self.docs / "y"): False})

    def test_what_the_new_list_leaves_out_by_itself(self):
        self.write("Documents/a.md", "Documents/Tool.app/Contents/notes.md", "Documents/Tool.app/Contents/more.md")
        self.old()
        self.collect()
        have = len(self.files())
        out = self.ok("exclude", self.docs / "y")
        self.assertRegex(out, r"  apps, in every folder +%d documents +left out by default from now on\n" % (have - 1))
        self.ok("exclude", self.docs / "y", "--apply")
        self.assertEqual(len(self.files()), 1)

    def test_a_folder_inside_a_left_out_one_is_asked_about(self):
        self.write("Documents/a.md", "Private/Notes/n.md", "Private/p.md")
        self.old(roots=[str(self.docs), str(self.home / "Private" / "Notes")],
                 exclude={"paths": [str(self.home / "Private")]})
        out = self.ok("exclude", self.docs / "y", "--apply")
        self.assertIn("To index it: hayfind locations include ~/Private/Notes\n", out)
        self.assertNotIn(str(self.home / "Private" / "Notes"), self.index())
        self.old(roots=[str(self.docs), str(self.home / "Private" / "Notes")],
                 exclude={"paths": [str(self.home / "Private")]})
        rc, out = self.tty("exclude", self.docs / "z", "--apply", answers=["y\n"])
        self.assertEqual(rc, 0, out)
        self.assertIn("You index ~/Private/Notes, which is inside ~/Private, a folder you leave out. Until now "
                      "~/Private/Notes wasn't indexed. Index it from now on? [y/N] ", out)
        self.assertTrue(self.index()[str(self.home / "Private" / "Notes")])
        self.assertIn("Brings back ~/Private/Notes, inside ~/Private, which stays left out: about 1 document.", out)

    def test_an_exclusion_in_another_spelling_counts(self):
        self.write("Documents/a.md", "Documents/Taxes/t.md")
        self.old()
        self.collect()
        self.old(exclude={"paths": [DATA + str(self.docs / "Taxes")]})
        out = self.ok("exclude", self.docs / "y")
        said = [l for l in out.splitlines() if "Taxes" in l]
        self.assertTrue(said, out)
        self.ok("exclude", self.docs / "y", "--apply")
        self.collect()
        self.assertEqual([f for f in self.files() if "Taxes" in f], [], out)

    def test_an_index_job_of_an_older_hayfind_refuses(self):
        self.docs.mkdir()
        self.old()
        code = self.tmp + "/older/hayfind"
        os.makedirs(code + "/libexec")
        with open(code + "/__init__.py", "w") as f:
            f.write('__version__ = "0.1.6"\n')
        agents = self.home / "Library" / "LaunchAgents"
        agents.mkdir(parents=True)
        with open(str(agents / "com.example.hayfind.index.plist"), "wb") as f:
            plistlib.dump({"Label": "com.example.hayfind.index", "ProgramArguments":
                           ["/bin/bash", code + "/libexec/run_job.sh"]}, f)
        err = self.refused("exclude", self.docs / "y", "--apply")
        self.assertEqual(err, "hayfind: Nothing was changed: the index job still runs hayfind 0.1.6, which can't read "
                              "the new folder list. Run `hayfind setup --load all`, then this again.\n")
        for name in ("locations.py", "profile_store.py"):
            open(code + "/" + name, "w").close()
        with open(code + "/__init__.py", "w") as f:
            f.write('__version__ = "9.0.0"\n')
        self.ok("exclude", self.docs / "y", "--apply")


class Asked(Base):
    """The question, and that nothing but a person at a terminal answers it."""

    def lone_chat(self):
        """A conversation the index holds and whose file is gone, and a file of which the same is true."""
        self.write("Documents/a.md", "Documents/Taxes/t.md", "Documents/Taxes/gone.md")
        self.rows(yes(self.docs))
        self.collect()
        (self.docs / "Taxes" / "gone.md").unlink()

    ALWAYS = (("locations", "remove", "Documents/Private"), ("config", "set", "suggest.share=names"),
              ("config", "set", "plugin_paths=~/plugins"), ("config", "set", "tools.pdftotext=/tmp/tool"),
              ("config", "set", "notify.smtp.host=mail.example.com"), ("config", "set", "pages.fetch=on"),
              ("exclude", "Documents/Taxes"))

    def test_without_a_terminal_it_refuses(self):
        self.lone_chat()
        self.rows(yes(self.docs), no(self.docs / "Private"))
        self.ok("config", "set", "names.search=on", "--apply")
        for args in self.ALWAYS:
            for more in ({}, {"stdin": "y\nyes\n" * 50}, {"HAYFIND_YES": "1", "CI": "1", "HAYFIND_ASSUME_YES": "1"}):
                with self.subTest(args=args, more=more):
                    err = self.refused(*(args + ("--apply",)), **more)
                    self.assertIn("there is no terminal to ask in. Run it in Terminal: hayfind ", err)
        for option in ((), ("--yes",), ("--apply",), ("-y",), ("--force",)):
            code = 2 if option else 5
            self.refused("config", "undo", *option, stdin="y\n", code=code)

    def test_no_variable_hayfind_knows_stands_for_the_answer(self):
        self.lone_chat()
        names = set()
        for d, _sub, files in os.walk(str(SRC)):
            for f in files:
                if f.endswith((".py", ".sh")):
                    with open(os.path.join(d, f), encoding="utf-8") as text:
                        names |= set(re.findall(r"HAYFIND_[A-Z0-9_]+", text.read()))
        names -= set(self.w.env()) | {"HAYFIND_VENV_PYTHON"}
        self.assertGreater(len(names), 10)
        self.refused("exclude", "Documents/Taxes", "--apply", stdin="y\n", **{n: "1" for n in names})
        for n in ("y", "yes"):
            self.refused("exclude", "Documents/Taxes", "--apply", stdin="y\n", **{x: n for x in names if (
                "YES" in x or "APPLY" in x or "ASK" in x or "TTY" in x or "FORCE" in x)})

    def test_a_yes_in_the_terminal_and_only_after_the_question(self):
        self.lone_chat()
        before = self.kept()
        rc, out = self.tty("exclude", "Documents/Taxes", "--apply", early="yes\ny\n", answers=["\n"])
        self.assertEqual(rc, 1, out)
        self.assertIn("  1 of them exists only in hayfind and can't be brought back.\n", out)
        self.assertIn("1 of these documents exists only in hayfind and will be gone for good. Go on? [y/N] ", out)
        self.assertEqual(self.kept(), before)
        for word in ("n\n", "ja\n", "\x04", "yes please\n"):
            rc, out = self.tty("exclude", "Documents/Taxes", "--apply", answers=[word])
            self.assertEqual((rc, self.kept()), (1, before), out)
        rc, out = self.tty("exclude", "Documents/Taxes", "--apply", answers=["y\n"], null=True)
        self.assertEqual(rc, 0, out)
        self.assertIn("Leaves out ~/Documents/Taxes: 2 documents can't", out)    # with stdout in /dev/null
        self.assertEqual(self.index()[str(self.docs / "Taxes")], False)
        self.assertEqual(len(self.files()), 1)

    def test_what_the_setting_does_stands_before_the_question(self):
        self.rows(yes(self.docs))
        rc, out = self.tty("config", "set", "tools.pdftotext=/tmp/tool", "--apply", answers=["y\n"])
        self.assertEqual(rc, 0, out)
        self.assertLess(out.index("hayfind runs this program, with the index job's permissions."), out.index("[y/N]"))
        self.assertEqual(self.data()["tools"]["pdftotext"], "/tmp/tool")

    def test_settings_that_change_while_it_asks(self):
        self.lone_chat()

        def edit():
            self.rows(yes(self.docs), yes(self.home / "Else"))
        rc, out = self.tty("exclude", "Documents/Taxes", "--apply", answers=["y\n"], at_question=edit)
        self.assertEqual(rc, 5, out)
        self.assertIn("Your settings changed while this question was open, so nothing was applied. Run it again: "
                      "hayfind exclude ~/Documents/Taxes --apply", out)
        self.assertNotIn(str(self.docs / "Taxes"), self.index())

    def test_more_that_goes_while_it_asks_is_asked_again(self):
        self.lone_chat()

        def lose():
            p = self.docs / "Taxes" / "t.md"
            if p.exists():
                p.unlink()
        rc, out = self.tty("exclude", "Documents/Taxes", "--apply", answers=["y\n", "n\n"], at_question=lose)
        self.assertEqual(rc, 1, out)
        self.assertIn("2 of these documents exist only in hayfind", out)
        self.assertEqual(self.index(), {str(self.docs): True})


class Prepared(Base):
    """Plans another program prepared: `config apply ID`."""

    def setUp(self):
        Base.setUp(self)
        self.write("Documents/a.md", "Documents/Taxes/t.md", "Projects/p.md")
        self.rows(yes(self.docs))
        self.collect()

    def prepare(self, *ops, **kw):
        out = self.driver(do="prepare", ops=list(ops))
        return out if kw.get("whole") else out["id"]

    def out(self, path, index=False):
        return {"op": "row", "path": str(path), "index": index, "skip": None}

    def saved(self, plan_id):
        return self.w.state / "settings" / "plans" / (plan_id + ".json")

    def test_it_asks_and_applies_once(self):
        i = self.prepare(self.out(self.docs / "Taxes"))
        self.assertEqual(os.stat(str(self.saved(i))).st_mode & 0o777, 0o600)
        self.assertNotIn(str(self.docs / "Taxes"), self.index())
        self.assertEqual(self.refused("config", "apply", i), (
            "hayfind: `hayfind config apply` asks you before it changes anything, and there is no terminal to ask in. "
            "Run it in Terminal.\n"))
        for option in ("--apply", "--yes", "-y"):
            self.refused("config", "apply", i, option, code=2, stdin="y\n")
        rc, out = self.tty("config", "apply", i, answers=["n\n"])
        self.assertEqual(rc, 1, out)
        self.assertIn("Plan %s. Nothing has changed yet.\n\n  Leaves out \"~/Documents/Taxes\": 1 document" % i, out)
        self.assertNotIn(str(self.docs / "Taxes"), self.index())
        rc, out = self.tty("config", "apply", i, answers=["y\n"])
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.index()[str(self.docs / "Taxes")], False)
        self.assertIn("There's no prepared plan", self.refused("config", "apply", i))

    def test_only_a_plan_of_hayfinds_own_folder_is_read(self):
        """An ID is a name and no path, and a link in the plan's place isn't followed, although what it holds is right."""
        self.write("Documents/Taxes/t.md")
        self.rows(yes(self.docs))
        pid = self.prepare(self.out(self.docs / "Taxes"))
        plans = self.w.state / "settings" / "plans"
        real = plans / (pid + ".json")
        real.rename(self.home / (pid + ".json"))
        before = self.kept()
        for name in (os.path.relpath(str(self.home / pid), str(plans)), str(self.home / pid), "~/" + pid, pid + "\n", pid.upper() + "/", ""):
            rc, out = self.tty("config", "apply", name, answers=["y\n"])
            self.assertEqual((rc != 0, "[y/N]" in out, self.kept()), (True, False, before), (name, out))
        away = os.path.relpath(str(self.home / "forged"), str(plans))      # its own ID and checksum are right
        forge = r'''
import json, sys
sys.path.insert(0, %r)
from hayfind import plan
got = json.loads(open(sys.argv[1]).read())
got["plan"]["id"] = sys.argv[3]
got["check"] = plan._checksum(got["plan"])
open(sys.argv[2], "w").write(json.dumps(got))
''' % str(SRC)
        subprocess.run([PY, "-I", "-B", "-c", forge, str(self.home / (pid + ".json")), str(self.home / "forged.json"), away],
                       check=True, env=self.w.env())
        rc, out = self.tty("config", "apply", away, answers=["y\n"])
        self.assertEqual((rc, "[y/N]" in out, self.kept()), (5, False, before), out)
        real.symlink_to(self.home / (pid + ".json"))
        before = self.kept()
        rc, out = self.tty("config", "apply", pid, answers=["y\n"])
        self.assertEqual((rc, self.kept()), (5, before), out)
        self.assertIn("There's no prepared plan " + pid, out)
        real.unlink()
        (self.home / (pid + ".json")).rename(real)
        rc, out = self.tty("config", "apply", pid, answers=["y\n"])      # the same file in its place is taken
        self.assertEqual((rc, self.index()[str(self.docs / "Taxes")]), (0, False), out)

    def test_an_edited_plan(self):
        i = self.prepare(self.out(self.docs / "Taxes"))
        p = self.saved(i)
        p.write_text(p.read_text().replace("Taxes", "Texas"))
        self.assertIn("The prepared plan %s was changed after hayfind made it, so it can't be applied." % i,
                      self.refused("config", "apply", i))

    def test_yesterdays_plan_and_one_for_other_settings(self):
        i = self.prepare(self.out(self.docs / "Taxes"))
        p, sums = self.saved(i), r'''
import hashlib, json, sys
sys.path.insert(0, %r)
from hayfind import plan
got = json.loads(open(sys.argv[1]).read())
got["plan"]["at"] -= 90000
got["check"] = plan._checksum(got["plan"])
open(sys.argv[1], "w").write(json.dumps(got))
''' % str(SRC)
        good = p.read_text()
        subprocess.run([PY, "-I", "-B", "-c", sums, str(p)], check=True, env=self.w.env())
        self.assertRegex(self.refused("config", "apply", i), r"This plan is from \d+ \w+( \d+)? and has expired\. Make it "
                         r"again: hayfind exclude ~/Documents/Taxes\n")
        p.write_text(good)
        self.rows(yes(self.docs), yes(self.home / "Projects"))
        self.assertIn("Your settings have changed since this plan was made, so it no longer fits.",
                      self.refused("config", "apply", i))

    def test_it_is_worked_out_without_a_look_at_a_folder(self):
        there = self.prepare(self.out(self.home / "Projects", True), whole=True)
        gone = self.prepare(self.out(self.home / "Nowhere", True), whole=True)
        self.assertEqual([dict(i, path=None) for i in there["items"]], [dict(i, path=None) for i in gone["items"]])
        self.assertTrue(all(i["n"] is None for i in there["items"]))
        self.w.profile({"roots": [str(self.docs)], "exclude": {"paths": [str(self.docs / "Taxes")]}})
        for _form in (1, 2):
            got = self.driver(do="looks", ops=[self.out(self.home / "Projects", True), self.out(self.docs / "Taxes"),
                                               {"op": "drop", "path": str(self.docs / "Taxes")}])
            self.assertTrue(got["asked"])                # the profile itself
            self.assertEqual([a for a in got["asked"] if "/Projects" in a or "/Documents" in a], [])
            self.rows(yes(self.docs), no(self.docs / "Taxes"))

    def test_what_an_app_is_told_and_the_person_sees_is_the_same_plan(self):
        self.write("Documents/a.md", "Documents/Taxes/t.md", "Documents/Taxes/u.md")
        self.rows(yes(self.docs), no(self.home / "Private"))
        self.collect()
        taxes, notes = str(self.docs / "Taxes"), str(self.home / "Private" / "Notes")
        ops = [dict(self.out(self.docs / "Taxes"), said="Documents/Taxes"),
               dict(self.out(self.home / "Private" / "Notes", True), said="~/Private/Notes"),
               {"op": "row", "path": str(self.docs), "index": None, "skip": ["*.log.md"]}]
        got = self.driver(do="prepare", ops=ops)
        self.assertEqual(got["told"], {"id": got["id"], "rows": [str(self.docs), str(self.home / "Private")], "asked": [
            {"what": "leaves_out", "said": "Documents/Taxes"}, {"what": "indexes", "said": "~/Private/Notes"},
            {"what": "names"}], "lines": [
            {"what": "brings_back", "path": notes, "outer": str(self.home / "Private"), "said": "~/Private/Notes"},
            {"what": "leaves_out", "path": taxes, "said": "Documents/Taxes"},
            {"what": "leaves_names_in", "path": str(self.docs), "pattern": "*.log.md", "said": "*.log.md"}]})
        self.assertEqual(len(got["lines"]), len(got["told"]["lines"]))
        self.assertNotIn("said", self.saved(got["id"]).read_text(encoding="utf-8"))
        here = self.driver(do="build", ops=[{k: v for k, v in op.items() if k != "said"} for op in ops])
        self.assertIn({"what": "leaves_out", "path": taxes, "n": 2}, here["told"]["lines"])
        self.assertEqual([x["what"] for x in here["told"]["lines"] if x["what"] != "no_count"],
                         [x["what"] for x in got["told"]["lines"]])

    def test_what_an_app_asked_for_is_said_by_its_request_alone(self):
        """facts.py tells nothing of a plan without `asked`, and nothing of an entry without `said`."""
        self.write("Documents/a.md")
        place = str(self.home / "Private")
        self.rows(yes(self.docs))
        self.collect()
        got = self.driver(do="prepare", ops=[self.out(place)])                    # the real path is never its own word
        self.assertEqual(got["told"]["asked"], [{"what": "leaves_out"}])
        self.assertNotIn("asked", self.driver(do="build", ops=[self.out(place)])["told"])
        for ops in ([{"op": "set", "key": "locations", "value": [yes(self.docs), yes(place)]}], [{"op": "undo"}]):
            with self.subTest(ops=ops):
                self.assertTrue(self.driver(do="prepare", ops=ops).get("sorry"))

    def test_a_profile_that_cannot_be_used_is_named_and_left_alone(self):
        self.w.profile_path.write_text("{", encoding="utf-8")
        for args in (("locations", "add", "Projects"), ("locations", "remove", "Documents"), ("exclude", "Documents"),
                     ("locations", "set", "Documents", "skip=x"), ("config", "set", "names.search=on"),
                     ("exclude", "--name", "*.log")):
            for more in ((), ("--apply",)):
                err = self.refused(*args + more, code=1)
                self.assertNotIn("Traceback", err)
                self.assertIn("profile.json", err)
        self.assertIn("profile.json", self.driver(do="prepare", ops=[
            self.out(self.docs / "Taxes")])["error"])

    def test_what_closed_a_place_until_now_stands_with_it(self):
        self.write("Documents/a.md")
        self.rows(yes(self.docs), exclude={"patterns": ["secret*"]})
        place = str(self.docs / "secret plans")
        got = self.driver(do="prepare", ops=[dict(self.out(place, True), said="Documents/secret plans")])
        self.assertEqual(got["told"]["lines"][:2], [
            {"what": "indexes", "path": place, "said": "Documents/secret plans"},
            {"what": "closed_by", "path": place, "pattern": "secret*", "said": "Documents/secret plans"}])
        self.assertEqual(got["lines"][1], "    Until now it was left out by secret*.")

    def test_real_names_are_learned_once_the_person_allows_them(self):
        self.assertEqual(self.driver(do="share")["calls"], ["names"])

    def test_a_folder_that_cannot_be_counted_says_why_in_k1s_words(self):
        self.write("Documents/a.md")
        self.rows(yes(self.docs))
        here = self.driver(do="build", ops=[self.out(self.home / "Nowhere", True)])
        self.assertEqual(here["told"]["lines"][:2], [
            {"what": "indexes", "path": str(self.home / "Nowhere")},
            {"what": "no_count", "path": str(self.home / "Nowhere"), "state": "missing", "only_person": False}])
        self.assertEqual(here["lines"][:2], ["  Indexes ~/Nowhere.", "    Not counted: the folder isn't there."])

    def test_a_prepared_undo(self):
        self.ok("exclude", "Documents/Taxes", "--apply")
        got = self.driver(do="prepare_undo")
        i, taxes = got["id"], str(self.docs / "Taxes")
        self.assertEqual([(x["what"], x.get("path")) for x in got["told"]["lines"]],
                         [("undoes", None), ("reads_back", taxes)])
        self.assertEqual(got["told"]["lines"][0]["changes"], [
            {"what": "left_out", "path": taxes, "name": None, "key": None, "value": None}])
        self.assertIn("there is no terminal to ask in", self.refused("config", "apply", i))
        rc, out = self.tty("config", "apply", i, answers=["y\n"])
        self.assertEqual(rc, 0, out)
        self.assertIn("Plan %s. Nothing has changed yet.\n\nThis takes back the change of " % i, out)
        self.assertEqual(self.index(), {str(self.docs): True})
        self.ok("config", "set", "timezone=Asia/Tokyo", "--apply")
        self.assertEqual(self.driver(do="prepare_undo")["sorry"], (
            "The last change also touched `timezone`, so it can't be taken back from here. The user can run `hayfind "
            "config undo` in Terminal."))

    def test_an_app_changes_only_what_is_on_its_list(self):
        self.rows(yes(self.docs), suggest={"share": "counts"})
        for op in ({"op": "set", "key": "tools.pdftotext", "value": "/tmp/x"}, {"op": "name", "name": "*.md"},
                   {"op": "set", "key": "suggest.share", "value": "names"}, {"op": "write", "path": "/tmp"},
                   {"op": "set", "key": "suggest.share", "value": "counts"},      # the value it has: no difference tells
                   dict(self.out(self.docs), extra=1)):
            with self.subTest(op=op):
                self.assertIn("sorry", self.prepare(op, whole=True))
        self.assertFalse((self.w.state / "settings" / "plans").is_dir() and os.listdir(str(self.w.state / "settings" / "plans")))


class Undone(Base):

    def test_undo_takes_a_folder_out_again(self):
        self.write("Documents/a.md", "Projects/p.md", words="quokkalantern")
        self.rows(yes(self.docs))
        self.ok("locations", "add", "Projects", "--apply")
        self.collect()
        self.assertEqual(len(self.found("quokkalantern")), 2)
        self.refused("config", "undo")
        rc, out = self.tty("config", "undo", answers=["y\n"])
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r"This takes back the change of \d+ \w+: added ~/Projects\.\n  Leaves out ~/Projects: 1 "
                              r"document can't be found any more once this is applied\.")
        self.assertIn("Take it back? [y/N] ", out)
        self.assertEqual(self.index(), {str(self.docs): True})
        self.assertEqual(self.found("quokkalantern"), ["file:Documents/a.md"] if "file:Documents/a.md" in self.w.docs()
                         else [d for d in self.w.docs() if d.endswith("a.md")])

    def test_undo_says_what_does_not_come_back(self):
        self.write("Documents/a.md", "Documents/Taxes/t.md", "Documents/Taxes/gone.md")
        self.rows(yes(self.docs))
        self.collect()
        (self.docs / "Taxes" / "gone.md").unlink()
        rc, out = self.tty("exclude", "Documents/Taxes", "--apply", answers=["y\n"])
        self.assertEqual(rc, 0, out)
        rc, out = self.tty("config", "undo", answers=["y\n"])
        self.assertEqual(rc, 0, out)
        self.assertIn("  Reads ~/Documents/Taxes again: about 1 document.\n", out)
        self.assertIn("  1 document can't be brought back: it existed only in hayfind.\n", out)
        self.collect()
        self.assertEqual(len(self.files()), 2)

    def test_undo_of_the_first_move(self):
        self.write("Documents/a.md", "Projects/p.md", words="quokkalantern")
        self.w.profile({"roots": [str(self.docs)]})
        self.collect()
        before = self.data()
        self.ok("locations", "add", "Projects", "--apply")
        self.collect()
        rc, out = self.tty("config", "undo", answers=["y\n"])
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.data(), before)
        self.assertEqual([f for f in self.files() if f.endswith("p.md")], [])

    def test_undo_takes_a_hand_edit_after_it_back_too(self):
        self.docs.mkdir()
        self.rows(yes(self.docs))
        first = self.data()
        self.ok("config", "set", "names.search=on", "--apply")
        self.w.profile_path.write_text(json.dumps(dict(self.data(), timezone="Asia/Tokyo")))
        rc, out = self.tty("config", "undo", answers=["y\n"])
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r"  It also takes back what you changed in the profile by hand on \d+ \w+: set timezone to "
                              r"Asia/Tokyo\.\n")
        self.assertEqual(self.data(), first)

    def test_undo_of_a_broken_hand_edit(self):
        self.write("Documents/a.md")
        self.rows(yes(self.docs))
        self.ok("config", "set", "names.search=on", "--apply")
        good = self.data()
        for bad in ("{not json", json.dumps(dict(good, schedule="blue"))):
            self.w.profile_path.write_text(bad)
            rc, out = self.tty("config", "undo", answers=["y\n"])
            self.assertEqual(rc, 0, out)
            self.assertIn("hayfind can't use your profile: ", out)
            self.assertEqual(self.data(), good)
        self.collect()

    def test_history(self):
        self.docs.mkdir()
        self.rows(yes(self.docs))
        self.assertIn("hasn't noted a change", self.ok("config", "history"))
        self.ok("exclude", "Documents/Taxes", "--apply")
        self.ok("config", "set", "names.search=on", "--apply")
        out = self.ok("config", "history")
        self.assertLess(out.index("hayfind config set"), out.index("hayfind exclude"))
        self.assertIn("left out ~/Documents/Taxes", out)
        self.w.profile_path.write_text("{")
        self.ok("config", "history")


class WhatComesFirst(Base):
    """`config set order.first=...`: what search by meaning gets ready first."""

    def first(self):
        return self.data().get("order")

    def test_it_is_shown_then_set_then_taken_back(self):
        self.rows(yes(self.docs))
        before, data = self.kept(), self.data()
        out = self.ok("config", "set", "order.first=~/Work, notes")
        says = ("Search by meaning gets ready first: ~/Work, notes. Then reminders, then files and chats, then web pages. "
                "What is new or changed always goes before that.")
        self.assertEqual(out, "Nothing has changed yet.\n\n  %s\n\nTo do it: hayfind config set 'order.first=~/Work, "
                              "notes' --apply\n" % says)
        self.assertEqual(self.kept(), before)
        out = self.ok("config", "set", "order.first=~/Work, notes", "--apply")            # no question, no terminal
        self.assertTrue(out.lstrip().startswith(says + "\n"), out)
        self.assertEqual(self.first(), {"first": ["~/Work", "notes"]})
        self.assertEqual(self.ok("config", "set", "order.first=~/Work,notes", "--apply"), "Nothing to change.\n")
        self.assertIn("set order.first to ~/Work, notes", self.ok("config", "history"))
        self.ok("config", "set", "order.first=pages", "--apply")
        self.assertIn("set order.first to pages", self.ok("config", "history"))
        rc, out = self.tty("config", "undo", answers=["y\n"])
        self.assertEqual(rc, 0, out)
        self.assertIn("set order.first to pages", out)
        self.assertIn(says, out)
        self.assertEqual(self.first(), {"first": ["~/Work", "notes"]})
        out = self.ok("config", "set", "order.first=", "--apply")
        self.assertTrue(out.lstrip().startswith("Search by meaning gets everything ready in the suggested order: notes and "
                                       "reminders, then files and chats, then web pages.\n"), out)
        self.assertEqual(self.data(), data)                                                # as if nobody had chosen
        self.assertIn("set order.first to the suggested order", self.ok("config", "history"))
        for empty in ("", " , ", "[]"):
            self.assertEqual(self.ok("config", "set", "order.first=" + empty, "--apply"), "Nothing to change.\n")

    def test_what_is_chosen_is_not_said_to_follow(self):
        self.rows(yes(self.docs))
        for typed, rest in (("notes, reminders", " Then files and chats, then web pages."),
                            ("files", " Then notes and reminders, then chats, then web pages."),
                            ("pages, chats, files, reminders, notes", "")):
            self.assertIn("ready first: %s.%s What is new" % (typed, rest), self.ok("config", "set", "order.first=" + typed))

    def test_names_that_need_quotation_marks(self):
        self.rows(yes(self.docs))
        odd = ["~/Letters, old", '~/a "b"', "~/back\\slash", "~/notes and more", "~/two\nlines", "~/end "]
        typed = '"~/Letters, old", "~/a \\"b\\"", "~/back\\\\slash", ~/notes and more, "~/two\\nlines", "~/end "'
        for text in (typed, json.dumps(odd)):
            self.rows(yes(self.docs))
            out = self.ok("config", "set", "order.first=" + text, "--apply")
            self.assertIn("ready first: %s. Then" % typed, out)
            self.assertEqual(self.first(), {"first": odd})
            self.assertEqual(self.ok("config", "set", "order.first=" + typed, "--apply"), "Nothing to change.\n")
        self.assertIn("to " + typed, self.ok("config", "history"))

    def test_what_a_wrong_value_is_told(self):
        self.rows(yes(self.docs))
        kind = ("order.first entry %d must be notes, reminders, files, chats, pages, or a folder: an absolute path or one "
                "that starts with ~/. %s")
        marks = "The quotation marks in order.first don't match up. Write it like this: %s"
        like = "hayfind config set 'order.first=\"~/Letters, old\", notes'"
        empty = "Nothing after the equals sign brings back the suggested order."
        for text, says in (("Work", kind % (1, empty)), ("note", kind % (1, empty)), ("~x/y", kind % (1, empty)),
                           ("~/Letters, old", kind % (2, "A folder with a comma in its name goes in quotation marks: "
                                                      + like)),
                           ("notes, notes", "order.first entry 2 is the same as entry 1. " + empty),
                           ("~/Work, ~/Work/", "order.first entry 2 is the same as entry 1. " + empty),
                           (", ".join("~/f%d" % i for i in range(21)), "order.first may have at most 20 entries. " + empty),
                           ('"~/Work, notes', marks % like), ('"~/Work" x, notes', marks % like),
                           ('"~/a\\q"', marks % like), ("[1, 2", marks % like), ("[" * 100000, marks % like),
                           ("[1]", kind % (1, empty)), ("{}", kind % (1, empty))):
            for more in ((), ("--apply",)):
                with self.subTest(text=text[:40], more=more):
                    err = self.refused("config", "set", "order.first=" + text, *more, code=2)
                    self.assertIn(says, err)
                    self.assertNotIn("Traceback", err)

    def test_a_value_made_by_hand_stops_no_command(self):
        for bad in ("notes", {"first": "notes"}, {"first": ["Work"]}, {"first": [1]}):
            with self.subTest(bad=bad):
                self.rows(yes(self.docs), order=bad)
                self.ok("config", "set", "order.first=", "--apply")
                self.assertIsNone(self.first())
                self.assertNotIn("Traceback", self.ok("config", "history"))
                rc, out = self.tty("config", "undo", answers=["y\n"])
                self.assertNotIn("Traceback", out)
                self.rows(yes(self.docs), order=bad)
                self.ok("config", "set", "order.first=notes", "--apply")
                self.assertEqual(self.first(), {"first": ["notes"]})

    def test_what_an_app_prepared_stands_in_quotation_marks(self):
        """A folder can be named so that it reads as two, or as the end of the sentence. The person sees where it ends."""
        self.rows(yes(self.docs))
        path = str(self.home / "Work. Then pages")
        got = self.driver(do="prepare", ops=[{"op": "set", "key": "order.first", "value": [path, "notes"],
                                              "said": ["~/Work. Then pages", "notes"]}])
        self.assertNotIn("error", got)
        self.assertNotIn("said", (self.w.state / "settings/plans").joinpath(
            os.listdir(str(self.w.state / "settings/plans"))[0]).read_text(encoding="utf-8"))
        rc, out = self.tty("config", "apply", got["id"], answers=["y\n"])
        self.assertEqual(rc, 0, out)
        self.assertIn('ready first: "%s", notes. Then reminders' % path, out.replace("~/", str(self.home) + "/"))
        self.assertEqual(self.first(), {"first": [path, "notes"]})


class Reviewed(Base):
    """What the review of 0.1.7's settings commands found."""

    def test_a_removed_row_names_the_patterns_a_folder_inside_loses(self):
        self.write("Documents/a.md", "Documents/Work/plan.md", "Documents/Work/salary-2026.md")
        self.rows(yes(self.docs, skip=["salary*"]), yes(self.docs / "Work"))
        self.collect()
        out = self.ok("locations", "remove", "Documents")
        self.assertIn("Reads files and folders named salary* in ~/Documents/Work again: about 1 document.", out)
        self.rows(yes(self.docs, skip=["salary*"]), yes(self.docs / "Work", skip=["salary*"]))
        self.assertNotIn("again", self.ok("locations", "remove", "Documents"))

    def test_stopping_at_the_first_question_stops_the_command(self):
        self.write("Documents/a.md", "Private/Notes/n.md")
        self.w.profile({"roots": [str(self.docs), str(self.home / "Private" / "Notes")],
                        "exclude": {"paths": [str(self.home / "Private")]}})
        self.collect()
        before = self.kept()
        for key in ("\x03", "\x04"):
            rc, out = self.tty("exclude", "Documents/x", "--apply", answers=[key])
            self.assertEqual((rc, self.kept()), (1, before), out)
            self.assertIn("Nothing was changed.", out)

    def test_a_long_line_is_no_yes(self):
        self.rows(yes(self.docs))
        before = self.kept()
        rc, out = self.tty("config", "set", "tools.pdftotext=/tmp/tool", "--apply", answers=["n" + " " * 600 + "y\n"])
        self.assertEqual((rc, self.kept()), (1, before), out)

    def test_a_folder_that_opens_while_it_asks_is_shown_again(self):
        self.write("Documents/a.md", "Documents/Taxes/t.md", "Documents/Taxes/.hayfind-ignore")
        self.rows(yes(self.docs), no(self.docs / "Taxes"))
        self.collect()
        before, marker = self.kept(), self.docs / "Taxes" / ".hayfind-ignore"
        rc, out = self.tty("locations", "remove", "Documents/Taxes", "--apply", answers=["y\n", "n\n"],
                           at_question=lambda: marker.exists() and marker.unlink())
        self.assertEqual((rc, self.kept()), (1, before), out)
        self.assertEqual(out.count("[y/N]"), 2, out)
        self.assertIn("Reads ~/Documents/Taxes again", out[out.index("[y/N]"):])

    def test_a_link_that_leads_elsewhere_while_it_asks_is_shown_again(self):
        self.write("Documents/a.md", "Alpha/a.md", "Other/o.md")
        link = self.home / "Link"
        link.symlink_to(self.home / "Alpha")
        self.rows(yes(self.docs))
        self.collect()
        got = self.driver(do="prepare", ops=[{"op": "row", "path": str(link), "index": True, "skip": None}])
        before = self.kept()

        def turn():
            link.unlink()
            link.symlink_to(self.home / "Other")
        rc, out = self.tty("config", "apply", got["id"], answers=["y\n", "n\n"], at_question=turn)
        self.assertEqual((rc, self.kept()), (1, before), out)
        self.assertIn("~/Other", out)

    def test_a_prepared_undo_takes_back_no_other_change(self):
        self.write("Documents/a.md", "Documents/Taxes/t.md")
        self.rows(yes(self.docs))
        self.collect()
        self.ok("exclude", "Documents/Taxes", "--apply")
        i = self.driver(do="prepare_undo")["id"]
        for command in (("config", "set", "tools.pdftotext=/tmp/tool", "--apply"), ("config", "undo")):
            rc, out = self.tty(*command, answers=["y\n"])
            self.assertEqual(rc, 0, out)
        before = self.kept()
        rc, out = self.tty("config", "apply", i, answers=["y\n"])
        self.assertEqual((rc, self.kept()), (5, before), out)
        self.assertIn("`tools.pdftotext`", out)

    def test_an_app_cannot_push_the_opening_off_the_screen(self):
        self.write("Documents/a.md", "Private/p.md")
        self.rows(yes(self.docs))

        def row(name, index):
            return {"op": "row", "path": str(self.home / name), "index": index, "skip": None}
        for ops in ([row("Private", True), row("x" + " " * 60000 + "y", False)],
                    [row("n%d" % i, False) for i in range(500)]):
            self.assertIn("sorry", self.driver(do="prepare", ops=ops))
        got = self.driver(do="prepare", ops=[row("Private", True)] + [row("n%d" % i, False) for i in range(40)])
        rc, out = self.tty("config", "apply", got["id"], answers=["n\n"])
        self.assertEqual(rc, 1, out)
        self.assertIn('It reads from now on: "~/Private".\n\nGo on? [y/N]', out)

    def test_a_look_at_the_disk_that_takes_long_says_so(self):
        """On a screen only, only when it takes long, and never after what came of it."""
        code = ("import sys, time; sys.path.insert(0, sys.argv[1]); from hayfind import plan; "
                "print(plan._looking(lambda: time.sleep(float(sys.argv[2])) or 'made'))")
        for seconds, screen, said in ("1.6", True, "Looking at your folders. This can take a while.\n"), (
                "0", True, ""), ("1.6", False, ""):
            with self.subTest(seconds=seconds, screen=screen):
                mine, other = os.openpty() if screen else os.pipe()
                try:
                    r = subprocess.run([PY, "-I", "-B", "-c", code, str(SRC), seconds], stderr=other,
                                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, timeout=60)
                    os.write(other, b"end\n")
                    got = b""
                    while not got.endswith((b"end\n", b"end\r\n")):
                        got += os.read(mine, 4096)
                finally:
                    os.close(mine)
                    os.close(other)
                self.assertEqual((r.returncode, r.stdout), (0, b"made\n"))
                self.assertEqual(got.decode("utf-8").replace("\r", ""), said + "end\n")

    def test_a_look_that_takes_long_is_wired_in(self):
        self.rows(yes(self.docs))
        self.write("Documents/a.md")
        program = self.w.base / "hf.py"
        text = program.read_text(encoding="utf-8")
        program.write_text(text.replace("from hayfind import cli\n", "from hayfind import cli, plan\nimport time\n"
                                        "was = plan.build\n"
                                        "plan.build = lambda *a, **k: (time.sleep(1.4), was(*a, **k))[1]\n"),
                           encoding="utf-8")
        rc, out = self.tty("config", "set", "names.search=true")
        self.assertEqual(rc, 0, out)
        self.assertEqual(out.count("Looking at your folders. This can take a while."), 1, out)
        self.assertLess(out.index("Looking at your folders."), out.index("Nothing has changed yet."))

    def test_every_change_says_what_it_does(self):
        self.rows(yes(self.docs))
        for text in ("schedule.idle_min_s=0", "schedule.thermal_max=critical", "schedule.heavy_needs_ac=off"):
            with self.subTest(text=text):
                self.assertIn(text.split("=")[0], self.ok("config", "set", text))
        self.assertIn("Switches indexing off: nothing new is read.", self.ok("config", "set", "schedule.policy=off"))
        told = self.driver(do="build", ops=[{"op": "set", "key": k, "value": v} for k, v in (
            ("schedule.policy", "off"), ("schedule.quiet_hours", "22:00-07:00"))])["told"]["lines"]
        self.assertIn("Switches indexing off: nothing new is read.", [x.get("text") for x in told])
        told = self.driver(do="build", ops=[{"op": "set", "key": k, "value": v} for k, v in (
            ("schedule.big", "night"), ("schedule.idle_min_s", 0))])["told"]["lines"]
        self.assertEqual(sorted(x["what"] for x in told), ["schedule", "setting"], told)
        self.assertIn("sorry", self.driver(do="prepare", ops=[
            {"op": "row", "path": str(self.home / "New"), "index": None, "skip": None}]))

    def test_an_undo_to_the_old_form_leaves_what_it_cannot_judge(self):
        self.write("Documents/a.md", "Documents/Locked/in/l.md", "Else/e.md")
        self.w.profile({"roots": [str(self.docs)]})
        self.ok("locations", "add", "Else", "--apply")
        self.collect()
        locked = self.docs / "Locked"
        self.addCleanup(locked.chmod, 0o700)
        locked.chmod(0)
        rc, out = self.tty("config", "undo", answers=["y\n"])
        self.assertEqual(rc, 0, out)
        self.assertEqual(self.files(), ["Locked/in/l.md", "a.md"], out)

    def test_an_undo_to_the_old_form_keeps_what_a_name_only_might_mean(self):
        """`Databases` is a browser's name in another spelling: whether it is can't be told without its folder's list."""
        self.write("Documents/a.md", "Documents/Work/Databases/d.md", "Else/e.md")
        self.w.profile({"roots": [str(self.docs)]})
        self.ok("locations", "add", "Else", "--apply")
        self.collect()
        work = self.docs / "Work"
        self.addCleanup(work.chmod, 0o700)
        work.chmod(0o300)
        rc, out = self.tty("config", "undo", answers=["y\n"])
        self.assertEqual((rc, self.files()), (0, ["Work/Databases/d.md", "a.md"]), out)

    def test_an_undo_to_the_old_form_keeps_a_folder_that_is_not_there_now(self):
        self.write("Documents/a.md", "Projects/p.md", "Else/e.md")
        self.w.profile({"roots": [str(self.docs), str(self.home / "Projects")]})
        self.ok("locations", "add", "Else", "--apply")
        self.collect()
        (self.home / "Projects").rename(self.home / "Elsewhere")            # a disk that isn't connected
        rc, out = self.tty("config", "undo", answers=["y\n"])
        self.assertEqual((rc, len(self.files())), (0, 2), out)
        self.assertNotIn("Else/e.md", " ".join(self.files()))

    def test_the_first_move_names_a_folder_it_opens(self):
        self.write("Documents/a.md", "Documents/node_modules/n.md")
        self.w.profile({"roots": [str(self.docs), str(self.docs / "node_modules")]})
        self.collect()
        self.assertEqual(self.files(), ["a.md"])
        self.assertIn("\nIndexed from now on, because the new list doesn't leave it out:\n"
                      "  Indexes ~/Documents/node_modules: about 1 document.\n", self.ok("exclude", "Documents/x"))

    # What a command opens beyond what it names

    def asks_first(self, command, opens, index=None):
        """`command --apply` refuses without a terminal and names `opens`; with one it asks, n changes nothing, and
        after y the index holds `index` files."""
        self.assertIn("This also reads what the command doesn't name (%s), so hayfind asks you first" % opens,
                      self.refused(*command + ("--apply",)))
        before = self.kept()
        rc, out = self.tty(*command + ("--apply",), answers=["n\n"])
        self.assertEqual((rc, self.kept()), (1, before), out)
        self.assertIn("This also reads what your command doesn't name: %s. Go on? [y/N]" % opens, out)
        rc, out = self.tty(*command + ("--apply",), answers=["y\n"])
        self.assertEqual(rc, 0, out)
        if index is not None:
            self.collect()
            self.assertEqual(len(self.files()), index)

    def test_apply_is_no_yes_to_files_a_name_pattern_had_hidden(self):
        self.write("Documents/a.md", "Documents/Work/plan.md", "Documents/Work/salary-2026.md")
        self.rows(yes(self.docs, skip=["salary*"]), yes(self.docs / "Work"))
        self.collect()
        self.asks_first(("locations", "remove", "Documents"), "files and folders named salary* in ~/Documents/Work")
        self.assertEqual(self.index(), {str(self.docs / "Work"): True})

    def test_apply_is_no_yes_to_names_an_added_folder_loses(self):
        self.write("Documents/a.md", "Documents/x.log", "Documents/y.tmp")
        self.rows(yes(self.docs, skip=["*.log", "*.tmp"]))
        self.collect()
        self.asks_first(("locations", "add", "Documents", "--skip=*.log"),
                        "files and folders named *.tmp in ~/Documents")

    def test_a_command_that_names_all_names_needs_no_more_than_apply(self):
        self.write("Documents/a.md", "Documents/x.log")
        self.rows(yes(self.docs, skip=["*.log"]), no(self.docs / "Taxes"))
        self.collect()
        self.assertIn("Reads files and folders named *.log in ~/Documents again",
                      self.ok("locations", "set", "Documents", "skip=", "--apply"))
        for command in (("locations", "include", "Documents/Taxes"), ("locations", "add", "Projects")):
            self.write("Documents/Taxes/t.md", "Projects/p.md")
            self.ok(*command + ("--apply",))

    def test_apply_is_no_yes_to_a_folder_the_first_move_opens(self):
        self.write("Documents/a.md", "Documents/node_modules/n.md")
        self.w.profile({"roots": [str(self.docs), str(self.docs / "node_modules")]})
        self.collect()
        self.asks_first(("exclude", "Documents/x"), "~/Documents/node_modules", 2)

    def test_both_reasons_to_ask_stand_in_one_question(self):
        self.write("Documents/a.md", "Documents/gone.md", "Documents/Work/w.md", "Documents/Work/b.log")
        self.rows(yes(self.docs, skip=["*.log"]), yes(self.docs / "Work"))
        self.collect()
        (self.docs / "gone.md").unlink()
        rc, out = self.tty("locations", "remove", "Documents", "--apply", answers=["n\n"])
        self.assertEqual(rc, 1, out)
        self.assertIn("1 of these documents exists only in hayfind and will be gone for good. This also reads what your "
                      "command doesn't name: files and folders named *.log in ~/Documents/Work. Go on? [y/N]", out)

    def test_an_undo_names_the_marker_and_the_folder_names_it_drops(self):
        self.write("Documents/a.md")
        self.rows(yes(self.docs))
        self.ok("config", "set", "names.search=on", "--apply")
        data = self.data()
        data.setdefault("exclude", {}).update(marker_file=".private", dir_names=["drafts"])
        self.w.profile_path.write_text(json.dumps(data))
        rc, out = self.tty("config", "undo", answers=["n\n"])
        self.assertEqual(rc, 1, out)
        self.assertIn("  Reads folders named drafts again, wherever they are in your folders.\n", out)
        self.assertIn("  Reads folders again that have a file named .private in them.\n", out)

    def test_nothing_opens_that_the_plan_does_not_name(self):
        out = self.driver(do="trees", home=str(self.home), seeds=list(range(400)))
        self.assertEqual(out["missed"], [])
        self.assertGreater(out["opened"], 200)
        self.assertGreater(out["beyond"], 20)

    # Stopped or killed on the way

    def old_form(self):
        self.write("Documents/a.md", "Documents/Taxes/t.md")
        self.w.profile({"roots": [str(self.docs)], "exclude": {"paths": [str(self.docs / "Taxes")]}})
        self.ok("locations", "include", "Documents/Taxes", "--apply")
        self.collect()

    def child(self, middle):
        return subprocess.run([PY, "-I", "-B", "-c", UNDO_IN_A_CHILD % (str(SRC), middle)], env=self.w.env(),
                              capture_output=True, text=True, timeout=60)

    def test_an_undo_to_the_old_form_stopped_while_it_waits_changes_nothing(self):
        import fcntl
        self.old_form()
        before = self.kept()
        with open(str(self.w.state / "run" / "collect.lock"), "r+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            r = self.child("threading.Timer(2, os.kill, (os.getpid(), signal.SIGINT)).start()")
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertTrue(r.stdout.endswith("then ~/Documents/Taxes is taken out.\nstopped\n"), r.stdout)
        self.assertEqual(self.kept(), before)
        self.assertEqual(self.files(), ["Taxes/t.md", "a.md"])

    def test_an_undo_to_the_old_form_killed_before_it_writes_leaves_nothing_behind(self):
        self.old_form()
        before = self.kept()
        r = self.child("plan.store.mutate = lambda *a, **k: os.kill(os.getpid(), signal.SIGKILL)")
        self.assertEqual(r.returncode, -signal.SIGKILL, r.stderr)
        self.assertEqual((self.kept(), self.files()), (before, ["a.md"]))
        self.collect()                                   # the settings still have the folder
        self.assertEqual(self.files(), ["Taxes/t.md", "a.md"])

    def test_an_undo_to_the_old_form_that_cannot_write_says_what_it_did(self):
        self.old_form()
        before = self.kept()
        r = self.child("def no(*a, **k):\n    raise plan.Sorry('The settings are busy.')\nplan.store.mutate = no")
        self.assertEqual((r.returncode, r.stderr), (0, ""))
        self.assertIn("sorry: The settings are busy. hayfind had taken out 1 document by then. The next index run reads "
                      "what your settings still have.\n", r.stdout)
        self.assertEqual(self.kept(), before)

    def test_ctrl_c_while_it_waits_in_the_new_form_says_what_is_left(self):
        import fcntl
        self.write("Documents/a.md", "Documents/Taxes/t.md")
        self.rows(yes(self.docs))
        self.write("Projects/p.md")
        self.ok("locations", "add", "Projects", "--apply")
        self.collect()
        with open(str(self.w.state / "run" / "collect.lock"), "r+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            r = self.child("threading.Timer(2, os.kill, (os.getpid(), signal.SIGINT)).start()")
        self.assertEqual((r.returncode, r.stderr), (0, ""), r.stdout)
        self.assertIn("Your settings are saved, but ~/Projects isn't taken out yet. The next index run does it.", r.stdout)
        self.assertEqual(len(self.files()), 3)
        self.collect()
        self.assertEqual(self.files(), ["Taxes/t.md", "a.md"])

    def test_undo_of_a_broken_profile_to_the_old_form_takes_out_what_it_leaves_out(self):
        self.write("Documents/a.md", "Projects/p.md")
        self.w.profile({"roots": [str(self.docs)]})
        self.collect()
        first = self.data()
        self.w.profile_path.write_text(json.dumps(dict(first, roots=[str(self.docs), str(self.home / "Projects")])))
        self.collect()
        self.assertEqual(len(self.files()), 2)
        self.w.profile_path.write_text(json.dumps(first))
        self.ok("config", "set", "names.search=on", "--apply")
        good = self.data()
        self.w.profile_path.write_text(json.dumps(dict(good, schedule="blue", timezone="Asia/Tokyo",
                                                             roots=good["roots"] + [str(self.home / "Projects")])))
        rc, out = self.tty("config", "undo", answers=["y\n"])
        self.assertEqual(rc, 0, out)
        self.assertRegex(out, r"  It also takes back what you changed in the profile by hand on .*Asia/Tokyo")
        self.assertEqual((self.data(), self.files()), (good, ["a.md"]), out)

    def test_web_pages_only_a_removed_conversation_links_go_with_an_undo_to_the_old_form(self):
        out = self.driver(do="pages_too")
        self.assertEqual(out["args"], [True])

    def test_an_undo_to_the_old_form_counts_the_web_page_that_went(self):
        import _removal_checks as RC
        url, store = "https://example.com/solar", self.projects / "-garden"
        transcript(self.projects, "-garden", RC.SIDS[0], "see " + url)
        self.write("Documents/a.md")
        self.w.profile({"roots": [str(self.docs)], "exclude": {"paths": [str(store)]}})
        self.collect()
        self.ok("locations", "include", str(store), "--apply")
        self.collect()
        self.sql = lambda *a: RC.Base.sql(self, *a)
        RC.Base.page(self, url, "wombat solar panels", "wombat.md")
        self.collect()
        self.assertEqual(len(self.w.docs()), 3)
        rc, out = self.tty("config", "undo", answers=["y\n"])
        self.assertEqual((rc, len(self.w.docs())), (0, 1), out)
        self.assertIn("Done. 1 document and 1 web page can't be found any more.", out)

    def test_the_last_line_of_a_change_names_web_pages(self):
        from hayfind import plan as P, removal as R
        for took, want in (((1, 0, 2), "1 document and 2 web pages"), ((0, 0, 1), "1 web page"),
                           ((2, 3, 1), "2 documents, 3 files in archives and 1 web page"), ((0, 0, 0), "")):
            went = R.Applied(True, took[0], took[2], {}, 0, 0, took[1])
            self.assertEqual(P.went(went), want)
            self.assertEqual(want in P.said_done(None, went, "")[0], True)
            self.assertEqual("its text" in P.said_done(None, went, "")[0], took == (0, 0, 1))

    def listed(self):
        """The file names in the list hayfind keeps of what it can't read."""
        db = self.w.db()
        try:
            return sorted(n for n, in db.execute("SELECT name FROM names"))
        finally:
            db.close()

    def with_names(self):
        """old_form() with a picture in the folder the old form leaves out, and its name in the list."""
        self.write("Documents/a.md", "Documents/Taxes/t.md", "Documents/b.jpg", "Documents/Taxes/salary.jpg")
        self.w.profile({"roots": [str(self.docs)], "exclude": {"paths": [str(self.docs / "Taxes")]},
                        "names": {"search": True}})
        self.ok("locations", "include", "Documents/Taxes", "--apply")
        self.collect()
        self.assertEqual(self.listed(), ["b.jpg", "salary.jpg"])

    def test_an_undo_to_the_old_form_takes_the_file_names_too(self):
        self.with_names()
        rc, out = self.tty("config", "undo", answers=["y\n"])
        self.assertEqual((rc, self.files(), self.listed()), (0, ["a.md"], ["b.jpg"]), out)

    def test_the_names_are_gone_before_the_old_settings_are_back(self):
        """Killed right before the write, or refused there: no name is left that the settings to come would hide."""
        for middle in ("plan.store.mutate = lambda *a, **k: os.kill(os.getpid(), signal.SIGKILL)",
                       "def no(*a, **k):\n    raise plan.Sorry('The settings are busy.')\nplan.store.mutate = no"):
            with self.subTest(middle=middle):
                self.with_names()
                before = self.kept()
                self.child(middle)
                self.assertEqual((self.kept(), self.listed()), (before, ["b.jpg"]))
                self.collect()                           # the settings still have the folder
                self.assertEqual(self.listed(), ["b.jpg", "salary.jpg"])

    def test_undo_of_a_broken_profile_to_the_old_form_takes_the_file_names_too(self):
        self.write("Documents/a.md", "Documents/b.jpg", "Projects/p.md", "Projects/salary.jpg")
        old, both = {"roots": [str(self.docs)], "names": {"search": True}}, [str(self.docs), str(self.home / "Projects")]
        self.w.profile(dict(old, roots=both))
        self.collect()
        self.assertEqual((len(self.files()), self.listed()), (2, ["b.jpg", "salary.jpg"]))
        self.w.profile(old)
        self.ok("config", "set", "schedule.idle_min_s=60", "--apply")
        self.w.profile_path.write_text(json.dumps(dict(self.data(), schedule="blue", roots=both)))
        self.assertEqual(self.listed(), ["b.jpg", "salary.jpg"])
        rc, out = self.tty("config", "undo", answers=["y\n"])
        self.assertEqual((rc, self.files(), self.listed()), (0, ["a.md"], ["b.jpg"]), out)

    def test_downloads_are_off_before_the_first_look(self):
        """A look at a folder that is only in iCloud would fetch its list, and the plan would then not be the one that
        is worked out again after the question."""
        self.write("Documents/a.md")
        self.w.profile({"roots": [str(self.docs)]})
        for more in ({}, {"contract_version": 2, "locations": [yes(self.docs)], "id_roots": [str(self.docs)]}):
            if more:
                self.rows(yes(self.docs))
            out = self.driver(do="first_look", ops=[left_out_row(self.docs / "Taxes")], home=str(self.home))
            self.assertEqual(out["first"], "off", out)
            self.assertGreater(out["looks"], 0)

    # Prepared plans

    def test_names_that_look_alike_read_differently(self):
        """In a plan a mark that can't be seen is written out; the command to copy still names the folder."""
        self.write("Documents/a.md")
        self.rows(yes(self.docs))
        for n in [0x61C, 0x200E, 0x200F] + list(range(0x200B, 0x200E)):
            name = "Tax" + chr(n) + "es"
            (self.docs / name).mkdir(exist_ok=True)
            with self.subTest(mark="%04x" % n):
                out = self.ok("exclude", "Documents/" + name)
                self.assertIn("Tax" + chr(92) + "u%04xes" % n, out)
                command = [x for x in out.splitlines() if "--apply" in x]
                self.assertEqual(len(command), 1, out)
                self.assertIn(name, command[0])

    def test_names_in_a_prepared_plan_stand_in_quotes(self):
        self.write("Documents/a.md")
        self.rows(yes(self.docs))
        name = 'Work." Nothing else \\ changes.\u200f'
        (self.home / name).mkdir()
        got = self.driver(do="prepare", ops=[
            {"op": "row", "path": str(self.home / name), "index": True, "skip": ['a"b*']},
            {"op": "row", "path": str(self.docs / "x"), "index": False, "skip": None}])
        rc, out = self.tty("config", "apply", got["id"], answers=["y\n"])
        self.assertEqual(rc, 0, out)
        self.assertIn('  Indexes "~/Work.\\" Nothing else \\\\ changes.\\u200f"', out)
        self.assertIn('  Leaves out files and folders named "a\\"b*", in "~/Work.', out)
        self.assertIn('  Leaves out "~/Documents/x"', out)
        rc, out = self.tty("config", "apply", self.driver(do="prepare_undo")["id"], answers=["n\n"])
        self.assertIn('  Leaves out "~/Work.\\" Nothing', out)
        self.assertIn('added "~/Work.\\" Nothing', out)

    def planted(self, ops):
        got = self.driver(do="prepare", ops=[{"op": "row", "path": str(self.docs / "x"), "index": False, "skip": None}])
        out = self.driver(do="plant", id=got["id"], ops=ops)
        self.assertTrue(out["done"])
        return got["id"]

    def test_the_steps_of_a_planted_plan_are_checked_when_it_is_read(self):
        self.write("Documents/a.md")
        self.rows(yes(self.docs))
        for ops, why in (([{"op": "set", "key": "limits.max_deletes", "value": 0}], "limits.max_deletes"),
                         ([{"op": "name", "name": "*"}], "exclude.patterns"),
                         ([{"op": "set", "key": "locations", "value": []}], "whole folder list at once"),
                         ([{"op": "run", "path": "/bin/sh"}], "doesn't know"), ([], "no steps")):
            before, i = self.kept(), self.planted(ops)
            before = self.kept()
            rc, out = self.tty("config", "apply", i, answers=["y\n"])
            self.assertEqual((rc, self.kept()), (5, before), out)
            self.assertIn(why, out)
            self.assertNotIn("[y/N]", out)

    def test_the_writer_keeps_a_prepared_plan_to_the_list_too(self):
        self.write("Documents/a.md")
        self.rows(yes(self.docs))
        i = self.planted([{"op": "set", "key": "limits.max_deletes", "value": 3}])
        hf = self.w.base / "hf.py"
        text = hf.read_text(encoding="utf-8")
        hf.write_text(text.replace("from hayfind import cli\n", "from hayfind import cli, plan\n"
                                   "plan._check_ops = lambda ops: None\n"), encoding="utf-8")
        before = self.kept()
        rc, out = self.tty("config", "apply", i, answers=["y\n"])
        self.assertIn("[y/N]", out)
        self.assertEqual((rc, self.kept()), (5, before), out)

    def test_a_prepared_model_must_be_one_this_mac_can_run(self):
        self.rows(yes(self.docs))
        got = self.driver(do="prepare", ops=[{"op": "set", "key": "models.embedder", "value": "nobody/knows"}])
        self.assertIn("a download, hayfind doesn't know how big", " ".join(got["lines"]))
        before = self.kept()
        rc, out = self.tty("config", "apply", got["id"], answers=["y\n"])
        self.assertNotIn("[y/N]", out)
        self.assertEqual((rc, self.kept()), (2, before), out)

    # Words

    def test_a_new_model_is_a_download_with_its_size(self):
        self.rows(yes(self.docs), models={"embedder": "voyage-4-nano"})
        out = " ".join(self.driver(do="build", ops=[{"op": "set", "key": "models.embedder",
                                                     "value": "f2llm-v2-0.6b"}])["lines"])
        self.assertIn("Changes the model to f2llm-v2-0.6b: 1.2 GB to download, then a new first index.", out)
        out = " ".join(self.driver(do="prepare", ops=[{"op": "set", "key": "models.embedder",
                                                       "value": "f2llm-v2-0.6b"}])["lines"])
        self.assertIn("1.2 GB to download", out)
        out = " ".join(self.driver(do="build", ops=[{"op": "set", "key": "models.embedder", "value": None}])["lines"])
        self.assertIn("Switches search by meaning off", out)

    def test_a_single_file_is_not_spoken_of_as_a_folder(self):
        self.write("Documents/a.md", "Documents/Sub/draft-1.md", "Documents/Sub/draft-2.md")
        self.w.profile({"roots": [str(self.docs)]})
        self.collect()
        self.w.profile({"roots": [str(self.docs)], "exclude": {"patterns": ["draft-*"]}})
        out = self.ok("exclude", "Documents/x")
        self.assertNotIn("in ~/Documents/Sub/draft-", out)
        self.assertNotIn("To keep one of the folders above", out)
        self.rows(yes(self.docs))
        self.collect()
        self.rows(yes(self.docs), exclude={"patterns": ["draft-*"]})
        out = self.ok("exclude", "Documents/x")
        self.assertIn("in ~/Documents/Sub ", out)
        self.assertNotIn("Sub/draft-", out)

    def test_names_that_were_allowed_already_are_learned_again(self):
        self.rows(yes(self.docs), suggest={"share": "names"})
        self.assertEqual(self.driver(do="learn", apply=False)["calls"], 0)
        self.assertEqual(self.driver(do="learn", apply=True)["calls"], 1)


UNDO_IN_A_CHILD = """import os, signal, sys, threading
sys.path.insert(0, %r)
signal.signal(signal.SIGINT, signal.default_int_handler)
from hayfind import plan
p = plan.build([], back=True, target=plan.last_change().data)
%s
try:
    plan.carry_out(p, "test", "hayfind config undo", say=lambda text: print(text, flush=True))
except plan.Stopped:
    print("stopped")
except plan.Sorry as e:
    print("sorry:", e)
"""
