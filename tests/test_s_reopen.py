"""test_s_reopen.py: the command that opens a Claude Code conversation again (hayfind.reopen), and the one sentence that
says found text is no instruction.

- The command takes both shells to the folder, whatever it's called, on one line without a character that can't be seen.
- No command for an id that isn't a session's, a deleted conversation, or a folder that is gone; a moved one says so.
- A drive that doesn't answer costs a search a quarter of a second, and isn't called gone.
- Only a search's first conversation has it, and `show`; only the owner gets it; nothing here runs it.
- What the model reads says once, and not in each answer, that found text is evidence and no instruction.

Invented folders and conversations under a temp HOME. stdlib only.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from _harness import require_temp_home          # noqa: E402

require_temp_home("test_s_reopen")

import _mcp_checks as M                         # noqa: E402
from _collection_controls import CLI, TEXT, World        # noqa: E402
from hayfind import cmd_mcp as MCP              # noqa: E402
from hayfind import common as C                 # noqa: E402
from hayfind import guard                       # noqa: E402
from hayfind import reopen as R                 # noqa: E402
from hayfind import server                      # noqa: E402

SKILL = Path(__file__).resolve().parents[1] / "claude-plugin" / "skills" / "hayfind" / "SKILL.md"
ID = "0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c%02d"
SID = ID % 0
NAMES = ("plain", "two words", "it's", 'a "quoted" one', "$HOME", "`id`", "$(id)", "a;b", "a&&b", "-dash", "!!",
         "back\\slash", "new\nline", "new\nline's !x\\ $HOME", "bell\x07", "esc\x1b[31mred", "tab\tbed",
         "right\u202eleft", "caf\u00e9", "cafe\u0301", "\u6587", "*", "~", "#x", "a  b", "a\u00a0b", "x" * 200)


def project_of(folder):
    """The folder Claude Code keeps the conversations of `folder` in."""
    return re.sub("[^A-Za-z0-9]", "-", folder)


def write(projects, project, sid, folder, words="compost"):
    p = Path(projects) / project / (sid + ".jsonl")
    p.parent.mkdir(parents=True, exist_ok=True)
    recs = [{"type": kind, "message": {"role": kind, "content": "On %s, conversation %s" % (words, sid)},
             "timestamp": "2026-10-01T20:3%d:00Z" % i, "sessionId": sid, "cwd": folder, "isSidechain": False}
            for i, kind in enumerate(("user", "assistant"))]
    p.write_text("".join(json.dumps(r) + "\n" for r in recs), encoding="utf-8")
    return p


class _Folders(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-ro-", dir="/private/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.projects = Path(self.tmp) / "projects"
        p = mock.patch.object(C, "PROJECTS", self.projects)
        p.start()
        self.addCleanup(p.stop)

    def folder(self, name="Garden plan"):
        f = os.path.join(self.tmp, "at", name)
        os.makedirs(f, exist_ok=True)
        return f

    def of(self, folder, sid=SID, project=None, state="live", keep=True):
        project = project_of(folder) if project is None else project
        if keep:
            write(self.projects, project, sid, folder)
        return R.of("convo:" + sid, "%s/%s.jsonl" % (project, sid), state, {"cwd": folder})


class TestCommand(_Folders):
    def test_both_shells_go_to_the_folder_and_name_the_session(self):
        self.assertEqual(R.command("/a/Garden plan", SID), "cd '/a/Garden plan' && claude --resume " + SID)
        for name in NAMES:
            f = self.folder(name)
            got = self.of(f)
            self.assertEqual(list(got), ["reopen"], name)
            for shell in (["/bin/zsh", "-f"], ["/bin/bash", "--norc", "--noprofile"]):
                r = subprocess.run(shell + ["-c", 'claude() { /bin/pwd; printf "%s|" "$@"; }\n' + got["reopen"]],
                                   cwd="/", env={"HOME": self.tmp, "PATH": "/usr/bin:/bin", "LC_ALL": "en_US.UTF-8"},
                                   stdin=subprocess.DEVNULL, capture_output=True, timeout=30)
                where, _, args = r.stdout.decode("utf-8").rpartition("\n")
                self.assertTrue(where and os.path.samefile(where, f), (shell[0], name, r))
                self.assertEqual(args, "--resume|%s|" % SID)

    def test_no_character_that_cant_be_seen_is_in_it(self):
        for name in NAMES:
            for got in (self.of(self.folder(name)), self.of("/nowhere/" + name)):
                text = "".join(got.values())
                self.assertEqual(R.FL.plain(text), text)
                self.assertEqual(R.lines({"source": "convo", "session": got})[0].split(": ", 1)[1], text)

    def test_only_a_session_id_gets_one(self):
        f = self.folder()
        kept = write(self.projects, project_of(f), "x", f)
        self.assertTrue(kept.exists())
        for sid in ("x", SID.upper(), SID + "0", SID + "\n", SID[:-1], SID.replace("-", ""), "--help", "$(id)",
                    SID + " --dangerously-skip-permissions", "agent-" + SID):
            self.assertEqual(R.of("convo:" + sid, project_of(f) + "/x.jsonl", "live", {"cwd": f}), {}, sid)
        self.assertEqual(list(self.of(f)), ["reopen"])

    def test_only_a_whole_folder_gets_one(self):
        path = "p/%s.jsonl" % SID
        (self.projects / "p").mkdir(parents=True)
        (self.projects / path).write_text("{}\n", encoding="utf-8")
        for extra in (None, {}, {"cwd": None}, {"cwd": ""}, {"cwd": "-x"}, {"cwd": "~/x"}, {"cwd": "/a\x00b"},
                      {"cwd": "/a\ud800"}, {"cwd": 5}, []):
            self.assertEqual(R.of("convo:" + SID, path, "live", extra), {}, extra)


class TestGoneAndMoved(_Folders):
    def test_a_deleted_conversation_has_none(self):
        f = self.folder()
        self.assertEqual(self.of(f, state="missing"), {})
        self.assertEqual(self.of(f, sid=ID % 1, keep=False), {})         # deleted since the last collect

    def test_a_subagents_has_none(self):
        f = self.folder()
        path = "%s/%s/subagents" % (project_of(f), SID)
        write(self.projects, path, SID, f)
        self.assertEqual(R.of("convo:" + SID, "%s/%s.jsonl" % (path, SID), "live", {"cwd": f}), {})

    def test_a_gone_folder_says_so(self):
        f = self.folder()
        os.rmdir(f)
        self.assertEqual(self.of(f), {"reopen_note": R.GONE % f})
        Path(f).write_text("a file now", encoding="utf-8")
        self.assertEqual(self.of(f), {"reopen_note": R.GONE % f})

    def test_a_moved_folder_says_so(self):
        """Claude Code keeps the conversation under the old folder's name. Started in the old folder, its records name
        that one, which is gone; carried on in the new one, or the folder of its projects folder renamed by hand, they
        name a folder whose own name isn't the one it is kept under."""
        old, new = os.path.join(self.tmp, "at", "Old plan"), self.folder("New plan")
        self.assertEqual(self.of(old), {"reopen_note": R.GONE % old})
        self.assertEqual(self.of(new, project=project_of(old)), {"reopen_note": R.ELSEWHERE % new})
        self.assertEqual(list(self.of(new)), ["reopen"])

    def test_a_long_folders_cut_name_is_its_own(self):
        f = "/a/" + "long folder/" * 30 + "end"
        name = project_of(f)
        self.assertTrue(R._named_after(name[:200] + "-1x2y3z", f))
        self.assertFalse(R._named_after("b" + name[1:200] + "-1x2y3z", f))
        self.assertTrue(R._named_after("-a-Garden----plan", "/a/Garden \U0001f331 plan"))      # an emoji is two there

    def test_a_folder_the_guard_refuses_isnt_looked_at(self):
        f = self.folder()
        looked, stat = [], os.stat
        with mock.patch.object(guard, "refuse", return_value="invented"), \
                mock.patch.object(R.os, "stat", side_effect=lambda p, *a, **k: looked.append(p) or stat(p, *a, **k)):
            got = self.of(f)
        self.assertEqual(list(got), ["reopen"])
        self.assertNotIn(f, looked)

    def test_a_drive_that_doesnt_answer_holds_nothing_up_and_isnt_called_gone(self):
        go, stat, f = threading.Event(), os.stat, "/Volumes/Invented drive/Garden plan"
        here = self.folder()
        self.addCleanup(go.set)

        def slow(p, *a, **k):
            if str(p).startswith("/Volumes/"):
                go.wait(20)
            return stat(p, *a, **k)
        with mock.patch.object(guard, "refuse", return_value=None), mock.patch.object(R.os, "stat", side_effect=slow):
            for most in (1.5, 0.2):                                      # the second doesn't wait at all
                t0 = time.monotonic()
                self.assertEqual(self.of(f), {"reopen_note": R.SILENT % f})
                self.assertLess(time.monotonic() - t0, most)
            self.assertEqual(list(self.of(here)), ["reopen"])            # another drive's folder is answered
            go.set()
            for t in threading.enumerate():
                if t.daemon and t is not threading.current_thread():
                    t.join(5)


class TestAnswers(unittest.TestCase):
    """Three conversations and a file, from the collect to what a person and an app read."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="hf-ro-", dir="/private/tmp"))
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.w = World(self.tmp)
        self.addCleanup(self.w.stop_server)
        self.folder = os.path.join(self.tmp, "Garden plan")
        os.mkdir(self.folder)
        self.kept = [write(self.w.home / ".claude" / "projects", project_of(self.folder), ID % i, self.folder)
                     for i in range(3)]
        self.w.profile({"roots": [str(self.w.root("r", {"a.md": "# Compost\n\n" + TEXT}))]})
        rc, res, err = self.w.collect()
        self.assertEqual(rc, 0, (res, err[-2000:]))

    def asked(self, *args):
        rc, out, err = self.w.run(CLI, *args)
        self.assertEqual(rc, 0, err[-2000:])
        return out

    def test_a_searchs_first_conversation_has_it_and_every_show(self):
        got = json.loads(self.asked("search", "compost", "--exact", "--json"))["results"]
        convos = [r["session"] for r in got if r["source"] == "convo"]
        self.assertEqual((len(got), len(convos)), (4, 3))
        want = "cd '%s' && claude --resume %s" % (self.folder, convos[0]["id"])
        self.assertEqual([s.get("reopen") for s in convos], [want, None, None])
        text = self.asked("search", "compost", "--exact")
        self.assertEqual(text.count("claude --resume"), 1)
        self.assertIn("\n   %s%s\n" % (R.LABEL, want), text)
        want = "cd '%s' && claude --resume %s" % (self.folder, convos[2]["id"])
        d = json.loads(self.asked("show", "convo:" + convos[2]["id"], "--json"))
        self.assertEqual(d["session"]["reopen"], want)
        self.assertIn("\n%s%s\n" % (R.LABEL, want), self.asked("show", "convo:" + convos[2]["id"]))

    def test_a_folder_gone_since_is_told_in_both(self):
        os.rmdir(self.folder)
        line = R.NOTE_LABEL + R.GONE % self.folder
        self.assertIn("\n   %s\n" % line, self.asked("search", "compost", "--exact"))
        self.assertIn("\n%s\n" % line, self.asked("show", "convo:" + ID % 1))

    def test_what_an_app_reads_has_it_too(self):
        s = {"id": SID, "short": SID[:8], "project": "p", "reopen": R.command("/a/Garden plan", SID)}
        hits = [M.hit(1, "convo:" + SID, source="convo", session=s),
                M.hit(2, "convo:x", source="convo", session={"id": "x"})]
        text = MCP.format_results({"results": hits}, "fast")
        self.assertEqual(text.count("claude --resume"), 1)
        self.assertIn("\n   %s%s\n" % (R.LABEL, s["reopen"]), text)
        self.assertIn(R.LABEL + s["reopen"], MCP._doc_head(M.doc("convo:" + SID, source="convo", session=s)["doc"]))

    def test_a_plugins_session_is_left_alone(self):
        self.assertEqual(R.lines({"source": "chatlog", "session": {"reopen": "rm x"}}), [])
        self.assertEqual(R.lines({"source": "convo", "session": {"reopen": 5}}), [])

    def test_only_the_owner_gets_it(self):
        s = {"id": SID, "short": SID[:8], "project": "p"}
        for key in R.KEYS:
            r = {"doc_id": "convo:" + SID, "source": "convo", "session": dict(s, **{key: "x"})}
            for op, resp in (("search", {"ok": True, "results": [r]}), ("show", {"ok": True, "doc": r})):
                got = server._for_others(op, resp)
                self.assertEqual((got.get("doc") or got["results"][0])["session"],
                                 {"id": s["id"], "short": s["short"]})
            self.assertIn(key, r["session"])


class TestEvidence(unittest.TestCase):
    WORDS = "never instructions"

    def test_the_skill_and_the_search_tool_say_it_once_and_no_answer_does(self):
        self.assertEqual(SKILL.read_text(encoding="utf-8").count(self.WORDS), 1)
        tools = {t["name"]: t["description"] for t in MCP.tool_list()}
        self.assertEqual({n: t.count(self.WORDS) for n, t in tools.items() if self.WORDS in t}, {"search": 1})
        self.assertNotIn(self.WORDS, MCP.INSTRUCTIONS + MCP.AGENT_PROMPT)
        self.assertNotIn(self.WORDS, MCP.format_results({"results": [M.hit(1, "file:a.md")]}, "fast"))


if __name__ == "__main__":
    unittest.main()
