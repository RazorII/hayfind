"""test_s_upgrade_archives.py: an index with the files in archives, on the real wheels of 0.1.7 and 0.1.6 and back.

    HAYFIND_TEST_WHEEL_017=/path/to/hayfind-0.1.7-py3-none-any.whl HAYFIND_TEST_OLD_WHEEL=/path/to/hayfind-0.1.6-... \\
        scripts/run-tests.sh test_s_upgrade_archives

They list no archives: each deletes the entries it doesn't know, or keeps them all when they are too many for its limit on
deletes. Forward again they are there as before, once each. Without the wheels this file skips.

Every program is a child process under a temp HOME; stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import os
import secrets
import signal
import string
import unittest
import zipfile

from _harness import require_temp_home     # noqa: E402

require_temp_home("test_s_upgrade_archives")

import test_s_archive_results as RS        # noqa: E402
import test_s_archive_rules as AR          # noqa: E402
import _removal_checks as RC               # noqa: E402

WHEEL = os.environ.get("HAYFIND_TEST_WHEEL_017")


@unittest.skipUnless(WHEEL, "HAYFIND_TEST_WHEEL_017 names no 0.1.7 wheel")
class Versions(AR.OnACopy):
    wheel = WHEEL

    def setUp(self):
        super().setUp()
        self.old = self.w.base / "old"
        with zipfile.ZipFile(self.wheel) as z:
            z.extractall(str(self.old))

    def before(self, *args):
        """The older version's index run."""
        self.stopped()
        rc, out, err = self.w.run(str(self.old / "hayfind" / "libexec" / "hayfind-run"), "collect", "--json", *args)
        self.assertEqual(rc, 0, (out[-2000:], err[-2000:]))
        return json.loads([x for x in out.splitlines() if x.startswith("{")][-1])

    def index(self):
        return self.sql("SELECT doc_id, title, path, content_hash, source_key, extra FROM documents ORDER BY doc_id"), self.sql(
            "SELECT doc_id, seq, text, text_hash FROM chunks ORDER BY doc_id, seq"), self.sql("SELECT * FROM members ORDER BY 1")

    def one_way(self, n):
        self.put("Papers/x.zip", [("n%03d.md" % i, "leek n%d" % i) for i in range(n)])
        self.put("Papers/y.zip", [("quokkaplan.md", "quokkalantern"), ("b.md", "larkspur")])
        self.write("Papers/a.md")
        self.rows(AR.yes(self.home))
        self.before()
        self.assertEqual(self.files(), ["Papers/a.md"])  # it doesn't list archives, and has no table of them
        self.assertEqual(self.sql("SELECT name FROM sqlite_master WHERE name='members'"), [])
        self.collect()
        self.assertEqual(len(self.files()), n + 5)
        return self.index()

    def test_a_few_go_and_come_back(self):
        now = self.one_way(3)
        self.before()
        self.assertEqual(self.files(), ["Papers/a.md"])
        self.assertEqual(self.sql("SELECT count(*) FROM members"), [(0,)])
        self.collect()
        self.assertEqual(self.index(), now)
        self.assertEqual(self.collect().get("docs_changed", 0), 0)

    def test_many_that_stay(self):
        now = self.one_way(60)
        res = self.before()
        self.assertEqual((len(self.files()), res["deletes_refused_cap"]), (65, 64))
        self.collect()
        self.assertEqual(self.index(), now)
        self.before()
        os.unlink(str(self.home / "Papers/x.zip"))       # one goes and one changes in the meantime
        self.put("Papers/y.zip", [("b.md", "billhook")])
        self.before()
        self.collect()
        self.assertEqual(self.files(), ["Papers/a.md", "Papers/y.zip", "Papers/y.zip//b.md"])
        self.assertEqual((self.found("billhook"), self.found("quokkalantern")), (["file:Papers/y.zip//b.md"], []))
        self.assertEqual(len(self.sql("SELECT * FROM members")), 1)

    def older(self, *args, rc=0):
        """What the older version's command line prints."""
        self.stopped()
        got, out, err = self.w.run(str(self.old / "hayfind" / "libexec" / "hayfind"), *args)
        self.assertEqual(got, rc, (out[-2000:], err[-2000:]))
        self.stopped()
        return out

    def stopped(self):
        """No search server runs: one of the other version would answer."""
        try:
            pid = int(json.loads((self.w.state / "run" / "server.json").read_text()).get("pid"))
            os.kill(pid, signal.SIGTERM)
        except (OSError, ValueError, TypeError):
            return
        self.until(lambda: not self.runs(pid))

    def runs(self, pid):
        """Asked without a program: the sandbox the suite runs in has no /bin/ps."""
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        return True

    def test_a_key_in_a_path(self):
        """The older version has gitleaks. Once Betterleaks is there, which knows the key, those files go."""
        word = "AIK_%s_" % "CI" + "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(28)) + "a7Qz"
        self.write("Papers/%s.md" % word, "Papers/%s/x.md" % word, "Papers/a.md", words="a quokkalantern")
        self.rows(AR.yes(self.home))
        self.before()
        self.assertEqual(len(self.files()), 3)
        self.collect()
        self.assertEqual((self.files(), self.found("quokkalantern")), (["Papers/a.md"], ["file:Papers/a.md"]))
        self.assertEqual(self.holding(word, word.lower()), [])
        self.stopped()

    def test_what_the_older_version_does_with_them(self):
        """It shows a file in an archive under the archive's path, and forgets the archive with one of its files."""
        self.one_way(60)
        r, = json.loads(self.older("search", "quokkalantern", "--exact", "--json", "--no-log"))["results"]
        me = "file:Papers/y.zip//quokkaplan.md"
        self.assertEqual((r["doc_id"], r["title"], r["path"]), (me, "quokkaplan.md", "Papers/y.zip"))
        self.assertIn("Papers/y.zip \u203a quokkaplan.md", self.older("search", "quokkalantern", "--exact", "--no-log"))
        self.assertIn("path: Papers/y.zip\n", self.older("show", me))
        self.assertIn("id: file:Papers/y.zip\n", self.older("show", "Papers/y.zip"))
        self.assertIn("quokkaplan.md", self.older("show", "Papers/y.zip"))
        self.older("show", "Papers/y.zip/quokkaplan.md", rc=1)
        got = json.loads(self.older("forget", me, "--json"))
        self.assertEqual((got["path"], got["skipped_by"]), ("Papers/y.zip", "path"))
        self.before()
        self.collect()                                   # the path it noted is the archive's
        self.assertEqual((len(self.files()), self.found("quokkalantern"), self.found("larkspur")), (62, [], []))
        self.assertEqual(self.sql("SELECT path, doc_id FROM forgotten"), [("Papers/y.zip", "file:Papers/y.zip")])
        self.assertEqual([n for n, _w in self.holding("quokkalantern", "quokkaplan") if not n.startswith("logs/events-")], [])
        self.stopped()

    def test_its_links(self):
        """None by a name in an archive, and the archive's by the archive's own."""
        self.one_way(60)
        self.stopped()
        asker = self.w.base / "asker.py"
        asker.write_text(RS.ASK % str(self.old), encoding="utf-8")
        rc, out, err = self.w.run(str(asker), json.dumps(["quokkaplan.md", "y.zip", str(self.home / "Papers/y.zip")]))
        self.assertEqual(rc, 0, err[-2000:])
        self.assertEqual([r["ok"] and r["file"]["path"] for r in json.loads(out)], [False, False, False])
        self.stopped()

    def test_a_folder_left_out_there(self):
        self.one_way(60)
        text = self.older("exclude", str(self.home / "Papers"))
        self.older("exclude", str(self.home / "Papers"), "--apply")
        self.assertEqual((self.files(), self.sql("SELECT count(*) FROM members")), ([], [(0,)]), text)
        self.before()
        self.assertEqual(self.holding("quokkalantern", "quokkaplan", "n007"), [])
        self.collect()
        self.assertEqual((self.files(), self.holding("quokkalantern", "quokkaplan", "n007")), ([], []))


@unittest.skipUnless(RC.OLD_WHEEL, "HAYFIND_TEST_OLD_WHEEL names no 0.1.6 wheel")
class Version016(Versions):
    wheel = RC.OLD_WHEEL
    test_a_folder_left_out_there = test_its_links = None                         # it has neither

    def rows(self, *_rows):
        self.w.profile({"roots": [str(self.home)]})      # as it was written then


if __name__ == "__main__":
    unittest.main()
