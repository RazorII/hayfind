"""_suggest_checks.py: the checks test_s_suggest and test_v_suggest run, each on its own Python: what `hayfind config
suggest` and the setup server's setup_suggest say (hayfind/suggest.py).

RuleChecks asks the rules on numbers that are given, each just met and just missed. SuggestChecks runs the command and the
tool on an invented home whose counts are written as the job writes them, once by the real count.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import sys
import tempfile
import time
import unicodedata
from pathlib import Path

from _collection_controls import TOOLS
from _facts_checks import PRELUDE, leaks
from _overview_checks import LONG, PDFTOOL, Home
from _setup_server_checks import TRAP

ZERO = {"files": 0, "documents": 0, "not_downloaded": 0, "too_big": 0, "folders_not_downloaded": 0, "folders_unread": 0,
        "dmg": 0, "pkg": 0, "photos": 0, "code": 0, "repository": False, "repositories": 0, "in_repositories": 0}
NOTHING = "hayfind has nothing to suggest from the counts it has."
# {what: (the numbers that just meet the rule, others that just miss it)}
REPOSITORY = dict(repository=True, files=50, documents=10, code=25)
REPOSITORIES = dict(repositories=5, files=250, documents=50, code=125, in_repositories=48)
JOB = ("from hayfind import estimate as E, statefolder\nimport os\nstatefolder.make(os.path.join(E._state(None), 'run'), "
       "E._state(None))\nprint(json.dumps(E.run_job(E.PERSON)))")
ODD = ("my code", "it's $HOME `x`", '"quoted" \\ back', "--apply", "-rf", "*", "caf" + chr(0xe9) + ";ls", "#one", "a&b|c")


class RuleChecks(object):
    maxDiff = None

    def setUp(self):
        from hayfind import suggest
        self.S = suggest

    def row(self, known=None, state="indexed", kinds=None, **numbers):
        c = dict(ZERO, counted=True, said=None, partly=False, kinds=kinds or {}, **numbers)
        return self.S.Row("F1", "/x", known, state, c)

    def rules(self, row, **kw):
        return [rule for rule, _row, _f in self.S.found([row], **kw)]

    def test_installers(self):
        row = self.row
        self.assertEqual(self.rules(row("Downloads", dmg=6, pkg=4, files=1900)), ["installers"])    # ten are enough
        for miss in (row("Downloads", dmg=9, files=9), row(None, dmg=10, files=10),
                     row("above", dmg=10, files=10), row("Downloads", state="left_out", dmg=10, files=10),
                     row("Downloads", state=None, dmg=10, files=10)):
            self.assertEqual(self.rules(miss), [], miss)
        both = row("Downloads", dmg=10, pkg=9, files=100)
        self.assertEqual(self.rules(both, covered=("pkg",)), ["installers"])
        self.assertEqual(self.rules(both, covered=("dmg",)), [])                     # nine .pkg are left
        self.assertEqual(self.rules(both, covered=("dmg", "pkg")), [])
        self.assertEqual(self.S.found([both], covered=("pkg",))[0][2]["ends"], ["dmg"])

    def test_a_git_repository(self):
        row = self.row
        self.assertEqual(self.rules(row(**REPOSITORY)), ["repository"])
        self.assertEqual(self.rules(row(state="waiting", **REPOSITORY)), ["repository"])
        self.assertEqual(self.rules(row(**dict(REPOSITORY, files=250, documents=50, code=100))), ["repository"])
        for miss in (dict(files=49, documents=0), dict(documents=11), dict(repository=False), dict(not_downloaded=6),
                     dict(photos=40, files=60),                                      # notes with pictures are no code
                     dict(code=19),                                                  # nor are notes with recordings
                     dict(files=9000, documents=51, code=8949),                      # so many notes are never let go
                     dict(kinds={"pdf": 3, "office": 2, "eml": 1})):
            self.assertEqual(self.rules(row(**dict(REPOSITORY, **miss))), [], miss)
        self.assertEqual(self.rules(row(**dict(REPOSITORY, kinds={"pdf": 3, "office": 2}))), ["repository"])
        self.assertEqual(self.rules(row(**dict(REPOSITORY, kinds={"pdf": 3, "slides": 3}))), [])
        self.assertEqual(self.rules(row(**dict(REPOSITORY, kinds={"csv": 30, "archive": 30}))), ["repository"])
        for known in ("above", "Downloads"):                                         # one in Documents is no reason
            self.assertEqual(self.rules(row(known, **REPOSITORY)), [])
        self.assertEqual(self.rules(row(state="left_out", **REPOSITORY)), [])

    def test_a_folder_nobody_can_tell_is_read(self):
        scans = {"answer": None, "folders": {"/x": (20, 20)}}
        for row in (self.row(**REPOSITORY), self.row("Downloads", dmg=30, files=30), self.row(photos=100, files=100)):
            self.assertEqual(len(self.rules(row, scans=scans)), 2)
            self.assertEqual(self.rules(row._replace(told=False), scans=scans), [])

    def test_a_folder_of_git_repositories(self):
        row = self.row
        self.assertEqual(self.rules(row(**REPOSITORIES)), ["repositories"])
        for miss in (dict(repositories=4), dict(in_repositories=47), dict(files=249), dict(code=99),
                     dict(files=9000, documents=51, in_repositories=51, code=8000), dict(kinds={"pdf": 6})):
            self.assertEqual(self.rules(row(**dict(REPOSITORIES, **miss))), [], miss)
        self.assertEqual(self.rules(row("above", **REPOSITORIES)), [])

    def test_photos(self):
        row = self.row
        self.assertEqual(self.rules(row(photos=100, files=125)), ["photos"])
        self.assertEqual(self.rules(row("above", photos=100, files=125)), ["photos"])     # it changes nothing
        for miss in (dict(photos=99, files=99), dict(photos=100, files=126)):
            self.assertEqual(self.rules(row(**miss)), [], miss)

    def test_scans(self):
        """D2's facts: silent without them and once the question has its answer, whatever the counts are."""
        row = self.row()
        self.assertEqual(self.rules(row), [])

        def scans(pdfs, without, answer=None, path="/x"):
            return self.rules(row, usable=False, scans={"answer": answer, "folders": {path: (pdfs, without)}})
        self.assertEqual(scans(20, 10), ["scans"])
        for miss in (scans(9, 9), scans(21, 10), scans(20, 10, "none"), scans(20, 10, path="/y")):
            self.assertEqual(miss, [])

    def test_what_wasnt_counted_whole_gives_none(self):
        good = self.row("Downloads", dmg=50, files=50)
        self.assertEqual(self.rules(good), ["installers"])
        self.assertEqual(self.rules(good, usable=False), [])
        for k, v in [("counted", False), ("partly", True), ("partly", None)] + [(k, None) for k in (
                "files", "documents", "not_downloaded", "dmg", "pkg", "photos", "code", "repository", "repositories",
                "in_repositories")]:
            self.assertEqual(self.rules(good._replace(counted=dict(good.counted, **{k: v}))), [], (k, v))

    def test_how_old_a_count_may_be(self):
        now, day = 1800000000, 86400
        for at, want in ((now, True), (now - 30 * day, True), (now - 30 * day - 1, False), (now + day, True),
                         (now + day + 1, False), (None, False), ("x", False), (True, False)):
            self.assertIs(self.S.fresh(at, now), want, at)

    def test_each_text_takes_its_figures(self):
        for rule in self.S.RULES:
            self.assertIn(rule, self.S.TEXTS)
        got = self.S.found([self.row(**REPOSITORIES), self.row(**REPOSITORY), self.row("Downloads", dmg=9, pkg=1, files=10),
                            self.row(photos=100, files=100)])
        self.assertEqual([self.S._said(r, x.folder, f) for r, x, f in got], [
            "F1 holds 5 git repositories, and 48 of its 50 documents are in them: it looks like code. If you leave it out, "
            "none of these documents can be found any more.",
            "F1 is a git repository, and only 10 of its 50 files are documents: it looks like code. If you leave it out, "
            "those documents can't be found any more.",
            "F1 holds 10 installers (.dmg and .pkg), of 10 files. hayfind can't read them.",
            "F1 holds 100 photos, of 100 files. hayfind can't read photos. There's nothing to change."])
        for d, want in ((0, "hayfind reads none of its 50 files: it looks like code."),
                        (1, "only one of its 50 files is a document: it looks like code. If you leave it out, that document "
                            "can't be found any more.")):
            (rule, row, figures), = self.S.found([self.row(**dict(REPOSITORY, documents=d))])
            self.assertEqual(self.S._said(rule, "F1", figures), "F1 is a git repository, and " + want)
        for d, want in ((0, ", and hayfind reads no file in it: it looks like code."),
                        (1, ", and its only document is in one of them: it looks like code. If you leave it out, that "
                            "document can't be found any more.")):
            (rule, row, figures), = self.S.found([self.row(**dict(REPOSITORIES, documents=d, in_repositories=d))])
            self.assertEqual(self.S._said(rule, "F1", figures), "F1 holds 5 git repositories" + want)


class SuggestChecks(object):
    maxDiff = None

    def setUp(self):
        base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-sg-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(base), True)
        self.w = Home(base)

    def names_out(self, path):
        """The names the settings leave out in `path` now, as the job notes them."""
        prof = json.loads((self.w.base / "profile.json").read_text(encoding="utf-8"))
        home = str(self.w.home)
        path = path.replace("~", home, 1) + "/"
        return (prof.get("exclude") or {}).get("patterns", []) + [
            x for row in prof["locations"] if path.startswith(row["path"].replace("~", home, 1) + "/")
            for x in row.get("skip") or ()]

    def counts(self, *folders, **kw):
        """The job's file: (path, numbers) for each folder counted, (path, state) for others."""
        out = []
        for path, x in folders:
            f = {"path": path.replace("~", str(self.w.home), 1), "ticked": True, "indexed": True, "state": "counted",
                 "only_person": False, "link": None, "skip": [], "kinds": {},
                 "names": self.names_out(path)}
            f.update(dict(ZERO, **x) if isinstance(x, dict) else dict.fromkeys(ZERO, None), **{} if isinstance(x, dict) else {
                "state": x, "kinds": None})
            out.append(f)
        run = self.w.state / "run"
        run.mkdir(parents=True, exist_ok=True)
        (run / "folder-counts.json").write_text(json.dumps({"version": 1, "at": kw.get("at", int(time.time())), "total": {},
                                                            "started_by": kw.get("by", "person"), "folders": out}), encoding="utf-8")

    def said(self):
        rc, out, err = self.w.hf("config", "suggest")
        self.assertEqual((rc, err), (0, ""), (out, err))
        for line in self.commands(out):
            self.assertNotIn("--apply", shlex.split(line))
        return out

    def commands(self, out=None):
        return [x[4:] for x in (self.said() if out is None else out).splitlines() if x.startswith("    hayfind ")]

    def told(self, code=""):
        return self.w.python(PRELUDE + "from hayfind import suggest\n" + code +
                             "\nprint(json.dumps(F.hand_out('Chat', 'suggest', suggest.data)))")

    def run_line(self, line, *more):
        """A printed command as a shell takes it, `hayfind` being this tree's."""
        import subprocess
        words = subprocess.run(["/bin/zsh", "-fc", "hayfind() { printf '%s\\0' \"$@\" }\n" + line], capture_output=True,
                               env=self.w.env(), timeout=60).stdout.decode("utf-8").split("\0")[:-1]
        return self.w.hf(*(words + list(more)))

    def rows_now(self):
        return json.loads((self.w.base / "profile.json").read_text(encoding="utf-8"))["locations"]

    # ------------------------------------------------------------------ what's printed runs

    def test_every_command_runs_as_printed(self):
        """Spaces, quotes, a dash, a star: the plan it shows is about that folder, nothing changes, and with --apply that
        folder alone is left out."""
        w = self.w
        for name in ODD:
            (w.home / name).mkdir(parents=True)
        for name in ODD:
            with self.subTest(name=name):
                w.rows("~/Notes", {"path": str(w.home / name), "index": True})
                w.file("Notes/a.md")
                self.counts((str(w.home / name), REPOSITORY))
                out = self.said()
                self.assertIn("Nothing has changed. Each command shows what it would do before anything changes.", out)
                line, = self.commands(out)
                before = self.rows_now()
                rc, plan, err = self.run_line(line)
                self.assertEqual((rc, err), (0, ""), (line, plan, err))
                self.assertEqual(self.rows_now(), before)
                rc, plan, err = self.run_line(line, "--apply")
                self.assertEqual((rc, err), (0, ""), (line, plan, err))
                off = [x["path"] for x in self.rows_now() if not x["index"]]
                self.assertEqual([unicodedata.normalize("NFC", os.path.expanduser(p.replace("~", str(w.home), 1)))
                                  for p in off], [str(w.home / name)])
                self.assertEqual(self.commands(), [])                                # done: not suggested again

    def test_a_name_no_command_can_hold(self):
        for ch in (chr(7), "\n", "\t", chr(0x1b)):
            name = "a%sb" % ch
            (self.w.home / name).mkdir(parents=True, exist_ok=True)
            self.w.rows({"path": str(self.w.home / name), "index": True})
            self.counts((str(self.w.home / name), REPOSITORY))
            out = self.said()
            self.assertEqual(self.commands(out), [], out)
            self.assertIn("(its name has characters that can't stand in a command, so there is none here)", out)
            self.assertNotIn("Each command", out)
            self.assertNotIn(name, out)

    def test_installers_in_downloads(self):
        """The names Downloads leaves out already stay in the command, and what is left out already isn't suggested."""
        w = self.w
        for rel in ("Downloads/a.dmg", "Downloads/keep, me/b.md"):
            w.file(rel)
        many = dict(dmg=30, pkg=12, files=100, documents=5)
        for skip, want in (([], ["*.dmg", "*.pkg"]), (["*.log", "o'dd, one*"], ["*.log", "o'dd, one*", "*.dmg", "*.pkg"]),
                           (["*.DMG"], ["*.DMG", "*.pkg"])):
            with self.subTest(skip=skip):
                w.rows({"path": "~/Downloads", "index": True, "skip": skip})
                self.counts(("~/Downloads", many))
                line, = self.commands()
                rc, out, err = self.run_line(line)
                self.assertEqual((rc, err), (0, ""), (line, out, err))
                rc, out, err = self.run_line(line, "--apply")
                self.assertEqual((rc, err), (0, ""), (line, out, err))
                row, = self.rows_now()
                self.assertEqual((row["index"], row["skip"]), (True, want))
                self.counts(("~/Downloads", many))                                   # counted again
                self.assertEqual(self.said(), NOTHING + "\n")
        w.rows("~/Downloads", exclude={"patterns": ["*.dmg"]})                       # for every folder
        self.counts(("~/Downloads", many))
        self.assertIn("~/Downloads holds 12 installers (.pkg), of 100 files.", self.said())
        w.rows("~")                                                                  # Downloads has no row of its own
        self.counts(("~/Downloads", many), ("~", dict(many, repositories=9, files=900)))
        line, = self.commands()
        self.assertEqual(shlex.split(line)[1:4], ["locations", "add", "~/Downloads"])
        self.assertEqual(self.run_line(line, "--apply")[0], 0)
        self.assertEqual([sorted(r.get("skip") or []) for r in self.rows_now() if r["path"].endswith("Downloads")],
                         [["*.dmg", "*.pkg"]])

    # ------------------------------------------------------------------ doubt is no suggestion

    def test_what_wasnt_counted_is_said(self):
        w = self.w
        for rel in ("Code/a.md", "Half/b.md", "Shut/c.md", "New/d.md"):
            w.file(rel)
        w.rows("~/Code", "~/Half", "~/Shut", "~/New")
        self.counts(("~/Code", REPOSITORY), ("~/Half", dict(REPOSITORY, folders_unread=1)), ("~/Shut", "not_allowed"))
        out = self.said()
        self.assertEqual(self.commands(out), ["hayfind exclude ~/Code"])
        self.assertRegex(out, r"\n\nNo suggestions about these folders, because hayfind has no whole count of them:\n"
                              r"  ~/Half: not counted in full: hayfind couldn't look into some folders in it\n"
                              r"  ~/Shut: not counted: macOS didn't allow it\n  ~/New: not counted yet: it "
                              r"wasn't in your settings when hayfind counted last\n")
        self.assertNotRegex(out, r"\b0\b")
        app = self.told()
        self.assertRegex(app, r"\nNo suggestions about these folders, because hayfind has no whole count of them: F\d[^\n]*, F\d"
                              r"[^\n]*, F\d[^\n]*\Z")
        self.assertNotIn("macOS", app)
        for at, want in ((int(time.time()) - 40 * 86400, "hayfind counted your files too long ago to suggest anything ("),
                         (int(time.time()) + 9 * 86400, "hayfind can't tell when it counted your files")):
            self.counts(("~/Code", REPOSITORY), at=at)
            for text in (self.said(), self.told()):
                self.assertEqual(text.split("\n")[0], NOTHING)
                self.assertIn(want, text)
        shutil.rmtree(str(w.state / "run"))
        out = self.said()                                                            # no counts at all
        self.assertEqual((out.split("\n")[0], out.count("not counted yet")), (NOTHING, 4), out)

    def asks(self, starts="started"):
        """[who a count was started for, what stands below the answer]; start_count's stand-in says `starts`."""
        got = self.w.python(PRELUDE + """
from hayfind import suggest, estimate as E
import contextlib, io
asked, b = [], io.StringIO()
def start(by=None, env=None, now=None, again=True, before=None):
    asked.append([by, again])
    if sys.argv[1] == "started":
        before()
    return sys.argv[1]
E.start_count = start
F.hand_out("Chat", "suggest", suggest.data)
told = len(asked)
with contextlib.redirect_stdout(b):
    suggest.cmd_suggest(None)
print(json.dumps([told, asked, b.getvalue()]))""", starts)
        self.assertEqual(got[0], 0)                      # an app's question starts none
        self.assertIn(got[1], ([], [["person", False]]))
        return [len(got[1]), got[2]]

    def test_a_persons_question_starts_the_count(self):
        """Only the command's, only when the counts can't answer, and what comes of it is said."""
        from hayfind import suggest as S
        self.w.rows("~/Code")
        now = int(time.time())
        for starts, want in (("started", S.ASKS + "\n" + S.SOON), ("running", S.RUNNING + " " + S.SOON),
                             ("unfinished", S.UNFINISHED), ("not_set_up", S.NOT_SET_UP), ("failed", S.FAILED)):
            n, out = self.asks(starts)                   # no counts
            self.assertEqual(n, 1)
            self.assertTrue(out.endswith("\n\n" + want + "\n"), out)
        for numbers, at, by, want in ((REPOSITORY, now, "person", 0), (REPOSITORY, now, "app", 0),
                                      (REPOSITORY, now - 40 * 86400, "person", 1), ("cant_tell", now - 4000, "app", 1),
                                      ("not_allowed", now - 4000, "person", 0), ("missing", now - 4000, "person", 0),
                                      (dict(REPOSITORY, folders_unread=1), now - 4000, "person", 0)):
            self.counts(("~/Code", numbers), at=at, by=by)
            n, out = self.asks()
            self.assertEqual((n, S.ASKS in out, S.LATER in out), (want, bool(want), False), (numbers, now - at, by))

    def test_a_folder_only_a_person_may_have_counted(self):
        self.w.rows("~/Code")
        path = self.w.state / "run/folder-counts.json"
        self.counts(("~/Code", "not_allowed"), by="app")
        d = json.loads(path.read_text(encoding="utf-8"))
        d["folders"][0]["only_person"] = True
        path.write_text(json.dumps(d), encoding="utf-8")
        self.assertEqual(self.asks()[0], 1)

    def test_a_folder_added_since_the_count(self):
        """It's said, and the next count a person may start takes it in."""
        from hayfind import suggest as S
        now = int(time.time())
        for ago, by, n in ((60, "person", 0), (3700, "person", 1), (60, "app", 1)):
            self.w.rows("~/Code")
            self.counts(("~/Code", REPOSITORY), at=now - ago, by=by)
            self.w.rows("~/Code", "~/New")
            got, out = self.asks()
            self.assertEqual((got, S.LATER in out), (n, not n), (ago, by))
            self.assertIn("  ~/New: not counted yet: it wasn't in your settings when hayfind counted last\n", out)
            self.assertEqual(self.commands(out), ["hayfind exclude ~/Code"])

    def test_the_warning_is_on_the_screen_before_the_job_starts(self):
        """With the real start_count: what stands in the page when launchctl is asked to start the job."""
        self.w.rows("~/Code")
        got = self.w.python("""
from hayfind import suggest, estimate as E, setup as S, labels
import contextlib, io, os
os.makedirs(S.agents_dir(None), exist_ok=True)
open(os.path.join(S.agents_dir(None), labels.label("index") + ".plist"), "w").close()
class Page(io.StringIO):
    flushed = ""
    def flush(self):
        self.flushed = self.getvalue()
b, seen = Page(), []
S.resolve_tool = lambda *a: "/usr/bin/false"
S.job_listing = lambda *a: (False, "", None)
S.bootstrap_job = lambda *a: (seen.append(b.flushed), (0, ""))[1]
with contextlib.redirect_stdout(b):
    suggest.cmd_suggest(None)
    suggest.cmd_suggest(None)                            # that job left no counts and runs no more
print(json.dumps([seen, b.getvalue()]))""")
        from hayfind import suggest as S
        self.assertEqual(len(got[0]), 1)
        self.assertTrue(got[0][0].startswith(NOTHING) and got[0][0].endswith(S.ASKS + "\n"), got)
        self.assertEqual([got[1].count(x) for x in (S.ASKS, S.SOON, S.UNFINISHED)], [1, 1, 1])
        self.assertTrue(got[1].endswith(S.UNFINISHED + "\n"))

    def test_an_older_counts_file(self):
        """Written before these numbers were counted: not known is not none."""
        self.w.file("Downloads/a.md")
        self.w.rows("~/Downloads")
        self.counts(("~/Downloads", dict(files=100, documents=5)))
        path = self.w.state / "run/folder-counts.json"
        d = json.loads(path.read_text(encoding="utf-8"))
        for k in ("dmg", "pkg", "photos", "code", "names", "repository", "repositories", "in_repositories"):
            del d["folders"][0][k]
        path.write_text(json.dumps(d), encoding="utf-8")
        self.assertIn("  ~/Downloads: not counted in full", self.said())

    def test_documents_with_repositories_in_it(self):
        self.w.rows("~/Documents", "~/Desktop", "~")
        self.counts(*[(p, dict(REPOSITORIES, repository=True)) for p in ("~/Documents", "~/Desktop", "~", "~/Downloads")])
        self.assertEqual(self.said(), NOTHING + "\n")

    def test_a_folder_with_one_of_the_known_ones_in_it(self):
        self.w.rows("~/code")
        self.counts(("~/code", dict(REPOSITORIES, repository=True)))
        home = str(self.w.home)
        for path, want in ((home + "/code", ["repository"]), (home + "/Library/Mobile Documents", []),
                           (os.path.dirname(home), [])):
            got = self.w.python("import json\nfrom hayfind import suggest as S\nd = S.data()\nfor x in d['folders'] + "
                                "d['counts']['folders']:\n    if x['path'].endswith('/code'): x['path'] = %r\n"
                                "d['names'][%r], d['reads'][%r] = [], True\n"
                                "r = S.rows_of(d, S._Own([x['path'] for x in d['folders']]))\n"
                                "print(json.dumps([[x.path, S.whole(x.counted)] for x in r if x.path == %r] + "
                                "[x[0] for x in S.found(r)]))" % (path, path, path, path))
            self.assertEqual(got, [[path, True]] + want)

    def test_the_real_count(self):
        """From files to the suggestion, by the count the job makes: a code folder, a notes vault kept in git, installers."""
        w = self.w
        for i in range(60):
            w.file("code/src/m%d.py" % i, "x")
        w.file("code/README.md")
        w.file("code/.git/HEAD", "x")
        for i in range(60):
            w.file("vault/n%d.md" % i)
        w.file("vault/.git/HEAD", "x")
        for i in range(12):
            w.file("Downloads/i%d.dmg" % i, "x")
        w.rows("~/code", "~/vault", "~/Downloads")
        w.python(JOB)
        out = self.said()
        self.assertEqual(self.commands(out), ["hayfind exclude ~/code",
                                              "hayfind locations add ~/Downloads --skip='*.dmg'"], out)

    def test_counted_with_other_names_left_out(self):
        """In the folder, in one above it or everywhere: such a count says nothing about the folder now."""
        w = self.w
        w.file("top/code/a.md")
        for was, now in (((["*.md"], {}), ([], {})), (([], {"patterns": ["*.md"]}), ([], {})), (([], {}), (["x*"], {}))):
            for own in (True, False):
                def rows(skip, out):
                    w.rows({"path": "~/top", "index": True, "skip": [] if own else skip},
                           {"path": "~/top/code", "index": True, "skip": skip if own else []}, exclude=out)
                rows(*was)
                self.counts(("~/top/code", dict(REPOSITORY, documents=0)), ("~/top", {}))
                self.assertEqual(self.commands(), ["hayfind exclude ~/top/code"])
                rows(*now)
                out = self.said()
                self.assertEqual(self.commands(out), [])
                self.assertIn("  ~/top/code: not counted yet with the names it leaves out now\n", out)
                self.assertRegex(self.told(), r"no whole count of them: F\d")
        rows(["B*", "a"], {})
        self.counts(("~/top/code", REPOSITORY), ("~/top", {}))
        rows(["A", "b*"], {})                                                        # the same names
        self.assertEqual(self.commands(), ["hayfind exclude ~/top/code"])

    def test_a_folder_behind_a_link(self):
        """The job looks where it leads and notes the names left out there too. A suggestion has them from the index run,
        so before one the count says nothing about the folder, and after it both say the same."""
        w = self.w
        for i in range(60):
            w.file("Real/code/m%d.py" % i, "x")
        w.file("Real/code/README.md")
        w.file("Real/code/.git/HEAD", "x")
        os.symlink("Real/code", str(w.home / "Link"))
        w.rows({"path": "~/Real", "index": True, "skip": ["*.log"]}, {"path": "~/Link", "index": True, "skip": ["x*"]},
               exclude={"patterns": ["*.bak"]})
        w.python(JOB)
        noted = {os.path.basename(f["path"]): sorted(f["names"]) for f in json.loads(
            (w.state / "run/folder-counts.json").read_text(encoding="utf-8"))["folders"] if f.get("names")}
        self.assertEqual((noted["Real"], noted["Link"]), (["*.bak", "*.log"], ["*.bak", "*.log", "x*"]))
        out = self.said()
        self.assertEqual(self.commands(out), [])
        self.assertIn("  ~/Link: not counted yet with the names it leaves out now\n", out)
        w.collect()
        out = self.said()
        self.assertEqual(self.commands(out), ["hayfind exclude ~/Link"], out)
        self.assertNotIn("No suggestions about", out)

    def test_a_folder_left_out_since_the_last_index_run(self):
        """It may be a link to any other folder, so until a run has looked nothing is suggested, and it's said without a
        folder's name."""
        from hayfind import suggest as S
        w = self.w
        for rel in ("Code/a.md", "Downloads/b.md", "Plain/c.md"):
            w.file(rel)
        os.symlink("Code", str(w.home / "Link"))
        code, installers = "hayfind exclude ~/Code", "hayfind locations add ~/Downloads --skip='*.dmg'"
        for off, left in (("~/Plain", [code, installers]), ("~/Link", [installers])):
            with self.subTest(off=off):
                w.rows("~/Code", "~/Downloads")
                w.collect()
                self.counts(("~/Code", REPOSITORY), ("~/Downloads", dict(dmg=30, files=100)))
                self.assertEqual(self.commands(), [code, installers])
                self.assertNotIn(S.UNSURE, self.said() + self.told())
                w.rows("~/Code", "~/Downloads", "-" + off)
                self.assertEqual(self.said(), NOTHING + "\n\n" + S.UNSURE + "\n")
                self.assertEqual(self.told(), NOTHING + "\n" + S.UNSURE)
                w.collect()
                self.assertEqual(self.commands(), left)
                self.assertNotIn(S.UNSURE, self.said() + self.told())
        w.rows("~/Downloads", "-~/Link")
        w.collect()
        w.rows("~/Code", "~/Downloads", "-~/Link")       # on the list again, but the link that leaves it out is known
        self.assertEqual(self.commands(), [installers])

    def test_the_index_knows_more_than_the_count(self):
        """The count may be weeks old: the index's own number counts when it's higher."""
        for i in range(60):
            self.w.file("Vault/n%d.md" % i)
        for i in range(3):
            self.w.file("Code/n%d.md" % i)
        self.w.rows("~/Vault", "~/Code")
        self.w.collect()
        self.counts(("~/Vault", dict(REPOSITORY, files=300, documents=0, code=300)), ("~/Code", dict(
            REPOSITORY, documents=0, code=50)))
        out = self.said()
        self.assertEqual(self.commands(out), ["hayfind exclude ~/Code"])
        self.assertIn("only 3 of its 50 files are documents", out)

    def test_no_promise_that_nothing_is_lost(self):
        """A pattern leaves out folders of that name too: Contract.pkg/letter.md goes with *.pkg."""
        self.w.file("Downloads/Contract.pkg/letter.md")
        self.w.rows("~/Downloads")
        self.counts(("~/Downloads", dict(pkg=12, files=15, documents=1)))
        for text in (self.said(), self.told()):
            self.assertIn("holds 12 installers", text)
            self.assertNotIn("loses no document", text)

    def test_where_it_cant_be_told_what_is_left_out(self):
        """Then installers aren't suggested: they may be left out already."""
        self.w.rows("~/Downloads")
        self.counts(("~/Downloads", dict(dmg=30, pkg=12, files=100)))
        got = self.w.python("""
from hayfind import suggest, overview, locations as L
import os
was = overview.rules
def rules(*a, **k):
    r = was(*a, **k)
    read = r.read
    r.read = lambda p, **k: (L.Answer(None, L.CANT_TELL) if os.path.basename(p) == "invented.dmg" else read(p, **k))
    return r
got = [suggest.data()["covered"]]
overview.rules = rules
print(json.dumps(got + [suggest.data()["covered"]]))""")
        self.assertEqual(got, [[], ["dmg"]])

    def test_the_known_folders_where_icloud_keeps_them(self):
        w = self.w
        cloud = "~/Library/Mobile Documents/com~apple~CloudDocs"
        paths = [cloud, cloud + "/Documents", cloud + "/Desktop", cloud + "/desktop", cloud + "/code"]
        w.rows(*paths)
        self.counts(*[(p, REPOSITORY) for p in paths])
        self.assertEqual(self.commands(), ["hayfind exclude ~/'Library/Mobile Documents/com~apple~CloudDocs/code'"])

    def test_a_left_out_name_no_command_can_hold(self):
        """The message is about that name, not about the folder's."""
        self.w.rows({"path": "~/Downloads", "index": True, "skip": ["a" + chr(7) + "b"]})
        self.counts(("~/Downloads", dict(dmg=30, files=100)))
        out = self.said()
        self.assertEqual(self.commands(out), [])
        self.assertIn("(a name it leaves out has characters that can't stand in a command, so there is none here)", out)

    def test_nothing_is_said_of_documents_that_are_left_out(self):
        """hayfind reads none of the files, but that none is a document would be untrue."""
        w = self.w
        w.file("code/.git/HEAD", "x")
        for i in range(60):
            w.file("code/m%d.py" % i, "x")
        w.file("code/README.md")
        w.rows({"path": "~/code", "index": True, "skip": ["*.md"]})
        w.python(JOB)
        for text in (self.said(), self.told()):
            self.assertIn("is a git repository, and hayfind reads none of its 61 files: it looks like code.", text)

    # ------------------------------------------------------------------ homes as people have them

    def home(self, tree, *rows):
        """The commands for a home with `tree`: {folder: {ending: how many files; "git": a .git folder}}."""
        w = self.w
        shutil.rmtree(str(w.home), True)
        shutil.rmtree(str(w.state / "run"), True)
        for folder, kinds in tree.items():
            for end, n in kinds.items():
                (w.home / folder).mkdir(parents=True, exist_ok=True)
                if end == "git":
                    w.file(folder + "/.git/HEAD", "x")
                else:
                    for i in range(n):
                        (w.home / folder / ("%s%d.%s" % (end, i, end))).write_text("x")
        w.rows(*rows)
        w.python(JOB)
        out = self.said()
        self.assertNotIn("No suggestions about", out)    # all of it was counted
        return self.commands(out)

    def test_what_a_person_wrote_is_never_called_code(self):
        for name, tree in (
                ("a vault with recordings", dict(md=40, png=30, m4a=170)), ("a novel", dict(pages=55, md=8)),
                ("a thesis", dict(tex=45, bib=3, png=8, sty=12, cls=2, md=2, pdf=3)),
                ("notebooks", dict(ipynb=70, csv=200, md=12)), ("data", dict(json=200, xml=50, yaml=50, md=3)),
                ("a wiki", dict(md=140, png=20)), ("code with 300 pages of docs", dict(py=1500, md=300)),
                ("lectures", dict(pdf=12, pptx=60, py=60))):
            self.assertEqual(self.home({"x": dict(tree, git=1)}, "~/x"), [], name)

    def test_a_developers_home(self):
        tree = {"Documents": {"pdf": 40}, "Downloads": {"dmg": 25, "zip": 60, "pdf": 50, "pkg": 6},
                "Desktop": {"md": 2}}
        tree.update(("Projects/r%d" % i, dict(git=1, py=20, md=3)) for i in range(12))
        rows = ("~/Documents", "~/Projects", "~/Downloads")
        installers = "hayfind locations add ~/Downloads --skip='*.dmg' --skip='*.pkg'"
        self.assertEqual(self.home(tree, *rows), ["hayfind exclude ~/Projects", installers])
        self.assertEqual(self.home(tree, "~"), [installers])                         # the home folder never goes
        tree["Projects/wiki"] = dict(git=1, md=140, png=20)
        self.assertEqual(self.home(tree, *rows), [installers])

    def test_other_homes(self):
        self.assertEqual(self.home({"Mail": {"eml": 90, "ics": 20}, "Reports": {"xlsx": 30, "docx": 40},
                                    "Shoots/a": {"cr3": 120, "xmp": 10, "md": 6, "pdf": 8},
                                    "Uni/Lectures": {"pdf": 60, "pptx": 60}, "Uni/hw": dict(git=1, py=60, md=4),
                                    "Downloads": {"xlsx": 90, "pdf": 200, "dmg": 3}},
                                   "~/Mail", "~/Reports", "~/Shoots", "~/Uni", "~/Downloads"), [])
        self.assertEqual(self.home({"Downloads": {"pdf": 500, "zip": 700, "dmg": 10}}, "~/Downloads"),
                         ["hayfind locations add ~/Downloads --skip='*.dmg'"])

    # ------------------------------------------------------------------ what makes a repository, by the real count

    def test_texts_over_the_limit_are_no_documents_of_a_repository(self):
        """Five repositories, each with a big log, and four notes outside: the notes must not go with the code."""
        w = self.w
        for i in range(5):
            w.file("p/r%d/.git/HEAD" % i, "x")
            w.file("p/r%d/log.txt" % i, "x" * 3000000)
        for i in range(60):
            w.file("p/r1/s%d.py" % i, "x")
        w.file("p/r1/README.md")
        for i in range(4):
            w.file("p/my notes/n%d.md" % i)
        w.rows("~/p")
        w.python(JOB)
        self.assertEqual(self.commands(), [])

    def test_a_repository_with_an_accent_written_as_two_characters(self):
        w = self.w
        name = "p/" + unicodedata.normalize("NFD", "B" + chr(0xfc) + "cher")
        for i in range(60):
            w.file("%s%d/s.py" % (name, i), "x")
        for i in range(5):
            w.file("%s%d/.git/HEAD" % (name, i), "x")
            w.file("%s%d/README.md" % (name, i))
        w.rows("~/p")
        w.python(JOB)
        self.assertIn("5 git repositories, and 5 of its 5 documents", self.said())

    def test_node_modules_make_no_repository(self):
        """Only a .git folder does; other folders hayfind leaves out by name say nothing."""
        w = self.w
        for i in range(60):
            w.file("web/s%d.js" % i, "x")
        w.file("web/node_modules/x/y.js", "x")
        w.rows("~/web")
        w.python(JOB)
        self.assertEqual(self.commands(), [])

    # ------------------------------------------------------------------ what an app gets

    def private(self, **more):
        w = self.w
        for rel in ("Secretplan/a.md", "Downloads/b.md", "Taxes/c.md"):
            w.file(rel)
        w.rows("~/Secretplan", {"path": "~/Downloads", "index": True, "skip": ["*.pkg", "salary*"]}, "~/Taxes", **more)
        self.counts(("~/Secretplan", REPOSITORY), ("~/Downloads", dict(dmg=20, pkg=7, files=50)), ("~/Taxes", "not_allowed"))

    def test_an_app_gets_numbers_it_has_been_shown_and_no_name(self):
        self.private()
        text = self.told()
        self.assertEqual(leaks(text), [])
        self.assertRegex(text, r"\ADownloads holds 27 installers, of 50 files\.[^\n]*\nF\d \([^)]*\) is a git repository, and only"
                               r" 10 of its 50 files are documents")
        self.assertNotRegex(text, r"pkg|dmg|hayfind (exclude|locations)|--")         # no pattern of the person's, no command
        facts = self.w.python(PRELUDE + "print(json.dumps(F.hand_out('Chat', 'facts', F.facts_data)))")
        self.assertRegex(facts, r"(?m)^Downloads: .*, of 50 files; 27 installers$")
        self.assertRegex(facts, r"(?m)^F\d.* 10 documents hayfind can read, of 50 files; 25 source code files; a git repository$")
        for n in re.findall(r"\d+", text.split("\nThese are suggestions")[0]):       # each number stands there too
            self.assertIn(n, re.findall(r"\d+", facts))
        log = (self.w.state / "settings/shared/handed-out.jsonl").read_text(encoding="utf-8")
        self.assertIn(json.dumps(text, ensure_ascii=False), log)
        self.assertEqual(self.told("import hayfind.suggest\nhayfind.suggest.data = lambda: 1/0\n").count("\n"), 0)

    def test_an_app_cant_tell_which_installers_are_left_out(self):
        """The same files counted anew: setup_suggest and setup_facts say the same, whatever is left out in Downloads."""
        w = self.w
        for i in range(12):
            w.file("Downloads/i%d.dmg" % i, "x")
        for i in range(5):
            w.file("Downloads/p%d.pkg" % i, "x")
        for i in range(20):
            w.file("Downloads/n%d.md" % i)
        said = {}
        for name, skip, out in (("nothing", [], []), ("a", ["salary*"], []), ("b", ["*.dmg"], []), ("c", ["*.pkg"], []),
                                ("d", ["*.DMG", "*.pkg"], []), ("e", ["i*"], []), ("f", [], ["*.dmg", "*.pkg"])):
            w.rows({"path": "~/Downloads", "index": True, "skip": skip}, exclude={"patterns": out})
            w.python(JOB)
            facts = w.python(PRELUDE + "print(json.dumps(F.hand_out('Chat', 'facts', F.facts_data)))")
            said[name] = (self.told(), re.sub(r"Files counted [^\n]*", "", facts))
        self.assertEqual(len(set(said.values())), 1, said)
        self.assertIn("Downloads holds 17 installers, of 37 files.", said["b"][0])

    def test_a_scans_line_alone_promises_no_plan(self):
        """`hayfind setup` changes things, so the sentence about commands that only show must not stand below it."""
        import contextlib
        import io
        from unittest import mock
        from hayfind import suggest as S
        facts = {"folders": [], "counts": None, "now": 0, "scans": None, "covered": (), "by_name": False, "names": {}}
        row, out = S.Row("F1", "~/Papers", None, "indexed", None), io.StringIO()
        with mock.patch.object(S, "found", lambda *a: [("scans", row, {"n": 10, "d": 12})]), \
                mock.patch.object(S, "data", lambda: facts), mock.patch.object(S, "_count", lambda *a: None), \
                contextlib.redirect_stdout(out):
            S.cmd_suggest(None)
        self.assertIn("hayfind setup", out.getvalue())
        self.assertNotIn(S.FOOT, out.getvalue())

    def test_files_found_by_name(self):
        """Where hayfind finds installers and code by name, leaving them out costs that, and it's said."""
        line = "hayfind finds files by their names on this Mac, too. What is left out can't be found that way either."
        for on in (False, True):
            self.private(names={"search": on})
            self.assertEqual([line in self.said().split("\n"), line in self.told().split("\n")], [on, on])
        self.counts()
        self.assertNotIn(line, self.said() + self.told())

    def test_the_real_names_once_the_person_allowed_them(self):
        self.private(suggest={"share": "names"})
        self.w.hf("config", "facts")                     # it looks which are folders
        text = self.told()
        self.assertIn("~/Secretplan is a git repository", text)
        self.assertNotRegex(text, "salary|pkg")

    def test_an_error_names_nothing(self):
        self.private()
        text = self.told("def data():\n    raise OSError(2, 'gone', os.path.expanduser('~/Secretplan'))\nsuggest.data = data\n")
        self.assertEqual(leaks(text), [])
        self.assertNotIn("gone", text)

    def test_nothing_is_opened_or_listed(self):
        """The same answer with every disk call under the home folder made to fail, and none was tried."""
        self.private()
        code = "import os\n" + TRAP + "\n"
        want = self.told()
        got = self.w.python(PRELUDE + "from hayfind import suggest\n" + code + """
out = F.hand_out('Chat', 'suggest', suggest.data)
own = suggest.cmd_suggest
import contextlib, io
page = io.StringIO()
with contextlib.redirect_stdout(page):
    own(None)
print(json.dumps([out, page.getvalue(), hits]))""")
        self.assertEqual(got[0], want)
        # the deny list's own places, the same on every Mac, are resolved for the settings
        self.assertEqual([h for h in got[2] if h[0] != "readlink" or not h[1].startswith(("/.", "/Library/"))], [])
        self.assertIn("hayfind exclude ~/Secretplan", got[1])

    def papers(self, *scans, **more):
        """An index with these PDFs that have no text, and two that have some, in ~/Papers."""
        w = self.w
        tool = w.base / "pdftool"
        tool.write_text(PDFTOOL % sys.executable, encoding="utf-8")
        tool.chmod(0o755)
        for name in scans:
            w.file("Papers/%s.pdf" % name, "")
        for name in ("one", "two"):
            w.file("Papers/%s.pdf" % name, LONG)
        self.more = {"tools": dict(TOOLS, pdftotext=str(tool), pdfinfo=str(tool))}
        w.rows("~/Papers", **self.more)
        w.collect()
        self.counts(("~/Papers", dict(files=len(scans) + 2, documents=len(scans) + 2)))

    def test_scans(self):
        """By what the index knows of the PDFs it read. The app gets no folder and no number."""
        self.papers(*["s%d" % i for i in range(10)])
        out = self.said()
        self.assertIn("10 of the 12 PDFs in ~/Papers look like scans", out)
        self.assertEqual(self.commands(out), ["hayfind setup"])
        text = self.told()
        self.assertTrue(text.startswith("Some of the user's PDFs look like scans"), text)
        self.assertNotRegex(text.split("\n")[0], r"\d|Papers")
        self.w.rows("~/Papers", scans={"answer": "none"}, **self.more)
        self.assertEqual((self.said(), self.told()), (NOTHING + "\n", NOTHING))
        self.w.rows("~/Papers")
        for p in self.w.state.glob("index.db*"):
            p.unlink()
        self.assertEqual(self.told(), NOTHING)           # no index: nobody can tell

    def test_a_few_scans(self):
        self.papers(*["s%d" % i for i in range(9)])
        self.assertEqual(self.said(), NOTHING + "\n")
