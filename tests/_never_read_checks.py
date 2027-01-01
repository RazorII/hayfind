"""_never_read_checks.py: what hayfind never reads by its name alone, and the volume of a folder reached through a link,
whole programs end to end. test_s_never_read.py runs these on the system's Python, test_v_never_read.py on the venv's.

- Password safes, key files, .env files, and the folders .ssh, .aws, .gnupg and *.opvault: in no document, name or
  mention, in any letter case and both Unicode forms, wherever they sit, as a row of their own and through a link, with
  a profile from before 0.1.7 and with `locations`. A document isn't shut out for its name, nor for that of a
  folder which would be a key file's (research.env).
- What an earlier version had indexed of them goes with the next run.
- A folder reached through a link is read on its own volume, whole, and no further volume below it.

Invented files under a temp HOME; every program is a child process on this interpreter. Another volume is stood in for
by the device number of what lies below a folder. stdlib only.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unicodedata
import unittest

from _collection_controls import CLI, transcript
from _overview_checks import MAIN
from _names_checks import NamesBase
from _removal_checks import SIDS, yes
from _harness import SRC

E_ACUTE = chr(0xe9)
NEVER_FILES = ["vault.kdbx", "VAULT.KDBX", "team.opvault", "AuthKey.p8", "site.pfx", "login.ppk", "app.jks",
               "Release.KeyStore", "letter.gpg", "home.ovpn", "Office.mobileconfig", "id_dsa", "id_ecdsa",
               "id_ecdsa.pub", "ID_DSA", "server.key", "Server.KEY", "private.key", "wallet.dat", "Wallet.DAT",
               ".env", "prod.env", "Prod.ENV", unicodedata.normalize("NFC", "caf" + E_ACUTE + ".kdbx"),
               unicodedata.normalize("NFD", "th" + E_ACUTE + ".env")]
# A document isn't shut out for its name, and any other .key file is Keynote's.
STAY = ["server.key.pdf", "notes.gpg.md", "id_dsa.md", "wallet.dat.txt", "prod.env.md", "Talk.key", "myserver.key",
        "passwords.csv", "environment.txt", "ssh.md", "kdbx.md", "monkey.jpg"]
NEVER_FOLDERS = [".ssh", ".AWS", ".GnuPG", "Team.opvault"]
# Of a file these names hold keys; a folder of such a name is one like any other.
FOLDERS_STAY = ["research.env", "Lab.ENV", ".env", "old.KDBX", "notes.p8", "site.pfx", "login.ppk", "app.jks",
                "plans.keystore", "letters.gpg", "home.ovpn", "Office.mobileconfig", "id_dsa", "id_ecdsa", "server.key",
                "private.key", "wallet.dat"]


class NeverListed(unittest.TestCase):
    """guard.refuse on names alone: nothing is on the disk."""

    def refuse(self, path, is_dir=False):
        from hayfind import guard as G
        return G.refuse(path, is_dir=is_dir, on_disk=False)

    def test_files(self):
        for name in NEVER_FILES:
            with self.subTest(name=name):
                self.assertEqual(self.refuse("/nowhere/work/" + name), "credential-like file name")
        for name in STAY:
            with self.subTest(name=name):
                self.assertIsNone(self.refuse("/nowhere/work/" + name))

    def test_folders_and_what_is_in_them(self):
        for name in NEVER_FOLDERS:
            with self.subTest(name=name):
                self.assertIn("a folder name that holds logins", self.refuse("/nowhere/work/" + name, True) or "")
                self.assertIn("a folder name that holds logins", self.refuse("/nowhere/work/%s/a.md" % name) or "")
        for name in FOLDERS_STAY + ["Talk.key", "ssh", "aws", "my.ssh", ".sshx", "gnupg", "env"]:
            with self.subTest(name=name):
                self.assertIsNone(self.refuse("/nowhere/work/" + name, True))
                self.assertIsNone(self.refuse("/nowhere/work/%s/a.md" % name))
                self.assertIsNone(self.refuse("/nowhere/work/%s/deep/a.md" % name))
                for inside in ("prod.env", "server.key", "vault.kdbx"):
                    self.assertEqual(self.refuse("/nowhere/work/%s/%s" % (name, inside)), "credential-like file name")
                self.assertIn("a folder name that holds logins", self.refuse("/nowhere/work/%s/.ssh/a" % name) or "")


# The two ways a profile can name its folders: from before 0.1.7, and since.
class Forms(object):
    volumes = ()

    def forms(self):
        yield "old", lambda *paths, **more: self.w.profile(dict({"roots": [str(p) for p in paths]}, **more))
        yield "new", lambda *paths, **more: self.rows(*[yes(p) for p in paths], **more)

    def child(self, code, rc=0, **req):
        p = self.w.base / "volumes.py"
        p.write_text((VOLUMES % (str(SRC), str(self.w.base))) % code, encoding="utf-8")
        got, out, err = self.w.run(str(p), json.dumps(dict({"volumes": self.volumes, "tmp": str(self.w.base)}, **req)))
        self.assertNotIn("Traceback", err)
        self.assertIn(got, (0, 1, 2, 3, 4, 5) if rc is None else (rc,), (out[-1500:], err[-3000:]))
        return json.loads([x for x in out.splitlines() if x.startswith("{")][-1])

    def fresh(self):
        self.w.stop_server()
        for name in ("index.db", "index.db-wal", "index.db-shm"):
            if (self.w.state / name).exists():
                (self.w.state / name).unlink()

    def docs(self):
        """Each document's file, however its id is spelled: the place below the home folder."""
        out = []
        for d in self.w.docs():
            if d.startswith("file:"):
                p = d[len("file:"):]
                out.append(os.path.relpath(p, str(self.home)) if p.startswith("/") else p)
        return sorted(out)

    def mentioned(self, name):
        """The files hayfind shows as mentioned by the document `name`."""
        rc, out, err = self.w.run(CLI, "show", [d for d in self.w.docs() if d.endswith("/" + name) or
                                                d.endswith(":" + name)][0], "--json")
        self.assertEqual(rc, 0, err[-2000:])
        self.shown = json.loads(out)
        return sorted(os.path.basename(m["path"]) for m in self.shown.get("mentions") or ())

    def why(self, path):
        r = subprocess.run([sys.executable, "-I", "-B", "-c", MAIN, "config", "why", str(path)], env=self.w.env(),
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=120, cwd=str(self.w.base))
        return r.stdout.decode("utf-8") + r.stderr.decode("utf-8")


class NeverRead(NamesBase, Forms):
    def test_in_no_document_and_no_name(self):
        plain = [n for n in STAY if n.endswith((".md", ".txt"))]
        for name in plain:
            self.write("Docs/" + name)
        self.put(*["Docs/" + n for n in STAY if n not in plain and not n.endswith(".pdf")])
        self.put(*["Docs/k%d/%s" % (i, n) for i, n in enumerate(NEVER_FILES)])
        for name in NEVER_FOLDERS:
            self.write("Docs/proj/%s/quokkalantern.md" % name)
            self.put("Docs/proj/%s/quokkalantern.jpg" % name)
        ordinary = ["research.env", "Lab.ENV", "old.KDBX", "letters.gpg", "id_ecdsa"]
        for i, name in enumerate(ordinary):              # with what is in them, but not a key file in them
            self.write("Docs/other/%s/deep/stays%d.md" % (name, i))
            self.put("Docs/other/%s/stays%d.jpg" % (name, i), "Docs/other/%s/quokkalantern.env" % name)
        self.write("Docs/plan.md", words=" ".join("see k%d/%s" % (i, n) for i, n in enumerate(NEVER_FILES)) +
                   " and Talk.key")
        for form, settings in self.forms():
            with self.subTest(form=form):
                self.fresh()
                settings(self.home / "Docs", **self.on)
                said = self.run_()
                got = {os.path.basename(d) for d in self.docs()}
                self.assertEqual(got, {"plan.md", "passwords.csv"} | {n for n in plain} | {"stays%d.md" % i for i in range(5)})
                listed = {os.path.basename(str(x)) if isinstance(x, str) else x[1] for x in self.listed()}
                (text,), = self.sql("SELECT text FROM chunks WHERE doc_id LIKE '%passwords.csv'")
                self.assertRegex(text, r"\AFile: (Docs/)?passwords\.csv\Z")       # its name alone (denylist.just_passwords)
                self.assertEqual(listed, {"Talk.key", "myserver.key", "monkey.jpg"} |
                                 {"stays%d.jpg" % i for i in range(5)})
                for i, name in enumerate(NEVER_FILES):
                    self.assertFalse([p for _e, p in said if "/k%d/%s" % (i, name) in p], name)
                self.assertFalse([p for _e, p in said if "/proj/." in p or "quokkalantern" in p])
                self.nowhere("quokkalantern")
                self.assertEqual(self.mentioned("plan.md"), ["Talk.key"])        # the one that is listed, no other

    def test_as_a_row_of_its_own_and_through_a_link(self):
        self.write("Docs/plan.md", "Work/app/.aws/quokkalantern.md", "Keep/.SSH/quokkalantern.md",
                   "Keep/x/.gnupg/deep/quokkalantern.md")
        os.symlink(str(self.home / "Work/app/.aws"), str(self.home / "Docs/cloud"))
        os.symlink(str(self.home / "Work/app/.aws/quokkalantern.md"), str(self.home / "Docs/one.md"))
        os.symlink(str(self.home / "Work/app/.aws"), str(self.home / "Linked"))
        (self.home / ".ssh").mkdir()
        home = self.home / "Linkee"
        os.symlink(str(self.home / ".ssh"), str(home))
        paths = [self.home / "Docs", self.home / "Work/app/.aws", self.home / "Work/APP/.AWS", self.home / "Linked",
                 self.home / "Keep/.SSH", self.home / "Keep/x/.gnupg/deep"]
        for form, settings in self.forms():
            with self.subTest(form=form):
                self.fresh()
                settings(*(paths if form == "new" else [p for p in paths if "APP" not in str(p)]))
                self.w.collect()
                self.assertEqual([os.path.basename(d) for d in self.docs()], ["plan.md"])
                self.nowhere("quokkalantern")
                for p in paths[1:]:
                    if p.is_symlink():                       # as for a link to a login folder in the home folder
                        self.assertEqual(self.why(p).split(":", 1)[1], self.why(home).split(":", 1)[1])
                    else:
                        self.assertIn("hayfind never reads this folder, and no setting changes that.", self.why(p))
                if form == "new":
                    self.assertIn("It's a link to a place which hayfind never reads.",
                                  self.why(self.home / "Docs/one.md"))

    def test_a_folder_named_like_a_key_file_is_a_row_like_any_other(self):
        """By itself, through a link, and in the count before the yes."""
        self.write("Work/research.env/plan.md", "Work/old.kdbx/plan.md")
        self.put("Work/research.env/quokkalantern.env", "Work/old.kdbx/quokkalantern.env")
        for i, name in enumerate(("research.env", "old.kdbx")):
            os.symlink(str(self.home / "Work" / name), str(self.home / ("Linked%d" % i)))
        paths = [self.home / "Work/research.env", self.home / "Work/old.kdbx", self.home / "Linked0",
                 self.home / "Linked1"]
        for form, settings in self.forms():
            for p in paths:
                with self.subTest(form=form, path=p.name):
                    self.fresh()
                    settings(p)
                    said = self.child(COUNT, folders=[str(p)])["folders"]
                    self.assertEqual([(f["state"], f["documents"]) for f in said], [("counted", 1)])
                    self.w.collect()
                    self.assertEqual([os.path.basename(d) for d in self.docs()], ["plan.md"])
                    self.assertNotIn("never reads", self.why(p))
                    self.nowhere("quokkalantern")

    def test_what_was_indexed_goes_with_the_next_run(self):
        """A login folder as a row of its own, one inside a listed folder that has a row, key files and folders of such
        a name, as the version before had indexed them: far more than one run may delete without a yes, and one run
        takes them all, the names in the list as well."""
        self.write("Docs/plan.md")
        self.many("Work/a/.aws", 31, words=" quokkalantern")
        self.many("Docs/b/.AWS", 31, words=" quokkalantern")
        self.many("Docs/safe.opvault", 31, words=" quokkalantern")
        self.put("Docs/quokkalantern.kdbx", "Docs/garland.jpg")
        self.write("Docs/garden.opvault/quokkalantern.md", "Docs/research.env/stays.md")
        for form, settings in self.forms():
            with self.subTest(form=form):
                self.fresh()
                settings(self.home / "Docs", self.home / "Work/a/.aws", self.home / "Docs/b/.AWS", **self.on)
                self.child(BEFORE + COLLECT)
                before = self.docs()
                in_ = {f: sum("/%s/" % f in "/" + d for d in before) for f in (".aws", ".AWS", "safe.opvault")}
                self.assertEqual(in_, {".aws": 31, ".AWS": 31 if form == "new" else 0, "safe.opvault": 31}, before[:3])
                self.assertIn("quokkalantern.kdbx", self.finds("quokkalantern"))
                self.w.stop_server()
                self.run_()
                self.assertEqual([os.path.basename(d) for d in self.docs()], ["plan.md", "stays.md"])
                self.assertEqual((self.res["docs_refused"], self.res.get("deletes_held", 0)), (len(before) - 2, 0))
                self.assertEqual([os.path.basename(x) for x in self.listed()], ["garland.jpg"])
                self.nowhere("quokkalantern")

    def test_a_search_in_such_a_folder_says_why_it_cant(self):
        self.write("Docs/plan.md", "Docs/app/.AWS/quokkalantern.md")
        for form, settings in self.forms():
            with self.subTest(form=form):
                self.fresh()
                settings(self.home / "Docs")
                self.w.collect()
                for name in (".AWS", ".aws", ".ssh"):            # there, in another case, and not there at all
                    at = self.home / "Docs/app" / name
                    rc, out, err = self.w.run(CLI, "search", "gravel", "--in", str(at))
                    self.assertNotEqual(rc, 0)
                    self.assertIn("is refused: credential store (a folder name that holds logins or keys anywhere)",
                                  out + err)

    def test_the_list_of_names_is_judged_again_after_a_change_of_any_of_the_lists(self):
        self.write("Docs/plan.md")
        self.rows(yes(self.home / "Docs"))
        got = self.child(DENIED)
        self.assertEqual(len(set(got["now"])), 1)
        self.assertEqual(len({got["now"][0]} | set(got["changed"])), 5)


# Any program of hayfind's with volumes that aren't there: what lies below a folder of "volumes" has a device number of
# its own, however the folder is reached. "swap": [link, folder, n]: just before the guard's walks list their n-th folder,
# the link is made to lead to the folder.
VOLUMES = r'''
import json, os, pathlib, sys              # pathlib takes os.stat as it is when it's imported
sys.path[:0] = [%r, %r]
req = json.loads(sys.argv[1])
real = {n: getattr(os, n) for n in ("lstat", "stat", "fstat", "scandir")}
swap = req.get("swap") or []
busy = [False]

class Stat(object):
    def __init__(self, st, dev):
        self._st, self.st_dev = st, dev
    def __getattr__(self, a):
        return getattr(self._st, a)
    def __getitem__(self, i):
        return self.st_dev if i == 2 else self._st[i]

def where(path, follow):
    path = os.path.abspath(os.fsdecode(path))
    busy[0] = True
    try:
        return os.path.realpath(path) if follow else os.path.join(os.path.realpath(os.path.dirname(path)),
                                                                  os.path.basename(path))
    finally:
        busy[0] = False

def given(st, at):
    at = at[len("/System/Volumes/Data"):] if at.startswith("/System/Volumes/Data/") else at
    n = sum(1 for v in req["volumes"] if at == v or at.startswith(v + "/"))
    return Stat(st, st.st_dev + n) if n else st

def lstat(path, **kw):
    st = real["lstat"](path, **kw)
    return st if busy[0] or kw else given(st, where(path, False))

def by_fd(fd):
    import fcntl
    try:
        return fcntl.fcntl(fd, 50, b"\0" * 1024).split(b"\0")[0].decode()
    except OSError:
        return ""

def fstat(fd):
    return given(real["fstat"](fd), by_fd(fd))

def stat(path, **kw):
    if kw.get("follow_symlinks") is False:
        return lstat(path)
    st = real["stat"](path, **kw)
    if busy[0] or kw:
        return st
    return given(st, by_fd(path) if isinstance(path, int) else where(path, True))

class Entry(object):
    def __init__(self, e):
        self._e, self.name, self.path = e, e.name, e.path
    def __getattr__(self, a):
        return getattr(self._e, a)
    def __fspath__(self):
        return self.path
    def stat(self, follow_symlinks=True):
        return given(self._e.stat(follow_symlinks=follow_symlinks), where(self.path, follow_symlinks))

class Listing(object):
    def __init__(self, it):
        self._it = it
    def __iter__(self):
        return self
    def __next__(self):
        return Entry(next(self._it))
    def __enter__(self):
        return self
    def __exit__(self, *a):
        self._it.close()
    def close(self):
        self._it.close()

def scandir(path="."):
    if swap and sys._getframe(1).f_code.co_name in ("walk", "walk_files"):
        a, b, turn = swap
        swap[2] -= 1
        if turn == 1:
            del swap[:]
            os.unlink(a); os.symlink(b, a)
    return real["scandir"](path) if isinstance(path, int) else Listing(real["scandir"](path))

os.lstat, os.stat, os.fstat, os.scandir = lstat, stat, fstat, scandir
%%s
'''
COLLECT = "from hayfind import collect\nsys.exit(collect.main(['--json'] + req.get('args', [])))\n"
# The version before knew none of these names.
BEFORE = '''
from hayfind import denylist as D
D.SECRET_NAMES = D.SECRET_FILES = {'no such name'}
D.SECRET_ENDINGS = D.SECRET_FILE_ENDINGS = ('.no such ending',)
D.CREDENTIAL_FILE_PARTS = [x for x in D.CREDENTIAL_FILE_PARTS if x not in ("id_dsa", "id_ecdsa")]
'''
DENIED = '''
from hayfind import common as C
from hayfind.readers import names as N
rules = C.rules()
lists, out = rules.G.S, {"now": [N._denied(rules), N._denied(rules)], "changed": []}
for name in ("SECRET_NAMES", "SECRET_ENDINGS", "SECRET_FILES", "SECRET_FILE_ENDINGS"):
    was = getattr(lists, name)
    setattr(lists, name, was + (".one-more",) if isinstance(was, tuple) else was | {"one more"})
    out["changed"].append(N._denied(rules))
    setattr(lists, name, was)
print(json.dumps(out))
'''
COUNT = '''
from hayfind import config, estimate
print(json.dumps(estimate.count(req["folders"], config.load())))
'''
REDERIVE = '''
import collections, tempfile
from hayfind import derived as D
from hayfind.readers import files as F
out = {}
for d in req["docs"]:
    try:
        doc = F.rederive(d, tempfile.mkdtemp(dir=req["tmp"]))
        out[d] = doc is not None
    except D.Unavailable as e:
        out[d] = str(e)
print(json.dumps(out))
'''


class Volumes(NamesBase, Forms):
    """A root that is a link to the top of another volume, on which a further volume is mounted."""

    def setUp(self):
        NamesBase.setUp(self)
        self.drive = self.w.base / "Volumes" / "Drive"
        for rel in ("top.md", "Papers/a.md", "Papers/2026/b.md", "Mounted/c.md", "Mounted/deep/d.md"):
            p = self.drive / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("invented words about a gravel path\n%s\n" % rel, encoding="utf-8")
        os.symlink("Papers/2026/b.md", str(self.drive / "also.md"))
        os.symlink("Mounted/c.md", str(self.drive / "over.md"))
        self.link = self.home / "Drive"
        os.symlink(str(self.drive), str(self.link))
        self.volumes = [os.path.realpath(str(self.drive)), os.path.realpath(str(self.drive / "Mounted"))]

    def names_read(self):
        return sorted(os.path.basename(d).split(":")[-1] for d in self.w.docs())

    def test_a_link_to_a_volumes_top_is_read_whole_and_the_next_volume_isnt(self):
        for form, settings in self.forms():
            with self.subTest(form=form):
                self.fresh()
                settings(self.link)
                self.child(COLLECT)
                self.assertEqual(self.names_read(), ["a.md", "also.md", "b.md", "top.md"])
                docs = [d for d in self.w.docs()]
                got = self.child(REDERIVE, docs=docs)
                self.assertEqual(got, {d: True for d in docs})
                self.child(COLLECT)                                              # and the next run changes nothing
                self.assertEqual(self.w.docs(), docs)

    def test_the_count_before_the_yes_is_what_a_run_reads(self):
        login = self.home / "work" / "a" / ".aws"
        login.mkdir(parents=True)
        (login / "notes.md").write_text("invented words\n", encoding="utf-8")
        for form, settings in self.forms():
            with self.subTest(form=form):
                self.fresh()
                settings(self.link)
                said = self.child(COUNT, folders=[str(self.link), str(login)])["folders"]
                self.child(COLLECT)
                self.assertEqual([(f["state"], f["documents"]) for f in said],
                                 [("counted", len(self.w.docs())), ("refused", None)])
                self.assertEqual(len(self.w.docs()), 4)

    def test_a_folder_below_a_link(self):
        os.symlink(str(self.drive / "Papers"), str(self.home / "Papers"))
        for form, settings in self.forms():
            with self.subTest(form=form):
                self.fresh()
                settings(self.home / "Papers")
                self.child(COLLECT)
                self.assertEqual(self.names_read(), ["a.md", "b.md"])

    def test_without_a_link_the_next_volume_isnt_read_either(self):
        for form, settings in self.forms():
            with self.subTest(form=form):
                self.fresh()
                settings(self.w.base / "Volumes")
                self.child(COLLECT)
                self.assertEqual(self.names_read(), [])

    def test_conversations(self):
        """~/.claude/projects is a link to a folder of another volume."""
        there = self.drive / "projects"
        for i, folder in enumerate(("p1", "p2")):
            transcript(there, folder, SIDS[i], "an invented talk about kelp")
        (self.home / ".claude").mkdir()
        os.symlink(str(there), str(self.home / ".claude" / "projects"))
        for form, settings in self.forms():
            with self.subTest(form=form):
                self.fresh()
                (self.home / "Docs").mkdir(exist_ok=True)
                settings(self.home / "Docs")
                self.child(COLLECT)
                self.assertEqual(self.w.docs(), sorted("convo:" + s for s in SIDS[:2]))

    def test_a_link_exchanged_between_two_looks_opens_nothing_refused(self):
        """The link leads to a login folder once its folder has been judged, at each of the first looks of a run."""
        self.write(".ssh/quokkalantern.md", ".ssh/sub/quokkalantern.md")
        for form, settings in self.forms():
            for n in (1, 2, 3):
                with self.subTest(form=form, n=n):
                    self.fresh()
                    self.link.unlink()
                    os.symlink(str(self.drive), str(self.link))
                    settings(self.link)
                    self.child(COLLECT, rc=None, swap=[str(self.link), str(self.home / ".ssh"), n])
                    self.assertEqual(os.readlink(str(self.link)), str(self.home / ".ssh"))      # it was exchanged
                    self.assertEqual([x for x in self.holding("quokkalantern") if not x[0].startswith("logs/")], [])
