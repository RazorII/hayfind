"""test_s_freshness_models.py: the freshness check looks at the weights of the models the profile runs, and no
others, on the system Python (3.9).

    scripts/run-tests.sh test_s_freshness_models

- the exact tier (no model) gets no weight alert, in the daily run and in the index job's health step;
- otherwise the check reads models.embedder, .challenger and .reranker, and the space the index searches now (the
  key vec/main.json records): only those pins are looked for, so a small tier never hears about the large
  tier's models; a model key the table doesn't know is named;
- the script's table of pins ("key repo revision") matches models.py's MODELS and RERANKERS (read with ast) row
  for row, and has every row models.py has.

Each case copies the package into a temp tree and runs its freshness_check.sh with a temp HOME, state folder
and model cache, under the fake-model hooks and dry mail. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from _harness import LIBEXEC, PKG, require_temp_home   # noqa: E402

require_temp_home("test_s_freshness_models")

WEIGHTS = "PROBLEM: model weights missing"


def pins_table():
    """The script's PINS: {key: (repo, revision)}."""
    text = (LIBEXEC / "freshness_check.sh").read_text(encoding="utf-8")
    block = text.split('\nPINS="', 1)[1].split('"', 1)[0]
    out = {}
    for line in block.splitlines():
        key, repo, rev = line.split()
        out[key] = (repo, rev)
    return out


def models_rows():
    """models.py's MODELS and RERANKERS rows: {key: (id, rev)}, read with ast (nothing is imported)."""
    tree = ast.parse((PKG / "models.py").read_text(encoding="utf-8"))
    out = {}
    for node in tree.body:
        if not (isinstance(node, ast.Assign) and isinstance(node.value, ast.Dict)
                and any(isinstance(t, ast.Name) and t.id in ("MODELS", "RERANKERS") for t in node.targets)):
            continue
        for k, v in zip(node.value.keys, node.value.values):
            if isinstance(k, ast.Constant) and isinstance(v, ast.Call):
                kw = {x.arg: x.value for x in v.keywords}
                if isinstance(kw.get("id"), ast.Constant) and isinstance(kw.get("rev"), ast.Constant):
                    out[k.value] = (kw["id"].value, kw["rev"].value)
    return out


class Tree(object):
    def __init__(self, case):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="hf-fm-", dir="/tmp"))
        case.addCleanup(shutil.rmtree, self.root, True)
        self.home = os.path.join(self.root, "h")
        self.state = os.path.join(self.root, "st")
        self.hf = os.path.join(self.root, "hf")
        for d in (self.home, self.state, self.hf):
            os.mkdir(d, 0o700)
        self.pkg = os.path.join(self.root, "src", "hayfind")
        shutil.copytree(str(PKG), self.pkg, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store"))
        self.prof = os.path.join(self.root, "profile.json")

    def profile(self, **data):
        d = {"contract": "profile", "contract_version": 1, "notify": {"backend": "none"}}
        d.update(data)
        with open(self.prof, "w") as f:
            json.dump(d, f)

    def snapshot(self, key, weights="weights"):
        repo, rev = pins_table()[key]
        d = os.path.join(self.hf, "hub", "models--%s--%s" % tuple(repo.split("/")), "snapshots", rev)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "config.json"), "w") as f:
            f.write("{}")
        with open(os.path.join(d, "model.safetensors"), "w") as f:
            f.write(weights)

    def run(self, *args):
        env = {"HOME": self.home, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
               "HAYFIND_HOME": self.state, "HAYFIND_PROFILE": self.prof, "HAYFIND_FAKE_MODELS": "1",
               "HAYFIND_DRY_MAIL": "1", "HF_HOME": self.hf, "PYTHONDONTWRITEBYTECODE": "1"}
        r = subprocess.run(["/bin/bash", os.path.join(self.pkg, "libexec", "freshness_check.sh")] + list(args),
                           env=env, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        return r, [l for l in r.stdout.splitlines() if l.startswith(WEIGHTS)]


class TestWhichWeights(unittest.TestCase):
    def test_the_exact_tier_gets_no_weight_alert(self):
        t = Tree(self)
        t.profile(tier="exact", models={"embedder": None, "reranker": None})
        for mode in ([], ["--job"]):
            with self.subTest(mode=mode):
                r, weights = t.run(*mode)
                self.assertEqual(weights, [], r.stdout + r.stderr)
        t.profile(tier="exact", models={"embedder": "nemotron3-8b", "reranker": "nemotron35-rerank-8b"})
        self.assertEqual(t.run()[1], [])                                  # the exact tier runs no model at all

    def test_a_small_tier_checks_only_its_embedder(self):
        t = Tree(self)
        t.profile(tier="small", models={"embedder": "f2llm-v2-0.6b", "reranker": None})
        t.snapshot("f2llm-v2-0.6b")
        for mode in ([], ["--job"]):
            with self.subTest(mode=mode):
                r, weights = t.run(*mode)
                self.assertEqual(weights, [], r.stdout + r.stderr)
        t.snapshot("f2llm-v2-0.6b", weights="")                          # an empty weight file
        r, weights = t.run("--job")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(len(weights), 1, r.stdout)
        repo, rev = pins_table()["f2llm-v2-0.6b"]
        self.assertIn("%s@%s" % (repo, rev[:8]), weights[0])
        for other in ("nemotron3-8b", "f2llm-v2-4b", "nemotron35-rerank-8b"):
            self.assertNotIn(pins_table()[other][0] + "@", weights[0])

    def test_every_model_the_profile_names_is_checked(self):
        t = Tree(self)
        t.profile(tier="large", models={"embedder": "nemotron3-8b", "challenger": "f2llm-v2-4b",
                                        "reranker": "nemotron35-rerank-8b"})
        r, weights = t.run()
        self.assertEqual(r.returncode, 1)
        self.assertEqual(len(weights), 1, r.stdout)
        for key in ("nemotron3-8b", "f2llm-v2-4b", "nemotron35-rerank-8b"):
            self.assertIn(pins_table()[key][0] + "@", weights[0])
        self.assertNotIn(pins_table()["f2llm-v2-0.6b"][0] + "@", weights[0])
        for key in ("nemotron3-8b", "f2llm-v2-4b", "nemotron35-rerank-8b"):
            t.snapshot(key)
        self.assertEqual(t.run()[1], [])

    def test_the_space_the_index_searches_now_is_checked_too(self):
        t = Tree(self)
        t.profile(tier="small", models={"embedder": "f2llm-v2-0.6b", "reranker": None})
        t.snapshot("f2llm-v2-0.6b")
        os.makedirs(os.path.join(t.state, "vec"))
        with open(os.path.join(t.state, "vec", "main.json"), "w") as f:
            json.dump({"key": "f2llm-v2-4b", "dtype": "bfloat16", "lock8": "0" * 8, "folder": "x"}, f)
        r, weights = t.run()
        self.assertEqual(len(weights), 1, r.stdout)
        self.assertIn(pins_table()["f2llm-v2-4b"][0] + "@", weights[0])
        self.assertNotIn(pins_table()["f2llm-v2-0.6b"][0] + "@", weights[0])

    def test_a_model_the_table_doesnt_know_is_named(self):
        t = Tree(self)
        t.profile(tier="small", models={"embedder": "no-such-model", "reranker": None})
        r, weights = t.run()
        self.assertEqual(len(weights), 1, r.stdout)
        self.assertIn("no-such-model(no pinned revision known here)", weights[0])


class TestTable(unittest.TestCase):
    def test_the_table_matches_models_py(self):
        table, rows = pins_table(), models_rows()
        self.assertGreaterEqual(len(rows), 3, rows)
        for key, row in sorted(rows.items()):
            self.assertIn(key, table, "models.py has %s, the freshness check's table doesn't" % key)
            self.assertEqual(table[key], row, key)
        self.assertEqual(len(set(table)), len(table))


if __name__ == "__main__":
    unittest.main()
