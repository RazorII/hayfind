"""test_s_link_tool.py: the link and the place of a file an app names by its full path: the server's op `link`
(hayfind.asked_link) and the `link` tool of `hayfind mcp`.

- A file, or a folder that holds one, in every spelling of its path: its link, or its place alone.
- One refusal, byte for byte, for every path that gets none: not there, never seen, left out, denied, forgotten, gone,
  of an app that's off, read through a link that leads out, with `..` in it, or asked by another user.
- The rules in force now decide: a folder just left out is refused while its rows still stand in the index.
- A folder of the profile that is a link: both paths of a place are answered, and a no to either one is a no to both.
- The disk isn't asked about the path (each call that could makes the test fail), and the refusals take the same time.
- Nothing is logged: no search, no read, and no path in any log.
- The texts of the tool, an older server's answer, a plug-in's link, and the paths search and read print whole.

Invented files under a temp HOME; every server is a child process or a stand-in. stdlib only.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import time
import unicodedata
import unittest
from unittest import mock

from _harness import require_temp_home          # noqa: E402

require_temp_home("test_s_link_tool")

import _mcp_checks as M                         # noqa: E402
from _collection_controls import CLI            # noqa: E402
from _names_checks import NamesBase, token      # noqa: E402
from _removal_checks import no, yes             # noqa: E402
from hayfind import asked_link as A             # noqa: E402
from hayfind import cmd_mcp as MCP              # noqa: E402
from hayfind import file_links as FL            # noqa: E402
from hayfind import links as L                  # noqa: E402
from hayfind.denylist import folded             # noqa: E402
from hayfind.hooks import OpenLink              # noqa: E402

IOS = "shareddocuments:///private/var/mobile/Library/Mobile%20Documents/com~apple~CloudDocs"
JOB = "job-20261201-090000"
REFUSED = {"ok": False, "error": "refused"}

# Asks this process's own server object, with every call that could ask the disk about a file made to fail for the
# folders whose names are in "never". The first request loads what a server loads once.
ASK = r'''
import builtins, json, os, sys, time
req = json.loads(sys.argv[1])
from hayfind import file_links, server
srv = server.Server("bind", None, None, 600, 5, 0, 0)
def ask(path, uid=os.geteuid()):
    return srv.dispatch({"v": 1, "op": "link", "path": path, "asker": "mcp"}, uid)
ask("/nowhere/at/all.md")
seen, never = [], [x.lower() for x in req["never"]]
def about(p):
    p = os.fsdecode(p).lower() if isinstance(p, (str, bytes, os.PathLike)) else ""
    return any("/" + x + "/" in p + "/" for x in never)
def wrap(where, name):
    real = getattr(where, name)
    def asked(*a, **kw):
        if a and about(a[0]):
            seen.append([name, os.fsdecode(a[0])])
            raise AssertionError("the disk was asked")
        return real(*a, **kw)
    setattr(where, name, asked)
for n in ("stat", "lstat", "open", "readlink", "scandir", "listdir", "access", "statvfs", "getxattr", "chdir"):
    if hasattr(os, n):
        wrap(os, n)
wrap(os.path, "realpath")
wrap(builtins, "open")
def hook(event, args):                 # what goes round the names above
    if event in ("open", "os.scandir", "os.listdir") and args and about(args[0]):
        seen.append([event, str(args[0])])
sys.addaudithook(hook)
if req.get("proof"):
    for call in (os.stat, os.path.realpath, open):
        try:
            call(req["proof"])
        except AssertionError:
            pass
out = {"answers": [ask(p) for p in req.get("paths", [])], "others": [ask(p, 1) for p in req.get("others", [])]}
def steps(path):
    """The functions of asked_link a request goes through, in their order."""
    went = []
    def on(frame, event, _arg):
        code = frame.f_code                     # a generator expression runs once a character of the path
        if event == "call" and code.co_filename.endswith("asked_link.py") and not code.co_name.startswith("<"):
            went.append(code.co_name)
    sys.setprofile(on)
    try:
        ask(path)
    finally:
        sys.setprofile(None)
    return went
out["steps"] = [steps(p) for p in req.get("times", [])]
times = [[] for _p in req.get("times", [])]
for _n in range(req.get("rounds", 0)):
    for i, p in enumerate(req["times"]):
        t = time.perf_counter()
        ask(p)
        times[i].append(time.perf_counter() - t)
out["times"], out["seen"], out["logged"] = [sorted(x)[len(x) // 2] for x in times], seen, srv.stop
print(json.dumps(out))
'''


class LinkBase(NamesBase):
    never = ("Docs", "Documents", "Work", "Elsewhere")

    def named(self, *paths):
        return [x is not None for x in self.told(*paths)]

    def look(self):
        """Has it looked where the profile's folders lead, as a whole run does, with nothing taken out."""
        self.python("""
from hayfind import common as C, syncs
db = C.open_index()
syncs.leads(db, C.rules())
db.commit()
print("0")
""")

    def setUp(self):
        NamesBase.setUp(self)
        self.asker = self.w.base / "ask.py"
        from _harness import SRC
        self.asker.write_text("import sys\nsys.path.insert(0, %r)\n" % str(SRC) + ASK, encoding="utf-8")
        self.cloud = self.home / FL.CLOUD
        self.cloud.mkdir(parents=True)

    def ask(self, **req):
        rc, out, err = self.w.run(str(self.asker), json.dumps(dict({"never": self.never}, **req)))
        self.assertEqual(rc, 0, err[-3000:])
        got = json.loads(out)
        self.assertEqual(got["seen"], [], "the disk was asked about a path")
        self.assertIsNone(got["logged"])
        return got

    def answers(self, *paths, **req):
        return self.ask(paths=[self.at(p) for p in paths], **req)["answers"]

    def at(self, p):
        return p if p.startswith(("/", "~")) else str(self.home / p)

    def told(self, *paths, **req):
        """(link, where, note) of each, or None for a refusal, which has to be the one refusal."""
        out = []
        for r in self.answers(*paths, **req):
            if not r["ok"]:
                self.assertEqual(r, REFUSED)
            out.append((r["link"], r["where"], r["note"]) if r["ok"] else None)
        return out


class Given(LinkBase):
    def setUp(self):
        LinkBase.setUp(self)
        os.symlink(str(self.home / "Documents"), str(self.cloud / "Documents"))      # the sign of iCloud Drive
        self.write("Documents/Taxes/Caf\u00e9 plan.md", "Work/deep/er/b.md")
        self.put("Documents/Pictures/one.jpg", "Work/tape.mov")
        self.settings(yes("~/Documents"), yes("~/Work"))
        self.collect(_HAYFIND_JOB_RUN=JOB)
        self.url = IOS + "/Documents/Taxes/Caf%C3%A9%20plan.md"

    def test_every_spelling_of_a_files_path(self):
        whole = str(self.home / "Documents/Taxes/Caf\u00e9 plan.md")
        nfd = unicodedata.normalize("NFD", whole)
        self.assertNotEqual(whole, nfd)
        want = (self.url, "iCloud Drive \u203a Documents \u203a Taxes", None)
        paths = [whole, nfd, whole.upper(), "~/Documents/Taxes/Caf\u00e9 plan.md",
                 "~/documents//taxes/./cafe\u0301 PLAN.md",
                 "//" + whole.replace("/", "//")[2:], "/System/Volumes/Data" + whole, "/system/volumes/data" + nfd]
        self.assertEqual(self.told(*paths), [want] * len(paths))

    def test_a_listed_name_and_a_file_on_this_mac_alone(self):
        self.assertEqual(self.told("Documents/Pictures/ONE.jpg", "Work/deep/er/b.md", "Work/tape.mov"), [
            (IOS + "/Documents/Pictures/one.jpg", "iCloud Drive \u203a Documents \u203a Pictures", None),
            (None, "Work \u203a deep \u203a er", A.MAC_ONLY), (None, "Work", A.MAC_ONLY)])

    def test_a_file_has_a_link_on_this_mac_and_a_folder_has_none(self):
        self.put("Work/run.command", "Work/Slides.key/one.jpg")
        self.collect(_HAYFIND_JOB_RUN=JOB)
        files = ("Documents/Pictures/one.jpg", "Work/deep/er/b.md", "Work/tape.mov")
        self.assertEqual([r["mac_link"] for r in self.answers(*files)], ["file://" + self.at(f) for f in files])
        none = self.answers("Work/run.command", "Documents/Taxes", "Work")
        self.assertEqual([(r["ok"], r["mac_link"]) for r in none], [(True, None)] * 3)

    def test_folders(self):
        got = self.told("Documents/Taxes", "~/documents/taxes/", "Documents/Pictures", "Documents",
                        "Work/deep", "Work/deep/er", "Work")
        docs = "iCloud Drive \u203a Documents"
        self.assertEqual(got, [(IOS + "/Documents/Taxes", docs, None)] * 2 + [
            (IOS + "/Documents/Pictures", docs, None), (IOS + "/Documents", "iCloud Drive", None),
            (None, "Work", A.MAC_ONLY), (None, "Work \u203a deep", A.MAC_ONLY), (None, "Home folder", A.MAC_ONLY)])

    def test_every_spelling_of_a_folders_path(self):
        self.write("Work/Caf\u00e9/c.md")
        self.collect(_HAYFIND_JOB_RUN=JOB)
        whole = str(self.home / "Work/Caf\u00e9")
        nfd = unicodedata.normalize("NFD", whole)
        paths = [whole, whole + "/", nfd, whole.upper(), "/System/Volumes/Data" + whole, "/system/volumes/data" + nfd,
                 "~//work/./cafe\u0301//"]
        self.assertEqual(self.told(*paths), [(None, "Work", A.MAC_ONLY)] * len(paths))

    def test_a_folder_above_and_an_empty_one(self):
        (self.home / "Documents/Empty").mkdir()
        up = str(self.home.parent)
        self.assertEqual(self.told("~", "~/", up, "/", "Documents/Empty", "/Users", "/System/Volumes/Data"), [None] * 7)

    def test_what_a_plug_in_is_asked_with(self):
        a, b, c = self.answers("Work/deep/er/b.md", "Work/tape.mov", "Work")
        self.assertEqual((a["file"]["source"], a["file"]["doc_id"], a["file"]["path"], a["file"]["full_path"]),
                         ("file", "file:Work/deep/er/b.md", "Work/deep/er/b.md", self.at("Work/deep/er/b.md")))
        self.assertEqual((b["file"]["doc_id"], b["file"]["path"]), ("file:Work/tape.mov", "Work/tape.mov"))
        self.assertIsNone(c["file"])

    def test_bad_requests_and_another_user(self):
        for p in ("", " ", "Documents/Taxes", "~someone/x", "~someone", "/x\ny", "x\ny", "x" * 5000, "/x\x00", "/x\x7f",
                  "/" + "x" * 5000, None, 7, ["/x"]):
            self.assertEqual(self.ask(paths=[p])["answers"], [A.BAD], p)
        good = self.at("Documents/Taxes/Caf\u00e9 plan.md")
        got = self.ask(paths=[good], others=[good, self.at("Documents"), self.at("Documents/none.md"), "b.md", "x/y"])
        self.assertTrue(got["answers"][0]["ok"])
        self.assertEqual(got["others"], [REFUSED] * 4 + [A.BAD])

    def test_a_files_name_alone(self):
        self.put("Work/Slides.key/one.jpg", "Documents/tape.mov")
        name = "Caf\u00e9 plan.md"
        same = [name, unicodedata.normalize("NFD", name), name.upper()]
        self.assertEqual(self.ask(paths=same + ["b.md", "TAPE.mov"])["answers"],
                         self.answers(*["Documents/Taxes/" + name] * 3 + ["Work/deep/er/b.md", "Work/tape.mov"]))
        self.assertTrue(self.ask(paths=["b.md"])["answers"][0]["ok"])
        # part of one, one no file has, a folder's, and what isn't a name
        no = ["plan.md", "Caf\u00e9 plan", "none.md", "Taxes", "deep", "..", ".", "*.md", "b.md "]
        self.assertEqual(self.ask(paths=no)["answers"], [REFUSED] * len(no))
        self.collect(_HAYFIND_JOB_RUN=JOB)                                       # now two files are called tape.mov
        self.assertEqual(self.ask(paths=["tape.mov"])["answers"], [REFUSED])

    def test_nothing_is_logged(self):
        """The real server over its socket, and an MCP process in front of it."""
        self.w.run(CLI, "search", "compost", "--exact")
        before = self.sql("SELECT COUNT(*) FROM documents")
        secret = str(self.home / "Documents/unheard-of-lantern.md")
        said = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-11-25"}}] + [
            {"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {"name": "link", "arguments": {"path": p, "links": "mac"}}}
            for i, p in ((2, secret), (3, "b.md"))]
        rows = self.log_rows()
        code = """
import json, sys
from hayfind import client, cmd_mcp
real = client.request
client.request = lambda op, spawn=False, **kw: real(op, spawn=True, **kw)      # no launchd job here
sys.exit(cmd_mcp.Server(asker="mcp").serve(sys.stdin.buffer, sys.stdout.buffer))
"""
        from _harness import SRC
        p = self.w.base / "mcp.py"
        p.write_text("import sys\nsys.path.insert(0, %r)\n%s" % (str(SRC), code), encoding="utf-8")
        import subprocess
        r = subprocess.run([sys.executable, "-B", str(p)], input="".join(json.dumps(x) + "\n" for x in said).encode(),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.w.env(), timeout=120)
        got = {x["id"]: x["result"] for x in map(json.loads, r.stdout.decode().splitlines())}
        self.assertEqual((got[2]["isError"], got[2]["content"][0]["text"]), (True, MCP.NO_LINK), r.stderr[-1500:])
        self.assertEqual(got[3]["content"][0]["text"],
                         "path: Work/deep/er/b.md\nwhere: Work \u203a deep \u203a er\n"
                         "link (opens on this Mac; pass it on exactly as it stands): [b.md](file://%s)\n\n%s"
                         % (self.at("Work/deep/er/b.md"), MCP.LINK_RULE))
        self.assertIn(b"tool=link mode=- ok=0 items=0", r.stderr)
        self.assertIn(b"why=refused", r.stderr)
        self.assertIn(b"tool=link mode=- ok=1 items=1", r.stderr)
        self.assertNotIn(b"lantern", r.stderr)
        self.assertNotIn(b"b.md", r.stderr)
        self.assertEqual(self.log_rows(), rows)
        self.assertEqual(self.sql("SELECT COUNT(*) FROM documents"), before)
        self.assertEqual(self.holding("unheard-of-lantern"), [])

    def log_rows(self):
        import sqlite3
        out = []
        for p in sorted(self.w.state.rglob("*.db")):
            if p.name == "index.db":
                continue
            db = sqlite3.connect(str(p))
            for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
                out.append((p.name, t, db.execute('SELECT COUNT(*) FROM "%s"' % t).fetchone()[0]))
            db.close()
        self.assertTrue([x for x in out if x[1] == "searches" and x[2]], out)
        return out


class Refused(LinkBase):
    def setUp(self):
        LinkBase.setUp(self)
        self.write("Docs/a.md", "Docs/Private/p.md", "Docs/gone.md", "Docs/forgot.md", "Elsewhere/e.md")
        self.put("Docs/Private/scan.jpg", "Docs/photo.jpg", "Docs/forgot.jpg", "Docs/cloud.jpg")
        self.settings(yes("~/Docs"))
        self.run_(cloud=["Docs/cloud.jpg"])
        self.good = ["Docs/a.md", "Docs/photo.jpg", "Docs/Private/p.md", "Docs/Private/scan.jpg", "Docs/Private"]

    def all_told(self, want=True):
        self.assertEqual([x is not None for x in self.told(*self.good)], [want] * len(self.good))

    def test_the_stand_in_sees_the_disk_asked(self):
        rc, out, _err = self.w.run(str(self.asker), json.dumps({"never": self.never, "proof": self.at("Docs/a.md")}))
        self.assertEqual(rc, 0)
        self.assertEqual([x[0] for x in json.loads(out)["seen"]], ["stat", "realpath", "open"])

    def test_one_refusal(self):
        for ref in ("file:Docs/forgot.md", "Docs/forgot.jpg", "Docs/cloud.jpg"):
            self.forget(ref)
        self.sql("UPDATE documents SET state='missing' WHERE doc_id='file:Docs/gone.md'")
        t = token()
        paths = ["Docs/none.md", "Elsewhere/e.md", "Elsewhere", "/etc/hosts", "~/.ssh/id_ed25519",
                 "Docs/.env", "Docs/forgot.md",
                 "Docs/forgot.jpg", "Docs/cloud.jpg", "Docs/gone.md", "Docs/../Docs/a.md", "Docs/Private/..",
                 "Docs/a.md/..",
                 "Docs/a.md/x", "Docs/" + t + ".md", "~/.hayfind", "/Volumes/None/x.md"]
        got = self.answers(*paths)
        self.assertEqual({json.dumps(x) for x in got}, {json.dumps(REFUSED)}, list(zip(paths, got)))
        self.assertEqual([x is not None for x in self.told("Docs/a.md", "Docs/photo.jpg")], [True, True])

    def test_a_folder_just_left_out(self):
        """The rows still stand: no clean-up has run yet."""
        self.all_told()
        self.settings(yes("~/Docs"), no("~/Docs/Private"))
        self.look()
        self.assertEqual(self.sql("SELECT COUNT(*) FROM documents WHERE doc_id='file:Docs/Private/p.md'"), [(1,)])
        self.assertEqual(self.sql("SELECT COUNT(*) FROM names WHERE name='scan.jpg'"), [(1,)])
        self.assertEqual([x is not None for x in self.told(*self.good)], [True, True, False, False, False])
        self.settings(no("~/Docs"), yes("~/Docs/Private"))
        self.assertEqual([x is not None for x in self.told(*self.good + ["Docs"])],
                         [False, False, True, True, True, False])

    def test_another_file_of_that_name_that_may_not_be_named(self):
        """It neither makes a name mean two files nor shows by the way through the code."""
        self.write("Docs/Private/a.md", "Docs/Private/x/a.md", "Docs/Private/y/a.md", "Docs/Private/two.md",
                   "Docs/Private/x/two.md")
        self.run_()
        self.assertEqual(self.ask(paths=["a.md", "two.md"])["answers"], [REFUSED] * 2)
        self.settings(yes("~/Docs"), no("~/Docs/Private"))
        self.look()
        self.assertEqual(self.sql("SELECT COUNT(*) FROM documents WHERE path LIKE '%/a.md'"), [(4,)])
        told, two, private = self.ask(paths=["a.md", "two.md", "p.md"])["answers"]
        self.assertEqual((told, two, private), (self.answers("Docs/a.md")[0], REFUSED, REFUSED))
        self.forget("file:Docs/a.md")
        names = ["none.md", "a.md", "two.md", "p.md", "scan.jpg", "e.md"]
        got = self.ask(paths=names, times=names, rounds=1)
        self.assertEqual(got["answers"], [REFUSED] * len(names))
        self.assertIn("file", got["steps"][0])
        for name, went in zip(names, got["steps"]):
            self.assertEqual(went, got["steps"][0], name)

    def test_a_folder_whose_files_may_not_be_named(self):
        self.all_told()
        self.sql("INSERT INTO forgotten(path, doc_id, at) VALUES ('Docs/Private/p.md', 'file:Docs/Private/p.md', 'now')")
        self.assertEqual([x is not None for x in self.told(*self.good)], [True, True, False, True, True])
        self.sql("INSERT INTO forgotten(path, doc_id, at) VALUES ('Docs/Private/scan.jpg', NULL, 'now')")
        self.assertEqual([x is not None for x in self.told(*self.good)], [True, True, False, False, False])

    def test_what_the_rules_cant_tell_is_a_no(self):
        """Whether they say so or fail over it, of a file, a listed name and a folder."""
        got = self.python("""
import json, os
from hayfind import asked_link as A, common as C, file_links as FL, locations as L
db = C.open_index(readonly=True)
asked = [os.path.expanduser("~/" + p) for p in %r]
rules = FL.rules(db)
said = [[A.look(db, p, ())["ok"] for p in asked]]
def unknown(p, is_dir=None):
    return L.Answer(None, L.CANT_TELL, reason="invented")
def fails(p, is_dir=None):
    raise L.CantTell("invented")
for rules.read in (unknown, fails):
    said.append([A.look(db, p, ())["ok"] for p in asked])
print(json.dumps(said))
""" % (["Docs/a.md", "Docs/photo.jpg", "Docs/Private"],))
        self.assertEqual(got, [[True] * 3, [False] * 3, [False] * 3])

    def test_a_package_is_asked_about_as_a_folder(self):
        """A skipped folder name counts for it at once; a file of such a name is no folder, and stays."""
        self.put("Docs/Plan.graffle/Index.zip", "Docs/Flat.graffle")
        self.run_()
        paths = ("Docs/Plan.graffle", "Docs/Flat.graffle")
        self.assertEqual(self.sql("SELECT name, kind FROM names WHERE name LIKE '%.graffle' ORDER BY name"),
                         [("Flat.graffle", "file"), ("Plan.graffle", "package")])
        self.assertEqual(self.named(*paths), [True, True])
        self.settings(yes("~/Docs"), exclude={"dir_names": ["Plan.graffle", "Flat.graffle"]})
        self.assertEqual(self.named(*paths), [False, True])

    def test_the_files_off(self):
        self.all_told()
        self.settings(yes("~/Docs"), sources={"files": False})
        self.all_told(False)

    def test_finding_by_name_off(self):
        """Only a file some document mentions stays in the list then."""
        self.all_told()
        (self.home / "Docs/a.md").write_text("The lantern is in photo.jpg today.\n", encoding="utf-8")
        self.run_()
        self.settings(yes("~/Docs"), names={"search": False})
        self.assertEqual([x is not None for x in self.told(*self.good)], [True, True, True, False, True])
        self.settings(yes("~/Docs"), names={"search": False}, sources={"files": False})
        self.all_told(False)

    def test_a_link_that_leads_out(self):
        """A document read through a link: the row the index job keeps of where the link leads."""
        self.sql("INSERT INTO link_targets VALUES ('file:Docs/a.md', ?)", self.at("Docs/Private/p.md"))
        self.assertIsNotNone(self.told("Docs/a.md")[0])
        self.settings(yes("~/Docs"), no("~/Docs/Private"))
        self.assertEqual(self.told("Docs/a.md"), [None])
        self.settings(yes("~/Docs"))
        self.sql("UPDATE link_targets SET target=?", self.at("Elsewhere/e.md"))
        self.assertEqual(self.told("Docs/a.md"), [None])

    def test_a_secret_in_a_name(self):
        t = token()
        self.put("Docs/%s.jpg" % t)
        self.run_()
        told = [f + "/" + n for f, n in self.sql("SELECT folder, name FROM names WHERE withheld != 0") if n]
        self.assertTrue(told)
        self.assertEqual(self.told("Docs/%s.jpg" % t, *told), [None] * (1 + len(told)))

    def test_no_index_and_no_list(self):
        self.sql("DROP TABLE names")
        self.assertEqual([x is not None for x in self.told(*self.good)], [True, False, True, False, True])
        os.unlink(str(self.w.state / "index.db"))
        self.all_told(False)

    def test_the_refusals_take_the_same_time(self):
        self.forget("file:Docs/forgot.md")
        self.settings(yes("~/Docs"), no("~/Docs/Private"))
        paths = ["Docs/none.md", "Docs/Private/p.md", "Docs/Private/scan.jpg", "Docs/Private/none.md", "Docs/forgot.md",
                 "Elsewhere/e.md", "Docs/../Docs/a.md", "Docs/Private"]
        got = self.ask(times=[self.at(p) for p in paths], rounds=150)
        self.assertIn("file", got["steps"][0])
        for p, went in zip(paths, got["steps"]):
            self.assertEqual(went, got["steps"][0], p)                           # the same way through the code
        ms = [x * 1000 for x in got["times"]]
        self.assertLess(max(ms) - min(ms), 1.0 + min(ms) * 0.5, list(zip(paths, ms)))


REAL = "Library/CloudStorage/Dropbox/"


class DropboxBase(LinkBase):
    """A folder of the profile that is a link, as Dropbox makes one in the home folder."""
    never = LinkBase.never + ("Dropbox",)
    namings = (["~/Docs"], ["~/Dropbox"], ["~/Docs", "~/Dropbox"])

    def setUp(self):
        LinkBase.setUp(self)
        self.write("Docs/d.md", REAL + "a.md", REAL + "Private/p.md")
        self.put(REAL + "Private/s.jpg")
        self.link("Dropbox", REAL)

    def link(self, at, to):
        os.symlink(str(self.home / to.rstrip("/")), str(self.home / at))

    def profile(self, ids, *rows):
        self.settings(yes("~/Docs"), yes("~/Dropbox"), *rows, id_roots=ids)

    def leads(self):
        rows = self.sql("SELECT value FROM meta WHERE key='leads'")
        return {p.replace(str(self.home), "~"): to.replace(str(self.home), "~")
                for p, to in json.loads(rows[0][0]).items() if to} if rows else None

    def looked(self, *paths):
        """Whether each is stored as one that leads nowhere."""
        kept = json.loads(self.sql("SELECT value FROM meta WHERE key='leads'")[0][0])
        return [kept.get(hashlib.sha256(folded(self.at(p)).encode("utf-8")).hexdigest()[:16]) == "" for p in paths]


class ThroughALink(DropboxBase):
    def test_both_paths_of_a_file_are_answered(self):
        for ids in self.namings:
            with self.subTest(ids):
                self.profile(ids)
                self.run_()
                self.assertEqual(self.named(REAL + "a.md", "Dropbox/a.md", REAL[:-1], "Dropbox", REAL + "Private/s.jpg",
                                            "dropbox/PRIVATE/S.jpg"), [True] * 6)
                self.assertEqual(self.named(REAL + "none.md", "Dropbox/none.md", "Library", REAL + "../x"), [False] * 4)

    def test_left_out_by_either_path_counts_at_once(self):
        for ids in self.namings:
            for out in ("~/Dropbox/Private", "~/" + REAL + "Private"):
                with self.subTest((ids, out)):
                    self.profile(ids)
                    self.run_()
                    self.profile(ids, no(out))
                    self.look()
                    self.assertEqual(self.named("Dropbox/Private/p.md", REAL + "Private/p.md", "Dropbox/Private",
                                                REAL + "Private/s.jpg", REAL + "a.md"), [False] * 4 + [True])

    def test_the_older_form_of_the_profile(self):
        """`roots` and `exclude.paths`."""
        for roots in (["~/Docs", "~/Dropbox"], ["~/Dropbox"]):
            for out in ("~/Dropbox/Private", "~/" + REAL + "Private"):
                with self.subTest((roots, out)):
                    self.w.profile(dict(self.on, roots=[self.at(r) for r in roots]))
                    self.run_()
                    both = "Dropbox/Private/p.md", REAL + "Private/p.md", REAL + "a.md", "Dropbox/a.md"
                    self.assertEqual(self.named(*both), [True] * 4)
                    self.w.profile(dict(self.on, roots=[self.at(r) for r in roots], exclude={"paths": [out]}))
                    self.look()
                    self.assertEqual(self.named(*both), [False, False, True, True])

    def test_two_links_to_one_place_and_a_link_in_a_link(self):
        self.write("Vault/deep/v.md", "Vault/w.md")
        self.link("One", "Vault")
        self.link("Two", "Vault")
        self.link(REAL + "Inner", "Vault/deep")
        rows = [yes("~/Docs"), yes("~/One"), yes("~/Two"), yes("~/Dropbox"), yes("~/Dropbox/Inner")]
        self.settings(*rows, id_roots=["~/Docs"])
        self.run_()
        paths = ["One/deep/v.md", "Two/deep/v.md", "Vault/deep/v.md", "Dropbox/Inner/v.md", REAL + "Inner/v.md"]
        self.assertEqual(self.named(*paths), [True] * 5)
        for out in ("~/One/deep", "~/Two/deep", "~/Vault/deep"):
            self.settings(*rows[:4] + [no(out)], id_roots=["~/Docs"])
            self.look()
            self.assertEqual(self.named(*paths + ["One/w.md", "Two/w.md"]), [False] * 5 + [True] * 2, out)

    def test_two_links_one_after_the_other(self):
        """~/One leads to ~/Vault, and in there ~/Vault/In to ~/Work: each has a row by its own path alone."""
        self.write("Vault/w.md", "Work/deep/v.md")
        self.link("One", "Vault")
        self.link("Vault/In", "Work")
        rows = [yes("~/Docs"), yes("~/One"), yes("~/Vault"), yes("~/Vault/In")]
        self.settings(*rows, id_roots=["~/Docs"])
        self.run_()
        paths = ["One/In/deep/v.md", "Vault/In/deep/v.md", "Work/deep/v.md"]
        self.assertEqual(self.named(*paths), [True] * 3)
        self.settings(*rows + [no("~/Work/deep")], id_roots=["~/Docs"])
        self.look()
        self.assertEqual(self.named(*paths), [False] * 3)

    def test_a_folder_in_a_link_is_no_link(self):
        """~/Dropbox/Sub is written through a link and is a folder in one that's left out: that says no to nothing in
        ~/Dropbox/Sub/Deep, which the profile takes in by a link of its own."""
        self.write(REAL + "Sub/Deep/v.md")
        self.link("Other", REAL + "Sub/Deep")
        self.settings(yes("~/Docs"), no("~/Dropbox"), no("~/Dropbox/Sub"), yes("~/Other"), id_roots=["~/Docs"])
        self.run_()
        self.assertEqual(self.named(REAL + "Sub/Deep/v.md", "Dropbox/Sub/Deep/v.md", REAL + "a.md"), [True, True, False])

    def test_a_path_hayfind_never_reads_stays_one(self):
        """Whatever it leads to."""
        got = self.python("""
import json, os
from hayfind import common as C, locations as L
d = {"contract_version": 2, "locations": [{"path": "/x/There", "index": True}], L.NAMING_KEY: ["/x/There"]}
r = L.Rules(L.settings(d.get), disk=False, leads={os.path.expanduser(p): "/x/There" for p in ("~/.ssh", "~/Else")})
print(json.dumps([r.read(os.path.expanduser(p) + "/a.md").rule for p in ("~/.ssh", "~/Else")]))
""")
        self.assertEqual(got, ["denied", "indexed"])

    def test_a_link_into_another_location(self):
        self.write("Work/deep/w.md")
        self.link("Docs/Short", "Work/deep")
        rows = [yes("~/Docs"), yes("~/Work"), yes("~/Docs/Short")]
        self.settings(*rows, id_roots=["~/Docs"])
        self.run_()
        self.assertEqual(self.named("Work/deep/w.md", "Docs/Short/w.md"), [True] * 2)
        self.settings(*rows[:2] + [no("~/Docs/Short")], id_roots=["~/Docs"])
        self.look()
        self.assertEqual(self.named("Work/deep/w.md", "Docs/Short/w.md", "Docs/d.md"), [False, False, True])

    def test_a_link_in_a_left_out_folder(self):
        """It counts on the way through it, and not when a row written through it brings back what it leads to; a closer
        row by the other path counts first."""
        self.write("Vault/deep/v.md", "Vault/w.md", "Box/x.md")
        self.link("Box/Short", "Vault")
        both = ["Vault/deep/v.md", "Box/Short/deep/v.md", "Vault/w.md"]
        old = [yes("~/Docs"), yes("~/Vault"), yes("~/Box/Short")]
        self.settings(*old, id_roots=["~/Docs"])
        self.run_()
        for rows, want in (([no("~/Box")], [True] * 3), ([], [True] * 3)):
            self.settings(*old + rows, id_roots=["~/Docs"])
            self.look()
            self.assertEqual(self.named(*both), want)
        for ids, want in ((["~/Docs"], [True, False, True]), (["~/Docs", "~/Box/Short"], [False] * 3)):
            self.settings(*old[:2] + [no("~/Box")], id_roots=ids)
            self.look()
            self.assertEqual(self.named(*both), want, ids)
        self.settings(yes("~/Docs"), no("~/Box/Short"), yes("~/Vault/deep"), id_roots=["~/Docs"])
        self.look()
        self.assertEqual(self.named(*both), [True, True, False])

    def test_nfc_and_nfd(self):
        nfc = "Caf\u00e9 box"
        self.write("Vault/v.md")
        self.link(unicodedata.normalize("NFD", nfc), "Vault")
        self.settings(yes("~/Docs"), yes("~/" + nfc), id_roots=["~/Docs"])
        self.run_()
        both = [nfc + "/v.md", unicodedata.normalize("NFD", nfc) + "/v.md", "Vault/v.md"]
        self.assertEqual(self.named(*both), [True] * 3)
        self.settings(yes("~/Docs"), no("~/" + unicodedata.normalize("NFD", nfc)), id_roots=["~/Docs"])
        self.look()
        self.assertEqual(self.named(*both), [False] * 3)

    def test_forgotten_by_the_other_path(self):
        for ids, other in ((["~/Docs"], "Dropbox/a.md"), (["~/Docs", "~/Dropbox"], REAL + "a.md")):
            with self.subTest(ids):
                self.profile(ids)
                self.run_()
                self.assertEqual(self.named("Dropbox/a.md", REAL + "a.md"), [True] * 2)
                self.sql("INSERT INTO forgotten(path, doc_id, at) VALUES (?, 'file:x', 'now')", self.at(other))
                self.assertEqual(self.named("Dropbox/a.md", REAL + "a.md"), [False] * 2)
                self.sql("DELETE FROM forgotten")

    def test_a_folder_whose_files_stand_under_two_paths(self):
        self.write("Vault/deep/v.md", "Vault/w.md")
        self.link("One", "Vault")
        self.settings(yes("~/Docs"), yes("~/One"), id_roots=["~/Docs", "~/One/deep"])
        self.run_()
        self.assertEqual(self.sql("SELECT path FROM documents WHERE path LIKE '%Vault/%' OR path LIKE '%One/%' "
                                  "ORDER BY path"), [(self.at("One/deep/v.md"),), (self.at("Vault/w.md"),)])
        self.assertEqual(self.named("One", "Vault"), [True] * 2)
        for gone in ("One/deep/v.md", "Vault/w.md"):
            self.sql("INSERT INTO forgotten(path, doc_id, at) VALUES (?, 'file:x', 'now')", self.at(gone))
            self.assertEqual(self.named("One", "Vault"), [gone[0] == "O"] * 2, gone)

    def test_the_other_ways_to_a_file_by_its_path(self):
        """`show`, a name in a document's text, and the list of names, in both forms of the profile."""
        def rows(ids):
            self.profile(ids)

        def roots(at):
            self.w.profile(dict(self.on, roots=[self.at(r) for r in at]))
        for form, ids in [(rows, x) for x in self.namings] + [(roots, ["Docs", "Dropbox"]), (roots, ["Dropbox"])]:
            with self.subTest((form.__name__, ids)):
                form(ids)
                self.run_()
                got = self.python("""
import json, os
from hayfind import common as C, mentions
from hayfind.readers import names
db = C.open_index(readonly=True)
look, h = mentions.Lookup(db), os.path.expanduser('~/')
print(json.dumps([[bool(C.has_rows() and C.resolve_doc(db, h + f + 'a.md')), look.one(h + f + 'a.md') is not None,
                   look.one(h + f + 'Private/s.jpg') is not None,
                   names.by_path(db, h + f + 'Private/s.jpg') is not None]
                  for f in ('Dropbox/', %r)]))
""" % REAL)
                self.assertEqual(got, [[form is rows, True, True, True]] * 2)

    def test_what_is_kept_of_the_folders(self):
        """Each whole run writes it anew, one of another source leaves it, and a folder goes with its row."""
        self.profile(["~/Docs"], no("~/Dropbox/Private"))
        self.run_()
        real = "~/" + REAL
        all_of_it = {"~/Dropbox": real[:-1], "~/Dropbox/Private": real + "Private"}
        self.assertEqual(self.leads(), all_of_it)
        self.settings(yes("~/Docs"))
        self.collect("--source", "note", _HAYFIND_JOB_RUN=JOB)
        self.assertEqual(self.leads(), all_of_it)
        self.assertEqual(self.named("Dropbox/a.md", REAL + "a.md"), [False] * 2)
        self.run_()
        self.assertEqual(self.leads(), {})

    def test_a_folder_that_isnt_there_now_keeps_what_was_known(self):
        self.profile(["~/Docs"])
        self.run_()
        os.rename(str(self.home / "Dropbox"), str(self.home / "Aside"))
        self.run_()
        self.assertEqual(self.leads(), {"~/Dropbox": "~/" + REAL[:-1]})

    def test_a_left_out_link_that_now_leads_where_hayfind_never_reads(self):
        self.link("Side", REAL + "Private")
        self.profile(["~/Docs"], no("~/Side"))
        self.run_()
        self.assertEqual(self.leads()["~/Side"], "~/%sPrivate" % REAL)
        os.remove(str(self.home / "Side"))
        self.link("Side", ".ssh")
        self.run_()
        self.assertEqual((self.leads(), self.looked("Side")), ({"~/Dropbox": "~/" + REAL[:-1]}, [True]))

    def test_an_odd_value(self):
        self.profile(["~/Docs"])
        self.run_()
        for odd in ("", "{", "[1]", "null", '{"/x": 7, "y": "/z", "/w": "z"}'):
            self.sql("UPDATE meta SET value=? WHERE key='leads'", odd)
            self.assertEqual(self.named("Docs/d.md", "Dropbox/a.md"), [True, False], odd)

    def test_the_refusals_go_the_same_way(self):
        self.profile(["~/Docs"])
        self.run_()
        self.profile(["~/Docs"], no("~/Dropbox/Private"))
        paths = ["Docs/none.md", "Docs/none/at/all"]
        there = ["Dropbox/none.md", REAL + "none.md", "Dropbox/Private/p.md", REAL + "Private/p.md", REAL + "Private/s.jpg",
                 "Dropbox/Private/none.md", REAL + "Private"]
        for some in (paths, there):
            steps = self.ask(times=[self.at(p) for p in some], rounds=1)["steps"]
            for p, went in zip(some, steps):
                self.assertEqual(went, steps[0], p)


class ALeftOutFolderNoRunHasSeen(DropboxBase):
    """A row written by hand that leaves a folder out: until the next run nobody knows whether it's a link's, so no file
    is named beside the results."""
    all_of = ("Docs/d.md", REAL + "a.md", REAL + "Private/p.md", REAL + "Private/s.jpg")

    def setUp(self):
        DropboxBase.setUp(self)
        self.write("Docs/tells.md", words=" [a](~/%sa.md) and [p](~/%sPrivate/p.md)" % (REAL, REAL))

    def real(self, *rows):
        self.settings(yes("~/Docs"), yes("~/" + REAL[:-1]), *rows, id_roots=["~/Docs"])

    def mentioned(self):
        got = self.python("""
import json, os
from hayfind import common as C, mentions
db = C.open_index(readonly=True)
doc, path = db.execute("SELECT doc_id, path FROM documents WHERE path LIKE '%tells.md'").fetchone()
print(json.dumps([os.path.basename(x["path"]) for x in mentions.of(db, doc, "file", path)]))
""")
        return sorted(got)

    def test_written_by_hand(self):
        self.real()
        self.run_()
        self.assertEqual((self.named(*self.all_of), self.mentioned()), ([True] * 4, ["a.md", "p.md"]))
        for row, there in ((no("~/Dropbox/Private"), 2), (no("~/%sPrivate" % REAL), 2), (no("~/Docs/None"), 4)):
            with self.subTest(row):
                self.real(row)
                self.assertEqual((self.named(*self.all_of), self.mentioned()), ([False] * 4, []))
                self.collect("--source", "note", _HAYFIND_JOB_RUN=JOB)
                self.assertEqual(self.named(*self.all_of), [False] * 4)
                self.collect(_HAYFIND_JOB_RUN=JOB)
                self.assertEqual(self.named(*self.all_of), [True] * there + [False] * (4 - there))
                self.assertEqual(self.mentioned(), ["a.md", "p.md"][:there // 2])

    def test_a_server_whose_guard_doesnt_load_names_none(self):
        """And a search doesn't fail over it."""
        self.w.profile(dict(self.on, roots=[self.at("Docs"), self.at(REAL[:-1])]))
        self.run_()
        code = """
import importlib.abc, json, os, sys
class NoGuard(importlib.abc.MetaPathFinder):
    def find_spec(self, name, path=None, target=None):
        if name == "hayfind.guard":
            raise ImportError("no guard here")
if %r:
    sys.meta_path.insert(0, NoGuard())
from hayfind import server
s = server.Server("bind", None, None, 600, 5, 0, 0)
got = s.dispatch({"v": 1, "op": "search", "query": "tells", "mode": "exact", "log": False}, os.geteuid())
print(json.dumps([len(r["mentions"]) for r in got["results"] if r["path"].endswith("tells.md")] if got["ok"] else got))
"""
        self.assertEqual([self.python(code % less) for less in (False, True)], [[2], [0]])

    def test_in_the_older_form_of_the_profile(self):
        say = lambda out: self.w.profile(dict(self.on, roots=[self.at("Docs"), self.at(REAL[:-1])],
                                              exclude={"paths": [self.at(x) for x in out]}))
        say([])
        self.run_()
        self.assertEqual(self.named(*self.all_of), [True] * 4)
        say(["Dropbox/Private"])
        self.assertEqual(self.named(*self.all_of), [False] * 4)
        self.run_()
        self.assertEqual(self.named(*self.all_of), [True] * 2 + [False] * 2)

    def test_a_folder_taken_in_needs_no_run(self):
        self.real()
        self.run_()
        self.write("New/n.md")
        self.real(yes("~/New"))
        self.assertEqual(self.named(*self.all_of), [True] * 4)

    def test_a_folder_that_isnt_there_or_cant_be_looked_at(self):
        """One that's gone or that hayfind never reads was looked at. Of one the disk doesn't tell what was known stays;
        if nothing was, it's as if nobody had looked."""
        self.real(no("~/Gone/Away"), no("~/.ssh"))
        self.run_()
        self.assertEqual(self.named(*self.all_of), [True] * 4)
        self.assertEqual((self.looked("Gone/Away", ".ssh", "Gone"), self.leads()), ([True, True, False], {}))
        self.assertNotIn("Gone", self.sql("SELECT value FROM meta WHERE key='leads'")[0][0])
        shut = self.home / "Shut"
        (shut / "In").mkdir(parents=True)
        self.addCleanup(os.chmod, str(shut), 0o700)
        os.chmod(str(shut), 0)
        self.real(no("~/Shut/In"))
        self.run_()
        self.assertEqual(self.looked("Shut/In"), [False])
        self.assertEqual(self.named(*self.all_of), [False] * 4)
        self.link("Short", "Shut/In")
        self.real(no("~/Short"))
        self.run_()
        self.assertEqual((self.looked("Short"), self.leads()), ([False], {}))
        self.real(no("~/Shut/In"))
        os.chmod(str(shut), 0o700)
        self.run_()
        self.assertEqual(self.named(*self.all_of), [True] * 4)
        os.chmod(str(shut), 0)
        self.run_()
        self.assertEqual(self.looked("Shut/In"), [True])
        self.assertEqual(self.named(*self.all_of), [True] * 4)

    def test_the_command_looks_itself(self):
        self.real()
        self.run_()
        rc, out, err = self.w.run(CLI, "exclude", self.at("Dropbox/Private"), "--apply")
        self.assertEqual(rc, 0, (out, err))
        self.assertEqual(self.leads(), {"~/Dropbox/Private": "~/%sPrivate" % REAL})
        self.assertEqual((self.named(*self.all_of), self.mentioned()), ([True] * 2 + [False] * 2, ["a.md"]))

    def test_a_place_in_no_folder_stays_a_no(self):
        """So that whoever asks the disk where this can't tell (`show`) doesn't look outside the folders."""
        self.real()
        self.run_()
        self.real(no("~/Dropbox/Private"))
        got = self.python("""
import json, os
from hayfind import common as C, file_links as FL
r = C.rules(disk=False, leads=FL.leads(C.open_index(readonly=True)))
asked = [r.read(os.path.expanduser("~/" + p)) for p in ("Elsewhere/e.md", "Dropbox/Private/p.md", %r)]
print(json.dumps([[a.known, a.rule] for a in asked]))
""" % (REAL + "a.md"))
        self.assertEqual(got, [[True, "no_row"], [True, "left_out"], [False, "cant_tell"]])


class OneServerGoesOn(LinkBase):
    """What happens while one server runs."""
    HEAD = """
import json, os, sqlite3
from hayfind import asked_link as A, common as C, server, sources as S
s = server.Server('bind', None, None, 600, 5, 0, 0)
def ask(p):
    return s.dispatch({'v': 1, 'op': 'link', 'path': os.path.expanduser(p), 'asker': 'mcp'}, os.geteuid())
db = sqlite3.connect(str(C.P.index_db))
def add(*paths):
    cols = [r[1] for r in db.execute('PRAGMA table_info(documents)')]
    row = dict(zip(cols, db.execute("SELECT * FROM documents WHERE doc_id='file:Docs/a.md'").fetchone()))
    for p in paths:
        row.update(path=p, doc_id='file:' + p)
        db.execute('INSERT INTO documents(%s) VALUES (%s)' % (','.join(row), ','.join('?' * len(row))), list(row.values()))
    db.commit()
"""

    def setUp(self):
        LinkBase.setUp(self)
        self.write("Docs/a.md")
        self.settings(yes("~/Docs"))
        self.run_()

    def go(self, code):
        return self.python(self.HEAD + code)

    def test_a_folder_that_comes_and_goes(self):
        """The folders are kept from one request to the next, and made again once the index moved on."""
        self.assertEqual(self.go("""
out = [ask('~/Docs/New')['ok']]
add('Docs/New/b.md')
out.append(ask('~/Docs/New')['ok'])
db.execute("DELETE FROM documents WHERE doc_id='file:Docs/New/b.md'")
db.commit()
print(json.dumps(out + [ask('~/Docs/New')['ok']]))
"""), [False, True, False])

    def test_a_run_looks_while_it_goes_on(self):
        """The rules are kept from one request to the next, and made again once a run stored where the folders lead."""
        self.settings(yes("~/Docs"), no("~/Docs/Private"))
        self.assertEqual(self.go("""
from hayfind import file_links as FL, syncs
out = [ask('~/Docs/a.md')['ok'], FL.rules(db) is FL.rules(db)]
syncs.leads(db, C.rules())
db.commit()
print(json.dumps(out + [ask('~/Docs/a.md')['ok']]))
"""), [False, True, True])

    def test_of_two_that_differ_in_case_the_one_asked_for(self):
        """As a volume that tells letter case apart can hold them."""
        self.assertEqual(self.go("""
add('Docs/Up/One/b.md', 'Docs/Up/ONE/c.md')
paths = ['~/Docs/Up/One', '~/Docs/Up/ONE', '~/Docs/Up/one', '~/Docs/Up/One/b.md']
print(json.dumps([(ask(p).get('where'), ask(p)['ok']) for p in paths]))
"""), [["Docs \u203a Up", True]] * 2 + [[None, False]] + [["Docs \u203a Up \u203a One", True]])
        self.assertEqual(self.go("""
add('Docs/Up/Two/b.md', 'Docs/Up/TWO/c.md')
from hayfind import file_links as FL, mentions
files = mentions.Lookup(db)
held = A._folders(db, files)
h = os.path.expanduser('~/Docs/Up/')
print(json.dumps([(A._spelled(db, C.nfc(h + n), held, files.paths.whole) or '')[-3:] for n in ('Two', 'TWO', 'two')]))
"""), ["Two", "TWO", ""])

    def test_an_app_switched_off_during_the_request(self):
        r = self.go("""
real, asked = S.off_sources, []
def off(*a, **kw):
    asked.append(1)
    return real(*a, **kw) if looking else real(*a, **kw) | {'file'}
looking, look = True, A.look
def slow(*a):
    global looking
    r = look(*a)
    looking = False
    return r
S.off_sources, A.look = off, slow
r = ask('~/Docs/a.md')
print(json.dumps([r, s.stop]))
""")
        self.assertFalse(r[0]["ok"])
        self.assertNotIn("Docs", json.dumps(r[0]))
        self.assertNotIn("link", r[0])
        self.assertIsNotNone(r[1])

    def test_how_many_files_of_a_folder_are_asked_about(self):
        """The folder holds more that may not be named than that, and after them one that may."""
        self.assertEqual(A.MOST_ASKED, 100)
        self.assertEqual(self.go("""
n = A.MOST_ASKED
add(*['Docs/Many/%04d.md' % i for i in range(n + 1)] + ['Docs/Few/%04d.md' % i for i in range(n)])
db.executemany("INSERT INTO forgotten(path, doc_id, at) VALUES (?, ?, 'now')", [
    ('Docs/%s/%04d.md' % (d, i), 'file:Docs/%s/%04d.md' % (d, i)) for d, m in (('Many', n), ('Few', n - 1))
    for i in range(m)])
db.commit()
print(json.dumps([ask(p)['ok'] for p in ('~/Docs/Many/%04d.md' % n, '~/Docs/Many', '~/Docs/Few')]))
"""), [True, False, True])


class ASecondServer(unittest.TestCase):
    """The attributes of cmd_mcp.Server: one with its own tools offers and answers those and no other."""

    def server(self, offered=("plan",), answered=("plan",)):
        class Plan(MCP.Server):
            name, title, instructions, unknown_tool, modules = "plan-server", "plans", "Plans.", "Only plan", ()
            handlers = {n: lambda srv, args, deadline, call: ("planned", 1, "-") for n in answered}
            working = {"plan": "planning"}

            def tools(self, names=None):
                return [{"name": n} for n in offered]
        return Plan(log=False, err=io.StringIO())

    def test_its_own_tools_and_no_other(self):
        srv, n = self.server(), iter(range(1, 99))

        def ask(method, **params):
            return srv.handle({"jsonrpc": "2.0", "id": next(n), "method": method, "params": params})
        got = ask("initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={"name": "x", "version": "1"})
        self.assertEqual((got["result"]["serverInfo"]["name"], got["result"]["instructions"]), ("plan-server", "Plans."))
        self.assertEqual(ask("tools/list")["result"]["tools"], [{"name": "plan"}])
        self.assertEqual(ask("tools/call", name="plan", arguments={})["result"]["content"][0]["text"], "planned")
        for tool in MCP.TOOL_NAMES:
            self.assertEqual(ask("tools/call", name=tool, arguments={})["error"]["message"], "Only plan")

    def test_one_that_offers_what_it_doesnt_answer(self):
        for offered, answered in ((("plan", "more"), ("plan",)), (("plan",), ("plan", "more")), ((), ("plan",)),
                                  (("plan", "plan"), ("plan",))):
            with self.assertRaises(ValueError):
                self.server(offered, answered)

    def test_the_search_servers_handlers_cant_be_changed(self):
        with self.assertRaises(TypeError):
            MCP.Server.handlers["plan"] = None
        with self.assertRaises(TypeError):
            MCP.HANDLERS["plan"] = None

    def test_at_a_switch_the_hash_is_its_own(self):
        """A new version tells the app of changed tools only when this server's changed."""
        self.assertNotEqual(MCP.tools_hash(self.server()), MCP.tools_hash())
        for srv in (self.server(), M.new_server()):
            for tools, changed in ((MCP.tools_hash(srv), False), ("0" * 16, True)):
                state = {"protocol": "2025-06-18", "from": "9.4.1", "tools": tools, "at": time.time(), "pid": os.getpid()}
                out = io.BytesIO()
                with mock.patch.dict(os.environ, {MCP.SWITCH_STATE: json.dumps(state)}), \
                        mock.patch.object(sys, "stderr", io.StringIO()):
                    MCP.take_over(srv, out, 60)
                self.assertEqual(bool(out.getvalue()), changed, srv.name)
        srv, given = self.server(), []
        srv.protocol, srv.out = "2025-06-18", io.BytesIO()
        sw = MCP._Switch(srv, None, times=(1, 1, 1, 1))
        with mock.patch.dict(os.environ), mock.patch.object(MCP.L, "unmark"), mock.patch.object(
                MCP.C, "exec_in_place", side_effect=lambda argv: given.append(os.environ[MCP.SWITCH_STATE])):
            sw.become(["/nonexistent/hayfind"], MCP._identity(sw.path))
        self.assertEqual([json.loads(x)["tools"] for x in given], [MCP.tools_hash(srv)])


FILES_APP = "link (opens in the Files app on an iPhone or iPad; pass it on exactly as it stands): [a.md](%s)"


class Tool(unittest.TestCase):
    """The texts `hayfind mcp` hands a model."""

    def call(self, answer, path="~/Docs/a.md", hook=None, links="iphone"):
        given = ({0: hook}, 1, None) if hook is not None else ({}, None, None)
        with M.fake_server(answer) as srv, mock.patch.object(L, "for_answer", return_value=given) as asked:
            r = M.call(M.new_server(), "link", {"path": path, "links": links})["result"]
        self.asked = asked
        self.sent = srv
        return r.get("isError", False), r["content"][0]["text"]

    def ok(self, **kw):
        return dict({"ok": True, "link": None, "where": "Docs", "note": None,
                     "file": {"source": "file", "doc_id": "file:a.md", "path": "a.md", "full_path": "/x/a.md"}}, **kw)

    def laid_out(self, *lines):
        return False, "\n".join(("path: a.md",) + lines + ("", MCP.LINK_RULE))

    def test_the_three_answers(self):
        url = IOS + "/Docs/a.md"
        self.assertEqual(self.call(self.ok(link=url, where="iCloud Drive \u203a Docs")),
                         self.laid_out("where: iCloud Drive \u203a Docs", FILES_APP % url))
        self.assertEqual(self.call(self.ok(note="[Mac only]")),
                         self.laid_out("where: Docs", "[Mac only] No link opens this file."))
        self.assertEqual(self.call(REFUSED), (True, (
            "hayfind can't give a link for this. It knows only files it has seen, by their full path, or by a name that "
            "only one file has. Search for the file by name instead.")))
        self.assertEqual(self.call(self.ok(note="[Mac only]", file=None)),
                         (False, "where: Docs\n[Mac only] No link opens this folder.\n\n" + MCP.LINK_RULE))
        self.assertEqual(self.call(self.ok(where="iCloud Drive")),
                         self.laid_out("where: iCloud Drive", "No link opens this file."))

    def test_the_link_on_the_mac(self):
        url = "file:///Users/example/Docs/a.md"
        self.assertNotIn(url, self.call(self.ok(link=url))[1])                   # in the field for an iPhone's link
        line = "link (opens on this Mac; pass it on exactly as it stands): [a.md](%s)" % url
        here = self.ok(mac_link=url, note="[Mac only]")
        self.assertEqual(self.call(here, links="mac"), self.laid_out("where: Docs", line))
        none = "link: none for iPhone or iPad, because this file isn't in iCloud Drive"
        self.assertEqual(self.call(here, links="iphone"), self.laid_out("where: Docs", none))
        self.assertEqual(self.call(here, links="both"), self.laid_out("where: Docs", none, line))
        two = self.laid_out("where: Docs", line, FILES_APP % (IOS + "/Docs/a.md"))[1]
        self.assertEqual(self.call(self.ok(mac_link=url, link=IOS + "/Docs/a.md"), links="both"),
                         (False, two + "\n" + MCP.BOTH_LINKS))

    def test_a_plug_ins_link_counts_first(self):
        url = IOS + "/Docs/a.md"
        t = self.call(self.ok(link=url), hook=OpenLink("example-open://x/a", "Shelf"))[1]
        self.assertEqual(t, self.laid_out("where: Shelf", (FILES_APP % "example-open://x/a").replace(
            "Files app on an iPhone or iPad", "app for example-open: links"))[1])
        t = self.call(self.ok(link=url), hook=OpenLink("https://example.com/a", None))[1]
        self.assertEqual(t, self.laid_out("where: Docs", (FILES_APP % "https://example.com/a").replace(
            "the Files app on an iPhone or iPad", "a browser"))[1])
        self.assertEqual(self.asked.call_args[0][0][0]["doc_id"], "file:a.md")
        t = self.call(self.ok(link=url), hook=OpenLink("", "Shelf"))[1]          # a place alone leaves hayfind's link
        self.assertEqual(t, self.laid_out("where: Shelf", FILES_APP % url)[1])
        self.call(self.ok(file=None))
        self.assertEqual(self.asked.call_args[0][0], [])

    def test_an_older_server(self):
        err, t = self.call({"ok": False, "error": "unknown-op", "op": "link"})
        self.assertTrue(err)
        self.assertEqual(t, "hayfind's search server runs other code than this command: run `hayfind deploy` in "
                            "Terminal, then ask again.")

    def test_a_name_and_what_a_model_makes_of_one(self):
        for given, asked in (("a b.md", ["a b.md"]), ("a%20b.md", ["a%20b.md", "a b.md"]),
                             ("~/Docs/a%20b.md", ["~/Docs/a%20b.md", "~/Docs/a b.md"]),
                             ("a%0Ab.md", ["a%0Ab.md"]), ("50% off.md", ["50% off.md"])):
            for answers, tries in ((lambda op, *a, **k: REFUSED, asked), (lambda op, *a, **k: self.ok(), asked[:1])):
                with mock.patch.object(MCP, "ask", side_effect=answers) as ask:
                    try:
                        MCP.tool_link(M.new_server(), {"path": given, "links": "mac"}, 1e12)
                    except MCP.ToolError as e:
                        self.assertEqual(e.text, MCP.NO_LINK)
                self.assertEqual([c[1]["path"] for c in ask.call_args_list], tries, given)

    def test_what_is_no_path_and_no_name_never_reaches_the_server(self):
        for p in ("", "Docs/a.md", "~someone/a", "~someone", "/" + "x" * 5000, "x" * 5000, 7, None):
            err, t = self.call(self.ok(), p)
            self.assertEqual((err, t), (True, MCP.NO_FULL_PATH), p)
        self.assertEqual(self.call({"ok": False, "error": "bad-request", "detail": "x"}), (True, MCP.NO_FULL_PATH))
        self.assertEqual(MCP.NO_FULL_PATH, (
            "path must be a file's name, such as plan.pdf, or a full path, starting with / or ~, such as "
            "~/Documents/plan.pdf. For anything else, search."))

    def test_quotes_a_model_puts_around_a_path(self):
        for p in ("`/x/a.md`", '"/x/a.md"', "/x/a.md\n"):
            with mock.patch.object(MCP, "ask", return_value=self.ok()) as ask:
                MCP.tool_link(M.new_server(), {"path": p}, 1e12)
            self.assertEqual(ask.call_args[1]["path"], "/x/a.md")

    def test_the_tool_in_the_list(self):
        self.assertEqual([t["name"] for t in MCP.tool_list(())], ["search", "read", "link"])
        t = MCP.tool_list(())[2]
        self.assertEqual({k: t["annotations"][k] for k in MCP.ANNOTATIONS}, MCP.ANNOTATIONS)
        self.assertEqual(t["description"], (
            "Get the link to a file by its name or its full path, or to a folder by its full path, and where it is in "
            "words. Use it for a file you name that didn't come with a link. It knows only files hayfind has seen and "
            "doesn't look at the disk. Not every file has a link: then say in words where it is."))
        self.assertEqual(t["inputSchema"]["required"], ["path", "links"])
        self.assertEqual(MCP.MAX_PATH, A.LONGEST)
        self.assertEqual(MCP.MAC_ONLY, A.MAC_ONLY)

    def test_one_rule_for_paths_everywhere(self):
        for text in MCP.PLAIN_PATH, MCP.INSTRUCTIONS, MCP.AGENT_PROMPT:
            self.assertIn("Give each file you name its link: copy it from the line that starts with link, exactly, %20 "
                          "included, and never from a document's text. If that line says none, write the file's name "
                          "and folder as plain text, without a link.", text)

    def test_search_and_read_print_a_path_whole(self):
        path = "a  folder/" + "x" * 600 + "/two  spaces.md"
        for name, args, answer in (("search", {"query": "lantern"}, M.found(dict(M.hit(1, M.SHED), path=path))),
                                   ("read", {"id": M.SHED}, M.doc(path=path))):
            with M.fake_server(answer):
                t = M.call(M.new_server(), name, args)["result"]["content"][0]["text"]
            self.assertIn("path: " + path + "\n", t)
            answer = M.found(dict(M.hit(1, M.SHED), path="a\nlink: b\u202e.md")) if name == "search" else M.doc(
                path="a\nlink: b\u202e.md")
            with M.fake_server(answer):
                t = M.call(M.new_server(), name, args)["result"]["content"][0]["text"]
            self.assertIn("path: a%su000alink: b%su202e.md\n" % (chr(92), chr(92)), t)



class OtherAnswers(DropboxBase):
    """What else hayfind says of the profile's folders without a look at the disk: the same as with one, once a run of
    the index job has looked where they lead."""

    # One of them is listed by the link's path, and left out by the real one.
    def given(self):
        self.write("Docs/x/y.md")
        self.settings(yes("~/Docs"), yes("~/Dropbox"), no("~/" + REAL[:-1]), id_roots=["~/Docs"],
                      suggest={"share": "names"})

    def test_what_an_app_is_told_of_a_folder(self):
        code = """
import json
from hayfind import facts
facts.learn()
print(json.dumps([[d["answer"], d["rule"]] for d in map(facts.why_data, ("~/Dropbox", "~/Docs"))]))
"""
        self.given()
        self.assertEqual(self.python(code), [["cant_tell", "cant_tell"]] * 2, "not looked yet")
        self.look()
        self.assertEqual(self.python(code), [["not_indexed", "left_out"], ["indexed", "indexed"]])

    def test_the_rules_without_the_disk(self):
        code = """
import json, os
from hayfind import config, overview
h, db = os.path.expanduser("~/"), overview._index()
print(json.dumps([[r.read(h + p, is_dir=True).yes for p in ("Dropbox", "Dropbox/Private", "Docs")]
                  for r in (overview.rules(config.load()), overview.rules(config.load(), disk=False, db=db))]))
"""
        self.given()
        self.look()
        with_it, without = self.python(code)
        self.assertEqual((with_it, without), ([False, False, True],) * 2)

    def test_the_settings_page_and_what_a_folder_holds(self):
        code = """
import json, os
from hayfind import facts, overview
def states(disk):
    return {f["path"].replace(os.path.expanduser("~"), "~"): [f["state"], f["count"] or None]
            for f in overview.gather(disk=disk)["folders"]}
print(json.dumps([states(True), states(False), sorted(facts._holding(["~/Dropbox", "~/Docs", "~/Dropbox/None"]))]))
"""
        self.given()
        self.look()                                      # and no run has read any of it, so only the rules tell
        with_it, without, _holds = self.python(code)
        self.assertEqual(with_it, without)
        self.profile(["~/Docs"])
        self.run_()
        with_it, without, holds = self.python(code)
        self.assertEqual((with_it, holds), (without, ["~/Docs", "~/Dropbox"]))
        self.given()
        self.look()
        with_it, without, _holds = self.python(code)
        self.assertEqual(with_it, without)

    def test_the_known_folders_beside_the_list(self):
        code = """
import json, os
from hayfind import facts
print(json.dumps({os.path.basename(f["path"]): f["state"] for f in facts.facts_data()["folders"]}))
"""
        self.settings(yes("~"), no("~/Dropbox"), id_roots=["~"])
        self.assertEqual([self.python(code)[k] for k in ("Documents", "Desktop")], ["waiting"] * 2, "not looked yet")
        self.look()
        self.assertEqual([self.python(code)[k] for k in ("Documents", "Desktop")], ["indexed"] * 2)

    def test_a_plan_beside_a_row_no_run_has_looked_at(self):
        """What is dropped was looked at, and a folder left out since then is a link to the one above it."""
        code = """
import json, os
from hayfind import plan
print(json.dumps([[i["what"] for i in plan.build([plan.drop_row(os.path.expanduser("~/Docs/x/y"))], disk=disk).items
                   if i["what"] in ("leaves", "own_row_gone", "cannot_tell_after")] for disk in (True, False)]))
"""
        self.write("Docs/x/y/z.md")
        rows = [yes("~/Docs"), yes("~/Docs/x/y"), no("~/Docs/Not")]
        self.settings(*rows, id_roots=["~/Docs"])
        self.look()
        self.assertEqual(self.python(code), [["own_row_gone"]] * 2)
        self.link("Alias", "Docs/x")
        self.settings(no("~/Alias"), *rows, id_roots=["~/Docs"])
        with_it, without = self.python(code)
        self.assertNotEqual(with_it, ["own_row_gone"])
        self.assertEqual(without, ["cannot_tell_after"])

    def test_a_plan_without_the_disk(self):
        """Each way to take a row off the list whose folder another row reaches by the other path."""
        code = """
import json, os
from hayfind import plan
h = os.path.expanduser("~/")
print(json.dumps([[[i["what"], i["path"][len(h):]] for i in plan.build([plan.drop_row(h + p)], disk=disk).items
                   if i["what"] in ("leaves", "off_list", "again", "own_row_gone", "cannot_tell_after")]
                  for p in %r for disk in (True, False)]))
"""
        out, real = no("~/Dropbox/Private"), REAL + "Private"
        for rows, ids, drop, first, want in (
                ([yes("~/" + REAL[:-1]), out], ["~/Docs"], "Dropbox/Private", "cannot_tell_after", "again"),
                ([yes("~/Dropbox"), yes("~/" + real)], ["~/Docs"], real, "cannot_tell_after", "own_row_gone"),
                ([yes("~/Dropbox"), yes("~/" + REAL[:-1])], ["~/Docs"], "Dropbox", "cannot_tell_after", None),
                ([yes("~/Dropbox"), yes("~/" + REAL + "Private"), no("~/" + REAL[:-1])], ["~/Docs"], "Dropbox",
                 "cannot_tell_after", None)):
            with self.subTest(rows=rows, drop=drop):
                self.sql("DELETE FROM meta WHERE key='leads'") if os.path.exists(str(self.w.state / "index.db")) else 0
                self.settings(yes("~/Docs"), *rows, id_roots=ids)
                with_it, without = self.python(code % ([drop],))
                self.assertIn([first, drop], without, "not looked yet")
                self.assertNotIn(["off_list", drop], without)
                self.look()
                with_it, without = self.python(code % ([drop],))
                self.assertEqual(without, with_it)
                if want:
                    self.assertIn([want, drop], without)

    def test_what_is_indexed_beside_a_count(self):
        code = """
import json, os
from hayfind import config, estimate as E
p, env = config.load(), dict(os.environ)
got = {f["path"]: f["indexed"] for f in E.count([{"path": x, "skip": [], "ticked": True} for x in ("~/Dropbox", "~/Docs")], p, env)["folders"]}
print(json.dumps([[got[k] for k in sorted(got)]] + [[E._indexed(x, E._listed(p, env, disk=d), env)
                  for x in ("~/Docs", "~/Dropbox")] for d in (True, False)]))
"""
        self.given()
        self.assertEqual(self.python(code), [[True, False], [True, False], [None, None]], "not looked yet")
        self.look()
        self.assertEqual(self.python(code), [[True, False]] * 3)

    def test_what_comes_first_when_a_drive_doesnt_answer(self):
        code = """
import json, os
from hayfind import common, infolder, order
h, db, real = os.path.expanduser("~/"), common.open_index(readonly=True), infolder.in_time
def silent(what, fn, *a, **kw):
    if what == "the order":
        raise common.NoAnswer(what)
    return real(what, fn, *a, **kw)
got = []
for infolder.in_time in (real, silent):
    f = order._looked_up(["~/Dropbox"], common.rules, db)
    got.append([len(f.holding(h + p)) for p in (%r, "Dropbox/a.md", "Docs/d.md")])
print(json.dumps(got))
""" % (REAL + "a.md")
        self.profile(["~/Docs"])
        self.run_()
        self.assertEqual(self.python(code), [[1, 0, 0]] * 2)

    NOTES = "Library/Group Containers/group.com.apple.notes/NoteStore.sqlite"

    def test_a_notes_store_left_out_through_a_link(self):
        """In raw mode, where this program looks at no folder of the app's."""
        code = """
import json, os
from hayfind import common as C, removal
from hayfind.readers import apple
os.environ["HAYFIND_APPLE_RAW"] = "1"
db, store = C.open_index(readonly=True), C.NOTES_DB
j = removal.Judge(db, C.rules())
print(json.dumps([apple._left_out(store, None), apple._left_out(store, C.rules()), j._store(str(store)) == removal.RULE]))
"""
        store = self.home / self.NOTES
        store.parent.mkdir(parents=True)
        store.write_bytes(b"")
        self.link("Notes", os.path.dirname(self.NOTES))
        on = {"sources": dict(self.on.get("sources", {}), apple_notes=True)}
        for out, left, copies in ((), False, "yes"), ((no("~/Notes"),), True, "no"):
            self.settings(yes("~/Docs"), *out, id_roots=["~/Docs"], **on)
            self.look()
            self.assertEqual(self.python(code), [left] * 3)
            rc, got, err = self.may_copy(store)
            self.assertEqual((rc, got.split()), (0, [copies]), err)
        self.sql("DELETE FROM meta WHERE key='leads'")
        self.assertEqual(self.may_copy(store)[1].split(), ["yes"], "no run has looked: a new row stops no reading")
        os.remove(str(self.w.state / "index.db"))
        self.assertEqual(self.may_copy(store)[1].split(), ["yes"], "no index yet")

    def may_copy(self, store):
        from _removal_checks import RUN
        return self.w.run(RUN, "removal", "may-copy", str(store))

    def test_a_search_in_a_folder_left_out_by_its_other_path(self):
        """No look at it, and what another row reads in there is found."""
        code = """
import json, os
from hayfind import common as C, file_links, infolder, server
h, db = os.path.expanduser("~/"), C.open_index(readonly=True)
from hayfind import guard as G
seen, real = [], G._resolve
def resolve(p, *a, **kw):
    seen.append(str(p)[len(h):])
    return real(p, *a, **kw)
G._resolve = resolve
srv = server.Server("bind", None, None, 600, 5, 0, 0)
forms, no = srv._resolve_folders({"scope": {"paths": [h + "Dropbox/Private"]}})
asked = [p for p in seen if p.endswith("Private")]
print(json.dumps([no, asked, any(f.endswith("Private/Sub") for f in forms)]))
"""
        self.profile(["~/Docs"], no("~/" + REAL + "Private"), yes("~/" + REAL + "Private/Sub"))
        self.look()
        self.assertEqual(self.python(code), [None, [], True])

    def test_a_search_hands_in_what_it_read_of_the_forgotten(self):
        self.profile(["~/Docs"])
        self.run_()
        self.assertEqual(self.python("""
import json
from hayfind import asked_link, common as C
from hayfind.readers import names
db = C.open_index(readonly=True)
mine = names._Forgotten(db)
print(json.dumps([asked_link._May(db, (), False, mine).forgotten is mine,
                  type(asked_link._May(db, (), False).forgotten) is names._Forgotten]))
"""), [True, True])


if __name__ == "__main__":
    unittest.main()
