"""test_s_unused_roles.py: the report and the re-derive gate's ranker on profiles that run fewer models.

    scripts/run-tests.sh test_s_unused_roles

- The real-use report keeps its three pairs in place (the PDF reads them by position). A pair needing a role
  the profile doesn't run is marked off with the role it lacks: with no challenger and no reranker (the small
  tier's default) all three are off, the verdicts say "no challenger configured" and "no reranker configured"
  instead of naming a model of None, and the text report says "not on this profile". With every role set,
  the pairs name the methods replay writes, as before; the legacy test profile's report is the control.
- The gate's ranker (replay.sample_ranker) answers [] on the exact tier, which runs no embedder, instead of
  raising while it works out the main model's tag; the same call on a tier with an embedder and nothing logged
  answers [] too.

Each profile runs in a child process with its own state home, since the models are chosen at import.

Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from _harness import SRC, require_temp_home   # noqa: E402

require_temp_home("test_s_unused_roles")

from hayfind import report as R   # noqa: E402

PY = "/usr/bin/python3"
OFF_CH, OFF_RR = "no challenger configured", "no reranker configured"

CHILD = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from hayfind import models as M, replay as RP, report as R, searchlog as L
out = {"keys": [R.MAIN, R.CHALLENGER, R.RERANK], "main": M.MAIN}
db = L.open_log()
try:
    rep = R.build(db, min_found=0)
finally:
    db.close()
out.update(pairs=rep["pairs"], verdicts=rep["verdicts"], text=R.render(rep))
try:
    out["ranked"] = RP.sample_ranker(wait_gpu=0)(None, {"file:a.md": ["File: a.md\nx"]})
except Exception as e:
    out["ranked"] = "%s: %s" % (type(e).__name__, e)
print(json.dumps(out))
"""


class Pairs(unittest.TestCase):
    def test_every_role_set_names_the_methods(self):
        m = R.method_names("e", "c", "r")
        self.assertEqual(R.pairs("e", "c", "r"), [("switch?", m["rr_ch"], m["rr_main"], None),
                                                  ("fast mode", m["vec_ch"], m["vec_main"], None),
                                                  ("keep the reranker?", m["rr_main"], m["vec_main"], None)])

    def test_no_challenger_and_no_reranker_mark_every_pair_off(self):
        self.assertEqual(R.pairs("e", None, None), [("switch?", None, None, OFF_CH),
                                                    ("fast mode", None, None, OFF_CH),
                                                    ("keep the reranker?", None, None, OFF_RR)])

    def test_a_challenger_without_a_reranker_keeps_fast_mode(self):
        self.assertEqual(R.pairs("e", "c", None), [("switch?", None, None, OFF_RR),
                                                   ("fast mode", "vec:c", "vec:e", None),
                                                   ("keep the reranker?", None, None, OFF_RR)])


class Profiles(unittest.TestCase):
    def setUp(self):
        self.base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-ur-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.base), True)
        self.home, self.state, self.gpu = self.base / "h", self.base / "s", self.base / "g"
        for d in (self.home, self.state, self.gpu):
            d.mkdir()

    def profile(self, tier):
        p = self.base / ("%s.json" % tier)
        p.write_text(json.dumps({"contract": "profile", "contract_version": 1, "tier": tier, "roots": []}),
                     encoding="utf-8")
        return p

    def run_child(self, profile):
        env = {k: os.environ[k] for k in ("PATH", "LANG", "TMPDIR") if k in os.environ}
        env.update(HOME=str(self.home), HAYFIND_HOME=str(self.state), HAYFIND_PROFILE=str(profile),
                   HAYFIND_GPU_DIR=str(self.gpu), HAYFIND_FAKE_MODELS="1", HAYFIND_NO_AUTODEPLOY="1",
                   HAYFIND_NO_LAUNCHD="1", HAYFIND_DRY_MAIL="1", PYTHONDONTWRITEBYTECODE="1",
                   HAYFIND_FAKE_MEMSIZE_GB="16")
        r = subprocess.run([PY, "-I", "-B", "-c", CHILD, str(SRC)], env=env, capture_output=True, text=True,
                           timeout=120)
        self.assertEqual(r.returncode, 0, r.stdout[-1500:] + r.stderr[-1500:])
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_small_tier_report_says_which_roles_are_off(self):
        out = self.run_child(self.profile("small"))
        self.assertTrue(out["keys"][0])
        self.assertEqual(out["keys"][1:], [None, None])
        self.assertEqual([(p["pair"], p["A"], p["B"], p.get("off")) for p in out["pairs"]],
                         [("switch?", None, None, OFF_CH), ("fast mode", None, None, OFF_CH),
                          ("keep the reranker?", None, None, OFF_RR)])
        self.assertEqual(out["verdicts"], ["switch the embedder: " + OFF_CH, "keep the reranker: " + OFF_RR])
        self.assertIn("switch?  not on this profile (%s)" % OFF_CH, out["text"])
        self.assertIn("keep the reranker?  not on this profile (%s)" % OFF_RR, out["text"])
        self.assertNotIn("None", out["text"])
        self.assertEqual(out["ranked"], [])                     # an embedder, nothing logged

    def test_exact_tier_ranker_answers_nothing(self):
        out = self.run_child(self.profile("exact"))
        self.assertIsNone(out["main"])
        self.assertEqual(out["ranked"], [])
        self.assertNotIn("None", out["text"])

    def test_control_every_role_set(self):
        given = os.environ.get("HAYFIND_PROFILE")
        if not given:
            self.skipTest("no test profile given")
        out = self.run_child(Path(given))
        self.assertTrue(all(out["keys"]), out["keys"])
        self.assertTrue(all(p.get("off") is None and p["A"] and p["B"] for p in out["pairs"]), out["pairs"])
        self.assertTrue(out["verdicts"][0].startswith("switch the embedder to %s: " % out["keys"][1]),
                        out["verdicts"])
        self.assertEqual(out["ranked"], [])


if __name__ == "__main__":
    unittest.main()
