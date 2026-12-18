"""test_s_setup_wiring.py: setup, doctor and the freshness check together with the tier table, the scheduler and
the source switches, on the system Python (3.9).

    scripts/run-tests.sh test_s_setup_wiring

- setup writes the tier the tier table picks for the Mac's memory (8, 12, 16, 32 and 64 GiB here), with its
  models (tier small: F2LLM-v2-0.6B on 8 GiB, voyage-4-nano on 12 and 16) and the reranker's memory floor, and
  tiers.select reads that profile back as the same tier and embedder with no warning; a profile setup wrote on
  8 GiB is kept as it is when setup runs again on 16, and still runs F2LLM-v2-0.6B;
- on the profile setup wrote, the freshness check looks for that tier's weights and no others;
- the index job setup renders has the launchd keys the scheduler asks for (scheduler.AGENT_KEYS) and none it
  must not have (AGENT_ABSENT_KEYS);
- doctor says which sources the profile switches off (the default leaves notes and reminders off) and warns of a
  switch that no installed reader serves;
- the freshness check judges staleness by the newest ok job run that wasn't deferred (a deferred tick writes
  ok 1 and collects nothing), newest by instant rather than by text, and still reads an index whose -wal and
  -shm are gone.

Every run is a subprocess with a temp HOME and temp state, under the fake-model hooks; launchctl and tmutil are
stand-ins. stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_s_setup_wiring")

from test_s_setup import World                                  # noqa: E402
from test_s_doctor import Doctor, tools                         # noqa: E402
from test_s_freshness_models import Tree, pins_table            # noqa: E402
from hayfind import config        # noqa: E402
from hayfind import labels        # noqa: E402
from hayfind import scheduler     # noqa: E402
from hayfind import tiers         # noqa: E402

# (memory in GiB, tier name, embedder, reranker, the tier's reranker floor; setup writes no floor of its own)
CASES = ((8, "small", "f2llm-v2-0.6b", None, None),
         (12, "small", "voyage-4-nano", None, None),
         (16, "small", "voyage-4-nano", None, None),
         (32, "medium", "f2llm-v2-4b", None, None),
         (64, "large", "nemotron3-8b", "nemotron35-rerank-8b", 24))
STALE = "PROBLEM: index job"


def written_profile(case, gib):
    """setup in a fresh temp home with `gib` GiB of memory: (the World, the profile path, its data)."""
    w = World(case)
    r = w.setup("--no-deploy", HAYFIND_FAKE_MEMSIZE_GB=str(gib))
    case.assertEqual(r.returncode, 0, r.stdout + r.stderr)
    path = os.path.join(w.home, ".config", "hayfind", "profile.json")
    with open(path, encoding="utf-8") as f:
        return w, path, json.load(f)


class TestSetupTier(unittest.TestCase):
    def test_setup_writes_the_tier_the_table_picks(self):
        for gib, name, emb, rr, floor in CASES:
            with self.subTest(gib=gib):
                w, path, data = written_profile(self, gib)
                self.assertEqual(data["tier"], name)
                self.assertEqual(data["models"], {"embedder": emb, "reranker": rr})
                self.assertNotIn("memory", data, "the floor is the contract's null rule, not written")
                pick = tiers.pick(gib << 30)
                self.assertEqual((pick["name"], pick["embedder"], pick["reranker"]), (name, emb, rr))
                self.assertEqual(tiers.embedder_for(name, gib << 30)[0], emb)
                with mock.patch.dict(os.environ, {"HAYFIND_FAKE_MODELS": "1", "HAYFIND_FAKE_MEMSIZE_GB": str(gib)}):
                    sel = tiers.select(config.load(path, env={"HOME": w.home}), os.path.join(w.root, "no-vec"))
                self.assertEqual((sel["tier_name"], sel["exact_only"], sel["target"], sel["main"], sel["reranker"]),
                                 (name, False, emb, emb, rr))
                self.assertEqual(sel["dtype"], pick["dtype"])
                self.assertEqual((sel["warnings"], sel["problems"]), ([], []))
                if floor is not None:                      # the larger of the tier's and 3/8 of the memory
                    self.assertEqual(sel["reranker_min_free_gib"], max(floor, round(gib * 3.0 / 8, 1)))
                    self.assertIn(sel["reranker_floor_from"], ("tier", "scaled"))

    def test_setup_keeps_a_profile_it_wrote_on_less_memory(self):
        w = World(self)
        r = w.setup("--no-deploy", HAYFIND_FAKE_MEMSIZE_GB="8")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        path = os.path.join(w.home, ".config", "hayfind", "profile.json")
        with open(path, "rb") as f:
            before = f.read()
        self.assertEqual(json.loads(before.decode("utf-8"))["models"]["embedder"], "f2llm-v2-0.6b")
        r = w.setup("--no-deploy", HAYFIND_FAKE_MEMSIZE_GB="16")       # the same Mac, say, after a memory upgrade
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(path, "rb") as f:
            self.assertEqual(f.read(), before, "kept as it was")
        with mock.patch.dict(os.environ, {"HAYFIND_FAKE_MODELS": "1", "HAYFIND_FAKE_MEMSIZE_GB": "16"}):
            sel = tiers.select(config.load(path, env={"HOME": w.home}), os.path.join(w.root, "no-vec"))
        self.assertEqual((sel["tier_name"], sel["target"], sel["main"], sel["next"]),
                         ("small", "f2llm-v2-0.6b", "f2llm-v2-0.6b", None))
        self.assertEqual((sel["warnings"], sel["problems"]), ([], []))

    def test_the_freshness_check_looks_for_the_written_tiers_weights_only(self):
        table = pins_table()
        for gib, name, emb, rr, _ in CASES:
            with self.subTest(gib=gib):
                _, _, data = written_profile(self, gib)
                t = Tree(self)
                data["notify"] = {"backend": "none"}
                with open(t.prof, "w") as f:
                    json.dump(data, f)
                want = [k for k in (emb, rr) if k]
                r, weights = t.run("--job")
                self.assertEqual(r.returncode, 0)
                self.assertEqual(len(weights), 1, r.stdout + r.stderr)
                for key in table:
                    repo, rev = table[key]
                    if key in want:
                        self.assertIn("%s@%s" % (repo, rev[:8]), weights[0])
                    else:
                        self.assertNotIn(repo + "@", weights[0])
                for key in want:
                    t.snapshot(key)
                r, weights = t.run("--job")
                self.assertEqual(weights, [], r.stdout + r.stderr)


class TestIndexJobKeys(unittest.TestCase):
    def test_the_index_job_has_the_keys_the_scheduler_asks_for(self):
        w = World(self)
        r = w.setup("--no-deploy", HAYFIND_FAKE_MEMSIZE_GB="16")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        index = w.plists()[labels.label("index")]
        self.assertTrue(scheduler.AGENT_KEYS)
        for k, v in scheduler.AGENT_KEYS.items():
            self.assertIn(k, index)
            self.assertEqual(index[k], v, k)
        for k in scheduler.AGENT_ABSENT_KEYS:
            self.assertNotIn(k, index)
        self.assertEqual(os.path.basename(index["ProgramArguments"][1]), "run_job.sh")


class TestDoctorSwitches(unittest.TestCase):
    def test_doctor_names_what_the_profile_switches_off_and_a_switch_no_reader_serves(self):
        w = Doctor(self)
        data = tools()
        data["sources"] = {"ghost": True}
        prof = w.profile(data)
        r = w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rc, c, out = w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual(rc, 0, json.dumps(out, indent=1))
        for name in ("note", "reminder"):                     # off by the profile contract's defaults
            self.assertEqual(c["reader." + name]["level"], "info", c["reader." + name])
            self.assertIn("off in the profile", c["reader." + name]["message"])
        for name in ("file", "convo", "page"):
            self.assertNotIn("off in the profile", c["reader." + name]["message"])
        self.assertEqual(c["reader.ghost"]["level"], "warn", c["reader.ghost"])
        self.assertIn("no installed reader", c["reader.ghost"]["message"])
        self.assertIn("plug-in", c["reader.ghost"]["hint"])


def stamp(hours_ago, offset_h):
    """An ISO time `hours_ago` hours before now, written in the zone UTC+offset_h, with its offset."""
    t = datetime.now(timezone.utc) - timedelta(hours=hours_ago)
    return t.astimezone(timezone(timedelta(hours=offset_h))).isoformat(timespec="seconds")


def mode(m):
    return json.dumps({"steps_ok": 3, "mode": m})


class TestFreshRuns(unittest.TestCase):
    def setUp(self):
        self.t = Tree(self)
        self.t.profile(tier="exact", models={"embedder": None, "reranker": None})   # no weights to look for

    def runs(self, rows, wal=False):
        """index.db holding only a runs table with these job rows: (started, ok, stats)."""
        db_path = os.path.join(self.t.state, "index.db")
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(db_path + suffix):
                os.unlink(db_path + suffix)
        db = sqlite3.connect(db_path)
        if wal:
            db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE runs(run_id TEXT PRIMARY KEY, kind TEXT, started TEXT, ended TEXT, ok INTEGER, "
                   "stats TEXT)")
        for i, (started, ok, stats) in enumerate(rows):
            db.execute("INSERT INTO runs VALUES (?, 'job', ?, NULL, ?, ?)", ("r%d" % i, started, ok, stats))
        db.commit()
        if wal:
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        db.close()
        if wal:                                             # as a venv writer leaves it: no -wal, no -shm
            for suffix in ("-wal", "-shm"):
                if os.path.exists(db_path + suffix):
                    os.unlink(db_path + suffix)

    def verdict(self):
        r, _ = self.t.run()
        return r, [l.split(" — ", 1)[0] for l in r.stdout.splitlines() if l.startswith(STALE)]

    def test_a_deferred_tick_is_not_a_fresh_run(self):
        old = (stamp(31, 9), 1, mode("light"))
        self.runs([old, (stamp(2, 9), 1, mode("defer")), (stamp(1, 9), 1, mode("defer"))])
        r, got = self.verdict()
        self.assertEqual(got, [STALE + " stale"], r.stdout + r.stderr)
        for stats in ('{"steps_ok": 3}', None, "not json"):  # written before the scheduler: it counts
            with self.subTest(stats=stats):
                self.runs([old, (stamp(1, 9), 1, mode("defer")), (stamp(2, 9), 1, stats)])
                r, got = self.verdict()
                self.assertEqual(got, [], r.stdout + r.stderr)
        self.runs([old, (stamp(1, 9), 0, mode("light"))])    # a failed run never counts
        self.assertEqual(self.verdict()[1], [STALE + " stale"])

    def test_only_deferred_ticks_have_never_succeeded(self):
        self.runs([(stamp(1, 9), 1, mode("defer")), (stamp(2, 9), 1, mode("defer"))])
        r, got = self.verdict()
        self.assertEqual(got, [STALE + " never succeeded"], r.stdout + r.stderr)

    def test_the_newest_run_by_instant_not_by_text(self):
        newer, older = stamp(10, -12), stamp(31, 14)
        self.assertGreater(older, newer)                     # as text, the older run would look the newest
        self.runs([(older, 1, mode("light")), (newer, 1, mode("heavy"))])
        r, got = self.verdict()
        self.assertEqual(got, [], r.stdout + r.stderr)
        self.runs([(older, 1, mode("light")), (newer, 1, mode("defer"))])
        self.assertEqual(self.verdict()[1], [STALE + " stale"])

    def test_an_index_without_its_shm_is_still_read(self):
        self.runs([(stamp(2, 9), 1, mode("light"))], wal=True)
        self.assertFalse(os.path.exists(os.path.join(self.t.state, "index.db-shm")))
        r, got = self.verdict()
        self.assertEqual(got, [], r.stdout + r.stderr)
        self.runs([(stamp(40, 9), 1, mode("light"))], wal=True)
        self.assertEqual(self.verdict()[1], [STALE + " stale"])


if __name__ == "__main__":
    unittest.main()
