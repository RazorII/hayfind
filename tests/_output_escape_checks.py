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
    re-derive steps' own lines and the command's errors and status) go through the same filter;
  * --json output keeps every character of the answer, as before.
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
import sys
import tempfile
from types import SimpleNamespace
from unittest import mock

from _harness import SWEEP_DIR, require_temp_home  # noqa: E402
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

from hayfind import cli                    # noqa: E402
from hayfind import client                 # noqa: E402
from hayfind import collect as L           # noqa: E402
from hayfind import common as C            # noqa: E402
from hayfind import derived as D           # noqa: E402
from hayfind import fetch as F             # noqa: E402
from hayfind import guard as G             # noqa: E402
from hayfind import redact as X            # noqa: E402
from hayfind import schema                 # noqa: E402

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
