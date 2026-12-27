"""test_v_error_text.py: no error in a log or an answer repeats a value of the index or of a query, in the venv. The
checks are in _error_text_checks.py; every text in them is invented.
"""
from __future__ import annotations

import unittest

from _harness import SRC as _SRC            # noqa: E402,F401  (puts the package on sys.path)
import _error_text_checks as K              # noqa: E402
import test_v_server as V                  # noqa: E402  (its temp tree: an index, a lock folder, stand-in models)


class TestErrorText(K.ErrorTextChecks, unittest.TestCase):
    pass


class TestLogs(K.LogChecks, unittest.TestCase):
    pass


class TestEmbed(V.Base):
    def test_a_chunk_that_isnt_utf8_stays_out_of_the_embed_steps_log(self):
        w = self.w
        w.standard()
        db = V.C.open_index()
        with db:
            db.execute("UPDATE chunks SET text=CAST(? AS TEXT) WHERE chunk_id=(SELECT min(chunk_id) FROM chunks)",
                       (b"periwinkle ledger " + bytes([255]),))
        db.close()
        code, err = w.embed("--model", "main", "--wait-gpu", "0.05")
        self.assertEqual(code, 1, err)
        self.assertNotIn("periwinkle", err)
        self.assertIn("in fetch_texts", err, "the traceback stays")
        self.assertIn("OperationalError: Could not decode to UTF-8 column 'text'\n", err)


class TestAnswer(K.AnswerChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
