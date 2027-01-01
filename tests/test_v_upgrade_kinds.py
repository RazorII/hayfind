"""test_v_upgrade_kinds.py: files of kinds an older version has no reader for, in its index on the way to this version
and back to it.

    HAYFIND_TEST_OLD_WHEEL=…/hayfind-0.1.6-py3-none-any.whl HAYFIND_TEST_WHEEL_017=…/hayfind-0.1.7-py3-none-any.whl \\
        scripts/run-tests.sh test_v_upgrade_kinds

KINDS is the list: a kind that comes later gets a line there. For each older version, on _upgrade_harness.World (the
real wheel, installed as setup does it): its own first index, this version over it, back, and this version again. To the
older one the files of these kinds are documents whose file is gone. Here they are more than one run may delete, so it
deletes nothing, not even a document whose file really is gone, until WAY_BACK ran once. Without a wheel its class skips.
"""
from __future__ import annotations

import fcntl
import hashlib
import os
import shutil
import unittest
from pathlib import Path

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_v_upgrade_kinds")

import _upgrade_harness as H   # noqa: E402
from _decks import Slide, odp, pptx   # noqa: E402
from _old_office import ppt, xls   # noqa: E402
from _saved_files import emlx, mail, webarchive   # noqa: E402
from _sheet_files import Sheet, ods, xlsx   # noqa: E402

MANY = {".rtfd": 25}     # more than one run may delete; of every other kind there are two
BUSY = "collect: already running"
WAY_BACK = ("collect", "--source", "file", "--allow-deletes")
WHEELS = {              # version: (the variable that names its wheel, the wheel's SHA-256)
    "0.1.6": (H.OLD_WHEEL_VAR, H.OLD_WHEEL_SHA256),
    "0.1.7": ("HAYFIND_TEST_WHEEL_017", "fd099401af3e4556609108debf108ce07da4f310b4cdb2f07003411ff0f26aed"),
}


def said(word):
    return "The %s jar stands on the top shelf." % word


def table(word):
    return [["Jar", "Where"], [word, said(word)]]


def slides(word):
    return [Slide("Jars", [said(word)])]


def rtfd(path, word):
    os.mkdir(path)
    Path(path, "TXT.rtf").write_text(r"{\rtf1\ansi %s}" % said(word))


def raw(make):
    return lambda path, word: Path(path).write_bytes(make(word))


KINDS = {               # the ending: write(path, word) makes a file, or a package, that says the word
    ".xlsx": lambda p, word: xlsx(p, [Sheet("Jars", table(word))]),
    ".ods": lambda p, word: ods(p, [Sheet("Jars", table(word))]),
    ".xls": lambda p, word: xls(p, [Sheet("Jars", table(word))]),
    ".csv": raw(lambda word: "\n".join(",".join(r) for r in table(word)).encode()),
    ".pptx": lambda p, word: pptx(p, slides(word)),
    ".odp": lambda p, word: odp(p, slides(word)),
    ".ppt": lambda p, word: ppt(p, slides(word)),
    ".rtfd": rtfd,
    ".emlx": raw(lambda word: emlx(mail(said(word)))),
    ".webarchive": raw(lambda word: webarchive("<p>%s</p>" % said(word))),
}
INSIDE = {".rtfd": "/TXT.rtf"}      # an older version reads this file of the package, under a name of its own


def word(ending, n):
    """A word only this file says."""
    d = hashlib.sha256(("%s %d" % (ending, n)).encode()).digest()
    return "".join("bdfgklmnprstvz"[a % 14] + "aeiou"[b % 5] for a, b in zip(d[:5], d[5:10]))


class Kinds(object):
    version = None
    reads_inside = False             # whether it reads a file inside a package that was forgotten as a whole

    @classmethod
    def setUpClass(cls):
        var, sha = WHEELS[cls.version]
        wheel = os.environ.get(var)
        if not wheel:
            if os.environ.get(H.STRICT_VAR) == "1":
                raise AssertionError("%s names no %s wheel" % (var, cls.version))
            raise unittest.SkipTest("%s names no %s wheel" % (var, cls.version))
        cls.w = w = H.World(H.check_wheel(wheel, var, cls.version, sha), cls.version)
        cls.addClassCleanup(w.close)
        w.empty()
        cls.docs = w.home / H.KITCHEN
        w.old.setup("--root", str(cls.docs))
        cls.read(w.old, "--all")
        cls.plain = cls.texts()                          # what both versions read, before the first file of these kinds
        cls.files, cls.inside = {}, {}                   # {the id: its word}, as this version and as the older one names it
        for ending, write in KINDS.items():
            for n in range(MANY.get(ending, 2)):
                name = "%s-%d%s" % (ending[1:], n, ending)
                write(str(cls.docs / name), word(ending, n))
                cls.files["file:" + name] = word(ending, n)
                if ending in INSIDE:
                    cls.inside["file:" + name + INSIDE[ending]] = word(ending, n)
        cls.read(w.old)
        w.save("old")
        w.new.setup("--load", "all")
        cls.up, cls.embedded = cls.read(w.new)
        w.save("new")

    @staticmethod
    def read(side, how="--incremental"):
        """What a collect says it did, and how many texts the embed after it took."""
        did = side.collect(how), side.embed()
        side.stop()
        return did

    @classmethod
    def texts(cls):
        return {i: cls.w.chunks(i) for i in cls.w.ids()}

    def at(self, state):
        self.w.restore(state)
        self.addCleanup(self.w.end_server)

    def back(self):
        self.w.old.setup("--load", "all")

    def holds(self, *parts):
        """The index holds the documents of `parts`, and each of them says what it should."""
        want = {}
        for part in parts:
            want.update(part)
        now = self.texts()
        self.assertEqual(sorted(now), sorted(want))
        for i, w_ in want.items():
            if isinstance(w_, str):
                self.assertIn(w_, " ".join(now[i]), i)
            else:
                self.assertEqual(now[i], w_, i)

    def one_of_each(self):
        return {os.path.splitext(i)[1]: (i, w_) for i, w_ in self.files.items()}.values()

    def test_the_upgrade_reads_them_and_nothing_else_again(self):
        self.at("old")
        self.holds(self.plain, self.inside)              # all the older version has a reader for
        self.at("new")
        self.holds(self.plain, self.files)
        self.assertEqual(self.up["docs_changed"], len(self.files))
        self.assertNotIn("deletes_refused_cap", self.up)
        self.assertLessEqual(self.embedded, len(self.files))
        for i, w_ in self.one_of_each():
            self.assertIn(i, self.w.new.finds(w_, "--exact"))

    def test_a_deletion_in_the_same_run_goes_through(self):
        self.at("old")
        os.unlink(str(self.docs / "kettle.md"))
        self.w.new.setup("--load", "all")
        self.read(self.w.new)
        self.holds({i: x for i, x in self.plain.items() if i != "file:kettle.md"}, self.files)

    def test_back_one_command_ends_what_holds_its_deletes(self):
        self.at("new")
        self.back()
        os.unlink(str(self.docs / "kettle.md"))
        for _run in range(2):                            # as every run of its index job would
            did, _n = self.read(self.w.old)
            self.assertEqual(did["deletes_refused_cap"], len(self.files) + 1)
        self.holds(self.plain, self.files, self.inside)  # the deleted one too
        self.w.old.cli(*WAY_BACK).ok()
        left = {i: x for i, x in self.plain.items() if i != "file:kettle.md"}
        self.holds(left, self.inside)
        did, texts = self.read(self.w.old)
        self.assertNotIn("deletes_refused_cap", did)
        self.assertEqual(texts, 0)
        for i, w_ in self.one_of_each():
            self.assertNotIn(i, self.w.old.finds(w_, "--exact"))
        self.w.old.stop()
        self.w.new.setup("--load", "all")                # and forward again
        did, _n = self.read(self.w.new)
        self.assertNotIn("deletes_refused_cap", did)
        self.holds(left, self.files)

    def test_back_the_command_takes_out_what_was_held_back_too(self):
        """What docs/upgrading.md says of it: beside the files of these kinds go the notes that were deleted, moved and
        left out since, each more than a run may delete, and nothing else. While another run is going, it takes out
        nothing and says why."""
        self.at("new")
        ids = {}
        for folder in ("deleted", "moved", "left", "stays"):
            os.mkdir(str(self.docs / folder))
            for n in range(22):
                raw(lambda word: ("# Jar\n\n%s\n" % said(word)).encode())(
                    str(self.docs / folder / ("%d.md" % n)), word(folder, n))
                ids["file:%s/%d.md" % (folder, n)] = word(folder, n)
        self.read(self.w.new)
        self.holds(self.plain, self.files, ids)
        self.back()
        shutil.rmtree(str(self.docs / "deleted"))
        os.rename(str(self.docs / "moved"), str(self.docs / "there"))
        (self.docs / "left" / ".hayfind-ignore").write_text("")
        there = {i.replace("moved/", "there/"): x for i, x in ids.items() if "moved/" in i}
        self.read(self.w.old)
        self.holds(self.plain, self.files, ids, there, self.inside)
        with open(str(self.w.state / "run" / "collect.lock"), "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            r = self.w.old.cli(*WAY_BACK).ok()
        self.assertIn(BUSY, r.err)
        self.holds(self.plain, self.files, ids, there, self.inside)
        self.w.old.cli(*WAY_BACK).ok()
        self.holds(self.plain, there, {i: x for i, x in ids.items() if "stays/" in i}, self.inside)
        going_back = Path(H.UPGRADING).read_text().split("\n## Going back\n", 1)[1]
        self.assertEqual(going_back.count("If it answers `%s`" % BUSY), 2)           # once for each older version

    def test_what_was_forgotten_stays_so_on_the_way_back(self):
        self.at("new")
        for i, _w in self.one_of_each():
            self.w.new.asks("forget", i, "--json").ok()
        self.w.new.stop()
        self.back()
        self.w.old.cli(*WAY_BACK).ok()
        back = [i for _i, w_ in self.one_of_each() for i in self.saying(w_)]
        self.assertEqual([i for i in back if not (self.reads_inside and i in self.inside)], [])
        self.assertEqual(bool(back), self.reads_inside)

    def saying(self, w_):
        return [i for (i,) in self.w.rows("SELECT doc_id FROM chunks WHERE text LIKE ?", ("%" + w_ + "%",))]

    def test_what_was_forgotten_before_stays_so_after_the_upgrade(self):
        for i, w_ in list(self.inside.items())[:1]:
            self.at("old")
            self.w.old.asks("forget", i, "--json").ok()
            self.w.old.stop()
            self.w.new.setup("--load", "all")
            self.read(self.w.new)
            self.assertEqual(self.saying(w_), [])
            said_by = [p.name for p in self.w.state.rglob("*") if p.is_file() and w_.encode() in p.read_bytes()]
            self.assertEqual(said_by, [])


class From016(Kinds, unittest.TestCase):
    version = "0.1.6"
    reads_inside = True


class From017(Kinds, unittest.TestCase):
    version = "0.1.7"


if __name__ == "__main__":
    unittest.main()
