"""_output_escape_checks.py: what the command line prints to a terminal never carries a character that turns the
text around or breaks it where it can't be seen; test_s_output_escapes (/usr/bin/python3) and test_v_output_escapes
(the venv) both run them, each on its own interpreter.

What they hold the code to:
  * text output writes the direction overrides and embeddings (U+202A to U+202E), the isolates (U+2066 to U+2069),
    the line and paragraph separators (U+2028, U+2029) and a byte-order mark (U+FEFF) as escapes, a backslash, a
    "u" and four lower-case hex digits, the form --json gives DEL and the C1 controls; the zero-width characters
    and the direction marks (U+200B to U+200F) are left as they are, and the controls are still left out;
  * so does every command whose text output names what a document, a page, a stored query or the user gave:
    search, show, mark, history, forget, pages list, and the error lines that start `hayfind:`;
  * client.format_results gives text output already filtered, and JSON with DEL and the C1 controls as escapes,
    for any caller that prints it;
  * collect's refusals and its other error and summary lines, the `pages:` lines and the `derived:` lines (the
    re-derive steps' own lines and the command's errors and status), a missing state folder's line among them, and
    the line a failed automatic deploy prints, go through the same filter;
  * --json output keeps every character of the answer, as before, and collect's and derived status's --json write
    DEL and the C1 controls as escapes, as search's does.
Every document, path, page and query here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import atexit
import contextlib
import inspect
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
from unittest import mock

from _harness import SRC, SWEEP_DIR, require_temp_home  # noqa: E402
if SWEEP_DIR.is_dir() and str(SWEEP_DIR) not in sys.path:
    sys.path.insert(1, str(SWEEP_DIR))

if not os.environ.get("HAYFIND_HOME"):
    _T = os.path.realpath(tempfile.mkdtemp(prefix="hf-oe-", dir="/tmp"))
    atexit.register(shutil.rmtree, _T, True)
    for _var, _sub in (("HAYFIND_HOME", "home"), ("HAYFIND_PROJECTS", "projects"), ("HAYFIND_REM_DIR", "rem"),
                       ("HAYFIND_GPU_DIR", "gpu")):
        os.makedirs(os.path.join(_T, _sub), mode=0o700)
        os.environ[_var] = os.path.join(_T, _sub)
    os.environ["HAYFIND_NOTES_DB"] = os.path.join(_T, "notes", "NoteStore.sqlite")
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
os.environ["HAYFIND_NO_AUTODEPLOY"] = "1"
os.environ["HAYFIND_NO_LAUNCHD"] = "1"
require_temp_home("_output_escape_checks")
os.makedirs(os.environ["HAYFIND_HOME"], mode=0o700, exist_ok=True)

from pathlib import Path                   # noqa: E402

from hayfind import cli                    # noqa: E402
from hayfind import client                 # noqa: E402
from hayfind import collect as L           # noqa: E402
from hayfind import common as C            # noqa: E402
from hayfind import derived as D           # noqa: E402
from hayfind import fetch as F             # noqa: E402
from hayfind import guard as G             # noqa: E402
from hayfind import redact as X            # noqa: E402
from hayfind import registry as R          # noqa: E402
from hayfind import schema                 # noqa: E402
from hayfind import sources as S           # noqa: E402

BACKSLASH = chr(92)
ESC, BEL, TAB = chr(27), chr(7), chr(9)
OSC_TITLE = ESC + "]0;window title" + BEL
DEL_AND_C1 = chr(127) + chr(0x85) + chr(0x9b)
# Escaped in text output: the overrides and embeddings, the isolates, the two separators, the byte-order mark.
ESCAPED = list(range(0x202A, 0x202F)) + list(range(0x2066, 0x206A)) + [0x2028, 0x2029, 0xFEFF]
# Left as they are: the zero-width space, non-joiner and joiner, and the two direction marks.
KEPT = list(range(0x200B, 0x2010))
CONTROLS = [chr(c) for c in list(range(0, 9)) + list(range(11, 32)) + list(range(127, 160))]
RLO, LRI, PDI, LS, BOM = chr(0x202E), chr(0x2066), chr(0x2069), chr(0x2028), chr(0xFEFF)
# Everything at once: a control sequence, a right-to-left override that turns "txt.exe" around, an isolate, a line
# separator and a byte-order mark, between invented words.
MIXED = "report " + OSC_TITLE + RLO + "exe.txt" + LRI + "x" + PDI + " " + LS + "next" + BOM + " end" + DEL_AND_C1


def esc(code):
    return BACKSLASH + "u%04x" % code


def plain(test, text):
    """No control character (tab and newline aside) and none of the escaped characters, raw."""
    bad = sorted({"%04x" % ord(ch) for ch in text if ch in CONTROLS or ord(ch) in ESCAPED})
    test.assertEqual(bad, [], "a control or format character reached the terminal")


def escaped(test, text, codes=(0x202E, 0x2066, 0x2069, 0xFEFF)):
    plain(test, text)
    for code in codes:
        test.assertIn(esc(code), text)


# Run in a child on this interpreter: the guard's import fails as it does when the deny-lists can't be put together
# (a DenyListError naming argv[3]), so collect and derived start with that refusal, then collect's or derived's
# main runs as the command would.
REFUSED_CHILD = r"""
import importlib.abc, importlib.machinery, sys
sys.path.insert(0, sys.argv[1])
from hayfind import denylist


class Refusing(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    def find_spec(self, name, path, target=None):
        return importlib.machinery.ModuleSpec(name, self) if name == "hayfind.guard" else None

    def create_module(self, spec):
        return None

    def exec_module(self, module):
        raise denylist.DenyListError(sys.argv[3])


sys.meta_path.insert(0, Refusing())
from hayfind import collect, derived
assert isinstance(collect.GUARD_ERROR, denylist.DenyListError), collect.GUARD_ERROR
sys.exit(collect.main([]) if sys.argv[2] == "collect" else derived.main(["sample"]))
"""


def refused_run(test, which, why):
    r = subprocess.run([sys.executable, "-I", "-B", "-c", REFUSED_CHILD, str(SRC), which, why], env=dict(os.environ),
                       capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
    test.assertEqual(r.returncode, 5, r.stdout + r.stderr)
    test.assertEqual(r.stdout, "")
    return r.stderr


# A state folder that isn't there, named with an override and a control sequence.
MISSING_HOME = Path("/tmp/invented/st" + RLO + "ate" + OSC_TITLE)
# A --deadline that isn't HH:MM.
BAD_DEADLINE = "9" + RLO + ":00" + OSC_TITLE


def no_controls(test, text):
    """No control character raw but tab and newline: what --json leaves a terminal."""
    test.assertEqual(sorted({"%04x" % ord(ch) for ch in text if ch in CONTROLS}), [])


def run_main(fn, argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        rc = fn(argv)
    return rc, out.getvalue(), err.getvalue()


# ====================================================================== the filter

class TermTextChecks(object):
    def test_each_override_isolate_separator_and_bom_is_escaped(self):
        for code in ESCAPED:
            self.assertEqual(cli.term_text("a" + chr(code) + "b"), "a" + esc(code) + "b", hex(code))

    def test_the_zero_width_characters_and_direction_marks_are_left_as_they_are(self):
        for code in KEPT:
            self.assertEqual(cli.term_text("a" + chr(code) + "b"), "a" + chr(code) + "b", hex(code))

    def test_controls_are_still_left_out_and_text_kept(self):
        s = "a" + TAB + "b\n" + chr(0xe6) + chr(0x1f600) + OSC_TITLE + DEL_AND_C1 + RLO + "c"
        self.assertEqual(cli.term_text(s), "a" + TAB + "b\n" + chr(0xe6) + chr(0x1f600) + "]0;window title"
                         + esc(0x202E) + "c")

    def test_the_spoofed_name_reads_as_it_is(self):
        self.assertEqual(cli.term_text("invoice" + RLO + "fdp.exe"), "invoice" + esc(0x202E) + "fdp.exe")

    def test_filtering_twice_changes_nothing_more(self):
        once = cli.term_text(MIXED)
        self.assertEqual(cli.term_text(once), once)
        escaped(self, once)

    def test_json_text_is_unchanged(self):
        s = json.dumps({"t": MIXED}, ensure_ascii=False)
        self.assertEqual(json.loads(cli.json_text(s)), {"t": MIXED})


# ====================================================================== the commands

class CommandTextChecks(object):
    def setUp(self):
        idx = C.P.index_db
        if not idx.exists():
            idx.parent.mkdir(parents=True, exist_ok=True)
            idx.write_bytes(b"")                     # the commands only check that an index exists
            self.addCleanup(lambda: idx.unlink() if idx.exists() else None)

    def cli(self, answer, *args):
        handlers = {}
        a = cli.parser(handlers).parse_args(list(args))
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(client, "request", lambda op, **kw: answer), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = handlers[args[0]](a)
        return rc, out.getvalue(), err.getvalue()

    def search_answer(self):
        return {"ok": True, "search_id": 7, "mode_used": "exact", "notes": ["a note " + RLO + "x"],
                "timings": {"total_ms": 12},
                "results": [{"rank": 1, "source": "file", "date": "2026-11-02", "doc_id": "file:notes/a.md",
                             "path": "notes/a" + RLO + "dm.txt", "title": "A title " + MIXED,
                             "snippet": "a snippet " + LRI + "inside" + PDI + BOM}]}

    def test_search_text_output_escapes_them(self):
        rc, out, _ = self.cli(self.search_answer(), "search", "tea" + RLO + "x", "--exact")
        self.assertEqual(rc, 0)
        escaped(self, out)
        self.assertIn("a snippet " + esc(0x2066) + "inside" + esc(0x2069) + esc(0xFEFF), out)

    def test_search_json_keeps_every_character(self):
        rc, out, _ = self.cli(self.search_answer(), "search", "tea", "--exact", "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["results"][0]["title"], "A title " + MIXED)

    def test_show_text_output_escapes_them_and_keeps_its_lines(self):
        doc = {"source": "file", "date": "2026-11-02", "title": "A title " + RLO + "x", "state": "live",
               "doc_id": "file:notes/a" + RLO + ".md", "path": "notes/a" + LRI + ".md",
               "extra": {"folder": "notes" + BOM}, "tags": [["ws", "Garden" + PDI]], "flags": [], "n_chunks": 1,
               "chunks": [{"seq": 0, "date": None, "redactions": 0,
                           "text": "line one\n" + TAB + "two" + LS + "three" + chr(0x2029) + "four " + MIXED}]}
        rc, out, _ = self.cli({"ok": True, "doc": doc}, "show", "file:notes/a.md")
        self.assertEqual(rc, 0)
        escaped(self, out)
        self.assertIn("line one\n" + TAB + "two" + esc(0x2028) + "three" + esc(0x2029) + "four ", out)
        rc, out, _ = self.cli({"ok": True, "doc": doc}, "show", "file:notes/a.md", "--json")
        self.assertEqual(json.loads(out)["chunks"][0]["text"], doc["chunks"][0]["text"])

    def test_mark_history_and_forget_text_output_escape_them(self):
        mark = {"ok": True, "search_id": 4, "outcome": "used", "doc_ids": ["file:notes/a" + RLO + ".md"],
                "ranks": [1]}
        rc, out, _ = self.cli(mark, "mark", "4", "used", "1")
        self.assertEqual(rc, 0)
        escaped(self, out, (0x202E,))
        searches = [{"search_id": 4, "ts": "2026-11-02T09:00:00+00:00", "mode": "fast", "mode_used": "fast",
                     "initiator": "claude", "asker": "a tool" + BOM, "outcomes": [], "query": "kettle " + MIXED}]
        rc, out, _ = self.cli({"ok": True, "owner_initiator": "owner", "searches": searches}, "history")
        self.assertEqual(rc, 0)
        escaped(self, out, (0x202E, 0x2066))
        forget = {"ok": True, "doc_id": "file:notes/a" + RLO + ".md", "source": "file", "path": "notes/a.md",
                  "skipped_by": "path", "chunks_deleted": 2}
        rc, out, _ = self.cli(forget, "forget", "file:notes/a.md")
        self.assertEqual(rc, 0)
        escaped(self, out, (0x202E,))

    def test_an_error_line_escapes_them(self):
        e = io.StringIO()
        with contextlib.redirect_stderr(e):
            self.assertEqual(cli.die(5, "refused: " + MIXED), 5)
        escaped(self, e.getvalue())
        self.assertTrue(e.getvalue().startswith("hayfind: refused: report ]0;window title" + esc(0x202E)))


# ====================================================================== format_results

class FormatResultsChecks(object):
    ANSWER = {"query": "q " + MIXED, "mode_used": "exact", "search_id": 3, "notes": ["note " + RLO],
              "results": [{"rank": 1, "source": "file", "date": "2026-11-02", "doc_id": "file:a.md",
                           "path": "a" + RLO + "dm.txt", "title": "T " + MIXED, "snippet": "s " + MIXED,
                           "flags": ["f" + BOM]}]}

    def test_its_text_comes_filtered_for_any_caller(self):
        out = client.format_results(json.loads(json.dumps(self.ANSWER)))
        escaped(self, out)
        self.assertEqual(cli.term_text(out), out)
        self.assertIn("1. file", out)

    def test_its_json_writes_del_and_c1_as_escapes_and_keeps_every_character(self):
        out = client.format_results(json.loads(json.dumps(self.ANSWER)), as_json=True)
        self.assertEqual([c for c in out if c in CONTROLS], [])
        self.assertEqual(json.loads(out), self.ANSWER)


# ====================================================================== collect

class CollectLineChecks(object):
    def collect(self, *argv, **patches):
        self.assertIsNone(L.GUARD_ERROR)                 # the deny-lists are in order here
        with contextlib.ExitStack() as stack:
            for name, value in patches.items():
                stack.enter_context(mock.patch.object(L, name, value))
            return run_main(L.main, list(argv))

    def raising(self, exc):
        def run(*a, **k):
            raise exc
        return run

    def test_a_refusal_escapes_them(self):
        for exc in (G.Refused("/tmp/invented/a" + RLO + "b" + OSC_TITLE, "a store folder"),
                    schema.SchemaError("busy", "the index " + MIXED + " is busy")):
            rc, out, err = self.collect(run=self.raising(exc))
            self.assertEqual(rc, 5)
            escaped(self, err, (0x202E,))
            self.assertTrue(err.startswith("collect: refused: "), err)

    def test_the_guards_refusal_escapes_them(self):
        err = refused_run(self, "collect", "a deny-list in /tmp/invented/x" + RLO + OSC_TITLE + " can't load")
        escaped(self, err, (0x202E,))
        self.assertTrue(err.startswith("collect: refused: a deny-list in /tmp/invented/x" + esc(0x202E)), err)
        self.assertIn("Nothing was read", err)

    def test_the_secret_scan_and_setup_errors_escape_them(self):
        rc, out, err = self.collect(run=self.raising(X.SecretScanError("scanner said " + MIXED)))
        self.assertEqual(rc, 1)
        escaped(self, err)
        rc, out, err = self.collect(_parse_sources=self.raising(ValueError("no reader " + MIXED)))
        self.assertEqual(rc, 2)
        escaped(self, err)

    def test_the_summary_lines_escape_them(self):
        res = {"ok": False, "incomplete": ["notes" + RLO], "off": ["mail" + BOM]}
        rc, out, err = self.collect(run=lambda *a, **k: dict(res))
        self.assertEqual(rc, 1)
        escaped(self, out, (0x202E, 0xFEFF))
        self.assertIn("incomplete (nothing deleted): notes" + esc(0x202E), out)

    def test_a_registry_or_profile_error_escapes_them(self):
        for exc in (ValueError("the profile names /tmp/invented/plug" + RLO + "ins " + MIXED),
                    R.RegistryError("bad_spec", "a reader in /tmp/invented/r" + RLO + " " + MIXED)):
            def refuse(*a, **k):
                raise exc
            with mock.patch.object(S, "run_order", refuse):
                rc, out, err = run_main(L.main, [])
            self.assertEqual(rc, 2)
            self.assertEqual(out, "")
            escaped(self, err)
            self.assertTrue(err.startswith("collect: "), err)
            self.assertIn("/tmp/invented/", err)

    def test_a_missing_state_folder_escapes_its_path(self):
        with mock.patch.object(C, "HOME", MISSING_HOME):
            rc, out, err = self.collect()
        self.assertEqual(rc, 3)
        escaped(self, err, (0x202E,))
        self.assertTrue(err.startswith("collect: /tmp/invented/st" + esc(0x202E) + "ate]0;window title"), err)

    def test_a_bad_deadline_is_escaped(self):
        rc, out, err = self.collect("--deadline", BAD_DEADLINE)
        self.assertEqual(rc, 2)
        escaped(self, err, (0x202E,))
        self.assertTrue(err.startswith("collect: "), err)

    def test_its_json_writes_del_and_c1_as_escapes_and_keeps_every_character(self):
        res = {"ok": True, "incomplete": [], "off": ["mail" + MIXED], "files": 2}
        rc, out, err = self.collect("--json", run=lambda *a, **k: dict(res))
        self.assertEqual(rc, 0)
        no_controls(self, out)
        self.assertEqual(json.loads(out), res)


# ====================================================================== pages

class PagesLineChecks(object):
    URL = "https://example.org/a" + RLO + "b" + OSC_TITLE

    def pages(self, argv, **patches):
        with contextlib.ExitStack() as stack:
            for name, value in patches.items():
                stack.enter_context(mock.patch.object(F, name, value))
            return run_main(F.main, argv)

    def test_a_refetch_of_a_bad_url_escapes_it(self):
        rc, out, err = self.pages(["refetch", "ftp:" + RLO + "x" + OSC_TITLE])
        self.assertEqual(rc, 2)
        escaped(self, err, (0x202E,))
        self.assertIn("pages: not an http(s) URL: ftp:" + esc(0x202E) + "x", err)

    def test_a_settings_error_and_a_plugin_refusal_escape_them(self):
        def bad_settings(profile=None):
            raise F.SettingsError("pages.fetcher " + MIXED)
        rc, out, err = self.pages(["fetch"], load_settings=bad_settings)
        self.assertEqual(rc, 1)
        escaped(self, err)

        @contextlib.contextmanager
        def refused(st):
            yield SimpleNamespace(refused=["/tmp/invented/plug" + RLO + "ins: " + MIXED])
        rc, out, err = self.pages(["sync"], load_settings=bad_settings, activated=refused, _lock=lambda: None)
        self.assertEqual(rc, 0)
        escaped(self, err)
        self.assertIn("pages: plug-in refused: /tmp/invented/plug" + esc(0x202E) + "ins", err)

    def test_an_index_error_escapes_it(self):
        st = SimpleNamespace(fetch=True, plugin_paths=[])

        @contextlib.contextmanager
        def none_refused(s):
            yield SimpleNamespace(refused=[])
        for exc, code in ((OSError("can't open /tmp/invented/i" + RLO + "x" + OSC_TITLE), 3),
                          (schema.SchemaError("newer", "index " + MIXED), 5)):
            def open_index(readonly=False, exc=exc):
                raise exc
            with mock.patch.object(C, "open_index", open_index):
                rc, out, err = self.pages(["sync"], load_settings=lambda profile=None: st, activated=none_refused,
                                          _lock=lambda: os.open(os.devnull, os.O_RDONLY))
            self.assertEqual(rc, code)
            escaped(self, err, (0x202E,))
        with mock.patch.object(C, "open_index", lambda readonly=False: (_ for _ in ()).throw(
                FileNotFoundError("no index at /tmp/invented/i" + RLO))):
            rc, out, err = self.pages(["list"])
        self.assertEqual(rc, 3)
        escaped(self, err, (0x202E,))

    def test_a_refetch_that_never_fetches_escapes_the_url(self):
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(F, "_forgotten", lambda db, t: True), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            self.assertEqual(F._cmd(SimpleNamespace(cmd="refetch"), None, None, self.URL), 5)
        escaped(self, err.getvalue(), (0x202E,))
        self.assertIn("was forgotten", err.getvalue())
        err = io.StringIO()
        with mock.patch.object(F, "_forgotten", lambda db, t: False), mock.patch.object(F, "_row", lambda db, t: None), \
                mock.patch.object(F, "links_of", lambda db, t: ([], None)), contextlib.redirect_stderr(err):
            self.assertEqual(F._cmd(SimpleNamespace(cmd="refetch"), None, None, self.URL), 5)
        escaped(self, err.getvalue(), (0x202E,))
        self.assertIn("no session linked", err.getvalue())

    def test_a_missing_state_folder_escapes_its_path(self):
        with mock.patch.object(C, "HOME", MISSING_HOME):
            rc, out, err = self.pages(["sync"])
        self.assertEqual(rc, 3)
        escaped(self, err, (0x202E,))
        self.assertTrue(err.startswith("pages: /tmp/invented/st" + esc(0x202E) + "ate]0;window title"), err)

    def test_a_bad_deadline_is_escaped(self):
        rc, out, err = self.pages(["fetch", "--deadline", BAD_DEADLINE])
        self.assertEqual(rc, 2)
        escaped(self, err, (0x202E,))
        self.assertTrue(err.startswith("pages: "), err)

    def test_a_skipped_or_routed_refetch_escapes_the_url_and_the_rule(self):
        st = SimpleNamespace(fetch=True, plugin_paths=[])

        @contextlib.contextmanager
        def none_refused(s):
            yield SimpleNamespace(refused=[])
        with mock.patch.object(C, "normalize_url", lambda u: u):
            rc, out, err = self.pages(["refetch", self.URL], load_settings=lambda profile=None: st,
                                      activated=none_refused, classify=lambda u: ("skip", "a rule " + BOM))
        self.assertEqual(rc, 5)
        escaped(self, err, (0x202E, 0xFEFF))
        self.assertIn("never fetched", err)


# ====================================================================== derived

class DerivedLineChecks(object):
    def test_every_step_prints_through_the_filter_by_default(self):
        for fn in (D.check, D.sample, D.decide, D.gate, D.apply):
            self.assertIs(inspect.signature(fn).parameters["out"].default, D.say, fn.__name__)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            D.say("derived: pdf producer " + MIXED)
        escaped(self, out.getvalue())
        self.assertTrue(out.getvalue().startswith("derived: pdf producer report ]0;window title"))

    def test_check_with_its_default_prints_filtered(self):
        mod = SimpleNamespace(current_producers=lambda: {"pdf": {"tool": "conv" + RLO}})
        out = io.StringIO()
        with mock.patch.object(D, "REDERIVERS", {"pdf": "invented.module"}), \
                mock.patch.object(D.importlib, "import_module", lambda name: mod), \
                mock.patch.object(D, "_store", lambda con: (None, False)), \
                mock.patch.object(D, "note", lambda kind, producer, index=None, con=None: "moved " + MIXED), \
                mock.patch.object(D, "prune", lambda con, index=None: None), \
                mock.patch.object(D, "forget", lambda con=None: 0), contextlib.redirect_stdout(out):
            D.check()
        escaped(self, out.getvalue())
        self.assertIn("derived: pdf producer moved report", out.getvalue())

    def test_the_commands_errors_and_status_escape_them(self):
        def raising(exc):
            def fn(*a, **k):
                raise exc
            return fn
        for exc, code in ((ValueError("a value " + MIXED), 2), (OSError("can't read /tmp/invented/" + MIXED), 1),
                          (X.SecretScanError("scanner said " + MIXED), 1)):
            with mock.patch.object(D, "check", raising(exc)):
                rc, out, err = run_main(D.main, ["check"])
            self.assertEqual(rc, code)
            escaped(self, err)
        deferred = RuntimeError("deferred")
        deferred.code, deferred.why = 5, "the GPU lock is held by " + MIXED
        with mock.patch.object(D, "decide", raising(deferred)):
            rc, out, err = run_main(D.main, ["decide"])
        self.assertEqual(rc, 5)
        escaped(self, err)
        st = {"kinds": {"pdf": {"current": {"tool": "conv" + RLO, "tool_version": "1.0" + OSC_TITLE + BOM,
                                            "key": "0123456789ab"}, "queue": {"queued": 1},
                                "verdict": ["skip", "worse" + LRI]}},
              "derived_text": {"rows": 1, "stale": 0}, "seen_paths": 2}
        with mock.patch.object(D, "status", lambda: st):
            rc, out, err = run_main(D.main, ["status"])
        self.assertEqual(rc, 0)
        escaped(self, out, (0x202E, 0xFEFF, 0x2066))
        self.assertIn("pdf: conv" + esc(0x202E) + " 1.0]0;window title" + esc(0xFEFF), out)

    def test_a_missing_state_folder_escapes_its_path(self):
        with mock.patch.object(C, "HOME", MISSING_HOME):
            rc, out, err = run_main(D.main, ["check"])
        self.assertEqual(rc, 3)
        escaped(self, err, (0x202E,))
        self.assertTrue(err.startswith("derived: /tmp/invented/st" + esc(0x202E) + "ate]0;window title"), err)

    def test_a_bad_deadline_is_escaped(self):
        rc, out, err = run_main(D.main, ["apply", "--deadline", BAD_DEADLINE])
        self.assertEqual(rc, 2)
        escaped(self, err, (0x202E,))
        self.assertTrue(err.startswith("derived: "), err)

    def test_status_json_writes_del_and_c1_as_escapes_and_keeps_every_character(self):
        st = {"kinds": {"pdf": {"current": {"tool": "conv" + MIXED, "tool_version": "1.0", "key": "0123456789ab"},
                                "queue": {"queued": 1}, "verdict": None}},
              "derived_text": {"rows": 1, "stale": 0}, "seen_paths": 2}
        with mock.patch.object(D, "status", lambda: st):
            rc, out, err = run_main(D.main, ["status", "--json"])
        self.assertEqual(rc, 0)
        no_controls(self, out)
        self.assertEqual(json.loads(out), st)

    def test_the_guards_refusal_escapes_them(self):
        err = refused_run(self, "derived", "a deny-list in /tmp/invented/x" + RLO + OSC_TITLE + " can't load")
        escaped(self, err, (0x202E,))
        self.assertTrue(err.startswith("derived: refused: a deny-list in /tmp/invented/x" + esc(0x202E)), err)


# ====================================================================== the automatic deploy

class DeployLineChecks(object):
    def test_a_failed_deploy_escapes_what_deploy_printed(self):
        root = Path(tempfile.mkdtemp(prefix="hf-oe-dep-", dir="/tmp"))
        self.addCleanup(shutil.rmtree, str(root), True)
        (root / "code").mkdir()
        calls = []

        def failed(argv, *a, **kw):
            calls.append([str(x) for x in argv])
            return subprocess.CompletedProcess(argv, 1, "", "deploy.sh: can't copy /tmp/invented/p" + RLO + " "
                                               + MIXED)

        env = dict((k, v) for k, v in os.environ.items() if k != "HAYFIND_NO_AUTODEPLOY")
        err = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(C.P, "code", root / "code"), \
                mock.patch.object(cli, "running_from_deploy", lambda: False), \
                mock.patch.object(cli.subprocess, "run", failed), contextlib.redirect_stderr(err):
            cli.maybe_autodeploy("gc")
        self.assertEqual(len([c for c in calls if c[-1].endswith("deploy.sh")]), 1, calls)
        escaped(self, err.getvalue())
        self.assertTrue(err.getvalue().startswith("hayfind: deploy failed (1); "), err.getvalue())
        self.assertIn("/tmp/invented/p" + esc(0x202E), err.getvalue())
