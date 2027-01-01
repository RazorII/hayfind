"""test_s_saved_files.py: saved mails and saved pages from a folder to a search result, and the store of Apple Mail.

    scripts/run-tests.sh test_s_saved_files

As test_s_office_files.py: a collect starts each reader's own process, gitleaks really runs, and only the wall is left
out. Nothing below ~/Library/Mail is ever read, however the path to it is written, also when the whole home is indexed.

Every file is invented; no key stands here in full. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import collections
import os
import unittest
from unittest import mock

import test_s_office_files as OF                                                 # noqa: E402
from test_s_office_files import C, F, FM, RUN                                    # noqa: E402
from _saved_files import emlx, mail, resource, webarchive   # noqa: E402
from test_s_places import found, stored, token                                   # noqa: E402
from hayfind import derived as D, guard as G, mentions                           # noqa: E402

PAGE = "<html><head><title>Beds</title></head><body><p>The %s</p></body></html>"


class Case(OF.Case):
    ALL = ("a.emlx",
                "b.partial.emlx", "c.webarchive", "d.webarchive")

    def fill(self, words="quincewort", *names):
        made = {"a.emlx": emlx(mail("The %s, in full" % words)),
                "b.partial.emlx": emlx(mail("<p>The %s</p>" % words, kind="text/html"), 3),
                "c.webarchive": webarchive(PAGE % words, others=[resource(b"<p>billhook</p>")]),
                "d.webarchive": webarchive("The %s in plain text" % words, "text/plain", binary=False)}
        for n in names or self.ALL:
            self.t.write(n, made[n])

    def run_(self):
        """One collect, and the endings whose readers it started."""
        FM.fresh()
        asked, real = [], RUN.text
        with mock.patch.object(RUN, "text", lambda module, copy, name="": asked.append(
                os.path.basename(copy).partition(".")[2].rpartition(".")[2]) or real(module, copy, name)):
            got = self.t.collect(["file"])
        self.assertTrue(got["ok"], got)
        return got, sorted(asked)


class Found(Case):
    def test_by_a_word(self):
        self.fill()
        got, asked = self.run_()
        self.assertEqual((got["docs_changed"], asked), (5, ["emlx", "emlx", "webarchive", "webarchive"]))
        self.assertEqual(set(found(self.t, "quincewort")), {"file:" + n for n in self.ALL})
        self.assertEqual(set(found(self.t, "ada@example.org")), {"file:a.emlx", "file:b.partial.emlx"})
        self.assertEqual({p for n in self.ALL for p in stored(self.t)["file:" + n]}, {None})
        self.nowhere("billhook", "1234567891")

    def test_as_the_same_mail_and_page(self):
        raw = mail("The quincewort is in bloom, see plan.numbers. " * 200, "Garden news")
        page = (PAGE % ("quincewort <a href='plan.numbers'>plan</a>" * 200)).encode()
        for n, data in (("a/x.eml", raw), ("b/x.emlx", emlx(raw)), ("a/y.html", page),
                        ("b/y.webarchive", webarchive(page))):
            self.t.write(n, data)
        self.t.write("plan.numbers", b"PK no such")
        self.run_()
        for a, b in (("a/x.eml", "b/x.emlx"), ("a/y.html", "b/y.webarchive")):
            one, two = (self.t.db().execute("SELECT title, extra FROM documents WHERE doc_id=?", ("file:" + n,)).fetchone()
                        for n in (a, b))
            self.assertEqual(one[0], two[0])
            self.assertEqual(one[1].replace('"%s"' % a[4:], '"%s"' % b[4:]).replace('"a"', '"b"'), two[1])
            self.assertEqual([x.replace(a, b) for x in self.t.texts("file:" + a)], self.t.texts("file:" + b))
            self.assertGreater(len(self.t.texts("file:" + a)), 1)
            named = [mentions.of(self.t.db(), "file:" + n, "file", n) for n in (a, b)]
            self.assertEqual(*named)
        self.assertTrue(named[1])                        # the page's; a mail's names are not taken

    def test_a_key(self):
        keys = [token() for _ in range(4)]
        self.t.write("a.emlx", emlx(mail("The quincewort\r\n\r\ntoken = %s" % keys[0], "Key %s" % keys[1])))
        page = "<title>t %s</title><p>The quincewort</p><p>token = %s</p>" % (keys[2], keys[3])
        self.t.write("c.webarchive", webarchive(page))
        self.run_()
        self.assertEqual(set(found(self.t, "quincewort")), {"file:a.emlx", "file:c.webarchive"})
        self.assertIn("[redacted: ", self.text("a.emlx") + self.text("c.webarchive"))
        self.nowhere(*keys)

    def test_a_mail_over_the_limit_of_one(self):
        self.fill()
        with mock.patch.object(F, "MAX_EML_BYTES", 100):
            got, asked = self.run_()
        self.assertEqual((got["too_big"], asked), (2, ["webarchive", "webarchive"]))


class Again(Case):
    def test_nothing_is_read_twice(self):
        self.fill()
        self.run_()
        got, asked = self.run_()
        self.assertEqual((got.get("docs_changed", 0), asked), (0, []))
        for n in self.ALL:                               # saved again as it was
            os.utime(self.path(n), (1.79e9, 1.79e9))
        self.assertEqual(self.run_()[1], [])

    def test_a_damaged_file_is_marked_once(self):
        self.t.write("a.emlx", b"400\nno mail at all\n")
        self.t.write("e.emlx", b"\0\1\2" * 90)
        self.t.write("c.webarchive", webarchive(PAGE)[:-9])
        self.t.write("d.webarchive", b"words alone")
        self.t.write("f.webarchive", webarchive(b"%PDF-1.4 quincewort", "application/pdf"))
        names = ("a.emlx", "e.emlx", "c.webarchive", "d.webarchive", "f.webarchive")
        got, asked = self.run_()
        self.assertEqual((got["errors"], asked), (5, ["emlx", "webarchive", "webarchive"]))  # the others: first bytes
        for n in names:
            self.assertEqual(self.t.texts("file:" + n), ["File: " + n])
        got, asked = self.run_()
        self.assertEqual((got.get("errors", 0), got.get("docs_changed", 0), asked), (0, 0, []))

    def test_changed_and_deleted(self):
        self.fill()
        self.run_()
        self.fill("larkspur", "a.emlx", "c.webarchive")
        os.unlink(self.path("b.partial.emlx"))
        got, asked = self.run_()
        self.assertEqual((got["docs_changed"], asked), (2, ["emlx", "webarchive"]))
        self.assertEqual(set(found(self.t, "larkspur")), {"file:a.emlx", "file:c.webarchive"})
        self.assertEqual(set(found(self.t, "quincewort")), {"file:d.webarchive"})
        self.assertEqual(self.t.docs("file"), {"file:" + n for n in ("note.md", "a.emlx", "c.webarchive", "d.webarchive")})

    def test_the_same_text_whichever_way(self):
        """In the run, made again, and read for the names of other files alone."""
        self.fill()
        self.run_()
        for n in self.ALL:
            doc = F.rederive("file:" + n, C.P.staging)
            self.assertEqual([c.text for c in doc.chunks], self.t.texts("file:" + n), n)
            self.assertEqual(D.take("file:" + n, doc.content_hash)[0], F.kind_of(n))
            said, ctx = [], C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=C.P.staging)
            ctx.mentions, p = mock.Mock(take=lambda *a: said.append(a)), self.path(n)
            F.read_doc(p, n, os.stat(p), ctx)
            F._names_again(p, n, F.kind_of(n), os.stat(p), doc.content_hash, ctx, None)
            self.assertEqual(said[0][:6], said[1][:6])
            self.assertIn("quincewort", said[0][3])

    def test_one_that_took_too_long_replaces_nothing(self):
        """No producer is named for it, so the re-derive keeps the text there is."""
        for n in self.ALL[:3]:
            self.fill("quincewort", n)
            with mock.patch.object(RUN, "text", lambda *_a: RUN.child.Text(late=True)):
                doc = F.rederive("file:" + n, C.P.staging)
            self.assertIsNone((D.take("file:" + n, doc.content_hash) or (None, None))[1], n)

    def test_the_rules_of_a_mail_count_for_a_saved_one(self):
        before = D.producer_key(F.producer("emlx")), D.producer_key(F.producer("webarchive"))
        with mock.patch.object(F, "EML_RULES", "99"):
            self.assertNotEqual(D.producer_key(F.producer("emlx")), before[0])
            self.assertEqual(D.producer_key(F.producer("webarchive")), before[1])

    def test_a_body_that_got_lost(self):
        old = ["File: a\nFrom: a\n\nThe quincewort is in bloom"]
        new = ["File: a\nFrom: %s\n\nThe" % ("a long line of people " * 9)]
        for kind in ("eml", "emlx"):
            self.assertTrue(D.lost_text(old, new, kind), kind)
        self.assertFalse(D.lost_text(old, new, "webarchive"))


class MailsOwnStore(Case):
    KEPT = {"file:note.md", "file:Mail/kept.emlx", "file:Library/Mail Archive/old.emlx"}

    """The folder of files stands for a home that is indexed whole."""

    def setUp(self):
        Case.setUp(self)
        self.home = str(self.t.files_root)
        self.denied = G.deny_paths(self.home)
        raw = emlx(mail("The larkspur"))
        for rel in ("Library/Mail/V10/A/INBOX.mbox/Data/Messages/4837.emlx", "Library/Mail/note.md",
                    "Library/Mail/V10/Attachments/x.csv"):
            self.t.write(rel, raw)
        self.t.write("Mail/kept.emlx", emlx(mail("The quincewort")))
        self.t.write("Library/Mail Archive/old.emlx", emlx(mail("The quincewort")))

    def test_the_real_home(self):
        self.assertIn(os.path.expanduser("~/Library/Mail"), G.CRED_PATHS)

    def test_its_other_places(self):
        places = ("Library/Mail Downloads", "Library/Containers/com.apple.mail",
                  "Library/Group Containers/group.com.apple.mail")
        for rel in places:
            self.assertIn(os.path.expanduser("~/" + rel), G.CRED_PATHS)
            self.t.write(rel + "/Data/A/4837.emlx", emlx(mail("The larkspur")))
            self.t.write(rel + "2/kept.emlx", emlx(mail("The quincewort")))
        with mock.patch.object(G, "CRED_PATHS", G.CRED_PATHS + self.denied):
            self.run_()
            for rel in places:
                self.assertIsNotNone(G.refuse(self.home + "/" + rel.lower() + "/x.pdf", is_dir=False), rel)
        self.assertEqual(self.t.docs("file"), self.KEPT | {"file:%s2/kept.emlx" % rel for rel in places})
        self.nowhere("larkspur")

    def test_nothing_of_it_is_read(self):
        os.symlink(self.home + "/Library/Mail/V10", self.home + "/Linked")
        os.symlink(self.home + "/Library/Mail/V10/A/INBOX.mbox/Data/Messages/4837.emlx", self.home + "/one.emlx")
        with mock.patch.object(G, "CRED_PATHS", G.CRED_PATHS + self.denied), OF.opened() as seen:
            _got, asked = self.run_()
            seen = [str(x) for x in seen]
        self.assertEqual(asked, ["emlx", "emlx"])
        self.assertFalse([x for x in seen if "/Library/Mail/" in x])
        self.assertEqual(self.t.docs("file"), self.KEPT)
        self.nowhere("larkspur")

    def test_what_was_read_before_goes(self):
        self.run_()
        self.assertEqual(len([d for d in self.t.docs("file") if "Library/Mail/" in d]), 3)
        with mock.patch.object(G, "CRED_PATHS", G.CRED_PATHS + self.denied):
            self.run_()
        self.assertEqual([d for d in self.t.docs("file") if "Library/Mail/" in d], [])
        self.nowhere("larkspur")
        self.assertEqual(self.t.docs("file"), self.KEPT)

    def test_however_it_is_written(self):
        home = self.home
        store = home + "/Library/Mail"
        with mock.patch.object(G, "CRED_PATHS", G.CRED_PATHS + self.denied):
            for p in (store, store + "/V10/x.emlx", home + "/library/MAIL/V10/x.pdf", home + "//Library/./Mail//V10",
                      home + "/Documents/../Library/Mail/x", "/System/Volumes/Data" + store + "/x.emlx",
                      "/system/volumes/data" + store.lower() + "/x", "/" + store + "/x"):
                for is_dir in (True, False):
                    self.assertIsNotNone(G.refuse(p, is_dir=is_dir), p)
            for p in (home + "/Library/Mail Archive/x.emlx", home + "/Library/Mailbox", home + "/Mail/x.emlx",
                      home + "/Library/Application Support/Mail/x.emlx"):
                self.assertIsNone(G.refuse(p, is_dir=False), p)
            one = store + "/V10/A/INBOX.mbox/Data/Messages/4837.emlx"
            os.symlink(one, home + "/one.emlx")
            for p in (one, one.replace("Library", "library"), home + "/one.emlx"):
                with self.assertRaises(G.Refused):
                    G.safe_open(p)
            with self.assertRaises(G.Refused):
                G.check_root(store)


if __name__ == "__main__":
    unittest.main()
