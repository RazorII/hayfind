"""test_s_doctor_share.py: `hayfind doctor --share` and doctor's row of the scanner's version, on the system's Python.

    scripts/run-tests.sh test_s_doctor_share

- `doctor --share` (and `--share --json`) runs the same checks, with the same rows, levels and exit code, and
  prints them with none of the owner's own left: a home folder whose name has a space (~ in its place), paths
  outside the places every Mac has (<path>, ~/<path> in the home folder), the folder doctor names by its last part
  (folder), a plug-in reader's name (plugin-1, the same in its row id and in the alerts), the search log's owner
  name (owner, and owner-2 for another one an old log's CHECK lists), a launchd label prefix of the profile's own
  (my.prefix), the user id in the launchctl line ($(id -u), so it still runs), the zones (their UTC offsets);
- it ends with the alerts the event logs hold: each subject, how often, and each result, with the profile's
  notify.subject_prefix as <prefix>, the plug-ins' names numbered as in the rows (a source only an alert names
  gets the next number), the paths and a mail address in a result replaced; an alert line with no result
  (collect's own) is not counted, and one whose subject starts with a prefix the profile doesn't name is left out
  and counted;
- a free-text path with spaces is cleaned whole: quoted, or as far as a path that is there on disk goes; a URL,
  a relative path and the system's own paths (/bin/bash, /usr/bin/python3, Homebrew's) stay as they are, and a
  folder every Mac has keeps its name (~/Documents) while a path inside it doesn't (~/<path>);
- a plug-in notify backend's own subject prefix is <prefix> too, and its name a plug-in's number;
- with a profile it can't use it still cleans the row that names it;
- it writes nothing;
- the tool.gitleaks.version row, with doctor's own stand-ins for gitleaks: a gitleaks whose `gitleaks version`
  says 8.31.0 warns, naming both versions and the pinned one's install, and the exit code stays 0; one that says
  8.30.1 is ok; one that won't say warns; a missing gitleaks gets no version row (tool.gitleaks fails, as before).
  The tool.gitleaks row itself stays ok with the binary's path, which the install smoke reads. The same for
  Betterleaks, with /bin/echo and with the real one in its place, and a word of it where gitleaks is in use.

Every run is a subprocess on this interpreter with a temp HOME and temp state (test_s_doctor's harness); tmutil
and launchctl are stand-ins. The names are invented. test_v_doctor_share runs the same tests on the venv's Python.
stdlib only.
"""
from __future__ import annotations

import json
import os
import plistlib
import pwd
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from _harness import LIBEXEC, require_temp_home   # noqa: E402

require_temp_home("test_s_doctor_share")

from test_s_doctor import Doctor, tools   # noqa: E402
from test_s_doctor_log import make_log    # noqa: E402
from hayfind import doctor, labels, scanner                # noqa: E402
import _scanners as SC                    # noqa: E402

PINNED = "8.30.1"                         # the version the secret scan's slicing bounds come from
NAME = "quillmarsh"                       # the owner's name: in the home folder, the log, the label, the prefix
OTHER = "fernwick"                        # another name of the owner's, in an old log's CHECK
READER = "tallyfern"                      # a plug-in reader
BACKEND = "fernmailer"                    # a plug-in notify backend the profile names
GONE_SOURCE = "oldfern"                   # a source only an old alert names
LABEL = "net.%s.search" % NAME
SUBJECT_PREFIX = "[%s box] " % NAME
ZONES = ("Etc/GMT-11", "Etc/GMT+5")      # the profile's, the index's
ADDRESS = "reader@%s.example" % NAME
STANDIN = '''#!/bin/sh
if [ "$1" = version ]; then
  %s
fi
exit 0
'''
BACKEND_PREFIX = "[%s post] " % BACKEND
BACKEND_PLUGIN = '''from hayfind import notify

NOTIFY_BACKEND = notify.NotifyBackend(%r, lambda *a: "sent", subject_prefix=%r)
'''
PLUGIN = '''from hayfind.registry import ReaderSpec


def scan(ctx):
    return iter(())


def probe(source, fresh=False, stats=None):
    return %r


READER = ReaderSpec(name=%r, scan=scan, probe=probe)
'''


def write_exec(path, text):
    with open(path, "w") as f:
        f.write(text)
    os.chmod(path, 0o755)


class World(Doctor):
    """test_s_doctor's world, with a home folder whose name holds the owner's name and a space."""

    def __init__(self, case):
        Doctor.__init__(self, case)
        os.rmdir(self.home)
        self.home = os.path.join(self.root, NAME[:5] + " " + NAME[5:])
        os.mkdir(self.home, 0o700)
        self.state = os.path.join(self.home, ".hayfind")

    def run(self, *args, **env):
        return subprocess.run([sys.executable, "-I", "-B", str(LIBEXEC / "hayfind"), "doctor"] + list(args),
                              env=self.env(**env), capture_output=True, text=True, timeout=300,
                              stdin=subprocess.DEVNULL, cwd=self.root)

    def json(self, *args, **env):
        r = self.run("--json", *args, **env)
        try:
            return r.returncode, json.loads(r.stdout)
        except ValueError:
            raise AssertionError("doctor printed no JSON: %s %s" % (r.stdout[-2000:], r.stderr[-2000:]))

    def at(self, *parts):
        return os.path.join(self.home, *parts)


def index_with_zone(state, zone):
    db = sqlite3.connect(os.path.join(state, "index.db"))
    db.execute("CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT)")
    db.execute("INSERT OR REPLACE INTO meta VALUES ('timezone', ?)", (zone,))
    db.commit()
    db.close()


def alert_line(subject, result=None, **extra):
    """One alert line as notify writes it; its result sent through smtp unless `backend` says otherwise (a built-in
    backend's result keeps its words, cleaned; a plug-in backend's own words are <text>: test_s_doctor_share_routes)."""
    d = {"ts": "2026-11-20T10:00:00+11:00", "kind": "alert", "pid": 4242, "subject": subject}
    if result is not None:
        d.update(alert_kind="permission", result=result, backend="smtp")
    d.update(extra)
    return json.dumps(d, ensure_ascii=False)


class TestShare(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        w = self.w
        self.kept = w.at("Fern Box", "slip case")                     # a folder a probe names, there on disk
        self.gone = w.at("Gone Shelf", "old one")                     # one it quotes, not there
        os.makedirs(self.kept)
        self.roots = [w.at("Fern Notes", "ledger two"), w.at("Fern Notes", "gone shelf")]
        for r in self.roots:
            os.makedirs(r)
        plugins = w.at("fern plugins")
        os.makedirs(plugins)
        answer = "can't read %s right now; see '%s'" % (self.kept, self.gone)
        with open(os.path.join(plugins, READER + "_reader.py"), "w") as f:
            f.write(PLUGIN % (answer, READER))
        os.makedirs(w.at(".config", "hayfind"))
        self.prof = w.at(".config", "hayfind", "profile.json")
        data = tools()
        data.update({"contract": "profile", "contract_version": 1, "roots": self.roots, "plugin_paths": [plugins],
                     "timezone": ZONES[0], "log": {"owner_initiator": NAME},
                     "launchd": {"label_prefix": LABEL},
                     "notify": {"backend": BACKEND, "subject_prefix": SUBJECT_PREFIX}})
        with open(self.prof, "w") as f:
            json.dump(data, f)
        r = w.setup("--load", "all", HAYFIND_PROFILE=self.prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        shutil.rmtree(self.roots[1])                                  # a root the probe now leaves out
        index_with_zone(w.state, ZONES[1])
        make_log(os.path.join(w.state, "log.db"), None)
        logs = os.path.join(w.state, "logs")
        os.makedirs(logs, exist_ok=True)
        lines = [alert_line(SUBJECT_PREFIX + "collect couldn't read %s, file" % READER, "sent")] * 2 + [
            alert_line(SUBJECT_PREFIX + "collect couldn't read %s, file" % READER, "debounced"),
            alert_line("collect couldn't read %s" % READER, alert="permission"),       # collect's own: no result
            alert_line(SUBJECT_PREFIX + "deploy failed", "not sent: no notify backend called %s (the alert is in %s)"
                       % (BACKEND, os.path.join(logs, "alerts.jsonl"))),
            alert_line(SUBJECT_PREFIX + "collect held 12 deletes (%s)" % GONE_SOURCE,
                       "not sent: OSError: [Errno 13] Permission denied: '%s'" % os.path.join(self.gone, "a b.txt")),
            alert_line(SUBJECT_PREFIX + "deploy failed",
                       "not sent: SMTPRecipientsRefused: {'%s': (550, b'no')}" % ADDRESS),
            alert_line("hayfind: index job stale", "dry run"),
            alert_line("(%s) no index" % OTHER, "sent"),                              # a prefix of before
            "not json", ""]
        with open(os.path.join(logs, "events-2026-11.jsonl"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")
        self.env = {"HAYFIND_PROFILE": self.prof, "STUB_LOADED": "1"}

    def planted(self):
        """Every text of the owner's this world plants, none of which a shared report may hold."""
        return [self.w.home, self.w.root, NAME, OTHER, READER, BACKEND, GONE_SOURCE, LABEL, SUBJECT_PREFIX.strip(),
                ADDRESS, "Fern", "fern", "slip case", "ledger two", "gone shelf", "Gone Shelf", "old one", "a b.txt",
                "/tmp/", "/private/", "gui/%d" % os.getuid(), ZONES[0], ZONES[1], "Etc/GMT",
                pwd.getpwuid(os.getuid()).pw_dir]

    def assert_clean(self, text):
        for s in self.planted():
            self.assertNotIn(s, text)
        self.assertIsNone(re.search(r"(?<![0-9])%d(?![0-9])" % os.getuid(), text.split("launchd_proof", 1)[-1]
                                    .split("telemetry", 1)[0]))

    def test_json_keeps_the_checks_and_none_of_the_owners_own(self):
        w = self.w
        rc, plain = w.json(**self.env)
        rc_s, out = w.json("--share", **self.env)
        before = w.listing()
        self.assertEqual(rc_s, rc)
        self.assertEqual(out["ok"], plain["ok"])
        self.assertIs(out["share"], True)
        self.assertEqual([r["level"] for r in out["checks"]], [r["level"] for r in plain["checks"]])
        ids = [r["id"] for r in plain["checks"]]
        self.assertIn("reader." + READER, ids)
        self.assertEqual([r["id"] for r in out["checks"]], [i.replace(READER, "plugin-1") for i in ids])
        self.assert_clean(json.dumps(out, ensure_ascii=False))
        c = {r["id"]: r for r in out["checks"]}
        self.assertEqual(c["reader.plugin-1"]["message"], "<text> (needs no permission)")    # the plug-in's own
        self.assertIn("root 2 of 2 (.../folder) isn't there", c["reader.file"]["message"])
        self.assertEqual(c["state"]["message"], "state folder ~/.hayfind")
        self.assertEqual(c["profile"]["message"], "profile ~/.config/hayfind/profile.json")
        self.assertIn("as owner", c["log_initiator"]["message"])
        self.assertIn("UTC+11:00", c["zone"]["message"])
        self.assertIn("UTC-05:00", c["zone"]["message"])
        self.assertEqual(c["job.index"]["message"], "my.prefix.index installed and loaded")
        proof = c["launchd_proof"]["message"]
        self.assertIn("launchctl kickstart -k gui/$(id -u)/my.prefix.index", proof)
        self.assertIn("echo verify > ~/.hayfind/run/manual-run", proof)
        self.assertIn("/bin/bash", proof)
        self.assertEqual(c["tool.gitleaks"]["message"], "/usr/bin/true")                 # a system path stays
        self.assertEqual(w.listing(), before)                                          # it wrote nothing
        a = out["alerts"]
        self.assertEqual((a["logs"], a["unreadable"], a["left_out"]), (1, 0, 1))
        got = {s["subject"]: (s["count"], [(r["count"], r["result"]) for r in s["results"]]) for s in a["subjects"]}
        self.assertEqual(got, {
            "<prefix> collect couldn't read plugin-1, file": (3, [(2, "sent"), (1, "debounced")]),
            "<prefix> deploy failed": (2, [
                (1, "not sent: SMTPRecipientsRefused: {'<address>': (550, b'no')}"),
                (1, "not sent: no notify backend called plugin-2 (the alert is in ~/.hayfind/logs/alerts.jsonl)")]),
            "<prefix> collect held 12 deletes (plugin-3)": (1, [(1, "not sent: OSError: [Errno 13] Permission "
                                                                 "denied: '~/<path>'")]),
            "hayfind: index job stale": (1, [(1, "dry run")])})

    def test_text_ends_with_the_alerts_and_none_of_the_owners_own(self):
        w = self.w
        plain = w.run(**self.env)
        r = w.run("--share", **self.env)
        self.assertEqual(r.returncode, plain.returncode, r.stdout + r.stderr)
        self.assert_clean(r.stdout + r.stderr)
        lines = r.stdout.rstrip("\n").splitlines()
        verdict = [i for i, ln in enumerate(lines) if ln.startswith("doctor: ")]
        self.assertEqual(len(verdict), 1, r.stdout)
        self.assertEqual(lines[verdict[0]], plain.stdout.rstrip("\n").splitlines()[-1])
        self.assertTrue(lines[verdict[0] + 1].startswith("alerts: 4 subject(s) in 1 event log(s)"), r.stdout)
        self.assertIn("  <prefix> collect couldn't read plugin-1, file -- 2 sent; 1 debounced", lines)
        self.assertIn("  1 alert(s) left out: their subjects start with a prefix the profile doesn't name", lines)
        heads = [ln.split(":", 1)[0] for ln in lines[:verdict[0]] if not ln.startswith(" ")]
        want = [ln.split(":", 1)[0].replace(READER, "plugin-1") for ln in plain.stdout.splitlines()
                if not ln.startswith(" ") and not ln.startswith("doctor: ")]
        self.assertEqual(heads, want)
        self.assertIn("warn reader.plugin-1: <text> (needs no permission)", r.stdout)
        self.assertIn("launchctl kickstart -k gui/$(id -u)/my.prefix.index", r.stdout)

    def test_an_old_logs_other_owner_name(self):
        os.unlink(os.path.join(self.w.state, "log.db"))
        make_log(os.path.join(self.w.state, "log.db"), (OTHER, "claude", "unknown"))
        rc, out = self.w.json("--share", **self.env)
        self.assert_clean(json.dumps(out, ensure_ascii=False))
        row = {r["id"]: r for r in out["checks"]}["log_initiator"]
        self.assertEqual(row["level"], "warn")
        self.assertIn("initiators owner-2, claude, unknown, so the owner's searches (as owner)", row["message"])


class TestShareEdges(unittest.TestCase):
    def setUp(self):
        self.w = World(self)

    def ready(self, **profile):
        data = tools()
        data.update(profile)
        prof = self.w.profile(data)
        r = self.w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return prof

    def test_no_event_log_and_a_profile_without_a_prefix(self):
        prof = self.ready()
        rc, out = self.w.json("--share", HAYFIND_PROFILE=prof)
        self.assertEqual(out["alerts"], {"subjects": [], "logs": 0, "unreadable": 0, "left_out": 0})
        r = self.w.run("--share", HAYFIND_PROFILE=prof)
        self.assertEqual(r.stdout.rstrip("\n").splitlines()[-1], "alerts: no event log yet")
        self.assertNotIn(self.w.home, r.stdout)
        self.assertNotIn(self.w.root, r.stdout)
        logs = os.path.join(self.w.state, "logs")
        os.makedirs(logs, exist_ok=True)
        with open(os.path.join(logs, "events-2026-11.jsonl"), "w") as f:
            f.write(alert_line("hayfind: deploy failed", "sent") + "\n" + alert_line("[x] deploy failed", "sent") + "\n")
        rc, out = self.w.json("--share", HAYFIND_PROFILE=prof)
        self.assertEqual(out["alerts"]["subjects"], [{"subject": "hayfind: deploy failed", "count": 1,
                                                      "results": [{"result": "sent", "count": 1}]}])
        self.assertEqual(out["alerts"]["left_out"], 1)

    def test_an_empty_subject_prefix_keeps_only_hayfinds_own_subjects(self):
        prof = self.ready(notify={"subject_prefix": ""})
        logs = os.path.join(self.w.state, "logs")
        os.makedirs(logs, exist_ok=True)
        with open(os.path.join(logs, "events-2026-10.jsonl"), "w") as f:
            for subject in ("deploy failed", "collect couldn't read %s, file" % READER, "index job stale",
                            "[%s box] deploy failed" % OTHER, "%s: no index" % NAME, "deploy failed, %s" % NAME):
                f.write(alert_line(subject, "sent") + "\n")
        rc, out = self.w.json("--share", HAYFIND_PROFILE=prof)
        self.assertEqual(sorted(s["subject"] for s in out["alerts"]["subjects"]),
                         ["collect couldn't read plugin-1, file", "deploy failed", "index job stale"])
        self.assertEqual(out["alerts"]["left_out"], 3)
        r = self.w.run("--share", HAYFIND_PROFILE=prof)
        self.assertIn("  3 alert(s) left out: the profile's subject prefix is empty, and their subjects aren't ones "
                      "hayfind sends", r.stdout.splitlines())
        for s in (OTHER, NAME, READER):
            self.assertNotIn(s, json.dumps(out, ensure_ascii=False))
            self.assertNotIn(s, r.stdout + r.stderr)

    def test_the_smtp_settings_in_an_alert_result(self):
        host, user, service = "mx.%s.example" % NAME, "%s-mailer" % NAME, "%s mail key" % NAME
        prof = self.ready(notify={"backend": "smtp", "smtp": {
            "host": host, "from": ADDRESS, "to": ADDRESS, "user": user, "keychain_service": service}})
        logs = os.path.join(self.w.state, "logs")
        os.makedirs(logs, exist_ok=True)
        with open(os.path.join(logs, "events-2026-11.jsonl"), "w") as f:
            f.write(alert_line("hayfind: deploy failed", "not sent: SMTPAuthenticationError: (535, b'%s refused "
                               "by %s') (item %s)" % (user, host, service)) + "\n")
        rc, out = self.w.json("--share", HAYFIND_PROFILE=prof)
        r = self.w.run("--share", HAYFIND_PROFILE=prof)
        self.assertEqual(out["alerts"]["subjects"][0]["results"],
                         [{"result": "not sent: SMTPAuthenticationError: (535, b'<address> refused by <host>') "
                                     "(item <service>)", "count": 1}])
        self.assertIn("  hayfind: deploy failed -- 1 not sent: SMTPAuthenticationError: (535, b'<address> refused "
                      "by <host>') (item <service>)", r.stdout.splitlines())
        for text in (json.dumps(out, ensure_ascii=False), r.stdout + r.stderr):
            for s in (NAME, "mx.", "mailer", "mail key"):
                self.assertNotIn(s, text)

    def test_plug_in_names_that_are_doctors_own_words_stay(self):
        plugins = self.w.at("own plugins")
        os.makedirs(plugins)
        for name in ("state", "run", READER):
            with open(os.path.join(plugins, name + "_reader.py"), "w") as f:
                f.write(PLUGIN % ("ok", name))
        prof = self.ready(plugin_paths=[plugins], notify={"subject_prefix": "hayfind "})
        rc, plain = self.w.json(HAYFIND_PROFILE=prof)
        rc_s, out = self.w.json("--share", HAYFIND_PROFILE=prof)
        self.assertEqual(rc_s, rc)
        ids = [r["id"] for r in plain["checks"]]
        for cid in ("state", "reader.state", "reader.run", "reader." + READER):
            self.assertIn(cid, ids)
        self.assertEqual([r["id"] for r in out["checks"]], [i.replace(READER, "plugin-1") for i in ids])
        self.assertEqual(sorted(out["kept_names"]), ["hayfind", "run", "state"])
        c = {r["id"]: r for r in out["checks"]}
        self.assertEqual(c["state"]["message"], "state folder ~/.hayfind")
        self.assertIn("echo verify > ~/.hayfind/run/manual-run", c["launchd_proof"]["message"])
        self.assertIn("gui/$(id -u)/io.github.razorii.hayfind.index", c["launchd_proof"]["message"])
        r = self.w.run("--share", HAYFIND_PROFILE=prof)
        lines = r.stdout.rstrip("\n").splitlines()
        self.assertTrue(lines[-1].startswith("names kept as they are, since doctor uses each word itself: "), lines[-1])
        self.assertEqual(sorted(lines[-1].split(": ", 1)[1].split(", ")), ["hayfind", "run", "state"])
        self.assertIn("ok   reader.plugin-1: ok from this process (needs no permission)", lines)
        self.assertNotIn(READER, r.stdout + json.dumps(out, ensure_ascii=False))
        rc, out = self.w.json("--share", HAYFIND_PROFILE=self.ready())
        self.assertEqual(out["kept_names"], [])

    def test_a_plug_in_backends_own_prefix(self):
        plugins = self.w.at("post plugins")
        os.makedirs(plugins)
        with open(os.path.join(plugins, BACKEND + ".py"), "w") as f:
            f.write(BACKEND_PLUGIN % (BACKEND, BACKEND_PREFIX))
        prof = self.ready(plugin_paths=[plugins], notify={"backend": BACKEND})
        logs = os.path.join(self.w.state, "logs")
        os.makedirs(logs, exist_ok=True)
        with open(os.path.join(logs, "events-2026-11.jsonl"), "w") as f:
            f.write(alert_line(BACKEND_PREFIX + "deploy failed", "sent") + "\n")
        rc, out = self.w.json("--share", HAYFIND_PROFILE=prof)
        self.assertEqual(out["alerts"]["subjects"], [{"subject": "<prefix> deploy failed", "count": 1,
                                                      "results": [{"result": "sent", "count": 1}]}])
        text = json.dumps(out, ensure_ascii=False)
        for s in (BACKEND, BACKEND_PREFIX.strip(), self.w.home, self.w.root):
            self.assertNotIn(s, text)

    def test_a_profile_it_cant_use_is_still_cleaned(self):
        bad = self.w.at("Fern Box", "bad profile.json")
        os.makedirs(os.path.dirname(bad))
        with open(bad, "w") as f:
            f.write("{not json")
        r = self.w.run("--share", HAYFIND_PROFILE=bad)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn("fail profile:", r.stdout)
        for s in (self.w.home, self.w.root, "Fern", "bad profile", NAME):
            self.assertNotIn(s, r.stdout + r.stderr)
        rc, out = self.w.json("--share", HAYFIND_PROFILE=bad)
        self.assertEqual(rc, 3)
        self.assertNotIn(self.w.home, json.dumps(out, ensure_ascii=False))


GONE = ("Brimlet Nook", "old tarrow")      # a folder of the owner's with spaces in its names, not there on disk;
# each file in it has a space before its last word too, so only knowing the whole path cleans it
GONE_WORDS = ("Brimlet", "Nook", "tarrow")


class TestShareGonePaths(unittest.TestCase):
    """The paths doctor's own rows print from a job's plist or the GPU lock folder's parents, gone from disk and
    with spaces in their names (a moved or deleted install): none of them survives, in text or JSON."""

    def setUp(self):
        self.w = World(self)

    def ready(self, load=True, **profile):
        data = tools()
        data.update(profile)
        prof = self.w.profile(data)
        r = self.w.setup(*(("--load", "all") if load else ("--no-deploy",)), HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return prof

    def edit_plist(self, kind, fn):
        p = os.path.join(self.w.home, "Library", "LaunchAgents", labels.label(kind) + ".plist")
        with open(p, "rb") as f:
            d = plistlib.load(f)
        fn(d)
        with open(p, "wb") as f:
            plistlib.dump(d, f)

    def shared_row(self, prof, cid, words=GONE_WORDS, **env):
        rc, out = self.w.json("--share", HAYFIND_PROFILE=prof, **env)
        r = self.w.run("--share", HAYFIND_PROFILE=prof, **env)
        self.assertEqual(rc, r.returncode)
        for text in (json.dumps(out, ensure_ascii=False), r.stdout + r.stderr):
            for s in words + (self.w.home, self.w.root):
                self.assertNotIn(s, text)
        return {x["id"]: x for x in out["checks"]}[cid], r.stdout

    def test_a_gone_script(self):
        prof = self.ready()
        self.edit_plist("index", lambda d: d["ProgramArguments"].__setitem__(1, self.w.at(*GONE + ("run tarrow.sh",))))
        row, text = self.shared_row(prof, "job.index", STUB_LOADED="1")
        self.assertEqual(row["level"], "fail")
        self.assertIn("its script ~/<path> is gone", row["message"])
        self.assertIn("its script ~/<path> is gone", text)

    def test_a_gone_server_interpreter(self):
        prof = self.ready()
        self.edit_plist("server", lambda d: d["ProgramArguments"].__setitem__(0, self.w.at(*GONE + ("py tarrow",))))
        row, text = self.shared_row(prof, "job.server", STUB_LOADED="1")
        self.assertEqual(row["level"], "fail")
        self.assertIn("its interpreter ~/<path> doesn't exist", row["message"])

    def test_a_gone_server_program(self):
        prof = self.ready()

        def gone_program(d):
            args = d["ProgramArguments"]
            i = next(i for i in range(1, len(args)) if not str(args[i]).startswith("-"))
            args[i] = "/Volumes/%s/%s/run tarrow" % GONE
        self.edit_plist("server", gone_program)
        row, text = self.shared_row(prof, "job.server", STUB_LOADED="1")
        self.assertEqual(row["level"], "fail")
        self.assertIn("its program <path> is gone", row["message"])

    def test_a_lock_folder_whose_parents_are_gone(self):
        self.ready(load=False)
        data = tools()
        data["gpu"] = {"lock_dir": self.w.at(*GONE + ("gpu",))}
        row, text = self.shared_row(self.w.profile(data, name="profile2.json"), "gpu_lock")
        self.assertEqual(row["level"], "fail")
        self.assertIn("the GPU lock folder ~/<path> (the profile's gpu.lock_dir) doesn't exist, nor does ~/<path>,",
                      row["message"])

    def test_a_lock_folder_others_may_write_has_its_fix_cleaned(self):
        lock = self.w.at(GONE[0] + " " + NAME, "locks")
        prof = self.ready(load=False, gpu={"lock_dir": lock})
        os.chmod(lock, 0o777)
        self.addCleanup(os.chmod, lock, 0o700)
        row, text = self.shared_row(prof, "gpu_lock", GONE_WORDS + (NAME,))
        self.assertEqual(row["level"], "warn")
        self.assertIn("is writable by other accounts (mode 0777)", row["message"])
        self.assertEqual(row["hint"],
                         "`chmod 700 ~/<path>` if it is yours, or name a folder of your own in gpu.lock_dir")
        self.assertIn("       fix: `chmod 700 ~/<path>` if it is yours", text)


class TestSharerRules(unittest.TestCase):
    """The cleaner's rules in this process, with no profile (the rows of a profile common can't use)."""

    def setUp(self):
        from hayfind import doctor
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="hf-sr-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.home = os.path.join(self.root, "q m")
        self.state = os.path.join(self.root, "st ate")
        os.makedirs(os.path.join(self.home, "A b", "c d"))
        os.makedirs(os.path.join(self.root, "A b"))
        with open(os.path.join(self.root, "A b", "r.py"), "w") as f:
            f.write("")
        self.sh = doctor.Sharer({"HOME": self.home, "HAYFIND_HOME": self.state}, None)

    def test_paths(self):
        h, p = self.home, self.sh.path
        for raw, want in ((h, "~"), (h + "/.hayfind/run/manual-run", "~/.hayfind/run/manual-run"),
                          (h + "/Library/LaunchAgents/x.plist", "~/Library/LaunchAgents/<path>"),
                          (h + "/Documents", "~/Documents"), (h + "/Documents/Mine", "~/<path>"),
                          (h + "/.claude/projects/-a-b", "~/<path>"), (h + "/A b", "~/<path>"),
                          (h + "/Library/Logs/hayfind/", "~/Library/Logs/hayfind/"),
                          (self.state, "<path>"), (self.state + "/run/server.sock", "<path>/run/server.sock"),
                          ("/bin/bash", "/bin/bash"), ("/usr/bin/python3", "/usr/bin/python3"),
                          ("/opt/homebrew/bin/gitleaks", "/opt/homebrew/bin/gitleaks"),
                          ("/Volumes/Disk Two/x", "<path>"), ("/usr/share/zoneinfo/Etc/GMT-11", "<path>"),
                          ("/tmp/x", "<path>"), ("~/Desktop", "~/Desktop"), ("~/Desktop/x", "~/<path>")):
            with self.subTest(raw=raw):
                self.assertEqual(p(raw), want)

    def test_texts(self):
        h, t = self.home, self.sh.text
        uid = os.getuid()
        for raw, want in (
                ("see https://github.com/gitleaks/gitleaks/releases/tag/v8.30.1 for it",
                 "see https://github.com/gitleaks/gitleaks/releases/tag/v8.30.1 for it"),
                ("launchctl kickstart -k gui/%d/io.github.razorii.hayfind.index" % uid,
                 "launchctl kickstart -k gui/$(id -u)/io.github.razorii.hayfind.index"),
                ("root 1 of 2 (.../c d) isn't there", "root 1 of 2 (.../folder) isn't there"),
                ("can't open %s/A b/c d now." % h, "can't open ~/<path> now."),
                ("can't open '%s/Gone x/y z'" % h, "can't open '~/<path>'"),
                ("from plugin:%s/A b/r.py: refused" % self.root, "from plugin:<path>: refused"),
                ("from plugin:%s/Ab/q.py: refused" % self.root, "from plugin:<path>: refused"),
                ("the state folder %s doesn't exist" % self.state, "the state folder <path> doesn't exist"),
                ("mail to a.b@c-d.example failed", "mail to <address> failed"),
                ("in ~/.claude and ~/Documents, ~/Desktop", "in ~/.claude and ~/Documents, ~/Desktop"),
                ("run/ and a/b, 1/2", "run/ and a/b, 1/2"),
                ("can't open /Volumes/Gone Disk/old place/x.txt now", "can't open <path>"),
                ("can't open %s/Gone x/y.txt: gone" % h, "can't open ~/<path>: gone"),
                ("/usr/bin/python3 /Volumes/Gone Disk/x runs", "/usr/bin/python3 <path>"),
                ("`chmod 700 /Volumes/Gone/locks` if it is yours", "`chmod 700 <path>` if it is yours")):
            with self.subTest(raw=raw):
                self.assertEqual(t(raw), want)

    def test_the_accounts_own_home(self):
        """The account's home from the password database is ~ too, though HOME is elsewhere (a moved HOME, as
        here). Only path() and a quoted or bounded path are used, so nothing under it is looked at."""
        pw = pwd.getpwuid(os.getuid()).pw_dir
        self.assertNotEqual(os.path.realpath(pw), os.path.realpath(self.home))
        p, t = self.sh.path, self.sh.text
        self.assertEqual(p(pw), "~")
        self.assertEqual(p(pw + "/Gone Box/x y"), "~/<path>")
        self.assertEqual(p(pw + "/.hayfind/run/manual-run"), "~/.hayfind/run/manual-run")
        self.assertEqual(t("see '%s/Gone Box/x y' (and %s/Boxes/z)" % (pw, pw)), "see '~/<path>' (and ~/<path>)")
        self.assertNotIn(pw, t("at (%s/Gone)" % pw))


class TestGitleaksVersion(unittest.TestCase):
    def setUp(self):
        self.w = Doctor(self)

    def doctor_with(self, line):
        g = os.path.join(self.w.bin, "gitleaks-standin")
        write_exec(g, STANDIN % line)
        prof = self.w.profile(tools(gitleaks=g))
        r = self.w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rc, c, out = self.w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual((c["tool.gitleaks"]["level"], c["tool.gitleaks"]["message"]), ("ok", g))
        return rc, c, out, prof

    def test_another_version_warns_naming_both_and_the_pinned_install(self):
        rc, c, out, prof = self.doctor_with("echo 8.31.0; exit 0")
        row = c["tool.gitleaks.version"]
        self.assertEqual((rc, out["ok"], row["level"]), (0, True, "warn"))
        self.assertIn("gitleaks is 8.31.0, and hayfind is tested with %s. Until they match, hayfind leaves out very long "
                      "pieces of text, and stores nothing if it can't read what gitleaks reports." % PINNED, row["message"])
        self.assertIn("install gitleaks %s" % PINNED, row["hint"])
        self.assertIn("releases/tag/v%s" % PINNED, row["hint"])
        self.assertIn("tools.gitleaks", row["hint"])
        r = subprocess.run([sys.executable, "-I", "-B", str(LIBEXEC / "hayfind"), "doctor", "--share"],
                           env=self.w.env(HAYFIND_PROFILE=prof), capture_output=True, text=True, timeout=300,
                           stdin=subprocess.DEVNULL, cwd=self.w.root)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("warn tool.gitleaks.version: gitleaks is 8.31.0, and hayfind is tested with %s" % PINNED, r.stdout)
        self.assertIn("ok   tool.gitleaks: <path>", r.stdout)
        self.assertNotIn(self.w.root, r.stdout)

    def test_the_pinned_version_is_ok(self):
        rc, c, out, _ = self.doctor_with("echo %s; exit 0" % PINNED)
        self.assertEqual((rc, c["tool.gitleaks.version"]["level"]), (0, "ok"))
        self.assertIn(PINNED, c["tool.gitleaks.version"]["message"])

    def test_one_that_wont_say_warns(self):
        rc, c, out, _ = self.doctor_with("echo broken >&2; exit 1")
        row = c["tool.gitleaks.version"]
        self.assertEqual((rc, row["level"]), (0, "warn"))
        self.assertIn("`gitleaks version` doesn't say which gitleaks this is, and hayfind is tested with %s." % PINNED,
                      row["message"])

    def test_a_missing_gitleaks_has_no_version_row(self):
        prof = self.w.profile(tools(gitleaks="/nonexistent/gitleaks"))
        r = self.w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rc, c, _ = self.w.doctor(HAYFIND_PROFILE=prof)
        self.assertEqual((rc, c["tool.gitleaks"]["level"]), (3, "fail"))
        self.assertNotIn("tool.gitleaks.version", c)
        self.assertNotIn("tool.betterleaks", c)          # what's missing comes first


class TestBetterleaks(unittest.TestCase):
    def setUp(self):
        self.w = Doctor(self)

    def doctor_with(self, **named):
        prof = self.w.profile({"tools": dict(tools()["tools"], **named)})
        r = self.w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rc, c, _out = self.w.doctor(HAYFIND_PROFILE=prof)
        return rc, c, prof

    def test_one_that_answers_something_else(self):
        rc, c, prof = self.doctor_with(betterleaks="/bin/echo")
        self.assertEqual((c["tool.betterleaks"]["level"], c["tool.betterleaks"]["message"]), ("ok", "/bin/echo"))
        self.assertNotIn("tool.gitleaks", c)
        row = c["tool.betterleaks.version"]
        self.assertEqual((rc, row["level"]), (0, "warn"))
        self.assertIn("betterleaks is version, and hayfind is tested with 2.0.3.", row["message"])
        page = "https://github.com/betterleaks/betterleaks/releases/tag/v2.0.3"
        self.assertIn(page, row["hint"])
        r = subprocess.run([sys.executable, "-I", "-B", str(LIBEXEC / "hayfind"), "doctor", "--share"],
                           env=self.w.env(HAYFIND_PROFILE=prof), capture_output=True, text=True, timeout=300,
                           stdin=subprocess.DEVNULL, cwd=self.w.root)
        self.assertIn(page, r.stdout)

    @unittest.skipUnless(SC.have(SC.BETTERLEAKS), "needs Betterleaks")
    def test_the_measured_one(self):
        rc, c, _prof = self.doctor_with(betterleaks=SC.BETTERLEAKS.path)
        self.assertEqual((rc, c["tool.betterleaks.version"]), (0, {
            "level": "ok", "id": "tool.betterleaks.version",
            "message": "betterleaks 2.0.3, the version hayfind is tested with"}))

    def test_a_missing_one(self):
        rc, c, _prof = self.doctor_with(betterleaks="/nonexistent/betterleaks")
        self.assertEqual((rc, c["tool.betterleaks"]["level"]), (3, "fail"))
        self.assertIn("brew install betterleaks", c["tool.betterleaks"]["hint"])
        self.assertNotIn("tool.betterleaks.version", c)

    def test_where_gitleaks_is_in_use(self):
        rc, c, _prof = self.doctor_with()
        self.assertEqual((rc, c["tool.betterleaks"]["level"]), (0, "info"))
        self.assertEqual(c["tool.betterleaks"]["hint"], doctor.ONLY_GITLEAKS_NAMED)

    def test_older_newer_and_silent(self):
        for name in ("betterleaks", "gitleaks"):
            one = scanner.Scanner(name, "/x")
            for have in ("0.9.0", "3.0.0", "99.0.0", "", one.measured):
                rep = doctor.Report()
                with self.subTest(scanner=name, version=have), \
                        mock.patch.object(scanner.Scanner, "version", lambda self, env: have):
                    doctor.check_scanner_version(rep, one)
                    row, = rep.rows
                    self.assertEqual((row["id"], row["level"]), (
                        "tool.%s.version" % name, "ok" if have == one.measured else "warn"))
                    if row["level"] == "warn":
                        self.assertEqual(row["message"], (
                            "%s, and hayfind is tested with %s. Until they match, hayfind leaves out very long pieces of "
                            "text, and stores nothing if it can't read what %s reports.") % (
                                "%s is %s" % (name, have) if have else
                                "`%s version` doesn't say which %s this is" % (name, name), one.measured, name))


if __name__ == "__main__":
    unittest.main()
