"""_profile_store_checks.py: the checks of the profile's one writer, run on both Pythons (test_s_profile_store.py and
test_v_profile_store.py).

Each test has a home of its own in a temp folder, with invented settings. The kill tests end a forked child at every
file call of a write in turn, before and after the call; the full-disk tests let every such call fail in turn.
"""
from __future__ import annotations

import contextlib
import errno
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

from _harness import SRC

from hayfind import config
from hayfind import profile_store as S
from hayfind import statefolder

OLD = {"contract": "profile", "contract_version": 1, "roots": ["~/Papers"], "exclude": {"paths": ["~/Papers/old"]},
       "tier": "small", "kept_by_me": {"a": [1, None]}}
CALLS = ("open", "replace", "link", "unlink", "fsync")
ROWS = [{"path": "~/Papers", "index": True}, {"path": "~/Papers/old", "index": False}]


def tier(name):
    def change(d):
        d["tier"] = name
        return d
    return change


def rows(*more):
    def change(d):
        d.pop("roots", None)
        d.get("exclude", {}).pop("paths", None)
        d.update(locations=ROWS + list(more), id_roots=["~/Papers"])
        return d
    return change


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-store-"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.path = os.path.join(self.home, ".config", "hayfind", "profile.json")
        self.state = os.path.join(self.home, ".hayfind")
        os.makedirs(os.path.dirname(self.path))
        os.makedirs(self.state, 0o700)
        self.env = {"HOME": self.home, "HAYFIND_HOME": self.state}
        self.put(OLD)

    def put(self, obj, path=None):
        with open(path or self.path, "w", encoding="utf-8") as f:
            f.write(obj if isinstance(obj, str) else json.dumps(obj))

    def bytes(self, path=None):
        with open(path or self.path, "rb") as f:
            return f.read()

    def data(self):
        return json.loads(self.bytes().decode("utf-8"))

    def mutate(self, change, who="a test", **kw):
        return S.mutate(change, who, env=self.env, **kw)

    def read(self):
        return S.read(env=self.env)

    def history(self):
        return S.history(self.env)

    def is_yes(self):
        return S.accepted(self.env) is not None and S.accepted(self.env) == S.rules_now(env=self.env)

    def say_yes(self, change=rows()):
        return self.mutate(change, seen=self.read(), yes=True)

    def litter(self):
        return [os.path.join(d, n) for d, _s, names in os.walk(self.home) for n in names if n.endswith(S._NEW)]


class TestTheWrite(Case):
    def test_a_change_keeps_every_other_key(self):
        done = self.mutate(tier("medium"))
        self.assertTrue(done.changed)
        self.assertEqual(done.changes, {"tier": {"was": "small", "now": "medium"}})
        self.assertEqual(self.data(), dict(OLD, tier="medium"))
        self.assertEqual(self.litter(), [])

    def test_nothing_changed_writes_nothing(self):
        before = os.stat(self.path)
        self.assertFalse(self.mutate(tier("small")).changed)
        self.assertEqual(os.stat(self.path).st_ino, before.st_ino)
        self.assertEqual((self.history(), S.kept(self.env)), ([], []))

    def test_a_profile_that_would_not_load_is_not_written(self):
        before = self.bytes()
        with self.assertRaises(config.ProfileError):
            self.mutate(tier(7))
        self.assertEqual((self.bytes(), self.history()), (before, []))

    def test_what_the_change_raises_comes_through(self):
        def change(d):
            raise KeyError("mine")
        with self.assertRaises(KeyError):
            self.mutate(change)
        self.assertEqual(self.mutate(tier("medium")).changed, True)             # and the lock is free again

    def test_a_link_keeps_naming_its_file_and_the_file_its_mode(self):
        real = os.path.join(self.tmp, "elsewhere", "p.json")
        os.makedirs(os.path.dirname(real))
        os.rename(self.path, real)
        os.chmod(real, 0o640)
        os.symlink(real, self.path)
        self.mutate(tier("medium"))
        self.assertEqual((os.readlink(self.path), stat.S_IMODE(os.stat(real).st_mode)), (real, 0o640))
        self.assertEqual(self.data()["tier"], "medium")

    def test_no_profile_yet(self):
        shutil.rmtree(os.path.join(self.home, ".config"))
        self.assertFalse(self.mutate(lambda d: d).changed)
        self.assertFalse(os.path.exists(self.path))
        self.mutate(tier("medium"))
        self.assertEqual(self.data(), {"contract": "profile", "contract_version": 1, "tier": "medium"})
        self.assertEqual((stat.S_IMODE(os.stat(self.path).st_mode),
                          stat.S_IMODE(os.stat(os.path.dirname(self.path)).st_mode)), (0o600, 0o700))

    def test_a_named_profile_that_is_missing_is_refused_and_nothing_is_made(self):
        self.env["HAYFIND_PROFILE"] = os.path.join(self.tmp, "not", "there.json")
        with self.assertRaises(config.ProfileError):
            self.mutate(tier("medium"))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "not")))

    def test_create_writes_only_where_nothing_is(self):
        self.assertIsNone(S.create(OLD, "setup", env=self.env))
        os.unlink(self.path)
        os.symlink(os.path.join(self.tmp, "gone"), self.path)
        self.assertIsNone(S.create(OLD, "setup", env=self.env))
        os.unlink(self.path)
        with mock.patch.object(os.path, "lexists", lambda p: False):         # it comes between the look and the write
            self.put({"contract": "profile", "tier": "medium"})
            self.assertIsNone(S.create(OLD, "setup", env=self.env))
        self.assertEqual(self.data()["tier"], "medium")
        os.unlink(self.path)
        self.assertTrue(S.create(OLD, "setup", env=self.env).changed)
        self.assertEqual((self.data(), self.history()[-1]["who"]), (OLD, "setup"))

    def test_without_a_state_folder_the_profile_is_written_and_a_yes_is_not(self):
        shutil.rmtree(self.state)
        with self.assertRaises(statefolder.Missing):
            self.say_yes()
        self.assertEqual(self.data(), OLD)
        self.mutate(tier("medium"))
        self.assertEqual((self.data()["tier"], os.path.exists(self.state)), ("medium", False))

    def test_the_first_rows_make_it_version_2(self):
        self.mutate(rows())
        self.assertEqual((self.data()["contract_version"], self.data()["kept_by_me"]), (2, OLD["kept_by_me"]))
        self.mutate(tier("medium"))
        self.assertEqual(self.data()["contract_version"], 2)

    def test_a_pattern_beside_the_old_keys_counts_with_the_first_rows(self):
        """Beside `roots` it's passed over with a word, as any pattern is. The first rows would make it count."""
        self.put(dict(OLD, exclude={"paths": [], "patterns": ["[2024-11]*"]}))
        before = self.bytes()
        self.assertIn("exclude.patterns counts only beside locations (ignored)", self.read().profile.warnings)
        with self.assertRaises(config.ProfileError) as c:
            self.mutate(rows())
        self.assertIn("The range '4-1' in it runs backwards", str(c.exception))
        self.assertEqual(self.bytes(), before)

    def test_write_time_checks_run_for_their_keys_alone(self):
        asked = []

        def check(prof):
            asked.append(prof.get("tier"))
            return "no" if prof.get("tier") == "medium" else None
        with mock.patch.object(S, "CHECKS", ((("tier", "schedule.night"), "hayfind.profile_store:_a_check"),)), \
                mock.patch.object(S, "_a_check", check, create=True):
            self.mutate(lambda d: dict(d, exclude={"paths": []}))
            self.assertEqual(asked, [])
            with self.assertRaises(S.Refused) as cm:
                self.mutate(tier("medium"))
            os.unlink(self.path)                         # the first profile meets the same ones
            with self.assertRaises(S.Refused):
                S.create(dict(OLD, tier="medium"), "setup", env=self.env)
            self.assertFalse(os.path.lexists(self.path))
            self.assertTrue(S.create(OLD, "setup", env=self.env).changed)
        self.assertEqual((str(cm.exception), asked, self.data()["tier"]),
                         ("no", ["medium", "medium", "small"], "small"))


class TestNoChangeIsLost(Case):
    def test_many_writers_at_once(self):
        code = ("import sys; sys.path[:0] = [%r]\n"
                "from hayfind import profile_store as S\n"
                "def add(d, n=sys.argv[1]):\n"
                "    d.setdefault('exclude', {}).setdefault('paths', []).append('/x/' + n)\n"
                "    return d\n"
                "sys.stdin.readline()\n"
                "for i in range(3): S.mutate(lambda d: add(d, '%%s-%%d' %% (sys.argv[1], i)), 'p' + sys.argv[1])\n"
                % str(SRC))
        kids = [subprocess.Popen([sys.executable, "-B", "-c", code, str(i)], env=self.env, stdin=subprocess.PIPE)
                for i in range(6)]
        for k in kids:
            k.stdin.write(b"\n")
            k.stdin.flush()
        for k in kids:
            k.stdin.close()
            self.assertEqual(k.wait(60), 0)
        want = ["~/Papers/old"] + ["/x/%d-%d" % (i, j) for i in range(6) for j in range(3)]
        self.assertEqual(sorted(self.data()["exclude"]["paths"]), sorted(want))
        self.assertEqual([e["done"] for e in self.history()], [True] * 18)
        self.assertEqual(len(S.kept(self.env)), S.KEEP + 1)

    def test_an_editor_that_saves_during_a_write_is_kept(self):
        def change(d):
            if d["tier"] == "small":
                self.put(dict(OLD, tier="large", roots=["~/Other"]))      # the editor, after the read
            d["exclude"] = {"paths": []}
            return d
        self.mutate(change)
        self.assertEqual(self.data(), dict(OLD, tier="large", roots=["~/Other"], exclude={"paths": []}))

    def test_changed_while_the_question_waited(self):
        seen = self.read()
        self.mutate(tier("medium"), who="set-tier")
        before = self.bytes()
        for yes in (True, False):
            with self.assertRaises(S.Changed) as cm:
                self.mutate(rows(), seen=seen, yes=yes)
        self.assertEqual((self.bytes(), S.accepted(self.env)), (before, None))
        self.assertEqual(cm.exception.text("hayfind config undo"), "Your settings changed while this question was open,"
                                                                   " so nothing was applied. Run it again: "
                                                                   "hayfind config undo")

    def test_changed_after_the_look_is_refused_with_the_yes_taken_back(self):
        seen, real = self.read(), S._bytes

        def late(p):
            if p == self.path:
                self.put(dict(OLD, tier="medium"))
            return real(p)
        with mock.patch.object(S, "_bytes", late), self.assertRaises(S.Changed):
            self.mutate(rows(), seen=seen, yes=True)
        self.assertEqual((self.data()["tier"], S.accepted(self.env)), ("medium", None))
        self.assertEqual((self.history()[-1]["done"], self.litter()), (False, []))

    def test_the_lock_is_waited_for_and_gives_up(self):
        with S._locked(self.path), mock.patch.object(S, "LOCK_WAIT", 0.1):
            with self.assertRaises(S.Busy):
                self.mutate(tier("medium"))
        with S._locked(self.path):
            t = threading.Thread(target=self.mutate, args=(tier("medium"),))
            t.start()
            t.join(0.2)
            self.assertTrue(t.is_alive())
        t.join(20)
        self.assertEqual(self.data()["tier"], "medium")

    def test_two_profiles_with_one_state_folder_take_turns(self):
        other = os.path.join(self.home, "other", "profile.json")
        os.mkdir(os.path.dirname(other))
        self.put(OLD, other)
        with S._locked(self.path, self.env), mock.patch.object(S, "LOCK_WAIT", 0.1):
            with self.assertRaises(S.Busy):
                S.mutate(tier("medium"), "a test", env=dict(self.env, HAYFIND_PROFILE=other))
            with self.assertRaises(S.Busy):
                S.forgotten_in_016(self.env)
        with S._locked(other, self.env), mock.patch.object(S, "LOCK_WAIT", 0.1), self.assertRaises(S.Busy):
            self.mutate(tier("medium"))

    def test_a_profile_in_the_state_folder_itself(self):
        here = os.path.join(self.state, "profile.json")
        self.put(OLD, here)
        with mock.patch.object(S, "LOCK_WAIT", 0.1):
            self.assertTrue(S.mutate(tier("medium"), "a test", env=dict(self.env, HAYFIND_PROFILE=here)).changed)

    def test_two_names_of_one_profile_share_the_lock(self):
        other = os.path.join(self.tmp, "link.json")
        os.symlink(self.path, other)
        with S._locked(other), mock.patch.object(S, "LOCK_WAIT", 0.1), self.assertRaises(S.Busy):
            self.mutate(tier("medium"))


class TestCutOff(Case):
    """A write that ends at any file call: the profile is the old or the new one, and the history says which."""

    def setUp(self):
        Case.setUp(self)
        self.say_yes()                                   # a profile with a history, a kept copy and a yes
        self.saved = os.path.join(self.tmp, "saved")
        shutil.copytree(self.home, self.saved, symlinks=True)

    def again(self):
        shutil.rmtree(self.home)
        shutil.copytree(self.saved, self.home, symlinks=True)

    def calls(self, act, at):
        """os's file calls, counted; act(before) runs around call number `at`."""
        n = [0]
        stack = contextlib.ExitStack()

        def wrap(name, real):
            def call(*a, **k):
                n[0] += 1
                mine = n[0] == at
                if mine:
                    act(True)
                out = real(*a, **k)
                if mine:
                    act(False)
                return out
            return call
        for name in CALLS:
            stack.enter_context(mock.patch.object(os, name, wrap(name, getattr(os, name))))
        return stack, n

    def write(self, yes):
        change = rows({"path": "~/Papers/new", "index": False})
        self.mutate(change, "cut", seen=self.read(), yes=yes)

    def count(self, yes):
        stack, n = self.calls(lambda before: None, 0)
        with stack:
            self.write(yes)
        return n[0]

    def judge(self, old, new, yes, where):
        now = self.bytes()
        self.assertIn(now, (old, new), where)
        entries = self.history()
        if entries[-1]["who"] == "cut":
            self.assertIs(entries[-1]["done"], now == new, where)
        else:
            self.assertEqual(now, old, where)            # nothing written that no line tells of
        if self.is_yes() and now == new:
            self.assertTrue(yes, where)                  # a yes for the new rules was said
        self.assertFalse(S.changed_since(self.env), where)
        self.mutate(tier("medium"), "after")               # and the next write goes on from there
        self.assertEqual(self.data(), dict(json.loads(now.decode("utf-8")), tier="medium"), where)
        entries = self.history()
        self.assertEqual([e["who"] for e in entries if e["who"] is None], [], where)
        self.assertEqual(entries[-1]["before"], S._digest(now), where)
        self.assertEqual(self.litter(), [], where)
        self.assertTrue(S._has_old_form(S._digest(self.bytes()), self.data(), self.env), where)
        self.assertIn(S._digest(old), [k.digest for k in S.kept(self.env)], where)

    def test_killed_at_every_step(self):
        for yes in (False, True):
            old = self.bytes()
            steps = self.count(yes)
            new = self.bytes()
            self.assertGreater(steps, 12)
            seen = set()
            for at in range(1, steps + 1):
                for before in (True, False):
                    self.again()
                    pid = os.fork()
                    if not pid:
                        try:
                            stack, _n = self.calls(lambda b, w=before: os._exit(9) if b == w else None, at)
                            with stack:
                                self.write(yes)
                        finally:
                            os._exit(1)
                    self.assertEqual(os.waitpid(pid, 0)[1] >> 8, 9)
                    seen.add(self.bytes() == new)
                    self.judge(old, new, yes, "yes=%s, call %d, %s" % (yes, at, "before" if before else "after"))
            self.assertEqual(seen, {True, False})
            self.again()

    def test_every_call_fails_in_turn(self):
        def full(before):
            if before:
                raise OSError(errno.ENOSPC, "No space left on device")
        for yes in (False, True):
            old = self.bytes()
            steps = self.count(yes)
            new = self.bytes()
            for at in range(1, steps + 1):
                self.again()
                where = "yes=%s, call %d" % (yes, at)
                stack, _n = self.calls(full, at)
                try:
                    with stack:
                        self.write(yes)
                except (OSError, config.ProfileError):
                    self.assertEqual(self.bytes(), old, where)
                else:
                    self.assertEqual(self.bytes(), new, where)
                self.judge(old, new, yes, where)
            self.again()

    def test_a_disk_that_stays_full(self):
        def broken(fd, *a):
            raise OSError(errno.ENOSPC, "No space left on device")
        old = self.bytes()
        with mock.patch.object(os, "fsync", broken), self.assertRaises(OSError):
            self.write(True)
        self.assertEqual((self.bytes(), self.is_yes()), (old, True))         # the yes from before stands
        self.assertEqual(self.litter(), [])


class TestTheYes(Case):
    def test_only_a_shown_change_sets_it(self):
        with self.assertRaises(ValueError):
            self.mutate(rows(), yes=True)
        self.mutate(rows())
        self.assertIsNone(S.accepted(self.env))
        self.say_yes(lambda d: d)                        # said yes to the rules as they are: nothing else changes
        self.assertTrue(self.is_yes())
        self.assertEqual([(e["yes"], e["changes"] == {}, e["done"]) for e in self.history()],
                         [(False, False, True), (True, True, True)])

    def test_another_setting_leaves_it(self):
        self.say_yes()
        self.mutate(tier("medium"))
        self.assertTrue(self.is_yes())

    def test_a_change_of_the_rules_without_a_yes_ends_it_for_good(self):
        self.say_yes()
        self.mutate(rows({"path": "~/Papers/new", "index": False}))
        self.assertIsNone(S.accepted(self.env))
        self.mutate(rows())                              # the accepted rules again, but nobody said yes this time
        self.assertIsNone(S.accepted(self.env))

    def test_a_hand_edit_is_no_yes(self):
        self.say_yes()
        good = self.bytes()
        bad = json.loads(good.decode("utf-8"))
        bad["locations"][0]["path"] = "~/Papres"
        for then in (lambda: self.mutate(tier("medium"), "set-tier"), lambda: S.after_hand_edit(self.env)):
            self.put(bad)
            self.assertFalse(self.is_yes())
            then()
            self.assertFalse(self.is_yes())
            self.put(good.decode("utf-8"))               # back by hand: what came in meanwhile had no yes
            self.assertFalse(self.is_yes())
            self.say_yes(lambda d: d)

    def test_an_older_profile_copied_over_is_no_yes(self):
        self.say_yes()
        self.say_yes(rows({"path": "~/Papers/new", "index": False}))
        older = [k for k in S.kept(self.env) if S.open_kept(k, self.env).data.get("locations") == ROWS][0]
        shutil.copyfile(older.path, self.path)
        self.assertFalse(self.is_yes())
        self.mutate(tier("medium"), "set-tier")
        self.assertFalse(self.is_yes())

    def test_a_naming_list_changed_by_hand_ends_it(self):
        for names in (["~"], ["~/Papers", "~/Papers/old"]):             # also with folders the rows name anyway
            self.say_yes()                               # another naming list gives every document another name
            self.put(dict(self.data(), id_roots=names))
            self.assertFalse(self.is_yes())
            S.after_hand_edit(self.env)
            self.assertIsNone(S.accepted(self.env))

    def test_a_folder_that_leads_elsewhere_ends_it(self):
        home = config.expand("~", self.env)
        for n in ("One", "Two"):
            os.makedirs(os.path.join(home, n))
        link = os.path.join(home, "Current")
        for index in (True, False):
            os.symlink("One", link)
            self.say_yes(rows({"path": "~/Current", "index": index}))
            self.assertTrue(self.is_yes())
            os.unlink(link)
            os.symlink("Two", link)                      # not a word of the profile has changed
            self.assertFalse(self.is_yes())
            os.unlink(link)

    def test_two_links_that_change_places_end_it(self):
        one, two = [os.path.join(self.home, n) for n in ("one", "two")]
        for real in ("Read", "Private"):
            os.mkdir(os.path.join(self.home, real))
        os.symlink("Read", one)
        os.symlink("Private", two)
        self.say_yes(rows({"path": "~/one", "index": True}, {"path": "~/two", "index": False}))
        self.assertTrue(self.is_yes())
        os.unlink(one)
        os.unlink(two)
        os.symlink("Private", one)
        os.symlink("Read", two)
        self.assertFalse(self.is_yes())
        S.after_hand_edit(self.env)                      # the profile is the same, but this ends the yes for good
        self.assertIsNone(S.accepted(self.env))

    def test_a_hand_edit_nobody_can_note_ends_it_all_the_same(self):
        settings = os.path.join(self.state, S.SETTINGS)
        full = OSError(errno.ENOSPC, "x")

        @contextlib.contextmanager
        def closed():                                    # nothing can be made in the folder or taken out of it
            os.chmod(settings, 0o500)
            try:
                yield
            finally:
                os.chmod(settings, 0o700)
        for how in (lambda: mock.patch.object(S, "_append", side_effect=full),
                    lambda: mock.patch.object(S, "_put", side_effect=full),
                    lambda: mock.patch.object(S, "_locked", side_effect=S.Busy()),
                    lambda: mock.patch.object(S, "_lines", side_effect=PermissionError(errno.EACCES, "x")), closed):
            self.say_yes()
            good = self.bytes().decode("utf-8")
            self.assertTrue(self.is_yes())
            self.mutate(tier("medium"))
            self.put(dict(self.data(), locations=ROWS[:1]))
            with how(), self.assertRaises(OSError):
                S.after_hand_edit(self.env)
            self.put(good)                               # the old rules by hand, before anything was noted
            self.assertFalse(self.is_yes())
            self.assertIsNone(S.accepted(self.env))

    def test_a_time_without_a_profile_ends_it(self):
        for profile in (rows(), lambda d: {"contract": "profile"}):      # also a yes for the same rules as without a profile
            for busy in (False, True):
                self.say_yes(profile)
                good = self.bytes().decode("utf-8")
                shutil.rmtree(os.path.dirname(self.path))
                if busy:
                    with mock.patch.object(S, "_state_locked", side_effect=S.Busy()), self.assertRaises(S.Busy):
                        S.after_hand_edit(self.env)
                else:
                    self.assertFalse(S.after_hand_edit(self.env))
                self.assertFalse(os.path.exists(os.path.dirname(self.path)))         # and nothing is made
                os.mkdir(os.path.dirname(self.path))
                self.put(good)
                S.after_hand_edit(self.env)
                self.assertIsNone(S.accepted(self.env))

    def test_a_profile_written_meanwhile_keeps_its_yes(self):
        self.say_yes()
        real, turns = S.read, []

        def read(*a, **kw):                              # the first look finds none, the one under the lock does
            turns.append(1)
            return S.Seen(self.path, None, {}, None, None) if len(turns) == 1 else real(*a, **kw)
        with mock.patch.object(S, "read", read):
            self.assertFalse(S.after_hand_edit(self.env))
        self.assertTrue(self.is_yes())

    def test_a_yes_that_is_a_link_empties_no_other_file(self):
        self.say_yes()
        yes = os.path.join(self.state, S.SETTINGS, S.ACCEPTED)
        other = os.path.join(self.tmp, "other.json")
        os.rename(yes, other)
        os.symlink(other, yes)
        was = self.bytes(other)
        self.put(dict(self.data(), locations=ROWS[:1]))
        with mock.patch.object(S, "_append", side_effect=OSError(errno.ENOSPC, "x")), \
                mock.patch.object(S, "_set_yes", side_effect=PermissionError(errno.EACCES, "x")), \
                self.assertRaises(OSError):
            S.after_hand_edit(self.env)
        self.assertEqual(self.bytes(other), was)
        self.assertTrue(os.path.islink(yes))

    def test_a_hand_edit_that_cant_be_noted_leaves_a_yes_for_these_rules(self):
        self.say_yes()
        self.put(dict(self.data(), tier="medium"))
        with mock.patch.object(S, "_append", side_effect=OSError(errno.ENOSPC, "x")), self.assertRaises(OSError):
            S.after_hand_edit(self.env)
        self.assertTrue(self.is_yes())

    def test_a_yes_file_that_says_nothing(self):
        for junk in ("", "[]", "{", '{"rules": 5}'):
            self.say_yes(rows())
            self.put(junk, os.path.join(self.state, S.SETTINGS, S.ACCEPTED))
            self.assertIsNone(S.accepted(self.env))


class TestHistory(Case):
    def test_modes_and_places(self):
        self.say_yes()
        base = os.path.join(self.state, S.SETTINGS)
        self.assertEqual(sorted(os.listdir(base)), [S.ACCEPTED, S.BEFORE, S.OLD_FORM_OF, S.HISTORY, S.KEPT])
        for d, _s, names in os.walk(base):
            self.assertEqual(stat.S_IMODE(os.stat(d).st_mode), 0o700)
            for n in names:
                self.assertEqual(stat.S_IMODE(os.stat(os.path.join(d, n)).st_mode), 0o600, n)
        self.assertEqual(S.folder(S.PLANS, self.env), os.path.join(base, "plans"))

    def test_a_hand_edit_gets_an_entry_of_its_own(self):
        self.mutate(tier("medium"))
        self.put(dict(OLD, tier="large"))
        self.assertTrue(S.changed_since(self.env))
        self.assertTrue(S.after_hand_edit(self.env))
        self.assertFalse(S.after_hand_edit(self.env))
        self.assertFalse(S.changed_since(self.env))
        self.assertEqual([(e["who"], e["changes"]) for e in self.history()][-1],
                         (None, {"tier": {"was": "medium", "now": "large"}}))
        self.assertEqual(self.history()[-1]["done"], True)
        self.put(dict(OLD, tier="small"))
        self.mutate(tier("medium"), "set-tier")            # noticed by a write as well
        self.assertEqual([e["who"] for e in self.history()][-2:], [None, "set-tier"])

    def test_ten_old_profiles_beside_the_one_in_force(self):
        for i in range(15):
            self.mutate(lambda d, i=i: dict(d, roots=["/r%d" % i]))
        have = [S.open_kept(k, self.env).data["roots"] for k in S.kept(self.env)]
        self.assertEqual(have, [["/r%d" % i] for i in range(14, 3, -1)])
        self.assertEqual(S.last_good(self.env)[1].data["roots"], ["/r13"])

    def test_the_profile_from_before_the_rows_stays(self):
        self.assertIsNone(S.before_locations(self.env))
        old = self.bytes()
        self.mutate(rows())
        for i in range(12):
            self.mutate(lambda d, i=i: dict(d, tier=("medium", "small")[i % 2]))
        self.mutate(lambda d: dict(OLD))                 # undone, and moved again
        self.mutate(rows())
        self.assertEqual(self.bytes(os.path.join(self.state, S.SETTINGS, S.BEFORE)), old)
        self.assertEqual(S.before_locations(self.env).data, OLD)

    def test_what_a_broken_profile_leaves(self):
        self.mutate(tier("medium"))
        self.put('{"contract": "profile", "tier": ')
        seen = self.read()
        self.assertEqual((seen.error.code, seen.data, seen.profile), ("not_json", None, None))
        self.assertFalse(S.after_hand_edit(self.env))
        with self.assertRaises(config.ProfileError):
            self.mutate(tier("small"))
        k, good = S.last_good(self.env)
        self.assertEqual(good.data["tier"], "medium")
        self.mutate(lambda d: good.data, "undo", seen=seen, broken=True)
        self.assertEqual((self.data(), self.history()[-1]["done"]), (dict(OLD, tier="medium"), True))

    def test_a_yes_whose_write_was_cut_off_is_taken_back(self):
        for next_ in (lambda: S.after_hand_edit(self.env), lambda: self.mutate(tier("large"))):
            self.put(OLD)
            S.after_hand_edit(self.env)
            pid = os.fork()
            if not pid:
                try:
                    with mock.patch.object(S, "_swap", lambda *_a: os._exit(9)):
                        self.mutate(tier("medium"), seen=self.read(), yes=True)
                finally:
                    os._exit(1)
            self.assertEqual(os.waitpid(pid, 0)[1] >> 8, 9)
            self.assertEqual(S.accepted(self.env), S.rules_now(self.read().profile, self.env))     # for these rules
            next_()
            self.assertIsNone(S.accepted(self.env))

    def test_the_first_write_ever_keeps_the_profile_from_before(self):
        was = self.bytes()
        S.after_hand_edit(self.env)
        shutil.rmtree(os.path.join(self.state, S.SETTINGS))
        real, had = S._append, []

        def append(entry, env):
            had.append([k.digest for k in S.kept(env)])
            return real(entry, env)
        with mock.patch.object(S, "_append", append):
            self.mutate(tier("medium"))
        self.assertEqual(had[0], [S._digest(was)])       # before anything is noted or written

    def test_a_kept_profile_that_was_changed_is_not_offered(self):
        self.mutate(tier("medium"))
        first = S.kept(self.env)[-1]
        self.put(dict(OLD, tier="large"), first.path)
        self.assertIsNone(S.last_good(self.env))

    def test_a_key_set_to_null_is_named(self):
        done = self.mutate(lambda d: dict(d, exclude=dict(d["exclude"], marker_file=None)))
        self.assertEqual(done.changes, {"exclude.marker_file": {"was": None, "now": None}})

    def test_half_a_surrogate_pair_stops_nothing(self):
        self.put(json.dumps(dict(OLD, note="\ud800")))
        good = self.data()
        self.assertTrue(self.mutate(tier("medium")).changed)
        self.assertEqual(self.data(), dict(OLD, note="\ud800", tier="medium"))
        self.put(json.dumps(dict(OLD, note="\udbff")))
        self.assertTrue(S.after_hand_edit(self.env))
        self.mutate(lambda d: good, seen=self.read(), broken=True)
        self.assertEqual(self.data(), good)

    def test_a_broken_profile_of_the_new_form_is_never_the_one_from_before(self):
        self.put({"contract": "profile", "contract_version": 2, "tier": "small"})
        self.mutate(lambda d: rows()(json.loads(json.dumps(OLD))), seen=self.read(), broken=True)
        self.assertIsNone(S.before_locations(self.env))

    def test_what_a_cut_off_write_left_goes_with_the_next_collect(self):
        self.mutate(rows())
        for where, name in ((os.path.dirname(self.path), "profile.json"), (self.state, S.OLD_FORM),
                            (os.path.join(self.state, "settings"), S.BEFORE),
                            (os.path.join(self.state, "settings", "kept"), "x.json")):
            with open(os.path.join(where, ".%s.0%s" % (name, S._NEW)), "w"):
                pass
        self.assertEqual(len(self.litter()), 4)
        self.put(dict(self.data(), tier="medium"))
        self.assertTrue(S.after_hand_edit(self.env))
        self.assertEqual(self.litter(), [])

    def test_a_file_for_0_1_6_that_cant_be_put_in_its_place_leaves_nothing(self):
        real = os.replace

        def replace(a, b, **kw):
            if os.path.basename(str(b)) == S.OLD_FORM:
                raise PermissionError(errno.EACCES, "x")
            return real(a, b, **kw)
        with mock.patch.object(os, "replace", replace):
            done = self.mutate(tier("medium"))
        self.assertEqual((done.changed, done.old_form, self.litter()), (True, False, []))

    def test_lines_that_say_nothing_are_passed_over(self):
        self.mutate(tier("medium"))
        p = os.path.join(self.state, S.SETTINGS, S.HISTORY)
        with open(p, "ab") as f:
            f.write(b'null\n{"id": 5}\n{"id": "x", "at": 1}\n\xff\n{"id": "cut')
        self.mutate(tier("small"))
        self.assertEqual([e["changes"]["tier"]["now"] for e in self.history()], ["medium", "small"])


class TestTheSchedule(Case):
    """schedule.big and schedule.new beside schedule.policy, the key from before them."""

    def after(self, schedule, change):
        self.put(dict(OLD, schedule=schedule))

        def do(d):
            d["schedule"] = dict(d.get("schedule") or {}, **change)
            return d
        self.mutate(do)
        now = self.data()["schedule"]
        old = json.loads(self.bytes(os.path.join(self.state, S.OLD_FORM)).decode("utf-8"))["schedule"]
        self.assertEqual(old, dict(now, policy=old.get("policy")))
        return now, old.get("policy")

    def test_a_write_of_one_writes_both_and_takes_the_old_key_out(self):
        for had, change, want in (
                ({}, {"big": "night"}, ({"big": "night", "new": "now"}, "idle")),
                ({"policy": "light"}, {"new": "night"}, ({"big": "never", "new": "night"}, "light")),
                ({"policy": "idle", "idle_min_s": 60}, {"big": "never"},
                 ({"idle_min_s": 60, "big": "never", "new": "now"}, "light")),
                ({"policy": "off"}, {"big": "idle", "new": "now"}, ({"big": "idle", "new": "now"}, "idle")),
                # both kinds, not fitting: the old one was changed in 0.1.6 and counts
                ({"policy": "light", "big": "night", "new": "now"}, {"new": "night"},
                 ({"big": "never", "new": "night"}, "light"))):
            self.assertEqual(self.after(had, change), want, (had, change))

    def test_from_off_one_alone_is_refused(self):
        for had in ({"policy": "off"}, {"policy": "off", "big": "night", "new": "now"}):
            with self.assertRaises(S.Refused) as c:
                self.after(had, {"big": "idle"})
            self.assertEqual(str(c.exception), S.TEXT_BOTH)
            self.assertEqual(self.data()["schedule"], had)

    def test_another_change_leaves_the_schedule(self):
        for had, want in (({"policy": "off"}, None), ({"policy": "light"}, None),
                          ({"policy": "off", "big": "night", "new": "now"}, None),
                          ({"policy": "idle", "big": "night", "new": "now"}, {"big": "night", "new": "now"})):
            self.assertEqual(self.after(had, {"idle_min_s": 60})[0], dict(want or had, idle_min_s=60))

    def test_an_older_profile_brought_back_keeps_its_off(self):
        old = {"policy": "off", "big": "night", "new": "now"}
        self.put(dict(OLD, schedule={"big": "idle", "new": "now"}))
        self.mutate(lambda d: dict(d, schedule=dict(old)))
        self.assertEqual(self.data()["schedule"], old)

    def test_a_change_may_mend_a_schedule_that_cant_be_used(self):
        self.put(dict(OLD, schedule="x"))
        self.mutate(lambda d: dict(d, schedule={"big": "night"}))
        self.assertEqual(self.data()["schedule"], {"big": "night"})

    def test_undo_brings_back_one_key_alone_over_any_mistake(self):
        want = dict(OLD, schedule={"big": "night"})
        for now in ({"policy": "nigth"}, {"policy": []}, "x", {"policy": "off"}, {"policy": "light"}, None):
            with self.subTest(now=now):
                self.put(dict(OLD, schedule=now) if now is not None else OLD)
                self.mutate(lambda d: want, seen=self.read(), broken=True)
                self.assertEqual(self.data(), want)

    def test_with_schedule_says_what_no_difference_shows(self):
        d = dict(OLD, schedule={"policy": "off", "big": "idle", "new": "now"})
        self.assertEqual(S.with_schedule(d, big="idle", new="now", env=self.env)["schedule"],
                         {"big": "idle", "new": "now"})


class TestGoingBack(Case):
    """The file for 0.1.6 (test_s_profile_and_016 gives it to the real one)."""

    def old_form(self):
        return json.loads(self.bytes(os.path.join(self.state, S.OLD_FORM)).decode("utf-8"))

    def test_every_write_renews_it(self):
        self.assertFalse(os.path.exists(os.path.join(self.state, S.OLD_FORM)))
        self.assertTrue(self.mutate(tier("medium")).old_form)
        self.assertEqual(self.old_form(), dict(OLD, tier="medium"))
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.state, S.OLD_FORM)).st_mode), 0o600)
        self.mutate(rows())
        got = self.old_form()
        self.assertEqual((got["contract_version"], got["tier"], got["kept_by_me"]), (1, "medium", OLD["kept_by_me"]))
        self.assertEqual(got["roots"], [self.home + "/Papers"])
        self.assertIn(self.home + "/Papers/old", got["exclude"]["paths"])
        self.assertFalse(set(got) & {"locations", "id_roots"})

    def test_collect_says_whether_a_hand_edit_could_be_noted(self):
        from hayfind import collect
        with mock.patch.object(S, "after_hand_edit") as note, mock.patch.object(collect.C, "log_event"):
            self.assertIs(collect._profile_kept(), True)
            note.side_effect = OSError("x")
            self.assertIs(collect._profile_kept(), False)

    def test_a_hand_edit_gets_it_from_the_next_collect(self):
        self.mutate(rows())
        self.put(dict(self.data(), tier="large"))
        self.assertEqual(self.old_form()["tier"], "small")
        self.assertTrue(S.after_hand_edit(self.env))
        self.assertEqual(self.old_form()["tier"], "large")
        self.assertFalse(S.after_hand_edit(self.env))
        os.unlink(os.path.join(self.state, S.OLD_FORM))
        self.assertFalse(S.after_hand_edit(self.env))        # the profile didn't change, and the file is there again
        self.assertEqual(self.old_form()["tier"], "large")

    def test_every_new_key_that_is_no_folder_is_in_it(self):
        new = {"schedule.big": "night", "schedule.new": "night", "schedule.night": "01:00-05:00",
               "scans.answer": "pdf", "names.search": True, "suggest.share": "names",
               "order.first": ["~/Work", "notes"]}
        for k, v in new.items():
            self.assertIn(k, config.SCHEMA)
            if config.SCHEMA[k].enum:
                self.assertIn(v, config.SCHEMA[k].enum)

        def change(d):
            for k, v in new.items():
                S._put_in(d, k, v)
            return rows()(d)
        self.mutate(change)
        self.assertEqual({k: config.at(self.old_form(), k) for k in new}, new)
        self.assertEqual(self.old_form()["schedule"]["policy"], "idle")

    def test_every_key_that_may_say_where_documents_are_is_compared(self):
        """A new key is compared until it's put into NO_PLACES, which is right only for one that locations.settings(),
        locations.old_keys() and the readers' places don't read."""
        self.assertEqual({k.split(".")[0] for k in config.SCHEMA} - set(S.NO_PLACES),
                         {"locations", "id_roots", "roots", "exclude", "readers", "plugin_paths", "archives"})

    def test_an_error_while_it_is_worked_out_stops_no_write(self):
        for err in (PermissionError(13, "x"), KeyError("k"), TypeError("t"), RecursionError()):
            with self.subTest(err=err), mock.patch.object(S, "going_back", side_effect=err):
                self.assertTrue(self.mutate(tier("medium")).changed)
            self.mutate(tier("small"))

    def test_what_cant_be_worked_out_before_the_write_is_after_it(self):
        def stops(*_a):
            stops.calls += 1
            raise SystemExit("hayfind: the profile can't be used")
        real = S.going_back
        for more, up_to_date in ((lambda *a: real(*a), True), (stops, False)):
            stops.calls, turns = 0, [stops, more]
            with mock.patch.object(S, "going_back", lambda *a: turns.pop(0)(*a)):
                done = self.mutate(tier("large" if up_to_date else "medium"))
            self.assertEqual((done.changed, done.old_form, turns), (True, up_to_date, []))
        self.assertEqual(self.old_form()["tier"], "large")   # and the next collect finds that
        S.after_hand_edit(self.env)
        self.assertEqual(self.old_form()["tier"], "medium")


class TestForgottenFiles(Case):
    """A file forgotten here stays so in 0.1.6, and one forgotten there stays so here, whatever its name is by then."""

    def setUp(self):
        Case.setUp(self)
        self.work = os.path.join(self.home, "Papers", "Work")
        os.makedirs(self.work)
        for name in ("a.md", "b.md", "c.md"):
            self.put("invented", os.path.join(self.work, name))
        self.db = os.path.join(self.state, "index.db")
        with contextlib.closing(sqlite3.connect(self.db)) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE forgotten(path TEXT PRIMARY KEY, doc_id TEXT, at TEXT NOT NULL)")
            db.execute("CREATE TABLE documents(doc_id TEXT PRIMARY KEY, source TEXT NOT NULL, path TEXT)")
            db.commit()
        self.forget("page:x", "https://example.com/Work/c.md")
        self.mutate(self.narrow, seen=self.read(), yes=True)

    @staticmethod
    def narrow(d):
        """~/Papers names the files, and only the folder inside it is read any more."""
        return dict(rows()(d), locations=[{"path": "~/Papers/Work", "index": True}])

    def forget(self, doc_id, path):
        with contextlib.closing(sqlite3.connect(self.db)) as db:
            db.execute("INSERT INTO forgotten VALUES (?, ?, 'then')", (path, doc_id))
            db.commit()

    def old_form(self):
        return json.loads(self.bytes(os.path.join(self.state, S.OLD_FORM)).decode("utf-8"))

    def out(self):
        return [os.path.basename(p) for p in config.at(self.old_form(), "exclude.paths") or ()]

    def back(self, change=lambda d: None):
        d = self.old_form()
        change(d)
        self.put(d)

    def test_the_file_for_016_leaves_them_out(self):
        self.assertEqual(self.out(), [])
        self.forget("file:Work/a.md", "Work/a.md")
        self.forget("file:Work/b.md", None)              # known by its id alone
        self.assertEqual(S.renew_old_form(self.env), (True, True, None))
        self.assertEqual(self.out(), ["a.md", "b.md"])
        self.forget("file:Work/c.md", "Work/c.md")       # and one whose renewal never came
        self.assertFalse(S.after_hand_edit(self.env))
        self.assertEqual(self.out(), ["a.md", "b.md", "c.md"])
        self.assertTrue(self.mutate(tier("medium")).old_form)
        self.assertEqual(self.out(), ["a.md", "b.md", "c.md"])

    def test_an_index_that_cant_be_read_is_said_and_never_an_error(self):
        self.forget("file:Work/a.md", "Work/a.md")
        for name in ("index.db-wal", "index.db-shm"):
            with contextlib.suppress(FileNotFoundError):
                os.unlink(os.path.join(self.state, name))
        whole = self.bytes(self.db)
        for spoil in (lambda: self.put("no database, but long enough to be looked at " * 20, self.db),
                      lambda: os.chmod(self.db, 0)):
            spoil()
            self.assertEqual(S.renew_old_form(self.env), (True, False, None))
            self.assertEqual(self.old_form()["roots"], [self.work])
            self.assertNotIn("forgotten", self.old_form()[S.MARK])
            done = self.mutate(tier("medium" if self.data()["tier"] != "medium" else "large"))
            self.assertEqual((done.changed, done.old_form), (True, False))
            os.chmod(self.db, 0o600)
            with open(self.db, "wb") as f:
                f.write(whole)
            S.after_hand_edit(self.env)                  # it can be read again
            self.assertEqual(self.out(), ["a.md"])
        os.unlink(self.db)
        self.assertEqual((S.renew_old_form(self.env), self.out()), ((True, True, None), []))

    def test_it_says_what_is_still_to_be_removed(self):
        def indexed(*names):
            with contextlib.closing(sqlite3.connect(self.db)) as db:
                db.execute("DELETE FROM documents")
                db.executemany("INSERT INTO documents VALUES ('file:' || ?1, 'file', ?1)", [(n,) for n in names])
                db.execute("INSERT INTO documents VALUES ('convo:x', 'convo', '/elsewhere/x.jsonl')")
                db.commit()
            self.assertEqual(S.renew_old_form(self.env)[:2], (True, True))
            self.assertIsNone(S.renew_old_form(self.env).waiting)     # not looked at
            return S.renew_old_form(self.env, look=True).waiting
        self.assertIs(indexed("Work/a.md", "Work/not there any more.md"), False)
        self.assertIs(indexed("Work/a.md", "b.md"), True)         # beside the folder that's still read
        self.assertEqual(self.old_form()["roots"], [self.work])
        cant = os.path.join(self.work, "cant")
        os.mkdir(cant)
        os.chmod(cant, 0)
        self.addCleanup(os.chmod, cant, 0o700)
        self.assertIsNone(indexed("Work/cant/a.md"))
        self.assertIs(indexed("Work/cant/a.md", "b.md"), True)
        self.mutate(lambda d: dict(d, locations=[]))              # no folder left
        self.assertNotIn(self.work, self.old_form()["roots"])
        self.assertIs(indexed("Work/a.md"), True)
        self.assertIs(indexed(), False)
        self.put(OLD)
        self.assertIs(indexed("/elsewhere/x.md"), False)          # its own rules: it removes that itself

    def test_a_folder_that_never_stands_still_is_given_up(self):
        calls = []

        def moved(*_a):
            calls.append(1)
            self.assertLess(len(calls), 100000)
            return False
        with mock.patch.object(S, "LOCK_WAIT", 0.05), mock.patch.object(os.path, "samestat", moved):
            self.assertRaises(S.Busy, self.mutate, tier("large"))
        self.assertGreater(len(calls), 1)

    def test_renewing_waits_for_nobody_and_never_raises(self):
        with mock.patch.object(S, "LOCK_WAIT", 0.05), S._locked(self.path):
            self.assertEqual(S.renew_old_form(self.env), (False, False, None))
        self.put("{")
        self.assertEqual(S.renew_old_form(self.env), (False, False, None))
        self.assertEqual(self.old_form()["roots"], [self.work])

    def test_their_exclusions_are_nobodys_wish(self):
        self.forget("file:Work/a.md", "Work/a.md")
        S.renew_old_form(self.env)
        want = self.data()["locations"]
        for change in (lambda d: None, lambda d: d["exclude"].update(paths=[])):         # there, and taken out there
            self.back(change)
            self.assertEqual(config.load(env=self.env).get("locations"), want)

    def test_one_in_a_place_skipped_here_gets_no_row(self):
        """0.1.6 reads the documents inside a folder that is skipped by its name here."""
        os.mkdir(os.path.join(self.work, "Thing.app"))
        self.put("invented", os.path.join(self.work, "Thing.app", "d.md"))
        self.forget("file:Work/Thing.app/d.md", "Work/Thing.app/d.md")
        S.renew_old_form(self.env)
        self.assertEqual(self.out(), ["d.md"])
        want = self.data()["locations"]
        self.back(lambda d: d["exclude"].update(paths=[]))
        self.assertEqual(config.load(env=self.env).get("locations"), want)

    def test_one_forgotten_in_016_gets_its_name_of_here(self):
        self.assertIsNone(S.forgotten_in_016(self.env))
        self.forget("file:Work/a.md", "Work/a.md")       # here, before
        S.renew_old_form(self.env)
        self.back()
        self.forget("file:b.md", "b.md")                 # there
        self.forget("page:y", "https://example.com/y")   # and a page, whose address is no file's name
        got = S.forgotten_in_016(self.env)
        self.assertEqual(got.names, {"b.md": "Work/b.md"})
        self.forget("file:Work/c.md", "Work/c.md")       # here again: it says nothing about that time
        self.assertEqual(S.forgotten_in_016(self.env), got)
        for i in range(12):                              # the profile from 0.1.6 isn't even kept any more
            self.mutate(tier(("medium", "large")[i % 2]))
        self.assertEqual(S.forgotten_in_016(self.env), got)

    def test_a_write_that_comes_first_asks_too(self):
        self.back()
        self.forget("file:b.md", "b.md")
        self.mutate(tier("medium"))
        self.forget("file:Work/c.md", "Work/c.md")
        self.assertEqual(S.forgotten_in_016(self.env).names, {"b.md": "Work/b.md"})

    def test_each_time_is_a_time_of_its_own(self):
        self.back()
        first = S.forgotten_in_016(self.env)
        self.assertEqual(first.names, {})
        S.after_hand_edit(self.env)
        self.back()
        self.forget("file:b.md", "b.md")
        second = S.forgotten_in_016(self.env)
        self.assertEqual(second.names, {"b.md": "Work/b.md"})
        self.assertNotEqual(first.mark, second.mark)

    def test_what_cant_be_told_is_an_error_or_left(self):
        self.back()
        os.chmod(self.db, 0)
        with self.assertRaises(OSError):
            S.forgotten_in_016(self.env)
        self.assertTrue(self.mutate(tier("medium")).changed)
        os.chmod(self.db, 0o600)
        self.forget("file:b.md", "b.md")
        self.assertEqual(S.forgotten_in_016(self.env).names, {"b.md": "Work/b.md"})      # from the kept profile
        S.renew_old_form(self.env)
        self.back(lambda d: d[S.MARK].pop("forgotten"))  # the index couldn't be read on going back
        self.assertEqual(S.forgotten_in_016(self.env).names, {})


class TestComingForward(Case):
    """0.1.7 on the profile it wrote for 0.1.6, as it is and as somebody changed it there. The home is the process's
    own temp home, since hayfind.common says where Notes and Reminders lie."""
    ROWS = [{"path": "~", "index": True}, {"path": "~/Library/Mobile Documents", "index": True, "skip": ["*.tmp"]},
            {"path": "~/Papers/old", "index": False}, {"path": "~/Papers/old/keep", "index": True}]
    SOURCES = {"claude_transcripts": False, "apple_notes": True}

    def setUp(self):
        Case.setUp(self)
        self.home = os.path.realpath(os.environ["HOME"])
        self.env["HOME"] = self.home
        self.env["HAYFIND_PROFILE"] = self.path
        from hayfind import locations
        store = os.path.join(self.home, "Library", "Group Containers", "group.com.apple.notes", "NoteStore.sqlite")
        patch = mock.patch.object(locations, "store_places", lambda: (("note", store),))   # not the runner's own copy
        patch.start()
        self.addCleanup(patch.stop)

        def change(d):
            for k in ("roots", "exclude"):
                d.pop(k)
            d.update(locations=[dict(r) for r in self.ROWS], id_roots=["~"], sources=dict(self.SOURCES),
                     exclude={"patterns": ["draft-*"], "dir_names": ["tmp"]})
            return d
        self.mutate(change, seen=self.read(), yes=True)
        self.was = self.data()

    def back(self, change=lambda d: None):
        """The person puts the file for 0.1.6 in place, and `change` is what happens to it there."""
        d = json.loads(self.bytes(os.path.join(self.state, S.OLD_FORM)).decode("utf-8"))
        change(d)
        self.put(d)
        return d

    def out(self, key, folder):
        """The edit that takes a folder out of one of the old lists."""
        def change(d):
            values = config.at(d, key)
            left = [p for p in values if os.path.realpath(p) != os.path.join(self.home, folder)]
            self.assertEqual(len(left), len(values) - 1)
            S._put_in(d, key, left)
        return change

    def rows_now(self, *less, **more):
        """The rows from before without `less`, and with {folder: index}."""
        want = [r for r in self.was["locations"] if r["path"] not in less]
        return want + [{"path": os.path.join(self.home, k), "index": v} for k, v in more.items()]

    def came(self, locations, **other):
        """Reading and the first write agree: these rows, and everything else as it was but `other`."""
        before = self.bytes()
        got = config.load(env=self.env)
        self.assertEqual((list(got.warnings), self.bytes()), (["unknown key kept_by_me (ignored)"], before))
        self.assertEqual(got.get("locations"), locations)
        name = "medium" if got.get("tier") != "medium" else "large"
        want = dict(self.was, locations=locations, tier=name, **other)
        self.mutate(tier(name))
        self.assertEqual(self.data(), want)
        self.assertNotIn(S.MARK, self.data())

    def test_with_nothing_changed_nothing_changes(self):
        old = self.back()
        self.assertIs(old["sources"]["apple_notes"], False)          # as 0.1.6 needs it, or the test shows nothing
        self.assertIn(os.path.join(self.home, "Library"), [os.path.realpath(p) for p in old["exclude"]["paths"]])
        self.assertTrue(self.is_yes())
        S.after_hand_edit(self.env)
        self.assertTrue(self.is_yes())                   # they are the rules the yes was for
        self.came(self.was["locations"])

    def test_a_switch_taken_out_there_counts(self):
        self.back(lambda d: d["sources"].pop("apple_notes"))
        self.came(self.was["locations"], sources={"claude_transcripts": False})

    def test_the_switch_of_the_conversations_comes_back_too(self):
        """Off for 0.1.6 where an exclusion would have it delete them; on by default, so nothing said they were."""
        from hayfind import common
        kept = os.path.join(self.home, "Library", "Chats")
        with mock.patch.object(common, "ROOTS", {"file": [], "convo": [kept]}):
            self.mutate(lambda d: dict(d, sources={"apple_notes": True}))
            self.was = self.data()
            old = self.back()
            self.assertIs(old["sources"]["claude_transcripts"], False)
            self.assertIs(config.load(env=self.env).get("sources.claude_transcripts"), True)
            self.came(self.was["locations"])

    def test_no_folder_at_all(self):
        """`roots` is empty for 0.1.6 then; a folder added there is one, and nothing else comes."""
        from hayfind import common
        with mock.patch.object(common, "ROOTS", {"file": [], "convo": [os.path.join(self.home, "Chats")]}):
            self.mutate(lambda d: dict(d, locations=[]), seen=self.read(), yes=True)
            self.was = self.data()
            self.assertEqual(self.back()["roots"], [])
            self.came([])
            self.back(lambda d: d["roots"].append(os.path.join(self.home, "Trips")))
            self.came([{"path": os.path.join(self.home, "Trips"), "index": True}])

    def test_an_entry_that_stands_counts_for_nothing_beside_one_that_changed(self):
        def change(d):
            d["roots"].append("/Volumes/Box/New")
            d["exclude"]["paths"].insert(0, "~/Trips")
        self.back(change)
        got = config.load(env=self.env)
        self.assertIs(got.get("sources.apple_notes"), True)
        self.came(self.rows_now(Trips=False) + [{"path": "/Volumes/Box/New", "index": True}])
        self.assertFalse(self.is_yes())

    def test_a_folder_that_only_names_files_gets_no_row(self):
        def only_b(d):
            d.update(locations=[{"path": "~/B", "index": True}], id_roots=["~/A", "~/B"])
            return d
        self.mutate(only_b, seen=self.read(), yes=True)
        self.was = self.data()
        old = self.back()                                # 0.1.6 needs it as the first, with an exclusion
        self.assertEqual([os.path.basename(p) for p in old["roots"]], ["A", "B"])
        self.assertIn(os.path.join(self.home, "A"), [os.path.realpath(p) for p in old["exclude"]["paths"]])
        self.came(self.was["locations"])

    def test_a_root_taken_out(self):
        def two(d):
            d["locations"] = [{"path": "~/A", "index": True}, {"path": "~/A/B", "index": True},
                              {"path": "~/C", "index": True}, {"path": "~/A/no", "index": False}]
            d["id_roots"] = ["~/A", "~/A/B", "~/C"]
            return d
        self.mutate(two, seen=self.read(), yes=True)
        self.was = self.data()
        self.back(self.out("roots", "A"))
        self.came(self.rows_now("~/A"))                  # ~/A/B is a root of its own still
        self.assertFalse(self.is_yes())

    def test_an_exclusion_taken_out(self):
        self.back(self.out("exclude.paths", "Papers/old"))
        self.came(self.rows_now("~/Papers/old"))

    def test_an_exclusion_only_016_had_taken_out(self):
        self.back(self.out("exclude.paths", "Library"))
        self.came(self.rows_now(Library=True))           # without a row the default skip would hold it

    def test_an_exclusion_takes_what_is_below_it(self):
        self.back(lambda d: d["exclude"]["paths"].append("~/Papers"))
        self.came(self.rows_now("~/Papers/old/keep", Papers=False))

    def test_a_root_in_a_place_left_out_is_not_read(self):
        self.back(lambda d: d["roots"].append("~/Papers/old/more"))
        self.came(self.was["locations"])
        self.back(lambda d: d["roots"].append("~/Library/Mine"))         # but only 0.1.6 has ~/Library left out
        self.came(self.rows_now(**{"Library/Mine": True}))

    def test_switches_and_patterns(self):
        def change(d):
            d["sources"].update(apple_reminders=True)
            d["exclude"]["patterns"] = ["late-*"]
        self.back(change)
        self.came(self.was["locations"], sources=dict(self.SOURCES, apple_reminders=True),
                  exclude={"patterns": ["draft-*", "late-*"], "dir_names": ["tmp"]})
        self.assertIs(self.data()["sources"]["claude_transcripts"], False)

    def test_a_pattern_that_cant_be_used_is_said(self):
        """0.1.6 looks at no pattern, so one may be added there that this version refuses. The old keys alone would
        read what the rows leave out by name, and a list that isn't one mustn't count letter by letter."""
        for late, said in ((["[2024-11]*"],
                            "`exclude.patterns` has '[2024-11]*'. The range '4-1' in it runs backwards"),
                           (["a/b"], "`exclude.patterns` has 'a/b'. It takes names only"),
                           ("*.log", "`exclude.patterns` must be a list"), (5, "`exclude.patterns` must be a list")):
            with self.subTest(late=late):
                self.put(self.was)
                self.mutate(tier("large"), seen=self.read(), yes=True)
                self.back(lambda d: S._put_in(d, "exclude.patterns", late))
                before = self.bytes()
                with self.assertRaises(config.ProfileError) as c:
                    config.load(env=self.env)
                self.assertEqual((c.exception.key, c.exception.code), ("exclude.patterns", "bad_value"))
                self.assertIn(said, str(c.exception))
                self.assertIn(said, str(self.read().error))
                self.assertRaises(config.ProfileError, self.mutate, tier("small"))
                S.after_hand_edit(self.env)
                self.assertEqual(self.bytes(), before)

                def mend(d):
                    d["exclude"]["patterns"] = ["[[]2024-11]*"]
                    return d
                self.mutate(mend)
                self.assertEqual((self.data()["locations"], config.load(env=self.env).get("exclude.patterns")),
                                 (self.was["locations"], ["[[]2024-11]*"]))

    def test_another_spelling_is_the_same_place(self):
        os.makedirs(os.path.join(self.home, "Real"), exist_ok=True)
        link = os.path.join(self.home, "typed")
        if not os.path.islink(link):
            os.symlink("Real", link)

        def change(d):
            d["roots"] = ["~/"]
            was = [os.path.realpath(p) for p in d["exclude"]["paths"]]
            d["exclude"]["paths"] = ["/System/Volumes/Data" + p if i % 2 else p.replace(self.home, "~")
                                     for i, p in enumerate(was)]
        self.back(change)
        self.came(self.was["locations"])
        self.back(lambda d: d["exclude"]["paths"].append("~/typed"))
        self.came(self.rows_now(Real=False))             # by the place it leads to

    def test_another_letter_case_is_the_same_place_where_the_volume_says_so(self):
        if os.pathconf(self.home, S._CASE_SENSITIVE):
            self.skipTest("this volume tells letter cases apart")

        def change(d):
            d["exclude"]["paths"] = [p.replace("/Papers/old", "/PAPERS/Old") for p in d["exclude"]["paths"]]
            self.assertTrue(any("/PAPERS/Old" in p for p in d["exclude"]["paths"]))
        self.back(change)
        self.came(self.was["locations"])

    def test_what_a_row_skips_by_name_outlives_its_folder(self):
        """What a row skips counts in every folder below it, so it stays when the row itself says no more."""
        def change(d):
            d.update(locations=[{"path": "~/Papers", "index": True, "skip": ["*.log"]}])
            return d
        self.mutate(change, seen=self.read(), yes=True)
        self.was = self.data()
        inner = os.path.join(self.home, "Papers", "new")
        self.back(lambda d: d.update(roots=[inner]))
        self.came([{"path": "~/Papers", "skip": ["*.log"]}, {"path": inner, "index": True}])

    def test_the_old_schedule_key_goes_again(self):
        """Written for 0.1.6 only: left in, it would win over the next edit of schedule.big."""
        for start in (self.was, dict(OLD)):
            self.put(start)
            for big in ("night", "never"):
                self.mutate(lambda d: dict(d, schedule={"big": big, "new": "now"}))
                self.assertEqual(self.back()["schedule"]["policy"], config.old_policy(big))
                d = self.data()
                d["schedule"]["big"] = "never"
                self.put(d)
                self.assertEqual(config.schedule_in_force(config.load(env=self.env)), ("never", "now", "new"))
                self.mutate(tier("medium" if big == "night" else "large"))
                self.assertEqual(self.data()["schedule"], {"big": "never", "new": "now"})
                self.back(lambda d: d["schedule"].update(policy="off"))      # changed there: that counts
                self.assertEqual(config.schedule_in_force(config.load(env=self.env)), ("off", "off", "changed back"))

    def test_a_mark_that_cant_be_used(self):
        for bad in (5, {}, {"wrote": {}, "only_old": {}, "back": {}},
                    {"wrote": {"roots": [], "exclude.paths": []}, "only_old": {},
                     "back": {"locations": [{"path": 3}]}}):
            self.put(self.was)
            self.mutate(tier("large"), seen=self.read(), yes=True)
            old = self.back(lambda d: d.update({S.MARK: bad}))
            got = config.load(env=self.env)
            self.assertEqual((got.get("contract_version"), got.get("roots"), got.get("locations")),
                             (1, old["roots"], None))
            self.assertIn("going_back can't be used (ignored)", got.warnings)
            S.after_hand_edit(self.env)
            self.assertFalse(self.is_yes())
            self.mutate(tier("medium"))
            old.pop(S.MARK)
            self.assertEqual(self.data(), dict(old, tier="medium"))
            self.assertFalse(self.is_yes())

    def test_another_mistake_in_it_is_said_as_it_is(self):
        self.back(lambda d: d.update(tier="huge"))
        with self.assertRaises(config.ProfileError) as c:
            config.load(env=self.env)
        self.assertEqual(c.exception.key, "tier")

    def test_rows_that_read_nothing_and_a_folder_that_isnt_there(self):
        for locations in ([], [{"path": "~/Papers", "index": False}],
                          [{"path": "/Volumes/Box/Away", "index": True}, {"path": "~/.ssh", "index": True}]):
            naming = [r["path"] for r in locations if r["index"]]
            self.mutate(lambda d: dict(d, locations=locations, id_roots=naming), seen=self.read(), yes=True)
            self.was = self.data()
            self.back()
            self.assertEqual(config.load(env=self.env).get("locations"), locations)
            self.back(lambda d: d.setdefault("roots", []).append("~/Trips"))
            self.assertEqual(config.load(env=self.env).get("locations"),
                             locations + [{"path": os.path.join(self.home, "Trips"), "index": True}])

    def test_back_and_forward_twice(self):
        self.back(lambda d: d["roots"].append("/Volumes/Box/New"))
        self.assertTrue(S.after_hand_edit(self.env))     # a new file for 0.1.6, before any write
        got = config.load(env=self.env).get("locations")
        self.back()
        self.came(got)


class TestTheSetupServersList(Case):
    def test_every_other_key_is_refused_by_name_and_by_wildcard(self):
        allowed = {"locations", "sources.claude_transcripts", "sources.apple_notes", "sources.apple_reminders",
                   "schedule.policy", "schedule.big", "schedule.new", "schedule.night", "schedule.idle_min_s",
                   "schedule.heavy_needs_ac", "schedule.light_on_battery", "schedule.thermal_max",
                   "schedule.pressure_max", "schedule.quiet_hours", "models.embedder", "names.search", "order.first"}
        for key in config.SCHEMA:
            self.assertEqual(S.listed(key), key in allowed, key)
            self.assertFalse(S.listed(key + ".*"), key)
            self.assertFalse(S.listed(key.split(".")[0] + ".*"), key)
        for key in ("*", "", "schedule", "schedule.*", "schedule.unknown", "sources", "models", "locationsx"):
            self.assertFalse(S.listed(key), key)

    def refused(self, change, key):
        before = self.bytes()
        with self.assertRaises(S.Refused) as cm:
            self.mutate(change, only_listed=True)
        self.assertEqual((cm.exception.key, self.bytes()), (key, before))

    def test_a_null_an_empty_object_and_a_dot_in_a_name_are_refused(self):
        self.mutate(rows())
        before = self.bytes()
        for key, value in (("exclude", {"marker_file": None}), ("tools", {}), ("evil", {}), ("evil", {"a": {"b": {}}}),
                           ("evil", None), ("schedule.big", "night"), ("names.search", ["any"]), (S.MARK, {})):
            with self.subTest(key=key, value=value), self.assertRaises(S.Refused):
                self.mutate(lambda d: dict(d, **{key: value}), only_listed=True)
        self.assertEqual(self.bytes(), before)

    def test_no_way_around_the_list(self):
        """Each of these changes something off the list, or says something nobody can explain."""
        start = dict(rows()(dict(OLD, exclude={"paths": [], "marker_file": ".no"})), contract_version=2,
                     tools={"extra_path": ["/opt/x"]}, readers={"notes": {"a": {"b": 1}}},
                     sources={"claude_transcripts": True, "apple_notes": False}, schedule={"big": "idle", "new": "now"},
                     models={"embedder": "a", "reranker": None}, odd={}, nothing=None)

        def put_at(at, value):
            def change(d):
                node = d
                for k in at[:-1]:
                    node = node.setdefault(k, {})
                node[at[-1]] = value
                return d
            return change

        def without(*at):
            def change(d):
                node = d
                for k in at[:-1]:
                    node = node[k]
                del node[at[-1]]
                return d
            return change
        ways = {}
        for name in (("tier",), ("roots",), ("suggest",), ("brand_new",), ("suggest", "share"), ("brand", "new"),
                     ("tools", "pdftotext"), ("readers", "notes", "a", "c"), ("readers", "mail"), ("exclude", "names"),
                     ("sources", "mail"), ("models", "later"), ("schedule", "later"), ("names", "later")):
            for value in (None, {}, [], "x", 1, False, {"a": None}):
                ways["%s = %r" % (name, value)] = put_at(name, value)
        for name in (("sources.apple_notes",), ("schedule.big",), ("models.embedder",), ("names.search",),
                     ("schedule", "big.x"), ("schedule", ""), ("schedule", "."), ("sources", "apple_notes."),
                     ("sources", ".apple_notes"), (".locations",), ("locations.",), ("",), ("readers.notes",),
                     ("readers", "notes", "a.b"), ("exclude.paths",)):
            for value in (None, {}, "x"):
                ways["dot: %s = %r" % (name, value)] = put_at(name, value)
        for key in ("exclude", "tools", "readers", "sources", "schedule", "models", "odd", "nothing", "kept_by_me",
                    "contract", "contract_version", "id_roots", "tier"):
            for value in (None, [], "x", 7, {"other": 1}, {}):
                if start.get(key, value) != value and (value or key not in ("schedule", "sources") or value == []):
                    ways["whole: %s = %r" % (key, value)] = put_at((key,), value)
        ways["nothing goes"] = without("nothing")
        ways["odd goes"] = without("odd")
        ways["tier goes"] = without("tier")
        ways["the reranker's null goes"] = without("models", "reranker")
        ways["inside a list"] = put_at(("kept_by_me", "a"), [1, {}])
        ways["a list's order"] = put_at(("kept_by_me", "a"), [None, 1])
        ways["1.0 for 1"] = put_at(("readers", "notes", "a", "b"), 1.0)
        ways["true for 1"] = put_at(("readers", "notes", "a", "b"), True)
        for name in (("Locations",), ("LOCATIONS",), ("Schedule", "big"), ("schedule", "Big"), ("\u017fchedule", "big"),
                     ("sources", "apple_note\u017f"), ("sources", "\uff41pple_notes"), ("names", "search\u200b"),
                     ("locations ",), ("locati\u00f6ns",), ("locatio\u0308ns",), ("\ud800",)):
            ways["spelling: %a" % (name,)] = put_at(name, "night")
        ways["not an object"] = lambda d: [d]
        ways["nothing at all"] = lambda d: {}
        ways["one name as two"] = lambda d: dict(d, **{"5": 1}, **{}) if d.update({5: 1}) else dict(d, **{"5": 1})
        ways["not a number"] = put_at(("tier",), float("nan"))
        self.put(start)
        config.load(env=self.env)
        before, went = self.bytes(), []
        for name, change in ways.items():
            for also in (lambda d: d, lambda d: dict(d, names={"search": True})):      # alone, and beside one that may
                try:
                    if self.mutate(lambda d: change(also(d)), only_listed=True).changed:
                        went.append(name)
                except (S.Refused, config.ProfileError):
                    pass
                if self.bytes() != before:
                    went.append(name)
                    self.put(before.decode("utf-8"))
        self.assertEqual(went, [])
        self.assertGreater(len(ways), 200)

    def test_what_is_on_the_list_goes_beside_what_stands(self):
        """Everything else stays to the letter, nulls, empty objects and unknown names too."""
        odd = {"odd": {}, "nothing": None, "a.b": {"c.d": None}, "\ud800": 1, "sources": {"mail": True}}
        self.put(dict(rows()(json.loads(json.dumps(OLD))), contract_version=2, **odd))
        for change in (lambda d: dict(d, names={"search": True}), lambda d: dict(d, locations=ROWS[:1]),
                       lambda d: dict(d, schedule={"big": "night", "new": "now"}),
                       lambda d: dict(d, sources=dict(d["sources"], apple_notes=True)),
                       lambda d: dict(d, models={"embedder": None})):
            self.assertTrue(self.mutate(change, only_listed=True).changed)
        now = self.data()
        for k in ("odd", "nothing", "a.b", "\ud800", "kept_by_me", "tier", "id_roots"):
            self.assertEqual(now[k], dict(OLD, id_roots=["~/Papers"], **odd)[k])
        self.assertIs(now["sources"]["mail"], True)

    def test_a_key_twice_in_the_file_is_refused(self):
        for text in ('{"contract": "profile", "tier": "small", "tier": "large"}',
                     '{"contract": "profile", "schedule": {"big": "night", "big": "never"}}',
                     '{"contract": "profile", "names": {"search": true}, "names": {"search": false}}'):
            self.put(text)
            with self.assertRaises(config.ProfileError):
                self.mutate(lambda d: dict(d, names={"search": True}), only_listed=True)
            self.assertEqual(self.bytes().decode("utf-8"), text)

    def test_a_switch_of_a_source_may_be_changed(self):
        for name in ("claude_transcripts", "apple_notes", "apple_reminders"):
            with self.subTest(name=name):
                self.assertTrue(S.listed("sources." + name))
                self.assertTrue(self.mutate(lambda d: dict(d, sources={name: True}), only_listed=True).changed)
        self.assertFalse(S.listed("sources.other"))

    def test_a_change_off_the_list_writes_nothing(self):
        self.refused(tier("medium"), "tier")
        self.refused(lambda d: dict(d, suggest={"share": "names"}), "suggest.share")
        self.refused(lambda d: dict(d, roots=["~"]), "roots")
        self.refused(lambda d: dict(d, exclude={"paths": []}), "exclude.paths")
        self.refused(lambda d: dict(d, mine=1), "mine")
        self.refused(lambda d: dict(d, kept_by_me={}), "kept_by_me.a")
        self.assertTrue(self.mutate(lambda d: dict(d, schedule={"night": "02:00-05:00"}), only_listed=True).changed)

    def test_the_first_move_takes_the_old_folder_keys_along(self):
        self.refused(lambda d: dict(rows()(d), id_roots=["~/Other"]), "id_roots")
        self.refused(lambda d: dict(rows()(d), tier="medium"), "tier")
        for key, value in (("exclude", None), ("roots", None), ("roots", ["~/Other"]), ("roots", {}), ("exclude", {"paths": None}),
                           ("exclude", {"paths": ["~/Papers/new"]}), ("exclude", {"marker_file": ""})):
            with self.subTest(key=key, value=value), self.assertRaises((S.Refused, config.ProfileError)):
                self.mutate(lambda d: dict(rows()(d), **{key: value}), only_listed=True)
        self.assertEqual(self.data(), OLD)
        self.put({"contract": "profile"})                # no folders before: only ones of the new list name the files
        self.refused(lambda d: dict(rows()(d), id_roots=["~/Other"]), "id_roots")
        self.assertTrue(self.mutate(rows(), only_listed=True).changed)
        self.put(OLD)
        self.assertTrue(self.mutate(rows(), only_listed=True).changed)
        self.refused(lambda d: dict(d, id_roots=["~/Other"]), "id_roots")
        self.refused(lambda d: dict(OLD), "contract_version")
