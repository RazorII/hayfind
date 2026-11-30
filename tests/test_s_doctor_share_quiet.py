"""test_s_doctor_share_quiet.py: nothing a plug-in writes reaches `hayfind doctor --share`, on the system Python (3.9).

    scripts/run-tests.sh test_s_doctor_share_quiet

--share's checks import, parse, register and probe every plug-in in the profile's folders, and a plug-in can write
while they do: at import, in a reader's probe, from a hook's or a notify backend's own code, in the text of an
exception, as a warning, from a thread or a program it starts, or later, from a thread it leaves running, an atexit
handler or an object's __del__ at exit. Python itself writes about one too (3.12 and later warn about an invalid
escape in a plug-in's source, naming its file and quoting the line). One world plants a marker in every one of
those places, and --share's text and JSON must hold none of it, on stdout or stderr, with valid JSON, the same exit
code as without --share and only a count of what was left out. Without --share the same marker is there, so each
route is real. A probe that exits (SystemExit) keeps the rows before it and adds a failing one. The drain itself is
checked in a child: what is written to file descriptors 1 and 2 while it runs is counted, never kept, and the
streams come back afterwards unless it seals them.

The cleaner's edges the same audit found, in this process (TestTheCleanersEdges): in a built-in backend's result,
a host of two parts whose last is a top-level domain and a file extension too (x.app, x.sh, x.zip) is <host>, and
an unquoted path takes the words after it to the end of their sentence when it isn't a file there on disk, past a
folder doctor knows, a comma, a bracket, a double quote, a < or > or a backtick; doctor's own texts keep their
words. A refused reader's result_from_extra keys holding "; " are <value> up to the next problem the registry words
itself, and a probe's answer is doctor's roots sentence only in the forms doctor makes it.

The doctor runs are subprocesses on this interpreter with a temp HOME and temp state (test_s_doctor_share's
world). The names are invented. test_v_doctor_share_quiet runs the same tests on the venv's Python. stdlib only.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest

from _harness import SRC, require_temp_home   # noqa: E402

require_temp_home("test_s_doctor_share_quiet")

from test_s_doctor import tools              # noqa: E402
from test_s_doctor_share import World, alert_line  # noqa: E402
import test_s_doctor_share_routes as _routes  # noqa: E402  (its in-process cleaner case only)

MARK = "zorblatt"                            # what every planted write says
FOLDER = "Pellow plugins"                    # the owner's plug-in folder
READERS = ("plinket", "plonket", "plunket", "plenket")
BACKEND = "plinkmail"
# Words no shared report may hold, in any letter case: the marker, the plug-ins' names and files, the folder.
PLANTED = (MARK, BACKEND, "plinkhook", "pellow", "aa_loud", "bb_readers", "cc_hooks", "dd_backend", "ee_broken",
           "invalid escape") + READERS
BS = chr(92)                                 # a backslash, for the escape Python 3.12 and later warn about
SAY = '''
def say(where):
    line = "%s " + where
    print(line)
    print(line, file=sys.stderr)
    sys.stdout.flush()
    os.write(1, (line + " fd1\\n").encode())
    os.write(2, (line + " fd2\\n").encode())
    sys.__stdout__.write(line + " dunder\\n")
    sys.__stderr__.write(line + " dunder\\n")
    warnings.warn(line + " warned")
    logging.getLogger("loud").warning(line + " logged")
    subprocess.run(["/bin/echo", line + " child"])
    subprocess.run(["/bin/sh", "-c", 'echo "$0 child2" >&2', line])
    t = threading.Thread(target=print, args=(line + " thread",))
    t.start()
    t.join()
''' % MARK
HEAD = '''import atexit
import logging
import os
import subprocess
import sys
import threading
import time
import warnings
'''
# At import: every way to write, an invalid escape in its source, a thread and a program left running, an atexit
# handler, an object whose __del__ writes at exit, and a module __getattr__ that writes whenever a loader asks it for
# a name it lacks (READER, NOTIFY_BACKEND, STATUS_HOOK, ...).
LOUD = HEAD + SAY + '''
PATTERN = "%s%sd+"
say("import")


def _drip():
    while True:
        os.write(1, b"%s drip\\n")
        time.sleep(0.02)


threading.Thread(target=_drip, daemon=True).start()
subprocess.Popen(["/bin/sh", "-c", 'sleep 0.3; echo "$0 late child"', "%s"])
atexit.register(print, "%s atexit")
atexit.register(os.write, 1, b"%s atexit fd1\\n")


class Late(object):
    def __del__(self):
        os.write(1, b"%s del\\n")
        print("%s del")


KEEP = Late()


def __getattr__(name):
    print("%s getattr " + name)
    os.write(2, ("%s getattr " + name + "\\n").encode())
    raise AttributeError(name)
''' % ((MARK, BS) + (MARK,) * 8)
# Readers whose probes write every way and answer ok, raise, or answer with a str whose own __str__ writes.
LOUD_READERS = HEAD + "from hayfind.registry import ReaderSpec\n" + SAY + '''

class Loud(str):
    def __str__(self):
        print("%s str")
        return "%s str"


def scan(ctx):
    return iter(())


def probe_says(source, fresh=False, stats=None):
    say("probe " + source)
    return "ok"


def probe_raises(source, fresh=False, stats=None):
    say("raise " + source)
    raise ValueError("%s raised by " + source)


def probe_loud_str(source, fresh=False, stats=None):
    return Loud("%s answer")


def probe_warns(source, fresh=False, stats=None):
    warnings.warn("%s warning from " + source, RuntimeWarning)
    return "missing"


say("readers import")
READERS = [ReaderSpec(name=%r, scan=scan, probe=probe_says), ReaderSpec(name=%r, scan=scan, probe=probe_raises),
           ReaderSpec(name=%r, scan=scan, probe=probe_loud_str), ReaderSpec(name=%r, scan=scan, probe=probe_warns)]
''' % ((MARK,) * 5 + READERS)
# A status and a setup hook, each of whose functions writes; the module writes as it is imported.
HOOKS = HEAD + "from hayfind.hooks import SetupHook, StatusHook\n" + SAY + '''

def gather(scan):
    say("gather")
    return {}


def render(st):
    say("render")
    return []


def before_load(kinds, state, env):
    say("before_load")


def job(kind, job, state, env):
    say("job")


say("hooks import")
STATUS_HOOK = StatusHook(name="plinkhook", gather=gather, render=render)
SETUP_HOOK = SetupHook(name="plinkhook", before_load=before_load, job=job)
'''
# A notify backend whose every attribute writes when it is read.
BACKEND_PLUGIN = HEAD + SAY + '''

class Backend(object):
    api = 1

    @property
    def name(self):
        say("backend name")
        return %r

    @property
    def subject_prefix(self):
        say("backend prefix")
        return "[plink post] "

    def send(self, *args):
        say("send")
        return "sent"


NOTIFY_BACKEND = Backend()
''' % BACKEND
# A plug-in that writes, then raises with the marker in its error's text.
BROKEN = HEAD + SAY + '''
say("broken import")
raise RuntimeError("%s import error")
''' % MARK
# A reader whose probe exits: the checks stop there.
EXITS = '''import sys
from hayfind.registry import ReaderSpec


def scan(ctx):
    return iter(())


def probe(source, fresh=False, stats=None):
    print("%s exit")
    sys.exit("%s exit code")


READER = ReaderSpec(name="plonkexit", scan=scan, probe=probe)
''' % (MARK, MARK)


class QuietCase(unittest.TestCase):
    def setUp(self):
        self.w = World(self)
        self.plugins = self.w.at(FOLDER)
        os.makedirs(self.plugins)                    # setup needs the folder; the plug-ins come after it

    def ready(self, **profile):
        data = tools()
        data.update({"contract": "profile", "contract_version": 1})
        data.update(profile)
        prof = self.w.at("profile.json")
        with open(prof, "w") as f:
            json.dump(data, f)
        r = self.w.setup("--no-deploy", HAYFIND_PROFILE=prof)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return prof

    def plug_in(self, name, text):
        os.makedirs(self.plugins, exist_ok=True)
        with open(os.path.join(self.plugins, name), "w") as f:
            f.write(text)

    def events(self, *lines):
        logs = os.path.join(self.w.state, "logs")
        os.makedirs(logs, exist_ok=True)
        with open(os.path.join(logs, "events-2026-11.jsonl"), "w", encoding="utf-8") as f:
            f.write("\n".join(lines) + "\n")

    def clean(self, label, text):
        """None of PLANTED (any letter case) and not the temp tree in `text`."""
        for s in (self.w.home, self.w.root, os.path.realpath(self.w.root)):
            self.assertNotIn(s, text, "%s holds the temp tree" % label)
        low = text.lower()
        for s in PLANTED:
            self.assertNotIn(s.lower(), low, "%s holds %r:\n%s" % (label, s, text))

    def share(self, prof):
        """--share as text and as JSON: (text run, JSON run, the JSON), each checked clean on stdout and stderr, with
        nothing at all on stderr and the whole of the JSON run's stdout one JSON value."""
        t = self.w.run("--share", HAYFIND_PROFILE=prof)
        j = self.w.run("--share", "--json", HAYFIND_PROFILE=prof)
        for label, r in (("text", t), ("json", j)):
            self.clean(label + " stdout", r.stdout)
            self.clean(label + " stderr", r.stderr)
            self.assertEqual(r.stderr, "", label)
        try:
            out = json.loads(j.stdout)
        except ValueError as e:
            raise AssertionError("--share --json printed no JSON (%s):\n%s" % (e, j.stdout[-3000:]))
        self.assertEqual(t.returncode, j.returncode)
        return t, j, out


class TestEveryPhase(QuietCase):
    """A marker written in every phase doctor touches: none of it survives, the JSON parses, a count says so."""

    def setUp(self):
        QuietCase.setUp(self)
        self.prof = self.ready(plugin_paths=[self.plugins], notify={"backend": BACKEND})
        self.plug_in("aa_loud.py", LOUD)
        self.plug_in("bb_readers.py", LOUD_READERS)
        self.plug_in("cc_hooks.py", HOOKS)
        self.plug_in("dd_backend.py", BACKEND_PLUGIN)
        self.plug_in("ee_broken.py", BROKEN)
        self.events(alert_line("[plink post] collect couldn't read plinket, file",
                               "not sent: the %s backend answered '%s refused'" % (BACKEND, MARK), backend=BACKEND),
                    alert_line("hayfind: deploy failed", "not sent: RuntimeError: %s" % MARK, backend=BACKEND))

    def test_each_route_is_there_without_share(self):
        r = self.w.run(HAYFIND_PROFILE=self.prof)
        j = self.w.run("--json", HAYFIND_PROFILE=self.prof)
        both = r.stdout + r.stderr
        for where in ("import", "readers import", "hooks import", "broken import", "probe plinket", "raise plonket",
                      "drip", "late child", "atexit", "getattr"):
            self.assertIn("%s %s" % (MARK, where), both, where)
        for where in ("fd1", "fd2", "dunder", "warned", "logged", "child", "child2", "thread"):
            self.assertIn("%s probe plinket %s" % (MARK, where), both, where)
        self.assertIn(MARK, j.stdout)
        with self.assertRaises(ValueError):                         # the plug-ins' lines break the plain JSON
            json.loads(j.stdout)
        if sys.version_info >= (3, 12):
            self.assertIn("invalid escape", both)                   # Python's own warning, naming the file
            self.assertIn("aa_loud.py", both)

    def test_none_of_it_reaches_share(self):
        plain = self.w.run(HAYFIND_PROFILE=self.prof)
        t, j, out = self.share(self.prof)
        self.assertEqual(t.returncode, plain.returncode)
        self.assertIs(out["share"], True)
        self.assertGreater(out["left_out_lines"], 0)
        self.assertIsInstance(out["left_out_lines"], int)
        lines = t.stdout.splitlines()
        verdict = [i for i, ln in enumerate(lines) if ln.startswith("doctor: ")]
        self.assertEqual(len(verdict), 1, t.stdout)
        self.assertRegex(lines[verdict[0] + 1], "\\Aleft out: [1-9][0-9]* line\\(s\\) printed while the checks ran "
                                                "\\(what a plug-in, a program it ran or Python about one prints is "
                                                "never shared\\)\\Z")  # before the alerts, so they still end it
        self.assertTrue(lines[verdict[0] + 2].startswith("alerts: "), t.stdout)
        self.assertTrue(t.stdout.endswith("\n") and not t.stdout.endswith("\n\n"))
        self.assertTrue(t.stdout.splitlines()[0].startswith("ok   platform: "), t.stdout[:200])
        rows = {(c["id"], c["message"]) for c in out["checks"]}
        got = sorted(m for cid, m in rows if cid.startswith("reader.plugin-"))
        self.assertEqual(got, sorted(["ok from this process (needs no permission)",
                                      "error: ValueError: <text> (needs no permission)",
                                      "<text> (needs no permission)", "nothing there to read (needs no permission)"]))
        self.assertIn(("readers", "a reader was refused: import_failed: ~/<path> failed to import: RuntimeError: "
                                  "<text>"), rows)
        results = {s["subject"]: sorted(r["result"] for r in s["results"]) for s in out["alerts"]["subjects"]}
        self.assertEqual(sorted(results), ["<prefix> collect couldn't read %s, file" % self.number("plinket", out),
                                           "hayfind: deploy failed"], results)
        self.assertEqual(results["hayfind: deploy failed"], ["not sent: RuntimeError: <text>"])
        self.assertEqual(list(results.values())[0] if "<prefix>" in list(results)[0] else
                         list(results.values())[1], ["not sent: the plugin-%d backend answered <text>"
                                                     % (len(READERS) + 1)])

    def number(self, reader, out):
        """The plugin-N --share gives `reader`: its place among READERS, in the registry's order (by name)."""
        ids = [c["id"] for c in out["checks"] if c["id"].startswith("reader.plugin-")]
        self.assertEqual(len(ids), len(READERS), ids)
        return "plugin-%d" % (sorted(READERS).index(reader) + 1)

    def test_the_rows_are_those_of_a_quiet_world(self):
        """The left-out lines change nothing else: the rows are the ones the same world gives with plug-ins that
        say nothing (the same files, with every write taken out)."""
        _, _, loud = self.share(self.prof)
        writes = ("print(", "os.write(", "warnings.warn(", "threading.Thread(target=_drip", "subprocess.Popen(",
                  "atexit.register(")
        for name in os.listdir(self.plugins):
            path = os.path.join(self.plugins, name)
            with open(path) as f:
                lines = f.read().splitlines()
            out = []
            for ln in lines:
                body = ln.lstrip()
                if body.startswith(writes):
                    ln = ln[:len(ln) - len(body)] + "pass  # " + body
                elif body.startswith("PATTERN = "):
                    ln = "PATTERN = None"
                elif body == "def say(where):":
                    ln = "def say(where):\n    return\n\n\ndef _say(where):"
                elif body == "def __getattr__(name):":
                    ln = "def _unused(name):"
                out.append(ln)
            with open(path, "w") as f:
                f.write("\n".join(out) + "\n")
        _, _, quiet = self.share(self.prof)
        self.assertEqual(quiet["left_out_lines"], 0)
        self.assertEqual(loud["checks"], quiet["checks"])
        self.assertEqual(loud["alerts"], quiet["alerts"])
        self.assertEqual(loud["ok"], quiet["ok"])


class TestAProbeThatExits(QuietCase):
    def test_the_rows_before_it_stay_and_one_fails(self):
        prof = self.ready(plugin_paths=[self.plugins])
        self.plug_in("ff_exits.py", EXITS)
        plain = self.w.run(HAYFIND_PROFILE=prof)
        self.assertIn(MARK + " exit code", plain.stdout + plain.stderr)   # without --share it stops doctor
        t, j, out = self.share(prof)
        self.assertEqual(t.returncode, 3)
        self.assertIs(out["ok"], False)
        ids = [c["id"] for c in out["checks"]]
        self.assertEqual(ids[0], "platform")
        self.assertEqual(out["checks"][-1], {
            "level": "fail", "id": "doctor", "message": "the checks stopped on SystemExit before they were done, so "
            "the rows above are all doctor found", "hint": "run `hayfind doctor` without --share to see where; read "
            "what it prints before you share any of it"})
        self.assertIn("fail doctor: the checks stopped on SystemExit before they were done, so the rows above are "
                      "all doctor found", t.stdout.splitlines())
        self.assertEqual(out["left_out_lines"], 1)


DRAIN = '''import os, sys
sys.path.insert(0, %r)
from hayfind import doctor
seal = sys.argv[1] == "seal"
with doctor._Drain(seal=seal) as d:
    print("inside one")
    sys.stdout.flush()
    sys.stderr.write("inside two\\n")
    os.write(1, b"inside three\\n")
    os.write(2, b"inside four\\n")
    os.system("/bin/echo inside five")
    os.write(1, b"inside six, with no line break")
    n = d.stop()
    print("after stop")
    d.write("counted %%d\\n" %% n)
print("after the drain")
sys.stderr.write("after the drain, stderr\\n")
'''


class TestTheDrain(QuietCase):
    """doctor._Drain in a child: lines written to 1 and 2 while it runs are counted and never kept; write() reaches
    the real stdout; afterwards the streams are back, or, sealed, stay on /dev/null."""

    def child(self, how):
        return subprocess.run([sys.executable, "-I", "-B", "-c", DRAIN % str(SRC), how], env=self.w.env(),
                              capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL, cwd=self.w.root)

    def test_restored(self):
        r = self.child("restore")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, "counted 6\nafter the drain\n")
        self.assertEqual(r.stderr, "after the drain, stderr\n")

    def test_sealed(self):
        r = self.child("seal")
        self.assertEqual(r.returncode, 0)
        self.assertEqual(r.stdout, "counted 6\n")
        self.assertEqual(r.stderr, "")


WORD = "Frumple"                             # a name of the owner's, in a host or a path in free text
BQ = chr(96)                                 # a backtick


class TestTheCleanersEdges(_routes.SharerCase):
    """The cleaner in this process (no profile): a host of two parts ending in a top-level domain that is also a file
    extension; a path in a built-in backend's result that a known folder, a comma or a bracket, a quote, a < or > or
    a backtick once cut short; and two of a plug-in's texts shaped like doctor's own forms."""

    def words(self, got):
        self.assertNotIn(WORD.lower(), got.lower())
        self.assertNotIn("quillmarsh", got.lower())

    def test_two_part_hosts_in_a_built_in_backends_result(self):
        for raw, want in (
                ("can't reach quillmarsh.app right now", "can't reach <host> right now"),
                ("can't reach quillmarsh.sh right now", "can't reach <host> right now"),
                ("can't reach quillmarsh.md right now", "can't reach <host> right now"),
                ("can't reach quillmarsh.py right now", "can't reach <host> right now"),
                ("relay quillmarsh.zip refused", "relay <host> refused"),
                ("can't reach quillmarsh.so now", "can't reach <host> now"),
                ("POST quillmarsh.app failed", "POST <host> failed"),
                ("can't reach quillmarsh.tools or quillmarsh.data", "can't reach <host> or <host>"),
                ("wrote index.db and ledger.txt", "wrote index.db and ledger.txt")):
            for backend in ("smtp", "macos", "log"):
                with self.subTest(raw=raw, backend=backend):
                    self.assertEqual(self.sh.result("not sent: " + raw, backend), "not sent: " + want)
        for raw in ("deploy.sh is stuck in iCloud", "the profile's gpu.lock_dir", "x.py: DENYLIST_EXTRA"):
            with self.subTest(raw=raw):
                self.assertEqual(self.sh.text(raw), raw)            # doctor's own texts name its own files

    def test_paths_in_a_built_in_backends_result(self):
        h = self.home
        for there in (False, True):
            if there:
                for d in ("Desktop", "Documents", "Downloads", ".hayfind"):
                    os.makedirs(os.path.join(h, d))
            for raw in ("%s/Desktop %s right now" % (h, WORD), "%s/Documents (%s) now" % (h, WORD),
                        "%s/Desktop, %s now" % (h, WORD), "%s/Downloads [%s] now" % (h, WORD),
                        "%s/.hayfind %s now" % (h, WORD), "%s/Quill%s%s%s/x.txt now" % (h, BQ, WORD, BQ),
                        '%s/Invoice "%s".pdf now' % (h, WORD)):
                for backend in ("smtp", "macos", "log"):
                    with self.subTest(raw=raw, there=there, backend=backend):
                        got = self.sh.result("not sent: can't open " + raw, backend)
                        self.assertEqual(got, "not sent: can't open ~/<path>")
            got = self.sh.result("not sent: can't open /Volumes/Quill<%s>/x.txt now" % WORD, "smtp")
            self.assertEqual(got, "not sent: can't open <path>")

    def test_a_file_there_ends_a_path_in_a_result(self):
        p = os.path.join(self.home, "Documents", "notes.txt")
        os.makedirs(os.path.dirname(p))
        with open(p, "w") as f:
            f.write("")
        self.assertEqual(self.sh.result("not sent: can't open %s right now" % p, "smtp"),
                         "not sent: can't open ~/<path> right now")

    def test_doctors_own_rows_keep_their_words(self):
        """Doctor's own texts still keep the words after a folder they name (its own sentences say so)."""
        for raw in ("Conversations in ~/.claude and folders outside the places macOS protects are read without it",
                    "A protected source (~/Documents, ~/Desktop, ~/Downloads, iCloud Drive, Notes, Reminders) reads as "
                    "denied"):
            with self.subTest(raw=raw):
                self.assertEqual(self.sh.text(raw), raw)

    def test_extra_keys_holding_a_semicolon(self):
        o = "plugin:" + os.path.join(self.root, "x", "snorvel_reader.py")
        for raw, want in (
                ("a reader was refused: bad_spec: reader 'snorvel' from %s: result_from_extra names keys outside "
                 "extra_keys: wexley; %s" % (o, WORD), "a reader was refused: bad_spec: reader 'plugin-1' from "
                 "plugin:<path>: result_from_extra names keys outside extra_keys: <value>"),
                ("a reader was refused: bad_spec: reader 'snorvel' from %s: result_from_extra names keys outside "
                 "extra_keys: wexley, %s; result_from_extra needs a result_field; probe is not callable" % (o, WORD),
                 "a reader was refused: bad_spec: reader 'plugin-1' from plugin:<path>: result_from_extra names keys "
                 "outside extra_keys: <value>, <value>; result_from_extra needs a result_field; probe is not "
                 "callable")):
            with self.subTest(raw=raw):
                self.sh.plugin("snorvel")
                got = self.sh.row({"level": "warn", "id": "readers", "message": raw})["message"]
                self.assertEqual(got, want)
                self.words(got)

    def test_a_probe_answer_shaped_like_the_roots_sentence(self):
        self.sh.plugin("snorvel")
        tail = (", so collect leaves it out, keeping its documents, and alerts (at most once a day) until it is "
                "fixed; it reads the other roots")
        for raw, want in (
                ("root 1 of 2 trindle %s" % WORD + tail + " (needs no permission)", "<text> (needs no permission)"),
                ("a root %s" % WORD + tail + ", which answer %s (needs no permission)" % WORD,
                 "<text> (needs no permission)"),
                ("root 1 of 2 (.../%s) isn't there" % WORD + tail + " (needs no permission)",
                 "root 1 of 2 (.../folder) isn't there" + tail + " (needs no permission)"),
                ("root 1 of 3 (.../%s) can't be listed; root 3 of 3 (.../%s) isn't there" % (WORD, WORD)
                 + tail.replace("it out, keeping its", "them out, keeping their") + ", which answer evicted "
                 "(needs no permission)", "root 1 of 3 (.../folder) can't be listed; root 3 of 3 (.../folder) isn't "
                 "there" + tail.replace("it out, keeping its", "them out, keeping their") + ", which answer evicted "
                 "(needs no permission)")):
            with self.subTest(raw=raw):
                got = self.sh.row({"level": "warn", "id": "reader.snorvel", "message": raw})["message"]
                self.assertEqual(got, want)
                self.words(got)


if __name__ == "__main__":
    unittest.main()
