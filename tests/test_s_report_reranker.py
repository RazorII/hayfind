"""test_s_report_reranker.py: `hayfind report` counts where the reranker had put the result read, and
`report --share FILE` writes those counts, and nothing else, for a test report; on /usr/bin/python3.

    scripts/run-tests.sh test_s_report_reranker

What it holds the code to:
  * reranker_counts() counts the log's full searches answered by meaning (a full search answered exactly after a
    fallback, a fast one and an exact one are left out), those reranked, those whose reranker was skipped for
    memory, and, for each reranked search, its first opened result once: the earliest read, else the first
    document of the earliest explicit `used` mark; that result's place before reranking (vec_top) and after
    (shown) in the buckets 1, 2-3, 4-5, 6-20 and lower, its moves into and out of the top 1, 3 and 5, and the
    reranker's median and 90th percentile time; it reads no query and no query vector, and a log with no opens
    table has no reads;
  * the text report prints the block after the pairs and before the caveat, numbers as the report writes them,
    and one line on a profile with no reranker whose log holds no reranked search;
  * `--share FILE` writes JSON (ASCII, keys sorted, two-space indent) with exactly the documented keys, every leaf
    a whole number or one of the strings named; a model hayfind doesn't offer is "other"; no question, path,
    asker, initiator, session, note or time from the log goes in; it replaces a file that is there, never calls
    notify, and exits 2 when FILE can't be written or when it is "-" with --json;
  * `report --json` holds the same counts under "reranker".
Every question, document and name here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import atexit
import contextlib
import io
import json
import os
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _harness import SRC as _SRC, require_temp_home  # noqa: E402,F401  (puts the package on sys.path)

if not os.environ.get("HAYFIND_HOME"):
    _T = os.path.realpath(tempfile.mkdtemp(prefix="hf-rr-", dir="/tmp"))
    atexit.register(shutil.rmtree, _T, True)
    for _var, _sub in (("HAYFIND_HOME", "home"), ("HAYFIND_PROJECTS", "projects"), ("HAYFIND_REM_DIR", "rem"),
                       ("HAYFIND_GPU_DIR", "gpu")):
        os.makedirs(os.path.join(_T, _sub), mode=0o700)
        os.environ[_var] = os.path.join(_T, _sub)
    os.environ["HAYFIND_NOTES_DB"] = os.path.join(_T, "notes", "NoteStore.sqlite")
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
os.environ["HAYFIND_NO_AUTODEPLOY"] = "1"
os.environ["HAYFIND_NO_LAUNCHD"] = "1"
require_temp_home("test_s_report_reranker")
os.makedirs(os.environ["HAYFIND_HOME"], mode=0o700, exist_ok=True)

import hayfind                             # noqa: E402
from hayfind import common as C            # noqa: E402
from hayfind import models as M            # noqa: E402
from hayfind import notify                 # noqa: E402
from hayfind import report                 # noqa: E402
from hayfind import searchlog              # noqa: E402
from hayfind import tiers                  # noqa: E402

DOCS = ["file:yard/plot-%02d.md" % i for i in range(30)]
FOUND_ELSEWHERE = "file:yard/compost.md"        # an answer named with --found that no list holds
T0 = "2026-03-02T10:00:00+00:00"
RERANKER = "nemotron35-rerank-8b"
BUCKET_KEYS = ["1", "2-3", "4-5", "6-20", "lower"]
TOP_KEYS = ["1", "3", "5"]
COUNT_SHAPE = {"full_searches": None, "reranked": None, "skipped_for_memory": None,
               "opened": ["by_mark", "by_read", "searches"], "before": BUCKET_KEYS, "after": BUCKET_KEYS,
               "moved_into_top": TOP_KEYS, "moved_out_of_top": TOP_KEYS, "rerank_ms": ["median", "p90"]}
SHARE_HEAD = ["contract", "embedder", "hayfind", "reranker", "tier", "version"]


def at(seconds):
    """T0 plus `seconds`, in the log's form."""
    return "2026-03-02T10:%02d:%02d+00:00" % divmod(seconds, 60)


def add_search(db, sid, mode="full", used="full", reranked=True, shown=None, vec=None, ms=None, notes=(),
               query="q", asker="cli", initiator="claude", session=None):
    """One searches row as the server writes it: vec_top of [doc, chunk, score], rr_top of [doc, score] when
    reranked, shown, timings and notes as JSON."""
    vec = DOCS if vec is None else vec
    shown = (shown if shown is not None else vec)[:8]
    timings = {"load_ms": 0, "embed_ms": 5, "total_ms": 900}
    if ms is not None:
        timings["rerank_ms"] = ms
    db.execute("INSERT INTO searches(search_id, ts, asker, initiator, session_id, query, mode, mode_used, scope, k, "
               "vec_top, rr_top, shown, timings, notes) VALUES (?, ?, ?, ?, ?, ?, ?, ?, '{}', 8, ?, ?, ?, ?, ?)",
               (sid, at(sid), asker, initiator, session, query, mode, used,
                json.dumps([[d, 0, 0.5] for d in vec]),
                json.dumps([[d, 0.9] for d in shown]) if reranked else None,
                json.dumps(shown), json.dumps(timings), json.dumps(list(notes))))


def add_read(db, sid, doc, seconds):
    db.execute("INSERT INTO opens(search_id, doc_id, ts) VALUES (?, ?, ?)", (sid, doc, at(seconds)))


def add_mark(db, sid, docs, outcome="used", inferred=0, note=None):
    db.execute("INSERT INTO outcomes(search_id, ts, outcome, doc_ids, ranks, inferred, by, note) "
               "VALUES (?, ?, ?, ?, NULL, ?, NULL, ?)", (sid, T0, outcome, json.dumps(docs) if docs else None,
                                                       inferred, note))


def hand_built(db):
    """The log the counts are checked on (expected counts in EXPECTED)."""
    with db:
        # 1: read twice, the earlier read (by time) is plot-07, 8th before and 1st after; a mark too: the read wins
        add_search(db, 1, shown=[DOCS[7]] + DOCS[:7], ms=100)
        add_read(db, 1, DOCS[0], 300)
        add_read(db, 1, DOCS[7], 200)
        add_mark(db, 1, [DOCS[0]])
        # 2: no read; an inferred reword and a not-it with --found first, then the used mark: plot-00, 1st to 3rd
        add_search(db, 2, shown=[DOCS[3], DOCS[2], DOCS[0]] + DOCS[4:9], ms=300)
        add_mark(db, 2, None, outcome="reworded", inferred=1)
        add_mark(db, 2, [DOCS[5]], outcome="not_it")
        add_mark(db, 2, [DOCS[0], DOCS[3]])
        # 3: read of plot-25, 26th before (lower) and 1st after
        add_search(db, 3, shown=[DOCS[25]] + DOCS[:7], ms=200)
        add_read(db, 3, DOCS[25], 400)
        # 4: reranked, nothing read or marked
        add_search(db, 4, ms=1000)
        # 5: the reranker skipped for memory (answered fast): counted, its read not
        add_search(db, 5, used="fast", reranked=False, notes=["reranker skipped: memory"])
        add_read(db, 5, DOCS[0], 500)
        # 6: a profile with no reranker (answered fast, no note): counted, its read not
        add_search(db, 6, used="fast", reranked=False)
        add_read(db, 6, DOCS[0], 600)
        # 7: asked full, answered exact after a fallback: not a full search here, its read not counted
        add_search(db, 7, used="exact", reranked=False)
        add_read(db, 7, DOCS[0], 700)
        # 8 and 9: a fast and an exact search: left out
        add_search(db, 8, mode="fast", used="fast", reranked=False)
        add_read(db, 8, DOCS[1], 800)
        add_search(db, 9, mode="exact", used="exact", reranked=False)
        add_mark(db, 9, [DOCS[1]])
        # 10: a used mark naming an answer no list holds: lower before and after
        add_search(db, 10, ms=400)
        add_mark(db, 10, [FOUND_ELSEWHERE])


EXPECTED = {"full_searches": 7, "reranked": 5, "skipped_for_memory": 1,
            "opened": {"searches": 4, "by_read": 2, "by_mark": 2},
            "before": {"1": 1, "2-3": 0, "4-5": 0, "6-20": 1, "lower": 2},
            "after": {"1": 2, "2-3": 1, "4-5": 0, "6-20": 0, "lower": 1},
            "moved_into_top": {"1": 2, "3": 2, "5": 2},
            "moved_out_of_top": {"1": 1, "3": 0, "5": 0},
            "rerank_ms": {"median": 300, "p90": 1000}}


def fresh_log():
    """An empty version 2 log at the test home's log.db (any earlier one removed)."""
    for suffix in ("", "-wal", "-shm"):
        p = Path(str(C.P.log_db) + suffix)
        if p.exists():
            p.unlink()
    return searchlog.open_log()


class Counts(unittest.TestCase):
    def setUp(self):
        self.db = fresh_log()

    def tearDown(self):
        self.db.close()

    def test_the_counts_on_a_hand_built_log(self):
        hand_built(self.db)
        self.assertEqual(report.reranker_counts(self.db), EXPECTED)

    def test_an_empty_log_counts_zero(self):
        c = report.reranker_counts(self.db)
        self.assertEqual((c["full_searches"], c["reranked"], c["opened"]["searches"], c["rerank_ms"]),
                         (0, 0, 0, {"median": 0, "p90": 0}))
        self.assertEqual(sum(c["before"].values()) + sum(c["moved_into_top"].values()), 0)

    def test_the_first_opened_result_counts_once(self):
        with self.db:
            add_search(self.db, 1, shown=[DOCS[4]] + DOCS[:4], ms=50)
            add_read(self.db, 1, DOCS[4], 100)
            add_read(self.db, 1, DOCS[0], 50)                       # earlier by time, written later
            add_mark(self.db, 1, [DOCS[4]])
        c = report.reranker_counts(self.db)
        self.assertEqual(c["opened"], {"searches": 1, "by_read": 1, "by_mark": 0})
        self.assertEqual((c["before"]["1"], c["after"]["2-3"]), (1, 1))  # plot-00: 1st before, 2nd after
        self.assertEqual(c["moved_out_of_top"], {"1": 1, "3": 0, "5": 0})

    def test_a_mark_counts_when_there_is_no_read(self):
        with self.db:
            add_search(self.db, 1, shown=[DOCS[5]] + DOCS[:5], ms=50)
            add_mark(self.db, 1, [DOCS[5], DOCS[0]])
        c = report.reranker_counts(self.db)
        self.assertEqual(c["opened"], {"searches": 1, "by_read": 0, "by_mark": 1})
        self.assertEqual((c["before"]["6-20"], c["after"]["1"]), (1, 1))
        self.assertEqual(c["moved_into_top"], {"1": 1, "3": 1, "5": 1})

    def test_a_fallback_to_exact_is_no_full_search(self):
        with self.db:
            add_search(self.db, 1, used="exact", reranked=False)
            add_read(self.db, 1, DOCS[0], 10)
            add_mark(self.db, 1, [DOCS[0]])
        c = report.reranker_counts(self.db)
        self.assertEqual((c["full_searches"], c["reranked"], c["opened"]["searches"]), (0, 0, 0))

    def test_a_log_with_no_opens_table_has_no_reads(self):
        db = sqlite3.connect(":memory:")
        try:
            db.executescript(searchlog.SCHEMA)
            db.execute("DROP TABLE opens")
            with db:
                add_search(db, 1, shown=[DOCS[2]] + DOCS[:2], ms=10)
                add_search(db, 2, shown=[DOCS[3]] + DOCS[:3], ms=20)
                add_mark(db, 2, [DOCS[3]])
            c = report.reranker_counts(db)
        finally:
            db.close()
        self.assertEqual((c["reranked"], c["opened"]), (2, {"searches": 1, "by_read": 0, "by_mark": 1}))

    def test_another_database_error_is_not_taken_for_no_reads(self):
        db = sqlite3.connect(":memory:")
        try:
            with self.assertRaises(sqlite3.OperationalError):
                report.reranker_counts(db)                             # no searches table at all
        finally:
            db.close()

    def test_it_never_reads_a_query_or_a_query_vector(self):
        hand_built(self.db)

        def guard(action, table, column, *_):
            if action == sqlite3.SQLITE_READ and table == "searches" and column in ("query", "qvec"):
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        db = sqlite3.connect(str(C.P.log_db))              # its own connection: 3.9 can't unset an authorizer
        try:
            db.set_authorizer(guard)
            self.assertEqual(report.reranker_counts(db), EXPECTED)
            with self.assertRaises(sqlite3.DatabaseError):           # the guard does refuse such a read
                db.execute("SELECT query FROM searches").fetchall()
        finally:
            db.close()

    def test_the_median_and_the_90th_percentile(self):
        self.assertEqual((report._median_ms([]), report._p90_ms([])), (0, 0))
        self.assertEqual((report._median_ms([7]), report._p90_ms([7])), (7, 7))
        self.assertEqual(report._median_ms([1, 2]), 2)                 # 1.5, rounded half up
        self.assertEqual(report._median_ms([10, 30, 20]), 20)
        self.assertEqual(report._p90_ms(list(range(1, 11))), 9)         # nearest rank: the 9th of 10
        self.assertEqual(report._p90_ms(list(range(1, 12))), 10)        # the 10th of 11

    def test_the_buckets(self):
        got = [report._bucket(p) for p in (1, 2, 3, 4, 5, 6, 20, 21, None)]
        self.assertEqual(got, ["1", "2-3", "2-3", "4-5", "4-5", "6-20", "6-20", "lower", "lower"])


class Text(unittest.TestCase):
    LINES = ["reranker on full searches: 5 reranked, 1 skipped for memory; a result was read or marked used after "
             "4 of them",
             "  that result before reranking: 1st 1, 2nd-3rd 0, 4th-5th 0, 6th-20th 1, lower 2",
             "  and after:                    1st 2, 2nd-3rd 1, 4th-5th 0, 6th-20th 0, lower 1",
             "  moved into the top 1, 3, 5: 2, 2, 2; out of it: 1, 0, 0",
             "  rerank time: median 300 ms, 90th percentile 1000 ms",
             "  Results are read in the order shown, so these counts favour the reranker's order."]
    NONE_RAN = ["reranker on full searches: none ran (this profile has no reranker)"]

    def test_the_block_s_lines(self):
        self.assertEqual(report.reranker_lines(EXPECTED, RERANKER), self.LINES)

    def test_numbers_are_written_as_the_report_writes_them(self):
        c = json.loads(json.dumps(EXPECTED))
        c["rerank_ms"] = {"median": 7804, "p90": 11920}
        self.assertIn("  rerank time: median 7804 ms, 90th percentile 11920 ms", report.reranker_lines(c, RERANKER))

    def test_a_profile_with_no_reranker_prints_one_line(self):
        zero = json.loads(json.dumps(EXPECTED))
        zero.update(reranked=0, opened={"searches": 0, "by_read": 0, "by_mark": 0})
        self.assertEqual(report.reranker_lines(zero, None), self.NONE_RAN)

    def test_reranked_searches_in_the_log_are_counted_even_with_the_reranker_off_now(self):
        self.assertEqual(report.reranker_lines(EXPECTED, None), self.LINES)

    def test_a_profile_with_a_reranker_and_no_searches_prints_the_counts(self):
        db = fresh_log()
        try:
            c = report.reranker_counts(db)
        finally:
            db.close()
        lines = report.reranker_lines(c, RERANKER)
        self.assertEqual(len(lines), 6)
        self.assertTrue(lines[0].startswith("reranker on full searches: 0 reranked, 0 skipped for memory;"))

    def test_the_block_sits_after_the_pairs_and_before_the_caveat(self):
        db = fresh_log()
        try:
            hand_built(db)
            rep = report.build(db)
        finally:
            db.close()
        with mock.patch.object(report, "RERANK", RERANKER):
            text = report.render(rep).split("\n")
        first = text.index(self.LINES[0])
        self.assertEqual(text[first:first + 6], self.LINES)
        pairs_end = max(i for i, line in enumerate(text) if line.startswith(("verdicts:", "switch the embedder",
                                                                                "keep the reranker:")))
        caveat = next(i for i, line in enumerate(text) if line.startswith("Caveat:"))
        self.assertTrue(pairs_end < first < caveat, (pairs_end, first, caveat))
        self.assertEqual((text[first - 1], text[first + 6]), ("", ""))

    def test_a_hand_made_report_without_the_counts_still_renders(self):
        db = fresh_log()
        try:
            rep = report.build(db)
        finally:
            db.close()
        rep.pop("reranker")
        self.assertNotIn("reranker on full searches", report.render(rep))


def run(*argv):
    """report.main(argv): (exit code, stdout, stderr)."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = report.main(list(argv))
    return rc, out.getvalue(), err.getvalue()


def leaves(d, path=()):
    for k, v in d.items():
        if isinstance(v, dict):
            yield from leaves(v, path + (k,))
        else:
            yield path + (k,), v


class Share(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="hf-rr-share-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(self.dir), True)
        self.file = self.dir / "counts.json"
        db = fresh_log()
        try:
            hand_built(db)
        finally:
            db.close()

    def written(self):
        text = self.file.read_text(encoding="ascii")
        return text, json.loads(text)

    def test_it_writes_exactly_the_documented_keys(self):
        rc, _, _ = run("--share", str(self.file))
        self.assertEqual(rc, 0)
        text, doc = self.written()
        self.assertEqual(sorted(doc), sorted(SHARE_HEAD + list(COUNT_SHAPE)))
        for key, inner in COUNT_SHAPE.items():
            if inner is None:
                self.assertIs(type(doc[key]), int, key)
            else:
                self.assertEqual(sorted(doc[key]), sorted(inner), key)
        self.assertEqual((doc["contract"], doc["version"]), ("hayfind-reranker-counts", 1))
        self.assertEqual({k: doc[k] for k in COUNT_SHAPE}, EXPECTED)
        self.assertEqual(text, json.dumps(doc, ensure_ascii=True, sort_keys=True, indent=2) + "\n")

    def test_every_leaf_is_a_whole_number_or_an_allowed_string(self):
        self.assertEqual(run("--share", str(self.file))[0], 0)
        _, doc = self.written()
        allowed = {("contract",): {"hayfind-reranker-counts"}, ("tier",): set(tiers.NAMES) | {"other"},
                   ("embedder",): set(M.MODELS) | {"other"}, ("reranker",): set(M.RERANKERS) | {"other", None}}
        for path, v in leaves(doc):
            if path == ("hayfind",):
                self.assertTrue(v == "other" or (v == hayfind.__version__ and v.count(".") == 2
                                                 and v.replace(".", "").isascii() and v.replace(".", "").isdigit()), v)
            elif path in allowed:
                self.assertIn(v, allowed[path], path)
            else:
                self.assertIs(type(v), int, path)

    def test_it_names_this_profiles_tier_and_models(self):
        self.assertEqual(run("--share", str(self.file))[0], 0)
        _, doc = self.written()
        emb, rr = C.SETTINGS.get("models.embedder"), C.SETTINGS.get("models.reranker")
        self.assertEqual(doc["tier"], tiers.select(C.PROFILE)["tier_name"])
        self.assertEqual(doc["embedder"], emb if emb in M.MODELS else "other")
        self.assertEqual(doc["reranker"], None if rr is None else rr if rr in M.RERANKERS else "other")
        self.assertEqual(doc["hayfind"], hayfind.__version__)

    def test_a_profile_naming_models_hayfind_does_not_offer_writes_other(self):
        settings = dict(C.SETTINGS, **{"models.embedder": "mystery-embed-9b", "models.reranker": "mystery-rerank"})
        with mock.patch.object(C, "SETTINGS", settings), mock.patch.object(C, "PROFILE", {"tier": "medium"}):
            self.assertEqual(run("--share", str(self.file))[0], 0)
        _, doc = self.written()
        self.assertEqual((doc["tier"], doc["embedder"], doc["reranker"]), ("medium", "other", "other"))

    def test_an_unknown_model_key_becomes_other(self):
        doc = report.share_doc(EXPECTED, "0.1.5", "large", "mystery-embed-9b", "mystery-rerank")
        self.assertEqual((doc["embedder"], doc["reranker"]), ("other", "other"))
        doc = report.share_doc(EXPECTED, "0.1.5", "large", "nemotron3-8b", RERANKER)
        self.assertEqual((doc["tier"], doc["embedder"], doc["reranker"]), ("large", "nemotron3-8b", RERANKER))
        self.assertIsNone(report.share_doc(EXPECTED, "0.1.5", "small", "f2llm-v2-0.6b", None)["reranker"])
        self.assertEqual(report.share_doc(EXPECTED, "0.1.5", "huge", None, 7)["tier"], "other")
        self.assertEqual(report.share_doc(EXPECTED, "0.1.5", "huge", None, 7)["embedder"], "other")
        self.assertEqual(report.share_doc(EXPECTED, "0.1.5", "huge", None, 7)["reranker"], "other")

    def test_the_version_is_written_only_as_x_y_z(self):
        arabic = "".join(chr(0x0660 + int(ch)) if ch.isdigit() else ch for ch in "0.1.5")
        for v, want in (("0.1.5", "0.1.5"), ("10.20.30", "10.20.30"), ("0.1.6rc0", "other"), ("0.1.5\n", "other"),
                        ("0.1", "other"), (arabic, "other"), (None, "other")):
            self.assertEqual(report.share_doc(EXPECTED, v, "large", None, None)["hayfind"], want, repr(v))

    def test_the_document_is_built_from_the_key_list_alone(self):
        counts = json.loads(json.dumps(EXPECTED))
        counts["query"] = "PLANTED-QUERY"
        counts["opened"]["asker"] = "plugin-x"
        doc = report.share_doc(counts, "0.1.5", "large", "nemotron3-8b", RERANKER)
        self.assertNotIn("query", doc)
        self.assertNotIn("asker", doc["opened"])

    def test_nothing_from_the_log_but_counts_goes_in(self):
        secret = "file:/Users/example/secret.pdf"
        db = searchlog.open_log()
        try:
            with db:
                add_search(db, 11, query="PLANTED-QUERY", asker="plugin-x", initiator="Alice Example",
                           session="5e55-PLANTED-SESSION", shown=[secret] + DOCS[:3], vec=DOCS[:3] + [secret],
                           ms=250, notes=["PLANTED-NOTE"])
                add_read(db, 11, secret, 1100)
                add_mark(db, 11, [secret], note="PLANTED-MARK-NOTE")
        finally:
            db.close()
        self.assertEqual(run("--share", str(self.file))[0], 0)
        text, doc = self.written()
        for planted in ("PLANTED", "plugin-x", "Alice", "Example", "example", "secret", "/Users", "5e55", "yard",
                        "plot-", "2026", "10:0", "cli", "claude", "file:"):
            self.assertNotIn(planted, text, planted)
        self.assertEqual(doc["reranked"], EXPECTED["reranked"] + 1)
        self.assertEqual(doc["opened"]["by_read"], EXPECTED["opened"]["by_read"] + 1)

    def test_it_replaces_a_file_that_is_there(self):
        self.file.write_text("an older file, longer than the new one will be" * 200, encoding="ascii")
        rc, _, err = run("--share", str(self.file))
        self.assertEqual((rc, err), (0, "share: %s\n" % self.file))      # as --pdf says where it wrote
        self.assertEqual(self.written()[1]["contract"], "hayfind-reranker-counts")

    def test_a_file_that_cannot_be_written_exits_2(self):
        for target, why in ((str(self.dir / "no-such-folder" / "counts.json"), "No such file or directory"),
                            (str(self.dir), "Is a directory"), ("", "No such file or directory")):
            db = searchlog.open_log()
            try:
                before = db.execute("SELECT COUNT(*) FROM reports").fetchone()[0]
            finally:
                db.close()
            rc, out, err = run("--share", target)
            self.assertEqual(rc, 2, target)
            self.assertEqual(err, "report: --share %s can't be written (%s)\n" % (target, why))
            self.assertEqual(out, "", target)                         # the rest of the report didn't run
            db = searchlog.open_log()
            try:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM reports").fetchone()[0], before, target)
            finally:
                db.close()
        self.assertFalse((self.dir / "no-such-folder").exists())

    def test_stdout_is_not_offered(self):
        for argv in (("--json", "--share", "-"), ("--share", "-")):  # with --json or without, never a file named -
            for suffix in ("", "-wal", "-shm"):
                p = Path(str(C.P.log_db) + suffix)
                if p.exists():
                    p.unlink()
            rc, out, err = run(*argv)
            self.assertEqual((rc, out, err), (2, "", "report: --share takes a file; stdout isn't offered\n"), argv)
            self.assertFalse(C.P.log_db.exists(), argv)              # refused before the log is opened
            self.assertFalse(Path("-").exists(), argv)

    def test_share_never_calls_notify(self):
        with mock.patch.object(notify, "alert", side_effect=AssertionError("notify called")) as alert, \
                mock.patch.object(report, "mail_report", side_effect=AssertionError("mail called")) as mail:
            self.assertEqual(run("--share", str(self.file), "--min-found", "0")[0], 0)
        self.assertEqual((alert.call_count, mail.call_count), (0, 0))
        self.assertFalse((C.P.state / "alerts-dry.jsonl").exists())

    def test_json_holds_the_same_counts_under_reranker(self):
        rc, out, _ = run("--json", "--share", str(self.file))
        self.assertEqual(rc, 0)
        rep = json.loads(out)
        _, doc = self.written()
        self.assertEqual(rep["reranker"], {k: v for k, v in doc.items() if k not in SHARE_HEAD})
        self.assertEqual(rep["reranker"], EXPECTED)

    def test_the_text_report_prints_the_block(self):
        rc, out, _ = run()
        self.assertEqual(rc, 0)
        for line in Text.LINES:                       # the log holds reranked searches: the counts, on any profile
            self.assertIn(line + "\n", out)


if __name__ == "__main__":
    unittest.main()
