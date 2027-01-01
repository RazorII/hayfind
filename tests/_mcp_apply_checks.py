"""_mcp_apply_checks.py: `hayfind mcp connect osaurus --apply` against a stand-in, which test_s_mcp_apply
(/usr/bin/python3) and test_v_mcp_apply (the venv) both run, each on its own interpreter.

The stand-in is a program named osaurus in an invented Osaurus.app: it notes each call, answers as its how.json says and
writes the list of processes hayfind looks through. No test looks for the real command, app or processes: under fake
models the code goes only by the _HAYFIND_ variables set here.

  * one apply when the agent has its tools after it, two when it hasn't, and never two at the start; what each prints;
  * "connected" only when the one agent hayfind has exactly the three tools and, if the export names one, the model;
  * the command that was checked is the one that runs: links followed, inside Osaurus.app, from an absolute folder of
    PATH, and the same file at every start;
  * each way it can fail, with its sentence and exit 1: no command, an old version, exit 1 and 3 (nothing more is
    applied), no hayfind mcp, tools still missing, an answer that can't be read, a command that never ends;
  * another account's process, another app's hayfind and another program aren't the one it waits for;
  * a command that never ends gets SIGTERM and then SIGKILL, and what it has started gets neither; a signal that comes
    while the command starts, or a second one while hayfind tidies up, leaves neither the command nor the file behind;
  * a no, Enter and no terminal apply nothing: before the question hayfind only looks (config export, list);
  * without --model the agent keeps the model it has, and a new one gets the small one Osaurus runs itself; a model that
    isn't on the Mac is named before the question, with the line that downloads it, and never downloaded;
  * the document's file is this account's only and gone afterwards, after Ctrl-C, SIGTERM and SIGHUP too;
  * OSAURUS_API_KEY stays in the environment: no argument, file or line of hayfind's holds it;
  * a model in Ollama's cloud is refused by its name;
  * the asker goes into the profile only after it worked.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import json
import os
import plistlib
import shutil
import signal
import string
import subprocess
import sys
import tempfile
import time
from unittest import mock

from _harness import SRC                   # noqa: E402
import _mcp_checks as M                    # noqa: E402
import _mcp_connect_checks as K            # noqa: E402

from hayfind import cmd_mcp as MCP         # noqa: E402
from hayfind import setup as S             # noqa: E402

TOOLS = ["hayfind_search", "hayfind_read", "hayfind_link"]
OLLAMA = "Ollama/example:4b"
OWN = "mlx-community/Qwen3.5-4B-nvfp4"           # what --apply takes without --model
LARGER = "Example/Larger-Model-4M"               # another one in Osaurus itself
CLOUD = "cloud/example"                          # the provider Cloud's
KEY = "-".join(("invented", "key", string.digits))
CONNECTED = "connected: in Osaurus, the agent hayfind runs %s with hayfind's three tools\n"
PRIVACY = ("One step is left, in Osaurus: open Settings, Privacy & Security, Privacy Filter, Per-Provider, and switch "
           "the filter off for Ollama (docs/other-apps.md, step 13).\n")
WAITING = ("hayfind: Osaurus applied hayfind's settings; waiting for it to start hayfind mcp, then applying them once "
           "more so the agent gets its three tools\n")
ALSO = ("If Osaurus already has one of these under the same name, its settings are replaced.\n"
        "The server runs outside Osaurus's sandbox. Osaurus warns about that, and your yes here counts for its warning, "
        "too.\n")
CHANGES = ("This adds an MCP server and an agent to Osaurus, both named hayfind. The agent gets hayfind's three tools "
           "and no others.\n" + ALSO)
CHANGES_APP = """This changes Osaurus itself, not only hayfind's agent:
  - adds Ollama as a provider that waits up to 300 s for an answer
  - makes %s Osaurus's Core Model and Compaction Model, which read the chats of all your agents
And it adds an MCP server and an agent, both named hayfind. The agent gets hayfind's three tools and no others.
""" + ALSO
CHANGES_ROLES = """This changes Osaurus itself, not only hayfind's agent:
  - makes %s Osaurus's {ROLES} the chats of all your agents
And it adds an MCP server and an agent, both named hayfind. The agent runs %s in Osaurus itself, and gets hayfind's \
three tools and no others.
""" + ALSO
CHANGES_CORE = CHANGES_ROLES.replace("{ROLES}", "Core Model, which reads")
CHANGES_COMPACTION = CHANGES_ROLES.replace("{ROLES}", "Compaction Model, which reads")
CHANGES_ROLES = CHANGES_ROLES.replace("{ROLES}", "Core Model and Compaction Model, which read")
CHANGES_OWN = ("This adds an MCP server and an agent to Osaurus, both named hayfind. The agent runs %s in Osaurus itself, "
               "and gets hayfind's three tools and no others.\n" + ALSO)
KEPT = "hayfind: the agent hayfind in Osaurus already runs %s, and keeps it. --model chooses another.\n"
ONE = "osaurus: Applied 2 changes.\nosaurus: apply 1\n"
TWO = ONE + WAITING + "osaurus: Applied 2 changes.\nosaurus: apply 2\n"
AGAIN = "hayfind: Osaurus may have part of hayfind's settings by now. You can run the same line again.\n"

STAND_IN = r'''#!/usr/bin/python3 -IB
import json, os, signal, stat, sys, time
signal.signal(signal.SIGINT, signal.SIG_DFL)
here = os.path.dirname(os.path.realpath(__file__))
def at(name): return os.path.join(here, name)
with open(at("how.json")) as f: how = json.load(f)
try:
    with open(at("calls.json")) as f: calls = json.load(f)
except OSError: calls = []
args = sys.argv[1:]
call = {"args": args, "path": sys.argv[0], "pid": os.getpid(), "key": os.environ.get("OSAURUS_API_KEY"), "stdin": os.read(0, 10).decode()}
applies = sum("agents:" in c.get("document", "") for c in calls)
providers = how["providers"] + ["Ollama"] * os.path.exists(at("provider"))
window = False                                   # an apply that only adds the provider Ollama, which opens its window
if args[:2] == ["config", "apply"]:
    with open(args[2], encoding="utf-8") as f: call["document"] = f.read()
    window = "agents:" not in call["document"]
    applies += not window
    call["modes"] = [stat.S_IMODE(os.stat(p).st_mode) for p in (args[2], os.path.dirname(args[2]))]
with open(at("calls.new"), "w") as f: json.dump(calls + [call], f)
os.replace(at("calls.new"), at("calls.json"))
if how["allowed"] is not None and not os.path.exists(at("allowed")):
    words = "Osaurus needs to approve this command-line tool. "
    if not os.isatty(2) and how["allowed"] != "waits":
        sys.exit(words + "Run an osaurus command in Terminal once and click Allow in Osaurus.")
    print(words + "Click Allow in Osaurus on this Mac…", file=sys.stderr, flush=True)
    if how["allowed"] == "never": time.sleep(120)
    if how["allowed"] == "no": sys.exit("Osaurus did not approve the command-line tool.")
    time.sleep(0.5)
    open(at("allowed"), "w").close()
    print("Approved.", file=sys.stderr)
def ended(*_):
    open(at("ended"), "w").close()
    if how["term"] == "ends": os._exit(0)
if window:
    if how["window"] == "never": time.sleep(120)
    if how["window"] == "late": time.sleep(1)
    if how["window"] == "cancel":
        print("x providers/Ollama: cancelled")
        sys.exit(1)
    open(at("provider"), "w").close()
    print("providers/Ollama: done")
    sys.exit(0)
if args[:2] == ["config", "apply"]:
    model = call["document"].split("    model: ")[1].split("\n")[0].strip('"')
    if not (model.lower() in ["foundation"] + [x.lower() for x in how["models"]] or
            "/" in model and model.split("/")[0].lower() in [x.lower() for x in providers + ["Local"]]):
        sys.exit("Document is invalid: nothing was changed. No provider offers %s" % model)
    if how["term"]: signal.signal(signal.SIGTERM, ended)
    print(how["says"])
    sys.stdout.flush()
    print("apply %d" % applies, file=sys.stderr)
    with open(how["table"], "w") as f: json.dump(how["processes"], f)
    if how["hangs"]: time.sleep(120)
    code = how["exits"][applies - 1]
    if code < 0: os.kill(os.getpid(), -code)
    sys.exit(code)
if args == ["list"]:
    if how["list"] is None: sys.exit("Failed to fetch models")
    print("\n".join(["foundation"] + how["list"]))
    sys.exit(0)
if how["export"] is not None:
    print(how["export"])
    sys.exit(how["export_exit"])
enabled = how["tools"] if applies >= how["tools_after"] else []
ours = {"name": "hayfind", "tools": {"mode": "manual", "enabled": enabled}}
if enabled and how["servers"] is not None:
    ours["tools"]["enabled"], ours["mcp_servers"] = [], {"enabled": how["servers"]}
if how["model"] is not None: ours["model"] = how["model"]
if how["settings"] is not None: ours["generation_settings"] = how["settings"]
another = {"name": "another", "tools": {"enabled": ["x"]}, "mcp_servers": {"disabled": ["hayfind"], "enabled": []}}
print(json.dumps({"version": 1, "agents": [another, ours], "models": how["models"], "providers": [
    {"name": x, "provider": "ollama" if x == "Ollama" else "openai", "host": "localhost"} for x in providers + ["Local"]],
    "model_defaults": {"core_model": how["roles"][0], "compaction_model": how["roles"][1]}}))
'''
CHILD = r"""import signal, sys
sys.path.insert(0, %r)
for s in (signal.SIGTERM, signal.SIGHUP):
    signal.signal(s, signal.SIG_DFL)
signal.signal(signal.SIGINT, signal.default_int_handler)
sys.argv[0] = %r
from hayfind import cli, cmd_mcp, newcommands as N
N.UNFINISHED.clear()
cmd_mcp.APPLY_WAIT_S, cmd_mcp.APPLY_LOOK_S, cmd_mcp.APPLY_SETTLE_S, cmd_mcp.APPLY_QUIET_S = 30, 0.05, 0, 60
sys.exit(cli.main(["mcp", "connect", "osaurus"] + sys.argv[1:]))
"""


QUIET_S = MCP.APPLY_QUIET_S                      # before Base sets it, for a Mac under load


class Base(K.Base):
    def setUp(self):
        super(Base, self).setUp()
        self.app = self.dir / "Applications" / "Osaurus.app"
        self.bin = self.app / "Contents" / "Helpers"
        self.bin.mkdir(parents=True)
        self.osaurus = self.bin / "osaurus"
        self.osaurus.write_text(STAND_IN, encoding="utf-8")
        os.chmod(str(self.osaurus), 0o755)
        self.version("1.0.19")
        self.path = self.dir / "bin"
        self.path.mkdir()
        os.symlink(str(self.osaurus), str(self.path / "osaurus"))
        self.tmp = self.dir / "tmp"
        self.tmp.mkdir()
        self.table = self.dir / "processes.json"
        self.table.write_text("{}", encoding="utf-8")
        self.mine = {"41": ["python3.9", os.getuid(),
                            ["/usr/bin/python3", str(self.cmd), "mcp", "--asker", "osaurus"]]}
        self.how()
        env = {"HAYFIND_FAKE_MODELS": "1", "_HAYFIND_OSAURUS_PATH": str(self.path), "OSAURUS_API_KEY": KEY,
               "_HAYFIND_APPS_DIR": str(self.dir / "no-apps"), "_HAYFIND_PROCESSES": str(self.table),
               "TMPDIR": str(self.tmp)}
        for p in (mock.patch.dict(os.environ, env), mock.patch.object(tempfile, "tempdir", str(self.tmp)),
                  mock.patch.multiple(MCP, APPLY_WAIT_S=0.3, APPLY_LOOK_S=0.02, APPLY_SETTLE_S=0, APPLY_QUIET_S=60)):
            p.start()
            self.addCleanup(p.stop)

    def version(self, v):
        (self.app / "Contents" / "Info.plist").write_bytes(plistlib.dumps({"CFBundleShortVersionString": v}))

    def how(self, **more):
        """What the stand-in does from now on; without arguments it needs two applies and starts hayfind. `term`: it
        notes a SIGTERM in the file `ended` and "ends" or "stays". `servers`: the agent's MCP servers, which its export
        lists then instead of the tools' names. `allowed`: None when Osaurus has allowed the command before; otherwise it
        asks, in a terminal only, and the click is "yes", "no" or "never"; "waits" is a yes for which it waits without a
        terminal, too. `providers`: their names before the first apply; without Ollama it refuses a document with a model
        from there. `window`: what the person does in the window that adding Ollama alone opens, "save", "cancel" or
        "never", or "late": save after a second. `models`: the installed ones by their full ids; `list`: what `osaurus list` prints besides foundation,
        None when that fails; `roles`: the Core Model and the Compaction Model; `settings`: the agent's
        generation settings. Local is a provider's name, too."""
        d = {"says": "Applied 2 changes.", "exits": [0, 0], "hangs": False, "term": None, "tools": TOOLS,
             "servers": None, "tools_after": 2, "model": None, "export": None, "export_exit": 0, "table": str(self.table),
             "processes": self.mine, "allowed": None, "providers": ["Cloud", "Ollama"], "window": "save",
             "models": [OWN, LARGER], "list": [], "roles": [None, None], "settings": None}
        self.assertLessEqual(set(more), set(d))
        d.update(more)
        (self.bin / "how.json").write_text(json.dumps(d), encoding="utf-8")
        for p in (self.bin / "calls.json", self.bin / "ended", self.bin / "allowed", self.bin / "provider"):
            if p.exists():
                p.unlink()

    def calls(self):
        p = self.bin / "calls.json"
        return json.loads(p.read_text(encoding="utf-8")) if p.exists() else []

    def did(self):
        """Each call in a word: an apply of the provider alone is "provider"."""
        return ["provider" if "agents:" not in c.get("document", "agents:") else c["args"][-1] if len(c["args"]) == 1
                else c["args"][1] for c in self.calls()]

    def apply(self, *more, model="Local/m", yes=True):
        rc, out, err = self.connect("osaurus", *(("--model", model) if model is not None else ()), "--apply",
                                    *(("--yes",) if yes else ()), *more)
        self.assertEqual(os.listdir(str(self.tmp)), [])             # the document's file and its folder, each time
        self.assertNotIn(KEY, out.decode("utf-8") + err)
        return rc, out.decode("utf-8"), err

    def fails(self, line, did, said="", again=True, changes=CHANGES):
        rc, out, err = self.apply()
        self.assertEqual((rc, out), (1, changes))
        self.assertEqual(err, said + "hayfind: " + line + "\n" + {True: AGAIN, False: ""}.get(again, again))
        self.assertEqual(self.did(), did)


class ApplyChecks(Base):
    def test_one_apply(self):
        self.how(tools_after=1)
        self.assertEqual(self.apply(), (0, CHANGES + CONNECTED % "Local/m", ONE))
        self.assertEqual(self.did(), ["export", "apply", "export"])

    def test_two_applies(self):
        rc, out, err = self.apply(model=OLLAMA)
        self.assertEqual((rc, out), (0, CHANGES_APP % OLLAMA + CONNECTED % OLLAMA + PRIVACY))
        self.assertEqual(err, TWO)
        self.assertEqual(self.did(), ["export", "provider", "apply", "export", "apply", "export"])

    def test_what_osaurus_is_handed(self):
        r, w = os.pipe()                         # hayfind's own input, which isn't handed on
        os.write(w, b"typed\n")
        os.close(w)
        before = os.dup(0)
        os.dup2(r, 0)
        try:
            self.apply(model=OLLAMA)
        finally:
            os.dup2(before, 0)
            os.close(before)
            os.close(r)
        before, provider, first, look, second, _ = self.calls()
        path = first["args"][2]
        self.assertEqual(first["args"], ["config", "apply", path, "--yes"])
        self.assertEqual(second["args"], first["args"])
        self.assertEqual(look["args"], ["config", "export", "--format", "json"])
        self.assertEqual(before["args"], look["args"])
        self.assertTrue(path.endswith(".yaml"))
        self.assertFalse(os.path.exists(path))
        self.assertEqual(first["modes"], [0o600, 0o700])
        self.assertEqual(first["document"], MCP.osaurus_document(str(self.cmd), OLLAMA))
        self.assertEqual(second["document"], first["document"])
        self.assertEqual((provider["document"], provider["modes"]), (MCP.osaurus_provider(), [0o600, 0o700]))
        self.assertEqual([c["key"] for c in self.calls()], [KEY] * 6)                # handed on, and only there
        self.assertNotIn(KEY, json.dumps([[c["args"], c.get("document")] for c in self.calls()]))
        self.assertEqual({c["stdin"] for c in self.calls()}, {""})
        self.assertEqual({c["path"] for c in self.calls()}, {str(self.osaurus)})     # not the link on PATH

    def test_more_tools_than_ours_and_fewer_arent_connected(self):
        for tools in (TOOLS + ["another_tool"], TOOLS[:2], TOOLS[:2] + ["another_tool"]):
            with self.subTest(tools=tools):
                self.how(tools=tools)
                rc, out, _ = self.apply()
                self.assertEqual((rc, out), (1, CHANGES))
        self.how(tools=TOOLS[::-1])
        self.assertEqual(self.apply()[0], 0)

    def test_the_tools_listed_as_the_server(self):
        """How Osaurus exports an agent's tools a moment after they were set."""
        for servers, want in ((["hayfind"], 0), (["hayfind", "other"], 1), (["other"], 1), ([], 1)):
            with self.subTest(servers=servers):
                self.how(servers=servers)
                self.assertEqual(self.apply()[0], want)
                self.assertEqual(self.did(), ["export", "apply", "export", "apply", "export"])

    def test_the_model_that_was_asked_for(self):
        """By the export: another one isn't connected, in small letters it is, and none is no failure."""
        for model, want in (("Local/another", 1), (OLLAMA, 0), (OLLAMA.lower(), 0), (None, 0)):
            with self.subTest(model=model):
                self.how(model=model)
                self.assertEqual(self.apply(model=OLLAMA)[0], want)

    def test_osaurus_words_cant_steer_the_terminal(self):
        self.how(tools_after=1, says="\x1b[2Jgone\x07\n\nhayfind: connected\u2028hayfind: x")
        _, _, err = self.apply()
        self.assertIn("gone", err)
        self.assertNotIn("\x1b", err)
        self.assertNotIn("\x07", err)
        self.assertEqual([x for x in err.splitlines() if not x.startswith("osaurus: ")], [])      # nor pass as hayfind's

    def test_how_much_of_osaurus_words_is_read(self):
        self.how(tools_after=1, says=70000 * "y")
        self.assertEqual(self.apply()[::2], (0, "osaurus: " + 65536 * "y" + "\n"))
        self.assertEqual(MCP.APPLY_EXPORT, 8 * 1024 * 1024)
        self.how()
        with mock.patch.object(MCP, "APPLY_EXPORT", 60):
            rc, _, err = self.apply()
        self.assertEqual(rc, 1)
        self.assertIn("couldn't read back whether the agent has its three tools", err)

    def test_the_app_without_a_command_on_path(self):
        with mock.patch.dict(os.environ, {"_HAYFIND_OSAURUS_PATH": "", "_HAYFIND_APPS_DIR": str(self.app.parent)}):
            self.assertEqual(self.apply()[0], 0)
            macos = self.app / "Contents" / "MacOS"
            os.rename(str(self.bin), str(macos))
            self.bin, was = macos, self.bin
            self.how()
            self.assertEqual(self.apply()[0], 0)

    def test_only_absolute_folders_of_path(self):
        was = os.getcwd()
        self.addCleanup(os.chdir, was)
        os.chdir(str(self.path))
        os.symlink(str(self.path), str(self.path / "relative"))
        for path in ("relative", ".", "", ":relative:"):
            with self.subTest(path=path), mock.patch.dict(os.environ, {"_HAYFIND_OSAURUS_PATH": path}):
                rc, _, err = self.apply()
                self.assertEqual((rc, self.calls()), (1, []))
                self.assertIn("can't find the osaurus command", err)
        with mock.patch.dict(os.environ, {"_HAYFIND_OSAURUS_PATH": "relative:" + str(self.path)}):
            self.assertEqual(self.apply()[0], 0)

    def test_the_asker(self):
        M.owners_profile(self, self.dir, askers=("cli",))
        self.how(exits=[1])
        self.assertEqual(self.apply()[0], 1)
        self.assertEqual(self.askers(), ["cli"])                                     # not before it worked
        self.how()
        rc, _, err = self.apply()
        self.assertEqual((rc, err.count(M.ASKER_ADDED % ("osaurus", self.profile))), (0, 1))
        self.how()
        self.assertEqual(self.apply()[0], 0)
        self.assertEqual(self.askers(), ["cli", "osaurus"])
        self.profile.write_text("{", encoding="utf-8")
        self.how()
        rc, out, err = self.apply()
        self.assertEqual((rc, out), (0, CHANGES + CONNECTED % "Local/m"))
        self.assertIn("couldn't add osaurus to log.owner_askers", err)

    def test_where_it_looks_without_the_stand_ins(self):
        """The branch of a real Mac, with every look at that Mac replaced: PATH and the paths in the Applications
        folders, and hayfind's own list of processes."""
        table = [(41, "python3.9")]
        with mock.patch.object(S, "is_fake", lambda env: False), \
                mock.patch.object(S, "_user_processes", lambda: table), \
                mock.patch.object(S, "process_args", lambda pid: tuple(self.mine[str(pid)][1:])):
            with mock.patch.dict(os.environ, {"PATH": str(self.path)}):
                self.assertEqual(MCP._find_osaurus(os.environ)[0], str(self.osaurus))
                self.assertEqual(self.apply()[0], 0)
                self.assertEqual(self.did(), ["export", "apply", "export", "apply", "export"])
            seen = []
            with mock.patch.object(MCP.os, "access", lambda p, mode: seen.append(p) or False), \
                    self.assertRaises(MCP._NotApplied):
                MCP._find_osaurus({"PATH": str(self.dir / "nothing"), "HOME": "/Users/example"})
        self.assertEqual([p for p in seen if "Osaurus.app" in p], [
            d + "/Osaurus.app/Contents/" + x for d in ("/Applications", "/Users/example/Applications")
            for x in ("Helpers/osaurus", "MacOS/osaurus")])

    def test_usage(self):
        for args, words in ((("--model", "", "--apply", "--yes"), "--model ID"),
                            (("--model", "Ollama/", "--apply", "--yes"), "--model ID"),
                            (("--model", "Local/m", "--yes"), "--yes")):
            with self.subTest(args=args):
                rc, out, err = self.connect("osaurus", *args)
                self.assertEqual((rc, out), (2, b""))
                self.assertIn(words, err)
        self.assertEqual(self.calls(), [])

    def test_the_preview(self):
        """Without --model and --apply: exactly the document --apply hands over, and nothing changes."""
        said = ("hayfind: `hayfind mcp connect osaurus --apply` would hand this to Osaurus, for an agent that runs %s. "
                "Nothing was changed.\n")
        for how, model, kept in (({}, OWN, False), ({"model": OLLAMA}, OLLAMA, True), ({"model": LARGER}, LARGER, True),
                                 ({"model": LARGER, "settings": {"enable_thinking": False, "temperature": 0.5},
                                   "roles": ["Cloud/x", None]}, LARGER, True)):
            with self.subTest(**how):
                self.how(**how)
                with mock.patch.object(MCP, "add_asker") as asker:
                    rc, out, err = self.connect("osaurus")
                self.assertEqual((rc, err), (0, (KEPT % model if kept else "") + said % model))
                self.assertEqual([x for x in self.did() if x not in ("export", "list")], [])
                asker.assert_not_called()                            # nothing in hayfind's own settings either
                self.how(**how)
                self.assertEqual(self.apply(model=None)[0], 0)
                handed = [c["document"] for c in self.calls() if "document" in c]
                self.assertEqual(out.decode("utf-8"), handed[-1])        # Ollama alone may go first
        self.assertEqual(os.listdir(str(self.tmp)), [])

    def test_no_preview_where_it_cant_be_told(self):
        for how, words in (({"export": "", "export_exit": 1}, "can't tell which model its agent has"),
                           ({"models": []}, "Osaurus doesn't have the model"),
                           ({"allowed": "yes"}, "it asks only in Terminal")):
            with self.subTest(**how):
                self.how(**how)
                rc, out, err = self.connect("osaurus")
                self.assertEqual((rc, out), (1, b""))
                self.assertIn(words, err)
                self.assertNotIn("apply", self.did())
        self.version("1.0.18")
        self.assertEqual(self.connect("osaurus")[:2], (1, b""))
        shutil.rmtree(str(self.app))
        rc, out, err = self.connect("osaurus")
        self.assertEqual((rc, err), (0, "hayfind: can't find the osaurus command, so this is what a new hayfind agent "
                                        "would get, with the model %s. Nothing was changed.\n" % OWN))
        self.assertEqual(out.decode("utf-8"), MCP.osaurus_document(str(self.cmd), OWN))

    def test_a_model_in_ollamas_cloud(self):
        """Refused by its name, with --apply and without, before anything else is looked at."""
        for model in ("gpt-oss:120b-cloud", "Ollama/gpt-oss:120b-cloud", "ollama/gemma4:cloud", "gemma4:Cloud",
                      "Ollama/Example-CLOUD", " Ollama/gemma4:cloud "):
            name = model.strip()
            shown = name[len("ollama/"):] if name.lower().startswith("ollama/") else name
            for more in ((), ("--apply", "--yes"), ("--apply",)):
                with self.subTest(model=model, more=more):
                    self.assertEqual(self.connect("osaurus", "--model", model, *more), (
                        2, b"", "hayfind: %s runs on Ollama's servers, so what the agent reads would leave this Mac. "
                                "Choose a model that runs here.\n" % shown))
        self.assertEqual(self.calls(), [])
        for model in ("Ollama/cloud", "Ollama/cloudy:4b", "Ollama/my-cloud:4b", "Ollama/mycloud"):
            with self.subTest(model=model):
                self.assertEqual(self.connect("osaurus", "--model", model)[0], 0)


class ProviderChecks(Base):
    """An Osaurus without the provider Ollama, as a new one is."""
    WINDOW = ("hayfind: Osaurus now opens its window Connect Ollama. Leave the key empty, click Test Connection, then "
              "Save, and hayfind goes on.\n")
    KEY = ("hayfind: Osaurus has opened its window Update Ollama credentials, because its key for Ollama is gone. Type any "
           "word as the key, such as ollama: Osaurus doesn't go on without one. Then click Test Connection and Save, and "
           "hayfind goes on.\n")
    DONE = "osaurus: providers/Ollama: done\n"

    def test_the_provider_goes_first(self):
        self.how(providers=["Cloud"])
        rc, out, err = self.apply(model=OLLAMA)
        self.assertEqual((rc, out, err), (0, CHANGES_APP % OLLAMA + CONNECTED % OLLAMA + PRIVACY,
                                          self.WINDOW + self.DONE + TWO))
        self.assertEqual(self.did(), ["export", "provider", "apply", "export", "apply", "export"])
        calls = self.calls()
        self.assertEqual(calls[1]["document"], MCP.osaurus_provider())
        self.assertEqual(calls[2]["document"], MCP.osaurus_document(str(self.cmd), OLLAMA))
        self.assertEqual((calls[1]["args"][3], calls[1]["modes"]), ("--yes", [0o600, 0o700]))

    def test_an_osaurus_that_has_it_and_a_model_from_elsewhere(self):
        for providers, model in ((["Cloud", "Ollama"], OLLAMA), (["OLLAMA"], OLLAMA.lower()), ([], "Local/m"),
                                 ([], "foundation")):
            with self.subTest(providers=providers, model=model):
                self.how(providers=providers)
                rc, _, err = self.apply(model=model)
                self.assertEqual((rc, err), (0, TWO))
                self.assertEqual(self.did(), ["export"] + ["provider"] * (model.lower() == OLLAMA.lower())
                                 + ["apply", "export", "apply", "export"])

    def test_a_configuration_that_cant_be_read(self):
        """The provider goes first all the same, so an Osaurus without it takes the document."""
        self.how(providers=[], export="no json")
        rc, _, err = self.apply(model=OLLAMA)
        self.assertEqual((rc, err), (1, TWO + "hayfind: " + MCP.TEXT_NO_EXPORT + "\n" + AGAIN))
        self.assertEqual(self.did(), ["export", "provider", "apply", "export", "apply", "export"])

    def test_a_provider_whose_key_is_gone(self):
        """Osaurus has it, and opens the window all the same: the sentence comes once it takes longer than an apply does,
        and once. Without a window there's none (test_two_applies)."""
        self.assertEqual(QUIET_S, 3)
        with mock.patch.object(MCP, "APPLY_QUIET_S", 0.2):
            self.how(window="late")
            rc, out, err = self.apply(model=OLLAMA)
            self.assertEqual((rc, out, err), (0, CHANGES_APP % OLLAMA + CONNECTED % OLLAMA + PRIVACY, self.KEY + TWO))
            self.assertEqual(self.did(), ["export", "provider", "apply", "export", "apply", "export"])
            self.how(window="never")
            with mock.patch.object(MCP, "APPLY_CLICK_S", 3), mock.patch.object(MCP, "APPLY_TIMEOUT_S", 0.01):
                rc, _, err = self.apply(model=OLLAMA)
            self.assertEqual((rc, err), (1, self.KEY + "hayfind: " + MCP.TEXT_PROVIDER_SLOW + "\n" + AGAIN))
            self.assertEqual(self.did(), ["export", "provider"])

    def test_cancel_for_a_provider_whose_key_is_gone(self):
        self.how(window="cancel")
        rc, _, err = self.apply(model=OLLAMA)
        self.assertEqual((rc, err), (1, "osaurus: x providers/Ollama: cancelled\nhayfind: "
                                     + MCP.TEXT_PROVIDER_FAILED.replace("{N}", "1") + "\n" + AGAIN))
        self.assertEqual(self.did(), ["export", "provider"])

    def test_which_configuration_needs_it(self):
        def has(*names):
            return json.dumps({"providers": [{"name": x, "provider": "ollama"} for x in names]})
        for export, want in ((has(), True), (has("Cloud"), True), (has("My Ollama"), True), (has("Cloud", "ollama"), False),
                             (has(" Ollama "), False), (None, False), ("", False), ("[]", False), ("{}", False),
                             ('{"providers": null}', False), ('{"providers": [{"provider": "x"}]}', False),
                             ('{"providers": [{"name": 7}]}', False)):
            with self.subTest(export=export):
                self.assertIs(MCP.needs_provider(export, OLLAMA), want)
                self.assertIs(MCP.needs_provider(export, "foundation"), False)

    def test_cancel_in_the_window(self):
        self.how(providers=[], window="cancel")
        rc, out, err = self.apply(model=OLLAMA)
        self.assertEqual((rc, out, err), (1, CHANGES_APP % OLLAMA, self.WINDOW + (
            "osaurus: x providers/Ollama: cancelled\nhayfind: Osaurus didn't add Ollama as a provider (exit 1); its own "
            "words are above, and nothing more was applied\n") + AGAIN))
        self.assertEqual(self.did(), ["export", "provider"])

    def test_nobody_answers_the_window(self):
        self.assertEqual(MCP.APPLY_CLICK_S, 300)
        self.how(providers=[], window="never")
        with mock.patch.object(MCP, "APPLY_CLICK_S", 3):
            rc, _, err = self.apply(model=OLLAMA)
        self.assertEqual((rc, err), (1, self.WINDOW + (
            "hayfind: Osaurus's window about Ollama wasn't finished within 5 minutes, so hayfind stopped waiting, "
            "and nothing more was applied\n") + AGAIN))
        self.assertEqual(self.did(), ["export", "provider"])
        with self.assertRaises(OSError):
            os.kill(self.calls()[-1]["pid"], 0)

    def test_the_window_may_take_longer_than_an_apply(self):
        """The other applies' limit isn't the window's."""
        self.how(providers=[], window="never")
        with mock.patch.object(MCP, "APPLY_CLICK_S", 3), mock.patch.object(MCP, "APPLY_TIMEOUT_S", 0.01):
            start = time.monotonic()
            self.assertEqual(self.apply(model=OLLAMA)[0], 1)
        self.assertGreater(time.monotonic() - start, 2.9)
        self.assertEqual(self.did(), ["export", "provider"])

    def test_one_question_and_the_window_after_it(self):
        self.how(providers=[])
        child = CHILD % (str(SRC), str(self.cmd))
        rc, said = K.in_a_terminal(child, ["--model", OLLAMA, "--apply"], dict(os.environ), "y\n")
        self.assertEqual(rc, 0, said)
        self.assertEqual(said.count("[y/N]"), 1)
        self.assertLess(said.index("[y/N]"), said.index(self.WINDOW))
        self.assertLess(said.index(self.WINDOW), said.index(self.DONE))
        self.assertTrue(said.endswith(CONNECTED % OLLAMA + PRIVACY), said)


class OwnModelChecks(Base):
    """A model that Osaurus runs itself, and `--apply` without `--model`."""

    def document(self):
        return [c["document"] for c in self.calls() if "agents:" in c.get("document", "")][0]

    def test_a_new_agent_without_a_model_named(self):
        rc, out, err = self.apply(model=None)
        self.assertEqual((rc, out, err), (0, CHANGES_OWN % OWN + CONNECTED % OWN, TWO))
        self.assertEqual(self.did(), ["export", "apply", "export", "apply", "export"])
        self.assertEqual(self.document(), MCP.osaurus_document(str(self.cmd), OWN, roles=()))
        self.assertIn('\n    model: "%s"\n' % OWN, self.document())

    def test_the_agent_keeps_its_model(self):
        for model, changes, end in ((OLLAMA.lower(), CHANGES_APP % OLLAMA.lower(), PRIVACY), (CLOUD, CHANGES, ""),
                                    (LARGER, CHANGES_OWN % LARGER, ""),
                                    ("foundation", CHANGES_OWN % "foundation", "")):
            with self.subTest(model=model):
                self.how(model=model)
                rc, out, err = self.apply(model=None)
                self.assertEqual((rc, out, err), (0, changes + CONNECTED % model + end, KEPT % model + TWO))
                self.assertIn('\n    model: "%s"\n' % model, self.document())

    def test_a_model_named_goes_before_the_agents(self):
        self.how(model=OWN)
        rc, out, err = self.apply(model=OWN)
        self.assertEqual((rc, out, err), (0, CHANGES_OWN % OWN + CONNECTED % OWN, TWO))

    def test_an_agent_with_a_model_in_ollamas_cloud(self):
        self.how(model="ollama/example:cloud")
        rc, out, err = self.apply(model=None)
        self.assertEqual((rc, out), (1, ""))
        self.assertIn("runs on Ollama's servers", err)
        self.assertEqual(self.did(), ["export"])

    def test_no_model_named_and_no_configuration(self):
        """It may have an agent with another model, so nothing is chosen for it."""
        for export in ("no json", "[]", "{}", '{"agents": null}'):
            with self.subTest(export=export):
                self.how(export=export)
                self.assertEqual(self.apply(model=None), (1, "", (
                    "hayfind: couldn't read Osaurus's settings, so hayfind can't tell which model its agent has. Name "
                    "one with --model\nNothing was changed.\n")))
                self.assertEqual(self.did(), ["export"])

    def test_a_model_that_isnt_there(self):
        size = "It takes 3.0 GB, and a Mac with 16 GB of memory or more. "
        for asked, model, more in ((None, OWN, size), ("qwen3.5-4b-NVFP4", OWN, size),
                                   ("Example/a b", "Example/a b", "")):
            with self.subTest(asked=asked):
                self.how(models=[LARGER], list=["larger-model-4m", "cloud/other"])
                line = "'%s'" % model if " " in model else model
                self.assertEqual(self.apply(model=asked), (1, "", (
                    "hayfind: Osaurus doesn't have the model %s yet, and hayfind doesn't download it. %sRun this, then "
                    "the same line again:\n  osaurus pull %s\nNothing was changed.\n" % (model, more, line))))
                self.assertEqual(self.did(), ["export", "list"])
        self.how(models=[], list=None)                           # the export alone says it
        self.assertEqual(self.apply(model=None)[0], 1)

    def test_the_line_that_downloads_it_without_a_command_on_path(self):
        self.how(models=[])
        with mock.patch.dict(os.environ, {"_HAYFIND_OSAURUS_PATH": "", "_HAYFIND_APPS_DIR": str(self.app.parent)}):
            err = self.apply(model=None)[2]
        self.assertIn("\n  %s pull %s\n" % (self.osaurus, OWN), err)

    def test_a_model_only_the_list_has(self):
        """Right after Osaurus has started, its export may not list the models on the disk yet."""
        self.how(models=[], list=[OWN.split("/")[1].lower()])
        rc, out, err = self.apply(model=None)
        self.assertEqual((rc, out), (1, CHANGES_OWN % OWN))        # the stand-in goes by its export here
        self.assertIn("Document is invalid", err)
        self.assertEqual(self.did(), ["export", "list", "apply"])

    def test_the_short_name_and_any_letter_case(self):
        for asked, model in (("larger-model-4m", LARGER), (LARGER.upper(), LARGER), ("QWEN3.5-4b-nvfp4", OWN)):
            with self.subTest(asked=asked):
                self.how(model=model.split("/")[1].lower())
                rc, out, _ = self.apply(model=asked)
                self.assertEqual((rc, out), (0, CHANGES_OWN % model + CONNECTED % model))
                self.assertEqual(self.document(), MCP.osaurus_document(str(self.cmd), model, roles=()))

    def test_a_provider_s_model_is_as_before(self):
        rc, out, _ = self.apply(model=CLOUD)
        self.assertEqual((rc, out), (0, CHANGES + CONNECTED % CLOUD))
        self.assertNotIn("model_defaults", self.document())
        self.assertEqual(self.did(), ["export", "apply", "export", "apply", "export"])
        self.how(list=["cloud/maker/example"])                   # named without its provider: Osaurus finds that
        self.assertEqual(self.apply(model="maker/example")[1], CHANGES)
        self.assertEqual(self.did(), ["export", "list", "apply"])

    def test_the_roles_change_only_from_a_model_elsewhere(self):
        """A place that is empty, or has a model on this Mac, isn't in the document, and the question doesn't name it."""
        here, small = "ollama/example:4b", LARGER.split("/")[1].lower()
        none, core, compaction, both = (), ("core_model",), ("compaction_model",), ("core_model", "compaction_model")
        said = {none: CHANGES_OWN % OWN, core: CHANGES_CORE % (OWN, OWN), compaction: CHANGES_COMPACTION % (OWN, OWN),
                both: CHANGES_ROLES % (OWN, OWN)}
        for roles, change in (((here, here), none), (("foundation", LARGER), none), ((small, OWN), none),
                              ((None, None), none), ((here, None), none), (("", " "), none),
                              ((LARGER, "osaurus/example"), compaction), ((None, "cloud/x"), compaction),
                              (("cloud/x", "foundation"), core), (("ollama/x:cloud", here), core),
                              (("unknown", None), core), ((7, here), core), (("cloud/x", "osaurus/example"), both)):
            with self.subTest(roles=roles):
                self.how(roles=roles)
                rc, out, _ = self.apply(model=None)
                self.assertEqual((rc, out), (0, said[change] + CONNECTED % OWN))
                self.assertEqual(self.document(), MCP.osaurus_document(str(self.cmd), OWN, roles=change))
                for x in both:
                    self.assertEqual("\n  %s: " % x in self.document(), x in change)

    def test_both_roles_when_osaurus_doesnt_say_what_they_are(self):
        for more in ({}, {"model_defaults": None}, {"model_defaults": []}):
            with self.subTest(more=more):
                self.how(export=json.dumps(dict({"agents": [], "models": [OWN], "providers": []}, **more)))
                self.assertEqual(self.apply(model=None)[1], CHANGES_ROLES % (OWN, OWN))
        self.how(export="no json")
        self.assertEqual(self.apply(model=OWN)[1], CHANGES_ROLES % (OWN, OWN))

    def settings(self):
        """The lines of the agent's generation settings in the document Osaurus was handed."""
        lines = self.document().split("\n")
        at = [i for i, x in enumerate(lines) if x.startswith("    generation_settings:")]
        if not at:
            return None
        end = next(i for i in range(at[0] + 1, len(lines)) if not lines[i].startswith("      "))
        return [x.strip() for x in lines[at[0]:end]]

    def test_thinking_when_the_agent_changes_its_model(self):
        """Off for the model it had, it comes back on for another one Osaurus runs itself, and nothing else changes."""
        off = {"enable_thinking": False}
        unset = dict(off, top_k=None, stop=[], template_kwargs={})
        others = dict(off, top_p=0.9, seed=7, min_p=0.00001, keep_cache_in_ram=True, stop=["a: \"b\" #", "\u00e9" + chr(0x2028)],
                      template_kwargs={"x": {"y": None}}, top_k=None)
        kept = ["generation_settings:", '"top_p": 0.9', '"seed": 7', '"min_p": 0.00001', '"keep_cache_in_ram": true',
                '"stop": ["a: \\"b\\" #", "\u00e9' + chr(92) + 'u2028"]', '"template_kwargs": {"x": {"y": null}}']
        null, own = ["generation_settings: null"], ["generation_settings:", "enable_thinking: false"]
        for had, settings, model, want in (
                (OLLAMA.lower(), off, LARGER, null), (OWN, off, LARGER, null), (OWN, off, "foundation", null),
                (OWN, unset, LARGER, null), (OLLAMA.lower(), others, LARGER, kept),
                (LARGER, off, LARGER, None), (LARGER, off, None, None), (LARGER.split("/")[1].lower(), off, LARGER, None),
                (None, off, LARGER, None), (OWN, None, LARGER, None), (OWN, {"top_p": 0.9}, LARGER, None),
                (OWN, {"enable_thinking": True}, LARGER, None), (OWN, {"enable_thinking": None}, LARGER, None),
                (OWN, off, CLOUD, None), (OLLAMA.lower(), others, OWN, own), (OWN, others, OLLAMA, own)):
            with self.subTest(had=had, settings=settings, model=model):
                self.how(model=had, settings=settings)
                self.apply(model=model)
                self.assertEqual(self.settings(), want)

    def test_a_model_in_ollama_gets_both_roles(self):
        self.how(roles=("foundation", None))
        self.assertEqual(self.apply(model=OLLAMA)[1], CHANGES_APP % OLLAMA + CONNECTED % OLLAMA + PRIVACY)
        self.assertEqual(self.document(), MCP.osaurus_document(str(self.cmd), OLLAMA))

    def test_an_ollama_on_another_computer_isnt_this_mac(self):
        for provider, want in (({}, True), ({"host": "127.0.0.1"}, True), ({"host": "example.test"}, False),
                               ({"provider": "openai"}, False), ({"name": "My Ollama"}, False)):
            got = {"providers": [dict({"name": "Ollama", "provider": "ollama", "host": "localhost"}, **provider)]}
            with self.subTest(provider=provider):
                self.assertIs(MCP.on_this_mac(got, "ollama/example:4b"), want)

    def test_the_question(self):
        child = CHILD % (str(SRC), str(self.cmd))
        rc, said = K.in_a_terminal(child, ["--apply"], dict(os.environ), "n\n")
        self.assertEqual(rc, 1, said)
        self.assertIn(CHANGES_OWN % OWN, said)
        self.assertEqual(self.did(), ["export"])


class FailureChecks(Base):
    def test_no_command(self):
        with mock.patch.dict(os.environ, {"_HAYFIND_OSAURUS_PATH": str(self.dir)}):
            self.fails("can't find the osaurus command: install Osaurus (brew install --cask osaurus), open it once, "
                       "then run this again", [], again=False, changes="")

    def test_a_command_outside_osaurus_app(self):
        """Another program of that name: a folder on PATH, another app, and a link to either."""
        for folder in ("built", "Other.app/Contents/Helpers", "Osaurus.app.old", "osaurus-1.0.30"):
            at = self.dir / "elsewhere" / folder
            at.mkdir(parents=True)
            shutil.copy2(str(self.osaurus), str(at / "osaurus"))
            links = self.dir / "links" / folder
            links.mkdir(parents=True)
            os.symlink(str(at / "osaurus"), str(links / "osaurus"))
            for d in (at, links):
                with self.subTest(folder=d), mock.patch.dict(os.environ, {"_HAYFIND_OSAURUS_PATH": str(d)}):
                    self.fails("the osaurus command (%s/osaurus) isn't part of Osaurus.app, so hayfind doesn't run it. "
                               "Nothing was changed." % d, [], again=False, changes="")
                    self.assertFalse((at / "calls.json").exists())

    EXCHANGED = "the osaurus command was exchanged meanwhile, so hayfind didn't run it"

    def another_file(self):
        shutil.copy2(str(self.osaurus), str(self.bin / "new"))
        os.replace(str(self.bin / "new"), str(self.osaurus))

    def another_app(self):
        other = self.dir / "other" / "Osaurus.app"
        shutil.copytree(str(self.app), str(other))
        (self.path / "osaurus").unlink()
        os.symlink(str(other / "Contents" / "Helpers" / "osaurus"), str(self.path / "osaurus"))

    def gone(self):
        (self.path / "osaurus").unlink()

    def exchanged_before(self, name, exchange):
        """MCP's function `name`, run after `exchange`."""
        real = getattr(MCP, name)
        return mock.patch.object(MCP, name, lambda *a: (exchange(), real(*a))[1])

    def test_exchanged_after_the_question(self):
        for exchange in (self.another_file, self.gone, self.another_app):
            with self.subTest(exchange.__name__), self.exchanged_before("_hand_over", exchange):
                self.how()
                self.fails(self.EXCHANGED, ["export"], again="Nothing was changed.\n")
                if not (self.path / "osaurus").exists():
                    os.symlink(str(self.osaurus), str(self.path / "osaurus"))
        calls = self.dir / "other/Osaurus.app/Contents/Helpers/calls.json"         # copied with the app, and none since
        self.assertEqual(calls.read_text(encoding="utf-8"), (self.bin / "calls.json").read_text(encoding="utf-8"))

    def test_exchanged_after_the_first_apply(self):
        for name, did, said in (("_look_at_export", ["export", "apply"], ONE),
                                ("_wait_for_osaurus", ["export", "apply", "export"], ONE + WAITING)):
            with self.subTest(before=name), self.exchanged_before(name, self.another_file):
                self.how()
                self.fails(self.EXCHANGED, did, said)

    def test_versions(self):
        for v in ("1.0.18", "1.0", "0.99.99", "1.0.9"):
            with self.subTest(version=v):
                self.version(v)
                self.fails("Osaurus %s is too old for --apply: it needs 1.0.19 or later (brew upgrade --cask osaurus)"
                           % v, [], again=False, changes="")
        for v in ("1.0.19", "1.0.100", "1.1", "2", "1.0.19-beta.2"):
            with self.subTest(version=v):
                self.version(v)
                self.how()
                self.assertEqual(self.apply()[0], 0)
        self.how()
        self.version("1.0.18\nhayfind: " + 80 * "x")
        self.fails("Osaurus 1.0.18 hayfind: %s is too old for --apply: it needs 1.0.19 or later (brew upgrade --cask "
                   "osaurus)" % (24 * "x"), [], again=False, changes="")             # one line, 40 characters

    def test_an_app_whose_version_cant_be_read(self):
        plist = self.app / "Contents" / "Info.plist"
        for data in (b"nothing", plistlib.dumps({}), plistlib.dumps({"CFBundleShortVersionString": "next"}), None):
            with self.subTest(data=data):
                plist.unlink() if data is None else plist.write_bytes(data)
                rc, out, err = self.apply()
                self.assertEqual((rc, out, self.calls()), (1, "", []))
                self.assertIn("can't read which version of Osaurus this is", err)

    def test_an_apply_that_fails(self):
        for code in (1, 3):
            line = ("osaurus config apply ended with exit %d; its own words are above, and nothing more was applied"
                    % code)
            with self.subTest(first=code):
                self.how(exits=[code])
                self.fails(line, ["export", "apply"], ONE)
            with self.subTest(second=code):
                self.how(exits=[0, code])
                self.fails(line, ["export", "apply", "export", "apply"], TWO)

    def test_an_apply_that_a_signal_ends(self):
        for n in (signal.SIGTERM, signal.SIGKILL):
            with self.subTest(signal=n):
                self.how(exits=[-n])
                self.fails("osaurus config apply was ended by signal %d; its own words are above, and nothing more was "
                           "applied" % n, ["export", "apply"], ONE)

    def test_an_apply_that_never_ends(self):
        """SIGTERM first; one that stays gets SIGKILL."""
        self.assertEqual((MCP.APPLY_TIMEOUT_S, S.STOP_WAIT_S), (120, 5))
        for term in (None, "ends", "stays"):
            with self.subTest(term=term), mock.patch.object(MCP, "APPLY_TIMEOUT_S", 3), \
                    mock.patch.object(S, "STOP_WAIT_S", 2):
                self.how(hangs=True, term=term)
                self.fails("osaurus config apply didn't end within 120 s, so hayfind stopped waiting for it",
                           ["export", "apply"], ONE)
                self.assertEqual((self.bin / "ended").exists(), term is not None)
                with self.assertRaises(OSError):
                    os.kill(self.calls()[-1]["pid"], 0)

    NO_START = "the osaurus command couldn't be started (No such file or directory)"

    def cant_start(self):
        """The same file, with an interpreter that isn't there."""
        self.osaurus.write_text("#!/nonexistent/python3\n", encoding="utf-8")

    def test_a_command_that_cant_be_started(self):
        with self.exchanged_before("_look_at_export", self.cant_start):
            self.fails(self.NO_START, ["export", "apply"], ONE)
        self.how()
        self.fails(self.NO_START, [], again="Nothing was changed.\n", changes="")

    def test_a_file_that_is_there_already(self):
        """Nobody else's file is written into: the document's is always a new one."""
        class Filled(tempfile.TemporaryDirectory):
            def __enter__(self):
                folder = super(Filled, self).__enter__()
                with open(os.path.join(folder, "hayfind.yaml"), "w"):
                    return folder
        with mock.patch.object(tempfile, "TemporaryDirectory", Filled):
            self.fails("couldn't write the file for Osaurus (File exists), and nothing more was applied", ["export"],
                       again=False)

    def signalled_at_the_start(self, signum, nth=2):
        """Runs --apply with `signum` sent to this process while `osaurus` starts for the `nth` time (1: the first look, 2:
        the first apply), before subprocess gives it back: (exit code, stdout, stderr), and the program is gone."""
        real, started = subprocess.Popen, []
        for s in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):       # a run in the background ignores SIGINT
            self.addCleanup(signal.signal, s, signal.signal(s, signal.default_int_handler))

        def popen(*args, **more):
            started.append(real(*args, **more))
            self.assertEqual(signal.pthread_sigmask(signal.SIG_BLOCK, ()), set())      # the program would inherit it
            if len(started) == nth:
                os.kill(os.getpid(), signum)
                time.sleep(0.05)
            return started[-1]
        try:
            with mock.patch.object(subprocess, "Popen", popen):
                got = self.apply()
            self.assertEqual(len(started), nth)
            self.assertIsNotNone(started[-1].returncode, "still running")
            return got
        finally:
            for p in started:
                p.kill()
                p.wait()

    def test_a_signal_while_the_command_starts(self):
        self.how(hangs=True)
        for signum in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=signum):
                self.assertEqual(self.signalled_at_the_start(signum),
                                 (128 + signum, CHANGES, "hayfind: stopped\n" + AGAIN))
                self.how(hangs=True, allowed="waits")
                self.assertEqual(self.signalled_at_the_start(signum, 1),
                                 (128 + signum, "", "hayfind: stopped\nNothing was changed.\n"))
                self.how(hangs=True)

    def test_a_second_signal_while_tidying_up(self):
        self.how(hangs=True)
        test = self

        class Again(tempfile.TemporaryDirectory):
            def cleanup(self):
                if test.did()[-1:] == ["apply"]:
                    os.kill(os.getpid(), signal.SIGINT)
                    time.sleep(0.05)
                super(Again, self).cleanup()
        with mock.patch.object(tempfile, "TemporaryDirectory", Again):
            self.assertEqual(self.signalled_at_the_start(signal.SIGTERM),
                             (128 + signal.SIGTERM, CHANGES, "hayfind: stopped\n" + AGAIN))

    NOT_STARTED = ("Osaurus didn't start hayfind mcp within 60 s: Settings, Tools & MCP, Services in Osaurus says why; "
                   "then run this again")

    def test_no_hayfind_of_osauruss(self):
        py, mine = "/usr/bin/python3", str(self.cmd)
        others = {
            "nothing of ours": ["python3.9", os.getuid(), [py, "/x/another.py"]],
            "another account's": ["python3.9", os.getuid() + 1, [py, mine, "mcp", "--asker", "osaurus"]],
            "another app's": ["python3.9", os.getuid(), [py, mine, "mcp", "--asker", "claude-desktop"]],
            "a path that holds our name": ["python3.9", os.getuid(), [py, "/x/hayfind-other/run", "mcp", "--asker",
                                                                      "osaurus"]],
            "another program's": ["python3.9", os.getuid(), [py, "/x/other", "mcp", "--asker", "osaurus"]],
            "a program that only names it": ["less", os.getuid(), ["less", mine, "mcp", "--asker", "osaurus"]],
            "another command of ours": ["python3.9", os.getuid(), [py, mine, "mcp", "--asker", "osaurus", "x"]]}
        for what, row in others.items():
            with self.subTest(what):
                self.how(processes={"7": row})
                self.fails(self.NOT_STARTED, ["export", "apply", "export"], ONE + WAITING, again=False)

    def test_the_names_it_runs_under(self):
        tail = ["mcp", "--asker", "osaurus"]
        for name, argv in (("Python", ["/x/Python", "/opt/x/bin/hayfind"] + tail), ("sh", ["/bin/sh", str(self.cmd)] + tail),
                           ("hayfind", ["/x/hayfind"] + tail)):
            with self.subTest(name=name):
                self.assertIs(MCP.osaurus_started(str(self.cmd), [], [(5, "less"), (6, name)],
                                                  {6: (os.getuid(), argv)}.get), True)
        self.assertIs(MCP.osaurus_started("/usr/bin/python3", ["/x/libexec.py"], [(6, "python3")], {
            6: (os.getuid(), ["/usr/bin/python3", "/x/libexec.py"] + tail)}.get), True)
        self.assertIs(MCP.osaurus_started(str(self.cmd), [], [(6, "python3")], lambda pid: None), False)

    def test_a_list_of_processes_that_cant_be_read(self):
        """Nobody can tell then, so it waits as long and applies a second time."""
        self.how(processes={})
        self.assertEqual(self.apply()[0], 0)
        self.assertEqual(self.did(), ["export", "apply", "export", "apply", "export"])

    def test_the_tools_never_come(self):
        self.how(tools_after=3)
        self.fails("after the second apply, the agent hayfind doesn't have exactly hayfind's three tools and the model "
                   "you named: see docs/other-apps.md, step 8", ["export", "apply", "export", "apply", "export"], TWO)

    def test_an_export_that_cant_be_read(self):
        ready = json.dumps({"agents": [{"name": "hayfind", "tools": {"enabled": TOOLS}}]})
        for export, code in (("no json", 0), ("[]", 0), ('{"agents": 7}', 0), ('{"agents": [{"n": 1}]}', 0),
                             ('{"other": []}', 0), ("{}", 1), (ready, 1)):           # the last: right, but it failed
            with self.subTest(export=export):
                self.how(export=export, export_exit=code)
                self.fails("Osaurus applied hayfind's settings twice, but hayfind couldn't read back whether the agent "
                           "has its three tools: see docs/other-apps.md, step 8",
                           # one that reads, but lists no models: hayfind asks for them once
                           ["export"] + ["list"] * (code == 0 and export[0] == "{") +
                           ["apply", "export", "apply", "export"], TWO)

    def test_what_an_export_says(self):
        def ours(enabled, **more):
            return dict({"name": "hayfind", "tools": {"enabled": enabled}}, **more)
        for agents, want in (([], False), ([{"name": "hayfind"}], False), ([{"name": "hayfind", "tools": None}], False),
                             ([ours(None)], False), ([ours(dict.fromkeys(TOOLS, False))], False),
                             ([ours(" ".join(TOOLS))], False), ([ours(TOOLS + TOOLS[:1])], False),
                             ([ours(TOOLS[:2] + [["hayfind_link"]])], False),
                             ([{"name": "another", "tools": {"enabled": TOOLS}}], False),
                             ([ours(TOOLS), ours(TOOLS)], False), ([ours(TOOLS), ours([])], False),
                             ([ours(TOOLS, model="Local/other")], False), ([ours(TOOLS, model=["Local/m"])], False),
                             ([ours([], mcp_servers={"enabled": ["hayfind"]}, model="Local/other")], False),
                             ([ours([], mcp_servers={"enabled": ["hayfind", "other"]})], False),
                             ([ours([], mcp_servers={"enabled": ["hayfind", "hayfind"]})], False),
                             ([ours([], mcp_servers={"enabled": "hayfind"})], False),
                             ([ours([], mcp_servers={"enabled": []})], False), ([ours([], mcp_servers=None)], False),
                             ([ours([], mcp_servers={"disabled": ["hayfind"]})], False),
                             ([ours(None, mcp_servers={"enabled": ["hayfind"]})], False),
                             ([ours(TOOLS[:2], mcp_servers={"enabled": ["hayfind"]})], False),
                             ([ours(TOOLS, mcp_servers={"enabled": ["other"]})], False),
                             ([ours([], mcp_servers={"enabled": ["hayfind"]}, model="local/m")], True),
                             ([ours(TOOLS, mcp_servers={"enabled": ["hayfind"]})], True),
                             ([ours(TOOLS, mcp_servers={"enabled": [], "disabled": ["other"]})], True),
                             ([ours(TOOLS)], True), ([ours(TOOLS, model="")], True), ([ours(TOOLS, model="local/m")], True),
                             ([{"name": "another", "model": "Local/other"}, ours(TOOLS, model="Local/m")], True)):
            with self.subTest(agents=agents):
                self.assertIs(MCP.agent_is_set(json.dumps({"agents": agents}), "Local/m"), want)


class QuestionChecks(Base):
    ASKED = "\nHand this to Osaurus? [y/N] "

    def child(self):
        return CHILD % (str(SRC), str(self.cmd))

    def test_a_yes(self):
        rc, said = K.in_a_terminal(self.child(), ["--model", OLLAMA, "--apply"], dict(os.environ), "y\n")
        self.assertEqual(rc, 0, said)
        self.assertTrue(said.startswith(CHANGES_APP % OLLAMA + self.ASKED), said)
        self.assertTrue(said.endswith(CONNECTED % OLLAMA + PRIVACY), said)
        self.assertEqual(self.did(), ["export", "provider", "apply", "export", "apply", "export"])

    def test_a_model_whose_name_would_steer_the_terminal(self):
        """In the question and after it: U+009B begins an escape sequence, U+202E turns the text around."""
        model = "Ollama/a\u009b2Jb\u202ec"
        self.how(tools_after=1)
        rc, said = K.in_a_terminal(self.child(), ["--model", model, "--apply"], dict(os.environ), "y\n")
        self.assertEqual(rc, 0, said)
        self.assertIn("  - makes Ollama/a", said)
        self.assertIn("runs Ollama/a", said)
        self.assertNotIn("\u009b", said)
        self.assertNotIn("\u202e", said)
        self.assertIn(json.dumps(model, ensure_ascii=False), self.calls()[2]["document"])        # Osaurus gets it whole

    def test_a_no_applies_nothing(self):
        """The one command that ran before the question only reads."""
        for answer in ("n\n", "\n", "\x04", "\x03", "yes please\n"):
            with self.subTest(answer=answer):
                self.how()
                rc, said = K.in_a_terminal(self.child(), ["--model", "Local/m", "--apply"], dict(os.environ), answer)
                self.assertEqual(rc, 1, said)
                self.assertTrue(said.startswith(CHANGES + self.ASKED), said)
                self.assertTrue(said.endswith("Nothing was changed.\n"), said)
                self.assertEqual([c["args"][:2] for c in self.calls()], [["config", "export"]])
                self.assertEqual(os.listdir(str(self.tmp)), [])

    def run_child(self, *args):
        return subprocess.Popen([sys.executable, "-B", "-c", self.child(), "--model", "Local/m", "--apply"] + list(args),
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                start_new_session=True)

    def test_no_terminal(self):
        p = self.run_child()
        out, err = p.communicate(timeout=60)
        self.assertEqual((p.returncode, out, err),
                         (1, b"", b"hayfind: without a terminal, --apply needs --yes\n"))
        self.assertEqual(self.calls(), [])

    def test_stopped_while_osaurus_applies(self):
        for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=sig):
                self.how(hangs=True)
                self.table.write_text("", encoding="utf-8")
                p = self.run_child("--yes")
                end = time.monotonic() + 60
                while not self.table.read_text(encoding="utf-8") and time.monotonic() < end:
                    time.sleep(0.05)
                self.assertEqual(len(os.listdir(str(self.tmp))), 1)
                p.send_signal(sig)
                _, err = p.communicate(timeout=60)
                self.assertEqual((p.returncode, err.decode("utf-8")), (128 + sig, "hayfind: stopped\n" + AGAIN))
                self.assertEqual(os.listdir(str(self.tmp)), [])
                with self.assertRaises(OSError):
                    os.kill(self.calls()[-1]["pid"], 0)

    ASKS = ("hayfind: Osaurus asks in a window of its own whether to allow the osaurus command. Click Allow there, and "
            "hayfind goes on.\nOsaurus needs to approve this command-line tool. Click Allow in Osaurus on this Mac…\n")
    APPLIED = ["apply", "export", "apply", "export"]

    def test_osaurus_allows_its_command(self):
        """The first use on a Mac, in a terminal: the command waits for the click, before hayfind's question and with
        --yes, too."""
        for yes in (False, True):
            with self.subTest(yes=yes):
                self.how(allowed="yes")
                rc, said = K.in_a_terminal(self.child(), ["--model", "Local/m", "--apply"] + ["--yes"] * yes,
                                           dict(os.environ), None if yes else "y\n")
                self.assertEqual(rc, 0, said)
                self.assertTrue(said.startswith(self.ASKS + "Approved.\n" + CHANGES), said)
                self.assertTrue(said.endswith(CONNECTED % "Local/m"), said)
                self.assertEqual(self.did(), ["export", "export"] + self.APPLIED)

    def test_osaurus_doesnt_allow_its_command(self):
        self.how(allowed="no")
        rc, said = K.in_a_terminal(self.child(), ["--model", "Local/m", "--apply"], dict(os.environ), "y\n")
        self.assertEqual((rc, said), (1, self.ASKS + (
            "Osaurus did not approve the command-line tool.\n"
            "hayfind: Osaurus didn't allow the osaurus command; its own words are above. Run the same line again and "
            "click Allow in Osaurus\nNothing was changed.\n")))
        self.assertEqual(self.did(), ["export", "export"])

    SLOW = ("hayfind: the osaurus command didn't answer within 180 s. If Osaurus asks whether to allow it, click Allow, "
            "then run this again\nNothing was changed.\n")

    def test_nobody_answers_whether_to_allow_it(self):
        self.assertEqual(MCP.APPLY_ALLOW_S, 180)
        self.how(allowed="never")
        child = self.child().replace("cmd_mcp.APPLY_WAIT_S,", "cmd_mcp.APPLY_ALLOW_S = 3\ncmd_mcp.APPLY_WAIT_S,")
        rc, said = K.in_a_terminal(child, ["--model", "Local/m", "--apply"], dict(os.environ), "y\n")
        self.assertEqual((rc, said), (1, self.ASKS + self.SLOW))
        with self.assertRaises(OSError):
            os.kill(self.calls()[-1]["pid"], 0)

    def test_a_command_that_isnt_allowed_yet_without_a_terminal(self):
        self.how(allowed="yes")
        self.assertEqual(self.apply(), (1, "", (
            "hayfind: Osaurus hasn't allowed the osaurus command yet, and it asks only in Terminal: run the same line "
            "there and click Allow in Osaurus\nNothing was changed.\n")))
        self.assertEqual(self.did(), ["export"])

    def test_a_command_that_waits_without_a_terminal(self):
        """An Osaurus whose command waits for the click whatever its stderr is, and one that never answers."""
        self.how(allowed="waits")
        self.assertEqual(self.apply(), (0, CHANGES + CONNECTED % "Local/m", TWO))
        self.assertEqual(self.did(), ["export"] + self.APPLIED)
        self.how(allowed="waits", hangs=True)
        with mock.patch.object(MCP, "APPLY_ALLOW_S", 0.3):
            self.assertEqual(self.apply(), (1, "", self.SLOW))

    def test_ctrl_c_while_osaurus_asks(self):
        self.how(allowed="never")
        rc, said = K.in_a_terminal(self.child(), ["--model", "Local/m", "--apply"], dict(os.environ), "\x03",
                                   at="on this Mac…\r\n")
        self.assertEqual((rc, said.replace("^C", "")), (130, self.ASKS + "hayfind: stopped\nNothing was changed.\n"))
        with self.assertRaises(OSError):
            os.kill(self.calls()[-1]["pid"], 0)

    def test_an_osaurus_that_apply_starts_is_left_alone_and_not_waited_for(self):
        """The app it opens inherits the command's output and stays; hayfind neither waits for it nor ends it, not even
        when it stops the command."""
        program = self.osaurus.read_text(encoding="utf-8")
        self.osaurus.write_text(program.replace("    print(how[\"says\"])\n", (
            "    import subprocess\n    print(subprocess.Popen(['/bin/sleep', '60']).pid)\n")), encoding="utf-8")
        for hangs in (False, True):
            with self.subTest(hangs=hangs), mock.patch.object(MCP, "APPLY_TIMEOUT_S", 3 if hangs else 120):
                self.how(tools_after=1, hangs=hangs)
                start = time.monotonic()
                rc, _, err = self.apply()
                pid = int(err.split()[1])
                try:
                    self.assertEqual(rc, int(hangs))
                    self.assertLess(time.monotonic() - start, 40)
                    os.kill(pid, 0)
                finally:
                    os.kill(pid, signal.SIGTERM)
