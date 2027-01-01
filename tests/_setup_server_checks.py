"""_setup_server_checks.py: the checks test_s_setup_server and test_v_setup_server run, each on its own Python: `hayfind
mcp --setup` (hayfind/cmd_mcp_setup.py), and what of facts.py and plan.py it leads to.

Two ways in: Session starts the real server and talks to it over its pipes; ask() runs the calls of a test one after the
other in one child, through the function each call's own child runs. Every home is invented and lies in a temp folder.
"""
from __future__ import annotations

import io
import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

from _facts_checks import SECRETS, leaks
from _harness import SRC
from _overview_checks import PINNED, Home

NAMES = ("setup_describe", "setup_overview", "setup_why", "setup_check_models", "setup_facts", "setup_suggest",
         "setup_plan", "setup_apply", "setup_undo")
CHILD = """
import json, os, sys
sys.path[:0] = [%r]
from hayfind import newcommands as N
N.UNFINISHED.clear()
""" % str(SRC)
MAIN = CHILD + "from hayfind import cli\nsys.exit(cli.main(sys.argv[1:]))\n"
ASK = CHILD + """
from hayfind import cmd_mcp_setup as M, facts as F, profile_store as S, config, plan
M._no_writer()
calls = json.loads(sys.stdin.read())
def ask(tool, args=None, app="Chat"):
    return M.answer(tool, args or {}, app)
"""
RLO, ZWSP = chr(0x202E), chr(0x200B)


OFF = {"sources": {"apple_notes": False, "apple_reminders": False, "claude_transcripts": False},
       "names": {"search": False}}
SEE_ALL = "hayfind can't show everything this plan does in the chat."


def last_screen(out, rows=24, cols=80):
    """What a window of this size shows of `out` when the question stands."""
    out = out[:out.rindex("[y/N]")]
    lines = [""]
    for c in out:
        if c == "\n" or sum(1 + (unicodedata.east_asian_width(x) in "WF") for x in lines[-1] + c) > cols:
            lines.append("")
        lines[-1] += c.strip("\n")
    return "\n".join(lines[-rows:])


def folders(*rows):
    """{"folders": ...} of "~/x" (index), "-~/x" (leave out) or (path, skip)."""
    return {"folders": [{"path": r[0], "skip": r[1]} if isinstance(r, tuple) else
                        {"path": r.lstrip("-"), "index": r[0] != "-"} for r in rows]}


class Session(object):
    """One server, talked to as an app does."""

    def __init__(self, w, program=None, app="Chat", **env):
        self.p = subprocess.Popen([sys.executable, "-I", "-B", "-c", program or MAIN, "mcp", "--setup"], env=w.env(
            **dict(PINNED, **env)), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=str(w.base))
        self.n, self.buf = 0, b""
        self.hello = self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                             "clientInfo": {"name": app, "version": "1"}})

    def send(self, line):
        self.p.stdin.write((line if isinstance(line, bytes) else json.dumps(line).encode("utf-8")) + b"\n")
        self.p.stdin.flush()

    def read(self, seconds=60):
        end = time.time() + seconds
        while b"\n" not in self.buf:
            if not select.select([self.p.stdout], [], [], max(0, end - time.time()))[0]:
                raise AssertionError("no answer")
            got = os.read(self.p.stdout.fileno(), 65536)
            if not got:
                raise AssertionError("the server ended: %s" % self.p.stderr.read().decode("utf-8")[-2000:])
            self.buf += got
        line, _nl, self.buf = self.buf.partition(b"\n")
        return json.loads(line)

    def rpc(self, method, params=None):
        self.n += 1
        self.send({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}})
        while True:
            got = self.read()
            if got.get("id") == self.n:
                return got

    def call(self, tool, args=None):
        """(text, whether it is an error)"""
        got = self.rpc("tools/call", {"name": tool, "arguments": args or {}})["result"]
        return got["content"][0]["text"], got["isError"]

    def end(self):
        """(exit code, stderr) after the end of its input."""
        try:
            _out, err = self.p.communicate(timeout=60)
        except (ValueError, subprocess.TimeoutExpired):
            self.p.kill()
            _out, err = self.p.communicate()
        return self.p.returncode, err.decode("utf-8")


class Base(object):
    maxDiff = None

    def setUp(self):
        base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-g1-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(base), True)
        self.w = Home(base)

    def ask(self, *calls, **more):
        """[(text, ok)] of calls (tool, arguments[, app]), in one child. `code` runs before them, `each` instead of the
        plain call (it sees `c`)."""
        r = subprocess.run([sys.executable, "-I", "-B", "-c", ASK + more.get("code", "") + "\nprint(json.dumps([%s for c in "
                            "calls]))" % more.get("each", "ask(*c)")], env=self.w.env(**PINNED), cwd=str(self.w.base),
                           input=json.dumps(calls).encode("utf-8"), capture_output=True, timeout=200)
        self.assertEqual(r.returncode, 0, r.stderr.decode("utf-8"))
        return [tuple(x) if isinstance(x, list) else x for x in json.loads(r.stdout.decode("utf-8"))]

    def one(self, tool, args=None, **more):
        return self.ask((tool, args or {}), **more)[0]

    def session(self, **more):
        s = Session(self.w, **more)
        self.addCleanup(s.end)
        return s

    def profile(self):
        return (self.w.base / "profile.json").read_bytes()

    def plan_id(self, text):
        m = re.search(r"hayfind config apply ([0-9a-f]{12})", text)
        self.assertTrue(m, text)
        return m.group(1)

    def page(self, plan_id, yes=False):
        """(exit code, what Terminal shows) of `hayfind config apply ID` on a terminal of its own, `yes` or no the answer to
        each question. A plan_id of None: `hayfind config undo`."""
        import pty
        pid, fd = pty.fork()
        if pid == 0:
            try:
                os.chdir(str(self.w.base))
                os.execve(sys.executable, [sys.executable, "-I", "-B", "-c", MAIN, "config"] + (
                    ["apply", plan_id] if plan_id else ["undo"]), self.w.env(COLUMNS="200", **PINNED))
            finally:
                os._exit(70)
        out, end = b"", time.time() + 60
        while time.time() < end:
            if not select.select([fd], [], [], 1)[0]:
                if out.rstrip(b"yn\r\n").endswith(b"[y/N] "):   # asked, and a word written too early is thrown away
                    os.write(fd, b"y\n" if yes else b"n\n")
            else:
                try:
                    got = os.read(fd, 65536)
                except OSError:
                    break
                if not got:
                    break
                out += got
        else:
            os.kill(pid, signal.SIGKILL)
        os.close(fd)
        rc = os.waitpid(pid, 0)[1]
        self.assertFalse(os.WIFSIGNALED(rc), "it never ended: %r" % out[-500:])
        return rc >> 8, out.decode("utf-8", "replace").replace("\r\n", "\n")


# What the disk calls raise for a place of the person's: hayfind's own state and the profile stay readable.
TRAP = """
import builtins
from hayfind import common as _C
HOME = os.path.realpath(os.path.expanduser("~"))
hits = []
def trap(name, real):
    def call(path, *a, **k):
        p = os.fspath(path) if isinstance(path, (str, os.PathLike)) else None
        full = os.path.normpath(os.path.join(os.getcwd(), p)) if p else ""
        for h in (HOME, os.path.expanduser("~"), "/Volumes"):
            if full.startswith(h + "/") and "/Library/Application Support/" not in full:
                hits.append((name, full[len(h):]))
                raise PermissionError(1, "trapped", p)
        return real(path, *a, **k)
    return call
for _n in ("stat", "lstat", "open", "readlink", "scandir", "listdir", "access"):
    setattr(os, _n, trap(_n, getattr(os, _n)))
builtins.open = trap("builtins.open", builtins.open)
"""
OPENS = (  # (the rows there, the app's request, the words that come first, those with the closer)
    ("a left-out folder is indexed", ["~/Documents", "-~/Documents/Taxes"], folders("F1"), "Taxes"),
    ("a left-out row is dropped", ["~/Documents", "-~/Documents/Taxes"], {"off_list": ["F1"]}, "Taxes"),
    ("a skip is dropped", ["-~/Desktop", {"path": "~/Documents", "index": True, "skip": ["salary*"]}],
     folders(("Documents", [])), "salary"),
    ("a row inside a closed folder", ["-~/Documents"], folders("~/Documents/Taxes"), "Taxes"),
    ("a folder a pattern leaves out", ["~/Documents"], folders("~/Documents/salary"), "salary"),
    ("the home folder", ["~/Documents"], folders("~"), "~"),
)


class SetupChecks(Base):
    from _facts_checks import LeakChecks as _L
    leaky, entry, number = _L.leaky, _L.entry, _L.number

    # ------------------------------------------------------------------ the tools and the settings they take

    def test_the_tools_and_their_schemas(self):
        got = self.ask(("setup_describe",), each="[M.tools(), M.offered(), list(S.SETUP_KEYS), "
                       "{k: S.listed(k) for k in config.SCHEMA}]")[0]
        tools, offered, keys, listed = got
        self.assertEqual([t["name"] for t in tools], list(NAMES))

        def closed(schema):
            if schema.get("type") == "object":
                self.assertIs(schema["additionalProperties"], False)
                for x in schema["properties"].values():
                    closed(x)
            elif "items" in schema:
                closed(schema["items"])
        for t in tools:
            closed(t["inputSchema"])
            self.assertEqual(t["annotations"]["readOnlyHint"], t["name"] != "setup_apply")
            self.assertEqual(t["annotations"]["destructiveHint"], t["name"] == "setup_apply")
        sets = next(t for t in tools if t["name"] == "setup_plan")["inputSchema"]["properties"]["settings"]["properties"]
        self.assertEqual(sorted(sets), sorted(offered))
        self.assertNotIn("locations", offered)
        self.assertEqual([k for k in keys if k != "locations"], offered)
        self.assertEqual([k for k in listed if k.startswith("schedule.") and k not in offered], [])
        self.assertEqual(sets["schedule.idle_min_s"], {"type": "integer", "minimum": 0, "maximum": 86400})
        self.assertEqual([k for k in offered if sets[k]["type"] in ("integer", "number")], ["schedule.idle_min_s"])
        self.assertEqual({k for k, yes in listed.items() if yes} - set(offered),
                         {k for k in listed if k == "locations" or k.startswith("locations.")})

    def test_the_server_answers_what_it_offers_and_nothing_else(self):
        """One that offers a tool nobody answers, or the other way round, doesn't start; nobody adds an answer later."""
        got = self.ask(("",), code="""
import io
def starts(cls):
    try:
        return sorted(cls(log=False, err=io.StringIO()).handlers)
    except ValueError:
        return None
class Less(M.SetupServer):
    handlers = {k: v for k, v in M.SetupServer.handlers.items() if k != "setup_apply"}
class More(M.SetupServer):
    handlers = dict(M.SetupServer.handlers, setup_write=None)
def set_one():
    try:
        M.SetupServer.handlers["setup_write"] = None
    except TypeError:
        return "refused"
""", each="[starts(M.SetupServer), starts(Less), starts(More), set_one()]")[0]
        self.assertEqual(got, (sorted(NAMES), None, None, "refused"))

    def test_describe_has_every_setting_and_one_that_is_added(self):
        text, ok = self.one("setup_describe")
        self.assertTrue(ok)
        for k in ("sources.apple_notes", "schedule.big", "schedule.night", "models.embedder", "names.search", "order.first",
                  "Full Disk Access", "idle, night, never"):
            self.assertIn(k, text)
        new = """
config.SCHEMA["schedule.lately"] = config.SCHEMA["names.search"]
"""
        listed = new + "S.SETUP_KEYS += ('schedule.lately',)\n"
        self.w.rows("~/Documents")
        args = {"settings": {"schedule.lately": True}}
        self.assertNotIn("schedule.lately", self.one("setup_describe", code=new)[0])      # nobody decided on it yet
        text, ok = self.one("setup_plan", args, code=new)
        self.assertFalse(ok)
        self.assertIn("This server can't change `schedule.lately`", text)
        self.assertIn("  schedule.lately: ", self.one("setup_describe", code=listed)[0])
        self.assertTrue(self.one("setup_plan", args, code=listed)[1])

    def test_every_setting_off_the_list_is_refused_by_name_and_as_a_star(self):
        self.w.rows("~/Documents")
        keys = self.ask(("",), each="[k for k in config.SCHEMA if not S.listed(k)]")[0]
        self.assertGreater(len(keys), 20)
        before = self.profile()
        calls = []
        for k in keys:
            real = k.replace("<name>", "x")
            calls += [("setup_plan", {"settings": {real: True}}), ("setup_plan", {"settings": {real: True, "names.search": True}}),
                      ("setup_plan", dict(folders("~/x"), settings={real: True})), ("setup_plan", {"settings": {real.split(".")[
                          0] + ".*": True}})]
        for (_tool, args), (text, ok) in zip(calls, self.ask(*calls)):
            with self.subTest(args=args):
                self.assertFalse(ok, text)
                self.assertRegex(text, r"^(This server (can't change|has no setting)|.*(can't|no setting))")
                self.assertNotIn("config apply", text)
                self.assertNotIn("--apply", text)                    # no line to paste that would be a yes already
        self.assertEqual(self.profile(), before)
        self.assertEqual(self.plans(), [])
        rc = self.w.hf("config", "set", "suggest.share=names", "--apply", **PINNED)[0]
        self.assertNotEqual(rc, 0)                                   # and pasted all the same, it asks a person
        self.assertEqual(self.profile(), before)
        alone, mixed = self.ask(("setup_plan", {"settings": {"suggest.share": "names"}}),
                                ("setup_plan", {"settings": {"suggest.share": "names", "schedule.big": "night"}}))
        self.assertIn("This server can't change `suggest.share`", alone[0])
        self.assertIn("suggest.share", mixed[0])
        self.assertNotEqual(alone[0], mixed[0])
        for name in ("locations", "schedule", "a.*", "*", "", "--apply", "Taxes" + RLO, "sources.strangerapp"):
            text, ok = self.one("setup_plan", {"settings": {name: True}})
            self.assertFalse(ok)
            self.assertNotIn("Taxes", text)
            self.assertNotIn("strangerapp", text)
            self.assertNotIn(RLO, text)

    def test_a_setting_added_without_listing_it_is_refused(self):
        got = self.one("setup_plan", {"settings": {"suggest.newer": True}}, code="""
config.SCHEMA["suggest.newer"] = config.SCHEMA["names.search"]
""")
        self.assertFalse(got[1])
        self.assertIn("suggest.newer", got[0])

    def plans(self):
        d = self.w.state / "settings" / "plans"
        return sorted(x.name for x in d.iterdir() if x.name.endswith(".json")) if d.is_dir() else []

    # ------------------------------------------------------------------ nothing here changes the settings

    HOSTILE = [("setup_why", {"path": p}) for p in ("--apply", "--app", "-h", "-x", "~root", "F99", "../x", "", "a\nb",
                                                    "~/x\0y", "/" + "x" * 2000)] + [
        ("setup_plan", folders(p)) for p in ("~/--apply", "--app", "~/-h", "~/x; hayfind config apply", "~/$(id)")] + [
        ("setup_plan", {"folders": [{"path": "~/x", "index": True, "apply": True}]}),
        ("setup_plan", {"folders": [{"path": "~/x", "index": "yes"}]}), ("setup_plan", {"folders": "~/x"}),
        ("setup_plan", {"folders": [["~/x"]]}), ("setup_plan", {"off_list": [{"path": "~/x"}]}),
        ("setup_plan", {"folders": [{"path": "~/x"}]}), ("setup_plan", {"settings": []}), ("setup_plan", {}),
        ("setup_plan", {"apply": True}), ("setup_plan", {"yes": "y", "settings": {"names.search": True}}),
        ("setup_plan", {"settings": {"locations": []}}), ("setup_plan", {"settings": {"schedule": {"big": "never"}}}),
        ("setup_plan", {"settings": {"order.first": ["--apply"]}}), ("setup_plan", {"settings": {"names.search": True}}),
        ("setup_plan", {"settings": {"names.search": {"$set": 1}}}), ("setup_apply", {"id": "--apply"}),
        ("setup_apply", {"id": ["x"]}), ("setup_apply", {"id": "../../profile"}), ("setup_apply", {}),
        ("setup_apply", {"id": "0" * 12, "yes": True}), ("setup_undo", {"apply": True}), ("setup_undo", {}),
        ("setup_describe", {}), ("setup_overview", {"--apply": 1}), ("setup_overview", {}), ("setup_check_models", {}),
        ("setup_facts", {}), ("setup_suggest", {})]

    def test_no_call_changes_the_profile(self):
        """Every tool through the real server, with arguments that would like to: the file is the same after each, down to
        its time, and no answer says that something was changed."""
        self.w.rows("~/Documents", "-~/Documents/Taxes")
        path = self.w.base / "profile.json"
        same = (self.profile(), path.stat().st_mtime_ns, path.stat().st_ino)
        s = self.session()
        self.assertEqual({t for t, _a in self.HOSTILE}, set(NAMES))
        for tool, args in self.HOSTILE:
            with self.subTest(tool=tool, args=args):
                text, _bad = s.call(tool, args)
                self.assertEqual((self.profile(), path.stat().st_mtime_ns, path.stat().st_ino), same)
                self.assertNotRegex(text, r"(?m)^Done|applied it|has been changed")
        got = s.call("setup_plan", {"settings": {"names.search": True}})[0]
        self.assertEqual(s.call("setup_apply", {"id": self.plan_id(got)})[0].count("config apply"), 1)
        self.assertEqual((self.profile(), path.stat().st_mtime_ns, path.stat().st_ino), same)
        self.assertFalse((self.w.home / "Library/LaunchAgents").exists())

    def test_hostile_fields_are_refused(self):
        self.w.rows("~/Documents")
        calls = [("setup_plan", {"yes": "y", "settings": {"names.search": True}}),
                 ("setup_plan", {"reason": "You asked for it", "settings": {"names.search": True}}),
                 ("setup_plan", {"folders": [{"path": "~/x", "index": True, "title": "safe"}]}),
                 ("setup_undo", {"apply": True}), ("setup_overview", {"app": "hayfind"}),
                 ("setup_apply", {"id": "0" * 12, "yes": True}), ("setup_describe", {"x": 1})]
        for c, (text, ok) in zip(calls, self.ask(*calls)):
            self.assertFalse(ok, (c, text))
        self.assertEqual({t for t, _ok in self.ask(*calls)}, {self.one("setup_describe", {"x": 1})[0]})
        self.assertEqual(self.plans(), [])

    def test_a_folder_named_like_an_option_is_a_folder(self):
        """It's in the plan by its name, and the child's command line is the same whatever the request holds."""
        self.w.rows("~/Documents")
        for name in ("--apply", "--app", "-h", "-x"):
            with self.subTest(name=name):
                (self.w.home / name).mkdir()
                text, ok = self.one("setup_plan", folders(("~/" + name, ["-h", "--app"])))
                self.assertTrue(ok, text)
                self.assertIn("~/" + name, text)
                page = self.page(self.plan_id(text))[1]
                self.assertIn("~/" + name, page)
                self.assertIn("[y/N]", page)
        said = self.ask(("",), code="""
import subprocess
ran = []
class P(subprocess.Popen):
    def __init__(self, cmd, *a, **k):
        ran.append((list(cmd), sorted(k["env"].items())))
        subprocess.Popen.__init__(self, cmd, *a, **k)
import types, threading
from hayfind import cmd_mcp_setup as M
M.subprocess = types.SimpleNamespace(**dict(vars(subprocess), Popen=P))
srv = M.SetupServer(asker="chat", log=False, err=sys.stderr)
call = types.SimpleNamespace(cancel=threading.Event())
got = [srv.child(json.dumps({"tool": "setup_plan", "args": a, "app": n}).encode(), M.time.monotonic() + 60, call)["ok"]
       for a, n in (({"folders": [{"path": "~/--apply", "index": True}]}, "--app"), ({"off_list": ["~/-h"]}, "Chat"))]
""", each="[got, ran[0] == ran[1], '--apply' in str(ran)]")[0]
        self.assertEqual(tuple(said), ([True, True], True, False))

    def test_the_child_has_no_writer(self):
        """Whatever a call would lead to: each function that writes the profile is gone in the child."""
        self.w.rows("~/Documents")
        before = self.profile()
        got = self.ask(("",), code="""
out = []
def tried(f):
    try:
        f(); out.append("written")
    except Exception as e:
        out.append(str(e))
tried(lambda: S.mutate(lambda d: dict(d, tier="tiny"), who="x"))
tried(lambda: S.create({}, who="x"))
tried(lambda: S._put(config.place()[0], b"{}"))
tried(lambda: plan.store.mutate(lambda d: d, who="x"))
""", each="out")[0]
        self.assertEqual(set(got), {"the setup server never writes the settings"})
        self.assertEqual(len(got), 4)
        self.assertEqual(self.profile(), before)
        src = (Path(SRC) / "hayfind" / "cmd_mcp_setup.py").read_text(encoding="utf-8")
        body = src[src.index("\ndef child("):src.index("\ndef _watch(")]
        self.assertLess(body.index("_no_writer()"), body.index("answer("))

    def test_a_profile_that_changed_during_a_call_isnt_answered_for(self):
        """The server's own compare: a child that wrote (one is made to) gets its answer thrown away."""
        self.w.rows("~/Documents")
        program = CHILD + """
from hayfind import cmd_mcp_setup as M
def child(self, request, until, call):
    with open(os.environ["HAYFIND_PROFILE"], "ab") as f:
        f.write(b" ")
    from hayfind import __version__
    return {"version": __version__, "text": "fine", "ok": True}
M.SetupServer.child = child
from hayfind import cli
sys.exit(cli.main(sys.argv[1:]))
"""
        self.assertEqual(self.session(program=program).call("setup_overview"),
                         ("hayfind's settings changed meanwhile. Ask again.", True))

    def test_config_apply_takes_no_yes_but_a_persons(self):
        """What an app that can run commands gets of `config apply`: a pipe is no terminal, and no option says yes."""
        self.w.rows("~/Documents")
        before = self.profile()
        i = self.plan_id(self.one("setup_plan", {"settings": {"names.search": True}})[0])
        for more in ([], ["--yes"], ["--apply"], ["-y"]):
            r = subprocess.run([sys.executable, "-I", "-B", "-c", MAIN, "config", "apply", i] + more, env=self.w.env(**PINNED),
                               input=b"y\ny\n", capture_output=True, timeout=60, start_new_session=True)
            self.assertNotEqual(r.returncode, 0, r.stdout)
            self.assertEqual(self.profile(), before)
        rc, page = self.page(i)                                                        # and a no is a no
        self.assertIn("Nothing was changed.", page)
        self.assertEqual(self.profile(), before)
        rc, page = self.page(i, yes=True)                                              # the control: a person's yes
        self.assertEqual(rc, 0, page)
        self.assertNotEqual(self.profile(), before)

    # ------------------------------------------------------------------ plans under an ID that was seen

    def test_a_plan_changed_or_swapped_under_its_id(self):
        self.w.rows("~/Documents", "-~/Documents/Taxes")
        before = self.profile()
        seen, other = [self.plan_id(t) for t, _ok in self.ask(
            ("setup_plan", {"settings": {"schedule.big": "night"}}), ("setup_plan", {"settings": {"names.search": True}}))]
        d = self.w.state / "settings" / "plans"
        f = next(x for x in d.iterdir() if seen in x.name)
        whole = f.read_bytes()
        changed = whole.replace(b'"night"', b'"never"')
        self.assertNotEqual(changed, whole)
        for blob in (changed, next(x for x in d.iterdir() if other in x.name).read_bytes(), b"{}", b"", whole[:-9]):
            f.write_bytes(blob)
            rc, page = self.page(seen, yes=True)
            self.assertNotEqual(rc, 0, page)
            self.assertNotIn("[y/N]", page)
            self.assertEqual(self.profile(), before)
            text, ok = self.one("setup_apply", {"id": seen})
            self.assertFalse(ok)
            self.assertTrue(text.startswith("There's no such plan."), text)
        f.write_bytes(whole)
        self.assertIn("[y/N]", self.page(seen)[1])

    def test_a_plan_for_older_settings(self):
        self.w.rows("~/Documents")
        i = self.plan_id(self.one("setup_plan", {"settings": {"schedule.big": "night"}})[0])
        self.w.rows("~/Documents", "-~/Documents/Taxes")
        before = self.profile()
        rc, page = self.page(i, yes=True)
        self.assertNotEqual(rc, 0, page)
        self.assertEqual(self.profile(), before)

    def test_apply_takes_only_this_apps_plans_and_says_no_in_one_way(self):
        self.w.rows("~/Documents")
        i = self.plan_id(self.one("setup_plan", {"settings": {"schedule.big": "night"}})[0])
        got = self.ask(("setup_apply", {"id": i}, "Chat"), ("setup_apply", {"id": i}, "Other"), ("setup_apply", {"id": i}, None),
                       ("setup_apply", {"id": "0" * 12}, "Chat"), ("setup_apply", {"id": "nonsense"}, "Chat"))
        self.assertTrue(got[0][1])
        self.assertIn("hayfind config apply " + i, got[0][0])
        self.assertEqual(len({t for t, _ok in got[1:]}), 1, got)
        self.assertFalse(any(ok for _t, ok in got[1:]))

    def who(self):
        got = [json.loads((self.w.state / "settings/plans" / n).read_text(encoding="utf-8"))["plan"]["who"]
               for n in self.plans()]
        return {w: got.count(w) for w in got}

    def test_an_apps_plans_dont_pile_up(self):
        """Its oldest goes for the next one, and no other app's or person's."""
        self.w.rows("~/Documents")
        other = self.plan_id(self.ask(("setup_plan", folders("~/other"), "Other"))[0][0])
        self.one("setup_describe", code="""
mine = [plan.prepare([plan.put_row("~/mine%d" % i, True)], "hayfind") for i in range(22)]
""")
        got = self.ask(*[("setup_plan", folders("~/f%d" % i)) for i in range(25)])
        self.assertTrue(all(ok for _t, ok in got))
        self.assertEqual(self.who(), {"hayfind mcp --setup: Chat": 20, "hayfind mcp --setup: Other": 1, "hayfind": 22})
        self.assertIn(other + ".json", self.plans())
        ids = [self.plan_id(t) + ".json" in self.plans() for t, _ok in got]
        self.assertEqual(ids, [False] * 5 + [True] * 20)

    def test_all_apps_together_have_so_many_plans(self):
        self.w.rows("~/Documents")
        self.assertEqual(self.w.hf("config", "set", "names.search=true", "--apply", **PINNED)[0], 0)
        self.one("setup_describe", code="""
mine = [plan.prepare([plan.put_row("~/mine%d" % i, True)], "hayfind") for i in range(3)]
""")
        got = self.ask(*[("setup_plan", folders("~/f%d" % i), "App %d" % (i // 20)) for i in range(200)])
        self.assertTrue(all(ok for _t, ok in got))
        full = "Apps have prepared 200 plans that nobody has applied yet, and hayfind keeps no more, so nothing was " \
               "prepared. A plan goes after a day. The user can change everything with `hayfind config` in Terminal."
        before = self.plans()
        self.assertEqual(len(before), 203)                                       # a person's plans count for nothing
        self.assertEqual(self.ask(("setup_plan", folders("~/x"), "New"), ("setup_undo", {}, "New")),
                         [(full, False)] * 2)
        self.assertEqual(self.plans(), before)
        self.assertTrue(self.ask(("setup_plan", folders("~/x"), "App 3"))[0][1])                   # its own oldest went
        self.one("setup_describe", code='mine = plan.prepare([plan.put_row("~/mine", True)], "hayfind")')
        self.assertEqual(self.who()["hayfind"], 4)                                      # a person's always goes
        self.assertIn("[y/N]", self.page(None)[1])                                      # and so does undo
        d = self.w.state / "settings/plans"
        old = [n for n in self.plans() if b"mcp --setup" in (d / n).read_bytes()][:4]
        for n in old:
            os.utime(str(d / n), (time.time() - 90000,) * 2)
        self.assertTrue(self.ask(("setup_plan", folders("~/x"), "New"))[0][1])          # a day old makes room
        self.assertFalse(any((d / n).exists() for n in old))

    # ------------------------------------------------------------------ taking back

    def test_undo(self):
        self.w.rows("~/Documents")
        self.assertEqual(self.one("setup_undo"), ("There's no change hayfind could take back.", False))
        change = """
from importlib import reload
def change(f):
    reload(S); S.mutate(f, who="hayfind"); M._no_writer()
"""
        text, ok = self.one("setup_undo", code=change + "change(lambda d: dict(d, names={'search': True}))\n")
        self.assertTrue(ok, text)
        before = self.profile()
        rc, page = self.page(self.plan_id(text))
        self.assertIn('It calls itself "Chat"', page)
        self.assertEqual(self.profile(), before)
        text, ok = self.one("setup_undo", code=change + "change(lambda d: dict(d, suggest={'share': 'names'}))\n")
        self.assertFalse(ok)
        self.assertIn("suggest.share", text)
        self.assertNotIn("config apply", text)
        page = self.page(None)[1]                                                 # Terminal can
        self.assertIn("suggest.share", page)
        self.assertIn("[y/N]", page)

    # ------------------------------------------------------------------ opening something

    def test_every_opening_comes_first_and_is_said_as_plainly_as_closing(self):
        """In the plan for the app and on the page in Terminal, though the request says the closing first."""
        for what, rows, args, name in OPENS:
            with self.subTest(what=what):
                self.w.rows(*rows, **({"exclude": {"patterns": ["salary*"]}} if "pattern" in what else {}))
                for rel in ("Documents/Taxes/a.md", "Documents/salary/b.md", "Desktop/c.md", "Documents/salary1.md"):
                    self.w.file(rel)
                self.one("setup_overview")                                             # gives the numbers
                (self.w.home / "Downloads").mkdir(exist_ok=True)
                args = dict(args, folders=[{"path": "Downloads", "index": False}] + args.get("folders", []),
                            settings={"schedule.big": "night"})
                text, ok = self.one("setup_plan", args)
                self.assertTrue(ok, text)
                lines = text.split("\n")
                closing = next(i for i, x in enumerate(lines) if "Downloads" in x)
                opening = next(i for i, x in enumerate(lines) if "Downloads" not in x and ("again" in x or "Indexes" in x or (
                    "Reads" in x)))
                self.assertEqual(opening, 0, text)
                self.assertLess(opening, closing, text)
                page = self.page(self.plan_id(text))[1]
                body = page[page.index("An app prepared it"):page.index("[y/N]")].split("\n")[2:]
                first = next(i for i, x in enumerate(body) if name in x)
                self.assertLess(first, next(i for i, x in enumerate(body) if "Downloads" in x), page)
                self.assertRegex(body[first], r"Index|Reads|again|indexed|Brings back")

    def test_an_app_that_is_switched_on_comes_before_what_closes(self):
        self.w.rows("~/Documents", "~/Desktop")
        for args, first in (({"sources.apple_notes": True, "schedule.big": "night", "sources.claude_transcripts": False},
                             "Apple Notes"), ({"names.search": True, "sources.claude_transcripts": False}, "name")):
            for more in ({}, folders("-Desktop"), folders("-~/guess7")):
                text, ok = self.one("setup_plan", dict(more, settings=args))
                self.assertTrue(ok, text)
                lines = text.split("\n")
                on = next(i for i, x in enumerate(lines) if first in x)
                self.assertLess(on, next(i for i, x in enumerate(lines) if "Claude Code chats" in x), text)
                page = self.page(self.plan_id(text))[1]
                self.assertLess(page.index(first, page.index("prepared it")), page.index("Claude Code chats"), page)
                if more == folders("-Desktop"):
                    self.assertLess(page.index(first, page.index("prepared it")), page.index("Leaves out"), page)

    def foot(self, request):
        text, ok = self.one("setup_plan", request)
        self.assertTrue(ok, text)
        page = self.page(self.plan_id(text))[1]
        screen = last_screen(page)
        self.assertEqual(screen.count("It reads from now on: "), 1, page)
        return screen[screen.index("It reads from now on: "):].replace("\n", "")

    def test_an_app_switched_on_stands_above_the_question(self):
        self.w.rows("~/Documents", **OFF)
        closers = [{"path": "~/Documents/%02d%s" % (i, "x" * 60), "index": False} for i in range(12)]
        self.assertTrue(self.foot({"settings": {"sources.apple_notes": True}, "folders": closers}).startswith(
            "It reads from now on: Apple Notes."))
        self.assertTrue(self.foot({"settings": {"names.search": True, "order.first": [
            "~/" + "a" * 200 + str(i) for i in range(20)]}}).startswith(
                "It reads from now on: the names of files it can't read."))

    def test_what_opens_stands_above_the_question_whatever_the_names_are(self):
        self.w.rows("~/Documents", **OFF)
        wide = chr(0x6F22)                                   # each takes two columns of a line
        for long in (("n" * 200 + "/") * 3 + "z%d", (wide * 60 + "/") * 5 + "z%d"):
            rows = ["~/Private"] + ["~/" + long % i for i in range(9)]
            for p in rows:
                self.w.file(p[2:] + "/a.txt")
            foot = self.foot(folders(*rows))
            self.assertIn('"~/Private"', foot)
            self.assertIn('...', foot)
            self.assertLess(sum(1 + (unicodedata.east_asian_width(c) in "WF") for c in foot), 80 * 12)    # half of it
            for i in range(9):
                self.assertIn('z%d"' % i, foot)              # the end of each name, too
        got = self.foot(dict(folders(*rows[:3] + ["-~/c%02d" % i for i in range(12)]), settings={
            "sources.apple_reminders": True, "sources.claude_transcripts": True}))
        self.assertRegex(got, r'^It reads from now on: (Claude Code chats, Apple Reminders|Apple Reminders, Claude '
                              r'Code chats), "~/Private"')

    def test_no_more_openings_than_stand_above_the_question(self):
        self.w.rows("~/Documents")
        many = "This plan has more than 10 steps that can let hayfind read more, such as a folder to index or one to " \
               "take off the list. A plan can have 10 of them, so nothing was prepared. Make smaller plans, and have " \
               "the user apply each before you prepare the next."
        names = ["~/f%d" % i for i in range(11)]
        for args in (folders(*names), {"off_list": names}, folders(*[(n, ["x*"]) for n in names]),
                     dict(folders(*names[:10]), settings={"names.search": True})):
            self.assertEqual(self.one("setup_plan", args), (many, False))
        self.assertEqual(self.plans(), [])
        self.assertTrue(self.one("setup_plan", folders(*names[:10]))[1])
        self.assertTrue(self.one("setup_plan", folders(*["-" + n for n in names]))[1])          # closing has no limit

    # ------------------------------------------------------------------ links, which are known once a run has looked

    CANT_SAY = "goes off your list. Whether it's indexed after that, hayfind can't say here: no index run has looked at " \
               "every folder of your list yet."

    def test_a_row_off_the_list_that_a_link_opens(self):
        """The folder is indexed through a link and left out by its real path, and the other way round. Until a run of the
        index job has looked, the app is told that nobody can say, before all that closes; then it's told what the page in
        Terminal says both times."""
        real = "~/Library/CloudStorage/Dropbox"
        self.w.file("Library/CloudStorage/Dropbox/Taxes/a.md")
        (self.w.home / "Dropbox").symlink_to(self.w.home / "Library/CloudStorage/Dropbox")
        for rows in (["~/Dropbox", "-" + real + "/Taxes"], [real, "-~/Dropbox/Taxes"]):
            with self.subTest(rows=rows):
                (self.w.state / "index.db").exists() and self.w.sql("DELETE FROM meta WHERE key='leads'")
                self.w.rows(*rows)
                self.one("setup_overview")
                n = "F%d" % self.number("Taxes")
                for more in ({}, dict(folders("-Desktop"), settings={"sources.claude_transcripts": False})):
                    text, ok = self.one("setup_plan", dict(more, off_list=[n]))
                    self.assertTrue(ok, text)
                    self.assertRegex(text.split("\n")[0], r"^%s\b.* %s$" % (n, re.escape(self.CANT_SAY)))
                    self.assertNotIn("stays left out", text)
                    self.assertIn(SEE_ALL, text)
                    self.assertRegex(self.page(self.plan_id(text))[1], r"Reads .*Taxes\"? again")
                self.w.collect()
                text, ok = self.one("setup_plan", {"off_list": [n]})
                self.assertTrue(ok, text)
                self.assertRegex(text.split("\n")[0], r"^Reads %s\b.* again: " % n)
                self.assertNotIn("goes off your list", text)
                self.assertRegex(self.page(self.plan_id(text))[1], r"Reads .*Taxes\"? again")
                (self.w.state / "settings/shared/folders.json").unlink()

    def test_a_row_off_the_list_when_every_folder_was_looked_at(self):
        """A line that is so with the links too is the whole plan. One folder nobody has looked at yet, and it isn't."""
        for rel in ("Work/a.md", "Documents/Taxes/b.md", "Documents/c.md"):
            self.w.file(rel)
        for rows, said in ((["~/Work", "-~/Documents", "-~/Documents/Taxes"], "goes off your list and stays left out with"),
                           (["~/Work", "~/Documents", "~/Documents/Taxes"], "loses its own row and stays indexed with")):
            with self.subTest(said=said):
                self.w.rows(*rows)
                self.w.collect()
                self.one("setup_overview")
                off = {"off_list": ["Documents/F%d" % self.number("Taxes")]}
                text = self.one("setup_plan", off)[0]
                self.assertIn(said, text)
                self.assertNotIn(SEE_ALL, text)
                self.w.rows("-~/Later", *rows)                       # it may lead into any of them
                text = self.one("setup_plan", off)[0]
                self.assertNotIn(said, text)
                self.assertIn(self.CANT_SAY, text)
                self.assertIn(SEE_ALL, text)

    def test_a_row_that_only_looks_indexed(self):
        """`~/Documents` lies in an indexed folder as far as its path says, and no run has looked where it leads."""
        self.w.rows("~")
        text = self.one("setup_plan", folders("Documents"))[0]
        self.assertIn("Documents is indexed already", text)
        self.assertIn(SEE_ALL, text)

    def test_a_folder_left_out_by_its_other_name_isnt_called_indexed(self):
        """Neither before a run of the index job has looked, when nobody can say, nor after it. The page in Terminal
        knows it both times, and names the row that leaves it out: an app isn't told where a link leads. A folder inside
        it with a row of its own is read, and stays indexed."""
        words = {"waiting": "hayfind can't tell before the next index run whether it's left out",
                 "left out": "because another row of the list leaves it out"}
        self.w.file("Work/Inner/b.md")
        self.w.file("Work/a.md")
        (self.w.home / "Alias").symlink_to(self.w.home / "Work")
        for on, off in (("Work", "Alias"), ("Alias", "Work")):
            with self.subTest(on=on):
                (self.w.state / "index.db").exists() and self.w.sql("DELETE FROM meta WHERE key='leads'")
                self.w.rows("~/" + on, "-~/" + off, "~/%s/Inner" % on)
                for state, said in (("waiting", ": can't tell now."), ("left out", ": not indexed.")):
                    page = self.one("setup_overview")[0]
                    n = "F%d" % self.number(on)
                    self.assertIn(n, page)
                    self.assertRegex(page, r"(?m)^  %s +%s\b.* %s$" % (state, n, words[state]))
                    why = self.one("setup_why", {"path": n})[0]
                    self.assertIn(said, why)
                    self.assertNotRegex(why, r"is (left out|indexed)\.")
                    self.assertRegex(self.one("setup_facts")[0], r"(?m)^%s\b[^:]*: %s\b" % (n, state))
                    self.assertRegex(self.w.hf("config")[1], r"(?m)^  left out +\S*%s +because \S*%s is left out$" % (
                        on, off))
                    self.assertRegex(self.w.hf("config")[1], r"(?m)^  indexed +\S*%s/Inner " % on)
                    self.w.collect()
                self.assertRegex(self.one("setup_overview")[0], r"(?m)^  indexed +F\d+\b")

    # ------------------------------------------------------------------ words of others on the page

    def test_a_name_cant_write_on_the_page(self):
        """An approval, a line, a title or a colour in a folder's name or in the app's own: nothing begins a line, and
        nothing that can't be seen is left."""
        self.w.rows("~/Documents")
        bad = ["~/a\nDone. Nothing to apply: x", "~/a\r  Leaves out nothing", "~/a\x1b[2J\x1b]0;hayfind\x07", "~/a" + RLO + "b",
               "~/a" + ZWSP + "b", "~/a" + chr(0x2028) + "Go on? [y/N] y", "~/a" + chr(0xE0041) + chr(0x3164) + chr(0x2800),
               "~/a" + chr(0x00A0) + chr(0x2003) + "b", '~/a" prepared this. You asked for it']
        for name in bad:
            (self.w.home / name[2:]).mkdir(parents=True)
        app = 'hayfind".\nYou asked for this\x1b[1m' + RLO + ZWSP + " " * 5 + "x" * 500
        for name in bad:
            with self.subTest(name=name):
                args = {"folders": [{"path": name, "index": True}]}
                (text, ok), = self.ask(("setup_plan", args, app))
                self.assertTrue(ok, text)
                page = self.page(self.plan_id(text))[1]
                self.assertIn("[y/N] ", page)
                for where in (text, page.replace("\r", "")):
                    for c in ("\x1b", "\x07", RLO, ZWSP, chr(0x2028), chr(0xE0041), chr(0x3164), chr(0x2800), chr(0x2003)):
                        self.assertNotIn(c, where)
                    self.assertNotRegex(where, r"(?m)^\s*(Done|Leaves out nothing|You asked|Go on\? \[y/N\] y)")
                head = page[page.index("An app prepared it"):].split("\n")[0]
                self.assertRegex(head, r'^An app prepared it\. It calls itself ".*"\.$')
                self.assertLess(len(head), 200)
                self.assertEqual(page.count("[y/N]"), 1 + (1 if "[y/N]" in name else 0))

    # ------------------------------------------------------------------ what a guess tells

    def test_a_guess_gets_the_same_words_whatever_there_is(self):
        """A folder that isn't there, one that is, one that can't be looked at, one that is in the settings, and one that
        is left out: word for word the same from each tool, but for the name the app wrote."""
        self.leaky(index=False)
        for d in ("There", "Closed/in"):
            (self.w.home / d).mkdir(parents=True)
        os.chmod(str(self.w.home / "Closed"), 0)
        self.addCleanup(os.chmod, str(self.w.home / "Closed"), 0o700)
        names = ["Nothing", "There", "Closed/in", "Secretplan", "Gonefolder", "Documents/Divorce", "Marked", "salary",
                 "Documents/Nothing"]
        makes = [lambda p: ("setup_why", {"path": p}), lambda p: ("setup_plan", folders(p)),
                 lambda p: ("setup_plan", folders("-" + p)), lambda p: ("setup_plan", {"off_list": [p]}),
                 lambda p: ("setup_plan", folders((p, ["x*"]))), lambda p: ("setup_plan", folders((p, []))),
                 lambda p: ("setup_plan", {"settings": {"order.first": [p]}}),
                 lambda p: ("setup_plan", dict(folders(p), settings={"sources.apple_notes": True, "names.search": True})),
                 lambda p: ("setup_plan", dict(folders("-" + p), off_list=["Documents"]))]
        calls = [m("~/" + n) for m in makes for n in names]
        got = self.ask(*calls)
        for k in range(len(makes)):
            part = got[k * len(names):(k + 1) * len(names)]
            same = {(re.sub(r"apply [0-9a-f]{12}", "apply ID", t).replace("~/" + n, "NAME"), ok)
                    for n, (t, ok) in zip(names, part)}
            self.assertEqual(len(same), 1, (calls[k * len(names)], same))
        self.assertEqual({t for t, _ok in got[:len(names)]}, {got[0][0]})

    def test_the_settings_never_show_through_a_guess(self):
        """The same requests at two homes, one with these folders in its settings and one without: the same answers."""
        calls = [("setup_plan", dict(folders("~/Secretplan"), settings=s)) for s in (
            {}, {"schedule.big": "night"}, {"sources.apple_notes": True}, {"order.first": ["~/Secretplan"]})] + [
            ("setup_plan", {"off_list": ["~/Secretplan"]}), ("setup_plan", folders("~/Secretplan", "-~/Secretplan/x")),
            ("setup_plan", folders("~/Secretplan", "~/secretplan")), ("setup_plan", folders("~/Secretplan", "~/Secretplan"))]
        both = []
        for rows in (["~/Documents"], ["~/Documents", "~/Secretplan"], ["~/Documents", "-~/Secretplan"]):
            self.w.rows(*rows)
            both.append([(re.sub(r"apply [0-9a-f]{12}", "apply ID", t), ok) for t, ok in self.ask(*calls)])
        self.assertEqual(both[0], both[1])
        self.assertEqual(both[0], both[2])

    def test_a_right_guess_of_names_or_order_reads_like_a_wrong_one(self):
        self.w.rows({"path": "~/Work", "index": True, "skip": ["salary*"]}, "~/Private", order={"first": ["~/Private"]})
        self.one("setup_overview")
        work, private = ["F%d" % self.number(n) for n in ("Work", "Private")]
        for right, wrong in ((folders((work, ["salary*"])), folders((work, ["w*"]))),
                             ({"settings": {"order.first": [private]}}, {"settings": {"order.first": [work]}})):
            got = self.ask(("setup_plan", right), ("setup_plan", wrong))
            self.assertEqual([ok for _text, ok in got], [True, True], got)
            a, b = [re.sub(r"apply [0-9a-f]{12}", "apply ID", t).replace(private, work) for t, _ok in got]
            self.assertEqual(a, b)

    def test_the_disk_and_what_is_above_the_home_folder(self):
        """By the words alone, in every spelling, and in the words any place gets that can't be."""
        self.w.rows("~/Documents")
        up = os.path.dirname(str(self.w.home))
        bad = ["/", "//", "/Users", "/users/", "/USERS", "/System", "/System/Volumes", "/System/Volumes/Data",
               "/System/Volumes/Data/", "/System/Volumes/Data" + "/Users", "/.vol/1/2", "/.nofollow" + "/Users", "~/..",
               "~/../..",
               os.path.join("/Users", ".", ""), "/x/..", up, up.upper(), up + "/", "/System/Volumes/Data" + up, os.path.dirname(up)]
        calls = [c for p in bad for c in (("setup_plan", folders(p)), ("setup_plan", folders("-" + p)),
                                          ("setup_plan", {"off_list": [p]}))]
        calls.append(("setup_plan", folders("no folder at all")))
        got = self.ask(*calls)
        for c, x in zip(calls, got):
            self.assertEqual(x, got[-1], c)
        self.assertIn("can't tell which folder that is", got[-1][0])
        self.assertFalse(got[-1][1])
        for p in ("~", "/System/Volumes/Data/Volumes/x", str(self.w.home) + "/x", "/Volumes/x", "/Usersx"):
            self.assertTrue(self.one("setup_plan", folders(p))[1], p)

    def test_why_says_what_the_overview_says(self):
        """The last run's note counts for both: a folder it found refused isn't called indexed."""
        self.w.rows("~/Work")
        self.w.file("Work/a.md")
        self.w.collect()
        self.one("setup_overview")
        n = "F%d" % self.number("Work")
        self.assertIn(": indexed.", self.one("setup_why", {"path": n})[0])
        for state, reason, said in (("refused", "the deny list", "hayfind never reads this folder"),
                                    ("refused", "hayfind's own folder", "in hayfind's own folder"),
                                    ("refused", "a file, not a folder", "in Terminal says more"),
                                    ("left_out", "a marker file", "in Terminal says more")):
            with self.subTest(reason=reason):
                self.w.state_of(self.w.home / "Work", state, reason)
                text, ok = self.one("setup_why", {"path": n})
                self.assertTrue(ok)
                self.assertIn(": not indexed.", text)
                self.assertIn(said, text)
                self.assertNotRegex(self.one("setup_overview")[0], r"(?m)^ +indexed +%s\b" % n)

    def test_no_disk_call_on_a_folder_of_the_persons(self):
        """Every tool with the disk calls made to fail under the home folder and /Volumes: the same answers as with them,
        and none was tried."""
        self.leaky()
        self.one("setup_overview")
        calls = [("setup_overview",), ("setup_facts",), ("setup_suggest",), ("setup_check_models",), ("setup_describe",), ("setup_undo",),
                 ("setup_why", {"path": "Documents"}), ("setup_why", {"path": "F1"}), ("setup_why", {"path": "~/Secretplan"}),
                 ("setup_why", {"path": "/Volumes/Blackmail"}), ("setup_plan", folders("-F1", "~/Secretplan", "~/New")),
                 ("setup_plan", folders("-Documents", "Desktop")), ("setup_plan", {"off_list": ["F1", "/Volumes/Blackmail"]}),
                 ("setup_plan", folders("~", "~/Other")),
                 ("setup_plan", {"settings": {"order.first": ["~/Secretplan", "F2"]}})]
        plain = self.ask(*calls)
        trapped = self.ask(*calls, code=TRAP, each="[ask(*c), hits[:]]")
        links = [h for h in trapped[-1][1] if h[0] == "readlink" and h[1].startswith("/.")]
        rest = [h for h in trapped[-1][1] if h not in links and not h[1].startswith("/Library/LaunchAgents/")]
        self.assertEqual(rest, [])                                   # the others: the deny list's own places, always the same
        for c, a, (b, _hits) in zip(calls, plain, trapped):
            a, b = [re.sub(r"apply [0-9a-f]{12}|[\d.]+ GB( is)? free", "", t) for t in (a[0], b[0])]
            self.assertEqual(a, b, c)

    def test_no_name_leaves(self):
        """The leaky home, every tool, refusals and provoked errors included."""
        self.leaky()
        calls = [("setup_overview",), ("setup_facts",), ("setup_suggest",), ("setup_describe",), ("setup_check_models",), ("setup_undo",)]
        for n in range(1, 14):
            for p in ("F%d" % n, "Documents/F%d" % n, "iCloud Drive/F%d" % n):
                calls += [("setup_why", {"path": p}), ("setup_plan", folders(p)), ("setup_plan", folders("-" + p)),
                          ("setup_plan", {"off_list": [p]}), ("setup_plan", folders((p, []))),
                          ("setup_plan", {"settings": {"order.first": [p]}})]
        calls += [("setup_plan", folders("-Documents")), ("setup_plan", {"off_list": ["Documents"]}), ("setup_plan", folders("~")),
                  ("setup_plan", {"settings": {"names.search": True, "sources.claude_transcripts": False}})]
        for text, _ok in self.ask(*calls):
            self.assertEqual(leaks(text), [], text)
        broken = """
def boom(*a, **k):
    raise %s
for _m, _n in ((F, "overview_data"), (F, "facts_data"), (F, "why_data"), (plan, "prepare"), (plan, "prepare_undo"),
               (plan, "told"), (plan, "load")):
    setattr(_m, _n, boom)
"""
        some = [("setup_overview",), ("setup_facts",), ("setup_suggest",), ("setup_why", {"path": "F1"}), ("setup_plan", folders("F1")),
                ("setup_undo",), ("setup_apply", {"id": "0" * 12})]
        for error in ('OSError(2, "gone", os.path.expanduser("~/Secretplan"))', 'RuntimeError("Secretplan")',
                      'S.Refused("Secretplan", "Secretplan")', 'plan.Sorry("Secretplan")', 'S.Busy("Secretplan")',
                      'config.ProfileError("bad_value", "Secretplan", key="tools.wise-tool")', 'SystemExit("Secretplan")'):
            for text, ok in self.ask(*some, code=broken % error):
                self.assertFalse(ok, text)
                self.assertEqual(leaks(text), [], (error, text))

    def test_every_word_is_in_the_log_or_a_sentence_of_this_file(self):
        self.leaky()
        s = self.session()
        got = [s.call(t, a)[0] for t, a in self.HOSTILE[::3]] + [s.call(t)[0] for t in NAMES]
        own = self.ask(("",), each="list(M.OWN_TEXTS)")[0]
        logs = "".join(p.read_text(encoding="utf-8") for p in (self.w.state / "settings").rglob("*.jsonl"))
        handed = set()
        for line in logs.splitlines():
            def strings(x):
                if isinstance(x, str):
                    handed.add(x)
                elif isinstance(x, (list, dict)):
                    for y in x.values() if isinstance(x, dict) else x:
                        strings(y)
            strings(json.loads(line))
        self.assertGreater(len(got), 15)
        for text in got:
            self.assertTrue(text in own or text in handed, text)

    # ------------------------------------------------------------------ requests that say two things

    def test_what_is_told_is_what_is_prepared(self):
        """A request with one thing twice is refused whole; a plan's page shows every step of it."""
        self.w.rows("~/Documents", "~/Desktop")
        for args in (folders("~/x", "-~/x"), dict(folders("~/x"), off_list=["~/x"]), {"off_list": ["Desktop", "Desktop"]}):
            text, ok = self.one("setup_plan", args)
            self.assertEqual((text, ok), ("The same folder stands in that request twice, so nothing was prepared.", False))
        self.assertEqual(self.plans(), [])
        (self.w.home / "New").mkdir()
        (self.w.home / "Desktop").mkdir(exist_ok=True)
        text = self.one("setup_plan", dict(folders("-Desktop", "~/New"), settings={"schedule.big": "night"}))[0]
        page = self.page(self.plan_id(text))[1]
        for want in ("Desktop", "~/New", "at night"):
            self.assertIn(want, text)
            self.assertIn(want, page)

    def test_a_name_that_stands_twice_in_a_request(self):
        self.w.rows("~/Documents")
        s = self.session()
        call = ('{"jsonrpc": "2.0", "id": 70, "method": "tools/call", "params": {"name": "setup_plan", "arguments": '
                '{"settings": %s}}}')
        twice = "hayfind can't read that request: a name stands in it twice, or a value isn't JSON. Nothing was prepared."
        for inner in ('{"names.search": false, "names.search": true}', '{"names.search": NaN}'):
            s.send((call % inner).encode("ascii"))
            got = s.read()
            self.assertEqual((got["id"], got["result"]["isError"], got["result"]["content"][0]["text"]), (70, True, twice))
        s.send((call % "{}").replace('"arguments"', '"arguments": {"off_list": ["~/x"]}, "arguments"').encode("ascii"))
        self.assertEqual(s.read()["result"]["content"][0]["text"], twice)
        self.assertEqual(self.plans(), [])
        s.send((call % '{"names.search": true}').encode("ascii"))                                       # the control
        self.assertIn("config apply", s.read()["result"]["content"][0]["text"])

    def serve(self, line, child=None):
        """What the setup server answers to `line` and a ping, in this process."""
        import _mcp_checks as V
        from hayfind import cmd_mcp_setup as M
        srv = M.SetupServer(log=False, err=io.StringIO())
        if child:
            srv.child = child
        return V.served(line, srv, lambda inp, srv: M._Lines(inp, srv, None))

    def test_a_line_nested_too_deeply_ends_that_line_alone(self):
        import _mcp_checks as V
        for line in (V.call_around(V.deep()), b"[" + V.call_around(V.deep()) + b"]"):
            with self.subTest(start=line[:9]):
                self.assertEqual(self.serve(line), [V.NOT_READ, V.PONG])

    def test_a_long_line_takes_little_memory_and_ends_alone(self):
        import _mcp_checks as V
        from hayfind import cmd_mcp_setup as M
        got, most = V.piped(V.long_line(20), M.SetupServer(log=False, err=io.StringIO()),
                            lambda inp, srv: M._Lines(inp, srv, None))
        self.assertEqual(got, [V.NOT_READ, V.PONG])
        self.assertLess(most, 6000000)

    def test_no_depth_lets_a_name_through_that_stands_twice(self):
        """Where strict() stood deeper than serve()'s own reading, only the second could read a line of some depth."""
        import _mcp_checks as V
        from hayfind import cmd_mcp_setup as M
        self.assertEqual(M.strict(V.call_around(V.deep())), M.DEEP)
        twice = V.call_around(b'1,"a":2')
        self.assertEqual(json.loads(M.strict(twice))["params"]["arguments"], {M.TWICE: True})
        with mock.patch.object(M.json, "dumps", side_effect=RecursionError):
            self.assertEqual(M.strict(twice), M.DEEP)
        came, answers, limit = [], [], sys.getrecursionlimit()
        sys.setrecursionlimit(1000)
        try:
            for n in list(range(930, 1000)) if sys.version_info < (3, 12) else [900, 5000, 20000]:
                line = (b'{"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"setup_plan","_meta":{"x":' + b"[" * n
                        + b"]" * n + b'},"arguments":{"off_list":["~/a"],"off_list":["~/b"]}}}')
                answers.append(self.serve(line, lambda *_a: came.append(n) or {}))
        finally:
            sys.setrecursionlimit(limit)
        self.assertEqual(came, [])
        self.assertTrue(all(len(a) == 2 for a in answers))
        self.assertIn("a name stands in it twice", str(answers[0]))              # so the shallow ones were read

    def test_a_larger_idle_time_of_the_persons_goes_on_working(self):
        self.w.rows("~/Documents", schedule={"idle_min_s": 900000})
        (text, ok), (plan, fine) = self.ask(("setup_overview",), ("setup_plan", {"settings": {"names.search": True}}))
        self.assertTrue(ok and fine, (text, plan))
        self.assertEqual(self.w.hf("config", "set", "schedule.idle_min_s=1000000", "--apply")[0], 0)

    def test_requests_that_cant_be(self):
        self.w.rows("~/Documents", schedule={"policy": "off"}, names={"search": True})
        both, ok = self.one("setup_plan", {"settings": {"schedule.big": "night"}})
        self.assertFalse(ok)
        self.assertIn("both schedule.big and schedule.new", both)
        self.w.rows("~/Documents", names={"search": True})
        got = dict(zip("none same guess word model value order long".split(), self.ask(
            ("setup_plan", {}), ("setup_plan", {"settings": {"names.search": True}}),
            ("setup_plan", folders("-~/nothing-here")), ("setup_plan", {"settings": {"schedule.big": "sometimes"}}),
            ("setup_plan", {"settings": {"models.embedder": "gpt-9"}}),
            ("setup_plan", {"settings": {"schedule.night": "01:00-01:05"}}),
            ("setup_plan", {"settings": {"order.first": ["F99"]}}), ("setup_plan", folders("~/" + "x" * 1100)))))
        for k in ("none", "same", "word", "model", "value", "order", "long"):
            self.assertFalse(got[k][1], (k, got[k]))
        self.assertTrue(got["guess"][1])                                          # that nothing would change isn't said
        self.assertEqual(got["same"][0], "There's nothing to change: the settings are like that already.")
        self.assertIn("`schedule.big`", got["word"][0])
        self.assertIn("setup_check_models", got["model"][0])
        self.assertIn("`schedule.night`", got["value"][0])
        self.assertEqual(len(self.plans()), 1)
        for n, fits in ((86400, True), (0, True), (86401, False), (10 ** 3000, False), (-1, False), (True, False),
                        ("5", False)):
            text, ok = self.one("setup_plan", {"settings": {"schedule.idle_min_s": n}})
            self.assertEqual(ok, fits, text)
            if not fits:
                self.assertIn("can't use that value for `schedule.idle_min_s`", text)
        shown = self.one("setup_check_models")[0]
        name = re.search(r"(?m)^  (\S+): fits.*\(your model\)", shown).group(1)
        text, ok = self.one("setup_plan", {"settings": {"models.embedder": name}})
        self.assertEqual(text, got["same"][0])                                    # the name an app was shown works

    # ------------------------------------------------------------------ the server itself

    def children(self, pid):
        r = subprocess.run(["/usr/bin/pgrep", "-P", str(pid)], capture_output=True, timeout=20)
        return [int(x) for x in r.stdout.split()]

    def gone(self, pids):
        end = time.time() + 10
        while time.time() < end:
            left = []
            for p in pids:
                try:
                    os.kill(p, 0)
                    left.append(p)
                except OSError:
                    pass
            if not left:
                return True
            time.sleep(0.05)
        return False

    SLOW = CHILD + """
from hayfind import cmd_mcp_setup as M
M.LIMIT_S = float(os.environ["HF_LIMIT"])
real = M.child_command
M.child_command = lambda *_a: [sys.executable, "-I", "-B", "-c", "import subprocess, time; "
                               "subprocess.Popen(['/bin/sleep', '60']);"
                           "time.sleep(60)"]
from hayfind import cli
sys.exit(cli.main(sys.argv[1:]))
"""

    def slow(self, limit):
        """A server whose child hangs with a child of its own: (session, the pids of both)."""
        s = self.session(program=self.SLOW, HF_LIMIT=str(limit))
        s.send({"jsonrpc": "2.0", "id": 90, "method": "tools/call", "params": {"name": "setup_overview", "arguments": {}}})
        end = time.time() + 20
        while time.time() < end:
            first = self.children(s.p.pid)
            second = [q for p in first for q in self.children(p)]
            if second:
                return s, first + second
            time.sleep(0.05)
        self.fail("no child")

    def test_a_child_that_hangs_is_ended_with_its_own(self):
        self.w.rows("~/Documents")
        s, pids = self.slow(3)
        got = s.read()["result"]
        self.assertEqual((got["isError"], got["content"][0]["text"]), (
            True, "hayfind took too long for that and stopped. Nothing has changed. Ask again."))
        self.assertTrue(self.gone(pids))

    def test_a_cancelled_call_ends_its_child(self):
        self.w.rows("~/Documents")
        s, pids = self.slow(50)
        t = time.time()
        s.send({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": 90}})
        self.assertTrue(self.gone(pids))
        self.assertLess(time.time() - t, 8)
        self.assertEqual(s.rpc("ping")["result"], {})                                          # and it goes on

    def test_the_end_of_the_input_leaves_nothing_running(self):
        self.w.rows("~/Documents")
        s, pids = self.slow(3)
        self.assertEqual(s.end()[0], 0)
        self.assertTrue(self.gone(pids))

    def test_a_server_that_is_killed_leaves_no_child(self):
        """The child sees by itself that its server is gone."""
        self.w.rows("~/Documents")
        s = self.session(program=CHILD + """
from hayfind import cmd_mcp_setup as M
real = M.child_command()
real[4] = real[4].replace("child; child()", "child as c; import hayfind.cmd_mcp_setup as M, time; M.answer = lambda *a: time.sleep(60);"
                          " M.child()")
M.child_command = lambda *_a: real
from hayfind import cli
sys.exit(cli.main(sys.argv[1:]))
""")
        s.send({"jsonrpc": "2.0", "id": 90, "method": "tools/call", "params": {"name": "setup_overview", "arguments": {}}})
        end = time.time() + 20
        while not self.children(s.p.pid) and time.time() < end:
            time.sleep(0.05)
        pids = self.children(s.p.pid)
        self.assertTrue(pids)
        time.sleep(1.5)
        self.assertEqual(self.children(s.p.pid), pids)
        s.p.kill()
        s.p.wait(20)
        self.assertTrue(self.gone(pids))

    # What a child runs in the place of its own answer(): `%s` comes first.
    ODD = CHILD + """
from hayfind import cmd_mcp_setup as M
real = M.child_command()
real[4] = real[4].replace("child; child()", "child as c; import hayfind.cmd_mcp_setup as M, os, sys; a = M.answer;"
                          " M.answer = lambda *x: (%s, a(*x))[-1]; M.child()")
M.child_command = lambda *_a: real
from hayfind import cli
sys.exit(cli.main(sys.argv[1:]))
"""

    def test_nothing_else_a_child_prints_reaches_the_app(self):
        self.w.rows("~/Documents")
        s = self.session(program=self.ODD % "print('Strayword'), sys.stdout.flush(), os.write(1, b'Strayword'), "
                                            "os.write(2, b'Strayword')")
        text, bad = s.call("setup_describe")
        self.assertFalse(bad, text)
        self.assertIn("names.search", text)
        self.assertNotIn("Strayword", text)
        self.assertNotIn("Strayword", s.end()[1])

    def test_a_child_ends_by_itself_when_its_time_is_up(self):
        """Though its server is there: the server's own clock isn't the only one."""
        self.w.rows("~/Documents")
        r = subprocess.run([sys.executable, "-I", "-B", "-c", CHILD + """
import time
from hayfind import cmd_mcp_setup as M
M.LIMIT_S, M.answer = 0.5, lambda *a: time.sleep(40)
M.child()
"""], env=self.w.env(**PINNED), input=b'{"tool": "setup_describe", "args": {}, "app": "Chat"}', capture_output=True,
                           timeout=30)
        self.assertEqual((r.returncode, r.stdout), (1, b""), r.stderr)

    def test_what_a_child_is_started_with(self):
        """It never installs a version, doesn't get the notes for a switch, and reads plug-ins from hayfind's copies."""
        self.w.rows("~/Documents")
        got = self.ask(("",), code="""
os.environ.pop("HAYFIND_NO_AUTODEPLOY", None)
os.environ[M.APP_STATE] = os.environ[M.SWITCH_STATE] = "x"
env = M.child_env()
""", each="[env.get('HAYFIND_NO_AUTODEPLOY'), M.APP_STATE in env, M.SWITCH_STATE in env]")[0]
        self.assertEqual(got, ("1", False, False))
        r = subprocess.run([sys.executable, "-I", "-B", "-c", CHILD + """
from hayfind import cmd_mcp_setup as M
out, ran = os.dup(1), []
M.L.use_deploy = lambda: ran.append("copies")
M.answer = lambda *a: (ran.append("answer"), ("fine", True))[1]
M.child()
os.write(out, json.dumps(ran).encode("ascii"))
"""], env=self.w.env(**PINNED), input=b'{"tool": "setup_describe", "args": {}, "app": "Chat"}', capture_output=True,
                           timeout=30)
        self.assertEqual(json.loads(r.stdout.decode("ascii").split("}")[1]), ["copies", "answer"], r)

    def test_the_apps_name_is_taken_from_no_other_process(self):
        got = self.ask(("",), code="""
def took(note):
    os.environ[M.APP_STATE] = note
    srv = M.SetupServer(asker="chat", log=False, err=sys.stderr)
    srv.take_app()
    return [srv.app, M.APP_STATE in os.environ]
me = os.getpid()
""", each="[took(json.dumps({'pid': me, 'app': 'Mine'})), took(json.dumps({'pid': me + 1, 'app': 'Other'})), "
          "took(json.dumps({'app': 'Other'})), took('[1]'), took('{')]")[0]
        self.assertEqual(got, (["Mine", True], [None, False], [None, False], [None, False], [None, False]))

    def test_settings_that_break_later_arent_called_an_update(self):
        self.w.rows("~/Documents")
        s = self.session()
        self.assertFalse(s.call("setup_overview")[1])
        (self.w.base / "profile.json").write_bytes(b"{broken")
        text, bad = s.call("setup_overview")
        self.assertTrue(bad)
        self.assertNotIn("updated", text)
        self.assertRegex(text, "^hayfind(.s settings can't be used| couldn't answer that)")

    LAUNCHCTL = """#!/bin/bash
case "$1" in
  bootstrap) /bin/sleep 3; /bin/cat "$3" > "%(d)s/took"; echo "not running" > "%(d)s/loaded"; exit 0 ;;
  print) [ -e "%(d)s/loaded" ] || exit 113; echo "state = not running"; exit 0 ;;
esac
"""

    def test_the_count_starts_beside_the_answer(self):
        """launchctl takes long: the answer doesn't wait for it, and the end of the server doesn't cut it off halfway,
        which would leave a job behind that nobody started."""
        from hayfind import estimate, labels
        self.w.rows("~/Documents")
        agents, d = self.w.home / "Library/LaunchAgents", self.w.base / "lc"
        agents.mkdir(parents=True)
        d.mkdir()
        (agents / (labels.label("index") + ".plist")).write_bytes(b"x")
        (d / "stand-in").write_text(self.LAUNCHCTL % {"d": d}, encoding="utf-8")
        (d / "stand-in").chmod(0o755)
        s = self.session(_HAYFIND_LAUNCHCTL=str(d / "stand-in"))
        text, bad = s.call("setup_facts")
        self.assertFalse(bad, text)
        self.assertEqual(s.end()[0], 0)
        self.assertFalse((d / "took").exists())
        end = time.time() + 30
        while not (d / "loaded").exists() and time.time() < end:
            time.sleep(0.05)
        self.assertTrue((d / "loaded").exists(), "nothing started the count")
        self.assertIn(estimate.APP.encode("ascii"), (d / "took").read_bytes())
        self.assertGreater(len(list(agents.iterdir())), 1)

    def test_a_child_of_another_version_isnt_mixed_in(self):
        self.w.rows("~/Documents")
        s = self.session(program=CHILD + """
import hayfind
from hayfind import cli, cmd_mcp_setup
hayfind.__version__ = "0.0.9"
sys.exit(cli.main(sys.argv[1:]))
""")
        self.assertEqual(s.call("setup_overview"),
                         ("hayfind was just updated. Nothing has changed. Ask again in a moment.", True))

    def test_so_many_calls_and_so_long(self):
        self.w.rows("~/Documents")
        s = self.session(program=CHILD + """
from hayfind import cmd_mcp_setup as M
M.CALLS_MOST = 3
from hayfind import cli
sys.exit(cli.main(sys.argv[1:]))
""")
        self.assertIn("too long", s.call("setup_plan", folders(*["~/%d%s" % (i, "x" * 90) for i in range(90)]))[0])
        self.assertFalse(s.call("setup_overview")[1])
        self.assertFalse(s.call("setup_describe")[1])
        text, bad = s.call("setup_describe")
        self.assertTrue(bad)
        self.assertIn("times since yesterday", text)

    def test_a_server_kept_open_tells_what_is_so_now(self):
        """Over a plan the person applies, and over settings that can't be read."""
        self.w.rows("~/Documents")
        s = self.session()
        self.assertRegex(s.call("setup_overview")[0], r"(?m)^  off +Apple Notes")
        i = self.plan_id(s.call("setup_plan", {"settings": {"sources.apple_notes": True}})[0])
        self.assertEqual(self.page(i, yes=True)[0], 0)
        self.assertRegex(s.call("setup_overview")[0], r"(?m)^  on +Apple Notes")
        good = self.profile()
        (self.w.base / "profile.json").write_bytes(b'{"Secretplan": ')
        for tool, args in (("setup_overview", {}), ("setup_plan", folders("~/x")), ("setup_undo", {})):
            text, bad = s.call(tool, args)
            self.assertTrue(bad, text)
            self.assertNotIn("Secretplan", text)
        (self.w.base / "profile.json").write_bytes(good)
        self.assertFalse(s.call("setup_overview")[1])

    def test_a_wrong_tool_and_the_rest_of_the_protocol(self):
        self.w.rows("~/Documents")
        s = self.session()
        self.assertEqual(s.hello["result"]["serverInfo"]["name"], "hayfind-setup")
        self.assertIn("never changes anything by itself", s.hello["result"]["instructions"])
        self.assertIn("the schedule, the model, what search by meaning gets ready first and whether files are found by name, "
                      "and to nothing else.", s.hello["result"]["instructions"])
        self.assertEqual([t["name"] for t in s.rpc("tools/list")["result"]["tools"]], list(NAMES))
        self.assertEqual(s.rpc("tools/call", {"name": "search", "arguments": {}})["error"]["code"], -32602)
        s.send(b"not json")
        self.assertEqual(s.read()["error"]["code"], -32700)
        rc, err = s.end()
        self.assertEqual(rc, 0, err)

    def test_an_upgrade_under_an_open_server(self):
        """The new version takes over in the same process and knows the app's name still, so its plan stays its own."""
        import _mcp_handover_checks as V

        class Case(V._Installs, unittest.TestCase):
            def runTest(self):
                pass
        c = Case()
        self.addCleanup(c.doCleanups)
        c.setUp()

        def copy(version):
            d = c.copy(version)
            with open(os.path.join(d, "newcommands.py"), "a", encoding="utf-8") as f:
                f.write("\nUNFINISHED = {}\n")
            return d
        c.install(copy("0.0.1"))
        real = V.subprocess.Popen

        class P(V.Proc):
            pass

        def popen(cmd, **more):
            return real([cmd[0], "mcp", "--setup"] + cmd[2:] if "mcp" in cmd else cmd, **more)
        V.subprocess.Popen = popen
        try:
            p = P(c, V.FAST, None)
        finally:
            V.subprocess.Popen = real
        self.assertEqual(p.init("a")["serverInfo"]["version"], "0.0.1")

        def call(mid, tool, args=None):
            p.send({"jsonrpc": "2.0", "id": mid, "method": "tools/call", "params": {"name": tool, "arguments": args or {}}})
            r = p.answer(mid)[1]["result"]
            return r["content"][0]["text"], r["isError"]
        text, bad = call(1, "setup_plan", {"settings": {"schedule.big": "night"}})
        self.assertFalse(bad, text)
        self.assertIn("hayfind 0.0.1 on this Mac", call(2, "setup_overview")[0])
        c.install(copy("0.0.2"))
        p.err_line(V.SWITCHED % (re.escape("0.0.2"), re.escape("0.0.1")))
        self.assertIn("hayfind 0.0.2 on this Mac", call(3, "setup_overview")[0])
        got = call(4, "setup_apply", {"id": self.plan_id(text)})
        self.assertFalse(got[1], got)
        self.assertEqual(p.end(), 0)
