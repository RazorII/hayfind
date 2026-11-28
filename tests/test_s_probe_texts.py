"""test_s_probe_texts.py: the load probes every model must pass (models.SANITY_Q, SANITY_D and RS_CASES) keep the
shapes sanity() and rsanity() read, pass on the fake models, and carry no raw non-ASCII text in the source, on the
system Python (3.9).

    scripts/run-tests.sh test_s_probe_texts

- the shapes: four questions and four documents, question i's answer being document i, and each reranker case a
  query with a relevant passage and a distractor, all of them non-empty text;
- Thai is among the probes' languages, for the embedders (a question and its document) and for the reranker (a
  query and both its passages);
- every non-ASCII character in the three assignments is written as an escape: the source, read as text, holds
  none raw on any of their lines, while the values hold some;
- the fake reranker passes rsanity(), and the fake embedder passes sanity() on any Python: sanity() itself runs on
  every embedder key, given the fake embedder's vectors computed without numpy (the same tokens, sha1 buckets and
  signs as FakeEmbedder, L2-normalised; the system Python has no numpy), and where numpy is there FakeEmbedder
  itself passes too, its raw vectors equal to the stdlib ones and its scores within rounding; both checks fail when
  the documents or the passages are swapped, so they can fail;
- each question shares at least two fake tokens with its own document and more than with any other document, which
  is what the fake embedder's bag of words ranks by, and each reranker query more with its relevant passage than
  with its distractor.

Only the fakes run here: the real models' check is a separate tool, run on the real weights before a change to
these texts merges. stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import ast
import hashlib
import math
import os
import sys
import unittest
from unittest import mock

from _harness import PKG, require_temp_home   # noqa: E402

require_temp_home("test_s_probe_texts")

from hayfind import models as M   # noqa: E402

try:
    import numpy  # noqa: F401
    HAVE_NUMPY = True
except ImportError:
    HAVE_NUMPY = False

PROBES = ("SANITY_Q", "SANITY_D", "RS_CASES")
THAI = (0x0E00, 0x0E7F)


def has_thai(s):
    return any(THAI[0] <= ord(c) <= THAI[1] for c in s)


def strings(value):
    """Every str inside a probe value (lists and tuples walked)."""
    if isinstance(value, str):
        return [value]
    out = []
    for v in value:
        out.extend(strings(v))
    return out


def probe_nodes():
    """{name: (first line, last line, value)} of the three assignments in models.py, read with ast."""
    text = (PKG / "models.py").read_text(encoding="utf-8")
    out = {}
    for node in ast.parse(text).body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                and node.targets[0].id in PROBES):
            out[node.targets[0].id] = (node.lineno, node.end_lineno, ast.literal_eval(node.value))
    return text.split("\n"), out


def shared(a, b):
    return len(set(M._fake_tokens(a)) & set(M._fake_tokens(b)))


class _Row(list):
    """A score matrix's row: argmax as numpy's (the first of equal maxima)."""

    def argmax(self):
        return max(range(len(self)), key=self.__getitem__)


class _Matrix:
    """The little of a numpy matrix that sanity() uses: @, .T, .shape, a row by index (with argmax), iteration."""

    def __init__(self, rows):
        self.rows = [list(r) for r in rows]

    @property
    def shape(self):
        return (len(self.rows), len(self.rows[0]) if self.rows else 0)

    @property
    def T(self):
        return _Matrix(zip(*self.rows))

    def __matmul__(self, other):
        cols = other.T.rows
        return _Matrix([[sum(a * b for a, b in zip(r, c)) for c in cols] for r in self.rows])

    def __getitem__(self, i):
        return _Row(self.rows[i])

    def __iter__(self):
        return iter(self.rows)


class StdlibEmbedder(M.FakeEmbedder):
    """FakeEmbedder without numpy: the same tokens, sha1 buckets and signs as its _vec, each vector L2-normalised as
    _normalise does, the matrices given as _Matrix. Its key, dim and token cap are FakeEmbedder's own."""

    def _vec(self, text):
        v = [0.0] * M.FAKE_DIM
        for t in M._fake_tokens(text):
            h = hashlib.sha1(t.encode("utf-8")).digest()
            for j in (0, 4):
                v[int.from_bytes(h[j:j + 3], "big") % M.FAKE_DIM] += 1.0 if h[j + 3] & 1 else -1.0
        return v

    def _encode(self, texts):
        self.calls += 1
        rows = []
        for t in texts:
            v = self._vec(t)
            n = math.sqrt(sum(x * x for x in v))
            rows.append([x / n for x in v] if n else v)
        return _Matrix(rows)

    def encode_queries(self, texts):
        return self._encode(list(texts))

    def encode_docs(self, texts, on_batch=None):
        return self._encode(list(texts))


class TestShapes(unittest.TestCase):

    def test_four_questions_each_with_its_document(self):
        self.assertEqual(len(M.SANITY_Q), 4)
        self.assertEqual(len(M.SANITY_D), 4)
        for s in M.SANITY_Q + M.SANITY_D:
            self.assertIsInstance(s, str)
            self.assertTrue(s.strip())

    def test_each_reranker_case_is_a_query_a_relevant_passage_and_a_distractor(self):
        self.assertGreaterEqual(len(M.RS_CASES), 2)
        for k, case in enumerate(M.RS_CASES):
            self.assertIsInstance(case, tuple, k)
            self.assertEqual(len(case), 2, k)
            q, passages = case
            self.assertIsInstance(passages, list, k)
            self.assertEqual(len(passages), 2, k)
            for s in (q,) + tuple(passages):
                self.assertIsInstance(s, str, k)
                self.assertTrue(s.strip(), k)
            self.assertNotEqual(passages[0], passages[1], k)

    def test_thai_is_among_the_languages(self):
        pairs = [i for i, (q, d) in enumerate(zip(M.SANITY_Q, M.SANITY_D)) if has_thai(q) and has_thai(d)]
        self.assertTrue(pairs, "no Thai question with a Thai document")
        cases = [k for k, (q, (good, bad)) in enumerate(M.RS_CASES)
                 if has_thai(q) and has_thai(good) and has_thai(bad)]
        self.assertTrue(cases, "no Thai reranker case")


class TestSource(unittest.TestCase):

    def test_every_non_ascii_character_is_written_as_an_escape(self):
        lines, nodes = probe_nodes()
        self.assertEqual(sorted(nodes), sorted(PROBES))
        for name, (first, last, _value) in sorted(nodes.items()):
            raw = [n for n in range(first, last + 1) if not lines[n - 1].isascii()]
            self.assertEqual(raw, [], "%s: raw non-ASCII on line(s) %s" % (name, raw))

    def test_the_escapes_are_there_to_check(self):
        _lines, nodes = probe_nodes()
        for name in PROBES:
            value = nodes[name][2]
            self.assertTrue(any(not s.isascii() for s in strings(value)), "%s holds no non-ASCII text" % name)

    def test_the_source_is_what_the_module_holds(self):
        _lines, nodes = probe_nodes()
        self.assertEqual(nodes["SANITY_Q"][2], M.SANITY_Q)
        self.assertEqual(nodes["SANITY_D"][2], M.SANITY_D)
        self.assertEqual(nodes["RS_CASES"][2], M.RS_CASES)


class TestFakes(unittest.TestCase):

    def test_each_question_shares_most_fake_tokens_with_its_own_document(self):
        for i, q in enumerate(M.SANITY_Q):
            counts = [shared(q, d) for d in M.SANITY_D]
            own = counts[i]
            others = max(c for j, c in enumerate(counts) if j != i)
            self.assertGreaterEqual(own, 2, "question %d shares %d token(s) with its document" % (i, own))
            self.assertGreater(own, others, "question %d: %s" % (i, counts))

    def test_each_reranker_query_shares_more_with_its_relevant_passage(self):
        for k, (q, (good, bad)) in enumerate(M.RS_CASES):
            self.assertGreater(shared(q, good), shared(q, bad), "case %d" % k)

    def test_the_fake_reranker_passes_rsanity(self):
        swapped = [(q, [bad, good]) for q, (good, bad) in M.RS_CASES]
        with mock.patch.dict(os.environ, {"HAYFIND_FAKE_MODELS": "1"}):
            self.assertTrue(M.RERANKERS)
            for key in sorted(M.RERANKERS):
                ok, rows = M.rsanity(M.FakeReranker(key))
                self.assertTrue(ok, (key, rows))
                self.assertEqual(len(rows), len(M.RS_CASES))
                with mock.patch.object(M, "RS_CASES", swapped):
                    self.assertFalse(M.rsanity(M.FakeReranker(key))[0], "%s: passes with the passages swapped" % key)
        self.assertNotIn("torch", sys.modules, "the fakes never import torch")

    def test_the_fake_embedder_passes_sanity(self):
        swapped = list(reversed(M.SANITY_D))
        with mock.patch.dict(os.environ, {"HAYFIND_FAKE_MODELS": "1"}):
            self.assertTrue(M.MODELS)
            for key in sorted(M.MODELS):
                ok, scores = M.sanity(StdlibEmbedder(key))
                self.assertTrue(ok, (key, scores))
                self.assertEqual(len(scores), len(M.SANITY_Q))
                with mock.patch.object(M, "SANITY_D", swapped):
                    self.assertFalse(M.sanity(StdlibEmbedder(key))[0], "%s: passes with the documents swapped" % key)
                if not HAVE_NUMPY:
                    continue
                fake = M.FakeEmbedder(key)
                for t in M.SANITY_Q + M.SANITY_D:
                    self.assertEqual([float(x) for x in fake._vec(t)], StdlibEmbedder(key)._vec(t), key)
                ok2, scores2 = M.sanity(fake)
                self.assertTrue(ok2, (key, scores2))
                for row, row2 in zip(scores, scores2):
                    for x, x2 in zip(row, row2):
                        self.assertAlmostEqual(x, x2, delta=0.0015, msg=key)
        self.assertNotIn("torch", sys.modules, "the fakes never import torch")


if __name__ == "__main__":
    unittest.main()
