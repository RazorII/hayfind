"""_doctor_locations_checks.py: `doctor --share` with the folder list `locations`, which test_s_doctor_locations
(/usr/bin/python3) and test_v_doctor_locations (the venv) both run, each on its own interpreter.

What they hold hayfind/doctor.py's Sharer to:
  * no folder of a row, indexed or left out, no pattern, no name and no folder ids are made from is in a shared
    report, as text or JSON: with a usable profile, with one of version 2 that doesn't load, and with a `locations`
    of any wrong type;
  * a path is found in another letter case, with its accents taken apart, and under /System/Volumes/Data;
  * a pattern counts with its parts; hayfind's own words (*.log, node_modules) stay as they are;
  * doctor names a left-out folder that isn't there any more, and --share doesn't, with a place of the system's before
    it, after it or between two; and one that no run of the index job could look at, without a write to the index;
  * a key the profile shouldn't have is not shared, though it is a number or a word of hayfind's own, and a command of
    hayfind's in a step stays whole, though a pattern is one of its words.
Every name here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import ast
import json
import os
import re
import subprocess
import sys
import unicodedata

from _harness import LIBEXEC, PKG, SRC     # noqa: E402
from hayfind import doctor as D            # noqa: E402
from hayfind import labels                 # noqa: E402
from test_s_doctor import Doctor, tools    # noqa: E402

E = chr(0xe9)
# Each name a profile below holds, and none of doctor's own words.
TELLING = ("Klienten", "2026", "Scheidung", "Strandhaus", "S" + E + "parate", "Gehalt", "Kranken", "Tagebuch", "Umzug")
CLEAN = r"""
import json, os, sys
sys.path[:0] = [%r]
from hayfind import doctor as D
try:
    from hayfind import common as C
except SystemExit:
    C = None
sh = D.Sharer(dict(os.environ), C)
print(json.dumps([sh.row({"level": "warn", "id": i, "message": m})["message"] for i, m in json.loads(sys.argv[1])]
                 + [sh.kept]))
""" % str(SRC)


class ShareChecks(object):
    def setUp(self):
        self.w = Doctor(self)
        self.prof = self.w.profile(tools())
        r = self.w.setup("--no-deploy", HAYFIND_PROFILE=self.prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        for d in ("Klienten 2026", "Klienten 2026/Scheidung", "Strandhaus"):
            os.makedirs(self.at(d))

    def at(self, *parts):
        return os.path.join(self.w.home, *parts)

    def write(self, locations, **more):
        data = dict(tools(), contract_version=2, locations=locations, id_roots=[self.at("Strandhaus. Umzug")])
        data.update(more)
        self.w.profile({k: v for k, v in data.items() if v is not None})

    def good(self, *more, **keys):
        """A usable list: an indexed folder, one left out inside it, one gone, and patterns of both kinds."""
        self.write([{"path": self.at("Klienten 2026"), "index": True, "skip": ["Gehalt 2026*", "*.log"]},
                    {"path": "~/Klienten 2026/Scheidung", "index": False},
                    {"path": self.at("S" + E + "parate Kasse"), "index": False}] + list(more),
                   exclude=dict({"patterns": ["*Kranken?akte*", "*.tmp"]}, **keys.pop("exclude", {})), **keys)

    def run_doctor(self, *args):
        return self.hayfind("doctor", *args)

    def collect(self):
        """Its exit code isn't looked at: a folder that can't be opened leaves the run unfinished."""
        self.assertNotIn("Traceback", self.hayfind("collect", "--json").stderr)

    def hayfind(self, *args):
        return subprocess.run([sys.executable, "-I", "-B", str(LIBEXEC / "hayfind")] + list(args),
                              env=self.w.env(HAYFIND_PROFILE=self.prof), capture_output=True, text=True, timeout=300,
                              stdin=subprocess.DEVNULL, cwd=self.w.root)

    def shared(self):
        """Both shared forms, checked to name nothing; the JSON's rows."""
        out = [self.run_doctor("--share"), self.run_doctor("--share", "--json")]
        for r in out:
            self.assertEqual(r.stderr, "")
            self.nothing_in(r.stdout)
        self.assertIn("checks", out[1].stdout)
        return json.loads(out[1].stdout)["checks"]

    def nothing_in(self, text):
        text = unicodedata.normalize("NFC", text).casefold()
        for name in TELLING:
            if name != "2026":                        # a year may be a date's
                self.assertNotIn(name.casefold(), text)
        self.assertNotIn(self.w.root.casefold(), text)

    def clean(self, *messages, **kw):
        """The messages as Sharer.row cleans them in a row `id`, in a process of their own; the kept names last."""
        r = subprocess.run([sys.executable, "-I", "-B", "-c", CLEAN,
                            json.dumps([(kw.get("id", "state"), m) for m in messages])],
                           env=self.w.env(HAYFIND_PROFILE=self.prof), capture_output=True, text=True, timeout=120,
                           stdin=subprocess.DEVNULL, cwd=self.w.root)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(r.stdout)

    def test_a_usable_list(self):
        self.good()
        self.shared()
        with open(self.at("Klienten 2026", "Scheidung.txt"), "w"):
            pass
        self.write([{"path": self.at("Strandhaus"), "index": True},
                    {"path": "~/Klienten 2026/Scheidung.txt", "index": True}])
        self.assertIn("Klienten", self.run_doctor("--json").stdout, "nothing to clean")
        self.shared()

    def test_the_settings_page_without_names(self):
        self.good()
        text, data = self.run_doctor("--share").stdout, json.loads(self.run_doctor("--share", "--json").stdout)
        self.nothing_in(text + json.dumps(data, ensure_ascii=False))
        page = "\n".join(data["page"])
        for want in ("FOLDERS", "  indexed     folder 1 ", "  left out    folder 2", "  left out    folder 3",
                     "  by name     pattern 1 ", "left out in folder 1"):
            self.assertIn(want, page)
            self.assertIn(want, text)
        self.write(None, contract_version=1, id_roots=None, roots=[self.at("Klienten 2026")])
        self.assertNotIn("page", json.loads(self.run_doctor("--share", "--json").stdout), "an older profile's report")
        self.assertNotIn("FOLDERS", self.run_doctor("--share").stdout)

    def rows(self, cid):
        return [c for c in json.loads(self.run_doctor("--json").stdout)["checks"] if c["id"] == cid]

    def test_a_left_out_folder_that_was_renamed_is_named_and_not_shared(self):
        self.good()
        gone = [c for c in self.rows("folders") if "any more" in c["message"]]
        self.assertEqual([(c["level"], c["message"]) for c in gone], [
            ("warn", "left out, but not there any more: ~/S%sparate Kasse. If you renamed it, leave out the new name"
             % E)])
        self.assertEqual([c["message"] for c in self.shared() if "any more" in c["message"]],
                         ["left out, but not there any more: ~/<path>. If you renamed it, leave out the new name"])
        self.good({"path": "~/Tagebuch, Umzug", "index": False})
        said = [c["message"] for c in self.shared() if "any more" in c["message"]]
        self.assertEqual(len(said), 1)
        self.assertIn("If you renamed one, leave out", said[0])
        os.makedirs(self.at("S" + E + "parate Kasse"))
        self.good()
        self.assertEqual([c for c in self.rows("folders") if "any more" in c["message"]], [])

    def not_looked(self):
        """The rows about left-out folders no run has looked at. The files of the index stay as they are."""
        def files():
            return {n: (s.st_size, s.st_mtime_ns, s.st_ino) for n in os.listdir(state) if n.startswith("index.db")
                    for s in (os.stat(os.path.join(state, n)),)}
        state = os.path.join(self.w.home, ".hayfind")
        before = files()
        got = [c for c in self.rows("folders") if "no index run" in c["message"]]
        self.assertEqual(files(), before)
        return got

    def test_a_left_out_folder_that_no_run_could_look_at(self):
        rows = [{"path": self.at("Klienten 2026"), "index": True},
                {"path": "~/Klienten 2026/Scheidung", "index": False}]
        self.write(rows)
        self.assertEqual(self.not_looked(), [], "there is no index yet")
        self.collect()
        self.assertTrue(os.path.exists(os.path.join(self.w.home, ".hayfind", "index.db")))
        self.assertEqual(self.not_looked(), [])
        os.makedirs(self.at("Umzug", "Tagebuch"))
        os.symlink(self.at("Umzug", "Tagebuch"), self.at("Gehalt"))
        self.write(rows + [{"path": "~/Umzug/Tagebuch", "index": False}, {"path": "~/Gehalt", "index": False}])
        said = ("left out, but no index run could look there yet: %s. It may be a link to another folder, so until a run "
                "has looked, hayfind finds no files by name, shows none that a document mentions, and gives an app no "
                "link to a file it asks for")
        got = self.not_looked()
        self.assertEqual([(c["level"], c["message"]) for c in got], [("warn", said % "~/Umzug/Tagebuch, ~/Gehalt")])
        self.assertIn("`hayfind collect`", got[0]["hint"])
        self.assertEqual([c["message"] for c in self.shared() if "no index run" in c["message"]],
                         [said % "~/<path>, ~/<path>"])
        os.chmod(self.at("Umzug"), 0)
        self.addCleanup(os.chmod, self.at("Umzug"), 0o700)
        self.collect()
        self.assertEqual([c["message"] for c in self.not_looked()], [said % "~/Umzug/Tagebuch, ~/Gehalt"])
        os.chmod(self.at("Umzug"), 0o700)
        self.collect()
        self.assertEqual(self.not_looked(), [])

    def test_the_older_form_of_the_folders_no_run_could_look_at(self):
        old = dict(contract_version=1, id_roots=None, roots=[self.at("Klienten 2026")])
        self.write(None, **old)
        self.collect()
        self.assertEqual(self.not_looked(), [])
        self.write(None, exclude={"paths": [self.at("Umzug")]}, **old)
        self.assertEqual(len(self.not_looked()), 1)

    def test_folders_that_are_gone_with_a_place_of_the_systems_among_them(self):
        own = [("~/Umzug", "~/<path>"), (self.at("Tagebuch, Gehalt"), "~/<path>")]
        places = ("/usr/lib", "/usr/local/bin", "/System", "/opt/homebrew", "/Library/Developer/CommandLineTools",
                  "/private/var")
        said = "left out, but not there any more: %s. If you renamed one, leave out the new name"
        for n, place in enumerate(places):
            for at in range(3):                       # first, in the middle, last
                if n and at != n % 3:                 # every position with one place, every place in one
                    continue
                gone = own[:at] + [(place + "/Scheidung 2026", "<path>")] + own[at:]
                with self.subTest(place=place, at=at):
                    self.write([{"path": self.at("Klienten 2026"), "index": True}]
                               + [{"path": p, "index": False} for p, _ in gone])
                    row = said % ", ".join(want for _, want in gone)
                    self.assertEqual([c["message"] for c in self.shared() if "any more" in c["message"]], [row])
                    self.assertIn(row, self.run_doctor("--share").stdout)
        self.write([{"path": self.at("Klienten 2026"), "index": True},
                    {"path": "/usr/lib/Scheidung", "index": False}])
        self.assertEqual([c["message"] for c in self.shared() if "any more" in c["message"]],
                         ["left out, but not there any more: <path>. If you renamed it, leave out the new name"])

    def test_every_sentence_that_names_a_folder_of_the_list(self):
        self.good()
        for where, want in (("/usr/lib/Scheidung", "<path>"), ("/System/Scheidung", "<path>"),
                            ("/Volumes/Umzug", "<path>"),
                            ("~/.hayfind/2026", "~/<path>"), (self.at("Tagebuch"), "~/<path>"), ("~", "~"),
                            ("~/Documents", "~/Documents")):
            for text in ("hayfind never reads {0}, and no setting changes that.",
                         "{0} is a file, and hayfind indexes folders. To index this file, add the folder it's in: {0}. "
                         "A single file can only be left out.",
                         "hayfind can't look at {0} now: Permission denied. Until it can, files that no other of your "
                         "folders covers are neither read nor removed",
                         "{0} leaves nothing out: hayfind never looks in there. Name the folder itself.",
                         "left out, but not there any more: {0}. If you renamed it, leave out the new name"):
                with self.subTest(where=where, text=text[:30]):
                    self.assertEqual(self.clean(text.format(where), id="folders")[0], text.format(want))
        for where in ("/usr/lib/Umzug", "/System/Umzug"):
            text = "There's a file named {0} in {1}, so {1} stays left out."
            self.assertEqual(self.clean(text.format("Tagebuch", where), id="folders")[0],
                             text.format("<text>", "<path>"))

    def test_the_marker_files_name_and_the_reason_a_folder_cant_be_looked_at(self):
        """Neither gets into a row by itself today: the reason is the system's own words, and the row about a marker
        file has a form of its own. Both are cleaned all the same, for a text that holds them another way."""
        self.good(exclude={"marker_file": "Tagebuch Umzug"})
        got = self.clean("found Tagebuch Umzug, tagebuch umzug and .hayfind-ignore here")
        self.assertEqual(got[0], "found <value>, <value> and .hayfind-ignore here")
        said = ("hayfind can't look at %s now: %s. Until it can, files that no other of your folders covers are neither "
                "read nor removed")
        for reason, want in (("Permission denied", "Permission denied"), ("Kranken is away", "<text>")):
            with self.subTest(reason=reason):
                self.assertEqual(self.clean(said % ("~/Klienten now: 2026", reason), id="folders")[0],
                                 said % ("~/<path>", want))

    def test_a_key_hayfind_doesnt_know_is_replaced_whatever_it_looks_like(self):
        self.good()
        with open(self.prof) as f:
            data = json.load(f)
        keys = ("2026", "Documents", "index", "server", "setup", "path")
        data.update({k: 1 for k in keys})
        data["pages"] = {"server": 1, "2026": 1}
        data["exclude"]["index"] = 1
        self.w.profile(data)
        plain = [c["message"] for c in self.rows("profile")]
        self.assertTrue(any("unknown key 2026" in m for m in plain), plain)
        got = [c["message"] for c in self.shared() if c["id"] == "profile" and "unknown key" in c["message"]]
        self.assertEqual(sorted(got), sorted(["unknown key <key> (ignored)"] * len(keys)
                                             + ["unknown key pages.<key> (ignored)"] * 2
                                             + ["unknown key exclude.<key> (ignored)"]))

    def test_the_keys_hayfind_knows_stay(self):
        self.good()
        said = "hayfind: the profile can't be used: bad_value: %s must be bool, not str"
        for key, want in [(k, k) for k in ("locations", "exclude.patterns", "readers.convo.projects", "notify.backend",
                                           "sources.convo", "tools.gitleaks")] + [("sources.zebra", "sources.<key>")]:
            with self.subTest(key=key):
                self.assertEqual(self.clean(said % key, id="profile")[0], said % want)

    def test_hayfinds_own_commands_stay_whole(self):
        self.good(exclude={"patterns": ["setup", "server", "the", "doctor", "Gehalt"]})
        step = "Run `hayfind setup --load server`, then `hayfind doctor` again"
        self.assertEqual(self.clean(step)[0], step)
        self.assertEqual(self.clean("the setup of `hayfind Gehalt` and `hayfind setup Gehalt`")[0].count("<value>"), 5)
        r = self.run_doctor("--share")
        self.assertIn("`hayfind setup --load all`", r.stdout)
        self.assertNotIn("hayfind <value>", r.stdout)

    def test_the_search_rows_texts_stay_whole_and_no_other_gets_through(self):
        self.good(exclude={"patterns": ["damaged", "search", "running", "disk"]})
        texts = sorted(D.SEARCH_TEXTS)
        self.assertEqual(self.clean(*texts, id="search")[:-1], texts)
        self.assertEqual(self.clean("a search for quince found it", id="search")[0], "<text>")

    def test_every_command_in_a_text_is_one_the_cleaner_knows(self):
        told = set()
        for name in ("doctor", "setup", "locations", "overview", "config", "models"):
            with open(str(PKG / (name + ".py")), encoding="utf-8") as f:
                for n in ast.walk(ast.parse(f.read())):
                    if isinstance(n, ast.Constant) and isinstance(n.value, str):
                        told.update(re.findall("`hayfind [^`%<…]*`", " ".join(n.value.split())))
        self.assertIn("`hayfind setup --load server`", told)
        self.assertEqual([c for c in sorted(told) if not D._COMMAND_RE.fullmatch(c)], [])

    def test_old_keys_beside_the_list(self):
        self.good(roots=[self.at("Umzug 2026")], exclude={"paths": [self.at("Tagebuch alt")]})
        rows = self.shared()
        self.assertEqual(len([c for c in rows if "is still in your profile beside `locations`" in c["message"]]), 2)

    def test_a_profile_that_doesnt_load(self):
        base = {"path": self.at("Strandhaus"), "index": True}
        want = "`%s` of the row for <path> in `locations` "
        for rows, more, said in (
                ([base, {"path": "Klienten 2026"}], {}, "the row for <path> in `locations` needs a path"),
                ([base, {"path": "/.vol/Klienten 2026"}], {}, "`locations` has <path>, and it begins with <path>, a"),
                ([base, {"path": "~/Klienten 2026", "Scheidung": 1}], {}, "hayfind doesn't know, `<key>`; it can have"),
                ([base, {"path": "~/Klienten 2026", "index": "Gehalt"}], {}, want % "index" + "must be true or false"),
                ([base, {"path": "~/Klienten 2026", "skip": "Gehalt"}], {}, want % "skip" + "must be a list"),
                ([base, {"path": "~/Klienten 2026", "skip": ["Gehalt/2026"]}], {},
                 want % "skip" + "has <value>. It takes names only"),
                ([base, {"path": "~/Klienten 2026", "skip": [["Gehalt"]]}], {},
                 want % "skip" + "has <value>. It takes names only"),
                ([base], {"exclude": {"patterns": ["Kranken/akte"]}}, "`exclude.patterns` has <value>. It takes"),
                ([base, {"path": "~/Klienten 2026", "skip": ["[2026-11] Gehalt. It takes names only"]}], {},
                 want % "skip" + "has <value>. The range <value> in it runs backwards, so it fits nothing. If the"),
                ([base], {"exclude": {"patterns": ["Gehalt. The range 'x' in it runs backwards [2026-11] 2026"]}},
                 "`exclude.patterns` has <value>. The range <value> in it runs backwards, so it fits nothing. If the"),
                ([base], {"exclude": {"patterns": ["Gehalt. The range 'x' in it runs backwards/ 2026"]}},
                 "`exclude.patterns` has <value>. It takes names only"),
                ([base, {"path": "~/Klienten 2026"}], {"id_roots": None}, "but not `id_roots`"),
                ([base, {"path": "~/Klienten 2026"}], {"id_roots": ["Strandhaus"]}, "`id_roots` must be a list"),
                (None, {}, "the list of your folders, `locations`, is missing"),
                ([base, {"path": "Klienten` in `locations` needs a path\nScheidung"}], {}, "the row for <path> in")):
            with self.subTest(said=said):
                self.write(rows, **more)
                got = [c for c in self.shared() if c["id"] == "profile"]
                self.assertEqual([c["level"] for c in got], ["fail"])
                self.assertIn(said, got[0]["message"])
                self.assertNotRegex(got[0]["message"], "2026|Gehalt|6-1")

    def test_a_list_of_any_wrong_type(self):
        for rows in ("~/Klienten 2026", {"~/Klienten 2026": True}, {"path": "Scheidung"}, 2026, True,
                     [2026, None, True], [["~/Klienten 2026", "Scheidung"]], [{"path": 2026}],
                     [{"path": ["Klienten 2026"]}], [{"path": {"Scheidung": "Gehalt"}, "skip": {"Gehalt": 1}}],
                     [{"skip": ["Gehalt"]}], ["Scheidung"]):
            with self.subTest(rows=rows):
                self.write(rows, id_roots={"Strandhaus": 1})
                self.assertIn("fail", [c["level"] for c in self.shared()])
                held = json.dumps(rows)
                texts = ["about " + n for n in ("Klienten 2026", "Scheidung", "Gehalt") if '"%s"' % n in held]
                self.assertEqual(self.clean(*texts)[:-1], ["about <value>"] * len(texts))

    def spellings(self, folder):
        full = self.at(folder)
        return (full, full.upper(), full.lower(), unicodedata.normalize("NFD", full),
                "/System/Volumes/Data" + full, "/System/Volumes/Data" + unicodedata.normalize("NFD", full),
                "~/" + folder)

    def texts(self):
        folders = ("Klienten 2026", "Klienten 2026/Scheidung", "Strandhaus. Umzug", "S" + E + "parate Kasse",
                   "Umzug. Tagebuch")
        return ["can't read %s now" % (p + tail) for f in folders for p in self.spellings(f)
                for tail in ("", "/Gehalt 2026.txt", ": denied")]

    def test_every_spelling_of_a_folder(self):
        more = [{"path": "~/Umzug. Tagebuch", "index": False}]
        for load in (True, False):                    # False: the same names in a profile common can't use
            self.good(*(more if load else more + [{"path": "~/Umzug", "index": "yes"}]))
            texts = self.texts()
            for before, after in zip(texts, self.clean(*texts)):
                self.assertTrue(after.startswith("can't read ") and after.endswith((" now", "<path>")), (before, after))
                self.nothing_in(after)
                self.assertNotIn("2026", after, before)

    def test_the_whole_home_or_disk_as_a_row(self):
        """The rest of the report stays readable when a row holds everything."""
        state = "the state folder is ~/.hayfind and the tool is /usr/bin/true and/or none"
        for load in ({"index": True}, {"index": "yes"}):
            for path in ("~", "/", "/Users", "~/"):
                with self.subTest(path=path, load=load):
                    self.write([dict(load, path=path)])
                    got = self.clean(state, "in ~/Klienten 2026/Scheidung now")
                    self.assertEqual(got[:2], [state, "in ~/<path> now"])

    def test_patterns_with_their_parts(self):
        self.good()
        for load in (True, False):
            if not load:
                self.good({"path": "~/Umzug", "index": "yes"})
            got = self.clean("skips Gehalt 2026* here", "skips gehalt 2026 here", "skips *Kranken?akte* here",
                             "skips Kranken here", "skips *.log and *.tmp and node_modules here")
            self.assertEqual(got[:4], ["skips <value> here"] * 4)
            self.assertIn("*.log", got[4])
            self.assertIn("node_modules", got[4])
            self.assertEqual(got[5], [], "a pattern was listed among the kept names")

    def test_the_one_shot_jobs_row(self):
        self.good(launchd={"label_prefix": "my.klienten.scheidung"})
        agents = self.at("Library", "LaunchAgents")
        os.makedirs(agents, exist_ok=True)
        for kind in labels.ONE_SHOT:
            with open(os.path.join(agents, labels.label(kind, "my.klienten.scheidung") + ".plist"), "w") as f:
                f.write("{}")
        said = [c["message"] for c in self.shared() if "is still there. It counts the files" in c["message"]]
        self.assertEqual(len(said), len(labels.ONE_SHOT))

    def test_an_older_profiles_report_is_as_it_was(self):
        """Its roots and exclusions are cleaned as they were, and doctor's sentences keep a word it skips folders by."""
        self.write(None, contract_version=1, id_roots=None, roots=[self.at("Klienten 2026")],
                   exclude={"paths": [self.at("Klienten 2026", "Scheidung")], "dir_names": ["build"]})
        self.assertNotIn("fail", [c["level"] for c in self.shared() if c["id"] == "profile"])
        self.assertEqual(self.clean("in %s now" % self.at("Klienten 2026"), "the build is done")[:2],
                         ["in ~/<path> now", "the build is done"])
