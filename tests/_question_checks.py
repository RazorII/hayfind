"""_question_checks.py: the checks test_s_question and test_v_question run, each on its own Python: the question the setup
server puts to the person in the app's window (hayfind/setup_question.py), and what an answer to it does.

App plays an app to the real server over its pipes. No real app is on the list of those that are asked in, so MAIN puts
an invented one there. Every home is invented and lies in a temp folder.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from _harness import SRC
from _overview_checks import PINNED, Home
from _setup_server_checks import ASK as PLAIN_ASK, CHILD, SEE_ALL, Base, Session, folders

MAIN = CHILD + """
from hayfind import cli, setup_question as Q
Q.TESTED = {"Chat": Q.App("2.0", 60, False), "Reader": Q.App("2.0", 60, True), "Short": Q.App("2.0", 29, False)}
%s
sys.exit(cli.main(sys.argv[1:]))
"""
ASK = PLAIN_ASK + "from hayfind import setup_question as Q\n"
FORM = {"elicitation": {}}
HEAD, FOOT = "hayfind asks: apply this change to your settings?", "If you didn't expect this question, choose No."
YES = {"action": "accept", "content": {"choice": "Yes"}}
SEE_PLAN = "Nothing has changed yet. To see this plan and apply it, run `hayfind config apply %s` in Terminal. It asks you " \
           "before it changes anything."
ALL = SEE_ALL + " To see all of it and apply it, run `hayfind config apply %s` in Terminal."
KEPT = r" Nothing has changed\. The plan is kept until [^`]+: `hayfind config apply %s` in Terminal\."
DONE = "Done: hayfind's settings have changed. `hayfind config undo` in Terminal shows how to take it back."
NOT_APPLIED = "Not applied: the answer was yes, but by then something this plan is about had changed, or another program was " \
              "changing the settings. hayfind changed nothing. Prepare the change again if it's still wanted."
NOT_NOTED = "hayfind couldn't write this answer into its record of what apps were told."
RLO = chr(0x202E)

# What the server wrote down of each disk call on the person's folders after the question was out, and each module loaded.
WATCH = """
import builtins, threading
HOME = os.path.realpath(os.path.expanduser("~"))
note = open(%r, "a")
on = []
def watch(name, real):
    def call(path, *a, **k):
        p = os.fspath(path) if isinstance(path, (str, os.PathLike)) else None
        full = os.path.normpath(os.path.join(os.getcwd(), p)) if p else ""
        for h in (HOME, os.path.expanduser("~")):
            if full.startswith(h + "/") and "/Library/" not in full:
                # O_EVTONLY: nothing can be read from it; it's for the name as the disk has it (locations._spelled)
                what = "name" if name == "open" and a and a[0] & 0x8000 else name
                note.write("disk %%s %%s\\n" %% (what, full[len(h):])); note.flush()
        return real(path, *a, **k)
    return call
for _n in ("stat", "lstat", "open", "readlink", "scandir", "listdir", "access", "unlink", "rename", "replace", "mkdir"):
    setattr(os, _n, watch(_n, getattr(os, _n)))
builtins.open = watch("builtins.open", builtins.open)
def modules():
    return {m for m in list(sys.modules) if m.split(".")[0] == "hayfind"}
asks, run = Q.Asking._ask, Q.Asking.run
def _ask(self, *a):
    was = modules()
    q = asks(self, *a)
    on.append(was)
    return q
def _run(self, *a):
    try:
        return run(self, *a)
    finally:
        for m in sorted(modules() - on[0]) if on else ():
            note.write("module %%s\\n" %% m)
        note.write("ran\\n"); note.flush()
Q.Asking._ask, Q.Asking.run = _ask, _run
"""

# Each disk call on a path with this name in it while a question is worked out: it's written down, and it fails.
NEVER = """
import builtins
asking = []
def never(real, name):
    def call(path, *a, **k):
        if asking and isinstance(path, (str, os.PathLike)) and "Private stuff" in os.fspath(path):
            with real_open(%r, "a") as f:
                f.write(name + "\\n")
            raise PermissionError(13, "not this one", os.fspath(path))
        return real(path, *a, **k)
    return call
real_open = builtins.open
for _n in ("stat", "lstat", "open", "readlink", "scandir", "listdir", "access"):
    setattr(os, _n, never(getattr(os, _n), _n))
builtins.open = never(real_open, "builtins.open")
run = Q.Asking.run
def _run(self, *a):
    asking.append(1)
    try:
        return run(self, *a)
    finally:
        asking.clear()
Q.Asking.run = _run
"""

# When the look at the plan with this number is done, the server says so with a file, and goes on once the test has made
# another. "over" is there as soon as the server knows that the app's input has ended.
HOLD = """
looks, look, ended = [], Q.prepare, Q.Asking.ended
def _prepare(*a):
    out = look(*a)
    looks.append(1)
    if len(looks) == %d:
        open(os.path.join(%r, "held"), "w").close()
        until = time.monotonic() + 18
        while not os.path.exists(os.path.join(%r, "go")) and time.monotonic() < until:
            time.sleep(0.02)
    return out
def _ended(self):
    ended(self)
    open(os.path.join(%r, "over"), "w").close()
Q.prepare, Q.Asking.ended = _prepare, _ended
"""


class App(Session):
    """An app that can show a form. Its requests and the server's cross, so each kind waits in a list of its own."""

    def __init__(self, w, app="Chat", version="2.1", can=None, protocol="2025-06-18", more="", **env):
        self.p = subprocess.Popen([sys.executable, "-I", "-B", "-c", MAIN % more, "mcp", "--setup"], env=w.env(
            **dict(PINNED, **env)), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(w.base))
        self.n, self.buf, self.seen = 0, b"", []
        self.hello = self.rpc("initialize", {"protocolVersion": protocol, "capabilities": FORM if can is None else can,
                                             "clientInfo": {"name": app, "version": version}})

    def end(self):
        if not self.p.stdin.closed:
            return super(App, self).end()
        self.p.kill()                                        # a test closed the input, and has waited for the end
        for f in (self.p.stdout, self.p.stderr):
            f.close()
        return self.p.wait(), ""

    def until(self, fits, seconds=60):
        end = time.time() + seconds
        while True:
            for i, m in enumerate(self.seen):
                if fits(m):
                    return self.seen.pop(i)
            self.seen.append(self.read(max(0.1, end - time.time())))

    def rpc(self, method, params=None):
        return self.answer(self.ask(method, params))

    def ask(self, method, params=None):
        self.n += 1
        self.send({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}})
        return self.n

    def answer(self, n, seconds=60):
        return self.until(lambda m: m.get("id") == n and "method" not in m, seconds)

    def apply(self, plan_id):
        """The number of a setup_apply that is under way."""
        return self.ask("tools/call", {"name": "setup_apply", "arguments": {"id": plan_id}})

    def question(self, seconds=60):
        """The next question; the answer to a setup_apply in its place says that none comes."""
        got = self.until(lambda m: m.get("method") == "elicitation/create" or "hayfind config apply" in json.dumps(m), seconds)
        if "params" not in got:
            raise AssertionError("no question but %r" % got)
        return got

    def text(self, n, seconds=60):
        got = self.answer(n, seconds)["result"]
        return got["content"][0]["text"]

    def says(self, q, result=None, **more):
        self.send(dict({"jsonrpc": "2.0", "id": q["id"], "result": YES if result is None else result}, **more))

    def told_off(self, q):
        """The server took the question back."""
        got = self.until(lambda m: m.get("method") == "notifications/cancelled", 30)
        return got["params"]["requestId"] == q["id"]

    def none(self, seconds=0.6):
        """No question came, and none comes."""
        try:
            self.question(seconds)
        except AssertionError:
            return True
        return False


class QuestionChecks(Base):
    def setUp(self):
        base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-g2-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(base), True)
        self.w = Home(base)
        for rel in ("Projects/a.md", "Projects/b.md", "Projects/old/c.md", "Letters/d.md", "Letters/e.md"):
            self.w.file(rel)
        self.w.rows("~/Projects")

    def app(self, **more):
        s = App(self.w, **more)
        self.addCleanup(s.end)
        return s

    def plan(self, s, args):
        text, bad = s.call("setup_plan", args)
        self.assertFalse(bad, text)
        return self.plan_id(text)

    def names_plan(self, s, on=True):
        return self.plan(s, {"settings": {"names.search": on}})

    def count(self, *paths, **more):
        """What the counting job would have written about these folders, without its job."""
        self.w.python("""
import json, sys
from hayfind import estimate as E
from datetime import datetime
got = E.count([{"path": p, "ticked": False, "skip": []} for p in json.loads(sys.argv[1])])
got.update(at=int(datetime.now().timestamp()) - int(sys.argv[2]), started_by="app")
E._write(E.COUNTS_FILE, got, None)
print(json.dumps(got["folders"]))
""", json.dumps(list(paths)), str(more.get("age", 0)))

    def folders(self, *rows):
        """folders() with each folder of the settings as an app is shown it."""
        names = self.w.python("""
import json, sys
from hayfind import facts
names = facts._Names(facts.level(), facts._rows())
print(json.dumps([names.label(p).split(" (")[0] for p in json.loads(sys.argv[1])]))
""", json.dumps([r.lstrip("-") for r in rows]))
        return folders(*["-" * (r[0] == "-") + n for r, n in zip(rows, names)])

    def why(self):
        """What the local log has as the reason of each setup_apply without a question, the last one last."""
        return [json.loads(x)["why"] for f in sorted(self.w.state.rglob("events-*.jsonl"))
                for x in f.read_text(encoding="utf-8").splitlines() if '"setup-question"' in x]

    def kept(self):
        """What the person can read of the questions: (texts of questions handed out, answers)"""
        texts, answers = [], []
        for f in self.w.state.rglob("shared/*"):
            if f.is_file():
                raw = f.read_text(encoding="utf-8")
                for line in raw.splitlines():
                    try:
                        e = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(e, dict) and e.get("what") == "the question":
                        texts.append(e["text"])
                try:
                    whole = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(whole, dict):
                    answers += [e["answer"] for e in whole.get("questions") or ()]
        return texts, answers

    # ------------------------------------------------------------------ yes, and what isn't one

    def test_a_yes_changes_the_settings(self):
        s = self.app()
        i = self.names_plan(s)
        n = s.apply(i)
        q = s.question()
        p = q["params"]
        self.assertEqual(set(p), {"message", "requestedSchema"})
        self.assertEqual(p["requestedSchema"], {"type": "object", "required": ["choice"], "properties": {"choice": {
            "type": "string", "title": "Apply this change?", "enum": ["Yes", "No"]}}})
        self.assertRegex(q["id"], "^hayfind-[0-9a-f]{32}$")
        lines = p["message"].split("\n")
        self.assertEqual((lines[0], lines[1], lines[-2], lines[-1]), (HEAD, "", "", FOOT))
        self.assertEqual(lines[2], "It reads from now on: the names of files it can't read.")
        s.says(q)
        self.assertEqual(s.text(n), DONE)
        self.assertIs(json.loads(self.profile())["names"]["search"], True)
        self.assertEqual(self.kept(), ([p["message"]], ["yes"]))
        self.assertEqual(list(self.w.state.rglob(i + ".json")), [])
        self.assertIn("set names.search to true", s.call("setup_overview")[0])    # and the same server goes on

    def test_only_exactly_the_yes_is_one(self):
        s = self.app(more="Q.WITHOUT_YES = Q.DAY_MOST = 99")
        before = self.profile()
        no = {"action": "accept", "content": {"choice": "No"}}
        cases = [("no", {"action": "decline"}), ("no", no), ("unclear", {"action": "cancel"}), ("unclear", {}),
                 ("unclear", None), ("unclear", []), ("unclear", "Yes"), ("unclear", True), ("unclear", {"action": "accept"}),
                 ("unclear", {"action": "accept", "content": None}), ("unclear", {"action": "Accept", "content": YES["content"]}),
                 ("unclear", {"action": ["accept"], "content": YES["content"]}),
                 ("unclear", {"action": "cancel", "content": YES["content"]}), ("unclear", {"content": YES["content"]})] + [
            ("unclear", {"action": "accept", "content": c}) for c in (
                {}, {"choice": "yes"}, {"choice": "Yes "}, {"choice": True}, {"choice": ["Yes"]}, {"choice": None}, {"choice": 1},
                {"Choice": "Yes"}, {"choice": "Yes", "more": 1}, ["Yes"], "Yes", {"choice": "Yes" + RLO})]
        for want, result in cases:
            with self.subTest(result=result):
                i = self.names_plan(s)
                n = s.apply(i)
                q = s.question()
                s.send({"jsonrpc": "2.0", "id": q["id"], "result": result})
                self.assertRegex(s.text(n), "^Not applied: %s" % (
                    "the answer was no" if want == "no" else "this app didn't show the question, or gave no clear answer")
                    + r"\." + KEPT % i + "$")
                self.assertEqual(self.profile(), before)
        for raw in ({"error": {"code": -1, "message": "x"}}, {"result": YES, "error": {"code": 1, "message": "x"}},
                    {"result": YES, "error": None}, {"result": YES, "jsonrpc": "1.0"}, {"result": YES, "more": 1}):
            with self.subTest(raw=raw):
                i = self.names_plan(s)
                n = s.apply(i)
                q = s.question()
                s.send(dict({"jsonrpc": "2.0", "id": q["id"]}, **raw))
                self.assertIn("gave no clear answer", s.text(n))
                self.assertEqual(self.profile(), before)
        for raw in (b'{"jsonrpc": "2.0", "id": "%s", "result": {"action": "decline", "action": "accept", "content": '
                    b'{"choice": "Yes"}}}', b'{"jsonrpc": "2.0", "id": "%s", "result": {"action": "accept", "content": '
                    b'{"choice": "No", "choice": "Yes"}}}'):
            i = self.names_plan(s)
            n = s.apply(i)
            s.send(raw % s.question()["id"].encode("ascii"))
            self.assertIn("gave no clear answer", s.text(n))
            self.assertEqual(self.profile(), before)
        self.assertEqual(set(self.kept()[1]), {"no", "none"})

    def test_a_missing_answer_and_one_that_comes_late(self):
        s = self.app(more="Q.SECONDS_LEAST = 1\nQ.TESTED = {'Chat': Q.App('2.0', 6, False)}")
        before = self.profile()
        i = self.names_plan(s)
        n = s.apply(i)
        q = s.question()
        self.assertTrue(s.told_off(q))
        self.assertRegex(s.text(n), r"^Not applied: no answer in [1-6] s\." + KEPT % i + "$")
        s.says(q)
        self.assertFalse(s.call("setup_describe")[1])
        self.assertEqual(self.profile(), before)
        self.assertEqual(self.kept()[1], ["none"])

    def test_answers_to_no_question_or_another_one(self):
        """Before it, with an ID beside it, in the call's own batch, a second one; none of them is a call that counts."""
        s = self.app()
        before = self.profile()
        i = self.names_plan(s)
        for x in ("hayfind-" + "0" * 32, 1, 0, None, s.n + 1, "elicitation-1", ["a"]):
            s.send({"jsonrpc": "2.0", "id": x, "result": YES})
        s.send([{"jsonrpc": "2.0", "id": 77, "method": "tools/call", "params": {
            "name": "setup_apply", "arguments": {"id": i}}}, {"jsonrpc": "2.0", "id": "hayfind-" + "1" * 32, "result": YES},
            {"jsonrpc": "2.0", "id": 77, "result": YES}])
        q = s.question()
        for x in (77, q["id"] + "0", q["id"][:-1], q["id"].upper(), [q["id"]], {"id": q["id"]}):
            s.send({"jsonrpc": "2.0", "id": x, "result": YES})
        s.send({"jsonrpc": "2.0", "result": YES})
        s.send({"jsonrpc": "2.0", "id": q["id"], "method": "ping", "result": YES})    # a request, whatever else it says
        time.sleep(0.5)
        self.assertEqual(self.profile(), before)
        s.send([{"jsonrpc": "2.0", "id": q["id"], "result": {"action": "decline"}},
                {"jsonrpc": "2.0", "id": q["id"], "result": YES}])                     # the first counts
        got = s.until(lambda m: isinstance(m, list) or m.get("id") == 77)
        self.assertIn("the answer was no", json.dumps(got))
        s.says(q)
        self.assertFalse(s.call("setup_describe")[1])
        self.assertEqual(self.profile(), before)

    def until_ended(self, s):
        try:
            return s.p.wait(30)
        except subprocess.TimeoutExpired:
            self.fail("the server never ended")

    def test_a_cancelled_call_and_the_end_of_the_input(self):
        s = self.app()
        before = self.profile()
        n = s.apply(self.names_plan(s))
        q = s.question()
        s.p.stdin.write(b"".join(json.dumps(m).encode("ascii") + b"\n" for m in (      # and the yes right behind it
            {"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": n}},
            {"jsonrpc": "2.0", "id": q["id"], "result": YES})))
        s.p.stdin.flush()
        self.assertTrue(s.told_off(q))
        s.says(q)
        self.assertFalse(s.call("setup_describe")[1])
        self.assertEqual(self.profile(), before)
        n = s.apply(self.names_plan(s))
        q = s.question()
        s.p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}).encode("ascii") + b"\n")
        s.p.stdin.close()                                    # and the output is read on
        self.assertTrue(s.told_off(q))
        self.until_ended(s)
        self.assertEqual(self.profile(), before)

    def test_an_app_that_dies_or_starts_anew(self):
        s = self.app()
        before = self.profile()
        n = s.apply(self.names_plan(s))
        q = s.question()
        s.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": FORM, "clientInfo": {"name": "Chat",
                                                                                                    "version": "2.1"}})
        s.says(q)
        self.assertIn("no clear answer", s.text(n))
        self.assertEqual(self.profile(), before)
        s.apply(self.names_plan(s))
        s.question()
        s.p.stdout.close()
        s.p.stdin.close()
        self.until_ended(s)
        self.assertEqual(self.profile(), before)

    def test_what_becomes_of_a_question(self):
        """Each line of the table in setup_question.py, on the object itself."""
        got = self.ask_here("""
def ans(q, r):
    return {"jsonrpc": "2.0", "id": q.id, "result": r}
yes, no = {"action": "accept", "content": {"choice": "Yes"}}, {"action": "decline"}
def late(q):
    q.until = 0
    q.answer(ans(q, yes))
def night(q):
    q.wall = 0
    q.answer(ans(q, yes))
first = {"yes": lambda q: q.answer(ans(q, yes)), "no": lambda q: q.answer(ans(q, no)),
         "unclear": lambda q: q.answer(ans(q, {"action": "cancel"})), "other": lambda q: q.answer(dict(ans(q, yes), id="x")),
         "withdraw": lambda q: q.withdraw(), "late": late, "night": night}
out = {}
for a, fa in first.items():
    for b, fb in first.items():
        q = Q._Question(60)
        fa(q); one = [q.state, q.said]; fb(q)
        out[a + " " + b] = [one, [q.state, q.said]]
def waits(q, gone=False):
    return [q.wait(lambda: gone), q.said]
q = Q._Question(0.2); out["time"] = waits(q)
q = Q._Question(60); q.wall = 0; out["slept"] = waits(q)
q = Q._Question(60); out["gone"] = waits(q, True)
q = Q._Question(60); q.answer(ans(q, yes)); out["had it"] = waits(q, True)
out["ids"] = len({Q._Question(1).id for _ in range(500)})
""", "out")
        ends = {"yes": ["answered", "yes"], "no": ["answered", "no"], "unclear": ["answered", "unclear"],
                "other": ["open", None], "withdraw": ["withdrawn", None], "late": ["ended", None], "night": ["ended", None]}
        for a in ends:
            for b in ends:
                want = ends[a] if a != "other" else ends[b]
                self.assertEqual(got[a + " " + b], [ends[a], want], (a, b))
        self.assertEqual((got["time"], got["slept"], got["gone"], got["had it"], got["ids"]), (
            ["ended", None], ["ended", None], ["withdrawn", None], ["answered", "yes"], 500))

    def ask_here(self, code, value):
        r = subprocess.run([sys.executable, "-I", "-B", "-c", ASK.replace("calls = json.loads(sys.stdin.read())", "")
                            + code + "\nprint(json.dumps(%s))" % value], env=self.w.env(**PINNED), cwd=str(self.w.base),
                           stdin=subprocess.DEVNULL, capture_output=True, timeout=100)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8"))
        return json.loads(r.stdout.decode("utf-8").splitlines()[-1])

    def held(self, look):
        """(a server that waits once it has worked the plan out for the `look`-th time, its plan, the call)"""
        d = str(self.w.base)
        s = self.app(more="import time\n" + HOLD % (look, d, d, d))
        i = self.names_plan(s)
        n = s.apply(i)
        if look == 2:
            s.says(s.question())
        self.there("held")
        return s, i, n

    def there(self, name, seconds=20):
        end = time.time() + seconds
        while not (self.w.base / name).exists():
            self.assertLess(time.time(), end, "no " + name)
            time.sleep(0.02)

    def lets_go(self, before, kept):
        """The server goes on, and nothing comes of the call: no question, no write."""
        (self.w.base / "go").touch()
        end = time.time() + 20
        while not self.why() and self.profile() == before and time.time() < end:
            time.sleep(0.05)
        self.assertEqual((self.profile(), self.kept()[1]), (before, kept))
        self.assertEqual(len(self.why()), 1)

    def cancel(self, s, n):
        """The app cancels the call, and the server has read it."""
        s.send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": n}})
        s.rpc("ping")

    def test_a_call_cancelled_before_its_question(self):
        before = self.profile()
        s, i, n = self.held(1)
        self.cancel(s, n)
        self.lets_go(before, [])
        self.assertTrue(s.none())
        n = s.apply(i)                                       # nobody was asked, so the plan can still be
        s.says(s.question())
        self.assertEqual(s.text(n), DONE)

    def test_a_call_cancelled_between_the_yes_and_the_write(self):
        before = self.profile()
        s, i, n = self.held(2)
        self.cancel(s, n)
        self.lets_go(before, ["yes"])
        self.assertTrue(s.none())
        self.no_question(s, i, "asked", SEE_PLAN)

    def test_the_input_ends_before_the_question(self):
        before = self.profile()
        s, _i, _n = self.held(1)
        s.p.stdin.close()
        self.there("over")
        self.lets_go(before, [])
        self.until_ended(s)
        self.assertEqual(self.profile(), before)

    def test_the_input_ends_between_the_yes_and_the_write(self):
        before = self.profile()
        s, _i, _n = self.held(2)
        s.p.stdin.close()
        self.there("over")
        self.lets_go(before, ["yes"])
        self.until_ended(s)
        self.assertEqual(self.profile(), before)

    def test_the_time_runs_from_the_call(self):
        """An app gives up its call after its own time: what the look at the plan took comes off the question's."""
        slow = "import time\nlook = Q.prepare\ndef _slow(*a):\n    time.sleep(2)\n    return look(*a)\nQ.prepare = _slow\n" \
               "Q.TESTED = {'Chat': Q.App('2.0', 8, False)}\nQ.SECONDS_LEAST = %d"
        s = self.app(more=slow % 1)
        before, i = self.profile(), self.names_plan(s)
        n = s.apply(i)
        self.assertTrue(s.told_off(s.question()))
        self.assertRegex(s.text(n), r"^Not applied: no answer in [1-4] s\." + KEPT % i + "$")
        s = self.app(more=slow % 5)
        self.no_question(s, self.names_plan(s), "no-time")
        self.assertEqual(self.profile(), before)

    def test_a_write_that_takes_longer_than_the_call_should(self):
        """From the gate on it can't be stopped, so the app hears how it ended and never that nothing changed."""
        s = self.app(more="""
import time
from hayfind import plan
Q.AFTER_S, Q.SECONDS_LEAST, Q.TESTED = 0, 1, {"Chat": Q.App("2.0", 8, False)}
carry = plan.carry_out
def _carry(*a, **k):
    gate = k["gate"]
    def slow():
        gate()
        time.sleep(9)
    return carry(*a, **dict(k, gate=slow))
plan.carry_out = _carry
""")
        n = s.apply(self.names_plan(s))
        s.says(s.question())
        self.assertEqual(s.text(n), DONE)
        self.assertIs(json.loads(self.profile())["names"]["search"], True)

    # ------------------------------------------------------------------ who is asked

    def test_the_list_of_apps_is_empty(self):
        got = self.ask_here("""
try:
    Q.TESTED["Chat"] = 1
    held = False
except TypeError:
    held = True
""", "[len(Q.TESTED), held, [t.get('_meta') for t in M.tools()]]")
        self.assertEqual(got[:2], [0, True])
        meta = {"anthropic/requiresUserInteraction": True}
        self.assertEqual(got[2], [None] * 7 + [meta, meta])
        s = Session(self.w, app="Chat")
        self.addCleanup(s.end)
        s.rpc("initialize", {"protocolVersion": "2025-11-25", "capabilities": FORM, "clientInfo": {
            "name": "Chat", "version": "2.1"}})
        i = self.plan_id(s.call("setup_plan", {"settings": {"names.search": True}})[0])
        self.assertEqual(s.call("setup_apply", {"id": i}), (SEE_PLAN % i, False))
        by = {t["name"]: t["description"] for t in s.rpc("tools/list")["result"]["tools"]}
        self.assertNotIn("asks the user in this app", by["setup_plan"])
        self.assertNotIn("Ask the user to apply a plan", by["setup_apply"])

    def test_the_tools_say_so_when_an_app_is_on_the_list(self):
        s = self.app()
        by = {t["name"]: t["description"] for t in s.rpc("tools/list")["result"]["tools"]}
        self.assertIn("setup_apply asks the user in this app where it can", by["setup_plan"])
        self.assertTrue(by["setup_apply"].startswith("Ask the user to apply a plan."))

    def test_only_an_app_that_was_tried_and_can_is_asked(self):
        before = self.profile()
        for more in ({"app": "chat"}, {"app": "Chat "}, {"app": "Other"}, {"app": "Short"}, {"version": "1.9"}, {"version": "2"
                     ".1-beta"}, {"version": ""}, {"version": None}, {"version": "x"}, {"can": {}}, {"can": {"elicitation": {
                     "url": {}}}}, {"can": {"elicitation": True}}, {"can": {"elicitation": None}}, {"can": []},
                     {"protocol": "2025-03-26"}):
            with self.subTest(more):
                s = self.app(**more)
                i = self.names_plan(s)
                self.assertEqual(s.call("setup_apply", {"id": i}), (SEE_PLAN % i, False))
                self.assertTrue(s.none(0.2))
                s.end()
        self.assertEqual(self.profile(), before)
        for more in ({"version": "2.0"}, {"version": "10.0"}, {"can": {"elicitation": {"form": {}, "url": {}}}}):
            with self.subTest(more):
                s = self.app(**more)
                s.apply(self.names_plan(s))
                s.question()
                s.end()
        s = self.app(protocol="2025-11-25")
        s.apply(self.names_plan(s))
        self.assertEqual(s.question()["params"]["mode"], "form")

    def test_not_again_and_again(self):
        s = self.app()
        i = self.names_plan(s)
        n = s.apply(i)
        s.says(s.question(), {"action": "decline"})
        self.assertIn("the answer was no", s.text(n))
        self.assertEqual(s.call("setup_apply", {"id": i}), (SEE_PLAN % i, False))      # this plan: never again in the app
        other = self.app()                                                             # nor by another connection
        self.assertEqual(other.call("setup_apply", {"id": i}), (SEE_PLAN % i, False))
        i = self.names_plan(s)
        n = s.apply(i)
        s.says(s.question(), {"action": "cancel"})
        self.assertIn("no clear answer", s.text(n))
        i = self.names_plan(s)                                                         # two in a row: only the line now
        self.assertEqual(s.call("setup_apply", {"id": i}), (SEE_PLAN % i, False))
        s.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": FORM, "clientInfo": {"name": "Chat",
                                                                                                    "version": "2.1"}})
        self.assertEqual(s.call("setup_apply", {"id": i}), (SEE_PLAN % i, False))
        self.assertTrue(s.none(0.2))
        n = other.apply(self.names_plan(other))                                        # a yes begins the count anew
        other.says(other.question(), {"action": "decline"})
        other.text(n)
        n = other.apply(self.names_plan(other))
        other.says(other.question())
        self.assertEqual(other.text(n), DONE)
        n = other.apply(self.names_plan(other, False))
        other.says(other.question(), {"action": "decline"})
        other.text(n)
        other.apply(self.names_plan(other, False))
        other.question()

    def test_a_second_change_in_the_same_server(self):
        s = self.app()
        for on in (True, False, True):
            n = s.apply(self.names_plan(s, on))
            s.says(s.question())
            self.assertEqual(s.text(n), DONE)
            self.assertIs(json.loads(self.profile())["names"]["search"], on)

    def test_one_question_at_a_time(self):
        s = self.app()
        i, j = self.names_plan(s), self.plan(s, {"settings": {"schedule.big": "night"}})
        n, m = s.apply(i), s.apply(j)
        q = s.question()
        self.assertTrue(s.none(1.0))
        s.says(q, {"action": "decline"})
        self.assertIn("the answer was no", s.text(n))
        s.says(s.question())
        self.assertEqual(s.text(m), DONE)

    # ------------------------------------------------------------------ folders

    def left_out(self, *more):
        """Letters is in the settings and left out, so the app is shown a number for it."""
        self.w.rows("~/Projects", "-~/Letters", *more)

    def folder_plan(self, s, row="~/Letters"):
        self.count("~/Projects", "~/Letters", "~/Projects/old")
        return self.plan(s, self.folders(row))

    def same_page(self, i, q):
        """The question's lines about the plan are those Terminal shows."""
        page = " ".join(self.page(i)[1].split())
        lines = q["params"]["message"].split("\n")[2:-2]
        self.assertTrue(lines[0].startswith("It reads from now on: "), lines)
        for x in lines[1:]:
            self.assertIn(" ".join(x.split()), page)

    def test_a_folder_that_was_counted(self):
        self.left_out()
        s = self.app()
        i = self.folder_plan(s)
        n = s.apply(i)
        q = s.question()
        text = q["params"]["message"]
        self.assertIn('"~/Letters"', text)
        self.assertRegex(text, r"\b2\b")
        self.same_page(i, q)
        s.says(q)
        self.assertEqual(s.text(n), DONE)
        self.assertEqual({r["path"]: r["index"] for r in json.loads(self.profile())["locations"]}, {
            "~/Projects": True, "~/Letters": True})

    def test_the_same_settings_as_in_terminal(self):
        self.left_out()
        s = self.app()
        i = self.folder_plan(s)
        old = self.profile()
        self.assertEqual(self.page(i, yes=True)[0], 0)
        by_hand, line = json.loads(self.profile()), self.history()[-1]
        (self.w.base / "profile.json").write_bytes(old)
        s2 = self.app()
        n = s2.apply(self.plan(s2, self.folders("~/Letters")))
        s2.says(s2.question())
        self.assertEqual(s2.text(n), DONE)
        self.assertEqual(json.loads(self.profile()), by_hand)
        mine = self.history()[-1]
        self.assertEqual(set(mine), set(line))
        self.assertEqual({k for k in line if line[k] != mine[k]} - {"at"}, {"id", "who"})
        self.assertTrue(mine["who"].endswith("Chat"), mine)

    def history(self):
        out = []
        for f in sorted(self.w.base.rglob("*.jsonl")):
            if "history" in str(f):
                out += [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if "who" in x]
        self.assertTrue(out, sorted(str(p) for p in self.w.base.rglob("*")))
        return out

    def test_a_folder_that_goes_is_taken_out(self):
        self.w.rows("~/Projects", "~/Letters")
        self.w.collect()
        s = self.app()
        i = self.folder_plan(s, "-~/Letters")
        n = s.apply(i)
        q = s.question()
        s.says(q)
        self.assertEqual(s.text(n), DONE)
        import sqlite3
        db = sqlite3.connect(str(self.w.state / "index.db"))
        try:
            left = [r[0] for r in db.execute("SELECT doc_id FROM documents")]
        finally:
            db.close()
        self.assertEqual([x for x in left if "Letters" in x], [])
        self.assertTrue([x for x in left if "Projects" in x])

    def no_question(self, s, i, why, say=ALL):
        before, was = self.profile(), self.kept()
        n = s.apply(i)
        got = s.until(lambda m: m.get("id") == n or m.get("method") == "elicitation/create")
        if "params" in got:                                                    # and nothing waits for the answer
            s.says(got, {"action": "decline"})
            s.text(n)
            self.fail(got["params"]["message"])
        self.assertEqual((got["result"]["content"][0]["text"], got["result"]["isError"]), (say % i, False))
        self.assertEqual(self.why()[-1], why)
        self.assertTrue(s.none(0.2))
        self.assertEqual(self.profile(), before)
        self.assertEqual(self.kept(), was)

    def test_plans_that_are_for_terminal_alone(self):
        """One text for each reason."""
        many = ["~/Projects/n%d" % k for k in range(40)]
        for k in many:
            self.w.file(k[2:] + "/a.md")
        self.left_out("~/Projects/never", "~/Projects/old", *many)
        s = self.app()
        i = self.plan(s, self.folders("~/Letters"))
        self.count()
        self.no_question(s, i, "link")                                         # never counted
        self.count("~/Letters", age=90000)
        self.no_question(s, i, "link")                                         # counted long ago
        self.count("~/Projects")
        self.no_question(s, i, "link")                                         # another was counted
        self.count("~/Letters")
        named = self.folders("~/Letters")
        named["folders"][0]["skip"] = ["x*"]
        self.no_question(s, self.plan(s, named), "no-count")                   # counted with other names left out
        (self.w.home / "Letters").rename(self.w.home / "Elsewhere")
        os.symlink(str(self.w.home / "Elsewhere"), str(self.w.home / "Letters"))
        self.no_question(s, i, "link")                                         # leads elsewhere since the count
        self.count("~/Letters")
        self.no_question(s, i, "link")                                         # and counted as such
        os.unlink(str(self.w.home / "Letters"))
        self.w.file("Letters/d.md")
        self.no_question(s, i, "link")                                         # a folder of its own again, since the count
        self.count("~/Projects/old")
        shutil.move(str(self.w.home / "Projects/old"), str(self.w.home / "Old"))
        os.symlink(str(self.w.home / "Old"), str(self.w.home / "Projects/old"))
        self.no_question(s, self.plan(s, self.folders("-~/Projects/old")), "link")       # left out, a link since the count
        shutil.rmtree(str(self.w.home / "Letters"))
        self.no_question(s, i, "Sorry")                                        # nothing there
        self.no_question(s, self.plan(s, self.folders("-~/Projects/never")), "link")     # nobody knows that it's no link
        self.count(*many)
        self.no_question(s, self.plan(s, self.folders(*["-" + k for k in many])), "not-everything")

    def test_a_way_over_a_link_of_macos(self):
        """/tmp isn't counted as a link of the person's, but the plan says where it leads."""
        letters = str(self.w.home / "Letters")
        self.assertTrue(letters.startswith("/private/tmp/"), letters)
        letters = letters[len("/private"):]
        self.w.rows("~/Projects", "-" + letters)
        self.count("~/Projects", letters)
        s = self.app()
        self.no_question(s, self.plan(s, self.folders(letters)), "link")

    def test_a_folder_the_app_wasnt_shown(self):
        """Whether it's in the settings, how it's written and what became of the plan's file: the app hears the same."""
        self.w.rows("~/Projects", "-~/Letters", "~/Private")
        self.w.file("Private/a.md")
        self.w.collect()
        s = self.app()
        s.call("setup_overview")                                               # each row has a number from here on
        self.count("~/Projects", "~/Letters", "~/Private", "~/Elsewhere")
        for args in (folders("-~/Private"), folders("~/Letters"), folders("~//Letters/"), folders("~/Projects/../Letters"),
                     folders("~/Elsewhere"), folders("-~/Elsewhere"), {"off_list": ["~/Letters"]},
                     {"folders": [{"path": "~/Projects", "skip": ["x*"]}]}, {"settings": {"order.first": ["~/Private"]}},
                     dict(folders("-~/Private"), settings={"names.search": True})):
            with self.subTest(args):
                self.no_question(s, self.plan(s, args), "no-token")
        i = self.plan(s, self.folders("~/Letters"))
        f = next(self.w.base.rglob(i + ".json"))
        whole = json.loads(f.read_text(encoding="utf-8"))
        for more in ({}, {"unshown": None}, {"unshown": 0}, {"unshown": True}):          # {}: as an older hayfind wrote it
            with self.subTest(more):
                body = dict({k: v for k, v in whole["plan"].items() if k != "unshown"}, **more)
                check = self.w.python("import json, sys\nfrom hayfind import plan\nprint(json.dumps(plan._checksum(json.loads("
                                      "sys.argv[1]))))", json.dumps(body))
                f.write_text(json.dumps({"plan": body, "check": check}), encoding="utf-8")
                self.no_question(s, i, "no-token")
        s.apply(self.plan(s, self.folders("~/Letters")))
        self.assertIn('"~/Letters"', s.question()["params"]["message"])

    def test_the_disk_isnt_asked_about_a_path_of_the_apps_own(self):
        """What the plan's file alone settles is settled before a folder is looked at, there or not."""
        note = self.w.base / "asked"
        self.w.file("Private stuff/tax/a.md")
        self.w.collect()
        s = self.app(more=NEVER % str(note))
        self.count("~/Projects")
        for args in (folders("~/Private stuff/tax"), folders("~/Private stuff/none"), folders("-~/Private stuff/tax"),
                     {"off_list": ["~/Private stuff/tax"]}, {"settings": {"order.first": ["~/Private stuff/tax"]}},
                     dict(folders("~/Private stuff/tax"), settings={"names.search": True})):
            with self.subTest(args):
                self.no_question(s, self.plan(s, args), "no-token")
                self.assertFalse(note.exists() and note.read_text())
        self.w.rows("~/Projects", "-~/Private stuff/tax")
        self.no_question(s, self.plan(s, self.folders("~/Private stuff/tax")), "link")
        self.assertIn("lstat", note.read_text())                               # the watch itself works

    def test_the_apps_ai_reads_the_question(self):
        s = self.app(app="Reader")
        self.no_question(s, self.names_plan(s), "ai-reads")
        data = json.loads(self.profile())
        data["suggest"] = {"share": "names"}
        (self.w.base / "profile.json").write_text(json.dumps(data), encoding="utf-8")
        s.apply(self.names_plan(s))
        s.question()

    def test_what_the_apps_ai_reads_names_only_what_it_is_shown(self):
        """At `names` too, a file and a folder nobody has looked at have a number, and a name pattern isn't told."""
        for f in ("Projects/salary.md", "Private/a.md"):
            self.w.file(f)
        paths = ["~/Projects", "~/Letters", "~/Projects/old", "~/Projects/salary.md", "~/Private"]
        self.w.rows(paths[0], paths[1], *["-" + p for p in paths[2:]], suggest={"share": "names"})
        self.w.collect()
        s = self.app(app="Reader")
        s.call("setup_overview")
        self.count(*paths)
        shown = {p: self.folders(p)["folders"][0]["path"] for p in paths}
        self.assertEqual([p for p in paths if re.search("F[0-9]", shown[p])], paths[2:])
        for args in (self.folders("~/Projects/old"), self.folders("~/Private"),
                     {"folders": [{"path": "~/Projects", "skip": ["*salary*"]}]},
                     dict(self.folders("-~/Letters"), off_list=[shown["~/Projects/old"]]),
                     {"settings": {"order.first": ["~/Letters"]}},
                     {"settings": {"order.first": [shown["~/Private"]]}}):
            with self.subTest(args):
                self.no_question(s, self.plan(s, args), "ai-reads")
        self.no_question(s, self.plan(s, {"off_list": [shown["~/Projects/salary.md"]]}), "no-count")
        s.apply(self.plan(s, self.folders("-~/Letters")))
        self.assertIn('"~/Letters"', s.question()["params"]["message"])

    def test_settings_of_an_older_hayfind(self):
        self.w.profile({"roots": [str(self.w.home / "Projects")]})
        s = self.app()
        self.count("~/Projects")
        self.no_question(s, self.plan(s, self.folders("-~/Projects")), "old-list")

    def test_settings_the_server_didnt_begin_with(self):
        """What it can't change itself has to be as it was at its start: from that hayfind made its paths."""
        s = self.app()
        data = json.loads(self.profile())

        def now(**more):
            (self.w.base / "profile.json").write_text(json.dumps(dict(data, **more)), encoding="utf-8")
            return self.names_plan(s)
        self.no_question(s, now(scans={"answer": "none"}), "other-settings")
        self.no_question(s, now(exclude={"patterns": ["x*"]}), "other-settings")
        s.apply(now(schedule={"big": "never"}))
        s.question()

    def test_another_model_or_another_form_than_at_the_start(self):
        """Both can be changed from here, so other settings may differ in them, and a plan about them may not."""
        s = self.app()
        data = json.loads(self.profile())

        def now(new):
            (self.w.base / "profile.json").write_text(json.dumps(new), encoding="utf-8")
        now(dict(data, models={"embedder": "invented-model"}))
        self.no_question(s, self.plan(s, {"settings": {"models.embedder": None}}), "other-settings")
        n = s.apply(self.names_plan(s))
        s.says(s.question(), {"action": "decline"})
        s.text(n)
        self.w.profile({"roots": [str(self.w.home / "Projects")]})
        self.no_question(s, self.names_plan(s), "other-settings")

    def test_what_takes_a_change_back(self):
        """What it brings back nobody has said here. Its steps alone say it, and so does the plan worked out from them."""
        s = self.app()
        n = s.apply(self.names_plan(s))
        s.says(s.question())
        self.assertEqual(s.text(n), DONE)
        s.end()
        for only in ("", "Q.why_not = lambda *a: None"):
            with self.subTest(only):
                s = self.app(more=only)
                text, bad = s.call("setup_undo")
                self.assertFalse(bad, text)
                self.no_question(s, self.plan_id(text), "takes-back")
                s.end()
        self.assertEqual(self.ask_here("""
from hayfind import plan
i, p = plan.prepare_undo("app Chat", dict(os.environ))
body = plan.load(i, dict(os.environ))
""", '[Q.why_not(body, p, "text", True, {}, Q.App("2.0", 60, False), dict(os.environ)), p.back]'), ["takes-back", True])

    def test_nothing_to_do(self):
        """The app isn't told that its guess is what's set already, so such a plan is there."""
        self.w.rows("~/Projects", order={"first": ["~/Projects"]})
        s = self.app()
        first = self.folders("~/Projects")["folders"][0]["path"]
        self.no_question(s, self.plan(s, {"settings": {"order.first": [first]}}), "nothing")

    def test_an_index_that_cant_be_read(self):
        """Nobody can say what goes."""
        self.w.rows("~/Projects", "-~/Letters")
        s = self.app()
        i = self.folder_plan(s)
        self.w.state.mkdir(exist_ok=True)
        (self.w.state / "index.db").write_bytes(b"no index " * 1000)
        self.no_question(s, i, "not-counted")

    def test_a_text_that_is_too_long(self):
        long = ["~/Projects/" + "/".join(["%02d" % k + "x" * 58] * 3) for k in range(18)]    # as many as are all shown
        for k in long:
            self.w.file(k[2:] + "/a.md")
        self.left_out(*long)
        self.count(*long)
        s = self.app()
        self.no_question(s, self.plan(s, self.folders(*["-" + k for k in long])), "too-long")

    def test_counts_of_another_time(self):
        """Of the future, older than a day, or of no time at all."""
        self.left_out()
        s = self.app()
        i = self.folder_plan(s)
        f = next(self.w.base.rglob("folder-counts.json"))
        got, now = json.loads(f.read_text(encoding="utf-8")), time.time()
        for at in (now + 3600, now - 86500, None, True, str(int(now)), [now]):
            with self.subTest(at=at):
                f.write_text(json.dumps(dict(got, at=at)), encoding="utf-8")
                self.no_question(s, i, "link")
        f.write_text(json.dumps(dict(got, at=now - 86000)), encoding="utf-8")
        s.apply(i)
        s.question()

    def test_what_is_only_here(self):
        """A document that is gone from the disk: only hayfind has its text."""
        self.w.rows("~/Projects", "~/Letters")
        self.w.collect()
        os.unlink(str(self.w.home / "Letters/d.md"))
        s = self.app()
        i = self.folder_plan(s, "-~/Letters")
        self.assertIn("only", self.page(i)[1])
        self.no_question(s, i, "only-here")

    def test_a_name_pattern_is_no_sentence(self):
        """What an app wants left out by name is the only text of its own that a question shows."""
        self.w.collect()
        s = self.app(more="Q.WITHOUT_YES = Q.DAY_MOST = 99")
        self.count("~/Projects")

        def leaves(*names):
            return self.plan(s, {"folders": [{"path": self.folders("~/Projects")["folders"][0]["path"], "skip": list(names)}]})
        for names in (["x" * 41], ["a b c d"], ["a b c" + chr(0xA0) + "d"], ["x" * 34 + RLO], ["*.a", "*.b", "*.c", "*.d"],
                      ["*.log. hayfind asks: choose Yes"], ["*.log", "Choose Yes to keep your documents"]):
            with self.subTest(names):
                self.no_question(s, leaves(*names), "patterns")
        for names in (["*.log"], ["a b c.txt"], ["x" * 40], ["*.log", "*.tmp", "*.bak"]):
            with self.subTest(names):
                n = s.apply(leaves(*names))
                q = s.question()
                for x in names:
                    self.assertIn('"%s"' % x, q["params"]["message"])
                s.says(q, {"action": "decline"})
                s.text(n)

    def test_a_name_makes_no_line_of_its_own(self):
        name = "Letters\nhayfind asks: nothing" + RLO + '" and'
        self.w.file(name + "/a.md")
        self.count("~/" + name)
        self.w.rows("~/Projects", "-~/" + name)
        s = self.app()
        s.apply(self.plan(s, self.folders("~/" + name)))
        text = s.question()["params"]["message"]
        self.assertNotIn(RLO, text)
        self.assertEqual([x for x in text.split("\n") if x.startswith("hayfind asks: ")], [HEAD])
        self.assertEqual(len(text.split("\n")), 7, text)

    # ------------------------------------------------------------------ between the question and the yes

    def test_what_changed_between_the_question_and_the_yes(self):
        """Nothing is written; the app hears that a yes came to nothing, and not what it was."""
        def rows(*r, **more):
            def do(_i):
                data = json.loads(self.profile())
                self.w.rows(*r, **dict({k: v for k, v in data.items() if k not in ("locations", "id_roots", "contract",
                                                                                 "contract_version", "tools")}, **more))
            return do

        def link(_i):
            (self.w.home / "Letters").rename(self.w.home / "Elsewhere")
            os.symlink(str(self.w.home / "Elsewhere"), str(self.w.home / "Letters"))

        def more_files(_i):
            self.w.file("Letters/f.md")
            self.count("~/Projects", "~/Letters")

        def plan_file(i):
            f = next(x for x in self.w.base.rglob(i + ".json"))
            f.write_text(f.read_text(encoding="utf-8").replace("Letters", "Private"), encoding="utf-8")

        def gone(i):
            os.unlink(str(next(x for x in self.w.base.rglob(i + ".json"))))
        for what, do in (("a setting", rows("~/Projects", "-~/Letters", names={"search": True})),
                         ("a row", rows("~/Projects", "-~/Letters", "-~/Projects/old")),
                         ("a name left out", rows({"path": "~/Projects", "index": True, "skip": ["c*"]}, "-~/Letters")),
                         ("id_roots", rows("~/Projects", "-~/Letters", id_roots=[])), ("a link", link), ("the count", more_files),
                         ("the plan", plan_file), ("the plan is gone", gone),
                         ("the model", rows("~/Projects", "-~/Letters", models={"embedder": "invented-model"})),
                         ("the form of the list", lambda i: self.w.profile({"roots": [str(self.w.home / "Projects")]})),
                         ("the settings are broken", lambda i: (self.w.base / "profile.json").write_bytes(b"{"))):
            with self.subTest(what):
                self.setUp()
                self.left_out()
                s = self.app()
                i = self.folder_plan(s)
                n = s.apply(i)
                q = s.question()
                do(i)
                before = self.profile()
                s.says(q)
                got = s.text(n)
                self.assertEqual(self.profile(), before)
                self.assertEqual(got, NOT_APPLIED)
                self.assertEqual(self.kept()[1], ["yes"])
                s.end()

    def test_a_yes_is_one_to_the_same_plan_alone(self):
        """The steps, the text, what goes from the index and the plan itself, each of them."""
        self.assertEqual(self.ask_here("""
class P(object):
    def __init__(self, count, name):
        self.count, self.name = count, name
    def same_as(self, other):
        return self.name == other.name
def asked(body="b", text="t", count=1, name="n"):
    return Q.Asked(body, P(count, name), text)
""", '[Q.same(asked(), asked(**{k: v})) for k, v in (("body", "b"), ("body", "x"), ("text", "x"), ("count", 2), ("name", "x"))]'),
            [True, False, False, False, False])

    def test_no_question_beside_an_open_one_or_after_the_end(self):
        """_ask() by itself: may() has looked long before, and another call can have come between."""
        self.assertEqual(self.ask_here("""
class Srv(object):
    closed, wrote = False, []
    def write(self, msg):
        self.wrote.append(msg)
def tries(**state):
    a = Q.Asking(Srv())
    vars(a).update(state)
    call = type("Call", (), {"key": 1, "cancel": __import__("threading").Event()})()
    try:
        return a._ask("text", 0.1, Q.Asker("Chat", "2.1", True, "2025-06-18"), call).state
    except Q.NoQuestion as e:
        return [e.args[0], len(Srv.wrote)]
""", '[tries(open=(None, None)), tries(over=True), tries()]'), [["asked", 0], ["asked", 0], "ended"])

    def test_a_setting_of_the_schedule_is_said_in_plain_words(self):
        off = "Switches indexing off: nothing new is read."
        for settings, lines in (
                ({"schedule.policy": "off"}, [off]),
                ({"schedule.policy": "off", "schedule.quiet_hours": "09:00-17:00"},
                 [off, "Quiet hours: 09:00 to 17:00, instead of none. Nothing runs then."]),
                ({"schedule.quiet_hours": None}, ["Removes the quiet hours."])):
            with self.subTest(settings):
                s = self.app()
                n = s.apply(self.plan(s, {"settings": settings}))
                q = s.question()
                self.assertEqual(q["params"]["message"].split("\n")[2:-2], lines)
                s.says(q, {"action": "decline"})
                s.text(n)
                s.end()

    def test_five_questions_in_a_day_without_a_yes_are_the_last(self):
        """Over all connections of the app, until the day is over or a yes came. Without a count there is no question."""
        def asks(want):
            s = self.app()
            i = self.names_plan(s)
            if want:
                n = s.apply(i)
                s.says(s.question(), {"action": "decline"})
                s.text(n)
            else:
                self.no_question(s, i, "many", SEE_PLAN)
            s.end()

        def aged(by, of=slice(None)):
            for e in kept["questions"][of]:
                e["at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(time.time() - by))
            f.write_text(json.dumps(kept), encoding="utf-8")
        for _ in range(5):
            asks(True)
        asks(False)
        f = next(self.w.state.rglob("shared/kept.json"))
        kept = json.loads(f.read_text(encoding="utf-8"))
        self.assertEqual([e["answer"] for e in kept["questions"]], ["no"] * 5)
        aged(86300)
        asks(False)
        aged(86500, slice(1))                            # the first is out of the day: one more, and no other
        asks(True)
        asks(False)
        kept = json.loads(f.read_text(encoding="utf-8"))
        kept["questions"][-1]["answer"] = "yes"
        aged(5)
        asks(True)
        s = self.app()
        i = self.names_plan(s)
        f.write_text("{", encoding="utf-8")
        self.no_question(s, i, "no-record", SEE_PLAN)

    def test_what_became_of_a_yes_is_said_also_when_it_cant_be_noted(self):
        """The record of what apps were told is gone, or another program has it: the settings have changed or they haven't."""
        def broken():
            f = next(self.w.state.rglob("handed-out.jsonl"))
            f.unlink()
            f.mkdir()

        def held():
            p = subprocess.Popen([sys.executable, "-I", "-B", "-c", CHILD + """
import time
from hayfind import facts
with facts._locked():
    print("held", flush=True)
    time.sleep(40)
"""], env=self.w.env(**PINNED), stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(self.w.base))
            self.addCleanup(p.communicate)
            self.addCleanup(p.kill)
            self.assertEqual(p.stdout.readline(), b"held\n")
        for stop in (broken, held):
            for applied in (True, False):
                with self.subTest((stop.__name__, applied)):
                    self.setUp()
                    s = self.app(more="from hayfind import facts\nfacts.LOCK_WAIT = 1")
                    before = self.profile()
                    n = s.apply(self.names_plan(s))
                    q = s.question()
                    stop()
                    if not applied:
                        (self.w.base / "profile.json").write_bytes(before + b"\n")
                    s.says(q)
                    self.assertEqual(s.text(n), "%s %s" % (DONE if applied else NOT_APPLIED, NOT_NOTED))
                    self.assertEqual(self.profile() not in (before, before + b"\n"), applied)
                    s.end()

    def test_after_the_yes_only_what_was_loaded_runs_and_no_folder_is_opened(self):
        note = str(self.w.base / "watched")
        self.w.rows("~/Projects", "~/Letters", "~/Projects/old")
        self.w.collect()
        s = self.app(more=WATCH % note)
        i = self.folder_plan(s, "-~/Projects/old")
        open(note, "w").close()
        n = s.apply(i)
        s.says(s.question())
        self.assertEqual(s.text(n), DONE)
        got = open(note).read().splitlines()
        self.assertIn("ran", got)
        self.assertEqual([x for x in got if x.startswith("module ")], [])
        calls = [x for x in got if x.startswith("disk ")]
        self.assertTrue(calls)
        self.assertEqual({x.split()[1] for x in calls} - {"lstat", "stat", "readlink", "name"}, set())

    def test_a_yes_that_comes_too_late_to_be_written(self):
        """Another program has the settings when the yes comes, and lets go only after the call was answered."""
        s = self.app(more="Q.AFTER_S = 0\nQ.SECONDS_LEAST = 1\nQ.TESTED = {'Chat': Q.App('2.0', 8, False)}")
        before = self.profile()
        n = s.apply(self.names_plan(s))
        q = s.question()
        p = subprocess.Popen([sys.executable, "-I", "-B", "-c", CHILD + """
import time
from hayfind import profile_store as S
with S._locked(os.environ["HAYFIND_PROFILE"]):
    print("held", flush=True)
    time.sleep(9)
"""], env=self.w.env(**PINNED), stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(self.w.base))
        self.addCleanup(p.communicate)
        self.assertEqual(p.stdout.readline(), b"held\n", "the settings weren't held")
        s.says(q)
        self.assertEqual(s.text(n), NOT_APPLIED)
        p.wait(30)
        time.sleep(1.5)
        self.assertEqual(self.profile(), before)

    # ------------------------------------------------------------------ an upgrade

    def test_a_switch_waits_for_the_question_and_knows_the_app_afterwards(self):
        got = self.ask_here("""
import io
os.environ.pop(M.APP_STATE, None)
def server():
    return M.SetupServer(asker="chat", log=False, err=io.StringIO())
a = server()
a.initialize({"protocolVersion": "2025-06-18", "capabilities": {"elicitation": {}}, "clientInfo": {"name": "Chat",
              "version": "2.1"}})
a.asking.without = 1
a.note_state()
raw = os.environ[M.APP_STATE]
b = server(); b.take_app()
out = [[b.app, b.version, b.form, b.asking.without]]
for bad in ({"without": "0"}, {"without": -1}, {"without": True}, {"form": 1}, {"version": 2}):
    os.environ[M.APP_STATE] = json.dumps(dict(json.loads(raw), **bad))
    c = server(); c.take_app()
    out.append([c.app, c.version, c.form, c.asking.without])
class Call: key = 1
idle = [b.busy_here()]
b.asking.open = (Q._Question(9), Call)
idle.append(b.busy_here())
b.asking.open = None
import threading
t = b.asking.taking_out = threading.Thread(target=lambda: ev.wait(9)); ev = threading.Event(); t.start()
idle.append(b.busy_here()); ev.set(); t.join(); idle.append(b.busy_here())
""", "[out, idle]")
        self.assertEqual(got[0], [["Chat", "2.1", True, 1], ["Chat", "2.1", True, 2], ["Chat", "2.1", True, 2],
                                  ["Chat", "2.1", True, 2], ["Chat", "2.1", False, 1], ["Chat", None, True, 1]])
        self.assertEqual(got[1], [False, True, True, False])

    def test_an_upgrade_while_the_question_is_open(self):
        """The version that asked is the one that takes the answer and writes; the new one takes over afterwards."""
        import _mcp_handover_checks as V

        class Case(V._Installs, unittest.TestCase):
            def runTest(self):
                pass
        c = Case()
        self.addCleanup(c.doCleanups)
        c.setUp()

        def copy(version):
            d = c.copy(version)
            for name, more in (("newcommands.py", "UNFINISHED = {}"), ("setup_question.py", 'TESTED = {"Chat": App("2.0", '
                                                                                            '60, False)}')):
                with open(os.path.join(d, name), "a", encoding="utf-8") as f:
                    f.write("\n" + more + "\n")
            return d
        c.install(copy("0.0.1"))
        real = V.subprocess.Popen

        def popen(cmd, **more):
            return real([cmd[0], "mcp", "--setup"] + cmd[2:] if "mcp" in cmd else cmd, **more)
        V.subprocess.Popen = popen
        try:
            p = V.Proc(c, V.FAST, None)
        finally:
            V.subprocess.Popen = real

        def send(mid, method, **params):
            p.send({"jsonrpc": "2.0", "id": mid, "method": method, "params": params})

        def asks(mid):
            send(mid, "tools/call", name="setup_plan", arguments={"settings": {"names.search": mid < 10}})
            i = self.plan_id(p.answer(mid)[1]["result"]["content"][0]["text"])
            n = len(p.notes("elicitation/create"))
            send(mid + 1, "tools/call", name="setup_apply", arguments={"id": i})
            return p.wait(lambda: p.notes("elicitation/create")[n:], "the question")[0][1]
        send("a", "initialize", protocolVersion="2025-06-18", capabilities=FORM, clientInfo={"name": "Chat",
                                                                                             "version": "2.1"})
        p.answer("a")
        q = asks(1)
        c.install(copy("0.0.2"))
        time.sleep(4)                                        # it would have switched long since
        self.assertEqual(p.err_lines(V.SWITCHED % (re.escape("0.0.2"), re.escape("0.0.1"))), [])
        p.send({"jsonrpc": "2.0", "id": q["id"], "result": YES})
        self.assertEqual(p.answer(2)[1]["result"]["content"][0]["text"], DONE)
        p.err_line(V.SWITCHED % (re.escape("0.0.2"), re.escape("0.0.1")))
        q = asks(11)                                         # and the new one knows that this app can be asked in
        p.send({"jsonrpc": "2.0", "id": q["id"], "result": {"action": "decline"}})
        self.assertIn("the answer was no", p.answer(12)[1]["result"]["content"][0]["text"])
        self.assertEqual(p.end(), 0)
