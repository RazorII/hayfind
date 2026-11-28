"""test_s_derived_check_lists.py: `derived check` with the deny-lists broken, on /usr/bin/python3 (3.9).

    scripts/run-tests.sh test_s_derived_check_lists

docs/contracts.md (4.5) refuses, with exit 5, collect and the re-derive steps that read originals (`sample`, `gate`
and `apply`); `check` reads none, so it isn't refused. With a plug-in folder that isn't there or can't be listed, or
a plug-in whose extras can't be used:
- `check` exits 0 with nothing on stdout or stderr: it can't load the files reader, so it reads none of its
  producers' versions (no converter runs, not even for its version), logs producer-check-failed naming that module
  and the deny-list error, and the store's queue stays as it was; with the lists in order it reads the version
  (the converter runs once, for -v) and says the producer is the same;
- the index job never reaches it then: collect's refusal (exit 5, judged failed for a step that isn't a GPU step)
  ends the run before pages and the re-derive check.

Every run is a subprocess on this interpreter with a temp HOME and temp state (test_s_derived_refusal's world: a
queued invented PDF and fake converters). test_v_derived_check_lists runs the same tests on the venv's Python.
stdlib only.
"""
from __future__ import annotations

import json
import os
import unittest

from _harness import PKG, require_temp_home   # noqa: E402

require_temp_home("test_s_derived_check_lists")

from test_s_derived_refusal import Home, BAD_EXTRA   # noqa: E402


class TestCheckUnderBrokenLists(unittest.TestCase):
    def setUp(self):
        self.w = Home(self)

    def broken(self):
        out = [("gone", self.w.with_folders(os.path.join(self.w.root, "gone-plugins")))]
        bad = self.w.folder("extras-bad", {"extras.py": BAD_EXTRA})
        out.append(("extras", self.w.with_folders(bad)))
        if os.geteuid() != 0:                               # root lists any folder
            out.append(("shut", self.w.with_folders(self.w.folder("shut-plugins", {"extras.py": "X = 1\n"}, mode=0))))
        return out

    def events(self, kind):
        out = []
        logs = os.path.join(self.w.state, "logs")
        for n in sorted(os.listdir(logs)) if os.path.isdir(logs) else ():
            if n.startswith("events-"):
                with open(os.path.join(logs, n)) as f:
                    out += [e for e in map(json.loads, f.read().splitlines()) if e.get("kind") == kind]
        return out

    def test_check_exits_0_and_logs_that_it_couldnt_read_the_producers(self):
        before = self.w.status()
        for what, prof in self.broken():
            with self.subTest(lists=what):
                self.w.clear_converted()
                n = len(self.events("producer-check-failed"))
                r = self.w.derived("check", HAYFIND_PROFILE=prof)
                self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
                self.assertEqual(self.w.converted(), [])           # not even a version read
                new = self.events("producer-check-failed")[n:]
                self.assertEqual([e["module"] for e in new], ["hayfind.readers.files"], new)
                self.assertTrue(new[0]["error"].startswith("DenyListError: "), new)
                self.assertEqual(self.w.status(prof=prof), before)

    def test_with_the_lists_in_order_it_reads_the_version(self):
        self.w.clear_converted()
        r = self.w.derived("check", HAYFIND_PROFILE=self.w.good)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("derived: pdf producer same", r.stdout.splitlines())
        self.assertIn("pdftotext -v", self.w.converted())
        self.assertEqual([c for c in self.w.converted() if not c.endswith(" -v")], [])     # no original read

    def test_the_index_job_stops_at_collects_refusal_first(self):
        with open(str(PKG / "libexec" / "job_steps.sh"), encoding="utf-8") as f:
            text = f.read()
        judge = text.index('judge collect "$RC"\n')
        stop = text.index('if [ "$VERDICT" = failed ]; then\n  log "collect failed: the run stops here"\n'
                          '  finish\nfi\n')
        check = text.index("run rederive-check derived check\n")
        self.assertLess(judge, stop)
        self.assertLess(stop, check)
        self.assertEqual(text[judge:stop].strip(), 'judge collect "$RC"')
        self.assertIn('[ "$rc" = 5 ] && [ "$kind" != gpu ] && rc=5x', text)     # collect's 5 is a failed step


if __name__ == "__main__":
    unittest.main()
