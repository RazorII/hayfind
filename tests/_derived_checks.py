"""_derived_checks.py: the derived-text store, producer capture and the re-derive gate, the checks that
test_s_derived runs on /usr/bin/python3 and test_v_derived on the venv's Python.

Every tree is test_s_collect's (a temp state home and files root, common's paths patched into it). pdftotext, pdfinfo
and textutil are fakes written into a temp folder: each prints "<name> version <V>" for -v, logs every call, and
prints the file it is given (its "PDF" and "Word" files are plain text) as it is, garbled, cut short, or not at all,
or fails on a file holding a given phrase, as files beside it say ("none" for a version prints none). Each reads
runner.py's known file whatever its mode is, unless `known` says "fail", and doesn't log that call. textutil's version is
the system's, so derived.system_version is patched. gitleaks really runs. Every fixture is
invented.
"""
from __future__ import annotations

import collections
import contextlib
import json
import os
import shutil
import sqlite3
import stat
import tempfile
import unicodedata
from pathlib import Path
from unittest import mock

import test_s_collect as SC                 # noqa: E402  (its temp tree; sets the environment up)
from test_s_collect import C, L, files_reader  # noqa: E402
from _reader_process import OPEN as RP_OPEN  # noqa: E402
from hayfind import derived as D            # noqa: E402
from hayfind import notify                  # noqa: E402
from hayfind import replay as RP            # noqa: E402
from hayfind import searchlog               # noqa: E402
from hayfind.readers import runner as RUN   # noqa: E402

FAKE_TOOL = '''#!/usr/bin/python3 -IS
import os, sys, time
here = os.path.dirname(os.path.abspath(__file__))
name = os.path.basename(sys.argv[0])
def cfg(key, default):
    try:
        with open(os.path.join(here, name + "." + key)) as f:
            return f.read().strip()
    except OSError:
        return default
src = sys.argv[-2] if name == "pdftotext" else sys.argv[-1]
if sys.argv[1:] != ["-v"]:                               # runner.py's known file: whether the program works at all
    with open(src, "rb") as f:
        head = f.read(4000)
    if head == b"{\\\\rtf1\\\\ansi hayfind}" or b"Title(hayfind)" in head:
        if cfg("known", "well") == "fail":
            sys.exit(3)
        sys.stdout.write("Title: hayfind")
        sys.exit(0)
with open(os.path.join(here, "calls.log"), "a") as f:
    f.write(name + " " + " ".join(sys.argv[1:]) + "\\n")
args = sys.argv[1:]
if args == ["-v"]:
    version = cfg("version", "1.0")
    if version != "none":
        sys.stderr.write("%s version %s\\n" % (name, version))
    sys.exit(0)
time.sleep(float(cfg("sleep", "0")))
mode = cfg("mode", "clean")
if mode == "fail":
    sys.stderr.write("broken\\n")
    sys.exit(3)
with open(src, "rb") as f:
    text = f.read().decode("utf-8", "replace")
if name == "pdfinfo":                                    # a page ends with a break, as in what pdftotext prints
    sys.stdout.write("Encrypted:       no\\n" if mode == "uncounted" else "Pages:           %d\\n" % text.count("\\f"))
    sys.exit(0)
failon = cfg("failon", "")
if failon and failon in text:
    sys.stderr.write("broken\\n")
    sys.exit(3)
if mode == "half":
    text = text[:len(text) * 2 // 5]
elif mode == "garbled":
    text = "".join(chr(0xE000 + ord(c) % 64) if c.isalpha() and i % 2 else c for i, c in enumerate(text))
elif mode == "empty":
    text = ""
sys.stdout.write(text)
'''

PDF_TEXT = {
    "docs/a.pdf": "The kettle descaling guide: citric acid, one spoon per litre, boil and rinse twice.",
    "docs/b.pdf": "Warranty card for the conical burr grinder, two years from the date of purchase.",
    "docs/c.pdf": "Sourdough schedule: feed the starter at eight, mix at noon, shape in the evening.",
}
OFFICE_TEXT = {"docs/letter.docx": "Dear landlord, the kitchen tap drips again since Monday morning, please."}
# A Markdown file at the root, too: the files reader's access probe reads one there before the reader runs.
MD_TEXT = {"notes/plan.md": "# Plan\n\nWalk every morning for thirty minutes before breakfast, rain or shine.\n",
           "index.md": "# Index\n\nAn invented files root for the producer tests, nothing more in it.\n"}


# D.check's word for the kinds no file here is of.
TABLES = dict.fromkeys(("csv", "emlx", "keynote", "numbers", "old_sheet", "old_slides", "pages", "sheet", "slides",
                        "webarchive"), "first")


class Tools(object):
    """The three fake converters in one temp folder, patched into the files reader."""

    def __init__(self):
        self.dir = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-dtool-", dir="/tmp")))
        for name in ("pdftotext", "pdfinfo", "textutil"):
            p = self.dir / name
            p.write_text(FAKE_TOOL)
            p.chmod(0o755)
        wall = self.dir / "open-wall"                    # the suite runs in a sandbox, where no other one can start
        wall.write_text(RP_OPEN)
        wall.chmod(0o755)
        self.office_version = "27.0 (A1)"
        self.patches = [mock.patch.object(RUN, "SANDBOX_EXEC", str(wall)),
                        mock.patch.object(files_reader, "PDFTOTEXT", str(self.dir / "pdftotext")),
                        mock.patch.object(files_reader, "PDFINFO", str(self.dir / "pdfinfo")),
                        mock.patch.object(files_reader, "TEXTUTIL", str(self.dir / "textutil")),
                        mock.patch.object(D, "system_version", lambda *a: self.office_version)]

    def set(self, name, key, value):
        (self.dir / ("%s.%s" % (name, key))).write_text(value)

    def calls(self):
        p = self.dir / "calls.log"
        return p.read_text().splitlines() if p.exists() else []

    def clear_calls(self):
        p = self.dir / "calls.log"
        if p.exists():
            p.unlink()

    def __enter__(self):
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *a):
        for p in reversed(self.patches):
            p.stop()
        shutil.rmtree(str(self.dir), ignore_errors=True)


def pdf_producer(version="1.0", info="1.0"):
    return {"tool": "pdftotext", "tool_version": version, "route": "layer", "packs": [],
            "engines": {"pdfinfo": info, "pdf_rules": files_reader.PDF_RULES}}


def office_producer(version="27.0 (A1)"):
    return {"tool": "textutil", "tool_version": version, "route": "layer", "engines": {}, "packs": []}


def write_world(t, pdfs=PDF_TEXT, office=OFFICE_TEXT, md=MD_TEXT):
    for rel, text in list(pdfs.items()) + list(office.items()) + list(md.items()):
        t.write(rel, text)


def remove(rel):
    """Delete a file under the files root (the reader's own _root, as the test tree set it)."""
    os.unlink(os.path.join(str(C.FIRST_ROOT), rel))


def snapshot(t):
    """What a search reads of the index: documents, chunks and the full-text rows, and the index generation."""
    db = sqlite3.connect(str(C.P.index_db))
    try:
        return {"docs": sorted(db.execute("SELECT doc_id, source, title, path, content_hash, source_key, state, "
                                          "n_chunks, extra FROM documents")),
                "chunks": sorted(db.execute("SELECT chunk_id, doc_id, seq, text, text_hash, redactions FROM chunks")),
                "fts": sorted(db.execute("SELECT rowid, body FROM fts")),
                "gen": db.execute("SELECT value FROM meta WHERE key='index_gen'").fetchone()}
    finally:
        db.close()


def doc_producers(t):
    db = sqlite3.connect(str(C.P.index_db))
    try:
        return dict(db.execute("SELECT doc_id, producer_key FROM doc_producer"))
    finally:
        db.close()


def store_rows(sql, *args):
    con = sqlite3.connect(str(D.path()))
    try:
        return con.execute(sql, args).fetchall()
    finally:
        con.close()


def fts_hits(word):
    db = sqlite3.connect(str(C.P.index_db))
    try:
        return sorted(d for (d,) in db.execute("SELECT c.doc_id FROM fts JOIN chunks c ON c.chunk_id = fts.rowid "
                                               "WHERE fts MATCH ?", (word,)))
    finally:
        db.close()


def queue(kind=None, state=None):
    sql, args = "SELECT doc_id FROM rederive_queue WHERE 1=1", []
    if kind:
        sql += " AND source_kind=?"
        args.append(kind)
    if state:
        sql += " AND state=?"
        args.append(state)
    return sorted(d for (d,) in store_rows(sql, *args))


def events(kind=None):
    out = []
    for f in sorted(C.P.logs.glob("events-*.jsonl")) if C.P.logs.is_dir() else []:
        for line in f.read_text().splitlines():
            e = json.loads(line)
            if kind is None or e["kind"] == kind:
                out.append(e)
    return out


def add_found(doc_id, query="kettle descaling", search_id=1, qvec=None):
    """One logged search that ended in doc_id (an explicit `used` mark); qvec: its query vector's bytes, if any."""
    db = searchlog.open_log()
    try:
        db.execute("INSERT INTO searches(search_id, ts, asker, initiator, query, mode, mode_used, scope, k, vec_top, "
                   "shown, qvec, embed_model) VALUES (?, ?, 'test', 'claude', ?, 'full', 'full', '{}', 8, '[]', '[]', "
                   "?, ?)", (search_id, C.now_iso(), query, qvec, "main@test" if qvec else None))
        db.execute("INSERT INTO outcomes(search_id, ts, outcome, doc_ids) VALUES (?, ?, 'used', ?)",
                   (search_id, C.now_iso(), json.dumps([doc_id])))
        db.commit()
    finally:
        db.close()


@contextlib.contextmanager
def world():
    """A temp tree with the fake converters, the derived module's per-process memory cleared, alerts recorded."""
    alerts = []
    with SC.Tree() as t, Tools() as tools, \
            mock.patch.object(notify, "alert", lambda kind, subject, body="", **kw: alerts.append((kind, subject))
                              or "dry run"), \
            mock.patch.object(D, "_MADE", {}), mock.patch.object(D, "_NOTED", set()), \
            mock.patch.object(D, "_RUN", {"run": None, "values": {}, "misses": {}}):
        t.tools, t.alerts_sent = tools, alerts
        yield t


def quiet(*a, **k):
    pass


class DerivedChecks(object):
    """Mixed into a unittest.TestCase by the two test files."""

    # ---------------------------------------------------------------- producers and keys

    def test_producer_key_is_the_sha256_of_the_canonical_json(self):
        import hashlib
        p = dict(pdf_producer("26.11.0"), engines={"pdfinfo": "26.11.0"})
        text = ('{"engines":{"pdfinfo":"26.11.0"},"packs":[],"route":"layer","tool":"pdftotext",'
                '"tool_version":"26.11.0"}')
        self.assertEqual(D.canonical(p), text)
        self.assertEqual(D.producer_key(p), hashlib.sha256(text.encode("utf-8")).hexdigest())
        self.assertEqual(D.producer_key(dict(reversed(list(p.items())))), D.producer_key(p))
        nfd = dict(p, tool=unicodedata.normalize("NFD", "pdft" + chr(0xF6) + "text"))
        nfc = dict(p, tool="pdft" + chr(0xF6) + "text")
        self.assertEqual(D.producer_key(nfd), D.producer_key(nfc))
        self.assertIn(chr(0xF6), D.canonical(nfc))                 # not ASCII-escaped
        keys = {D.producer_key(p)}
        for change in ({"tool_version": "26.12.0"}, {"route": "ocr"}, {"engines": {"pdfinfo": "26.12.0"}},
                       {"packs": [{"id": "th", "version": 1}]}, {"tool": "pdfintake"}, {"tool_version": None}):
            keys.add(D.producer_key(dict(p, **change)))
        self.assertEqual(len(keys), 7)
        self.assertEqual(D.producer_key({"tool": "x", "route": "layer"}),
                         D.producer_key({"tool": "x", "route": "layer", "tool_version": None, "engines": {},
                                         "packs": []}))
        for bad in (None, [], {"route": "layer"}, {"tool": "", "route": "layer"}, {"tool": "x"},
                    {"tool": "x", "route": "layer", "tool_version": 26}, {"tool": "x", "route": "layer", "packs": {}}):
            with self.assertRaises(ValueError):
                D.producer_key(bad)

    def test_tool_version_reads_the_version_line(self):
        with Tools() as tools:
            tools.set("pdftotext", "version", "26.11.0")
            self.assertEqual(D.tool_version(files_reader.PDFTOTEXT), "26.11.0")
            self.assertIsNone(D.tool_version("/nonexistent/not-on-path/pdftotext"))
            self.assertIsNone(D.tool_version(str(tools.dir / "textutil"), ("-convert",)))
        plist = Path(tempfile.mkdtemp(prefix="hf-dsv-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(plist), True)
        import plistlib
        with open(str(plist / "v.plist"), "wb") as f:
            plistlib.dump({"ProductVersion": "27.2.1", "ProductBuildVersion": "26B131"}, f)
        self.assertEqual(D.system_version(str(plist / "v.plist")), "27.2.1 (26B131)")
        self.assertIsNone(D.system_version(str(plist / "missing.plist")))

    def test_once_per_run(self):
        n = []
        with mock.patch.object(D, "_RUN", {"run": None, "values": {}}):
            read = lambda: n.append(1) or len(n)        # noqa: E731
            self.assertEqual([D.once_per_run("r1", "x", read) for _ in range(3)], [1, 1, 1])
            self.assertEqual(D.once_per_run("r2", "x", read), 2)
            self.assertEqual(D.once_per_run(None, "x", read), 3)
            self.assertEqual(D.once_per_run(None, "x", read), 4)
        with mock.patch.object(D, "_RUN", {"run": None, "values": {}, "misses": {}}):
            reads = []
            unknown = lambda: reads.append(1)           # noqa: E731  (a version read that names none)
            self.assertEqual([D.once_per_run("r3", "y", unknown) for _ in range(5)], [None] * 5)
            self.assertEqual(len(reads), D.VERSION_TRIES)     # read again, then taken as the run's answer
            answers = iter([None, "2.0", "3.0"])
            self.assertEqual([D.once_per_run("r4", "z", lambda: next(answers)) for _ in range(3)], [None, "2.0", "2.0"])

    # ---------------------------------------------------------------- the store

    def test_the_store_has_the_contract_tables_and_is_private(self):
        with world():
            with self.assertRaises(FileNotFoundError):
                D.open_store(readonly=True)
            con = D.open_store()
            con.close()
            self.assertEqual(stat.S_IMODE(os.stat(str(D.path())).st_mode), 0o600)
            cols = lambda t: [r[1] for r in store_rows("PRAGMA table_info(%s)" % t)]    # noqa: E731
            self.assertEqual(cols("derived_text"), ["source_sha256", "unit", "anchor", "producer_key", "producer",
                                                    "lang", "lang_basis", "speaker", "text", "quality", "made_at",
                                                    "stale"])
            pk = sorted((r[5], r[1]) for r in store_rows("PRAGMA table_info(derived_text)") if r[5])
            self.assertEqual([c for _, c in pk], ["source_sha256", "unit", "anchor", "producer_key"])
            self.assertEqual(cols("producer_current"), ["source_kind", "producer_key"])
            self.assertEqual(cols("seen_paths"), ["path", "source_sha256", "size", "mtime_ns"])
            self.assertEqual(store_rows("SELECT value FROM meta WHERE key='schema_version'"), [("1",)])

    def test_text_records_seen_paths_forgetting_and_stale(self):
        sha = lambda c: c * 64                            # noqa: E731
        rec = lambda s, page, text, prod: {"contract": "text-record", "contract_version": 1,   # noqa: E731
                                           "source_sha256": s, "source_kind": "scan", "unit": "page",
                                           "anchor": {"page": page}, "lang": ["en"], "lang_basis": "detected",
                                           "text": text, "producer": prod, "quality": {"flags": []}}
        v1 = {"tool": "reader", "tool_version": "1", "route": "layer"}
        v2 = dict(v1, tool_version="2")
        with world():
            con = D.open_store()
            self.addCleanup(con.close)
            with con:
                D.put_text(con, rec(sha("a"), 1, "first page", v1))
                D.put_text(con, rec(sha("a"), 2, "second page", v1))
                D.put_text(con, rec(sha("b"), 1, "another file", v1))
                D.see(con, "/x/a.pdf", sha("a"), 10, 111)
            self.assertEqual(D.unchanged(con, "/x/a.pdf", 10, 111), sha("a"))
            self.assertIsNone(D.unchanged(con, "/x/a.pdf", 10, 112))
            self.assertIsNone(D.unchanged(con, "/x/other.pdf", 10, 111))
            with self.assertRaises(ValueError):
                D.put_text(con, dict(rec(sha("a"), 1, "x", v1), producer_key="0" * 64))
            with self.assertRaises(ValueError):
                D.put_text(con, dict(rec(sha("a"), 1, "x", v1), unit="chapter"))
            self.assertEqual(D.forget(con), 1)              # b's text: no seen path points to it
            self.assertEqual(sorted(r[0] for r in con.execute("SELECT text FROM derived_text")),
                             ["first page", "second page"])
            self.assertEqual(D.note("scan", v1, con=con), "first")
            self.assertEqual(D.note("scan", v1, con=con), "same")
            self.assertEqual(D.note("scan", v2, con=con), "moved")
            self.assertEqual([r[0] for r in con.execute("SELECT stale FROM derived_text")], [1, 1])
            again = [rec(sha("a"), 1, "first page, read again", v2)]
            gone = D.replace_text(con, sha("a"), again)
            self.assertEqual(gone, 1)                       # only the page made again: page 2's old text stays
            self.assertEqual(sorted(con.execute("SELECT text, stale FROM derived_text")),
                             [("first page, read again", 0), ("second page", 1)])
            self.assertEqual(D.replace_text(con, sha("a"), again, complete=True), 1)    # the whole source: all go
            self.assertEqual(con.execute("SELECT text, stale FROM derived_text").fetchall(),
                             [("first page, read again", 0)])
            with con:
                D.unsee(con, ["/x/a.pdf"])
            self.assertEqual(D.forget(con), 1)              # its original is gone: nothing derived outlives it
            self.assertEqual(con.execute("SELECT COUNT(*) FROM derived_text").fetchone()[0], 0)

    # ---------------------------------------------------------------- collect records producers

    def test_collect_records_each_converted_documents_producer(self):
        with world() as t:
            write_world(t)
            t.collect(["file"])
            got = doc_producers(t)
            pk, ok = D.producer_key(pdf_producer()), D.producer_key(office_producer())
            self.assertEqual(got, dict([("file:" + r, pk) for r in PDF_TEXT] + [("file:docs/letter.docx", ok)]))
            self.assertNotIn("file:notes/plan.md", got)                  # read as it is: no producer
            self.assertEqual(dict(store_rows("SELECT source_kind, producer_key FROM producer_current")),
                             {"pdf": pk, "office": ok})
            self.assertEqual({k: json.loads(p) for k, p in store_rows("SELECT producer_key, producer FROM producers")},
                             {pk: pdf_producer(), ok: office_producer()})
            calls = t.tools.calls()
            self.assertEqual(calls.count("pdftotext -v"), 1)         # once per run, not per file
            self.assertEqual(calls.count("pdfinfo -v"), 1)
            self.assertEqual(sum(1 for c in calls if c.startswith("pdftotext -enc")), 3)
            self.assertEqual(queue(), [])
            t.tools.clear_calls()
            t.collect(["file"])                                   # nothing changed: nothing converted or read
            self.assertEqual(t.tools.calls(), [])
            self.assertEqual(doc_producers(t), got)
            # a file that no longer converts loses its producer; a deleted one loses its row with it
            t.tools.set("pdftotext", "mode", "fail")
            t.write("docs/b.pdf", PDF_TEXT["docs/b.pdf"] + " Changed.")
            remove("docs/c.pdf")
            t.collect(["file"])
            got = doc_producers(t)
            self.assertNotIn("file:docs/b.pdf", got)
            self.assertNotIn("file:docs/c.pdf", got)
            self.assertEqual(got["file:docs/a.pdf"], pk)

    def test_a_new_run_reads_the_versions_again(self):
        with world() as t:
            write_world(t)
            t.collect(["file"])
            t.tools.set("pdftotext", "version", "2.0")
            t.write("docs/a.pdf", PDF_TEXT["docs/a.pdf"] + " Changed.")
            t.collect(["file"])
            self.assertEqual(t.tools.calls().count("pdftotext -v"), 2)
            self.assertEqual(doc_producers(t)["file:docs/a.pdf"], D.producer_key(pdf_producer("2.0")))

    def test_recording_producers_changes_no_chunk_doc_id_or_fts_row(self):
        with world() as t:
            write_world(t)
            t.collect(["file"])
            with_ = snapshot(t)
            self.assertTrue(doc_producers(t))
            for p in (C.P.index_db, D.path()):
                for suffix in ("", "-wal", "-shm"):
                    with contextlib.suppress(FileNotFoundError):
                        os.unlink(str(p) + suffix)
            with mock.patch.object(D, "made_by", lambda *a: None):
                t.collect(["file"])
            self.assertEqual(doc_producers(t), {})
            self.assertEqual(snapshot(t), with_)

    def test_an_index_without_the_table_and_a_broken_store_never_stop_a_write(self):
        with world() as t:
            db = sqlite3.connect(":memory:")
            self.addCleanup(db.close)
            from hayfind import schema
            db.executescript(schema.SCHEMA_V1)
            doc = C.Doc(doc_id="file:x.pdf", source="file", title="x", date=None, date_last=None, path="x.pdf",
                        content_hash="h", source_key="k", chunks=[C.ChunkIn(0, "File: x.pdf\nbody", None)],
                        born="2026-01-01T00:00:00+00:00")
            D.made_by(doc.doc_id, doc.content_hash, "pdf", pdf_producer())
            self.assertEqual(L.replace_doc(db, doc), (1, 0))
            self.assertIsNone(D.peek(doc.doc_id, doc.content_hash))   # taken, though nothing was recorded
            write_world(t)
            os.mkdir(str(D.path()))                                   # a store that can't be opened
            res = t.collect(["file"])
            self.assertTrue(res["ok"])
            self.assertEqual(len(doc_producers(t)), 4)
            self.assertEqual(len(events("producer-note-failed")), 2)    # once per producer (pdf, office), not per file

    # ---------------------------------------------------------------- a producer bump fills the queue

    def test_a_pdftotext_bump_queues_exactly_its_documents(self):
        with world() as t:
            write_world(t)
            t.collect(["file"])
            t.tools.set("pdftotext", "version", "2.0")
            self.assertEqual(D.check(out=quiet), dict(TABLES, pdf="moved", office="same", eml="first"))
            self.assertEqual(queue("pdf"), sorted("file:" + r for r in PDF_TEXT))
            self.assertEqual(queue("office"), [])
            self.assertEqual(dict(store_rows("SELECT source_kind, producer_key FROM producer_current"))["pdf"],
                             D.producer_key(pdf_producer("2.0")))
            self.assertEqual(set(r[0] for r in store_rows("SELECT from_key FROM rederive_queue")),
                             {D.producer_key(pdf_producer())})
            moved = events("producer-moved")
            self.assertEqual([(e["source_kind"], e["version"], e["queued"]) for e in moved], [("pdf", "2.0", 3)])
            self.assertEqual(D.check(out=quiet), dict.fromkeys(("pdf", "office", "eml") + tuple(TABLES), "same"))
            self.assertEqual(len(events("producer-moved")), 1)
            # textutil comes with the system: a system update moves it, and queues only the Word file
            t.tools.office_version = "27.1 (B2)"
            self.assertEqual(D.check(out=quiet)["office"], "moved")
            self.assertEqual(queue("office"), ["file:docs/letter.docx"])
            self.assertEqual(queue("pdf"), sorted("file:" + r for r in PDF_TEXT))

    def test_a_bump_seen_by_collect_queues_the_others_and_not_the_changed_file(self):
        with world() as t:
            write_world(t)
            t.collect(["file"])
            t.tools.set("pdftotext", "version", "2.0")
            t.write("docs/b.pdf", PDF_TEXT["docs/b.pdf"] + " Changed.")
            t.collect(["file"])
            self.assertEqual(queue("pdf"), ["file:docs/a.pdf", "file:docs/c.pdf"])
            # a queued file that changes is made by the new version anyway and leaves the queue
            t.write("docs/a.pdf", PDF_TEXT["docs/a.pdf"] + " Changed.")
            t.collect(["file"])
            con = D.open_store()
            try:
                self.assertEqual(D.prune(con), 1)
                self.assertEqual(D.queued(con, "pdf"), ["file:docs/c.pdf"])
            finally:
                con.close()

    def test_documents_no_row_names_are_queued_as_unknown_at_a_move(self):
        with world() as t:
            write_world(t)
            with mock.patch.object(D, "made_by", lambda *a: None):     # as in an index made before rows were kept
                t.collect(["file"])
            self.assertEqual(doc_producers(t), {})
            db = sqlite3.connect(str(C.P.index_db))
            try:
                self.assertEqual(sorted(files_reader.documents_of(db, "pdf")), sorted("file:" + r for r in PDF_TEXT))
                self.assertEqual(files_reader.documents_of(db, "office"), ["file:docs/letter.docx"])
                self.assertEqual(files_reader.documents_of(db, "image"), [])
            finally:
                db.close()
            self.assertEqual(D.check(out=quiet), dict(TABLES, pdf="first", office="first", eml="first"))
            # a first producer moves nothing, but one that names hayfind's rules queues what older rules read
            self.assertEqual(queue(), sorted("file:" + r for r in PDF_TEXT))
            t.tools.set("pdftotext", "version", "2.0")
            t.write("docs/b.pdf", PDF_TEXT["docs/b.pdf"] + " Changed.")
            t.collect(["file"])                                        # b is made by 2.0; a and c by an unknown one
            self.assertEqual(queue("pdf"), ["file:docs/a.pdf", "file:docs/c.pdf"])
            self.assertEqual({r[0] for r in store_rows("SELECT from_key FROM rederive_queue")}, {D.UNKNOWN})
            self.assertEqual(queue("office"), [])
            t.tools.office_version = "27.1 (B2)"
            self.assertEqual(D.check(out=quiet)["office"], "moved")
            self.assertEqual(queue("office"), ["file:docs/letter.docx"])
            t.write("docs/a.pdf", PDF_TEXT["docs/a.pdf"] + " Changed.")
            t.collect(["file"])
            con = D.open_store()
            try:
                self.assertEqual(D.prune(con), 1)                      # a has a producer now
                self.assertEqual(D.queued(con, "pdf"), ["file:docs/c.pdf"])
            finally:
                con.close()
            self.assertEqual(D.gate(out=quiet), {"office": ("skip", "same"), "pdf": ("skip", "same")})

    def test_a_missing_converter_is_not_a_producer(self):
        with world() as t:
            write_world(t)
            t.collect(["file"])
            with mock.patch.object(files_reader, "PDFTOTEXT", "/nonexistent/not-on-path/pdftotext"):
                self.assertEqual(D.check(out=quiet), dict(TABLES, office="same", eml="first"))
            self.assertEqual(queue(), [])

    # ---------------------------------------------------------------- the gate

    def bumped(self, t, before="clean", after="clean", pdfs=PDF_TEXT):
        t.tools.set("pdftotext", "mode", before)
        write_world(t, pdfs=pdfs)
        t.collect(["file"])
        t.tools.set("pdftotext", "version", "2.0")
        t.tools.set("pdftotext", "mode", after)
        D.check(out=quiet)

    def test_a_worse_sample_leaves_the_queue_unapplied_and_is_logged_once(self):
        with world() as t:
            self.bumped(t, "clean", "garbled")
            before = snapshot(t)
            res = D.gate(out=quiet)
            self.assertEqual(res, {"pdf": ("skip", "worse")})
            self.assertEqual(queue("pdf", "skipped"), sorted("file:" + r for r in PDF_TEXT))
            self.assertEqual(queue(state="released"), [])
            self.assertEqual(store_rows("SELECT COUNT(*) FROM rederive_sample"), [(0,)])
            self.assertEqual(D.apply(out=quiet), {"done": 0, "changed": 0, "failed": 0, "left": 0})
            self.assertEqual(snapshot(t), before)                  # chunks, ids, fts and generation untouched
            skipped = events("rederive-skipped")
            self.assertEqual(len(skipped), 1)
            self.assertEqual((skipped[0]["source_kind"], skipped[0]["reason"], skipped[0]["n"]), ("pdf", "worse", 3))
            self.assertGreater(skipped[0]["garbled_new"], skipped[0]["garbled_old"])
            self.assertEqual([k for k, _ in t.alerts_sent], ["rederive-skipped-pdf"])
            self.assertEqual(D.gate(out=quiet), {})                 # decided once: no second sample, log or alert
            con = D.open_store()                                     # nor a decision on a sample left behind
            try:
                key = D.current(con, "pdf")[0]
                with con:
                    con.execute("UPDATE rederive_queue SET state='queued' WHERE doc_id='file:docs/a.pdf'")
                    con.execute("INSERT INTO rederive_sample(source_kind, to_key, doc_id, chunks, made_at) VALUES "
                                "('pdf', ?, 'file:docs/a.pdf', '[]', 'x')", (key,))
                self.assertEqual(D.decide(con=con, out=quiet), {})
                with con:
                    con.execute("UPDATE rederive_queue SET state='skipped' WHERE doc_id='file:docs/a.pdf'")
                    con.execute("DELETE FROM rederive_sample")
            finally:
                con.close()
            self.assertEqual(len(events("rederive-skipped")), 1)
            self.assertEqual(len(t.alerts_sent), 1)
            self.assertEqual(snapshot(t), before)
            v = store_rows("SELECT verdict, reason, score FROM rederive_verdict")
            self.assertEqual([(a, b) for a, b, _ in v], [("skip", "worse")])
            self.assertIn("garbled_text", json.loads(v[0][2])["flagged"])
            # the next version gets its own chance
            t.tools.set("pdftotext", "version", "3.0")
            t.tools.set("pdftotext", "mode", "clean")
            D.check(out=quiet)
            self.assertEqual(queue("pdf", "queued"), sorted("file:" + r for r in PDF_TEXT))

    def test_a_better_sample_releases_and_apply_re_derives(self):
        with world() as t:
            self.bumped(t, "garbled", "clean")
            ids_before = [d[0] for d in snapshot(t)["docs"]]
            gen = snapshot(t)["gen"]
            self.assertEqual(D.gate(out=quiet), {"pdf": ("release", "better")})
            self.assertEqual(queue("pdf", "released"), sorted("file:" + r for r in PDF_TEXT))
            self.assertEqual(t.alerts_sent, [])
            self.assertEqual(len(events("rederive-released")), 1)
            self.assertEqual(D.apply(limit=1, out=quiet), {"done": 1, "changed": 1, "failed": 0, "left": 2})
            self.assertEqual(D.apply(minutes=0, out=quiet), {"done": 0, "changed": 0, "failed": 0, "left": 2})
            self.assertEqual(D.apply(out=quiet), {"done": 2, "changed": 2, "failed": 0, "left": 0})
            after = snapshot(t)
            self.assertEqual([d[0] for d in after["docs"]], ids_before)
            self.assertNotEqual(after["gen"], gen)
            for rel, text in PDF_TEXT.items():
                self.assertEqual(t.texts("file:" + rel), ["File: %s\n%s" % (rel, text)])
            self.assertEqual(set(doc_producers(t)[d] for d in ("file:" + r for r in PDF_TEXT)),
                             {D.producer_key(pdf_producer("2.0"))})
            hits = sqlite3.connect(str(C.P.index_db)).execute(
                "SELECT c.doc_id FROM fts JOIN chunks c ON c.chunk_id = fts.rowid WHERE fts MATCH 'descaling'").fetchall()
            self.assertEqual(hits, [("file:docs/a.pdf",)])
            self.assertEqual(queue("pdf", "done"), sorted("file:" + r for r in PDF_TEXT))
            self.assertEqual(D.apply(out=quiet), {"done": 0, "changed": 0, "failed": 0, "left": 0})

    def test_the_same_text_is_skipped_quietly(self):
        with world() as t:
            self.bumped(t, "clean", "clean")
            self.assertEqual(D.gate(out=quiet), {"pdf": ("skip", "same")})
            self.assertEqual(t.alerts_sent, [])
            self.assertEqual(len(events("rederive-skipped")), 1)

    def test_a_sample_is_30_documents_and_prefers_found_ones(self):
        many = dict(("docs/n%02d.pdf" % i, "Invented note number %d about a kitchen gadget and its manual." % i)
                    for i in range(35))
        with world() as t:
            self.bumped(t, "clean", "clean", pdfs=many)
            add_found("file:docs/n07.pdf")
            t.tools.clear_calls()
            self.assertEqual(D.sample(out=quiet), {"pdf": 30})
            self.assertEqual(sum(1 for c in t.tools.calls() if c.startswith("pdftotext -enc")), 30)
            sampled = [d for (d,) in store_rows("SELECT doc_id FROM rederive_sample")]
            self.assertEqual(len(sampled), 30)
            self.assertIn("file:docs/n07.pdf", sampled)
            self.assertEqual(D.sample(out=quiet), {})                # one sample per version
            self.assertEqual(D.decide(out=quiet), {"pdf": ("skip", "same")})

    def test_pick(self):
        docs = ["d%02d" % i for i in range(40)]
        found = {"d03": 1, "d17": 5, "d30": 2}
        p = D.pick(docs, found, 30)
        self.assertEqual(len(p), 30)
        self.assertEqual(p[:3], ["d17", "d30", "d03"])
        self.assertEqual(D.pick(list(reversed(docs)), found, 30), p)
        self.assertEqual(len(set(p)), 30)
        self.assertEqual(D.pick(docs, {d: 1 for d in docs}, 4)[:2], D.pick(docs, {d: 1 for d in docs}, 4)[:2])
        self.assertEqual(len([d for d in D.pick(docs, {d: 1 for d in docs}, 10) if d in docs]), 10)
        self.assertEqual(D.pick(docs[:2], {}, 30), sorted(docs[:2], key=lambda d: __import__("hashlib")
                                                          .sha256(d.encode()).hexdigest()))

    def test_ranks_decide_when_quality_ties(self):
        rows = {"worse": [(1, "file:docs/a.pdf", 1, 4), (2, "file:docs/a.pdf", 2, 2)],
                "better": [(1, "file:docs/a.pdf", 5, 1)]}
        for want, verdict in (("worse", ("skip", "worse")), ("better", ("release", "better"))):
            with world() as t:
                self.bumped(t, "clean", "clean")
                seen = []

                def ranker(idx, new_chunks, want=want):
                    seen.append(sorted(new_chunks))
                    self.assertIsNotNone(idx)
                    return rows[want]
                self.assertEqual(D.gate(ranker=ranker, out=quiet), {"pdf": verdict})
                self.assertEqual(seen, [sorted("file:" + r for r in PDF_TEXT)])
                score = json.loads(store_rows("SELECT score FROM rederive_verdict")[0][0])
                self.assertEqual(score["rank"], RP.rank_summary(rows[want]))

    def test_judge(self):
        base = {"flags_old": 2, "flags_new": 2, "garbled_old": 0.01, "garbled_new": 0.01, "rank": None}
        cases = [({}, ("skip", "same")),
                 ({"flags_new": 1}, ("release", "same, fewer flags")),
                 ({"flags_new": 3}, ("skip", "worse")),
                 ({"garbled_new": 0.002}, ("release", "better")),
                 ({"garbled_new": 0.02}, ("skip", "worse")),
                 ({"garbled_new": 0.0101}, ("skip", "same")),
                 ({"garbled_new": 0.002, "flags_new": 3}, ("skip", "worse")),
                 ({"rank": {"n": 2, "better": 2, "worse": 0}}, ("release", "better")),
                 ({"rank": {"n": 2, "better": 1, "worse": 1}}, ("skip", "same")),
                 ({"rank": {"n": 2, "better": 0, "worse": 1}, "garbled_new": 0.002}, ("skip", "worse")),
                 ({"rank": {"n": 0, "better": 0, "worse": 0}, "flags_new": 1}, ("release", "same, fewer flags"))]
        for change, want in cases:
            self.assertEqual(D.judge(dict(base, **change)), want, change)

    def test_text_quality(self):
        pua = chr(0xE001)
        self.assertEqual(RP.text_quality("short")["flags"], ["no_text_layer"])
        clean = "A plain sentence about the espresso grinder and its burrs, long enough to count."
        self.assertEqual(RP.text_quality(clean), {"chars": sum(1 for c in clean if not c.isspace()), "garbled": 0,
                                                  "flags": []})
        bad = clean + pua * 10 + chr(0xFFFD) * 5 + chr(7)
        q = RP.text_quality(bad)
        self.assertEqual(q["garbled"], 16)
        self.assertEqual(q["flags"], ["garbled_text"])
        self.assertEqual(RP.garbled_chars("tab\tline\nfeed" + chr(12) + "ok"), 0)
        qo, qn = RP.compare_texts(clean * 4, clean)
        self.assertEqual((qo["flags"], qn["flags"]), ([], ["underread"]))
        self.assertEqual(RP.rank_summary([]), {"n": 0, "better": 0, "same": 0, "worse": 0, "mrr_old": 0.0,
                                               "mrr_new": 0.0})
        self.assertEqual(RP.rank_summary([(1, "a", 2, 1), (2, "a", 1, 1), (3, "b", 1, 3)]),
                         {"n": 3, "better": 1, "same": 1, "worse": 1, "mrr_old": round((0.5 + 1 + 1) / 3, 6),
                          "mrr_new": round((1 + 1 + 1.0 / 3) / 3, 6)})

    def test_a_gone_original_leaves_the_queue_and_collect_holding_its_lock_stops_the_gate(self):
        with world() as t:
            self.bumped(t, "clean", "garbled")
            remove("docs/c.pdf")
            lock = L._lock()
            try:
                self.assertEqual(D.sample(out=quiet), {})
                self.assertEqual(store_rows("SELECT COUNT(*) FROM rederive_sample"), [(0,)])
            finally:
                os.close(lock)
            self.assertEqual(D.sample(out=quiet), {"pdf": 2})
            self.assertEqual(queue("pdf", "done"), ["file:docs/c.pdf"])
            self.assertEqual(D.decide(out=quiet), {"pdf": ("skip", "worse")})
            self.assertEqual(json.loads(store_rows("SELECT score FROM rederive_verdict")[0][0])["n"], 2)

    def test_rederive_takes_only_what_the_reader_would_read(self):
        with world() as t:
            write_world(t)
            staging = Path(tempfile.mkdtemp(prefix="hf-dstg-", dir="/tmp"))
            self.addCleanup(shutil.rmtree, str(staging), True)
            doc = files_reader.rederive("file:docs/a.pdf", staging)
            self.assertEqual(doc.chunks[0].text, "File: docs/a.pdf\n" + PDF_TEXT["docs/a.pdf"])
            self.assertEqual(D.take(doc.doc_id, doc.content_hash)[1], pdf_producer())
            for gone in ("convo:x", "file:", "file:docs/missing.pdf", "file:../outside.pdf", "file:/etc/hosts",
                         "file:data/sheet.csv"):
                self.assertIsNone(files_reader.rederive(gone, staging), gone)
            with mock.patch.object(files_reader, "MAX_BINARY_BYTES", 10):
                self.assertIsNone(files_reader.rederive("file:docs/a.pdf", staging))
            # what the walk no longer reads: a skipped folder (the profile's exclude.dir_names), hidden names, a
            # file the profile leaves out
            with mock.patch.object(files_reader, "SKIP_DIRS", set(files_reader.SKIP_DIRS) | {"docs"}):
                self.assertIsNone(files_reader.rederive("file:docs/a.pdf", staging))
            for hidden in (".private/x.pdf", "docs/.x.pdf"):
                t.write(hidden, PDF_TEXT["docs/a.pdf"])
                self.assertIsNone(files_reader.rederive("file:" + hidden, staging), hidden)
            with mock.patch.dict(C.SETTINGS, {"exclude.paths": [os.path.join(str(C.FIRST_ROOT), "docs", "a.pdf")]}):
                self.assertIsNone(files_reader.rederive("file:docs/a.pdf", staging))
                doc = files_reader.rederive("file:docs/b.pdf", staging)
                D.take(doc.doc_id, doc.content_hash)
            self.assertEqual(D._MADE, {})

    # ---------------------------------------------------------------- what a failure, a return or a search changes

    def test_a_failed_conversion_is_not_queued_by_a_bump(self):
        with world() as t:
            t.write("docs/locked.pdf", "An invented locked leaflet that the fake converter refuses to read at all.")
            t.tools.set("pdftotext", "failon", "locked leaflet")
            write_world(t)
            t.collect(["file"])
            self.assertEqual(sorted(doc_producers(t)), sorted(["file:" + r for r in PDF_TEXT] + ["file:docs/letter.docx"]))
            self.assertEqual(t.texts("file:docs/locked.pdf"), ["File: docs/locked.pdf"])
            t.tools.set("pdftotext", "version", "2.0")
            self.assertEqual(D.check(out=quiet)["pdf"], "moved")
            self.assertEqual(queue("pdf"), sorted("file:" + r for r in PDF_TEXT))       # exactly 1.0's documents
            self.assertEqual([e["queued"] for e in events("producer-moved")], [3])

    def test_a_version_that_cant_be_read_moves_nothing(self):
        with world() as t:
            write_world(t)
            t.collect(["file"])
            t.tools.set("pdftotext", "version", "none")
            for rel, text in list(PDF_TEXT.items()) + [("docs/d.pdf", PDF_TEXT["docs/a.pdf"] + " A fourth one.")]:
                t.write(rel, text + " Changed.")
            t.tools.clear_calls()
            t.collect(["file"])
            self.assertEqual(t.tools.calls().count("pdftotext -v"), D.VERSION_TRIES)   # read again, then unknown
            self.assertEqual(events("producer-moved"), [])
            self.assertEqual(sorted(doc_producers(t)), ["file:docs/letter.docx"])      # made, but by nobody named
            self.assertEqual(D.check(out=quiet), dict(TABLES, office="same", eml="first"))   # check reads it the same way
            self.assertEqual(queue(), [])
            t.tools.set("pdftotext", "version", "1.0")
            self.assertEqual(D.check(out=quiet)["pdf"], "same")                        # which rules read them, nobody
            self.assertEqual(queue(), ["file:" + r for r in sorted(list(PDF_TEXT) + ["docs/d.pdf"])])     # says
            t.tools.set("pdftotext", "version", "2.0")                                 # a real move: they have text
            self.assertEqual(D.check(out=quiet)["pdf"], "moved")
            self.assertEqual(sorted(store_rows("SELECT doc_id, from_key FROM rederive_queue")),
                             [("file:" + r, D.UNKNOWN) for r in sorted(list(PDF_TEXT) + ["docs/d.pdf"])])

    def test_a_conversion_failing_in_the_full_re_derive_keeps_the_indexed_text(self):
        with world() as t:
            self.bumped(t, "garbled", "clean")
            self.assertEqual(D.gate(out=quiet), {"pdf": ("release", "better")})
            before, producers = snapshot(t), doc_producers(t)
            t.tools.set("pdftotext", "mode", "fail")             # a crash or a timeout in the heavy window
            for run in range(D.APPLY_TRIES):
                left = 3 if run < D.APPLY_TRIES - 1 else 0
                self.assertEqual(D.apply(out=quiet), {"done": 0, "changed": 0, "failed": 3, "left": left})
                self.assertEqual(snapshot(t), before)            # chunks, ids, fts and generation untouched
                self.assertEqual(doc_producers(t), producers)
            self.assertEqual(queue("pdf", "skipped"), sorted("file:" + r for r in PDF_TEXT))
            self.assertEqual(queue("pdf", "done"), [])
            failed = events("rederive-convert-failed")
            self.assertEqual([(e["n"], e["given_up"]) for e in failed], [(3, 0), (3, 0), (3, 3)])
            self.assertFalse({"path", "doc_id", "error"} & set(failed[0]))      # counts only

    def test_one_document_failing_in_the_full_re_derive_keeps_its_text_and_the_rest_go_on(self):
        long = {rel: (text + " ") * 4 for rel, text in PDF_TEXT.items()}
        with world() as t:
            self.bumped(t, "half", "clean", pdfs=long)            # underread before, whole after: fewer flags
            self.assertEqual(D.gate(out=quiet), {"pdf": ("release", "same, fewer flags")})
            b = "file:docs/b.pdf"
            texts, row = t.texts(b), doc_producers(t)[b]
            self.assertEqual(fts_hits("warranty"), [b])
            t.tools.set("pdftotext", "failon", "Warranty card")
            self.assertEqual(D.apply(out=quiet), {"done": 2, "changed": 2, "failed": 1, "left": 1})
            self.assertEqual(t.texts(b), texts)
            self.assertEqual(fts_hits("warranty"), [b])
            self.assertEqual(doc_producers(t)[b], row)
            self.assertEqual(queue("pdf", "released"), [b])
            t.tools.set("pdftotext", "failon", "")                # it converts again at the next run
            self.assertEqual(D.apply(out=quiet), {"done": 1, "changed": 1, "failed": 0, "left": 0})
            self.assertEqual(t.texts(b), ["File: docs/b.pdf\n" + long["docs/b.pdf"].strip()])

    def test_the_full_re_derive_says_when_another_scanner_read_its_texts(self):
        """What it stores was scanned by today's program. The index's mark names one that read everything stored: with
        another one it goes, and the next collect reads everything again; the re-derive itself notes nothing."""
        with world() as t:
            self.bumped(t, "half", "clean", pdfs={rel: (text + " ") * 4 for rel, text in PDF_TEXT.items()})
            D.gate(out=quiet)
            db = C.open_index()
            C.meta_set(db, "scanned_by", "another 0123456789abcdef")
            db.commit()
            db.close()
            self.assertEqual(D.apply(out=quiet)["done"], 3)
            db = C.open_index()
            self.assertIsNone(C.meta_get(db, "scanned_by"))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM scan_again").fetchone(), (0,))
            db.close()

    def test_new_text_without_a_text_layer_never_replaces_indexed_text(self):
        with world() as t:
            self.bumped(t, "garbled", "clean")
            self.assertEqual(D.gate(out=quiet), {"pdf": ("release", "better")})
            before = snapshot(t)
            t.tools.set("pdftotext", "mode", "empty")
            self.assertEqual(D.apply(out=quiet), {"done": 0, "changed": 0, "failed": 3, "left": 0})
            self.assertEqual(snapshot(t), before)
            self.assertEqual(queue("pdf", "skipped"), sorted("file:" + r for r in PDF_TEXT))    # as it would again

    def test_a_version_that_comes_back_gives_its_new_queue_its_verdict(self):
        with world() as t:
            self.bumped(t, "garbled", "clean")
            self.assertEqual(D.gate(out=quiet), {"pdf": ("release", "better")})
            t.tools.set("pdftotext", "version", "3.0")
            D.check(out=quiet)
            t.tools.set("pdftotext", "version", "2.0")           # back to the released version
            D.check(out=quiet)
            self.assertEqual(queue("pdf", "released"), sorted("file:" + r for r in PDF_TEXT))
            self.assertEqual(queue("pdf", "queued"), [])
            self.assertEqual(D.gate(out=quiet), {})
            self.assertEqual(D.apply(out=quiet), {"done": 3, "changed": 3, "failed": 0, "left": 0})
            for rel, text in PDF_TEXT.items():
                self.assertEqual(t.texts("file:" + rel), ["File: %s\n%s" % (rel, text)])
        with world() as t:
            self.bumped(t, "clean", "garbled")
            self.assertEqual(D.gate(out=quiet), {"pdf": ("skip", "worse")})
            t.tools.set("pdftotext", "version", "3.0")
            D.check(out=quiet)
            t.tools.set("pdftotext", "version", "2.0")           # back to the skipped version
            D.check(out=quiet)
            self.assertEqual(queue("pdf", "skipped"), sorted("file:" + r for r in PDF_TEXT))
            self.assertEqual(D.status()["kinds"]["pdf"]["queue"], {"skipped": 3})
            self.assertEqual(len(t.alerts_sent), 1)

    def test_a_sample_walks_past_documents_it_cant_read_now(self):
        with world() as t:
            self.bumped(t, "clean", "clean")
            order = D.pick(queue("pdf"), {}, 3)
            real = files_reader.rederive

            def evicted_first_two(doc_id, staging):
                if doc_id in order[:2]:
                    raise D.Unavailable("not on disk")
                return real(doc_id, staging)
            with mock.patch.object(files_reader, "rederive", evicted_first_two):
                self.assertEqual(D.sample(n=2, out=quiet), {"pdf": 1})
                self.assertEqual(store_rows("SELECT doc_id FROM rederive_sample"), [(order[2],)])
                self.assertEqual(D.decide(out=quiet), {"pdf": ("skip", "same")})
            self.assertEqual(events("rederive-sampled")[-1]["unreadable"], 2)
            self.assertEqual(json.loads(store_rows("SELECT score FROM rederive_verdict")[0][0])["n"], 1)

    def test_a_conversion_failing_in_one_sample_run_is_tried_again_before_it_counts(self):
        with world() as t:
            self.bumped(t, "clean", "clean")
            t.tools.set("pdftotext", "failon", "Warranty card")   # once: a timeout, say
            self.assertEqual(D.gate(out=quiet), {"pdf": ("wait", "conversion retry")})
            self.assertEqual(store_rows("SELECT COUNT(*) FROM rederive_verdict"), [(0,)])
            self.assertEqual(D.decide(out=quiet), {"pdf": ("wait", "conversion retry")})
            self.assertEqual(len(events("rederive-convert-retry")), 1)
            t.tools.set("pdftotext", "failon", "")
            t.tools.clear_calls()
            self.assertEqual(D.gate(out=quiet), {"pdf": ("skip", "same")})
            self.assertEqual(sum(1 for c in t.tools.calls() if c.startswith("pdftotext -enc")), 1)   # only it again
            self.assertEqual(t.alerts_sent, [])
        with world() as t:
            self.bumped(t, "clean", "clean")
            t.tools.set("pdftotext", "failon", "Warranty card")
            self.assertEqual(D.gate(out=quiet), {"pdf": ("wait", "conversion retry")})
            real = files_reader.rederive

            def evicted_b(doc_id, staging):
                if doc_id == "file:docs/b.pdf":
                    raise D.Unavailable("not on disk")
                return real(doc_id, staging)
            with mock.patch.object(files_reader, "rederive", evicted_b):   # it can't be tried again: it stops holding on
                self.assertEqual(D.gate(out=quiet), {"pdf": ("skip", "same")})
            self.assertEqual(json.loads(store_rows("SELECT score FROM rederive_verdict")[0][0])["n"], 2)
        with world() as t:
            self.bumped(t, "clean", "clean")
            t.tools.set("pdftotext", "failon", "Warranty card")
            self.assertEqual(D.gate(out=quiet), {"pdf": ("wait", "conversion retry")})
            t.tools.set("pdftotext", "failon", "")
            from hayfind import redact as X
            real_scan = X.redact_docs

            def refuse_b(docs, staging):
                kept, counters = real_scan(docs, staging)
                return [d for d in kept if d.doc_id != "file:docs/b.pdf"], counters
            with mock.patch.object(X, "redact_docs", refuse_b):         # made, but the secret scan holds it back
                self.assertEqual(D.gate(out=quiet), {"pdf": ("skip", "same")})
        with world() as t:
            self.bumped(t, "clean", "fail")                       # it keeps failing: that is worse
            self.assertEqual(D.gate(out=quiet), {"pdf": ("wait", "conversion retry")})
            self.assertEqual(t.alerts_sent, [])
            self.assertEqual(D.gate(out=quiet), {"pdf": ("skip", "worse")})
            self.assertEqual(json.loads(store_rows("SELECT score FROM rederive_verdict")[0][0])["errors"], 3)
            self.assertEqual([k for k, _ in t.alerts_sent], ["rederive-skipped-pdf"])
            self.assertEqual(queue("pdf", "skipped"), sorted("file:" + r for r in PDF_TEXT))

    def test_a_sample_a_logged_search_found_waits_for_its_ranks(self):
        import struct
        with world() as t:
            self.bumped(t, "clean", "clean")
            add_found("file:docs/a.pdf", qvec=struct.pack("<4f", 1, 0, 0, 0))
            self.assertEqual(D.gate(out=quiet), {"pdf": ("wait", "ranks needed")})
            with mock.patch("sys.stdout"):
                self.assertEqual(D.main(["gate"]), 0)
            self.assertEqual(D.decide(out=quiet), {"pdf": ("wait", "ranks needed")})
            self.assertEqual(store_rows("SELECT COUNT(*) FROM rederive_verdict"), [(0,)])
            self.assertEqual(store_rows("SELECT COUNT(*) FROM rederive_sample"), [(3,)])
            self.assertEqual(len(events("rederive-needs-ranks")), 1)
            seen = []
            self.assertEqual(D.decide(ranker=lambda idx, new: seen.append(sorted(new)) or [], out=quiet),
                             {"pdf": ("skip", "same")})
            self.assertEqual(seen, [sorted("file:" + r for r in PDF_TEXT)])

    def test_two_gate_runs_in_one_second_read_the_versions_again(self):
        with world() as t:
            write_world(t)
            t.collect(["file"])
            t.tools.set("pdftotext", "version", "2.0")
            D.check(out=quiet)
            with mock.patch.object(D, "_stamp", lambda: "20261118-170000"):   # both runs in the same second
                self.assertEqual(D.gate(out=quiet), {"pdf": ("skip", "same")})
                t.tools.set("pdftotext", "version", "3.0")
                D.check(out=quiet)
                self.assertEqual(D.gate(out=quiet), {"pdf": ("skip", "same")})
            self.assertEqual(events("rederive-sample-moved"), [])

    def test_the_command(self):
        with world() as t:
            self.bumped(t, "clean", "garbled")
            out = []
            with mock.patch("sys.stdout", new=collections.namedtuple("W", "write flush")(out.append, lambda: None)):
                self.assertEqual(D.main(["status", "--json"]), 0)
            st = json.loads("".join(out))
            self.assertEqual(st["kinds"]["pdf"]["queue"], {"queued": 3})
            self.assertEqual(st["kinds"]["pdf"]["current"]["tool_version"], "2.0")
            with mock.patch("sys.stderr"):
                self.assertEqual(D.main(["sample", "--n", "0"]), 2)
                self.assertEqual(D.main(["nonsense"]), 2)
                self.assertEqual(D.main(["apply", "--minutes", "-1"]), 2)
                self.assertEqual(D.main(["apply", "--deadline", "23:10"]), 2)
            with mock.patch("sys.stdout"):
                self.assertEqual(D.main(["gate"]), 0)
                self.assertEqual(D.main(["apply"]), 0)
                self.assertEqual(D.main(["check"]), 0)
                self.assertEqual(D.main(["forget"]), 0)
            self.assertEqual(queue("pdf", "skipped"), sorted("file:" + r for r in PDF_TEXT))
