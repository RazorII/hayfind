"""_guided_checks.py: `hayfind setup` in a terminal and `hayfind setup --yes`, on whichever Python imports this file
(test_s_guided.py and test_v_guided.py). Each test has a home folder of its own, stand-ins for uv, the model download,
tmutil and launchctl, and types into a terminal of its own (a pty). Nothing is downloaded, and no job is loaded."""
from __future__ import annotations

import contextlib
import fcntl
import json
import os
import pty
import re
import select
import shutil
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from _harness import PKG, SRC, require_temp_home

require_temp_home("_guided_checks")

import test_s_setup as _setup                                            # noqa: E402
import test_s_setup_models as _models                                    # noqa: E402
import test_s_setup_venv_pins as _pins                                   # noqa: E402
from hayfind import config, guided, labels, plan, whats_new, when                         # noqa: E402
from hayfind import setup as S                                           # noqa: E402

# The five screens' questions, as the terminal shows them.
MODEL = "exact search only (no download): "
APPS = guided.SWITCH_QUESTION
FOLDERS = guided.FOLDER_QUESTION
NUMBER = re.compile(r"Type a number, or press Enter for \d: $")
CONNECT = "[y/N] "
WRITE = "[Y/n] "
FIRST = guided.FIRST_ANSWER
GRANT = "to skip. If you skip"
FROM, UNTIL = re.compile(r"From +\[\d\d:\d\d\]: $"), re.compile(r"Until +\[\d\d:\d\d\]: $")
SLOW_HUB = "STUB_HUB_SLOW"                    # the download stand-in keeps writing a part of the file

TEXT = "# Page %d in %s\n\n" + "The gravel path runs along the kelp beds, past the old boat house. " * 12 + "Item %d.\n"

RUN = r"""import os, sys
sys.path.insert(0, %r)
import hayfind.cli as cli
%%s
sys.argv[0] = "hayfind"
sys.exit(cli.main(sys.argv[1:]))
""" % str(SRC)


def _runs(pid):
    """Not by a signal: macOS takes one for a program that has ended until its parent (launchd, for one whose parent is
    gone) has collected it. Its files are closed by then, and it has no group any more."""
    try:
        os.getpgid(pid)
        return True
    except ProcessLookupError:
        return False


# The model download (test_s_setup_models's stand-in), noting each file it makes as the real one does (setup.HUB_CODE's
# Notes) when it's asked to. A file is made elsewhere, noted, and then moved to its place, so a kill leaves none unnoted.
HUB = _models.HUB.replace("""    /bin/mkdir -p "$dir"
    echo '{}' > "$dir/config.json"
    [ "${STUB_HUB_EMPTY:-}" = 1 ] || echo weights > "$dir/model.safetensors"
""", """    make() {
      new="$CALLS_DIR/new.$$"; cat > "$new"
      if [ -n "$notes" ] && [ ! -e "$2" ]; then "$STUB_PYTHON" -I -B -c "$STUB_NOTE" "$notes" "$1" "$2" "$new"; fi
      /bin/mv "$new" "$2"
    }
    echo "${HF_XET_CACHE:-}" >> "$CALLS_DIR/xet.txt"
    notes="${4:-}"; blobs="$cache/models--${2%%/*}--${2#*/}/blobs"
    /bin/mkdir -p "$dir"
    echo '{}' | make link "$dir/config.json"
    if [ -n "${STUB_HUB_SLOW:-}" ]; then
      echo $$ > "$STUB_HUB_SLOW"; /bin/mkdir -p "$blobs"
      [ -z "$notes" ] || "$STUB_PYTHON" -I -B -c "$STUB_NOTE" "$notes" part "$blobs/x.0123abcd.incomplete" ""
      for i in $(/usr/bin/seq 1500); do echo part > "$blobs/x.0123abcd.incomplete"; /bin/sleep 0.02; done
    fi
    echo weights | make link "$dir/model.safetensors"
""")
assert "STUB_HUB_SLOW" in HUB
NOTE = r"""import json, os, sys
notes, what, path, there = sys.argv[1:]
st = os.lstat(there) if there else None
with open(notes, "a") as f:
    f.write(json.dumps({"what": what, "path": path, "id": st and [st.st_dev, st.st_ino, st.st_birthtime]}) + "\n")
"""
# uv, making the packages' folder; with STUB_UV_GETS=1 it downloads the Python for it and says so, as uv does.
UV = r"""#!/bin/bash
""" + _pins.UV_LOG + r"""
if [ "$1" = venv ]; then
  for venv in "$@"; do :; done
  if [ -n "${_HAYFIND_UV_PYTHONS:-}" ]; then
    py=cpython-3.14.8-macos-aarch64-none
    if [ "${STUB_UV_GETS:-}" = 1 ]; then
      /bin/mkdir -p "$_HAYFIND_UV_PYTHONS/$py/bin"; echo py > "$_HAYFIND_UV_PYTHONS/$py/bin/python3.14"
      /bin/ln -sfn "$py" "$_HAYFIND_UV_PYTHONS/cpython-3.14-macos-aarch64-none"
      echo "Downloading $py (download) (3.0MiB)" >&2
      [ "${STUB_UV_SILENT:-}" = 1 ] || echo " Downloaded $py (download)" >&2
    fi
  fi
  /bin/mkdir -p "$venv/bin"; echo new > "$venv/pyvenv.cfg"
  if [ -n "${STUB_UV_SLOW:-}" ]; then echo $$ > "$STUB_UV_SLOW"; for i in $(/usr/bin/seq 1500); do /bin/sleep 0.02; done; fi
  [ "${STUB_UV_FAIL:-}" = 1 ] && exit 2
fi
exit 0
"""


class World(_pins.VenvWorld):
    """A Mac without hayfind: a home folder with documents, and the stand-ins."""

    def __init__(self, case, docs=3):
        _pins.VenvWorld.__init__(self, case)
        self.profile = os.path.join(self.home, ".config", "hayfind", "profile.json")
        self.cache = os.path.join(self.home, ".cache", "huggingface", "hub")
        for folder, n in (("Documents", docs), ("Desktop", 1), ("Downloads", 2), ("Notes", 1)):
            for i in range(n):
                self.write(os.path.join(folder, "page %d.md" % i), TEXT % (i, folder, i))
        _setup.write_exec(self.hub, HUB)
        _setup.write_exec(self.uv, UV)

    def write(self, rel, text):
        p = os.path.join(self.home, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        return p

    def env(self, **kw):
        kw.setdefault("_HAYFIND_FREE_DISK_GB", "200")
        kw.setdefault("HAYFIND_FAKE_FREE_GB", "8")
        kw.setdefault("TERM", "dumb")
        kw.setdefault("STUB_PYTHON", "/usr/bin/python3")
        kw.setdefault("STUB_NOTE", NOTE)
        return _pins.VenvWorld.env(self, **kw)

    def run(self, *args, **more):
        """Without a terminal: (exit code, stdout, stderr)."""
        patch = more.pop("patch", "")
        r = subprocess.run([sys.executable, "-I", "-B", "-c", RUN % patch] + list(args), env=self.env(**more),
                           capture_output=True, text=True, timeout=200, stdin=subprocess.DEVNULL, cwd=self.home,
                           start_new_session=True)
        return r.returncode, r.stdout, r.stderr

    def ask(self, *steps, **more):
        """`hayfind setup` in a terminal. `steps` are (question, answer) in the order they're asked: a question is the
        text the terminal ends with, or a pattern; an answer is typed with a return, "^C" is the key, and a function is
        called with the program's number and types what it gives (None: nothing). (exit code, what the terminal showed)"""
        patch, args = more.pop("patch", ""), more.pop("args", ["setup"])
        env = self.env(**more)
        pid, fd = pty.fork()
        if pid == 0:
            try:
                for n in (signal.SIGINT, signal.SIGHUP, signal.SIGTERM):         # a run under nohup ignores SIGHUP
                    signal.signal(n, signal.SIG_DFL)
                os.chdir(self.home)
                os.execve(sys.executable, [sys.executable, "-I", "-B", "-c", RUN % patch] + args, env)
            finally:
                os._exit(99)
        said, seen, steps, end, status = b"", 0, list(steps), time.monotonic() + 40, None
        try:
            while time.monotonic() < end:
                if select.select([fd], [], [], 0.1)[0]:
                    try:
                        got = os.read(fd, 65536)
                    except OSError:
                        break
                    if not got:
                        break
                    said += got
                    continue
                new = said[seen:].decode("utf-8", "replace").replace("\r\n", "\n")
                if new.endswith(FIRST) and (not steps or steps[0][0] != FIRST):
                    seen = len(said)                             # asked only when no estimate was ready in time
                    time.sleep(0.15)
                    os.write(fd, b"\n")
                elif steps and self._asked(steps[0][0], new):
                    seen, answer = len(said), steps.pop(0)[1]
                    time.sleep(0.15)                             # the terminal is set up right after the question
                    if callable(answer):
                        answer = answer(pid)
                    if answer is not None:
                        os.write(fd, b"\x03" if answer == "^C" else (answer + "\n").encode())
            else:
                raise AssertionError("no end; waiting for %r in:\n%s" % (steps[:1], said.decode("utf-8", "replace")))
        finally:
            with contextlib.suppress(OSError):
                if time.monotonic() >= end:
                    os.kill(pid, signal.SIGKILL)
                status = os.waitpid(pid, 0)[1]
            os.close(fd)
        text = said.decode("utf-8", "replace").replace("\r\n", "\n")
        if status is None:
            status = 0
        if steps:
            raise AssertionError("never asked %r in:\n%s" % (steps[0][0], text))
        return (os.WEXITSTATUS(status) if os.WIFEXITED(status) else -os.WTERMSIG(status)), text

    @staticmethod
    def _asked(question, text):
        if hasattr(question, "search"):
            return bool(question.search(text))
        return question in text if question == GRANT else text.endswith(question)

    def tree(self):
        """Every path in the home folder with its bytes."""
        out = {}
        for d, dirs, names in os.walk(self.home):
            for n in dirs + names:
                p = os.path.join(d, n)
                rel = os.path.relpath(p, self.home)
                if os.path.islink(p):
                    out[rel] = "-> " + os.readlink(p)
                elif os.path.isdir(p):
                    out[rel] = None
                else:
                    with open(p, "rb") as f:
                        out[rel] = f.read()
        return out

    def data(self):
        with open(self.profile, encoding="utf-8") as f:
            return json.load(f)

    def set_up(self, data):
        self.write(".config/hayfind/profile.json", json.dumps(data, indent=1) + "\n")


FIVE = [(MODEL, ""), (APPS, ""), (FOLDERS, ""), (NUMBER, ""), (NUMBER, "")]
NO_GRANT = [(GRANT, "s")]
EXACT = [(MODEL, "e"), (APPS, ""), (FOLDERS, ""), (guided.ENTER, "")]


def first(answers=FIVE, last=((WRITE, ""),)):
    return list(answers) + list(last)


class Base(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.w = World(self)

    def clean(self, before, after, *kept):
        """Nothing this run made is left, but the model cache's own folders."""
        cache = {os.path.relpath(p, self.w.home) for p in (
            self.w.cache, os.path.dirname(self.w.cache), os.path.dirname(os.path.dirname(self.w.cache)))}
        self.assertEqual({k: v for k, v in after.items() if k not in cache or k in before}, before)


class TestANewMac(Base):
    def test_enter_at_every_question_writes_the_defaults(self):
        rc, text = self.w.ask(*first() + NO_GRANT)
        self.assertEqual(rc, 0, text)
        d = self.w.data()
        home = self.w.home
        self.assertEqual([(r["path"], r["index"]) for r in d["locations"]],
                         [(os.path.join(home, n), True) for n in ("Documents", "Desktop", "Notes")])
        self.assertEqual(d["names"], {"search": True})
        self.assertNotIn("schedule", d)
        self.assertNotIn("sources", d)
        self.assertNotIn("order", d)
        self.assertEqual(d["models"]["embedder"], "voyage-4-nano")
        for title in ("setup, 1 of 5", "Apps to search: 2 of 5", "Folders to index: 3 of 5", "When: 4 of 5",
                      "The plan: 5 of 5"):
            self.assertEqual(text.count(title), 1, title)
        self.assertIn("hayfind is set up. The first index starts when you're away and the Mac is on power.", text)
        loaded = [x for x in self.w.lines("launchctl.txt") if x.startswith("bootstrap")]
        self.assertEqual(len(loaded), 3, self.w.lines("launchctl.txt"))
        self.assertEqual(os.listdir(os.path.join(self.w.state, "staging")), [])

    def test_the_answers_are_in_the_settings(self):
        work = self.w.write("Work here/a.md", "slate")
        rc, text = self.w.ask(
            (MODEL, ""), (APPS, "1 2"), (APPS, ""), (FOLDERS, "3"), (FOLDERS, "2"),
            (FOLDERS, "'%s/'" % os.path.dirname(work)), (FOLDERS, "-~/Documents/Old"), (FOLDERS, ""),
            (NUMBER, "2"), (FROM, "23:00"), (UNTIL, "7:00"), (NUMBER, "3"), (WRITE, "y"), (GRANT, "s"))
        self.assertEqual(rc, 0, text)
        d = self.w.data()
        h = self.w.home
        self.assertEqual(d["sources"], {"claude_transcripts": False, "apple_notes": True})
        self.assertEqual(d["schedule"]["night"], "23:00-07:00")
        self.assertEqual((d["schedule"]["big"], d["schedule"]["new"]), ("night", "night"))
        self.assertEqual([r for r in d["locations"] if r["index"]], [
            {"path": h + "/Documents", "index": True},
            {"path": h + "/Downloads", "index": True, "skip": ["*.dmg", "*.pkg"]},
            {"path": h + "/Notes", "index": True}, {"path": h + "/Work here", "index": True}])
        self.assertIn(guided.IN_DOWNLOADS, text)
        self.assertIn("There's no folder at ~/Documents/Old.", text)
        self.assertEqual(text.count("  From "), 1)
        self.assertIn("At night means 23:00 to 07:00. To change the hours later: hayfind schedule set night=FROM-TO --apply",
                      text)

    def test_exact_search_only_downloads_nothing(self):
        rc, text = self.w.ask((MODEL, "e"), (APPS, ""), (FOLDERS, ""), (guided.ENTER, ""), (WRITE, ""), (GRANT, "s"))
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.w.hub_calls(), [])
        self.assertIsNone(self.w.data()["models"]["embedder"])

    def test_now_starts_the_first_index(self):
        rc, text = self.w.ask(*first(FIVE[:3] + [(NUMBER, "3"), (NUMBER, "")]) + NO_GRANT)
        self.assertEqual(rc, 0, text)
        self.assertTrue(os.path.exists(os.path.join(self.w.state, "run", "build-now")), text)
        self.assertNotIn("schedule", self.w.data())

    def test_a_folder_left_out_inside_a_ticked_one(self):
        os.makedirs(os.path.join(self.w.home, "Documents", "Taxes"))
        rc, text = self.w.ask(*first([(MODEL, ""), (APPS, ""), (FOLDERS, "-~/Documents/Taxes")] + FIVE[2:]) + NO_GRANT)
        self.assertEqual(rc, 0, text)
        self.assertIn({"path": self.w.home + "/Documents/Taxes", "index": False}, self.w.data()["locations"])
        self.assertIn("~/Documents/Taxes, and hayfind's defaults", text)

    def test_one_folder_is_one_row_whatever_its_letters(self):
        self.w.write("Documents/Private/mine.md", TEXT % (9, "x", 9))
        os.symlink(os.path.join(self.w.home, "Notes"), os.path.join(self.w.home, "notes-link"))
        rc, text = self.w.ask(*EXACT[:2] + [
            (FOLDERS, "-~/documents"), (FOLDERS, "~/DOCUMENTS"), (FOLDERS, "~/downloads"), (FOLDERS, "-~/notes-link"),
            (FOLDERS, "-~/documents/private"), (FOLDERS, "~/DOCUMENTS/PRIVATE"), (FOLDERS, "-~/Documents/PRIVATE"),
            (FOLDERS, "")] + EXACT[3:] + [(WRITE, "")] + NO_GRANT)
        self.assertEqual(rc, 0, text)
        rows = [(os.path.relpath(r["path"], self.w.home), r["index"], r.get("skip"))
                for r in self.w.data()["locations"]]
        self.assertEqual(rows, [("Documents", True, None), ("Desktop", True, None),
                                ("Downloads", True, list(guided.INSTALLERS)),
                                ("Notes", False, None), ("documents/private", False, None)])
        self.assertIn(guided.IN_DOWNLOADS, text)
        rc, out, err = self.w.run("collect")
        self.assertEqual(rc, 0, out + err)
        with contextlib.closing(sqlite3.connect(os.path.join(self.w.state, "index.db"))) as db:
            docs = [os.path.basename(x[0]) for x in db.execute("SELECT doc_id FROM documents WHERE source='file'")]
        self.assertIn("page 0.md", docs)
        self.assertNotIn("mine.md", docs)

    def test_a_folder_that_holds_a_listed_one_is_a_row_of_its_own(self):
        os.makedirs(os.path.join(self.w.home, "Work", "Deep"))
        rc, text = self.w.ask(*EXACT[:2] + [(FOLDERS, "~/Work/Deep"), (FOLDERS, "~/work"), (FOLDERS, "")] + EXACT[3:]
                              + [(WRITE, "")] + NO_GRANT)
        self.assertEqual(rc, 0, text)
        self.assertRegex(text, r"\[x\] ~/work ")

    def test_downloads_typed_in_other_letters_when_it_isnt_listed(self):
        shutil.rmtree(os.path.join(self.w.home, "Downloads"))

        def make(_pid):
            os.makedirs(os.path.join(self.w.home, "Downloads"))
            return "~/downloads"
        rc, text = self.w.ask(*EXACT[:2] + [(FOLDERS, make), (FOLDERS, "")] + EXACT[3:] + [(WRITE, "")] + NO_GRANT)
        self.assertEqual(rc, 0, text)
        self.assertEqual(self.w.data()["locations"][-1]["skip"], list(guided.INSTALLERS))

    def test_the_plan_names_every_folder_the_settings_leave_out(self):
        rc, text = self.w.ask(*EXACT[:2] + [(FOLDERS, "2"), (FOLDERS, "")] + EXACT[3:] + [(WRITE, "")] + NO_GRANT)
        self.assertEqual(rc, 0, text)
        out = [os.path.basename(r["path"]) for r in self.w.data()["locations"] if not r["index"]]
        self.assertEqual(out, ["Desktop"])
        self.assertRegex(text, r"\nLeave out +~/Desktop, and hayfind's defaults\n")

    def test_the_rest_of_a_paste_answers_nothing(self):
        rc, text = self.w.ask((MODEL, "e" + "\n" * 14), (APPS, "^C"))
        self.assertEqual(rc, 1, text)
        self.assertNotIn(guided.COUNTING, text)
        self.assertFalse(os.path.exists(self.w.profile))

    def test_a_link_to_a_denied_folder_is_refused(self):
        os.makedirs(os.path.join(self.w.home, ".ssh", "keys"))
        for name, to in (("a", ".ssh"), ("b", ".ssh/keys")):
            os.symlink(os.path.join(self.w.home, to), os.path.join(self.w.home, name))
        rc, text = self.w.ask(*EXACT[:2] + [(FOLDERS, "~/a"), (FOLDERS, "~/b"), (FOLDERS, "^C")])
        last = text[text.rindex("Folders to index: 3 of 5"):]
        self.assertNotRegex(last, r"\] ~/[ab] ")

    def test_a_denied_folder_is_refused_by_its_name(self):
        os.makedirs(os.path.join(self.w.home, ".ssh"))
        rc, text = self.w.ask(*first([(MODEL, ""), (APPS, ""), (FOLDERS, "~/.ssh")] + FIVE[2:]) + NO_GRANT)
        self.assertEqual(rc, 0, text)
        self.assertIn("hayfind never reads ~/.ssh, and no setting changes that.", text)
        self.assertNotIn(".ssh", json.dumps(self.w.data()))

    @unittest.skipIf(os.getuid() == 0, "root reads every folder")
    def test_a_folder_that_cant_be_counted_stays_in_the_list(self):
        p = os.path.join(self.w.home, "Desktop")
        os.chmod(p, 0)
        self.addCleanup(os.chmod, p, 0o700)
        rc, text = self.w.ask(*first() + NO_GRANT)
        self.assertEqual(rc, 0, text)
        self.assertRegex(text, r"\[x\] ~/Desktop +not counted")
        self.assertIn(p, [r["path"] for r in self.w.data()["locations"]])

    def test_the_apps_are_connected_only_after_a_yes(self):
        claude = os.path.join(self.w.bin, "claude-stand-in")
        _setup.write_exec(claude, '#!/bin/bash\necho "$*" >> "$CALLS_DIR/claude.txt"\n')
        rc, text = self.w.ask(*first(last=[(CONNECT, ""), (WRITE, "")]) + NO_GRANT, _HAYFIND_CLAUDE=claude)
        self.assertEqual((rc, self.w.lines("claude.txt")), (0, []), text)
        asked = next(line for line in text.splitlines() if line.startswith("Found on this Mac: "))
        self.assertIn("from GitHub.", asked)
        w = World(self)
        rc, text = w.ask(*first(last=[(CONNECT, "y"), (WRITE, "")]) + NO_GRANT, _HAYFIND_CLAUDE=claude)
        self.assertEqual(rc, 0, text)
        self.assertEqual(w.lines("claude.txt"), ["plugin marketplace add RazorII/claude-plugins",
                                                 "plugin install hayfind@razorii"])
        self.assertIn(guided.CLAUDE_CODE, text)

    def desktop(self, script, answer="y"):
        """Setup on a Mac with Claude Desktop, with a stand-in for `open`: (the World, what the terminal showed)."""
        w = World(self)
        os.makedirs(os.path.join(w.home, "Applications", "Claude.app"))
        installed, opener = os.path.join(w.home, ".local", "bin"), os.path.join(w.bin, "open-stand-in")
        os.makedirs(installed)
        _setup.write_exec(os.path.join(installed, "hayfind"), "#!/bin/bash\n")
        _setup.write_exec(opener, '#!/bin/bash\nprintf "%s\\n" "$@" >> "$CALLS_DIR/open.txt"\n' + script)
        rc, text = w.ask(*first(last=[(CONNECT, answer), (WRITE, "")]) + NO_GRANT, _HAYFIND_OPEN=opener,
                         _HAYFIND_APPS_DIR=os.path.join(w.home, "Applications"),
                         PATH=installed + ":/usr/bin:/bin:/usr/sbin:/sbin")
        self.assertEqual(rc, 0, text)
        return w, text

    def test_claude_desktop_opens_the_extension(self):
        w, text = self.desktop("exit 0\n")
        at = os.path.join(w.state, "state", "hayfind.mcpb")
        self.assertEqual(w.lines("open.txt"), ["-b", "com.anthropic.claudefordesktop", at])
        self.assertEqual(os.stat(at).st_mode & 0o777, 0o600)
        self.assertIn(guided.CLAUDE_DESKTOP_OPENED, text)
        self.assertNotIn("mcpServers", text)
        self.assertNotIn("search log", text)
        self.assertEqual(w.data()["log"]["owner_askers"], ["cli", "claude-desktop"])

    def test_claude_desktop_gets_the_lines_when_nothing_opens(self):
        w, text = self.desktop("exit 1\n")
        self.assertNotIn(guided.CLAUDE_DESKTOP_OPENED, text)
        self.assertIn(guided.CLAUDE_DESKTOP, text)
        self.assertIn('"command": "%s"' % os.path.join(w.home, ".local", "bin", "hayfind"), text)
        self.assertEqual(w.data()["log"]["owner_askers"], ["cli", "claude-desktop"])

    def test_claude_desktop_stays_as_it_is_without_a_yes(self):
        w, text = self.desktop("exit 0\n", answer="")
        self.assertEqual(w.lines("open.txt"), [])
        self.assertFalse(os.path.lexists(os.path.join(w.state, "state", "hayfind.mcpb")))
        self.assertNotIn("claude-desktop", json.dumps(w.data()))


class TestTheHours(Base):
    def test_both_follow_and_enter_twice_keeps_them(self):
        rc, text = self.w.ask(*first(FIVE[:3] + [(NUMBER, "2"), (FROM, ""), (UNTIL, ""), (NUMBER, "3")]) + NO_GRANT)
        self.assertEqual(rc, 0, text)
        s = self.w.data()["schedule"]
        self.assertEqual((s["big"], s["new"], s.get("night")), ("night", "night", None))
        self.assertIn("At night means 01:00 to 06:00.\n", text)

    def test_wrong_hours_are_asked_again(self):
        rc, text = self.w.ask(*first(FIVE[:3] + [
            (NUMBER, "2"), (FROM, "late"), (re.compile(r"Enter to keep 01:00: $"), "22:00"), (UNTIL, "22:00"),
            (FROM, "22:00"), (UNTIL, "22:10"), (FROM, "22:00"), (UNTIL, "5:00"), (NUMBER, "")]) + NO_GRANT)
        self.assertEqual(rc, 0, text)
        self.assertIn(when.EQUAL, text)
        self.assertIn(when.LENGTH, text)
        self.assertEqual(self.w.data()["schedule"]["night"], "22:00-05:00")

    def test_hours_inside_the_quiet_hours_are_refused(self):
        self.w.set_up(old_profile(self.w, tier="small", schedule={"quiet_hours": "22:00-07:00"},
                                  models={"embedder": "voyage-4-nano", "reranker": None}))
        self.w.run("setup", "--no-deploy")
        rc, text = self.w.ask((guided.ENTER, ""), (APPS, ""), (FOLDERS, ""), (NUMBER, "2"), (FROM, ""), (UNTIL, ""),
                              (FROM, "12:00"), (UNTIL, "15:00"), (NUMBER, ""), (CONNECT, "n"))
        self.assertIn(when.CLASH_NIGHT % "22:00 to 07:00", text)


class TestStopping(Base):
    """A no or Ctrl-C before the last yes leaves the Mac as it was."""
    PLACES = [("mac", [], MODEL), ("apps", FIVE[:1], APPS), ("folders", FIVE[:2], FOLDERS), ("big", FIVE[:3], NUMBER),
              ("new", FIVE[:4], NUMBER), ("plan", FIVE, WRITE)]

    def test_ctrl_c_at_every_question(self):
        for name, answers, question in self.PLACES:
            with self.subTest(name):
                w = self.w = World(self)
                before = w.tree()
                rc, text = w.ask(*list(answers) + [(question, "^C")])
                self.assertEqual(rc, 1, text)
                self.clean(before, w.tree())
                self.assertIn("Stopped. ", text)

    def test_a_no_on_the_first_and_the_last_screen(self):
        for answers in ([(MODEL, "n")], FIVE + [(WRITE, "n")]):
            w = self.w = World(self)
            before = w.tree()
            rc, text = w.ask(*answers)
            self.assertEqual(rc, 1, text)
            self.clean(before, w.tree())

    def test_a_model_that_was_there_stays(self):
        self.assertEqual(self.w.run("setup", "--venv", "--no-deploy")[0], 0)
        shutil.rmtree(self.w.state)
        os.unlink(self.w.profile)
        os.rmdir(os.path.dirname(self.w.profile))
        self.w.write(".cache/huggingface/hub/models--example--other/blobs/x", "other weights")
        before = self.w.tree()
        self.assertTrue([k for k in before if k.endswith("model.safetensors")])
        rc, text = self.w.ask(*FIVE + [(WRITE, "n")])
        self.assertEqual(rc, 1, text)
        self.assertIn("on this Mac already", text)
        self.assertEqual(self.w.tree(), before)

    def test_a_model_that_was_half_there_stays_half_there(self):
        self.assertEqual(self.w.run("setup", "--venv", "--no-deploy")[0], 0)
        shutil.rmtree(self.w.state)
        os.unlink(self.w.profile)
        os.rmdir(os.path.dirname(self.w.profile))
        for k in [k for k in self.w.tree() if k.endswith("model.safetensors")]:
            os.unlink(os.path.join(self.w.home, k))
            self.w.write(os.path.join(os.path.dirname(k), "mine"), "a part of it")
        before = self.w.tree()
        self.assertTrue([k for k in before if k.endswith("/mine")])
        rc, text = self.w.ask(*FIVE + [(WRITE, "n")])
        self.assertEqual(rc, 1, text)
        self.assertIn("from Hugging Face", text)                # so it was downloaded again
        self.assertEqual(self.w.tree(), before)

    def test_a_download_that_is_cut_off_leaves_no_part_and_no_program(self):
        before = self.w.tree()
        part, loader = [], os.path.join(self.w.root, "loader")

        def once_it_loads(_pid):
            end = time.monotonic() + 30
            while time.monotonic() < end and not part:
                part.extend(k for k in self.w.tree() if k.endswith(".incomplete"))
                time.sleep(0.05)
            return "^C"
        rc, text = self.w.ask((MODEL, ""), (APPS, once_it_loads), **{SLOW_HUB: loader})
        self.assertEqual(rc, 1, text)
        self.assertTrue(part)
        self.clean(before, self.w.tree())
        with open(loader) as f:
            hub = int(f.read())
        end = time.monotonic() + 10
        while time.monotonic() < end and _runs(hub):
            time.sleep(0.05)
        self.assertFalse(_runs(hub), "the download goes on")

    def test_a_kill_of_the_window_undoes_it_too(self):
        before = self.w.tree()
        rc, text = self.w.ask((MODEL, ""), (APPS, lambda pid: os.kill(pid, signal.SIGHUP)))
        self.assertEqual(rc, 1, text)
        self.clean(before, self.w.tree())

    def test_what_was_in_the_state_folder_stays(self):
        os.makedirs(os.path.join(self.w.state, "venv", "bin"), 0o700)
        os.makedirs(os.path.join(self.w.state, "logs"), 0o700)
        self.w.write(".hayfind/venv/bin/mine", "x")
        self.w.write(".hayfind/logs/old.log", "y")
        os.chmod(self.w.state, 0o700)
        before = self.w.tree()
        rc, text = self.w.ask(*FIVE + [(WRITE, "n")])
        self.assertEqual(rc, 1, text)
        self.clean(before, self.w.tree())

    def test_a_setup_after_a_stopped_one_works(self):
        self.w.ask(*FIVE + [(WRITE, "^C")])
        rc, text = self.w.ask(*first() + NO_GRANT)
        self.assertEqual(rc, 0, text)

    def test_two_setups_at_once(self):
        folder = os.path.join(self.w.state, "staging")
        os.makedirs(folder, 0o700)
        os.chmod(self.w.state, 0o700)
        self.w.write(".hayfind/staging/setup-1/venv-before/theirs", "x")
        fd = os.open(folder, os.O_RDONLY)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        rc, text = self.w.ask((MODEL, ""))
        self.assertEqual(rc, S.EXIT_REFUSED, text)
        self.assertIn(guided.ANOTHER, text)
        self.assertTrue(os.path.exists(os.path.join(folder, "setup-1", "venv-before", "theirs")))
        self.assertFalse(os.path.exists(self.w.cache))

    def test_a_setup_that_is_killed_outright_takes_its_download_with_it(self):
        loader = os.path.join(self.w.root, "loader")

        def once_it_loads(pid):
            end = time.monotonic() + 30
            while time.monotonic() < end and not (os.path.exists(loader) and os.path.getsize(loader)):
                time.sleep(0.05)
            os.kill(pid, signal.SIGKILL)
        rc, text = self.w.ask((MODEL, ""), (APPS, once_it_loads), **{SLOW_HUB: loader})
        self.assertEqual(rc, -signal.SIGKILL, text)
        self.assertFalse(os.path.exists(self.w.profile))
        with open(loader) as f:
            hub = int(f.read())
        end = time.monotonic() + 10
        while time.monotonic() < end and _runs(hub):
            time.sleep(0.05)
        self.assertFalse(_runs(hub), "the download goes on")
        rc, text = self.w.ask(*first() + NO_GRANT)
        self.assertEqual(rc, 0, text)
        self.assertEqual([n for n in os.listdir(os.path.join(self.w.state, "staging")) if n.startswith("setup-")], [])

    def test_settings_somebody_else_wrote_meanwhile_stay(self):
        other = json.dumps(old_profile(self.w))

        def written(_pid):
            self.w.write(".config/hayfind/profile.json", other)
            return ""
        rc, text = self.w.ask(*FIVE + [(WRITE, written)])
        self.assertEqual(rc, 1, text)
        self.assertIn(guided.SOMEBODY, text)
        with open(self.w.profile) as f:
            self.assertEqual(f.read(), other)
        self.assertEqual(self.w.lines("launchctl.txt"), [])

    def test_a_download_that_fails_offers_exact_search(self):
        ask = re.compile(re.escape(guided.EXACT_ONLY) + r" \[Y/n\] $")
        rc, text = self.w.ask(*FIVE + [(ask, ""), (WRITE, ""), (GRANT, "s")], STUB_HUB_FAIL="download")
        self.assertEqual(rc, 0, text)
        self.assertIsNone(self.w.data()["models"]["embedder"])


# What a test puts into the program: a signal to itself in the middle of something.
SIGNAL = """import os, signal, sys
from hayfind import guided, made
def hit(n=signal.SIGTERM):
    os.kill(os.getpid(), n)
"""


class TestNothingOfThePersonsIsLost(Base):
    """hayfind removes only what it can prove this run made, and says what it left (made.py)."""

    def mine(self):
        return self.w.write(".hayfind/venv/bin/mine", "x")

    def test_a_model_on_a_drive_that_comes_back_during_setup_stays(self):
        w = self.w
        away, back = os.path.join(w.root, "drive-away"), os.path.join(w.root, "drive")
        snap = "hub/models--MongoDB--voyage-4-nano/snapshots/" + "a" * 40
        os.makedirs(os.path.join(away, snap))
        with open(os.path.join(away, snap, "model.safetensors"), "w") as f:
            f.write("weights")

        def plug_in(_pid):
            shutil.rmtree(back, ignore_errors=True)              # what the stand-in's download made there
            os.rename(away, back)
            return ""
        w.ask((MODEL, ""), (APPS, plug_in), (FOLDERS, "^C"), HF_HUB_CACHE=os.path.join(back, "hub"))
        self.assertTrue(os.path.exists(os.path.join(back, snap, "model.safetensors")))

    def test_a_model_whose_place_couldnt_be_looked_at_stays_and_is_named(self):
        rc, text = self.w.ask(*FIVE + [(WRITE, "n")], patch="from hayfind import made\nmade.device = lambda p: None\n")
        self.assertEqual(rc, 1, text)
        self.assertIn(guided.STAYS % "~/.cache/huggingface/hub/models--MongoDB--voyage-4-nano", text)
        self.assertTrue([k for k in self.w.tree() if k.endswith("/model.safetensors")])

    def test_packages_that_cant_be_put_aside_stay(self):
        p = self.mine()
        self.w.ask((MODEL, ""), patch="import os\nreal = os.rename\ndef no(a, b, *k, **kw):\n"
                   "    if str(a).endswith('/venv'): raise PermissionError(1, 'Operation not permitted', a)\n"
                   "    return real(a, b, *k, **kw)\nos.rename = no\n")
        self.assertTrue(os.path.exists(p))

    def test_packages_come_back_when_somebody_else_wrote_settings(self):
        p = self.mine()

        def other(_pid):
            self.w.write(".config/hayfind/profile.json", "{}")
            return ""
        text = self.w.ask(*FIVE + [(WRITE, other)])[1]
        self.assertTrue(os.path.exists(p))
        self.assertIn(guided.SOMEBODY, text)
        self.assertIn(guided.STAYS % "~/.cache/huggingface/hub/models--MongoDB--voyage-4-nano", text)

    def test_the_new_packages_take_the_place_of_the_old_ones(self):
        p = self.mine()
        rc, text = self.w.ask(*first() + NO_GRANT)
        self.assertEqual(rc, 0, text)
        self.assertFalse(os.path.exists(p))
        self.assertTrue(os.path.exists(os.path.join(self.w.state, "venv", "pyvenv.cfg")))
        self.assertEqual([n for n in os.listdir(self.w.state) if n.startswith("venv")], ["venv"])

    def test_a_python_that_uv_fetched(self):
        """It goes when uv said it downloaded it; otherwise it stays and is named."""
        for silent in ("", "1"):
            with self.subTest(silent=silent):
                w = self.w = World(self)
                pythons = os.path.join(w.home, "pythons")
                os.makedirs(os.path.join(pythons, "cpython-3.13.9-macos-aarch64-none"))
                before = w.tree()
                rc, text = w.ask(*FIVE + [(WRITE, "n")], _HAYFIND_UV_PYTHONS=pythons, STUB_UV_GETS="1",
                                 STUB_UV_SILENT=silent)
                self.assertEqual(rc, 1, text)
                if silent:
                    self.assertIn(guided.STAYS % "~/pythons/cpython-3.14.8-macos-aarch64-none", text)
                    self.assertTrue(os.path.isdir(os.path.join(pythons, "cpython-3.14.8-macos-aarch64-none")))
                else:
                    self.clean(before, w.tree())
                    self.assertNotIn("Still there", text)

    def test_a_no_after_a_setup_that_was_killed_takes_out_both(self):
        before = self.w.tree()
        loader = os.path.join(self.w.root, "loader")

        def once_it_loads(pid):
            end = time.monotonic() + 30
            while time.monotonic() < end and not any(k.endswith(".incomplete") for k in self.w.tree()):
                time.sleep(0.05)
            os.kill(pid, signal.SIGKILL)
        rc, text = self.w.ask((MODEL, ""), (APPS, once_it_loads), **{SLOW_HUB: loader})
        self.assertEqual(rc, -signal.SIGKILL, text)
        time.sleep(0.5)                                          # until the download has gone too
        self.assertTrue([k for k in self.w.tree() if k.endswith(".incomplete")])
        rc, text = self.w.ask((MODEL, ""), (APPS, "^C"))
        self.assertEqual(rc, 1, text)
        self.clean(before, self.w.tree())

    def test_every_setup_puts_right_what_a_killed_one_left(self):
        """The packages from before are back whichever setup comes next, also when the number of the killed one is
        somebody else's by now."""
        for args in (["setup", "--root", "~/Notes"], ["setup", "--yes"], ["setup"]):
            for profile in (False, True):
                if args == ["setup"] and profile:
                    continue                                     # its screens show the settings, and nothing is made
                with self.subTest(args=args, profile=profile):
                    w = self.w = World(self)
                    p = self.mine()
                    loader = os.path.join(w.root, "loader")

                    def kill(pid):
                        end = time.monotonic() + 30
                        while time.monotonic() < end and not os.path.exists(loader):
                            time.sleep(0.05)
                        os.kill(pid, signal.SIGKILL)
                    w.ask((MODEL, ""), (APPS, kill), **{SLOW_HUB: loader})
                    self.assertFalse(os.path.exists(p))
                    staging = os.path.join(w.state, "staging")
                    work = [n for n in os.listdir(staging) if n.startswith("setup-")]
                    self.assertEqual(len(work), 1)
                    os.rename(os.path.join(staging, work[0]), os.path.join(staging, "setup-%d" % os.getpid()))
                    if profile:
                        w.write(".config/hayfind/profile.json", json.dumps(old_profile(w)))
                    args_ = [os.path.join(w.home, "Notes") if x == "~/Notes" else x for x in args]
                    if args == ["setup"]:
                        w.ask((MODEL, ""), (APPS, "^C"))
                    else:
                        rc, out, err = w.run(*args_)
                        self.assertEqual(rc, 0, out + err)
                    self.assertEqual([k for k in w.tree() if "/staging/setup-" in k], [])
                    self.assertFalse(os.path.lexists(os.path.join(w.state, "venv-before")))
                    if args[1:] != ["--yes"] or profile:
                        self.assertTrue(os.path.exists(p))

    def test_a_signal_while_it_undoes_doesnt_stop_that(self):
        during = SIGNAL + """real = made.Made.undo
def undo(self, *a, **k):
    hit(); hit(signal.SIGHUP); hit(signal.SIGINT)
    return real(self, *a, **k)
made.Made.undo = undo
"""
        just_before = SIGNAL + """real, seen = guided._undisturbed, []
def undisturbed():
    if sys._getframe(1).f_code.co_name == "_new" and not seen:
        seen.append(1)
        hit(signal.SIGINT)
    return real()
guided._undisturbed = undisturbed
"""
        for name, patch, answer in (("during", during, "n"), ("just before", just_before, "n"),
                                    ("the second Ctrl-C", just_before, "^C")):
            with self.subTest(name):
                w = self.w = World(self)
                before = w.tree()
                rc, text = w.ask(*FIVE + [(WRITE, answer)], patch=patch)
                self.assertEqual(rc, 1, text)
                self.clean(before, w.tree())
                self.assertNotIn(guided.WRITTEN, text)

    def test_a_signal_while_a_failed_download_is_taken_out_doesnt_stop_that(self):
        p = self.mine()
        ask = re.compile(re.escape(guided.EXACT_ONLY) + r" \[Y/n\] $")
        rc, text = self.w.ask(*FIVE + [(ask, ""), (WRITE, ""), (GRANT, "s")], STUB_HUB_FAIL="download", patch=SIGNAL + """
real = made.Made.undo
def undo(self, *a, **k):
    hit()
    return real(self, *a, **k)
made.Made.undo = undo
""")
        self.assertEqual(rc, 0, text)
        self.assertTrue(os.path.exists(p))
        self.assertFalse(os.path.exists(os.path.join(self.w.state, "venv", "pyvenv.cfg")))

    def test_the_download_has_ended_before_its_files_go(self):
        loader, said = os.path.join(self.w.root, "loader"), os.path.join(self.w.root, "said")

        def once_it_loads(_pid):
            end = time.monotonic() + 30
            while time.monotonic() < end and not any(k.endswith(".incomplete") for k in self.w.tree()):
                time.sleep(0.05)
            return "^C"
        rc, text = self.w.ask((MODEL, ""), (APPS, once_it_loads), patch=SIGNAL + """
real = made.Made.undo
def undo(self, *a, **k):
    pid = int(open(%r).read())
    try:
        os.getpgid(pid)                                          # as _runs asks
        there = "runs"
    except ProcessLookupError:
        there = "gone"
    open(%r, "w").write(there)
    return real(self, *a, **k)
made.Made.undo = undo
""" % (loader, said), **{SLOW_HUB: loader})
        self.assertEqual(rc, 1, text)
        with open(said) as f:
            self.assertEqual(f.read(), "gone")

    def test_the_end_waits_for_what_the_download_started(self):
        """The model is loaded by a program the download starts, which may take longer to go than the download itself."""
        p = subprocess.Popen([sys.executable, "-I", "-c", "import subprocess, time; p = subprocess.Popen(['/bin/sleep', "
                              "'60']); print(p.pid, flush=True); time.sleep(60)"], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, start_new_session=True)
        self.addCleanup(p.stdout.close)
        late = int(p.stdout.readline())
        real, sent = os.killpg, []

        def killpg(group, sig):
            if sig != signal.SIGKILL:
                return real(group, sig)
            sent.append(group)
            os.kill(p.pid, sig)
            timer = threading.Timer(1.0, os.kill, (late, sig))
            timer.start()
            self.addCleanup(timer.join)
        load = guided.Fetch.__new__(guided.Fetch)
        load.p = p
        with mock.patch.object(guided.os, "killpg", killpg):
            load.end()
        self.assertEqual(sent, [p.pid])
        self.assertFalse(_runs(late))

    def test_the_downloads_own_working_files_lie_in_this_runs_folder(self):
        self.w.ask(*FIVE + [(WRITE, "n")])
        self.assertEqual([re.sub(r"[0-9]+", "N", os.path.relpath(p, self.w.state)) for p in self.w.lines("xet.txt")],
                         ["staging/setup-N/xet"])

    def test_a_full_disk_after_the_settings_are_written_is_said(self):
        rc, text = self.w.ask(*first(), patch="from hayfind import guided\ndef full(*a):\n"
                              "    raise OSError(28, 'No space left on device')\nguided.put_up = full\n")
        self.assertEqual(rc, S.EXIT_FAILED, text)
        self.assertTrue(os.path.exists(self.w.profile))
        self.assertIn(guided.HALF % "[Errno 28] No space left on device", text)


class TestTheEnd(Base):
    """The last sentence is true: when the index job isn't loaded, without a scanner, and after a Ctrl-C once hayfind
    runs."""

    def test_the_index_job_isnt_loaded(self):
        _setup.write_exec(self.w.launchctl, "#!/bin/bash\n[ \"$1\" = print ] && exit 113\nexit 9\n")
        rc, text = self.w.ask(*first() + [(GRANT, "")])
        self.assertEqual(rc, S.EXIT_FAILED, text)
        self.assertIn(guided.NOT_CHECKED, text)
        self.assertNotIn(guided.CHECKING, text)
        self.assertIn(guided.END_NO_JOB, text)
        self.assertNotIn("The first index starts", text)

    def test_only_another_job_isnt_loaded(self):
        _setup.write_exec(self.w.launchctl, "#!/bin/bash\n[ \"$1\" = print ] && exit 113\n"
                          "case \"$*\" in *%s*) exit 9 ;; esac\nexit 0\n" % labels.label("server"))
        rc, text = self.w.ask(*first() + NO_GRANT)
        self.assertEqual(rc, S.EXIT_FAILED, text)
        self.assertIn("The first index starts when you're away", text)

    def test_without_a_scanner(self):
        """Either is enough; without both, Betterleaks is the one to install, unless the profile names gitleaks."""
        for here, named, want in (((), None, "betterleaks"), ((), "gitleaks", "gitleaks"), (("gitleaks",), None, ""),
                                  (("betterleaks",), None, ""), (("betterleaks",), "gitleaks", "gitleaks")):
            run = mock.Mock(prof=config.Profile({"tools": {named: "/x/" + named} if named else {}}),
                            env=dict(os.environ))
            with self.subTest(here=here, named=named), \
                    mock.patch.object(guided, "_tool_there", lambda _d, t, _e, _v: t == "pdftotext" or t in here):
                found, missing = guided._tools(run)
                self.assertEqual((found, missing), ((["poppler"], {want: guided.MISSING_TOOLS[want]}) if want else
                                                    ([here[0], "poppler"], {})))
        rc, text = self.w.ask(*first() + NO_GRANT, patch="from hayfind import guided\nguided._tools = lambda run: "
                              "([], {'betterleaks': guided.MISSING_TOOLS['betterleaks']})\n")
        self.assertEqual(rc, 0, text)
        self.assertIn(guided.END_NO_SCAN % (("betterleaks",) * 2), text)
        self.assertNotIn("The first index starts when", text)

    def test_ctrl_c_at_the_permission_leaves_only_that_out(self):
        rc, text = self.w.ask(*first() + [(GRANT, "^C")])
        self.assertEqual(rc, 0, text)
        self.assertNotIn(guided.WRITTEN, text)
        self.assertIn("The first index starts when you're away", text)
        self.assertNotIn(guided.CHECKING, text)

    def test_a_stop_once_it_runs_says_that_it_runs(self):
        rc, text = self.w.ask(*first() + NO_GRANT, patch="from hayfind import guided\nwas = guided.after\n"
                              "def after(what, *a, **k):\n    if what == 'page':\n        raise KeyboardInterrupt\n"
                              "    return was(what, *a, **k)\nguided.after = after\n")
        self.assertEqual(rc, 1, text)
        self.assertNotIn(guided.WRITTEN, text)
        self.assertEqual(text.count("The first index starts"), 2)

    def test_osaurus_gets_a_line_to_run_that_names_no_model(self):
        """With a model in it, the line would move somebody's agent to another one. Setup doesn't run it itself."""
        apps = os.path.join(self.w.home, "Applications")
        installed = os.path.join(self.w.home, ".local", "bin")
        os.makedirs(os.path.join(apps, "Osaurus.app"))
        os.makedirs(installed)
        _setup.write_exec(os.path.join(installed, "osaurus"), "#!/bin/bash\ntouch \"$CALLS_DIR/osaurus.txt\"\n")
        path = {"PATH": installed + ":/usr/bin:/bin:/usr/sbin:/sbin"}
        rc, text = self.w.ask(*first(last=[(CONNECT, "y"), (WRITE, "")]) + NO_GRANT, _HAYFIND_APPS_DIR=apps, **path)
        self.assertEqual(rc, 0, text)
        self.assertIn("Osaurus: run `hayfind mcp connect osaurus --apply` (steps 5 to 8 in https://", text)
        self.assertNotIn("--model", text)
        self.assertEqual(self.w.lines("osaurus.txt"), [])

    def test_without_osaurus_there_is_no_line_about_it(self):
        rc, text = self.w.ask(*first() + NO_GRANT, _HAYFIND_APPS_DIR=os.path.join(self.w.home, "Applications"))
        self.assertEqual(rc, 0, text)
        self.assertNotIn("Osaurus", text)


def old_profile(w, **more):
    return dict({"contract": "profile", "contract_version": 1, "tier": "exact", "roots": [w.home + "/Documents"],
                 "models": {"embedder": None, "reranker": None}}, **more)


class TestAMacThatIsSetUp(Base):
    ENTERS = [(guided.ENTER, ""), (APPS, ""), (FOLDERS, "")]

    def setUp(self):
        Base.setUp(self)
        self.w.set_up(old_profile(self.w))
        rc, out, err = self.w.run("setup", "--no-deploy")
        self.assertEqual(rc, 0, out + err)

    def test_enter_at_every_question_changes_no_byte(self):
        before = self.w.tree()
        rc, text = self.w.ask(*self.ENTERS + [(guided.ENTER, "")])
        self.assertEqual(rc, 0, text)
        self.assertTrue(text.endswith("Nothing changed.\n"), text)
        self.assertIn(guided.SET_UP, text)
        self.assertEqual(self.w.tree(), before)
        self.assertEqual(self.w.hub_calls(), [])

    def test_five_enters_with_a_model(self):
        self.w.set_up(old_profile(self.w, tier="small", models={"embedder": "voyage-4-nano", "reranker": None},
                                  schedule={"policy": "light"}))
        before = self.w.tree()
        rc, text = self.w.ask(*self.ENTERS + [
            (re.compile(r"press Enter to keep it: $"), ""), (NUMBER, "")])
        self.assertEqual(rc, 0, text)
        self.assertIn("Nothing changed.", text)
        self.assertEqual(self.w.tree(), before)

    def test_a_change_is_asked_for_and_only_it_is_written(self):
        rc, text = self.w.ask((guided.ENTER, ""), (APPS, "2"), (APPS, ""), (FOLDERS, ""), (guided.ENTER, ""),
                              (CONNECT, "y"))
        self.assertEqual(rc, 0, text)
        self.assertIn("The plan: 5 of 5", text)
        d = self.w.data()
        self.assertEqual(d["sources"], {"apple_notes": True})
        self.assertNotIn("names", d)
        before = self.w.tree()
        self.w.ask((guided.ENTER, ""), (APPS, "2"), (APPS, ""), (FOLDERS, ""), (guided.ENTER, ""), (CONNECT, ""))
        self.assertEqual(self.w.tree()[".config/hayfind/profile.json"], before[".config/hayfind/profile.json"])

    def test_a_folder_put_on_the_list(self):
        steps = [(guided.ENTER, ""), (APPS, ""), (FOLDERS, "~/Notes"), (FOLDERS, ""), (guided.ENTER, "")]
        before = self.w.tree()
        rc, text = self.w.ask(*steps + [(CONNECT, "n")])
        self.assertEqual({k: v for k, v in self.w.tree().items() if v != before.get(k, 0)}, {}, text)
        rc, text = self.w.ask(*steps + [(CONNECT, "y")])
        self.assertEqual(rc, 0, text)
        self.assertIn("Indexes ~/Notes: about 1 document.", text)
        self.assertEqual([os.path.basename(r["path"]) for r in self.w.data()["locations"] if r["index"]],
                         ["Documents", "Notes"])

    def test_an_app_goes_off_as_the_apps_command_does_it(self):
        with open(self.w.profile, encoding="utf-8") as f:
            d = json.load(f)
        d["sources"] = {"conversations": True}                   # another name of the same app
        with open(self.w.profile, "w", encoding="utf-8") as f:
            json.dump(d, f)
        rc, text = self.w.ask((guided.ENTER, ""), (APPS, "1"), (APPS, ""), (FOLDERS, ""), (guided.ENTER, ""),
                              (CONNECT, "y"))
        self.assertEqual(rc, 0, text)
        self.assertIn("Switches off Claude Code chats", text)
        self.assertIn(guided.OFF_KEEPS % "chats", text)
        self.assertEqual(self.w.data()["sources"], {"claude_transcripts": False})
        rc, text = self.w.ask((guided.ENTER, ""), (APPS, "1"), (APPS, ""), (FOLDERS, ""), (guided.ENTER, ""),
                              (CONNECT, "y"))
        self.assertIn("Switches on Claude Code chats", text)
        self.assertEqual(self.w.data()["sources"], {"claude_transcripts": True})

    @unittest.skipIf(os.getuid() == 0, "root reads every folder")
    def test_what_could_not_be_looked_into_is_said_and_a_name_fakes_no_line(self):
        evil = "Evil\x1b[2K\r\nTicked: about\ta minute"
        self.w.write(evil + "/x.md", TEXT % (0, "x", 0))
        self.w.write("Half/x.md", TEXT % (1, "x", 0))
        for n in ("in", "on"):
            os.chmod(os.path.dirname(self.w.write("Half/%s/y.md" % n, TEXT % (2, "x", 0))), 0)
            self.addCleanup(os.chmod, os.path.join(self.w.home, "Half", n), 0o700)
        d = old_profile(self.w)
        d["roots"] = [os.path.join(self.w.home, n) for n in ("Half", evil)]
        self.w.set_up(d)
        from hayfind import estimate
        kinds = {"md": {"files": 2, "pieces": 4, "chars": 4000, "read_s": 0.1, "bytes": 4000}}
        estimate.keep_pace(dict(estimate._none(None), kinds=kinds, chars_per_s=2000.0), self.w.env())
        rc, text = self.w.ask(*self.ENTERS + [(guided.ENTER, "")])
        self.assertEqual(rc, 0, text)
        self.assertNotIn("\x1b[2K", text)
        self.assertRegex(text, r"\[x\] ~/Evil\S*\[2K\S* ?\S*Ticked: about")
        self.assertRegex(text, r"~/Half +1 document, 2 folders in it not counted ")
        self.assertRegex(text, r"\nTicked: about .*\. That's without what isn't counted above\.\n")

    def test_archives_are_told_apart_and_what_is_in_them_is_not_in_the_time(self):
        for i in range(3):
            self.w.write("Half/x%d.zip" % i, "PK")
        self.w.write("Half/x.md", TEXT % (1, "x", 0))
        self.w.write("Full/y.zip", "PK")
        d = old_profile(self.w)
        d["roots"] = [os.path.join(self.w.home, n) for n in ("Half", "Full")]
        self.w.set_up(d)
        from hayfind import estimate
        kinds = {"md": {"files": 2, "pieces": 4, "chars": 4000, "read_s": 0.1, "bytes": 4000}}
        estimate.keep_pace(dict(estimate._none(None), kinds=kinds, chars_per_s=2000.0), self.w.env())
        rc, text = self.w.ask(*self.ENTERS + [(guided.ENTER, "")])
        self.assertEqual(rc, 0, text)
        self.assertRegex(text, r"~/Half +4 documents, 3 of them archives ")
        self.assertRegex(text, r"~/Full +1 document, an archive ")
        self.assertRegex(text, r"\nTicked: about .*\. That's without the files in archives\.\n")

    def test_another_time_for_big_jobs_takes_build_it_now_back(self):
        from hayfind import scheduler
        self.w.set_up(old_profile(self.w, tier="small", models={"embedder": "voyage-4-nano", "reranker": None},
                                  schedule={"policy": "light"}))
        asked = os.path.join(self.w.state, "run", scheduler.BUILD_NOW)
        for big, left in (("", True), ("2", False)):
            with open(asked, "w") as f:
                f.write("x")
            hours = [(FROM, ""), (UNTIL, "")] if big else []
            rc, text = self.w.ask(*[(guided.ENTER, ""), (APPS, ""), (FOLDERS, "" if big else "~/Notes")]
                                  + ([] if big else [(FOLDERS, "")])
                                  + [(re.compile(r"press Enter (to keep it|for \d): $"), big)] + hours
                                  + [(NUMBER, ""), (CONNECT, "y")])
            self.assertEqual(rc, 0, text)
            self.assertEqual(os.path.exists(asked), left, text)

    def test_a_schedule_that_is_off_stays_off_or_gets_the_answers(self):
        from hayfind import config
        for big, asked, want in (("", [], ("off", "off")), ("1", [(NUMBER, "")], ("idle", "now")),
                                 ("2", [(FROM, ""), (UNTIL, ""), (NUMBER, "2")], ("night", "idle"))):
            self.w.set_up(old_profile(self.w, tier="small", models={"embedder": "voyage-4-nano", "reranker": None},
                                      schedule={"policy": "off"}))
            with open(self.w.profile, "rb") as f:
                before = f.read()
            rc, text = self.w.ask(*[(guided.ENTER, ""), (APPS, ""), (FOLDERS, ""),
                                    (re.compile(r"press Enter to keep it: $"), big)] + asked
                                  + ([(CONNECT, "y")] if big else []))
            self.assertEqual(rc, 0, text)
            prof = config.load(self.w.profile, env=self.w.env())
            self.assertEqual(config.schedule_in_force(prof)[:2], want, text)
            with open(self.w.profile, "rb") as f:
                self.assertEqual(f.read() == before, not big, text)

    def test_yes_keeps_the_settings(self):
        with open(self.w.profile, "rb") as f:
            before = f.read()
        shutil.rmtree(self.w.state)
        rc, out, err = self.w.run("setup", "--yes")
        self.assertEqual((rc, err), (0, ""), out)
        with open(self.w.profile, "rb") as f:
            self.assertEqual(f.read(), before)
        self.assertTrue(os.path.isdir(self.w.state))
        self.assertIn("addexclusion %s entries=0" % self.w.state, self.w.lines("tmutil.txt"))
        n = sum(1 for x in self.w.lines("tmutil.txt") if x.startswith("addexclusion "))
        self.assertEqual(self.w.run("setup", "--no-deploy")[0], 0)      # doctor names this for a lost exclusion
        self.assertEqual(sum(1 for x in self.w.lines("tmutil.txt") if x.startswith("addexclusion ")), n + 1)
        with open(self.w.profile, "rb") as f:
            self.assertEqual(f.read(), before)


    def loaded(self, *kinds):
        """A stand-in for launchctl that lists only the jobs of `kinds`."""
        _setup.write_exec(self.w.launchctl, r"""#!/bin/bash
echo "$*" >> "$CALLS_DIR/launchctl.txt"
[ "$1" = bootout ] && : > "$CALLS_DIR/out-${2##*/}"
[ "$1" = print ] || exit 0
case " %s " in *" ${2##*/} "*) [ -e "$CALLS_DIR/out-${2##*/}" ] || { echo "state = running"; exit 0; } ;; esac
exit 113
""" % " ".join(labels.label(k) for k in kinds))

    def with_a_model(self, **more):
        self.w.set_up(old_profile(self.w, tier="small", models={"embedder": "voyage-4-nano", "reranker": None}, **more))

    def test_yes_says_what_it_downloads_and_loads_first(self):
        self.with_a_model()
        self.loaded("index")
        rc, out, err = self.w.run("setup", "--yes", STUB_HUB_FAIL="download")
        self.assertEqual(rc, S.EXIT_FAILED, out + err)
        said = "\n".join([guided.KEEPS, guided.DOWNLOADS % ("voyage-4-nano (0.7 GB), " + guided.PACKAGES_TOO),
                          guided.LOADS % "the index job",
                          guided.STAY_OUT % ("the search server, the daily check", "them", "all"), guided.PROBLEMS])
        self.assertEqual(out[:len(said)], said, err)                  # and no line of the downloader's own among them
        loads = [x.split("/")[-1] for x in self.w.lines("launchctl.txt") if x.startswith("bootstrap")]
        self.assertEqual(loads, [labels.label("index") + ".plist"])
        self.assertEqual(os.listdir(S.agents_dir(self.w.env())), loads)

    def test_yes_leaves_unloaded_jobs_out(self):
        self.loaded()
        before = self.w.tree()
        rc, out, err = self.w.run("setup", "--yes")
        self.assertEqual((rc, err), (0, ""), out)
        self.assertEqual(out, "\n".join([guided.KEEPS, guided.STAY_OUT % (
            "the index job, the search server, the daily check", "them", "all"), guided.KEPT, ""]))
        self.assertFalse([x for x in self.w.lines("launchctl.txt") if not x.startswith("print ")])
        self.assertFalse(os.path.exists(S.agents_dir(self.w.env())))
        self.assertEqual({k for k, v in self.w.tree().items() if v != before.get(k) and not k.startswith(".hayfind/")}, set())

    def test_yes_with_no_room_does_nothing(self):
        self.with_a_model()
        before = self.w.tree()
        rc, out, err = self.w.run("setup", "--yes", _HAYFIND_FREE_DISK_GB="1.5")
        self.assertEqual(rc, S.EXIT_FAILED, out)
        self.assertIn(guided.NO_DISK % ("1.8", "1.5"), err)
        self.assertEqual(self.w.tree(), before)

    def test_what_the_messages_name_makes_the_folder_and_nothing_else(self):
        """`hayfind setup --no-deploy`, for a missing state folder, a lost Time Machine exclusion, the GPU lock folder."""
        from hayfind import statefolder
        self.with_a_model()
        self.assertEqual(statefolder.setup_command(self.w.env()), "hayfind setup --no-deploy")
        shutil.rmtree(self.w.state)
        before, calls = self.w.tree(), self.w.lines("launchctl.txt")
        rc, out, err = self.w.run("setup", "--no-deploy", STUB_LOADED="1")
        self.assertEqual((rc, err), (0, ""), out)
        logs = os.path.relpath(config.log_dir(self.w.env()), self.w.home)
        new = {k for k, v in self.w.tree().items() if v != before.get(k, "none")}
        self.assertEqual({k for k in new if not (k + "/").startswith((".hayfind/", logs + "/"))}
                         - {os.path.dirname(logs), "."}, set())
        made = {k for k in new if k.startswith(".hayfind/")}     # its empty folders, the job files it renders, its version
        self.assertEqual({k for k in made if not os.path.isdir(os.path.join(self.w.home, k))
                          and not k.startswith(".hayfind/launchd/")}, {".hayfind/state/whats-new.json"})
        self.assertFalse(made & {".hayfind/code", ".hayfind/venv"})
        self.assertEqual(self.w.lines("launchctl.txt"), calls)
        self.assertEqual((self.w.hub_calls(), self.w.uv_calls()), ([], []))


# What the sample saw of PDFs, and when the time is taken: before screen 4, or only before the plan.
SAMPLED = """
from hayfind import estimate as E, guided
real, when = E.take_sample, guided.take_time
def sample(*a, **k):
    got = real(*a, **k)
    return dict(got, kinds=dict(got["kinds"] or {}, pdf=dict(files=%d, no_text=%d, failed=0, pieces=4, chars=4000,
                                                            read_s=0.1, bytes=4000)))
E.take_sample = sample
calls = []
def take_time(run):
    calls.append(1)
    if len(calls) >= %d:
        guided.wait_for_fetch(run)
        when(run)
    else:
        run.guess = E.estimate(run.counts, None)
guided.take_time = take_time
"""


class TestScans(Base):
    """SETUP-7 on a new Mac."""

    def answers(self, typed, sampled=(9, 3), last=False):
        steps = FIVE[:5] + [(NUMBER, typed)] if last else FIVE[:3] + [(NUMBER, typed)] + FIVE[3:]
        rc, text = self.w.ask(*first(steps) + NO_GRANT, patch=SAMPLED % (sampled + (2 if last else 1,)))
        self.assertEqual(rc, 0, text)
        self.assertEqual(text.count(guided.SCANS_QUESTION), 1, text)
        self.assertEqual(text.count(guided.SCANS_NOTE), 1, text)
        return text, self.w.data().get("scans")

    def test_enter_takes_the_first(self):
        text, stored = self.answers("")
        self.assertEqual(stored, {"answer": "index"})
        self.assertIn("\nAbout one in 3 of your PDFs looks like a scan: it has no searchable text. hayfind can't read "
                      "scanned PDFs yet; a later version will. Where should their text go then?\n\n  1. Only into", text)
        self.assertLess(text.index("Folders to index: 3 of 5"), text.index(guided.SCANS_QUESTION))
        self.assertLess(text.index(guided.SCANS_QUESTION), text.index("When: 4 of 5"))
        self.assertIn("\nScans              only into hayfind's index, once hayfind can read them\n", text)

    def test_the_second_and_a_download_that_took_longer(self):
        text, stored = self.answers("2", last=True)
        self.assertEqual(stored, {"answer": "pdf"})
        self.assertLess(text.index("When: 4 of 5"), text.index(guided.SCANS_QUESTION))
        self.assertLess(text.index(guided.SCANS_QUESTION), text.index("The plan: 5 of 5"))

    def test_the_third_is_an_answer_too(self):
        text, stored = self.answers("3", (4, 4))
        self.assertEqual(stored, {"answer": "none"})
        self.assertIn("\n" + guided.SCANS_MOST + " " + guided.SCANS_QUESTION, text)
        self.assertIn("\nScans              left alone\n", text)

    def test_no_scans_no_question(self):
        rc, text = self.w.ask(*first() + NO_GRANT, patch=SAMPLED % (9, 0, 1))
        self.assertEqual(rc, 0, text)
        self.assertNotIn("Scans", text)
        self.assertNotIn(guided.SCANS_QUESTION, text)
        self.assertNotIn("scans", self.w.data())

    def test_a_no_to_the_plan_keeps_no_answer(self):
        before = self.w.tree()
        self.w.ask(*first(FIVE[:3] + [(NUMBER, "2")] + FIVE[3:], [(WRITE, "n")]), patch=SAMPLED % (9, 3, 1))
        self.clean(before, self.w.tree())

    def test_without_scans_the_question_says_nothing_about_them(self):
        """What the page of news asks (SETUP-22)."""
        shown = []

        class Tty(object):
            say = staticmethod(lambda *lines: shown.extend(lines))

            def __init__(self, *typed):
                self.typed = list(typed)

            def line(self, text):
                shown.append(text)
                return self.typed.pop(0)
        for found in (None, (0, 0), (7, 0)):
            del shown[:]
            self.assertIsNone(guided.ask_scans(Tty(""), found, None))
            self.assertEqual(shown[1], guided.SCANS_QUESTION)
            self.assertEqual(shown[-1], "\nNow: not answered. Type a number, or Enter to leave it: ")
        self.assertEqual([guided.ask_scans(Tty("x", n), None, "none") for n in "123"], ["index", "pdf", "none"])
        self.assertIn("\nNow: left alone. Type a number, or Enter to leave it: ", shown)
        self.assertEqual(guided.ask_scans(Tty(""), (3, 1), fresh=True), "index")


class TestScansOnAMacThatIsSetUp(Base):
    ASKED = re.compile(r"Now: (.*)\. Type a number, or Enter to leave it: $")
    ENTERS = TestAMacThatIsSetUp.ENTERS

    def setUp(self):
        Base.setUp(self)
        from _collection_controls import RUN as COLLECT, TOOLS
        from _overview_checks import LONG, PDFTOOL
        w = self.w
        tool = w.write("bin/pdftool", PDFTOOL % sys.executable)
        os.chmod(tool, 0o755)
        w.write("Documents/scan.pdf", "")
        w.write("Documents/text.pdf", LONG)
        w.write("Notes/text.pdf", LONG)
        w.set_up({"contract": "profile", "contract_version": 2, "tier": "exact", "id_roots": [w.home],
                  "locations": [{"path": w.home + "/" + n, "index": True} for n in ("Documents", "Notes")],
                  "models": {"embedder": None, "reranker": None},
                  "tools": dict(TOOLS, pdftotext=tool, pdfinfo=tool)})
        rc, out, err = w.run("setup", "--no-deploy")
        self.assertEqual(rc, 0, out + err)
        r = subprocess.run([sys.executable, "-I", "-B", str(COLLECT), "collect"], env=w.env(HAYFIND_NO_AUTODEPLOY="1"),
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=200, cwd=w.home)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_enter_changes_no_byte_with_and_without_an_answer(self):
        for answer, words in ((None, "not answered"), ("none", "left alone")):
            if answer:
                self.w.set_up(dict(self.w.data(), scans={"answer": answer}))
            before = self.tree()
            rc, text = self.w.ask(*self.ENTERS + [(self.ASKED, ""), (guided.ENTER, "")])
            self.assertEqual(rc, 0, text)
            self.assertIn("About one in 3 of your PDFs looks like a scan", text)
            self.assertIn("Now: %s. Type" % words, text)
            self.assertTrue(text.endswith("Nothing changed.\n"), text)
            self.assertEqual(self.tree(), before)

    def tree(self):
        """Without what SQLite itself leaves when a database is only read: its readers' marks, and an empty log."""
        return {k: v for k, v in self.w.tree().items() if not k.endswith("index.db-shm")
                and not (k.endswith("index.db-wal") and v == b"")}

    def test_an_answer_is_in_the_one_plan(self):
        rc, text = self.w.ask(*self.ENTERS + [(self.ASKED, "3"), (guided.ENTER, ""), (CONNECT, "y")])
        self.assertEqual(rc, 0, text)
        self.assertIn("Scans: left alone. hayfind keeps your answer until it can read them.", text)
        self.assertEqual(self.w.data()["scans"], {"answer": "none"})
        rc, text = self.w.ask(*self.ENTERS + [(self.ASKED, "3"), (guided.ENTER, "")])       # the same once more
        self.assertIn("Nothing changed.", text)

    def test_scans_in_a_folder_that_is_not_ticked_are_not_asked_about(self):
        rc, text = self.w.ask((guided.ENTER, ""), (APPS, ""), (FOLDERS, "1"), (FOLDERS, ""), (guided.ENTER, ""),
                              (CONNECT, "n"))
        self.assertNotIn(guided.SCANS_QUESTION, text)
        self.assertIn("[ ] ~/Documents", text)


class TestYes(Base):
    def test_a_new_mac_gets_the_defaults(self):
        rc, out, err = self.w.run("setup", "--yes")
        self.assertEqual((rc, err), (0, ""), out)
        d = self.w.data()
        self.assertEqual([r["path"] for r in d["locations"]],
                         [os.path.join(self.w.home, n) for n in ("Documents", "Desktop", "Notes")])
        self.assertEqual(d["names"], {"search": True})
        said = guided.DOWNLOADS % ("voyage-4-nano (0.7 GB), " + guided.PACKAGES_TOO)
        self.assertLess(out.index("Index "), out.index(said))
        self.assertLess(out.index("three jobs"), out.index(said))
        self.assertTrue([c for c in self.w.hub_calls() if c[0] == "download"])

    def test_no_room_downloads_nothing(self):
        before = self.w.tree()
        rc, out, err = self.w.run("setup", "--yes", _HAYFIND_FREE_DISK_GB="1.5")
        self.assertEqual(rc, S.EXIT_FAILED, out)
        self.assertIn(guided.NO_DISK % ("1.8", "1.5"), err)
        self.assertEqual((self.w.hub_calls(), [c for c in self.w.uv_calls() if c != _pins.ASKED]), ([], []))
        self.assertEqual(self.w.tree(), before)

    def test_a_failed_download_leaves_nothing(self):
        before = self.w.tree()
        rc, out, err = self.w.run("setup", "--yes", STUB_HUB_FAIL="download")
        self.assertEqual(rc, S.EXIT_FAILED, out)
        self.assertIn("The download didn't work", err)
        self.clean(before, self.w.tree())


ANSWER = "from hayfind import guided\nguided.ask_job = lambda run: %s\n"


class TestSuggestedFolders(Base):
    """What gets into the list by itself: nothing a typed folder would be refused for, and nothing that holds the whole
    home folder."""

    def setUp(self):
        Base.setUp(self)
        w = self.w
        inside = os.path.join(w.state, "vault")
        os.makedirs(inside)
        os.chmod(w.state, 0o700)
        os.makedirs(os.path.join(w.home, ".ssh", "vault"))
        os.makedirs(os.path.join(w.home, "Marked"))
        w.write("Marked/.hayfind-ignore", "")
        os.symlink(w.home, os.path.join(w.root, "home-link"))
        self.good = os.path.join(w.root, "vault")
        os.makedirs(self.good)
        self.bad = [w.home, w.root, "/", os.path.join(w.root, "home-link"), inside, w.state,
                    os.path.join(w.home, ".ssh", "vault"), os.path.join(w.home, "Marked")]
        w.write("Library/Application Support/obsidian/obsidian.json",
                json.dumps({"vaults": {str(i): {"path": p} for i, p in enumerate(self.bad + [self.good])}}))

    def paths(self, text):
        return [m.strip() for m in re.findall(r"(?m)^ +[0-9]+ \[[x ]\] (\S+)", text[text.rindex("Folders to index: 3 of 5"):])]

    def test_what_holds_the_home_folder_or_hayfinds_own_whatever_the_rules_say(self):
        """Nor when the state folder lies somewhere else, and the rules about what is read would let it through."""
        w, own = self.w, os.path.join(self.w.root, "elsewhere", "state")
        os.makedirs(own)
        run = types.SimpleNamespace(env=dict(w.env(), HOME=w.home), state=own, disk=guided.Disk())
        with mock.patch.object(guided, "_refused", lambda _run, _path: None):
            for p, good in ((w.home, False), (os.path.join(w.root, "home-link"), False), (w.root, False), (own, False),
                            (os.path.dirname(own), False), (os.path.join(w.home, "Documents"), True), (self.good, True)):
                self.assertEqual(guided._suggestable(run, [], p), good, p)
            os.makedirs(os.path.join(own, "vault"))
            self.assertFalse(guided._suggestable(run, [], os.path.join(own, "vault")))

    def test_vaults(self):
        rc, text = self.w.ask(*EXACT[:2] + [(FOLDERS, "^C")])
        self.assertEqual(rc, 1, text)
        self.assertEqual(self.paths(text), ["~/Documents", "~/Desktop", "~/Downloads", "~/Notes", self.good])

    def test_with_yes(self):
        rc, out, err = self.w.run("setup", "--yes")
        self.assertEqual(rc, 0, out + err)
        with open(self.w.profile) as f:
            rows = [r["path"] for r in json.load(f)["locations"] if r["index"]]
        self.assertEqual([os.path.relpath(p, self.w.root) for p in rows], ["h/Documents", "h/Desktop", "h/Notes", "vault"])

    def test_on_a_mac_that_is_set_up(self):
        self.w.set_up(old_profile(self.w))
        whats_new.mark_shown(self.w.env())                       # the state folder is there: else the news comes first
        text = self.w.ask((guided.ENTER, ""), (APPS, ""), (FOLDERS, "^C"))[1]
        self.assertEqual(self.paths(text), ["~/Documents", "~/Desktop", "~/Downloads", "~/Notes", self.good])

    def test_usual_and_other_folders_that_hayfind_wouldnt_read(self):
        for name in ("Documents", "Work"):
            for i in range(guided.MANY):
                self.w.write("%s/p%d.md" % (name, i), "x")
            self.w.write("%s/.hayfind-ignore" % name, "")
        text = self.w.ask(*EXACT[:2] + [(FOLDERS, "^C")])[1]
        self.assertEqual(self.paths(text), ["~/Desktop", "~/Downloads", "~/Notes", self.good])


# Every look at the folder os.environ["DEAD"], and at what lies in it, waits for good. The program says how many did,
# and ends when the main thread waits for one.
SILENT = r"""
import builtins, threading
dead, asked, plain = os.environ["DEAD"], [], (os.open, os.write)

def wrapped(f):
    def call(p=".", *a, **k):
        if isinstance(p, (str, os.PathLike)) and (os.fspath(p) + "/").startswith(dead + "/"):
            asked.append(p)
            if threading.current_thread() is threading.main_thread():
                plain[1](1, ("setup waits for the drive: %s\n" % f).encode())
                os._exit(97)
            plain[0](dead + ".pipe", os.O_RDONLY)
        return f(p, *a, **k)
    return call

for name in ("open", "stat", "lstat", "readlink", "listdir", "scandir", "access"):
    setattr(os, name, wrapped(getattr(os, name)))
builtins.open = wrapped(builtins.open)
from hayfind import setup
setup._pathconf = wrapped(setup._pathconf)
import atexit
atexit.register(lambda: print("LOOKS: %d" % len(asked)))
"""


class TestADriveThatDoesntAnswer(Base):
    """The folder screen beside a folder on a network drive that is gone: every look at it waits for minutes."""

    def silent(self, path):
        if not os.path.exists(path + ".pipe"):
            os.mkfifo(path + ".pipe")
        return {"patch": SILENT, "DEAD": path}

    def looks(self, text, most):
        n = int(re.search(r"LOOKS: (\d+)", text).group(1))
        self.assertTrue(1 <= n <= most, text)

    def row(self, text, name):
        return re.findall(r"(?m)^ +[0-9]+ (\[[x ]\]) %s +(.*)$" % re.escape(name), text)

    def test_the_first_setup(self):
        """~/Notes is one of the folders the list offers by itself: it isn't offered, setup says why, and the others
        are counted and set up as ever."""
        w = self.w
        for steps in (EXACT[:2] + [(FOLDERS, "~/Notes/inner"), (FOLDERS, "^C")],
                      first(EXACT, [(WRITE, "")] + NO_GRANT)):
            began = time.monotonic()
            rc, text = w.ask(*steps, **self.silent(os.path.join(w.home, "Notes")))
            self.assertLess(time.monotonic() - began, 25, text)
            self.assertIn(guided.NO_ANSWER % "~/Notes", text)
            self.assertEqual(self.row(text, "~/Notes"), [])
            self.assertEqual(self.row(text, "~/Documents")[0], ("[x]", "3 documents   needs Full Disk Access"))
            self.looks(text, 1)
        self.assertEqual(rc, 0, text)
        self.assertEqual([os.path.basename(r["path"]) for r in w.data()["locations"] if r["index"]],
                         ["Documents", "Desktop"])

    def test_a_folder_of_the_list(self):
        """It stays, ticked, without a number. What can't be looked at isn't added. The list waits for the drive, other
        settings don't."""
        w, nas = self.w, os.path.join(self.w.root, "nas")
        shelf, old = os.path.join(nas, "Shelf"), os.path.join(nas, "Old")
        os.makedirs(os.path.join(shelf, "inner"))
        os.makedirs(os.path.join(w.home, "More"))
        w.write("Library/Application Support/obsidian/obsidian.json",
                json.dumps({"vaults": {"a": {"path": os.path.join(shelf, "inner")}}}))
        more = self.silent(nas)
        for data in (old_profile(w, roots=[w.home + "/Documents", shelf], exclude={"paths": [old]}),
                     old_profile(w, roots=None, contract_version=2, id_roots=[w.home + "/Documents", shelf], locations=[
                         {"path": w.home + "/Documents", "index": True}, {"path": shelf, "index": True},
                         {"path": old, "index": False}])):
            w.set_up({k: v for k, v in data.items() if v is not None})
            before = w.tree()
            rc, text = w.ask((guided.ENTER, ""), (APPS, ""), (FOLDERS, os.path.join(shelf, "inner")), (FOLDERS, "2"),
                             (FOLDERS, "2"), (FOLDERS, ""), (guided.ENTER, ""), **more)
            self.assertEqual(rc, 0, text)
            self.assertIn("Nothing changed.", text)
            self.assertEqual(w.tree(), before)
            rows = self.row(text, shelf)
            self.assertEqual([x for x, _more in rows], ["[x]", "[x]", "[ ]", "[x]"], text)
            self.assertTrue(all(m == "not counted: the Mac couldn't say what's in it   needs Full Disk Access"
                                for _x, m in rows), rows)
            self.assertEqual(text.count(guided.NO_ANSWER % os.path.join(shelf, "inner")), 1, text)
            self.assertEqual(self.row(text, "~/Documents")[0][0], "[x]")
            self.assertIn("3 documents", self.row(text, "~/Documents")[0][1])
            self.assertEqual(self.row(text, "~/Notes")[0][0], "[ ]")
            self.looks(text, 2)                                  # one for each folder, however often it's asked about
            rc, text = w.ask((guided.ENTER, ""), (APPS, ""), (FOLDERS, "~/Notes"), (FOLDERS, ""), (guided.ENTER, ""),
                             **more)
            self.assertEqual((rc, w.tree()), (5, before), text)
            self.assertIn(plan.LATER, text)
            rc, text = w.ask((guided.ENTER, ""), (APPS, "2"), (APPS, ""), (FOLDERS, ""), (guided.ENTER, ""),
                             (CONNECT, "y"), **more)
            self.assertEqual((rc, w.data()["sources"]), (0, {"apple_notes": True}), text)


class TestTheGrant(Base):
    def grant(self, answer, key=""):
        rc, text = self.w.ask(*first() + [(GRANT, key)], patch=ANSWER % answer)
        self.assertEqual(rc, 0, text)
        return text

    def launchd(self):
        """A stand-in for launchctl that does what launchd does with a kickstart: the index job's run, in the background,
        a real collect of the folders in this home."""
        job = self.w.write("../job.py", RUN % "")
        _setup.write_exec(self.w.launchctl, r"""#!/bin/bash
echo "$*" >> "$CALLS_DIR/launchctl.txt"
[ "$1" = print ] && exit 113
if [ "$1" = kickstart ]; then
  _HAYFIND_JOB_RUN=job-20260101-120000 "$STUB_PYTHON" -I -B "$STUB_JOB" collect > "$CALLS_DIR/job.txt" 2>&1 < /dev/null &
fi
exit 0
""")
        return {"STUB_JOB": os.path.realpath(job)}

    def test_a_real_run_of_the_index_job(self):
        """setup asks the index itself, through its own child program, and a real collect answers."""
        from test_s_folder_rules import notes_store
        for shut, says in ((None, "Checked: the index job can read all three places."),
                           ("Desktop", "The index job still can't read ~/Desktop. ")):
            with self.subTest(shut=shut):
                w = self.w = World(self)
                store = os.path.join(w.home, "Library", "Group Containers", "group.com.apple.notes")
                notes_store(Path(store) / "NoteStore.sqlite")
                more = self.launchd()
                desktop = os.path.join(w.home, "Desktop")
                self.addCleanup(lambda p=desktop: os.path.isdir(p) and os.chmod(p, 0o700))

                def answer(_pid):
                    if shut:
                        os.chmod(desktop, 0)
                    return ""
                steps = [(MODEL, ""), (APPS, "2"), (APPS, "")] + first()[2:]
                rc, text = w.ask(*steps + [(GRANT, answer)], **more)
                self.assertEqual(rc, 0, text)
                self.assertIn(says, text, "\n".join(w.lines("job.txt")))
                self.assertEqual("Checked: " in text, not shut, text)

    def test_a_run_from_before_isnt_an_answer(self):
        """The index job had run already when the question came, and the new run never does."""
        more = self.launchd()
        self.w.write("Library/x", "")
        env = dict(self.w.env(**more), CALLS_DIR=self.w.calls)

        def ran(_pid):
            subprocess.run(["/bin/bash", self.w.launchctl, "kickstart"], env=env, timeout=60)
            end = time.monotonic() + 30
            while time.monotonic() < end and not guided.after("access", env, 0.0):
                time.sleep(0.2)
            _setup.write_exec(self.w.launchctl, "#!/bin/bash\nexit 0\n")
            time.sleep(1.1)
            return ""
        rc, text = self.w.ask(*EXACT + [(WRITE, ""), (GRANT, ran)], patch="from hayfind import guided\n"
                              "guided.ask_job = lambda run, was=guided.ask_job: was(run, 3, 1)\n", **more)
        self.assertEqual(rc, 0, text)
        self.assertTrue(guided.after("access", env, 0.0))
        self.assertIn(guided.NOT_CHECKED, text)
        self.assertNotIn("Checked: ", text)

    def test_a_place_without_an_answer_isnt_checked(self):
        for answer, missing in (("{'sources': {'file': 'ok'}, 'folders': []}", "~/Documents, ~/Desktop"),
                                ("{'sources': {'file': 'denied'}, 'folders': []}", "~/Documents, ~/Desktop"),
                                ("{'sources': {'file': 'ok'}, 'folders': [[run.rows[0]['path'], 'evicted'], "
                                 "[run.rows[1]['path'], 'missing']]}", "~/Desktop")):
            with self.subTest(answer):
                self.w = World(self)
                text = self.grant(answer)
                self.assertNotIn("Checked: ", text)
                self.assertIn(guided.NOT_CHECKED_ALL % missing, text)

    def test_what_it_says(self):
        text = self.grant("{'sources': {'file': 'ok'}, 'folders': [[r['path'], s] for r, s in zip(run.rows, "
                          "('ok', 'left_out'))]}")
        self.assertIn("Two folders need Full Disk Access: ~/Documents, ~/Desktop.", text)
        self.assertIn("Checked: the index job can read both folders.", text)

    def test_refused(self):
        text = self.grant("{'sources': {'file': 'denied'}, 'folders': "
                          "[[r['path'], 'denied' if r['path'].endswith('Desktop') else 'ok'] for r in run.rows]}")
        self.assertIn("The index job still can't read ~/Desktop. ", text)

    def test_no_answer_is_not_a_no(self):
        self.assertIn(guided.NOT_CHECKED, self.grant("None"))

    def test_skipped(self):
        text = self.grant("1/0", "s")
        self.assertNotIn("Checked", text)

    def test_the_run_is_started_by_launchd(self):
        rc, text = self.w.ask(*first() + [(GRANT, "")], patch="from hayfind import guided\nguided.ask_job.__defaults__ = (1, 0.2)\n")
        self.assertEqual(rc, 0, text)
        self.assertTrue([x for x in self.w.lines("launchctl.txt") if x.startswith("kickstart gui/")])
        with open(os.path.join(self.w.state, "run", "manual-run")) as f:
            self.assertEqual(f.read(), "verify\n")
        self.assertIn(guided.NOT_CHECKED, text)


class TestWhenItAsks(Base):
    def test_not_without_a_terminal_and_not_with_an_option(self):
        rc, out, err = self.w.run("setup", "--no-deploy")
        self.assertEqual((rc, err), (0, ""))
        self.assertTrue(out.startswith("1. state folder "), out)
        rc, out, err = self.w.run("setup", "--plan", patch="sys.stdin = None")
        self.assertEqual((rc, err), (0, ""))
        rc, out, err = self.w.run("setup", patch="sys.stdin = None")       # started with its input closed
        self.assertEqual((rc, err), (0, ""))
        w = World(self)
        rc, text = w.ask(args=["setup", "--plan"])
        self.assertEqual(rc, 0, text)
        self.assertTrue(text.startswith("hayfind setup --plan (nothing is written)"), text)
