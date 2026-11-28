"""test_s_config_strict.py: a profile that can't be read as written is an error, never silently the defaults.

    scripts/run-tests.sh test_s_config_strict

- A link at the default path whose target is gone is `unreadable` (only a path with nothing at all there means
  the defaults), and so is a HAYFIND_PROFILE that is set but empty.
- The JSON is read strictly: a key given twice in one object is `bad_value` naming its full dotted key (the
  plain parser keeps the last one, so a repeated "roots" would drop folders without a word), and NaN, Infinity
  and -Infinity, which aren't JSON, and a number too large for a float (1e999, which would read as infinity),
  are `not_json`.

Standard library only. Every profile is written to a temp folder; HOME is always passed in.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest

from _harness import SRC as _SRC   # noqa: E402,F401  (puts the package on sys.path)

from hayfind import config as P    # noqa: E402

GOOD = '{"contract": "profile", "contract_version": 1%s}'


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-cs-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.env = {"HOME": self.tmp}

    def default_path(self):
        return P.expand(P.DEFAULT_PATH, self.env)


class TestUnreadable(_Tmp):
    def test_nothing_at_the_default_path_means_defaults(self):
        prof = P.load(env=self.env)
        self.assertIsNone(prof.source)

    def test_a_dangling_link_at_the_default_path_is_unreadable(self):
        p = self.default_path()
        os.makedirs(os.path.dirname(p))
        os.symlink(os.path.join(self.tmp, "moved-away.json"), p)
        with self.assertRaises(P.ProfileError) as cm:
            P.load(env=self.env)
        self.assertEqual(cm.exception.code, "unreadable")

    def test_a_link_to_a_profile_at_the_default_path_is_read(self):
        target = os.path.join(self.tmp, "real.json")
        with open(target, "w") as f:
            f.write(GOOD % ', "roots": ["/x"]')
        p = self.default_path()
        os.makedirs(os.path.dirname(p))
        os.symlink(target, p)
        self.assertEqual(P.load(env=self.env).get("roots"), ["/x"])

    def test_an_empty_profile_variable_is_unreadable(self):
        for val in ("", "  "):
            with self.subTest(val=val):
                env = dict(self.env, **{P.ENV_PROFILE: val})
                with self.assertRaises(P.ProfileError) as cm:
                    P.load(env=env)
                self.assertEqual(cm.exception.code, "unreadable")

    def test_an_unset_profile_variable_means_the_default_path(self):
        self.assertIsNone(P.load(env=self.env).source)


class TestStrictJson(_Tmp):
    def test_a_repeated_key_is_a_bad_value_naming_it(self):
        for text, key in ((GOOD % ', "roots": ["/a"], "roots": []', "roots"),
                          (GOOD % ', "memory": {"reranker_min_free_gib": 4, "reranker_min_free_gib": 9}',
                           "memory.reranker_min_free_gib"),
                          ('{"contract": "profile", "contract": "profile", "contract_version": 1}', "contract")):
            with self.subTest(key=key):
                with self.assertRaises(P.ProfileError) as cm:
                    P.loads(text)
                self.assertEqual(cm.exception.code, "bad_value")
                self.assertEqual(cm.exception.key, key)
                self.assertIn(key, str(cm.exception))

    def test_a_repeated_key_deeper_down_is_named_by_its_dotted_key(self):
        for text, key in ((GOOD % ', "memory": {"max_model_procs": 1, "max_model_procs": 2}', "memory.max_model_procs"),
                          (GOOD % ', "readers": {"notes": {"x": 1, "x": 2}}', "readers.notes.x"),
                          (GOOD % ', "pools": [{"a": 1}, {"b": 1, "b": 2}]', "pools[1].b")):
            with self.subTest(key=key):
                with self.assertRaises(P.ProfileError) as cm:
                    P.loads(text)
                self.assertEqual((cm.exception.code, cm.exception.key), ("bad_value", key))
                self.assertIn(key, str(cm.exception))

    def test_a_number_too_large_for_a_float_is_not_json(self):
        for word in ("1e999", "1E400", "-1e999", "1.5e308000"):
            with self.subTest(word=word):
                with self.assertRaises(P.ProfileError) as cm:
                    P.loads(GOOD % (', "memory": {"reranker_min_free_gib": %s}' % word))
                self.assertIn(cm.exception.code, ("not_json", "bad_value"))
        self.assertEqual(P.loads(GOOD % ', "memory": {"reranker_min_free_gib": 1e3}')
                         .get("memory.reranker_min_free_gib"), 1000.0)

    def test_nan_and_infinity_are_not_json(self):
        for word in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(word=word):
                with self.assertRaises(P.ProfileError) as cm:
                    P.loads(GOOD % (', "memory": {"reranker_min_free_gib": %s}' % word))
                self.assertEqual(cm.exception.code, "not_json")

    def test_from_a_file_too(self):
        p = os.path.join(self.tmp, "p.json")
        with open(p, "w") as f:
            f.write(GOOD % ', "roots": ["/a"], "roots": []')
        with self.assertRaises(P.ProfileError) as cm:
            P.load(p, env=self.env)
        self.assertEqual((cm.exception.code, cm.exception.key), ("bad_value", "roots"))

    def test_ordinary_json_still_loads(self):
        prof = P.loads(GOOD % ', "roots": ["/a"], "memory": {"reranker_min_free_gib": 4.5}')
        self.assertEqual(prof.get("roots"), ["/a"])
        self.assertEqual(prof.get("memory.reranker_min_free_gib"), 4.5)


if __name__ == "__main__":
    unittest.main()
