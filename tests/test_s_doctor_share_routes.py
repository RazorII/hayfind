"""test_s_doctor_share_routes.py: every route by which a name, a file or a folder of the owner's reached `hayfind
doctor --share`, planted and proved gone, on the system Python (3.9).

    scripts/run-tests.sh test_s_doctor_share_routes

--share's whole output is meant to be pasted into a public issue. Each route below once let something of the
owner's through, in the text output or in the JSON; each is planted with invented words and none may survive:
- a plug-in that can't be imported: Python's own error text names its file (`invalid syntax (<file>, line 1)`), a
  helper module it imports (`No module named '<module>'`), a name in its code, or whatever its own exception
  says, in the readers row and in the deny_lists row. That text is the plug-in's, so it is <text>, and only an
  exception type Python or its standard library defines is kept; an OS error ([Errno N] and the OS's own words)
  keeps its words, and each name it gives is cleaned whole: a name that isn't absolute (a bare program a probe
  runs, a relative file an import or a probe opens, a relative path with a folder and spaces) is <path>, in the
  readers row, a reader's row, the deny_lists row, a plug-in backend's alert result and free text alike;
- a plug-in reader's probe: what it answers, and what an exception it raises says, are its own (<text>);
- a reader the registry refuses: its values (<value>), its module's name (<path>), an entry point's names;
- a profile common can't use: the alert summary still knows the plug-ins' names (read from the profile file
  itself, and from each alert line's backend), so a plug-in notify backend's name is numbered, and what a plug-in
  backend answered or raised is <text>; the built-in backends' results (smtp's, the mail server's words) keep
  their words, cleaned;
- a path in free text holding ( ) [ ] { } , or ; (Finder's `Name (1).pdf`), a no-break space or two spaces, and a
  file:// URL holding a space: cleaned whole; while doctor's own words in brackets after a path it knows stay
  whole (the gpu_lock row's `(the state folder's run/, as gpu.lock_dir is unset)`, in each of its levels);
- a path doctor prints from the profile (a root, a plug-in folder, the GPU lock folder, a tool) whose last part
  holds `, ` or `; `, gone: found whole, as doctor knows it;
- a host outside a URL: quoted, before a port, or as a word (urllib3's and ssl's error texts): <host>, but for
  names made of doctor's own words (my.prefix.index, gpu.lock) and file names (deploy.sh);
- and a quoted value followed by a run of backslashes takes linear time.
The first audit's routes are planted again beside the second's in one world (TestBothAuditsAtOnce).

The doctor runs are subprocesses on this interpreter with a temp HOME and temp state (test_s_doctor_share's
world); the cleaner's rules are also checked in this process. The names are invented. test_v_doctor_share_routes
runs the same tests on the venv's Python. stdlib only.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
import unittest

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_s_doctor_share_routes")

from test_s_doctor import tools                                                   # noqa: E402
from test_s_doctor_share import BACKEND_PLUGIN, PLUGIN, World, alert_line, write_exec  # noqa: E402

NBSP = chr(0xa0)
TAB = chr(9)
BAD_EXTRA = 'DENYLIST_EXTRA = {"SAFARI_ALLOWED": ["History.db"]}\n'
LISTS = ("CREDENTIAL_PATHS, CREDENTIAL_NAME_PARTS, BROWSER_STORE_DIRS, BROWSER_PROFILE_MARKERS, CREDENTIAL_FILES, "
         "CREDENTIAL_FILE_PARTS")
FOLDER = "Tumbletoft"                    # a folder of the owner's
READER = "snorvel"                       # a plug-in reader
BACKEND = "vexmailer"                    # a plug-in notify backend
OWNER = "zibbleton"                      # the owner's name: the log, the label, a profile file's name
HOSTWORD = "zorrin"                      # the owner's own domain
# Words the planted plug-ins, files and texts hold, none of which a shared report may hold (in any letter case).
PLANTED = (FOLDER, READER, BACKEND, OWNER, HOSTWORD, "krindle", "glimtoad", "wobbish", "pattlequin", "quabble",
           "plonquet", "vault", "ledger", "nope", "muted", "hooks.", "relay.", "ntfy.", "203.0.113")
RAISES = '''from hayfind.registry import ReaderSpec


def scan(ctx):
    return iter(())


def probe(source, fresh=False, stats=None):
    raise %s


READER = ReaderSpec(name=%r, scan=scan, probe=probe)
'''
# A plug-in reader whose probe does something first (runs a program, opens a file) and then answers ok.
DOES = '''import os
import subprocess
from hayfind.registry import ReaderSpec


def scan(ctx):
    return iter(())


def probe(source, fresh=False, stats=None):
    %s
    return "ok"


READER = ReaderSpec(name=%r, scan=scan, probe=probe)
'''
NOENT, ACCES, XDEV, NOSPC = (os.strerror(n) for n in (2, 13, 18, 28))


def os_error(cls, n, *names):
    """An OSError of class `cls` (errno `n`, the OS's own words) naming `names`, as an alert's or a row's error
    prints it: `<type>: [Errno n] <words>: '<name>'` (two names: `'<a>' -> '<b>'`)."""
    args = (n, os.strerror(n)) + ((names[0], None, names[1]) if len(names) == 2 else names)
    return "%s: %s" % (cls.__name__, cls(*args))


class RouteCase(unittest.TestCase):
    def setUp(self):
        self.w = World(self)

    def write_profile(self, prof, **profile):
        data = tools()
        data.update({"contract": "profile", "contract_version": 1})
        data.update(profile)
        os.makedirs(os.path.dirname(prof), exist_ok=True)
        with open(prof, "w") as f:
            json.dump(data, f)
        return prof

    def ready(self, prof, **profile):
        self.write_profile(prof, **profile)
        r = self.w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return prof

    def plug_in(self, folder, name, text):
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, name), "w") as f:
            f.write(text)

    def events(self, *lines):
        logs = os.path.join(self.w.state, "logs")
        os.makedirs(logs, exist_ok=True)
        with open(os.path.join(logs, "events-2026-11.jsonl"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

    def plain(self, prof, **env):
        """doctor without --share, as JSON and as text: what the routes plant is there to be cleaned."""
        rc, out = self.w.json(HAYFIND_PROFILE=prof, **env)
        return json.dumps(out, ensure_ascii=False) + self.w.run(HAYFIND_PROFILE=prof, **env).stdout

    def shared(self, prof, planted=PLANTED, **env):
        """--share as JSON and as text: the same exit code, and none of `planted` (in any letter case), nor the temp
        tree, in either. ([(id, message)] of the checks, the JSON, the text.)"""
        rc, out = self.w.json("--share", HAYFIND_PROFILE=prof, **env)
        r = self.w.run("--share", HAYFIND_PROFILE=prof, **env)
        self.assertEqual(rc, r.returncode, r.stdout + r.stderr)
        for label, text in (("json", json.dumps(out, ensure_ascii=False)), ("text", r.stdout + r.stderr)):
            for s in (self.w.home, self.w.root, os.path.realpath(self.w.root)):
                self.assertNotIn(s, text, "%s holds the temp tree" % label)
            low = text.lower()
            for s in planted:
                self.assertNotIn(s.lower(), low, "%s holds %r:\n%s" % (label, s, text))
        return [(c["id"], c["message"]) for c in out["checks"]], out, r.stdout

    def results(self, out):
        return {s["subject"]: sorted(r["result"] for r in s["results"]) for s in out["alerts"]["subjects"]}


class TestPluginsThatCantImport(RouteCase):
    """Plug-ins whose import fails, in a folder of the owner's and in ~/.config/hayfind/plugins: Python's error
    text names each one's file, a module it imports, a name in its code or its own words."""

    def setUp(self):
        RouteCase.setUp(self)
        w = self.w
        self.a, self.b = w.at(FOLDER + " plugins"), w.at(".config", "hayfind", "plugins")
        for d in (self.a, self.b):
            os.makedirs(d)
        self.prof = self.ready(w.at("profile.json"), plugin_paths=[self.a, self.b])   # setup refuses them, so after
        self.plug_in(self.a, "krindlea_reader.py", "def krindlea(:\n")
        self.plug_in(self.b, "krindleb_reader.py", "def f():\n    glimtoad = 1\n    global glimtoad\n")
        self.plug_in(self.a, "krindlec_reader.py", "import wobbish_helpers\n")
        self.plug_in(self.a, "krindled_reader.py", "class PattlequinError(Exception):\n    pass\n\n\n"
                                                   "raise PattlequinError('the %s vault is locked')\n" % FOLDER)
        self.plug_in(self.a, "krindlee_reader.py", "open(%r)\n" % w.at(FOLDER + " Box", "ledger (2).db"))

    def test_none_of_it_survives(self):
        plain = self.plain(self.prof)
        for s in ("krindlea_reader.py", "glimtoad", "wobbish_helpers", "PattlequinError", "vault", "ledger (2).db"):
            self.assertIn(s, plain)                                  # each route is there to be cleaned
        rows, out, text = self.shared(self.prof)
        self.assertIn(("deny_lists", "the deny-lists can't be put together, so collect refuses to start: the plug-in "
                                     "~/<path> can't be read for deny-list extras: <text>"), rows)
        refused = [m for cid, m in rows if cid == "readers"]
        self.assertEqual(refused, [
            "a reader was refused: import_failed: ~/<path> failed to import: SyntaxError: <text>",
            "a reader was refused: import_failed: ~/<path> failed to import: ModuleNotFoundError: <text>",
            "a reader was refused: import_failed: ~/<path> failed to import: <text>",
            "a reader was refused: import_failed: ~/<path> failed to import: FileNotFoundError: [Errno 2] No such "
            "file or directory: '~/<path>'",
            "a reader was refused: import_failed: ~/.config/hayfind/plugins/<path> failed to import: SyntaxError: "
            "<text>"])
        self.assertIn("warn readers: a reader was refused: import_failed: ~/<path> failed to import: SyntaxError: "
                      "<text>", text)

    def test_a_plug_in_file_name_holding_brackets_commas_or_semicolons(self):
        for folder, name, want in (
                (self.a, "ledger (krindlef).py", "~/<path>"), (self.b, "Notes (krindleg).py",
                                                               "~/.config/hayfind/plugins/<path>"),
                (self.a, "krindleh [copy].py", "~/<path>"), (self.a, "krindlei {copy}.py", "~/<path>"),
                (self.a, "krindlej, old.py", "~/<path>"), (self.a, "krindlek;2.py", "~/<path>")):
            with self.subTest(name=name):
                for d in (self.a, self.b):
                    shutil.rmtree(d)
                    os.makedirs(d)
                self.plug_in(folder, name, PLUGIN % ("ok", READER) + BAD_EXTRA)
                self.assertIn(name, self.plain(self.prof))
                rows, out, text = self.shared(self.prof)
                self.assertIn(("deny_lists", "the deny-lists can't be put together, so collect refuses to start: %s: "
                                             "DENYLIST_EXTRA may add only to %s, not 'SAFARI_ALLOWED'" % (want, LISTS)),
                              rows)


class TestProbeTexts(RouteCase):
    """Plug-in readers whose probe answers in words of its own, or raises."""

    def test_none_of_it_survives(self):
        w = self.w
        plugins = w.at(FOLDER + " plugins")
        gone = w.at(FOLDER, "x")
        self.plug_in(plugins, "plimbo_reader.py", PLUGIN % ("ok", "plimbo"))
        self.plug_in(plugins, "quennick_reader.py", RAISES % ("KeyError(%r)" % FOLDER, "quennick"))
        self.plug_in(plugins, "snorvel_reader.py", RAISES % ("RuntimeError('the %s vault moved')" % FOLDER, READER))
        self.plug_in(plugins, "tavrosh_reader.py", PLUGIN % ("stale since the %s move" % FOLDER, "tavrosh"))
        self.plug_in(plugins, "zibbit_reader.py", RAISES % ("PermissionError(13, 'Permission denied', %r)" % gone,
                                                            "zibbit"))
        self.plug_in(plugins, "krindlel_reader.py", RAISES % ("type('PattlequinError', (Exception,), {})('x')",
                                                              "krindlel"))
        prof = self.ready(w.at("profile.json"), plugin_paths=[plugins])
        plain = self.plain(prof)
        for s in ("vault moved", "stale since", "'%s'" % FOLDER, "PattlequinError", gone):
            self.assertIn(s, plain)
        rows, out, text = self.shared(prof)
        got = sorted(m for cid, m in rows if cid.startswith("reader.plugin-"))
        self.assertEqual(got, sorted([
            "ok from this process (needs no permission)", "error: KeyError: <text> (needs no permission)",
            "error: RuntimeError: <text> (needs no permission)", "<text> (needs no permission)",
            "error: PermissionError: [Errno 13] Permission denied: '~/<path>' (needs no permission)",
            "error: <text> (needs no permission)"]))


class TestAnUnusableProfile(RouteCase):
    """A profile common can't use: doctor stops at the profile row, and the alert summary must still clean the
    alerts a plug-in notify backend left in the event log."""

    def setUp(self):
        RouteCase.setUp(self)
        w = self.w
        self.plugins = w.at(FOLDER + " plugins")
        self.plug_in(self.plugins, BACKEND + ".py", BACKEND_PLUGIN % (BACKEND, "[%s post] " % BACKEND))
        self.plug_in(self.plugins, READER + "_reader.py", PLUGIN % ("ok", READER))
        self.smtp = {"host": "mx.%s.example" % HOSTWORD, "from": "%s@%s.example" % (OWNER, HOSTWORD),
                     "to": "%s@%s.example" % (OWNER, HOSTWORD), "user": OWNER + "_mail",
                     "keychain_service": "%s mail key" % HOSTWORD}
        self.data = {"plugin_paths": [self.plugins], "sources": {READER: True}, "log": {"owner_initiator": OWNER},
                     "launchd": {"label_prefix": "net.%s.find" % OWNER},
                     "notify": {"backend": BACKEND, "subject_prefix": "[%s] " % FOLDER, "smtp": self.smtp}}
        self.prof = self.ready(w.at("profile.json"), **self.data)
        logs = os.path.join(w.state, "logs")
        mod = os.path.join(self.plugins, BACKEND + ".py")
        self.events(
            alert_line("[%s] collect couldn't read %s, file" % (FOLDER, READER),
                       "not sent: the %s backend answered 'nope from %s'" % (BACKEND, FOLDER), backend=BACKEND),
            alert_line("hayfind: deploy failed", "not sent: HTTPError: 403 Forbidden (%s)" % BACKEND, backend=BACKEND),
            alert_line("hayfind: deploy failed", "not sent: the %s channel is muted" % FOLDER, backend=BACKEND),
            alert_line("hayfind: index job stale", "not sent: import_failed: %s failed to import: SyntaxError: invalid "
                       "syntax (%s.py, line 3); no notify backend called %s (the alert is in %s)"
                       % (mod, BACKEND, BACKEND, os.path.join(logs, "alerts.jsonl")), backend=BACKEND),
            alert_line("hayfind: index job stale", "not sent: plugin:%s: notify backend %s has no send(); no notify "
                       "backend called %s; and the log failed: [Errno 28] No space left on device: '%s'"
                       % (mod, BACKEND, BACKEND, os.path.join(logs, "alerts.jsonl")), backend=BACKEND),
            alert_line("hayfind: deploy failed", "not sent: SMTPAuthenticationError: (535, b'5.7.8 %s refused by %s')"
                       % (self.smtp["user"], self.smtp["host"]), backend="smtp"),
            alert_line("hayfind: deploy failed", "not sent: OSError: [Errno 65] No route to host", backend="smtp"),
            alert_line("[%s] deploy failed" % FOLDER, "sent", backend=BACKEND),
            alert_line("%s: no index" % OWNER, "sent", backend=BACKEND))

    def test_a_refused_value(self):
        self.write_profile(self.prof, tier="plonquet", **self.data)
        self.assertIn("plonquet", self.plain(self.prof))
        rows, out, text = self.shared(self.prof)
        self.assertEqual(rows[-1][0], "profile")
        self.assertEqual(out["alerts"]["left_out"], 1)
        self.assertEqual(self.results(out), {
            "<prefix> collect couldn't read plugin-1, file": ["not sent: the plugin-2 backend answered <text>"],
            "<prefix> deploy failed": ["sent"],
            "hayfind: deploy failed": [
                "not sent: <text>", "not sent: HTTPError: <text>", "not sent: OSError: [Errno 65] No route to host",
                "not sent: SMTPAuthenticationError: (535, b'5.7.8 <address> refused by <host>')"],
            "hayfind: index job stale": [
                "not sent: import_failed: ~/<path> failed to import: SyntaxError: <text>; no notify backend called "
                "plugin-2 (the alert is in ~/.hayfind/logs/alerts.jsonl)",
                "not sent: plugin:~/<path>: notify backend plugin-2 has no send(); no notify backend called plugin-2; "
                "and the log failed: [Errno 28] No space left on device: '~/.hayfind/logs/alerts.jsonl'"]})
        self.assertIn("  hayfind: deploy failed -- 1 not sent: <text>; 1 not sent: HTTPError: <text>; 1 not sent: "
                      "OSError: [Errno 65] No route to host; 1 not sent: SMTPAuthenticationError: (535, b'5.7.8 "
                      "<address> refused by <host>')", text.splitlines())

    def test_a_profile_that_isnt_json(self):
        with open(self.prof, "w") as f:
            f.write("{not json")
        rows, out, text = self.shared(self.prof)
        self.assertEqual(rows[-1][0], "profile")
        self.assertEqual(out["alerts"]["left_out"], 3)               # the prefixes are no longer known
        got = self.results(out)
        self.assertEqual(got["hayfind: index job stale"], [
            "not sent: import_failed: ~/<path> failed to import: SyntaxError: <text>; no notify backend called "
            "plugin-1 (the alert is in ~/.hayfind/logs/alerts.jsonl)",
            "not sent: plugin:~/<path>: notify backend plugin-1 has no send(); no notify backend called plugin-1; "
            "and the log failed: [Errno 28] No space left on device: '~/.hayfind/logs/alerts.jsonl'"])
        self.assertEqual(got["hayfind: deploy failed"], [          # no profile to read: smtp's words are <text> too
            "not sent: <text>", "not sent: HTTPError: <text>", "not sent: OSError: [Errno 65] No route to host",
            "not sent: SMTPAuthenticationError: <text>"])


class TestBothAuditsAtOnce(RouteCase):
    """One world holding the first audit's routes beside the second's: plug-ins named in ~/.config/hayfind, a
    profile named after the owner, a left-out root with a ), plug-ins that can't import, a plug-in backend, and
    the built-in backends' results holding apostrophe paths, gone paths with spaces, a tab, a no-break space, two
    spaces, brackets, a webhook, a file:// URL and hosts."""

    def test_none_of_it_survives(self):
        w = self.w
        config = w.at(".config", "hayfind")
        plugins, mine = os.path.join(config, "plugins"), w.at(FOLDER + " plugins")
        self.plug_in(plugins, READER + "_reader.py", PLUGIN % ("ok", READER))
        self.plug_in(mine, BACKEND + ".py", BACKEND_PLUGIN % (BACKEND, "[%s post] " % BACKEND))
        roots = [w.at(FOLDER + " Notes", "ledger"), w.at(FOLDER + " Notes", "Crate) 2019")]
        for r in roots:
            os.makedirs(r)
        den = w.at("Quabble's Den")
        os.makedirs(den)
        with open(os.path.join(den, "dusk ledger.txt"), "w") as f:
            f.write("")
        prof = self.ready(os.path.join(config, OWNER + "-profile.json"), roots=roots, plugin_paths=[plugins, mine],
                          log={"owner_initiator": OWNER}, launchd={"label_prefix": "net.%s.find" % OWNER},
                          notify={"backend": BACKEND, "subject_prefix": "[%s box] " % OWNER,
                                  "smtp": {"host": "mx.%s.example" % HOSTWORD, "from": "a@%s.example" % HOSTWORD,
                                           "to": "a@%s.example" % HOSTWORD}})
        shutil.rmtree(roots[1])                                       # a root the probe now leaves out
        self.plug_in(plugins, "krindleb_reader.py", "def f():\n    glimtoad = 1\n    global glimtoad\n")
        self.plug_in(mine, "krindlec_reader.py", "import wobbish_helpers\n")           # setup refuses them: after
        logs = os.path.join(w.state, "logs")
        builtin = [
            "not sent: can't open %s now" % os.path.join(den, "dusk ledger.txt"),
            "not sent: can't open %s now" % w.at("Plonquets' Sprocket", "x.txt"),
            "not sent: can't read %s right now" % w.at(FOLDER + " Shelf"),
            "not sent: open %s%sthen" % (w.at("Abc " + FOLDER), TAB),
            "not sent: can't open %s now" % w.at("Taxes (%s)" % FOLDER, "notes.txt"),
            "not sent: can't open %s now" % w.at("Documents", "Invoice %s (1).pdf" % FOLDER),
            "not sent: can't open /Volumes/Quill, %s/notes.txt now" % FOLDER,
            "not sent: can't open /Volumes/Quill  %s right now" % FOLDER,
            "not sent: can't open /Volumes/Quill%s%s right now" % (NBSP, FOLDER),
            "not sent: see file://%s/Documents/x.txt" % w.home,
            "not sent: posted to https://hooks.%s.example/T0/quabble failed" % HOSTWORD,
            "not sent: can't reach ntfy.%s.example right now" % HOSTWORD,
            "not sent: connect to relay.%s.example:8443 refused" % HOSTWORD,
            "not sent: POST 203.0.113.5:8080 failed",
            "not sent: ssl: certificate is not valid for 'hooks.%s.example'" % HOSTWORD]
        self.events(*([alert_line("[%s box] deploy failed" % OWNER, r, backend="smtp") for r in builtin] + [
            alert_line("[%s box] deploy failed" % OWNER, "not sent: HTTPSConnectionPool(host='hooks.%s.example', "
                       "port=443): Max retries exceeded (Caused by NameResolutionError(\"<x>: Failed to resolve "
                       "'hooks.%s.example' ([Errno 8] nodename nor servname provided)\"))" % (HOSTWORD, HOSTWORD),
                       backend=BACKEND),
            alert_line("[%s box] deploy failed" % OWNER, "not sent: no notify backend called %s (the alert is in %s)"
                       % (BACKEND, os.path.join(logs, "alerts.jsonl")), backend=BACKEND)]))
        plain = self.plain(prof)
        for s in ("glimtoad", "wobbish_helpers", OWNER + "-profile.json", "Crate) 2019"):
            self.assertIn(s, plain)
        rows, out, text = self.shared(prof, PLANTED + ("Quabble", "dusk", "Plonquets", "Sprocket", "Shelf",
                                                       "Taxes", "Invoice", "Crate", "2019", "Quill"))
        c = dict(rows)
        self.assertEqual(c["profile"], "profile ~/.config/hayfind/owner-profile.json")
        self.assertIn("root 2 of 2 (.../folder) isn't there", c["reader.file"])
        self.assertIn("a reader was refused: import_failed: ~/.config/hayfind/plugins/<path> failed to import: "
                      "SyntaxError: <text>", [m for cid, m in rows if cid == "readers"])
        self.assertEqual(sorted(self.results(out)["<prefix> deploy failed"]), sorted([
            "not sent: can't open ~/<path> now", "not sent: can't open ~/<path>", "not sent: can't read ~/<path>",
            "not sent: open ~/<path>%sthen" % TAB, "not sent: can't open <path>", "not sent: see <url>",
            "not sent: posted to <url> failed", "not sent: can't reach <host> right now",
            "not sent: connect to <host>:8443 refused", "not sent: POST <host>:8080 failed",
            "not sent: ssl: certificate is not valid for '<host>'",
            "not sent: <text>", "not sent: no notify backend called plugin-2 (the alert is in "
                                "~/.hayfind/logs/alerts.jsonl)"]))


class TestOsErrorNames(RouteCase):
    """Python's OS error about a plug-in names what it ran or opened as the plug-in asked for it: a bare program a
    probe runs, a relative file an import opens, a relative path with a folder and spaces, a rename's two names. In a
    reader's row, the readers row, a plug-in backend's alert result and smtp's, each name is <path> and the OS's
    words stay."""

    def test_none_of_it_survives(self):
        w = self.w
        plugins = w.at(FOLDER + " plugins")
        self.plug_in(plugins, "plimbo_reader.py", DOES % ("subprocess.run(['krindlecli', '--status'], "
                                                          "capture_output=True)", "plimbo"))
        self.plug_in(plugins, "quennick_reader.py", DOES % ("open(%r)" % (FOLDER + " Box/wobbish.db"), "quennick"))
        self.plug_in(plugins, "tavrosh_reader.py", DOES % ("os.rename('krindle a', 'krindle b')", "tavrosh"))
        prof = self.ready(w.at("profile.json"), plugin_paths=[plugins])
        self.plug_in(plugins, "zibbit_reader.py", "open('glimtoad_notes.txt')\n")    # setup refuses it: after
        self.events(
            alert_line("hayfind: deploy failed", "not sent: " + os_error(FileNotFoundError, 2, "krindle-cli"),
                       backend=BACKEND),
            alert_line("hayfind: deploy failed", "not sent: " + os_error(FileNotFoundError, 2, "glimtoad.cfg"),
                       backend="smtp"))
        plain = self.plain(prof)
        for s in ("'krindlecli'", "'%s Box/wobbish.db'" % FOLDER, "'krindle a' -> 'krindle b'",
                  "'glimtoad_notes.txt'"):
            self.assertIn(s, plain)                                  # each route is there to be cleaned
        rows, out, text = self.shared(prof, PLANTED + ("plimbo", "quennick", "tavrosh", "zibbit", "Box"))
        got = sorted(m for cid, m in rows if cid.startswith("reader.plugin-"))
        self.assertEqual(got, sorted([
            "error: FileNotFoundError: [Errno 2] %s: '<path>' (needs no permission)" % NOENT,
            "error: FileNotFoundError: [Errno 2] %s: '<path>' (needs no permission)" % NOENT,
            "error: FileNotFoundError: [Errno 2] %s: '<path>' -> '<path>' (needs no permission)" % NOENT]))
        self.assertIn(("readers", "a reader was refused: import_failed: ~/<path> failed to import: FileNotFoundError: "
                                  "[Errno 2] %s: '<path>'" % NOENT), rows)
        self.assertEqual(set(self.results(out)["hayfind: deploy failed"]),
                         {"not sent: FileNotFoundError: [Errno 2] %s: '<path>'" % NOENT})
        self.assertIn("warn readers: a reader was refused: import_failed: ~/<path> failed to import: "
                      "FileNotFoundError: [Errno 2] %s: '<path>'" % NOENT, text.splitlines())


class TestGpuLockRow(RouteCase):
    """The gpu_lock row with gpu.lock_dir unset names the state folder's run/ in brackets after the folder doctor
    knows: --share keeps every word of doctor's, at each of the row's levels, and only the home folder is ~."""

    def test_doctors_own_words_stay(self):
        w = self.w
        prof = self.ready(w.at("profile.json"))
        run = os.path.join(w.state, "run")
        levels = []
        for prepare in (lambda: os.makedirs(run, 0o700, exist_ok=True), lambda: shutil.rmtree(run),
                        lambda: open(run, "w").close()):
            prepare()
            rc, out = w.json(HAYFIND_PROFILE=prof)
            want = [dict(c) for c in out["checks"] if c["id"] == "gpu_lock"]
            self.assertEqual(len(want), 1, out["checks"])
            for k in ("message", "hint"):
                if k in want[0]:
                    want[0][k] = want[0][k].replace(w.home, "~")
            rows, shared, text = self.shared(prof)
            self.assertEqual([c for c in shared["checks"] if c["id"] == "gpu_lock"], want)
            self.assertIn("the GPU lock folder ~/.hayfind/run (the state folder's run/, as gpu.lock_dir is unset)",
                          want[0]["message"])
            self.assertIn("%-4s %s: %s" % (want[0]["level"], "gpu_lock", want[0]["message"]), text.splitlines())
            levels.append(want[0]["level"])
        self.assertEqual(levels[0], "ok")
        self.assertNotIn("ok", levels[1:])


class TestPathsDoctorKnows(RouteCase):
    """Paths doctor prints from the profile whose last part holds `, ` or `; `: the GPU lock folder and its parent,
    gone; a plug-in folder, gone; a tool, there. doctor knows each, so each is found whole and none of its words
    survive (a gone path in free text can't be told from the words after it; these are doctor's own)."""

    def test_none_of_it_survives(self):
        w = self.w
        lock = w.at("Quill, %s locks" % FOLDER, "run")
        plugins = w.at("Quill, %s plugins" % FOLDER)
        tool = w.at("Quill; %s bin" % FOLDER, "gitleaks")
        os.makedirs(plugins)
        os.makedirs(os.path.dirname(tool))
        write_exec(tool, "#!/bin/sh\nexit 0\n")
        data = dict(tools(gitleaks=tool), gpu={"lock_dir": lock}, plugin_paths=[plugins])
        prof = self.ready(w.at("profile.json"), **data)
        for d in (os.path.dirname(lock), plugins):
            shutil.rmtree(d)
        plain = self.plain(prof)
        for s in ("Quill, %s locks" % FOLDER, "Quill, %s plugins" % FOLDER, "Quill; %s bin" % FOLDER):
            self.assertIn(s, plain)
        rows, out, text = self.shared(prof, PLANTED + ("Quill", "locks"))
        c = dict(rows)
        self.assertEqual(c["gpu_lock"], "the GPU lock folder ~/<path> (the profile's gpu.lock_dir) doesn't exist, nor "
                                        "does ~/<path>, so every search by meaning fails and the index job can't "
                                        "embed")
        self.assertEqual(c["tool.gitleaks"], "~/<path>")
        self.assertEqual(c["deny_lists"], "the deny-lists can't be put together, so collect refuses to start: the "
                                          "plug-in folder ~/<path> can't be listed (%s): refusing to run without its "
                                          "deny-list extras" % NOENT)
        self.assertIn(("readers", "a reader was refused: import_failed: plug-in folder ~/<path> can't be listed: "
                                  "[Errno 2] %s: '~/<path>'" % NOENT), rows)


class SharerCase(unittest.TestCase):
    """The cleaner in this process, with no profile and the names it is told."""

    def setUp(self):
        from hayfind import doctor
        self.doctor = doctor
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="hf-sr-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, self.root, True)
        self.home = os.path.join(self.root, "q m")
        self.state = os.path.join(self.root, "st ate")
        os.makedirs(self.home)
        self.env = {"HOME": self.home, "HAYFIND_HOME": self.state, "HAYFIND_PROFILE": os.path.join(self.root, "p.json")}
        with open(self.env["HAYFIND_PROFILE"], "w") as f:      # a profile doctor reads by itself, naming nothing
            f.write("{}")
        self.sh = doctor.Sharer(self.env, None)
        self.assertEqual(self.sh.plugin(READER), "plugin-1")

    def clean(self, fn, raw, want, planted=PLANTED):
        with self.subTest(raw=raw):
            got = fn(raw)
            self.assertEqual(got, want)
            for s in planted + (self.home, self.root):
                self.assertNotIn(s.lower(), got.lower())

    def row(self, cid, raw, want):
        self.clean(lambda m: self.sh.row({"level": "warn", "id": cid, "message": m})["message"], raw, want)


class TestPunctuationAndSpaces(SharerCase):
    def test_a_path_holding_brackets_commas_or_semicolons(self):
        h = self.home
        there = os.path.join(h, "Taxes (%s)" % FOLDER)
        os.makedirs(there)
        with open(os.path.join(there, "notes.txt"), "w") as f:
            f.write("")
        for raw, want in (
                ("can't open %s/notes.txt now" % there, "can't open ~/<path> now"),
                ("can't open %s/Taxes (%s Old)/notes.txt now" % (h, FOLDER), "can't open ~/<path>"),
                ("can't open %s/Quill(%s)/notes.txt" % (h, FOLDER), "can't open ~/<path>"),
                ("can't open %s/Documents/Invoice %s (1).pdf" % (h, FOLDER), "can't open ~/<path>"),
                ("can't open /Volumes/Quill, %s/notes.txt now" % FOLDER, "can't open <path>"),
                ("can't open /Volumes/Quill;%s/x.txt" % FOLDER, "can't open <path>"),
                ("can't open %s/Quill [%s]/x.txt" % (h, FOLDER), "can't open ~/<path>"),
                ("can't open %s/Quill {%s}/x.txt" % (h, FOLDER), "can't open ~/<path>"),
                ("(see %s/Quill/x.txt)" % h, "(see ~/<path>)"),
                ("paths %s/a, %s/b; and [%s/c]" % (h, h, h), "paths ~/<path>, ~/<path>; and [~/<path>]"),
                ("(the alert is in %s/.hayfind/logs/alerts.jsonl)" % h,
                 "(the alert is in ~/.hayfind/logs/alerts.jsonl)"),
                ("  A protected source (~/Documents, ~/Desktop, ~/Downloads, iCloud Drive, Notes, Reminders) reads as",
                 "  A protected source (~/Documents, ~/Desktop, ~/Downloads, iCloud Drive, Notes, Reminders) reads as"),
                ("  To index those places, grant it to /bin/bash, the program launchd starts the index job with:",
                 "  To index those places, grant it to /bin/bash, the program launchd starts the index job with:")):
            self.clean(self.sh.text, raw, want, PLANTED + ("Quill", "Taxes", "Invoice"))

    def test_other_spaces_and_a_file_url(self):
        for raw, want in (
                ("can't open /Volumes/Quill  %s right now" % FOLDER, "can't open <path>"),
                ("can't open /Volumes/Quill%s%s right now" % (NBSP, FOLDER), "can't open <path>"),
                ("can't open /Volumes/Quill%s%s/x.txt: gone" % (NBSP, FOLDER), "can't open <path>: gone"),
                ("see file://%s/Documents/x.txt" % self.home, "see <url>"),
                ("see file://%s/Documents/x.txt, then" % self.home, "see <url>, then")):
            self.clean(self.sh.text, raw, want, PLANTED + ("Quill",))


class TestHosts(SharerCase):
    def test_hosts_outside_a_url(self):
        H = "hooks.%s.example" % HOSTWORD
        for raw, want in (
                ("HTTPSConnectionPool(host='%s', port=443): Max retries exceeded (Caused by NameResolutionError(\"<x>: "
                 "Failed to resolve '%s' ([Errno 8] nodename nor servname provided)\"))" % (H, H),
                 "HTTPSConnectionPool(host='<host>', port=443): Max retries exceeded (Caused by "
                 "NameResolutionError(\"<x>: Failed to resolve '<host>' ([Errno 8] nodename nor servname "
                 "provided)\"))"),
                ("Connection to %s timed out." % H, "Connection to <host> timed out."),
                ("certificate is not valid for '%s'" % H, "certificate is not valid for '<host>'"),
                ("can't reach ntfy.%s.example right now" % HOSTWORD, "can't reach <host> right now"),
                ("connect to relay.%s.example:8443 refused" % HOSTWORD, "connect to <host>:8443 refused"),
                ("POST 203.0.113.5:8080 failed", "POST <host>:8080 failed"),
                ("from 203.0.113.5.", "from <host>.")):
            self.clean(self.sh.text, raw, want)

    def test_doctors_own_dotted_names_stay(self):
        for raw in ("my.prefix.index installed and loaded", "io.github.razorii.hayfind.index isn't installed",
                    "deploy.sh is stuck in iCloud", "a gpu.lock this account can't open", "the profile's gpu.lock_dir",
                    "notify.smtp.host must be set", "rows in its write-ahead log (index.db-wal)",
                    "name it in the profile's tools.gitleaks", "python3.14/site-packages",
                    "gitleaks 8.30.1, the version",
                    "e.g. this", "readers.convo.skip_projects must be a list", "macOS 27.2 on Apple silicon"):
            self.clean(self.sh.text, raw, raw)

    def test_the_smtp_server_and_a_plug_ins_names(self):
        sh = self.sh
        sh.exact["mx.%s.example" % HOSTWORD] = self.doctor.SHARE_HOST
        self.clean(sh.text, "refused by mx.%s.example:587." % HOSTWORD, "refused by <host>:587.")


class TestRows(SharerCase):
    """The rows whose texts come from a plug-in or from Python's error about one, each in the form doctor prints."""

    def test_refusals(self):
        p = os.path.join(self.root, FOLDER + " plugins", "krindle_reader.py")
        o = "plugin:" + p
        for raw, want in (
                ("a reader was refused: import_failed: %s failed to import: SyntaxError: invalid syntax "
                 "(krindle_reader.py, line 1)" % p, "a reader was refused: import_failed: <path> failed to import: "
                                                    "SyntaxError: <text>"),
                ("a reader was refused: import_failed: %s failed to import: PattlequinError: %s" % (p, FOLDER),
                 "a reader was refused: import_failed: <path> failed to import: <text>"),
                ("a reader was refused: import_failed: %s failed to import: OSError: [Errno 2] No such file or "
                 "directory: '%s/%s/x'" % (p, self.home, FOLDER), "a reader was refused: import_failed: <path> failed "
                                                                  "to import: OSError: [Errno 2] No such file or "
                                                                  "directory: '~/<path>'"),
                ("a reader was refused: import_failed: %s failed to import: OSError: [Errno 2] %s gone" % (p, FOLDER),
                 "a reader was refused: import_failed: <path> failed to import: OSError: <text>"),
                ("a reader was refused: import_failed: plug-in folder %s can't be listed: [Errno 13] Permission "
                 "denied: '%s'" % (os.path.dirname(p), os.path.dirname(p)),
                 "a reader was refused: import_failed: plug-in folder <path> can't be listed: [Errno 13] Permission "
                 "denied: '<path>'"),
                ("a reader was refused: import_failed: entry point entry_point:krindle-dist:glimtoad failed to load: "
                 "ImportError: cannot import name 'wobbish'",
                 "a reader was refused: import_failed: entry point entry_point:<value>:<value> failed to load: "
                 "ImportError: <text>"),
                ("a reader was refused: import_failed: built-in reader hayfind.readers.files failed to import: "
                 "ImportError: cannot import name 'x'", "a reader was refused: import_failed: built-in reader "
                                                        "hayfind.readers.files failed to import: ImportError: <text>"),
                ("a reader was refused: bad_spec: hayfind_plugin_0123abcd_krindle (copy) declares both READER and "
                 "READERS", "a reader was refused: bad_spec: <path> declares both READER and READERS"),
                ("a reader was refused: bad_spec: hayfind_plugin_0123abcd_krindle.READERS must be a list or tuple",
                 "a reader was refused: bad_spec: <path>.READERS must be a list or tuple"),
                ("a reader was refused: bad_spec: %s: not a ReaderSpec (PattlequinSpec)" % o,
                 "a reader was refused: bad_spec: plugin:<path>: not a ReaderSpec (<text>)"),
                ("a reader was refused: bad_spec: %s: not a ReaderSpec (dict)" % o,
                 "a reader was refused: bad_spec: plugin:<path>: not a ReaderSpec (dict)"),
                ("a reader was refused: bad_spec: %s: not a ReaderSpec (function)" % o,
                 "a reader was refused: bad_spec: plugin:<path>: not a ReaderSpec (function)"),
                ("a reader was refused: bad_spec: reader '%s' from %s: alias 'Glimtoad-X' doesn't match "
                 "^[a-z][a-z0-9_]{1,23}$; result_from_extra names keys outside extra_keys: quabble, krindle"
                 % (READER, o), "a reader was refused: bad_spec: reader 'plugin-1' from plugin:<path>: alias "
                                "'<value>' doesn't match ^[a-z][a-z0-9_]{1,23}$; result_from_extra names keys "
                                "outside extra_keys: <value>, <value>"),
                ("a reader was refused: collision: reader '%s' from %s uses 'notes', which reader 'notes' from "
                 "builtin:hayfind.readers.apple already has" % (READER, o),
                 "a reader was refused: collision: reader 'plugin-1' from plugin:<path> uses 'notes', which reader "
                 "'notes' from builtin:hayfind.readers.apple already has"),
                ("a reader was refused: collision: reader '%s' from %s uses result_field 'quabble', which reader "
                 "'glimtoad' from %s already has" % (READER, o, o),
                 "a reader was refused: collision: reader 'plugin-1' from plugin:<path> uses result_field '<value>', "
                 "which reader '<value>' from plugin:<path> already has"),
                ("a reader was refused: unknown_api: reader '%s' from %s wants api 9; this core knows (1,)"
                 % (READER, o),
                 "a reader was refused: unknown_api: reader 'plugin-1' from plugin:<path> wants api 9; this core knows "
                 "(1,)"),
                ("a reader was refused: bad_spec: reader '%s' from %s is in an `after` cycle among: %s, glimtoad"
                 % (READER, o, READER), "a reader was refused: bad_spec: reader 'plugin-1' from plugin:<path> is in an "
                                        "`after` cycle among: plugin-1, <value>"),
                ("a reader was refused: bad_spec: the %s way" % FOLDER, "a reader was refused: bad_spec: <text>"),
                ("a reader was refused: %s" % FOLDER, "a reader was refused: <text>"),
                ("the readers couldn't be loaded: RuntimeError: the %s vault" % FOLDER,
                 "the readers couldn't be loaded: RuntimeError: <text>"),
                ("the readers couldn't be loaded: TypeError: plugin_paths must be a list of folders, not one str",
                 "the readers couldn't be loaded: TypeError: plugin_paths must be a list of folders, not one str")):
            self.row("readers", raw, want)

    def test_deny_lists(self):
        p = os.path.join(self.root, FOLDER + " plugins", "ledger (krindle).py")
        head = "the deny-lists can't be put together, so collect refuses to start: "
        for raw, want in (
                ("the plug-in %s can't be read for deny-list extras: invalid syntax (ledger (krindle).py, line 1)" % p,
                 "the plug-in <path> can't be read for deny-list extras: <text>"),
                ("the plug-in %s can't be read for deny-list extras: [Errno 13] Permission denied: '%s'" % (p, p),
                 "the plug-in <path> can't be read for deny-list extras: [Errno 13] Permission denied: '<path>'"),
                ("the plug-in folder %s can't be listed (No such file or directory): refusing to run without its "
                 "deny-list extras" % os.path.dirname(p), "the plug-in folder <path> can't be listed (No such file or "
                                                          "directory): refusing to run without its deny-list extras"),
                ("the plug-in folder %s can't be listed (the %s way): refusing to run without its deny-list extras"
                 % (os.path.dirname(p), FOLDER), "the plug-in folder <path> can't be listed (<text>): refusing to run "
                                                 "without its deny-list extras"),
                ("%s: DENYLIST_EXTRA may add only to %s, not 'quabble'" % (p, LISTS),
                 "<path>: DENYLIST_EXTRA may add only to %s, not '<value>'" % LISTS),
                ("%s: DENYLIST_EXTRA['CREDENTIAL_PATHS'] entry 'krindle' must start with / or ~/ (a relative path "
                 "names no place)" % p, "<path>: DENYLIST_EXTRA['CREDENTIAL_PATHS'] entry '<value>' must start with / "
                                        "or ~/ (a relative path names no place)"),
                ("%s: DENYLIST_EXTRA['CREDENTIAL_PATHS'] entry '/.vol/1/2/krindle' begins with a prefix of macOS's own: "
                 "write the place's usual path" % p, "<path>: DENYLIST_EXTRA['CREDENTIAL_PATHS'] entry '<value>' begins "
                                                     "with a prefix of macOS's own: write the place's usual path"),
                ("%s: DENYLIST_EXTRA must be a dict" % p, "<path>: DENYLIST_EXTRA must be a dict"),
                ("the %s way" % FOLDER, "<text>")):
            self.row("deny_lists", head + raw, head + want)

    def test_a_plug_in_readers_own_words(self):
        for raw, want in (
                ("stale since the %s move (needs no permission)" % FOLDER, "<text> (needs no permission)"),
                ("error: RuntimeError: the %s vault (needs no permission)" % FOLDER,
                 "error: RuntimeError: <text> (needs no permission)"),
                ("error: PattlequinError: x (needs no permission)", "error: <text> (needs no permission)"),
                ("error: KeyError: '%s' (needs full_disk_access)" % FOLDER, "error: KeyError: <text> (needs "
                                                                            "full_disk_access)"),
                ("ok from this process (needs no permission)", "ok from this process (needs no permission)"),
                ("nothing there to read (needs no permission)", "nothing there to read (needs no permission)"),
                ("denied from this process (needs full_disk_access)", "denied from this process (needs "
                                                                      "full_disk_access)"),
                ("no probe (needs no permission)", "no probe (needs no permission)"),
                ("evicted (needs no permission)", "evicted (needs no permission)"),
                ("off in the profile (needs no permission)", "off in the profile (needs no permission)"),
                ("switched on in the profile, but no installed reader serves it",
                 "switched on in the profile, but no installed reader serves it"),
                ("not probed: the deny-lists can't be put together, so collect reads nothing (see deny_lists) (needs "
                 "no permission)", "not probed: the deny-lists can't be put together, so collect reads nothing (see "
                                   "deny_lists) (needs no permission)"),
                ("none of your folders is there, so every collect fails until it is fixed "
                 "(needs no permission)", "none of your folders is there, so every collect "
                                          "fails until it is fixed (needs no permission)"),
                ("%s is gone, so every collect fails until it is fixed (needs no permission)" % FOLDER,
                 "<text> (needs no permission)")):
            self.row("reader." + READER, raw, want)
        self.row("reader.files", "error: KeyError: '%s' (needs no permission)" % FOLDER,
                 "error: KeyError: <text> (needs no permission)")

    def test_alert_results(self):
        sh = self.sh
        for raw, backend, want in (
                ("sent", READER, "sent"), ("dry run", None, "dry run"), ("debounced", READER, "debounced"),
                ("not sent: the %s backend answered 'nope'" % READER, READER,
                 "not sent: the plugin-1 backend answered <text>"),
                ("not sent: HTTPError: 403 (%s)" % FOLDER, READER, "not sent: HTTPError: <text>"),
                ("not sent: PattlequinError: 403", READER, "not sent: <text>"),
                ("not sent: the %s channel is muted" % FOLDER, READER, "not sent: <text>"),
                ("not sent", READER, "not sent"),
                ("dry run of %s" % FOLDER, READER, "dry run: <text>"),
                ("not sent: no notify backend called glimtoad (the alert is in %s/.hayfind/logs/alerts.jsonl)"
                 % self.home, "glimtoad", "not sent: no notify backend called plugin-2 (the alert is in "
                                          "~/.hayfind/logs/alerts.jsonl)"),
                ("not sent: nope (the alert is in the %s channel)" % FOLDER, READER, "not sent: <text>"),
                ("not sent: no notify backend called %s; the %s way (the alert is in %s/x.jsonl)"
                 % (READER, FOLDER, self.state), READER, "not sent: no notify backend called plugin-1; <text> (the "
                                                         "alert is in <path>/<path>)"),
                ("not sent: the %s went (the alert is in /x)" % FOLDER, None,
                 "not sent: <text> (the alert is in <path>)"),
                ("not sent: SMTPAuthenticationError: (535, b'%s@x.example refused')" % OWNER, "smtp",
                 "not sent: SMTPAuthenticationError: (535, b'<address> refused')"),
                ("not sent: the notification failed (exit 1); the alert is in %s/.hayfind/alerts/a.txt" % self.home,
                 "macos", "not sent: the notification failed (exit 1); the alert is in ~/.hayfind/alerts/<path>")):
            self.clean(lambda r: sh.result(r, backend), raw, want)
        blind = self.doctor.Sharer(dict(self.env, HAYFIND_PROFILE=os.path.join(self.root, "gone.json")), None)
        self.assertTrue(blind.blind)                             # no profile at all: smtp's words are <text> too
        self.clean(lambda r: blind.result(r, "smtp"), "not sent: SMTPAuthenticationError: (535, b'%s refused')"
                   % OWNER, "not sent: SMTPAuthenticationError: <text>")
        self.clean(lambda r: blind.result(r, "smtp"), "not sent: OSError: [Errno 65] No route to host",
                   "not sent: OSError: [Errno 65] No route to host")


class TestLiteralTime(SharerCase):
    def test_a_quote_before_a_run_of_backslashes_takes_linear_time(self):
        bs = chr(92)
        for n in (40, 400, 4000):
            with self.subTest(n=n):
                t = time.monotonic()
                self.doctor._LITERAL_RE.search("'" + bs * n + "x")
                self.sh.row({"level": "fail", "id": "profile", "message": "bad: '" + bs * n + "x"})
                self.assertLess(time.monotonic() - t, 1.0)


class TestOsErrorNamesHere(SharerCase):
    """An OS error's names in each form Python prints them, in each row and result that keeps an OS error's words,
    and in free text: a name that isn't absolute is <path>, an absolute one is cleaned as a path, a name that isn't
    a str (bytes) or an error with words after its name is <path> in place of all its names."""

    def test_rows(self):
        h = self.home
        p = os.path.join(self.root, FOLDER + " plugins", "krindle_reader.py")
        head = "the deny-lists can't be put together, so collect refuses to start: "
        need = " (needs no permission)"
        reader = "reader." + READER
        for cid, raw, want in (
                (reader, "error: " + os_error(FileNotFoundError, 2, "krindlecli") + need,
                 "error: FileNotFoundError: [Errno 2] %s: '<path>'%s" % (NOENT, need)),
                (reader, "error: " + os_error(PermissionError, 13, FOLDER + " Box/x.db") + need,
                 "error: PermissionError: [Errno 13] %s: '<path>'%s" % (ACCES, need)),
                (reader, "error: " + os_error(FileNotFoundError, 2, "./glimtoad.json") + need,
                 "error: FileNotFoundError: [Errno 2] %s: '<path>'%s" % (NOENT, need)),
                (reader, "error: " + os_error(FileNotFoundError, 2, FOLDER + "'s notes") + need,
                 "error: FileNotFoundError: [Errno 2] %s: \"<path>\"%s" % (NOENT, need)),
                (reader, "error: " + os_error(OSError, 18, "krindle a", "%s/%s/b" % (h, FOLDER)) + need,
                 "error: OSError: [Errno 18] %s: '<path>' -> '~/<path>'%s" % (XDEV, need)),
                (reader, "error: " + os_error(FileNotFoundError, 2, b"krindle.bin") + need,
                 "error: FileNotFoundError: [Errno 2] %s: <path>%s" % (NOENT, need)),
                (reader, "error: " + os_error(FileNotFoundError, 2, "a") + " for " + FOLDER + need,
                 "error: FileNotFoundError: [Errno 2] %s: <path>%s" % (NOENT, need)),
                (reader, "error: FileNotFoundError: [Errno 2] %s%s" % (NOENT, need),
                 "error: FileNotFoundError: [Errno 2] %s%s" % (NOENT, need)),
                ("readers", "a reader was refused: import_failed: %s failed to import: %s"
                 % (p, os_error(FileNotFoundError, 2, "glimtoad_notes.txt")),
                 "a reader was refused: import_failed: <path> failed to import: FileNotFoundError: [Errno 2] %s: "
                 "'<path>'" % NOENT),
                ("readers", "the readers couldn't be loaded: " + os_error(FileNotFoundError, 2, "krindle.cfg"),
                 "the readers couldn't be loaded: FileNotFoundError: [Errno 2] %s: '<path>'" % NOENT),
                ("deny_lists", head + "the plug-in %s can't be read for deny-list extras: [Errno 13] %s: 'krindle.py'"
                 % (p, ACCES), head + "the plug-in <path> can't be read for deny-list extras: [Errno 13] %s: '<path>'"
                 % ACCES)):
            self.row(cid, raw, want)

    def test_alert_results(self):
        sh = self.sh
        missing = "not sent: " + os_error(FileNotFoundError, 2, "krindle-cli")
        cleaned = "not sent: FileNotFoundError: [Errno 2] %s: '<path>'" % NOENT
        for raw, backend, want in (
                (missing, BACKEND, cleaned), (missing, "smtp", cleaned), (missing, None, cleaned),
                ("not sent: no notify backend called %s; and the log failed: [Errno 28] %s: 'krindle.jsonl'"
                 % (READER, NOSPC), READER, "not sent: no notify backend called plugin-1; and the log failed: "
                                            "[Errno 28] %s: '<path>'" % NOSPC)):
            self.clean(lambda r: sh.result(r, backend), raw, want)
        blind = self.doctor.Sharer(dict(self.env, HAYFIND_PROFILE=os.path.join(self.root, "gone.json")), None)
        self.assertTrue(blind.blind)
        self.clean(lambda r: blind.result(r, "smtp"), missing, cleaned)

    def test_free_text(self):
        h = self.home
        for raw, want in (
                ("can't run it: [Errno 2] %s: 'krindlecli' (exit 1)" % NOENT,
                 "can't run it: [Errno 2] %s: '<path>' (exit 1)" % NOENT),
                ("[Errno 18] %s: '%s a' -> '%s/%s/b'" % (XDEV, FOLDER, h, FOLDER),
                 "[Errno 18] %s: '<path>' -> '~/<path>'" % XDEV),
                ("[Errno 13] %s: \"%s's notes\", then" % (ACCES, FOLDER), "[Errno 13] %s: \"<path>\", then" % ACCES),
                ("[Errno 2] %s: '%s/.hayfind/logs/alerts.jsonl'" % (NOENT, h),
                 "[Errno 2] %s: '~/.hayfind/logs/alerts.jsonl'" % NOENT)):
            self.clean(self.sh.text, raw, want)


class TestDoctorsOwnBrackets(SharerCase):
    """doctor's own words in brackets after a path it knows stay whole (the gpu_lock row, each of its texts), while a
    path with an opening bracket in it that nothing closes is still cleaned whole."""

    def test_the_gpu_lock_rows(self):
        h = self.home
        where = " (the state folder's run/, as gpu.lock_dir is unset)"
        stops = ", so every search by meaning fails and the index job can't embed"
        for folder, shown, parent in (("%s/.hayfind/run" % h, "~/.hayfind/run", "~/.hayfind"),
                                      ("%s/run" % self.state, "<path>/run", "<path>")):
            for tail in ("", " doesn't exist yet (the first model process makes it, 0700)",
                         " is there but isn't a folder" + stops, " doesn't exist, nor does %s" + stops,
                         " doesn't exist yet (the first model process makes it, 0700); the profile runs no model, so "
                         "nothing takes the lock"):
                raw = "the GPU lock folder " + folder + where + tail.replace("%s", os.path.dirname(folder))
                self.clean(self.sh.text, raw, "the GPU lock folder " + shown + where + tail.replace("%s", parent))

    def test_an_opening_bracket_nothing_closes(self):
        h = self.home
        for raw, want in (("can't open %s/Quill (%s/notes.txt now" % (h, FOLDER), "can't open ~/<path>"),
                          ("can't open /Volumes/Quill [%s/x.txt" % FOLDER, "can't open <path>")):
            self.clean(self.sh.text, raw, want, PLANTED + ("Quill",))


if __name__ == "__main__":
    unittest.main()
