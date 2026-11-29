"""test_s_doctor_share_clean.py: what `hayfind doctor --share` must never let through, on the system Python (3.9).

    scripts/run-tests.sh test_s_doctor_share_clean

--share's output is meant to be pasted whole into a public issue, so each kind of text below is planted and none of
it may survive, in the text output or in the JSON:
- a plug-in's name, or a name of the owner's, in a path under ~/.config/hayfind or another place whose names are
  hayfind's own: a known name beside a `_` or a `-` is replaced there as anywhere else, a part made of hayfind's own
  words stays, and any other part is <path>, with nothing after it (the profile's file name, a plug-in's file);
- a path holding an apostrophe, quoted (as Python's error text quotes one) or not;
- a path in free text that isn't there on disk, with spaces in its last part, followed by more words or a tab: the
  words up to the end of its clause go with it;
- a left-out root whose last part holds a `)`;
- a URL, a plug-in notify backend's webhook among them, in a probe's text or an alert's result: <url>, but for the
  ones doctor's own fixes give;
- a value of the owner's that the profile and deny_lists rows quote (a deny-list entry a plug-in's DENYLIST_EXTRA
  holds, a list name it made up, a profile value that is refused): <value>, the deny-lists' own names kept;
- a file of the owner's in a package manager's folder (/opt/homebrew, /usr/local/bin): like a place of hayfind's
  own, while Apple's folders stay as they are;
- a path holding an apostrophe that ends a word (a plural's, Smiths' Files), quoted or not, there on disk or gone;
- a home path spelled through the data volume (/System/Volumes/Data/...), and another account's ~name/ path;
- a webhook without its scheme (host/path), a quoted host= value, and a URL that climbs out of doctor's own page
  with ..;
- a gone path whose head is made of hayfind's own words, inside one of hayfind's own folders, followed by more
  words (but not after a name doctor uses whole, which its own texts follow with words);
- a profile key the schema doesn't know (unknown key ...), and a plug-in's permission names in its reader row;
- the mail settings: an address on the smtp server's own domain, the smtp user beside a _ or a .;
- and the command line registers doctor's arguments without importing doctor, so no other command pays for it,
  with the same options and help doctor's own parser has.
A plug-in or owner name made only of doctor's own words (state_run) is kept, and kept_names lists it.

The doctor runs are subprocesses on this interpreter with a temp HOME and temp state (test_s_doctor_share's
world); the cleaner's rules are also checked in this process. The names are invented. test_v_doctor_share_clean
runs the same tests on the venv's Python. stdlib only.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

from _harness import SRC, require_temp_home   # noqa: E402

require_temp_home("test_s_doctor_share_clean")

from test_s_doctor import tools                                                     # noqa: E402
from test_s_doctor_share import BACKEND, NAME, PLUGIN, READER, World, alert_line    # noqa: E402

BAD_EXTRA = 'DENYLIST_EXTRA = {"SAFARI_ALLOWED": ["History.db"]}\n'     # a list a plug-in may not add to
WORD = "brindlecove"                     # a word of the owner's no setting names: only a file name holds it
APOSTROPHE = ("Wren's Den", "dusk notes.txt")          # a folder with an apostrophe in its name, and a file in it
GONE = "Pellet Shelf"                    # a folder name with a space, not there on disk
CLOSING = "Vellum Crate) 2019"           # a root's last part holding a )
SECRET = "quillsecret"
WEBHOOK = "https://hooks.example.net/T0SAMPLE/B1SAMPLE/" + SECRET
RELEASE = "https://github.com/gitleaks/gitleaks/releases/tag/v8.30.1"     # a URL doctor's own fix gives
PLANTED = (NAME, READER, BACKEND, WORD, "Wren", "Den", "dusk", "Pellet", "Shelf", "Vellum", "Crate", "2019", SECRET,
           "hooks.example", "SAMPLE")
PLURAL = ("Zorbels' Glimmet", "plonkett log.txt")     # a folder whose name holds a word-final apostrophe, a file in it
PLURAL_GONE = ("Quiffens' Sprocket", "Mibbles' Vantry")     # two such folders, not there on disk
WORD2 = "marrowlit"                      # another word of the owner's: a host, a key, a permission, an account
PERMISSION = WORD2 + " pellock"          # a permission a plug-in reader names
DATA = "/System/Volumes/Data"            # the data volume, through which every home path has a second spelling
PLANTED2 = PLANTED + ("Zorbels", "Glimmet", "plonkett", "Quiffens", "Sprocket", "Mibbles", "Vantry", "Skellum",
                      "Quorvel", WORD2, "Marrowlit", "pellock")
PERM_PLUGIN = '''from hayfind.registry import ReaderSpec


def scan(ctx):
    return iter(())


def probe(source, fresh=False, stats=None):
    return %r


READER = ReaderSpec(name=%r, scan=scan, probe=probe, permissions=%r)
'''


class ShareCase(unittest.TestCase):
    def setUp(self):
        self.w = World(self)

    def ready(self, prof, **profile):
        data = tools()
        data.update({"contract": "profile", "contract_version": 1})
        data.update(profile)
        os.makedirs(os.path.dirname(prof), exist_ok=True)
        with open(prof, "w") as f:
            json.dump(data, f)
        r = self.w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return prof

    def shared(self, prof, planted=PLANTED, **env):
        """--share as JSON and as text: the same exit code, and none of `planted` (nor the temp tree) in either."""
        rc, out = self.w.json("--share", HAYFIND_PROFILE=prof, **env)
        r = self.w.run("--share", HAYFIND_PROFILE=prof, **env)
        self.assertEqual(rc, r.returncode, r.stdout + r.stderr)
        for label, text in (("json", json.dumps(out, ensure_ascii=False)), ("text", r.stdout + r.stderr)):
            for s in planted + (self.w.home, self.w.root):
                self.assertNotIn(s, text, "%s holds %r" % (label, s))
        return {c["id"]: c for c in out["checks"]}, out, r.stdout


class TestHayfindsOwnPlaces(ShareCase):
    """A plug-in folder and a profile under ~/.config/hayfind, whose names doctor used to keep whole."""

    def test_a_plug_in_named_in_the_config_folder(self):
        plugins = self.w.at(".config", "hayfind", "plugins")
        os.makedirs(plugins)
        with open(os.path.join(plugins, READER + "_reader.py"), "w") as f:
            f.write(PLUGIN % ("ok", READER) + BAD_EXTRA)
        prof = self.ready(self.w.at(".config", "hayfind", "profile.json"), plugin_paths=[plugins],
                          log={"owner_initiator": NAME})
        c, out, text = self.shared(prof)
        self.assertIn("reader.plugin-1", c)
        self.assertEqual(c["deny_lists"]["level"], "fail")
        self.assertIn("~/.config/hayfind/plugins/plugin-1_reader.py: DENYLIST_EXTRA may add only to",
                      c["deny_lists"]["message"])
        self.assertIn("~/.config/hayfind/plugins/plugin-1_reader.py: DENYLIST_EXTRA", text)
        self.assertEqual(c["profile"]["message"], "profile ~/.config/hayfind/profile.json")

    def test_a_plug_in_file_named_by_the_owner_in_the_config_folder(self):
        plugins = self.w.at(".config", "hayfind", "plugins")
        os.makedirs(plugins)
        with open(os.path.join(plugins, WORD + "_tools.py"), "w") as f:
            f.write(BAD_EXTRA)
        prof = self.ready(self.w.at(".config", "hayfind", "profile.json"), plugin_paths=[plugins])
        c, out, text = self.shared(prof)
        self.assertEqual(c["deny_lists"]["level"], "fail")
        self.assertIn("~/.config/hayfind/plugins/<path>: DENYLIST_EXTRA may add only to", c["deny_lists"]["message"])

    def test_a_profile_named_by_the_owner(self):
        for name, want in ((NAME + "-profile.json", "profile ~/.config/hayfind/owner-profile.json"),
                           (NAME + "_profile.json", "profile ~/.config/hayfind/owner_profile.json"),
                           (WORD + ".json", "profile ~/.config/hayfind/<path>")):
            with self.subTest(name=name):
                prof = self.ready(self.w.at(".config", "hayfind", name), log={"owner_initiator": NAME})
                c, out, text = self.shared(prof)
                self.assertEqual(c["profile"]["message"], want)
                self.assertIn(want, text)

    def test_a_name_made_of_doctors_own_words_is_kept_and_listed(self):
        plugins = self.w.at("own plugins")
        os.makedirs(plugins)
        with open(os.path.join(plugins, "state_run_reader.py"), "w") as f:
            f.write(PLUGIN % ("ok", "state_run"))
        prof = self.ready(self.w.at("profile.json"), plugin_paths=[plugins])
        c, out, text = self.shared(prof)
        self.assertEqual(c["reader.state_run"]["message"], "ok from this process (needs no permission)")
        self.assertEqual(out["kept_names"], ["state_run"])
        self.assertEqual(text.rstrip("\n").splitlines()[-1],
                         "names kept as they are, since doctor uses each word itself: state_run")


class TestQuotedValues(ShareCase):
    """The deny_lists and profile rows quote what a plug-in or the profile holds: each value planted, none survives."""

    def write(self, prof, **profile):
        data = tools()
        data.update({"contract": "profile", "contract_version": 1})
        data.update(profile)
        with open(prof, "w") as f:
            json.dump(data, f)
        return prof

    def test_a_plug_ins_deny_list_entries_and_names(self):
        for i, (extra, want) in enumerate((
                ({"CREDENTIAL_PATHS": ["Documents/%s Ledger" % WORD]},
                 "DENYLIST_EXTRA['CREDENTIAL_PATHS'] entry '<value>' must start with / or ~/"),
                ({"CREDENTIAL_FILES": ["%s/%s" % (WORD, NAME)]},
                 "DENYLIST_EXTRA['CREDENTIAL_FILES'] entry '<value>' is matched against one name"),
                ({"CREDENTIAL_FILES": ["%s's/x" % WORD]},
                 "DENYLIST_EXTRA['CREDENTIAL_FILES'] entry \"<value>\" is matched against one name"),
                ({WORD.upper() + "_PATHS": ["x"]}, ", not '<value>'"),
                ({"SAFARI_ALLOWED": ["History.db"]}, ", not 'SAFARI_ALLOWED'"))):
            with self.subTest(extra=extra):
                plugins = self.w.at("extras %d" % i)
                os.makedirs(plugins)
                with open(os.path.join(plugins, "extras.py"), "w") as f:
                    f.write("DENYLIST_EXTRA = %r\n" % (extra,))
                prof = self.write(self.w.at("profile %d.json" % i), plugin_paths=[plugins])
                c, out, text = self.shared(prof, PLANTED + (WORD.upper(),))
                self.assertEqual(c["deny_lists"]["level"], "fail")
                self.assertIn("refuses to start: ~/<path>: DENYLIST_EXTRA", c["deny_lists"]["message"])
                self.assertIn(want, c["deny_lists"]["message"])
                self.assertIn(want, text)

    def test_a_refused_profile_value(self):
        for name, data, want in (
                ("roots", {"roots": ["Documents/%s Ledger" % WORD]}, "holds '<value>', which must be an absolute"),
                ("tier", {"tier": WORD}, "not '<value>'")):
            with self.subTest(name=name):
                prof = self.write(self.w.at(name + ".json"), **data)
                c, out, text = self.shared(prof)
                self.assertEqual(c["profile"]["level"], "fail")
                self.assertIn(want, c["profile"]["message"])
                self.assertIn(want, text)

    def test_profile_keys_the_schema_doesnt_know(self):
        prof = self.write(self.w.at("keys.json"), **{WORD2 + "_key": 1, "notify": {"Marrowlit Box": 1},
                                                     "notify." + WORD2: 1})
        c, out, text = self.shared(prof, PLANTED2)
        got = sorted(r["message"] for r in out["checks"] if r["id"] == "profile" and r["level"] == "warn")
        want = sorted(["unknown key <key> (ignored)", "unknown key notify.<key> (ignored)",
                       "unknown key notify.<key> (ignored; keys nest: write notify.<key> as an object)"])
        self.assertEqual(got, want)
        for w in want:
            self.assertIn("warn profile: " + w, text.splitlines())


class TestFreeText(ShareCase):
    """A plug-in reader's probe text and the alerts' results, each planting a path or a URL the cleaner used to
    leave a part of."""

    def setUp(self):
        ShareCase.setUp(self)
        w = self.w
        den = w.at(APOSTROPHE[0])
        os.makedirs(den)
        with open(os.path.join(den, APOSTROPHE[1]), "w") as f:
            f.write("")
        self.den_file = os.path.join(den, APOSTROPHE[1])
        gone_den = w.at("Gone " + APOSTROPHE[0], "x")                 # an apostrophe path that isn't there
        self.oserror = "PermissionError: " + str(PermissionError(1, "Operation not permitted", gone_den))
        self.assertIn('"', self.oserror)                              # Python quotes it with double quotes
        answer = ("can't open %s now; %s; see '%s'; can't read %s right now; open %s\tthen; posted to %s failed; "
                  "see %s." % (self.den_file, self.oserror, gone_den, w.at(GONE), w.at("Abc " + GONE), WEBHOOK,
                               RELEASE))
        plugins = w.at("fern plugins")
        os.makedirs(plugins)
        with open(os.path.join(plugins, READER + "_reader.py"), "w") as f:
            f.write(PLUGIN % (answer, READER))
        self.roots = [w.at("Fern Notes", "ledger"), w.at("Fern Notes", CLOSING)]
        for r in self.roots:
            os.makedirs(r)
        self.prof = self.ready(w.at("profile.json"), roots=self.roots, plugin_paths=[plugins],
                               notify={"backend": BACKEND})
        shutil.rmtree(self.roots[1])                                  # a root the probe now leaves out
        logs = os.path.join(w.state, "logs")
        os.makedirs(logs, exist_ok=True)
        lines = [alert_line("hayfind: deploy failed", "not sent: %s" % self.oserror),
                 alert_line("hayfind: deploy failed", "not sent: HTTPError: 403 Forbidden from %s (%s)"
                            % (WEBHOOK, BACKEND)),
                 alert_line("hayfind: index job stale", "not sent: can't read %s right now" % w.at(GONE))]
        with open(os.path.join(logs, "events-2026-11.jsonl"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

    def test_none_of_it_survives(self):
        c, out, text = self.shared(self.prof)
        self.assertEqual(c["reader.plugin-1"]["message"],
                         "can't open ~/<path> now; PermissionError: [Errno 1] Operation not permitted: \"~/<path>\"; "
                         "see '~/<path>'; can't read ~/<path>; open ~/<path>\tthen; posted to <url> failed; see "
                         "%s. (needs no permission)" % RELEASE)
        self.assertIn("root 2 of 2 (.../folder) isn't there", c["reader.file"]["message"])
        got = {s["subject"]: sorted(r["result"] for r in s["results"]) for s in out["alerts"]["subjects"]}
        self.assertEqual(got, {
            "hayfind: deploy failed": ["not sent: HTTPError: 403 Forbidden from <url> (plugin-2)",
                                       "not sent: PermissionError: [Errno 1] Operation not permitted: \"~/<path>\""],
            "hayfind: index job stale": ["not sent: can't read ~/<path>"]})
        self.assertIn("  hayfind: deploy failed -- 1 not sent: HTTPError: 403 Forbidden from <url> (plugin-2); 1 not "
                      "sent: PermissionError: [Errno 1] Operation not permitted: \"~/<path>\"", text.splitlines())


class TestWordFinalApostrophes(ShareCase):
    """A path whose folder name ends in an apostrophe (a plural's), in a probe's text and an alert's result:
    unquoted and single-quoted, there on disk and gone."""

    def setUp(self):
        ShareCase.setUp(self)
        w = self.w
        there = w.at(PLURAL[0])
        os.makedirs(there)
        with open(os.path.join(there, PLURAL[1]), "w") as f:
            f.write("")
        self.file = os.path.join(there, PLURAL[1])
        gone, gone2 = w.at(PLURAL_GONE[0], "x.txt"), w.at(PLURAL_GONE[1], "ledger.txt")
        self.answer = ("can't open %s now; see '%s'; can't open %s now; see '%s'; or '%s' then; or %s"
                       % (self.file, self.file, gone, gone2, w.at(PLURAL_GONE[0]), w.at(PLURAL_GONE[1])))
        plugins = w.at("fern plugins")
        os.makedirs(plugins)
        with open(os.path.join(plugins, READER + "_reader.py"), "w") as f:
            f.write(PLUGIN % (self.answer, READER))
        self.prof = self.ready(w.at("profile.json"), plugin_paths=[plugins])
        logs = os.path.join(w.state, "logs")
        os.makedirs(logs, exist_ok=True)
        with open(os.path.join(logs, "events-2026-11.jsonl"), "w", encoding="utf-8") as f:
            f.write(alert_line("hayfind: deploy failed", "not sent: can't write %s now" % gone) + "\n"
                    + alert_line("hayfind: deploy failed", "not sent: see '%s'" % self.file) + "\n")

    def test_none_of_it_survives(self):
        c, out, text = self.shared(self.prof, PLANTED2)
        self.assertEqual(c["reader.plugin-1"]["message"],
                         "can't open ~/<path> now; see '~/<path>'; can't open ~/<path>; see '~/<path>'; or '~/<path>' "
                         "then; or ~/<path> (needs no permission)")
        got = {s["subject"]: sorted(r["result"] for r in s["results"]) for s in out["alerts"]["subjects"]}
        self.assertEqual(got, {"hayfind: deploy failed": ["not sent: can't write ~/<path>",
                                                          "not sent: see '~/<path>'"]})


class TestOtherSpellingsAndHosts(ShareCase):
    """A probe's text and the alerts' results holding a home path through the data volume, another account's
    ~name/ path, a gone path whose head is hayfind's own words, a URL climbing out of doctor's own page, a webhook
    with no scheme and a quoted host=; and the plug-in's own permission name."""

    def setUp(self):
        ShareCase.setUp(self)
        w = self.w
        self.assertFalse(os.path.lexists(w.at("Documents")))
        answer = ("can't open %s/Documents/Skellum Box/x now; see ~%s/Documents/x; can't read %s now; see "
                  "https://docs.astral.sh/uv/../../%s/x"
                  % (DATA + os.path.realpath(w.home), WORD2, w.at(".config", "hayfind", "plugins", "notes %s.py"
                                                                     % WORD), WORD2))
        plugins = w.at("fern plugins")
        os.makedirs(plugins)
        with open(os.path.join(plugins, READER + "_reader.py"), "w") as f:
            f.write(PERM_PLUGIN % (answer, READER, (PERMISSION, "full_disk_access")))
        self.prof = self.ready(w.at("profile.json"), plugin_paths=[plugins])
        logs = os.path.join(w.state, "logs")
        os.makedirs(logs, exist_ok=True)
        with open(os.path.join(logs, "events-2026-11.jsonl"), "w", encoding="utf-8") as f:
            f.write(alert_line("hayfind: deploy failed", "not sent: POST hooks.%s.example/T0/%s: 403"
                               % (WORD2, SECRET)) + "\n"
                    + alert_line("hayfind: deploy failed", "not sent: HTTPSConnectionPool(host='relay.%s.example', "
                                 "port=443): Max retries exceeded with url: /services/T0/%s" % (WORD2, SECRET)) + "\n")

    def test_none_of_it_survives(self):
        c, out, text = self.shared(self.prof, PLANTED2 + (DATA,))
        self.assertEqual(c["reader.plugin-1"]["message"],
                         "can't open ~/<path>; see <path>; can't read ~/.config/hayfind/plugins/<path>; see <url> "
                         "(needs permission-1, full_disk_access)")
        got = {s["subject"]: sorted(r["result"] for r in s["results"]) for s in out["alerts"]["subjects"]}
        self.assertEqual(got, {"hayfind: deploy failed": [
            "not sent: HTTPSConnectionPool(host='<host>', port=443): Max retries exceeded with url: <path>",
            "not sent: POST <url>: 403"]})
        self.assertIn("warn reader.plugin-1: can't open ~/<path>; see <path>;", text)
        self.assertFalse(os.path.lexists(self.w.at(".claude")))     # doctor's own texts keep their words
        for line in ("Conversations in ~/.claude and folders outside the places macOS protects are read without it.",
                     "~/Library/Logs/hayfind/launchd.err.log holds no 'Operation not permitted' and no EX_CONFIG."):
            self.assertIn(line, c["launchd_proof"]["message"])
            self.assertIn(line, text)


class TestSharerCleaning(unittest.TestCase):
    """The cleaner's rules for each kind, in this process, with no profile and two names it knows."""

    def setUp(self):
        from hayfind import doctor
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="hf-sc-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.home = os.path.join(self.root, "q m")
        self.state = os.path.join(self.root, "st ate")
        os.makedirs(os.path.join(self.home, APOSTROPHE[0]))
        with open(os.path.join(self.home, APOSTROPHE[0], APOSTROPHE[1]), "w") as f:
            f.write("")
        self.sh = doctor.Sharer({"HOME": self.home, "HAYFIND_HOME": self.state}, None)
        self.assertEqual(self.sh.plugin(READER), "plugin-1")
        self.sh.owners[NAME] = doctor.SHARE_OWNER
        self.sh._names = None

    def clean(self, fn, raw, want):
        with self.subTest(raw=raw):
            got = fn(raw)
            self.assertEqual(got, want)
            for s in PLANTED2:
                self.assertNotIn(s, got)

    def test_names_beside_an_underscore_or_a_hyphen(self):
        for raw, want in (
                ("%s_reader.py and %s-profile.json" % (READER, NAME), "plugin-1_reader.py and owner-profile.json"),
                ("%s_bot refused, %s-2 too" % (NAME, READER), "owner_bot refused, plugin-1-2 too"),
                ("%sx and x%s stay" % (READER, NAME), "%sx and x%s stay" % (READER, NAME))):
            with self.subTest(raw=raw):
                self.assertEqual(self.sh.text(raw), want)

    def test_paths_in_hayfinds_own_places(self):
        h = self.home
        for raw, want in (
                (h + "/.config/hayfind/profile.json", "~/.config/hayfind/profile.json"),
                (h + "/.config/hayfind/%s-profile.json" % NAME, "~/.config/hayfind/owner-profile.json"),
                (h + "/.config/hayfind/%s.json" % WORD, "~/.config/hayfind/<path>"),
                (h + "/.config/hayfind/plugins/%s_reader.py" % READER, "~/.config/hayfind/plugins/plugin-1_reader.py"),
                (h + "/.config/hayfind/plugins/%s_tools.py" % WORD, "~/.config/hayfind/plugins/<path>"),
                (h + "/.config/hayfind/%s/plugins/x.py" % WORD, "~/.config/hayfind/<path>"),
                (h + "/.local/bin/%s-tool" % WORD, "~/.local/bin/<path>"),
                (h + "/.local/bin/%s-tool" % NAME, "~/.local/bin/owner-tool"),
                (h + "/.local/bin/hayfind", "~/.local/bin/hayfind"),
                (h + "/Library/Logs/hayfind/%s.log" % WORD, "~/Library/Logs/hayfind/<path>"),
                (h + "/Library/Logs/hayfind/launchd.err.log", "~/Library/Logs/hayfind/launchd.err.log"),
                (h + "/Library/LaunchAgents/io.github.razorii.hayfind.index.plist",
                 "~/Library/LaunchAgents/io.github.razorii.hayfind.index.plist"),
                (h + "/Library/LaunchAgents/net.%s.backup.plist" % WORD, "~/Library/LaunchAgents/<path>"),
                (h + "/.hayfind/plugins/%s_reader.py" % WORD, "~/.hayfind/plugins/<path>"),
                (h + "/.hayfind/logs/events-2026-11.jsonl", "~/.hayfind/logs/events-2026-11.jsonl"),
                (h + "/.hayfind/run/manual-run", "~/.hayfind/run/manual-run"),
                (h + "/.hayfind/venv/lib/python3.14/site-packages/onnxruntime",
                 "~/.hayfind/venv/lib/python3.14/site-packages/onnxruntime"),
                (h + "/.local/share/uv/tools/hayfind/bin/python3", "~/.local/share/uv/tools/hayfind/bin/python3"),
                (self.state + "/run/server.sock", "<path>/run/server.sock"),
                (self.state + "/plugins/%s.py" % WORD, "<path>/plugins/<path>"),
                ("/opt/homebrew/bin/gitleaks", "/opt/homebrew/bin/gitleaks"),
                ("/opt/homebrew/opt/poppler/bin/pdftotext", "/opt/homebrew/opt/poppler/bin/pdftotext"),
                ("/opt/homebrew/bin/%s-gitleaks" % WORD, "/opt/homebrew/bin/<path>"),
                ("/opt/homebrew/etc/%s/profile.json" % WORD, "/opt/homebrew/<path>"),
                ("/usr/local/bin/%s.sh" % WORD, "/usr/local/bin/<path>"),
                ("/usr/local/bin/%s_tool" % READER, "/usr/local/bin/plugin-1_tool"),
                ("/usr/bin/true", "/usr/bin/true"), ("/bin/bash", "/bin/bash"),
                ("/usr/bin/python3", "/usr/bin/python3")):
            self.clean(self.sh.path, raw, want)

    def test_quoted_values_in_the_rows_that_repeat_settings(self):
        rows = (("deny_lists", "x.py: DENYLIST_EXTRA['CREDENTIAL_PATHS'] entry '%s Ledger' must start with / or ~/"
                 % WORD, "x.py: DENYLIST_EXTRA['CREDENTIAL_PATHS'] entry '<value>' must start with / or ~/"),
                ("deny_lists", "x.py: DENYLIST_EXTRA may add only to CREDENTIAL_PATHS, not 'SAFARI_ALLOWED'",
                 "x.py: DENYLIST_EXTRA may add only to CREDENTIAL_PATHS, not 'SAFARI_ALLOWED'"),
                ("deny_lists", "x.py: DENYLIST_EXTRA[\"CREDENTIAL_FILES\"] entry \"%s's/x\" can't" % WORD,
                 "x.py: DENYLIST_EXTRA[\"CREDENTIAL_FILES\"] entry \"<value>\" can't"),
                ("profile", "bad_value: roots holds 'Documents/%s', which must be absolute" % WORD,
                 "bad_value: roots holds '<value>', which must be absolute"),
                ("profile", "bad_value: roots holds '%s/%s', which" % (self.home, WORD),
                 "bad_value: roots holds '~/<path>', which"),
                ("profile", "wrong_contract: x.json says contract '%s'; a profile says 'profile'" % WORD,
                 "wrong_contract: x.json says contract '<value>'; a profile says 'profile'"))
        for cid, raw, want in rows:
            with self.subTest(raw=raw):
                self.assertEqual(self.sh.row({"level": "fail", "id": cid, "message": raw})["message"], want)

    def test_apostrophes(self):
        h = self.home
        den = h + "/" + APOSTROPHE[0]
        for raw, want in (
                ("can't open %s/%s now" % (den, APOSTROPHE[1]), "can't open ~/<path> now"),
                ("can't open %s now" % den, "can't open ~/<path> now"),
                ("can't open %s/Gone %s/x now" % (h, APOSTROPHE[0]), "can't open ~/<path>"),
                ('PermissionError: [Errno 1] Operation not permitted: "%s/Gone %s/x"' % (h, APOSTROPHE[0]),
                 'PermissionError: [Errno 1] Operation not permitted: "~/<path>"'),
                ("see '%s/Gone %s/x' now" % (h, APOSTROPHE[0]), "see '~/<path>' now"),
                ("can't open /Volumes/%s/x now" % APOSTROPHE[0], "can't open <path>"),
                ("can't open /Volumes/%s/x: gone" % APOSTROPHE[0], "can't open <path>: gone"),
                ("see '/a/b' and '%s/c'" % h, "see '<path>' and '~/<path>'")):
            self.clean(self.sh.text, raw, want)
        self.clean(self.sh.text, str(PermissionError(1, "Operation not permitted", h + "/Gone " + APOSTROPHE[0])),
                   "[Errno 1] Operation not permitted: \"~/<path>\"")

    def test_word_final_apostrophes(self):
        h = self.home
        there = os.path.join(h, PLURAL[0])
        os.makedirs(there)
        with open(os.path.join(there, PLURAL[1]), "w") as f:
            f.write("")
        gone, gone2 = h + "/" + PLURAL_GONE[0], h + "/" + PLURAL_GONE[1]
        for raw, want in (
                ("can't open %s/%s now" % (there, PLURAL[1]), "can't open ~/<path> now"),
                ("can't open %s now" % there, "can't open ~/<path> now"),
                ("see '%s/%s' now" % (there, PLURAL[1]), "see '~/<path>' now"),
                ("see '%s'" % there, "see '~/<path>'"),
                ("can't open %s/x.txt now" % gone, "can't open ~/<path>"),
                ("can't open %s/x.txt: gone" % gone, "can't open ~/<path>: gone"),
                ("see '%s/ledger.txt' now" % gone2, "see '~/<path>' now"),
                ("see '%s' now" % gone2, "see '~/<path>' now"),
                ("see %s" % gone2, "see ~/<path>"),
                ("see %s/" % gone2, "see ~/<path>/"),
                ("can't open /Volumes/%s/x now" % PLURAL_GONE[0], "can't open <path>"),
                ("see '/a/b' and '%s/c' now that's it" % h, "see '<path>' and '~/<path>' now that's it"),
                ("see '/a/b' and 'c d'", "see '<path>' and 'c d'"),
                ('PermissionError: [Errno 1] Operation not permitted: "%s/x"' % gone,
                 'PermissionError: [Errno 1] Operation not permitted: "~/<path>"')):
            self.clean(self.sh.text, raw, want)
        self.clean(self.sh.text, str(PermissionError(1, "Operation not permitted", gone + "/x y")),
                   "[Errno 1] Operation not permitted: \"~/<path>\"")

    def test_the_data_volume_and_another_accounts_home(self):
        h = self.home
        for raw, want in ((DATA + h, "~"), (DATA + h + "/Documents/Skellum Box", "~/<path>"),
                          (DATA + h + "/.hayfind/run/manual-run", "~/.hayfind/run/manual-run"),
                          (DATA + "/opt/homebrew/bin/gitleaks", DATA + "/opt/homebrew/bin/gitleaks"),
                          (DATA + "/Volumes/Skellum", DATA + "/<path>"), (DATA, DATA),
                          ("/System/Library/CoreServices/x", "/System/Library/CoreServices/x"),
                          ("~%s/Documents/x" % WORD2, "<path>"), ("~%s/" % WORD2, "<path>/")):
            self.clean(self.sh.path, raw, want)
        for raw, want in (
                ("can't open %s/Documents/Skellum Box/x now" % (DATA + h), "can't open ~/<path>"),
                ("see ~%s/Documents/Quorvel x, then" % WORD2, "see <path>, then"),
                ("see '~%s/Quorvel x'" % WORD2, "see '<path>'"),
                ("in ~/Library/Mobile Documents/com~apple~CloudDocs/x", "in ~/<path>"),
                ("about ~5 minutes", "about ~5 minutes")):
            self.clean(self.sh.text, raw, want)

    def test_hosts_and_urls_without_a_scheme(self):
        for raw, want in (
                ("not sent: POST hooks.%s.example/T0/%s: 403" % (WORD2, SECRET), "not sent: POST <url>: 403"),
                ("sent to relay.%s.example:8443/hook/%s." % (WORD2, SECRET), "sent to <url>."),
                ("HTTPSConnectionPool(host='relay.%s.example', port=443): Max retries exceeded with url: "
                 "/services/T0/%s" % (WORD2, SECRET),
                 "HTTPSConnectionPool(host='<host>', port=443): Max retries exceeded with url: <path>"),
                ("connect(host=relay.%s.example, port=25) failed" % WORD2, "connect(host=<host>, port=25) failed"),
                ("see https://docs.astral.sh/uv/../../%s/x" % WORD2, "see <url>"),
                ("see https://docs.astral.sh/uv/%s" % WORD2, "see <url>"),
                ("see https://github.com/gitleaks/gitleaks/releases/tag/v8.30.1/../../%s" % WORD2, "see <url>"),
                ("see %s" % RELEASE, "see %s" % RELEASE),
                ("or the installer on https://docs.astral.sh/uv/), then",
                 "or the installer on https://docs.astral.sh/uv/), then"),
                ("POST 203.0.113.5:8080/hook/%s failed" % SECRET, "POST <url> failed"),
                ("python3.14/site-packages, gitleaks/8.30.1/bin and 1.2.3/x stay",
                 "python3.14/site-packages, gitleaks/8.30.1/bin and 1.2.3/x stay")):
            self.clean(self.sh.text, raw, want)

    def test_mail_settings(self):
        from hayfind import doctor
        host, user = "mx.%s.example" % WORD2, "quill%s" % WORD2
        self.sh.exact.update({host: doctor.SHARE_HOST, user: doctor.SHARE_ADDRESS})
        for raw, want in (
                ("brindle@%s refused" % host, "<address> refused"),
                ("user %s_2 refused" % user, "user <address>_2 refused"),
                ("user box.%s refused" % user, "user box.<address> refused"),
                ("by %s." % host, "by <host>."),
                ("%sx and x%s stay" % (user, user), "%sx and x%s stay" % (user, user))):
            with self.subTest(raw=raw):
                self.assertEqual(self.sh.text(raw), want)

    def test_names_made_of_doctors_own_words_are_kept_and_listed(self):
        for name in ("state_run", "job-lock", "reader"):
            with self.subTest(name=name):
                self.assertEqual(self.sh.plugin(name), name)
                self.assertIn(name, self.sh.kept)
                self.assertNotIn(name, self.sh.plugins)
        self.assertEqual(self.sh.plugin(WORD2 + "_run"), "plugin-2")
        self.assertNotIn(WORD2 + "_run", self.sh.kept)

    def test_unknown_profile_keys_and_a_plug_ins_permissions(self):
        row = self.sh.row
        with open(os.path.join(self.root, "p.json"), "w") as f:      # the profile that gives a key twice is there
            f.write("{}")
        for raw, want in (
                ("unknown key %s_key (ignored)" % WORD2, "unknown key <key> (ignored)"),
                ("unknown key notify.%s (ignored)" % WORD2, "unknown key notify.<key> (ignored)"),
                ("unknown key notify.Marrowlit Box (ignored)", "unknown key notify.<key> (ignored)"),
                ("unknown key notify.%s (ignored; keys nest: write notify.%s as an object)" % (WORD2, WORD2),
                 "unknown key notify.<key> (ignored; keys nest: write notify.<key> as an object)"),
                ("unknown key notify.smtp.porst (ignored)", "unknown key notify.smtp.<key> (ignored)"),
                ("unknown key readers.%s (ignored)" % READER, "unknown key readers.plugin-1 (ignored)"),
                ("unknown key pages.fetch_state (ignored)", "unknown key pages.fetch_state (ignored)"),
                ("hayfind: the profile can't be used: bad_value: sources.%s must be bool, not str" % WORD2,
                 "hayfind: the profile can't be used: bad_value: sources.<key> must be bool, not str"),
                ("hayfind: the profile can't be used: bad_value: %s/p.json gives the key notify.%s twice in one "
                 "object; JSON keeps only the last, so one of them would be dropped" % (self.root, WORD2),
                 "hayfind: the profile can't be used: bad_value: <path> gives the key notify.<key> twice in one "
                 "object; JSON keeps only the last, so one of them would be dropped"),
                ("hayfind: the profile can't be used: readers.%s.%s_dir must be a path" % (WORD2, WORD2),
                 "hayfind: the profile can't be used: readers.<key>.<key> must be a path"),
                ("contract_version is missing; read as 1", "contract_version is missing; read as 1")):
            with self.subTest(raw=raw):
                self.assertEqual(row({"level": "warn", "id": "profile", "message": raw})["message"], want)
        for raw, want in (
                ("ok from this process (needs %s)" % PERMISSION, "ok from this process (needs permission-1)"),
                ("off in the profile (needs full_disk_access, %s)" % PERMISSION,
                 "off in the profile (needs full_disk_access, permission-1)"),
                ("nothing there to read (needs %s_b)" % WORD2, "nothing there to read (needs permission-2)"),
                ("ok from this process (needs no permission)", "ok from this process (needs no permission)")):
            with self.subTest(raw=raw):
                self.assertEqual(row({"level": "ok", "id": "reader." + READER, "message": raw})["message"], want)

    def test_a_gone_path_with_spaces_in_its_last_part(self):
        h = self.home
        for raw, want in (
                ("can't read %s/%s right now" % (h, GONE), "can't read ~/<path>"),
                ("can't read %s/%s right now, so it waits" % (h, GONE), "can't read ~/<path>, so it waits"),
                ("can't read /Volumes/%s right now. It waits" % GONE, "can't read <path>. It waits"),
                ("open %s/Abc %s\tthen" % (h, GONE), "open ~/<path>\tthen"),
                ("can't read %s/%s/x.txt: gone" % (h, GONE), "can't read ~/<path>: gone"),
                ("from plugin:%s/Gone/q.py: refused" % self.root, "from plugin:<path>: refused"),
                ("the state folder %s doesn't exist" % self.state, "the state folder <path> doesn't exist"),
                ("%s/.hayfind/logs/alerts.jsonl, so it waits" % h, "~/.hayfind/logs/alerts.jsonl, so it waits"),
                ("%s/.hayfind/run manual-run" % h, "~/.hayfind/run manual-run"),
                ("can't read %s/.hayfind/plugins/convo %s now" % (h, WORD), "can't read ~/.hayfind/plugins/<path>"),
                ("can't read %s/.config/hayfind/plugins/notes %s.py now" % (h, WORD),
                 "can't read ~/.config/hayfind/plugins/<path>"),
                ("can't read ~/.hayfind/staging/chats %s now" % WORD, "can't read ~/.hayfind/staging/<path>"),
                ("can't read /usr/local/bin/%s tool now" % WORD, "can't read /usr/local/bin/<path>")):
            self.clean(self.sh.text, raw, want)
        for raw in (                                    # doctor's own texts, with nothing of theirs on disk
                "  Conversations in ~/.claude and folders outside the places macOS protects are read without it. A",
                "  ~/Library/Logs/hayfind/launchd.err.log holds no 'Operation not permitted' and no EX_CONFIG. A",
                "the root holds ~/Documents and ~/Desktop",
                "%s/.hayfind/logs/alerts.jsonl holds it" % h, "%s/.local/bin/gitleaks is missing" % h):
            self.assertFalse(os.path.lexists(os.path.join(h, ".claude")))
            self.clean(self.sh.text, raw, raw.replace(h, "~"))

    def test_a_left_out_roots_closing_parenthesis(self):
        for raw, want in (
                ("root 1 of 2 (.../%s) isn't there" % CLOSING, "root 1 of 2 (.../folder) isn't there"),
                ("root 1 of 3 (.../%s) can't be listed; root 3 of 3 (.../%s) isn't there" % (CLOSING, CLOSING),
                 "root 1 of 3 (.../folder) can't be listed; root 3 of 3 (.../folder) isn't there"),
                ("a root (.../a) isn't there b) isn't there", "a root (.../folder) isn't there"),
                ("root 1 of 2 (.../c d) isn't there", "root 1 of 2 (.../folder) isn't there")):
            self.clean(self.sh.text, raw, want)

    def test_urls(self):
        for raw, want in (
                ("posted to %s failed" % WEBHOOK, "posted to <url> failed"),
                ("not sent: HTTPError 403 (%s)." % WEBHOOK, "not sent: HTTPError 403 (<url>)."),
                ("see '%s?token=%s'" % (WEBHOOK, SECRET), "see '<url>'"),
                ("https://%s.example/x and smtp://mx.%s.example:587" % (WORD, WORD), "<url> and <url>"),
                ("see %s for it" % RELEASE, "see %s for it" % RELEASE),
                ("see %s." % RELEASE, "see %s." % RELEASE),
                ("see %s?from=%s" % (RELEASE, WORD), "see <url>"),
                ("or the installer on https://docs.astral.sh/uv/), then", "or the installer on "
                                                                         "https://docs.astral.sh/uv/), then")):
            self.clean(self.sh.text, raw, want)


class TestRegisterLeavesDoctorUnloaded(unittest.TestCase):
    def test_register_does_not_import_doctor(self):
        code = ("import argparse, sys; sys.path.insert(0, sys.argv[1]); from hayfind import cmd_setup; "
                "ap = argparse.ArgumentParser(); cmd_setup.register(ap.add_subparsers()); "
                "print('hayfind.doctor' in sys.modules)")
        home = tempfile.mkdtemp(prefix="hf-rg-", dir="/tmp")
        self.addCleanup(shutil.rmtree, home, True)
        env = {"HOME": home, "PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8", "PYTHONDONTWRITEBYTECODE": "1",
               "HAYFIND_HOME": os.path.join(home, ".hayfind"), "HAYFIND_FAKE_MODELS": "1"}
        r = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(SRC)], env=env, capture_output=True,
                           text=True, timeout=120, stdin=subprocess.DEVNULL, cwd=home)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "False", r.stdout + r.stderr)

    def test_the_command_lines_doctor_options_are_doctors_own(self):
        from hayfind import cmd_setup, doctor

        def options(p):
            return [(a.option_strings, a.dest, a.help, type(a).__name__, a.default) for a in p._actions]
        ap = argparse.ArgumentParser()
        sub = ap.add_subparsers()
        cmd_setup.register(sub)
        own = argparse.ArgumentParser()
        doctor.add_arguments(own)
        self.assertEqual(options(sub.choices["doctor"]), options(own))
        self.assertIn((["--share"], "share", doctor.SHARE_HELP, "_StoreTrueAction", False), options(own))


if __name__ == "__main__":
    unittest.main()
