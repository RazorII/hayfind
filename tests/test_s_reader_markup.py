"""test_s_reader_markup.py: a web page's and a mail's text is the same from the files reader and from a child process.

    scripts/run-tests.sh test_s_reader_markup

The text itself is tested in test_s_thai_reading and _input_hardening_checks. Here: what the files reader's child gives
is readers/markup.py's text, whole, and common.decode_text is readers/decode.py's.
"""
from __future__ import annotations

import collections
import os
import types
import unittest

from _harness import require_temp_home, temp_tree
_T = temp_tree("ls-markup-")
require_temp_home("test_s_reader_markup")

from hayfind import common  # noqa: E402
from hayfind.readers import decode, files, markup  # noqa: E402
import _reader_process as RP  # noqa: E402

PAGE = ("<html><head><title>An invented page</title><style>p {}</style></head><body><h1>Chairs</h1><p>Forty <b>oak</b>"
        "&nbsp;chairs<br>and a <a href='https://example.org/t'>table</a></p><ul><li>one<li>two</ul></body></html>")
MAIL = ("From: =?utf-8?q?J=C3=B6rg?= <joerg@example.org>\r\nTo: a@example.org\r\nSubject: =?utf-8?b?4LiC4LmJ4Lit?=\r\n"
        "Content-Type: text/html; charset=utf-8\r\n\r\n" + PAGE).encode()


class TestMarkup(unittest.TestCase):
    def doc(self, name, data):
        """(the Doc files.read_doc makes of a file with these bytes, what its reader took for the names in it)"""
        RP.open_wall(self)
        d = RP.tmpdir(self)
        RP.patch(self, common, "ROOTS", dict(common.ROOTS, file=[d]))
        (d / name).write_bytes(data)
        ctx = common.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=d / "staging")
        taken = []
        ctx.mentions = types.SimpleNamespace(take=lambda *a: taken.append(a))
        doc = files.read_doc(str(d / name), name, os.stat(str(d / name)), ctx)
        self.assertEqual((ctx.stats["errors"], list((d / "staging/tmp").iterdir())), (0, []))
        return doc, taken[0][3:]

    def test_a_page(self):
        links, shown = [], []
        text, title = markup.html_text(PAGE, links, shown)
        self.assertTrue(links and shown and "Forty oak" in text)
        doc, took = self.doc("p.html", PAGE.encode())
        self.assertEqual(took, (text, links, shown))
        self.assertEqual((doc.title, doc.chunks[0].text), (title, "File: p.html \u203a %s\n%s" % (title, text)))

    def test_a_mail(self):
        text, meta = markup.eml_text(MAIL)
        self.assertIn("Forty oak", text)
        doc, took = self.doc("m.eml", MAIL)
        self.assertEqual(took, (text, [], []))
        self.assertEqual(doc.title, meta["subject"])
        self.assertEqual({k: v for k, v in doc.extra.items() if k.startswith("eml_")},
                         {"eml_" + k: v for k, v in meta.items()})
        self.assertIs(common.decode_text, decode.decode_text)

    def test_the_time_for_a_page(self):
        self.assertRaises(TimeoutError, markup.html_text, PAGE, seconds=-1)


if __name__ == "__main__":
    unittest.main()
