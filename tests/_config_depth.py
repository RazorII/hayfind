"""_config_depth.py: a profile nested too deeply is not_json, never a raw RecursionError, on every interpreter.

test_s_config_depth (on /usr/bin/python3 3.9) and test_v_config_depth (on the venv's Python) run the same checks.
The parser, the step that names repeated keys and the merge with the defaults all recurse, and each runs out at a
different depth on 3.9 and 3.14 (from about 495 levels inside a reader's settings); a RecursionError leaving
config.loads() or config.load() would make `config check` print a traceback instead of exiting 3. So objects and
lists more than config.MAX_DEPTH (100) levels deep are not_json on both, and so is anything the parser itself
can't nest.

stdlib only.
"""
from __future__ import annotations

import os
import shutil
import tempfile

from hayfind import config as P

HEAD = '{"contract": "profile", "contract_version": 1, '
READER = '"readers": {"notes": {"opt": '      # three levels: the profile, readers, notes; opt is the fourth
SHAPES = {    # name -> (make(n), the levels around the n nested ones)
    "lists": (lambda n: "[" * n + "]" * n, 0),
    "objects": (lambda n: '{"a": ' * n + "1" + "}" * n, 0),
    "lists in a reader": (lambda n: HEAD + READER + "[" * n + "]" * n + "}}}", 3),
    "objects in a reader": (lambda n: HEAD + READER + '{"a": ' * n + "1" + "}" * n + "}}}", 3),
}
DEEPER = (101, 450, 495, 500, 600, 990, 995, 1000, 1500, 5000, 100000)


class DepthChecks(object):
    def outcome(self, text):
        try:
            P.loads(text)
            return "ok"
        except P.ProfileError as e:
            return e.code
        except RecursionError:
            self.fail("config.loads let a RecursionError out")

    def test_the_limit_is_one_hundred(self):
        self.assertEqual(P.MAX_DEPTH, 100)

    def test_up_to_the_limit_loads(self):
        self.assertEqual(self.outcome(SHAPES["lists"][0](P.MAX_DEPTH)), "not_object")
        self.assertEqual(self.outcome(SHAPES["objects"][0](P.MAX_DEPTH)), "wrong_contract")
        prof = P.loads(SHAPES["lists in a reader"][0](P.MAX_DEPTH - 3))
        self.assertIn("opt", prof.get("readers.notes"))
        self.assertEqual(self.outcome(SHAPES["objects in a reader"][0](P.MAX_DEPTH - 3)), "ok")

    def test_one_level_more_is_not_json(self):
        for name, (make, around) in sorted(SHAPES.items()):
            with self.subTest(shape=name):
                with self.assertRaises(P.ProfileError) as cm:
                    P.loads(make(P.MAX_DEPTH + 1 - around))
                self.assertEqual(cm.exception.code, "not_json")
                self.assertIn("nested too deeply", cm.exception.message)

    def test_every_deeper_profile_is_not_json(self):
        for name, (make, _) in sorted(SHAPES.items()):
            for n in DEEPER:
                with self.subTest(shape=name, depth=n):
                    self.assertEqual(self.outcome(make(n)), "not_json")

    def test_from_a_file_too(self):
        tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-cd-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, tmp, True)
        p = os.path.join(tmp, "p.json")
        for n in (P.MAX_DEPTH + 1, 100000):
            with self.subTest(depth=n):
                with open(p, "w") as f:
                    f.write(SHAPES["lists"][0](n))
                with self.assertRaises(P.ProfileError) as cm:
                    P.load(p, env={"HOME": tmp})
                self.assertEqual((cm.exception.code, cm.exception.path), ("not_json", p))
