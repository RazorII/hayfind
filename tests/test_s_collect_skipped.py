"""test_s_collect_skipped.py: collect's exit code when a source was skipped, and the index job's run id in its
runs row.

- A run whose only failure is a source it skipped (denied, or missing where that fails the run) is still not ok
  (its runs row says ok 0, last_collect_ok stays, the alert goes out), reads the other sources, answers
  failed "skipped" and exits 6, so the index job can go on after it.
- A reader that wouldn't load, a plug-in whose scan failed or a built-in the registry refused makes the run
  fail the old way, failed "reader" and exit 1, whatever else was skipped beside it.
- An optional source that is missing, or later roots that can't be reached, leave the run ok: exit 0, no failed.
- _HAYFIND_JOB_RUN, when it reads job- and a YYYYMMDD-HHMMSS stamp, goes into the runs row's stats as job_run;
  anything else is left out. A job_run or failed a probe writes into the shared stats never reaches the runs
  row, and an ok run answers no failed.

    scripts/run-tests.sh test_s_collect_skipped

The first class runs hayfind-run in child processes on a stranger's invented world (_collection_controls); the
second runs collect in this process with invented plug-in readers (test_s_reader_specs' Profile and Home).
Every fixture is made up. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_s_reader_specs as RS            # noqa: E402  (its Profile, Home and plug-in world; sets the env up)
from test_s_reader_specs import L, R, S     # noqa: E402
import _reader_plugin as PL                # noqa: E402
from _collection_controls import RUN, TEXT, World, transcript   # noqa: E402

JOB_RUN = "job-20261209-101500"

# ====================================================================== a stranger's world, in children


class TestSkippedInChildren(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-sk-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.w = World(self.tmp)
        self.addCleanup(self.w.stop_server)

    def newest_run(self):
        db = self.w.db()
        try:
            ok, stats = db.execute("SELECT ok, stats FROM runs WHERE kind='collect' ORDER BY rowid DESC LIMIT 1"
                                   ).fetchone()
        finally:
            db.close()
        return ok, json.loads(stats)

    def meta(self, key):
        db = self.w.db()
        try:
            row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        finally:
            db.close()
        return row[0] if row else None

    def test_a_denied_source_alone_exits_6_and_the_rest_is_read(self):
        one = self.w.root("one", {"a.md": TEXT})
        two = self.w.root("two", {"b.md": TEXT})
        projects = Path(self.tmp) / "projects"
        first, second = "11111111-bbbb-4c2d-9e3f-000000000001", "22222222-bbbb-4c2d-9e3f-000000000002"
        transcript(projects, "-proj-a", first, "compost heaps")
        self.w.profile({"roots": [str(one), str(two)], "readers": {"convo": {"projects": str(projects)}}})
        rc, res, err = self.w.collect()
        self.assertEqual((rc, res["ok"]), (0, True), err[-2000:])
        self.assertNotIn("failed", res)
        files = [d for d in self.w.docs() if d.startswith("file:")]
        good = self.meta("last_collect_ok")
        self.assertTrue(good)
        for root in (one, two):                          # every root denied: the whole files source
            os.chmod(str(root), 0)
            self.addCleanup(os.chmod, str(root), 0o700)
        transcript(projects, "-proj-b", second, "zebra quartz")
        rc, res, err = self.w.collect()
        self.assertEqual((rc, res["ok"], res.get("failed")), (6, False, "skipped"), err[-2000:])
        self.assertEqual((res["access.file"], res["access.convo"]), ("denied", "ok"))
        self.assertIn("convo:" + second, self.w.docs())  # the other sources were read
        self.assertEqual([d for d in self.w.docs() if d.startswith("file:")], files)      # nothing deleted
        self.assertEqual(self.w.alerts(), ["permission"])
        ok, stats = self.newest_run()
        self.assertEqual((ok, stats["access.file"]), (0, "denied"))
        self.assertNotIn("failed", stats)                # in collect's output, not in its runs row
        self.assertEqual(self.meta("last_collect_ok"), good)
        rc, out, err = self.w.run(RUN, "collect")        # the plain output says FAILED as before
        self.assertEqual(rc, 6, err[-2000:])
        self.assertTrue(out.startswith("collect FAILED"), out)

    def test_a_required_source_missing_alone_exits_6(self):
        gone = [str(Path(self.tmp) / "gone-1"), str(Path(self.tmp) / "gone-2")]
        self.w.profile({"roots": gone})                  # every named root gone: an unplugged drive, say
        rc, res, err = self.w.collect()
        self.assertEqual((rc, res["ok"], res.get("failed"), res["access.file"]), (6, False, "skipped", "missing"),
                         err[-2000:])
        subjects = [e.get("subject", "") for e in self.w.events("alert") if "alert" in e]   # collect's own
        self.assertEqual(len(subjects), 1, subjects)
        self.assertTrue(subjects[0].startswith("collect couldn't find"), subjects)
        self.assertEqual(self.newest_run()[0], 0)

    def test_an_optional_source_missing_exits_0(self):
        root = self.w.root("r", {"a.md": TEXT})
        self.w.profile({"roots": [str(root)]})           # no projects folder: the conversations are optional
        rc, res, err = self.w.collect()
        self.assertEqual((rc, res["ok"], res["access.convo"]), (0, True, "missing"), err[-2000:])
        self.assertNotIn("failed", res)
        self.assertEqual(self.w.alerts(), [])

    def test_later_roots_unreachable_only_exits_0(self):
        one = self.w.root("one", {"a.md": TEXT})
        self.w.profile({"roots": [str(one), str(Path(self.tmp) / "unmounted")]})
        rc, res, err = self.w.collect()
        self.assertEqual((rc, res["ok"], res.get("roots_unreachable")), (0, True, 1), err[-2000:])
        self.assertNotIn("failed", res)
        self.assertEqual(self.w.alerts(), ["root-missing"])

    def test_the_job_run_goes_into_the_runs_row(self):
        root = self.w.root("r", {"a.md": TEXT})
        self.w.profile({"roots": [str(root)]})
        rc, res, err = self.w.collect(_HAYFIND_JOB_RUN=JOB_RUN)
        self.assertEqual(rc, 0, err[-2000:])
        self.assertEqual(self.newest_run()[1].get("job_run"), JOB_RUN)
        wide = "job-" + "".join(chr(0xFF10 + int(c)) for c in "20261209") + "-101500"     # full-width digits
        for value in (None, "", "job-x;rm", "job-20261209-1015", JOB_RUN + "0", "x" + JOB_RUN, wide):
            rc, res, err = self.w.collect(_HAYFIND_JOB_RUN=value)
            self.assertEqual(rc, 0, err[-2000:])
            self.assertNotIn("job_run", self.newest_run()[1], repr(value))
        os.chmod(str(root), 0)                           # a run that fails names the job's run too
        self.addCleanup(os.chmod, str(root), 0o700)
        rc, res, err = self.w.collect(_HAYFIND_JOB_RUN=JOB_RUN)
        self.assertEqual(rc, 6, err[-2000:])
        ok, stats = self.newest_run()
        self.assertEqual((ok, stats.get("job_run"), stats["access.file"]), (0, JOB_RUN, "denied"))

# ====================================================================== plug-in readers, in this process


HEAD = "import os\nfrom hayfind import common as C\nfrom hayfind.registry import ReaderSpec\n\n\n"


def _doc(name):
    """Plug-in source text for one invented Doc of source `name`."""
    return ('C.Doc(doc_id="%s:1", source="%s", title="%s", date="2026-11-01", date_last="2026-11-01", path="", '
            'content_hash=C.sha256_text("body"), source_key="k", chunks=[C.ChunkIn(0, "X: one\\nbody", '
            '"2026-11-01")], born="2026-11-01T09:00:00+00:00")' % (name, name, name))


SHUT = HEAD + '''def scan(ctx):
    yield %s


def probe(source, fresh=False, stats=None):
    return "denied"


READER = ReaderSpec(name="shut", scan=scan, probe=probe, order=5)
''' % _doc("shut")

OPEN = HEAD + '''def scan(ctx):
    yield %s


READER = ReaderSpec(name="open", scan=scan, order=90)
''' % _doc("open")

BROKEN = HEAD + '''def scan(ctx):
    yield C.Seen("broken:1")
    raise RuntimeError("the scan broke")


READER = ReaderSpec(name="broken", scan=scan, order=6)
'''


def _writer(answer):
    """Plug-in source text for a reader whose probe writes the run's own keys into the shared stats and answers
    `answer`."""
    return HEAD + '''def scan(ctx):
    yield %s


def probe(source, fresh=False, stats=None):
    if stats is not None:
        stats["job_run"] = "job-20991231-235959"
        stats["failed"] = "skipped"
    return "%s"


READER = ReaderSpec(name="writer", scan=scan, probe=probe, order=7)
''' % (_doc("writer"), answer)


class TestSkippedBesideAFault(unittest.TestCase):
    def setUp(self):
        self.base = RS.tmpdir("hf-sf-")
        self.addCleanup(shutil.rmtree, str(self.base), True)
        self.addCleanup(S.registry, True)                 # the defaults again for the next test

    def plug(self, name, text):
        return PL.write_plugin(self.base / name, name + ".py", text)

    def main(self, *sources):
        args = ["collect", "--json"]
        for s in sources:
            args += ["--source", s]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = L.main(args)
        lines = [ln for ln in out.getvalue().splitlines() if ln.startswith("{")]
        return rc, json.loads(lines[-1])

    def ids(self, h, source):
        return sorted(r[0] for r in h.q("SELECT doc_id FROM documents WHERE source=?", source))

    def test_a_denied_plugin_source_alone_exits_6(self):
        with RS.Profile([self.plug("shut", SHUT), self.plug("open", OPEN)]), RS.Home() as h:
            rc, res = self.main("shut", "open")
            self.assertEqual((rc, res["ok"], res.get("failed"), res["access.shut"]), (6, False, "skipped", "denied"))
            self.assertEqual(self.ids(h, "open"), ["open:1"])
            self.assertEqual(h.alerts, ["permission"])

    def test_a_reader_that_wont_load_beside_a_denied_source_exits_1(self):
        with RS.Profile([self.plug("shut", SHUT), self.plug("open", OPEN)]), RS.Home() as h:
            real = L._load_reader

            def gone(name, attr, srcs):
                if srcs == ["open"]:
                    raise RuntimeError("module state lost")
                return real(name, attr, srcs)
            with mock.patch.object(L, "_load_reader", gone):
                rc, res = self.main("shut", "open")
            self.assertEqual((rc, res["ok"], res.get("failed")), (1, False, "reader"))
            self.assertEqual((res["access.shut"], res["incomplete"]), ("denied", ["open"]))
            with mock.patch.object(L, "_load_reader", gone):
                rc, res = self.main("open")              # the fault alone: 1 as well
            self.assertEqual((rc, res.get("failed")), (1, "reader"))

    def test_a_plugin_scan_failure_beside_a_denied_source_exits_1(self):
        with RS.Profile([self.plug("shut", SHUT), self.plug("broken", BROKEN)]), RS.Home():
            rc, res = self.main("shut", "broken")
            self.assertEqual((rc, res["ok"], res.get("failed"), res["errors"]), (1, False, "reader", 1))
            self.assertEqual(res["incomplete"], ["broken"])

    def test_a_refused_builtin_beside_a_denied_source_exits_1(self):
        with RS.Profile([self.plug("shut", SHUT), self.plug("open", OPEN)]) as p, RS.Home():
            self.assertIs(S.registry(), p.reg)
            err = R.RegistryError("import_failed", "an invented built-in failed at import",
                                  origin="builtin:hayfind.readers.invented")
            with mock.patch.object(p.reg, "refused", [err]):
                rc, res = self.main("shut", "open")
            self.assertEqual((rc, res["ok"], res.get("failed")), (1, False, "reader"))
            self.assertEqual(len(res["readers_refused"]), 1)

    def newest_run(self, h):
        ok, stats = h.q("SELECT ok, stats FROM runs WHERE kind='collect' ORDER BY rowid DESC LIMIT 1")[0]
        return ok, json.loads(stats)

    def test_a_probe_cannot_write_the_job_run_or_failed(self):
        with mock.patch.dict(os.environ), RS.Profile([self.plug("writer", _writer("denied")),
                                                      self.plug("open", OPEN)]), RS.Home() as h:
            os.environ.pop("_HAYFIND_JOB_RUN", None)
            rc, res = self.main("writer", "open")
            self.assertEqual((rc, res["ok"], res.get("failed")), (6, False, "skipped"))
            ok, stats = self.newest_run(h)
            self.assertEqual((ok, stats["access.writer"]), (0, "denied"))
            self.assertNotIn("job_run", stats)           # only _HAYFIND_JOB_RUN names the job's run
            self.assertNotIn("failed", stats)
            os.environ["_HAYFIND_JOB_RUN"] = JOB_RUN
            self.main("writer", "open")
            self.assertEqual(self.newest_run(h)[1].get("job_run"), JOB_RUN)

    def test_the_output_carries_the_job_run_only_from_the_index_job(self):
        """collect --json (run()'s dict) names the job's run as the runs row does: from _HAYFIND_JOB_RUN alone,
        never the one a probe wrote into the stats."""
        with mock.patch.dict(os.environ), RS.Profile([self.plug("writer", _writer("ok"))]), RS.Home() as h:
            os.environ.pop("_HAYFIND_JOB_RUN", None)
            rc, res = self.main("writer")
            self.assertEqual((rc, res["ok"]), (0, True))
            self.assertNotIn("job_run", res)
            self.assertNotIn("job_run", self.newest_run(h)[1])
            os.environ["_HAYFIND_JOB_RUN"] = JOB_RUN
            rc, res = self.main("writer")
            self.assertEqual((rc, res.get("job_run"), self.newest_run(h)[1].get("job_run")), (0, JOB_RUN, JOB_RUN))
            os.environ["_HAYFIND_JOB_RUN"] = "not-a-job-run"
            rc, res = self.main("writer")
            self.assertNotIn("job_run", res)
            self.assertNotIn("job_run", self.newest_run(h)[1])

    def test_an_ok_run_answers_no_failed_whatever_a_probe_wrote(self):
        with mock.patch.dict(os.environ), RS.Profile([self.plug("writer", _writer("ok"))]), RS.Home() as h:
            os.environ.pop("_HAYFIND_JOB_RUN", None)
            rc, res = self.main("writer")
            self.assertEqual((rc, res["ok"]), (0, True))
            self.assertNotIn("failed", res)
            self.assertEqual(self.ids(h, "writer"), ["writer:1"])
            ok, stats = self.newest_run(h)
            self.assertEqual(ok, 1)
            self.assertNotIn("job_run", stats)
            self.assertNotIn("failed", stats)

# ====================================================================== collect's private folder helper


class TestPrivateDir(unittest.TestCase):
    """_private_dir closes a folder that lets others in and never makes one: the stores folder is made by
    statefolder.make, before or after."""

    def test_it_closes_a_wide_folder_and_never_makes_one(self):
        base = RS.tmpdir("hf-pd-")
        self.addCleanup(shutil.rmtree, str(base), True)
        wide = base / "wide"
        wide.mkdir(mode=0o755)
        os.chmod(str(wide), 0o755)
        L._private_dir(wide)
        self.assertEqual(oct(wide.stat().st_mode & 0o777), oct(0o700))
        missing = base / "missing"
        self.assertIsNone(L._private_dir(missing))
        self.assertFalse(os.path.lexists(str(missing)))
        with self.assertRaises(TypeError):
            L._private_dir(missing, make=True)       # no branch that makes it


if __name__ == "__main__":
    unittest.main()
