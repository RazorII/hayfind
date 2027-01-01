"""test_s_office_noload.py: reading an office file never opens a connection (PRIVACY.md, SECURITY.md).

    scripts/run-tests.sh test_s_office_noload

A property list named .doc, .docx or .odt is refused, and its name is all that is kept. The listener is on this Mac only,
and every page here is made up.
"""
from __future__ import annotations

import plistlib
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from _harness import require_temp_home, temp_tree
_T = temp_tree("ls-noload-")
require_temp_home("test_s_office_noload")

from hayfind.readers import files  # noqa: E402

PAGE = ('<html><head><link rel="stylesheet" href="%(u)sa.css"><style>@import "%(u)sb.css";</style></head><body>'
        '<p>An invented invoice</p><img src="%(u)sa.png"><iframe src="%(u)sf.html"></iframe></body></html>')


def web_archive(url):
    return plistlib.dumps({"WebMainResource": {
        "WebResourceData": (PAGE % {"u": url}).encode(), "WebResourceMIMEType": "text/html",
        "WebResourceTextEncodingName": "UTF-8", "WebResourceFrameName": "", "WebResourceURL": url}},
        fmt=plistlib.FMT_BINARY)


class TestOfficeNoLoad(unittest.TestCase):
    def test_textutil_is_told_not_to_load(self):
        with tempfile.NamedTemporaryFile(suffix=".docx") as f, \
                mock.patch.object(files.RUN, "convert", return_value=b"") as run:
            f.write(b"{\\rtf1 words}")
            f.flush()
            files.office_text(f.name)
        self.assertIn("-noload", run.call_args[0][1])

    def test_a_web_archive_with_a_word_ending_fetches_nothing(self):
        srv = socket.socket()
        self.addCleanup(srv.close)
        try:
            srv.bind(("127.0.0.1", 0))
        except OSError as e:                  # the runner's network sandbox: the test above still runs there
            self.skipTest("no listener on this Mac: %s" % e)
        srv.listen(20)
        came = []

        def serve():
            while True:
                try:
                    c, _ = srv.accept()
                except OSError:
                    return
                came.append(1)
                c.close()
        threading.Thread(target=serve, daemon=True).start()
        url = "http://127.0.0.1:%d/" % srv.getsockname()[1]
        with tempfile.TemporaryDirectory() as d:
            for ext in (".doc", ".docx", ".odt"):
                with self.subTest(ext=ext):
                    p = Path(d) / ("invoice" + ext)
                    p.write_bytes(web_archive(url))
                    with self.assertRaises(files.RUN.NotRead):
                        files.office_text(str(p))
                    self.assertEqual(came, [], "looking at an office file opened a connection")
                    with mock.patch.object(files.sniff, "word", return_value=("rtf", None)):
                        self.assertIn("An invented invoice", files.office_text(str(p)))
                    self.assertEqual(came, [], "reading an office file opened a connection")


if __name__ == "__main__":
    unittest.main()
