"""_overview_checks.py: the checks test_s_overview and test_v_overview run, each on its own Python: the page of
`hayfind config`, `config why`, `locations`, and what status shares with them (hayfind/overview.py).

Every world is invented, in a temp folder with a home, a state home and a profile of its own. A child process fills the
index with a real collect and answers the commands, which newcommands.UNFINISHED leaves out until the merge: the child
takes them off that list for itself. What a test can't have here (a folder macOS denies, an app's notes) is written
into the index as collect writes it.
"""
from __future__ import annotations

import copy
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unicodedata
from pathlib import Path

from _collection_controls import RUN, TOOLS, World
from _harness import SRC

CHILD = """
import json, sys
sys.path[:0] = [%r]
from hayfind import newcommands as N
for n in ("config", "config why", "config facts", "config suggest", "locations list"):
    N.UNFINISHED.pop(n, None)
""" % str(SRC)
MAIN = CHILD + "from hayfind import cli\nsys.exit(cli.main(sys.argv[1:]))\n"
OLD_KEYS = ("home", "index", "runs", "redactions", "pages", "vectors", "server", "gpu", "log", "readers", "models")
PINNED = {"HAYFIND_FAKE_NOW": "12:00", "HAYFIND_FAKE_FREE_GIB": "9", "HAYFIND_FAKE_MEMSIZE_GB": "16"}


class Home(World):
    """A World whose folders lie in its home, and the commands in a child."""

    def __init__(self, base):
        World.__init__(self, base)
        self.docs = self.home / "Documents"

    def file(self, rel, text="invented words about coffee"):
        p = self.home / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
        return p

    def rows(self, *rows, **more):
        """The profile with these folders: "~/x" indexed, "-~/x" left out, or a whole row."""
        self.profile(dict({"contract_version": 2, "locations": [r if isinstance(r, dict) else
                                                                   {"path": r.lstrip("-"), "index": r[0] != "-"}
                                         for r in rows], "id_roots": [str(self.home)]}, **more))

    def collect(self):
        rc, out, err = self.run(RUN, "collect")
        assert rc == 0, (rc, out, err)

    def hf(self, *args, **extra):
        r = subprocess.run([sys.executable, "-I", "-B", "-c", MAIN] + list(args), env=self.env(**dict(PINNED, **extra)),
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=120, cwd=str(self.base))
        return r.returncode, r.stdout.decode("utf-8"), r.stderr.decode("utf-8")

    def python(self, code, *args):
        r = subprocess.run([sys.executable, "-I", "-B", "-c", CHILD + code] + list(args), env=self.env(**PINNED),
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=120, cwd=str(self.base))
        assert r.returncode == 0, r.stderr.decode("utf-8")
        return json.loads(r.stdout.decode("utf-8"))

    def sql(self, *statements):
        db = sqlite3.connect(str(self.state / "index.db"))
        with db:
            for s in statements:
                db.execute(*(s if isinstance(s, tuple) else (s,)))
        db.close()

    def state_of(self, folder, state, reason=None):
        self.sql(("INSERT OR REPLACE INTO folder_states(path, state, reason, seen) VALUES (?,?,?,?)",
                  (str(folder), state, reason, "2026-12-20T10:00:00+02:00")))


# A stand-in for pdftotext and pdfinfo: a PDF here holds its text.
PDFTOOL = """#!%s
import sys
args = sys.argv[1:]
if args == ["-v"]:
    sys.exit(sys.stderr.write("pdftotext version 1.0\\n") and 0)
text = open(next(a for a in args if a.endswith(".pdf")), encoding="utf-8").read()
if text == "locked":
    sys.exit(1)
if "-enc" in args:
    sys.stdout.write(text)
"""
LONG = "Invented words about a gravel path that runs along the kelp beds, past the old boat house."

ACUTE = chr(0xe9)
TELLING = ("Divorce", "Secretplan", "salary", "Oldjob", "stranger-home")

# Facts with every field set, as no single Mac has them: what a renderer does with each is tested on these.
FULL = {
    "version": "0.1.7", "mac": {"model": "MacBook Air", "chip": "Apple M3", "memory_gb": 16, "free_disk_gb": 120},
    "model": {"name": "Model-A", "peak_gib": 3.2, "next": "Model-B"}, "answers": "Answerer",
    "by_meaning": {"texts": 5000, "older": True, "to_do": ["page", "Oldjobs", "/Volumes/x/Divorce/old"], "ready": [
        {"what": ["note", "/Volumes/x/Divorce"], "back_to": None}, {"what": ["file", "convo"], "back_to": "2026-06"}]},
    "scans": {"answer": "index"}, "archives": {"on": True, "archives": 21, "documents": 22},
    "schedule": {"lines": ["Big jobs            at night, 01:00 to 06:00"], "now": {"code": "up_to_date",
                                                                                     "text": "up to date"},
                 "sleep": "this Mac sleeps at night"},
    "apps": [{"app": "convo", "name": "Claude Code chats", "builtin": True, "state": "on", "count": 5,
              "noun": "conversation"},
             {"app": "note", "name": "Apple Notes", "builtin": True, "state": "off", "count": 7, "noun": "note"},
             {"app": "Oldjobs", "name": "Oldjobs", "builtin": False, "state": "missing", "count": 3,
              "noun": "document"}],
    "folders": [dict({"path": "/Volumes/x/" + name, "state": state, "count": None, "not_downloaded": None,
                      "scans": None, "why": None, "marker": None, "in": None}, **more) for name, state, more in (
        ("a", "indexed", {"count": 11, "scans": 12, "not_downloaded": 13}), ("Divorce", "left_out", {}),
        ("Divorce/old", "left_out", {"why": "gone"}), ("c", "waiting", {"why": "denied", "count": 14}),
        ("d", "not_found", {"count": 15}),
        ("e", "left_out", {"why": "marker", "marker": ".hayfind-ignore", "in": "/Volumes/x/Divorce"}))],
    "patterns": [{"pattern": "salary*", "in": None}, {"pattern": "*.log", "in": "/Volumes/x/a"}],
    "not_downloaded": 99, "names": {"on": True, "count": 16}, "default_skips": ["~/Library", ".git"],
    "access": {"ok": True, "at": "2026-12-20T10:00:00+02:00"},
    "last_change": {"at": "2026-12-21T11:30:00+0200", "who": "Oldjob-app", "undo": True, "changes": [
        {"what": "left_out", "path": "/Volumes/x/Divorce", "name": None, "key": None, "value": None},
        {"what": "name_out", "path": None, "name": "salary*", "key": None, "value": None},
        {"what": "setting", "path": None, "name": None, "key": "suggest.share", "value": "Secretplan"}]},
}
# Fields no line shows by themselves: a name a program uses, or one whose words stand in another field.
SILENT = {("by_meaning", "texts"), ("schedule", "now", "code"), ("schedule", "now", "text"), ("apps", "app"), ("apps", "builtin")}


def leaves(x, way=()):
    """(the way there, value) of every value in facts that is neither a dict nor a list."""
    if isinstance(x, (dict, list)):
        for k, v in x.items() if isinstance(x, dict) else enumerate(x):
            for y in leaves(v, way + (k,)):
                yield y
    else:
        yield way, x


def changed(x, way, value):
    """A copy of `x` with `value` at `way`."""
    x = copy.deepcopy(x)
    at = x
    for k in way[:-1]:
        at = at[k]
    at[way[-1]] = value
    return x


class RenderChecks(object):
    """The renderers, on facts that are given."""

    def setUp(self):
        from hayfind import overview
        self.O = overview

    def test_every_fact_is_on_the_page_and_on_the_one_that_is_shared(self):
        O = self.O
        text, shared = O.lines(FULL), O.lines(O.share(FULL))
        self.assertEqual(json.loads(json.dumps(FULL)), FULL)                     # --json prints them as they are
        for way, value in leaves(FULL):
            named = tuple(k for k in way if not isinstance(k, int))
            if value is None or named in SILENT:
                continue
            other = {bool: lambda v: not v, int: lambda v: v + 1000, float: lambda v: v + 1000}.get(
                type(value), lambda v: "2025-01-02T03:04:05+02:00" if named[-1] == "at" else "pdf" if
                named[-1] == "answer" else "left_out" if
                v == "added" else "2025-01" if named[-1] == "back_to" else "added" if
                named[-1] == "what" and v in ("left_out", "name_out", "setting") else "off" if v == "on" else "on" if
                named == ("apps", "state") else "refused" if named == ("folders", "state") else "cant_tell" if
                named == ("folders", "why") and v == "denied" else "away" if
                named[-1] == "why" else v + "x")(value)
            more = {"refused": lambda f: changed(f, way[:-1] + ("why",), "denied")}.get(other, lambda f: f)
            with self.subTest(way=way):
                self.assertNotEqual(O.lines(more(changed(FULL, way, other))), text)
        self.assertEqual(len(text), len(shared))                                  # the same lines, in the same order

    def test_the_shared_facts_differ_from_the_page_in_names_alone(self):
        got = dict(leaves(self.O.share(FULL)))
        full = dict(leaves(FULL))
        self.assertEqual(set(got), set(full))
        differ = {tuple(k for k in way if not isinstance(k, int)) for way in full if full[way] != got[way]}
        self.assertEqual(differ, {("apps", "app"), ("apps", "name"), ("folders", "path"), ("folders", "in"),
                                  ("by_meaning", "to_do"), ("by_meaning", "ready", "what"),
                                  ("patterns", "pattern"), ("patterns", "in"), ("last_change", "who"),
                                  ("last_change", "changes", "path"), ("last_change", "changes", "name"),
                                  ("last_change", "changes", "value")})
        # the same folder has the same number everywhere
        self.assertEqual(got[("folders", 1, "path")], got[("by_meaning", "ready", 0, "what", 1)])
        self.assertEqual(got[("folders", 1, "path")], got[("last_change", "changes", 0, "path")])
        self.assertEqual(got[("folders", 1, "path")], got[("folders", 5, "in")])

    def test_no_telling_name_is_shared(self):
        facts = dict(copy.deepcopy(FULL), keys=[{"key": "Secretplan", "value": "salary"}],
                     skips=[{"kind": "own", "name": "salary*", "folders": 3}])
        facts["folders"][5]["marker"] = ".Secretplan"
        facts["last_change"]["changes"].append({"what": "setting", "path": None, "name": None,
                                                "key": "sources.Oldjobs", "value": True})
        page = self.O.page(facts)
        shared = self.O.page(self.O.share(facts)) + json.dumps(self.O.share(facts))
        for word in TELLING[:4]:
            self.assertIn(word, page)
            self.assertNotIn(word, shared)

    def test_a_change_of_what_comes_first(self):
        """The page says the value as the person types it, the report for a bug only that it changed."""
        facts = copy.deepcopy(FULL)
        for value, says in ((["~/Divorce, old", "notes"], ' to "~/Divorce, old", notes'), ([], " to the suggested order")):
            facts["last_change"]["changes"] = [{"what": "setting", "path": None, "name": None, "key": "order.first",
                                                "value": value}]
            self.assertIn("set order.first" + says, self.O.page(facts))
            shared = self.O.page(self.O.share(facts))
            self.assertIn("set order.first", shared)
            self.assertNotIn("set order.first to", shared)
            self.assertNotIn("Divorce", shared + json.dumps(self.O.share(facts)))

    def test_a_fact_that_is_not_there_yet_has_no_line(self):
        none = dict(copy.deepcopy(FULL), answers=None, names=None, access=None, last_change=None, model=None,
                    schedule=None, apps=None, not_downloaded=None, by_meaning=None, scans=None,
                    archives=None)
        none["folders"] = [dict(FULL["folders"][0], scans=None, not_downloaded=None)]
        none["patterns"] = []
        none["mac"] = {"model": "Mac", "chip": None, "memory_gb": None, "free_disk_gb": None}
        page = self.O.page(none)
        self.assertEqual(page.split("\n")[:5], ["hayfind 0.1.7 on this Mac", "", "FOLDERS", "  indexed     "
                                                "/Volumes/x/a              11 documents", ""])
        for word in ("None", "{", "FILES BY NAME", "Answers", "Last change", "Full Disk", "APPS", "scan", "Scan", "undo",
                     "Search by", "Ready so", "\n\n\n"):
            self.assertNotIn(word, page)
        facts = copy.deepcopy(FULL)
        self.assertIn("config undo", self.O.page(facts))
        facts["last_change"]["undo"] = False                       # the command isn't there yet
        self.assertNotIn("undo", self.O.page(facts))
        self.assertIn("Last change", self.O.page(facts))

    def test_a_name_never_begins_a_line_or_reaches_the_terminal_raw(self):
        nasty = "/Volumes/x/a\n  left out    /b\r\x1b[2J" + chr(0x202e) + "c"
        facts = copy.deepcopy(FULL)
        for f in facts["folders"]:
            f["path"], f["in"] = nasty, f["in"] and nasty
        for p in facts["patterns"]:
            p["pattern"], p["in"] = nasty, p["in"] and nasty
        for c in facts["last_change"]["changes"]:
            c.update({k: nasty for k in ("path", "name", "key", "value") if c[k]})
        facts["last_change"]["who"] = facts["apps"][2]["name"] = nasty
        facts["by_meaning"]["to_do"] = facts["by_meaning"]["ready"][0]["what"] = [nasty]
        facts["keys"] = [{"key": nasty, "value": [nasty]}]
        self.assertEqual(self.O.page(facts).count("\n"), len(self.O.lines(facts)) - 1)
        said = self.O.page(facts) + "\n".join(self.O.folder_lines(facts)) + self.O.gone_words([nasty])
        w = self.O._said
        for char in ("\r", "\x1b", chr(0x202e), "\n  left out    /b"):
            self.assertNotIn(char, said)
        rules = type("R", (), {"s": type("S", (), {"marker": nasty}), "old": False})
        for rule in ("left_out", "indexed", "denied", "marker", "default_skip", "pattern", "kind", "no_row", "hidden",
                     "tool_folder", "dir_name", "link_folder", "link_target", "link_outside", "link_gone",
                     "cant_tell", "own_folder"):
            got = self.O.why_lines(w(rules, nasty, False, "not_indexed", rule, row=nasty, other=nasty, place=nasty,
                                     pattern=nasty, reason=nasty, target="left_out"))
            self.assertLessEqual("\n".join(got).count("\n"), 1)
            for char in ("\r", "\x1b", chr(0x202e)):
                self.assertNotIn(char, "".join(got), rule)

    def test_no_answer_and_leave_them_alone_read_differently(self):
        said = {a: [x for x in self.O.page(dict(copy.deepcopy(FULL), scans={"answer": a})).split("\n")
                    if x.startswith("Scans ")] for a in (None, "none", "index", "pdf")}
        self.assertEqual(said, {
            None: ["Scans               not answered. hayfind can't read them yet"],
            "none": ["Scans               left alone"],
            "index": ["Scans               only into hayfind's index, once hayfind can read them"],
            "pdf": ["Scans               into the PDFs, once hayfind can read them"]})

    def test_the_words_for_a_source_that_is_off(self):
        self.assertEqual(self.O.off_words("note", 7), "   (off: searches leave it out; 7 entries stay in the index; "
                                                      "`hayfind apps off notes` can delete them)")
        self.assertEqual(self.O.off_words("reminder", 0), "   (off)")
        self.assertEqual(self.O.OFF_LINE, "off (hayfind apps switches them): ")


class CommandChecks(object):
    """The commands, each in a child, on an invented home."""

    def setUp(self):
        base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-ov-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(base), True)
        self.w = Home(base)

    def page(self, *args):
        rc, out, err = self.w.hf(*(args or ("config",)))
        self.assertEqual((rc, err), (0, ""))
        return out

    def facts(self, *args):
        return json.loads(self.page("config", "--json", *args))

    def folder(self, name, facts=None):
        return next(f for f in (facts or self.facts())["folders"] if f["path"].endswith("/" + name))

    def why(self, path):
        """(the text, the facts) for a path below the home."""
        path = str(path) if str(path).startswith("/") else str(self.w.home / path)
        text = self.page("config", "why", path).rstrip("\n")
        return text, json.loads(self.page("config", "why", path, "--json"))

    # ------------------------------------------------------------------ scans

    def pdfs(self, *rows, **files):
        """An index with PDFs of this text: "" is a scan, "locked" one the converter can't open."""
        w = self.w
        tool = w.base / "pdftool"
        tool.write_text(PDFTOOL % sys.executable, encoding="utf-8")
        tool.chmod(0o755)
        for name, text in files.items():
            w.file("Documents/%s.pdf" % name.replace("__", "/"), text)
        self.more = {"tools": dict(TOOLS, pdftotext=str(tool), pdfinfo=str(tool))}
        w.rows(*(rows or ("~/Documents",)), **self.more)
        w.collect()

    def scans(self, *args):
        """(the fact, the line)"""
        line = [x for x in self.page("config", *args).split("\n") if x.startswith("Scans")]
        return self.facts()["scans"], line[0] if line else None

    def counted(self):
        got = self.w.python("from hayfind import config, overview\nprint(json.dumps(overview.pdfs_of(config.load())))")
        return {os.path.basename(k): tuple(v) for k, v in got.items()}

    NOT_ANSWERED = ({"answer": None}, "Scans               not answered. hayfind can't read them yet")

    def test_scans_without_an_answer(self):
        self.pdfs(Scan="", Text=LONG, Second__Scan="")
        self.assertEqual(self.counted(), {"Documents": (3, 2)})
        self.assertEqual(self.scans(), self.NOT_ANSWERED)
        self.assertEqual([f["scans"] for f in self.facts()["folders"]], [None])
        shared = self.w.python("from hayfind import overview as O\n"
                               "print(json.dumps(O.page(O.share(O.gather()))))")
        self.assertIn(self.NOT_ANSWERED[1], shared.split("\n"))
        for word in ("Second", "Documents", ".pdf"):
            self.assertNotIn(word, shared)

    def test_what_is_no_scan(self):
        self.pdfs(Text=LONG, Locked="locked")
        self.w.file("Documents/empty.md", "")
        self.w.file("Documents/letter.eml", "From: a@example.com\nSubject: coffee\n\ninvented words about coffee\n")
        self.w.collect()                                         # converted as a PDF is, and still none
        self.assertEqual(self.counted(), {"Documents": (1, 0)})
        self.assertEqual(self.scans(), (None, None))

    def test_a_text_the_secret_scan_withheld_is_no_scan(self):
        self.pdfs(Text=LONG)
        self.w.sql("UPDATE chunks SET text = 'File ' || char(183) || ' file:x [chunk withheld: secret scan]'")
        self.assertEqual(self.counted(), {"Documents": (1, 0)})
        self.assertEqual(self.scans(), (None, None))

    def test_scans_in_a_folder_that_is_left_out_are_nobodys_question(self):
        self.pdfs(Text=LONG, Taxes__Scan="")
        self.assertEqual(self.scans(), self.NOT_ANSWERED)
        self.w.rows("~/Documents", "-~/Documents/Taxes", **self.more)      # the index still holds it
        self.assertEqual(self.counted(), {"Documents": (1, 0)})
        self.assertEqual(self.scans(), (None, None))

    def test_each_answer_is_on_the_page_in_json_and_in_the_history(self):
        self.w.file("Documents/a.md")
        self.w.rows("~/Documents")
        self.w.collect()
        self.assertEqual(self.scans(), (None, None))
        for answer, words in (("index", "only into hayfind's index, once hayfind can read them"), ("none", "left alone"),
                              ("pdf", "into the PDFs, once hayfind can read them")):
            self.change("Terminal", scans={"answer": answer})
            self.assertEqual(self.scans(), ({"answer": answer}, "Scans               " + words))
            self.assertIn("scans.answer to %s" % answer, self.page("config", "history"))
        from hayfind import plan
        said = {a: plan.words({"what": "setting", "key": "scans.answer", "value": a}) for a in (None, "index", "none")}
        self.assertEqual(said, {
            None: "Scans: not answered.",
            "index": "Scans: only into hayfind's index. hayfind keeps your answer until it can read them.",
            "none": "Scans: left alone. hayfind keeps your answer until it can read them."})

    # ------------------------------------------------------------------ the folders

    def test_the_page_of_a_whole_run(self):
        w = self.w
        for rel in ("Documents/a.md", "Documents/b.md", "Documents/Taxes/c.md", "Documents/Taxes/2026/d.md",
                    "Documents/node_modules/x.md", "Documents/deep/node_modules/x.md", "Gone/z.md"):
            w.file(rel)
        w.rows("~/Documents", "-~/Documents/Taxes", "~/Documents/Taxes/2026", "~/Gone",
               **{"exclude": {"patterns": ["*.log"]}})
        w.collect()
        shutil.rmtree(str(w.home / "Gone"))
        page = self.page()
        for line in ("  indexed     ~/Documents               2 documents",             # each counted once
                     "  left out    ~/Documents/Taxes", "  indexed     ~/Documents/Taxes/2026    1 document",
                     "  not found   ~/Gone                    1 document kept in the index",
                     "  by name     *.log                     left out everywhere",
                     "  password managers, browser profiles and cookies, keychains, locked notes, Apple Mail's own "
                     "mail folder, files that hold keys or passwords, and login folders such as .ssh and .aws",
                     "  ~/Library, apps, photo and music libraries, hidden folders, .git, node_modules, .Trash, "
                     "text files over 2 MB",
                     "  on    Claude Code chats   0 conversations", "  off   Apple Notes",
                     "Change something: hayfind locations, exclude, apps, schedule, models"):
            self.assertIn(line, page.split("\n"))
        folders = page.split("FOLDERS\n")[1].split("\n\n")[0]
        for args in (("locations",), ("locations", "list")):
            self.assertEqual(self.page(*args), "FOLDERS\n" + folders + "\n")
        advanced = self.page("config", "--advanced")
        self.assertRegex(advanced, r"(?m)^  node_modules +folders of this name: 2 folders skipped in the last index")
        self.assertRegex(advanced, r"(?m)^  __pycache__ +folders of this name$")
        self.assertIn('  exclude.patterns = ["*.log"]\n', advanced)
        self.assertNotIn("EVERY KEY", page)

    def test_a_left_out_folder_that_was_renamed_is_named(self):
        w = self.w
        for rel in ("Documents/a.md", "Documents/Private %s/c.md" % ACUTE, "Documents/Kept/k.md"):
            w.file(rel)
        os.symlink(str(w.docs), str(w.home / "Link"))
        spelled = ("~/Documents/Private " + ACUTE, "~/documents/PRIVATE " + ACUTE.upper(),
                   unicodedata.normalize("NFD", "~/Documents/Private " + ACUTE), "~/Link/Private " + ACUTE,
                   "/System/Volumes/Data%s/Documents/Private %s" % (w.home, ACUTE))
        old = w.docs / ("Private " + ACUTE)
        advice = "isn't there any more. If you renamed it, leave out the new name"
        for i, path in enumerate(spelled):
            with self.subTest(path=path):
                w.rows("~/Documents", "-" + path)
                rc, out, err = w.hf("locations")
                if rc != 0:                              # the profile refuses this spelling, so no row can have it
                    self.assertIn("System/Volumes/Data", path)
                    continue
                self.assertNotIn(advice, out)
                self.assertNotIn("left out, but", self.page("status"))
                os.rename(str(old), str(w.docs / "New"))
                line = [x for x in self.page("locations").split("\n") if advice in x]
                self.assertEqual(len(line), 1)
                name = unicodedata.normalize("NFC", path)
                self.assertIn(name, line[0])
                self.assertIn("left out, but not there any more: %s. If you renamed it, leave out the new name" % name,
                              self.page("status").split("\n"))
                self.assertEqual(len(json.loads(self.page("status", "--json"))["left_out_gone"]), 1)
                os.rename(str(w.docs / "New"), str(old))

    def test_denied_missing_and_empty_read_differently(self):
        w = self.w
        for name in ("Full", "Empty", "Gone", "Denied", "New"):
            (w.home / name).mkdir()
        for name in ("Full", "Gone", "Denied"):
            w.file(name + "/a.md")
        w.rows("~/Full", "~/Empty", "~/Gone", "~/Denied")
        w.collect()
        w.state_of(w.home / "Denied", "denied")
        shutil.rmtree(str(w.home / "Gone"))
        w.rows("~/Full", "~/Empty", "~/Gone", "~/Denied", "~/New")
        got = [re.sub(" +", " ", x) for x in self.page("locations").split("\n")[1:6]]
        self.assertEqual(got, [" indexed ~/Full 1 document", " indexed ~/Empty 0 documents",
                               " not found ~/Gone 1 document kept in the index",
                               " waiting ~/Denied needs Full Disk Access. 1 document kept, not updated",
                               " indexed ~/New not read yet"])

    def test_a_folder_the_disk_does_not_let_anyone_look_into_is_not_gone(self):
        w = self.w
        w.file("Up/In/a.md")
        w.file("Up/Out/a.md")
        w.rows("~/Up/In", "-~/Up/Out")
        os.chmod(str(w.home / "Up"), 0)
        try:
            page = self.page("locations")
            self.assertRegex(page, r"(?m)^  waiting +~/Up/In +can't be looked at now$")
            self.assertRegex(page, r"(?m)^  left out +~/Up/Out$")
        finally:
            os.chmod(str(w.home / "Up"), 0o700)

    def test_a_folder_name_with_a_line_break_fakes_no_line(self):
        w = self.w
        name = "a\n  indexed     Fake\x1b[2J"
        (w.home / name).mkdir()
        w.rows("-~/" + name)
        for args in (("config",), ("locations",), ("config", "--advanced"), ("config", "why", str(w.home / name))):
            out = self.page(*args)
            self.assertNotIn("\x1b", out)
            self.assertNotIn("\n  indexed     Fake", out)
            self.assertIn("a\\n  indexed", out)

    def test_an_untouched_older_profile(self):
        w = self.w
        w.file("Documents/a.md")
        w.profile({"roots": ["~/Documents"], "exclude": {"paths": ["~/Documents/Taxes"]}})
        page = self.page()
        self.assertIn("  indexed     ~/Documents               not read yet\n", page)       # and no index is needed
        self.assertNotIn("0 documents", page)
        w.collect()
        page = self.page("config", "--advanced") + self.page()
        self.assertIn("  indexed     ~/Documents               1 document\n", page)
        self.assertIn("  left out    ~/Documents/Taxes         isn't there any more", page)
        self.assertIn("\n  hidden folders, .git, node_modules, .Trash, text files over 2 MB\n", page)
        for skip in ("~/Library", "/Applications", "photoslibrary", "music", "caches"):
            self.assertNotIn(skip, page)
        self.assertNotIn("to be removed", self.page("status"))
        self.assertNotIn("to_be_removed", json.loads(self.page("status", "--json")))

    # ------------------------------------------------------------------ the apps, access and the last change

    def test_apps_on_off_with_entries_and_off_without(self):
        w = self.w
        w.file("Documents/a.md")
        w.rows("~/Documents", sources={"apple_notes": False, "apple_reminders": False})
        w.collect()
        db = sqlite3.connect(str(w.state / "index.db"))
        db.row_factory = sqlite3.Row
        row = dict(db.execute("SELECT * FROM documents").fetchone())
        db.close()
        for i in range(2):
            doc = dict(row, doc_id="note:%d" % i, source="note", path=None)
            w.sql(("INSERT INTO documents(%s) VALUES (%s)" % (", ".join(doc), ", ".join("?" * len(doc))),
                   tuple(doc.values())))
        page = self.page().split("\n")
        for line in ("  on    Claude Code chats   0 conversations", "  off   Apple Reminders",
                     "  off   Apple Notes         2 notes hidden, not deleted"):
            self.assertIn(line, page)
        status = self.page("status").split("\n")
        self.assertIn("  note      live 2   (off: searches leave it out; 2 entries stay in the index; `hayfind apps "
                      "off notes` can delete them)", status)
        self.assertIn("  reminder    (off)", status)
        self.assertIn("off (hayfind apps switches them): notes, reminders", status)

    def test_full_disk_access_is_what_the_index_job_found(self):
        w = self.w
        w.file("Documents/a.md")
        w.rows("~/Documents")
        w.collect()
        self.assertIsNone(self.facts()["access"])                 # a run from a terminal says nothing about the job

        def job(files, seen, state="ok"):
            w.sql("DELETE FROM runs", ("INSERT INTO runs(run_id, kind, started, ended, ok, stats) VALUES (?,?,?,?,?,?)",
                                       ("r1", "collect", "2026-12-20T09:00:00+02:00", "2026-12-20T11:00:00+02:00", 1,
                                        json.dumps({"job_run": 1, "access.file": files}))))
            w.sql(("UPDATE folder_states SET state=?, seen=?", (state, seen)))
        job("ok", "2026-12-20T10:00:00+02:00")
        self.assertEqual(self.facts()["access"], {"ok": True, "at": "2026-12-20T09:00:00+02:00"})
        self.assertIn("Full Disk Access    the index job has it, checked ", self.page())
        job("ok", "2026-12-21T10:00:00+02:00")                    # the folder was read by a later run, not by the job
        self.assertIsNone(self.facts()["access"])
        job("ok", "2026-12-21T10:00:00+02:00", "denied")
        self.assertIsNone(self.facts()["access"])
        job("denied", "2026-12-20T10:00:00+02:00", "denied")
        self.assertIn("the index job doesn't have it", self.page())

    def change(self, who, **profile):
        return self.w.python("""
from hayfind import profile_store
new = json.loads(sys.argv[1])
profile_store.mutate(lambda data: dict(data, **new), who=sys.argv[2])
print("1")
""", json.dumps(profile), who)

    def test_the_last_change_and_since_when_a_folder_is_left_out(self):
        w = self.w
        w.file("Documents/a.md")
        w.file("Documents/Taxes/b.md")
        w.rows("~/Documents")
        self.assertIsNone(self.facts()["last_change"])
        rows = [{"path": "~/Documents", "index": True}, {"path": "~/Documents/Taxes", "index": False}]
        self.change("Terminal", locations=rows)
        last = self.facts()["last_change"]
        self.assertEqual((last["who"], last["undo"]), ("Terminal", True))
        self.assertEqual([(c["what"], c["path"]) for c in last["changes"]], [("left_out", str(w.docs / "Taxes"))])
        self.assertRegex(self.page(), r"(?m)^Last change         .*\d\d:\d\d, Terminal: left out ~/Documents/Taxes\. "
                         r"`hayfind config undo` shows how to take it back, and asks$")
        text, facts = self.why("Documents/Taxes/b.md")
        self.assertIsNotNone(facts["since"])
        self.assertRegex(text, r"is left out\. You did that on \d+ [A-Z][a-z]+\. To bring this folder back: ")
        w.rows("~/Documents", "-~/Documents/Taxes", "-~/Documents/Hand")
        self.assertNotIn("You did that", self.why("Documents/Hand/b.md")[0])       # typed by hand: no date is known
        self.change("Terminal", schedule={"big": "night"})                         # and the history has found it since
        self.assertIn("left out", self.why("Documents/Hand/b.md")[0])
        self.assertNotIn("You did that", self.why("Documents/Hand/b.md")[0])
        self.assertIn("You did that", self.why("Documents/Taxes/b.md")[0])

    def test_a_file_counts_for_the_closest_folder_whatever_the_order(self):
        w = self.w
        w.file("Documents/a.md")
        w.file("Other/b.md")
        w.file("Other/c.md")
        for rows in (("~/Documents", "~"), ("~", "~/Documents")):
            w.rows(*rows, id_roots=[str(w.docs)])       # both folders hold the short names of ~/Documents
            w.collect()
            got = {os.path.basename(f["path"]): f["count"] for f in self.facts()["folders"]}
            self.assertEqual(got, {"Documents": 1, w.home.name: 2}, rows)

    # ------------------------------------------------------------------ config why

    def test_why_every_answer(self):
        w = self.w
        there = ("Documents/letter.md", "Documents/Taxes/2025/letter.md", "Documents/Taxes/2026/letter.md",
                 "Documents/Private/plan.md", "Library/Logs/build.txt", "Documents/debug.log", "Documents/clip.mov",
                 "Documents/node_modules/x.md", "Documents/.h/x.md", "Documents/Skips/x.tmp")
        w.rows("~", "-~/Documents/Taxes", "~/Documents/Taxes/2026", {"path": "~/Documents/Skips", "index": True,
                                                                     "skip": ["*.tmp"]},
               **{"exclude": {"patterns": ["*.log"]}})
        T, no = "~/Documents/Taxes", ": not indexed."
        want = {
            "Documents/letter.md": ("indexed", ": indexed.\n~ is indexed."),
            "Documents/Taxes/2025/letter.md": ("left_out", no + "\n%s is left out. To bring this folder back: hayfind "
                                               "locations include %s/2025" % (T, T)),
            "Documents/Taxes/2025/": ("left_out", no + "\n%s is left out. To bring this folder back: hayfind "
                                      "locations include %s/2025" % (T, T)),
            "Documents/Taxes/2026/letter.md": ("indexed", ": indexed.\n%s/2026 is indexed, and it's closer to this "
                                               "file than %s, which is left out." % (T, T)),
            ".ssh/config": ("denied", no + " hayfind never reads this folder, and no setting changes that."),
            "Library/Logs/build.txt": ("default_skip", no + " hayfind leaves out ~/Library unless you add a folder in "
                                       "it: hayfind locations add ~/Library/Logs"),
            "Documents/debug.log": ("pattern", no + " You leave out files named *.log in every folder."),
            "Documents/x.log/a.md": ("pattern", no + " You leave out folders named *.log in every folder."),
            "Documents/Skips/x.tmp": ("pattern", no + " You leave out files named *.tmp in ~/Documents/Skips."),
            "Documents/clip.mov": ("kind", ": not found by its name. hayfind can't read this kind of file, and finding "
                                   "files by name is off. If one of your documents mentions it, it's listed there."),
            "Documents/node_modules/x.md": ("tool_folder", no + " hayfind leaves out folders named node_modules "
                                            "unless you add one: hayfind locations add ~/Documents/node_modules"),
            "Documents/.h/x.md": ("hidden", no + " hayfind leaves out hidden folders unless you add one: hayfind "
                                  "locations add ~/Documents/.h"),
        }
        for exists in (False, True):
            for rel in there if exists else ():
                w.file(rel)
            for rel, (rule, said) in want.items():
                with self.subTest(rel=rel, exists=exists):
                    text, facts = self.why("%s/%s" % (w.home, rel))
                    self.assertEqual(text, "~/" + rel.rstrip("/") + said)
                    self.assertEqual(facts["rule"], rule)
                    if rule != "kind":
                        self.assertEqual(rule, self.ruled(rel))
        marker = w.docs / "Private" / ".hayfind-ignore"
        marker.write_text("")
        self.assertEqual(self.why("Documents/Private/plan.md")[0], "~/Documents/Private/plan.md: not indexed. There's "
                         "a file named .hayfind-ignore in ~/Documents/Private. Remove it to index the folder.")
        self.assertEqual(self.ruled("Documents/Private/plan.md"), "marker")
        self.assertEqual(self.why("Documents/Taxes")[0], "%s: not indexed.\n%s is left out. To bring this folder back: "
                         "hayfind locations include %s" % (T, T, T))

    def ruled(self, rel):
        """The rule locations.Rules itself decides by."""
        return self.w.python("""
import os
from hayfind import config, locations
r = locations.Rules(locations.settings(config.load().get))
p = sys.argv[1]
print(json.dumps(r.read(p.rstrip("/"), is_dir=p.endswith("/")).rule))
""", "%s/%s" % (self.w.home, rel))

    def test_why_outside_the_list_a_big_file_and_an_app(self):
        w = self.w
        w.file("Documents/big.txt", "x" * 2000001)
        w.file("Documents/ok.txt")
        w.rows("~/Documents")
        self.assertEqual(self.why("Pictures/a b/x.md"), (
            "~/Pictures/a b/x.md: not indexed. It isn't in a folder you index. To add its folder: hayfind locations "
            "add ~/'Pictures/a b'", self.why("Pictures/a b/x.md")[1]))
        self.assertEqual(self.why("Documents/big.txt")[1]["rule"], "size")
        self.assertIn("over 2 MB", self.why("Documents/big.txt")[0])
        self.assertEqual(self.why("Documents/ok.txt")[1]["answer"], "indexed")
        chat = self.why(".claude/projects/x/s.jsonl")
        self.assertEqual((chat[1]["rule"], chat[1]["app"], chat[1]["answer"]), ("app", "convo", "indexed"))
        w.rows("~/Documents", sources={"claude_transcripts": False})
        self.assertIn("not indexed. Claude Code chats: switched off.", self.why(".claude/projects/x/s.jsonl")[0])

    def test_why_a_folder_of_the_list_that_is_a_link(self):
        w = self.w
        names = {"Linked": "a", "x.kdbx": "b", "Out": "c", "Away": "d"}
        for name, to in names.items():
            w.file("store/%s/x.md" % to)
            (w.home / name).symlink_to(w.home / "store" / to)
        w.rows("~/Linked", "~/x.kdbx", "-~/Out")
        for name in ("Linked", "x.kdbx"):
            self.assertEqual(self.why(name)[0], "~/%s: indexed.\nIt's one of the folders you index." % name)
        self.assertEqual(self.why("Out")[1]["rule"], "left_out")
        self.assertEqual(self.why("Away")[1]["rule"], "no_row")             # not in the list: a link like any other
        w.rows("~/Documents")
        self.assertEqual(self.why("x.kdbx")[1]["rule"], "denied")

    def test_why_names_no_command_that_would_be_refused(self):
        w = self.w
        w.file("Secretplan/x.md")
        w.rows("~/Documents")
        for rel, near in (("Secretplan", "Secretplan"), ("Secretplan/x.md", "Secretplan")):
            text, facts = self.why(rel)
            self.assertEqual(text, "~/%s: not indexed. It isn't in a folder you index, and ~/%s can't be added by itself: "
                             "passwords or keys may be kept there." % (rel, near))
            self.assertEqual((facts["rule"], facts["can_add"]), ("no_row", False))
        self.assertEqual(w.hf("locations", "add", str(w.home / "Secretplan"), "--plan")[0], 5)
        w.rows("~")
        for rel, said in (("Documents/.secrets/x.md", "hidden folders, here ~/Documents/.secrets."),
                          ("Library/Secretplan/x.md", "~/Library.")):
            text, facts = self.why(rel)
            self.assertEqual((text, facts["can_add"]), ("~/%s: not indexed. hayfind leaves out %s" % (rel, said), False))
        self.assertIs(self.why("Library/Logs/build.txt")[1]["can_add"], True)

    # ------------------------------------------------------------------ status, and what the page may cost

    def test_status_keeps_every_key_and_says_what_is_to_be_removed(self):
        w = self.w
        w.file("Documents/a.md")
        w.file("Documents/Taxes/b.md")
        w.rows("~/Documents")
        w.collect()
        got = json.loads(self.page("status", "--json"))
        for key in OLD_KEYS:
            self.assertIn(key, got)
        self.assertEqual(got["to_be_removed"], "nothing")
        self.assertIn("to be removed: nothing", self.page("status").split("\n"))
        w.rows("~/Documents", "-~/Documents/Taxes")
        self.assertEqual(json.loads(self.page("status", "--json"))["to_be_removed"], "waiting")
        self.assertIn("to be removed: files you've left out, at the next run of the index job",
                      self.page("status").split("\n"))
        for args in (("status", "--no-scan"), ("status", "--no-scan", "--json")):
            page = self.page(*args)
            self.assertNotIn("to be removed", page)
            self.assertNotIn("to_be_removed", page)
        os.chmod(str(w.docs), 0)                                  # nobody can tell now, and that isn't "nothing"
        try:
            w.rows("~/Documents")
            self.assertEqual(json.loads(self.page("status", "--json"))["to_be_removed"], "unknown")
            self.assertIn("to be removed: can't tell now", self.page("status").split("\n"))
        finally:
            os.chmod(str(w.docs), 0o700)

    def test_the_servers_status_names_no_folder_and_asks_no_disk(self):
        w = self.w
        w.rows("~/Documents", "-~/Documents/Divorce")
        got = w.python("from hayfind import cmd_status\n"
                       "print(json.dumps(cmd_status.gather_status(scan=True, server=False), default=str))\n")
        self.assertNotIn("Divorce", json.dumps(got))
        self.assertNotIn("to_be_removed", got)

    def test_the_page_lists_no_folder_and_opens_no_file_of_the_persons(self):
        w = self.w
        w.file("Documents/a.md")
        w.rows("~/Documents", "-~/Documents/Taxes")
        w.collect()
        got = w.python("""
import os
home, seen = os.path.realpath(os.environ["HOME"]), []
def hook(event, args):
    if event in ("open", "os.listdir", "os.scandir") and isinstance(args[0], str):
        looks = event == "open" and args[2] & 0x8000              # O_EVTONLY: asks for a folder's name, reads nothing
        if os.path.abspath(args[0]).startswith(home) and not looks and not args[0].endswith(".hayfind.server.plist"):
            seen.append((event, args[0]))
sys.addaudithook(hook)
from hayfind import overview
overview.page(overview.gather(advanced=True))
print(json.dumps(seen))
""")
        self.assertEqual(got, [])

    def test_the_page_after_a_change_that_is_not_written(self):
        w = self.w
        w.file("Documents/a.md")
        w.file("Documents/Taxes/b.md")
        w.rows("~/Documents")
        w.collect()
        before = w.profile_path.read_bytes()
        got = w.python("""
from hayfind import config, overview
data = dict(config.load().data)
data["locations"] = data["locations"] + [{"path": "~/Documents/Taxes", "index": False}]
data["schedule"] = {"big": "night", "new": "now"}
facts = overview.gather(profile=config.loads(json.dumps(data)))
print(json.dumps([[f["state"], f["count"]] for f in facts["folders"]] + facts["schedule"]["lines"]))
""")
        self.assertEqual(got[:2], [["indexed", 1], ["left_out", None]])
        self.assertIn("at night, 01:00 to 06:00", "\n".join(got[2:]))
        self.assertEqual(w.profile_path.read_bytes(), before)

    def test_a_profile_that_cannot_be_used_is_an_error(self):
        self.w.profile_path.write_text("{", encoding="utf-8")
        for args in (("config",), ("locations",), ("config", "why", "/Users/example/a.md")):
            rc, out, err = self.w.hf(*args)
            self.assertNotEqual(rc, 0)
            self.assertEqual(out, "")
            self.assertIn("the profile can't be used", err)
