"""test_s_put_aside.py: one new or changed document the secret scan can't finish is put aside, and the run goes on.

Every file is invented. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import os
import pathlib
import unittest
from unittest import mock

import _kinds_tree as T
from hayfind import overview as O
from hayfind import removal as R
from test_s_collect import C, L, X, fts_hits

THAI = chr(0xE01)


def cell(mb):
    return THAI * int(mb * 1024 * 1024 / 3)


class Aside(unittest.TestCase):
    def test_a_note_beside_a_cell_of_4_mb(self):
        with T.Tree() as t:
            t.write("a/one.md", "# One\n\nThe quincewort bed gets its compost in the first week of March, as every year.\n")
            t.zip("a/two.xlsx", "Name | Remark\nBed | " + cell(4.2))
            t.write("b/three.md", "# Three\n\nThe larkspur seeds are in the tin on the second shelf of the shed.\n")
            r = t.run()
            self.assertTrue(r["ok"], r)
            self.assertEqual((r["put_aside"], t.docs("file")), (1, {"file:a/one.md", "file:a/two.xlsx", "file:b/three.md"}))
            self.assertEqual(t.text("a/two.xlsx"), "File: a/two.xlsx")     # found by its name
            self.assertEqual((fts_hits(t, "quincewort"), fts_hits(t, "larkspur")), (1, 1))
            r = t.run()                                  # nothing holds it up, and nothing marks it as done
            self.assertEqual((r["put_aside"], t.reader.calls), (1, ["two.xlsx"]))
            t.zip("a/two.xlsx", "Name | Remark\nBed | the rowanberry corner")
            r = t.run()
            self.assertEqual((r.get("put_aside", 0), fts_hits(t, "rowanberry")), (0, 1))

    def test_what_the_index_held_stays(self):
        with T.Tree() as t:
            t.zip("two.xlsx", "Name | Remark\nBed | the rowanberry corner")
            t.write("one.md", "# One\n\nThe quincewort bed gets its compost in the first week of March, as every year.\n")
            t.run()
            t.zip("two.xlsx", "Name | Remark\nBed | " + cell(4.2))
            t.write("one.md", "# One\n\nThe larkspur bed gets its compost in the first week of March, as every year.\n")
            for _ in range(2):
                r = t.run()
                self.assertEqual((r["put_aside"], r.get("docs_deleted", 0)), (1, 0))
                self.assertEqual((fts_hits(t, "rowanberry"), fts_hits(t, "larkspur"), fts_hits(t, "quincewort")), (1, 1, 0))
            self.assertEqual(len(t.reader.calls), 1)

    def test_no_gitleaks(self):
        """Alone or beside others: a scan that doesn't work at all ends the run, and nothing is stored."""
        for files in (1, 5):
            with self.subTest(files=files), T.Tree() as t:
                for i in range(files):
                    t.zip("%d.xlsx" % i, "Name | Remark\nBed | the rowanberry corner")
                with mock.patch.object(X, "SCANNER", X.scanner.Scanner(X.SCANNER.name, str(t.dir / "none"))):
                    with self.assertRaises(X.SecretScanError):
                        t.run()
                self.assertEqual((t.q("SELECT count(*) FROM documents"), t.q("SELECT ok FROM runs")), ([(0,)], [(0,)]))


class Doc(object):
    def __init__(self, n):
        self.doc_id = "file:%d.md" % n


class Halves(unittest.TestCase):
    """_Left.scan with a stand-in for the scan: `bad` are the documents it can't finish."""

    def scan(self, n, bad, unchanged=(), words=lambda: None, stop=lambda: False, lost=None):
        ctx = L.CollectCtx(full=False, known={}, stats={}, staging=None)
        left, done, calls = L._Left(ctx, None, stop), [], []
        docs = [Doc(i) for i in range(n)]

        def scan(some):
            calls.append([int(d.doc_id[5:-3]) for d in some])
            if lost:
                left.spent += lost
            if any(i in bad for i in calls[-1]):
                raise X.SecretScanError("invented")
            done.extend(calls[-1])
        with mock.patch.object(X, "scan_and_redact", lambda *a, **k: words()):
            left.scan(docs, {"file:%d.md" % i for i in unchanged}, scan)
            left.settle()
        self.left = left
        return sorted(done), sorted(int(d[5:-3]) for d in left.aside), calls

    def test_down_to_the_one(self):
        done, aside, calls = self.scan(16, {5})
        self.assertEqual((done, aside), ([i for i in range(16) if i != 5], [5]))
        self.assertLessEqual(len(calls), 9)
        self.assertEqual(self.left.alone, self.left.aside)

    def test_beside_unchanged_ones(self):
        """The new ones alone work: it's an unchanged one that is left, and the other way round."""
        done, aside, _ = self.scan(6, {1}, unchanged={0, 1, 2})
        self.assertEqual((done, aside, self.left.ids), ([0, 2, 3, 4, 5], [], {"file:1.md"}))
        done, aside, _ = self.scan(6, {4}, unchanged={0, 1, 2})
        self.assertEqual((done, aside, self.left.ids), ([0, 1, 2, 3, 5], [4], set()))

    def test_gitleaks_gone_half_way(self):
        left = iter([True, True])

        def words():
            if not next(left, False):
                raise X.SecretScanError("gone")
        with self.assertRaises(X.SecretScanError):
            self.scan(16, {5}, words=words)

    def test_the_run_ends(self):
        """What is left when the run has to stop waits, and isn't told as something the scan can't finish."""
        done, aside, calls = self.scan(8, {5}, stop=lambda: True)
        self.assertEqual((done, aside, len(calls), self.left.alone), ([], list(range(8)), 1, set()))

    def test_some_are_found_in_every_run(self):
        """More bad ones than a run has time for: the second half of the time goes to the shortest parts."""
        done, aside, _ = self.scan(1024, set(range(1024)), lost=5)
        self.assertEqual((done, len(aside)), ([], 1024))
        self.assertGreater(len(self.left.alone), 20)

    def test_after_long_enough(self):
        done, aside, calls = self.scan(16, {5}, lost=L._Left.LOST_S)
        self.assertEqual((done, aside, len(calls)), ([], list(range(16)), 1))
        done, aside, calls = self.scan(16, {5}, lost=L._Left.LOST_S / 5)
        self.assertEqual((done, aside, len(calls)), ([0, 1, 2, 3] + list(range(8, 16)), [4, 5, 6, 7], 5))
        self.assertEqual(self.left.alone, set())         # it wasn't found out which one it is


def note(i, words):
    return "# Bed %d\n\nThe %s corner gets its compost in the first week of March, as every year.\n" % (i, words)


class Hanging(unittest.TestCase):
    """gitleaks hangs over a text with "quincewort" in it, until its time is up. The clock is a stand-in."""

    def setUp(self):
        self.t = T.Tree()
        self.t.__enter__()
        self.addCleanup(self.t.__exit__, None, None, None)
        self.now, self.limits, self.broken, self.version = 0.0, [], False, X.SCANNER.measured
        self.hangs, self.slow = b"quincewort", 0         # `slow`: how long two plain words take
        self.needs = 0                                   # and how long anything does, those words as well
        real, clock = X._run_scanner, L.time.monotonic

        def run(work, in_dir, canary=None, timeout=None):
            if self.broken:
                raise X.SecretScanError("gone")
            self.now += min(self.needs, timeout)
            if self.needs > timeout:
                raise X.SecretScanError("no answer in %d s" % timeout)
            for top, _dirs, names in os.walk(in_dir):
                for n in names:
                    data = pathlib.Path(top, n).read_bytes()
                    if b"plain words" in data:
                        self.now += self.slow
                    if self.hangs in data:
                        self.limits.append(timeout)
                        self.now += timeout
                        raise X.SecretScanError("no answer in %d s" % timeout)
            return real(work, in_dir, canary, timeout)
        clocked = mock.Mock(wraps=L.time)
        clocked.monotonic = lambda: self.now + clock() / 1e6
        for p in (mock.patch.object(X, "_run_scanner", run), mock.patch.object(L, "time", clocked),
                  mock.patch.object(X.scanner.Scanner, "version", lambda s, env: self.version)):
            p.start()
            self.addCleanup(p.stop)

    def run_(self, **kw):
        self.now, self.limits = 0.0, []
        return self.t.run(**kw)

    def counts(self):
        return [r[1] for r in self.aside().values()]

    def many(self, good, bad):
        for i in range(good + bad):
            self.t.write("a/%04d.md" % i, note(i, "quincewort" if i % ((good + bad) // bad) == 7 else "larkspur"))

    def aside(self):
        return json.loads((self.t.q("SELECT value FROM meta WHERE key='scan_aside'") or [("{}",)])[0][0])

    def test_ten_among_many(self):
        """The good ones are in after one run, nearly all, and the bad ones cost little, and nothing after a while."""
        self.many(990, 10)
        took, good = [], []
        for _ in range(6):
            r = self.run_()
            self.assertTrue(r["ok"])
            took.append(self.now)
            good.append(fts_hits(self.t, "larkspur"))
        self.assertEqual(good, [990] * 6)
        self.assertLess(took[0], 1.1 * L._Left.LOST_S)
        self.assertLess(max(took[1:]), 0.5 * L._Left.LOST_S)
        self.assertEqual((took[-1], r["put_aside"], r.get("left", 0)), (0, 10, 0))
        self.assertEqual(len(self.t.docs()), 1000)       # the bad ones by their names

    def test_only_bad_ones(self):
        """Each run finds some of them out, so that this ends."""
        for i in range(30):
            self.t.write("a/%d.md" % i, note(i, "quincewort"))
        n, last = 0, -1
        while self.now or not n:
            r = self.run_()
            n += 1
            self.assertLess(n, 20)
            self.assertLess(self.now, 1.5 * L._Left.LOST_S)
            self.assertGreaterEqual(r["put_aside"], last)
            self.assertEqual((r["put_aside"], r.get("left", 0)), (len(self.aside()), 30 - len(self.aside())))
            last = r["put_aside"]
        self.assertEqual(last, 30)
        self.assertLess(n, 9)

    def test_three_runs(self):
        self.t.write("a/one.md", note(1, "quincewort"))
        self.t.write("b/two.md", note(2, "larkspur"))
        for n in (1, 2, 3):
            self.run_()
            self.assertEqual([r[1] for r in self.aside().values()], [n])
            self.assertEqual(fts_hits(self.t, "larkspur"), 1)
        self.assertEqual(len(self.limits), 1)            # last and by itself
        self.assertLess(self.limits[0], L._Left.ALONE_S + 1)
        for _ in range(2):
            self.assertEqual((self.run_()["put_aside"], self.limits), (1, []))
        said = json.dumps(self.aside())
        self.assertFalse([w for w in ("one", "a/", "file", "quince") if w in said])
        self.version = "8.31.0"                          # another scan: three more times
        for n in (1, 1, 1, 0):
            self.run_()
            self.assertEqual(len(self.limits), n)
        self.t.write("a/one.md", note(1, "quincewort and thyme"))        # another text
        self.run_()
        self.assertEqual([r[1] for r in self.aside().values()], [1])
        self.t.write("a/one.md", note(1, "marrowfat"))
        self.run_()
        self.assertEqual((self.aside(), fts_hits(self.t, "marrowfat")), ({}, 1))

    def test_asked_for_by_hand(self):
        """One given up is tried again by a run over everything, or over its folder, and counted from the start."""
        self.t.write("a/one.md", note(1, "quincewort"))
        self.t.write("b/two.md", note(2, "larkspur"))
        for kw in ({"full": True}, {"folder": str(self.t.files_root / "a")}):
            with self.subTest(**kw):
                for _ in range(4):
                    self.run_()
                self.assertEqual((self.counts(), self.limits), ([3], []))
                self.run_(folder=str(self.t.files_root / "b"))       # not its folder
                self.assertEqual((self.counts(), self.limits), ([3], []))
                self.assertEqual(self.run_(**kw)["put_aside"], 1)
                self.assertEqual(self.counts(), [1])
                self.assertTrue(self.limits)
        self.hangs = b"no such words"
        for _ in range(2):
            self.run_()
        self.assertEqual((self.aside(), fts_hits(self.t, "quincewort")), ({}, 1))

    def test_given_up_and_well_again(self):
        """What made it hang is gone without anything hayfind could tell by: by hand it's read."""
        for kw in ({"full": True}, {"folder": str(self.t.files_root / "a")}):
            with self.subTest(**kw):
                self.hangs = b"quincewort"
                self.t.write("a/one.md", note(len(kw["folder"]) if "folder" in kw else 1, "quincewort"))
                for _ in range(4):
                    self.run_()
                self.hangs = b"no such words"
                self.assertEqual((self.run_()["put_aside"], self.counts()), (1, [3]))
                self.run_(**kw)
                self.assertEqual((self.aside(), self.t.text("a/one.md").count("quincewort")), ({}, 1))

    def test_a_slow_mac(self):
        """When two words take that long, a failure says nothing of the document: it isn't counted."""
        self.t.write("a/one.md", note(1, "quincewort"))
        self.t.write("b/two.md", note(2, "larkspur"))
        self.slow = L._Left.SLOW_S + 2
        for _ in range(4):
            r = self.run_()
            self.assertEqual((r["left"], r.get("put_aside", 0), self.aside()), (1, 0, {}))
            self.assertTrue(self.limits)
        self.assertEqual(fts_hits(self.t, "larkspur"), 1)
        self.slow = 2                                    # slower than any, and not that slow
        self.assertEqual((self.run_()["put_aside"], self.counts()), (1, [1]))
        self.slow = L._Left.SLOW_S + 2                   # nor when it's tried last, by itself
        self.assertEqual((self.run_()["left"], self.counts()), (1, [1]))
        self.slow = 0
        for n in (2, 3, 3):
            self.run_()
            self.assertEqual(self.counts(), [n])
        self.slow = L._Left.SLOW_S + 2                   # and one given up stays so
        self.assertEqual((self.run_()["put_aside"], self.counts(), self.limits), (1, [3], []))
        self.t.write("0/new.md", note(3, "quincewort"))              # though the words were slow just before
        with mock.patch.object(L, "BATCH_DOCS", 1):
            r = self.run_()
        self.assertEqual((r["put_aside"], r["left"], self.counts()), (1, 1, [3]))

    def test_everything_is_slow(self):
        """No file is bad, and gitleaks takes that long for anything: they get in within the bound."""
        for needs in (30, 45, 100):
            with self.subTest(needs):
                word = "larkspur%d" % needs
                for i in range(60):
                    self.t.write("a/%02d.md" % i, note(i, word))
                self.needs = needs
                r = self.run_()
                self.assertEqual((fts_hits(self.t, word), self.aside(), r.get("left", 0)), (60, {}, 0))
                self.assertLess(self.now, 1.1 * L._Left.LOST_S)

    def test_slow_ones_that_work_count(self):
        """Second tries that work take their time from the bound too: 60 that hung once, and are slow now."""
        for i in range(60):
            self.t.write("a/%02d.md" % i, note(i, "quincewort"))
        with mock.patch.object(L._Left, "LOST_S", 10 ** 6):
            self.run_()
        self.assertEqual(self.counts(), [1] * 60)
        self.hangs, self.needs, was = b"no such words", 30, 0
        for _ in range(3):
            self.run_()
            now = fts_hits(self.t, "quincewort")
            self.assertLess(self.now, 1.1 * L._Left.LOST_S)
            self.assertTrue(was < now or now == 60)
            self.assertEqual(self.counts(), [1] * (60 - now))        # those that wait aren't counted again
            was = now
        self.assertEqual(now, 60)

    def test_bad_ones_on_a_slow_mac(self):
        """What is left waits, isn't counted, and gets in when the Mac is fast again."""
        for i in range(64):
            self.t.write("a/%02d.md" % i, note(i, "larkspur" if i % 4 else "quincewort"))
        self.needs = 25
        r = self.run_()
        self.assertTrue(r["ok"])
        self.assertLess(self.now, 1.3 * L._Left.LOST_S)
        self.assertEqual(self.aside(), {})
        self.assertGreater(r["left"], 16)                # so it did end before all were tried
        self.needs = 0
        for _ in range(2):
            self.run_()
        self.assertEqual(fts_hits(self.t, "larkspur"), 48)

    def test_nothing_gets_in(self):
        """Two words still get through, and no file does: the second tries end early, and the files wait."""
        for i in range(40):
            self.t.write("a/%02d.md" % i, note(i, "quincewort"))
        for self.slow in (45, 100):
            r = self.run_()
            self.assertEqual((r["ok"], r["left"], r.get("put_aside", 0), self.aside()), (True, 40, 0, {}))
            self.assertLess(self.now, 1.3 * L._Left.LOST_S)
        self.slow, self.hangs = 0, b"no such words"
        self.run_()
        self.assertEqual((fts_hits(self.t, "quincewort"), self.aside()), (40, {}))

    def test_the_log_has_no_name(self):
        """A file's name can hold a key itself, and the log keeps no document's id."""
        name = "ghp_%s" % "".join(chr(97 + i * 7 % 26) + str(i % 10) for i in range(18))
        self.t.write("a/%s.md" % name, note(1, "quincewort"))
        self.run_()
        logs = "".join(p.read_text() for p in C.P.logs.glob("events-*.jsonl"))
        self.assertNotIn(name, logs)
        self.assertIn(R.aside_key("file:a/%s.md" % name), logs)

    def test_its_row_goes_with_it(self):
        """With a document that is removed or forgotten, at once, and with a source that is switched off."""
        for i in (1, 2):
            self.t.write("a/%d.md" % i, note(i, "quincewort"))
        self.run_()
        self.assertEqual(len(self.aside()), 2)
        db = C.open_index()
        self.addCleanup(db.close)
        R.remove(db, ["file:a/1.md"])
        db.commit()
        self.assertEqual(list(self.aside()), [R.aside_key("file:a/2.md")])
        rows = dict(self.aside(), **{R.aside_key("note:1"): ["t", 2, "s", R.aside_key("note"), 5]})
        R.put_aside(db, rows)
        db.commit()
        os.unlink(str(self.t.files_root / "a/1.md"))
        real, a2 = L.S.switch_state, R.aside_key("file:a/2.md")
        for said, left in (("on", set(rows)), ("off", {a2})):        # the runs are over the files alone
            with mock.patch.object(L.S, "switch_state", lambda *a: dict(real(*a), file="on", note=said)):
                self.run_()
            self.assertEqual(set(self.aside()), left, said)
        with mock.patch.dict(os.environ, HAYFIND_HOME=str(C.HOME)):
            self.assertEqual(O.scan_left()["documents"], 1)

    def test_gone_or_damaged(self):
        for i in (1, 2):
            self.t.write("a/%d.md" % i, note(i, "quincewort"))
        self.t.write("b/two.md", note(2, "larkspur"))
        self.run_()
        self.assertEqual(len(self.aside()), 2)
        os.unlink(str(self.t.files_root / "a/1.md"))
        self.run_()
        self.assertEqual([r[1] for r in self.aside().values()], [2])
        for bad in ("[1]", "{broken", '{"a": 5}', "null"):
            db = C.open_index()
            C.meta_set(db, "scan_aside", bad)
            db.commit()
            db.close()
            self.assertTrue(self.run_()["ok"])
            self.assertEqual([r[1] for r in self.aside().values()], [1], bad)

    def test_gitleaks_does_not_work(self):
        self.t.write("a/one.md", note(1, "quincewort"))
        self.run_()
        was = self.aside()
        self.broken = True
        for beside in (False, True):
            if beside:
                self.t.write("a/two.md", note(2, "larkspur"))
            with self.assertRaises(X.SecretScanError):
                self.run_()
            self.assertEqual(self.aside(), was)

    def test_the_first_try_has_a_bound(self):
        self.t.write("a/one.md", note(1, "quincewort"))
        self.t.write("b/two.md", note(2, "larkspur"))
        self.run_()
        self.assertLessEqual(max(self.limits), L._Left.LIMIT_S)
        self.assertLess(self.limits[0], L._Left.BASE_S + 1)

    def test_what_status_says(self):
        p = mock.patch.dict(os.environ, HAYFIND_HOME=str(C.HOME))
        p.start()
        self.addCleanup(p.stop)
        self.t.write("a/one.md", note(1, "larkspur"))
        self.run_()
        self.assertEqual(O.scan_left(), {})
        self.t.write("a/one.md", note(1, "quincewort"))
        self.t.write("b/three.md", note(3, "quincewort"))
        for _ in range(5):
            self.run_()
            self.assertEqual((O.scan_left()["documents"], bool(O.scan_left()["since"])), (2, True))
            self.assertEqual(self.t.text("b/three.md"), "File: b/three.md")
            self.assertIn("larkspur", self.t.text("a/one.md"))
        logs = "".join(p.read_text() for p in C.P.logs.glob("events-*.jsonl"))
        self.assertEqual([logs.count(R.aside_key("file:" + n)) for n in ("b/three.md", "a/one.md")], [1, 1])
        self.assertEqual(logs.count('"documents": 2'), 5)
        for n in ("a/one.md", "b/three.md"):
            self.t.write(n, note(1, "larkspur"))
        self.run_()
        self.assertEqual((O.scan_left(), fts_hits(self.t, "larkspur")), ({}, 2))

    def test_a_text_that_waits_no_longer(self):
        """Parts that wait hold their texts in memory. When it's too much, they have their turn at once."""
        self.many(18, 2)
        with mock.patch.object(L, "BATCH_DOCS", 5), mock.patch.object(L._Left, "HOLD_CHARS", 100):
            order, real = [], L._Left.settle
            with mock.patch.object(L._Left, "settle", lambda s: (order.append(len(s.parts)), real(s))[1]):
                self.run_()
        self.assertGreater(len([n for n in order if n]), 1)          # not only at the end
        self.assertEqual((order[-1], fts_hits(self.t, "larkspur")), (0, 18))

    def test_a_damaged_entry_in_the_index(self):
        """What the index says beside a document's text is damaged: the changed file is stored all the same."""
        for bad in ("[1, 2]", "{broken", "null"):
            self.t.write("a/one.md", note(1, "larkspur"))
            self.run_()
            db = C.open_index()
            db.execute("UPDATE documents SET extra=?", (bad,))
            db.commit()
            db.close()
            self.t.write("a/one.md", note(1, "marrowfat"))
            self.run_()
            self.assertEqual(fts_hits(self.t, "marrowfat"), 1, bad)

    def test_names_of_one_that_waited(self):
        """The good one beside a bad one has the names of the files it mentions, though its text was stored last."""
        self.t.write("a/one.md", note(1, "larkspur") + "\nSee [the plan](plan.md).\n")
        self.t.write("a/two.md", note(2, "quincewort"))
        self.run_()
        self.assertEqual(self.t.q("SELECT doc_id, name FROM mentions"), [("file:a/one.md", "plan.md")])


class NoProgressMark(unittest.TestCase):
    def test_a_reader_with_its_own_mark(self):
        """A reader that tells how far it got isn't believed when one of its documents was put aside."""
        with T.Tree() as t:
            def scan(ctx):
                ctx.meta_out["notes_mark"] = "7"
                yield C.Doc(doc_id="note:1", source="note", title="Beds", date="2026-08-14", date_last=None, path=None,
                            content_hash="h", source_key="k", extra={}, born=None,
                            chunks=[C.ChunkIn(0, cell(size), None)])
            mod = mock.Mock(scan=scan)
            mod.__name__ = "notes"
            db = C.open_index()
            for size, meta, n in ((4.2, None, 1), (0.01, "7", 0)):
                stats = L.collections.Counter()
                L._scan_items(db, mod, ["note"], {"deadline": None}, str(C.P.staging), stats,
                              L.CollectCtx(full=False, known={}, stats=stats, staging=None), {}, ("notes_mark",))
                self.assertEqual((C.meta_get(db, "notes_mark"), stats["put_aside"]), (meta, n))
            db.close()


if __name__ == "__main__":
    unittest.main()
