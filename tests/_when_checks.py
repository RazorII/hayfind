"""_when_checks.py: when hayfind works, in words (hayfind/when.py) and its commands, checked by test_s_when on
/usr/bin/python3 and by test_v_when on the venv's Python.

What `status` says for every state, the schedule's lines and the plan's, `schedule set` and what it refuses, `pause`,
`run now` against the package's own run_job.sh, and the alert about work that waits too long. Readings come from the
HAYFIND_FAKE_* values and recorded pmset output; no launchd, no real Mac state.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sqlite3
import subprocess
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest import mock

from _harness import LIBEXEC, SRC, stub_module
from _schedule_checks import KEY, PARIS, ScheduleChecks, at, settings
from _scheduler_checks import SchedulerChecks
from hayfind import cli, config
from hayfind import models as M
from hayfind import tiers as TIERS
from hayfind import profile_store as store
from hayfind import scheduler as SC
from hayfind import when as W

DTYPE = TIERS.select(config.Profile(config.defaults()))["dtype"]
NIGHT = {"big": "night", "new": "now"}
CUSTOM = ("Battery Power:\n Sleep On Power Button 1\n powermode            0\n sleep                1\n"
          "AC Power:\n Sleep On Power Button 1\n powermode            0\n disksleep            10\n sleep                %d\n")


class WhenChecks(object):
    """Mixed into a unittest.TestCase by the two test files."""

    tearDown = SchedulerChecks.tearDown

    def setUp(self):
        SchedulerChecks.setUp(self)
        cm = stub_module("hayfind.tiers", TIERS)                     # the package's own: which space is main counts here
        cm.__enter__()
        self.addCleanup(cm.__exit__, None, None, None)

    env, fakes, eff, profile = (SchedulerChecks.env, SchedulerChecks.fakes, SchedulerChecks.eff,
                                SchedulerChecks.profile)
    index, holder, wait_for, space = (SchedulerChecks.index, SchedulerChecks.holder, SchedulerChecks.wait_for,
                                      SchedulerChecks.space)
    decide = ScheduleChecks.decide

    def coverage(self, covered, missing, completed=None, **more):
        """The main space's; one that was whole once is recorded as main, as the first embed does."""
        ScheduleChecks.coverage(self, covered, missing, completed=completed, **more)
        if completed:
            (self.state / "vec" / "main.json").write_text(json.dumps(
                {"key": KEY, "dtype": DTYPE, "lock8": "0123abcd", "folder": KEY + "-0123abcd"}))

    def look(self, schedule=None, **fakes):
        env = self.fakes(HAYFIND_FAKE_NOW=fakes.pop("now", "12:00"), **fakes)
        self.eff(env, timezone="Europe/Paris", **({"schedule": schedule} if schedule else {}))
        return W.look(env)

    def now(self, schedule=None, **fakes):
        return W.now(self.look(schedule, **fakes))["text"]

    @contextlib.contextmanager
    def person(self, schedule=None, **fakes):
        """The environment and the profile a command typed by the person meets."""
        env = self.fakes(HAYFIND_FAKE_NOW=fakes.pop("now", "12:00"), **fakes)
        self.eff(env, timezone="Europe/Paris", **({"schedule": schedule} if schedule else {}))
        with mock.patch.dict(os.environ, env, clear=True):
            yield env

    def call(self, body, **args):
        """(exit code, what it printed, what it said on stderr)"""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                rc = body(SimpleNamespace(**args))
            except SystemExit as e:
                rc = e.code
        return rc, out.getvalue(), err.getvalue()

    def set(self, *settings, **kw):
        pairs = [tuple(s.split("=", 1)) for s in settings]
        return self.call(SC.cmd_schedule_set, settings=pairs, apply=kw.get("apply", False), plan=None)

    def written(self):
        return json.loads((self.tmp / "profile.json").read_text()).get("schedule")

    # ------------------------------------------------------------------ why nothing runs

    def test_what_status_says_the_first_that_is_true(self):
        self.coverage(3, 6, completed=None, missing_docs=2)
        away, mem = "waiting until you're away from the Mac", "waiting for memory: needs 8 GB free, 2.5 GB is free now"
        quiet = {"quiet_hours": "11:00-13:00"}
        for schedule, fakes, want in (
                (None, {"IDLE": 1}, away),
                (None, {"IDLE": 1, "BATTERY": 1}, "waiting for power"),
                (None, {"IDLE": 1, "LOW_POWER": 1}, "waiting: Low Power Mode is on"),
                (None, {"IDLE": 1, "LOW_POWER": 1, "BATTERY": 1}, "waiting for power"),
                (None, {"IDLE": 1, "THERMAL": "fair"}, "waiting: the Mac is hot"),
                (None, {"IDLE": 1, "FREE_GIB": 2.5}, mem),                 # above "away" in the list
                (None, {"FREE_GIB": 2.5}, mem),
                (None, {"FREE_GIB": 2.5, "THERMAL": "serious"}, "waiting: the Mac is hot"),
                (None, {}, "the next run starts within 15 minutes"),
                (NIGHT, {}, "waiting until tomorrow, 01:00, when the night hours start"),
                (dict(NIGHT, night="23:00-06:00"), {"IDLE": 1}, "waiting until 23:00, when the night hours start"),
                (dict(NIGHT, night="11:00-13:00"), {"IDLE": 1}, "the next run starts within 15 minutes"),
                (quiet, {}, "quiet hours until 13:00"),
                (quiet, {"BATTERY": 1}, "quiet hours until 13:00"),
                (quiet, {"IDLE": 1}, "quiet hours until 13:00"),           # going away starts nothing before that
                (dict(NIGHT, **quiet), {}, "waiting until tomorrow, 01:00, when the night hours start"),
                (dict(NIGHT, night="12:30-15:00", **quiet), {}, "quiet hours until 13:00"),
                ({"big": "never", "new": "now"}, {}, "2 documents can be found by their exact words only, because big "
                 "jobs are set to never. hayfind schedule set big=idle --apply changes that"),
                ({"policy": "off"}, {"BATTERY": 1},
                 "off: hayfind schedule set big=idle new=now --apply turns indexing back on")):
            with self.subTest(schedule=schedule, fakes=fakes):
                self.assertEqual(self.now(schedule, **{"HAYFIND_FAKE_" + k: v for k, v in fakes.items()}), want)

    def test_quiet_hours_over_the_whole_night_are_named(self):
        clash = dict(NIGHT, quiet_hours="22:00-07:00")
        self.coverage(3, 6, completed=None)
        said = ("nothing runs: your quiet hours (22:00 to 07:00) cover all of your night hours (01:00 to 06:00). "
                "hayfind schedule set night=FROM-TO --apply changes them")
        self.assertEqual(self.now(clash), said)
        self.assertEqual(self.now(dict(clash, night="21:00-06:00")), "waiting until 21:00, when the night hours start")
        self.coverage(9, 0, completed="x")                       # only new files come now, and those are read by day
        self.assertEqual(self.now(clash), "up to date")
        self.assertEqual(self.now(dict(clash, new="night")), said)

    def test_a_pause_comes_before_everything_and_says_until_when(self):
        self.coverage(3, 6, completed=None)
        eff = self.eff(self.fakes())
        noon = datetime.now(PARIS).replace(hour=12, minute=0, second=0, microsecond=0)
        SC.pause(eff, time.time() + 3 * 86400)
        self.assertRegex(self.now({"policy": "off"}), r"\Apaused until (tomorrow|\d+ [A-Z][a-z]+( 20\d\d)?), \d\d:\d\d\. "
                                                      r"`hayfind pause off` goes on\Z")
        for days, hm, want in ((0, "15:40", "15:40"), (1, "06:00", "tomorrow, 06:00")):
            t = (noon + timedelta(days=days)).strftime("%Y-%m-%d ") + hm
            self.assertEqual(W.moment(at(t), noon), want)
        self.assertEqual(W.moment(at("2026-12-25 06:00"), at("2026-12-23 12:00")), "25 December, 06:00")
        self.assertEqual(W.moment(at("2027-01-01 00:10").timestamp(), at("2026-12-31 23:50")), "tomorrow, 00:10")
        self.assertEqual(W.moment(at("2027-01-05 06:00"), at("2026-12-23 12:00")), "5 January 2027, 06:00")
        self.assertEqual(W.moment(at("2027-12-23 06:00"), at("2026-12-23 12:00")), "23 December 2027, 06:00")

    def test_nothing_waits(self):
        self.coverage(9, 0, completed="x")
        for schedule in (None, NIGHT, {"big": "never", "new": "idle"}):
            self.assertEqual(self.now(schedule, HAYFIND_FAKE_IDLE=1), "up to date")
        self.assertEqual(self.now(None, HAYFIND_FAKE_BATTERY=1), "waiting for power")    # new files aren't read

    def test_new_text_waits_for_its_own_time(self):
        self.coverage(90, 6, completed="x", missing_docs=4)
        self.assertEqual(self.now({"big": "idle", "new": "idle"}, HAYFIND_FAKE_IDLE=1),
                         "waiting until you're away from the Mac")
        self.assertEqual(self.now({"big": "idle", "new": "night"}, HAYFIND_FAKE_IDLE=1),
                         "waiting until tomorrow, 01:00, when the night hours start")
        self.assertEqual(self.now(NIGHT, HAYFIND_FAKE_IDLE=1), "the next run starts within 15 minutes")
        lines = W.lines(self.look({"big": "night", "new": "night"}))
        self.assertEqual(lines[-1], " " * 20 + "4 new files wait")

    def test_a_build_that_runs_says_how_far_it_is(self):
        self.coverage(3, 6, completed=None)
        _p, ready = self.holder()
        self.wait_for(ready)
        self.assertEqual(self.now(HAYFIND_FAKE_IDLE=1), "building the first index now, 33 % done")
        self.coverage(999, 1, completed=None)
        self.assertEqual(self.now(), "building the first index now, 99 % done")

    def test_status_shows_it_and_still_answers_without_it(self):
        from hayfind import cmd_status
        self.coverage(3, 6, completed=None)
        with self.person(HAYFIND_FAKE_IDLE=1):
            got = cmd_status.gather_status(scan=False)
            self.assertEqual(got["schedule"]["code"], "away")
            self.assertEqual(got["schedule"]["schedule"]["big"], "idle")
            self.assertIn("now: waiting until you're away from the Mac", cmd_status.render_status(got).splitlines())
            self.assertNotIn("schedule", cmd_status.gather_status(scan=False, server=False))    # the server's: no probes
            with mock.patch.object(W, "look", side_effect=RuntimeError("a reading gone wrong")):
                got = cmd_status.gather_status(scan=False)
            self.assertIsNone(got["schedule"])
            self.assertNotIn("now: ", cmd_status.render_status(got))

    # ------------------------------------------------------------------ the lines

    def test_the_schedules_lines(self):
        self.coverage(3, 6, completed=None)
        self.assertEqual(W.lines(self.look(HAYFIND_FAKE_IDLE=1)), [
            "First index         when you're away and the Mac is on power. 33 % done",
            "New files           within 15 minutes, on power",
            "Now                 waiting until you're away from the Mac"])
        self.assertEqual(W.lines(self.look({"big": "night", "new": "night"})), [
            "First index         at night, 01:00 to 06:00. 33 % done",
            "New files           at night, 01:00 to 06:00",
            "Change the hours    hayfind schedule set night=23:00-07:00 --apply",
            "Now                 waiting until tomorrow, 01:00, when the night hours start"])
        self.assertEqual(W.lines(self.look({"policy": "off"})),
                         ["Now                 off: hayfind schedule set big=idle new=now --apply turns indexing back on"])
        back = W.lines(self.look({"policy": "light", "big": "night", "new": "now"}))
        self.assertEqual(back[0], "Schedule            as set in hayfind 0.1.6 after going back (light). `hayfind "
                                  "schedule set` switches to the new settings")

    def test_when_a_new_folder_is_read(self):
        for schedule, fakes, want in (
                (None, {"IDLE": 1}, "within 15 minutes"), ({"big": "night", "new": "night"}, {}, "within 15 minutes"),
                (None, {"BATTERY": 1}, "when the Mac is on power"),
                ({"light_on_battery": True}, {"BATTERY": 1}, "within 15 minutes"),
                ({"quiet_hours": "11:00-13:00"}, {}, "when the quiet hours end, 13:00"),
                ({"quiet_hours": "11:00-13:00"}, {"BATTERY": 1}, "when the quiet hours end, 13:00")):
            self.assertEqual(W.new_files(self.look(schedule, **{"HAYFIND_FAKE_" + k: v for k, v in fakes.items()})), want)
        SC.pause(self.eff(self.fakes()), time.time() + 3 * 86400)
        self.assertRegex(W.new_files(self.look()), r"\Awhen the pause ends, .*\d\d:\d\d\. `hayfind pause off` ends it now\Z")

    def test_what_a_change_says(self):
        base = settings()

        def said(**new):
            return W.changes(base, dict(base, **new))
        self.assertEqual(said(big="night", night="23:00-07:00"),
                         ["Big jobs: at night, 23:00 to 07:00, instead of when you're away."])
        self.assertEqual(said(new="night"), ["New files: at night, 01:00 to 06:00, instead of within 15 minutes."])
        night = dict(base, big="night")
        self.assertEqual(W.changes(night, dict(night, night="23:00-07:00")),
                         ["The night hours: 23:00 to 07:00, instead of 01:00 to 06:00. Big jobs use them. New files "
                          "don't."])
        off = dict(base, big="off", new="off")
        self.assertEqual(W.changes(off, night), ["Turns indexing back on. Big jobs: at night, 01:00 to 06:00. New files: "
                                                 "within 15 minutes."])
        self.assertEqual(W.changes(night, off), ["Switches indexing off: nothing new is read."])
        self.assertEqual(W.changes(night, dict(off, quiet_hours="22:00-07:00")), [
            "Switches indexing off: nothing new is read.",
            "Quiet hours: 22:00 to 07:00, instead of none. Nothing runs then."])
        self.assertEqual(said(), [])

    def test_what_a_setting_does(self):
        """For a plan that sets what is so already, or can't read the settings: no setting there by its name alone."""
        for key, value, want in (
                ("policy", "off", "Switches indexing off: nothing new is read."), ("policy", "idle", None),
                ("big", "idle", "Sets big jobs to run when you're away."),
                ("big", "night", "Sets big jobs to run in the night hours."),
                ("big", "never", "Sets big jobs to never run."),
                ("new", "now", "Sets new files to be read within 15 minutes."),
                ("new", "idle", "Sets new files to be read when you're away."),
                ("new", "night", "Sets new files to be read in the night hours."),
                ("quiet_hours", "22:00-07:00", "Sets the quiet hours to 22:00 to 07:00. Nothing runs then."),
                ("quiet_hours", None, "Removes the quiet hours."), ("quiet_hours", "Taxes", None),
                ("night", "01:00-05:00", "Sets the night hours to 01:00 to 05:00."), ("night", None, None),
                ("big", None, None), ("big", "Taxes", None), ("big", True, None), ("idle_min_s", 5, None)):
            self.assertEqual(W.setting("schedule." + key, value), want)

    # ------------------------------------------------------------------ schedule set

    def test_schedule_set_shows_first_and_writes_with_apply(self):
        with self.person():
            rc, out, _ = self.set("big=night", "night=23:00-7:00")
            self.assertEqual((rc, self.written()), (0, None))
            self.assertEqual(out, "Nothing has changed yet.\n  Big jobs: at night, 23:00 to 07:00, instead of when "
                                  "you're away.\nTo do it: hayfind schedule set big=night night=23:00-7:00 --apply\n")
            rc, out, _ = self.set("big=night", "night=23:00-7:00", apply=True)
            self.assertEqual((rc, self.written()), (0, {"big": "night", "new": "now", "night": "23:00-07:00"}))
            self.assertTrue(out.startswith("Done. Big jobs: at night, 23:00 to 07:00"), out)

    def test_big_and_new_follow_one_pair_of_hours(self):
        with self.person({"big": "night", "new": "night"}):
            self.assertEqual(self.set("night=11:00-13:00", apply=True)[0], 0)
            self.coverage(90, 6, completed="x")
            r = W.look()["tick"]
            self.assertEqual((r["state"], r["reason"], r["embed_main"]), ("heavy", "night", 1))

    def test_from_the_old_values_to_the_night(self):
        self.coverage(3, 6, completed=None)
        with self.person({"policy": "light"}, HAYFIND_FAKE_IDLE=1):
            self.assertEqual(self.set("big=night", "night=11:00-13:00", apply=True)[0], 0)
            self.assertEqual(self.written(), {"big": "night", "new": "now", "night": "11:00-13:00"})
            self.assertEqual(W.look()["tick"]["reason"], "night")
        with self.person({"policy": "off"}, HAYFIND_FAKE_IDLE=1):
            rc, _, err = self.set("big=night", apply=True)
            self.assertEqual((rc, self.written()), (cli.EXIT_REFUSED, {"policy": "off"}))
            self.assertIn("schedule.new", err)                       # one alone would start something nobody asked for
            self.assertEqual(self.set("big=night", "new=now", "night=11:00-13:00", apply=True)[0], 0)
            self.assertEqual(W.look()["tick"]["reason"], "night")
        with self.person({"policy": "idle"}):
            self.assertEqual(self.set("big=never", apply=True)[0], 0)
            self.assertEqual((self.written(), W.look()["tick"]["state"]), ({"big": "never", "new": "now"}, "light"))

    def test_quiet_hours_over_the_night_are_refused_both_ways(self):
        quiet = "These quiet hours cover all of your night hours (01:00 to 06:00), so big jobs would never run."
        with self.person(NIGHT):
            for apply in (False, True):
                rc, out, err = self.set("quiet=22:00-07:00", apply=apply)
                self.assertEqual((rc, out, self.written()), (cli.EXIT_REFUSED, "", NIGHT))
                self.assertIn(quiet, err)
        with self.person({"quiet_hours": "22:00-07:00"}):            # nothing works at night: read and taken
            self.assertEqual(self.set("quiet=21:00-07:00", apply=True)[0], 0)
            rc, _, err = self.set("big=night", apply=True)
            self.assertEqual((rc, self.written()), (cli.EXIT_REFUSED, {"quiet_hours": "21:00-07:00"}))
            self.assertIn(quiet, err)
        with self.person(dict(NIGHT, night="19:00-23:00", quiet_hours="22:00-07:00")):
            rc, _, err = self.set("night=23:00-06:00")
            self.assertEqual(rc, cli.EXIT_REFUSED)
            self.assertIn("Your quiet hours are 22:00 to 07:00, and hayfind never works in those. Choose other night "
                          "hours.", err)
        clash = dict(NIGHT, quiet_hours="22:00-07:00")
        with self.person(clash):                                     # one that is there already is read
            self.assertEqual(self.set("battery=on", apply=True)[0], 0)
            self.assertEqual(self.set("quiet=none", apply=True)[0], 0)
            self.assertIsNone(self.written()["quiet_hours"])

    def test_every_writer_meets_the_same_refusals(self):
        with self.person(NIGHT):
            for change, words in (({"quiet_hours": "22:00-07:00"}, "These quiet hours cover"),
                                  ({"night": "01:00-01:29"}, "at least 30 minutes")):
                with self.assertRaises(store.Refused) as e:
                    store.mutate(lambda d: dict(d, schedule=dict(d["schedule"], **change)), "a test")
                self.assertIn(words, str(e.exception))
            store.mutate(lambda d: dict(d, schedule=dict(d["schedule"], night="23:45-00:15")), "a test")

    def test_values_that_cant_be(self):
        with self.person():
            for value, words in (("big=now", "idle, night or never"), ("new=never", "now, idle or night"),
                                 ("night=25:00-06:00", "23:00-07:00"), ("night=01:00-1:00", W.EQUAL),
                                 ("battery=yes", "on or off"), ("quiet=late", "or none")):
                rc, _, err = self.set(value, apply=True)
                self.assertEqual((rc, self.written()), (cli.EXIT_USAGE, None), value)
                self.assertIn(words, err)
            self.assertEqual(self.set("night=01:00-01:20", apply=True)[0], cli.EXIT_REFUSED)
            for twice in (("big=night", "big=never"), ("night=01:00-06:00", "battery=on", "night=01:00-06:00")):
                rc, _, err = self.set(*twice, apply=True)
                self.assertEqual((rc, err, self.written()),
                                 (cli.EXIT_USAGE, "hayfind: %s\n" % (W.TWICE % twice[0].split("=")[0]), None))

    def test_a_short_night_somebody_wrote_is_refused_once_something_uses_it(self):
        short = {"big": "idle", "new": "now", "night": "01:00-01:10"}
        with self.person(short):
            self.assertEqual(self.set("battery=on", apply=True)[0], 0)           # nothing works at night: left alone
        for old, change in ((short, "big=night"), (short, "new=night"), (dict(short, big="night"), "battery=on"),
                            (dict(short, big="night"), "big=night")):
            with self.person(old):
                for apply in (False, True):
                    rc, out, err = self.set(change, apply=apply)
                    self.assertEqual((rc, out, err, self.written()),
                                     (cli.EXIT_REFUSED, "", "hayfind: %s\n" % W.LENGTH, old), change)
                self.assertEqual(self.set("big=idle", "new=now", "quiet=none", apply=True)[0], 0)        # a way out
        with self.person(short), self.assertRaises(store.Refused) as e:          # the other writers too
            store.mutate(lambda d: dict(d, schedule=dict(d["schedule"], big="night")), "a test")
        self.assertEqual(str(e.exception), W.LENGTH)

    def test_files_left_to_read_are_no_index_that_is_up_to_date(self):
        self.coverage(9, 0, completed="2026-12-23T10:00:00+01:00")
        with self.person(NIGHT, HAYFIND_FAKE_IDLE=1):
            self.assertIsNone(W.build_now())
            for left, says in ({"n": 4, "of": "", "docs": 1, "run": 1}, W.SOON), (
                    {"n": 0, "of": "", "docs": 1, "run": 1}, W.UP_TO_DATE):
                with mock.patch.object(SC, "files_left", lambda _eff: left):
                    self.assertEqual(W.now(W.look())["text"], says)

    def test_after_an_upgrade_the_next_run_is_named_until_one_has_started(self):
        """Nothing is known to wait then, but what this version reads that the older one didn't isn't known either."""
        self.coverage(9, 0, completed="2026-12-23T10:00:00+01:00")
        db = sqlite3.connect(str(self.state / "index.db"))
        self.addCleanup(db.close)
        db.execute("CREATE TABLE IF NOT EXISTS runs(run_id TEXT PRIMARY KEY, kind TEXT NOT NULL, started TEXT NOT NULL,"
                   " ended TEXT, ok INTEGER, stats TEXT)")
        since = datetime(2026, 12, 23, 11, 0, 0, tzinfo=timezone.utc).timestamp() + 0.7
        folder = self.state / "state"
        folder.mkdir(exist_ok=True)

        def says(**kept):
            (folder / "whats-new.json").write_text(json.dumps(dict(
                {"shown": "0.1.7", "before": "0.1.7", "version": "0.2.0", "since": since, "told": None}, **kept)))
            return self.now()

        def run(n, kind, started):
            db.execute("INSERT INTO runs(run_id, kind, started, ok) VALUES (?,?,?,1)", (n, kind, started))
            db.commit()

        self.assertEqual(self.now(), W.UP_TO_DATE)                           # nothing kept: no upgrade
        run("a", "collect", "2026-12-23T11:59:59+01:00")
        run("b", "collect-folder", "2026-12-23T12:05:00+01:00")
        self.assertEqual(says(), W.SOON)
        self.assertEqual(says(shown="0.2.0"), W.SOON)                        # seeing the news starts no run
        self.assertEqual(says(before="0.2.0", shown="0.2.0"), W.UP_TO_DATE)  # a Mac first set up with it
        run("c", "collect", "2026-12-23T12:00:00+01:00")                     # the same second
        self.assertEqual(says(), W.UP_TO_DATE)
        (folder / "whats-new.json").write_text("{")
        self.assertEqual(self.now(), W.UP_TO_DATE)

    def test_a_build_asked_for_ends_with_another_time_for_big_jobs(self):
        self.coverage(3, 6, completed=None)
        with self.person(NIGHT, HAYFIND_FAKE_IDLE=1):
            self.assertIsNone(W.build_now())
            eff = W.look()["eff"]
            self.set("big=never")                                    # shown only
            self.set("battery=on", apply=True)
            self.assertTrue(SC.build_now(eff))
            self.set("big=never", apply=True)
            self.assertFalse(SC.build_now(eff))

    def test_nothing_to_build_with(self):
        self.coverage(3, 6, completed=None)
        with self.person(NIGHT):
            with mock.patch.object(M, "fake_models", return_value=False), \
                    mock.patch.object(M, "weights_present", return_value=(False, "gone")) as asked:
                self.assertEqual(W.build_now(), W.NO_MODEL)
            asked.assert_called_once_with(KEY)
            self.assertFalse(SC.build_now(W.look()["eff"]))
        self.assertIn("`hayfind setup --yes` downloads it", W.NO_MODEL)

    def test_exact_search_only_has_nothing_to_build_and_no_model_to_download(self):
        from hayfind import cmd_tier, tiers
        self.coverage(3, 6, completed=None)
        for exact in ({"tier": "exact"}, {"tier": "small", "models": {"embedder": None}}):
            with self.person(NIGHT) as env:
                self.eff(env, timezone="Europe/Paris", schedule=NIGHT, **exact)
                k = W.look()
                self.assertEqual(W.no_model(k), W.NO_MODEL_SET)
                self.assertEqual(W.build_now(), W.NO_MODEL_SET)
        # the command it names chooses a model in both cases
        for tier in ("exact", "small"):
            raw = {"tier": tier, "models": {"embedder": None}}
            new, _changes = cmd_tier.tier_changes(raw, tiers.tier_of("small"))
            self.assertIsNotNone(new["models"]["embedder"])
            self.assertFalse(tiers.select(new)["exact_only"])

    def test_the_warning_that_the_mac_sleeps(self):
        def pmset(custom, batt):
            return lambda self, name, *args: batt if "batt" in args else custom
        laptop, desktop = "Now drawing from 'AC Power'\n -InternalBattery-0 (id=1)\t100%\n", "Now drawing from 'AC Power'\n"
        for minutes, batt, want in ((15, desktop, W.SLEEPS % 15), (1, laptop, W.SLEEPS % 1 + " " + W.LID),
                                    (0, laptop, None)):
            with mock.patch.object(SC.Probes, "_text", pmset(CUSTOM % minutes, batt)):
                self.assertEqual(W.sleep_note({}), want)
                with self.person():
                    self.assertEqual(want is not None and W.SLEEPS % minutes in self.set("big=night")[1], want is not None)
                    self.assertNotIn("goes to sleep", self.set("big=never")[1])
        with mock.patch.object(SC.Probes, "_text", lambda *a: None):
            self.assertIsNone(W.sleep_note({}))

    # ------------------------------------------------------------------ pause

    def test_pause(self):
        def pause(until):
            return self.call(SC.cmd_pause, until=until)
        with self.person(dict(NIGHT, night="23:00-06:00")):
            eff = W.look()["eff"]
            self.assertEqual(pause(None), (0, "hayfind isn't paused.\n", ""))
            rc, out, _ = pause("3h")
            self.assertRegex(out, r"\APaused until .*\. Searches keep working\. `hayfind pause off` goes on now\.\n\Z")
            self.assertAlmostEqual(SC.pause_until(eff), time.time() + 3 * 3600, delta=86400)
            self.assertTrue(pause(None)[1].startswith("paused until "))
            self.assertEqual(pause("off")[1], "hayfind isn't paused.\n")
            self.assertIsNone(SC.pause_until(eff))
            self.assertIn("Paused until tomorrow, 06:00.", pause("tonight")[1])
            before = (self.state / "run" / SC.PAUSE).read_bytes()
            for hours in ("8761h", "9999h", "9" * 400 + "h"):
                self.assertEqual(pause(hours), (cli.EXIT_USAGE, "", "hayfind: %s\n" % (W.PAUSE_LONG % 8760)))
            self.assertEqual((self.state / "run" / SC.PAUSE).read_bytes(), before)
            self.assertRegex(pause("8760h")[1], r"\APaused until \d+ \w+( 20\d\d)?, \d\d:\d\d\. ")
            self.assertAlmostEqual(SC.pause_until(eff), time.time() + SC.PAUSE_MAX_S, delta=60)
        os.rename(str(self.state), str(self.state) + "-gone")
        with self.person():
            self.assertEqual(pause("1h")[0], cli.EXIT_NO_INDEX)
        self.assertFalse(self.state.exists())

    # ------------------------------------------------------------------ run now

    def test_run_now_is_refused_by_a_pause_heat_and_memory_only(self):
        self.coverage(3, 6, completed=None)
        off = {"policy": "off", "quiet_hours": "00:00-23:59"}
        for fakes, want in (({"THERMAL": "fair"}, "Not now: the Mac is hot."),
                            ({"FREE_GIB": 2.5}, "Not now: the Mac is short of memory: it needs 8 GB free, 2.5 GB is free "
                                                "now."),
                            ({"BATTERY": 1, "LOW_POWER": 1, "IDLE": 1}, None)):
            self.assertEqual(W.refusal(self.look(off, **{"HAYFIND_FAKE_" + k: v for k, v in fakes.items()})), want)
        SC.pause(self.eff(self.fakes()), time.time() + 3600)
        self.assertRegex(W.refusal(self.look(off)), r"\ANot now: hayfind is paused until .*\d\d:\d\d, and `hayfind pause "
                                                    r"off` ends that\.\Z")
        with self.person(off):
            rc, _, err = self.call(SC.cmd_run_now, path=None)
        self.assertEqual(rc, cli.EXIT_REFUSED)
        self.assertFalse((self.state / "run" / W.RUN_NOW).exists())
        SC.pause(self.eff(self.fakes()), None)
        self.coverage(9, 0, completed="x")                           # only files to read: no model's memory needed
        self.assertIsNone(W.refusal(self.look(off, HAYFIND_FAKE_FREE_GIB=2.5)))

    STEPS = "#!/bin/bash\necho \"$_HAYFIND_RUN_NOW\" >> \"$HAYFIND_HOME/asked\"\n%s\n"

    def deployed(self, body="exit 0"):
        """A deployed job_steps.sh that notes who asked for the run, and a deploy.sh that does nothing."""
        d = self.state / "code" / "hayfind" / "libexec"
        d.mkdir(parents=True)
        (d / "job_steps.sh").write_text(self.STEPS % body)
        pkg = self.tmp / "pkg" / "hayfind"
        (pkg / "libexec").mkdir(parents=True)
        for f in SRC.glob("hayfind/*.py"):
            os.symlink(str(f), str(pkg / f.name))
        (pkg / "libexec" / "run_job.sh").write_text((LIBEXEC / "run_job.sh").read_text())
        (pkg / "libexec" / "deploy.sh").write_text("#!/bin/bash\nexit 0\n")
        os.chmod(str(pkg / "libexec" / "deploy.sh"), 0o755)
        return str(pkg / "scheduler.py")

    def test_run_now_starts_the_job_and_waits_for_it(self):
        self.coverage(9, 0, completed="x")
        where = self.deployed("/bin/sleep 1")
        with self.person(HAYFIND_FAKE_IDLE=1), mock.patch.object(SC, "__file__", where), \
                mock.patch.object(W, "LOOK_S", 0.1):
            rc, out, err = self.call(SC.cmd_run_now, path=None)
        self.assertEqual((rc, out), (0, W.GOING + "\nUp to date.\n"), err)
        self.assertEqual((self.state / "asked").read_text().split(), [str(os.getpid())])
        self.assertFalse((self.state / "run" / W.RUN_NOW).exists())

    def test_run_now_waits_for_the_run_that_is_on(self):
        self.coverage(9, 0, completed="x")
        where = self.deployed()
        (self.state / "run").mkdir(mode=0o700)
        lock = self.state / "run" / "job.lock"
        other = subprocess.Popen(["/usr/bin/lockf", "-s", str(lock), "/bin/sleep", "2"])
        self.procs.append(other)
        self.wait_for(lock)
        time.sleep(0.3)
        with self.person(), mock.patch.object(SC, "__file__", where), mock.patch.object(W, "LOOK_S", 0.1):
            rc, out, _ = self.call(SC.cmd_run_now, path=None)
        self.assertEqual((rc, out.splitlines()[0]), (0, W.AFTER_THIS))
        self.assertEqual((self.state / "asked").read_text().split(), [str(os.getpid())])

    def test_run_now_gives_up_when_no_run_starts(self):
        self.coverage(9, 0, completed="x")
        with self.person(), mock.patch.object(SC, "start_run") as start, mock.patch.object(W, "LOOK_S", 0.05), \
                mock.patch.object(W, "RUN_NOW_WAIT_S", 0.3):
            rc, _, err = self.call(SC.cmd_run_now, path=None)
        self.assertEqual((rc, err), (cli.EXIT_SERVER, W.NO_START + "\n"))
        self.assertTrue(start.called)
        self.assertFalse((self.state / "run" / W.RUN_NOW).exists())

    def test_ctrl_c_takes_the_request_back(self):
        self.coverage(9, 0, completed="x")
        with self.person(), mock.patch.object(SC, "start_run", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.call(SC.cmd_run_now, path=None)
        self.assertFalse((self.state / "run" / W.RUN_NOW).exists())

    def test_a_request_whose_asker_is_gone_counts_for_nothing(self):
        where = self.deployed()
        gone = subprocess.Popen(["/usr/bin/true"])
        gone.wait()
        SC._keep(self.eff(self.fakes()), W.RUN_NOW, {"pid": gone.pid, "at": 1})
        script = os.path.join(os.path.dirname(where), "libexec", "run_job.sh")
        r = subprocess.run(["/bin/bash", script], env=self.fakes(), capture_output=True, text=True)
        self.assertEqual((r.returncode, (self.state / "asked").read_text().split()), (0, ["0"]), r.stderr)

    # ------------------------------------------------------------------ the alert

    def waits(self, schedule, hours_ago, rows=(), covered=3, missing=6, completed=None, **over):
        """A profile, what waits, since when, and the job's runs as (hours ago, stats)."""
        env = self.fakes(HAYFIND_FAKE_IDLE=1)
        self.eff(env, timezone="Europe/Paris", **({"schedule": schedule} if schedule else {}))
        self.coverage(covered, missing, completed=completed)
        self.decide(env)
        p = self.state / "run" / SC.WAITING
        now = time.time()
        p.write_text(json.dumps(dict(json.loads(p.read_text()), since=now - hours_ago * 3600, **over)))
        db = sqlite3.connect(str(self.state / "index.db"))
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS runs(started TEXT, kind TEXT, ok INTEGER, stats TEXT)")
            db.execute("DELETE FROM runs")
            for ago, stats in rows:
                t = datetime.fromtimestamp(now - ago * 3600, timezone.utc).isoformat()
                db.execute("INSERT INTO runs VALUES (?, 'job', 1, ?)", (t, json.dumps(stats)))
        db.close()
        return env

    def nights(self, hours=5):
        """Night hours that ended an hour ago, so each check meets whole nights whatever the time is."""
        end = datetime.now(PARIS) - timedelta(hours=1)
        spec = "%s-%s" % ((end - timedelta(hours=hours)).strftime("%H:%M"), end.strftime("%H:%M"))
        return dict(NIGHT, night=spec), W.hours(spec)

    LIGHT = {"mode": "light", "reason": "night_hours"}

    def test_the_alert_comes_after_the_second_missed_night_not_the_first(self):
        schedule, words = self.nights()
        rows = [(0.2, self.LIGHT)]
        self.assertIsNone(W.missed(self.waits(schedule, 20, rows)))              # one night
        env = self.waits(schedule, 45, rows)
        subject, body = W.missed(env)
        self.assertEqual(subject, "the first index didn't run in the last two nights (%s)" % words)
        self.assertEqual(body, "The Mac was asleep. `hayfind status` says more. To change the hours: hayfind schedule "
                               "set night=23:00-07:00 --apply")
        W.told(env)
        self.decide(env)                                                         # the next tick keeps the note
        self.assertIsNone(W.missed(env))
        self.coverage(4, 5, completed=None)
        self.decide(env)                                                         # it moved on: counts from here
        self.assertFalse(json.loads((self.state / "run" / SC.WAITING).read_text())["told"])

    def test_a_night_that_was_already_running_isnt_a_missed_one(self):
        schedule, _ = self.nights()                                              # over 1 and 25 hours ago, 5 hours each
        rows = [(0.2, self.LIGHT)]
        self.assertIsNone(W.missed(self.waits(schedule, 27, rows)))              # waiting since the middle of the first
        self.assertIsNotNone(W.missed(self.waits(schedule, 31, rows)))

    def test_the_alerts_reason_is_what_the_nights_runs_met(self):
        schedule, _ = self.nights()
        for stats, want in (({"mode": "defer", "reason": "battery"}, "The Mac was on battery. "),
                            ({"mode": "defer", "reason": "low_power"}, "Low Power Mode was on. "),
                            ({"mode": "light", "reason": "memory"}, "Not enough memory was free: it needs 8 GB. "),
                            ({"mode": "defer", "reason": "thermal"}, "The Mac was too hot. "),
                            ({"mode": "heavy", "reason": "night", "stopped": "thermal"}, "The Mac was too hot. "),
                            ({"mode": "heavy", "reason": "night"}, "`hayfind status` says more.")):   # not known
            rows = [(3, stats), (4, stats), (27, stats), (0.2, self.LIGHT)]
            self.assertTrue(W.missed(self.waits(schedule, 45, rows))[1].startswith(want), stats)
        quiet = dict(schedule, quiet_hours=(lambda a, b: "%s-%s" % (a, b))(*schedule["night"].split("-")))
        self.assertTrue(W.missed(self.waits(quiet, 45, [(0.2, self.LIGHT)]))[1].startswith(W.QUIET_COVERS + ". "))

    def test_without_night_hours_two_days_count(self):
        rows = [(h, {"mode": "light", "reason": "user_active"}) for h in (0.2, 5, 20, 40)]
        self.assertIsNone(W.missed(self.waits(None, 47, rows)))
        self.assertEqual(W.missed(self.waits(None, 49, rows)),
                         ("the first index hasn't moved on for two days", "The Mac was in use. `hayfind status` says "
                          "more. To do it now: hayfind run now"))
        self.assertEqual(W.missed(self.waits({"big": "idle", "new": "idle"}, 49, rows, 90, 6, "x")),
                         ("new text has waited two days before it can be found by meaning", "The Mac was in use. Its "
                          "exact words can be found already. `hayfind status` says more."))

    def test_no_alert_that_was_chosen_or_that_another_one_covers(self):
        rows = [(0.2, {"mode": "light", "reason": "policy_light"})]
        self.assertIsNone(W.missed(self.waits({"big": "never", "new": "now"}, 99, rows)))
        self.assertIsNone(W.missed(self.waits(None, 99, [(31, rows[0][1])])))    # no run at all: the job is stale
        env = self.waits(None, 99, rows)
        self.assertIsNotNone(W.missed(env))
        eff = config.effective(config.load(env=env), env=env)
        SC.pause(eff, time.time() + 60)
        self.assertIsNone(W.missed(env))
        self.assertTrue(W.paused_lately(env))
        SC.pause(eff, None)
        self.assertEqual([W.paused_lately(env, h) for h in (None, 29, 31)], [True, True, False])
        self.profile_again(env, {"big": "night", "new": "now"})                  # another schedule since
        self.assertIsNone(W.missed(env))

    def profile_again(self, env, schedule):
        (self.tmp / "profile.json").write_text(json.dumps({"contract": "profile", "contract_version": 1,
                                                           "schedule": schedule}))

    def test_the_freshness_check_sends_it_once(self):
        env = self.waits(None, 99, [(0.2, {"mode": "light", "reason": "user_active"})])
        env.update(HAYFIND_DRY_MAIL="1", PATH="/usr/bin:/bin:/usr/sbin:/sbin", _HAYFIND_LAUNCHCTL="/usr/bin/true")

        def check():
            return subprocess.run(["/bin/bash", str(LIBEXEC / "freshness_check.sh")], env=env, capture_output=True,
                                  text=True, timeout=120)
        first = check()
        self.assertIn("PROBLEM: the first index hasn't moved on for two days — The Mac was in use.", first.stdout,
                      first.stderr)
        self.assertNotIn("hasn't moved on", check().stdout)

    def test_two_days_on_battery_are_one_alert_and_it_says_why(self):
        rows = [(h, {"mode": "defer", "reason": "battery"}) for h in (0.2, 5, 20, 40)]
        for more in ([], [(60, {"mode": "light", "reason": "idle"})]):
            env = self.waits(None, 99, rows + more, told=False)
            env.update(HAYFIND_DRY_MAIL="1", PATH="/usr/bin:/bin:/usr/sbin:/sbin", _HAYFIND_LAUNCHCTL="/usr/bin/true")
            r = subprocess.run(["/bin/bash", str(LIBEXEC / "freshness_check.sh")], env=env, capture_output=True,
                               text=True, timeout=120)
            self.assertIn("The Mac was on battery.", r.stdout, r.stderr)
            self.assertNotIn("index job", r.stdout)                              # "never succeeded" or "stale" as well

    def test_quiet_hours_are_said_before_heat(self):
        quiet = {"quiet_hours": "22:00-07:00"}
        self.coverage(6, 0, completed="2026-12-20T10:00:00Z")                    # only files to read are left
        for fakes, code in (({"HAYFIND_FAKE_THERMAL": "serious"}, "quiet"), ({}, "quiet")):
            self.assertEqual(W.now(self.look(quiet, now="23:00", **fakes))["code"], code)

    def call_in(self, env, body, **args):
        with mock.patch.dict(os.environ, env, clear=True):
            return self.call(body, **args)

    def test_a_pause_made_longer_counts_from_when_it_began(self):
        env, now = self.waits(None, 1, [(40, {"mode": "light", "reason": "idle"})]), time.time()
        eff = config.effective(config.load(env=env), env=env)
        hour = 3600.0
        for gap in (-1, 0.5):                            # set again while it lasts, and half an hour after its end
            SC._unlink(SC._run_file(eff, SC.PAUSE))
            SC.pause(eff, now - (4 + gap) * hour, now=now - 40 * hour)
            SC.pause(eff, now - 1 * hour, now=now - 4 * hour)
            self.assertEqual([W.paused_lately(env, h) for h in (41, 69, 71)], [True, True, False], gap)
        SC._unlink(SC._run_file(eff, SC.PAUSE))
        SC.pause(eff, now - 30 * hour, now=now - 40 * hour)
        SC.pause(eff, now - 1 * hour, now=now - 4 * hour)                        # a day between them: a pause of its own
        self.assertFalse(W.paused_lately(env, 41))

    def test_a_pause_isnt_a_dead_job(self):
        env = self.waits(None, 1, [(40, {"mode": "light", "reason": "idle"})])
        env.update(HAYFIND_DRY_MAIL="1", PATH="/usr/bin:/bin:/usr/sbin:/sbin", _HAYFIND_LAUNCHCTL="/usr/bin/true")
        eff = config.effective(config.load(env=env), env=env)
        now = time.time()
        # Paused now; a pause that ended just now and had begun when the job was alive; one that began a minute ago.
        for began, ended, stale in ((0, False, False), (35, True, False), (1 / 60, True, True)):
            SC.pause(eff, now + 3600, now=now - began * 3600)
            if ended:
                self.assertEqual(self.call_in(env, SC.cmd_pause, until="off")[0], 0)
                self.assertIsNone(SC.pause_until(eff))
            r = subprocess.run(["/bin/bash", str(LIBEXEC / "freshness_check.sh")], env=env, capture_output=True,
                               text=True, timeout=120)
            self.assertEqual("index job stale" in r.stdout, stale, r.stdout + r.stderr)
