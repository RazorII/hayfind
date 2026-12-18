"""test_s_scheduler_tiers.py: the scheduler with the package's own tier selection (docs/contracts.md 4.3, 4.4).

The scheduler's shared checks stand a stub in for hayfind.tiers; here the real one selects, from a profile and a
state home's vec/ folder:

- a recorded space of a bigger model than the profile's embedder is the main space, sets the heavy floor (its
  measured indexing peak plus the margin), and the profile's embedder is the new space a heavy tick builds after it;
- a stranger's default profile with nothing built is a first build, which waits for a heavy tick;
- a first build waits for the indexing peak of the embedder `profile set-tier` wrote for the Mac's memory
  (F2LLM-v2-0.6B under 12 GiB, voyage-4-nano from 12), and a profile that names F2LLM-v2-0.6B keeps that peak on
  any memory;
- tier 0 loads nothing and needs only the margin free;
- why a light tick embeds with `--model main` and never a model's key: when the new space shares main's key (the
  same embedder in another dtype), embed resolves the key to the new space, `main` to the recorded one and `next`
  to the new one, while the scheduler names that key as both main and next.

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

from _harness import LIBEXEC, SRC, require_temp_home

os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
require_temp_home("test_s_scheduler_tiers")

from hayfind import config               # noqa: E402
from hayfind import scheduler as SC      # noqa: E402
from hayfind import tiers                # noqa: E402

PY = "/usr/bin/python3"
SMALL = "f2llm-v2-0.6b"
VOYAGE = "voyage-4-nano"                 # tier small's embedder from 12 GiB; SMALL's below
LARGE = "nemotron3-8b"

# embed's own resolution of a run's --model, with the rows' real locks (nothing is loaded): a space of SMALL
# recorded in float16 while the profile asks for bfloat16, so the new space shares main's key.
RUN_KEYS = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from hayfind import common as C, tiers as T, models as M, embed as E
M.fake_models = lambda: False
vec = C.P.vec_dir
vec.mkdir(parents=True, exist_ok=True)
key = sys.argv[2]
lock = M.lock_for(key, "float16")
l8 = T.lock8_of(lock)
f = vec / ("%s-%s" % (key, l8))
f.mkdir()
(f / "vec.db").write_bytes(b"x")
(f / "model.json").write_text(json.dumps(dict(lock, key=key, built="x")))
(f / "coverage.json").write_text(json.dumps({"key": key, "lock8": l8, "covered": 9, "missing": 0}))
T.write_record(vec, key, "float16", l8, f.name, "x")
M.refresh()
names = lambda ks: [M.vec_folder(k).name for k in ks]
print(json.dumps({"recorded": f.name, "main": names(E._run_keys("main")), "next": names(E._run_keys("next")),
                  "key": names(E._run_keys(key))}))
"""


class TestTheRealSelection(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-st-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.tmp), True)
        self.home, self.state, self.gdir = self.tmp / "home", self.tmp / "state", self.tmp / "gpu"
        for d in (self.home, self.state, self.gdir):
            d.mkdir(mode=0o700)
        self.prof = self.tmp / "profile.json"

    def env(self, **kw):
        e = {"HOME": str(self.home), "HAYFIND_HOME": str(self.state), "PATH": "/usr/bin:/bin",
             "HAYFIND_FAKE_MODELS": "1", "HAYFIND_GPU_DIR": str(self.gdir), "HAYFIND_PROFILE": str(self.prof),
             "HAYFIND_FAKE_IDLE": "3600", "HAYFIND_FAKE_BATTERY": "0", "HAYFIND_FAKE_THERMAL": "nominal",
             "HAYFIND_FAKE_PRESSURE": "normal", "HAYFIND_FAKE_FREE_GIB": "40", "HAYFIND_FAKE_SEARCH": "0",
             "HAYFIND_NO_AUTODEPLOY": "1", "HAYFIND_FAKE_MEMSIZE_GB": "16"}   # no fake peak: tiers' own
        e.update({k: str(v) for k, v in kw.items()})
        return e

    def profile(self, **over):
        data = {"contract": "profile", "contract_version": 1}
        data.update(over)
        self.prof.write_text(json.dumps(data))

    def tick(self, **env):
        e = self.env(**env)
        eff = config.effective(config.load(env=e), env=e)
        return SC.tick(eff, SC.Probes(e), e)

    def record(self, key, dtype, lock8="0123abcd"):
        vec = self.state / "vec"
        d = vec / ("%s-%s" % (key, lock8))
        d.mkdir(parents=True)
        (d / "vec.db").write_bytes(b"x")
        (d / "coverage.json").write_text(json.dumps({"key": key, "lock8": lock8, "covered": 9, "missing": 0}))
        tiers.write_record(vec, key, dtype, lock8, d.name, "x")

    def test_a_recorded_bigger_space_sets_the_floor_and_the_new_space_waits_for_heavy(self):
        self.profile(tier="small", models={"embedder": SMALL})
        self.record(LARGE, "bfloat16")
        res = self.tick(HAYFIND_FAKE_FREE_GIB="10")
        self.assertEqual((res["state"], res["reason"], res["main_model"], res["next_model"], res["first_build"]),
                         ("light", "memory", LARGE, SMALL, 0))
        self.assertEqual(res["plan"]["heavy_keys"], [LARGE, SMALL])
        self.assertAlmostEqual(res["readings"]["floor_gib"], tiers.index_peak_gib(LARGE) + SC.HEAVY_MARGIN_GIB)
        self.assertIn("next %s (heavy ticks only)" % SMALL, res["detail"])
        res = self.tick(HAYFIND_FAKE_FREE_GIB="29")
        self.assertEqual((res["state"], res["main_model"], res["next_model"]), ("heavy", LARGE, SMALL))

    def test_a_strangers_first_build_waits_for_a_heavy_tick(self):
        self.profile()
        res = self.tick()
        self.assertEqual((res["state"], res["main_model"], res["next_model"], res["first_build"]),
                         ("heavy", SMALL, SC.NO_MODEL, 1))
        self.assertAlmostEqual(res["readings"]["floor_gib"], tiers.index_peak_gib(SMALL) + SC.HEAVY_MARGIN_GIB)
        res = self.tick(HAYFIND_FAKE_IDLE="5")
        self.assertEqual((res["state"], res["first_build"]), ("light", 1))

    def set_tier(self, word, gib):
        """`hayfind profile set-tier WORD` without --embedder, as the CLI runs it, on a Mac with `gib` GiB: the
        embedder it wrote."""
        r = subprocess.run([PY, "-I", "-B", str(LIBEXEC / "hayfind"), "profile", "set-tier", word, "--json"],
                           env=self.env(HAYFIND_FAKE_MEMSIZE_GB=gib, HAYFIND_NO_LAUNCHD="1", LANG="en_US.UTF-8",
                                        PYTHONDONTWRITEBYTECODE="1"),
                           capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        return json.loads(self.prof.read_text())["models"]["embedder"]

    def test_a_first_build_waits_for_the_peak_of_the_embedder_the_memory_gave(self):
        small, voyage = tiers.index_peak_gib(SMALL), tiers.index_peak_gib(VOYAGE)
        self.assertGreater(voyage, small, "the two floors differ, so the test tells them apart")
        between = (small + voyage) / 2 + SC.HEAVY_MARGIN_GIB       # free enough for one, not the other
        for gib, word, want in (("8", "auto", SMALL), ("8", "small", SMALL), ("11.99", "small", SMALL),
                                ("12", "small", VOYAGE), ("16", "auto", VOYAGE), ("16", "small", VOYAGE),
                                ("23.99", "auto", VOYAGE)):
            with self.subTest(gib=gib, word=word):
                shutil.rmtree(str(self.state))
                self.state.mkdir(mode=0o700)
                self.profile()
                self.assertEqual(self.set_tier(word, gib), want)
                res = self.tick(HAYFIND_FAKE_MEMSIZE_GB=gib)
                self.assertEqual((res["state"], res["main_model"], res["next_model"], res["first_build"]),
                                 ("heavy", want, SC.NO_MODEL, 1))
                self.assertAlmostEqual(res["readings"]["floor_gib"], tiers.index_peak_gib(want) + SC.HEAVY_MARGIN_GIB)
                self.assertTrue(res["readings"]["floor_note"].startswith(want + " "), res["readings"]["floor_note"])
                res = self.tick(HAYFIND_FAKE_MEMSIZE_GB=gib, HAYFIND_FAKE_FREE_GIB=between)
                self.assertEqual(res["state"], "heavy" if want == SMALL else "light")
                if want == VOYAGE:
                    self.assertEqual(res["reason"], "memory")

    def test_a_profile_that_names_its_embedder_keeps_its_peak_on_any_memory(self):
        self.profile(tier="small", models={"embedder": SMALL})
        before = self.prof.read_bytes()
        for gib in ("8", "12", "16", "23.99", "64"):
            with self.subTest(gib=gib):
                res = self.tick(HAYFIND_FAKE_MEMSIZE_GB=gib)
                self.assertEqual((res["state"], res["main_model"], res["next_model"], res["first_build"]),
                                 ("heavy", SMALL, SC.NO_MODEL, 1))
                self.assertAlmostEqual(res["readings"]["floor_gib"], tiers.index_peak_gib(SMALL) + SC.HEAVY_MARGIN_GIB)
        self.assertEqual(self.prof.read_bytes(), before, "the tick reads the profile, never writes it")

    def test_tier_zero_loads_nothing(self):
        self.profile(tier="exact")
        res = self.tick()
        self.assertEqual((res["state"], res["main_model"], res["next_model"], res["first_build"]),
                         ("heavy", SC.NO_MODEL, SC.NO_MODEL, 0))
        self.assertEqual(res["readings"]["floor_gib"], SC.HEAVY_MARGIN_GIB)

    def test_a_new_space_of_mains_key_is_named_by_main_and_next_never_by_the_key(self):
        self.profile(tier="small", models={"embedder": SMALL, "dtype": "bfloat16"})
        r = subprocess.run([PY, "-I", "-B", "-c", RUN_KEYS, str(SRC), SMALL], env=self.env(), capture_output=True,
                           text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        out = json.loads(r.stdout)
        self.assertEqual(out["main"], [out["recorded"]], "--model main: the recorded space alone")
        self.assertEqual(len(out["next"]), 1)
        self.assertNotEqual(out["next"], out["main"], "--model next: the new space beside it")
        self.assertEqual(out["key"], out["next"], "a model's key resolves to the new space")
        res = self.tick()
        self.assertEqual((res["main_model"], res["next_model"], res["first_build"]), (SMALL, SMALL, 0))


class TestThePolicyName(unittest.TestCase):
    """The profile takes only the policies the scheduler knows; the scheduler's own defer for an unknown name stays
    for a profile read before this check."""

    def test_the_profile_knows_the_schedulers_policies(self):
        self.assertEqual(config.POLICIES, SC.POLICIES)
        self.assertEqual(config.SCHEMA["schedule.policy"].enum, SC.POLICIES)

    def test_an_unknown_policy_is_refused_when_the_profile_loads(self):
        tmp = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-sp-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(tmp), True)
        prof = tmp / "profile.json"
        env = {"HOME": str(tmp), "HAYFIND_PROFILE": str(prof)}
        for name in SC.POLICIES:
            prof.write_text(json.dumps({"contract": "profile", "contract_version": 1, "schedule": {"policy": name}}))
            self.assertEqual(config.effective(config.load(env=env), env=env)["schedule.policy"], name)
        prof.write_text(json.dumps({"contract": "profile", "contract_version": 1, "schedule": {"policy": "sometimes"}}))
        with self.assertRaises(config.ProfileError) as cm:
            config.load(env=env)
        self.assertIn("schedule.policy", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
