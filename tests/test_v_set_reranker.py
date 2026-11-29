"""test_v_set_reranker.py: with the reranker off, a full search answers exactly as a fast one does.

    scripts/run-tests.sh test_v_set_reranker

End to end on fake models, through the command line and the server it starts on the venv: an invented tier-3
profile collects a folder of notes and builds its main space; a full search reranks (mode_used full, every
result with its reranker score, rerank_ms timed). After `profile set-reranker off` the running server leaves
(its profile moved) and the next one answers a full search exactly as a fast one: the same results in the same
order with the same scores and no reranker score, mode_used fast, no rerank_ms and no note that the reranker
was skipped, as on a tier without a reranker; the logged row says mode full, mode_used fast, with no reranker
model and no reranked list, the server's status shows no reranker loaded, and `hayfind report` leaves out its
"keep the reranker?" pair. After `on` a full search reranks again, as it did before, and the report has the
pair again.

The CLI runs on /usr/bin/python3, embed and the server on the venv (numpy, sqlite-vec); the machine is faked
(64 GB, 40 GB available, so the reranker's 24 GB floor is met).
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

from _harness import LIBEXEC, require_temp_home   # noqa: E402

require_temp_home("test_v_set_reranker")
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")

import numpy as np        # noqa: E402,F401  (the venv: the server and embed need it)
import sqlite_vec         # noqa: E402,F401

PY39 = "/usr/bin/python3"
VPY = sys.executable
RERANK = "nemotron35-rerank-8b"
PROFILE = {"contract": "profile", "contract_version": 1, "tier": "large",
           "models": {"embedder": "nemotron3-8b", "reranker": RERANK}}
WORDS = ("teapot", "bicycle", "harbor", "violin")
QUERY = "which teapot fits the harbor shelf"


class World(object):
    """A notes folder, a state home and a profile; the CLI on /usr/bin/python3, embed and the server on the venv."""

    def __init__(self, n_files=12):
        self.base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-vr-", dir="/tmp")))
        self.home, self.state, self.root = self.base / "h", self.base / "s", self.base / "notes"
        self.projects, self.gpu = self.base / "p", self.base / "g"
        for d in (self.home, self.state, self.root, self.projects, self.gpu):
            d.mkdir()
        for i in range(n_files):
            a, b = WORDS[i % len(WORDS)], WORDS[(i * 3 + 1) % len(WORDS)]
            (self.root / ("note-%02d.md" % i)).write_text(
                "# Note %d\n\nfiller paragraph number %d about the %s, and a little about the %s%s.\n"
                % (i, i, a, b, " on the shelf" if i % 3 == 0 else ""), encoding="utf-8")
        self.profile_path = self.base / "profile.json"
        self.profile_path.write_text(json.dumps(dict(PROFILE, roots=[str(self.root)])), encoding="utf-8")

    def close(self):
        shutil.rmtree(str(self.base), True)

    def env(self, **extra):
        """A clean environment (nothing of the runner's paths, so the profile's root is the one read)."""
        e = {k: os.environ[k] for k in ("PATH", "LANG", "TMPDIR") if k in os.environ}
        e.update(HOME=str(self.home), HAYFIND_HOME=str(self.state), HAYFIND_PROFILE=str(self.profile_path),
                 HAYFIND_PROJECTS=str(self.projects), HAYFIND_GPU_DIR=str(self.gpu),
                 HAYFIND_FAKE_MODELS="1", HAYFIND_FAKE_BATTERY="0", HAYFIND_NO_AUTODEPLOY="1",
                 HAYFIND_NO_LAUNCHD="1", HAYFIND_DRY_MAIL="1", PYTHONDONTWRITEBYTECODE="1",
                 HAYFIND_FAKE_MEMSIZE_GB="64", HAYFIND_FAKE_FREE_GB="40", HAYFIND_VENV_PYTHON=VPY)
        e.update({k: str(v) for k, v in extra.items()})
        return e

    def cli(self, *args):
        return subprocess.run([PY39, "-I", "-B", str(LIBEXEC / "hayfind")] + list(args), env=self.env(),
                              capture_output=True, text=True, timeout=180)

    def embed(self, *args):
        return subprocess.run([VPY, "-I", "-B", str(LIBEXEC / "hayfind-run"), "embed"] + list(args),
                              env=self.env(), capture_output=True, text=True, timeout=180, cwd=str(self.home))

    @staticmethod
    def ok(r):
        if r.returncode != 0:
            raise AssertionError("exit %d: %s" % (r.returncode, (r.stdout + r.stderr)[-2500:]))
        return r

    def search(self, *flags):
        d = json.loads(self.ok(self.cli("search", QUERY, "-k", "6", "--json", "--initiator", "claude",
                                        *flags)).stdout)
        self.assert_ok(d)
        return d

    @staticmethod
    def assert_ok(d):
        if not (d.get("ok") and d.get("results")):
            raise AssertionError("no answer: %s" % json.dumps(d, indent=1)[:2500])

    def logged(self):
        con = sqlite3.connect("file:%s?mode=ro" % (self.state / "log.db"), uri=True)
        try:
            con.row_factory = sqlite3.Row
            return [dict(r) for r in con.execute("SELECT mode, mode_used, rerank_model, rr_top, vec_top, shown "
                                                 "FROM searches ORDER BY search_id")]
        finally:
            con.close()

    def report_pair_3(self):
        """hayfind report's third pair, "keep the reranker?" (counts and model names only)."""
        return json.loads(self.ok(self.cli("report", "--json")).stdout)["pairs"][2]

    def server_status(self):
        """The running server's own status (`server status` prints it under "server"; no server is spawned)."""
        return json.loads(self.ok(self.cli("server", "status")).stdout)["server"]


def same_answer(d):
    """What a full and a fast search must share: the results, in order, with their scores."""
    return [dict(r) for r in d["results"]]


class TestFullWithTheRerankerOff(unittest.TestCase):
    def setUp(self):
        self.w = World()
        self.addCleanup(self.w.close)
        self.w.ok(self.w.cli("collect", "--source", "file", "--json"))
        self.w.ok(self.w.embed("run", "--model", "main"))
        self.addCleanup(self.w.cli, "server", "stop")

    def test_a_full_search_answers_as_a_fast_one(self):
        w = self.w
        full_on = w.search("--no-log")
        fast = w.search("--fast", "--no-log")
        self.assertEqual(full_on["mode_used"], "full")
        self.assertIn("rerank_ms", full_on["timings"])
        self.assertTrue(all(r["score_rr"] is not None for r in full_on["results"]), full_on["results"])
        self.assertEqual(fast["mode_used"], "fast")
        self.assertTrue(all(r["score_rr"] is None for r in fast["results"]))

        out = json.loads(w.ok(w.cli("profile", "set-reranker", "off", "--json")).stdout)
        self.assertEqual((out["state"], out["changes"]), ("off", {"models.reranker": {"was": RERANK, "now": None}}))

        full_off = w.search("--no-log")                       # the server that ran left: its profile moved
        self.assertEqual(full_off["mode_used"], "fast")
        self.assertEqual(same_answer(full_off), same_answer(fast), "the same results, order and scores as fast")
        self.assertTrue(all(r["score_rr"] is None for r in full_off["results"]))
        self.assertNotIn("rerank_ms", full_off["timings"])
        self.assertEqual(full_off["notes"], fast["notes"], "no note that a reranker was skipped")
        self.assertFalse(any("reranker" in str(n) for n in full_off["notes"]), full_off["notes"])
        fast_off = w.search("--fast", "--no-log")
        self.assertEqual(same_answer(fast_off), same_answer(fast), "fast search is as it was")

        logged = w.search()                                   # one logged full search
        self.assertEqual(same_answer(logged), same_answer(fast))
        row = w.logged()[-1]
        self.assertEqual((row["mode"], row["mode_used"], row["rerank_model"], row["rr_top"]),
                         ("full", "fast", None, None))
        self.assertEqual(json.loads(row["shown"]), [r["doc_id"] for r in fast["results"]])
        st = w.server_status()
        self.assertTrue(st.get("ok"), st)
        self.assertIsNone(st["loaded"]["reranker"], st)
        self.assertIsNotNone(st["loaded"]["embedder"], st)
        self.assertEqual(w.report_pair_3().get("off"), "no reranker configured", "the report leaves the pair out")

        w.ok(w.cli("profile", "set-reranker", "on", "--json"))
        full_again = w.search("--no-log")
        self.assertEqual(full_again["mode_used"], "full")
        self.assertEqual(same_answer(full_again), same_answer(full_on), "on again: reranked as before")
        pair = w.report_pair_3()
        self.assertNotIn("off", pair)
        self.assertEqual(pair["pair"], "keep the reranker?")


if __name__ == "__main__":
    unittest.main()
