"""_facts_checks.py: the checks test_s_facts and test_v_facts run, each on its own Python: what an app connected to the
setup server is told (hayfind/facts.py), and `hayfind config facts`, which shows it.

The home of LeakChecks holds a name that tells something in every place a name can stand: folders, patterns, plug-ins,
a volume, the home itself, the last change, an error. SECRETS lists them all, and leaks() looks for each in whatever an
app would get, in every spelling it could have there. Nothing here reads a real folder.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import os
import re
import shutil
import stat
import tempfile
import time
import unicodedata
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

from _overview_checks import FULL, Home, changed, leaves

ACUTE = chr(0xe9)
CAFE = "Caf%s-debts" % ACUTE
SECRETS = ("Secretplan", "Taxes", "Divorce", "Layoffs", CAFE, "Oldjob", "salary", "bonus", "Strangerapp", "Blackmail",
           "stranger-home", "Confession", "Cloudlove", "Hiddenmark", "Ownmodel", "Gonefolder", "wise-tool", "Afterhand")
SHARED = ("setup_overview", "setup_facts", "setup_suggest")
PRELUDE = """
from hayfind import facts as F, config, profile_store
import os
def counting(read):
    # estimate, or what facts.py uses of it as long as it isn't there, reading `read`()
    try:
        from hayfind import estimate as m
    except ImportError:
        import types, hayfind
        m = types.ModuleType("hayfind.estimate")
        m.STATES = ("counted", "not_allowed", "not_yet", "refused", "left_out", "missing", "no_folder", "not_downloaded",
                    "cant_tell")
        m.said = lambda f: "not counted: macOS may ask" if f.get("only_person") else {
            "counted": None, "not_yet": F.NOT_YET, "not_allowed": "not counted: macOS didn't allow it"}.get(
                f["state"], "not counted: " + f["state"])
        sys.modules["hayfind.estimate"] = hayfind.estimate = m
    if not hasattr(m, "FOR_SUGGEST"):
        m.FOR_SUGGEST = ("dmg", "pkg", "photos", "code", "repository", "repositories", "in_repositories")
    m.read_counts = lambda env=None: read()
    return m
if os.path.exists("counts.json"):
    counting(lambda: json.load(open("counts.json", encoding="utf-8")))
try:
    import hayfind.overview as O
    mac = O._mac
    O._mac = lambda: dict(mac(), free_disk_gb=100)          # it changes while a test runs
except SystemExit:
    pass                                                    # a profile that can't be used
def ask(app="Chat"):
    return [F.hand_out(app, "overview", F.overview_data), F.hand_out(app, "facts", F.facts_data)]
"""


def spellings(name):
    """How a name could stand in a text: composed, decomposed, small, percent-coded, as JSON escapes."""
    for s in (name, name.lower(), name.upper()):
        for form in ("NFC", "NFD"):
            x = unicodedata.normalize(form, s)
            yield x
            yield urllib.parse.quote(x)
            yield urllib.parse.quote(x, safe="").lower()
            yield json.dumps(x)[1:-1]


def leaks(text, secrets=SECRETS):
    """The secrets that stand in `text`."""
    low = [text, text.lower(), unicodedata.normalize("NFC", text).lower(), unicodedata.normalize("NFD", text).lower()]
    return [n for n in secrets if any(s in t for s in set(spellings(n)) for t in low)]


def plan_lines(home):
    """One line of every kind a plan has, about folders the settings hold."""
    a, b, new = home + "/Secretplan", home + "/Documents", home + "/Documents/Divorce"
    this_year = "%d-12-20T10:00:00+0200" % time.localtime().tm_year         # of another year a date says the year too
    return [
        {"what": "leaves_out", "path": a, "n": 12}, {"what": "only_here", "n": 3}, {"what": "conversations", "n": 4},
        {"what": "indexes", "path": a, "n": 40, "time": "5 minutes", "when": "tonight"},
        {"what": "needs_access", "path": b}, {"what": "not_counted", "path": b},
        {"what": "brings_back", "path": new, "outer": b, "n": 7}, {"what": "reads_again", "path": new, "outer": a, "n": 8},
        {"what": "leaves_names", "pattern": "salary*", "n": 9},
        {"what": "reads_names", "pattern": "bonus*", "path": b, "n": 2},
        {"what": "chats_off", "n": 30, "pages": 6}, {"what": "moved_stays", "old": a, "path": new, "n": 5},
        {"what": "moved_again", "old": a, "path": new, "n": 5}, {"what": "by_hand", "path": a, "n": 6},
        {"what": "schedule", "text": "Big jobs: at night."}, {"what": "model", "model": "Ownmodel", "download": 2.5,
                                                              "time": "3 hours"},
        {"what": "undoes", "date": this_year, "changes": [
            {"what": "left_out", "path": home + "/Gonefolder", "name": None, "key": None, "value": None}]},
        {"what": "lost", "n": 3}, {"what": "undoes_hand", "date": this_year, "changes": [
            {"what": "name_out", "path": None, "name": "salary*", "key": None, "value": None}]},
        {"what": "leads_to", "path": a, "target": "/Volumes/Blackmail"}]


def new_plan_lines(home):
    """The same for the kinds plan.py has beside those. Each says something about itself alone."""
    a, b, new = home + "/Secretplan", home + "/Documents", home + "/Documents/Divorce"
    return [
        {"what": "new_list"}, {"what": "new_list_leaves_out", "path": a, "n": 7, "rule": "hidden"},
        {"what": "new_list_leaves_out", "kind": "apps, in every folder", "n": 7, "rule": "default"},
        {"what": "held_until_now", "path": a, "n": 7, "rule": "left_out"}, {"what": "second_entries", "path": a, "n": 7},
        {"what": "inside_stays_out", "path": new, "outer": a}, {"what": "leaves_out", "path": a, "n": 7},
        {"what": "stays_in", "path": new, "outer": a}, {"what": "own_row", "path": a}, {"what": "own_row_gone", "path": a},
        {"what": "off_list", "path": a}, {"what": "cannot_tell_after", "path": a}, {"what": "goes_too", "path": a, "n": 7},
        {"what": "earlier_rule", "path": a, "n": 7, "rule": "pattern"}, {"what": "reads_back", "path": a, "n": 7},
        {"what": "later", "path": a}, {"what": "setting", "key": "names.search", "value": False},
        {"what": "app", "key": "sources.apple_notes", "value": True},
        {"what": "app", "key": "sources.apple_reminders", "value": None}, {"what": "model_none"}, {"what": "old_form"},
        {"what": "only_here", "n": 7}, {"what": "cannot_tell_before", "n": 7}, {"what": "pages_too", "n": 7},
        {"what": "chats_stay", "n": 7}, {"what": "held", "n": 7}, {"what": "unsure", "n": 7}, {"what": "cannot_count"},
        {"what": "leaves_names_in", "pattern": "salary*", "path": b, "n": 7},
        {"what": "reads_names_all", "pattern": "bonus*"}, {"what": "reads_folders", "pattern": "salary*", "n": 7},
        {"what": "reads_marked", "pattern": "salary*", "n": 7},
        {"what": "new_list_leaves_out", "path": new, "n": 7, "rule": "default", "file": True},
        {"what": "no_count", "path": a, "state": "missing", "only_person": False},
        {"what": "closed_by", "path": a, "outer": home + "/Layoffs"}, {"what": "closed_by", "path": a, "pattern": "salary*"},
        {"what": "app_asks", "n": 7}, {"what": "stays_out", "path": a, "old": home + "/Layoffs"},
        {"what": "not_there", "path": a, "n": 7}, {"what": "cannot_look", "path": a, "n": 7},
        {"what": "place_gone", "path": a, "old": home + "/Layoffs"}, {"what": "drive_gone", "path": a},
        {"what": "forgotten_go", "path": a, "n": 7},
        {"what": "order_moved", "path": a}, {"what": "archives_on"}, {"what": "archives_off", "n": 27, "in_archives": 57},
        {"what": "archives_shut"}, {"what": "archives_kept", "n": 25, "in_archives": 25},
        {"what": "indexes", "path": a, "n": 7}, {"what": "holds_archives", "archives": 7}]


class RenderChecks(object):
    maxDiff = None
    """The kinds a fact can have, on facts that are given. The table lies in the test's own state home."""

    def setUp(self):
        from hayfind import facts
        self.F = facts
        base = tempfile.mkdtemp(prefix="hf-fr-", dir="/tmp")
        self.addCleanup(shutil.rmtree, base, True)
        old = os.environ.get("HAYFIND_HOME")
        os.environ["HAYFIND_HOME"] = os.path.realpath(base)
        self.addCleanup(lambda: os.environ.pop("HAYFIND_HOME") if old is None else
                        os.environ.__setitem__("HAYFIND_HOME", old))

    def test_every_fact_of_the_page_has_a_kind(self):
        left = set()
        self.F.render("overview", dict(FULL, skips=[], keys=[]), "counts", left)
        self.assertEqual(left, set())

    def test_a_fact_without_a_kind_is_left_out_and_named(self):
        """A unit that adds a field to gather() is told here, and an app never sees it."""
        dicts = {way[:-1] for way, _v in leaves(FULL) if not isinstance(way[-1], int)} | {()}
        self.assertGreater(len(dicts), 15)
        for level in ("counts", "names"):
            before = self.F.render("overview", FULL, level)
            for way in sorted(dicts, key=str):
                left = set()
                text = self.F.render("overview", changed(FULL, way + ("added",), "/Volumes/Secretplan"), level, left)
                with self.subTest(way=way, level=level):
                    self.assertEqual(left, {".".join([k for k in way if not isinstance(k, int)] + ["added"])})
                    self.assertEqual(text, before)

    def test_a_telling_value_in_any_fact_never_comes_out(self):
        """Every value of the page's facts, one after the other, is a path."""
        for bad in ("/Volumes/Secretplan/Taxes", "Secretplan", ["Secretplan"], {"Secretplan": 1}):
            for way, _value in list(leaves(FULL)):
                with self.subTest(way=way, bad=bad):
                    try:
                        text = self.F.render("overview", changed(FULL, way, bad), "counts")
                    except Exception as e:                       # noqa: BLE001
                        text = self.F.error(e)                   # what hand_out() makes of it
                    self.assertEqual(leaks(text, ("Secretplan", "Taxes")), [])

    def test_a_plans_lines_at_both_levels(self):
        home = os.path.expanduser("~")
        rows = [home + "/Documents", home + "/Secretplan", home + "/Documents/Divorce"]
        plan = {"id": "p7", "rows": rows, "asked": [], "lines": plan_lines(home)}
        text = self.F.render("plan", plan, "counts")
        self.assertEqual(leaks(text), [])
        self.assertTrue(text.endswith("run `hayfind config apply p7` in Terminal."), text)            # not all is said
        for want in ("documents can't be found any more once this is applied. The files themselves stay where they are.",
                     "\n3 of them exist only in hayfind and can't be brought back.\n",
                     ": about 40 documents, about 5 minutes of work, tonight.",
                     "Indexes Documents: it needs Full Disk Access, so it waits until the index job has it.",
                     "Leaves out files and folders named a name pattern, in every folder: hayfind counts it in "
                     "Terminal, before you say yes.", "\nBig jobs: at night.\n", "Changes the model to another model: 2.5 GB",
                     "\nThis takes back the change of 20 December: left out another folder.\n",
                     "  3 documents can't be brought back: they existed only in hayfind."):
            self.assertIn(want, text)
        self.assertNotIn("leads to", text)
        person = "\n".join(self.F.for_person(plan))
        for want in ("Leaves out ~/Secretplan: 12 documents", "~/Secretplan leads to /Volumes/Blackmail.",
                     "Leaves out files and folders named salary*, in every folder: 9 documents", "to Ownmodel:"):
            self.assertIn(want, person)
        with self.assertRaises(KeyError):
            self.F.render("for_person", plan, "names")
        whole = self.F.render("plan", dict(plan, lines=plan["lines"][:4]), "counts")
        self.assertIn("Nothing has changed yet. To see this plan and apply it, run `hayfind config apply p7`", whole)

    def test_a_plan_says_the_same_for_a_folder_it_was_never_shown(self):
        """An app that guesses a path learns nothing from the plan, whatever is there and whoever has it left out."""
        home = os.path.expanduser("~")
        for level in ("counts", "names"):
            got = set()
            for rows, more in (([], {"n": 12}), ([], {"n": None}), ([home + "/Guess"], {"n": 0}),
                               ([home + "/Guess", home], {"n": 5, "outer": home})):
                if level == "names" and rows:
                    continue                                     # there the settings' folders are told by name
                for line in [{"what": w} for w in self.F.PLAN] + [None]:
                    lines = [dict(dict(line, path=home + "/Guess", outer=home, pattern="x*"), **more)] if line else []
                    got.add(self.F.render("plan", {"id": "p", "rows": rows, "lines": lines, "asked": [
                        {"what": "indexes", "said": "~/guess"}]}, level))
            self.assertEqual(len(got), 1, got)
            self.assertTrue(got.pop().startswith("Indexes ~/guess: hayfind counts it in Terminal, before you say yes.\n"
                                                 "hayfind can't show everything"))

    def test_one_guess_in_a_plan_hides_what_follows_from_it(self):
        """Lines the request didn't ask for, and figures, come from what is there: with a guess in the plan none goes
        out, whichever folder they are about. A yes or no to the guess would stand in any of them."""
        home = os.path.expanduser("~")
        a, b, docs = home + "/Secretplan", home + "/Secretplan/x", home + "/Documents"
        for level, rows in (("counts", [a, b]), ("counts", [b]), ("names", [])):
            same = set()
            for more in ([], [{"what": "brings_back", "path": b, "outer": a, "n": 3}],
                         [{"what": "only_here", "n": 3}, {"what": "by_hand", "path": b, "n": 1}],
                         [{"what": "conversations", "n": 3}, {"what": "lost", "n": 1},
                          {"what": "leaves_out", "path": docs, "n": 9}],
                         [{"what": "model", "model": "Model-A", "download": 1, "time": "3 hours"}],
                         [{"what": "chats_off", "n": 3, "pages": 2}], [{"what": "leads_to", "path": a, "target": b}],
                         new_plan_lines(home)):
                lines = [{"what": "leaves_out", "path": a, "n": 12}] + more
                same.add(self.F.render("plan", {"id": "p", "rows": rows, "lines": lines, "asked": [
                    {"what": "leaves_out", "said": "~/Secretplan"}]}, level))
            self.assertEqual(len(same), 1, same)
            self.assertNotRegex(same.pop(), r"\d")
        got = {self.F.render("plan", {"id": "p", "rows": rows, "asked": [
            {"what": "leaves_out", "said": "Documents"}, {"what": "indexes", "said": "~/Secretplan"}], "lines": [
            {"what": "leaves_out", "path": docs, "n": n}, {"what": "indexes", "path": a, "n": 1}][:some]}, "counts")
            for n in (0, 3, 9) for rows in ([], [a, b]) for some in (0, 1, 2)}
        self.assertEqual(len(got), 1, got)
        self.assertTrue(got.pop().startswith("Leaves out Documents: hayfind counts it in Terminal, before you say yes.\n"
                                             "Indexes ~/Secretplan: hayfind counts it"))
        both = self.F.render("plan", {"id": "p", "rows": [], "asked": [{"what": "indexes", "said": "~/x"}], "lines": [
            {"what": "indexes", "path": a, "n": 1}, {"what": "schedule", "text": "Big jobs: at night."}]}, "counts")
        self.assertIn("\nBig jobs: at night.\n", both)                              # it says nothing of a folder

    def test_a_plan_says_what_the_app_asked_for_or_nothing(self):
        """Without `asked` nobody knows whether there is a guess in the plan: no line of any kind is told. Nor with an
        entry that can't be read, nor when a line itself says that the app guessed it."""
        home = os.path.expanduser("~")
        a, docs = home + "/Secretplan", home + "/Documents"
        for what in self.F.PLAN:
            if what == "schedule":
                continue
            for line in [x for x in plan_lines(home) + new_plan_lines(home) if x["what"] == what]:
                for more, noted in (({}, {"asked"}), ({"asked": None}, {"asked"}),
                                    ({"asked": [{"what": "leaves_out"}]}, {"asked.said"}),
                                    ({"asked": [{"said": "Documents"}]}, {"asked.what"}),
                                    ({"asked": [{"what": "new", "said": "Documents"}]}, {"asked.what"}),
                                    ({"asked": [], "lines": [dict(line, said="~/x")]}, set())):
                    left = set()
                    with self.subTest(what=what, more=more):
                        text = self.F.render("plan", dict({"id": "p", "rows": [a, docs], "lines": [line]}, **more),
                                             "counts", left)
                        self.assertEqual(text.count("\n"), 0, text)
                        self.assertTrue(text.startswith("hayfind can't show everything"), text)
                        self.assertEqual(left, noted)
        for what, head in self.F.ASKED.items():
            for said, name in (("~/guess7", "~/guess7"), ("Documents", "Documents")):
                text = self.F.render("plan", {"id": "p", "rows": [a], "lines": [
                    {"what": "own_row", "path": docs}], "asked": [{"what": what, "said": said}]}, "counts")
                if said == "Documents" and what != "names":
                    self.assertEqual(text.split("\n")[0], "Documents is indexed already, and gets a row of its own.")
                else:                                            # a pattern that is there already would tell itself, too
                    self.assertEqual(text.split("\n")[:-1], [head.format(path=name) + self.F.TERMINAL])

    def test_what_comes_first_beside_a_folder_the_app_knows(self):
        """The plan's own lines stay, but the one about order.first: it holds the folder as the settings write it."""
        docs = os.path.expanduser("~") + "/Documents"
        plan = {"id": "p", "rows": [docs], "asked": [{"what": "leaves_out", "said": "Documents"}, {
            "what": "first", "said": ["F9", "notes"]}], "lines": [{"what": "leaves_out", "path": docs, "n": 7}, {
                "what": "setting", "key": "order.first", "value": ["~/Secretplan", "notes"]}]}
        got = self.F.render("plan", plan, "counts").split("\n")
        self.assertEqual([x.split(":")[0] for x in got[:2]], ["Search by meaning gets ready first", "Leaves out Documents"])
        self.assertIn("first: F9, notes. Then", got[0])
        self.assertIn("7 documents can't be found", got[1])
        self.assertEqual(len(got), 3)
        self.assertNotIn("can't show everything", got[2])

    def test_every_kind_of_line_has_words(self):
        """Each kind of a plan on a folder the app was shown and on one it wasn't, and for the person."""
        home = os.path.expanduser("~")
        rows = [home + "/Documents", home + "/Secretplan", home + "/Documents/Divorce"]
        lines = plan_lines(home) + new_plan_lines(home)
        self.assertEqual({x["what"] for x in lines} - set(self.F.PLAN), set())
        self.assertEqual(set(self.F.PLAN) - {x["what"] for x in lines}, set())
        for line in lines:
            with self.subTest(line=line):
                left = set()

                def one(rows, level="counts"):
                    return self.F.render("plan", {"id": "p", "rows": rows, "asked": [], "lines": [line]}, level,
                                         left).split("\n")[:-1]
                got = one(rows)
                self.assertEqual(left, set())
                self.assertEqual(leaks("\n".join(got)), [])
                told = line["what"] not in ("no_count", "closed_by", "leads_to", "stays_in",       # it follows another
                                            "reads_folders", "reads_marked",                   # a name's own
                                            "app_asks", "stays_out", "not_there", "cannot_look", "place_gone",
                                            "drive_gone", "forgotten_go", "order_moved") and "file" not in line
                self.assertEqual(len(got), 1 if told else 0, got)
                self.assertEqual(one([]) if "Secretplan" in str(line.get("path")) else [], [])
                self.assertEqual(one([], "names") if "Secretplan" in str(line.get("path")) else [], [])
                if line["what"] != "no_count":                                     # estimate.py has its words
                    self.assertEqual(len(self.F.for_person({"id": "p", "rows": rows, "lines": [line]})), 1)

    def test_the_lines_plan_py_has(self):
        home = os.path.expanduser("~")
        rows = [home + "/Documents", home + "/Secretplan", home + "/Documents/Divorce"]
        text = self.F.render("plan", {"id": "p", "rows": rows, "asked": [], "lines": new_plan_lines(home)}, "counts")
        self.assertEqual(leaks(text), [])
        text = text.replace(" (its name isn't shared with this app)", "")                          # once for each folder
        secret, inside = [re.search(p, text).group(1) for p in (r"Leaves out (F\d+):", r"(Documents/F\d+) is inside it")]
        self.assertEqual(text.split("\n"), [x % {"s": secret, "i": inside} for x in """\
This is the first change to your folders since the upgrade. hayfind puts your folders and what you leave out into one list. \
That list does some things differently.
%(s)s: 7 documents can't be found any more once this is applied, left out by default from now on.
apps, in every folder: 7 documents can't be found any more once this is applied, left out by default from now on.
%(s)s: 7 documents can't be found any more once this is applied. You had left it out before, and hayfind had kept \
them to be safe.
%(s)s was in the index twice: 7 second entries go, each file stays once.
You index %(i)s, which is inside %(s)s, a folder you leave out. It wasn't indexed until now, and that stays so.
Leaves out %(s)s: 7 documents can't be found any more once this is applied. The files themselves stay where they are.
%(i)s is inside it and stays indexed, because it has a row of its own.
%(s)s is indexed already, and gets a row of its own.
%(s)s loses its own row and stays indexed with the folder it's in.
%(s)s goes off your list and stays left out with the folder it's in.
%(s)s goes off your list. Whether it's indexed after that, hayfind can't say here: no index run has looked at every \
folder of your list yet.
7 documents in %(s)s can't be found any more either.
7 documents in %(s)s were left out already, and hayfind had kept them. They go with this change.
Reads %(s)s again: about 7 documents.
hayfind can't look at %(s)s now. What it holds from there stays for now, and goes once the folder can be opened.
Switches finding files by name off.
Switches on Apple Notes.
Switches to its default Apple Reminders.
Switches search by meaning off: hayfind then finds exact words only.
Your folder list goes back to its old form. What only the new list leaves out is read again.
7 of them exist only in hayfind and can't be brought back.
hayfind couldn't look at 7 documents of these just now, so it can't say whether they were left out before.
7 web pages only these conversations link to go too.
7 conversations stay although the folder is left out: hayfind has the only copy.
7 of all these are left out only by a marker file or a link that changed. When that's many at once, hayfind keeps \
them for now.
hayfind can't look at the place of 7 documents now. They stay, and what is left out goes once it can.
The index can't be read now, so hayfind can't say how many documents go, or how many of them exist only there.
Leaves out files and folders named a name pattern, in Documents: hayfind counts it in Terminal, before you say yes.
Reads files and folders named a name pattern in every folder again. You had left them out by name.
Looks into the archives in your folders. The documents inside them become searchable too; hayfind hasn't counted those.
Stops looking into archives: 27 archives and 57 files in them can't be found any more once this is applied. Nothing on \
your disk changes.
Stops looking into archives.
You had switched off looking into archives, and hayfind had kept 25 archives and 25 files in them. They go with this \
change.
Indexes %(s)s: about 7 documents.
It holds 7 archives. The documents inside them become searchable too; hayfind hasn't counted those.
hayfind can't show everything this plan does in the chat. To see all of it and apply it, run `hayfind config apply \
p` in Terminal.""".split("\n")])
        for line, want in ((dict(what="archives_off", n=1, in_archives=3),
                            "Stops looking into archives: 1 archive and 3 files in it can't be found any more once this is "
                            "applied. Nothing on your disk changes."),
                           (dict(what="archives_off", n=3, in_archives=12, names=True),
                            "Stops looking into archives: 12 files in 3 archives can't be found any more once this is applied. "
                            "The archives themselves can be found by their names after the next index run. Nothing on your disk "
                            "changes."),
                           (dict(what="archives_off", n=1, in_archives=1, names=True),
                            "Stops looking into archives: 1 file in 1 archive can't be found any more once this is applied. The "
                            "archive itself can be found by its name after the next index run. Nothing on your disk changes."),
                           (dict(what="archives_off", n=2, names=True),
                            "Stops looking into archives: 2 archives can't be found any more once this is applied, until the "
                            "next index run lists their names. Nothing on your disk changes."),
                           (dict(what="archives_kept", n=1), "You had switched off looking into archives, and hayfind had "
                                                             "kept 1 archive. It goes with this change."),
                           (dict(what="archives_kept", n=0, in_archives=1),
                            "You had switched off looking into archives, and hayfind had kept 1 file in an archive. It goes "
                            "with this change."),
                           (dict(what="holds_archives", archives=1), "It holds 1 archive. The documents inside it become "
                                                                     "searchable too; hayfind hasn't counted those.")):
            self.assertEqual(self.F.render("plan", {"id": "p", "rows": rows, "asked": [], "lines": [line]},
                                           "counts").split("\n")[0], want)
        from hayfind import plan                             # and a line about one, as Terminal writes it
        docs = home + "/Documents"
        for line in [{"what": w, "path": docs, "n": 1} for w in ("by_hand", "earlier_rule", "goes_too", "second_entries")] + [
                {"what": "earlier_rule", "path": docs, "n": 0, "in_archives": 1},
                {"what": "moved_stays", "old": docs, "path": home + "/Docs", "n": 1}] + [
                {"what": w, "n": 1} for w in ("conversations", "only_here", "lost", "pages_too", "chats_stay", "held", "unsure")]:
            with self.subTest(line=line):
                self.assertEqual(self.F.for_person({"id": "p", "rows": [], "lines": [line]})[0], plan.words(line))
        line = {"what": "held_until_now", "path": docs, "n": 1, "rule": "left_out"}
        self.assertIn("1 document can't be found any more once this is applied. You had left it out before, and hayfind had "
                      "kept it to be safe.", self.F.for_person({"id": "p", "rows": [], "lines": [line]})[0])
        for n, kept in ((1, "kept it to be safe"), (2, "kept them to be safe")):
            self.assertIn(kept, "\n".join(plan._move_lines([dict(line, n=n)])))
        for line in ({"what": "reads_folders", "pattern": "salary*"}, {"what": "reads_marked", "pattern": "salary*"},
                     {"what": "held_until_now", "path": home + "/Documents", "n": 7, "rule": "left_out", "file": True}):
            for level in ("counts", "names"):                    # a real name isn't told, and it's said that one is missing
                text = self.F.render("plan", {"id": "p", "rows": rows, "asked": [], "lines": [line]}, level)
                self.assertEqual(text, "hayfind can't show everything this plan does in the chat. To see all of it and "
                                 "apply it, run `hayfind config apply p` in Terminal.")
        size = {"what": "model", "model": "Qwen3-Embedding-4B", "time": "3 hours"}
        said = [self.F.for_person({"id": "p", "rows": [], "lines": [dict(size, **more)]})[0].split(": ", 1)[1].split(
            " then")[0] for more in ({"fetch": True}, {"download": 2.5}, {})]
        self.assertEqual(said[:2], ["a download, hayfind doesn't know how big,", "2.5 GB to download,"])
        self.assertNotIn("download", said[2])
        only = self.F.render("plan", {"id": "p", "rows": [home + "/Documents"], "asked": [], "lines": [
            {"what": "leaves_out", "path": home + "/Taxes", "n": 7}, {"what": "stays_in", "path": home + "/Documents"}] + [
                {"what": w, "n": 7} for w in ("conversations", "only_here", "pages_too", "chats_stay", "held", "unsure",
                                              "cannot_tell_before")]}, "counts")
        self.assertEqual(only.count("\n"), 0, only)                 # each would say something of the line that isn't there
        for line in ({"what": "new_list_leaves_out", "kind": "Taxes", "n": 7, "rule": "default"},
                     {"what": "setting", "key": "plugin_paths", "value": "/Taxes"},
                     {"what": "setting", "key": "schedule.big", "value": "Taxes"},
                     {"what": "setting", "key": "schedule.quiet_hours", "value": "Taxes"},
                     {"what": "app", "key": "sources.taxes", "value": True},
                     {"what": "app", "key": "sources.apple_notes", "value": "Taxes"}):
            text = self.F.render("plan", {"id": "p", "rows": [], "asked": [], "lines": [line]}, "counts")
            self.assertEqual(text.count("\n"), 0, text)
            self.assertEqual(leaks(text), [])
        for level in ("counts", "names", None):
            for what in set(self.F.PLAN) - ({"no_count"} if level is None else set()):        # estimate.py's words
                plan = {"id": "p", "rows": [], "asked": [], "lines": [{"what": what}]}      # it lacks what belongs in it
                with self.subTest(what=what, level=level):
                    text = self.F.render("plan", plan, level) if level else "".join(self.F.for_person(plan))
                    self.assertNotIn("None", text)
        text = self.F.render("plan", {"id": "p", "rows": [], "asked": [], "lines": [
            {"what": "new_list_leaves_out", "path": home + "/Documents", "n": 7, "rule": "Taxes"}]}, "counts")
        self.assertEqual(text.split("\n")[0], "Documents: 7 documents can't be found any more once this is applied, left "
                         "out by the new rules.")
        inside = {"what": "inside_stays_out", "path": home + "/Documents", "outer": home + "/Taxes"}
        text = self.F.render("plan", {"id": "p", "rows": [inside["path"]], "asked": [], "lines": [inside]}, "counts")
        self.assertEqual(text.count("\n"), 0, text)                        # that a folder not shown is around this one
        text = self.F.render("plan", {"id": "p", "rows": [], "asked": [], "lines": [
            {"what": "reads_names_all", "pattern": "x*"}]}, "counts")
        self.assertIn("can't show everything", text.split("\n")[1])                              # not which names

    @unittest.skipUnless(importlib.util.find_spec("hayfind.plan"), "hayfind.plan isn't in this tree")
    def test_the_words_are_those_of_the_plan(self):
        """What the person reads in Terminal and in an app's window is the same, for each kind plan.py has. A kind it
        gains and this module doesn't know fails here."""
        from hayfind import plan
        home = os.path.expanduser("~")
        words = Path(plan.__file__).read_text(encoding="utf-8")
        words = words[words.index("\ndef words("):words.index("\ndef _seconds(")]
        kinds = set(re.findall(r'^        "(\w+)": lambda', words, re.M)) | set(
            re.findall(r'what == "(\w+)"', words)) | {"undoes", "undoes_hand"}
        self.assertGreater(len(kinds), 35)
        self.assertEqual(kinds - set(self.F.PLAN), set())
        self.assertEqual(set(plan.CHANGED), set(self.F._CHANGES))
        self.assertEqual(set(plan.BUNDLES.values()), set(self.F._GROUPS))
        self.assertEqual(set(plan.APPS), set(self.F._SWITCHES))
        n = 0
        for line in plan_lines(home) + new_plan_lines(home):
            if line["what"] in kinds and line["what"] not in ("model", "no_count"):
                n += 1
                with self.subTest(line=line):
                    self.assertEqual([x.strip() for x in self.F.for_person({"id": "p", "rows": [], "lines": [line]})],
                                     [plan.words(line).strip()])
        self.assertGreater(n, 35)
        for mark in (0x200B, 0x200E, 0x200F, 0x61C):             # and two names that look alike don't there either
            line = {"what": "leaves_out", "path": home + "/Tax" + chr(mark) + "es", "n": 7}
            text = self.F.for_person({"id": "p", "rows": [], "lines": [line]})[0]
            self.assertIn("Tax" + chr(92) + "u%04xes" % mark, text)
            self.assertEqual(text.strip(), plan.words(line).strip())

    def test_what_an_app_wrote_goes_back_cut(self):
        long_ = "~/" + "x" * 3000000
        text = self.F.render("plan", {"id": "p", "rows": [], "lines": [], "asked": [
            {"what": "indexes", "said": long_}]}, "counts")
        self.assertIn("xxx...", text)
        self.assertLess(len(text), 1400)

    def test_a_plans_figures_and_words(self):
        home = os.path.expanduser("~")
        docs = home + "/Documents"

        def one(level="counts", **line):
            return self.F.render("plan", {"id": "p", "rows": [docs], "asked": [], "lines": [line]}, level).split("\n")
        self.assertEqual(one(what="reads_again", path=docs, outer=docs, n=1)[0],
                         "Reads Documents again: about 1 document. You had left it out, and it's inside Documents.")
        self.assertEqual(one(what="leaves_out", path=docs, n=0)[0], "Leaves out Documents.")
        self.assertEqual(len(one(what="conversations", n=0)), 1)                   # a line that would say 0
        self.assertTrue(one(what="chats_off", n=2, pages=0)[0].startswith(
            "Switches off Claude Code chats: searches stop finding 2 conversations once this is applied. hayfind keeps"))
        for line in ({"what": "new_kind", "path": "/Volumes/Secretplan"}, {"what": "schedule", "text": "Now: /Taxes"},
                     {"what": "indexes", "path": docs, "n": 3, "time": "Secretplan", "when": "now"},
                     {"what": "indexes", "path": docs, "n": 3, "time": "a day", "when": "when Secretplan is quiet"},
                     {"what": "leaves_out", "path": docs, "n": 3, "added": "Secretplan"}):
            got = one(**line)
            self.assertIn("can't show everything", got[-1], line)
            self.assertEqual(leaks("\n".join(got)), [])

    def test_a_name_with_characters_that_cannot_be_seen(self):
        c = self.F.clean
        odd = ["a", "a ", " a", "a  b", "a b", "a" + chr(0x200b), "a" + chr(0x202e) + "b", "a" + chr(0xa0) + "b", "a\nb",
               "a\tb", "a\\nb", "a\\u{a}b", "a" + chr(0xfe0f), "a" + chr(0xe0041), "a" + chr(0x3164), chr(0x2800), "",
               "a" + chr(0xad) + "b", "a" + chr(0x2028) + "b", "a\x1b[2Jb", "a" + chr(0xd800)]
        got = [c(x) for x in odd]
        self.assertEqual(len(set(got)), len(odd), got)
        for x in got:
            self.assertEqual([ch for ch in x if unicodedata.category(ch)[0] in "CZ" and ch != " "], [])
        self.assertEqual(c("Caf%s 2026 (new)" % ACUTE), "Caf%s 2026 (new)" % ACUTE)
        self.assertEqual(c(unicodedata.normalize("NFD", CAFE)), CAFE)
        self.assertLessEqual(len(self.F.app_name("x" * 9000)), 90)
        self.assertEqual(self.F.app_name("\n  Chat\nto an app: yes"), "Chat\\u{a}to an app: yes")

    def test_errors_never_use_their_own_words(self):
        from hayfind import config, profile_store, statefolder
        path = "/Users/example/Secretplan"
        seen = set()
        for e in (OSError(13, "Permission denied", path), ValueError(path), KeyError(path), RuntimeError(path),
                  config.ProfileError("not_json", path), SystemExit(path), profile_store.Changed(),
                  profile_store.Busy(), statefolder.Missing(path), UnicodeDecodeError("utf-8", b"Secretplan", 0, 1, path),
                  self.F.Unreadable(path)):
            text = self.F.render("error", e, "names")
            self.assertEqual(leaks(text), [], e)
            self.assertRegex(text, r"\A[^/]+\Z")
            seen.add(text)
        self.assertEqual(len(seen), 5)

    def test_what_is_missing_is_put_right_by_the_setup_that_does_it(self):
        """Without settings the one that asks; with them the one that keeps them and makes the folder again."""
        from hayfind import statefolder
        base = os.environ["HAYFIND_HOME"]
        profile = os.path.join(base, "profile.json")
        with mock.patch.dict(os.environ, HAYFIND_PROFILE=profile):
            self.assertEqual(self.F.error(statefolder.Missing("x")), "hayfind isn't set up on this Mac yet. `hayfind "
                                                                     "setup` in Terminal does that.")
            with open(profile, "w") as f:
                f.write("{}")
            self.assertEqual(self.F.error(statefolder.Missing("x")), self.F.E_FOLDER)
            self.assertIn(" `%s` in" % statefolder.setup_command(), self.F.E_FOLDER)

    def test_the_models_and_the_ready_sentences(self):
        from hayfind import fit, tiers
        known = sorted(tiers.models())[0]
        rep = {"total_gib": 16.0, "free_gib": 9.0, "default": known, "exact_only": False, "when": "x", "models": [
            {"role": None, "name": tiers.display_name(known), "say": ["It fits."], "model": known, "verdict": fit.FITS,
             "why": None, "peak_gib": 3, "floor_gib": 4, "total_gib": 16, "free_gib": 9},
            {"role": None, "name": "Ownmodel", "say": ["Ownmodel is big"], "model": "Ownmodel", "verdict": None,
             "why": None, "peak_gib": None, "floor_gib": None, "total_gib": 16, "free_gib": 9}]}
        left = set()
        text = self.F.render("models", rep, "names", left)
        self.assertEqual((left, leaks(text)), (set(), []))
        self.assertIn(tiers.display_name(known), text)
        self.assertIn("another model", text)
        text = self.F.render("say", {"say": "cant_change", "key": "suggest.share"}, "counts")
        self.assertIn("hayfind config set suggest.share=VALUE", text)
        self.assertIn("the schedule, the model, what search by meaning gets ready first and whether files are found by name.", text)
        for key in ("tools.wise-tool", "/Users/example/Secretplan", "readers.Oldjob.on"):
            self.assertEqual(leaks(self.F.render("say", {"say": "undo_touches", "key": key}, "counts")), [], key)
        self.assertNotIn("Secretplan", self.F.render("say", {"say": "apply", "id": "Secretplan/../x"}, "counts"))

    def test_every_line_of_the_schedule_has_its_kind(self):
        """What when.py says today comes through whole, and a line with a path or a word it never says doesn't."""
        from hayfind import when as W
        now = [getattr(W, n) for n in (
            "PAUSED OFF BUILDING POWER LOW_POWER HOT MEMORY AWAY NIGHT QUIET UP_TO_DATE CLASH_NOW NEVER_NOW NEVER_NEXT "
            "NO_JOB INDEXING BUILDING_NEXT SHORT SOON CANT_TELL AS_IN_016").split()]
        for text in now:
            text = re.sub("%d", "7", text).replace("%%", "%").replace("%s", "tomorrow, 06:00")
            line = "Now".ljust(W.WIDTH) + text
            self.assertEqual(self.F._schedule_line(line), line)
        for n in (1, 5):
            self.assertIsNotNone(self.F._sleep(W.SLEEPS % n + " " + W.LID))
        base = {"big": "idle", "new": "now", "night": "01:00-06:00", "light_on_battery": False, "heavy_needs_ac": True,
                "quiet_hours": None, "why": None, "policy": "idle", "idle_min_s": 300}
        n = 0
        for big in ("idle", "night", "never", "off"):
            for new in ("now", "idle", "night"):
                for more in ({}, {"night": "23:00-07:00"}, {"light_on_battery": True}, {"quiet_hours": "22:00-07:00"}):
                    to = dict(base, big=big, new=new, **more)
                    for line in W.changes(base, to) + W.changes(to, base):
                        self.assertEqual(self.F._plan_words(line), line)
                        n += 1
        self.assertGreater(n, 50)
        for eff in (dict(base, big=big, new=new) for big in ("idle", "night", "never", "off") for new in (
                "now", "idle", "night")):
            for text in (W.big_words(eff), W.new_words(eff)):
                self.assertEqual(self.F._when_words(text), text)
        self.assertNotIn("secretplan", self.F._texts_of("lines"))
        for bad in ("Quiet hours: Secretplan.", "Big jobs: at night Taxes."):
            self.assertIsNone(self.F._plan_words(bad))
        for bad in ("Now                 reading Secretplan", "Big jobs            Secretplan, at night",
                    "Folder              Secretplan", "Now                 reads /Volumes/Taxes", "Big jobs            ~/x"):
            self.assertIsNone(self.F._schedule_line(bad))

    def test_no_state_reason_or_code_is_unknown_here(self):
        """What overview.py, when.py and locations.py can say today is on the lists of facts.py, and what isn't on them
        is noted."""
        from hayfind import locations as L, overview as O, when as W
        here = Path(self.F.__file__).parent

        def source(name, start="", end="\\Z"):
            text = (here / name).read_text(encoding="utf-8")
            return re.search("(?ms)%s.*?%s" % (start, end), text).group()
        folders, one = source("overview.py", "^def folders", "^def "), source("overview.py", "^def _changes", "^def ")
        said = set(re.findall(r'state(?:="|"\] = "|": ")(\w+)"', folders)) | set(re.findall(r'"(\w+)" if row.index else '
                                                                                       r'"(\w+)"', folders)[0])
        self.assertGreaterEqual(len(said), 5)
        self.assertEqual(said, set(self.F._STATES))
        self.assertEqual(set(O._STATES), set(self.F._STATES))
        whys = set(re.findall(r'why="(\w+)"', folders)) | {
            w for x in re.findall(r'\["why"\] = ([^\n]*)', folders) for w in re.findall(r'"(\w+)"', x)}
        self.assertGreaterEqual(len(whys), 7)
        self.assertEqual(whys | {L.DENIED, L.OWN_FOLDER, L.FILE_ROW}, set(self.F._WHYS))
        kinds = set(re.findall(r'say\("(\w+)"', one)) | set(re.findall(r'"(\w+)"', "".join(re.findall(
            r'what = ("taken_off".*?)\n +say', one, re.S))))
        self.assertGreaterEqual(len(kinds), 8)
        self.assertEqual(kinds | {"old_form"}, set(self.F._CHANGES))               # that one is plan.py's
        for what in self.F._CHANGES:
            self.assertTrue(O.changes_words([{"what": what, "path": None, "name": None, "key": None, "value": None}]))
        codes = set(re.findall(r'say\("(\w+)"', Path(W.__file__).read_text(encoding="utf-8")))
        self.assertGreaterEqual(len(codes), 17)
        self.assertEqual(codes, set(self.F._CODES))
        rules = set(re.findall(r'(?m)^[A-Z_]+ = "(\w+)" ', source("locations.py", "^INDEXED = ", "^NOT_LEFT_OUT")))
        self.assertGreaterEqual(len(rules), 16)
        self.assertEqual(rules - set(self.F._WHY) - set(self.F._NOT_TOLD), set())
        for way in (("folders", 0, "state"), ("folders", 2, "why"), ("schedule", "now", "code"), ("apps", 0, "state"),
                    ("last_change", "changes", 0, "what"), ("default_skips", 0), ("schedule", "lines", 0),
                    ("scans", "answer")):
            left = set()
            with self.subTest(way=way):
                try:
                    text = self.F.render("overview", changed(FULL, way, "brand_new"), "counts", left)
                except KeyError:
                    text = ""                                    # overview.lines() needs a state
                self.assertNotIn("brand_new", text)
                self.assertEqual(left, {".".join(k for k in way if not isinstance(k, int))})

    def test_two_folders_never_share_a_number_whatever_the_volume_can_hold(self):
        a, b = "/Volumes/x/Work", "/Volumes/x/work"
        one = self.F._Names("counts", [a])
        n = one.numbers[a]
        two = self.F._Names("counts", [b, a])
        self.assertEqual(two.numbers[a], n)
        self.assertNotEqual(two.numbers[b], n)
        three = self.F._Names("counts", ["/Volumes/x/WORK/"])
        self.assertIn(list(three.numbers.values())[0], (n, two.numbers[b]))


class LeakChecks(object):
    maxDiff = None
    """The home that is built to leak."""

    def setUp(self):
        base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-fc-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(base), True)
        self.w = Home(base)

    def leaky(self, share=None, index=True):
        w = self.w
        for rel in ("Documents/a.md", "Documents/Taxes/b.md", "Documents/Divorce/c.md", "Secretplan/d.md",
                    "Gonefolder/e.md", "%s/f.md" % CAFE, "Documents/Confession.md", "Marked/g.md",
                    "Library/Mobile Documents/com~apple~CloudDocs/Cloudlove/h.md", "Other/bonus1.md"):
            w.file(rel)
        w.file("Marked/.Hiddenmark", "")
        skip = {"path": "~/Other", "index": True, "skip": ["bonus*"]}
        self.rows = ["~/Documents", "~/Documents/Taxes", "-~/Documents/Divorce", "~/Secretplan", "-~/Gonefolder",
                     "~/" + CAFE, "-~/Documents/Confession.md", "~/Marked", "/Volumes/Blackmail",
                     "-/Volumes/Blackmail/Old", "~", skip,
                     "~/Library/Mobile Documents/com~apple~CloudDocs/Cloudlove"]
        self.more = {"exclude": {"patterns": ["salary*"], "marker_file": ".Hiddenmark"},
                     "sources": {"strangerapp": True}, "tools": {"wise-tool": "/opt/wise-tool/bin/x"}}
        if share:
            self.more["suggest"] = {"share": share}
        w.rows(*self.rows, **self.more)
        if index:
            w.collect()
        shutil.rmtree(str(w.home / "Gonefolder"))
        (w.base / "counts.json").write_text(json.dumps({
            "version": 1, "at": 1797800000, "started_by": "app", "total": {}, "folders": [
                self.entry("~/Documents", "counted", 5), self.entry("~/Secretplan", "counted", 7),
                self.entry("~/Afterhand", "counted", 8), self.entry("~/Marked", "left_out"),
                dict(self.entry("~/Downloads", "not_allowed"), only_person=True)]}), encoding="utf-8")

    def entry(self, path, state, n=None):
        path = path.replace("~", str(self.w.home), 1)
        return {"path": path, "ticked": True, "indexed": True, "state": state, "only_person": False, "link": None,
                "files": n and n + 1, "documents": n, "not_downloaded": n and 0, "too_big": n and 0,
                "folders_not_downloaded": n and 0, "folders_unread": n and 0, "kinds": n and {"md": [n, 100]}}

    def py(self, code, *args):
        return self.w.python(PRELUDE + code, *args)

    def ask(self):
        return self.py("print(json.dumps(ask()))")

    def number(self, name):
        """{name: number} as the table has it."""
        t = json.loads((self.w.state / "settings/shared/folders.json").read_text(encoding="utf-8"))
        got = [int(n) for n, x in t["folders"].items() if x["path"] and x["path"].endswith("/" + name)]
        self.assertEqual(len(got), 1, (name, t))
        return got[0]

    # ------------------------------------------------------------------ the promise

    def test_no_name_leaves_at_counts(self):
        """Every kind of answer, on the leaky home, with a change in the history that names a folder and a pattern."""
        self.leaky()
        got = self.py("""
rows = [r for r in config.load().data["locations"] if "Oldjob" not in r["path"]]
profile_store.mutate(lambda d: dict(d, locations=rows + [{"path": "~/Oldjob", "index": False}], exclude=dict(
    d["exclude"], patterns=["salary*", "bonus-*"])), who="Strangerapp")
home = os.path.expanduser("~")
out = ask()
says = ["F%d" % n for n in range(1, 16)] + ["Documents/F%d" % n for n in range(1, 16)] + ["Documents", "iCloud Drive"]
out += [F.hand_out("Chat", "why", lambda s=s: F.why_data(s)) for s in says]
left = set()
from hayfind import overview
F.render("overview", overview.gather(advanced=True, disk=False), "counts", left)
F.render("facts", F.facts_data(), "counts", left)
F.render("why", F.why_data("Documents"), "counts", left)
out += [json.dumps(F.folder_facts())]
plan = {"id": "p1", "rows": F._rows(), "asked": [], "lines": json.loads(sys.argv[1])}
out += [F.hand_out("Chat", "plan", lambda: plan)]
print(json.dumps({"out": out, "left": sorted(left)}))
""", json.dumps(plan_lines(str(self.w.home)) + new_plan_lines(str(self.w.home))))
        self.assertEqual(got["left"], [])
        for text in got["out"]:
            self.assertEqual(leaks(text), [], text)
        page, facts = got["out"][:2]
        for want in ("left out    Documents/F", "a name pattern", "a plug-in", "Last change", "iCloud Drive/F",
                     "(its name isn't shared with this app)"):
            self.assertIn(want, page)
        # no index run has looked at the folder that was left out just now: it may lead into these
        self.assertRegex(facts, r"(?m)^Documents: waiting; \d+ documents? in the index; 5 documents hayfind can read \(5 "
                                r"Markdown\), of 6 files$")
        self.assertRegex(facts, r"(?m)^Downloads: waiting; not counted: macOS may ask")
        self.assertRegex(facts, r"(?m)^Desktop: waiting; not counted yet: ")
        self.assertNotRegex(facts, r"not counted[^\n]*\b0\b|\b0 documents")
        self.assertTrue(any("is left out." in t for t in got["out"]))
        # and the test can see a leak: the person's own page holds the names
        rc, own, _err = self.w.hf("config")
        self.assertEqual(rc, 0)
        self.assertGreater(len(leaks(own)), 8)

    def test_the_count_job_file(self):
        """Every state and field of the job's file, and one it doesn't have yet."""
        e = self.entry("/Volumes/Secretplan", "counted", 5)
        e.update(link=True, skip=["salary*"], kinds={"md": [4, 100], "pdf": [1, 5]})
        states = ("not_allowed", "not_yet", "refused", "left_out", "missing", "no_folder", "not_downloaded", "cant_tell",
                  "brand_new", "counted")
        got = self.py("""
E, e, left = counting(lambda: None), json.loads(sys.argv[1]), set()
out = [F._counted(e, left)] + [F._counted(dict(e, state=s, documents=None if s == "counted" else 0), left)
                              for s in json.loads(sys.argv[2])]
out += [F._counted(dict(e, state="not_allowed", only_person=True), left), F._counted(None, left)]
none = sorted(left)
F._counted(dict(e, added="Secretplan"), left)
print(json.dumps([out, none, sorted(left), E.said({"state": "not_allowed", "only_person": True}),
                  E.said({"state": "cant_tell"})]))""", json.dumps(e), json.dumps(states))
        (first, *rest), none, left, person, cant = got
        self.assertEqual((none, left, leaks(json.dumps(got))), (["counts.state"], ["counts.added", "counts.state"], []))
        self.assertEqual((first["counted"], first["said"], first["documents"], first["kinds"]),
                         (True, None, 5, {"md": 4, "pdf": 1}))
        for state, x in zip(states + ("person", None), rest):
            self.assertEqual((x["counted"], x["documents"], x["files"], x["kinds"]), (False, None, None, {}), state)
            self.assertRegex(x["said"], r"\Anot counted")                          # uncounted is never 0
        self.assertEqual([x["said"] for x in rest[8:11]], [cant, cant, person])
        self.assertRegex(rest[11]["said"], r"\Anot counted yet: ")

    def test_the_counts_the_suggestions_go_by(self):
        """setup_facts says them, so that a suggestion holds nothing an app hasn't been shown; an older file of the job
        has none of them, and then nothing is said."""
        self.leaky(index=False)
        path = self.w.base / "counts.json"
        d = json.loads(path.read_text(encoding="utf-8"))
        d["folders"][0].update(dmg=2, pkg=1, photos=1, code=0, repository=False, repositories=1, in_repositories=1)
        d["folders"][1].update(dmg=0, pkg=0, photos=0, code=1, repository=True, repositories=0, in_repositories=7,
                               folders_unread=1, names=["salary*"])
        path.write_text(json.dumps(d), encoding="utf-8")
        text = self.ask()[1]
        self.assertEqual(leaks(text), [])
        self.assertRegex(text, r"(?m)^Documents: .*, of 6 files; 3 installers; 1 photo; 1 git repository in it, with 1 "
                               r"document$")
        self.assertRegex(text, r"(?m)^F\d+ .*, of 8 files; 1 source code file; a git repository; some folders in it "
                               r"couldn't be counted$")
        got = self.py("E = counting(lambda: None)\nprint(json.dumps(F._counted(json.loads(sys.argv[1]), set())))",
                      json.dumps(self.entry("~/x", "counted", 5)))
        self.assertEqual([got[k] for k in ("dmg", "photos", "repository", "partly")], [None, None, None, False])
        left = self.py("E, left = counting(lambda: None), set()\nF._counted(json.loads(sys.argv[1]), left)\n"
                       "print(json.dumps(sorted(left)))", json.dumps(dict(d["folders"][1], new=1)))
        self.assertEqual(left, ["counts.new"])           # the patterns are left out on purpose, and nothing unknown is

    def test_a_known_folder_inside_an_indexed_one_shows_the_indexs_number(self):
        """An app's count never looks into Documents, so what the index holds of it stands there."""
        w = self.w
        for rel in ("Documents/a.md", "Documents/b.md", "Documents/Taxes/c.md", "Desktop/d.md", "x.md"):
            w.file(rel)
        w.rows("~", "~/Documents/Taxes", "-~/Downloads")
        w.collect()
        (w.base / "counts.json").write_text(json.dumps({"version": 1, "at": 1797800000, "started_by": "app", "total": {},
            "folders": [dict(self.entry(p, "not_allowed"), only_person=True) for p in ("~/Documents", "~/Desktop", "~")]}),
            encoding="utf-8")
        text = self.ask()[1]
        self.assertRegex(text, r"(?m)^Documents: indexed; 2 documents in the index$")
        self.assertRegex(text, r"(?m)^Desktop: indexed; 1 document in the index$")
        self.assertRegex(text, r"(?m)^Downloads: left out; not counted yet: ")
        self.assertRegex(text, r"(?m)^iCloud Drive: not in your settings; not counted yet: ")
        self.assertRegex(text, r"(?m)^F\d .*: indexed; 4 documents in the index$")

    def test_an_index_without_documents_is_no_zero(self):
        """An app's answer isn't looked up on the disk, so none found is no number: not for a folder that was read and is
        empty, not for one reached through a link."""
        w = self.w
        w.file("Real/a.md")
        os.mkdir(str(w.home / "Empty"))
        os.symlink(str(w.home / "Real"), str(w.home / "Linked"))
        w.rows("~/Empty", "~/Linked")
        w.collect()
        page, facts = self.ask()
        for text in (page, facts):
            self.assertNotRegex(text, r"\b0 documents")
        self.assertRegex(facts, r"(?m)^F\d .*: indexed; not counted yet: ")
        self.assertRegex(page, r"(?m)^\s*indexed +F\d .* not counted$")
        self.assertIn("0 documents", w.hf("config")[1])       # the person's page looks, and may say it

    def test_the_event_log_holds_no_name_of_an_error(self):
        self.leaky(index=False)
        got = self.py("""
def boom():
    raise OSError(13, "Permission denied", "/Users/example/Secretplan")
def field():
    return dict(F.overview_data(), Taxes="Divorce", added_field=1)
print(json.dumps([F.hand_out("Chat", "facts", boom), F.hand_out("Chat", "overview", field),
                  F.hand_out("Chat", "nothing", lambda: "Secretplan")]))
""")
        self.assertEqual(leaks("\n".join(got)), [])
        events = self.w.events("setup-server-error") + self.w.events("fact-without-a-kind")
        self.assertEqual(len(events), 3)
        self.assertEqual(leaks(json.dumps(events)), [])
        self.assertIn("added_field", json.dumps(events))
        self.assertRegex(events[0]["at"], r"\A[\w.<>-]+:\d+\Z")

    def test_the_schedule_of_the_page_comes_through_whole(self):
        for sched in ({"big": "night", "new": "night", "quiet_hours": "09:00-10:00"}, {"big": "never"}, {"policy": "off"}):
            self.w.rows("~/Documents", schedule=sched)
            got = self.py("""
d = F.overview_data()
print(json.dumps([d["schedule"], F.safe(d, F._names_for(d, "counts"), set())["schedule"]]))""")
            self.assertEqual(got[0]["lines"], got[1]["lines"])
            self.assertGreater(len(got[0]["lines"]), 0)

    def test_an_answer_for_every_way_the_settings_can_fail(self):
        w = self.w
        self.leaky(index=False)
        good = w.profile_path.read_text(encoding="utf-8")
        for bad in ("{ Secretplan", good.replace('"locations"', '"Secretplan"'), "[]",
                    good.replace('"~/Documents/Taxes"', '"Taxes"')):
            w.profile_path.write_text(bad, encoding="utf-8")
            for text in self.ask():
                self.assertEqual(text, "hayfind's settings can't be used as they are. `hayfind config` in Terminal says "
                                       "why.")
        w.profile_path.write_text(good, encoding="utf-8")
        table = w.state / "settings/shared/folders.json"
        self.ask()
        kept = w.state / "settings/shared/kept.json"
        for bad in (table, kept):
            was = bad.read_bytes()
            bad.write_text("{ Secretplan", encoding="utf-8")
            for text in self.ask():
                self.assertEqual(text, "hayfind can't answer that now. `hayfind doctor` in Terminal says more.")
            rc, out, err = w.hf("config", "facts")
            self.assertEqual((rc, out), (1, ""))
            self.assertIn("hayfind can't read its record of what apps were shown, so no app is told anything: %s. If you "
                          "move it away" % bad, err)
            self.assertEqual(bad.read_text(encoding="utf-8"), "{ Secretplan")      # never begun anew
            self.assertNotIn("Traceback", err)
            bad.write_bytes(was)

    def test_what_cannot_be_noted_is_not_told(self):
        self.leaky(index=False)
        self.ask()
        log = self.w.state / "settings/shared/handed-out.jsonl"
        log.unlink()
        log.mkdir()
        for text in self.ask():
            self.assertEqual(text, "hayfind couldn't write down what it tells this app, so it tells it nothing.")

    def test_before_the_first_setup_nothing_is_made(self):
        w = self.w
        shutil.rmtree(str(w.state))
        self.assertEqual(self.ask(), ["hayfind's folder is missing on this Mac. `hayfind setup --no-deploy` in Terminal makes "
                                      "it again; `hayfind doctor` then says what else is missing."] * 2)
        rc, _out, err = w.hf("config", "facts")
        self.assertEqual(rc, 3, err)
        self.assertFalse(w.state.exists())

    # ------------------------------------------------------------------ guesses

    def test_a_guessed_path_gets_the_same_words_whatever_is_there(self):
        w = self.w
        self.leaky()
        w.file("Unlisted/x.md")
        (w.home / "Closed").mkdir(mode=0)
        self.addCleanup(os.chmod, str(w.home / "Closed"), 0o700)
        guesses = ["~/Secretplan", "~/Documents/Divorce", "~/Documents/Taxes", "~/Gonefolder", "~/Unlisted", "~/Closed",
                   "~/Never", "/Volumes/Blackmail", "/Volumes/None", "~/.ssh", "~/Documents/salary.md", "~/Marked",
                   str(w.home / "Secretplan"), "F99", "Desktop/F1", "Secretplan", "", "F0", "F01"]
        got = self.py("""
said = json.loads(sys.argv[1])
out = [F.hand_out("Chat", "why", lambda s=s: F.why_data(s)) for s in said]
looked_up = [s for s in said if F.why_data(s)["path"] is not None]
full = dict(F.why_data("F1"), said="~/Secretplan")     # and the renderer holds alone, handed a place all the same
assert full["path"]
print(json.dumps([out + [F.render("why", full, "counts")], looked_up]))
""", json.dumps(guesses))
        got, looked_up = got
        self.assertEqual(looked_up, [])
        self.assertEqual(set(got), {"hayfind says nothing about a folder it hasn't shown you. `hayfind config why PATH` in "
                                    "Terminal says more."})

    def test_the_accounts_name_is_no_answer(self):
        """A whole path to Documents would be known only when the name of the account in it is right."""
        for share in ("counts", "names"):
            self.leaky(share=share)
            self.w.hf("config", "facts")
            parent, name = str(self.w.home.parent), self.w.home.name
            guesses = [p % n for n in (name, name.upper(), "nobody") for p in (
                parent + "/%s/Documents", "~/../%s/Documents", "/System/Volumes/Data" + parent + "/%s/Desktop",
                parent + "/%s/Secretplan", parent + "/%s", "~/Documents/../../%s/Documents", "//" + parent + "/%s/Documents")]
            got = self.py("""
from hayfind import facts
def plan(s):
    return {"id": "p", "rows": F._rows(), "asked": [{"what": "leaves_out", "said": s}],
            "lines": [{"what": "leaves_out", "path": config.expand(s), "n": 3}]}
print(json.dumps([[F.path_of(s), F.hand_out("Chat", "why", lambda: F.why_data(s)),
                   F.hand_out("Chat", "plan", lambda: plan(s)).replace(s, "X")] for s in json.loads(sys.argv[1])]))""",
                          json.dumps(guesses))
            self.assertEqual({json.dumps(x[:2]) for x in got}, {json.dumps([
                None, "hayfind says nothing about a folder it hasn't shown you. `hayfind config why PATH` in Terminal says "
                      "more."])}, share)
            self.assertEqual(len({x[2] for x in got}), 1, got)

    def test_a_number_leads_back_to_its_folder(self):
        self.leaky()
        self.ask()
        says = {"F%d" % self.number("Secretplan"): "Secretplan", "Documents/F%d" % self.number("Taxes"):
                "Documents/Taxes", "F%d" % self.number("Taxes"): "Documents/Taxes", "Documents": "Documents",
                "~/documents": "Documents", "~/Documents/": "Documents", "Downloads": "Downloads"}
        no = ["Desktop/F%d" % self.number("Taxes"), "Documents/F%d" % self.number("Secretplan"), "F99", "~/Secretplan",
              "F%d/x" % self.number("Taxes"), "secretplan"]
        got = self.py("print(json.dumps([F.path_of(s) for s in json.loads(sys.argv[1])]))",
                      json.dumps(list(says) + no))
        self.assertEqual(got, [str(self.w.home / p) for p in says.values()] + [None] * len(no))

    # ------------------------------------------------------------------ the numbers

    def test_a_folder_keeps_its_number(self):
        w = self.w
        self.leaky()
        first = self.ask()
        self.assertEqual(self.ask(), first)                                        # another process, the same text
        n, taxes, cafe = self.number("Secretplan"), self.number("Taxes"), self.number(CAFE)
        others = [r for r in self.rows if r != "~/Secretplan"]
        for spelled in ("~/secretPLAN", str(w.home / "Secretplan"), "~//Secretplan/", "-~/Secretplan"):
            w.rows(spelled, *others, **self.more)
            self.ask()
            self.assertEqual(self.number(spelled.rstrip("/").split("/")[-1]), n, spelled)
        w.rows("~/" + unicodedata.normalize("NFD", CAFE), "~/Documents", **self.more)
        self.ask()
        self.assertEqual(self.number(CAFE), cafe)
        self.assertNotIn("F%d " % n, self.ask()[0])                                # gone from the settings: not told
        w.rows(*self.rows, **self.more)
        self.assertEqual(self.ask(), first)                                        # back again, with its number
        # a folder that comes instead gets a number of its own
        w.rows("~/Instead", *others, **self.more)
        self.ask()
        self.assertGreater(self.number("Instead"), max(n, taxes, cafe))

    def test_a_moved_folder_keeps_its_number_and_the_old_place_gets_a_new_one(self):
        w = self.w
        w.rows("~/Work", "~/Work/Taxes", "~/Workshop", "~/New")
        self.ask()
        was = {x: self.number(x) for x in ("Work", "Taxes", "Workshop", "New")}
        self.py("F.moved(os.path.expanduser('~/Work'), '~/New'); print('1')")
        self.assertEqual({x: self.number(x) for x in ("New", "Taxes", "Workshop")},
                         {"New": was["Work"], "Taxes": was["Taxes"], "Workshop": was["Workshop"]})
        w.rows("~/New", "~/New/Taxes", "~/Workshop", "~/Work")
        self.ask()
        self.assertEqual(self.number("Taxes"), was["Taxes"])
        self.assertNotIn(self.number("Work"), was.values())                        # New's old number is over

    def test_the_order_of_numbers_tells_nothing(self):
        """Folders come by number, and numbers in no order: neither the alphabet nor the settings show."""
        names = ["~/%s" % c for c in "abcdefghijkl"]
        self.w.rows(*names)
        self.ask()
        t = json.loads((self.w.state / "settings/shared/folders.json").read_text())
        got = [t["folders"][str(n)]["path"] for n in range(1, 13)]
        self.assertEqual(sorted(got), names)
        self.assertNotEqual(got, names)
        page = self.ask()[0]
        shown = [int(x) for x in re.findall(r"(?m)^  \S.*? F(\d+) \(its", page)]
        self.assertEqual(shown, list(range(1, 13)))

    def test_many_at_once_give_no_number_twice(self):
        import subprocess
        import sys
        w = self.w
        w.rows(*["~/f%d" % i for i in range(20)])
        from _overview_checks import CHILD, PINNED
        ps = [subprocess.Popen([sys.executable, "-I", "-B", "-c", CHILD + PRELUDE + "print(json.dumps(ask('A%s')))" % i],
                               env=w.env(**PINNED), stdout=subprocess.PIPE, cwd=str(w.base)) for i in range(4)]
        got = [p.communicate(timeout=120)[0] for p in ps]
        self.assertEqual(len(set(got)), 1)
        t = json.loads((w.state / "settings/shared/folders.json").read_text())
        self.assertEqual(sorted(int(n) for n in t["folders"]), list(range(1, 21)))
        self.assertEqual(len({x["path"] for x in t["folders"].values()}), 20)

    def test_nobody_reads_or_writes_beside_another(self):
        """The numbers and the log are behind one lock. The race above can end well by luck; this can't."""
        self.w.rows("~/f1")
        got = self.py("""
import fcntl
ask()
F.LOCK_WAIT = 0.2
before = open(F._path(F.LOG), "rb").read()
fd = os.open(F._path(F.LOCK), os.O_RDWR)
fcntl.flock(fd, fcntl.LOCK_EX)
busy = F.hand_out("Chat", "facts", F.facts_data)
held = []
for what in (lambda: F._Names("counts", ["~/f2"]), lambda: F.note_handed_out("Chat", "text")):
    try:
        what()
    except F.S.Busy:
        held.append(True)
started = F.time.monotonic()
F.hand_out("Chat", "facts", F.facts_data)
once = F.time.monotonic() - started < 0.39                 # it waits for the lock one time, not two
noted = F.hand_out("Chat", "say", lambda: {"say": "apply", "id": "p"})
same = open(F._path(F.LOG), "rb").read() == before
os.close(fd)
print(json.dumps([busy, noted, held, once, same,
                  F.hand_out("Chat", "facts", F.facts_data).startswith("Documents: ")]))""")
        self.assertEqual(got, ["Another program is changing hayfind's settings. Ask again in a moment."] * 2 +
                         [[True, True], True, True, True])

    # ------------------------------------------------------------------ the level

    def test_names_shows_folders_and_no_file(self):
        self.leaky(share="names")
        self.ask()
        self.assertEqual(self.w.hf("config", "facts")[0], 0)                       # a person's run looks at each row
        texts = self.ask()
        text = "\n".join(texts)
        for want in ("~/Secretplan", "~/Documents/Taxes", "~/" + CAFE):
            self.assertIn(want, text)
        self.assertEqual(leaks(text, ("Confession", "salary", "bonus", "Strangerapp", "stranger-home", "Hiddenmark",
                                      "wise-tool", "Afterhand")), [])
        self.assertNotIn("/Volumes/Blackmail", text)                      # nobody could look: a number
        got = self.py("""print(json.dumps([F.path_of(s) for s in ("~/Secretplan", "~/Documents/Confession.md",
                                                                  "~/Unlisted")]))""")
        self.assertEqual(got, [str(self.w.home / "Secretplan"), None, None])
        why = self.py("""print(json.dumps([F.hand_out("Chat", "why", lambda s=s: F.why_data(s)) for s in (
            "~/Secretplan", "~/Documents/Confession.md", "~/Documents/salary9.md", "~/Never/x")]))""")
        self.assertEqual(why[0], "~/Secretplan: not indexed. hayfind never reads this folder, and no "
                                 "setting changes that.")                          # as the overview says since the run
        self.assertEqual(set(why[1:]), {"hayfind says nothing about a folder it hasn't shown you. `hayfind config why PATH` "
                                        "in Terminal says more."})                 # a file, a pattern, nothing: the same
        self.assertEqual(self.py("""print(json.dumps([[d["path"], d["rule"]] for d in map(F.why_data, (
            "~/Documents/Confession.md", "~/Documents/salary9.md", "~/Never/x"))]))"""), [[None, None]] * 3)

    @unittest.skipUnless(importlib.util.find_spec("hayfind.plan"), "hayfind.plan isn't in this tree")
    def test_a_real_plan_tells_nothing_of_a_guess(self):
        """plan.prepare() and plan.told() as the setup server calls them. What an app gets for a folder it guessed is the
        same whether the settings hold it, leave it out, hold the folder around it, or don't know it."""
        w = self.w
        w.file("Documents/a.md")
        w.file("Secretplan/Taxes/b.md")
        guess, steps = "~/Secretplan/Taxes", [
            [{"op": "row", "index": True, "skip": None}], [{"op": "row", "index": False, "skip": None}],
            [{"op": "row", "index": True, "skip": ["salary*"]}], [{"op": "drop"}],
            [{"op": "row", "index": False, "skip": None}, {"op": "set", "key": "sources.apple_notes", "value": True},
             {"op": "set", "key": "schedule.big", "value": "night"}],
            [{"op": "drop"}, {"op": "row", "path": "~/Documents", "said": "Documents", "index": None, "skip": ["bonus*"]}]]
        around = [(), ("~/Secretplan",), ("-~/Secretplan",)]
        for level, settings in (("counts", [r + x for r in around for x in ((), (guess,), ("-" + guess,))]),
                                ("names", around)):
            for step in steps:
                ops = [dict({"path": str(w.home / guess[2:]), "said": guess} if x["op"] != "set" else {}, **x)
                       for x in step]
                for x in ops:
                    x.update({"path": str(w.home / "Documents")} if x.get("path") == "~/Documents" else {})
                got = {}
                for rows in settings:
                    w.rows("~/Documents", *rows, suggest={"share": level},
                           exclude={"patterns": ["bonus*"] if rows else []})
                    got[rows] = self.py("""
from hayfind import plan
def make():
    i, p = plan.prepare(json.loads(sys.argv[1]), "Chat")
    return dict(plan.told(p, i), id="ID")
print(json.dumps(F.hand_out("Chat", "plan", make)))""", json.dumps(ops))
                with self.subTest(level=level, ops=ops):
                    self.assertEqual(len(set(got.values())), 1, got)
                    text = got.popitem()[1]
                    self.assertIn(guess, text)
                    self.assertEqual(leaks(text.replace(guess, "")), [])

    FIRST = """
from hayfind import plan
got = []
for ops in json.loads(sys.argv[1]):
    try:
        i, p = plan.prepare(ops, "Chat")
        got.append(F.hand_out("Chat", "plan", lambda: dict(plan.told(p, i), id="ID")))
    except (plan.Sorry, profile_store.Refused) as e:
        got.append("no: %s" % e)
print(json.dumps(got))"""

    @unittest.skipUnless(importlib.util.find_spec("hayfind.plan"), "hayfind.plan isn't in this tree")
    def test_what_comes_first_is_told_in_the_apps_own_words(self):
        """An app that proposes order.first gets its words back, and the same whatever the settings hold: the folder or
        not, the same value already, another one, the folder as F3, or twice."""
        w = self.w
        w.file("Documents/a.md")
        w.file("Secretplan/b.md")
        secret, guess = str(w.home / "Secretplan"), str(w.home / "Hush")

        def step(value, *said):
            return dict({"op": "set", "key": "order.first", "value": value}, **({"said": list(said)} if said else {}))
        row = {"op": "row", "path": str(w.home / "Documents"), "said": "Documents", "index": None, "skip": ["x*"]}
        odd = {"op": "row", "path": guess, "said": "~/Hush", "index": False, "skip": None}
        # in the sixth and seventh the app doesn't say what it calls each folder
        asks = [[step([guess, "notes"], "~/Hush", "notes")], [step([secret], "F7")], [step(["notes"])], [step([])],
                [step([secret, guess, secret + "/"], "F7", "~/Hush", "~/Secretplan")], [step([guess])],
                [step([guess, "notes"], "~/Hush")], [step([guess, "notes"], "~/Hush", "notes"), odd],
                [step(["Hush"], "Hush")], [step([guess] * 30, *["~/Hush"] * 30)], [step("notes")],
                [step([guess], "~/Hush"), row]]
        got = {}
        for level, rows in (("counts", ("~/Documents", "~/Secretplan")), ("counts", ("~/Documents", "-~/Hush")),
                            ("counts", ("~/Documents",)), ("names", ("~/Documents", "~/Secretplan"))):
            for first in (None, ["~/Hush", "notes"], ["~/Secretplan"], [secret, guess], ["notes"], ["~/Divorce"]):
                w.rows(*rows, suggest={"share": level}, **({"order": {"first": first}} if first else {}))
                got[level, rows, str(first)] = tuple(self.py(self.FIRST, json.dumps(asks)))
        self.assertEqual(len(set(got.values())), 1, got)
        told = got.popitem()[1]
        text = "\n".join(told)
        for name in ("~/Secretplan", "Hush"):
            text = text.replace(name, "")
        self.assertEqual(leaks(text), [])
        self.assertNotIn("Divorce", text)
        lines = [t.split("\n")[0] for t in told]
        then = " Then reminders, then files and chats, then web pages. What is new or changed always goes before that."
        self.assertEqual(lines[0], "Search by meaning gets ready first: ~/Hush, notes." + then)
        self.assertEqual(lines[2], "Search by meaning gets ready first: notes." + then)
        self.assertTrue(lines[1].startswith("Search by meaning gets ready first: F7. Then notes and reminders, "), lines[1])
        self.assertTrue(lines[3].startswith("Search by meaning gets everything ready in the suggested order: "), lines[3])
        self.assertIn("first: F7, ~/Hush, ~/Secretplan. Then", lines[4])
        self.assertEqual([lines[5], lines[6]], ["Changes what search by meaning gets ready first."] * 2)
        self.assertEqual([told[7].split("\n")[i] for i in (0, 1)], [lines[0], "Leaves out ~/Hush: hayfind counts it in "
                                                                    "Terminal, before you say yes."])
        self.assertTrue(told[8].startswith("no: order.first entry 1 must be notes, "), told[8])
        self.assertIn("no: order.first may have at most 20", told[9])
        self.assertEqual(told[10], "no: order.first must be a list")
        self.assertIn("first: ~/Hush.", told[11])
        for i in range(5):
            self.assertNotIn("can't show everything", told[i])
        for i in (5, 6, 7):
            self.assertIn("can't show everything", told[i])

    @unittest.skipUnless(importlib.util.find_spec("hayfind.plan"), "hayfind.plan isn't in this tree")
    def test_taking_back_what_comes_first_shows_no_app_the_folder(self):
        w = self.w
        w.file("Documents/a.md")
        same = set()
        for was, now in ((None, ["~/Divorce"]), (["~/Divorce"], None), (["~/Secretplan"], ["~/Divorce", "notes"]),
                         (["notes"], ["pages"])):
            w.rows("~/Documents", **({"order": {"first": was}} if was else {}))
            got = self.py("""
import re
from hayfind import plan
value = json.loads(sys.argv[1])
profile_store.mutate(lambda d: plan._set(d, "order.first", value or []), who="hayfind config set")
def make():
    i, p = plan.prepare_undo("Chat")
    return dict(plan.told(p, i), id="ID")
print(json.dumps([F.hand_out("Chat", "plan", make), F.hand_out("Chat", "overview", F.overview_data)]))""",
                          json.dumps(now))
            self.assertEqual(leaks("\n".join(got)), [])
            self.assertIn("  Changes what search by meaning gets ready first.\n", got[0])
            self.assertIn("set order.first.", got[0])
            self.assertIn("order.first", got[1])
            same.add(re.sub(r"change of [^:]*:", "change:", got[0]))
        self.assertEqual(len(same), 1, same)

    @unittest.skipUnless(importlib.util.find_spec("hayfind.plan"), "hayfind.plan isn't in this tree")
    def test_a_real_plan_about_known_folders(self):
        """Every kind of step on folders the app was shown, prepared and as Terminal works it out: nothing in it is
        unknown here, no name leaves, and what was asked for is told."""
        w = self.w
        for rel in ("Documents/a.md", "Documents/Taxes/t.md", "Documents/salary1.md", "Secretplan/b.md", "Layoffs/c.md"):
            w.file(rel)
        w.rows("~/Documents", "-~/Documents/Taxes", "~/Secretplan", "-~/Layoffs")
        w.collect()
        got = self.py("""
from hayfind import plan
ask()
home = os.path.expanduser("~")
out = []
def row(path, index=None, skip=None): return dict(plan.put_row(home + path, index, skip), said=said[path])
names = F._names_for(F.overview_data(), "counts")
said = {p: names.label(home + p).split(" (")[0] for p in ("/Documents", "/Documents/Taxes", "/Secretplan", "/Layoffs")}
for ops in ([row("/Secretplan", False)], [row("/Documents/Taxes", True)], [dict(plan.drop_row(home + "/Layoffs"),
             said=said["/Layoffs"])], [dict(plan.drop_row(home + "/Secretplan"), said=said["/Secretplan"])],
            [dict(plan.drop_row(home + "/Documents/Taxes"), said=said["/Documents/Taxes"])],
            [row("/Documents", False)], [row("/Documents", None, ["salary*"])], [plan.set_key("names.search", False)],
            [plan.set_key("sources.apple_notes", True)], [plan.set_key("schedule.big", "night")],
            [plan.set_key("models.embedder", None)]):
    for disk in (False, True):
        left = set()
        if disk:
            p, i = plan.build([{k: v for k, v in o.items() if k != "said"} for o in ops]), "p"
            p.asked = ()                             # nothing was asked for in an app's words
        else:
            i, p = plan.prepare(ops, "Chat")
        out.append([json.dumps(ops), disk, F.render("plan", dict(plan.told(p, i), id="p"), "counts", left), sorted(left)])
print(json.dumps(out))""")
        for ops, disk, text, left in got:
            with self.subTest(ops=ops, disk=disk):
                self.assertEqual((left, leaks(text)), ([], []), text)
                if json.loads(ops)[0].get("value", 0) is not None:
                    self.assertIn("\n", text)

    def test_only_a_proved_folder_has_a_name_at_names(self):
        """A document at the path itself proves nothing, however many there are: the row could name a file."""
        w, names = self.w, {"suggest": {"share": "names"}}
        for rel in ("Notes/a.md", "Notes/b.md", "Notes/Confession.md", "Taxes/x.md", "Work-notes/y.md"):
            w.file(rel)
        w.rows("~/Notes", "~/Work-notes", **names)
        w.collect()
        w.rows("~/Notes", "~/Notes/Confession.md", "-~/Taxes", "~/Work", "~/Work-notes", **names)     # no run since
        text = "\n".join(self.ask())
        self.assertIn("~/Notes", text)                                             # documents below it
        self.assertEqual(leaks(text, ("Confession", "Taxes")), [])
        self.assertNotRegex(text, r"~/Work(?!-notes)")                             # ~/Work-notes proves nothing of it
        w.collect()
        w.sql("CREATE TABLE x AS SELECT * FROM documents WHERE path LIKE '%Confession%'",
              "UPDATE x SET doc_id = doc_id || '#2'", "INSERT INTO documents SELECT * FROM x", "DROP TABLE x")
        self.assertEqual(self.py("""
import sqlite3
db = sqlite3.connect(os.environ["HAYFIND_HOME"] + "/index.db")
print(json.dumps(db.execute("SELECT count(*) FROM documents WHERE path LIKE '%Confession%'").fetchone()[0]))"""), 2)
        self.assertEqual(leaks("\n".join(self.ask()), ("Confession", "Taxes")), [])
        # what an older list called a folder without a look isn't one
        table = w.state / "settings/shared/folders.json"
        t = json.loads(table.read_text(encoding="utf-8"))
        for x in t["folders"].values():
            x.pop("looked")
            x["kind"] = "folder"
        table.write_text(json.dumps(t), encoding="utf-8")
        self.assertEqual(leaks("\n".join(self.ask()), ("Confession", "Taxes")), [])
        self.assertEqual(w.hf("config", "facts")[0], 0)                            # now somebody looked
        text = "\n".join(self.ask())
        self.assertEqual(leaks(text, ("Confession", "Taxes")), ["Taxes"])
        looked = {x["path"]: x["looked"] for x in json.loads(table.read_text(encoding="utf-8"))["folders"].values()}
        self.assertEqual(looked["~/Notes/Confession.md"], "file")
        self.assertIsNone(looked["~/Work"])                                        # nothing is there
        self.assertIn("~/Taxes", text)
        w.rows("~/Notes", "-~/taxes", **names)                                     # could be a file beside the folder
        self.assertNotIn("~/taxes", "\n".join(self.ask()))

    def test_a_refused_folder_is_not_called_a_file(self):
        """A row that is a link into a place hayfind never reads: the last run knows why, the path doesn't say."""
        w = self.w
        w.file("Real/a.md")
        w.rows("~/Real")
        w.collect()
        for reason, said in (("the deny list", "hayfind never reads this place, and no setting changes that"),
                             ("hayfind's own folder", "this is hayfind's own folder"),
                             ("a file, not a folder", "this isn't a folder")):
            w.state_of(w.home / "Real", "refused", reason)
            self.assertIn(said, self.ask()[0])

    def test_the_level_is_read_each_time_and_set_by_nothing_here(self):
        w = self.w
        self.leaky(index=False)
        before = w.profile_path.read_bytes()
        self.ask()
        for args in (("--level", "names"), ("--level", "names", "--show"), ()):
            self.assertEqual(w.hf("config", "facts", *args)[0], 0)
        self.assertEqual(w.profile_path.read_bytes(), before)
        self.assertEqual(self.py("print(json.dumps(F.level()))"), "counts")
        self.assertEqual(leaks("\n".join(self.ask())), [])                         # a look at `names` isn't a yes to it
        got = self.py("""
a = F.level()
profile_store.mutate(lambda d: dict(d, suggest={"share": "names"}), who="Terminal")
b = F.level()
open(os.environ["HAYFIND_PROFILE"], "w").write("{")
print(json.dumps([a, b, F.level()]))""")
        self.assertEqual(got, ["counts", "names", "counts"])
        source = (Path(self.facts_file())).read_text(encoding="utf-8")
        self.assertNotRegex(source, r"mutate|S\.write|config\.write")

    def facts_file(self):
        from hayfind import facts
        return facts.__file__

    # ------------------------------------------------------------------ what the person sees

    def test_the_preview_is_what_the_app_gets_letter_for_letter(self):
        w = self.w
        for level in ("counts", "names"):
            with self.subTest(level=level):
                self.leaky(share=level)
                w.hf("config", "facts")
                page, facts = self.ask()
                (w.base / "counts.json").rename(w.base / "off")
                bare = self.ask()[1]                                               # the command has no stub of K1's
                (w.base / "off").rename(w.base / "counts.json")
                self.assertNotEqual(bare, facts)
                for args in ((), ("--level", level)):
                    rc, out, err = w.hf("config", "facts", *args)
                    out = re.sub(r"\d+ GB free disk", "100 GB free disk", out)
                    self.assertEqual((rc, err), (0, ""))
                    head = out.split("\n\nsetup_overview\n")[0]
                    self.assertEqual(out, head + "\n\nsetup_overview\n" + page + "\n\nsetup_facts\n" + bare +
                                     "\n\nsetup_suggest\n" + self.py("from hayfind import suggest\nprint(json.dumps(F.render("
                                                                     "'suggest', suggest.data())))") + "\n")
                    self.assertEqual(head.split("\n")[0], "This is what an app connected to the setup server gets when "
                                     "it asks for your folders. If it asks about one of them, or prepares a change, it's "
                                     "also told which of these folders lies in which.")
                    self.assertEqual("You've allowed it to see your folders' real names." in head, level == "names")
                    self.assertEqual("A folder you add later is shown as a number until" in head, level == "names")
                    self.assertEqual("are shown as F1, F2 and so on, and one inside those four as Documents/F2." in head, level == "counts")
                    self.assertNotIn("search tools", head)
        w.rows("~/Documents", log={"owner_askers": ["cli", "claude-desktop"]})
        self.assertIn("\nThe search tools are a different connection: they show titles, paths and text.\n\nsetup_overview\n",
                      w.hf("config", "facts")[1])

    def test_the_log_holds_what_was_handed_out_and_no_more(self):
        w = self.w
        self.leaky(index=False)
        self.assertIn("\n\nWHAT APPS WERE TOLD\nNothing yet.\n", w.hf("config", "facts", "--show")[1])
        self.assertFalse((w.state / "settings/shared/handed-out.jsonl").exists())  # a preview is no telling
        told = self.py("print(json.dumps(ask('Chat\\nto an app that calls itself Friend') + ask('Desk')))")
        path = w.state / "settings/shared/handed-out.jsonl"
        lines = [json.loads(x) for x in path.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([x["text"] for x in lines], told)
        self.assertEqual([x["what"] for x in lines], ["overview", "facts"] * 2)
        self.assertEqual({x["level"] for x in lines}, {"counts"})
        self.assertRegex(lines[0]["at"], r"\A\d{4}-\d\d-\d\dT")
        self.assertEqual(leaks(path.read_text(encoding="utf-8")), [])
        rc, out, _err = w.hf("config", "facts", "--show")
        self.assertEqual(rc, 0)
        log = out.split("\n\nWHAT APPS WERE TOLD\n")[1]
        self.assertEqual(len(re.findall(r"(?m)^\S.*, to an app that calls itself ", log)), 4)
        self.assertIn('calls itself "Chat\\u{a}to an app that calls itself Friend": overview', log)
        for line in told[0].split("\n")[1:]:
            self.assertIn(line.strip(), log)
        for _i in range(3):
            self.ask()
        self.assertNotIn("WHAT APPS WERE TOLD", w.hf("config", "facts")[1])

    def test_the_files_are_the_owners_alone(self):
        self.leaky(index=False)
        old = os.umask(0)
        try:
            self.ask()
        finally:
            os.umask(old)
        where = self.w.state / "settings/shared"
        self.assertEqual(stat.S_IMODE(where.stat().st_mode), 0o700)
        got = {p.name: stat.S_IMODE(p.stat().st_mode) for p in where.iterdir()}
        self.assertEqual(got, {"folders.json": 0o600, "handed-out.jsonl": 0o600, "kept.json": 0o600, "lock": 0o600})

    def test_the_log_forgets_the_oldest_and_says_so(self):
        self.leaky(index=False)
        got = self.py("""
F.LOG_MOST = 20000
for i in range(100):
    F.note_handed_out("Chat", "%03d " % i + "x" * 500)
all_ = F.handed_out()
print(json.dumps([os.path.getsize(F._path(F.LOG)), list(all_[0]), all_[-1]["text"][:3], len(all_),
                  [x["text"][:3] for x in all_[1:]]]))""")
        self.assertLess(got[0], 21000)
        self.assertEqual((got[1], got[2]), (["cut"], "099"))
        self.assertEqual(got[4], ["%03d" % i for i in range(100 - len(got[4]), 100)])
        self.assertRegex(self.w.hf("config", "facts", "--show")[1], r"\nNot everything that was told up to .* is kept any more\.\n")

    def test_an_app_cannot_push_out_what_others_were_told(self):
        """Neither with many answers, nor with long ones, nor under many names; and no question is ever pushed out."""
        self.leaky(index=False)
        got = self.py("""
F.LOG_MOST = 60000
F.answered(F.ask("Desk"), "no"); F.ask("Desk")
first = "the first thing told" + " and more" * 120               # more than one of 300 shares would hold
F.note_handed_out("Desk", first, "overview")
def there():
    size = os.path.getsize(F._path(F.LOG))
    return [first in [e.get("text") for e in F.handed_out()], F.unanswered(), size <= 61000]
out = []
for i in range(1500):
    F.note_handed_out("Chat", "the same", "why")
out.append(there())
times = [e.get("times", 1) for e in F.handed_out() if e.get("text") == "the same"]
for i in range(200):
    F.note_handed_out("Chat", "%d" % i + "x" * 900, "why")
out.append(there())
for i in range(300):
    F.note_handed_out("Name %d" % i, "%d" % i + "x" * 900, "why")
out.append(there())
F.hand_out("Chat", "plan", lambda: {"id": "p", "rows": [], "lines": [], "asked": [
    {"what": "indexes", "said": "~/" + "x" * 3000000}]})
print(json.dumps([out + [there()], sum(times), len(times) < 1500]))""")
        self.assertEqual(got, [[[True, 2, True]] * 4, 1500, True])
        out = self.w.hf("config", "facts", "--show")[1]
        self.assertIn('to an app that calls itself "Desk": overview\n    the first thing told', out)

    def test_a_lost_list_never_gives_a_number_again(self):
        self.leaky(index=False)
        first = self.ask()[0]
        most = max(int(n) for n in re.findall(r"\bF(\d+)\b", first))
        for lost in (1, 2):
            (self.w.state / "settings/shared/folders.json").unlink()
            now = [int(n) for n in re.findall(r"\bF(\d+)\b", self.ask()[0])]
            self.assertGreater(min(now), most)
            most = max(now)

    def test_the_preview_says_when_no_app_would_get_this(self):
        self.leaky(index=False)
        self.ask()
        shared = self.w.state / "settings/shared"
        log, only = shared / "handed-out.jsonl", "\nAt the moment an app gets only this sentence: hayfind couldn't write"
        self.assertNotIn("At the moment", self.w.hf("config", "facts")[1])
        log.chmod(0o400)
        rc, out, err = self.w.hf("config", "facts")
        self.assertEqual((rc, err), (0, ""))
        self.assertIn(only, out)
        self.assertIn("\nsetup_overview\n", out)
        for text in self.ask():
            self.assertTrue(text.startswith("hayfind couldn't write"), text)
        log.unlink()
        (shared / "lock").unlink()
        (shared / "lock").mkdir()                                                  # no lock: no answer, no traceback
        rc, out, err = self.w.hf("config", "facts")
        self.assertEqual((rc, out), (1, ""))
        self.assertIn(only.strip(), err)
        self.assertNotIn("Traceback", err)

    def test_the_preview_beside_a_program_that_holds_the_lock(self):
        self.w.rows("~/f1")
        self.ask()
        got = self.py("""
import argparse, contextlib, fcntl, io
F.LOCK_WAIT = 0.1
fd = os.open(F._path(F.LOCK), os.O_RDWR)
fcntl.flock(fd, fcntl.LOCK_EX)
out, err, rc = io.StringIO(), io.StringIO(), None
with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
    try:
        rc = F.cmd_facts(argparse.Namespace(level=None, show=False))
    except SystemExit as e:
        rc = e.code
print(json.dumps([rc, out.getvalue(), err.getvalue()]))""")
        self.assertEqual(got[:2], [1, ""])
        self.assertIn("At the moment an app gets only this sentence: Another program is changing hayfind's settings.",
                      got[2])

    def test_a_damaged_log_is_shown_as_far_as_it_goes(self):
        self.leaky(index=False)
        self.ask()
        with (self.w.state / "settings/shared/handed-out.jsonl").open("a") as f:
            f.write('{"cut": 5}\n{"at": 1, "app": [], "what": "x"}\n[]\n{"at": "2026-99-20T10:00:00Z", "app": "x", '
                    '"what": "x", "text": "x"}\n{"at": "2026-12-20T10:00:00+0200", "app": "x", "what": "x", "text": 7}\n'
                    '{"at": "2026-12-20T10:00:00+0200", "app": "A\\": facts", "what": "x", "text": "kept", "times": "y"}\n{')
        rc, out, err = self.w.hf("config", "facts", "--show")
        self.assertEqual((rc, err), (0, ""))
        self.assertIn('calls itself "A\\": facts": x\n    kept', out)
        self.assertEqual(len(re.findall(r"to an app that calls itself", out)), 3)
        self.assertEqual(len(self.ask()), 2)                                       # and the next answer is noted

    def test_questions_without_a_yes_are_counted(self):
        self.leaky(index=False)
        got = self.py("""
out = []
for app, answer in (("A", "no"), ("A", "none"), ("B", "no"), ("B", "yes"), ("A", "none")):
    F.answered(F.ask(app), answer)
    F.note_handed_out(app, "something")
    out.append([F.unanswered(), F.unanswered("A"), F.unanswered("B")])
print(json.dumps(out))""")
        self.assertEqual(got, [[1, 1, 0], [2, 2, 0], [3, 2, 1], [0, 2, 0], [1, 3, 0]])
        self.assertIn("asked, and the answer was yes", self.w.hf("config", "facts", "--show")[1])

    def test_questions_of_a_day_are_counted(self):
        """ask() refuses once so many got no yes; one of long ago is out of the count, one nobody can date is in it."""
        self.leaky(index=False)
        got = self.py("""
def at(*times):
    kept = F._read_kept()
    kept["questions"] = [dict(e, at=t) for e, t in zip(kept["questions"], times)]
    F._write_kept(kept)
def ago(s):
    return time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(time.time() - s))
import time
out = [[bool(F.ask("A", 3, 86400)) for i in range(5)], bool(F.ask("B", 3, 86400)), F.unanswered("A", 86400)]
at(ago(86500), ago(86300), ago(5), ago(5))
out += [F.unanswered("A", 86400), F.unanswered("A")]
at(ago(86500), ago(-9999), "yesterday", ago(5))
out += [F.unanswered("A", 86400), bool(F.ask("A", 3, 86400)), F.ask("A", 3, 86400)]
last = F._read_kept()["questions"][-1]["id"]
F.answered(last, "yes")
out += [F.unanswered("A", 86400), bool(F.ask("A", 3, 86400)), F.unanswered("A")]
print(json.dumps(out))""")
        self.assertEqual(got, [[True, True, True, False, False], True, 3, 2, 3, 2, True, None, 0, True, 1])

    def test_an_answer_asks_the_disk_nothing_about_a_folder(self):
        """What an app starts must raise no question from macOS: no folder of the person's is looked at."""
        self.leaky()
        got = self.py("""
home, seen = os.path.expanduser("~"), []
def hook(name, args):
    if name in ("open", "os.listdir", "os.scandir"):
        seen.append(str(args[0]))
if hasattr(sys, "addaudithook"):
    sys.addaudithook(hook)
import hayfind.overview
real = {n: getattr(os, n) for n in ("stat", "lstat", "readlink")}
real["lexists"] = os.path.lexists
def lexists(p):
    seen.append(os.fsdecode(p))
    return real["lexists"](p)
os.path.lexists = lexists
for n in ("stat", "lstat", "readlink"):
    def fake(p, *a, _n=n, **k):
        seen.append(os.fsdecode(p) if isinstance(p, (str, bytes)) or hasattr(p, "__fspath__") else "")
        return real[_n](p, *a, **k)
    setattr(os, n, fake)
ask()
F.why_data("F1")
F.path_of("F2")
print(json.dumps([p for p in seen if p.startswith(home + "/") or p.startswith("/Volumes")]))""")
        # what stays: is one of hayfind's own forbidden files or its job there; macOS asks about none of them
        own = re.compile(re.escape(str(self.w.home)) + r"/(\.[a-z][^/]*|Library/LaunchAgents/[^/]*hayfind[^/]*)\Z")
        self.assertEqual([p for p in got if not own.match(p)], [])
        self.assertGreater(len(got), 0)                                            # the hook sees them
