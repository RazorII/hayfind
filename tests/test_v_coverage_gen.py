"""test_v_coverage_gen.py: coverage.json names the index gen its counts were made at.

    scripts/run-tests.sh test_v_coverage_gen

embed counts the chunks once (`referenced`) and writes coverage.json after every slice and again at the end.
A read-only connection sees a commit made after it opened, so a collect that commits while the embed runs
moves `meta.index_gen` past the counts. Each write must name the gen read before its count, never the gen at
write time. Here `referenced` is wrapped: it notes the gen when a count starts and, after counting, commits a
bump on its own connection (what a collect beside the embed does). Every coverage.json the run, its cleanup,
a run with nothing to embed and gc write must name the gen noted at the start of the latest count. Without the
bump the gen is the index's own, as before; `write_coverage` without `gen` reads the gen at write time. A run
with more texts than one slice holds also commits a bump after every slice's vectors: each slice's write still
names the gen read before the run's count.

Fake models only (HAYFIND_FAKE_MODELS=1); each test builds its own tree under /tmp (a notes folder, a state
home, a profile), collects on /usr/bin/python3 and runs embed in a venv child. Runs on the venv (numpy,
sqlite-vec).
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from _harness import LIBEXEC, SRC, require_temp_home   # noqa: E402

require_temp_home("test_v_coverage_gen")
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")

PY39 = "/usr/bin/python3"
VPY = sys.executable

# The child: wraps referenced, commit_vectors and write_coverage in hayfind.embed, runs one step, prints what it
# saw as JSON.
CHILD = r"""
import json, sqlite3, sys
sys.path.insert(0, sys.argv[1])
step, bump, late, each = sys.argv[2], sys.argv[3] == "bump", sys.argv[4] == "late", sys.argv[5] == "each"
from hayfind import common as C
from hayfind import embed as E
from hayfind import models as M

counts, writes, slices = [], [], []
real_referenced, real_write, real_commit = E.referenced, E.write_coverage, E.commit_vectors


def gen_now():
    db = sqlite3.connect(str(C.P.index_db), timeout=30)
    try:
        return C.meta_get(db, "index_gen", "0")
    finally:
        db.close()


def commit_beside(add_chunk):
    # a collect landing while embed counts: its own connection, its own commit
    db = sqlite3.connect(str(C.P.index_db), timeout=30)
    try:
        with db:
            if add_chunk:
                db.execute("INSERT INTO chunks(doc_id, seq, text, text_hash) SELECT doc_id, 9999, ?, ? "
                           "FROM documents ORDER BY doc_id LIMIT 1",
                           ("a late paragraph about the heron and the reed", "late-text-hash-0001"))
            C.bump(db, "index_gen")
    finally:
        db.close()


def referenced(ix):
    counts.append(gen_now())
    out = real_referenced(ix)
    if bump:
        commit_beside(late and len(counts) == 1)
    return out


def commit_vectors(*a, **k):
    n = real_commit(*a, **k)
    slices.append(len(a[1]))
    if each:
        commit_beside(False)
    return n


def write_coverage(*a, **k):
    data = real_write(*a, **k)
    writes.append({"stamped": data["index_gen"], "count_started_at": counts[-1] if counts else None,
                   "covered": data["covered"], "missing": data["missing"]})
    return data


E.referenced, E.write_coverage, E.commit_vectors = referenced, write_coverage, commit_vectors
out = {}
if step == "run":
    out["code"] = E.run("main")
elif step == "full":
    out["code"] = E.run("main", full=True)
elif step == "gc":
    out["gc"] = E.gc_run()
elif step == "direct":
    ix = C.open_index(readonly=True)
    vdb = E.open_vec(M.MAIN)
    try:
        ref = real_referenced(ix)
        out["before"] = gen_now()
        out["none"] = real_write(M.MAIN, ix, vdb, ref)["index_gen"]
        commit_beside(False)
        out["after"] = gen_now()
        out["none_after"] = real_write(M.MAIN, ix, vdb, ref, gen=None)["index_gen"]
        out["given"] = real_write(M.MAIN, ix, vdb, ref, gen="41")["index_gen"]
    finally:
        vdb.close()
        ix.close()
out.update(counts=counts, writes=writes, slices=slices, slice=C.SLICE, final=gen_now())
cov = M.vec_folder(M.MAIN) / "coverage.json"
out["file"] = json.loads(cov.read_text()) if cov.exists() else None
print(json.dumps(out))
"""


class World(object):
    """A notes folder, a state home and a profile; collect on /usr/bin/python3, the embed child on the venv."""

    def __init__(self, n_files=30):
        self.base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-cg-", dir="/tmp")))
        self.home, self.state, self.root = self.base / "h", self.base / "s", self.base / "notes"
        self.projects, self.gpu = self.base / "p", self.base / "g"
        for d in (self.home, self.state, self.root, self.projects, self.gpu):
            d.mkdir()
        for i in range(n_files):
            (self.root / ("note-%02d.md" % i)).write_text(
                "# Note %d\n\nparagraph number %d about the %s.\n" % (i, i, "lantern" if i % 2 else "kayak"),
                encoding="utf-8")
        self.profile_path = self.base / "profile.json"
        self.profile_path.write_text(json.dumps({"contract": "profile", "contract_version": 1,
                                                 "roots": [str(self.root)]}), encoding="utf-8")

    def close(self):
        shutil.rmtree(str(self.base), True)

    def env(self):
        e = {k: os.environ[k] for k in ("PATH", "LANG", "TMPDIR") if k in os.environ}
        e.update(HOME=str(self.home), HAYFIND_HOME=str(self.state), HAYFIND_PROFILE=str(self.profile_path),
                 HAYFIND_PROJECTS=str(self.projects), HAYFIND_GPU_DIR=str(self.gpu),
                 HAYFIND_FAKE_MODELS="1", HAYFIND_FAKE_BATTERY="0", HAYFIND_NO_AUTODEPLOY="1",
                 HAYFIND_NO_LAUNCHD="1", HAYFIND_DRY_MAIL="1", PYTHONDONTWRITEBYTECODE="1",
                 HAYFIND_FAKE_MEMSIZE_GB="16")
        return e

    def ok(self, r):
        if r.returncode != 0:
            raise AssertionError("exit %d: %s" % (r.returncode, (r.stdout + r.stderr)[-2500:]))
        return r

    def collect(self):
        return self.ok(subprocess.run([PY39, "-I", "-B", str(LIBEXEC / "hayfind"), "collect", "--source", "file",
                                       "--json"], env=self.env(), capture_output=True, text=True, timeout=180))

    def child(self, step, bump=True, late=False, each=False):
        r = self.ok(subprocess.run([VPY, "-I", "-B", "-c", CHILD, str(SRC), step, "bump" if bump else "no",
                                    "late" if late else "no", "each" if each else "no"], env=self.env(),
                                   capture_output=True, text=True, timeout=180, cwd=str(self.home)))
        return json.loads(r.stdout.strip().splitlines()[-1])


class Base(unittest.TestCase):
    N_FILES = 30                                                  # one slice's worth of texts

    def setUp(self):
        self.w = World(self.N_FILES)
        self.addCleanup(self.w.close)
        self.w.collect()

    def assert_each_write_names_its_count(self, out):
        self.assertTrue(out["writes"], out)
        for i, w in enumerate(out["writes"]):
            self.assertEqual(w["stamped"], w["count_started_at"],
                             "write %d names the gen read before its count, not the one at write time: %r" % (i, out))
        self.assertEqual(out["file"]["index_gen"], out["writes"][-1]["stamped"])


class TestACommitWhileEmbedCounts(Base):

    def test_the_run_and_its_cleanup_name_the_gen_from_before_the_bump(self):
        out = self.w.child("run")
        self.assertEqual(out["code"], 0, out)
        self.assertEqual(len(out["counts"]), 2, "the run's count and the cleanup's")
        self.assertGreaterEqual(len(out["writes"]), 2, "at least one slice's write and the cleanup's")
        self.assert_each_write_names_its_count(out)
        first, last = int(out["counts"][0]), int(out["counts"][1])
        self.assertEqual(last, first + 1, "the bump after the run's count")
        self.assertTrue(all(w["stamped"] == str(first) for w in out["writes"][:-1]), out)
        self.assertEqual(out["file"]["index_gen"], str(last), "the cleanup's write")
        self.assertEqual(int(out["final"]), last + 1, "the index moved on past the file's gen")
        self.assertEqual(out["file"]["missing"], 0)

    def test_a_full_run_names_each_recount_s_gen(self):
        out = self.w.child("full", late=True)
        self.assertEqual(out["code"], 0, out)
        self.assertEqual(len(out["counts"]), 4, "the first count, two recounts and the cleanup's: %r" % out)
        self.assert_each_write_names_its_count(out)
        stamped = {w["stamped"] for w in out["writes"]}
        self.assertIn(out["counts"][1], stamped, "the late chunk's slice names the recount's gen")
        self.assertEqual(out["file"]["missing"], 0, "the late chunk has its vector")
        self.assertEqual(int(out["final"]), int(out["file"]["index_gen"]) + 1)

    def test_a_run_with_nothing_to_embed_names_the_gen_from_before_the_bump(self):
        self.assertEqual(self.w.child("run", bump=False)["code"], 0)
        out = self.w.child("run")
        self.assertEqual(out["code"], 0, out)
        self.assertEqual(len(out["counts"]), 1, "no model loaded, so no cleanup count")
        self.assertEqual(len(out["writes"]), 1, out)
        self.assert_each_write_names_its_count(out)
        self.assertEqual(int(out["final"]), int(out["file"]["index_gen"]) + 1)

    def test_gc_names_the_gen_from_before_the_bump(self):
        self.assertEqual(self.w.child("run", bump=False)["code"], 0)
        out = self.w.child("gc")
        self.assertEqual(len(out["counts"]), 1, out)
        self.assertEqual(len(out["writes"]), 1, "the main space's folder: %r" % out)
        self.assert_each_write_names_its_count(out)
        self.assertEqual(int(out["final"]), int(out["file"]["index_gen"]) + 1)


class TestWithoutACommitBeside(Base):

    def test_every_write_names_the_index_s_gen_as_before(self):
        out = self.w.child("run", bump=False)
        self.assertEqual(out["code"], 0, out)
        self.assert_each_write_names_its_count(out)
        self.assertTrue(all(w["stamped"] == out["final"] for w in out["writes"]), out)
        self.assertEqual(out["file"]["index_gen"], out["final"])
        out = self.w.child("gc", bump=False)
        self.assertEqual(out["file"]["index_gen"], out["final"])

    def test_the_file_says_what_was_counted_and_how_many_documents_wait(self):
        db = sqlite3.connect(str(self.w.state / "index.db"))
        self.addCleanup(db.close)
        self.assertEqual(self.w.child("run", bump=False)["code"], 0)
        last = db.execute("SELECT MAX(chunk_id) FROM chunks").fetchone()[0]
        with db:
            db.execute("UPDATE chunks SET text_hash='late-' || chunk_id WHERE chunk_id > ?", (last - 3,))
        waits = db.execute("SELECT COUNT(DISTINCT doc_id) FROM chunks WHERE chunk_id > ?", (last - 3,)).fetchone()[0]
        out = self.w.child("gc", bump=False)
        self.assertGreater(waits, 1)
        self.assertEqual((out["file"]["missing_docs"], out["file"]["last_chunk"]), (waits, last), out)
        self.assertEqual(self.w.child("run", bump=False)["file"]["missing_docs"], 0)

    def test_an_archive_that_waits_is_one_file(self):
        from hayfind import embed
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE chunks(doc_id, text_hash)")
        db.executemany("INSERT INTO chunks VALUES (?, ?)", [
            ("file:a.md", "1"), ("file:b.md", "had"), ("file:x.zip", "2"), ("file:x.zip//a.md", "3"),
            ("file:x.zip//in.zip//a.md", "4"), ("file:y.zip", "had"), ("file:y.zip//a.md", "5"), ("convo:a//b", "6")])
        self.assertEqual(embed._missing_docs(db, {"had"}), 4)

    def test_write_coverage_without_gen_reads_it_at_write_time(self):
        self.assertEqual(self.w.child("run", bump=False)["code"], 0)
        out = self.w.child("direct", bump=False)
        self.assertEqual(out["none"], out["before"])
        self.assertEqual(int(out["after"]), int(out["before"]) + 1)
        self.assertEqual(out["none_after"], out["after"], "gen=None: read when it writes, as before")
        self.assertEqual(out["given"], "41", "a given gen is the one written")
        self.assertEqual(out["file"]["index_gen"], "41")


class TestARunOfSeveralSlices(Base):
    N_FILES = 1200                                                # more distinct texts than two slices hold

    def test_every_slice_s_write_names_the_gen_from_before_the_run_s_count(self):
        out = self.w.child("run", each=True)
        self.assertEqual(out["code"], 0, out)
        self.assertEqual(len(out["counts"]), 2, "the run's count and the cleanup's")
        slices = out["slices"]
        self.assertGreaterEqual(len(slices), 3, "several slices: %r" % slices)
        self.assertTrue(all(0 < n <= out["slice"] for n in slices), slices)
        self.assertEqual(len(out["writes"]), len(slices) + 1, "a write after every slice and the cleanup's")
        covered = [w["covered"] for w in out["writes"][:-1]]
        self.assertEqual(covered, sorted(set(covered)), "each slice's write counts more vectors: %r" % covered)
        self.assert_each_write_names_its_count(out)
        first, last = int(out["counts"][0]), int(out["counts"][1])
        self.assertEqual(last, first + 1 + len(slices), "a bump after the run's count and after every slice")
        for i, w in enumerate(out["writes"][:-1]):
            self.assertEqual(w["stamped"], str(first), "slice %d's write keeps the run's gen: %r" % (i, out["writes"]))
        self.assertEqual(out["file"]["index_gen"], str(last), "the cleanup's write")
        self.assertEqual(out["file"]["missing"], 0)
        self.assertEqual(int(out["final"]), last + 1, "the index moved on past the file's gen")


if __name__ == "__main__":
    unittest.main()
