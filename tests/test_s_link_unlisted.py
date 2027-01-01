"""test_s_link_unlisted.py: a symlinked file whose target is in a folder the walk may not search or list is skipped,
and its document kept, as the walk keeps that folder's own documents; the re-derive steps say "unavailable" for it,
and judge a linked file by the file itself, not the link; on /usr/bin/python3.

    scripts/run-tests.sh test_s_link_unlisted

What they hold the code to:
  * a link whose target sits in, or below, a folder that can't be searched or listed (mode 000, mode 0311, a
    folder whose entries can't be looked up, or an EPERM refusal in either shape TCC may give it) isn't read: the
    link's path goes into ctx.unlisted with an "unlisted" event, as the walk records that folder, and collect keeps
    the link's document as it was;
  * a dangling link (its target gone) is still dropped, and rederive still says gone for it;
  * rederive says unavailable for each such link, so the re-derive steps keep its text, and for a link whose
    target's own lookup fails for any reason but its being gone, as it says for a plain file;
  * rederive refuses a link into a browser profile before it looks at any folder on the target's way, as the walk
    does: no folder in the profile is opened or listed;
  * rederive takes the target's own lookup after the walk's stops: a link to an evicted target isn't read and is
    unavailable, a link to a target over the size cap isn't made again, and the document it makes carries the
    target's key, as collect stores it.
The EPERM refusal is stood in for in two shapes. As the re-derive probe did ("eperm"): os.lstat and os.open say
EPERM below the folder, os.scandir says it for the folder and below, and the folder's own lookup and open still
answer. And with every lookup answering ("eperm-open"): os.open and os.scandir say EPERM for the folder and below,
so only the open of a folder on a link's way finds it. An evicted target is stood in for by its lookup carrying the
dataless flag. The world is test_s_collect's temp tree with _derived_checks' fake converters (its "PDFs" are plain
text); every file and folder is invented.
"""
from __future__ import annotations

import collections
import contextlib
import errno
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _derived_checks import C, D, events, files_reader, world   # noqa: E402
from hayfind import collect as L                                 # noqa: E402
from hayfind import guard as G                                   # noqa: E402

TEXT = {
    "index.md": "# Index\n\nAn invented files root for the link tests; the access probe reads this file first.\n",
    "locked/p.pdf": "An invented receipt for a pair of garden gloves, size eight, paid in cash.",
    "locked/t1.pdf": "An invented recipe card for a lentil soup with cumin and a squeeze of lemon.",
    "locked/sub/t2.pdf": "An invented letter about a library book returned two weeks late, with a small fine.",
    "plain/t3.pdf": "An invented note about a bicycle bell that rings by itself on cold mornings.",
    "plain/t4.pdf": "An invented card about watering the tomato plants every second evening in summer.",
}
LINKS = {"docs/l1.pdf": "../locked/t1.pdf", "docs/l2.pdf": "../locked/sub/t2.pdf",
         "docs/l3.pdf": "../plain/t3.pdf", "docs/l4.pdf": "../plain/t4.pdf"}
DENIED = ("docs/l1.pdf", "docs/l2.pdf")          # their targets sit in locked/ and one folder below it
CHANGED = "A different invented text, written after the first collect, that no read may bring into the index."
MODES = ("000", "0311", "eperm", "eperm-open")   # the folder's mode, or an EPERM stand-in


def root():
    return Path(str(C.FIRST_ROOT))


def plant(base):
    for rel, text in TEXT.items():
        p = Path(base) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    for rel, target in LINKS.items():
        (Path(base) / rel).parent.mkdir(parents=True, exist_ok=True)
        os.symlink(target, str(Path(base) / rel))


class Eperm(object):
    """TCC's refusal stood in for: below `folder` os.lstat and os.open say EPERM, os.scandir says it for the folder
    and below; the folder's own lookup and open answer, as a protected folder's do from its readable parent."""

    def __init__(self, folder):
        self.folder = os.path.normpath(str(folder))
        self.real = {"lstat": os.lstat, "open": os.open, "scandir": os.scandir}

    def _path(self, p):
        if isinstance(p, int):
            return None
        return os.path.normpath(os.path.abspath(os.fsdecode(os.fspath(p))))

    def below(self, p):
        s = self._path(p)
        return s is not None and s.startswith(self.folder + "/")

    def refuse(self, p):
        raise PermissionError(errno.EPERM, os.strerror(errno.EPERM), os.fsdecode(os.fspath(p)))

    def lstat(self, p, *a, **k):
        if self.below(p) and not k.get("dir_fd"):
            self.refuse(p)
        return self.real["lstat"](p, *a, **k)

    def open(self, p, *a, **k):
        if self.below(p) and not k.get("dir_fd"):
            self.refuse(p)
        return self.real["open"](p, *a, **k)

    def scandir(self, p="."):
        if self.below(p) or self._path(p) == self.folder:
            self.refuse(p)
        return self.real["scandir"](p)

    @contextlib.contextmanager
    def on(self):
        with mock.patch.object(os, "lstat", self.lstat), mock.patch.object(os, "open", self.open), \
                mock.patch.object(os, "scandir", self.scandir):
            yield


class EpermOpen(Eperm):
    """TCC's refusal in its other possible shape: every lookup answers, and os.open and os.scandir say EPERM for
    `folder` and below, so a folder's contents are refused and its items' details are not."""

    def lstat(self, p, *a, **k):
        return self.real["lstat"](p, *a, **k)

    def open(self, p, *a, **k):
        if (self.below(p) or self._path(p) == self.folder) and not k.get("dir_fd"):
            self.refuse(p)
        return self.real["open"](p, *a, **k)


@contextlib.contextmanager
def denied(folder, mode):
    """`folder` can't be searched or listed while in hand: chmod 000 (neither), 0311 (searched, not listed), 0444
    (listed, nothing in it looked up), or an EPERM stand-in."""
    folder = str(folder)
    if mode in ("eperm", "eperm-open"):
        with (Eperm if mode == "eperm" else EpermOpen)(folder).on():
            yield
        return
    os.chmod(folder, {"000": 0, "0311": 0o311, "0444": 0o444}[mode])
    try:
        yield
    finally:
        os.chmod(folder, 0o700)


class Dataless(object):
    """os.lstat gives `paths` the dataless flag, as a cloud placeholder's lookup does."""

    def __init__(self, paths):
        self.paths = {os.path.normpath(str(p)) for p in paths}
        self.real = os.lstat

    def lstat(self, p, *a, **k):
        st = self.real(p, *a, **k)
        if not isinstance(p, int) and os.path.normpath(os.fsdecode(os.fspath(p))) in self.paths:
            return _Flagged(st)
        return st

    def on(self):
        return mock.patch.object(os, "lstat", self.lstat)


class _Flagged(object):
    def __init__(self, st):
        self._st = st

    def __getattr__(self, a):
        if a == "st_flags":
            return self._st.st_flags | C.SF_DATALESS
        return getattr(self._st, a)


def walk(base, **kw):
    ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(base))
    logged = []
    with mock.patch.object(C, "log_event", lambda kind, **f: logged.append((kind, f.get("path")))):
        found = {os.path.relpath(p, base): st for p, st in G.walk(base, ctx, skip_dirs=files_reader.SKIP_DIRS,
                                                                   want=files_reader._want)}
    return found, ctx, logged


# ====================================================================== the walk

class TestTheWalk(unittest.TestCase):
    def setUp(self):
        self.base = os.path.realpath(tempfile.mkdtemp(prefix="hf-lu-walk-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.base, True)
        plant(self.base)
        os.unlink(os.path.join(self.base, "plain/t3.pdf"))          # docs/l3.pdf dangles

    def test_a_link_into_a_folder_it_may_not_search_or_list_is_kept_unlisted(self):
        for mode in MODES + ("0444",):
            with self.subTest(mode=mode):
                with denied(os.path.join(self.base, "locked"), mode):
                    found, ctx, logged = walk(self.base)
                for rel in DENIED:
                    self.assertNotIn(rel, found)
                    self.assertIn(rel, ctx.unlisted)
                    self.assertIn(("unlisted", rel), logged)
                self.assertIn("docs/l4.pdf", found)                  # a link the walk reads is still read
                self.assertEqual(ctx.evicted_dirs, set())

    def test_the_walks_count_of_unlisted_folders_is_its_own(self):
        for mode in MODES:
            with self.subTest(mode=mode):
                with denied(os.path.join(self.base, "locked"), mode):
                    _found, ctx, _logged = walk(self.base)
                self.assertEqual(ctx.stats["unlisted_dirs"], 1)      # locked/, met by the walk itself
                self.assertIn("locked", ctx.unlisted)

    def test_a_dangling_link_is_still_dropped_quietly(self):
        for mode in (None,) + MODES:
            with self.subTest(mode=mode):
                with (denied(os.path.join(self.base, "locked"), mode) if mode else contextlib.ExitStack()):
                    found, ctx, logged = walk(self.base)
                self.assertNotIn("docs/l3.pdf", found)
                self.assertNotIn("docs/l3.pdf", ctx.unlisted)
                self.assertNotIn("docs/l3.pdf", ctx.evicted_dirs)
                self.assertEqual([e for e in logged if e[1] == "docs/l3.pdf"], [])

    def test_without_a_denial_every_link_with_a_target_is_read(self):
        found, ctx, logged = walk(self.base)
        for rel in ("docs/l1.pdf", "docs/l2.pdf", "docs/l4.pdf"):
            self.assertIn(rel, found)
        self.assertEqual((ctx.unlisted, ctx.evicted_dirs, logged), (set(), set(), []))

    def test_link_target_stop_names_the_stop(self):
        rroot, rdev = self.base, os.lstat(self.base).st_dev
        target = os.path.join(self.base, "locked", "sub", "t2.pdf")
        for mode in MODES:
            with self.subTest(mode=mode):
                with denied(os.path.join(self.base, "locked"), mode):
                    self.assertEqual(G.link_target_stop(target, rroot, rdev), "unlisted")
        self.assertIsNone(G.link_target_stop(target, rroot, rdev))
        gone = os.path.join(self.base, "nowhere", "at", "all.pdf")
        self.assertEqual(G.link_target_stop(gone, rroot, rdev), "missing")    # ENOENT stays missing
        through_a_file = os.path.join(self.base, "plain", "t4.pdf", "x.pdf")
        self.assertEqual(G.link_target_stop(through_a_file, rroot, rdev), "missing")  # ENOTDIR: no folder there

    def test_a_folder_whose_open_fails_stops_the_link_by_its_error(self):
        # The folder's lookup answered, and its open then fails: gone or no folder since the lookup is "missing"
        # (the target is gone with it, as a lookup failing so says), EDEADLK "evicted", anything else "unlisted".
        rroot, rdev = self.base, os.lstat(self.base).st_dev
        folder = os.path.join(self.base, "locked")
        target = os.path.join(folder, "sub", "t2.pdf")
        real_open = os.open
        for code, stop in ((errno.ENOENT, "missing"), (errno.ENOTDIR, "missing"), (errno.EDEADLK, "evicted"),
                           (errno.EACCES, "unlisted"), (errno.EPERM, "unlisted"), (errno.ELOOP, "unlisted"),
                           (errno.EIO, "unlisted")):
            def failing(p, flags, *a, code=code, **k):
                if not isinstance(p, int) and os.path.normpath(os.fsdecode(os.fspath(p))) == folder:
                    raise OSError(code, os.strerror(code), p)
                return real_open(p, flags, *a, **k)
            with self.subTest(errno=errno.errorcode[code]):
                with mock.patch.object(os, "open", failing):
                    self.assertEqual(G.link_target_stop(target, rroot, rdev), stop)


# ====================================================================== collect

class TestCollect(unittest.TestCase):
    def run_mode(self, mode):
        with world() as t:
            plant(root())
            res = t.collect(["file"])
            self.assertTrue(res["ok"], res)
            for rel in DENIED + ("docs/l3.pdf", "docs/l4.pdf", "locked/p.pdf"):
                self.assertIn("file:" + rel, t.docs("file"))
            before = {rel: t.texts("file:" + rel) for rel in DENIED}
            for rel in ("locked/t1.pdf", "locked/sub/t2.pdf"):
                (root() / rel).write_text(CHANGED)                   # a read now would change the indexed text
            os.unlink(str(root() / "plain/t3.pdf"))                  # docs/l3.pdf dangles
            n = len(events("unlisted"))
            with denied(root() / "locked", mode):
                res = t.collect(["file"])
            self.assertTrue(res["ok"], res)
            docs = t.docs("file")
            for rel in DENIED:
                self.assertIn("file:" + rel, docs)
                self.assertEqual(t.texts("file:" + rel), before[rel])          # kept as it was: not read
                self.assertEqual(t.doc("file:" + rel)["state"], "live")
            self.assertNotIn("file:docs/l3.pdf", docs)                         # a dangling link is still dropped
            self.assertNotIn("file:plain/t3.pdf", docs)
            self.assertIn("file:docs/l4.pdf", docs)
            self.assertEqual(res.get("docs_deleted"), 2)
            self.assertEqual(res.get("docs_kept_unlisted"), 5)    # locked/'s three, and the two links into it
            logged = [e.get("path") or e["doc"] for e in events("unlisted")[n:]]      # a folder has its name, a link a mark
            self.assertEqual(sorted(logged), sorted([C.mark_of("file:docs/l1.pdf"), C.mark_of("file:docs/l2.pdf"),
                                                     "locked"]))

    def test_the_links_document_is_kept_and_not_read(self):
        for mode in MODES:
            with self.subTest(mode=mode):
                self.run_mode(mode)

    def test_the_unlisted_alert_counts_the_folder_and_not_the_links_into_it(self):
        def streak(t):
            return json.loads(t.q("SELECT value FROM meta WHERE key='unlisted_streak'")[0][0])

        for mode in MODES:
            with self.subTest(mode=mode):
                sent = []
                with world() as t, mock.patch.object(L, "_alert", lambda kind, subject, body: sent.append(
                        (kind, subject))):
                    plant(root())
                    self.assertTrue(t.collect(["file"])["ok"])
                    n = len(events("unlisted-streak"))
                    with denied(root() / "locked", mode):
                        for i in range(3):
                            res = t.collect(["file"])
                            self.assertEqual(res.get("docs_kept_unlisted"), 5)      # the links' documents too
                            self.assertEqual(streak(t), {"file:locked": i + 1})
                    self.assertEqual(sent, [("unlisted", "collect can't list 1 folder(s)")])
                    self.assertEqual([e["folders"] for e in events("unlisted-streak")[n:]], [["file:locked"]])
                    for rel in DENIED:
                        self.assertEqual(t.doc("file:" + rel)["state"], "live")

    def test_a_link_into_another_volume_adds_no_folder_either(self):
        real_stop = G.link_target_stop

        def stop(real, *a, **k):
            return "other-volume" if "/plain/" in real else real_stop(real, *a, **k)

        with world() as t:
            plant(root())
            self.assertTrue(t.collect(["file"])["ok"])
            with mock.patch.object(G, "link_target_stop", stop):
                for _ in range(3):
                    res = t.collect(["file"])
                    self.assertEqual(res.get("docs_kept_unlisted"), 2)              # docs/l3.pdf and docs/l4.pdf
            self.assertEqual(json.loads(t.q("SELECT value FROM meta WHERE key='unlisted_streak'")[0][0]), {})
            self.assertNotIn("unlisted", t.alerts)

    def test_a_later_roots_links_into_an_unlisted_folder_add_no_folder_either(self):
        def streak(t):
            return json.loads(t.q("SELECT value FROM meta WHERE key='unlisted_streak'")[0][0])

        for mode in MODES:
            with self.subTest(mode=mode):
                sent = []
                with world() as t, mock.patch.object(L, "_alert", lambda kind, subject, body: sent.append(
                        (kind, subject))):
                    two = t.dir / "two"
                    plant(root())
                    plant(two)
                    roots = [root(), two]
                    later = os.path.normpath(os.path.abspath(str(two)))   # a later root's documents are absolute
                    with mock.patch.object(C, "ROOT_PATHS", tuple(roots)), mock.patch.dict(C.ROOTS, {"file": roots}):
                        self.assertTrue(t.collect(["file"])["ok"])
                        n = len(events("unlisted-streak"))
                        with denied(two / "locked", mode):
                            for i in range(3):
                                res = t.collect(["file"])
                                self.assertEqual(res.get("docs_kept_unlisted"), 5)  # the links' documents too
                                self.assertEqual(streak(t), {"file:" + os.path.join(later, "locked"): i + 1})
                        self.assertEqual(sent, [("unlisted", "collect can't list 1 folder(s)")])
                        self.assertEqual([e["folders"] for e in events("unlisted-streak")[n:]],
                                         [["file:" + os.path.join(later, "locked")]])
                        for rel in DENIED:
                            self.assertEqual(t.doc("file:" + os.path.join(later, rel))["state"], "live")


# ====================================================================== rederive

class TestRederive(unittest.TestCase):
    def setUp(self):
        self.staging = tempfile.mkdtemp(prefix="hf-lu-staging-", dir="/tmp")
        self.addCleanup(shutil.rmtree, self.staging, True)

    def make(self, rel):
        return D._make_one(files_reader.rederive, "pdf", "file:" + rel, self.staging)[0]

    def test_a_link_into_a_folder_it_may_not_search_or_list_is_unavailable(self):
        with world():
            plant(root())
            for mode in MODES:
                with self.subTest(mode=mode):
                    with denied(root() / "locked", mode):
                        for rel in DENIED:
                            with self.assertRaises(D.Unavailable):
                                files_reader.rederive("file:" + rel, self.staging)
                            made = D._make_one(files_reader.rederive, "pdf", "file:" + rel, self.staging)
                            self.assertEqual(made[:2], ("unavailable", None))
                            self.assertTrue(made[2])                           # the reason apply() logs
                        self.assertEqual(self.make("docs/l4.pdf"), "made")
            for rel in DENIED:
                self.assertEqual(self.make(rel), "made")                       # once readable again

    def test_a_dangling_link_is_still_gone(self):
        with world():
            plant(root())
            os.unlink(str(root() / "plain/t3.pdf"))
            self.assertIsNone(files_reader.rederive("file:docs/l3.pdf", self.staging))
            self.assertEqual(self.make("docs/l3.pdf"), "gone")

    def test_a_link_whose_targets_own_lookup_fails_otherwise_is_unavailable(self):
        # An I/O error or a timeout on the target's own lookup isn't the target being gone: rederive says
        # unavailable, as it does for a plain file whose lookup fails so, and the re-derive steps keep the text.
        with world():
            plant(root())
            target = str(root() / "plain/t4.pdf")
            failing_paths = {os.path.realpath(target), os.path.normpath(target)}     # as linked, and as listed
            real_lstat = os.lstat
            for code in (errno.EIO, errno.ETIMEDOUT):
                def failing(p, *a, code=code, **k):
                    if not isinstance(p, int) and os.path.normpath(os.fsdecode(os.fspath(p))) in failing_paths:
                        raise OSError(code, os.strerror(code), p)
                    return real_lstat(p, *a, **k)
                with self.subTest(errno=errno.errorcode[code]):
                    with mock.patch.object(os, "lstat", failing):
                        with self.assertRaises(D.Unavailable):
                            files_reader.rederive("file:docs/l4.pdf", self.staging)
                        self.assertEqual(self.make("docs/l4.pdf"), "unavailable")
                        self.assertEqual(self.make("plain/t4.pdf"), "unavailable")     # as for the plain file
            self.assertEqual(self.make("docs/l4.pdf"), "made")                        # once it answers again

    def test_a_link_into_a_browser_profile_opens_no_folder(self):
        # The walk refuses such a link before it looks at the target's way (refuse_deep); rederive does too, so no
        # folder in the profile is opened or listed.
        with world():
            base = str(root())
            plant(base)
            for rel, text in (("prof/Local State", "{}\n"), ("prof/sub/p.pdf", TEXT["plain/t4.pdf"])):
                p = Path(base) / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text(text)
            os.symlink("../prof/sub/p.pdf", os.path.join(base, "docs", "lp.pdf"))
            refused = []
            ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(base))
            found = [os.path.relpath(p, base) for p, _st in G.walk(
                base, ctx, skip_dirs=files_reader.SKIP_DIRS, want=files_reader._want,
                on_refuse=lambda rel, why: refused.append(rel))]
            self.assertNotIn("docs/lp.pdf", found)
            self.assertIn("docs/lp.pdf", refused)                                    # the walk refuses it
            prof = {os.path.normpath(os.path.join(base, "prof")), os.path.realpath(os.path.join(base, "prof"))}
            touched = []
            real_open, real_scandir = os.open, os.scandir

            def inside(p):
                s = None if isinstance(p, int) else os.path.normpath(os.fsdecode(os.fspath(p)))
                return s is not None and any(s == x or s.startswith(x + "/") for x in prof)

            def spy_open(p, *a, **k):
                if inside(p):
                    touched.append(("open", os.fsdecode(os.fspath(p))))
                return real_open(p, *a, **k)

            def spy_scandir(p="."):
                if inside(p):
                    touched.append(("scandir", os.fsdecode(os.fspath(p))))
                return real_scandir(p)
            with mock.patch.object(os, "open", spy_open), mock.patch.object(os, "scandir", spy_scandir):
                self.assertIsNone(files_reader.rederive("file:docs/lp.pdf", self.staging))
                self.assertEqual(self.make("docs/lp.pdf"), "gone")
            self.assertEqual(touched, [])

    def test_a_link_to_an_evicted_target_is_not_read(self):
        with world():
            plant(root())
            target = os.path.realpath(str(root() / "plain/t4.pdf"))
            with Dataless([target]).on():
                found, _ctx, _logged = walk(str(root()))
                self.assertTrue(C.is_dataless(found["docs/l4.pdf"]))         # the walk yields it as evicted
                with mock.patch.object(files_reader, "read_doc", wraps=files_reader.read_doc) as read:
                    with self.assertRaises(D.Unavailable):
                        files_reader.rederive("file:docs/l4.pdf", self.staging)
                self.assertEqual(read.call_count, 0)

    def test_a_link_to_a_target_over_the_size_cap_is_not_made_again(self):
        with world():
            plant(root())
            size = os.stat(str(root() / "plain/t4.pdf")).st_size
            self.assertGreater(size, 40)
            self.assertLess(os.lstat(str(root() / "docs/l4.pdf")).st_size, 40)
            with mock.patch.object(files_reader, "MAX_BINARY_BYTES", 40):
                found, _ctx, _logged = walk(str(root()))
                self.assertTrue(files_reader._too_big("pdf", found["docs/l4.pdf"].st_size))   # scan skips it
                with mock.patch.object(files_reader, "read_doc", wraps=files_reader.read_doc) as read:
                    self.assertIsNone(files_reader.rederive("file:docs/l4.pdf", self.staging))
                self.assertEqual(read.call_count, 0)

    def test_the_document_made_again_carries_the_targets_key(self):
        with world() as t:
            plant(root())
            t.collect(["file"])
            st = os.stat(str(root() / "plain/t4.pdf"))
            doc = files_reader.rederive("file:docs/l4.pdf", self.staging)
            self.assertEqual(doc.source_key, "%d:%d" % (st.st_mtime_ns, st.st_size))
            self.assertEqual(doc.source_key, t.doc("file:docs/l4.pdf")["source_key"])    # as collect stored it
            self.assertEqual(doc.date, t.doc("file:docs/l4.pdf")["date"])


if __name__ == "__main__":
    unittest.main()
