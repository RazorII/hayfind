"""_doctor_search_checks.py: doctor's real search, which test_s_doctor_search (/usr/bin/python3) and
test_v_doctor_search (the venv) both run, each on its own interpreter.

What they hold hayfind/doctor.py's search_check to:
  * ok when the server's answer holds the document the word came from, or a copy of it; fail when a server that answers
    misses two words the index still holds, when the index is damaged and when the disk is full, each with a text of
    its own; warn when the index holds nothing a search may show, and with the reason when a server that runs gives no
    usable answer;
  * info when no server runs, unless the server job's row says why, and never when doctor may start one (setup);
  * nothing to say (None, no row) when the index is locked, when the document was taken out meanwhile, and when a
    document has no word doctor may ask for;
  * the request is exact and unlogged, starts no server, and is a word the search's own rules keep: Thai, Chinese and
    the scripts that write vowels as combining marks too, never a placeholder of the secret scan's;
  * neither the word nor a title is in any byte doctor writes, whatever the server or an error says: the plain rows,
    --json, --share, the event log, the search log.
Every document here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import signal
import sqlite3
import subprocess
import sys
import time
from unittest import mock

import _switched_off_checks as K           # noqa: E402  (the temp home, the switches in a profile of its own)
from _harness import LIBEXEC, SRC          # noqa: E402

from hayfind import client                 # noqa: E402
from hayfind import common as C            # noqa: E402
from hayfind import doctor as D            # noqa: E402

Q = K.Q
RUNNING = D._server_running
OK = ("ok", "a search for a word from your own index found it")
FAIL = ("fail", "the search server answers, but a word that is in the index wasn't found. "
                "Run `hayfind setup --load server`")
EMPTY = ("warn", "nothing is indexed yet, so there is nothing to search for")
IDLE = ("info", "not checked: whether a search finds something. No search server is running now; run a search, then "
                "`hayfind doctor` again")
DAMAGED = ("fail", "the index is damaged, so searches can fail")
FULL = ("fail", "the disk is full, so searches fail. Free some space, then run `hayfind doctor` again")
UNSURE = "the search server is running, but doctor couldn't check a search: "
AGAIN = ". Run `hayfind doctor` again; if it says the same, run `hayfind setup --load server`"
SILENT = ("it didn't answer", ". Run `hayfind setup --load server`")
ERROR = ("it answered with an error", AGAIN)
INTERNAL = {"ok": False, "error": "internal"}
WORDS = ("periwinkle", "salamander", "ottoman")
# A word in each script and what is asked for: letters and the marks on them, by code point.
MARKED = (("Devanagari", (0x939, 0x93f, 0x928, 0x94d, 0x926, 0x940), (0x939, 0x93f, 0x928, 0x94d, 0x926, 0x940)),
          ("Khmer", (0x1797, 0x17b6, 0x179f, 0x17b6), (0x1797, 0x17b6, 0x179f, 0x17b6)),
          ("Burmese", (0x1019, 0x103c, 0x1014, 0x103a, 0x1019, 0x102c),
           (0x1019, 0x103c, 0x1014, 0x103a, 0x1019, 0x102c)),
          ("Tibetan", (0xf56, 0xf7c, 0xf51, 0xf0b, 0xf61, 0xf72, 0xf42), (0xf56, 0xf7c, 0xf51)))
THAI = "".join(map(chr, (0xe2a, 0xe27, 0xe31, 0xe2a, 0xe14, 0xe35, 0xe04, 0xe23, 0xe31, 0xe1a, 0xe2d, 0xe32)))
CHINESE = "".join(map(chr, (0x4eca, 0x5929, 0x5929, 0x6c14, 0x5f88, 0x597d)))


class _Base(object):
    def setUp(self):
        Q.wipe_home()
        self.dir = K.Path(os.path.realpath(K.tempfile.mkdtemp(prefix="hf-ds-", dir="/tmp")))
        self.addCleanup(K.shutil.rmtree, str(self.dir), True)
        self.data = K.given()
        for p in (mock.patch.dict(os.environ, {K.config.ENV_PROFILE: str(self.dir / "profile.json")}),
                  mock.patch.object(D, "SEARCH_PAUSE_S", 0),
                  mock.patch.object(D, "_server_running", lambda c: True)):
            p.start()
            self.addCleanup(p.stop)
        K._Base.switch(self)
        self.asked, self.answered = [], None

    def index(self, *docs):
        """An index with these (doc_id, source, text) documents; every title is the first word's."""
        db = C.open_index()
        for doc_id, source, text in docs:
            Q.add_doc(db, doc_id, source, WORDS[0], [text], path=doc_id.split(":", 1)[1])
        db.commit()
        db.close()

    def sql(self, *statements):
        db = sqlite3.connect(str(C.P.index_db))
        for s in statements:
            db.execute(s)
        db.commit()
        db.close()

    def request(self, op, **kw):
        self.asked.append(dict(kw, op=op))
        self.answered = self.real(op, **kw)
        return self.answered

    def check(self, answer=None, **kw):
        """search_check's answer, from the real server in this process, or from `answer`: a response, an error to
        raise, or a function of the request."""
        out = io.StringIO()
        with contextlib.ExitStack() as st:
            if answer is None:
                st.enter_context(Q.inproc_server())
                self.real = client.request
            else:
                def real(op, **kw):
                    got = answer(kw) if callable(answer) else answer
                    if isinstance(got, BaseException):
                        raise got
                    return got
                self.real = real
            st.enter_context(mock.patch.object(client, "request", self.request))
            st.enter_context(contextlib.redirect_stdout(out))
            st.enter_context(contextlib.redirect_stderr(out))
            got = D.search_check(C, **kw)
        self.assertEqual(out.getvalue(), "")
        return got


class AnswerChecks(_Base):
    def test_a_healthy_index_is_ok_and_the_request_is_exact_and_unlogged(self):
        self.index(("file:a.md", "file", "The periwinkle grows."), ("file:b.md", "file", "A salamander sleeps."))
        self.assertEqual(self.check(), OK)
        self.assertEqual(len(self.asked), 1)
        r = self.asked[0]
        self.assertEqual((r["op"], r["mode"], r["log"], r["spawn"]), ("search", "exact", False, False))
        self.assertIn(r["query"], ("periwinkle", "salamander"))
        self.assertFalse(C.P.log_db.exists(), "a search log was made")

    def test_an_empty_answer_fails_after_two_words(self):
        self.index(("file:a.md", "file", "The periwinkle grows."), ("file:b.md", "file", "A salamander sleeps."))
        self.assertEqual(self.check({"ok": True, "results": []}), FAIL)
        self.assertEqual(sorted(r["query"] for r in self.asked), ["periwinkle", "salamander"])

    def test_one_missed_word_is_not_a_failure(self):
        self.index(("file:a.md", "file", "The periwinkle grows."), ("file:b.md", "file", "A salamander sleeps."))
        with Q.inproc_server():
            real = client.request
            self.assertEqual(self.check(lambda kw: {"ok": True, "results": []} if len(self.asked) == 1
                                        else real("search", **kw)), OK)

    def test_an_answer_with_another_document_fails(self):
        self.index(("file:a.md", "file", "The periwinkle grows."))
        for results in ([None, 3], [{"doc_id": "file:other.md"}], [{"doc_id": ["x"]}]):
            with self.subTest(results=results):
                self.assertEqual(self.check({"ok": True, "results": results}), FAIL)

    def test_a_server_that_runs_and_gives_no_usable_answer_warns_with_the_reason(self):
        self.index(("file:a.md", "file", "The periwinkle grows."))
        unread = ("doctor can't read its answer", AGAIN)
        cases = [({"ok": False, "error": c, "detail": "periwinkle"}, ("it answered `%s`" % c, AGAIN))
                 for c in ("busy", "restarting", "refused", "no-vectors", "lock-mismatch", "sanity")]
        version = ("it's from another version of hayfind", ". Run `hayfind deploy`")
        cases += [(client.ProtocolError("periwinkle"), version),
                  (client.ServerError("periwinkle"), SILENT), (OSError("periwinkle"), SILENT),
                  (client.AnswerError("periwinkle"), unread), ([], unread), (None, unread), ("periwinkle", unread),
                  ({"ok": True}, unread), ({"ok": True, "results": {}}, unread), ({"ok": True, "results": 7}, unread),
                  ({}, ERROR), ({"ok": False, "error": "periwinkle"}, ERROR),
                  ({"ok": False, "error": ["periwinkle"]}, ERROR), ({"ok": 1, "results": []}, ERROR),
                  (dict(INTERNAL, detail=["periwinkle"]), ERROR),
                  (dict(INTERNAL, detail="ValueError: periwinkle"), ERROR),
                  (dict(INTERNAL, detail="OperationalError: disk I/O error"), ERROR),
                  (dict(INTERNAL, detail="OperationalError: database is locked"),
                   ("the index is locked", ". Run `hayfind doctor` again"))]
        for answer, (why, step) in cases:
            with self.subTest(answer=answer):
                self.assertEqual(self.check(lambda kw: answer), ("warn", UNSURE + why + step))
                self.assertEqual(self.check(lambda kw: answer, start=True), ("unanswered", why))

    def test_a_state_that_passes_is_asked_a_second_time(self):
        self.index(("file:a.md", "file", "The periwinkle grows."))
        good = {"ok": True, "results": [{"doc_id": "file:a.md"}]}
        for bad in ({"ok": False, "error": "restarting"}, {"ok": False, "error": "busy"},
                    dict(INTERNAL, detail="DatabaseError: database disk image is malformed"),
                    dict(INTERNAL, detail="OperationalError: database or disk is full"),
                    dict(INTERNAL, detail="OperationalError: database is locked"), INTERNAL):
            with self.subTest(bad=bad):
                del self.asked[:]
                self.assertEqual(self.check(lambda kw: bad if len(self.asked) == 1 else good), OK)

    def test_a_damaged_index_and_a_full_disk_have_texts_of_their_own(self):
        self.index(("file:a.md", "file", "The periwinkle grows."))
        for said, want in (("DatabaseError: database disk image is malformed", DAMAGED),
                           ("DatabaseError: malformed database schema (chunks)", DAMAGED),
                           ("DatabaseError: file is not a database", DAMAGED),
                           ("OperationalError: Could not decode to UTF-8 column 'title'", DAMAGED),
                           ("DatabaseError: vtable constructor failed: fts", DAMAGED),
                           ("OperationalError: database or disk is full", FULL)):
            with self.subTest(said=said):
                self.assertEqual(self.check(dict(INTERNAL, detail=said)), want)
                self.assertEqual(self.check(dict(INTERNAL, detail=said), start=True), want)
        # the same words with sqlite's general error have other causes too
        self.assertEqual(self.check(dict(INTERNAL, detail="OperationalError: vtable constructor failed: fts")),
                         ("warn", UNSURE + "".join(ERROR)))

    def test_no_index_state_or_error_puts_a_text_of_its_own_in_a_row(self):
        self.index(("file:a.md", "file", "The periwinkle grows."))
        for e in (SystemExit("periwinkle"), RuntimeError("periwinkle")):
            with self.subTest(e=e):
                self.assertIsNone(self.check(e))
        for level, said in list(D.SEARCH_SAYS.values()) + [(None, t) for t in D.SEARCH_TEXTS]:
            self.assertIn(said, D.SEARCH_TEXTS)

    def test_no_server_is_said_without_a_request_and_judges_nothing(self):
        self.index(("file:a.md", "file", "The periwinkle grows."))
        with mock.patch.object(D, "_server_running", lambda c: False), \
                mock.patch.object(client, "request", side_effect=AssertionError("asked")) as asked:
            self.assertEqual(D.search_check(C), IDLE)
            for down, want in ((False, [{"level": "info", "id": "search", "message": IDLE[1]}]), (True, [])):
                rep = D.Report()
                D.check_search(rep, C, down)
                self.assertEqual(rep.rows, want)
                self.assertFalse(rep.blocked())
        self.assertEqual(asked.call_count, 0)

    def test_a_job_that_says_why_no_server_runs_hides_no_other_row(self):
        self.index(("file:a.md", "file", "The periwinkle grows."))
        rep = D.Report()
        with mock.patch.object(client, "request", side_effect=client.ServerError("gone")):
            D.check_search(rep, C, True)
        self.assertEqual([x["message"] for x in rep.rows], [UNSURE + "".join(SILENT)])

    def test_a_server_that_leaves_before_the_request_is_not_started_again(self):
        self.index(("file:a.md", "file", "The periwinkle grows."), ("file:b.md", "file", "A salamander sleeps."))
        for looks in ([True, False], [True, True, False]):          # before the first word, before the second
            with self.subTest(looks=len(looks)):
                left = list(looks)
                del self.asked[:]
                with mock.patch.object(D, "_server_running", lambda c: left.pop(0)):
                    self.assertEqual(self.check({"ok": True, "results": []}), IDLE)
                self.assertEqual((left, len(self.asked)), ([], len(looks) - 2))

    def test_setup_may_let_it_start_the_server(self):
        self.index(("file:a.md", "file", "The periwinkle grows."))
        with mock.patch.object(D, "_server_running", lambda c: False):
            self.assertEqual(self.check({"ok": True, "results": [{"doc_id": "file:a.md"}]}, start=True), OK)
            self.assertIs(self.asked[0]["spawn"], True)
            got = self.check(client.ServerError("the server (pid 7) exited before listening"), start=True)
        self.assertEqual(got, ("unanswered", "it didn't answer"))

    def test_running_is_told_without_connecting(self):
        with mock.patch.object(client, "_connect", side_effect=AssertionError("connected")):
            self.assertFalse(RUNNING(C))
            for info, want in ((None, False), ({"state": "not running", "pid": None}, False),
                               ({"state": "running", "pid": 4242}, True)):
                with mock.patch.object(client, "use_launchd", lambda: True), \
                        mock.patch.object(client, "agent_info", lambda label=None: info):
                    self.assertIs(RUNNING(C), want)

    def test_setup_may_let_it_start_the_server(self):
        self.index(("file:a.md", "file", "The periwinkle grows."))
        self.real = lambda op, **kw: {"ok": True, "results": [{"doc_id": "file:a.md"}]}
        with mock.patch.object(D, "_server_running", lambda c: False), \
                mock.patch.object(client, "request", self.request):
            self.assertEqual(D.search_check(C, start=True), OK)
        self.assertIs(self.asked[0]["spawn"], True)


class IndexChecks(_Base):
    def test_no_index_an_empty_one_and_one_without_text_warn(self):
        self.assertEqual(self.check(), EMPTY)
        self.index()
        self.assertEqual(self.check(), EMPTY)
        db = C.open_index()
        Q.add_doc(db, "file:a.md", "file", "periwinkle", [], path="a.md")
        db.commit()
        db.close()
        self.assertEqual(self.check(), EMPTY)
        self.assertEqual(self.asked, [])

    def test_only_hidden_documents_warn_and_are_never_asked_for(self):
        self.index(("convo:1", "convo", "The periwinkle grows."))
        self.assertEqual(self.check(), OK)
        K._Base.switch(self, claude_transcripts=False)
        del self.asked[:]
        self.assertEqual(self.check(), EMPTY)
        self.assertEqual(self.asked, [])
        self.index(("file:a.md", "file", "A salamander sleeps."))
        self.assertEqual(self.check(), OK)
        self.assertEqual([r["query"] for r in self.asked], ["salamander"])

    def test_a_profile_that_cant_be_read_leaves_the_row_out(self):
        self.index(("file:a.md", "file", "The periwinkle grows."))
        (self.dir / "profile.json").write_text("{", encoding="utf-8")
        self.assertIsNone(self.check())
        self.assertEqual(self.asked, [])

    def test_rows_only_the_write_ahead_log_holds_never_warn_or_fail(self):
        real = D.read_index
        with mock.patch.object(D, "read_index", lambda path: (real(path)[0], True)):
            self.index()
            self.assertIsNone(self.check(), "an index that may hold more than doctor reads isn't called empty")
            self.index(("file:a.md", "file", "The periwinkle grows."))
            self.assertIsNone(self.check({"ok": True, "results": []}), "a miss judged by an older index")
            self.assertEqual(self.check(), OK)

    def test_a_lock_while_doctor_looks_for_a_word_is_no_failure(self):
        self.index(("file:a.md", "file", "The periwinkle grows."))
        for said in ("database is locked", "database table is locked", "database is busy", "interrupted"):
            with self.subTest(said=said), \
                    mock.patch.object(K.exact, "exact_groups", side_effect=sqlite3.OperationalError(said)):
                self.assertIsNone(self.check({"ok": True, "results": []}))
                with self.assertRaises(sqlite3.OperationalError):
                    D._broken(sqlite3.OperationalError(said))
        self.assertEqual(self.asked, [])
        self.assertIs(D._broken(sqlite3.DatabaseError("database disk image is malformed")), True)

    def test_an_index_doctor_cant_read_warns(self):
        self.index(("file:a.md", "file", "The periwinkle grows."))
        with mock.patch.object(D, "read_index", lambda path: (D._Unopened(), False)):
            self.assertEqual(self.check(), ("warn", UNSURE + "doctor can't read the index. Run `hayfind doctor` again"))
        self.assertEqual(self.asked, [])

    def test_a_destroyed_page_is_a_damaged_index(self):
        self.index(("file:a.md", "file", "The periwinkle grows."))
        for name in ("documents", "chunks", "fts_idx", "fts_data", "fts_config"):
            with self.subTest(table=name):
                db = sqlite3.connect(str(C.P.index_db))
                db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
                page = db.execute("SELECT rootpage FROM sqlite_master WHERE name=?", (name,)).fetchone()[0]
                size = db.execute("PRAGMA page_size").fetchone()[0]
                db.close()
                whole = C.P.index_db.read_bytes()
                with open(str(C.P.index_db), "r+b") as f:
                    f.seek((page - 1) * size)
                    f.write(b"\xff" * size)
                self.assertEqual(self.check(), DAMAGED, (sqlite3.sqlite_version, name, self.answered))
                C.P.index_db.write_bytes(whole)
        self.assertEqual(self.check(), OK, "the index is whole again")

    def test_a_document_taken_out_meanwhile_is_no_failure(self):
        self.index(("file:a.md", "file", "The periwinkle grows."), ("file:b.md", "file", "A salamander sleeps."))

        def answer(kw):
            self.sql("DELETE FROM documents WHERE doc_id='file:a.md'", "DELETE FROM documents WHERE doc_id='file:b.md'",
                     "DELETE FROM chunks")
            return {"ok": True, "results": []}
        self.assertIsNone(self.check(answer))
        self.assertEqual(len(self.asked), 1)

    def test_an_app_switched_off_meanwhile_is_no_failure(self):
        self.index(("convo:1", "convo", "The periwinkle grows."))

        def answer(kw):
            K._Base.switch(self, claude_transcripts=False)
            return {"ok": True, "results": []}
        self.assertIsNone(self.check(answer))

    def test_a_full_text_table_without_its_rows_fails(self):
        self.index(("file:a.md", "file", "The periwinkle grows."), ("file:b.md", "file", "A salamander sleeps."))
        self.sql("DELETE FROM fts")
        self.assertEqual(self.check(), DAMAGED)

    def test_copies_of_one_document_count_as_found(self):
        self.index(*[("file:%d.md" % i, "file", "The periwinkle grows.") for i in range(60)])
        self.sql("UPDATE documents SET content_hash='same'")
        self.assertEqual(self.check(), OK)

    def test_an_answer_that_names_another_copy_is_found(self):
        self.index(*[("file:%d.md" % i, "file", "The periwinkle grows.") for i in range(3)])
        self.sql("UPDATE documents SET content_hash='same'")
        for i in range(3):
            self.assertEqual(self.check({"ok": True, "results": [{"doc_id": "file:%d.md" % i}]}), OK, i)

    def test_what_the_search_prints_on_stderr_isnt_shown(self):
        self.index(("file:a.md", "file", "The periwinkle grows."))

        def answer(kw):
            print("searching for " + kw["query"], file=sys.stderr)
            return {"ok": True, "results": [{"doc_id": "file:a.md"}]}
        self.assertEqual(self.check(answer), OK)

    def test_a_document_that_isnt_the_first_hit_is_found(self):
        for times in ((1, 2, 3, 4), (4, 3, 2, 1)):       # in one of them the word's document isn't ranked first
            with self.subTest(times=times):
                Q.wipe_home()
                self.index(*[("file:%d.md" % i, "file", " ".join(["periwinkle"] * n)) for i, n in enumerate(times)])
                self.assertEqual(self.check(), OK)

    def test_a_word_in_every_document_isnt_asked_when_a_rarer_one_is_there(self):
        self.index(*[("file:%d.md" % i, "file", "periwinkles everywhere and %s" % w) for i, w in enumerate(
            ("moss", "fern", "reed", "sage") * 20)] + [("file:z.md", "file", "nothing else")])
        self.assertEqual(self.check(), OK)

    def test_one_word_shared_by_many_documents_never_fails(self):
        self.index(*[("file:%d.md" % i, "file", "periwinkle") for i in range(400)])
        self.assertIn(self.check(), (OK, None))


class WordChecks(_Base):
    def test_thai_and_chinese_alone(self):
        for text, word in ((THAI, THAI[:8]), (CHINESE, CHINESE)):
            with self.subTest(n=len(text)):
                Q.wipe_home()
                del self.asked[:]
                self.index(("file:a.md", "file", text))
                self.assertEqual(self.check(), OK)
                self.assertEqual([r["query"] for r in self.asked], [word])

    def test_what_isnt_asked_for(self):
        for text in ("[redacted]", "[redacted: generic-api-key]", "a b c 7 12345 ab12", "AND or Not near", "", "- * _"):
            with self.subTest(text=text):
                Q.wipe_home()
                self.index(("file:a.md", "file", text))
                self.assertIsNone(self.check())
        self.assertEqual(self.asked, [])

    def test_a_placeholder_beside_a_word(self):
        self.index(("file:a.md", "file", "key [redacted: generic-api-key] [REDACTED]"))
        self.assertEqual(self.check(), OK)
        self.assertEqual([r["query"] for r in self.asked], ["key"])

    def test_scripts_that_write_vowels_as_marks(self):
        for name, text, words in MARKED:
            text, words = ("".join(map(chr, t)) for t in (text, words))
            with self.subTest(script=name):
                Q.wipe_home()
                del self.asked[:]
                self.index(("file:a.md", "file", text), ("file:b.md", "file", "A salamander sleeps."))
                self.sql("DELETE FROM fts WHERE rowid=2", "DELETE FROM chunks WHERE doc_id='file:b.md'",
                         "DELETE FROM documents WHERE doc_id='file:b.md'")
                self.assertEqual(self.check(), OK)
                self.assertEqual([r["query"] for r in self.asked], [words])

    def test_a_long_run_with_marks_is_cut_where_the_index_has_a_gap(self):
        ka, aa = chr(0x1780), chr(0x17b6)               # Khmer letters and a vowel sign, a sentence without a space
        text = (ka * 4 + aa) * 30 + ka
        self.index(("file:a.md", "file", text))
        self.assertEqual(self.check(), OK)
        self.assertEqual([r["query"] for r in self.asked], [text[:60]])
        Q.wipe_home()
        self.index(("file:a.md", "file", "x" * 80))
        self.assertIsNone(self.check(), "a run without a mark isn't cut")

    def test_letters_with_marks_of_their_own_never_fail(self):
        for text in ("x" + chr(0x30c) + "yz" + chr(0x30c), "".join(map(chr, (0x939, 0x93f, 0x928, 0x94d, 0x926, 0x940))),
                     "stra" + chr(0xdf) + "e", chr(0x1c90) * 4, "e" + chr(0x301) + "te" + chr(0x301),
                     "".join(map(chr, (0x627, 0x644, 0x633, 0x644, 0x627, 0x645))), chr(0x1f600) * 3):
            with self.subTest(text=ascii(text)):
                Q.wipe_home()
                self.index(("file:a.md", "file", text))
                self.assertIn(self.check(), (OK, None))


class OutputChecks(object):
    """The whole command, with a server of its own, in a world of its own."""

    CHILD = ("import json, sys\nsys.path[:0] = [%r]\nfrom hayfind import common as C\ndb = C.open_index()\n"
             "for i, text in enumerate(json.loads(sys.argv[1])):\n"
             "    db.execute(\"INSERT INTO documents(doc_id, source, title, date, born, date_last, path, content_hash,"
             " source_key, state, first_seen, last_seen, n_chunks, extra) VALUES (?, 'file', 'Ottoman ledger',"
             " '2026-05-10', '2026-05-10T10:00:00+00:00', '2026-05-10', ?, ?, 'k', 'live', ?, ?, 1, '{}')\", (\"file:%%d.md\" %% i, \"%%d.md\" %% i, str(i), C.now_iso(), C.now_iso()))\n"
             "    cur = db.execute(\"INSERT INTO chunks(doc_id, seq, date, ts, text, text_hash) VALUES (?, 0, '2026-05-10', NULL,"
             " ?, ?)\", (\"file:%%d.md\" %% i, text, str(i)))\n"
             "    db.execute('INSERT INTO fts(rowid, body) VALUES (?, ?)', (cur.lastrowid, C.fts_text(text)))\n"
             "db.commit()\n") % str(SRC)

    def setUp(self):
        from test_s_doctor import Doctor, tools
        self.w = w = Doctor(self)
        self.prof = w.profile(tools())
        r = w.setup("--no-deploy", HAYFIND_PROFILE=self.prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.python(self.CHILD, json.dumps(["The periwinkle grows.", "A salamander sleeps."]))

    def python(self, code, *args):
        r = subprocess.run([sys.executable, "-I", "-B", "-c", code] + list(args), env=self.env(), capture_output=True,
                           text=True, timeout=120, stdin=subprocess.DEVNULL, cwd=self.w.root)
        self.assertEqual(r.returncode, 0, r.stderr)

    def env(self):
        return self.w.env(HAYFIND_PROFILE=self.prof, HAYFIND_NO_LAUNCHD="1")

    def cli(self, *args):
        return subprocess.run([sys.executable, "-I", "-B", str(LIBEXEC / "hayfind")] + list(args), env=self.env(),
                              capture_output=True, text=True, timeout=300, stdin=subprocess.DEVNULL, cwd=self.w.root)

    def record(self):
        try:
            with open(os.path.join(self.w.state, "run", "server.json")) as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def serve(self):
        """A direct server, as a search starts one; stopped when the test ends."""
        r = self.cli("search", "--exact", "--no-log", "unrelated")
        rec = self.record()
        self.assertTrue(rec, (r.returncode, r.stdout, r.stderr))

        def stop():
            with contextlib.suppress(OSError):
                os.kill(rec["pid"], signal.SIGTERM)
            for _ in range(100):
                if self.record() is None:
                    return
                time.sleep(0.1)
        self.addCleanup(stop)

    def written(self):
        """Every byte in this world (home, state folder, logs, temp files) but the index's own."""
        got = b""
        for base, _, names in os.walk(self.w.root):
            for n in names:
                p = os.path.join(base, n)
                if not n.startswith("index.db") and os.path.isfile(p):
                    with open(p, "rb") as f:
                        got += f.read()
        self.assertIn(b"profile", got)
        return got.decode("utf-8", "replace")

    def rows(self, r):
        return [c for c in json.loads(r.stdout)["checks"] if c["id"] == "search"]

    def test_the_row_and_nothing_of_the_index_in_any_byte(self):
        self.assertEqual(self.rows(self.cli("doctor", "--json")), [], "the server job isn't installed: its row says so")
        self.assertIsNone(self.record(), "doctor started a server")
        self.serve()
        runs = [self.cli("doctor", *a) for a in ((), ("--json",), ("--share",), ("--share", "--json"))]
        for r in runs:
            self.assertIn(OK[1], r.stdout, r.stderr)
        self.assertEqual([c["level"] for c in self.rows(runs[1]) + self.rows(runs[3])], ["ok", "ok"])
        self.assertNotIn("found", " ".join(json.loads(runs[3].stdout)["kept_names"]))
        self.clean(runs)

    def test_a_miss_ends_with_exit_3_and_names_nothing(self):
        self.serve()
        db = sqlite3.connect(os.path.join(self.w.state, "index.db"))
        db.execute("DELETE FROM fts")
        db.commit()
        db.close()
        runs = [self.cli("doctor"), self.cli("doctor", "--share"), self.cli("doctor", "--json")]
        for r in runs:
            self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
            self.assertIn(DAMAGED[1], r.stdout)
        self.assertEqual([c["level"] for c in self.rows(runs[2])], ["fail"])
        self.clean(runs)

    def test_an_idle_server_is_said_everywhere_and_changes_no_exit_code(self):
        r = self.w.setup("--load", "all", HAYFIND_PROFILE=self.prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        launchctl = self.w.launchctl
        for listed, want in (("state = running", 1), ("state = not running", 1), ("state = spawn scheduled", 0),
                             (None, 0)):
            with self.subTest(listed=listed):
                with open(launchctl, "w") as f:
                    f.write("#!/bin/bash\n[ \"$1\" = print ] || exit 0\n"
                            + ("exit 113\n" if listed is None else "echo '%s'\n" % listed))
                for args in ((), ("--json",), ("--share",), ("--share", "--json")):
                    r = self.cli("doctor", *args)
                    self.assertEqual((r.returncode, r.stdout.count(IDLE[1])), (0, want), r.stdout)
                self.assertEqual([c["level"] for c in self.rows(r)], ["info"] * want)
        self.assertIsNone(self.record(), "doctor started a server")

    def test_a_server_that_doesnt_answer_is_in_the_shared_report(self):
        self.serve()
        pid = self.record()["pid"]
        os.kill(pid, signal.SIGSTOP)
        try:
            r = self.cli("doctor", "--share", "--json")
        finally:
            os.kill(pid, signal.SIGCONT)
        self.assertEqual([(c["level"], c["message"]) for c in self.rows(r)], [("warn", UNSURE + "".join(SILENT))])

    def test_a_title_that_isnt_text_is_in_no_log(self):
        self.serve()
        db = sqlite3.connect(os.path.join(self.w.state, "index.db"))
        db.execute("UPDATE documents SET title=CAST(? AS TEXT)", (b"Ottoman ledger " + bytes([255]),))
        db.commit()
        db.close()
        r = self.cli("doctor")
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn(DAMAGED[1], r.stdout)
        self.assertGreater(self.written().count("Could not decode to UTF-8"), 1, "the server met no such text")
        self.assertIn("in _search", self.written(), "the traceback is gone")
        self.clean([r])

    def clean(self, runs):
        said = "".join(r.stdout + r.stderr for r in runs) + self.written()
        for word in ("periwinkle", "salamander", "ottoman", "0.md", "1.md"):
            self.assertNotIn(word, said.casefold())
        log = os.path.join(self.w.state, "log.db")
        if os.path.exists(log):
            db = sqlite3.connect(log)
            for table in ("searches", "opens"):
                self.assertEqual(db.execute("SELECT count(*) FROM %s" % table).fetchone()[0], 0, table)
            db.close()
