"""test_s_rederive_rules.py: documents that older rules of hayfind's read are made again once, though their files never
change, on /usr/bin/python3.

    scripts/run-tests.sh test_s_rederive_rules

0.1.7 reads Thai in PDFs and mail better than 0.1.6, but a file that doesn't change isn't read again by itself. So a
producer names the version of hayfind's own rules, and derived.py releases what older rules, or none, read, unless more
of a sample's documents got worse than better. Here before_017() indexes as 0.1.6 did: its PDF producer without
pdf_rules, no producer for mail, a PDF's text as pdftotext gave it, a mail's text as the email package decoded it, and
no re-derive for mail.

- TestUpgrade: a PDF with a split Thai word and a windows-874 mail are found after the upgrade, other languages and
  charsets read as before, a text that comes out the same isn't embedded again, and the next run reads nothing.
- TestTools: pdftotext changes when four of ten are done; hayfind and pdftotext change in one step, and the new
  converter is worse, then mended.
- TestHalts: a run that ends halfway, a schedule that never does heavy work, files that went, that are in iCloud
  alone, or whose disk isn't there.
- TestMail: right text that is much shorter than the misread one; an HTML body that takes too long.
- TestBack: mail that 0.1.6 indexed after a while on 0.1.7, and a store that was lost.
- TestVote: one document (a rank, a failed conversion, unreadable before and after, a lost text) never stops its kind.
- TestLost: a text that lost much of the indexed one is never stored, whatever the kind and the verdict.
- TestAgain: a done document with older rules' text again is queued again, and read once.
- TestPace: its minutes set the pace, not the limit, the kinds share the time, and apply has all its minutes whatever
  the time of day is or does.
- TestRules: rules_of, and what queues and what doesn't.

The world is _derived_checks' (a temp tree and fake converters); every fixture is invented.
"""
from __future__ import annotations

import base64
import contextlib
import datetime as dt
import email
import email.policy
import os
import signal
import sqlite3
import unicodedata
import unittest
from unittest import mock

from _derived_checks import C, D, add_found, doc_producers, events, files_reader, pdf_producer   # noqa: E402
from _derived_checks import queue, quiet, snapshot, store_rows, world                            # noqa: E402
import test_s_thai_reading as _thai                                                             # noqa: E402
from hayfind import exact, models                                                                # noqa: E402
from hayfind.readers import child, markup                                                        # noqa: E402
import _reader_process as RP                                                                     # noqa: E402

LEASE, BOOK = _thai.LEASE, _thai.BOOK
# As pdftotext gives it where a PDF places the marks by hand; no exact search finds the whole word in it.
SPLIT = BOOK[:3] + " " + BOOK[3:]
PLAIN = "The kettle descaling guide: citric acid, one spoon per litre, boil and rinse twice."


def mail(charset, body, subject=b"plain", kind="plain"):
    """An .eml's bytes: `body` (bytes) and an encoded subject, both labelled `charset`."""
    return ("From: A <a@example.com>\r\nTo: b@example.com\r\nSubject: =?%s?B?%s?=\r\nMIME-Version: 1.0\r\n"
            "Content-Type: text/%s; charset=%s\r\nContent-Transfer-Encoding: 8bit\r\n\r\n"
            % (charset, base64.b64encode(subject).decode("ascii"), kind, charset)).encode("ascii") + body


def eml_text_016(raw, on_timeout=None):
    """0.1.6's eml_text: the email package's own decoding, and UTF-8 for a charset Python doesn't know."""
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    hdr = lambda name: " ".join(str(msg.get(name, "") or "").split())        # noqa: E731
    body = ""
    for pref in (("plain",), ("html",)):
        part = msg.get_body(preferencelist=pref)
        if part is None:
            continue
        try:
            content = part.get_content()
        except Exception:
            content = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
        if pref == ("html",):
            content = markup.html_text(content)[0]
        if content.strip():
            body = content
            break
    meta = {"from": hdr("From"), "to": hdr("To"), "subject": hdr("Subject")}
    lead = "From: %s\nTo: %s\nDate: %s\nSubject: %s" % (meta["from"], meta["to"], hdr("Date"), meta["subject"])
    return lead + "\n\n" + body.strip(), meta


def bytes_of(copy):
    with open(copy, "rb") as f:
        return f.read()


def walled_016(kind, copy):
    """files.walled_text with 0.1.6's reading of a mail."""
    text, meta = eml_text_016(bytes_of(copy))
    return child.Text(text, "", tuple(meta[k] for k in ("from", "to", "subject")))


@contextlib.contextmanager
def before_017():
    """hayfind as 0.1.6 was, for this process: what it wrote then is what the upgrade finds."""
    now = files_reader.producer

    def producer(kind, ctx=None):
        p = None if kind == "eml" else now(kind, ctx)
        if p is not None:
            p["engines"].pop("pdf_rules", None)
        return p
    with mock.patch.object(files_reader, "producer", producer), \
            mock.patch.object(files_reader, "walled_text", walled_016), \
            mock.patch.object(C, "pdf_clean", lambda text: text), \
            mock.patch.dict(D.REDERIVERS), mock.patch.object(D, "_NOTED", set()):
        D.REDERIVERS.pop("eml", None)
        yield


def index_016(t, files):
    with before_017():
        for rel, data in files.items():
            t.write(rel, data)
        t.write("index.md", "# Index\n\nAn invented files root for the re-read tests, nothing more in it.\n")
        t.collect(["file"])
        D.check(out=quiet)


def hits(words):
    """The documents an exact search for `words` finds."""
    db = sqlite3.connect(str(C.P.index_db))
    try:
        return sorted({d for (d,) in db.execute(
            "SELECT c.doc_id FROM fts JOIN chunks c ON c.chunk_id = fts.rowid WHERE fts MATCH ?",
            (exact._phrase(words),))})
    finally:
        db.close()


def heavy(limit=500, **kw):
    """The re-derive steps of one heavy tick on a Mac whose logged searches wait for nothing."""
    D.check(out=quiet)
    return D.gate(out=quiet), D.apply(limit=limit, out=quiet, **kw)


def reads(t):
    return sum(1 for c in t.tools.calls() if c.startswith("pdftotext -enc"))


def hashes():
    db = sqlite3.connect(str(C.P.index_db))
    try:
        return {h for (h,) in db.execute("SELECT text_hash FROM chunks")}
    finally:
        db.close()


def states(kind):
    return dict(store_rows("SELECT state, COUNT(*) FROM rederive_queue WHERE source_kind=? GROUP BY state", kind))


def alert_bodies():
    """notify.alert's calls, which go out as they would: the body is call_args[0][2]."""
    from hayfind import notify
    return mock.patch.object(notify, "alert", wraps=notify.alert)


NOTHING = {"done": 0, "changed": 0, "failed": 0, "left": 0}
MSG_19 = ("derived: hayfind read a sample of %d %s documents again, and the new text was worse than the indexed one "
          "(%d got worse, %d better). The indexed text stays and is still searchable. You don't need to do anything: "
          "the next version of hayfind or of the converter tries again. Documents that change are still read the new way.")


class TestUpgrade(unittest.TestCase):
    def test_a_split_word_and_an_outlook_mail_are_found_with_the_files_untouched(self):
        with world() as t:
            index_016(t, {"docs/bill.pdf": "Invoice: " + SPLIT + " 40 books, due at the end of the month.",
                          "docs/plain.pdf": PLAIN,
                          "mail/lease.eml": mail("windows-874", ("Please sign: " + LEASE + " today").encode("cp874"),
                                                 LEASE.encode("cp874"))})
            files = {str(p): (p.read_bytes(), p.stat().st_mtime_ns) for p in t.files_root.rglob("*") if p.is_file()}
            self.assertEqual((hits(BOOK), hits(LEASE)), ([], []))
            self.assertNotIn("pdf_rules", store_rows("SELECT producer FROM producers WHERE source_kind='pdf'")[0][0])
            self.assertNotIn("file:mail/lease.eml", doc_producers(t))
            t.collect(["file"])                                         # the upgrade's first collect: nothing changed
            self.assertEqual((hits(BOOK), hits(LEASE)), ([], []))
            verdicts, res = heavy()
            self.assertEqual(verdicts["pdf"], ("skip", "same"))         # one space less: no signal sees it
            self.assertEqual(res, {"done": 3, "changed": 3, "failed": 0, "left": 0})
            self.assertEqual(hits(BOOK), ["file:docs/bill.pdf"])
            self.assertEqual(hits(LEASE), ["file:mail/lease.eml"])
            self.assertEqual(t.doc("file:mail/lease.eml")["title"], LEASE)
            self.assertEqual(files, {p: (open(p, "rb").read(), os.stat(p).st_mtime_ns) for p in files})
            self.assertEqual(t.alerts_sent, [])
            # nothing is read twice
            before = snapshot(t)
            t.tools.clear_calls()
            with mock.patch.object(files_reader, "rederive", side_effect=AssertionError("read again")):
                self.assertEqual(heavy(), ({}, {"done": 0, "changed": 0, "failed": 0, "left": 0}))
                t.collect(["file"])
                self.assertEqual(heavy(), ({}, {"done": 0, "changed": 0, "failed": 0, "left": 0}))
            self.assertEqual((reads(t), snapshot(t)), (0, before))
            self.assertEqual(events("rederive-older-rules"), [])

    def test_other_languages_and_charsets_read_as_before_and_keep_their_vectors(self):
        texts = {"iso-8859-1": "Der Fahrplan l\u00e4uft bis M\u00e4rz.",
                 "utf-8": "Le caf\u00e9 est ferm\u00e9 lundi.",
                 "koi8-r": "\u0414\u043e\u0433\u043e\u0432\u043e\u0440 \u043d\u0430 \u0433\u043e\u0434.",
                 "iso-2022-jp": "\u5951\u7d04\u66f8 2027", "windows-1250": "A k\u00f6nyvt\u00e1r \u0151sszel kinyit.",
                 "tis-620": LEASE + " 2027"}
        files = {"mail/%s.eml" % c: mail(c, s.encode(c), s.encode(c)) for c, s in texts.items()}
        files.update({"docs/en.pdf": PLAIN, "docs/de.pdf": texts["iso-8859-1"] * 3, "docs/ru.pdf": texts["koi8-r"] * 4,
                      "docs/ja.pdf": texts["iso-2022-jp"] * 6, "docs/th.pdf": (LEASE + " 2027 ") * 5})
        with world() as t:
            index_016(t, files)
            before, vectors = snapshot(t), hashes()
            _, res = heavy()
            self.assertEqual((res["done"], res["left"]), (len(files), 0))
            after = snapshot(t)
            strip = lambda rows: sorted(r[1:] for r in rows)            # noqa: E731  (chunk ids are new)
            self.assertEqual(strip(after["chunks"]), strip(before["chunks"]))
            self.assertEqual(strip(after["fts"]), strip(before["fts"]))
            self.assertEqual(after["docs"], before["docs"])
            self.assertEqual(hashes() - vectors, set())                 # embed.py's work list: no hash without a vector


class TestTools(unittest.TestCase):
    TEN = {"docs/%d.pdf" % i: "Bill %d: %s fee for the month, to be paid by the tenth." % (i, SPLIT)
           for i in range(10)}
    IDS = sorted("file:" + r for r in TEN)

    def test_pdftotext_changes_after_four_of_ten(self):
        with world() as t:
            index_016(t, self.TEN)
            self.assertEqual(heavy(limit=4)[1], {"done": 4, "changed": 4, "failed": 0, "left": 6})
            self.assertEqual(len(hits(BOOK)), 4)
            t.tools.set("pdftotext", "version", "2.0")
            t.tools.clear_calls()
            verdicts, res = heavy()
            self.assertEqual(verdicts, {"pdf": ("skip", "same")})
            self.assertEqual(res["done"], 6)                            # the four follow the verdict, as ever
            self.assertEqual(reads(t), 16)                              # ten sampled, six made
            self.assertEqual(hits(BOOK), self.IDS)
            self.assertEqual(states("pdf"), {"done": 6, "skipped": 4})
            t.tools.set("pdftotext", "version", "3.0")                  # and no re-read is left over for the next one
            self.assertEqual(heavy()[1]["done"], 0)

    def test_both_new_in_one_step_with_a_worse_converter(self):
        with world() as t:
            index_016(t, self.TEN)
            before = snapshot(t)
            t.tools.set("pdftotext", "version", "2.0")
            t.tools.set("pdftotext", "mode", "garbled")
            with alert_bodies() as bodies:
                for _ in range(2):
                    self.assertEqual(heavy()[1]["done"], 0)
            self.assertEqual(snapshot(t), before)                       # the old text stays
            self.assertEqual(states("pdf"), {"skipped": 10})
            self.assertEqual([k for k, _ in t.alerts_sent], ["rederive-skipped-pdf"])
            self.assertEqual(bodies.call_args[0][2], MSG_19 % (10, "pdf", 10, 0))
            t.tools.set("pdftotext", "version", "2.1")                  # the next version gets its own chance
            t.tools.set("pdftotext", "mode", "clean")
            verdicts, res = heavy()
            self.assertEqual((verdicts, res["done"]), ({"pdf": ("skip", "same")}, 10))
            self.assertEqual(hits(BOOK), self.IDS)

    def test_a_version_that_comes_back_releases_them_by_its_verdict(self):
        with world() as t:
            index_016(t, self.TEN)
            heavy(limit=4)
            t.tools.set("pdftotext", "version", "2.0")
            D.check(out=quiet)
            t.tools.set("pdftotext", "version", "1.0")                  # has its verdict: "same"
            D.check(out=quiet)
            self.assertEqual(len(queue("pdf", "released")), 6)
            self.assertEqual(heavy()[1]["done"], 6)
            self.assertEqual(hits(BOOK), self.IDS)


class TestHalts(unittest.TestCase):
    def test_a_run_that_stops_halfway_goes_on_where_it_stopped(self):
        with world() as t, mock.patch.object(D, "APPLY_BATCH", 3):
            index_016(t, TestTools.TEN)
            D.check(out=quiet)
            D.gate(out=quiet)
            real, n = files_reader.rederive, []

            def killed(doc_id, staging):
                n.append(doc_id)
                if len(n) > 4:
                    raise KeyboardInterrupt()
                return real(doc_id, staging)
            with mock.patch.object(files_reader, "rederive", killed), self.assertRaises(KeyboardInterrupt):
                D.apply(out=quiet)
            self.assertEqual(len(hits(BOOK)), 3)                       # one batch in, the fourth not stored
            self.assertEqual(len(queue("pdf", "released")), 7)
            D._MADE.clear()                                             # the process is gone
            # killed between the index's commit and the queue's: prune() sees who made them
            con = D.open_store()
            with con:
                con.execute("UPDATE rederive_queue SET state='released'")
            con.close()
            t.tools.clear_calls()
            self.assertEqual(heavy()[1], {"done": 7, "changed": 7, "failed": 0, "left": 0})
            self.assertEqual((reads(t), len(hits(BOOK))), (7, 10))
            self.assertEqual(heavy(minutes=0)[1]["done"], 0)

    def test_a_schedule_that_never_does_heavy_work_leaves_them_as_they_are(self):
        with world() as t:
            index_016(t, dict(TestTools.TEN, **{"mail/a.eml": mail("windows-874", LEASE.encode("cp874"))}))
            before = snapshot(t)
            for _ in range(3):                                          # a light tick: collect, then check
                t.collect(["file"])
                D.check(out=quiet)
            self.assertEqual(snapshot(t), before)
            self.assertEqual((states("pdf"), states("eml")), ({"queued": 10}, {"queued": 1}))
            self.assertEqual(events("rederive-older-rules"), [])
            t.write("docs/3.pdf", TestTools.TEN["docs/3.pdf"] + " Changed.")
            t.collect(["file"])                                         # a changed file is read by the new rules
            self.assertEqual(hits(BOOK), ["file:docs/3.pdf"])

    def test_files_that_went_or_are_in_icloud_alone(self):
        with world() as t:
            index_016(t, TestTools.TEN)
            os.unlink(str(t.files_root / "docs" / "0.pdf"))
            real = files_reader.rederive
            away = {"file:docs/%d.pdf" % i for i in range(1, 6)}

            def evicted(doc_id, staging):
                if doc_id in away:
                    raise D.Unavailable("not on disk")
                return real(doc_id, staging)
            with mock.patch.object(files_reader, "rederive", evicted):
                self.assertEqual(D.check(out=quiet)["pdf"], "moved")
                self.assertEqual(D.sample(n=1, out=quiet), {"pdf": 1})  # past the five, more than three tries
                self.assertEqual(D.decide(out=quiet), {"pdf": ("skip", "same")})
                for left in (7, 5, 5):              # nor does the one that went count: they never keep the others waiting
                    self.assertEqual(D.apply(limit=2, out=quiet)["left"], left)
            self.assertEqual(len(hits(BOOK)), 4)
            self.assertEqual([(e["n"], e["error"]) for e in events("rederive-unavailable")], [(5, "not on disk")] * 3)
            self.assertEqual(heavy()[1]["done"], 6)                     # back on disk; the one that went is looked for
            self.assertEqual(len(hits(BOOK)), 9)
            t.collect(["file"])
            self.assertEqual(len(t.docs("file")), 10)                   # nine and index.md: collect dropped the tenth

    def test_a_disk_that_isnt_there_keeps_its_documents_queued(self):
        with world() as t:
            index_016(t, TestTools.TEN)
            aside = t.files_root.with_name("unplugged")
            os.rename(str(t.files_root), str(aside))
            self.assertEqual(heavy()[1], {"done": 0, "changed": 0, "failed": 0, "left": 0})
            self.assertEqual(states("pdf"), {"queued": 10})
            os.rename(str(aside), str(t.files_root))
            self.assertEqual(heavy()[1]["done"], 10)
            self.assertEqual(len(hits(BOOK)), 10)

    def test_a_document_forgotten_meanwhile_isnt_stored_again(self):
        with world() as t:
            index_016(t, TestTools.TEN)
            D.check(out=quiet)
            D.gate(out=quiet)
            real = D._make_one

            def forgets(fn, kind, doc_id, staging):                     # the owner forgets 9 while 0 is made
                db = sqlite3.connect(str(C.P.index_db))
                with db:
                    for table in ("chunks", "doc_producer", "documents"):
                        db.execute("DELETE FROM %s WHERE doc_id='file:docs/9.pdf'" % table)
                db.close()
                return real(fn, kind, doc_id, staging)
            with mock.patch.object(D, "_make_one", forgets):
                self.assertEqual(D.apply(out=quiet)["changed"], 9)
            self.assertNotIn("file:docs/9.pdf", t.docs())


class TestMail(unittest.TestCase):
    def test_the_right_text_is_shorter_and_still_released(self):
        body = (LEASE + " ") * 20
        with world() as t:                                              # UTF-8 that names Windows' Latin letters
            index_016(t, {"mail/%d.eml" % i: mail("iso-8859-1", (body + str(i)).encode("utf-8")) for i in range(4)})
            old = t.texts("file:mail/0.eml")[0]
            self.assertEqual(hits(LEASE), [])
            verdicts, res = heavy()
            self.assertEqual((verdicts["eml"][1] != "worse", res["done"]), (True, 4))
            self.assertLess(len(t.texts("file:mail/0.eml")[0]) * 2, len(old))
            self.assertEqual(len(hits(LEASE)), 4)
            self.assertEqual(t.alerts_sent, [])

    def test_a_body_that_takes_too_long_never_replaces_one_that_is_there(self):
        page = b"<p>" + LEASE.encode("cp874") + b"</p><p>second line</p>"
        with world() as t:
            index_016(t, {"mail/slow.eml": mail("windows-874", page, kind="html"),
                          "mail/ok.eml": mail("windows-874", LEASE.encode("cp874"))})
            old = t.texts("file:mail/slow.eml")
            with mock.patch.object(files_reader, "walled_text", RP.here), \
                    mock.patch.object(markup, "html_text", side_effect=TimeoutError("too long")):
                for left in (1, 1, 0):
                    self.assertEqual(heavy()[1]["left"], left)
            self.assertEqual(t.texts("file:mail/slow.eml"), old)
            self.assertEqual(states("eml"), {"done": 1, "skipped": 1})
            self.assertEqual(hits(LEASE), ["file:mail/ok.eml"])

    def test_a_body_that_always_took_too_long_is_read_once(self):
        with world() as t:
            slow = mock.patch.object(markup, "html_text", side_effect=TimeoutError("too long"))
            with slow, mock.patch.object(files_reader, "walled_text", RP.here):
                with mock.patch(__name__ + ".eml_text_016", lambda raw, on_timeout=None:
                                (eml_text_016_lead(raw), {"from": "", "to": "", "subject": ""})):
                    index_016(t, {"mail/slow.eml": mail("windows-874", b"<p>x</p>", LEASE.encode("cp874"), "html")})
                self.assertEqual(heavy()[1], {"done": 1, "changed": 1, "failed": 0, "left": 0})
                self.assertEqual(hits(LEASE), ["file:mail/slow.eml"])   # its subject
                with mock.patch.object(files_reader, "rederive", side_effect=AssertionError("read again")):
                    self.assertEqual(heavy()[1]["done"], 0)


def eml_text_016_lead(raw):
    """What 0.1.6 stored of a mail whose HTML body took too long: the lead lines."""
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    return "From: %s\nTo: %s\nDate: \nSubject: %s" % (msg["From"], msg["To"], msg["Subject"])


class TestBack(unittest.TestCase):
    def test_mail_that_016_indexed_between_is_read_again(self):
        with world() as t:
            index_016(t, {"mail/a.eml": mail("windows-874", LEASE.encode("cp874")), "docs/0.pdf": PLAIN})
            heavy()
            self.assertEqual(hits(LEASE), ["file:mail/a.eml"])
            index_016(t, {"mail/b.eml": mail("windows-874", LEASE.encode("cp874"))})    # back on 0.1.6
            self.assertEqual(hits(LEASE), ["file:mail/a.eml"])
            heavy()
            self.assertEqual(hits(LEASE), ["file:mail/a.eml", "file:mail/b.eml"])
            self.assertEqual([e["queued"] for e in events("rederive-older-rules")], [1])

    def test_a_lost_store_queues_what_it_no_longer_knows(self):
        with world() as t:
            index_016(t, TestTools.TEN)
            for f in C.HOME.glob("derived.db*"):
                f.unlink()
            D._NOTED.clear()
            self.assertEqual(heavy()[1]["done"], 10)
            self.assertEqual(len(hits(BOOK)), 10)


class TestRules(unittest.TestCase):
    def test_rules_of(self):
        for v, want in (("1", 1), ("12", 12), (3, 3), (None, 0), ("", 0), ("1.2", 0), ("x", 0), ("-1", 0), ("1\n", 0)):
            self.assertEqual(D.rules_of("pdf", {"engines": {"pdf_rules": v}}), want, v)
        self.assertEqual(D.rules_of("pdf", {"engines": {"eml_rules": "2"}}), 0)
        self.assertEqual((D.rules_of("pdf", None), D.rules_of("pdf", {"engines": None})), (0, 0))

    def test_newer_rules_release_and_older_ones_never_do(self):
        with world() as t:
            t.write("mail/a.eml", mail("utf-8", b"An invented note on the boiler and its yearly service."))
            t.write("index.md", "# Index\n\nAn invented files root for the re-read tests, nothing more in it.\n")
            t.collect(["file"])
            self.assertEqual(heavy()[1]["done"], 0)                     # read by today's rules
            with mock.patch.object(files_reader, "EML_RULES", "2"):
                self.assertEqual(heavy(), ({"eml": ("skip", "same")}, {"done": 1, "changed": 1, "failed": 0,
                                                                       "left": 0}))
                self.assertEqual(D.status()["kinds"]["eml"]["current"]["rules"], 2)
            self.assertEqual(heavy()[1]["done"], 0)                     # back to 1: read by newer rules

    def test_a_kind_without_rules_is_as_before(self):
        with world() as t:
            with mock.patch.object(D, "made_by", lambda *a: None):
                index_016(t, {"docs/letter.docx": "Dear landlord, the kitchen tap drips again since Monday morning."})
            D.check(out=quiet)
            self.assertEqual(queue(), [])
            t.tools.office_version = "27.1 (B2)"
            self.assertEqual(heavy(), ({"office": ("skip", "same")}, {"done": 0, "changed": 0, "failed": 0, "left": 0}))

    def test_a_text_only_composed_isnt_worse(self):
        korean = "\uacc4\uc57d\uc11c\ub294 \uc11c\ub78d\uc5d0 \uc788\uc2b5\ub2c8\ub2e4. " * 5
        with world() as t:
            index_016(t, {"docs/k%d.pdf" % i: unicodedata.normalize("NFD", korean + str(i)) for i in range(3)})
            self.assertEqual(heavy()[0]["pdf"], ("skip", "same"))
            self.assertEqual(t.alerts_sent, [])
            self.assertEqual(doc_producers(t)["file:docs/k0.pdf"], D.producer_key(pdf_producer()))

    def test_only_a_tool_waits_for_ranks_and_not_without_an_embedder(self):
        with world() as t:
            index_016(t, TestTools.TEN)
            add_found("file:docs/0.pdf", qvec=b"\0" * 16)
            self.assertEqual(heavy()[1]["done"], 10)                    # older rules: no rank decides
            t.tools.set("pdftotext", "version", "2.0")
            self.assertEqual(heavy()[0], {"pdf": ("wait", "ranks needed")})
            with mock.patch.object(models, "MAIN", None):               # the exact tier: decide --rank never runs
                self.assertEqual(heavy()[0], {"pdf": ("skip", "same")})

    def test_a_longer_misread_text_is_no_better_than_the_right_one(self):
        right, wrong = LEASE * 4, (LEASE * 4).encode("utf-8").decode("latin-1")
        wrong = "".join(c if c.isprintable() else "x" for c in wrong)
        old, new = {"a": ["File: a\n" + right]}, {"a": ["File: a\n" + wrong]}
        self.assertEqual(D.judge(D.score(old, new, own=True)), ("skip", "same"))
        self.assertEqual(D.judge(D.score(old, new)), ("release", "same, fewer flags"))      # a converter's text

    def test_going_back_to_older_mail_rules_keeps_the_right_text(self):
        with world() as t:
            t.write("mail/a.eml", mail("iso-8859-1", ((LEASE + " ") * 20).encode("utf-8")))
            t.write("index.md", "# Index\n\nAn invented files root for the re-read tests, nothing more in it.\n")
            with mock.patch.object(files_reader, "EML_RULES", "2"):
                t.collect(["file"])
                D.check(out=quiet)

            def misread(kind, copy):
                text = walled_016(kind, copy)
                return text._replace(text="".join(c if c.isprintable() or c == "\n" else "x" for c in text.text))
            with mock.patch.object(files_reader, "walled_text", misread):
                self.assertEqual(heavy(), ({"eml": ("skip", "same")}, NOTHING))
            self.assertEqual(hits(LEASE), ["file:mail/a.eml"])


class TestVote(unittest.TestCase):
    MAILS = {"mail/%d.eml" % i: mail("windows-874", ("%s %d" % (LEASE, i)).encode("cp874")) for i in range(6)}

    def test_a_found_document_one_rank_lower(self):
        with world() as t:
            index_016(t, self.MAILS)
            D.check(out=quiet)
            D.sample(out=quiet)
            lower = lambda index, new: [(1, sorted(new)[0], 1, 2)]      # noqa: E731
            self.assertEqual(D.decide(ranker=lower, out=quiet)["eml"], ("release", "better"))
            self.assertEqual(D.apply(out=quiet)["done"], 6)
            self.assertEqual((len(hits(LEASE)), t.alerts_sent), (6, []))

    def test_a_pdf_that_always_fails(self):
        with world() as t:
            index_016(t, TestTools.TEN)
            t.tools.set("pdftotext", "failon", "Bill 3:")
            for want in ((9, 1, 1), (0, 1, 1), (0, 1, 0), (0, 0, 0)):
                res = heavy()[1]
                self.assertEqual((res["done"], res["failed"], res["left"]), want)
            self.assertEqual((states("pdf"), len(hits(BOOK))), ({"done": 9, "skipped": 1}, 9))
            self.assertEqual(t.alerts_sent, [])

    def test_mail_unreadable_before_and_after(self):
        chinese = "\u5408\u540c\u5728\u62bd\u5c49\u91cc\uff0c\u8bf7\u5728\u6708\u5e95\u4e4b\u524d\u4ed8\u6b3e"
        lost = chinese.encode("gb2312")                                 # more U+FFFD now for the same lost letters
        files = {"mail/g%d.eml" % i: mail("us-ascii", lost + b"%d" % i, lost) for i in range(8)}
        files["mail/ok.eml"] = mail("utf-8", PLAIN.encode())
        files["mail/th.eml"] = self.MAILS["mail/0.eml"]
        with world() as t:
            index_016(t, files)
            verdicts, res = heavy()
            self.assertEqual((verdicts["eml"][1] != "worse", res["left"]), (True, 0))
            self.assertEqual((hits(LEASE), t.alerts_sent), (["file:mail/th.eml"], []))

    def test_the_vote(self):
        good, bad, fine = ["f\n" + PLAIN * 2], ["f\n" + "\ufffd" * 60 + PLAIN], ["f\n" + PLAIN * 2 + "."]
        lost, worse = ["f\n" + PLAIN[:30]], ["f\n" + "\ufffd" * 80 + PLAIN]
        for pairs, want in (([(good, bad), (good, fine)], (0, 1, False)), ([(good, bad)], (0, 1, True)),
                            ([(good, lost)] * 2 + [(bad, good)], (1, 2, True)), ([(bad, worse)] * 3, (0, 0, False)),
                            ([(good, bad), (good, lost), (bad, good), (lost, good)], (2, 2, False)),
                            ([(good, []), (good, []), ([], [])], (0, 2, True)), ([], (0, 0, False))):
            v = D.vote({i: p[0] for i, p in enumerate(pairs)}, {i: p[1] for i, p in enumerate(pairs)})
            self.assertEqual((v["docs_better"], v["docs_worse"], v["stop"]), want)

    def test_two_mails_cut_inside_their_last_letter(self):
        cut = ((LEASE + " " + BOOK + " ") * 3 + LEASE).encode("utf-8")[:-1]
        files = {"mail/%02d.eml" % i: mail("utf-8", (PLAIN + str(i)).encode()) for i in range(6)}
        files.update({"mail/t%d.eml" % i: mail("windows-1251", b"%d " % i + cut) for i in range(2)})
        with world() as t:
            index_016(t, files)
            self.assertEqual(hits(LEASE), [])
            verdicts, res = heavy()
            self.assertEqual((verdicts["eml"][1] != "worse", res["done"], t.alerts_sent), (True, 8, []))
            self.assertEqual(hits(LEASE), ["file:mail/t0.eml", "file:mail/t1.eml"])

    def test_a_broken_last_character_counts_where_the_old_text_was_right(self):
        c = lambda text: ["File: x\n" + text]                            # noqa: E731
        german, thai = "Der Schl\u00fcssel liegt f\u00fcr M\u00e4rz bereit.", (LEASE + " ") * 4
        misread = thai.encode("utf-8").decode("cp1251", "ignore")
        for old, new, worse in ((misread, thai + "\ufffd", 0), (misread, thai + "\ufffd\ufffd", 1),
                                (misread, thai[:9] + "\ufffd" + thai[9:], 1), (thai, thai + "\ufffd", 1),
                                (german, german + "\ufffd", 1), (PLAIN, PLAIN + "\ufffd", 1),
                                ("$B7@Ls=q(B " * 5, thai + "\ufffd", 0), (PLAIN, "\ufffd", 1)):
            with self.subTest(old=ascii(old[:12]), new=ascii(new[-12:])):
                self.assertEqual(D.vote({"a": c(old)}, {"a": c(new)}, "eml")["docs_worse"], worse)

    def test_a_tool_alone_is_judged_as_before_beside_older_rules(self):
        with world() as t:
            index_016(t, TestTools.TEN)
            heavy(limit=4)
            t.tools.set("pdftotext", "version", "2.0")                  # four differ by it alone
            D.check(out=quiet)
            D.sample(out=quiet)
            four, seen = set(hits(BOOK)), []

            def lower(index, new):
                seen.extend(new)
                return [(1, sorted(new)[0], 1, 2)]
            with alert_bodies() as bodies:
                self.assertEqual(D.decide(ranker=lower, out=quiet), {"pdf": ("skip", "worse")})
            body = bodies.call_args[0][2]                               # the converter's own, with its figures
            self.assertIn("derived: a sample of 4 pdf documents made again", body)
            self.assertIn(" 6 documents that an older hayfind read are read again all the same.\n", body)
            self.assertEqual(set(seen), four)
            self.assertEqual(set(queue("pdf", "skipped")), four)
            self.assertEqual(D.apply(out=quiet)["done"], 6)
            self.assertEqual(len(hits(BOOK)), 10)

    def test_a_short_pdf_keeps_its_text(self):
        short = unicodedata.normalize("NFD", "Schl\u00fcssel f\u00fcr K\u00fcche & G\u00e4rtner \u00fcbergeben")
        whole = unicodedata.normalize("NFC", short)
        self.assertEqual((len(short), len(whole)), (44, 39))
        for n in (0, 3):
            with self.subTest(others=n), world() as t:
                index_016(t, dict({"docs/s.pdf": short, "docs/none.pdf": "x" * 39},
                                  **{"docs/%d.pdf" % i: PLAIN + str(i) for i in range(n)}))
                self.assertEqual(heavy(), ({"pdf": ("skip", "same")}, {"done": n + 2, "changed": n + 2, "failed": 0,
                                                                       "left": 0}))
                self.assertEqual(t.texts("file:docs/s.pdf"), ["File: docs/s.pdf\n" + whole])
                self.assertEqual(t.texts("file:docs/none.pdf"), ["File: docs/none.pdf"])


class TestLost(unittest.TestCase):
    def test_the_measure(self):
        c = lambda text: ["File: x\n" + text]                            # noqa: E731
        misread = lambda text: text.encode("utf-8").decode("latin-1")   # noqa: E731
        long = (LEASE + " ") * 30
        for old, new, want in ((PLAIN, PLAIN[:35], True), (PLAIN, PLAIN[:60], False),
                               (long, long[:len(long) // 3], True),
                               (misread(long), long, False), (long[:300] + misread(long), long[:300] + long, False),
                               (misread(long), LEASE, True), (unicodedata.normalize("NFD", long), long, False),
                               ("\ufffd" * 300, "a note", False), (PLAIN, "", True), ("", "", False),
                               ("", PLAIN, False)):
            with self.subTest(old=ascii(old[:20]), new=ascii(new[:20]), n=len(new)):
                self.assertEqual(D.lost_text(c(old), c(new)), want)

    def test_a_mail_that_lost_its_whole_body(self):
        """Its From, To and Subject alone are longer than the body: a short mail, and one to 24 people."""
        many = b", ".join(b"Person %d <person%d@example.com>" % (i, i) for i in range(24))
        short = mail("utf-8", PLAIN.encode(), b"The yearly service of the boiler, and the key for it")
        wide = mail("utf-8", (PLAIN * 5).encode()).replace(b"To: b@example.com", b"To: " + many)
        real = files_reader.walled_text
        for name, raw in (("short", short), ("wide", wide)):
            for others in (0, 3):                       # the whole sample: the vote stops it; one of four: apply does
                with self.subTest(name, others=others), world() as t:
                    index_016(t, dict({"mail/a.eml": raw}, **{"mail/%d.eml" % i: mail("utf-8", b"note %d" % i)
                                                              for i in range(others)}))
                    before = t.texts("file:mail/a.eml")
                    self.assertIn(PLAIN, "".join(before))

                    def read(kind, copy):
                        t = real(kind, copy)
                        return t._replace(text=t.text.partition("\n\n")[0] + "\n\n") if bytes_of(copy) == raw else t
                    with mock.patch.object(files_reader, "walled_text", read):
                        self.assertEqual(heavy()[1]["done"], others)
                    self.assertEqual(t.texts("file:mail/a.eml"), before)
                    self.assertEqual(states("eml"), dict({"skipped": 1}, **({"done": others} if others else {})))

    def test_a_text_that_lost_much_is_never_stored(self):
        real = {n: getattr(files_reader, n) for n in ("pdf_text", "walled_text")}

        def shorter(name, mark):
            def read(*a):
                got = real[name](*a)
                if name == "pdf_text":
                    return (got[0][:12] if mark in got[0] else got[0]), got[1]
                return got._replace(text=got.text[:12]) if mark in got.text else got
            return mock.patch.object(files_reader, name, read)
        mails = {"mail/%d.eml" % i: mail("utf-8", (PLAIN * 3 + " Bill %d:" % i).encode()) for i in range(10)}
        for kind, name, files in (("pdf", "pdf_text", TestTools.TEN), ("eml", "walled_text", mails)):
            with self.subTest(kind=kind), world() as t:
                index_016(t, files)
                doc = [d for d in t.docs("file") if "3." in d][0]
                before, row = t.texts(doc), doc_producers(t).get(doc)
                with shorter(name, "Bill 3:"):
                    verdicts, res = heavy()
                    self.assertEqual(verdicts, {kind: ("skip", "same")})
                    self.assertEqual(res, {"done": 9, "changed": 9, "failed": 1, "left": 0})
                    with mock.patch.object(files_reader, "rederive", side_effect=AssertionError("read again")):
                        self.assertEqual(heavy(), ({}, NOTHING))
                self.assertEqual((t.texts(doc), doc_producers(t).get(doc)), (before, row))
                self.assertEqual((queue(kind, "skipped"), t.alerts_sent), ([doc], []))
                lost = events("rederive-lost-text")
                self.assertEqual([e["n"] for e in lost], [1])
                self.assertFalse({"path", "doc_id"} & set(lost[0]))     # counts only
                rules = kind.upper() + "_RULES"
                with mock.patch.object(files_reader, rules, str(int(getattr(files_reader, rules)) + 1)):    # try again
                    self.assertEqual(heavy()[1]["left"], 0)
                self.assertNotEqual(doc_producers(t).get(doc), row)


class TestAgain(unittest.TestCase):
    def test_files_away_for_one_run(self):
        with world() as t, mock.patch.object(D, "APPLY_BATCH", 2):
            index_016(t, TestTools.TEN)
            away = t.files_root.with_name("away")
            away.mkdir()
            for i in range(5):
                os.rename(str(t.files_root / "docs" / ("%d.pdf" % i)), str(away / ("%d.pdf" % i)))
            heavy()
            self.assertEqual(len(hits(BOOK)), 5)
            for i in range(5):
                os.rename(str(away / ("%d.pdf" % i)), str(t.files_root / "docs" / ("%d.pdf" % i)))
            real, n = files_reader.rederive, []

            def killed(doc_id, staging):
                n.append(doc_id)
                if len(n) > 2:
                    raise KeyboardInterrupt()
                return real(doc_id, staging)
            with mock.patch.object(files_reader, "rederive", killed), self.assertRaises(KeyboardInterrupt):
                heavy()
            D._MADE.clear()
            self.assertEqual(len(hits(BOOK)), 7)
            t.tools.clear_calls()
            self.assertEqual(heavy()[1], {"done": 3, "changed": 3, "failed": 0, "left": 0})
            self.assertEqual((reads(t), len(hits(BOOK))), (3, 10))
            t.tools.clear_calls()
            self.assertEqual(heavy(), ({}, NOTHING))
            self.assertEqual(reads(t), 0)

    def test_a_mail_that_changed_while_016_was_back(self):
        with world() as t:
            index_016(t, {"mail/a.eml": mail("windows-874", LEASE.encode("cp874"))})
            heavy()
            index_016(t, {"mail/a.eml": mail("windows-874", (LEASE + " 2").encode("cp874"))})
            self.assertEqual(hits(LEASE), [])
            self.assertEqual(heavy()[1]["done"], 1)
            self.assertEqual(hits(LEASE), ["file:mail/a.eml"])
            with mock.patch.object(files_reader, "rederive", side_effect=AssertionError("read again")):
                self.assertEqual(heavy(), ({}, NOTHING))

    def test_one_the_secret_scan_refuses_isnt_read_at_every_run(self):
        from hayfind import redact
        real = redact.redact_docs
        with world() as t:
            index_016(t, TestTools.TEN)
            with mock.patch.object(redact, "redact_docs", lambda docs, staging: real(docs[1:], staging)):
                self.assertEqual(heavy()[1]["changed"], 9)
            self.assertEqual(states("pdf"), {"done": 9, "skipped": 1})
            t.tools.clear_calls()
            self.assertEqual(heavy(), ({}, NOTHING))
            self.assertEqual(reads(t), 0)


    def test_a_kind_the_secret_scan_refuses_whole_is_sampled_once(self):
        from hayfind import redact
        real = redact.redact_docs
        with world() as t:
            index_016(t, {"mail/a.eml": mail("utf-8", PLAIN.encode()), "docs/0.pdf": PLAIN, "docs/1.pdf": PLAIN * 2})
            before = snapshot(t)
            with mock.patch.object(redact, "redact_docs", lambda docs, staging: real([], staging)):
                verdicts, res = heavy()
                self.assertEqual(verdicts, {"eml": ("skip", "same"), "pdf": ("skip", "same")})
                self.assertEqual(res["changed"], 0)
                self.assertEqual((states("eml"), states("pdf")), ({"skipped": 1}, {"skipped": 2}))
                with mock.patch.object(files_reader, "rederive", side_effect=AssertionError("read again")):
                    self.assertEqual(heavy(), ({}, NOTHING))
            self.assertEqual((snapshot(t), t.alerts_sent), (before, []))
            self.assertEqual({e["refused"] for e in events("rederive-sampled")}, {1, 2})

    def test_a_refused_one_is_no_failed_conversion(self):
        from hayfind import redact
        real = redact.redact_docs
        with world() as t:
            index_016(t, TestTools.TEN)
            heavy()
            t.tools.set("pdftotext", "version", "2.0")                  # the ten differ by the tool alone
            with mock.patch.object(redact, "redact_docs", lambda docs, staging: real(docs[1:], staging)):
                self.assertEqual(heavy()[0], {"pdf": ("skip", "same")})     # no wait, no conversion error
            self.assertEqual(t.alerts_sent, [])

    def test_a_skipped_mail_that_changed_while_016_was_back(self):
        from hayfind import redact
        real = redact.redact_docs
        first, second = (mail("windows-874", (LEASE + n).encode("cp874")) for n in (" 1", " 2"))
        with world() as t:
            index_016(t, {"mail/a.eml": first})
            with mock.patch.object(redact, "redact_docs", lambda docs, staging: real([], staging)):
                heavy()
            self.assertEqual(states("eml"), {"skipped": 1})
            index_016(t, {"mail/b.eml": mail("utf-8", PLAIN.encode())})     # 0.1.6 is back, the skipped one as it was
            heavy()
            self.assertEqual((states("eml"), hits(LEASE)), ({"done": 1, "skipped": 1}, []))
            index_016(t, {"mail/a.eml": second})
            with mock.patch.object(redact, "redact_docs", lambda docs, staging: real([], staging)):
                res = heavy()[1]                                        # once more, and refused again
                self.assertEqual((res["done"], res["changed"]), (1, 0))
                with mock.patch.object(files_reader, "rederive", side_effect=AssertionError("read again")):
                    self.assertEqual(heavy(), ({}, NOTHING))
            index_016(t, {"mail/a.eml": first})
            self.assertEqual(heavy()[1]["done"], 1)
            self.assertEqual(hits(LEASE), ["file:mail/a.eml"])

    def test_a_store_of_016s_gets_the_new_column(self):
        with world():
            D.open_store().close()
            con = sqlite3.connect(str(C.HOME / "derived.db"))
            con.execute("ALTER TABLE rederive_queue DROP COLUMN content_hash")
            con.execute("INSERT INTO rederive_queue(doc_id, source_kind, from_key, to_key, state, queued_at) "
                        "VALUES ('file:a.pdf', 'pdf', 'x', 'y', 'skipped', 'z')")
            con.commit()
            con.close()
            for _ in range(2):
                D.open_store().close()
            self.assertEqual([tuple(r) for r in store_rows("SELECT doc_id, state, content_hash FROM rederive_queue")],
                             [("file:a.pdf", "skipped", None)])


class TestPace(unittest.TestCase):
    def test_the_deadline_sets_the_pace_and_the_kinds_share_the_time(self):
        files = {"mail/%02d.eml" % i: mail("utf-8", (PLAIN + str(i)).encode()) for i in range(12)}
        files.update({"docs/%02d.pdf" % i: PLAIN + str(i) for i in range(6)})
        with world() as t:
            index_016(t, files)
            D.check(out=quiet)
            D.gate(out=quiet)
            clock, order, real = [100.0], [], D._make_one

            def timed(fn, kind, doc_id, staging):
                clock[0] += {"eml": 1, "pdf": 3}[kind]
                order.append(kind)
                return real(fn, kind, doc_id, staging)
            with mock.patch.object(D, "_make_one", timed), \
                    mock.patch.object(D.time, "monotonic", lambda: clock[0]):
                self.assertEqual(D.apply(limit=3, minutes=0.2, out=quiet)["left"], 10)
                self.assertEqual((order.count("eml"), order.count("pdf")), (6, 2))      # six seconds each
                self.assertEqual(D.apply(limit=3, out=quiet)["left"], 7)                # no minutes: the limit
                self.assertEqual(D.apply(limit=3, minutes=20, out=quiet)["left"], 0)

    def test_a_term_ends_apply_after_the_document_in_hand(self):
        """What the job's watcher sends it: the document is stored, the rest stays released, and it ends well."""
        with world() as t:
            index_016(t, {"mail/%02d.eml" % i: mail("utf-8", (PLAIN + str(i)).encode()) for i in range(6)})
            D.check(out=quiet)
            D.gate(out=quiet)
            before, real = signal.getsignal(signal.SIGTERM), D._make_one

            def termed(*a):
                os.kill(os.getpid(), signal.SIGTERM)
                return real(*a)
            with mock.patch.object(D, "_make_one", termed):
                res = D.apply(minutes=20, out=quiet)
            self.assertEqual((res["done"], res["left"]), (1, 5))
            self.assertIs(signal.getsignal(signal.SIGTERM), before)
            self.assertEqual(D.apply(minutes=20, out=quiet)["left"], 0)

    def test_apply_has_its_minutes_at_any_time_of_day(self):
        """22:50 and an embed of 75 minutes, 23:59, 12:00 and an embed of 30 minutes, and a clock that is set back an
        hour while it runs: a document a minute, twenty in twenty minutes."""
        files = {"mail/%02d.eml" % i: mail("utf-8", (PLAIN + str(i)).encode()) for i in range(23)}
        for start, back in (((23, 0, 5), 0), ((22, 23, 59), 0), ((22, 12, 30), 0), ((22, 23, 50), 3600)):
            with self.subTest(start=start, back=back), world() as t:
                index_016(t, files)
                D.check(out=quiet)
                D.gate(out=quiet)
                day, hour, minute = start
                wall = [dt.datetime(2026, 12, day, hour, minute, tzinfo=C.ZONE).timestamp()]
                clock, made, real = [100.0], [], D._make_one

                class Wall(dt.datetime):
                    @classmethod
                    def now(cls, tz=None):
                        return dt.datetime.fromtimestamp(wall[0], tz)

                def timed(fn, kind, doc_id, staging):
                    made.append(doc_id)
                    clock[0] += 60
                    wall[0] += 60 - (back if len(made) == 5 else 0)
                    return real(fn, kind, doc_id, staging)
                with mock.patch.object(D, "_make_one", timed), mock.patch.object(C, "datetime", Wall), \
                        mock.patch.object(D.time, "time", lambda: wall[0]), \
                        mock.patch.object(D.time, "monotonic", lambda: clock[0]), mock.patch("sys.stdout"):
                    self.assertEqual(D.main(["apply", "--limit", "500", "--minutes", "20"]), 0)
                self.assertEqual((len(made), len(queue("eml", "released"))), (20, 3))


if __name__ == "__main__":
    unittest.main()
