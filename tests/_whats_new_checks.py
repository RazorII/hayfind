"""_whats_new_checks.py: what's new after an upgrade, on whichever Python imports this file (test_s_whats_new.py and
test_v_whats_new.py).

The new side is a copy of the package that says it's 0.1.7, or 0.2.0 where its rows are looked at, so that nothing here
depends on this tree's own number.
The old side is the published 0.1.6 wheel (HAYFIND_TEST_OLD_WHEEL; the tests that need it are skipped without it).
Everything runs in home folders of its own, with stand-ins for uv, launchctl and tmutil, and types into a terminal of
its own. Notifications are dry."""
from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from unittest import mock

from _harness import SRC, require_temp_home

require_temp_home("_whats_new_checks")

import _guided_checks as G                                               # noqa: E402
import _upgrade_harness as U                                             # noqa: E402
import hayfind                                                           # noqa: E402
from hayfind import config, guided, labels, newcommands, tiers             # noqa: E402
from hayfind import whats_new as W                                       # noqa: E402

NEW, LAST = "0.1.7", "0.2.0"
ON = "or Enter to go on: "
PART = W.PROMPT_PART
YES_NO = "[y/N] "
ALL_IN = ("from hayfind import whats_new as W, newcommands as N\n"
          "W.NOT_IN = ()\nN.UNFINISHED.clear()\n")                       # as if every unit was in
UPDATED = "hayfind was updated to 0.1.7. To see what's new and what you can set: hayfind whats-new"
WHEEL = os.environ.get(U.OLD_WHEEL_VAR)
RUN = G.RUN


def tearDownModule():
    for d in _made:
        shutil.rmtree(d, True)


_made = []


def _package(version, start=SRC):
    """A folder with a copy of the package that says it's `version`."""
    root = os.path.realpath(tempfile.mkdtemp(prefix="hf-wn-", dir="/tmp"))
    _made.append(root)
    src = os.path.join(root, "src")
    shutil.copytree(str(start), src, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", "*.egg-info"))
    p = os.path.join(src, "hayfind", "__init__.py")
    with open(p, encoding="utf-8") as f:
        text = f.read()
    text, n = re.subn(r"(?m)^__version__ = .*$", '__version__ = "%s"' % version, text)
    assert n == 1, p
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return src


_new = {}


def package(version=NEW):
    if version not in _new:
        _new[version] = _package(version)
    return _new[version]


def wheel():
    """The published 0.1.6, unpacked."""
    if "wheel" not in _new:
        root = os.path.realpath(tempfile.mkdtemp(prefix="hf-wo-", dir="/tmp"))
        _made.append(root)
        with zipfile.ZipFile(WHEEL) as z:
            z.extractall(root)
        for d, _dirs, names in os.walk(os.path.join(root, "hayfind", "libexec")):
            for n in names:
                os.chmod(os.path.join(d, n), 0o755)
        _new["wheel"] = root
    return _new["wheel"]


class World(G.World):
    def __init__(self, case, version=NEW):
        G.World.__init__(self, case)
        self.src = package(version)

    def _as(self):
        text = RUN.replace(repr(str(SRC)), repr(self.src))
        assert repr(self.src) in text or str(SRC) == self.src
        return mock.patch.object(G, "RUN", text)

    def run(self, *args, **more):
        with self._as():
            return G.World.run(self, *args, **more)

    def ask(self, *steps, **more):
        more.setdefault("COLUMNS", "80")
        more.setdefault("LINES", "24")
        with self._as():
            return G.World.ask(self, *steps, **more)

    def kept(self):
        with open(os.path.join(self.state, *W.FILE), encoding="utf-8") as f:
            return json.load(f)

    def keep(self, **more):
        p = os.path.join(self.state, *W.FILE)
        os.makedirs(os.path.dirname(p), 0o700, exist_ok=True)
        got = {"shown": "0.1.6", "before": "0.1.6", "version": NEW, "since": time.time(), "told": None}
        with open(p, "w", encoding="utf-8") as f:
            json.dump(dict(got, **more), f)

    def settings(self):
        with open(self.profile, "rb") as f:
            return f.read()

    def libexec_run(self, *argv, **env):
        r = subprocess.run([sys.executable if argv[0] == "hayfind-run" else "/bin/bash"]
                           + ([] if argv[0] != "hayfind-run" else ["-I", "-B"])
                           + [os.path.join(self.src, "hayfind", "libexec", argv[0])] + list(argv[1:]),
                           env=self.env(HAYFIND_DRY_MAIL="1", HAYFIND_FAKE_MODELS="1", **env), capture_output=True,
                           text=True, timeout=120, stdin=subprocess.DEVNULL, cwd=self.home)
        return r

    def lib(self, what, patch=""):
        """`hayfind-run whats_new WHAT` with `patch` run before it, and little time: a wait is a failure."""
        code = "import sys\nsys.path.insert(0, %r)\nimport hayfind.whats_new as W\n%s\nW.main([%r])" % (
            self.src, patch, what)
        return subprocess.run([sys.executable, "-I", "-B", "-c", code], env=self.env(HAYFIND_DRY_MAIL="1"),
                              capture_output=True, text=True, timeout=30, stdin=subprocess.DEVNULL, cwd=self.home)

    def pipe(self, *path):
        p = os.path.join(self.home, *path)
        os.makedirs(os.path.dirname(p), 0o700, exist_ok=True)
        if os.path.lexists(p):
            os.unlink(p)
        os.mkfifo(p)

    def plugins(self, *versions, **others):
        more = {"p%d@x" % i: [{"version": "1.0"}] for i in range(others.get("others", 0))}
        self.write(".claude/plugins/installed_plugins.json", json.dumps(
            {"version": 2, "plugins": dict(more, **{"hayfind@razorii": [{"version": v} for v in versions]})}))

    def notices(self):
        with contextlib.suppress(FileNotFoundError):
            with open(os.path.join(self.state, "state", "alerts-dry.jsonl"), encoding="utf-8") as f:
                return [x for x in map(json.loads, f) if "updated to" in x["subject"]]
        return []


def old_mac(case, version=NEW, **more):
    """A Mac set up before this version, whose state folder says nothing about versions."""
    w = World(case, version)
    w.set_up(G.old_profile(w, **more))
    os.makedirs(w.state, 0o700, exist_ok=True)
    return w


def old_copy(w, version, stamp="20260101-000000-1", age=1000):
    """A copy of the code in the state folder, as a deploy of `version` leaves it."""
    d = os.path.join(w.state, "code-" + stamp)
    os.makedirs(os.path.join(d, "hayfind"))
    with open(os.path.join(d, "hayfind", "__init__.py"), "w", encoding="utf-8") as f:
        f.write('"""hayfind"""\n__version__ = "%s"  # x\n' % version)
    t = time.time() - age
    os.utime(d, (t, t))


class Base(unittest.TestCase):
    maxDiff = None


NEEDS = """\
NEEDS YOU
  Betterleaks: run brew install betterleaks. It knows more kinds of passwords
  and keys than gitleaks, which hayfind uses until then.
  Run hayfind collect --all once. It takes a while.
  Claude Desktop: quit it once and open it again.
"""
OSAURUS = """\
  Osaurus: to give its hayfind agent the current tools and instructions, run
  hayfind mcp connect osaurus --apply
"""
SET_IT = """\

YOU CAN SET IT                                            NOW
"""
WORKS = """\
WORKS BY ITSELF
  hayfind reads spreadsheets, presentations, Pages, Numbers and Keynote
  documents, saved mail and Safari's web archives.
  A result says where in its file it is: page, slide, or sheet and rows.
  hayfind show gives the command that opens a Claude Code conversation again.
"""
SETS = """\
  1 Find photos, videos and other files by their name     off
  2 When big jobs run, such as a new index                when you're away
  3 When new files are added                              within 15 minutes
  4 The hours that count as night, for 2 and 3            01:00 to 06:00
  5 Folders: also leave out by name, or bring one back    your 2 folders
  6 What to do with scans, once hayfind can read them     not answered
  7 Let an app prepare changes to your settings           not connected
  8 Look into zip and tar archives                        on
"""
WORKS_017 = """\
  Results say where a file is. In iCloud Drive, it has a link for your iPhone.
  Files that a document mentions are shown with that document.
  Apps that are off are hidden: 6,204 entries. hayfind apps off can delete them.
  PDFs and mail are read again with the big jobs, for the Thai fixes.
  While a job runs, the Mac doesn't go to sleep by itself.
  hayfind pause 1h stops the work for an hour, hayfind run now starts it.
"""
FROM_017 = ("New in hayfind 0.2.0. Your settings are as they were.\n\n" + NEEDS + SET_IT +
            "  1 Look into zip and tar archives                        on\n\n" + WORKS + "\n" + W.PROMPT)
FROM_016 = ("New in hayfind since 0.1.6. Your settings are as they were.\n\n" + NEEDS + OSAURUS + SET_IT + SETS +
            "\n" + PART)
HIDDEN = "W.Look._hidden = lambda self: 6204\n"
SCANS_WITH = "W.Look._gitleaks = lambda self: %r\n"                       # which scanner this Mac has decides nothing


class TestThePage(Base):
    def setUp(self):
        self.w = old_mac(self, LAST, log={"owner_askers": ["claude-desktop", "osaurus"]})
        d = self.w.data()
        d["roots"].append(self.w.home + "/Notes")
        self.w.set_up(d)

    def page(self, patch=ALL_IN + HIDDEN + SCANS_WITH % "yes", until=PART, **more):
        rc, text = self.w.ask((until, "^C"), args=["whats-new"], patch=patch, **more)
        self.assertEqual(rc, 1, text)
        self.assertTrue(text.endswith("^C\n\nStopped. Every change you said yes to is kept. "
                                      "hayfind whats-new shows this page again.\n"), text)
        return text.split("^C")[0]

    def test_from_0_1_7_word_for_word_on_one_screen(self):
        self.w.keep(shown="0.1.7", before="0.1.7", version=LAST)
        self.assertEqual(self.page(until=ON), FROM_017)
        self.assertLessEqual(FROM_017.count("\n") + 1, 24)

    def test_from_0_1_6_word_for_word_in_two_parts(self):
        self.assertEqual(self.page(), FROM_016)
        self.assertLessEqual(FROM_016.count("\n") + 1, 24)
        rc, text = self.w.ask((PART, ""), (W.PROMPT_NONE, ""), args=["whats-new"],
                              patch=ALL_IN + HIDDEN + SCANS_WITH % "yes")
        self.assertEqual(rc, 0, text)
        below = text[text.index("WORKS BY ITSELF"):]
        self.assertTrue(below.startswith(WORKS + WORKS_017), below)
        self.assertLessEqual(below.count("\n") + 1, 24)

    def test_every_step_once_from_every_version(self):
        """What somebody has to do is the same from each, but for Osaurus, and the sentence for the apps before 0.1.6."""
        both = "Claude Desktop and Osaurus, if they use hayfind: quit them once and open them again."
        for was in ("0.1.1", "0.1.3", "0.1.4", "0.1.5", "0.1.6", "0.1.7"):
            with self.subTest(was):
                self.w.keep(shown=was, before=was, version=LAST)
                said = " ".join(self.w.run("whats-new", patch=ALL_IN + SCANS_WITH % "yes")[1].split())
                for step in ("brew install betterleaks", "hayfind collect --all once", "quit"):
                    self.assertEqual(said.count(step), 1, (step, said))
                self.assertEqual(said.count("hayfind mcp connect osaurus --apply"), int(was < "0.1.7"), said)
                self.assertEqual(both in said, was < "0.1.6")
                self.assertEqual("Claude Desktop: quit it once and open it again. " in said, was >= "0.1.6")
                for row in ("kinds", "where", "reopen", "archives"):
                    self.assertEqual(said.count(next(r.text for r in W.ROWS if r.id == row)), 1, row)
                self.assertEqual("Find photos, videos" in said, was < "0.1.7")

    def test_betterleaks_only_while_gitleaks_is_used(self):
        self.w.keep(shown="0.1.7", before="0.1.7", version=LAST)
        for has, said in ((None, None), ("yes", "betterleaks. It"),
                          ("named", "betterleaks, and take tools.gitleaks out of the profile. It")):
            out = " ".join(self.w.run("whats-new", patch=ALL_IN + SCANS_WITH % has)[1].split())
            self.assertEqual("Betterleaks" in out, bool(has), out)
            if said:
                self.assertIn("Betterleaks: run brew install " + said, out)
        look = object.__new__(W.Look)
        for name, there, named, want in (("gitleaks", True, None, "yes"), ("gitleaks", True, "/x/gitleaks", "named"),
                                         ("gitleaks", False, None, None), ("betterleaks", True, None, None)):
            one = mock.Mock(there=lambda there=there: there)
            one.name = name
            with mock.patch("hayfind.scanner.pick", lambda one=one: one), \
                    mock.patch("hayfind.common.SETTINGS", {"tools.gitleaks": named}):
                self.assertEqual(look._gitleaks(), want, (name, there, named))

    def test_a_small_window_gets_two_parts_and_a_large_one_everything(self):
        first = self.page(COLUMNS="60", LINES="24")
        self.assertLessEqual(max(len(x) for x in first.split("\n")[:-1]), 60)
        self.assertIn("\n  2 When big jobs run, such as a new index: when you're away\n", first)
        self.assertNotIn("WORKS BY ITSELF", first)
        rc, text = self.w.ask((PART, ""), (W.PROMPT_NONE, ""), args=["whats-new"], patch=ALL_IN + HIDDEN,
                              COLUMNS="60", LINES="24")
        self.assertEqual(rc, 0, text)
        self.assertIn("WORKS BY ITSELF\n", text)
        large = self.page(COLUMNS="200", LINES="60", until=ON)
        self.assertLessEqual(max(len(x) for x in large.split("\n")), 80)
        for r in W.ROWS:
            if r.extra:
                self.assertIn("\n  %s\n" % r.text, large)

    def test_a_unit_that_isnt_in_has_no_row(self):
        text = self.page(patch="W = __import__('hayfind.whats_new').whats_new\nW.NOT_IN = ('N1b',)\n")
        self.assertNotIn("Find photos", text)
        self.assertIn("\n  1 When big jobs run", text)

    def test_the_old_schedules_show_what_became_of_them(self):
        for policy, big, new, thai in (
                ("light", "never", "within 15 minutes",
                 "are read again only by hayfind collect --all, for the Thai\n  fixes, because big jobs never run (2)."),
                ("off", "off", "off", "are read again only by hayfind collect --all")):
            with self.subTest(policy):
                d = self.w.data()
                d["schedule"] = {"policy": policy}
                self.w.set_up(d)
                text = self.page(LINES="60", until=ON)
                self.assertRegex(text, r"\n  2 When big jobs run, such as a new index +%s\n" % big)
                self.assertRegex(text, r"\n  3 When new files are added +%s\n" % new)
                self.assertIn(thai, text)

    def test_from_0_1_4_in_two_parts(self):
        old_copy(self.w, "0.1.4")
        first = self.page(until=PART, patch=ALL_IN + SCANS_WITH % "yes" + "W.Look._old_model = lambda self: True\n")
        self.assertTrue(first.startswith("New in hayfind since 0.1.4. Your settings are as they were.\n\n"), first)
        self.assertIn("\n  9 The search model. voyage-4-nano is better on files    F2LLM-v2-0.6B\n", first)
        self.assertLessEqual(first.count("\n") + 1, 24)
        rc, text = self.w.ask((PART, "9"), (W.PROMPT_NONE, ""), (PART, ""), (W.PROMPT_NONE, ""), args=["whats-new"],
                              patch=ALL_IN + "W.Look._old_model = lambda self: True\n")
        self.assertIn("\n  hayfind search --in FOLDER searches one folder only.\n", text)
        self.assertIn("about 3.8 GB\ninstead of 3.2.", text)
        self.assertIn("\n  hayfind models check\n  hayfind models set embedder voyage-4-nano --apply\n", text)

    def test_claude_desktop_only_where_its_connected(self):
        """It runs the new version by itself, but keeps its list of tools until it's opened again."""
        self.assertIn("\n  Claude Desktop: quit it once and open it again.\n", self.w.run("whats-new", patch=ALL_IN)[1])
        d = self.w.data()
        d["log"] = {"owner_askers": ["osaurus"]}
        self.w.set_up(d)
        self.assertNotIn("Claude Desktop", self.w.run("whats-new", patch=ALL_IN)[1])
        self.assertIn("something needs you", self.w.ask(args=["status"], patch=ALL_IN)[1])      # the full read

    def test_in_a_pipe_its_a_list_that_doesnt_count_as_shown(self):
        rc, out, err = self.w.run("whats-new", patch=ALL_IN)
        self.assertEqual((rc, err), (0, ""))
        self.assertIn("  The hours that count as night, for these two            01:00 to 06:00\n"
                      "    hayfind schedule set night=23:00-07:00\n", out)
        self.assertIn("  hayfind pause 1h stops the work for an hour, hayfind run now starts it. Both\n"
                      "  act at once, without --apply.\n", out)
        self.assertIn("  One folder at once: hayfind run now FOLDER. It needs no --apply.\n", out)
        self.assertIn("\n  Results say where a file is.", out)
        self.assertIn("\n  A drive that doesn't answer no longer holds up a search.\n", out)
        self.assertTrue(out.endswith("\n\n" + "\n".join((W.FOOT[0], W.FOOT_APP, W.FOOT[2])) + "\n"), out)
        self.assertEqual(out, self.w.run("whats-new", patch=ALL_IN)[1])
        self.assertEqual(self.w.kept()["shown"], "0.1.6")

    def test_the_model_row_only_where_setup_would_choose_the_other(self):
        now = {"tier": 1, "main": "f2llm-v2-0.6b", "next": None}
        look = object.__new__(W.Look)
        for change, said, want in (({}, "voyage-4-nano", True), ({"main": "voyage-4-nano"}, "voyage-4-nano", False),
                                   ({"next": "x"}, "voyage-4-nano", False), ({"tier": 2}, "voyage-4-nano", False),
                                   ({}, "f2llm-v2-0.6b", False)):
            with mock.patch.object(tiers, "current", lambda: dict(now, **change)), \
                    mock.patch.object(tiers, "embedder_for", lambda *_a: (said, "")):
                self.assertEqual(look._old_model(), want, (change, said))


class TestTheNeeds(Base):
    def setUp(self):
        self.w = old_mac(self)

    def test_an_old_plug_in(self):
        for have, said in (("0.1.6", True), ("0.1.7", False), ("0.1.10", False), ("unknown", False)):
            self.w.write(".claude/plugins/installed_plugins.json",
                         json.dumps({"version": 2, "plugins": {"hayfind@razorii": [{"version": have}], "x@y": [{}]}}))
            out = " ".join(self.w.run("whats-new")[1].split())
            self.assertEqual("The plug-in for Claude Code is %s. Update it with `claude plugin update hayfind@razorii`."
                             % have in out, said, out)
        self.w.write(".claude/plugins/installed_plugins.json", "no json")
        self.assertEqual(self.w.run("whats-new")[::2], (0, ""))

    @unittest.skipUnless(WHEEL, "HAYFIND_TEST_OLD_WHEEL names no wheel")
    def test_the_job_of_0_1_6_comes_first_and_setup_ends_it(self):
        self.w.src = wheel()
        rc, out, err = self.w.run("setup", "--load", "all")
        self.assertEqual(rc, 0, out + err)
        self.w.src = package()
        rc, out, err = self.w.run("whats-new")
        self.assertIn("NEEDS YOU\n  The background job is still the one from 0.1.6. Run `hayfind setup --load all`\n  to "
                      "bring it up to date.\n", out)
        rc, text = self.w.ask(args=["status"], HAYFIND_NO_AUTODEPLOY="1")
        self.assertIn("\nhayfind was updated to 0.1.7, and something needs you. To see it: hayfind whats-new\n", text)
        rc, text = self.w.ask(args=["setup", "--load", "all"])
        self.assertEqual(rc, 0, text)
        self.assertNotIn("still the one", text)
        self.assertNotIn("still the one", self.w.run("whats-new")[1])
        d = os.path.join(self.w.home, "Library", "LaunchAgents")
        for n in os.listdir(d):                                 # seen once, a job that differs brings no line back
            with open(os.path.join(d, n), "a", encoding="utf-8") as f:
                f.write("<!-- mine -->\n")
        self.assertIn("still the one", self.w.run("whats-new")[1])
        self.assertNotIn("was updated", self.w.ask(args=["status"], HAYFIND_NO_AUTODEPLOY="1")[1])

    def test_a_plug_in_among_very_many(self):
        self.w.plugins("0.1.6", others=40000)
        self.assertGreater(os.path.getsize(os.path.join(self.w.home, ".claude/plugins/installed_plugins.json")), 1 << 20)
        self.assertIn("The plug-in for Claude Code is 0.1.6.", self.w.run("whats-new")[1])

    def test_a_version_is_short_and_ascii(self):
        for v in ("0.0." + "1" * 4000, "0.\u0661.6"):
            self.w.plugins(v)
            self.assertNotIn("The plug-in for", self.w.run("whats-new")[1])
            self.assertIsNone(W.release(v))

    def test_the_models_folder_of_the_shell_makes_no_job_old(self):
        jobs = os.path.join(self.w.home, "Library", "LaunchAgents")
        for given in ({}, {"HF_HOME": self.w.home + "/models"}, {"HF_HUB_CACHE": self.w.home + "/hub"}):
            with self.subTest(given):
                rc, out, err = self.w.run("setup", "--no-deploy", "--load", "all", **given)
                self.assertEqual(rc, 0, out + err)
                for asks in ({}, {"HF_HOME": self.w.home + "/other"}, {"HF_HUB_CACHE": self.w.home + "/models"}):
                    self.assertNotIn("The background job", self.w.run("whats-new", **asks)[1], asks)
        p = os.path.join(jobs, sorted(os.listdir(jobs))[-1])             # one that is older is still seen
        with open(p, encoding="utf-8") as f:
            text = f.read()
        with open(p, "w", encoding="utf-8") as f:
            f.write(text.replace("hayfind-run", "hayfind-ran").replace("/run_job.sh", "/ran_job.sh").replace(
                "/freshness_check.sh", "/check.sh"))
        self.assertIn("The background job", self.w.run("whats-new", HF_HOME=self.w.home + "/other")[1])

    def test_osaurus_seen_on_this_mac_is_only_an_if(self):
        w = old_mac(self, LAST)
        found = "from hayfind import guided\nguided.apps_found = lambda env=None: ['Osaurus']\n"
        out = " ".join(w.run("whats-new", patch=ALL_IN + found)[1].split())
        self.assertIn("If you use Osaurus with hayfind: to give its hayfind agent the current tools and instructions, "
                      "run hayfind mcp connect osaurus --apply", out)
        sure = {t.split(":")[0]: s for t, s in self.needs(w, found)}
        self.assertIs(sure["If you use Osaurus with hayfind"], False)
        self.assertNotIn("Osaurus", w.run("whats-new", patch=ALL_IN + found.replace("'Osaurus'", ""))[1])

    def needs(self, w, patch):
        r = w.lib("x", "import json\n" + ALL_IN + patch + "print(json.dumps(W.Look('0.1.6', plugin=False).needs))")
        return json.loads(r.stdout)

    def test_an_agent_0_1_7_connected_is_one_for_sure(self):
        w = old_mac(self, LAST, log={"owner_askers": ["osaurus"]})        # what its connect --apply left in the profile
        sure = {t.split(":")[0]: s for t, s in self.needs(w, "")}
        self.assertIs(sure["Osaurus"], True)


class TestEnterChangesNothing(Base):
    def test_the_old_form_and_the_new_one(self):
        for form in ("roots", "locations"):
            with self.subTest(form):
                w = old_mac(self, schedule={"policy": "idle"})
                if form == "locations":
                    self.assertEqual(w.run("exclude", w.home + "/Documents/x", "--apply")[0], 0)
                    self.assertIn("locations", w.data())
                before = w.settings()
                for args in (["whats-new"], ["setup"]):
                    steps = [(ON, "")] + ([(YES_NO, "")] if args == ["setup"] else [])
                    w.keep()
                    rc, text = w.ask(*steps, args=args, patch=ALL_IN)
                    self.assertEqual(rc, 0, text)
                    self.assertEqual(w.settings(), before)
                    self.assertEqual(w.kept()["shown"], NEW)
                self.assertTrue(text.endswith("\n\nNothing changed. hayfind whats-new shows this again.\n"), text)

    def test_enter_and_no_at_every_question(self):
        w = old_mac(self)
        before = w.settings()
        T = G.FROM, G.UNTIL
        steps = [(ON, "1"), (YES_NO, ""), (ON, "2"), ("leave it: ", ""), (ON, "3"), ("leave it: ", ""),
                 (ON, "4"), (T[0], ""), (T[1], ""), (ON, "5"), (G.FOLDERS, ""), (ON, "6"), ("leave it: ", "")]
        steps += [(ON, "2"), ("leave it: ", "3"), (YES_NO, "n"), (ON, "2"), ("leave it: ", "2"), (T[0], "23:00"),
                  (T[1], ""), (YES_NO, ""), (ON, "7"), (W.PROMPT_NONE, ""), (ON, "9"), ("from 1 to 7, " + ON, "x"),
                  ("from 1 to 7, " + ON, "")]
        # Question 6 on a Mac without an answer has no "Now:": its prompt is setup's.
        steps[12] = (re.compile(r": $"), "")
        rc, text = w.ask(*steps, args=["whats-new"], patch=ALL_IN)
        self.assertEqual(rc, 0, text)
        self.assertEqual(w.settings(), before, text)


class TestANumberChangesIt(Base):
    def setUp(self):
        self.w = old_mac(self)

    def test_one_setting_and_the_page_comes_back_with_it(self):
        rc, text = self.w.ask((ON, "2"), ("leave it: ", "3"), (YES_NO, "y"), (ON, "1"), (YES_NO, "y"), (ON, ""),
                              (YES_NO, ""), patch=ALL_IN)
        self.assertEqual(rc, 0, text)
        self.assertRegex(text, r"When big jobs run, such as a new index +never\n")
        self.assertRegex(text, r"1 Find photos, videos and other files by their name +on\n")
        self.assertIn("\nChanged. hayfind config undo shows how to take it back.\n", text)
        self.assertIn("\nTurned on. The next index run lists the names. To turn it off: hayfind config set "
                      "names.search=off --apply\n", text)
        self.assertTrue(text.endswith("\nChanged: big jobs, files by their name. hayfind config shows all your "
                                      "settings, and hayfind whats-new shows this again.\n"), text)
        d = self.w.data()
        self.assertEqual((d["schedule"]["big"], d["names"]["search"]), ("never", True))
        self.assertIn("hayfind setup", self.w.run("config", "history")[1])

    def test_the_first_night_asks_for_its_hours(self):
        rc, text = self.w.ask((ON, "3"), ("leave it: ", "3"), (G.FROM, "23:00"), (G.UNTIL, "07:00"), (YES_NO, "y"),
                              (ON, "2"), ("leave it: ", "2"), (YES_NO, "y"), (ON, ""), args=["whats-new"],
                              patch=ALL_IN)
        self.assertEqual(rc, 0, text)
        d = self.w.data()["schedule"]
        self.assertEqual((d["new"], d["big"], d["night"]), ("night", "night", "23:00-07:00"))
        self.assertIn("  2. At night, 23:00 to 07:00.\n", text)

    def test_with_indexing_off_both_questions_come_and_one_answer_changes_nothing(self):
        d = self.w.data()
        d["schedule"] = {"policy": "off"}
        self.w.set_up(d)
        before = self.w.settings()
        rc, text = self.w.ask((ON, "2"), ("leave it: ", "1"), ("leave it: ", ""), (ON, ""), args=["whats-new"],
                              patch=ALL_IN)
        self.assertEqual(self.w.settings(), before)
        self.assertIn("\nNot changed.\n", text)
        rc, text = self.w.ask((ON, "2"), ("leave it: ", "1"), ("leave it: ", "1"), (YES_NO, "y"), (ON, ""),
                              args=["whats-new"], patch=ALL_IN)
        self.assertEqual((self.w.data()["schedule"]["big"], self.w.data()["schedule"]["new"]), ("idle", "now"), text)

    def test_scans_and_folders(self):
        rc, text = self.w.ask((ON, "6"), (re.compile(r": $"), "1"), (YES_NO, "y"), (ON, "5"), (G.FOLDERS, "~/Notes"),
                              (G.FOLDERS, ""), (YES_NO, "y"), (ON, ""), args=["whats-new"], patch=ALL_IN)
        self.assertEqual(rc, 0, text)
        self.assertEqual(len([r for r in self.w.data()["locations"] if r["index"]]), 2)
        self.assertRegex(text, r"your 2 folders\n")
        self.assertNotIn("of 5", text)
        self.assertIsNotNone(self.w.data()["scans"]["answer"])
        self.assertNotRegex(text.split(ON)[-2], "not answered")

    def test_ctrl_c_keeps_each_yes_and_the_page_comes_again(self):
        rc, text = self.w.ask((ON, "2"), ("leave it: ", "3"), (YES_NO, "y"), (ON, "3"), ("leave it: ", "^C"),
                              patch=ALL_IN)
        self.assertEqual(rc, 1, text)
        self.assertTrue(text.endswith("\n\nStopped. Every change you said yes to is kept. hayfind setup shows this "
                                      "page again.\n"), text)
        self.assertEqual(self.w.data()["schedule"]["big"], "never")
        self.assertIn("NEEDS YOU", self.w.ask((ON, "^C"), patch=ALL_IN)[1])

    def test_ctrl_c_on_the_page_leaves_it_unseen(self):
        for args in (["whats-new"], ["setup"]):
            rc, text = self.w.ask((ON, "^C"), args=args)
            self.assertEqual(rc, 1, text)
            self.assertEqual(self.w.kept()["shown"], "0.1.6", args)

    def test_the_page_says_that_nothing_was_changed_only_while_thats_so(self):
        as_were = "New in hayfind 0.1.7. Your settings are as they were.\n"
        rc, text = self.w.ask((ON, "2"), ("leave it: ", "3"), (YES_NO, "n"), (ON, "2"), ("leave it: ", "3"),
                              (YES_NO, "y"), (ON, "2"), ("leave it: ", "1"), (YES_NO, "y"), (ON, "5"),
                              (G.FOLDERS, "~/Notes"), (G.FOLDERS, ""), (YES_NO, ""), (ON, ""), args=["whats-new"],
                              patch=ALL_IN)
        self.assertEqual(rc, 0, text)
        self.assertEqual((text.count(as_were), text.count("New in hayfind 0.1.7.\n")), (2, 3), text)
        rc, text = self.w.ask((ON, "5"), (G.FOLDERS, "~/Notes"), (G.FOLDERS, ""), (YES_NO, "y"), (ON, ""),
                              args=["whats-new"], patch=ALL_IN)
        self.assertEqual((text.count(as_were), text.count("New in hayfind 0.1.7.\n")), (1, 1), text)

    def test_names_are_turned_off_again(self):
        rc, text = self.w.ask((ON, "1"), ("Turn it on? [y/N] ", "y"), (ON, "1"), ("Turn it off? [y/N] ", "y"), (ON, ""),
                              args=["whats-new"], patch=ALL_IN)
        self.assertEqual(rc, 0, text)
        self.assertIn("\nTurned off.\n", text)
        self.assertIs(self.w.data()["names"]["search"], False)
        self.assertRegex(text.split("Turned off.")[1], r"1 Find photos, videos and other files by their name +off\n")

    def test_archives_from_0_1_7(self):
        """The one row there is, told and changed in one place; off shows what goes before it asks."""
        w = old_mac(self, "0.2.0")
        w.keep(shown="0.1.7", before="0.1.7", version="0.2.0")
        rc, text = w.ask((ON, "1"), (W.CHANGE_IT + " [y/N] ", ""), (ON, "1"), (W.CHANGE_IT + " [y/N] ", "y"), (ON, "1"),
                         (W.CHANGE_IT + " [y/N] ", "y"), (ON, ""), args=["whats-new"], patch=ALL_IN)
        self.assertEqual(rc, 0, text)
        self.assertTrue(text.startswith("New in hayfind 0.2.0. Your settings are as they were.\n"), text)
        seen = re.findall(r"\n  1 Look into zip and tar archives +(on|off)\n", text)
        self.assertEqual(seen, ["on", "on", "off", "on"])
        said = " ".join(text.split())
        for want in (" ".join(W.ARCHIVES.split()), "Stops looking into archives.", "Turned off.",
                     "Looks into the archives in your folders.", W.ARCHIVES_IS_ON):
            self.assertIn(want, said)
        self.assertIs(w.data()["archives"], True)
        self.assertIn("\n  Look into zip and tar archives                          on\n"
                      "    hayfind config set archives=off\n", w.run("whats-new", patch=ALL_IN)[1])

    def test_settings_that_cant_be_written_say_so_in_words(self):
        before = self.w.settings()
        d = os.path.dirname(self.w.profile)
        for steps in (((ON, "2"), ("leave it: ", "3")), ((ON, "5"), (G.FOLDERS, "~/Notes"), (G.FOLDERS, ""))):
            os.chmod(d, 0o500)
            try:
                rc, text = self.w.ask(*steps + ((YES_NO, "y"), (W.PROMPT_NONE, ""), (ON, "")), args=["whats-new"],
                                      patch=ALL_IN)
            finally:
                os.chmod(d, 0o700)
            self.assertEqual((0, before), (rc, self.w.settings()), text)
            self.assertIn("\nNot changed: Permission denied.\n", text)
            self.assertNotIn("Errno", text)
            self.assertNotIn("Traceback", text)
            self.assertEqual(text.count("Your settings are as they were."), 2)

    def test_what_fails_after_the_write_isnt_called_unchanged(self):
        no = ("from hayfind import plan\nwas = plan.carry_out\ndef no(*a, **k):\n    was(*a, **k)\n"
              "    raise OSError(28, 'No space left on device')\nplan.carry_out = no\n")
        for steps in (((ON, "2"), ("leave it: ", "3")), ((ON, "5"), (G.FOLDERS, "~/Notes"), (G.FOLDERS, ""))):
            before = self.w.settings()
            rc, text = self.w.ask(*steps + ((YES_NO, "y"), (W.PROMPT_NONE, ""), (ON, "")), args=["whats-new"],
                                  patch=ALL_IN + no)
            self.assertNotEqual(before, self.w.settings())
            self.assertIn("\nChanged. What comes after that failed: No space left on device.\n", text)
            self.assertNotIn("Not changed", text)
            self.assertEqual(text.count("Your settings are as they were."), 1)

    def test_ctrl_c_during_the_write_says_what_the_disk_says(self):
        """Before the write, as while another program has the settings, and after it; in the old form and the new."""
        stop = ("import signal\nfrom hayfind import profile_store as store\nwas = store.mutate\ndef cut(*a, **k):\n%s"
                "    signal.raise_signal(signal.SIGINT)\nstore.mutate = cut\n")
        for form in ("old", "new"):
            for wrote in (False, True):
                with self.subTest((form, wrote)):
                    w = old_mac(self, schedule={"policy": "idle"})
                    if form == "new":
                        self.assertEqual(w.run("exclude", w.home + "/Documents/x", "--apply")[0], 0)
                    before = w.settings()
                    rc, text = w.ask((ON, "2"), ("leave it: ", "3"), (YES_NO, "y"), args=["whats-new"],
                                     patch=ALL_IN + stop % ("    was(*a, **k)\n" if wrote else ""))
                    self.assertEqual((rc, w.settings() != before), (1, wrote), text)
                    self.assertEqual("\nNot changed.\n" in text, not wrote, text)
                    self.assertTrue(text.endswith("\nStopped. Every change you said yes to is kept. hayfind whats-new "
                                                  "shows this page again.\n"), text)
        w = old_mac(self)                                        # and the folders, which the plan's own way writes
        before = w.settings()
        rc, text = w.ask((ON, "5"), (G.FOLDERS, "~/Notes"), (G.FOLDERS, ""), (YES_NO, "y"), (ON, ""),
                         args=["whats-new"], patch=ALL_IN + stop % "")
        self.assertEqual((rc, w.settings()), (0, before), text)
        self.assertIn("\nNothing was changed.\n", text)

    def test_indexing_turned_off_in_another_window(self):
        off = ("from hayfind import guided, config\nimport json\nwas = guided.choose\ndef choose(*a, **k):\n"
               "    got = was(*a, **k)\n    p = %r\n    d = json.load(open(p))\n    d['schedule'] = {'policy': 'off'}\n"
               "    json.dump(d, open(p, 'w'))\n    return got\nguided.choose = choose\n" % self.w.profile)
        rc, text = self.w.ask((ON, "2"), ("leave it: ", "3"), (W.PROMPT_NONE, ""), (ON, ""), args=["whats-new"],
                              patch=ALL_IN + off)
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.w.data()["schedule"], {"policy": "off"})
        self.assertIn("\nNot changed: indexing was turned off in another window. Type the number again,\nand it asks "
                      "about big jobs and new files together.\n", text)
        self.assertNotIn("schedule.big", text)

    def test_settings_broken_in_another_window(self):
        rc, text = self.w.ask((ON, "2"), args=["whats-new"], patch=ALL_IN + (
            "from hayfind import guided\nwas = guided.begin\ndef begin(*a, **k):\n    open(%r, 'w').write('{')\n"
            "    return was(*a, **k)\nguided.begin = begin\n" % self.w.profile))
        self.assertEqual(rc, 3, text)
        self.assertNotIn("Traceback", text)

    def test_yes_to_all_settings_opens_setups_screens(self):
        rc, text = self.w.ask((ON, ""), (YES_NO, "y"), (guided.ENTER, ""), (G.APPS, ""), (G.FOLDERS, ""),
                              (guided.ENTER, ""))
        self.assertEqual(rc, 0, text)
        self.assertIn(guided.SET_UP, text)
        self.assertNotIn("NEEDS YOU", self.w.ask((guided.ENTER, "^C"))[1])     # and from then on at once


class TestWhoHasSeenIt(Base):
    def line(self, w, *args, **more):
        rc, text = w.ask(args=list(args) or ["status"], HAYFIND_NO_AUTODEPLOY="1", **more)
        return UPDATED in text

    def test_a_new_mac_has_no_news(self):
        setups = {"the screens": lambda w: w.ask(*G.first() + G.NO_GRANT),
                  "README's line": lambda w: w.ask(args=["setup", "--root", w.home + "/Notes", "--load", "all"]),
                  "no terminal": lambda w: w.run("setup", "--root", w.home + "/Notes"),
                  "--yes": lambda w: w.run("setup", "--yes")}
        for name, do in setups.items():
            with self.subTest(name):
                w = World(self)
                got = do(w)
                self.assertTrue(os.path.exists(w.profile), got)
                kept = w.kept()
                self.assertEqual((kept["shown"], kept["before"], kept["version"]), (NEW,) * 3)
                self.assertNotIn("New in hayfind", "".join(map(str, got)))
                self.assertFalse(self.line(w))
                self.assertNotIn("New in hayfind", w.ask(args=["setup", "--load", "all"])[1])
                self.assertNotIn("NEEDS YOU", w.ask((guided.ENTER, "^C"))[1])
                self.assertEqual(w.run("whats-new"), (0, W.FIRST_SET_UP % NEW + "\n", ""))
                w.keep(shown=NEW, before=NEW, since=time.time() - 9e6)
                w.libexec_run("hayfind-run", "whats_new", "notice")
                self.assertEqual(w.notices(), [])

    def test_a_setup_that_ended_with_a_problem_was_one_too(self):
        w = World(self)
        rc, out, err = w.run("setup", "--root", w.home + "/Notes", patch="from hayfind import setup as S\n"
                             "S.deploy = lambda env=None: (1, 'no')\n")
        self.assertNotEqual(rc, 0)
        self.assertEqual(w.kept()["shown"], NEW)

    def test_without_settings_there_is_no_news(self):
        w = World(self)
        self.assertEqual(w.run("whats-new"), (1, "hayfind isn't set up yet. Run: hayfind setup\n", ""))
        self.assertFalse(self.line(w))
        self.assertFalse(os.path.exists(w.state))

    def test_status_without_a_state_folder_makes_none(self):
        w = old_mac(self)
        shutil.rmtree(w.state)
        self.assertFalse(self.line(w))
        w.run("status")
        self.assertFalse(os.path.exists(w.state))

    def test_the_line_only_in_a_terminal_and_until_it_was_shown(self):
        w = old_mac(self)
        w.run("collect", "--all")
        plain = w.run("status", HAYFIND_NO_AUTODEPLOY="1")
        self.assertNotIn("updated to", plain[1] + plain[2])
        for args in (["status", "--json"], ["search", "gravel", "--json"], ["config"]):
            self.assertFalse(self.line(w, *args), args)
        rc, text = w.ask(args=["status"], HAYFIND_NO_AUTODEPLOY="1")
        self.assertEqual(rc, plain[0])
        self.assertTrue(text.endswith("\n\n" + UPDATED + "\n"), text)
        self.assertTrue(self.line(w, "search", "gravel"))
        rc, text = w.ask((ON, ""), args=["whats-new"])
        self.assertEqual(rc, 0, text)
        self.assertFalse(self.line(w))
        self.assertFalse(self.line(w, "search", "gravel"))
        self.assertIn("NEEDS YOU", w.ask((ON, "^C"), args=["whats-new"])[1])
        self.assertNotIn("New in hayfind", w.ask(args=["setup", "--load", "all"])[1])

    def test_a_pipe_on_either_side_has_no_line(self):
        w = old_mac(self)
        err = os.path.join(w.home, "err")
        for patch in ("sys.stdout = open(os.devnull, 'w')\n", "sys.stderr = open(%r, 'w')\n" % err):
            self.assertNotIn("updated to", w.ask(args=["status"], patch=patch, HAYFIND_NO_AUTODEPLOY="1")[1])
        with open(err, encoding="utf-8") as f:
            self.assertNotIn("updated to", f.read())
        self.assertTrue(self.line(w))

    def test_no_line_for_a_front_end_in_a_terminal(self):
        w = old_mac(self)
        w.run("collect", "--all")
        for more in (["--asker", "osaurus"], ["--initiator", "claude"]):
            self.assertFalse(self.line(w, "search", "gravel", *more), more)
        self.assertFalse(self.line(w, "search", "gravel", HAYFIND_ASKER="osaurus"))
        self.assertTrue(self.line(w, "search", "gravel", "--initiator", "owner"))

    def test_ctrl_c_while_the_line_is_worked_out_keeps_the_exit_code(self):
        w = old_mac(self)
        want = w.ask(args=["status"], HAYFIND_NO_AUTODEPLOY="1")[0]
        rc, text = w.ask(args=["status"], HAYFIND_NO_AUTODEPLOY="1", patch=(
            "import signal\nfrom hayfind import whats_new\n"
            "whats_new.line = lambda env=None: signal.raise_signal(signal.SIGINT)\n"))
        self.assertEqual(rc, want, text)
        self.assertNotIn("Traceback", text)

    def test_settings_brought_to_a_new_mac_bring_no_news(self):
        for args in (["setup", "--no-deploy"], ["setup", "--yes"]):
            with self.subTest(args):
                w = World(self)
                w.set_up(G.old_profile(w))
                self.assertFalse(os.path.exists(w.state))
                got = w.run(*args)
                self.assertEqual((NEW, NEW), (w.kept()["shown"], w.kept()["before"]), got)
                self.assertFalse(self.line(w))
                w = old_mac(self)                                # the same settings where hayfind has been
                w.run(*args)
                self.assertEqual("0.1.6", w.kept()["shown"])

    def test_load_all_ends_with_the_list_and_only_in_a_terminal(self):
        w = old_mac(self)
        rc, out, err = w.run("setup", "--load", "all")
        self.assertEqual(rc, 0, out + err)
        self.assertNotIn("New in", out + err)
        self.assertTrue(self.line(w))
        self.assertNotIn("New in", w.ask(args=["setup", "--load", "all", "--plan"])[1])
        rc, text = w.ask(args=["setup", "--load", "all"], patch="from hayfind import setup as S\n"
                         "S.deploy = lambda env=None: (1, 'no')\n")
        self.assertNotEqual(rc, 0)
        self.assertNotIn("New in", text)
        self.assertEqual(w.kept()["shown"], "0.1.6")
        rc, text = w.ask(args=["setup", "--load", "all"])
        self.assertEqual(rc, 0, text)
        self.assertRegex(text, r"setup: done\n(.*\n)*\nNew in hayfind 0\.1\.7\.")
        self.assertIn("\n    hayfind schedule set big=night\n", text)
        self.assertEqual(w.kept()["shown"], NEW)
        self.assertFalse(self.line(w))
        self.assertNotIn("New in", w.ask(args=["setup", "--load", "all"])[1])
        self.assertIn("NEEDS YOU", w.run("whats-new")[1])

    def test_plan_writes_nothing(self):
        w = old_mac(self)
        w.run("setup", "--plan", "--load", "all")
        self.assertFalse(os.path.exists(os.path.join(w.state, *W.FILE)))

    def test_a_file_that_cant_be_read_is_silence(self):
        w = old_mac(self)
        w.keep()
        p = os.path.join(w.state, *W.FILE)
        for text in ("", "{", "[]", '{"shown": 1}', "\udcff", "[" * 60000):
            with open(p, "w", encoding="utf-8", errors="surrogateescape") as f:
                f.write(text)
            self.assertFalse(self.line(w), text[:9])
            rc, out = w.ask(args=["status"], HAYFIND_NO_AUTODEPLOY="1")
            self.assertNotIn("Traceback", out, text[:9])
            self.assertEqual(w.run("status", HAYFIND_NO_AUTODEPLOY="1")[2], "")
            r = w.libexec_run("hayfind-run", "whats_new", "notice")
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertEqual(w.notices(), [])
        rc, out = w.ask((ON, ""), args=["whats-new"])
        self.assertEqual(rc, 0, out)
        self.assertEqual(w.kept()["shown"], NEW)

    def test_a_version_without_rows_says_so(self):
        w = old_mac(self, "0.1.8")
        w.keep(shown=NEW, before=NEW, version="0.1.8")
        self.assertFalse("updated to" in w.ask(args=["status"], HAYFIND_NO_AUTODEPLOY="1")[1])
        self.assertEqual(w.run("whats-new"), (0, "hayfind 0.1.8 has no new settings, and nothing needs you. The "
                                              "release notes say what else changed:\nhttps://github.com/RazorII/"
                                              "hayfind/releases/tag/v0.1.8\n", ""))


class TestTheVersionSomebodyCameFrom(Base):
    def test_the_first_command_notes_it(self):
        for args in (["status"], ["config"], ["collect", "--incremental"], ["setup", "--no-deploy"]):
            with self.subTest(args):
                w = old_mac(self)
                old_copy(w, "0.1.4")
                w.run(*args)
                got = w.kept()
                self.assertEqual((got["shown"], got["before"], got["version"]), ("0.1.4", "0.1.4", NEW))
                self.assertEqual(os.stat(os.path.join(w.state, *W.FILE)).st_mode & 0o777, 0o600)

    def test_the_index_job_notes_it(self):
        w = old_mac(self)
        old_copy(w, "0.1.5")
        code = os.path.join(w.state, "code")
        os.symlink(w.src, code)
        w.libexec_run("job_steps.sh", HAYFIND_FAKE_IDLE_S="0")
        self.assertEqual(w.kept()["before"], "0.1.5")

    def test_the_index_job_notes_it_before_any_command_of_its_runs(self):
        w = old_mac(self)
        w.src = _package(NEW)
        with open(os.path.join(w.src, "hayfind", "cli.py"), "w", encoding="utf-8") as f:
            f.write("raise SystemExit(1)\n")
        old_copy(w, "0.1.5")
        os.symlink(w.src, os.path.join(w.state, "code"))
        w.libexec_run("job_steps.sh", HAYFIND_FAKE_IDLE_S="0")
        self.assertEqual(w.kept()["before"], "0.1.5")

    def test_three_deploys_before_anything_else_ran(self):
        w = old_mac(self)
        old_copy(w, "0.1.4")
        for i in range(4):
            rc, out, err = w.run("deploy")
            self.assertEqual(rc, 0, out + err)
        self.assertEqual(w.kept()["before"], "0.1.4")
        self.assertIn("since 0.1.4", w.run("whats-new")[1])

    def test_the_newest_older_copy_counts(self):
        w = old_mac(self)
        self.assertIn("New in hayfind 0.1.7.", w.run("whats-new", patch="W = __import__('hayfind.whats_new')"
                                                     ".whats_new\nW.note = lambda env=None: None\n")[1])
        old_copy(w, "0.1.4", "20260101-000000-1", 300)
        old_copy(w, "0.1.5", "20260102-000000-1", 200)
        old_copy(w, "0.1.7", "20260103-000000-1", 100)
        old_copy(w, "0.1.10", "20260104-000000-1", 50)
        old_copy(w, "junk", "20260105-000000-1", 20)
        with mock.patch.object(hayfind, "__version__", NEW):
            self.assertEqual(W.came_from(w.env()), "0.1.5")

    def test_a_pipe_where_a_file_belongs_holds_nothing_up(self):
        w = old_mac(self)
        old_copy(w, "0.1.4", "20260101-000000-1", 300)
        old_copy(w, "0.1.5", "20260102-000000-1", 200)
        w.pipe(w.state, "code-20260102-000000-1", "hayfind", "__init__.py")
        w.lib("note")
        self.assertEqual("0.1.4", w.kept()["before"])
        w.pipe(".claude", "plugins", "installed_plugins.json")
        w.pipe("Library", "LaunchAgents", labels.label("index") + ".plist")
        self.assertIn("NEEDS YOU", w.lib("x", "W.cmd_whats_new(None)").stdout)
        w.pipe(w.state, *W.FILE)
        for what in ("note", "notice"):
            self.assertEqual("", w.lib(what).stderr)
        self.assertIn("NEEDS YOU", w.lib("x", "W.cmd_whats_new(None)").stdout)

    def test_a_file_is_read_to_its_limit_and_through_a_link(self):
        d = os.path.realpath(tempfile.mkdtemp(prefix="hf-wr-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, d, True)
        p = os.path.join(d, "a")
        with open(p, "wb") as f:
            f.write(b"x" * 100)
        os.symlink(p, os.path.join(d, "b"))
        self.assertEqual(W._start_of(os.path.join(d, "b"), 10), b"x" * 10)
        free = os.dup(0)
        os.close(free)
        for bad in (d, "/dev/null", os.path.join(d, "none")):
            self.assertRaises(OSError, W._start_of, bad, 10)
        again = os.dup(0)
        os.close(again)
        self.assertEqual(free, again)                            # nothing was left open

    def test_the_page_after_two_upgrades_can_be_opened_again(self):
        w = old_mac(self, NEW)
        w.run("config")
        w.src = package("0.1.8")
        w.run("config")
        for _ in range(3):
            rc, text = w.ask((ON, ""), args=["whats-new"])
            self.assertIn("New in hayfind since 0.1.6.", text)
            self.assertIn("YOU CAN SET IT", text)
        self.assertEqual(("0.1.8", "0.1.6"), (w.kept()["shown"], w.kept()["before"]))
        w.src = package("0.1.9")
        w.run("config")
        self.assertEqual("0.1.8", w.kept()["before"])            # the next upgrade begins where the last page ended

    def test_after_going_back_the_page_lowers_nothing(self):
        w = old_mac(self)
        w.keep(shown="0.1.8", before="0.1.6", version="0.1.8")
        rc, text = w.ask((ON, ""), args=["whats-new"])
        self.assertEqual(rc, 0, text)
        self.assertEqual(("0.1.8", "0.1.8"), (w.kept()["shown"], w.kept()["version"]))

    def test_it_never_goes_down_and_news_adds_up(self):
        w = old_mac(self)
        env = w.env()
        seen = []
        for v in ("0.1.7rc0", "0.1.7", "0.1.6", "0.1.7", "0.1.10", "0.1.9", "0.1.10"):
            with mock.patch.object(hayfind, "__version__", v):
                W.note(env)
            got = w.kept()
            seen.append((got["shown"], got["before"], got["version"]))
        self.assertEqual(seen, [("0.1.6", "0.1.6", "0.1.7rc0")] * 4 + [("0.1.6", "0.1.7rc0", "0.1.10")] * 3)
        with mock.patch.object(hayfind, "__version__", "0.1.6"):
            W.mark_shown(env)
            W.note_new_mac(env)
        self.assertEqual(w.kept()["shown"], "0.1.10")

    def test_a_candidate_and_its_release_are_one(self):
        w = old_mac(self, "0.1.7rc0")
        rc, text = w.ask((ON, ""), args=["whats-new"])
        self.assertTrue(text.startswith("New in hayfind 0.1.7rc0. "), text)
        w.src = package()
        self.assertFalse("updated to" in w.ask(args=["status"], HAYFIND_NO_AUTODEPLOY="1")[1])
        self.assertIsNone(W.order("abc"))
        self.assertLess(W.release("0.1.7"), W.release("0.1.10"))
        self.assertEqual(W.release("0.1.7rc2"), W.release("0.1.7"))

    @unittest.skipUnless(WHEEL, "HAYFIND_TEST_OLD_WHEEL names no wheel")
    def test_after_the_real_0_1_6(self):
        for policy in ("idle", "light", "off"):
            with self.subTest(policy):
                w = World(self)
                w.src = wheel()
                rc, out, err = w.run("setup", "--root", w.home + "/Notes", "--load", "all")
                self.assertEqual(rc, 0, out + err)
                d = w.data()
                d["schedule"] = {"policy": policy}
                w.set_up(d)
                before = w.settings()
                w.src = package()
                rc, out, err = w.run("whats-new")
                self.assertIn("New in hayfind 0.1.7.", out)
                for r in W.ROWS:
                    if W.release(r.version) == W.release(NEW) and r.group == W.SET and \
                            not set(r.units) & W.missing_units():
                        self.assertEqual(out.count("  " + (r.listed or r.text)), 1, r.id)
                self.assertRegex(out, r"When big jobs run, such as a new index +%s\n" % {
                    "idle": "when you're away", "light": "never", "off": "off"}[policy])
                rc, text = w.ask((ON, ""), (YES_NO, ""))
                self.assertEqual(rc, 0, text)
                self.assertEqual(w.settings(), before)
                self.assertEqual(w.kept()["before"], "0.1.6")


class TestTheNotification(Base):
    DAY = 24 * 3600 + 5

    def notice(self, w, *how):
        r = w.libexec_run(*(how or ("hayfind-run", "whats_new", "notice")))
        return r

    def test_once_a_day_after_the_update(self):
        w = old_mac(self)
        self.notice(w)                                           # the update's first day
        self.assertEqual(w.notices(), [])
        w.keep(since=time.time() - self.DAY)
        r = self.notice(w, "freshness_check.sh")
        got = w.notices()
        self.assertEqual(len(got), 1, r.stdout + r.stderr)
        self.assertTrue(got[0]["subject"].endswith("updated to 0.1.7"))
        self.assertEqual(got[0]["body"], "hayfind was updated to 0.1.7. To see what's new and what you can set, type "
                                         "this in Terminal: hayfind whats-new")
        w.write("x", "")
        os.unlink(os.path.join(w.state, "state", "alerts.json"))          # it isn't notify's debounce that keeps it to one
        self.notice(w, "freshness_check.sh")
        self.assertEqual(len(w.notices()), 1)
        self.assertEqual(w.kept()["shown"], "0.1.6")             # sent isn't seen

    def test_the_daily_check_says_the_same_with_and_without_it(self):
        w = old_mac(self)
        w.keep(shown=NEW, since=0)
        one = self.notice(w, "freshness_check.sh")
        w.keep(since=0)
        two = self.notice(w, "freshness_check.sh")
        self.assertEqual(len(w.notices()), 1)
        said = [[x for x in r.stdout.splitlines() if x.startswith("PROBLEM")] for r in (one, two)]
        self.assertEqual((one.returncode, said[0]), (two.returncode, said[1]))
        w.keep(since=0)
        os.unlink(os.path.join(w.state, "state", "alerts.json"))
        self.notice(w, "freshness_check.sh", "--job")            # the index job's own check sends none
        self.assertEqual(len(w.notices()), 1)

    def test_not_after_the_page_and_not_with_a_clock_set_back(self):
        w = old_mac(self)
        w.keep(shown=NEW, since=0)
        self.notice(w)
        w.keep(since=time.time() + self.DAY)
        self.notice(w)
        self.assertEqual(w.notices(), [])

    def test_a_failure_is_tried_again(self):
        w = old_mac(self)
        w.keep(since=0)
        from hayfind import notify
        said = []
        with mock.patch.object(hayfind, "__version__", NEW), mock.patch.dict(os.environ, w.env(), clear=True), \
                mock.patch.object(notify, "alert", lambda *a, **k: said.append(a) or "not sent: no"):
            self.assertEqual(W.notice(), "not sent: no")
            self.assertIsNone(w.kept()["told"])
            W.notice()
        self.assertEqual(len(said), 2)

    def test_one_that_cant_be_kept_isnt_sent(self):
        loud = "import hayfind.notify as N\nN.alert = lambda *a, **k: print('SENT') or 'sent'\n"
        w = old_mac(self)
        w.keep(since=0)
        self.assertEqual("", w.lib("notice", loud + "def no(*a, **k):\n    raise OSError(28, 'full')\nW._write = no\n")
                         .stdout)
        self.assertEqual("SENT\n", w.lib("notice", loud).stdout)
        self.assertEqual("", w.lib("notice", loud).stdout)

    def test_going_back_is_no_update(self):
        w = old_mac(self)
        w.keep(since=0, told="0.1.8", version="0.1.8")
        self.notice(w)
        self.assertEqual(w.notices(), [])
        w.keep(since=0, told="junk")
        self.notice(w)
        self.assertEqual(len(w.notices()), 1)

    def test_it_never_looks_at_claude_codes_files(self):
        w = old_mac(self)
        w.keep(since=0)
        w.plugins("0.1.6")
        r = w.lib("notice", "def hook(name, a):\n    if name == 'open' and '.claude' in str(a[0]):\n"
                            "        print('LOOKED')\nsys.addaudithook(hook)\n")
        self.assertEqual((r.stdout, r.stderr), ("", ""))
        self.assertEqual(len(w.notices()), 1)

    def test_the_next_version_has_one_of_its_own(self):
        w = old_mac(self, "0.1.8")
        w.keep(since=0, told=NEW)
        self.notice(w)                                           # 0.1.8's first day
        self.assertEqual(w.notices(), [])
        w.keep(since=0, told=NEW, version="0.1.8")
        self.notice(w)
        self.assertEqual([x["subject"].split()[-1] for x in w.notices()], ["0.1.8"])


LOOK = r"""
import argparse, json, sys
sys.path.insert(0, sys.argv[1])
from hayfind import cli, config
out = set()
def walk(p, pre):
    for a in p._actions:
        if isinstance(a, argparse._SubParsersAction):
            for n, q in a.choices.items():
                walk(q, pre + [n])
        else:
            out.update(" ".join(pre + [o]) for o in a.option_strings if o not in ("-h", "--help"))
    if pre:
        out.add(" ".join(pre))
try:
    walk(cli.parser({}), [])
except TypeError:
    walk(cli.parser(), [])
schema = {}
for k, f in config.SCHEMA.items():
    schema[k] = f.describe() if hasattr(f, "describe") else str(f)
print(json.dumps([sorted(out), schema], default=str))
"""


def looked(src):
    r = subprocess.run([sys.executable, "-I", "-B", "-c", LOOK, str(src)], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, r.stderr
    return json.loads(r.stdout)


# New in 0.1.7 without a setting and without a command of its own: each needs its row by name.
FEATURES = {"places", "mentioned", "apps_off", "thai", "awake", "drive", "osaurus"}


class TestTheTable(Base):
    """H81: what 0.1.6 didn't have is in the news, or in EXCEPTIONS with a reason. Later releases live from this."""

    def test_the_table_is_whole(self):
        ids = [r.id for r in W.ROWS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertLessEqual(FEATURES, set(ids))
        self.assertEqual({r.id for r in W.ROWS if r.group == W.SET}, set(W.CHANGE))
        for r in W.ROWS:
            self.assertIsNotNone(W.release(r.version), r.id)
            self.assertEqual((set(r.new), set(r.old)), (set(r.keys),) * 2, "%s: both defaults" % r.id)
            self.assertTrue(r.commands or r.group != W.SET, r.id)
        for k, why in W.EXCEPTIONS.items():
            self.assertGreater(len(why), 20, k)
        self.assertEqual([k for r in W.ROWS for k in r.keys if k in W.EXCEPTIONS], [])

    def test_every_settings_default_is_what_the_table_says(self):
        w = World(self)
        w.run("setup", "--root", w.home + "/Notes")
        fresh = config.load(env=w.env())
        for r in W.ROWS:
            for k, want in r.new.items():
                if set(r.units) & W.missing_units() or want == W.ASKED:
                    continue
                with self.subTest(k):
                    if k.startswith("schedule."):
                        from hayfind import when
                        self.assertEqual(when._sched(fresh, w.env())[k.split(".")[1]], want)
                    else:
                        self.assertEqual(fresh.get(k) or type(want)(), want)
        for policy in ("idle", "light", "off"):
            w = old_mac(self, schedule={"policy": policy})
            from hayfind import when
            now, prof = when._sched(config.load(env=w.env()), w.env()), config.load(env=w.env())
            for r in W.ROWS:
                for k, want in r.old.items():
                    if set(r.units) & W.missing_units():
                        continue
                    if k.startswith("schedule."):
                        self.assertEqual(now[k.split(".")[1]], want[policy] if isinstance(want, dict) else want, k)
                    else:
                        self.assertEqual(prof.get(k) or None, want or None, k)

    def test_every_command_in_the_table_is_one(self):
        """Each is parsed by the package's own parser. One whose unit isn't in may be missing."""
        from hayfind import cli
        import shlex
        p = cli.parser({})
        for r in W.ROWS:
            if set(r.units) & W.missing_units():
                continue
            for c in W._commands(r):
                with self.subTest(c), contextlib.redirect_stderr(open(os.devnull, "w")) as nul:
                    argv = shlex.split(c) + (["words"] if " --in " in c else [])
                    self.assertEqual(argv.pop(0), "hayfind")
                    if argv[0] != "collect":                     # its options are collect.py's own
                        try:
                            p.parse_args(argv)
                        except SystemExit:
                            self.fail("not a command: " + c)
                    nul.close()

    @unittest.skipUnless(WHEEL, "HAYFIND_TEST_OLD_WHEEL names no wheel")
    def test_whatever_0_1_6_did_not_have_has_a_row_or_a_reason(self):
        old, new = looked(wheel()), looked(package())
        parents = {k.rsplit(".", 1)[0] for k in new[1] if "." in k}
        rows = {k for r in W.ROWS for k in r.keys}
        for k in sorted(set(new[1]) - set(old[1])):
            if k in parents and k not in rows:                   # only holds the ones below it
                continue
            self.assertTrue(k in rows or k in W.EXCEPTIONS, "the setting %s has no row in whats_new.ROWS and no reason "
                            "in whats_new.EXCEPTIONS" % k)
        self.assertEqual([k for k in rows if k not in new[1] and k not in parents], [])
        known = [c.split()[1:] for r in W.ROWS for c in r.commands] + [k.split() for k in W.EXCEPTIONS]
        fresh = sorted(set(new[0]) - set(old[0]))
        self.assertIn("exclude --name", fresh)
        for c in fresh:
            words = c.split()
            option = words[-1].startswith("--")
            if option and " ".join(words[:-1]) not in old[0] and c not in newcommands.BODIES:
                continue                                         # an option of a new command, which is looked at itself
            if c in GROUPS:                                      # it only holds the commands below it
                continue
            self.assertTrue(_has(known, words), "the command `hayfind %s` has no row in whats_new.ROWS and no reason in "
                            "whats_new.EXCEPTIONS" % c)

    def test_every_body_that_is_in_has_a_row_or_a_reason(self):
        known = [c.split()[1:] for r in W.ROWS for c in r.commands] + [k.split() for k in W.EXCEPTIONS]
        for c in newcommands.BODIES:
            words = [w for w in c.split() if w not in ("PATH", "--apply")]
            self.assertTrue(_has(known, words), c)


GROUPS = ("locations", "run", "models set")


def _has(known, words):
    """Is `words` (a command, perhaps with an option) the start of a known one, or its command with that option?"""
    for k in known:
        if k[:len(words)] == words:
            return True
        if words[-1].startswith("-") and words[-1] in k and k[:len(words) - 1] == words[:-1]:
            return True
    return False

