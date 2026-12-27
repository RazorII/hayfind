"""test_s_fit.py: does this model fit this Mac? (fit.py, `models check`, set-tier's and set-reranker's refusals)

    scripts/run-tests.sh test_s_fit

- The verdict, from tiers.json's peaks and the scheduler's own floor against all of the Mac's memory: the default of
  an 8, 12 and 24 GB Mac is tight, that of a 16 and a 48 GB one fits (48 GB by one point, in binary gigabytes), and
  exactly 60 % still fits. F2LLM-v2-4B won't run on 16 GB. Moving the scheduler's margin moves the verdict: there is
  one number. No verdict without a model, for one that wasn't measured and when the memory can't be read. The memory
  free now never changes it. The default models are those of 0.1.6, tight or not.
- The words: nothing for a model that fits while its memory is free; both numbers and what happens when it's tight,
  with one second sentence per schedule; a refusal names the model that fits, and never says so of a tight one.
- `models check`, through cli.main: offered in --help, every model, and the profile's own sentences, each
  said once. It writes nothing, also when the profile names a model that won't run.
- set-tier refuses a model that won't run, --dry-run too, and writes nothing; it writes a tight one and says what that
  means; a profile that runs the model already is left alone, and coming back from the exact tier counts as starting
  it. set-reranker refuses a reranker whose own floor is above the Mac's memory.

Runs in this process on made-up memory sizes and a temp profile: no model, no download, no GPU. Standard library only;
runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_s_fit")
os.environ["HAYFIND_FAKE_MODELS"] = "1"

from hayfind import cli                  # noqa: E402
from hayfind import cmd_tier as CT       # noqa: E402
from hayfind import config               # noqa: E402
from hayfind import fit                  # noqa: E402
from hayfind import scheduler            # noqa: E402
from hayfind import tiers                # noqa: E402

GIB = 2 ** 30
F06, NANO, F4, NEMO = "f2llm-v2-0.6b", "voyage-4-nano", "f2llm-v2-4b", "nemotron3-8b"
RERANK = "nemotron35-rerank-8b"
FLOOR_8 = ("hayfind starts the first index only while about 7.2 GB of this Mac's 8 GB is free. Quit the apps you don't "
           "need before you leave the Mac, or choose exact search only.")
TIGHT_8 = ("F2LLM-v2-0.6B takes about 3.2 GB while it indexes, and this Mac has 8 GB. It runs, but while it does, most "
           "of the memory is in use and other apps can slow down.")
REFUSED_16 = ("F2LLM-v2-4B needs about 13 GB while it indexes, and this Mac has 16 GB. hayfind would never start "
              "indexing with it. voyage-4-nano fits this Mac.")


def check(model, gib, free=None):
    return fit.check(model, gib * GIB, free)


def profile(tier, embedder=None, **more):
    data = {"contract": "profile", "contract_version": 1, "tier": tier}
    if embedder:
        data["models"] = {"embedder": embedder}
    for k, v in more.items():
        data.setdefault(k, {}).update(v)
    return data

# ====================================================================== the verdict


class TestVerdict(unittest.TestCase):
    def test_the_default_of_each_mac(self):
        for gib, model, floor, verdict in ((8, F06, 7.2, "tight"), (12, NANO, 7.8, "tight"), (16, NANO, 7.8, "fits"),
                                           (24, F4, 16.7, "tight"), (48, NEMO, 28.3, "fits"), (64, NEMO, 28.3, "fits")):
            with self.subTest(gib=gib):
                f = fit.default(gib * GIB)
                self.assertEqual((f.model, f.verdict, f.why, f.total_gib), (model, verdict, None, gib))
                self.assertAlmostEqual(f.floor_gib, floor)
                self.assertAlmostEqual(f.floor_gib - f.peak_gib, scheduler.HEAVY_MARGIN_GIB)

    def test_a_model_chosen_by_hand(self):
        for model, gib, verdict in ((F4, 16, "won't run"), (NEMO, 16, "won't run"), (NEMO, 24, "won't run"),
                                    (NEMO, 32, "tight"), (NANO, 8, "tight"), (F06, 4, "won't run")):
            with self.subTest(model=model, gib=gib):
                self.assertEqual(check(model, gib).verdict, verdict)

    def test_exactly_sixty_percent_fits_and_exactly_all_of_it_runs(self):
        self.assertEqual(check(F06, 12).verdict, "fits", "7.2 of 12, whatever a float's last bit says")
        with mock.patch.object(tiers, "index_peak_gib", return_value=3.3):
            self.assertEqual(check(F06, 12).verdict, "tight")
        with mock.patch.object(tiers, "index_peak_gib", return_value=4.0):
            self.assertEqual(check(F06, 8).verdict, "tight")
        with mock.patch.object(tiers, "index_peak_gib", return_value=4.1):
            self.assertEqual(check(F06, 8).verdict, "won't run")

    def test_the_margin_is_the_schedulers(self):
        self.assertEqual(check(NANO, 16).verdict, "fits")
        for margin, verdict in ((6.0, "tight"), (13.0, "won't run")):
            with mock.patch.object(scheduler, "HEAVY_MARGIN_GIB", margin):
                f = check(NANO, 16)
                self.assertEqual((f.verdict, f.floor_gib), (verdict, 3.8 + margin))

    def test_no_verdict(self):
        for f, why in ((check(None, 16), "no model"), (check("mine", 16), "not measured"),
                       (check(RERANK, 64), "not measured"), (fit.check(NANO, None), "memory unknown"),
                       (fit.check(NANO, 0), "memory unknown"), (fit.default(None), "no model")):
            with self.subTest(why=why, model=f.model):
                self.assertEqual((f.verdict, f.why, fit.sentences(f)), (None, why, []))
                self.assertFalse(f.say_floor)
        with mock.patch.object(tiers, "index_peak_gib", return_value=None):
            self.assertEqual(check(NANO, 64).why, "not measured", "a known model without a measured peak")

    def test_the_memory_free_now_is_apart(self):
        for free, waiting, say in ((None, None, False), (7.7, True, True), (7.8, False, False), (0, True, True)):
            f = check(NANO, 16, free)
            self.assertEqual((f.verdict, f.waiting, f.say_floor), ("fits", waiting, say), free)
        self.assertEqual([(f.verdict, f.waiting, f.say_floor) for f in (check(F4, 24, 20), check(F4, 16, 1))],
                         [("tight", False, True), ("won't run", True, False)])

    def test_the_defaults_are_those_of_016(self):
        self.assertEqual([tiers.pick(g * GIB)["embedder"] for g in (4, 8, 11.99, 12, 16, 23.99, 24, 47.99, 48)],
                         [F06, F06, F06, NANO, NANO, NANO, F4, F4, NEMO])

    def test_a_rerankers_own_floor(self):
        for gib, verdict in ((16, "won't run"), (24, "tight"), (36, "tight"), (48, "fits")):
            self.assertEqual(fit.reranker(RERANK, 24, gib * GIB).verdict, verdict, gib)
        self.assertIsNone(fit.reranker(None, None, 64 * GIB).verdict)
        self.assertIsNone(fit.reranker(RERANK, 24, None).verdict)

    def test_which_second_sentence(self):
        def when(sched, **kw):
            return fit.when(config.loads(json.dumps(profile("small", schedule=sched))), **kw)
        self.assertEqual([when({}), when({"big": "night", "new": "now"}), when({"big": "never", "new": "now"}),
                          when({"policy": "off"}), when({"policy": "idle"}), when({"big": "night"}, build_now=True)],
                         ["idle", "night", None, None, "idle", "now"])

# ====================================================================== the words


class TestSentences(unittest.TestCase):
    def test_nothing_for_a_model_that_fits(self):
        for f in (check(NANO, 16), check(NANO, 16, 9), check(NEMO, 48), check(NEMO, 48, 28.3)):
            self.assertEqual(fit.sentences(f), [])
            self.assertEqual(fit.sentences(f, when="idle"), [])

    def test_tight_says_both_numbers(self):
        self.assertEqual(fit.sentences(check(F06, 8)), [FLOOR_8, TIGHT_8])
        self.assertEqual(fit.sentences(check(F06, 8, 7.9)), [FLOOR_8, TIGHT_8], "also while enough is free")
        for model, gib, floor in ((NANO, 12, "7.8"), (F4, 24, "16.7")):
            first = fit.sentences(check(model, gib))[0]
            self.assertIn("about %s GB of this Mac's %d GB is free" % (floor, gib), first)

    def test_a_model_that_fits_waits_for_memory(self):
        self.assertEqual(fit.sentences(check(NANO, 16, 3.1)),
                         [FLOOR_8.replace("7.2", "7.8").replace("Mac's 8 GB", "Mac's 16 GB")])

    def test_one_second_sentence_for_each_schedule(self):
        f = check(F06, 8)
        for when, want in (
                ("idle", "hayfind does the first index only while you're away and the Mac is on power."),
                ("night", "hayfind does the first index only from 22:30 to 06:00. If you use the Mac then, you'll "
                          "notice it."),
                ("now", "The first index runs while you use the Mac, so you'll notice it until it's done.")):
            self.assertEqual(fit.sentences(f, when, night="22:30-06:00"), [FLOOR_8, TIGHT_8, want])

    def test_a_refusal_names_the_model_that_fits(self):
        self.assertEqual(fit.sentences(check(F4, 16)), [REFUSED_16])
        self.assertEqual(fit.sentences(check(NEMO, 16)), [
            "Nemotron-3-Embed-8B needs about 24 GB while it indexes, and this Mac has 16 GB. hayfind would never start "
            "indexing with it. voyage-4-nano fits this Mac."])

    def test_a_refusal_never_says_fits_of_a_tight_default(self):
        said = fit.sentences(check(F4, 8))
        self.assertEqual(said, [REFUSED_16.replace("16 GB", "8 GB").replace("voyage-4-nano fits this Mac.", TIGHT_8)])
        self.assertTrue(fit.sentences(check(F06, 4))[0].endswith("start indexing with it."), "nothing runs there")

# ====================================================================== the commands


class Commands(unittest.TestCase):
    def setUp(self):
        self.base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-fit-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(self.base), True)
        self.path = self.base / "profile.json"
        env = mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(self.path), "HAYFIND_HOME": str(self.base / "state"),
                                           "HAYFIND_FAKE_FREE_GB": "40"})
        env.start()
        self.addCleanup(env.stop)

    def write(self, data):
        self.path.write_text(json.dumps(data), encoding="utf-8")
        return self.path.read_bytes()

    def run_(self, gib, *argv, **env):
        """(exit code, stdout, stderr) of the command on a Mac with `gib` of memory."""
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.dict(os.environ, dict(env, HAYFIND_FAKE_MEMSIZE_GB=str(gib))), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = CT.cmd_profile(self.parsed(argv)) if argv[0] == "profile" else cli.main(list(argv))
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue(), err.getvalue()

    @staticmethod
    def parsed(argv):
        a = SimpleNamespace(profile_cmd=argv[1], json="--json" in argv, dry_run="--dry-run" in argv, embedder=None)
        if "--embedder" in argv:
            a.embedder = argv[argv.index("--embedder") + 1]
        setattr(a, "tier" if argv[1] == "set-tier" else "state", argv[2])
        return a


class TestModelsCheck(Commands):
    def test_a_mac_where_it_fits(self):
        before = self.write(profile("small", NANO))
        rc, out, err = self.run_(16, "models", "check", HAYFIND_FAKE_FREE_GB="9")
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual(out.splitlines(), [
            "This Mac: 16 GB memory, 9 GB is free now.", "",
            "  voyage-4-nano  fits          needs 7.8 GB free to index  (your model)",
            "  f2llm-v2-0.6b  fits          needs 7.2 GB free to index",
            "  f2llm-v2-4b    won't run     needs 16.7 GB free to index",
            "  nemotron3-8b   won't run     needs 28.3 GB free to index"])
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual([p.name for p in self.base.iterdir()], ["profile.json"], "it writes nothing")

    def test_a_tight_mac(self):
        self.write(profile("small", F06))
        rc, out, _err = self.run_(8, "models", "check", HAYFIND_FAKE_FREE_GB="3.1")
        self.assertEqual((rc, out.splitlines()[-2:]), (0, [FLOOR_8, TIGHT_8]))

    def test_a_profile_with_a_model_that_wont_run_still_loads(self):
        before = self.write(profile("medium", F4))
        rc, out, _err = self.run_(16, "models", "check")
        self.assertEqual((rc, out.splitlines()[-1]), (0, REFUSED_16))
        rc, out, _err = self.run_(16, "models", "show")
        self.assertEqual(rc, 0)
        self.assertNotIn("never start", out)
        self.assertEqual(config.load().get("models.embedder"), F4)
        self.assertEqual(self.path.read_bytes(), before)

    def test_the_challenger_is_checked_too(self):
        self.write(profile("small", NANO, models={"challenger": F4}))
        out = self.run_(16, "models", "check")[1]
        self.assertIn("(your challenger)", out)
        self.assertEqual(out.splitlines()[-1], REFUSED_16)

    def test_help_offers_it(self):
        rc, out, _err = self.run_(16, "models", "--help")
        self.assertEqual(rc, 0)
        self.assertIn("Show which search models fit this Mac's memory.", " ".join(out.split()))

    def test_each_sentence_once(self):
        wont = "F2LLM-v2-4B needs about 13 GB while it indexes, and this Mac has 8 GB. hayfind would never start " \
               "indexing with it."
        floor = FLOOR_8.replace("7.2", "7.8")
        nano = TIGHT_8.replace("F2LLM-v2-0.6B takes about 3.2", "voyage-4-nano takes about 3.8")
        nemo = wont.replace("F2LLM-v2-4B", "Nemotron-3-Embed-8B").replace("13", "24")
        for own, other, want in ((F06, F4, [FLOOR_8, TIGHT_8, wont]), (F4, F06, [wont + " " + TIGHT_8, FLOOR_8]),
                                 (F4, NEMO, [wont + " " + TIGHT_8, nemo]),
                                 (NANO, F4, [floor, nano, wont + " " + TIGHT_8])):
            with self.subTest(own=own, other=other):
                self.write(profile("small", own, models={"challenger": other}))
                out = self.run_(8, "models", "check")[1]
                self.assertEqual(out.split("\n\n")[-1].splitlines(), want)

    def test_what_cant_be_said(self):
        self.write(profile("medium", "mine\x1b[2J"))
        out = self.run_(24, "models", "check")[1]
        self.assertRegex(out, r"(?m)^  mine\[2J +not measured  \(your model\)$")
        self.write(profile("small", NANO))
        out = self.run_(0, "models", "check")[1]
        self.assertTrue(out.startswith("This Mac's memory can't be read, so hayfind can't say which models fit.\n"))
        self.assertNotIn(" fits", out)

    def test_exact_search_only(self):
        self.write(profile("exact", F4))
        out = self.run_(16, "models", "check")[1]
        self.assertIn("Your profile uses exact search only, so no model runs.", out)
        self.assertNotIn("your model", out)
        self.assertNotIn("would never", out)


class TestSetTier(Commands):
    def test_refused_and_nothing_written(self):
        before = self.write(profile("small", NANO))
        for argv in (("medium",), ("medium", "--dry-run"), ("medium", "--json"), ("medium", "--embedder", F4)):
            rc, out, err = self.run_(16, "profile", "set-tier", *argv)
            self.assertEqual((rc, out), (2, ""))
            self.assertIn(REFUSED_16, err)
        self.assertEqual(self.path.read_bytes(), before)

    def test_tight_is_written_and_said(self):
        for gib, word, model in ((24, "medium", F4), (12, "small", NANO), (8, "auto", F06)):
            with self.subTest(gib=gib):
                self.write(profile("large", NEMO))
                dry = json.loads(self.run_(gib, "profile", "set-tier", word, "--dry-run", "--json")[1])
                rc, out, _err = self.run_(gib, "profile", "set-tier", word)
                self.assertEqual(rc, 0)
                said = fit.sentences(check(model, gib))
                self.assertEqual(out.splitlines()[-2:], ["note: " + s for s in said])
                self.assertEqual((dry["fit"]["verdict"], dry["notes"][-2:]), ("tight", said))
                self.assertEqual(json.loads(self.path.read_text())["models"]["embedder"], model)

    def test_a_model_that_fits_says_nothing(self):
        self.write(profile("small", F06))
        out = json.loads(self.run_(16, "profile", "set-tier", "small", "--json")[1])
        self.assertEqual((out["fit"]["model"], out["fit"]["verdict"]), (NANO, "fits"))
        self.assertFalse([n for n in out["notes"] if "first index" in n or "memory" in n], out["notes"])

    def test_a_profile_that_runs_it_already_is_left_alone(self):
        before = self.write(profile("medium", F4))
        rc, out, err = self.run_(16, "profile", "set-tier", "medium")
        self.assertEqual((rc, err), (0, ""))
        self.assertIn("nothing changed", out)
        self.assertNotIn("indexing with it", out)
        self.assertEqual(self.path.read_bytes(), before)

    def test_back_from_exact_starts_it(self):
        before = self.write(profile("exact", F4))
        rc, _out, err = self.run_(16, "profile", "set-tier", "medium")
        self.assertEqual(rc, 2)
        self.assertIn(REFUSED_16, err)
        self.assertEqual(self.path.read_bytes(), before)

    def test_a_profile_changed_in_between_is_asked_about_again(self):
        """The command read a profile that runs F2LLM-v2-4B already; the one it is about to change doesn't."""
        before = self.write(profile("small", NANO))
        with mock.patch.object(CT, "_raw", return_value=profile("medium", F4, models={"reranker": RERANK})):
            rc, out, err = self.run_(16, "profile", "set-tier", "medium")
        self.assertEqual((rc, out), (2, ""))
        self.assertIn(REFUSED_16, err)
        self.assertEqual(self.path.read_bytes(), before)

    def test_unreadable_memory_refuses_nothing(self):
        self.write(profile("small", NANO))
        rc, out, err = self.run_(0, "profile", "set-tier", "medium", "--json")
        self.assertEqual((rc, err), (0, ""))
        self.assertEqual((json.loads(out)["fit"]["verdict"], json.loads(out)["fit"]["why"]), (None, "memory unknown"))


class TestSetReranker(Commands):
    def test_one_that_would_never_load_is_refused(self):
        before = self.write(profile("large", NEMO))
        rc, out, err = self.run_(16, "profile", "set-reranker", "on")
        self.assertEqual((rc, out), (2, ""))
        self.assertIn("Nemotron-3.5-Rerank-8B loads only while 24 GB is free, and this Mac has 16 GB. hayfind would "
                      "never load it.", err)
        self.assertEqual(self.path.read_bytes(), before)

    def test_by_its_own_floor_only(self):
        self.write(profile("large", NEMO))
        self.assertEqual(self.run_(24, "profile", "set-reranker", "on")[0], 0, "the embedder's verdict isn't asked")
        self.write(profile("large", NEMO, memory={"reranker_min_free_gib": 12}))
        self.assertEqual(self.run_(16, "profile", "set-reranker", "on")[0], 0, "the profile's own floor")

    def test_one_that_is_on_already_is_left_alone(self):
        before = self.write(profile("large", NEMO, models={"reranker": RERANK}))
        self.assertEqual(self.run_(16, "profile", "set-reranker", "on")[0], 0)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.run_(16, "profile", "set-reranker", "off")[0], 0)

    def test_a_profile_changed_in_between_is_asked_about_again(self):
        """The floor, or the tier, was edited by hand after the command read the profile."""
        read = profile("large", NEMO, memory={"reranker_min_free_gib": 12})
        for data, why in ((profile("large", NEMO), "never load it"), (profile("small", NANO), "has no reranker")):
            with self.subTest(why=why):
                before = self.write(data)
                with mock.patch.object(CT, "_raw", return_value=read):
                    rc, out, err = self.run_(16, "profile", "set-reranker", "on")
                self.assertEqual((rc, out), (2, ""))
                self.assertIn(why, err)
                self.assertEqual(self.path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
