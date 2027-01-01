"""test_s_logged_files.py: what the log says about one file: never its name, which can hold a key itself.

Every file is invented. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import collections
import os
import types
import unittest
from unittest import mock

import _kinds_tree as T
from _derived_checks import events
from test_s_collect import C

from hayfind import guard as G, locations as L
from hayfind.readers import files as F

KEY = "ghp_%s" % "".join(chr(97 + i * 7 % 26) + str(i % 10) for i in range(18))
SHUT = PermissionError(13, "Permission denied", "/somewhere/%s.xlsx" % KEY)


class Log(unittest.TestCase):
    def test_no_file_by_its_name(self):
        """A reader that says the file is torn, one that raises an error with its name in it, and one that is refused."""
        with T.Tree() as t:
            t.zip("a/torn %s.xlsx" % KEY, "!unreadable")
            t.zip("a/shut %s.xlsx" % KEY, "Name | Remark\nBed | the quincewort corner")
            t.reader.raises["shut %s.xlsx" % KEY] = SHUT
            closed = t.write("a/closed %s.md" % KEY, "# Beds\n\nThe quincewort corner gets its compost in March.\n")
            os.chmod(str(closed), 0)
            with mock.patch.object(F, "_probe_start", lambda *a: "ok"):      # it may meet the closed file first
                t.run()
            os.chmod(str(closed), 0o600)
            got = [(e["kind"], e["ext"], e["doc"]) for e in events() if e["kind"] in ("read-error", "convert-failed")]
            self.assertEqual(sorted(got), sorted(
                (k, e, C.mark_of("file:a/%s %s%s" % (n, KEY, e))) for k, n, e in
                (("convert-failed", "torn", ".xlsx"), ("convert-failed", "shut", ".xlsx"), ("read-error", "closed", ".md"))))
            logs = "".join(p.read_text() for p in C.P.logs.glob("events-*.jsonl"))
            self.assertNotIn(KEY, logs)
            self.assertIn("[Errno 13] Permission denied", logs)

    def test_a_link_and_a_file_the_disk_says_nothing_about(self):
        """Links whose target can't be looked at, or lies on another drive, and a file the rules can't judge now; the
        folders that aren't listed keep their names."""
        with T.Tree() as t:
            t.write("shut/one.md", "# Beds\n\nThe quincewort corner gets its compost in March.\n")
            t.write("a/two %s.md" % KEY, "# Beds\n\nThe quincewort corner gets its compost in March.\n")
            os.symlink("../shut/one.md", str(t.files_root / "a" / ("x %s.md" % KEY)))
            os.symlink("two %s.md" % KEY, str(t.files_root / "a" / ("y %s.md" % KEY)))
            real, read = G.link_target_stop, L.Rules._read_names
            os.chmod(str(t.files_root / "shut"), 0)
            try:
                with mock.patch.object(G, "link_target_stop", lambda p, *a, **k: "other-volume" if "two" in str(p) else
                                       real(p, *a, **k)):
                    t.run()
            finally:
                os.chmod(str(t.files_root / "shut"), 0o700)
            self.assertEqual({(e.get("path"), e.get("doc")) for e in events("unlisted")},
                             {("shut", None), (None, C.mark_of("file:a/x %s.md" % KEY))})
            self.assertEqual([(e["doc"], e["ext"]) for e in events("other-volume")],
                             [(C.mark_of("file:a/y %s.md" % KEY), ".md")])
            n = len(events("unlisted"))
            with mock.patch.object(L.Rules, "_read_names", lambda s, pl, *a: (L.Answer(None, L.CANT_TELL, "gone quiet"), pl)
                                   if "two" in str(getattr(pl, "stored", pl)) else read(s, pl, *a)):
                t.run()
            self.assertEqual({(e.get("path"), e.get("doc")) for e in events("unlisted")[n:]},
                             {(None, C.mark_of("file:a/two %s.md" % KEY))})
            self.assertNotIn(KEY, "".join(p.read_text() for p in C.P.logs.glob("events-*.jsonl")))

    def test_every_event_about_one_file(self):
        with T.Tree() as t:
            t.run()
            for kind in ("read-error", "convert-failed", "refused", "unstatable", "duplicate-session"):
                C.log_event(kind, path="x/%s.%s" % (KEY, KEY), reason="secret-file")
                self.assertEqual({k: events(kind)[-1][k] for k in ("doc", "ext", "reason")},
                                 {"doc": C.mark_of("file:x/%s.%s" % (KEY, KEY)), "ext": "", "reason": "secret-file"})
            for folder in (False, True):                     # the other walk's own (guard.walk)
                ctx = types.SimpleNamespace(unlisted=set(), stats=collections.Counter())
                G._unsure(ctx, "x/%s.md" % KEY, "quiet", folder)
                self.assertEqual(events("unlisted")[-1].get("path"), "x/%s.md" % KEY if folder else None)
            for kind in ("unlisted", "other-volume"):
                C.log_event(kind, path="x/Photos", error="its drive isn't there")
                self.assertEqual(events(kind)[-1]["path"], "x/Photos")
                C.log_event(kind, path="x/%s.md" % KEY, one=True, error="its drive isn't there")
                self.assertEqual({k: v for k, v in events(kind)[-1].items() if k not in ("ts", "kind", "pid")}, {
                    "doc": C.mark_of("file:x/%s.md" % KEY), "ext": ".md", "error": "its drive isn't there"})


if __name__ == "__main__":
    unittest.main()
