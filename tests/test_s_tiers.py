"""test_s_tiers.py: the tier data, the Mac's memory, and which models a profile selects.

    scripts/run-tests.sh test_s_tiers

- tiers.json: the four tiers in order (exact, small, medium, large) with their cut-offs (under 24 GiB, 24 to
  47, 48 and up), models, dtypes and the reranker's floor, and tier 1's embedder_from (voyage-4-nano from 12
  GiB); every model it names is a row in models and every row is in it; the measured indexing peaks; the
  profile's default tier and embedder are tier 1's own; a malformed embedder_from is refused like any other bad
  data (a model nobody knows, the tier's own embedder, one the tier doesn't offer, a threshold outside the
  tier's memory or not a number, one on tier 0).
- pick(): 8, 16, 32 and 64 GiB pick tiers 1, 1, 2 and 3 (with a fake memsize and HAYFIND_FAKE_FREE_GB, through
  the CLI's set-tier auto as well), the boundaries, and tier 0 when the memory can't be read. embedder_for():
  tier 1's embedder by memory, F2LLM-v2-0.6B below 12 GiB and voyage-4-nano from exactly 12 GiB (12884901888
  bytes; 16 GiB is 17179869184) up to tier 2's 24, each the other's option; a tier without embedder_from, tier
  0, and memory that can't be read.
- The memory probes: hw.memsize, kern.memorystatus_level times memsize, vm_stat's sum as the fallback, and their
  stand-ins under fake models only.
- select(): a stranger's default profile, the owner's shape (tier large with its three models), the exact tier,
  an unknown or null embedder, a tier that names another embedder, a profile that keeps its tier-1 embedder
  whatever the memory (the profile's models run, never the tier's default), dtypes, the challenger rule, the
  reranker's floor (the profile's, else the larger of the tier's and 3/8 of the memory), and the record of the space
  searches use (vec/main.json): kept while another space (another embedder, dtype or row lock) is built beside
  it, ignored when its folder is gone, misnamed, without a matching model.json, or it can't be read; with no
  record, the best existing space of the profile's embedder; a stand-in record (set-tier's dry run).
- The owner's vector spaces are unchanged: a profile shaped like the owner's resolves to the lock rows, lock8,
  model tags and folder names the old engine computes (the golden below, taken from the frozen old side on
  2026-11-18), with real locks (the fake-model lock turned off in the child).
- report's keys follow the selection.

Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from _harness import LIBEXEC, SRC, require_temp_home   # noqa: E402

require_temp_home("test_s_tiers")

from hayfind import config, tiers   # noqa: E402

PY = "/usr/bin/python3"
GIB = 2 ** 30
EMBEDDERS = ("nemotron3-8b", "f2llm-v2-4b", "f2llm-v2-0.6b", "voyage-4-nano")
F2, VOYAGE = "f2llm-v2-0.6b", "voyage-4-nano"   # tier 1's embedder below 12 GiB, and from 12 GiB up
RERANK = "nemotron35-rerank-8b"

# The owner's profile, as far as the models go: tier large, its three models named, the reranker's floor.
OWNER_SHAPED = {"contract": "profile", "contract_version": 1, "tier": "large",
                "models": {"embedder": "nemotron3-8b", "challenger": "f2llm-v2-4b", "reranker": RERANK,
                           "device": "auto"},
                "memory": {"reranker_min_free_gib": 24}}

# Taken from the frozen old engine (its models module, a clean environment, real locks) on 2026-11-18: the lock
# rows, lock8 and tags of its MAIN and CHALLENGER and its reranker's tag. The owner's index and vector folders
# carry these names; a change of any of them would orphan the owner's vectors.
F2_Q = "Instruct: Given a question, retrieve passages that can help answer the question.\nQuery: "
GOLDEN = {
    "nemotron3-8b": {"lock8": "3fd71e2f", "tag": "nemotron3-8b@3fd71e2f", "folder": "nemotron3-8b-3fd71e2f",
                     "row": {"model": "nvidia/Nemotron-3-Embed-8B-BF16",
                             "revision": "d1f2f25730bbd775b99b29185134bc86653bf2d1", "dim": 4096,
                             "q_prompt": "query: ", "d_prompt": "passage: ", "encode_kw": {}, "dtype": "bfloat16",
                             "max_tokens": 1024, "pad_multiple": 64}},
    "f2llm-v2-4b": {"lock8": "1d46cb49", "tag": "f2llm-v2-4b@1d46cb49", "folder": "f2llm-v2-4b-1d46cb49",
                    "row": {"model": "codefuse-ai/F2LLM-v2-4B",
                            "revision": "3e5652543fb453386a9bba24d82702da4f3a0427", "dim": 2560,
                            "q_prompt": F2_Q, "d_prompt": "", "encode_kw": {}, "dtype": "bfloat16",
                            "max_tokens": 1024, "pad_multiple": 64}},
    RERANK: {"tag": RERANK + "@f88f8d91"},
}

LOCKS = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from hayfind import models as M
M.fake_models = lambda: False             # the real lock rows: nothing is loaded
M.refresh()                               # the selection again, its record checked against real locks
from hayfind import report
out = {"keys": [M.MAIN, M.CHALLENGER, M.RERANK, M.NEXT], "dtype": M.DTYPE, "spaces": {},
       "report": [report.MAIN, report.CHALLENGER, report.RERANK], "warnings": M.SELECTION["warnings"]}
for k in (M.MAIN, M.CHALLENGER):
    if k:
        out["spaces"][k] = {"lock8": M.lock8(k), "tag": M.model_tag(k), "folder": M.vec_folder(k).name,
                            "row": M.lock_row(k)}
if M.RERANK:
    out["spaces"][M.RERANK] = {"tag": M.model_tag(M.RERANK)}
print(json.dumps(out))
"""


class TempHome(object):
    """A temp folder with a home, a state home and profiles; child() runs code with them."""

    def __init__(self):
        self.base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-ti-", dir="/tmp")))
        self.home, self.state = self.base / "home", self.base / "state"
        for d in (self.home, self.state):
            d.mkdir()
        self.n = 0

    def close(self):
        shutil.rmtree(str(self.base), True)

    def profile(self, data):
        self.n += 1
        p = self.base / ("profile-%d.json" % self.n)
        p.write_text(json.dumps(data), encoding="utf-8")
        return p

    def env(self, profile, **extra):
        e = dict(os.environ)
        for k in ("HAYFIND_FAKE_MEMSIZE_GB", "HAYFIND_FAKE_FREE_GB"):
            e.pop(k, None)
        e.update(HOME=str(self.home), HAYFIND_HOME=str(self.state), HAYFIND_PROFILE=str(profile),
                 HAYFIND_FAKE_MODELS="1", HAYFIND_NO_AUTODEPLOY="1", PYTHONDONTWRITEBYTECODE="1",
                 HAYFIND_FAKE_MEMSIZE_GB="16")                      # never this Mac's own memory
        e.update({k: str(v) for k, v in extra.items()})
        return e

    def child(self, code, profile, *args, **extra):
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(SRC)] + list(args), env=self.env(profile, **extra),
                           capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            raise AssertionError("child failed (%d): %s" % (r.returncode, r.stderr[-2000:]))
        return json.loads(r.stdout)

    def cli(self, profile, *args, **extra):
        return subprocess.run([PY, "-I", "-B", str(LIBEXEC / "hayfind")] + list(args), env=self.env(profile, **extra),
                              capture_output=True, text=True, timeout=120)


def make_space(vec_dir, folder, complete=True):
    """A vector folder as embed leaves it: vec.db (contents don't matter here), coverage.json."""
    d = Path(vec_dir) / folder
    d.mkdir(parents=True, exist_ok=True)
    (d / "vec.db").write_bytes(b"x")
    (d / "coverage.json").write_text(json.dumps({"covered": 9, "missing": 0 if complete else 3}))
    return d

# ====================================================================== the data


class TestTheData(unittest.TestCase):
    def test_four_tiers_named_as_the_profile_names_them(self):
        ts = tiers.tiers()
        self.assertEqual([t["tier"] for t in ts], [0, 1, 2, 3])
        self.assertEqual(tuple(t["name"] for t in ts), config.TIERS)
        self.assertEqual(tiers.NAMES, config.TIERS)
        self.assertEqual([t["min_memsize_gib"] for t in ts], [None, 0, 24, 48])

    def test_each_tiers_models(self):
        want = {0: (None, [], None, None, None), 1: ("f2llm-v2-0.6b", ["voyage-4-nano"], None, "float16", None),
                2: ("f2llm-v2-4b", [], None, "bfloat16", None), 3: ("nemotron3-8b", [], RERANK, "bfloat16", 24)}
        for n, (emb, opts, rr, dtype, floor) in want.items():
            t = tiers.tier_of(n)
            self.assertEqual((t["embedder"], t["embedder_options"], t["reranker"], t["dtype"],
                              t["reranker_min_free_gib"]), (emb, opts, rr, dtype, floor), n)
        self.assertEqual([t["embedder_from"] for t in tiers.tiers()],
                         [None, {"min_memsize_gib": 12, "embedder": VOYAGE}, None, None])

    def test_measured_peaks(self):
        self.assertEqual([tiers.index_peak_gib(k) for k in ("f2llm-v2-0.6b", "voyage-4-nano", "f2llm-v2-4b",
                                                             "nemotron3-8b")], [3.2, 3.8, 12.7, 24.3])
        self.assertIsNone(tiers.index_peak_gib(RERANK))                 # a reranker indexes nothing
        self.assertIsNone(tiers.index_peak_gib("no-such-model"))
        self.assertIsNone(tiers.index_peak_gib(None))
        self.assertEqual(tiers.model_info(RERANK)["query_gib"], 21.9)

    def test_every_model_is_a_row_and_every_row_a_model(self):
        from hayfind import models as M
        ms = tiers.models()
        self.assertEqual({k for k, m in ms.items() if m["kind"] == "embedder"}, set(M.MODELS))
        self.assertEqual({k for k, m in ms.items() if m["kind"] == "reranker"}, set(M.RERANKERS))
        self.assertEqual(set(M.MODELS), set(EMBEDDERS))
        for k, m in ms.items():
            row = M.MODELS.get(k) or M.RERANKERS[k]
            self.assertNotIn("remote_code", m, k)               # no model runs its repository's code
            self.assertNotIn("remote_code", row, k)
        self.assertEqual([k for k in sorted(ms) if (M.MODELS.get(k) or {}).get("own_class")], ["voyage-4-nano"])

    def test_the_new_rows_are_pinned(self):
        from hayfind import models as M
        f2, vo = M.MODELS["f2llm-v2-0.6b"], M.MODELS["voyage-4-nano"]
        self.assertEqual((f2["id"], f2["rev"], f2["q"], f2["d"], f2["dim"]),
                         ("codefuse-ai/F2LLM-v2-0.6B", "8786315a8711c242ee03ec67c74dd9ad0a61e2cf", F2_Q, "", 1024))
        self.assertEqual((vo["id"], vo["rev"], vo["dim"], vo["moved_from"]),
                         ("MongoDB/voyage-4-nano", "433ece5e27a1611e9360dd7134ecaaf79fb3681d", 2048,
                          "voyageai/voyage-4-nano"))
        self.assertEqual((vo["q"], vo["d"]), ("Represent the query for retrieving supporting documents: ",
                                              "Represent the document for retrieval: "))
        self.assertTrue(vo["own_class"])
        self.assertFalse(f2.get("own_class"))

    def test_the_profile_default_is_tier_one(self):
        d = config.defaults()
        t = tiers.tier_of(d["tier"])
        self.assertEqual(t["tier"], 1)
        self.assertEqual(d["models"]["embedder"], t["embedder"])
        self.assertEqual(d["models"]["reranker"], t["reranker"])

    def test_bad_data_is_named(self):
        good = json.loads(tiers.DATA_FILE.read_text(encoding="utf-8"))
        self.assertEqual(tiers._check(good), [])
        for change in (lambda d: d["tiers"].pop(), lambda d: d["tiers"][2].update(name="huge"),
                       lambda d: d["tiers"][3].update(embedder=RERANK), lambda d: d["tiers"][1].update(dtype="fp8"),
                       lambda d: d["tiers"][2].update(min_memsize_gib=60), lambda d: d.update(version=2),
                       lambda d: d["models"]["f2llm-v2-4b"].update(kind="other"),
                       lambda d: d["tiers"][1].update(embedder_options=["nope"])):
            d = json.loads(json.dumps(good))
            change(d)
            self.assertTrue(tiers._check(d), d)

    def test_a_malformed_split_is_named(self):
        good = json.loads(tiers.DATA_FILE.read_text(encoding="utf-8"))
        split = lambda **kw: lambda d: d["tiers"][1]["embedder_from"].update(**kw)     # noqa: E731
        for change, why in (
                (split(embedder="nope"), "is no embedder in models"),
                (split(embedder=RERANK), "is no embedder in models"),
                (split(embedder=F2), "not one of the tier's embedder_options"),           # the tier's own
                (split(embedder="f2llm-v2-4b"), "not one of the tier's embedder_options"),  # known, not offered
                (split(min_memsize_gib=0), "isn't inside the tier's memory"),            # the tier's own floor
                (split(min_memsize_gib=24), "isn't inside the tier's memory"),           # tier 2's
                (split(min_memsize_gib=-1), "isn't inside the tier's memory"),
                (split(min_memsize_gib="12"), "must be a number"),
                (split(min_memsize_gib=True), "must be a number"),
                (split(min_memsize_gib=float("inf")), "must be a number"),
                (lambda d: d["tiers"][1]["embedder_from"].pop("embedder"), "is no embedder in models"),
                (lambda d: d["tiers"][1].update(embedder_from=[12, VOYAGE]), "must be null or an object"),
                (lambda d: d["tiers"][0].update(embedder_from={"min_memsize_gib": 12, "embedder": VOYAGE}),
                 "on a tier that runs no embedder"),
                (lambda d: d["tiers"][3].update(embedder_from={"min_memsize_gib": 64, "embedder": VOYAGE}),
                 "not one of the tier's embedder_options"),
                (lambda d: d["tiers"][1].update(embedder_options=[VOYAGE, F2]), "its embedder and one of its options"),
                (lambda d: d["tiers"][1].update(embedder_options=[VOYAGE, VOYAGE]), "an option is listed twice")):
            d = json.loads(json.dumps(good))
            change(d)
            bad = tiers._check(d)
            self.assertEqual(len(bad), 1, bad)
            self.assertIn(why, bad[0])
        for change in (lambda d: [t.pop("embedder_from") for t in d["tiers"]],          # left out: none
                       lambda d: d["tiers"][1]["embedder_from"].update(min_memsize_gib=23.5, note="kept")):
            d = json.loads(json.dumps(good))
            change(d)
            self.assertEqual(tiers._check(d), [])

# ====================================================================== pick


class TestPick(unittest.TestCase):
    def test_8_16_32_64_gib_pick_tiers_1_1_2_3(self):
        got = [tiers.pick(n * GIB) for n in (8, 16, 32, 64)]
        self.assertEqual([t["tier"] for t in got], [1, 1, 2, 3])
        self.assertEqual([t["embedder"] for t in got], [F2, VOYAGE, "f2llm-v2-4b", "nemotron3-8b"])
        self.assertEqual([t["embedder_options"] for t in got], [[VOYAGE], [F2], [], []])
        self.assertEqual([t["reranker"] for t in got], [None, None, None, RERANK])
        self.assertEqual([t["dtype"] for t in got], ["float16", "float16", "bfloat16", "bfloat16"])
        self.assertEqual([t["reranker_min_free_gib"] for t in got], [None, None, None, 24])
        for t in got:
            self.assertTrue({"tier", "name", "embedder", "reranker", "dtype", "reranker_min_free_gib"} <= set(t))

    def test_the_cut_offs(self):
        for gib, want in ((0.5, 1), (23.99, 1), (24, 2), (36, 2), (47.99, 2), (48, 3), (128, 3), (512, 3)):
            self.assertEqual(tiers.pick(int(gib * GIB))["tier"], want, gib)

    def test_tier_ones_embedder_by_memory(self):
        """F2LLM-v2-0.6B below 12 GiB, voyage-4-nano from exactly 12 GiB up to tier 2's 24; each the other's
        option. pick() and embedder_for() answer alike, and the tier itself (tier_of) is as tiers.json has it."""
        self.assertEqual((12 * GIB, 16 * GIB), (12884901888, 17179869184))   # 16: what a 16 GB Mac reports
        for n, want in ((8 * GIB, F2), (int(11.99 * GIB), F2), (12 * GIB - 1, F2), (12 * GIB, VOYAGE),
                        (16 * GIB, VOYAGE), (18 * GIB, VOYAGE), (int(23.99 * GIB), VOYAGE)):
            other = VOYAGE if want == F2 else F2
            self.assertEqual(tiers.embedder_for(1, n), (want, [other]), n)
            self.assertEqual(tiers.embedder_for("small", n), (want, [other]), n)
            t = tiers.pick(n)
            self.assertEqual((t["tier"], t["embedder"], t["embedder_options"]), (1, want, [other]), n)
        t = tiers.pick(24 * GIB)
        self.assertEqual((t["tier"], t["embedder"], t["embedder_options"]), (2, "f2llm-v2-4b", []), "tier 2 as before")
        self.assertEqual(tiers.embedder_for(1, 64 * GIB), (VOYAGE, [F2]), "set-tier small on a bigger Mac: from 12 up")
        for v in (None, 0, -GIB, "lots", float("nan")):
            self.assertEqual(tiers.embedder_for(1, v), (F2, [VOYAGE]), "unreadable memory: the tier's own (%r)" % v)
        for n in (8 * GIB, 16 * GIB, 64 * GIB):
            self.assertEqual(tiers.embedder_for(2, n), ("f2llm-v2-4b", []))
            self.assertEqual(tiers.embedder_for("large", n), ("nemotron3-8b", []))
            self.assertEqual(tiers.embedder_for(0, n), (None, []))
        with self.assertRaises(ValueError):
            tiers.embedder_for("huge", 16 * GIB)
        self.assertEqual((tiers.tier_of(1)["embedder"], tiers.tier_of(1)["embedder_options"]), (F2, [VOYAGE]))

    def test_memory_that_cant_be_read_is_tier_zero(self):
        for v in (None, 0, -GIB, "lots", float("nan")):
            t = tiers.pick(v)
            self.assertEqual((t["tier"], t["name"], t["embedder"]), (0, "exact", None), v)
            self.assertIn("can't be read", t["why"])

    def test_tier_of(self):
        for word, want in ((0, 0), (3, 3), ("2", 2), ("exact", 0), ("Small", 1), (" medium ", 2), ("LARGE", 3)):
            self.assertEqual(tiers.tier_of(word)["tier"], want, word)
        for bad in (4, -1, True, "huge", "", None, 2.0):
            with self.assertRaises(ValueError):
                tiers.tier_of(bad)

    def test_a_copy_each_time(self):
        t = tiers.pick(64 * GIB)
        t["embedder"] = "changed"
        self.assertEqual(tiers.pick(64 * GIB)["embedder"], "nemotron3-8b")

# ====================================================================== the memory probes


class TestMemory(unittest.TestCase):
    def setUp(self):
        # the real probes, under whatever machine a runner stands in (tests/conftest.py fakes one for every test)
        p = mock.patch.dict(os.environ)
        p.start()
        self.addCleanup(p.stop)
        for k in ("HAYFIND_FAKE_MEMSIZE_GB", "HAYFIND_FAKE_FREE_GB"):
            os.environ.pop(k, None)

    def run_with(self, fn, sysctl_out, vm_out="Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
                                              "Pages free:  65536.\nPages inactive:  65536.\n"):
        def fake(argv, **kw):
            if argv[0] == "/usr/sbin/sysctl":
                return subprocess.CompletedProcess(argv, 0, sysctl_out, "")
            return subprocess.CompletedProcess(argv, 0, vm_out, "")
        with mock.patch.object(tiers.subprocess, "run", fake):
            return fn()

    def test_memsize(self):
        with mock.patch.dict(os.environ, {"HAYFIND_FAKE_MODELS": "1", "HAYFIND_FAKE_MEMSIZE_GB": ""}):
            self.assertEqual(self.run_with(tiers.memsize_bytes, "68719476736\n"), 64 * GIB)
        with mock.patch.dict(os.environ, {"HAYFIND_FAKE_MODELS": "1", "HAYFIND_FAKE_MEMSIZE_GB": "16"}):
            self.assertEqual(self.run_with(tiers.memsize_bytes, "68719476736\n"), 16 * GIB)
        for bad in ("x", "0", "-4", "inf"):
            with mock.patch.dict(os.environ, {"HAYFIND_FAKE_MODELS": "1", "HAYFIND_FAKE_MEMSIZE_GB": bad}):
                self.assertIsNone(tiers.memsize_bytes(), bad)
        with mock.patch.dict(os.environ, {"HAYFIND_FAKE_MODELS": "0", "HAYFIND_FAKE_MEMSIZE_GB": "16"}):
            self.assertEqual(self.run_with(tiers.memsize_bytes, "68719476736\n"), 64 * GIB,
                             "the stand-in counts only under fake models")

    def test_memsize_without_sysctl_reads_the_page_count(self):
        """The one check that reads this Mac's own memory (its page count, twice, and compares)."""
        with mock.patch.dict(os.environ, {"HAYFIND_FAKE_MEMSIZE_GB": ""}):
            got = self.run_with(tiers.memsize_bytes, "")
        self.assertEqual(got, os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE"))

    def test_free_memory(self):
        with mock.patch.dict(os.environ, {"HAYFIND_FAKE_FREE_GB": ""}):
            self.assertAlmostEqual(self.run_with(tiers.free_gib, "57\n68719476736\n"), 0.57 * 64, places=3)
            for broken in ("", "x\ny\n", "0\n68719476736\n", "101\n68719476736\n"):
                self.assertAlmostEqual(self.run_with(tiers.free_gib, broken), 2.0, places=3)   # vm_stat's sum
        with mock.patch.dict(os.environ, {"HAYFIND_FAKE_MODELS": "1", "HAYFIND_FAKE_FREE_GB": "9.5"}):
            self.assertEqual(tiers.free_gib(), 9.5)
        with mock.patch.dict(os.environ, {"HAYFIND_FAKE_MODELS": "0", "HAYFIND_FAKE_FREE_GB": "9.5"}):
            self.assertAlmostEqual(self.run_with(tiers.free_gib, "50\n17179869184\n"), 8.0, places=3)

    def test_vm_stat(self):
        self.assertAlmostEqual(self.run_with(tiers.vm_stat_gib, ""), 2.0, places=3)
        with mock.patch.object(tiers.subprocess, "run", side_effect=OSError("no")):
            self.assertIsNone(tiers.vm_stat_gib())


class TestPickThroughTheCommandLine(unittest.TestCase):
    """The acceptance: with a fake memsize and HAYFIND_FAKE_FREE_GB, `profile set-tier auto` on a stranger's
    profile writes tiers 1, 1, 2 and 3 for 8, 16, 32 and 64 GiB (tier 1 with F2LLM-v2-0.6B on 8 and
    voyage-4-nano on 16), and the reranker's floor and the free memory say whether a search would load it."""

    def setUp(self):
        self.h = TempHome()
        self.addCleanup(self.h.close)

    def test_8_16_32_64(self):
        got = []
        for gib in (8, 16, 32, 64):
            p = self.h.profile({"contract": "profile", "contract_version": 1})
            r = self.h.cli(p, "profile", "set-tier", "auto", "--json",
                           HAYFIND_FAKE_MEMSIZE_GB=gib, HAYFIND_FAKE_FREE_GB=gib * 0.6)
            self.assertEqual(r.returncode, 0, r.stderr)
            out = json.loads(r.stdout)
            written = json.loads(p.read_text(encoding="utf-8"))
            sel = self.h.child("import json, sys; sys.path.insert(0, sys.argv[1]); from hayfind import tiers; "
                               "s = tiers.current(); print(json.dumps([s['tier'], s['main'], s['reranker'], "
                               "s['reranker_min_free_gib'], tiers.free_gib()]))", p,
                               HAYFIND_FAKE_MEMSIZE_GB=gib, HAYFIND_FAKE_FREE_GB=gib * 0.6)
            got.append((out["tier"], written["tier"], written["models"]["embedder"], sel))
        self.assertEqual([g[0] for g in got], [1, 1, 2, 3])
        self.assertEqual([g[1] for g in got], ["small", "small", "medium", "large"])
        self.assertEqual([g[2] for g in got], [F2, VOYAGE, "f2llm-v2-4b", "nemotron3-8b"])
        self.assertEqual([g[3][:4] for g in got], [[1, F2, None, None], [1, VOYAGE, None, None],
                                                    [2, "f2llm-v2-4b", None, None], [3, "nemotron3-8b", RERANK, 24]])
        free64 = got[3][3][4]
        self.assertAlmostEqual(free64, 38.4, places=3)
        self.assertGreater(free64, 24, "64 GiB with 60 % free clears the reranker's floor")

# ====================================================================== select


class TestSelect(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-ts-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.vec = self.tmp / "vec"
        self.vec.mkdir()

    def sel(self, over=None, vec=True, **kw):
        """select() over the defaults with `over` merged in, as load() merges a profile file (a plain dict, so a
        key the schema doesn't list yet, such as models.dtype, is kept), on a 64 GiB Mac."""
        with mock.patch.dict(os.environ, {"HAYFIND_FAKE_MODELS": "1", "HAYFIND_FAKE_MEMSIZE_GB": "64"}):
            return tiers.select(config.merge(config.defaults(), over or {}), self.vec if vec else None, **kw)

    def test_a_loaded_profile_selects_the_same(self):
        for over in ({}, OWNER_SHAPED, {"tier": "exact"}, {"tier": "medium", "models": {"embedder": "f2llm-v2-4b"}}):
            self.assertEqual(tiers.select(config.loads(json.dumps(dict({"contract": "profile",
                                                                       "contract_version": 1}, **over))), self.vec),
                             self.sel(over), over)

    def record(self, key, dtype="bfloat16", folder=None, lock8="abcd1234"):
        folder = folder or "%s-%s" % (key, lock8)
        return tiers.write_record(self.vec, key, dtype, lock8, folder, "2026-11-18T05:00:00+00:00")

    def test_a_strangers_default(self):
        s = self.sel()
        self.assertEqual((s["tier"], s["tier_name"], s["exact_only"]), (1, "small", False))
        self.assertEqual((s["target"], s["main"], s["main_from"], s["next"]), ("f2llm-v2-0.6b",) * 2 + ("profile", None))
        self.assertEqual((s["challenger"], s["reranker"], s["reranker_min_free_gib"]), (None, None, None))
        self.assertEqual((s["dtype"], s["main_dtype"]), ("float16", "float16"))
        self.assertEqual((s["warnings"], s["problems"]), ([], []))

    def test_the_owners_shape(self):
        s = self.sel(OWNER_SHAPED)
        self.assertEqual((s["tier"], s["main"], s["challenger"], s["reranker"], s["dtype"], s["next"]),
                         (3, "nemotron3-8b", "f2llm-v2-4b", RERANK, "bfloat16", None))
        self.assertEqual(s["reranker_min_free_gib"], 24)
        self.assertEqual(s["warnings"], [])
        self.assertEqual(self.sel(dict(OWNER_SHAPED, memory={"reranker_min_free_gib": 30}))["reranker_min_free_gib"],
                         30)
        self.assertEqual(self.sel(dict(OWNER_SHAPED, memory={}))["reranker_min_free_gib"], 24,
                         "null: the tier's floor for its own reranker")
        med = self.sel({"tier": "medium", "models": {"embedder": "f2llm-v2-4b", "reranker": RERANK}})
        self.assertEqual(med["reranker_min_free_gib"], 24, "another tier: the reranker model's own floor")

    def test_a_null_floor_scales_with_the_memory_above_the_tiers(self):
        prof = config.merge(config.defaults(), dict(OWNER_SHAPED, memory={}))
        got = []
        for gib in (48, 64, 96, 128):
            with mock.patch.dict(os.environ, {"HAYFIND_FAKE_MODELS": "1", "HAYFIND_FAKE_MEMSIZE_GB": str(gib)}):
                s = tiers.select(prof, None)
            got.append((s["reranker_min_free_gib"], s["reranker_floor_from"]))
        self.assertEqual(got, [(24, "tier"), (24, "tier"), (36.0, "scaled"), (48.0, "scaled")])
        with mock.patch.dict(os.environ, {"HAYFIND_FAKE_MODELS": "1", "HAYFIND_FAKE_MEMSIZE_GB": "128"}):
            s = tiers.select(config.merge(config.defaults(), OWNER_SHAPED), None)
        self.assertEqual((s["reranker_min_free_gib"], s["reranker_floor_from"]), (24, "profile"), "set: as set")

    def test_the_exact_tier_runs_no_model(self):
        s = self.sel(dict(OWNER_SHAPED, tier="exact"))
        self.assertTrue(s["exact_only"])
        self.assertEqual([s[k] for k in ("target", "main", "main_from", "next", "challenger", "reranker", "dtype")],
                         [None] * 7)
        make_space(self.vec, "nemotron3-8b-abcd1234")
        self.record("nemotron3-8b")
        self.assertIsNone(self.sel({"tier": "exact"})["main"], "a record never brings a model back")

    def test_a_null_or_unknown_embedder_is_exact_only(self):
        s = self.sel({"models": {"embedder": None}})
        self.assertTrue(s["exact_only"])
        self.assertIn("models.embedder is null", s["warnings"][0])
        s = self.sel({"models": {"embedder": "nothing-like-it", "reranker": "nor-this"}})
        self.assertTrue(s["exact_only"])
        self.assertIsNone(s["main"])
        self.assertIn("nothing-like-it", s["problems"][0])

    def test_unknown_challenger_and_reranker_are_dropped(self):
        s = self.sel(dict(OWNER_SHAPED, models={"embedder": "nemotron3-8b", "challenger": "x1", "reranker": "x2"}))
        self.assertEqual((s["main"], s["challenger"], s["reranker"]), ("nemotron3-8b", None, None))
        self.assertEqual(len(s["warnings"]), 2)

    def test_a_tier_that_names_another_embedder_is_warned_about(self):
        s = self.sel({"tier": "large"})                     # the default embedder is tier small's
        self.assertEqual(s["main"], "f2llm-v2-0.6b")
        self.assertIn("hayfind profile set-tier sets both", s["warnings"][0])
        self.assertEqual(self.sel({"models": {"embedder": "voyage-4-nano"}})["warnings"], [], "a tier option")

    def test_a_profile_keeps_its_tier_one_embedder_whatever_the_memory(self):
        """The tier's default only decides what setup and set-tier write; a profile runs the embedder it names
        (or the profile default's, F2LLM-v2-0.6B, when it names none), on any memory, with no warning."""
        for gib in ("8", "11.99", "12", "16", "23.99", "64"):
            for over, want in (({}, F2), ({"tier": "small", "models": {"embedder": F2}}, F2),
                               ({"tier": "small", "models": {"embedder": VOYAGE}}, VOYAGE)):
                with mock.patch.dict(os.environ, {"HAYFIND_FAKE_MODELS": "1", "HAYFIND_FAKE_MEMSIZE_GB": gib}):
                    s = tiers.select(config.merge(config.defaults(), over), self.vec)
                self.assertEqual((s["tier"], s["target"], s["main"], s["next"], s["warnings"], s["problems"]),
                                 (1, want, want, None, [], []), (gib, over))

    def test_dtypes(self):
        self.assertEqual(self.sel(dict(OWNER_SHAPED, models=dict(OWNER_SHAPED["models"], dtype="float16")))["dtype"],
                         "float16")
        self.assertEqual(self.sel({"models": {"dtype": "bfloat16"}})["dtype"], "bfloat16")
        s = self.sel({"models": {"dtype": "fp8"}})
        self.assertEqual(s["dtype"], "float16")
        self.assertIn("fp8", s["warnings"][0])
        self.assertEqual(self.sel({"models": {"dtype": "auto"}})["warnings"], [])

    def test_a_challenger_equal_to_main_is_none(self):
        s = self.sel(dict(OWNER_SHAPED, models={"embedder": "f2llm-v2-4b", "challenger": "f2llm-v2-4b"}, tier="medium"))
        self.assertIsNone(s["challenger"])

    def test_the_recorded_space_is_kept_while_the_new_one_builds(self):
        make_space(self.vec, "nemotron3-8b-abcd1234")
        self.record("nemotron3-8b")
        medium = dict(OWNER_SHAPED, tier="medium", models={"embedder": "f2llm-v2-4b", "challenger": "f2llm-v2-4b"})
        s = self.sel(medium)
        self.assertEqual((s["main"], s["main_dtype"], s["main_from"], s["next"], s["target"]),
                         ("nemotron3-8b", "bfloat16", "record", "f2llm-v2-4b", "f2llm-v2-4b"))
        self.assertIsNone(s["challenger"], "the challenger is the space being built: not built twice")
        self.assertEqual(s["warnings"], [])
        self.assertEqual(self.sel(OWNER_SHAPED)["next"], None, "the same embedder: nothing to build")
        self.assertEqual(self.sel(medium, vec=False)["main"], "f2llm-v2-4b", "no state home: the profile's")

    def test_a_record_whose_space_is_gone_or_unreadable_is_ignored(self):
        self.record("nemotron3-8b")                                     # no folder
        s = self.sel({"tier": "medium", "models": {"embedder": "f2llm-v2-4b"}})
        self.assertEqual((s["main"], s["main_from"], s["next"]), ("f2llm-v2-4b", "profile", None))
        self.assertIn("is gone", s["warnings"][0])
        for text in ("not json", json.dumps({"key": "nemotron3-8b"}), json.dumps(["x"]),
                     json.dumps({"key": "nemotron3-8b", "dtype": "bfloat16", "lock8": "a", "folder": "../x"})):
            (self.vec / tiers.RECORD_NAME).write_text(text)
            s = self.sel({"tier": "medium", "models": {"embedder": "f2llm-v2-4b"}})
            self.assertEqual((s["main"], s["next"]), ("f2llm-v2-4b", None), text)
            self.assertEqual(len(s["warnings"]), 1, text)

    def test_a_record_of_an_unknown_model_or_dtype_is_ignored(self):
        for key, dtype in (("retired-model", "bfloat16"), ("nemotron3-8b", "int4")):
            make_space(self.vec, "%s-abcd1234" % key)
            self.record(key, dtype=dtype)
            s = self.sel(OWNER_SHAPED)
            self.assertEqual((s["main"], s["main_from"]), ("nemotron3-8b", "profile"))
            self.assertIn("no space this install can load", s["warnings"][0])

    def test_the_same_embedder_in_another_dtype_builds_beside(self):
        make_space(self.vec, "f2llm-v2-0.6b-abcd1234")
        self.record("f2llm-v2-0.6b", dtype="bfloat16")
        s = self.sel()                                                  # tier small: float16
        self.assertEqual((s["main"], s["main_dtype"], s["main_from"], s["dtype"], s["next"]),
                         ("f2llm-v2-0.6b", "bfloat16", "record", "float16", "f2llm-v2-0.6b"))
        self.assertEqual(s["warnings"], [])

    def test_a_record_named_for_another_folder_is_ignored(self):
        make_space(self.vec, "nemotron3-8b-abcd1234")
        self.record("nemotron3-8b", folder="nemotron3-8b-abcd1234", lock8="ffff0000")
        s = self.sel(OWNER_SHAPED)
        self.assertEqual(s["main_from"], "profile")
        self.assertIn("isn't named for its key and lock", s["warnings"][0])

    def test_a_stand_in_record(self):
        make_space(self.vec, "nemotron3-8b-abcd1234")
        medium = {"tier": "medium", "models": {"embedder": "f2llm-v2-4b"}}
        rec = {"key": "nemotron3-8b", "dtype": "bfloat16", "lock8": "abcd1234", "folder": "nemotron3-8b-abcd1234"}
        s = self.sel(medium, record=rec)
        self.assertEqual((s["main"], s["main_from"], s["next"]), ("nemotron3-8b", "record", "f2llm-v2-4b"))
        self.assertFalse((self.vec / tiers.RECORD_NAME).exists(), "a stand-in is never written")
        self.assertEqual(self.sel(medium, record=None)["main_from"], "profile", "None: as if nothing were recorded")

    def test_a_record_file_is_private(self):
        self.record("nemotron3-8b")
        self.assertEqual(os.stat(str(self.vec / tiers.RECORD_NAME)).st_mode & 0o777, 0o600)
        self.assertEqual(sorted(p.name for p in self.vec.iterdir()), [tiers.RECORD_NAME], "no temporary left")

# ====================================================================== select, with the rows' locks


def fake_lock_of(revs=None):
    """A lock_of like models.lock_for: a lock per key and dtype (revs: a key's revision, to change its row)."""
    revs = revs or {}

    def lock_of(key, dtype):
        if key not in EMBEDDERS:
            raise KeyError(key)
        return {"model": "m/" + key, "revision": revs.get(key, "r1"), "dim": 8, "q_prompt": "q", "d_prompt": "d",
                "encode_kw": {}, "dtype": dtype, "max_tokens": 1024, "pad_multiple": 64}
    return lock_of


class TestSelectWithLocks(unittest.TestCase):
    """Spaces are a key and a lock: a recorded space is checked against its folder's model.json, a change of
    dtype or of the row builds beside it, and with nothing recorded an existing space of the profile's embedder
    is kept over an empty one."""

    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-tl-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.vec = self.tmp / "vec"
        self.vec.mkdir()

    def sel(self, over, lock_of=None, **kw):
        with mock.patch.dict(os.environ, {"HAYFIND_FAKE_MODELS": "1", "HAYFIND_FAKE_MEMSIZE_GB": "64"}):
            return tiers.select(config.merge(config.defaults(), over), self.vec, lock_of=lock_of or fake_lock_of(),
                                **kw)

    def space(self, key, dtype="bfloat16", rev="r1", complete=True, covered=9):
        lock = fake_lock_of({key: rev})(key, dtype)
        l8 = tiers.lock8_of(lock)
        d = self.vec / ("%s-%s" % (key, l8))
        d.mkdir()
        (d / "vec.db").write_bytes(b"x")
        (d / "model.json").write_text(json.dumps(dict(lock, key=key, built="x")))
        (d / "coverage.json").write_text(json.dumps({"covered": covered, "missing": 0 if complete else 3}))
        return d.name, l8, lock

    def record(self, key, folder, l8, dtype="bfloat16"):
        tiers.write_record(self.vec, key, dtype, l8, folder, "x")

    def test_the_rows_lock_names_the_folder(self):
        s = self.sel(OWNER_SHAPED)
        want = tiers.lock8_of(fake_lock_of()("nemotron3-8b", "bfloat16"))
        self.assertEqual((s["main_from"], s["main_lock8"], s["main_folder"], s["target_lock8"], s["main_lock"]),
                         ("profile", want, "nemotron3-8b-" + want, want, None))

    def test_a_recorded_space_in_todays_lock_serves_with_nothing_beside(self):
        folder, l8, _ = self.space("nemotron3-8b")
        self.record("nemotron3-8b", folder, l8)
        s = self.sel(OWNER_SHAPED)
        self.assertEqual((s["main"], s["main_from"], s["main_folder"], s["next"], s["main_lock"]),
                         ("nemotron3-8b", "record", folder, None, None))

    def test_another_dtype_or_row_builds_beside_the_recorded_space(self):
        folder, l8, lock = self.space("nemotron3-8b")
        self.record("nemotron3-8b", folder, l8)
        fp16 = self.sel(dict(OWNER_SHAPED, models=dict(OWNER_SHAPED["models"], dtype="float16")))
        row = self.sel(OWNER_SHAPED, lock_of=fake_lock_of({"nemotron3-8b": "r2"}))
        for s in (fp16, row):
            self.assertEqual((s["main"], s["main_from"], s["main_folder"], s["main_lock"], s["next"]),
                             ("nemotron3-8b", "record", folder, lock, "nemotron3-8b"))
            self.assertNotEqual(s["next_folder"], folder)
            self.assertTrue(s["next_folder"].startswith("nemotron3-8b-"))
            self.assertEqual(s["warnings"], [])
        self.assertEqual((fp16["main_dtype"], fp16["dtype"]), ("bfloat16", "float16"))

    def test_a_recorded_folder_whose_model_json_doesnt_hash_to_its_lock_is_ignored(self):
        folder, l8, lock = self.space("nemotron3-8b")
        self.record("nemotron3-8b", folder, l8)
        for text in (json.dumps(dict(lock, revision="tampered")), "{}", None):
            if text is None:
                (self.vec / folder / "model.json").unlink()
            else:
                (self.vec / folder / "model.json").write_text(text)
            s = self.sel(OWNER_SHAPED)
            self.assertEqual((s["main_from"], s["next"]), ("profile", None), text)
            self.assertIn("the recorded main space %s has no model.json matching its lock" % folder,
                          s["warnings"][0], text)

    def test_with_nothing_recorded_an_existing_space_is_kept(self):
        folder, l8, lock = self.space("nemotron3-8b")                   # complete, bfloat16
        fp16 = dict(OWNER_SHAPED, models=dict(OWNER_SHAPED["models"], dtype="float16"))
        s = self.sel(fp16)
        self.assertEqual((s["main"], s["main_from"], s["main_folder"], s["main_dtype"], s["next"]),
                         ("nemotron3-8b", "existing", folder, "bfloat16", "nemotron3-8b"))
        s = self.sel(OWNER_SHAPED, lock_of=fake_lock_of({"nemotron3-8b": "r2"}))
        self.assertEqual((s["main_from"], s["main_folder"], s["next"]), ("existing", folder, "nemotron3-8b"))
        own, own8, _ = self.space("nemotron3-8b", dtype="float16", complete=False, covered=50)
        s = self.sel(fp16)
        self.assertEqual((s["main_from"], s["main_folder"]), ("existing", folder), "complete first")
        (self.vec / own / "coverage.json").write_text(json.dumps({"covered": 99, "missing": 0}))
        s = self.sel(fp16)
        self.assertEqual((s["main_from"], s["main_folder"], s["next"]), ("profile", own, None),
                         "the profile's own space, complete, is the one")
        s = self.sel({"tier": "medium", "models": {"embedder": "f2llm-v2-4b"}})
        self.assertEqual((s["main"], s["main_from"], s["next"]), ("f2llm-v2-4b", "profile", None),
                         "another embedder's space is never taken without a record")

    def test_an_existing_folder_that_isnt_a_space_is_passed_over(self):
        folder, l8, lock = self.space("nemotron3-8b")
        (self.vec / folder / "model.json").write_text(json.dumps({"model": "something/else"}))
        (self.vec / "nemotron3-8b-notalock").mkdir()
        fp16 = dict(OWNER_SHAPED, models=dict(OWNER_SHAPED["models"], dtype="float16"))
        self.assertEqual(self.sel(fp16)["main_from"], "profile")


# ====================================================================== spaces in models, real locks


SPACES = r"""
import json, os, sys
from datetime import datetime, timedelta
sys.path.insert(0, sys.argv[1])
case = sys.argv[2]
from hayfind import common as C, tiers as T, models as M, embed as E
M.fake_models = lambda: False                     # the real lock rows: nothing is loaded
vec = C.P.vec_dir
vec.mkdir(parents=True, exist_ok=True)

def space(key, complete=True):
    f = M.vec_folder(key)
    f.mkdir(exist_ok=True)
    (f / "vec.db").write_bytes(b"x")
    (f / "model.json").write_text(json.dumps(dict(M.lock_row(key), key=key, built="x")))
    (f / "coverage.json").write_text(json.dumps({"key": key, "lock8": M.lock8(key), "covered": 9,
                                                 "missing": 0 if complete else 3}))
    return f

M.refresh()
old = space("nemotron3-8b", complete=(case != "partial"))
out = {"would": M.would_keep_main(), "pinned": None}
if case != "norecord":
    out["pinned"] = M.keep_main()
out["record"] = T.read_record(vec)[0]
M.MODELS["nemotron3-8b"] = dict(M.MODELS["nemotron3-8b"], rev="0" * 40)     # a later core's row
M.refresh()
nxt = M.vec_folder(M.NEXT) if M.NEXT else None
out.update(main_type=type(M.MAIN).__name__, main_folder=M.vec_folder(M.MAIN).name, main_from=M.SELECTION["main_from"],
           main_tag=M.model_tag(M.MAIN), main_lock_rev=M.lock_row(M.MAIN)["revision"],
           next=M.NEXT, next_folder=nxt.name if nxt else None, next_lock_rev=M.lock_row(M.NEXT)["revision"],
           main_eq_next=(M.MAIN == M.NEXT), main_ne_next=(M.MAIN != M.NEXT),
           resolve=[M.vec_folder(M.resolve_key(n)).name for n in ("main", "next", "nemotron3-8b")],
           state=E.folder_state(M.MAIN)[1], dtypes=[M.dtype_for(M.MAIN), M.dtype_for(M.NEXT)],
           json_main=json.dumps(M.MAIN), snapshots=[M.snapshot_dir(M.MAIN).name, M.snapshot_dir(M.NEXT).name],
           settle_main=M.settle(M.MAIN), settle_next_early=M.settle(M.NEXT))
for d in (old,):
    for x in [d] + list(d.iterdir()):
        os.utime(str(x), (0, 0))
out["gc_deleted"] = E.gc_run(now=datetime.now(C.parse_ts("2000-01-01").tzinfo) + timedelta(days=8))["folders_deleted"]
out["old_kept"] = old.is_dir()
space(M.NEXT)                                     # the new space covers every chunk now
out["promote"] = M.settle("nemotron3-8b")         # a plain key: the role whose lock is today's row
out["after"] = [M.MAIN, type(M.MAIN).__name__, M.NEXT, M.vec_folder(M.MAIN).name, T.read_record(vec)[0]["folder"]]
print(json.dumps(out))
"""


class TestSpacesInModels(unittest.TestCase):
    """models with real locks: a recorded MAIN whose row changed since stays MAIN as a Space with its own lock,
    folder and tag; the row's new space is NEXT beside it (the same key told apart); gc keeps the recorded
    folder; settle promotes only at full coverage; keep_main records a space with vectors at any coverage."""

    def setUp(self):
        self.h = TempHome()
        self.addCleanup(self.h.close)

    def run_case(self, case):
        return self.h.child(SPACES, self.h.profile(OWNER_SHAPED), case)

    def test_a_row_change_builds_beside_the_recorded_space(self):
        out = self.run_case("complete")
        old = GOLDEN["nemotron3-8b"]["folder"]
        self.assertEqual(out["pinned"], "pinned")
        self.assertEqual(out["record"]["folder"], old)
        self.assertEqual((out["main_type"], out["main_folder"], out["main_from"], out["main_tag"]),
                         ("Space", old, "record", GOLDEN["nemotron3-8b"]["tag"]))
        self.assertEqual(out["main_lock_rev"], GOLDEN["nemotron3-8b"]["row"]["revision"], "its own, older row")
        self.assertEqual((out["next"], out["next_lock_rev"]), ("nemotron3-8b", "0" * 40))
        self.assertNotEqual(out["next_folder"], old)
        self.assertEqual((out["main_eq_next"], out["main_ne_next"]), (False, True))
        self.assertEqual(out["resolve"], [old, out["next_folder"], out["next_folder"]])
        self.assertEqual((out["state"], out["dtypes"], out["json_main"]), (None, ["bfloat16"] * 2, '"nemotron3-8b"'))
        self.assertEqual(out["snapshots"], [GOLDEN["nemotron3-8b"]["row"]["revision"], "0" * 40],
                         "each space's weights are its own revision's")
        self.assertEqual((out["settle_main"], out["settle_next_early"]), (None, None))
        self.assertEqual((out["gc_deleted"], out["old_kept"]), ([], True), "gc never deletes the recorded folder")
        self.assertEqual(out["promote"], "promoted")
        self.assertEqual(out["after"], ["nemotron3-8b", "str", None, out["next_folder"], out["next_folder"]])

    def test_a_partial_space_is_recorded_too(self):
        out = self.run_case("partial")
        self.assertEqual((out["pinned"], out["record"]["folder"]), ("pinned", GOLDEN["nemotron3-8b"]["folder"]))
        self.assertEqual(out["would"]["folder"], GOLDEN["nemotron3-8b"]["folder"])
        self.assertEqual((out["main_folder"], out["main_from"]), (GOLDEN["nemotron3-8b"]["folder"], "record"))

    def test_gc_keeps_a_recorded_folder_it_cant_use(self):
        code = r"""
import json, os, sys
from datetime import datetime, timedelta
sys.path.insert(0, sys.argv[1])
from hayfind import common as C, tiers as T, models as M, embed as E
vec = C.P.vec_dir
for name in ("retired-model-abcd1234", "stray-model-abcd1234"):
    d = vec / name
    d.mkdir(parents=True)
    (d / "vec.db").write_bytes(b"x")
    (d / "model.json").write_text(json.dumps({"model": "fake/somewhere"}))
    for x in (d, d / "vec.db", d / "model.json"):
        os.utime(str(x), (0, 0))
T.write_record(vec, "retired-model", "bfloat16", "abcd1234", "retired-model-abcd1234", "x")
M.refresh()
out = E.gc_run(now=datetime.now(C.parse_ts("2000-01-01").tzinfo) + timedelta(days=8))
print(json.dumps({"deleted": out["folders_deleted"], "main_from": M.SELECTION["main_from"],
                  "kept": sorted(p.name for p in vec.iterdir())}))
"""
        out = self.h.child(code, self.h.profile(OWNER_SHAPED))
        self.assertEqual(out["main_from"], "profile", "a retired model's record can't be used")
        self.assertEqual(out["deleted"], ["stray-model-abcd1234"])
        self.assertEqual(out["kept"], ["main.json", "retired-model-abcd1234"], "what the record names stays")

    def test_with_nothing_recorded_the_existing_space_is_kept(self):
        out = self.run_case("norecord")
        self.assertIsNone(out["record"])
        self.assertEqual((out["main_type"], out["main_folder"], out["main_from"]),
                         ("Space", GOLDEN["nemotron3-8b"]["folder"], "existing"))
        self.assertEqual(out["settle_main"], "pinned", "the first run of MAIN records it")
        self.assertEqual(out["gc_deleted"], [])


# ====================================================================== the owner's spaces, unchanged


class TestTheOwnersSpacesAreUnchanged(unittest.TestCase):
    def setUp(self):
        self.h = TempHome()
        self.addCleanup(self.h.close)

    def test_main_and_challenger_keep_their_lock8_and_tags(self):
        out = self.h.child(LOCKS, self.h.profile(OWNER_SHAPED))
        self.assertEqual(out["keys"], ["nemotron3-8b", "f2llm-v2-4b", RERANK, None])
        self.assertEqual(out["dtype"], "bfloat16")
        self.assertEqual(out["spaces"], GOLDEN)
        self.assertEqual(out["report"], ["nemotron3-8b", "f2llm-v2-4b", RERANK])
        self.assertEqual(out["warnings"], [])

    def test_a_recorded_main_keeps_them_too(self):
        vec = self.h.state / "vec"
        d = make_space(vec, GOLDEN["nemotron3-8b"]["folder"])
        (d / "model.json").write_text(json.dumps(dict(GOLDEN["nemotron3-8b"]["row"], key="nemotron3-8b", built="x")))
        tiers.write_record(vec, "nemotron3-8b", "bfloat16", "3fd71e2f", GOLDEN["nemotron3-8b"]["folder"], "x")
        out = self.h.child(LOCKS, self.h.profile(OWNER_SHAPED))
        self.assertEqual(out["spaces"], GOLDEN)
        self.assertEqual(out["warnings"], [])

    def test_the_dtype_is_in_the_lock(self):
        out = self.h.child(LOCKS, self.h.profile({"contract": "profile", "contract_version": 1}))
        sp = out["spaces"]["f2llm-v2-0.6b"]
        self.assertEqual(out["keys"], ["f2llm-v2-0.6b", None, None, None])
        self.assertEqual(out["report"], ["f2llm-v2-0.6b", None, None])
        self.assertEqual(sp["row"]["dtype"], "float16")
        bf = self.h.child(LOCKS.replace("M.fake_models = lambda: False",
                                        "M.fake_models = lambda: False\nM.DTYPE = M.SELECTION['main_dtype'] = 'bfloat16'")
                          .replace("M.refresh()", "pass"),
                          self.h.profile({"contract": "profile", "contract_version": 1}))
        self.assertEqual(bf["spaces"]["f2llm-v2-0.6b"]["row"]["dtype"], "bfloat16")
        self.assertNotEqual(bf["spaces"]["f2llm-v2-0.6b"]["lock8"], sp["lock8"], "another dtype, another space")
        self.assertEqual(dict(bf["spaces"]["f2llm-v2-0.6b"]["row"], dtype="float16"), sp["row"])


if __name__ == "__main__":
    unittest.main()
