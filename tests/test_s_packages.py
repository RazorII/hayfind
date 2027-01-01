#!/usr/bin/python3
"""test_s_packages.py: a folder that is one document (files.Package): an .rtfd, a Pages file in its folder form.

- One document, nothing in it by itself, read again when a file in it changes, kept while a part of it is only in iCloud.
- What an older hayfind read of the files in it stays until the package has a text of its own, and goes with that write;
  the delete cap has no part in it.
- Forgotten with anything in it.

Every file is invented, the converter and the reader are stand-ins but for one test. stdlib only; runs on
/usr/bin/python3 3.9."""
from __future__ import annotations

import contextlib
import os
import subprocess
import types
import unittest
from unittest import mock

import _kinds_tree as T
from _kinds_tree import C, F, L
from hayfind import guard as G
from hayfind import derived as D
from hayfind.readers import runner as RUN

ON = (".pages", ".xlsx")


OF_PAGES = ('<?xml version="1.0"?>\n<sl:document xmlns:sf="http://developer.apple.com/namespaces/sf" '
            'xmlns:sl="http://developer.apple.com/namespaces/sl"><sl:body/></sl:document>\n')


def plain(copy):
    with open(copy, encoding="utf-8") as f:
        return f.read()


class Case(unittest.TestCase):
    def setUp(self):
        self.t = T.Tree(ON)
        self.t.__enter__()
        self.addCleanup(self.t.__exit__, None, None, None)
        self.cloud = set()
        real = C.is_dataless
        self.office = plain
        for p in (mock.patch.object(F, "office_text", lambda copy: self.office(copy)),
                  mock.patch.object(C, "is_dataless", lambda st: real(st) or getattr(st, "st_ino", 0) in self.cloud)):
            p.start()
            self.addCleanup(p.stop)

    def in_cloud(self, rel):
        self.cloud.add(os.lstat(str(self.t.files_root / rel)).st_ino)

    def rows(self, *folders, patterns=()):
        """The profile lists `folders`, or the files root alone."""
        folders = [str(f) for f in folders or (self.t.files_root,)]
        said = {"locations": [{"path": f, "index": True} for f in folders], "id_roots": folders,
                "exclude.patterns": list(patterns), "contract_version": 2}
        real = C.folder_key
        p = mock.patch.object(C, "folder_key", lambda key: said[key] if key in said else real(key))
        p.start()
        self.addCleanup(p.stop)

    def old(self, **kw):
        """A run of a hayfind that goes into packages."""
        with mock.patch.object(F, "is_package", lambda name: False):
            return self.t.run(**kw)

    def rtfd(self, name="n.rtfd", text="quincewort by the wall\n"):
        self.t.write(name + "/TXT.rtf", text)
        self.t.write(name + "/list.txt", "a list that lies beside it, with some words in it\n")

    def staged(self):
        return sorted(os.listdir(str(C.P.staging))) if C.P.staging.exists() else []


class OneDocument(Case):
    def test_rtfd(self):
        self.rtfd("a/n.rtfd")
        r = self.t.run()
        self.assertEqual(self.t.docs(), {"file:a/n.rtfd"})
        self.assertIn("quincewort", self.t.text("a/n.rtfd"))
        self.assertNotIn("beside", self.t.text("a/n.rtfd"))
        self.assertEqual(self.t.doc("file:a/n.rtfd")["title"], "n.rtfd")
        r = self.t.run()
        self.assertEqual((r.get("docs_changed", 0), r["docs_unchanged"]), (0, 1))
        self.assertEqual(self.staged(), [])

    def test_really_converted(self):
        self.t.write("n.rtfd/TXT.rtf", "{\\rtf1\\ansi quincewort by the wall}")
        out = subprocess.run(["/usr/bin/textutil", "-convert", "txt", "-stdout",
                              str(self.t.files_root / "n.rtfd/TXT.rtf")], stdout=subprocess.PIPE).stdout.decode()
        self.office = lambda copy: subprocess.run(["/usr/bin/textutil", "-convert", "txt", "-stdout", copy],
                                                  stdout=subprocess.PIPE).stdout.decode()
        self.t.run()
        self.assertIn(out.strip() or "File: n.rtfd", self.t.text("n.rtfd"))

    def test_a_word_changed_in_place(self):
        self.rtfd()
        self.t.run()
        p = self.t.files_root / "n.rtfd"
        was = os.lstat(str(p))
        with open(str(p / "TXT.rtf"), "r+") as f:
            f.write("marrowfats")                        # as long as the word it takes the place of
        os.utime(str(p / "TXT.rtf"), ns=(was.st_mtime_ns + 5, was.st_mtime_ns + 5))
        os.utime(str(p), ns=(was.st_atime_ns, was.st_mtime_ns))
        self.t.run()
        self.assertIn("marrowfats", self.t.text("n.rtfd"))
        self.assertNotIn("quincewort", self.t.text("n.rtfd"))

    def test_pages(self):
        self.t.zip("b.pages/Index.zip", "marrowfat peas\n")
        self.t.write("b.pages/Data/notes.txt", "a file that lies in the package, with some words\n")
        self.t.write("b.pages/.hidden", "x")
        names = []
        self.t.reader.hook = lambda kind, copy, name: names.extend(
            os.path.relpath(os.path.join(d, f), copy) for d, _s, fs in os.walk(copy) for f in fs)
        self.t.run()
        self.assertEqual(self.t.docs(), {"file:b.pages"})
        self.assertEqual(sorted(names), ["Data/notes.txt", "Index.zip"])
        self.assertIn("marrowfat", self.t.text("b.pages"))
        self.assertEqual(self.staged(), [])
        self.t.write("b.pages/Data/more.txt", "one more\n")
        self.t.run()
        self.assertEqual(self.t.reader.calls, ["b.pages"])

    def test_one_copy_at_a_time(self):
        for name in "abc":
            self.t.zip(name + ".pages/Index.zip", "marrowfat peas\n")
        lying = []
        self.t.reader.hook = lambda kind, copy, name: lying.append(os.listdir(os.path.dirname(copy)))
        self.t.run()
        self.assertEqual([len(x) for x in lying], [1, 1, 1])

    def test_not_on_is_as_before(self):
        self.t.on.discard(".pages")
        self.t.zip("b.pages/Index.zip", "marrowfat peas\n")
        self.t.write("b.pages/Data/notes.txt", "a file that lies in the package, with some words\n")
        self.t.run()
        self.assertEqual(self.t.docs(), {"file:b.pages/Data/notes.txt"})

    def test_switched_off_it_stays(self):
        self.t.zip("b.pages/Index.zip", "marrowfat peas\n")
        self.t.run()
        self.t.on.discard(".pages")
        self.t.run()
        self.assertIn("marrowfat", self.t.text("b.pages"))

    def test_passwords(self):
        self.t.zip("Passwords.pages/Index.zip", "marrowfat peas\n")
        self.t.run()
        self.assertEqual((self.t.text("Passwords.pages"), self.t.reader.calls), ("File: Passwords.pages", []))

    def inside(self, name):
        """What a reader finds in its copy of a package."""
        names = []
        self.t.reader.hook = lambda kind, copy, n: names.extend(
            (os.path.relpath(os.path.join(d, f), copy), os.path.getsize(os.path.join(d, f)))
            for d, _s, fs in os.walk(copy) for f in fs if n == os.path.basename(name))
        self.t.run()
        return sorted(names)

    def test_the_mark_of_a_password(self):
        """Of the names with a dot that one alone, only at the top of one of Apple's, and nothing of what it holds."""
        whole = [("Index.zip", 9)]
        self.t.on.add(".key")
        for i, e in enumerate((".pages", ".numbers", ".key")):
            name = "b%d%s" % (i, e)
            self.t.on.add(e)
            self.t.zip(name + "/Index.zip", "peas\n")
            for n in (".iwph", ".DS_Store", ".iwpv", "Data/.iwpv2", ".iwpv22"):
                self.t.write(name + "/" + n, "x\n")
            self.assertEqual(self.inside(name), whole)
            key = self.t.doc("file:" + name)["source_key"]
            mark = str(self.t.write(name + "/.iwpv2", "a mark"))
            self.assertEqual(self.inside(name), [(".iwpv2", 0)] + whole)
            self.assertNotEqual(self.t.doc("file:" + name)["source_key"], key)
            self.assertEqual(self.inside(name), [])
            os.unlink(mark)
            os.symlink("Index.zip", mark)
            self.assertEqual(self.inside(name), whole)
            self.assertEqual(self.t.doc("file:" + name)["source_key"], key)
        self.rtfd()
        self.t.write("n.rtfd/.iwpv2", "a mark")
        self.t.run()
        self.assertIn("quincewort", self.t.text("n.rtfd"))
        self.assertFalse(F.Package(str(self.t.files_root / "n.rtfd"), os.lstat(str(self.t.files_root / "n.rtfd")),
                                   F.new_rules()).locked)

    def test_too_many_files(self):
        for i in range(4):
            self.t.zip("b.pages/%d.txt" % i, "x")
        self.t.zip("b.pages/Index.zip", "x")
        with mock.patch.object(F, "MAX_INSIDE", 3):
            r = self.t.run()
        self.assertEqual((r["too_big"], self.t.docs(), self.t.reader.calls), (1, set(), []))

    def test_no_more_is_looked_at_than_that(self):
        for i in range(40):
            self.t.write("b.pages/Data/%d.jpg" % i, "x")
        self.t.zip("b.pages/Index.zip", "x")
        p, rules, listed, real = str(self.t.files_root / "b.pages"), F.new_rules(), [], os.scandir

        @contextlib.contextmanager
        def scandir(d):
            with real(d) as it:
                yield (listed.append(e.name) or e for e in it)
        its_os = types.SimpleNamespace(**dict(vars(os), scandir=scandir))       # for files.py alone
        for most, full, n in ((10, True, 11), (100, False, 42)):
            with mock.patch.object(F, "MAX_INSIDE", most), mock.patch.object(F, "os", its_os):
                del listed[:]
                st = F.Package(p, os.lstat(p), rules)
            self.assertEqual((st.full, len(listed)), (full, n))

    def test_a_file_named_like_one(self):
        self.t.write("n.rtfd", "words in a file\n")
        self.t.run()
        self.assertEqual(self.t.docs(), set())

    def test_a_key_folder_is_no_private_key(self):
        self.t.on.add(".key")
        self.t.zip("talk.key/Index.zip", "marrowfat peas\n")
        self.t.run()
        self.assertIn("marrowfat", self.t.text("talk.key"))

    def test_one_folder(self):
        self.rtfd("a/n.rtfd")
        self.t.write("a/other.txt", "some other words that are not read in this run\n")
        for folder in ("a/n.rtfd", "a"):
            self.t.collect(["file"], folder=str(self.t.files_root / folder))
            self.assertIn("quincewort", self.t.text("a/n.rtfd"))
        self.rtfd("a/n.rtfd", "marrowfat peas\n")
        self.t.write("a/n.rtfd/sub/x.txt", "x\n")
        self.t.collect(["file"], folder=str(self.t.files_root / "a/n.rtfd/sub"))
        self.assertIn("marrowfat", self.t.text("a/n.rtfd"))
        self.assertEqual(self.t.docs(), {"file:a/n.rtfd", "file:a/other.txt"})

    def test_made_again(self):
        self.rtfd()
        self.t.run()
        doc = F.rederive("file:n.rtfd", str(self.t.dir / "s"))
        self.assertIn("quincewort", doc.chunks[0].text)
        self.assertEqual(doc.source_key, self.t.q("SELECT source_key FROM documents")[0][0])
        with self.assertRaises(D.Unavailable):
            F.rederive("file:n.rtfd/list.txt", str(self.t.dir / "s"))


WORDS = "# %s\n\n%s, with enough ordinary words behind it to be worth a document\n"


class OrdinaryFolder(Case):
    """A folder that has a package's name and nothing that makes it one is walked as any other."""

    def notes(self, name, *words):
        for i, w in enumerate(words):
            self.t.write("%s/%d.md" % (name, i), WORDS % (i, w))

    def forget(self, path):
        Forgotten.forget(self, path, "file:" + path)

    def test_it_is_walked(self):
        for name in ("Notes.rtfd", "Landing.pages"):
            with self.subTest(name):
                self.notes(name, "quincewort", "larkspur", "marrowfat")
                r = self.t.run()
                self.assertLessEqual({"file:%s/%d.md" % (name, i) for i in range(3)}, self.t.docs())
                self.assertNotIn("file:" + name, self.t.docs())
                self.notes(name, "rowanberry", "larkspur", "marrowfat", "gooseberry")
                r = self.t.run()
                self.assertEqual(r["docs_changed"], 2)
                self.assertIn("rowanberry", self.t.text(name + "/0.md"))
                self.forget(name + "/1.md")
                self.t.run()
                self.assertEqual({d for d in self.t.docs() if name in d}, {"file:%s/%d.md" % (name, i) for i in (0, 2, 3)})

    def test_what_makes_one(self):
        """Not a link, a hidden file, a folder TXT.rtf or an Index/ with other files."""
        r = self.t.files_root
        self.notes("a.rtfd", "quincewort")
        os.makedirs(str(r / "a.rtfd/TXT.rtf"))
        self.notes("b.rtfd", "larkspur")
        os.symlink(str(r / "a.rtfd/0.md"), str(r / "b.rtfd/TXT.rtf"))
        self.notes("c.pages", "marrowfat")
        self.t.write("c.pages/.index.xml", "x")
        self.notes("c.pages/Index", "rowanberry")
        self.t.run()
        self.assertEqual(self.t.docs(), {"file:a.rtfd/0.md", "file:b.rtfd/0.md", "file:b.rtfd/TXT.rtf",
                                         "file:c.pages/0.md", "file:c.pages/Index/0.md"})
        for name, mark in (("d", "Index/Document.iwa"), ("e", "Index.xml"), ("f", "INDEX.ZIP")):
            self.t.zip("%s.pages/%s" % (name, mark), OF_PAGES if name == "e" else "x")
            self.notes(name + ".pages", "gooseberry")
        self.t.run()
        self.assertEqual({d for d in self.t.docs() if d[5] in "def"}, {"file:%s.pages" % n for n in "def"})

    def test_an_index_xml_of_a_website(self):
        """Only Apple's own says that the folder is a Pages file, or one that isn't here to be looked into."""
        self.notes("Landing.pages", "quincewort", "larkspur")
        self.t.write("Landing.pages/index.xml", '<?xml version="1.0"?>\n<rss version="2.0"><channel/></rss>\n')
        self.notes("Far.pages", "marrowfat")
        self.t.write("Far.pages/index.xml", "<rss/>")
        self.in_cloud("Far.pages/index.xml")
        inside = {"file:Landing.pages/%d.md" % i for i in (0, 1)}
        self.t.run()
        self.assertEqual({d for d in self.t.docs() if "Landing" in d}, inside)
        self.assertNotIn("file:Far.pages/0.md", self.t.docs())
        self.cloud.clear()
        self.t.run()
        self.assertEqual(self.t.docs(), inside | {"file:Far.pages/0.md"})
        self.in_cloud("Landing.pages/index.xml")         # what was read of it stays
        self.t.run()
        self.assertLessEqual(inside, self.t.docs())

    def test_an_index_xml_that_is_left_out(self):
        """It isn't opened, and the folder counts as a package, of which nothing is read then."""
        self.rows(patterns=["index.xml"])
        self.notes("Landing.pages", "quincewort")
        self.t.write("Landing.pages/index.xml", "<rss/>")
        opened, real = [], F.G.safe_open

        def safe_open(path, *a, **k):
            f = real(path, *a, **k)
            opened.append(os.path.basename(str(path)))
            return f
        with mock.patch.object(F.G, "safe_open", safe_open):
            self.t.run()
        self.assertNotIn("index.xml", opened)
        self.assertEqual([d for d in self.t.docs() if d.endswith(".md")], [])

    def test_the_indexed_folder_lies_below_one(self):
        up = self.t.dir / "Arch.rtfd"
        for base in ("notes", "."):
            with self.subTest(base):
                root = (up / base).resolve() if base != "." else up
                for i in range(3):
                    p = root / ("%d.md" % i)
                    p.parent.mkdir(parents=True, exist_ok=True)
                    p.write_text(WORDS % (i, "quincewort"))
                (up / "TXT.rtf").write_text("x")
                self.rows(self.t.files_root, root)
                self.t.run()
                ids = {"file:%s/%d.md" % (root, i) for i in range(3)}
                self.assertLessEqual(ids, self.t.docs())
                self.assertIn("quincewort", F.rederive("file:%s/2.md" % root, str(self.t.dir / "s")).chunks[0].text)
                self.t.collect(["file"], folder=str(root))
                self.forget("%s/1.md" % root)
                self.t.run()
                self.assertEqual({d for d in self.t.docs() if "Arch" in d and d in ids}, ids - {"file:%s/1.md" % root})

    def test_it_becomes_one_and_stops_being_one(self):
        self.notes("n.rtfd", "quincewort", "larkspur")
        self.t.run()
        self.t.write("n.rtfd/TXT.rtf", "marrowfat peas\n")
        self.office = lambda copy: (_ for _ in ()).throw(OSError("no"))
        self.t.run()
        self.assertIn("quincewort", self.t.text("n.rtfd/0.md"))        # until the package has a text
        self.office = plain
        self.t.write("n.rtfd/TXT.rtf", "marrowfat peas again\n")
        self.t.run()
        self.assertEqual(self.t.docs(), {"file:n.rtfd"})
        os.unlink(str(self.t.files_root / "n.rtfd/TXT.rtf"))
        self.assertIsNone(F.rederive("file:n.rtfd", str(self.t.dir / "s")))
        self.t.run()
        self.assertEqual(self.t.docs(), {"file:n.rtfd/0.md", "file:n.rtfd/1.md"})

    def test_in_icloud(self):
        """Nothing goes and nothing new comes while it can't be told what the folder is; a mark in iCloud is one."""
        self.notes("n.rtfd", "quincewort", "larkspur")
        self.notes("Passwords.pages", "marrowfat")
        self.t.run()
        had = self.t.docs()
        self.in_cloud("n.rtfd")
        self.in_cloud("Passwords.pages")
        self.t.run()
        self.assertEqual((self.t.docs(), self.t.q("SELECT DISTINCT state FROM documents")), (had, [("evicted",)]))
        self.forget("n.rtfd/0.md")
        self.t.run()
        self.assertIn("file:n.rtfd/1.md", self.t.docs())
        self.cloud.clear()
        self.in_cloud("n.rtfd/1.md")
        self.t.run()
        self.assertIn("file:n.rtfd/1.md", self.t.docs())
        self.rtfd("m.rtfd")
        self.t.run()
        self.in_cloud("m.rtfd/TXT.rtf")
        self.t.run()
        self.assertIn("quincewort", self.t.text("m.rtfd"))
        self.assertNotIn("file:m.rtfd/list.txt", self.t.docs())

    def test_it_cannot_be_listed(self):
        self.rtfd()
        self.t.run()
        os.chmod(str(self.t.files_root / "n.rtfd"), 0)
        self.addCleanup(os.chmod, str(self.t.files_root / "n.rtfd"), 0o700)
        for folder in (None, "n.rtfd"):
            try:
                self.t.collect(["file"], folder=folder and str(self.t.files_root / folder))
            except G.Changed:
                self.assertTrue(folder)
            self.assertIn("quincewort", self.t.text("n.rtfd"))


class LeftOutInside(Case):
    """What the person leaves out, and what is never read, is no part of the package; the package stays."""

    def package(self):
        self.t.zip("b.pages/Index.zip", "marrowfat peas\n")
        for f in ("server.key", "credentials.json", "id_rsa", "photo.jpg", "keep.txt"):
            self.t.write("b.pages/Data/" + f, "x\n")

    def test_a_name_that_is_never_read(self):
        self.package()
        names = []
        self.t.reader.hook = lambda kind, copy, name: names.extend(
            os.path.relpath(os.path.join(d, f), copy) for d, _s, fs in os.walk(copy) for f in fs)
        self.t.run()
        self.assertIn("marrowfat", self.t.text("b.pages"))
        self.assertEqual(sorted(names), ["Data/keep.txt", "Data/photo.jpg", "Index.zip"])
        key = self.t.doc("file:b.pages")["source_key"]
        self.t.write("b.pages/Data/server.key", "another\n")
        self.t.run()
        self.assertEqual((self.t.reader.calls, self.t.doc("file:b.pages")["source_key"]), ([], key))

    def test_a_pattern_the_person_leaves_out(self):
        self.package()
        self.rtfd()
        self.rows()
        self.t.run()
        self.assertEqual(self.t.docs(), {"file:b.pages", "file:n.rtfd"})
        self.rows(patterns=["*.jpg", "list.*"])
        self.t.write("b.pages/Data/photo.jpg", "another\n")
        for _ in range(2):
            self.t.run()
            self.assertIn("marrowfat", self.t.text("b.pages"))
            self.assertIn("quincewort", self.t.text("n.rtfd"))
        self.rows(patterns=["*.zip", "txt.rtf"])         # what holds the text: its name is all that stays
        self.t.run()
        self.assertEqual((self.t.text("b.pages"), self.t.text("n.rtfd")), ("File: b.pages", "File: n.rtfd"))
        self.assertEqual(self.t.reader.calls, [])
        self.rows()
        self.t.run()
        self.assertIn("marrowfat", self.t.text("b.pages"))
        self.assertIn("quincewort", self.t.text("n.rtfd"))

    def test_refused_after_it_was_listed(self):
        self.package()
        self.t.run()
        self.t.write("b.pages/Data/keep.txt", "more of it\n")
        with mock.patch.object(F, "_stage", side_effect=G.Refused("x", "changed")):
            self.t.run()
        self.assertIn("marrowfat", self.t.text("b.pages"))


class InICloud(Case):
    def test_a_part_of_it(self):
        self.rtfd()
        self.t.run()
        for rel in ("n.rtfd/list.txt", "n.rtfd"):
            self.cloud.clear()
            self.in_cloud(rel)
            self.t.run()
            self.assertIn("quincewort", self.t.text("n.rtfd"), rel)
            self.assertEqual(self.t.q("SELECT state FROM documents"), [("evicted",)])

    def test_an_older_index(self):
        self.rtfd()
        self.old()
        for rel in ("n.rtfd/list.txt", "n.rtfd"):
            self.cloud.clear()
            self.in_cloud(rel)
            self.t.run()
            self.assertEqual(self.t.docs(), {"file:n.rtfd/TXT.rtf", "file:n.rtfd/list.txt"}, rel)
            self.assertIn("quincewort", self.t.text("n.rtfd/TXT.rtf"))
            self.assertEqual(self.t.q("SELECT DISTINCT state FROM documents"), [("evicted",)])
        self.cloud.clear()
        self.t.run()
        self.assertEqual(self.t.docs(), {"file:n.rtfd"})


class Upgrade(Case):
    def test_they_go_with_its_text(self):
        for i in range(30):                              # more than the delete cap lets go
            self.rtfd("n%d.rtfd" % i)
        self.old()
        self.assertEqual(len(self.t.docs()), 60)
        r = self.t.run()
        self.assertEqual(self.t.docs(), {"file:n%d.rtfd" % i for i in range(30)})
        self.assertEqual((r["docs_deleted"], r["docs_unchanged"], r.get("deletes_blocked", 0)), (60, 0, 0))
        self.assertEqual(self.t.alerts, [])

    def test_the_converter_fails(self):
        self.rtfd()
        self.old()

        def fails(copy):
            raise OSError("no")
        self.office = fails
        for _ in range(2):
            self.t.run()
            self.assertIn("quincewort", self.t.text("n.rtfd/TXT.rtf"))
            self.assertIn("beside", self.t.text("n.rtfd/list.txt"))

    def test_a_line_break_in_its_name_is_no_text(self):
        name = "a\nb.rtfd"
        self.rtfd(name)
        self.old()
        self.office = lambda copy: (_ for _ in ()).throw(RUN.NotRead("torn"))
        for _ in range(3):
            self.t.run()
            self.assertIn("beside", self.t.text(name + "/list.txt"))
        self.office = plain
        self.rtfd(name, "larkspur by the wall\n")
        self.t.run()
        self.assertEqual(self.t.docs(), {"file:" + name})

    def test_the_runner_does_not_work(self):
        self.t.zip("b.pages/Index.zip", "marrowfat peas\n")
        self.t.write("b.pages/notes.txt", "quincewort in a file in the package, with some more words\n")
        self.old()
        for e in (RUN._about_file("b.pages took over 9 s; it stays as it is"), RUN.NotRead("torn")):
            self.t.reader.raises = {"b.pages": e}
            for _ in range(4):
                self.t.run()
                self.assertIn("quincewort", self.t.text("b.pages/notes.txt"))
        self.t.reader.raises = {}
        self.t.write("b.pages/notes.txt", "quincewort in a file in the package, with some more words, again\n")
        self.t.run()
        self.assertEqual(self.t.docs(), {"file:b.pages"})

    def test_killed_between(self):
        self.rtfd()
        self.old()
        with mock.patch.object(L.removal, "remove", side_effect=KeyboardInterrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.t.run()
        self.assertEqual(self.t.docs(), {"file:n.rtfd/TXT.rtf", "file:n.rtfd/list.txt"})    # neither, or both

    def test_there_and_back(self):
        self.rtfd()
        self.t.run()
        self.old()                                       # an older hayfind, for a while
        self.rtfd("n.rtfd")
        self.t.run()
        self.assertEqual(self.t.docs(), {"file:n.rtfd"})

    def test_read_by_an_older_one_beside_it(self):
        self.rtfd()
        self.t.run()
        self.t.write("n.rtfd/sub/x.txt", "some more words in a file in the package\n")
        self.old(folder=str(self.t.files_root / "n.rtfd/sub"))
        self.assertEqual(self.t.docs(), {"file:n.rtfd", "file:n.rtfd/sub/x.txt"})
        r = self.t.run()                                 # its text is what it was
        self.assertEqual((self.t.docs(), r.get("docs_changed", 0)), ({"file:n.rtfd"}, 0))

    def test_the_package_is_gone(self):
        self.rtfd()
        self.old()
        for f in ("TXT.rtf", "list.txt"):
            os.unlink(str(self.t.files_root / "n.rtfd" / f))
        os.rmdir(str(self.t.files_root / "n.rtfd"))
        self.t.run()
        self.assertEqual(self.t.docs(), set())


class Forgotten(Case):
    def forget(self, path=None, doc_id=None):
        db = self.t.db()
        db.execute("INSERT INTO forgotten(path, doc_id, at) VALUES (?, ?, '2026-01-01T00:00:00Z')", (path, doc_id))
        db.commit()

    def test_with_a_file_in_it(self):
        for name, path, doc_id in (("n.rtfd", "n.rtfd/TXT.rtf", None), ("m.rtfd", None, "file:m.rtfd/TXT.rtf"),
                                   ("Straße.rtfd", "Straße.rtfd/TXT.rtf", None)):
            self.rtfd(name)
        self.old()
        self.forget("n.rtfd/TXT.rtf")
        self.forget("x", "file:m.rtfd/TXT.rtf")
        self.t.run()
        self.assertEqual(self.t.docs(), {"file:Straße.rtfd"})
        self.t.write("n.rtfd/TXT.rtf", "another text by now\n")
        self.t.run()
        self.assertEqual(self.t.docs(), {"file:Straße.rtfd"})

    def test_the_other_way_round(self):
        self.rtfd()
        self.t.run()
        self.forget("n.rtfd")
        self.t.run()
        self.assertEqual(self.t.docs(), set())
        self.old()                                       # and it holds where packages are walked into
        self.assertEqual(self.t.docs(), set())

    def test_a_package_that_is_not_read_whole(self):
        self.t.write("d.textbundle/text.md", "# One\n\nwords of the text in the bundle\n")
        self.t.write("d.textbundle/more.md", "# Two\n\nwords of another text in the bundle\n")
        self.t.run()
        self.forget("d.textbundle/text.md", "file:d.textbundle/text.md")
        self.t.run()
        self.assertEqual(self.t.docs(), {"file:d.textbundle/more.md"})


if __name__ == "__main__":
    unittest.main(verbosity=1)
