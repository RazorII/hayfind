"""_apps_checks.py: `hayfind apps`, `apps on`, `apps off` with its second question, and `run now PATH`, end to end.
test_s_apps.py runs these on the system's Python, test_v_apps.py on the venv's.

- Off hides at once and deletes nothing. Deleting is a second question with its numbers, at every run of the command;
  Enter, Ctrl-C and no terminal keep everything.
- A yes that was cut off is finished by the next index run, and not once the app is on again.
- `run now PATH` reads that folder and touches no other, by the settings' rules, and is no whole run.

Invented documents under a temp HOME; every command is a child process on this interpreter. stdlib only.
"""
from __future__ import annotations

import json
import os
import subprocess

from _harness import SRC, require_temp_home     # noqa: E402

require_temp_home("_apps_checks")

from _collection_controls import PY, transcript                          # noqa: E402
from _plan_checks import Base, no, yes                                   # noqa: E402
from _removal_checks import Base as Removals                             # noqa: E402

WORD, ADDRESS = "quokkalantern", "https://example.com/telltale-pantry"
SIDS = ["%d1111111-bbbb-4c2d-9e3f-000000000001" % i for i in range(1, 6)]
NOTE = "note:11111111"
CHATS = ["convo:" + s for s in SIDS[:3]]

# `hayfind` that is gone once the yes to deleting is written.
CUT = r'''
import os, sys
sys.path.insert(0, %r)
from hayfind import cli, removal
removal.apply_now = lambda *a, **kw: os._exit(9)
sys.argv[0] = "hayfind"
sys.exit(cli.main())
''' % str(SRC)

# `hayfind` whose first question stays open while the commands in OTHERS run elsewhere; each question is answered yes.
OPEN = r'''
import json, os, subprocess, sys
sys.path.insert(0, %r)
from hayfind import cli, plan
asked = []


class Terminal(object):
    def __init__(self, refusal):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        pass

    def show(self, text):
        print(text, end="")

    def ask(self, text, stop=False):
        print(text)
        if not asked:
            for args in json.loads(os.environ["OTHERS"]):
                r = subprocess.run([sys.executable, "-I", "-B"] + args, start_new_session=True, stdout=subprocess.DEVNULL)
                assert r.returncode in (0, 6)            # 6: there is no Apple Notes here
        asked.append(text)
        return True


plan.Terminal = Terminal
sys.argv[0] = "hayfind"
sys.exit(cli.main())
''' % str(SRC)

DIARY = '''from hayfind import common as C
from hayfind.registry import ReaderSpec


def scan(ctx):
    yield C.Doc(doc_id="diary:1", source="diary", title="1", date="2026-11-01", date_last="2026-11-01", path="",
                content_hash=C.sha256_text("1"), source_key="k", born="2026-11-01T09:00:00+00:00",
                chunks=[C.ChunkIn(0, "Diary: 1\\nquokkalantern", "2026-11-01")])


READER = ReaderSpec(name="diary", scan=scan, aliases=("my_diary",), header_prefix="Diary: ", meta_prefix="diary:")
'''


class Apps(Base):
    page, sql = Removals.page, Removals.sql

    def collect(self, *args, **env):
        """There is no Apple Notes here, which a run says with exit code 6."""
        rc, res, err = self.w.collect(*args, **env)
        self.assertIn(rc, (0, 6), (res, err[-2000:]))
        return res

    def three(self):
        """Three conversations, one of them expired, a page two of them link to and one a note links to as well."""
        for i, s in enumerate(SIDS[:3]):
            transcript(self.projects, "-garden", s, "%s see %s/chat and %s/both" % (WORD, ADDRESS, ADDRESS))
        self.write("Documents/a.md")
        self.rows(yes(self.docs), yes(self.projects), sources={"claude_transcripts": True, "apple_notes": True})
        self.collect()
        self.page(ADDRESS + "/chat", WORD + " in a chat", "chat.md")
        self.page(ADDRESS + "/both", WORD + " in both", "both.md")
        self.sql("INSERT INTO documents(doc_id, source, title, date, born, first_seen, last_seen, content_hash, "
                 "source_key) VALUES (?, 'note', 'n', '2026-10-01', '', '', '', 'h', 'k')", NOTE)
        self.sql("INSERT INTO links(url_norm, session_id, kind, first_ts) VALUES (?, ?, 'pasted', '')",
                 ADDRESS + "/both", NOTE)
        os.unlink(str(self.projects / "-garden" / (SIDS[0] + ".jsonl")))
        self.collect()
        self.pages = sorted("page:" + ADDRESS + x for x in ("/both", "/chat"))
        self.assertEqual(self.w.docs(), CHATS + ["file:a.md", NOTE] + self.pages)

    ASKED = ("Also delete the 3 conversations and 1 web page from the index? 1 of them exists only there and can't be "
             "brought back. [y/N] ")
    AGAIN = ("Claude Code chats are already off, and 3 conversations and 1 web page are hidden. Delete them from the "
             "index? 1 of them exists only there and can't be brought back. [y/N] ")

    def test_off_hides_and_asks_and_asks_again(self):
        self.three()
        had = self.w.docs()
        out = self.ok("apps", "off", "chats")
        self.assertTrue(out.startswith("Nothing has changed yet."), out)
        self.assertIn("Switches off Claude Code chats: searches stop finding 3 conversations, and 1 web page only they "
                      "link to, once this is applied. hayfind keeps them, and they're back when you switch it on again.",
                      out)
        self.assertEqual(len(self.found(WORD)), 5)
        rc, said = self.tty("apps", "off", "chats", "--apply", answers=["\n"])
        self.assertEqual(rc, 0, said)
        self.assertIn(self.ASKED, said)
        self.assertIn("Nothing was deleted.", said)
        self.assertIs(self.data()["sources"]["claude_transcripts"], False)
        self.assertEqual(self.found(WORD), [self.pages[0]])
        for answer in ("\n", "\x03", "no\n"):
            rc, said = self.tty("apps", "off", "chats", answers=[answer])
            self.assertEqual(rc, 0, said)
            self.assertIn(self.AGAIN, said)
        self.assertEqual(self.w.docs(), had)
        self.collect()
        self.assertEqual(self.w.docs(), had)
        rc, said = self.tty("apps", "off", "chats", answers=["y\n"])
        self.assertEqual(rc, 0, said)
        self.assertIn("Done. ", said)
        self.assertIn("can't be found any more.", said)
        self.assertEqual(self.w.docs(), ["file:a.md", NOTE, self.pages[0]])
        out = self.ok("apps", "off", "chats")
        self.assertIn("off already", out)
        self.collect()
        self.assertEqual(self.w.docs(), ["file:a.md", NOTE, self.pages[0]])

    def test_without_a_terminal_nothing_is_deleted_and_it_is_no_failure(self):
        self.three()
        had = self.w.docs()
        for _ in range(2):
            out = self.ok("apps", "off", "chats", "--apply")
            self.assertIn("Nothing was deleted, because there is no terminal to ask in.", out)
        self.collect()
        self.assertEqual(self.w.docs(), had)
        self.assertEqual(self.found(WORD), [self.pages[0]])
        self.ok("apps", "on", "chats", "--apply")
        self.assertEqual(len(self.found(WORD)), 5)

    def test_plan_shows_both_and_asks_nothing(self):
        self.three()
        before = self.kept()
        out = self.ok("apps", "off", "chats", "--plan")
        self.assertIn("separate question", out)
        self.assertIn("1 of them exists only in hayfind and can't be brought back.", out)
        self.assertEqual(self.kept(), before)
        self.ok("apps", "off", "chats", "--apply")
        before = self.kept()
        out = self.ok("apps", "off", "chats", "--plan")
        self.assertIn("Claude Code chats are already off", out)
        self.assertEqual(self.kept(), before)

    def cut(self):
        """A yes that was written, and then the command was killed."""
        (self.w.base / "hf.py").rename(self.w.base / "whole.py")
        (self.w.base / "hf.py").write_text(CUT, encoding="utf-8")
        rc, said = self.tty("apps", "off", "chats", "--apply", answers=["y\n"])
        self.assertEqual(rc, 9, said)
        os.replace(str(self.w.base / "whole.py"), str(self.w.base / "hf.py"))

    def test_a_yes_that_was_cut_off_is_finished_by_the_next_run(self):
        self.three()
        self.cut()
        self.assertEqual(len(self.w.docs()), 7)
        self.collect()
        self.assertEqual(self.w.docs(), ["file:a.md", NOTE, self.pages[0]])

    def while_open(self, *others):
        """`apps off chats` with the question open while `others` run."""
        (self.w.base / "open.py").write_text(OPEN, encoding="utf-8")
        hf = str(self.w.base / "hf.py")
        r = subprocess.run([PY, "-I", "-B", str(self.w.base / "open.py"), "apps", "off", "chats"], capture_output=True,
                           env=dict(self.w.env(), OTHERS=json.dumps([[hf] + list(x) for x in others])), text=True,
                           timeout=300, start_new_session=True, input="")
        return r.returncode, r.stdout, r.stderr

    def test_on_while_the_question_is_open_deletes_nothing(self):
        self.three()
        had = self.w.docs()
        self.ok("apps", "off", "chats", "--apply")
        rc, _out, err = self.while_open(["apps", "on", "chats", "--apply"])
        self.assertEqual(rc, 5, err)
        self.assertIn("Nothing was deleted: Claude Code chats are on again.", err)
        self.collect()
        self.assertEqual(self.w.docs(), had)

    def test_more_than_the_question_named_is_asked_again(self):
        self.three()
        self.ok("apps", "off", "chats", "--apply")
        transcript(self.projects, "-garden", SIDS[3], WORD)
        rc, out, err = self.while_open(["apps", "on", "chats", "--apply"], ["collect", "--incremental"],
                                       ["apps", "off", "chats", "--apply"])
        self.assertEqual(rc, 0, err)
        self.assertIn(self.AGAIN, out)
        self.assertIn("This changed while the question was open.", out)
        self.assertIn(self.AGAIN.replace("3 conversations", "4 conversations"), out)
        self.assertIn("Done. 4 documents and 1 web page can't be found any more.", out)
        self.assertNotIn("config undo", out)
        self.assertEqual([d for d in self.w.docs() if d.startswith("convo:")], [])

    def test_on_in_between_ends_the_yes(self):
        self.three()
        had = self.w.docs()
        self.cut()
        self.ok("apps", "on", "chats", "--apply")
        self.collect()
        self.assertEqual(self.w.docs(), had)
        self.ok("apps", "off", "chats", "--apply")
        self.collect()
        self.assertEqual(self.w.docs(), had)

    def test_a_no_after_a_yes_that_was_cut_off_ends_it(self):
        self.three()
        had = self.w.docs()
        self.cut()
        rc, said = self.tty("apps", "off", "chats", answers=["\n"])
        self.assertEqual(rc, 0, said)
        self.collect()
        self.assertEqual(self.w.docs(), had)

    def test_the_apps_own_name_is_written_and_another_goes(self):
        self.rows(yes(self.docs), sources={"chats": True, "notes": False})
        self.write("Documents/a.md")
        self.collect()
        self.ok("apps", "off", "chats", "--apply")
        self.assertEqual(self.data()["sources"], {"claude_transcripts": False, "notes": False})
        self.ok("apps", "on", "Notes", "--apply")
        self.assertEqual(self.data()["sources"], {"claude_transcripts": False, "apple_notes": True})

    def test_a_plug_in(self):
        folder = self.w.base / "plugins"
        folder.mkdir()
        (folder / "diary.py").write_text(DIARY, encoding="utf-8")
        self.rows(yes(self.docs), plugin_paths=[str(folder)])
        self.write("Documents/a.md")
        res = self.collect()
        self.assertEqual(self.found(WORD), ["diary:1"], res)
        rc, said = self.tty("apps", "off", "my_diary", "--apply", answers=["\n"])
        self.assertEqual(rc, 0, said)
        self.assertIn("Also delete the 1 document from the index? [y/N] ", said)
        self.assertEqual(self.data()["sources"], {"diary": False})
        self.assertEqual(self.found(WORD), [])
        self.assertRegex(self.ok("apps"), r"(?m)^diary +off +a plug-in +1 document, hidden from searches$")
        err = self.refused("apps", "on", "diary", "--apply")         # it runs a program: that is asked in a terminal
        self.assertIn("there is no terminal to ask in", err)
        rc, said = self.tty("apps", "on", "diary", "--apply", answers=["y\n"])
        self.assertEqual(rc, 0, said)
        self.assertEqual(self.found(WORD), ["diary:1"])
        self.ok("apps", "off", "diary", "--apply")
        os.unlink(str(folder / "diary.py"))
        rc, said = self.tty("apps", "off", "diary", answers=["y\n"])
        self.assertEqual(rc, 0, said)
        self.assertEqual(self.w.docs(), ["file:a.md"])

    def test_the_list_and_names_it_does_not_know(self):
        self.three()
        self.ok("apps", "off", "chats", "--apply")
        out = self.ok("apps")
        self.assertRegex(out, r"(?m)^chats +off +Claude Code chats +3 conversations, hidden from searches$")
        self.assertRegex(out, r"(?m)^notes +on +Apple Notes +1 note$")
        self.assertIn("There's no app mail.", self.refused("apps", "off", "mail", code=2))
        self.assertIn("Files aren't an app.", self.refused("apps", "off", "files", code=2))


class OneFolder(Base):
    def test_only_that_folder_is_read(self):
        self.many("Documents/One", 60)
        self.many("Documents/Two", 60)
        self.rows(yes(self.docs))
        self.collect()
        whole = self.w.db().execute("SELECT value FROM meta WHERE key='last_collect_ok'").fetchall()
        for f in ("One", "Two"):
            self.write(*["Documents/%s/n%02d.md" % (f, i) for i in range(30)], words="quokka" + f.lower())
            for i in range(30, 60):
                os.unlink(str(self.docs / f / ("n%02d.md" % i)))
        out = self.ok("run", "now", self.docs / "One")
        self.assertIn("Indexing ~/Documents/One now, and no other folder.", out)
        self.assertIn("Done. 30 documents read", out)
        self.assertEqual((len(self.found("quokkaone")) > 0, self.found("quokkatwo")), (True, []))
        self.assertEqual(len([f for f in self.files() if f.startswith("Two/")]), 60)
        db = self.w.db()
        self.assertEqual(db.execute("SELECT value FROM meta WHERE key='last_collect_ok'").fetchall(), whole)
        self.assertEqual(db.execute("SELECT kind FROM runs ORDER BY run_id DESC LIMIT 1").fetchone(), ("collect-folder",))
        db.close()
        self.assertIn("Nothing had changed.", self.ok("run", "now", self.docs / "One"))

    def test_it_is_no_way_around_a_rule(self):
        self.write("Documents/a.md", "Documents/Private/p.md", "Other/o.md")
        self.rows(yes(self.docs), no(self.docs / "Private"))
        self.collect()
        self.assertIn("is left out", self.refused("run", "now", self.docs / "Private"))
        self.assertNotIn("Indexing", self.hf("run", "now", self.docs / "Private")[1])      # nor was it begun
        self.assertIn("It isn't in a folder you index.", self.refused("run", "now", self.home / "Other"))
        self.assertIn("There's no folder", self.refused("run", "now", self.docs / "nothing"))
        self.assertIn("is a file", self.refused("run", "now", self.docs / "a.md", code=2))
        self.assertEqual(self.files(), ["a.md"])

    def test_a_link_to_a_folder_is_that_folder(self):
        self.write("Documents/In/a.md", "Documents/Private/p.md", "Other/o.md")
        self.rows(yes(self.docs), no(self.docs / "Private"))
        self.collect()
        self.write("Documents/In/b.md")
        for name, to in (("in", self.docs / "In"), ("shut", self.docs / "Private"), ("else", self.home / "Other")):
            os.symlink(str(to), str(self.home / name))
            os.symlink(str(to), str(self.docs / ("l" + name)))
        self.assertIn("Indexing ~/Documents/In now", self.ok("run", "now", self.home / "in"))
        self.assertEqual(self.files(), ["In/a.md", "In/b.md"])
        for link, why in (("shut", "is left out"), ("else", "It isn't in a folder you index.")):
            for place in (self.home / link, self.docs / ("l" + link)):
                self.assertIn(why, self.refused("run", "now", place))
        self.assertEqual(self.files(), ["In/a.md", "In/b.md"])

    def test_a_pause_heat_and_memory_hold_it(self):
        self.write("Documents/a.md")
        self.rows(yes(self.docs))
        self.collect()
        self.write("Documents/b.md")
        for env, why in (({"HAYFIND_FAKE_THERMAL": "serious"}, "Not now: the Mac is hot."),
                         ({"HAYFIND_FAKE_FREE_GB": "1", "HAYFIND_FAKE_FREE_GIB": "1"},
                          "Not now: the Mac is short of memory")):
            rc, out, err = self.hf("run", "now", self.docs, **env)
            self.assertEqual(rc, 5, (out, err))
            self.assertIn(why, out + err)
        self.ok("pause", "1h")
        self.assertIn("Not now: hayfind is paused until", self.refused("run", "now", self.docs))
        self.assertEqual(self.files(), ["a.md"])
        self.ok("pause", "off")
        self.ok("run", "now", self.docs)
        self.assertEqual(self.files(), ["a.md", "b.md"])
