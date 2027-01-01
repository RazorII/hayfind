"""test_s_profile_wiring.py: paths, tools, the time zone, folder tags and the deny-list come from the profile.

    scripts/run-tests.sh test_s_profile_wiring

- A stranger's profile (nothing but the contract fields): the system's zone, no folder tags, tools found on
  PATH, no files root, transcripts in ~/.claude/projects, the GPU lock in <state>/run, no fetch tools, no skipped
  transcript folders, the built-in skipped folder names, the owner labelled User, a reranker floor of 3/8 of
  the Mac's memory.
- The legacy fixture (tests/fixtures/profile-legacy.template.json): tags two levels deep, its root and
  transcripts folder, and the zone the run's overlay gives the legacy test profile (the fixture names none).
- Each profile key reaches its constant; the HAYFIND_* path variables still win over the profile.
- An index that records a zone makes it the zone of every date written; a zone this Mac doesn't know stops a
  writer and leaves a reader on the zone it had.
- A day's midnight carries the offset parse_ts gives it, to the second.
- The deny-list is denylist.py's core plus what plug-ins add, read as literals and never run; plug-ins can
  only add to the deny lists, an entry that could never match stops the guard, and name entries are
  lower-cased as the guard matches them.
- Every shell script takes its zone and PATH from the profile, and none holds a zone or an offset of its own;
  the owner's earlier installer (private since the split; with the private folder, _owner) does the same and finds a
  tool where the package will find it.

Each profile is loaded in a child process (the modules read it at import), with a temp HOME and HAYFIND_HOME.
Standard library only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from _harness import (FIRST_ROOT_ATTR, FIRST_ROOT_VAR, LIBEXEC, PKG, SRC, SWEEP_DIR, require_temp_home,  # noqa: E402
                      zone_name)
import _owner                        # noqa: E402
from _legacy_zone import legacy_profile, run_zone   # noqa: E402

from hayfind import config as P      # noqa: E402
from hayfind import denylist as D    # noqa: E402

PY = "/usr/bin/python3"
STRANGER = {"contract": "profile", "contract_version": 1}
LEGACY_ZONE = run_zone()       # the legacy test profile's zone: the run's overlay gives it, never the fixture
SHELLS = ("run_job.sh", "job_steps.sh", "freshness_check.sh", "build_full.sh", "deploy.sh")
# The owner's earlier installer, private since the split (_owner.LEGACY): checked with the package's scripts when
# the private folder is here.
OWNER_INSTALL = "install.sh"
ALL_SHELLS = SHELLS + ((OWNER_INSTALL,) if _owner.HAVE else ())


def shell_text(script):
    """A script's text: the package's libexec, or the owner's installer from the private folder."""
    return ((_owner.LEGACY if script == OWNER_INSTALL else LIBEXEC) / script).read_text(encoding="utf-8")

PROBE_TEMPLATE = r"""
import json, os, sys
sys.path.insert(0, sys.argv[1])
from hayfind import common as C
from hayfind.readers import convo, files
from hayfind import redact, server, guard, models
out = {
    "zone": C.parse_ts("2000-01-01").tzinfo.key, "now": C.now_iso(), "root": str(getattr(C, "@ROOT_ATTR@")), "projects": str(C.PROJECTS),
    "gpu_dir": str(C.GPU_DIR), "home": str(C.HOME), "skip_projects": sorted(C.SKIP_PROJECTS),
    "tag_marker": C.TAG_MARKER, "tag_depth": C.TAG_DEPTH, "tags": sorted(C.workstations(refresh=True)),
    "fetch_tools": convo.FETCH_TOOLS.pattern, "owner_label": convo.OWNER_LABEL,
    "skip_dirs": sorted(files.SKIP_DIRS), "pdftotext": files.PDFTOTEXT, "pdfinfo": files.PDFINFO,
    "textutil": files.TEXTUTIL, "scanner": redact.SCANNER.path, "reranker_floor": server.RERANKER_MIN_FREE_GIB,
    "physical_gib": C.physical_gib(), "no_root": str(C.NO_ROOT), "missing_dir": C.MISSING_TOOL_DIR,
    "cred_paths": sorted(guard.S.CREDENTIAL_PATHS), "device": models._device() if C.SETTINGS["models.device"] != "auto" else None,
    "system_zone": C.config.system_zone(),
}
print(json.dumps(out))
"""
PROBE = PROBE_TEMPLATE.replace("@ROOT_ATTR@", FIRST_ROOT_ATTR)


class _Child(unittest.TestCase):
    def setUp(self):
        require_temp_home("test_s_profile_wiring")
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-pw-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.home = os.path.join(self.tmp, "home")
        self.state = os.path.join(self.tmp, "state")
        self.bin = os.path.join(self.tmp, "bin")
        for d in (self.home, self.state, self.bin):
            os.makedirs(d)

    def env(self, profile=None, **extra):
        e = {"HOME": self.home, "HAYFIND_HOME": self.state, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin",
             "LANG": "en_US.UTF-8", "HAYFIND_FAKE_MODELS": "1", "HAYFIND_NO_AUTODEPLOY": "1",
             "PYTHONDONTWRITEBYTECODE": "1"}
        if profile is not None:
            path = os.path.join(self.tmp, "profile-%d.json" % len(os.listdir(self.tmp)))
            with open(path, "w", encoding="utf-8") as f:
                f.write(profile if isinstance(profile, str) else json.dumps(profile))
            e["HAYFIND_PROFILE"] = path
        e.update(extra)
        return {k: v for k, v in e.items() if v is not None}

    def probe(self, profile=None, code=PROBE, ok=True, **extra):
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(SRC)], env=self.env(profile, **extra),
                           capture_output=True, text=True, timeout=120, cwd=self.tmp)
        if not ok:
            return r
        self.assertEqual(r.returncode, 0, r.stderr[-3000:])
        return json.loads(r.stdout.strip().splitlines()[-1])

    def fake_tool(self, name, where=None):
        p = os.path.join(where or self.bin, name)
        with open(p, "w") as f:
            f.write("#!/bin/sh\nexit 0\n")
        os.chmod(p, 0o755)
        return p

    def legacy(self, root, projects):
        return legacy_profile(root, projects)


def _offset(zone, when=None):
    from zoneinfo import ZoneInfo
    z = (when or datetime.now(ZoneInfo(zone))).astimezone(ZoneInfo(zone)).strftime("%z")
    return z[:3] + ":" + z[3:]


class TestStrangerProfile(_Child):
    def test_a_profile_with_nothing_set(self):
        for name in ("pdftotext", "pdfinfo", "gitleaks", "betterleaks"):
            self.fake_tool(name)
        os.makedirs(os.path.join(self.home, "Documents", "Garden"))
        Path(self.home, "Documents", "Garden", "CLAUDE.md").write_text("x")
        got = self.probe(STRANGER, PATH=self.bin + ":/usr/bin:/bin:/usr/sbin:/sbin", TZ=None)
        self.assertEqual(got["zone"], got["system_zone"])
        self.assertTrue(got["now"].endswith(_offset(got["zone"])), got["now"])
        self.assertIsNone(got["tag_marker"])
        self.assertEqual(got["tags"], [])
        self.assertEqual(got["root"], got["no_root"])
        self.assertEqual(got["projects"], os.path.join(self.home, ".claude", "projects"))
        self.assertEqual(got["gpu_dir"], os.path.join(self.state, "run"))
        self.assertEqual(got["skip_projects"], [])
        self.assertEqual(got["owner_label"], "User")
        self.assertEqual(got["skip_dirs"], sorted(
            {".git", ".claude", ".obsidian", ".Trash", "node_modules", "__pycache__", "venv", ".venv"}))
        for name, tool in (("pdftotext", "pdftotext"), ("pdfinfo", "pdfinfo"), ("scanner", "betterleaks")):
            self.assertEqual(got[name], os.path.join(self.bin, tool), name)
        self.assertEqual(got["textutil"], shutil.which("textutil", path="/usr/bin") or got["missing_dir"] + "/textutil")
        if got["physical_gib"]:
            self.assertAlmostEqual(got["reranker_floor"], round(got["physical_gib"] * 3 / 8, 1))

    def test_the_fetch_tools_match_nothing_by_default(self):
        code = ("import sys\nsys.path.insert(0, sys.argv[1])\nfrom hayfind.readers import convo\n"
                "print(any(convo.FETCH_TOOLS.search(c) for c in ('fetch.py https://a.example', '', 'x' * 50)))\n")
        r = self.probe(STRANGER, code=code, ok=False)
        self.assertEqual(r.stdout.strip(), "False", r.stderr[-2000:])

    def test_the_zone_follows_the_system_when_the_profile_names_none(self):
        got = self.probe(STRANGER, TZ="Pacific/Auckland")
        self.assertEqual(got["zone"], "Pacific/Auckland")
        self.assertTrue(got["now"].endswith(_offset("Pacific/Auckland")), got["now"])

    def test_a_tool_on_no_path_is_a_path_that_never_exists(self):
        got = self.probe(STRANGER, PATH="/usr/bin:/bin")
        for name, tool in (("pdftotext", "pdftotext"), ("scanner", "gitleaks")):
            if got[name] != got["missing_dir"] + "/" + tool:            # Homebrew's usual folders hold one here
                self.assertTrue(got[name].startswith(("/opt/homebrew/bin/", "/usr/local/bin/")), got[name])
            self.assertTrue(os.path.isabs(got[name]))


class TestLegacyFixture(_Child):
    def test_the_fixture_gives_its_zone_tags_root_and_transcripts(self):
        root = os.path.join(self.tmp, "root")
        projects = os.path.join(self.tmp, "transcripts")
        for rel in ("A", "A/B", "A/B/C", "D", "E/F"):
            os.makedirs(os.path.join(root, rel))
        for rel in ("A", "A/B", "A/B/C", "E/F"):
            Path(root, rel, "CLAUDE.md").write_text("marker")
        got = self.probe(self.legacy(root, projects))
        self.assertEqual(got["zone"], LEGACY_ZONE)
        self.assertTrue(got["now"].endswith(_offset(LEGACY_ZONE)), got["now"])
        self.assertEqual((got["tag_marker"], got["tag_depth"]), ("CLAUDE.md", 2))
        self.assertEqual(got["tags"], ["A", "A/B", "E/F"])               # two levels down, not three
        self.assertEqual(got["root"], root)
        self.assertEqual(got["projects"], projects)


class TestProfileKeys(_Child):
    def test_each_key_reaches_its_constant(self):
        tools = {n: self.fake_tool(n, self.tmp) for n in ("pdftotext", "pdfinfo", "gitleaks", "textutil")}
        lock = os.path.join(self.tmp, "lock")
        prof = dict(STRANGER, roots=["~/notes", "~/more"], timezone="Europe/Paris",
                    tags={"marker_file": "TAG.txt", "depth": 1},
                    exclude={"dir_names": ["_private", "logs"]}, memory={"reranker_min_free_gib": 7.5},
                    gpu={"lock_dir": lock}, tools=tools,
                    readers={"convo": {"projects": "~/transcripts", "owner_label": "Robin",
                                       "fetch_tools": ["fetch_page\\.py", "get-video"],
                                       "skip_projects": ["-already-a-name",
                                                         "~/Library/Application Support/Some Agent"]}})
        os.makedirs(os.path.join(self.home, "notes", "Garden", "Deep"))
        Path(self.home, "notes", "Garden", "TAG.txt").write_text("x")
        Path(self.home, "notes", "Garden", "Deep", "TAG.txt").write_text("x")
        got = self.probe(prof, HAYFIND_GPU_DIR=None)
        self.assertEqual(got["root"], os.path.join(self.home, "notes"))
        self.assertEqual(got["projects"], os.path.join(self.home, "transcripts"))
        self.assertEqual(got["zone"], "Europe/Paris")
        self.assertEqual(got["tags"], ["Garden"])
        self.assertEqual(got["gpu_dir"], lock)
        self.assertEqual(got["reranker_floor"], 7.5)
        self.assertEqual(got["owner_label"], "Robin")
        self.assertEqual(got["fetch_tools"], "(?:fetch_page\\.py)|(?:get-video)")
        self.assertIn("_private", got["skip_dirs"])
        self.assertIn(".git", got["skip_dirs"])
        for n, p in tools.items():
            self.assertEqual(got["scanner" if n == "gitleaks" else n], p, n)
        enc = "".join(c if c.isascii() and c.isalnum() else "-" for c in self.home)
        self.assertEqual(got["skip_projects"],
                         sorted(["-already-a-name", enc + "-Library-Application-Support-Some-Agent"]))

    def test_one_fetch_tool_keeps_its_own_pattern(self):
        got = self.probe(dict(STRANGER, readers={"convo": {"fetch_tools": "fetch_page\\.py|get-video"}}))
        self.assertEqual(got["fetch_tools"], "fetch_page\\.py|get-video")

    def test_the_model_device_is_the_profiles(self):
        got = self.probe(dict(STRANGER, models={"device": "cpu"}))
        self.assertEqual(got["device"], "cpu")

    def test_bad_reader_values_stop_with_the_reason(self):
        for conf, word in (({"owner_label": "Me: x"}, "owner_label"), ({"owner_label": "Claude"}, "owner_label"),
                           ({"fetch_tools": "("}, "fetch_tools"), ({"fetch_tools": 3}, "fetch_tools"),
                           ({"skip_projects": "one-string"}, "skip_projects"), ({"projects": ["a"]}, "projects")):
            with self.subTest(conf=conf):
                r = self.probe(dict(STRANGER, readers={"convo": conf}), ok=False)
                self.assertNotEqual(r.returncode, 0)
                self.assertIn(word, r.stderr)
                self.assertNotIn("Traceback", r.stderr)

    def test_a_profile_that_cant_be_used_stops_the_import(self):
        r = self.probe('{"contract": "profile", "roots": 3}', ok=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("the profile can't be used", r.stderr)

    def test_the_variables_still_win_over_the_profile(self):
        prof = dict(STRANGER, roots=["~/notes"], gpu={"lock_dir": "~/lock"},
                    readers={"convo": {"projects": "~/transcripts"}})
        got = self.probe(prof, HAYFIND_PROJECTS=os.path.join(self.tmp, "p"), HAYFIND_GPU_DIR=os.path.join(self.tmp, "g"),
                         **{FIRST_ROOT_VAR: os.path.join(self.tmp, "c")})
        self.assertEqual((got["root"], got["projects"], got["gpu_dir"]),
                         tuple(os.path.join(self.tmp, x) for x in ("c", "p", "g")))
        r = self.probe(prof, ok=False, HAYFIND_GPU_DIR=os.path.join(self.tmp, "g"), HAYFIND_FAKE_MODELS=None)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("HAYFIND_GPU_DIR is refused", r.stderr)


class TestProjectFolderNames(unittest.TestCase):
    def test_every_code_unit_that_isnt_a_letter_or_digit_is_a_dash(self):
        from hayfind import common as C
        self.assertEqual(C.claude_project_dir("/Users/me/My App.v2"), "-Users-me-My-App-v2")
        self.assertEqual(C.claude_project_dir("/a/b\U0001F527\U0001F33F c/\u00e9"), "-a-b-----c--")


ZONE_CODE = r"""
import json, sqlite3, sys
sys.path.insert(0, sys.argv[1])
from hayfind import common as C
step, zone = sys.argv[2], sys.argv[3]
out = {"before": C.parse_ts("2000-01-01").tzinfo.key}
if step == "set":
    db = C.open_index()
    db.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('timezone', ?)", (zone,))
    db.commit(); db.close()
    out["after_set"] = C.parse_ts("2000-01-01").tzinfo.key
elif step == "read":
    db = C.open_index(readonly=True); db.close()
elif step == "write":
    try:
        db = C.open_index(); db.close()
    except RuntimeError as e:
        out["error"] = str(e)
out["zone"] = C.parse_ts("2000-01-01").tzinfo.key
out["now"] = C.now_iso()
out["day"] = C.day_start_iso("2026-07-01")
print(json.dumps(out))
"""


class TestIndexZone(_Child):
    def _run(self, step, zone, **extra):
        r = subprocess.run([PY, "-I", "-B", "-c", ZONE_CODE, str(SRC), step, zone],
                           env=self.env(self.profile_text, **extra), capture_output=True, text=True, timeout=120,
                           cwd=self.tmp)
        self.assertEqual(r.returncode, 0, r.stderr[-3000:])
        return json.loads(r.stdout.strip().splitlines()[-1])

    def setUp(self):
        super().setUp()
        self.profile_text = json.dumps(dict(STRANGER, timezone="Europe/Paris"))

    def test_a_new_index_keeps_the_profiles_zone(self):
        got = self._run("write", "")
        self.assertEqual(got["zone"], "Europe/Paris")
        self.assertNotIn("error", got)
        self.assertEqual(got["day"], "2026-07-01T00:00:00" + _offset("Europe/Paris", datetime(2026, 7, 1, 12)))

    def test_the_index_zone_wins_on_open(self):
        got = self._run("set", "America/New_York")
        self.assertEqual(got["before"], "Europe/Paris")
        for step in ("read", "write"):
            with self.subTest(step=step):
                got = self._run(step, "")
                self.assertEqual(got["zone"], "America/New_York")
                self.assertTrue(got["now"].endswith(_offset("America/New_York")), got["now"])
                self.assertEqual(got["day"], "2026-07-01T00:00:00"
                                 + _offset("America/New_York", datetime(2026, 7, 1, 12)))

    def test_an_unknown_index_zone_stops_a_writer_only(self):
        self._run("set", "Europe/Paris")
        db = sqlite3.connect(os.path.join(self.state, "index.db"))
        db.execute("UPDATE meta SET value='Nowhere/Atlantis' WHERE key='timezone'")
        db.commit()
        db.close()
        got = self._run("write", "")
        self.assertIn("doesn't know", got.get("error", ""))
        got = self._run("read", "")
        self.assertEqual(got["zone"], "Europe/Paris")
        self.assertNotIn("error", got)


class TestDayStart(unittest.TestCase):
    def test_midnight_with_that_days_offset(self):
        from hayfind import common as C
        saved = zone_name()
        self.addCleanup(C.set_zone, saved)
        C.set_zone("Europe/Paris")
        self.assertEqual(C.day_start_iso("2026-01-15"), "2026-01-15T00:00:00" + _offset("Europe/Paris", datetime(2026, 1, 15, 12)))
        self.assertEqual(C.day_start_iso("2026-07-15"), "2026-07-15T00:00:00" + _offset("Europe/Paris", datetime(2026, 7, 15, 12)))
        self.assertNotEqual(C.day_start_iso("2026-01-15")[-6:], C.day_start_iso("2026-07-15")[-6:])
        with self.assertRaises(ValueError):
            C.set_zone("Nowhere/Atlantis")
        self.assertEqual(zone_name(), "Europe/Paris")

    def test_the_offset_is_whole_and_agrees_with_parse_ts(self):
        from hayfind import common as C
        saved = zone_name()
        self.addCleanup(C.set_zone, saved)
        C.set_zone("Europe/Paris")  # Paris mean time, +00:09:21, before 1911
        for day in ("1890-01-01", "1970-01-01", "2026-07-15"):
            with self.subTest(day=day):
                self.assertEqual(C.day_start_iso(day), C.parse_ts(day).isoformat(timespec="seconds"))
        self.assertEqual(C.day_start_iso("1890-01-01"), "1890-01-01T00:00:00+00:09:21")
        C.set_zone("Etc/GMT+5")                             # a fixed zone: the same offset for every date
        self.assertEqual(C.day_start_iso("1890-01-01"), "1890-01-01T00:00:00-05:00")
        self.assertEqual(C.parse_ts(-2208988800).isoformat(), "1899-12-31T19:00:00-05:00")
        self.assertEqual(C.day_start_iso("2026-10-01x"), "2026-10-01xT00:00:00-05:00")   # its text kept
        self.assertEqual(C.day_start_iso("someday"), "somedayT00:00:00-05:00")


class TestDenyList(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-dl-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def plugin(self, name, text, folder="p"):
        d = os.path.join(self.tmp, folder)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, name), "w", encoding="utf-8") as f:
            f.write(text)
        return d

    def test_sixteen_lists_and_no_plugin_means_the_core(self):
        self.assertEqual(len(D.NAMES), 16)
        s = D.load([])
        for n in D.NAMES:
            self.assertEqual(getattr(s, n), getattr(D, n), n)
        self.assertEqual(s.origins, {})

    def test_the_core_is_within_the_sweep_list_it_came_from(self):
        sweep = SWEEP_DIR / "sources.py"
        if not sweep.is_file():
            self.skipTest("no sweep list: set _HAYFIND_TEST_SWEEP_DIR (the runner does)")
        import ast
        tree = ast.parse(sweep.read_text(encoding="utf-8"))
        lists = {t.id: ast.literal_eval(n.value) for n in tree.body if isinstance(n, ast.Assign)
                 for t in n.targets if isinstance(t, ast.Name) and t.id in D.NAMES}
        own = {"SECRET_NAMES", "SECRET_ENDINGS", "SECRET_FILES", "SECRET_FILE_ENDINGS"}  # hayfind's own
        self.assertEqual(sorted(lists), sorted(set(D.NAMES) - own))
        added = {"CREDENTIAL_FILE_PARTS": {"id_dsa", "id_ecdsa"},   # and the entries hayfind added
                 "CREDENTIAL_PATHS": {
                     "~/Library/Mail", "~/Library/Mail Downloads", "~/Library/Containers/com.apple.mail",
                     "~/Library/Group Containers/group.com.apple.mail"}}
        for n in lists:
            core, theirs = getattr(D, n), lists[n]
            if n in added:
                self.assertTrue(added[n] <= set(core), n)
                core = set(core) - added[n]
            if n in D.DENY_LISTS:
                self.assertTrue(set(core) <= set(theirs), n)       # what the core lacks comes from plug-ins
            else:
                self.assertEqual(core, theirs, n)                   # a plug-in can't add these, so they're whole

    def test_a_plugin_adds_to_the_deny_lists_and_is_never_run(self):
        d = self.plugin("extra.py", "raise SystemExit('never run')\n"
                                    "DENYLIST_EXTRA = {'CREDENTIAL_PATHS': ['~/.vault-of-mine'],\n"
                                    "                  'BROWSER_STORE_DIRS': ['Odd Store']}\n")
        self.plugin("_private.py", "DENYLIST_EXTRA = {'CREDENTIAL_PATHS': ['~/.skipped']}\n", "p")
        self.plugin("test_x.py", "DENYLIST_EXTRA = {'CREDENTIAL_PATHS': ['~/.skipped-too']}\n", "p")
        self.plugin("reader.py", "READER = None\n", "p")
        s = D.load([d, d + "/"])
        self.assertEqual(s.CREDENTIAL_PATHS, D.CREDENTIAL_PATHS + ["~/.vault-of-mine"])
        self.assertEqual(s.BROWSER_STORE_DIRS, D.BROWSER_STORE_DIRS | {"Odd Store"})
        self.assertEqual(sorted(s.origins), ["BROWSER_STORE_DIRS", "CREDENTIAL_PATHS"])
        self.assertEqual(D.CREDENTIAL_PATHS.count("~/.vault-of-mine"), 0, "the core lists are never changed")

    def test_a_plugin_cant_widen_or_run_code(self):
        bad = ("DENYLIST_EXTRA = {'DOC_EXT': ['secret']}\n",
               "DENYLIST_EXTRA = {'SAFARI_ALLOWED': ['Cookies.binarycookies']}\n",
               "DENYLIST_EXTRA = {'CREDENTIAL_PATHS': '~/.one-string'}\n",
               "DENYLIST_EXTRA = {'CREDENTIAL_PATHS': ['']}\n",
               "DENYLIST_EXTRA = dict(CREDENTIAL_PATHS=['~/.x'])\n",
               "DENYLIST_EXTRA = ['~/.x']\n",
               "DENYLIST_EXTRA = {}\nDENYLIST_EXTRA = {}\n",
               "def f(:\n")
        for i, text in enumerate(bad):
            with self.subTest(text=text):
                d = self.plugin("x.py", text, "bad%d" % i)
                with self.assertRaises(D.DenyListError):
                    D.load([d])

    def test_an_entry_that_could_never_match_stops_the_guard(self):
        bad = ({"CREDENTIAL_PATHS": ["Library/MySecrets"]}, {"CREDENTIAL_PATHS": ["~someone/x"]},
               {"CREDENTIAL_NAME_PARTS": ["vault/app"]}, {"CREDENTIAL_FILES": ["keys/master.kdbx"]},
               {"CREDENTIAL_FILE_PARTS": ["a/b"]}, {"BROWSER_STORE_DIRS": ["Odd/Store"]},
               {"BROWSER_PROFILE_MARKERS": ["x/Local State"]})
        for i, extra in enumerate(bad):
            with self.subTest(extra=extra):
                d = self.plugin("x.py", "DENYLIST_EXTRA = %r\n" % (extra,), "never%d" % i)
                with self.assertRaises(D.DenyListError):
                    D.load([d])
        d = self.plugin("x.py", "DENYLIST_EXTRA = {'CREDENTIAL_PATHS': ['~', '/Volumes/Vault', '~/.v']}\n", "ok")
        self.assertEqual(D.load([d]).CREDENTIAL_PATHS[-3:], ["/Volumes/Vault", "~", "~/.v"])

    def test_name_entries_are_lower_cased_as_the_guard_matches_them(self):
        d = self.plugin("x.py", "DENYLIST_EXTRA = {'CREDENTIAL_NAME_PARTS': ['VaultApp'],\n"
                                "                  'CREDENTIAL_FILES': ['Master.kdbx'],\n"
                                "                  'CREDENTIAL_FILE_PARTS': ['APIKEY'],\n"
                                "                  'BROWSER_STORE_DIRS': ['Odd Store']}\n")
        s = D.load([d])
        self.assertIn("vaultapp", s.CREDENTIAL_NAME_PARTS)
        self.assertIn("master.kdbx", s.CREDENTIAL_FILES)
        self.assertIn("apikey", s.CREDENTIAL_FILE_PARTS)
        self.assertIn("Odd Store", s.BROWSER_STORE_DIRS)          # matched as written: kept as written
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        prof = os.path.join(self.tmp, "profile.json")
        with open(prof, "w") as f:
            json.dump({"contract": "profile", "plugin_paths": [d]}, f)
        env = {"HOME": home, "HAYFIND_HOME": os.path.join(self.tmp, "state"), "HAYFIND_PROFILE": prof,
               "PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
        code = ("import json, sys\nsys.path.insert(0, sys.argv[1])\nfrom hayfind import guard as G\nh = sys.argv[2]\n"
                "print(json.dumps([G.refuse(h + p, is_dir=False) is not None for p in\n"
                "    ('/My VaultApp Data/a.txt', '/docs/Master.kdbx', '/docs/my-apikey.bin', '/docs/notes.bin')]))\n")
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(SRC), home], env=env, capture_output=True, text=True,
                           timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        self.assertEqual(json.loads(r.stdout.strip().splitlines()[-1]), [True, True, True, False])

    def test_a_folder_that_cant_be_listed_stops_the_guard(self):
        with self.assertRaises(ImportError):
            D.load([os.path.join(self.tmp, "missing")])
        with self.assertRaises(TypeError):
            D.load(self.tmp)

    def test_the_guard_takes_the_profiles_plugins(self):
        d = self.plugin("extra.py", "DENYLIST_EXTRA = {'CREDENTIAL_PATHS': ['~/.vault-of-mine']}\n")
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        prof = os.path.join(self.tmp, "profile.json")
        with open(prof, "w") as f:
            json.dump({"contract": "profile", "plugin_paths": [d]}, f)
        env = {"HOME": home, "HAYFIND_HOME": os.path.join(self.tmp, "state"), "HAYFIND_PROFILE": prof,
               "PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
        code = ("import sys\nsys.path.insert(0, sys.argv[1])\nfrom hayfind import guard as G\n"
                "print(G.refuse(sys.argv[2] + '/.vault-of-mine/a.txt', is_dir=False) is not None)\n")
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(SRC), home], env=env, capture_output=True, text=True,
                           timeout=120)
        self.assertEqual(r.stdout.strip(), "True", r.stderr[-2000:])
        with open(os.path.join(d, "broken.py"), "w") as f:
            f.write("DENYLIST_EXTRA = {'CODE_EXT': ['key']}\n")
        r = subprocess.run([PY, "-I", "-B", "-c", code, str(SRC), home], env=env, capture_output=True, text=True,
                           timeout=120)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("DenyListError", r.stderr)


class TestShells(_Child):
    """Each script's settings block, run from a copy of the package (it finds hayfind.config two folders up)."""

    def block(self, script):
        text = shell_text(script)
        start = text.index('HF_TZ=""; HF_PATH=')
        end = text.index("hf_iso() {", start)
        end = text.index("\n", end) + 1
        return text[start:end]

    def run_block(self, script, profile):
        code = Path(self.tmp) / "code"
        if not code.exists():
            shutil.copytree(str(PKG), str(code / "hayfind"), ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        probe = code / "hayfind" / "libexec" / ("probe-" + script)
        probe.write_text("set -uo pipefail\n" + self.block(script) +
                         'echo "$HF_TZ|$HF_PATH|$(hf_iso)|${HF_TOOL_UV:-}|${HF_TOOL_GITLEAKS:-}"\n')
        r = subprocess.run(["/bin/bash", str(probe)], env=self.env(profile, TZ=None), capture_output=True, text=True,
                           timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        return r.stdout.strip().split("|")

    def test_every_script_takes_the_profiles_zone_and_path(self):
        prof = dict(STRANGER, timezone="America/New_York", tools={"extra_path": ["/opt/tools/bin"],
                                                                   "gitleaks": "/opt/tools/bin/gitleaks"})
        for script in ALL_SHELLS:
            with self.subTest(script=script):
                tz, path, iso, uv, gl = self.run_block(script, prof)
                self.assertEqual(tz, "America/New_York")
                self.assertEqual(path, "/usr/bin:/bin:/usr/sbin:/sbin:/opt/tools/bin")
                self.assertTrue(iso.endswith(_offset("America/New_York")), iso)
                self.assertRegex(iso, r"\A\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d\Z")
                if script == "install.sh":
                    self.assertEqual((uv, gl), ("", "/opt/tools/bin/gitleaks"))

    def test_an_unreadable_profile_falls_back_to_the_base_path(self):
        tz, path, iso, _, _ = self.run_block("job_steps.sh", '{"contract": "profile", "timezone": 3}')
        self.assertEqual((tz, path), ("", "/usr/bin:/bin:/usr/sbin:/sbin"))
        self.assertRegex(iso, r"[+-]\d\d:\d\d\Z")

    @_owner.needs_owner
    def test_install_finds_a_tool_where_the_package_finds_it(self):
        from hayfind import common as C
        text = shell_text(OWNER_INSTALL)
        self.assertIn('\nHF_TOOL_DIRS="%s"\n' % ":".join(C.TOOL_DIRS), text)
        start = text.index('HF_TZ=""; HF_PATH=')
        end = text.index("\n}\n", text.index("hf_tool() {", start)) + 3
        code = Path(self.tmp) / "code"
        shutil.copytree(str(PKG), str(code / "hayfind"), ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        probe = code / "hayfind" / "libexec" / "probe-tools.sh"
        probe.write_text("set -uo pipefail\n" + text[start:end] + 'for n in "$@"; do hf_tool "$n"; done\n')
        local = os.path.join(self.home, ".local", "bin")
        extra = os.path.join(self.tmp, "extra")
        os.makedirs(local)
        os.makedirs(extra)
        names = ("hf-only-local", "hf-on-extra", "uv")
        self.fake_tool("hf-only-local", local)               # where install.sh's PATH looks, the package doesn't
        self.fake_tool("hf-on-extra", extra)                 # the profile's tools.extra_path: both look there
        self.fake_tool("uv", local)
        prof = dict(STRANGER, tools={"extra_path": [extra]})
        r = subprocess.run(["/bin/bash", str(probe)] + list(names), env=self.env(prof), capture_output=True,
                           text=True, timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        got = r.stdout.strip().splitlines()
        install_path = "/usr/bin:/bin:/usr/sbin:/sbin:%s:/opt/homebrew/bin:/usr/local/bin:%s" % (extra, local)
        self.assertEqual(got, ["/nonexistent/not-on-path/hf-only-local", os.path.join(extra, "hf-on-extra"),
                               shutil.which("uv", path=install_path)])     # this one if no other uv is installed
        pkg = self.probe(prof, code="import json, sys\nsys.path.insert(0, sys.argv[1])\nfrom hayfind import common as C\n"
                                    "print(json.dumps([C.tool(n) for n in ('hf-only-local', 'hf-on-extra')]))\n",
                         PATH="/usr/bin:/bin:/usr/sbin:/sbin:" + extra)
        self.assertEqual(pkg, got[:2])

    def test_no_script_holds_a_zone_or_an_offset_of_its_own(self):
        for script in ALL_SHELLS:
            text = shell_text(script)
            with self.subTest(script=script):
                self.assertIsNone(re.search(r"\bTZ=[A-Za-z]", text))
                self.assertIsNone(re.search(r"%S[+-]\d\d:?\d\d", text))
                self.assertIsNone(re.search(r"timedelta\(hours=", text))
                self.assertEqual(len(re.findall(r"^export PATH=", text, re.M)), 1)


if __name__ == "__main__":
    unittest.main()
