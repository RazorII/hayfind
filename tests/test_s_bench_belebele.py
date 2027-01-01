"""test_s_bench_belebele.py - scripts/bench_belebele.py, the Belebele benchmark: its measures, drops and sign test on
hand-computed ranks, the pairs it takes, the fetch on canned answers (no network; sizes and hashes checked, nothing
kept that differs, nothing asked twice), the data's reading on a tiny invented dataset in two languages, the tier's
models as the package's tiers.json gives them, the profile it writes (read back by hayfind's own config and tier
selection), every refusal of a test home and a lock folder, the result the run fills from the model process's ranks,
a run whose model process fails, the set file combine publishes (its refusals, the names it refuses, one Mac, the
table it gives), the script's own SHA-256 in every result, and the options, which keep their names and defaults.

    scripts/run-tests.sh test_s_bench_belebele

Standard library only. Nothing reaches the network; every folder it writes is a temp folder.
"""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import errno
import itertools
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from _harness import PKG             # noqa: E402  (puts the package on sys.path; work tree or deploy)
from hayfind import config           # noqa: E402
from hayfind import tiers            # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "bench_belebele.py"


def load_script():
    spec = importlib.util.spec_from_file_location("bench_belebele", str(SCRIPT))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


B = load_script() if SCRIPT.is_file() else None
needs_script = unittest.skipUnless(B is not None, "scripts/ is only in a work tree")

# An invented dataset in Belebele's row shape: three passages, two questions each, in English and a made-up second
# language written with other words.
PASSAGES = {"en": ["The heron folded its wings beside the quiet lake at dawn.",
                   "Copper kettles shine again after lemon juice and coarse salt.",
                   "The night tram to the observatory leaves every twelve minutes."],
            "es": ["La garza plego sus alas junto al lago tranquilo al alba.",
                   "Las teteras de cobre brillan con jugo de limon y sal gruesa.",
                   "El tranvia nocturno al observatorio sale cada doce minutos."]}
QUESTIONS = {"en": [["Where did the heron fold its wings?", "When was the heron at the lake?"],
                    ["What makes copper kettles shine?", "Which salt cleans the kettles?"],
                    ["How often does the night tram leave?", "Where does the tram go?"]],
             "es": [["Donde plego la garza sus alas?", "Cuando estaba la garza en el lago?"],
                    ["Que hace brillar las teteras de cobre?", "Que sal limpia las teteras?"],
                    ["Cada cuanto sale el tranvia nocturno?", "Adonde va el tranvia?"]]}


def rows_of(lang, passages=PASSAGES, questions=QUESTIONS):
    out = []
    for i, text in enumerate(passages[lang]):
        for n, q in enumerate(questions[lang][i], 1):
            out.append({"link": "passage-%d" % i, "question_number": n, "question": q,
                        "flores_passage": text, "mc_answer1": "a", "mc_answer2": "b", "mc_answer3": "c",
                        "mc_answer4": "d", "correct_answer_num": "1", "dialect": lang, "ds": "2023-01-01"})
    return out


def write_data(d, langs=("en", "es"), rows=None):
    """A data folder holding each language's file under Belebele's own file name."""
    d = Path(d)
    d.mkdir(parents=True, exist_ok=True)
    for lang in langs:
        rs = rows_of(lang) if rows is None else rows[lang]
        (d / ("%s.jsonl" % B.FILES[lang][0])).write_text("".join(json.dumps(r) + "\n" for r in rs), encoding="utf-8")
    return d


def run_result(label, chip="Apple M4", mrr=0.9, fake=False, hashes="match", model="Mac16,1"):
    """A finished run's result as run writes one, with invented values."""
    ranks = [1, 2, 1, 1, 3, 1]
    exact, fused = [1, None, 2, None, 1, 4], [1, 1, 1, 2, 2, 1]
    return {"contract": B.CONTRACT, "version": B.SCRIPT_VERSION, "run": label, "fake_models": fake,
            "date": "2026-12-04", "wall_s": 12.5, "script_sha256": "e" * 64,
            "machine": {"model": model, "chip": chip, "memory_gb": 16, "macos": "26.6", "macos_build": "25G1",
                        "arch": "arm64"},
            "hayfind": {"wheel_sha256": None, "version": "0.1.4"},
            "dataset": {"repo": B.REPO, "revision": B.COMMIT, "licence": B.LICENCE, "files": {"en": "a" * 64},
                        "hashes_match": hashes, "questions": 6, "passages": 3, "questions_sha256": "b" * 64},
            "models": {"tier": "small", "embedder": "f2llm-v2-0.6b", "embedder_tag": "f2llm-v2-0.6b@12345678",
                       "embedder_class": "transformers.models.qwen3.modeling_qwen3.Qwen3Model",
                       "dtype": "float16", "dim": 1024, "reranker": None, "reranker_tag": None, "depth": 20},
            "gpu_lock": "the test home's own",
            "vectors_sha256": {"en": {"passages": "c" * 64, "questions": "d" * 64}},
            "pairs": [{"pair": "en>en", "q_lang": "en", "p_lang": "en", "n": 6,
                       "vectors": {"mrr": mrr, "recall@1": 0.6667, "recall@5": 1.0}, "reranked": None,
                       "exact": B.measures(exact), "fused": B.measures(fused), "drop": None,
                       "ranks": {"vectors": ranks, "reranked": None, "exact": exact, "fused": fused}}],
            "timings": {"gpu_wait_s": 0.0, "load_s": 2.0, "embed_s": 3.0, "rerank_load_s": None, "rerank_s": None,
                        "model_process_s": 6.0, "peak_footprint_mb": 900.0},
            "notes": []}


class Temp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="bb-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)


@needs_script
class TestMeasures(unittest.TestCase):
    def test_measures_by_hand(self):
        m = B.measures([1, 2, 5, 10])
        self.assertEqual(m["mrr"], round((1 + 0.5 + 0.2 + 0.1) / 4, 4))
        self.assertEqual(m["recall@1"], 0.25)
        self.assertEqual(m["recall@5"], 0.75)
        self.assertEqual(B.measures([]), {"mrr": None, "recall@1": None, "recall@5": None})

    def test_a_rank_outside_the_list_counts_0(self):
        m = B.measures([1, None, 4, None, 6])
        self.assertEqual(m["mrr"], round((1 + 0.25 + 1 / 6.0) / 5, 4))
        self.assertEqual((m["recall@1"], m["recall@5"]), (0.2, 0.4))
        self.assertEqual(B.measures([None, None]), {"mrr": 0.0, "recall@1": 0.0, "recall@5": 0.0})
        self.assertEqual(B.measures([1, None, 2, None, 1, 4]), {"mrr": 0.4583, "recall@1": 0.3333, "recall@5": 0.6667})

    def test_rank_in(self):
        self.assertEqual([B.rank_in([4, 2, 9], x) for x in (4, 2, 9, 7)], [1, 2, 3, None])
        self.assertIsNone(B.rank_in([], 0))

    def test_sign_test_by_hand(self):
        self.assertEqual(B.sign_p(0, 5), 2.0 / 32)
        self.assertEqual(B.sign_p(5, 0), 2.0 / 32)
        self.assertEqual(B.sign_p(3, 3), 1.0)
        self.assertEqual(B.sign_p(0, 0), 1.0)
        self.assertAlmostEqual(B.sign_p(1, 9), 2.0 * (1 + 10) / 1024)

    def test_sign_test_past_what_a_float_holds(self):
        # 2 ** n is past a float from n = 1024 on; the p is still found, exact where it can be done by hand
        self.assertEqual(B.sign_p(0, 1024), math.ldexp(1.0, -1023))       # 2 / 2 ** 1024
        self.assertEqual(B.sign_p(1000, 1000), 1.0)
        self.assertEqual(B.sign_p(0, 1100), 0.0)                           # 2 / 2 ** 1100: below any float
        a, b = 900, 1100
        near = math.erfc((b - a - 1) / math.sqrt(a + b) / math.sqrt(2))   # the normal approximation
        self.assertAlmostEqual(B.sign_p(a, b) / near, 1.0, delta=0.05)
        self.assertEqual(B.drop([1] * 1100, [2] * 1100)["sign_p"], 0.0)

    def test_drop_on_the_same_questions(self):
        d = B.drop([1, 1, 2, 1], [2, 1, 1, 4])
        self.assertEqual(d["english_better"], 2)
        self.assertEqual(d["other_better"], 1)
        self.assertEqual(d["mrr"], round(((1 + 1 + 0.5 + 1) - (0.5 + 1 + 1 + 0.25)) / 4, 4))
        self.assertEqual(d["sign_p"], 1.0)
        with self.assertRaises(B.CheckFailed):
            B.drop([1, 2], [1])


@needs_script
class TestPairs(unittest.TestCase):
    def test_english_over_english_comes_first(self):
        self.assertEqual(B.parse_pairs("es>es,en>es"), [("en", "en"), ("es", "es"), ("en", "es")])
        self.assertEqual(B.parse_pairs("es>en, en>en ,es>en"), [("en", "en"), ("es", "en")])

    def test_refuses_what_isnt_a_pair(self):
        for bad in ("", ",", "en-es", "en>xx", "EN>ES", "en>es>de", "fr>en"):
            with self.assertRaises(ValueError):
                B.parse_pairs(bad)

    def test_a_pair_a_shell_cut_short_says_to_quote_the_pairs(self):
        # unquoted, `--pairs es>es,en>es` reaches the script as `--pairs es`: the shell took the rest as a redirect
        with self.assertRaises(ValueError) as cm:
            B.parse_pairs("es")
        self.assertIn("in quotes", str(cm.exception))
        with self.assertRaises(ValueError) as cm:
            B.parse_pairs("en>fr")
        self.assertNotIn("in quotes", str(cm.exception))

    def test_every_example_quotes_its_pairs(self):
        run = B.build_parser()._subparsers._group_actions[0].choices["run"]
        (pairs_help,) = [x.help for x in run._actions if x.dest == "pairs"]
        self.assertTrue(re.search(r"--pairs '[a-z]{2}>", B.__doc__))
        for text in (B.__doc__, pairs_help):
            self.assertEqual(re.findall(r"--pairs [a-z]{2}>", text), [])
        self.assertIn("in quotes in a shell", pairs_help)
        self.assertIn("'%s'" % B.DEFAULT_PAIRS, pairs_help)

    def test_the_default_pairs(self):
        pairs = B.parse_pairs(B.DEFAULT_PAIRS)
        self.assertEqual(len(pairs), 16)
        for x in B.LANGS:
            self.assertIn((x, x), pairs)
            if x != "en":
                self.assertIn(("en", x), pairs)
                self.assertIn((x, "en"), pairs)
        self.assertEqual(B.LANGS, ("en", "es", "th", "hu", "de", "nb"))


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class FakeHub(object):
    """Canned bodies for the resolve URLs; it records every URL asked and the User-Agent."""

    def __init__(self, bodies, fail=None):
        self.bodies, self.fail = bodies, dict(fail or {})
        self.urls, self.agents = [], set()

    def open(self, req, timeout=None):
        url = req.full_url
        self.urls.append(url)
        self.agents.add(req.headers.get("User-agent"))
        for part, codes in list(self.fail.items()):
            if part in url and codes:
                raise urllib.error.HTTPError(url, codes.pop(0), "canned", {}, None)
        for name, body in self.bodies.items():
            if url.endswith("/data/%s.jsonl" % name):
                return FakeResponse(body)
        raise AssertionError("unexpected URL %s" % url)


@needs_script
class TestFetch(Temp):
    def files(self, bodies):
        """FILES as the canned bodies would publish them."""
        return {lang: (name, len(body), hashlib.sha256(body).hexdigest())
                for lang, (name, body) in bodies.items()}

    def bodies(self):
        return {lang: (B.FILES[lang][0], "".join(json.dumps(r) + "\n" for r in rows_of(lang)).encode("utf-8"))
                for lang in ("en", "es")}

    def test_downloads_checks_and_asks_once(self):
        bodies = self.bodies()
        hub = FakeHub({name: body for name, body in bodies.values()})
        with mock.patch.dict(B.FILES, self.files(bodies)):
            man = B.fetch(self.tmp / "data", ("en", "es"), opener=hub, sleep=lambda s: None)
            self.assertEqual(len(hub.urls), 2)
            for url in hub.urls:
                self.assertIn("/datasets/facebook/belebele/resolve/%s/data/" % B.COMMIT, url)
            self.assertEqual(hub.agents, {B.USER_AGENT})
            self.assertEqual(man["revision"], B.COMMIT)
            self.assertEqual(man["licence"], "CC BY-SA 4.0")
            self.assertEqual(json.loads((self.tmp / "data" / "MANIFEST.json").read_text()), man)
            for lang, (name, body) in bodies.items():
                self.assertEqual((self.tmp / "data" / ("%s.jsonl" % name)).read_bytes(), body)
            B.fetch(self.tmp / "data", ("en", "es"), opener=hub, sleep=lambda s: None)
            self.assertEqual(len(hub.urls), 2)                    # both files there: nothing asked again

    def test_a_file_that_differs_is_never_kept(self):
        bodies = self.bodies()
        files = self.files(bodies)
        files["es"] = (files["es"][0], files["es"][1], "0" * 64)          # the published hash isn't this body's
        hub = FakeHub({name: body for name, body in bodies.values()})
        with mock.patch.dict(B.FILES, files):
            with self.assertRaises(B.CheckFailed):
                B.fetch(self.tmp / "data", ("en", "es"), opener=hub, sleep=lambda s: None)
        names = sorted(os.listdir(str(self.tmp / "data")))
        self.assertEqual(names, ["%s.jsonl" % B.FILES["en"][0]])        # no es file, no .part, no manifest

    def test_retries_429_and_5xx_and_stops_on_404(self):
        bodies = self.bodies()
        waits = []
        hub = FakeHub({name: body for name, body in bodies.values()}, fail={"eng_Latn": [429, 503]})
        with mock.patch.dict(B.FILES, self.files(bodies)):
            B.fetch(self.tmp / "a", ("en",), opener=hub, sleep=waits.append)
            self.assertEqual(len(hub.urls), 3)
            self.assertEqual(waits, [2.0, 4.0])
            hub = FakeHub({}, fail={"eng_Latn": [404]})
            with self.assertRaises(B.FetchError):
                B.fetch(self.tmp / "b", ("en",), opener=hub, sleep=lambda s: None)
            self.assertEqual(len(hub.urls), 1)

    def test_the_pinned_data(self):
        self.assertEqual(B.REPO, "facebook/belebele")
        self.assertEqual(B.COMMIT, "7899cdfa4e1e0d733fd77c848e2c273cb1d32be2")
        self.assertEqual({k: v[:2] for k, v in B.FILES.items()},
                         {"en": ("eng_Latn", 836071), "es": ("spa_Latn", 1000865), "th": ("tha_Thai", 3370632),
                          "hu": ("hun_Latn", 1165232), "de": ("deu_Latn", 965468), "nb": ("nob_Latn", 892129)})
        for _name, _size, sha in B.FILES.values():
            self.assertRegex(sha, r"^[0-9a-f]{64}$")
        self.assertEqual(B.EXPECT, {"questions": 900, "passages": 488})


@needs_script
class TestWhatFetchPrintsOfAHash(Temp):
    """A file's SHA-256, as fetch prints it for a file it keeps and refuses one that differs: its first 12
    characters, in the same words."""

    def test_twelve_characters_of_the_kept_file_and_of_both_sides_of_a_refused_one(self):
        name = B.FILES["nb"][0]
        body = "".join(json.dumps(r) + "\n" for r in rows_of("en")).encode("utf-8")
        sha = hashlib.sha256(body).hexdigest()
        hub = FakeHub({name: body})
        err = io.StringIO()
        with mock.patch.dict(B.FILES, {"nb": (name, len(body), sha)}), contextlib.redirect_stderr(err):
            B.fetch(self.tmp / "data", ("nb",), opener=hub, sleep=lambda s: None)
        self.assertEqual(err.getvalue(), "bench: %s.jsonl: %d bytes, SHA-256 %s\n" % (name, len(body), sha[:12]))
        self.assertRegex(err.getvalue(), r"^bench: nob_Latn\.jsonl: \d+ bytes, SHA-256 [0-9a-f]{12}\n$")
        published = "0123456789ab" + "c" * 52
        with mock.patch.dict(B.FILES, {"nb": (name, len(body) + 1, published)}):
            with self.assertRaises(B.CheckFailed) as cm:
                B.fetch(self.tmp / "data2", ("nb",), opener=hub, sleep=lambda s: None)
        self.assertEqual(str(cm.exception), "%s.jsonl: %d bytes, SHA-256 %s; the published file is %d bytes, "
                                            "0123456789ab; not kept" % (name, len(body), sha[:12], len(body) + 1))


@needs_script
class TestData(Temp):
    def test_items_line_up_across_languages(self):
        d = write_data(self.tmp / "data")
        items = B.load_items(d, ["es"], expect=False)
        self.assertEqual(len(items["qids"]), 6)
        self.assertEqual(len(items["pids"]), 3)
        self.assertEqual(sorted(items["q"]), ["en", "es"])               # English is always read
        for lang in ("en", "es"):
            for i, q in enumerate(items["qids"]):
                passage = items["p"][lang][items["answers"][i]]
                n = int(q.split("#")[1]) - 1
                k = PASSAGES[lang].index(passage)
                self.assertEqual(items["q"][lang][i], QUESTIONS[lang][k][n])
        self.assertEqual(items["pids"], sorted(B.pid_of(t) for t in PASSAGES["en"]))
        self.assertEqual(B.questions_sha256(items["qids"]),
                         hashlib.sha256("\n".join(items["qids"]).encode("utf-8")).hexdigest())

    def test_belebeles_own_counts_unless_told_otherwise(self):
        d = write_data(self.tmp / "data")
        with self.assertRaises(B.CheckFailed) as cm:
            B.load_items(d, ["es"])
        self.assertIn("expected 900 questions over 488 passages", str(cm.exception))

    def test_refuses_data_that_doesnt_line_up(self):
        es = rows_of("es")[:-1]                                          # one question missing
        d = write_data(self.tmp / "a", rows={"en": rows_of("en"), "es": es})
        with self.assertRaises(B.CheckFailed):
            B.load_items(d, ["es"], expect=False)
        es = rows_of("es")
        es[1] = dict(es[1], flores_passage="Another text for the same passage.")
        d = write_data(self.tmp / "b", rows={"en": rows_of("en"), "es": es})
        with self.assertRaises(B.CheckFailed):
            B.load_items(d, ["es"], expect=False)
        d = self.tmp / "c"
        d.mkdir()
        (d / "eng_Latn.jsonl").write_text('{"link": 1}\n', encoding="utf-8")
        with self.assertRaises(B.CheckFailed):
            B.load_items(d, [], expect=False)

    def test_refuses_a_question_held_twice(self):
        for lang in ("en", "es"):
            rows = {"en": rows_of("en"), "es": rows_of("es")}
            rows[lang].append(dict(rows[lang][2], question="The same link and number again?"))
            d = write_data(self.tmp / lang, rows=rows)
            with self.assertRaises(B.CheckFailed) as cm:
                B.load_items(d, ["es"], expect=False)
            self.assertEqual(str(cm.exception), "%s.jsonl holds the question passage-1#1 more than once"
                             % B.FILES[lang][0])

    def test_hashes_against_the_published_ones(self):
        d = write_data(self.tmp / "data")
        got, verdict = B.data_hashes(d, ["en", "es"])
        self.assertEqual(verdict, "differ: en,es")
        self.assertEqual(got["en"], hashlib.sha256((d / "eng_Latn.jsonl").read_bytes()).hexdigest())
        with mock.patch.dict(B.FILES, {"en": (B.FILES["en"][0], 0, got["en"])}):
            self.assertEqual(B.data_hashes(d, ["en"])[1], "match")
        with self.assertRaises(B.CheckFailed):
            B.data_hashes(d, ["th"])


@needs_script
class TestTiers(unittest.TestCase):
    def test_the_tiers_models_from_the_package(self):
        src = str(PKG.parent)
        self.assertEqual(B.tier_models(src, "small")[:2], ("f2llm-v2-0.6b", None))
        self.assertEqual(B.tier_models(src, "small", "voyage-4-nano")[:2], ("voyage-4-nano", None))
        self.assertEqual(B.tier_models(src, "medium")[:2], ("f2llm-v2-4b", None))
        emb, rr, repos = B.tier_models(src, "large")
        self.assertEqual((emb, rr), ("nemotron3-8b", "nemotron35-rerank-8b"))
        self.assertEqual(sorted(repos), ["nemotron3-8b", "nemotron35-rerank-8b"])
        for r in repos.values():
            self.assertRegex(r["revision"], r"^[0-9a-f]{40}$")
            self.assertIn("/", r["repo"])

    def test_refuses_another_tiers_model(self):
        src = str(PKG.parent)
        for tier, emb in (("small", "f2llm-v2-4b"), ("large", "voyage-4-nano"), ("exact", None), ("huge", None)):
            with self.assertRaises(ValueError):
                B.tier_models(src, tier, emb)
        with self.assertRaises(ValueError):
            B.tier_models("/nonexistent/src", "small")

    def test_the_version_the_package_says(self):
        self.assertRegex(B.hayfind_version(str(PKG.parent)) or "", r"^\d+\.\d+\.\d+")
        self.assertIsNone(B.hayfind_version("/nonexistent/src"))


@needs_script
class TestProfile(unittest.TestCase):
    def test_the_profile_hayfind_reads_and_the_models_it_selects(self):
        for tier, emb, rr in (("small", "voyage-4-nano", None), ("medium", "f2llm-v2-4b", None),
                              ("large", "nemotron3-8b", "nemotron35-rerank-8b")):
            p = B.make_profile(tier, emb, rr, "/somewhere/run" if rr else None)
            self.assertEqual(p["roots"], [])
            self.assertEqual(p["sources"], {"claude_transcripts": False, "apple_notes": False,
                                            "apple_reminders": False})
            self.assertEqual(p["schedule"], {"policy": "off"})
            self.assertNotEqual(p["launchd"]["label_prefix"], "io.github.razorii.hayfind")
            self.assertEqual("gpu" in p, bool(rr))
            prof = config.loads(json.dumps(p), source="bench")
            got = config.effective(prof)                                          # hayfind's own reading
            self.assertEqual((got["tier"], got["timezone"], got["schedule.policy"]), (tier, "UTC", "off"))
            sel = tiers.select(prof, record=None)
            self.assertEqual((sel["main"], sel["reranker"], sel["exact_only"]), (emb, rr, False))


@needs_script
class TestRefusals(Temp):
    def setUp(self):
        super().setUp()
        self.home = str(self.tmp / "acct")            # a stand-in account home
        os.makedirs(self.home)

    def refused(self, th):
        with self.assertRaises(B.Refused):
            B.check_test_home(th, self.home)

    def test_the_home_and_what_holds_it(self):
        self.refused(self.home)
        self.refused(str(self.tmp))
        self.refused("/")
        self.refused("relative/th")

    def test_hayfinds_own_folders_and_the_protected_ones(self):
        for sub in (".hayfind/x", ".hayfind", ".config/hayfind/x", ".cache/huggingface/x", ".local/share/x",
                    "Library/x", "Documents/x", "Desktop/x", "Downloads/x", "iCloud Drive/x"):
            self.refused(os.path.join(self.home, sub))

    def test_through_a_link(self):
        os.makedirs(os.path.join(self.home, "Documents"))
        os.symlink(os.path.join(self.home, "Documents"), str(self.tmp / "link"))
        self.refused(str(self.tmp / "link" / "th"))

    def test_a_folder_in_use_even_one_this_script_made(self):
        th = self.tmp / "th"
        th.mkdir()
        self.assertEqual(B.check_test_home(str(th), self.home), os.path.realpath(str(th)))     # empty
        (th / "something").write_text("x")
        self.refused(str(th))
        (th / "something").unlink()
        (th / B.MARKER).write_text("{}")                                 # an earlier run's, even one that stopped
        self.refused(str(th))
        f = self.tmp / "file"
        f.write_text("x")
        self.refused(str(f))
        self.assertEqual(B.check_test_home(str(self.tmp / "new"), self.home), os.path.realpath(str(self.tmp / "new")))

    def test_inside_a_folder_holding_an_index(self):
        os.makedirs(os.path.join(self.home, "state"))
        Path(self.home, "state", "index.db").write_text("")
        self.refused(os.path.join(self.home, "state", "th"))

    def test_the_venv_python_is_an_absolute_path(self):
        with self.assertRaises(B.Refused):
            B.Run(run_args(self.tmp, venv_python="venv/bin/python"))

    def test_the_lock_folder(self):
        th = str(self.tmp / "th")
        self.assertIsNone(B.check_lock_dir(None, th, False))
        self.assertEqual(B.check_lock_dir(th + "/run", th, False), th + "/run")
        self.assertEqual(B.check_lock_dir("/elsewhere/run", th, True), "/elsewhere/run")
        for lock, share in (("/elsewhere/run", False), ("relative/run", True), (None, True)):
            with self.assertRaises(B.Refused):
                B.check_lock_dir(lock, th, share)


def run_args(tmp, **kw):
    a = dict(data=str(tmp / "data"), test_home=str(tmp / "th"), tier="large", embedder=None, pairs="en>en,en>es,es>es",
             label="fake-large", out=str(tmp / "out"), hayfind_src=str(PKG.parent), venv_python="/usr/bin/false",
             hub=None, fake_models=True, gpu_lock_dir=None, share_gpu_lock=False, sandbox=False,
             accept_other_data=True)
    a.update(kw)
    return SimpleNamespace(**a)


@needs_script
class TestFill(Temp):
    def test_the_measures_and_drops_from_the_model_process(self):
        r = B.Run(run_args(self.tmp))
        got = {"embedder_tag": "nemotron3-8b@0000abcd", "reranker_tag": "nemotron35-rerank-8b@f88f8d91",
               "dtype": "bfloat16", "dim": 4096, "depth": 20, "gpu_wait_s": 0.0, "load_s": 1.0, "embed_s": 2.0,
               "rerank_load_s": 1.0, "rerank_s": 3.0, "model_process_s": 7.0, "peak_footprint_mb": 10.0,
               "ranks": {"en>en": {"vectors": [1, 1, 2, 1], "reranked": [1, 1, 1, 1], "exact": [1, 1, 1, 2],
                                   "fused": [1, 1, 1, 1]},
                         "en>es": {"vectors": [2, 1, 3, 1], "reranked": [1, 1, 2, 1], "exact": [None, 2, None, 1],
                                   "fused": [3, 1, 3, 1]},
                         "es>es": {"vectors": [1, 3, 1, 1], "reranked": [1, 2, 1, 1], "exact": [1, 3, 1, 1],
                                   "fused": [1, 3, 1, 1]}}}
        result = {"models": {}}
        r.fill(result, got, 4, 3)
        self.assertEqual([e["pair"] for e in result["pairs"]], ["en>en", "en>es", "es>es"])
        en, xes, es = result["pairs"]
        self.assertIsNone(en["drop"])
        self.assertEqual(en["vectors"], B.measures([1, 1, 2, 1]))
        self.assertEqual(en["reranked"], B.measures([1, 1, 1, 1]))
        self.assertEqual(xes["drop"]["vectors"], B.drop([1, 1, 2, 1], [2, 1, 3, 1]))
        self.assertEqual(es["drop"]["reranked"], B.drop([1, 1, 1, 1], [1, 2, 1, 1]))
        self.assertEqual((xes["q_lang"], xes["p_lang"], xes["n"]), ("en", "es", 4))
        self.assertEqual(result["models"]["depth"], 20)
        self.assertEqual(result["timings"]["rerank_s"], 3.0)

    def test_refuses_ranks_that_dont_fit(self):
        r = B.Run(run_args(self.tmp))
        lists = {"exact": [1, None, 1], "fused": [1, 1, 1]}
        good = dict(lists, vectors=[1, 1, 1], reranked=[1, 1, 1])
        for bad in ({"vectors": [1, 1], "reranked": [1, 1, 1]}, {"vectors": [1, 1, 4], "reranked": [1, 1, 1]},
                    {"vectors": [1, 1, 1], "reranked": None}, {"vectors": [1, True, 1], "reranked": [1, 1, 1]}):
            with self.assertRaises(B.CheckFailed):
                r.fill({"models": {}}, {"ranks": {"en>en": good, "en>es": dict(lists, **bad), "es>es": good}}, 3, 3)
        small = B.Run(run_args(self.tmp, tier="small"))
        result = {"models": {}}
        small.fill(result, {"ranks": {p: dict(lists, vectors=[1, 2, 1], reranked=None)
                                      for p in ("en>en", "en>es", "es>es")}}, 3, 3)
        self.assertTrue(all(e["reranked"] is None and e["ranks"]["reranked"] is None for e in result["pairs"]))
        self.assertIsNone(result["pairs"][1]["drop"]["reranked"])

    def test_the_exact_and_fused_blocks_the_fingerprints_and_the_loaded_class(self):
        r = B.Run(run_args(self.tmp, tier="small", pairs="en>en,es>en"))
        prints = {"en": {"passages": "1" * 64, "questions": "2" * 64}, "es": {"passages": None, "questions": "3" * 64}}
        got = {"embedder_class": "hayfind.models.FakeEmbedder", "vectors_sha256": prints,
               "ranks": {"en>en": {"vectors": [1, 2, 60, 1], "reranked": None, "exact": [1, None, 50, 2],
                                   "fused": [1, 2, 100, None]},
                         "es>en": {"vectors": [3, 1, 1, 1], "reranked": None, "exact": [None, None, None, None],
                                   "fused": [3, 1, 1, 1]}}}
        result = {"models": {"tier": "small"}}
        r.fill(result, got, 4, 120)
        self.assertEqual(result["models"]["embedder_class"], "hayfind.models.FakeEmbedder")
        self.assertEqual(result["vectors_sha256"], prints)
        en, es = result["pairs"]
        self.assertEqual(en["ranks"], dict(got["ranks"]["en>en"]))
        self.assertEqual(en["exact"], B.measures([1, None, 50, 2]))
        self.assertEqual(en["exact"], {"mrr": round((1 + 0.02 + 0.5) / 4, 4), "recall@1": 0.25, "recall@5": 0.5})
        self.assertEqual(en["fused"], {"mrr": round((1 + 0.5 + 0.01) / 4, 4), "recall@1": 0.25, "recall@5": 0.5})
        self.assertEqual(es["exact"], {"mrr": 0.0, "recall@1": 0.0, "recall@5": 0.0})
        self.assertEqual(es["fused"], B.measures([3, 1, 1, 1]))
        self.assertEqual(set(es["drop"]), {"vectors", "reranked"})              # no drop for exact or fused

    def test_refuses_exact_and_fused_ranks_that_dont_fit(self):
        r = B.Run(run_args(self.tmp, tier="small", pairs="en>en"))
        ok = {"vectors": [1, 2, 3], "reranked": None, "exact": [None, 50, 1], "fused": [100, None, 1]}
        r.fill({"models": {}}, {"ranks": {"en>en": ok}}, 3, 120)
        for bad in ({"exact": [None, 51, 1]}, {"fused": [101, None, 1]}, {"exact": [1, 2]}, {"exact": None},
                    {"fused": [1, False, 1]}, {"exact": [0, 1, 1]}, {"fused": [1, 1.0, 1]}, {"vectors": [1, None, 3]},
                    {"fused": [1, 2, 4]}):
            with self.subTest(bad=bad):
                n_p = 3 if bad == {"fused": [1, 2, 4]} else 120                 # 4 is past 3 passages
                with self.assertRaises(B.CheckFailed) as cm:
                    r.fill({"models": {}}, {"ranks": {"en>en": dict(ok, **bad)}}, 3, n_p)
                self.assertRegex(str(cm.exception),
                                 r"^the model process gave no (vectors|exact|fused) ranks for en>en$")


@needs_script
class TestRunThatFails(Temp):
    def test_a_failed_model_process_leaves_a_failed_result_and_no_texts(self):
        write_data(self.tmp / "data")
        a = run_args(self.tmp)
        with self.assertRaises(B.CheckFailed):
            B.Run(a).run()
        th, out = self.tmp / "th", self.tmp / "out"
        self.assertFalse((out / "result.json").exists())
        failed = json.loads((out / "result-failed.json").read_text(encoding="utf-8"))
        self.assertIn("the model process exited 1", failed["failed"])
        self.assertEqual(failed["script_sha256"], B.SCRIPT_SHA256)
        self.assertEqual(failed["hayfind"], {"wheel_sha256": None, "version": B.hayfind_version(str(PKG.parent))})
        self.assertEqual(failed["dataset"]["hashes_match"], "differ: en,es")
        self.assertNotIn(str(th), json.dumps(failed))
        self.assertFalse((th / "work").exists())                         # the texts given to it are gone
        self.assertTrue((out / "logs" / "model-process.log").is_file())
        prof = th / ".config" / "hayfind" / "profile.json"
        self.assertEqual(oct(prof.stat().st_mode & 0o777), "0o600")
        self.assertEqual(json.loads(prof.read_text())["models"],
                         {"embedder": "nemotron3-8b", "reranker": "nemotron35-rerank-8b"})
        for d in (th, th / ".hayfind", th / ".config" / "hayfind"):
            self.assertEqual(oct(d.stat().st_mode & 0o777), "0o700")

    def test_a_test_home_in_use_is_refused_before_anything_is_written(self):
        write_data(self.tmp / "data")
        th = self.tmp / "th"
        (th / ".config" / "hayfind").mkdir(parents=True)
        (th / B.MARKER).write_text('{"label": "earlier"}', encoding="utf-8")
        (th / ".config" / "hayfind" / "profile.json").write_text("{}", encoding="utf-8")
        with self.assertRaises(B.Refused) as cm:
            B.Run(run_args(self.tmp))                                    # an earlier run's test home
        self.assertIn("isn't empty: give each run its own --test-home", str(cm.exception))
        th2 = self.tmp / "th2"
        run = B.Run(run_args(self.tmp, test_home=str(th2)))              # not there when checked ...
        th2.mkdir()
        (th2 / "something").write_text("x", encoding="utf-8")            # ... and in use when the run starts
        with self.assertRaises(B.Refused):
            run.run()
        self.assertFalse((self.tmp / "out").exists())                    # no out folder, no result-failed.json
        self.assertEqual(sorted(p.name for p in th2.iterdir()), ["something"])
        self.assertEqual(json.loads((th / B.MARKER).read_text(encoding="utf-8")), {"label": "earlier"})

    def test_the_command_line_says_failed_and_refused(self):
        write_data(self.tmp / "data")
        base = ["run", "--data", str(self.tmp / "data"), "--tier", "small", "--label", "x", "--pairs", "en>es",
                "--hayfind-src", str(PKG.parent), "--venv-python", "/usr/bin/false", "--fake-models", "--no-sandbox"]
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            rc = B.main(base + ["--test-home", str(self.tmp / "th1"), "--out", str(self.tmp / "o1")])
        self.assertEqual(rc, 1)                                           # the data's hashes aren't the published
        self.assertIn("--accept-other-data", err.getvalue())
        self.assertFalse((self.tmp / "th1").exists())
        with contextlib.redirect_stderr(io.StringIO()):
            rc = B.main(base + ["--test-home", B.account_home(), "--out", str(self.tmp / "o2"),
                                "--accept-other-data"])
        self.assertEqual(rc, 3)
        self.assertFalse((self.tmp / "o2").exists())
        for extra in (["--tier", "exact"], ["--embedder", "nemotron3-8b"], ["--pairs", "en>fr"]):
            with contextlib.redirect_stderr(io.StringIO()):
                rc = B.main(base + ["--test-home", str(self.tmp / "th3"), "--out", str(self.tmp / "o3"),
                                    "--accept-other-data"] + extra)
            self.assertEqual(rc, 2, extra)
            self.assertFalse((self.tmp / "th3").exists())

    def test_the_sandbox_denies_the_network(self):
        self.assertIn("(deny network*)", B.OFFLINE_RULES)
        self.assertNotIn("(allow network-outbound", B.OFFLINE_RULES)

    def test_the_sandbox_rules_load_and_deny_a_connect(self):
        sx = "/usr/bin/sandbox-exec"
        try:
            probe = subprocess.run([sx, "-p", "(version 1)\n(allow default)", "/usr/bin/true"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
        except OSError:
            self.skipTest("no sandbox-exec here")
        if probe.returncode != 0:
            self.skipTest("this test runs in a sandbox already, and sandboxes don't nest")
        p = subprocess.run([sx, "-p", B.OFFLINE_RULES, "/usr/bin/true"], stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, universal_newlines=True, timeout=30)
        self.assertEqual(p.returncode, 0, p.stdout)                      # the rules load as they are written
        code = ("import socket\ns = socket.socket()\ntry:\n    s.connect(('127.0.0.1', 9))\n"
                "except OSError as e:\n    print(e.errno)\nelse:\n    print('connected')\n")
        p = subprocess.run([sx, "-p", B.OFFLINE_RULES, sys.executable, "-I", "-B", "-c", code], stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, universal_newlines=True, timeout=60)
        self.assertEqual(p.stdout.strip(), str(errno.EPERM), p.stdout)    # denied, not refused by the port


@needs_script
class TestTheModelProcess(Temp):
    """The command and the environment the model process is started with, subprocess.run stood in for: the sandbox
    that denies the network around it unless --no-sandbox, and the switches that keep it offline and out of launchd."""

    def started(self, **kw):
        r = B.Run(run_args(self.tmp, **kw))
        r.make_home()
        seen = []

        def fake_run(argv, **kwargs):
            seen.append((argv, kwargs))
            return SimpleNamespace(returncode=0)

        with mock.patch.dict(os.environ, {"HF_ENDPOINT": "http://hub.example.invalid", "HF_HUB_OFFLINE": "0"}):
            with mock.patch.object(B.subprocess, "run", fake_run):
                self.assertEqual(r.model_process("/spec/spec.json", "/spec/ranks.json"), 0)
        self.assertEqual(len(seen), 1)
        return r, seen[0][0], seen[0][1]

    def test_the_sandbox_denies_the_network_around_it(self):
        r, argv, _kw = self.started(sandbox=True)
        self.assertEqual(argv[:3], ["/usr/bin/sandbox-exec", "-p", B.OFFLINE_RULES])
        self.assertEqual(argv[3:8], ["/usr/bin/false", "-I", "-B", os.path.abspath(B.__file__), "_worker"])
        r, argv, _kw = self.started(sandbox=False, test_home=str(self.tmp / "th2"), out=str(self.tmp / "out2"))
        self.assertEqual(argv[:5], ["/usr/bin/false", "-I", "-B", os.path.abspath(B.__file__), "_worker"])
        self.assertNotIn("/usr/bin/sandbox-exec", argv)

    def test_its_environment_is_offline_and_in_the_test_home(self):
        r, _argv, kw = self.started(sandbox=True)
        env = kw["env"]
        for k in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE", "HAYFIND_NO_LAUNCHD", "HAYFIND_NO_AUTODEPLOY",
                  "HAYFIND_FAKE_MODELS"):
            self.assertEqual(env.get(k), "1", k)
        self.assertNotIn("HF_ENDPOINT", env)                              # built from nothing, not from ours
        self.assertEqual(env["HOME"], r.th)
        for k in ("HAYFIND_HOME", "HAYFIND_PROFILE", "TMPDIR"):
            self.assertTrue(B._inside(env[k], r.th), k)
        self.assertEqual((kw["cwd"], kw["stdin"]), (r.th, subprocess.DEVNULL))
        _r, _argv, kw = self.started(fake_models=False, test_home=str(self.tmp / "th2"), out=str(self.tmp / "out2"))
        self.assertNotIn("HAYFIND_FAKE_MODELS", kw["env"])
        self.assertEqual(kw["env"]["HF_HUB_OFFLINE"], "1")


@needs_script
@unittest.skipUnless(sys.platform == "darwin", "the weights are cloned with APFS's clonefile")
class TestTheWeightsClone(Temp):
    """clone_weights on an invented hub cache holding a tier 1 model's folder as the library lays one out: the pinned
    revision's snapshot of links into blobs."""

    def setUp(self):
        super().setUp()
        emb, _rr, repos = B.tier_models(str(PKG.parent), "small")
        self.rev = repos[emb]["revision"]
        self.hub = self.tmp / "hub"
        self.model = self.hub / ("models--" + repos[emb]["repo"].replace("/", "--"))
        (self.model / "blobs").mkdir(parents=True)
        (self.model / "blobs" / "b1").write_text("invented weights\n", encoding="utf-8")
        self.snap = self.model / "snapshots" / self.rev
        self.snap.mkdir(parents=True)
        os.symlink("../../blobs/b1", str(self.snap / "config.json"))

    def run_in(self, name):
        r = B.Run(run_args(self.tmp, tier="small", fake_models=False, hub=str(self.hub),
                           test_home=str(self.tmp / name), out=str(self.tmp / ("out-" + name))))
        r.make_home()
        return r

    def clone_of(self, r):
        return Path(r.th) / ".cache" / "huggingface" / "hub" / self.model.name

    def test_the_pinned_revision_is_cloned_into_the_test_home(self):
        r = self.run_in("th")
        r.clone_weights()
        c = self.clone_of(r) / "snapshots" / self.rev / "config.json"
        self.assertEqual(c.read_text(encoding="utf-8"), "invented weights\n")
        self.assertEqual(os.readlink(str(c)), "../../blobs/b1")
        self.assertEqual(B.links_leaving(str(self.clone_of(r))), [])
        (self.clone_of(r) / "blobs" / "b1").write_text("changed in the clone\n", encoding="utf-8")
        self.assertEqual((self.model / "blobs" / "b1").read_text(encoding="utf-8"), "invented weights\n")

    def test_refuses_weights_without_the_pinned_revision(self):
        self.snap.rename(self.model / "snapshots" / ("0" * 40))           # another revision only
        r = self.run_in("th")
        with self.assertRaises(B.CheckFailed) as cm:
            r.clone_weights()
        self.assertIn("pinned weights aren't in", str(cm.exception))
        self.assertFalse(self.clone_of(r).exists())

    def test_refuses_a_link_that_leads_out_of_the_clone(self):
        (self.hub / "elsewhere").write_text("not the model's\n", encoding="utf-8")
        for name, target in (("abs", str(self.hub / "elsewhere")), ("up", "../../../elsewhere")):
            link = self.snap / ("x-" + name)
            os.symlink(target, str(link))
            r = self.run_in("th-" + name)
            with self.assertRaises(B.Refused) as cm:
                r.clone_weights()
            self.assertIn("lead out of it", str(cm.exception))
            link.unlink()


@needs_script
class TestResult(Temp):
    def test_the_result_names_no_path_or_account(self):
        r = run_result("x")
        B.write_result(self.tmp / "ok.json", r, ["/nonexistent/home"])
        self.assertTrue((self.tmp / "ok.json").is_file())
        for planted in ("/nonexistent/home/th", "/Users/example/th"):
            bad = dict(r, notes=["a log at %s" % planted])
            with self.assertRaises(B.CheckFailed):
                B.write_result(self.tmp / "bad.json", bad, ["/nonexistent/home"])
        self.assertFalse((self.tmp / "bad.json").exists())


@needs_script
class TestCombine(Temp):
    """combine: the one published file of several runs, and table reading it."""

    def setUp(self):
        super().setUp()
        self.home = str(self.tmp / "acct")                    # a stand-in account home
        os.makedirs(self.home)

    def put(self, folder, result):
        d = self.tmp / folder
        d.mkdir()
        (d / "result.json").write_text(json.dumps(result, indent=1, sort_keys=True), encoding="utf-8")
        return str(d / "result.json")

    def combine(self, paths, names=(), refuse=(), out="set.json"):
        return B.combine(paths, self.tmp / out, refuse=refuse, home=self.home, names=list(names))

    def refused(self, result, names=(), refuse=(), says=None):
        with self.assertRaises(B.CheckFailed) as cm:
            self.combine([self.put("out-%d" % len(os.listdir(str(self.tmp))), result)], names, refuse)
        self.assertFalse((self.tmp / "set.json").exists())
        if says:
            self.assertIn(says, str(cm.exception))
        return str(cm.exception)

    def test_one_set_in_label_order_with_sorted_keys(self):
        paths = [self.put("o1", run_result("tier1-voyage")), self.put("o2", run_result("tier1-f2llm"))]
        self.assertEqual(self.combine(paths), ["tier1-f2llm", "tier1-voyage"])
        raw = (self.tmp / "set.json").read_bytes()
        doc = json.loads(raw)
        self.assertEqual((doc["contract"], doc["version"]), ("hayfind-bench-belebele-set", 1))
        self.assertEqual([r["run"] for r in doc["runs"]], ["tier1-f2llm", "tier1-voyage"])
        self.assertEqual(raw.decode("utf-8"), json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True) + "\n")
        self.assertEqual(oct((self.tmp / "set.json").stat().st_mode & 0o777), "0o644")

    def test_combine_writes_its_own_runs_again_byte_for_byte(self):
        paths = [self.put("o1", run_result("b")), self.put("o2", run_result("a"))]
        self.combine(paths)
        first = (self.tmp / "set.json").read_bytes()
        again = []
        for i, run in enumerate(json.loads(first)["runs"]):
            again.append(self.put("again-%d" % i, run))
        self.combine(again, out="set2.json")
        self.assertEqual((self.tmp / "set2.json").read_bytes(), first)

    def test_refuses_fake_failed_other_data_and_bad_labels(self):
        self.refused(run_result("x", fake=True), says="fake models")
        self.refused(dict(run_result("x"), failed="CheckFailed: no"), says="failed")
        self.refused(run_result("x", hashes="differ: en"), says="other data")
        self.refused(dict(run_result("x"), run=" "), says="no run label")
        self.refused(dict(run_result("x"), contract="hayfind-bench-scifact"), says="contract")
        self.refused(dict(run_result("x"), version=1), says="version")
        self.refused(dict(run_result("x"), version=True), says="version")
        with self.assertRaises(B.CheckFailed):
            self.combine([self.put("o1", run_result("same")), self.put("o2", run_result("same"))])

    def test_refuses_runs_of_two_macs(self):
        paths = [self.put("o1", run_result("a", chip="Apple M4")), self.put("o2", run_result("b", chip="Apple M2"))]
        with self.assertRaises(B.CheckFailed) as cm:
            self.combine(paths)
        self.assertIn("more than one Mac", str(cm.exception))
        paths = [self.put("o3", run_result("c")), self.put("o4", run_result("d", model="Mac15,3"))]
        with self.assertRaises(B.CheckFailed):
            self.combine(paths)

    def test_refuses_a_planted_path_name_time_or_question(self):
        msg = self.refused(dict(run_result("x"), notes=["see /Users/example/out"]), says="a path")
        self.assertNotIn("example", msg)
        self.refused(dict(run_result("x"), notes=["under %s" % self.home]), says="a path")
        msg = self.refused(dict(run_result("x"), notes=["ran on Quillmoor's Mac"]), names=["Quillmoor"],
                           says="a name")
        self.assertNotIn("Quillmoor", msg)
        self.refused(dict(run_result("x"), notes=["ran on the box"]), refuse=["box"], says="a name")
        self.refused(dict(run_result("x"), notes=["started 2026-12-04T03:10"]), says="a time of day")
        self.refused(dict(run_result("x"), notes=["at 03:10:22"]), says="a time of day")
        for key in ("query", "text", "question", "claim"):
            msg = self.refused(dict(run_result("x"), extra={key: "how far is the moon"}), says='"%s"' % key)
            self.assertNotIn("moon", msg)

    def test_takes_version_2_and_refuses_version_1(self):
        self.assertEqual(B.SCRIPT_VERSION, 2)
        self.assertEqual(self.combine([self.put("o1", run_result("a"))]), ["a"])
        run = json.loads((self.tmp / "set.json").read_text(encoding="utf-8"))["runs"][0]
        self.assertEqual(run["version"], 2)
        self.assertEqual(run["pairs"][0]["ranks"]["exact"], [1, None, 2, None, 1, 4])
        self.assertEqual(run["vectors_sha256"], {"en": {"passages": "c" * 64, "questions": "d" * 64}})
        (self.tmp / "set.json").unlink()
        old = run_result("b")
        old["version"] = 1
        for k in ("exact", "fused"):
            del old["pairs"][0][k]
            del old["pairs"][0]["ranks"][k]
        msg = self.refused(old, says="version 1 of the result, not 2")
        self.assertTrue(msg.startswith("out-"), msg)

    def test_the_refusals_hold_on_the_new_fields(self):
        def with_class(value):
            r = run_result("x")
            r["models"]["embedder_class"] = value
            return r
        msg = self.refused(with_class("loaded from /Users/example/models.Qwen3Model"), says="a path")
        self.assertNotIn("example", msg)
        msg = self.refused(with_class("quillmoor.Qwen3Model"), names=["Quillmoor"], says="a name")
        self.assertNotIn("uillmoor", msg)
        self.refused(with_class("Qwen3Model 2026-12-04T03:10"), says="a time of day")
        r = run_result("x")
        r["vectors_sha256"]["es"] = {"passages": "under %s" % self.home, "questions": None}
        self.refused(r, says="a path")
        r = run_result("x")
        r["vectors_sha256"]["en"]["passages"] = "at 03:10:22"
        self.refused(r, says="a time of day")
        for block in ("exact", "fused"):
            for key in ("query", "question"):
                r = run_result("x")
                r["pairs"][0][block] = dict(r["pairs"][0][block], **{key: "how far is the moon"})
                msg = self.refused(r, says='"%s"' % key)
                self.assertNotIn("moon", msg)
            r = run_result("x")
            r["pairs"][0]["ranks"][block] = [{"text": "the moon"}]
            msg = self.refused(r, says='"text"')
            self.assertNotIn("moon", msg)

    def test_the_shared_folder_aside_only_as_a_bare_name(self):
        # the Shared folder in /Users, with no slash after it, names no one's home; a path inside it is refused, as
        # write_result refuses any /Users/<name>/ path
        users = "/" + "Users/"                         # written apart, so this file holds no such path itself
        self.assertFalse(B.user_folders("the test home was in %sShared" % users))
        self.assertFalse(B.user_folders("the test home was in %sshared." % users))
        self.assertTrue(B.user_folders("the test home was in %sexample" % users))
        self.refused(dict(run_result("b"), notes=["see %sShared/bench/out" % users]), says="a path")
        ok = dict(run_result("a"), notes=["the test home was in %sShared" % users])
        self.assertEqual(self.combine([self.put("o1", ok)]), ["a"])

    def test_refuses_a_path_an_address_or_a_time_in_a_typed_label(self):
        def typed(text):
            return (run_result(text), dict(run_result("x"), conditions={"sensors": {"source": text}}))
        users = "/" + "Users"                          # written apart, so this file holds no such path itself
        for text, kind in (("/Volumes/Jane Backup/bench", "a path"), ("on /Volumes/Jane", "a path"),
                           ("(/opt/x)", "a path"), ("two lines\n/opt/x", "a path"), ("file:///opt/x", "a path"),
                           ("//nas/share", "a path"), ("~/Private/taxes", "a path"), ("~jane/taxes", "a path"),
                           (users + "/Shared/bench", "a path"), ("jane@example.org", "an email address"),
                           ("run 14:05", "a time of day"), ("9:05 am", "a time of day")):
            for where, result in zip(("--label", "--sensors-label"), typed(text)):
                with self.subTest(text=text, where=where):
                    msg = self.refused(result, says="names " + kind)
                    self.assertNotIn(text, msg)
        self.refused(dict(run_result("x"), extra={"~/Private/taxes": 1}), says="names a path")       # a key
        # a slash that is no path, a ratio, a model's tag and a duration in a note stay; so do the words
        # bench_conditions.py writes itself
        for n, text in enumerate(("M1/16 GB", "BeIR/scifact", "count / 4.5", "ratio 3:2", "f2llm-v2-0.6b@8786315a",
                                  "~16 GB", "https://example.com/x")):
            for m, result in enumerate(typed(text)):
                with self.subTest(text=text, typed=m):
                    self.combine([self.put("ok-%d-%d" % (n, m), result)])
                    (self.tmp / "set.json").unlink()
        words = dict(run_result("x"), notes=["the hub's bar read 12/12 in 00:18"], conditions={
            "not_clean": ["background jobs weren't checked (/bin/ps can't run, as in a sandbox)"]})
        self.assertEqual(self.combine([self.put("words", words)]), ["x"])

    def test_the_published_runs_pass(self):
        paths = sorted((ROOT / "docs" / "benchmarks" / "belebele").glob("*.json"))
        self.assertTrue(paths)
        for p in paths:
            with self.subTest(file=p.name):
                result = json.loads(p.read_text(encoding="utf-8"))["result"]
                self.assertEqual(B.set_private_strings(result, self.home, []), [])

    def test_the_names_of_an_account_and_a_mac(self):
        names = B.names_of("qmoor", "Quill Moorbrook", ["Quills-Mini.local"])
        for n in ("qmoor", "Quill Moorbrook", "Quill", "Moorbrook", "Quills-Mini.local", "Quills-Mini"):
            self.assertIn(n, names)
        self.assertEqual(B.private_names("by quill moorbrook", names), ["Quill Moorbrook", "Quill", "Moorbrook"])
        self.assertNotIn("Max", B.names_of("acct", "Max Quillmoor", []))     # too short a word on its own
        self.assertEqual(B.private_names("an Apple M4 Max on localhost", ["localhost", "ab"]), [])

    def test_never_over_a_file(self):
        (self.tmp / "set.json").write_text("{}")
        with self.assertRaises(B.Refused):
            self.combine([self.put("o1", run_result("a"))])
        with self.assertRaises(B.CheckFailed):
            self.combine([self.put("o2", run_result("b"))], out="missing/set.json")
        with self.assertRaises(B.CheckFailed):
            self.combine([], out="set3.json")

    def test_table_from_the_set_equals_the_files(self):
        r1 = run_result("a")
        r1["models"].update({"tier": "large", "embedder": "nemotron3-8b", "reranker": "nemotron35-rerank-8b"})
        r1["pairs"].append({"pair": "en>es", "q_lang": "en", "p_lang": "es", "n": 6,
                            "vectors": {"mrr": 0.8, "recall@1": 0.5, "recall@5": 1.0},
                            "reranked": {"mrr": 0.85, "recall@1": 0.6667, "recall@5": 1.0},
                            "drop": {"vectors": {"mrr": 0.1, "english_better": 2, "other_better": 0, "sign_p": 0.5},
                                     "reranked": {"mrr": 0.05, "english_better": 1, "other_better": 0,
                                                  "sign_p": 1.0}},
                            "ranks": {"vectors": [1, 2, 2, 1, 3, 1], "reranked": [1, 2, 1, 1, 3, 1]}})
        r1["pairs"][0]["reranked"] = {"mrr": 0.9, "recall@1": 0.6667, "recall@5": 1.0}
        paths = [self.put("o1", r1), self.put("o2", run_result("b"))]
        self.combine(paths)
        from_set = B.table(B.load_results([str(self.tmp / "set.json")]))
        self.assertEqual(from_set, B.table(B.load_results(paths)))
        lines = from_set.splitlines()
        self.assertEqual(lines[0], "| Run | Mac | Models | Pair | MRR | Recall@1 | Recall@5 | Drop from en>en |")
        self.assertIn("| a | Apple M4, 16 GB | nemotron3-8b + nemotron35-rerank-8b | en>es | 0.850 | 0.667 | 1.000 "
                      "| 0.050 |", lines)
        self.assertIn("| a | Apple M4, 16 GB | nemotron3-8b | en>en | 0.900 | 0.667 | 1.000 | - |", lines)
        self.assertEqual(len(lines), 2 + 4 + 1)
        self.assertNotIn("Fake models", from_set)
        self.assertIn("Fake models", B.table([run_result("f", fake=True)]))

    def test_table_refuses_a_set_of_another_version(self):
        (self.tmp / "s.json").write_text(json.dumps({"contract": B.SET_CONTRACT, "version": 2, "runs": []}))
        with self.assertRaises(B.CheckFailed):
            B.load_results([str(self.tmp / "s.json")])

    def test_the_command_line(self):
        paths = [self.put("o1", run_result("a"))]
        with mock.patch.object(B, "own_names", return_value=[]):
            with contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(B.main(["combine", "--out", str(self.tmp / "c.json")] + paths), 0)
                self.assertEqual(B.main(["combine", "--out", str(self.tmp / "c.json")] + paths), 3)
                self.assertEqual(B.main(["combine", "--refuse", "ab", "--out", str(self.tmp / "d.json")] + paths), 2)
                fake = [self.put("o2", run_result("f", fake=True))]
                self.assertEqual(B.main(["combine", "--out", str(self.tmp / "e.json")] + fake), 1)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(B.main(["table", str(self.tmp / "c.json")]), 0)
            self.assertIn("| a | Apple M4, 16 GB | f2llm-v2-0.6b | en>en |", out.getvalue())


@needs_script
class TestTheScriptsOwnSha256(Temp):
    def test_it_is_the_files_own(self):
        self.assertEqual(B.SCRIPT_SHA256, hashlib.sha256(SCRIPT.read_bytes()).hexdigest())

    def test_combine_keeps_it_as_the_run_wrote_it(self):
        d = self.tmp / "o"
        d.mkdir()
        (d / "result.json").write_text(json.dumps(run_result("a")), encoding="utf-8")
        B.combine([str(d / "result.json")], self.tmp / "s.json", home=str(self.tmp / "acct"), names=[])
        self.assertEqual(json.loads((self.tmp / "s.json").read_text())["runs"][0]["script_sha256"], "e" * 64)


@needs_script
class TestCommandLineOptions(unittest.TestCase):
    def test_options_keep_their_names_and_defaults(self):
        p = B.build_parser()
        a = p.parse_args(["run", "--data", "d", "--test-home", "/t", "--tier", "small", "--label", "l", "--out", "o",
                          "--hayfind-src", "s", "--venv-python", "/p"])
        self.assertEqual(a.pairs, B.DEFAULT_PAIRS)
        self.assertEqual((a.embedder, a.hub, a.gpu_lock_dir), (None, None, None))
        self.assertEqual((a.fake_models, a.share_gpu_lock, a.sandbox, a.accept_other_data), (False, False, True, False))
        a = p.parse_args(["fetch", "--data", "d"])
        self.assertEqual(a.langs, "en,es,th,hu,de,nb")
        a = p.parse_args(["combine", "--out", "s.json", "r.json"])
        self.assertEqual((a.refuse, a.results), ([], ["r.json"]))
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(B.main([]), 2)
            self.assertEqual(B.main(["fetch", "--data", "/nonexistent/d", "--langs", "en,fr"]), 2)



@needs_script
class TestTheDocstring(unittest.TestCase):
    """The module docstring, which --help prints, names what the code refuses and what a result holds."""

    def paragraph(self, start):
        (para,) = [p for p in B.__doc__.split("\n\n") if p.startswith(start)]
        return " ".join(para.split())

    def test_what_it_never_does_names_every_place_refused(self):
        never = self.paragraph("What it never does.")
        for place in B.forbidden_places("/h"):
            name = os.path.basename(place)
            if not name.startswith("."):
                self.assertIn(name, never)
        self.assertIn("index.db", never)

    def test_the_exit_codes_name_every_refusal(self):
        exits = self.paragraph("Exit codes:")
        for what in ("a test home", "lock folder", "--venv-python", "clone", "out file"):
            self.assertIn(what, exits)

    def test_the_result_schema_names_the_hayfind_keys(self):
        self.assertIn("hayfind{wheel_sha256", self.paragraph("result.json (contract"))

    def test_what_it_measures_names_the_exact_and_fused_lists_and_the_fingerprints(self):
        self.assertEqual(self.paragraph("What it measures,"), WHAT_IT_MEASURES)

    def test_the_result_schema_is_version_2(self):
        self.assertIn("\n\n" + RESULT_SCHEMA_2 + "\n\nA pair's ranks are", B.__doc__)
        self.assertIn('(contract "hayfind-bench-belebele", version 2, fake_models false, not failed,',
                      self.paragraph("The published set."))
        self.assertNotIn("version 1, fake_models", " ".join(B.__doc__.split()))


# The docstring's texts, as approved.
WHAT_IT_MEASURES = (
    "What it measures, for each pair of languages (the questions' language, then the passages'): MRR (the mean of one "
    "over the rank of the right passage), Recall@1 and Recall@5; the same three for hayfind's exact search over the "
    "pair's passages (each question's top 50) and for the two lists fused by reciprocal rank fusion (k 60, equal "
    "weights; a passage in neither top 50 counts 0), which hayfind's own searches don't do; the pair's drop from "
    "English questions over English passages on the same questions (the MRR difference, how many questions each side "
    "ranked better, and the two-sided sign test's p); for each language, the SHA-256 of its passages' and of its "
    "questions' vectors (float32), so two runs can be compared bit for bit, and the class that loaded the model; the "
    "time to load the models, to embed and to rerank, and the model process's peak memory.")
RESULT_SCHEMA_2 = """result.json (contract "hayfind-bench-belebele", version 2):
    run, fake_models, date (the UTC day the run ended), wall_s, machine{model, chip, memory_gb, macos, macos_build,
    arch}, hayfind{wheel_sha256, version}, dataset{repo, revision, licence, files{lang: sha256}, hashes_match,
    questions, passages, questions_sha256}, models{tier, embedder, embedder_tag, embedder_class, dtype, dim, reranker,
    reranker_tag, depth}, gpu_lock, vectors_sha256{lang: {passages, questions}},
    pairs[{pair, q_lang, p_lang, n, vectors{mrr, recall@1, recall@5}, reranked{...} or null, exact{...}, fused{...},
           drop{vectors{mrr, english_better, other_better, sign_p}, reranked{...} or null} or null,
           ranks{vectors[...], reranked[...] or null, exact[...], fused[...]}}],
    timings{gpu_wait_s, load_s, embed_s, rerank_load_s, rerank_s, model_process_s, peak_footprint_mb}, notes[],
    script_sha256,
    conditions{schema, recorder_version, machine, setup, start{date, gate}, idle_before, run, sensors, work, clean,
               not_clean, published} (bench_conditions.py's block, reduced; only a run that recorded them)

An exact or fused rank is null for a passage outside that list."""


def scanner():
    """The program collect looks for secrets with here: Betterleaks, else gitleaks, else None."""
    path = os.pathsep.join([os.environ.get("PATH", ""), "/opt/homebrew/bin", "/usr/local/bin"])
    return shutil.which("betterleaks", path=path) or shutil.which("gitleaks", path=path)


# An invented vocabulary; every passage is 12 words long as the index counts them (index_length), so all have one
# length and a file's header line (three words, the same in every file but its name) moves no bm25 score: bm25 reads
# a row's length only against the mean.
WORDS = ("amber heron lantern willow copper harbor meadow thistle granite orchard falcon pebble cedar marsh violet "
         "kettle glacier bramble cobalt ferry saffron quarry beacon juniper tundra minnow rafter lichen sorrel basalt "
         "nimbus canopy drizzle ember fjord gable hollow indigo jetty kestrel").split()
NEVE = "n" + chr(233) + "v" + chr(233)        # a word with diacritics, which the index and the phrases both drop
# Invented runs of Thai letters (consonants only, no word of the language). The index stores a Thai run as its
# overlapping bigrams with a space on each side (fts_text), and only Thai changes there, so these are what tells the
# bench's FTS rows from the raw passage text: 4 letters make 3 bigrams, 5 make 4, and 3 glued to an ID make 2 and
# leave the ID a word of its own.
THAI_4 = "".join(map(chr, (0x0E01, 0x0E14, 0x0E21, 0x0E19)))
THAI_5 = THAI_4 + chr(0x0E07)
THAI_3 = "".join(map(chr, (0x0E25, 0x0E2A, 0x0E1A)))


def is_thai(ch):
    return 0x0E00 <= ord(ch) <= 0x0E7F


def index_length(text):
    """How many words the index's FTS row of `text` holds: each word, a run of Thai letters inside one counted as its
    bigrams (one fewer than its letters, at least one)."""
    n = 0
    for word in re.findall(r"\w+", text):
        for thai, run in itertools.groupby(word, is_thai):
            letters = len(list(run))
            n += max(1, letters - 1) if thai else 1
    return n


def equal_length_corpus():
    """30 passages (in their files' order, p00.txt to p29.txt) and the questions asked of them: questions with no
    exact string (each word OR-ed and ranked by bm25 when the whole question isn't found), quoted phrases, IDs, a
    phrase copied from a passage, a word with diacritics, one that matches nothing, and three in Thai letters (a run
    alone, an ID that a passage glues to a Thai run, and a question that mixes the two scripts). No question holds a
    word of a file's header (file, txt, a pNN)."""
    rnd = random.Random(20261209)
    words = [[rnd.choice(WORDS[:8]) if rnd.random() < 0.4 else rnd.choice(WORDS) for _ in range(12)]
             for _ in range(30)]
    for i in (3, 11, 25):
        words[i][4:6] = ["copper", "kettle"]
    for i in (8, 14, 19):
        words[i][7] = "K7Q42"
    words[14][2] = "ZX9T81"
    for i in (5, 6):
        words[i][9] = NEVE
    words[27][3:6] = [THAI_4]                  # 9 words and 3 bigrams
    words[28][7:10] = [THAI_3 + "P3W77"]       # 9 words, 2 bigrams and the ID
    words[29][0:4] = [THAI_5]                  # 4 bigrams, the first 3 THAI_4's, and 8 words
    passages = [" ".join(w).capitalize() + "." for w in words]
    questions = ["Where does the amber heron rest?", 'Which one mentions "copper kettle"?', "Is K7Q42 near the harbor?",
                 "K7Q42 and ZX9T81", '"copper kettle" with K7Q42', '"violet ember" or K7Q42', "glacier meadow falcon",
                 " ".join(words[20][2:6]), "What about the %s?" % NEVE, "Nothing here is said at all",
                 "amber willow lantern", "heron", "cedar marsh violet kettle", "Why is the lichen on basalt?",
                 "WILLOW Thistle granite", "copper copper amber", THAI_4, "Where is P3W77?",
                 "Is the %s amber?" % THAI_4[1:]]
    return passages, questions


# The child process: hayfind's own collect over the files and its server's exact mode (k 50, unlogged), then the
# bench's exact side over the same passages, in one test home.
CHILD = """
import importlib.util, json, os, sqlite3, sys
cfg = json.load(open(sys.argv[1], encoding="utf-8"))
sys.path.insert(0, cfg["src"])
from hayfind import collect, common as C, server
stats = collect.run(sources=["file"])
srv = server.Server("bind", None, None, 600, 5, 0, 0)
theirs = []
for q in cfg["questions"]:
    resp = srv.dispatch({"v": 1, "op": "search", "query": q, "mode": "exact", "k": 50, "scope": {}, "log": False},
                        os.geteuid())
    theirs.append([r["doc_id"] for r in resp["results"]] if resp.get("ok") else resp)
db = sqlite3.connect(str(C.P.index_db))
order = [p for (p,) in db.execute("SELECT d.path FROM chunks c JOIN documents d ON d.doc_id = c.doc_id"
                                   " ORDER BY c.chunk_id")]
db.close()
spec = importlib.util.spec_from_file_location("bench_belebele_child", cfg["script"])
B = importlib.util.module_from_spec(spec)
spec.loader.exec_module(B)
ours = B.exact_lists({"passages": {"xx": cfg["passages"]}, "questions": {"xx": cfg["questions"]},
                      "pairs": [["xx", "xx"]]}, cfg["work"])["xx>xx"]
with open(cfg["out"], "w", encoding="utf-8") as f:
    json.dump({"ok": stats.get("ok"), "docs": stats.get("docs_changed"), "order": order, "theirs": theirs,
               "ours": ours}, f)
"""


@needs_script
@unittest.skipUnless(scanner(), "collect needs Betterleaks or gitleaks")
class TestTheExactSideIsHayfindsOwn(Temp):
    """The bench's exact lists against hayfind's own: the 30 passages collected as files by hayfind's collect and
    searched through its server's exact mode, and the same passages in the bench's own index, give each question
    the same passages in the same order."""

    def test_the_same_exact_order_as_collect_and_the_servers_exact_mode(self):
        passages, questions = equal_length_corpus()
        self.assertEqual(len(set(passages)), 30)
        self.assertEqual({index_length(p) for p in passages}, {12})
        self.assertEqual([i for i, p in enumerate(passages) if any(is_thai(ch) for ch in p)], [27, 28, 29])
        self.assertEqual([len(passages[i].split()) for i in (27, 28, 29)], [10, 10, 9])     # unspaced, fewer
        corpus = self.tmp / "corpus"
        corpus.mkdir()
        for i, text in enumerate(passages):
            (corpus / ("p%02d.txt" % i)).write_text(text + "\n", encoding="utf-8")
        home = self.tmp / "home"
        state = home / ".hayfind"
        for d in (home, state, self.tmp / "t", self.tmp / "work"):
            d.mkdir(mode=0o700)
        profile = self.tmp / "profile.json"
        profile.write_text(json.dumps({
            "contract": "profile", "contract_version": 1, "tier": "small", "roots": [str(corpus)],
            "sources": {"claude_transcripts": False, "apple_notes": False, "apple_reminders": False},
            "notify": {"backend": "log"}, "launchd": {"label_prefix": B.LABEL_PREFIX}, "schedule": {"policy": "off"},
            "timezone": "UTC", "tools": {os.path.basename(scanner()): scanner()}, "pages": {"fetch": False}}), encoding="utf-8")
        cfg = self.tmp / "cfg.json"
        cfg.write_text(json.dumps({"src": str(PKG.parent), "script": str(SCRIPT), "questions": questions,
                                   "passages": passages, "work": str(self.tmp / "work"),
                                   "out": str(self.tmp / "got.json")}), encoding="utf-8")
        env = {"HOME": str(home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
               "TMPDIR": str(self.tmp / "t") + "/", "HAYFIND_HOME": str(state), "HAYFIND_PROFILE": str(profile),
               "HAYFIND_FAKE_MODELS": "1", "HAYFIND_NO_AUTODEPLOY": "1", "HAYFIND_NO_LAUNCHD": "1"}
        p = subprocess.run([sys.executable, "-I", "-B", "-c", CHILD, str(cfg)], env=env, cwd=str(home),
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           universal_newlines=True, timeout=300)
        self.assertEqual(p.returncode, 0, p.stdout[-3000:])
        got = json.loads((self.tmp / "got.json").read_text(encoding="utf-8"))
        self.assertEqual((got["ok"], got["docs"]), (True, 30))
        self.assertEqual(got["order"], ["p%02d.txt" % i for i in range(30)])     # stored in the bench's order
        theirs = []
        for q, docs in zip(questions, got["theirs"]):
            self.assertIsInstance(docs, list, q)
            self.assertTrue(all(re.fullmatch(r"file:p\d\d\.txt", d) for d in docs), docs)
            theirs.append([int(d[6:8]) for d in docs])
        for q, mine, hers in zip(questions, got["ours"], theirs):
            self.assertEqual(mine, hers, q)
        lists = got["ours"]
        self.assertIn([], lists)                                          # a question that matches nothing
        self.assertTrue(any(len(x) >= 10 for x in lists))                 # one that ranks many by their words
        self.assertTrue(any(x != sorted(x) for x in lists))               # bm25's order, not the files'
        self.assertEqual(lists[questions.index("K7Q42 and ZX9T81")], [14])
        self.assertEqual(sorted(lists[questions.index("Is K7Q42 near the harbor?")]), [8, 14, 19])
        self.assertEqual(sorted(lists[questions.index("What about the %s?" % NEVE)][:2]), [5, 6])
        # Thai: found only through fts_text's bigrams, and the ID only once fts_text has spaced it from the Thai run.
        self.assertEqual(sorted(lists[questions.index(THAI_4)]), [27, 29])
        self.assertEqual(lists[questions.index("Where is P3W77?")], [28])
        mixed = lists[questions.index("Is the %s amber?" % THAI_4[1:])]
        self.assertTrue({27, 29} <= set(mixed) and len(mixed) > 2, mixed)


class CannedAnswers(object):
    """An opener that answers each request with the next of `answers`: a body, or (an HTTP code, its headers)."""

    def __init__(self, answers):
        self.answers = list(answers)

    def open(self, req, timeout=None):
        a = self.answers.pop(0)
        if isinstance(a, bytes):
            return FakeResponse(a)
        raise urllib.error.HTTPError(req.full_url, a[0], "canned", a[1], None)


@needs_script
class TestWhatNoOtherTestPins(Temp):
    def test_a_retry_waits_as_long_as_retry_after_says_up_to_two_minutes(self):
        waits = []
        hub = CannedAnswers([(429, {"Retry-After": "7"}), (503, {"Retry-After": "300"}),
                             (429, {"Retry-After": "Wed, 21 Oct 2026 07:28:00 GMT"}), (503, {}), b"the body"])
        self.assertEqual(B.http_get("https://example.com/data/x.jsonl", opener=hub, sleep=waits.append), b"the body")
        self.assertEqual(waits, [7.0, 120.0, 8.0, 16.0])     # its seconds, capped; a date or none: the backoff

    def test_an_out_that_holds_a_result_is_refused_before_anything_is_made(self):
        write_data(self.tmp / "data")
        out = self.tmp / "out"
        out.mkdir()
        (out / "result.json").write_text('{"run": "earlier"}', encoding="utf-8")
        run = B.Run(run_args(self.tmp))
        with self.assertRaises(B.Refused) as cm:
            run.run()
        self.assertEqual(str(cm.exception), "%s holds a result already: give each run its own --out" % out)
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["result.json"])    # no logs, no result-failed.json
        self.assertEqual((out / "result.json").read_text(encoding="utf-8"), '{"run": "earlier"}')
        self.assertFalse((self.tmp / "th").exists())                                 # no test home made

    def test_the_accounts_home_comes_from_the_password_database_never_from_home(self):
        import pwd
        elsewhere = str(self.tmp / "elsewhere")
        with mock.patch.dict(os.environ, {"HOME": elsewhere}):
            got = B.account_home()
        self.assertEqual(got, pwd.getpwuid(os.getuid()).pw_dir)
        self.assertNotEqual(got, elsewhere)


@needs_script
class TestTheTablesCellsArePlainText(unittest.TestCase):
    def test_the_run_mac_and_model_cells_are_plain_text(self):
        # a link and an HTML tag in each cell the run gives: its label, the chip, the memory and both models
        r = run_result("x_t1 [a link](https://example.com) <b>r</b>", chip="[a link](https://example.com) <b>M4</b>")
        r["machine"]["memory_gb"] = "16 <i>GB</i> [m](https://m.example)"
        r["models"].update(embedder="<b>f2llm</b> [a link](https://example.com)",
                           reranker="<u>rr</u> [r](https://r.example) www.example.com|x")
        r["pairs"][0]["reranked"] = {"mrr": 0.95, "recall@1": 0.8333, "recall@5": 1.0}
        run = r"| x\_t1 \[a link\](https\://example.com) \<b\>r\</b\> | "
        mac = r"\[a link\](https\://example.com) \<b\>M4\</b\>, 16 \<i\>GB\</i\> \[m\](https\://m.example) GB | "
        embedder = r"\<b\>f2llm\</b\> \[a link\](https\://example.com)"
        reranker = r" + \<u\>rr\</u\> \[r\](https\://r.example) www\.example.com x"
        self.assertEqual(B.table([r]).splitlines()[2:4], [
            run + mac + embedder + " | en>en | 0.900 | 0.667 | 1.000 | - |",
            run + mac + embedder + reranker + " | en>en | 0.950 | 0.833 | 1.000 | - |"])
        self.assertEqual(B.table([run_result("x-t1")]).splitlines()[2],
                         "| x-t1 | Apple M4, 16 GB | f2llm-v2-0.6b | en>en | 0.900 | 0.667 | 1.000 | - |")


class Weights(object):
    pass


class AutoWeights(object):
    pass


class First(object):
    pass


def first_module(**attrs):
    first = First()
    for name, value in attrs.items():
        setattr(first, name, value)
    return first


def shaped(first):
    """An embedder shaped as a SentenceTransformer whose first module is `first`."""
    return SimpleNamespace(model=[first])


def class_name(cls):
    return "%s.%s" % (cls.__module__, cls.__qualname__)


@unittest.skipUnless(B is not None, "scripts/ is only in a work tree")
class TestTheLoadedClass(unittest.TestCase):
    def test_the_first_modules_model(self):
        self.assertEqual(B.loaded_class(shaped(first_module(model=Weights()))), class_name(Weights))

    def test_the_first_modules_auto_model(self):
        self.assertEqual(B.loaded_class(shaped(first_module(auto_model=AutoWeights()))), class_name(AutoWeights))

    def test_model_before_auto_model(self):
        both = first_module(model=Weights(), auto_model=AutoWeights())
        self.assertEqual(B.loaded_class(shaped(both)), class_name(Weights))

    def test_a_first_module_with_neither_is_named_itself(self):
        self.assertEqual(B.loaded_class(shaped(first_module())), class_name(First))

    def test_an_embedder_without_a_model_is_named_itself(self):
        self.assertEqual(B.loaded_class(Weights()), class_name(Weights))


if __name__ == "__main__":
    unittest.main()
