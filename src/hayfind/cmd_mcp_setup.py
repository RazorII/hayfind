"""hayfind mcp --setup: the setup server. An app can ask it how hayfind is set up and have a change prepared. It can't
make the change: the person says yes to the plan, in Terminal (`hayfind config apply ID`) or, in an app that was tried by
hand and is on the list for it, in a question of hayfind's own in the app's window (setup_question.py). That list is
empty.

What an app says may come from a text it has read, so nothing here trusts it:

- Every call is answered by a short child process of its own, which reads the settings anew. The request goes in on the
  child's stdin and never stands in an argument, so a folder named --apply is a folder. In the child the writer of the
  settings is switched off (_no_writer), and this process compares the profile's bytes before and after the child. After
  a person's yes in the app, and only then, this process writes them itself.
- The child's answer comes out of facts.hand_out() and nowhere else, so folders are F1, F2 and so on, and the log has
  every word. This process adds only the fixed sentences of OWN_TEXTS. The child's stderr goes nowhere.
- Whether a folder the app wasn't shown exists, or is in the settings, changes neither the words nor an error. No call
  asks the disk about a folder of the person's, but for the question in the app: it looks where the plan's folders lead,
  and the app gets the same words whatever that finds.
- The settings an app may change are profile_store.SETUP_KEYS. Another one is refused by name, and with it the whole
  request.
- A request in which one name stands twice is refused (_Lines): two readers could see two different requests in it.

The rest is the search server's: the protocol, the turns of the calls, and the switch to a new version (cmd_mcp.py).
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import select
import signal
import subprocess
import sys
import threading
import time
import types
import unicodedata

from hayfind import config
from hayfind import links as L
from hayfind import setup_question as Q
from hayfind.cli import EXIT_OK, EXIT_USAGE, die
from hayfind.cmd_mcp import (ANNOTATIONS, ASKER, FULL_TEXT, READ_CHUNK, SWITCH_STATE, Server, ToolError, _descriptor,
                             _Switch, preload, started, switch_times, take_over)

NAME, TITLE = "hayfind-setup", "hayfind setup"
INSTRUCTIONS = (
    "Shows hayfind's settings and prepares changes to them. It can't search or read documents, and it never changes "
    "anything by itself: the user applies a change. Start with setup_overview. It can prepare changes to folders, the "
    "three built-in apps, the schedule, the model, what search by meaning gets ready first and whether files are found "
    "by name, and to nothing else. Say what a change does in plain words before you prepare it. Folders shown as F1, F2 "
    "and so on are the user's: their names aren't shared with you, so use those names and don't guess what's in them.")

LIMIT_S = 60                               # one call's time in the child
REQUEST_MOST = 8192                        # bytes of a call's arguments
IDLE_MOST = 86400                          # schedule.idle_min_s: with more, big jobs would never run
CALLS_MOST, CALLS_S = 300, 86400           # so many calls in so many seconds, for one server process
QUIET_S = 1.0                              # so long nothing may happen before a new version takes over
TWICE = "\0twice"                          # stands for the arguments of a request in which a name stands twice
APP_STATE = "_HAYFIND_SETUP_APP"           # the app's name, for the new version after a switch

TEXT_LONG = "hayfind took too long for that and stopped. Nothing has changed. Ask again."
TEXT_FAILED = "hayfind couldn't answer that. Nothing has changed. Ask again; if it stays like this, `hayfind doctor` in " \
              "Terminal says more."
TEXT_VERSION = "hayfind was just updated. Nothing has changed. Ask again in a moment."
TEXT_CHANGED = "hayfind's settings changed meanwhile. Ask again."
TEXT_CALLS = ("This app has asked hayfind's setup server %d times since yesterday, and that's the most it answers. The "
              "user can see and change everything with `hayfind config` in Terminal." % CALLS_MOST)
TEXT_SIZE = "That request is too long. Prepare the change in smaller parts."
TEXT_TWICE = "hayfind can't read that request: a name stands in it twice, or a value isn't JSON. Nothing was prepared."
UNKNOWN_TOOL = "Unknown tool: hayfind's setup server has only the tools tools/list names"
TEXT_WRITING = "hayfind was still changing the settings when this call's time was up. `hayfind config` in Terminal shows " \
               "them as they are now."
OWN_TEXTS = (TEXT_WRITING, TEXT_LONG, TEXT_FAILED, TEXT_VERSION, TEXT_CHANGED, TEXT_CALLS, TEXT_SIZE, TEXT_TWICE, FULL_TEXT)

# ------------------------------------------------------------------ the tools

_FOLDER = ("the folder as hayfind showed it to you (F3, Documents/F3, Documents, Desktop, Downloads, iCloud Drive), or a "
           "whole path the user gave you (~/Letters). Write Documents, Desktop and Downloads in short, not as a whole "
           "path.")
# (name, title, what it does).
_TOOLS = (
    ("setup_describe", "What can be set", "What this version of hayfind can be set to: every setting you can change here, "
     "its values, its default, and which ones need a macOS permission."),
    ("setup_overview", "Settings now", "hayfind's settings on this Mac now: apps, folders, schedule, model, and what the "
     "index is waiting for."),
    ("setup_why", "Why a folder is in or out", "Why a folder is indexed or left out, and which setting decides. It answers "
     "from the settings only and doesn't look at the disk, so it can't say whether a folder exists."),
    ("setup_check_models", "Models for this Mac", "Which search models fit this Mac's memory, how much each needs and how "
     "big its download is."),
    ("setup_facts", "How many files", "How many files the user's folders hold, by kind. Folder names are left out unless "
     "the user has allowed them. File names are never included."),
    ("setup_suggest", "What could be left out", "Folders the user could leave out, from fixed rules over the counts. They "
     "are suggestions: ask the user."),
    ("setup_plan", "Prepare a change", "Prepare a change to the folders, the built-in apps, the schedule, the model or "
     "finding files by name, and see what it would do. Nothing changes. It doesn't say how many documents: hayfind "
     "counts them in Terminal, before it asks the user. The answer has the line the user runs to apply it."),
    ("setup_apply", "Ask to apply a plan", "Get the line the user runs in Terminal to apply a plan. hayfind shows the "
     "whole plan there and asks the user. This tool applies nothing itself."),
    ("setup_undo", "Prepare taking a change back", "Prepare a plan that takes back the last change to hayfind's settings. "
     "Nothing changes until the user applies it. A change to a setting this server doesn't offer can only be taken back "
     "in Terminal."),
)
# setup_plan's and setup_apply's when an app is on the list.
_WHEN_ASKED = {
    "setup_plan": "Prepare a change to the folders, the built-in apps, the schedule, the model or finding files by name, and "
                  "see what it would do. Nothing changes. It doesn't say how many documents: hayfind counts them before it "
                  "asks the user. The answer has the line the user can run in Terminal to apply it; setup_apply asks the "
                  "user in this app where it can.",
    "setup_apply": "Ask the user to apply a plan. Where hayfind can't ask in this app, or can't show the whole plan in its "
                   "question, it returns the line to run in Terminal. It never applies anything without the user's yes.",
}
# An app that knows this asks its user before the call, whatever else it lets its AI do without asking.
_META = {"anthropic/requiresUserInteraction": True}
WORKING = {"setup_facts": "still reading the counts", "setup_plan": "still working the plan out"}


def offered():
    """The settings `setup_plan` takes under `settings`, from profile_store's list: a dotted key each. Folders have fields
    of their own."""
    from hayfind import profile_store as S
    return [k for k in S.SETUP_KEYS if k != "locations"]


_JSON = {"str": "string", "int": "integer", "number": "number", "bool": "boolean", "list": "array", "null": "null"}


def _setting_schema(key):
    fld = config.schema_entry(key)[1]
    types = [_JSON[t] for t in fld.types]
    out = {"type": types[0] if len(types) == 1 else types}
    if fld.enum:
        out["enum"] = list(fld.enum) + ([None] if "null" in fld.types else [])
    if "array" in types:
        out["items"] = {"type": "string"}
    if key == "schedule.idle_min_s":
        out.update(minimum=0, maximum=IDLE_MOST)
    return out


def _object(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


def _input(name):
    folder = {"type": "string", "description": _FOLDER}
    if name == "setup_why":
        return _object({"path": folder}, ["path"])
    if name == "setup_apply":
        return _object({"id": {"type": "string", "description": "the plan's ID, from setup_plan or setup_undo"}}, ["id"])
    if name != "setup_plan":
        return _object({})
    row = _object({
        "path": folder, "index": {"type": "boolean", "description": "true: index this folder. false: leave it out."},
        "skip": {"type": "array", "items": {"type": "string"}, "description":
                 "file and folder names to leave out inside this folder, such as *.log. These are all of them: they take "
                 "the place of the names it leaves out now, so names missing here are read again."}}, ["path"])
    return _object({
        "folders": {"type": "array", "items": row, "description": "folders to index or to leave out"},
        "off_list": {"type": "array", "items": folder, "description":
                     "folders to take off the user's list. Nothing says anything about them any more then: a folder that "
                     "was left out may be read again."},
        "settings": dict(_object({k: _setting_schema(k) for k in offered()}),
                         description="other settings by name, as setup_describe lists them")})


def tools():
    asks = _WHEN_ASKED if Q.TESTED else {}
    return [dict({"name": name, "title": title, "description": asks.get(name, text), "inputSchema": _input(name),
                  "annotations": dict(ANNOTATIONS, title=title, **({"readOnlyHint": False, "destructiveHint": True}
                                                                   if name == "setup_apply" else {}))},
                 **({"_meta": dict(_META)} if name in ("setup_apply", "setup_undo") else {}))
            for name, title, text in _TOOLS]

# ------------------------------------------------------------------ the server


class SetupServer(Server):
    """cmd_mcp's Server with these tools. Each call is one child process (ask)."""

    name, title, instructions, unknown_tool, working = NAME, TITLE, INSTRUCTIONS, UNKNOWN_TOOL, WORKING
    handlers = types.MappingProxyType({
        t[0]: (lambda srv, args, deadline, call, tool=t[0]: srv.ask(tool, args, deadline, call)) for t in _TOOLS})
    modules = ("hayfind.profile_store", "hayfind.tiers")
    _WORDS = {"budget": TEXT_LONG, "cancelled": TEXT_LONG, "internal": TEXT_FAILED}

    def __init__(self, *args, **more):
        super(SetupServer, self).__init__(*args, **more)
        self.app = None                                  # what the app called itself at initialize
        self.version, self.form = None, False            # its version, and whether it can show a form
        self.asking = Q.Asking(self)
        self.came = []                                   # when the calls of the last CALLS_S seconds came
        self.clock = time.monotonic

    def tools(self, names=None):
        return tools()

    def logged_mode(self, tool, args):
        return "-"

    def initialize(self, params):
        info = params.get("clientInfo")
        name = info.get("name") if isinstance(info, dict) else None
        version = info.get("version") if isinstance(info, dict) else None
        self.asking.cancelled()                          # an app that begins anew isn't showing the last question
        self.app = name[:400] if isinstance(name, str) else None
        self.version = version[:100] if isinstance(version, str) else None
        self.form = Q.can_form(params.get("capabilities"))
        self.note_state()
        return super(SetupServer, self).initialize(params)

    def note_state(self):
        """What the version after a switch has to know of this app."""
        os.environ[APP_STATE] = json.dumps({"pid": os.getpid(), "app": self.app, "version": self.version, "form": self.form,
                                            "without": self.asking.without})

    def take_app(self):
        """What note_state() of the version before a switch wrote. The process stays the same one, so its number shows that
        the note is its own and no other program's."""
        with contextlib.suppress(ValueError, TypeError, KeyError):
            got = json.loads(os.environ.pop(APP_STATE, None) or "{}")
            if isinstance(got, dict) and got.get("pid") == os.getpid() and isinstance(got["app"], str):
                self.app = got["app"]
                self.version = got.get("version") if isinstance(got.get("version"), str) else None
                self.form = got.get("form") is True
                n = got.get("without")                   # one that can't be read asks nothing any more
                self.asking.without = n if type(n) is int and n >= 0 else Q.WITHOUT_YES
                self.note_state()

    # the messages that answer a question, and what ends one

    def response(self, msg):
        return self.asking.response(msg)

    def busy_here(self):
        return self.asking.busy()

    def input_over(self):
        self.asking.ended()

    def cancel_call(self, key):
        super(SetupServer, self).cancel_call(key)
        self.asking.cancelled(key)

    def run_tool(self, name, args, call):
        call.lock, call.given_up, call.writing = threading.Lock(), False, False
        result, fields = super(SetupServer, self).run_tool(name, args, call)
        with call.lock:                                  # from here on the call can't write the settings any more
            call.given_up = True
            writing = call.writing
        if writing and fields.get("why") in self._WORDS:
            result["content"][0]["text"] = TEXT_WRITING
        elif fields.get("why") in self._WORDS:           # the search server's words are about searching
            result["content"][0]["text"] = self._WORDS[fields["why"]]
        return result, fields

    def ask(self, tool, args, deadline, call):
        """One call: (the answer's text, 0, "-"). ToolError with one of OWN_TEXTS, or with what the child refused."""
        now = self.clock()
        self.came = [t for t in self.came if now - t < CALLS_S]
        if len(self.came) >= CALLS_MOST:
            raise ToolError("calls", TEXT_CALLS)
        self.came.append(now)
        if TWICE in args:
            raise ToolError("twice", TEXT_TWICE)
        asker = Q.Asker(self.app, self.version, self.form, self.protocol)
        may = self.asking.may(asker) if tool == "setup_apply" else None
        request = json.dumps({"tool": tool, "args": args, "app": self.app, "ask": may is not None}).encode("ascii")
        if len(json.dumps(args)) > REQUEST_MOST:
            raise ToolError("size", TEXT_SIZE)
        before = _profile_bytes()
        got = self.child(request, min(deadline, time.monotonic() + LIMIT_S), call)
        if _profile_bytes() != before:
            raise ToolError("changed", TEXT_CHANGED)
        from hayfind import __version__
        if "version" not in got:                         # it ended without an answer: settings that broke, no memory
            raise ToolError("internal", TEXT_FAILED)
        if got["version"] != __version__:
            raise ToolError("version", TEXT_VERSION)
        if may is not None and got.get("ask") is True:
            return self.question(args["id"], asker, may, call), 0, "-"
        if not isinstance(got.get("text"), str):
            raise ToolError("internal", TEXT_FAILED)
        if not got.get("ok"):
            raise ToolError("refused", got["text"])
        return got["text"], 0, "-"

    def question(self, plan_id, asker, may, call):
        """setup_apply's answer where the app may be asked in. Whatever stands in the way of the question, the app gets the
        line for Terminal, and whatever stands in the way after a yes one sentence that says so: never the reason."""
        from hayfind import facts
        try:
            out = self.asking.run(plan_id, asker, may, call)
        except Q.StillWriting:
            raise ToolError("internal", TEXT_WRITING)    # call.writing is set: run_tool has these words for it
        except (Exception, SystemExit) as e:             # noqa: BLE001
            why = Q.why_word(e)
            facts._log("setup-question", why=why)
            out = {"say": "not_applied"} if isinstance(e, Q.NotApplied) else {
                "say": "apply" if why in Q.ONLY_TERMINAL else "see_all", "id": plan_id}
        if out["say"] in ("applied", "applied_goes_later", "not_applied"):               # after a yes
            return facts.hand_out_done(asker.name, out["say"])
        return facts.hand_out(asker.name, "say", lambda: out)

    def child(self, request, until, call):
        """What the child said, as an object. It is killed when its time is up, the call is cancelled or the app is
        gone, with whatever it started itself."""
        p = subprocess.Popen(child_command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                             env=child_env(), start_new_session=True)
        try:
            while True:
                try:
                    out = p.communicate(request, timeout=0.05)[0]
                    break
                except subprocess.TimeoutExpired:
                    request = None                       # communicate() takes it once and goes on sending it
                    if call.cancel.is_set() or self.closed:
                        raise ToolError("cancelled", TEXT_LONG)
                    if time.monotonic() >= until:
                        raise ToolError("budget", TEXT_LONG)
        finally:
            with contextlib.suppress(OSError):           # also what it left behind when it ended by itself
                os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            for f in (p.stdin, p.stdout):
                with contextlib.suppress(OSError, ValueError):
                    f.close()
        try:
            got = json.loads(out)
        except ValueError:
            got = None
        return got if isinstance(got, dict) else {}


def _profile_bytes():
    try:
        return config.read_bytes()[0]
    except (config.ProfileError, OSError):
        return None


def child_command(what="child"):
    """The server's own Python on this package: never the hayfind command, which could install a new version first."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return [sys.executable, "-I", "-B", "-c", "import sys; sys.path.insert(0, sys.argv[1]); from hayfind.cmd_mcp_setup "
            "import %s; %s()" % (what, what), root]


def child_env():
    env = {k: v for k, v in os.environ.items() if k not in (APP_STATE, SWITCH_STATE)}
    return dict(env, HAYFIND_NO_AUTODEPLOY="1")


class _Lines(object):
    """The app's lines for Server.serve(), each read strictly first: in a request for a tool, a name that stands twice in
    one object makes its arguments {TWICE: true}, where json.loads would silently take the last. It has no fileno(), so
    serve() leaves the waiting, and the switch to a new version, to readline()."""

    def __init__(self, inp, srv, switch):
        self.inp, self.srv, self.switch = inp, srv, switch
        self.fd = _descriptor(inp)
        self.buf, self.ready, self.over = bytearray(), [], False
        self.last = time.monotonic()

    def readline(self):
        if self.fd is None:
            return strict(self.inp.readline())
        while not self.ready and not self.over:
            self.wait()
        if not self.ready:
            return b""
        self.last = time.monotonic()
        return strict(self.ready.pop(0) + b"\n")

    def wait(self):
        ready = select.select([self.fd], [], [], self.switch.poll if self.switch else None)[0]
        if self.switch is not None and not self.buf and self.quiet():
            with contextlib.suppress(Exception):         # a failed check never ends the reading
                self.switch.check()                      # returns unless this process became the new version
        if not ready:
            return
        try:
            chunk = os.read(self.fd, READ_CHUNK)
        except (BlockingIOError, InterruptedError):
            return
        self.over = not chunk
        self.buf.extend(chunk)
        lines = self.buf.split(b"\n")
        self.buf = started(b"" if self.over else lines.pop())
        self.ready += [bytes(x) for x in lines if x.strip()]

    def quiet(self):
        """No call is waiting, running or being answered, and every other line had its time to be answered."""
        s = self.srv
        with s.turn:
            busy = s.closed or s.calls or s.holder is not None or s.busy_here()
        if busy:
            self.last = time.monotonic()
        return not busy and time.monotonic() - self.last >= min(QUIET_S, self.switch.settle)


DEEP = b"[\n"                               # no JSON: serve() answers "Parse error"


def strict(line):
    """`line`, or the same request with {TWICE: true} for its arguments when one name stands twice anywhere in it."""
    try:
        config.parse(b'{"line": ' + line.strip() + b"}", None)
        return line
    except config.ProfileError:
        pass
    try:
        msg = json.loads(line.decode("utf-8"))
    except ValueError:
        return line                                      # serve() says what is wrong with it
    except RecursionError:
        return DEEP                                      # never on to serve(), which might read it, unchecked
    for m in msg if isinstance(msg, list) else [msg]:
        if isinstance(m, dict) and m.get("method") == "tools/call" and isinstance(m.get("params"), dict):
            m["params"]["arguments"] = {TWICE: True}
        elif isinstance(m, dict) and "method" not in m and ("result" in m or "error" in m):
            m["result"] = {TWICE: True}                  # an answer to a question that could be read in two ways is no yes
    try:
        return json.dumps(msg).encode("ascii") + b"\n"
    except RecursionError:
        return DEEP


def cmd_mcp_setup(a):
    if not ASKER.match(a.asker or ""):
        return die(EXIT_USAGE, "--asker takes a name of up to 64 letters, digits and . _ @ + -")
    srv = SetupServer(asker=a.asker, log=not a.no_log, err=sys.stderr)
    inp, out = sys.stdin.buffer, sys.stdout.buffer
    with contextlib.suppress(OSError, ValueError):
        if sys.stdin.isatty():
            sys.stderr.write("hayfind mcp --setup: the setup server for an app on this Mac, reading JSON-RPC messages on "
                             "stdin; the app starts it. Control-D ends it. `hayfind config` shows your settings.\n")
    saved = sys.stdout
    sys.stdout = io.TextIOWrapper(open(os.devnull, "wb"), encoding="utf-8")   # stdout carries only the protocol
    marker = L.use_deploy()                              # keeps the deploy its children read plug-ins from in use
    preload(srv.modules)
    srv.take_app()
    times = switch_times()
    switch = _Switch(srv, marker, take_over(srv, out, times[3]), times)
    try:
        return srv.serve(_Lines(inp, srv, switch), out)
    except KeyboardInterrupt:
        return EXIT_OK
    finally:
        srv.asking.finish()
        L.unmark(marker)
        try:
            sys.stdout.close()
        finally:
            sys.stdout = saved

# ------------------------------------------------------------------ the child: one call


def child():
    """The child's whole life: a request on stdin, {"version", "text", "ok"} on stdout. It ends with its server."""
    parent = os.getppid()
    out = os.fdopen(os.dup(1), "wb")
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, 1)                                     # nothing else that prints reaches the answer
    threading.Thread(target=_watch, args=(parent,), daemon=True).start()
    req = json.loads(sys.stdin.buffer.read())
    _no_writer()
    with contextlib.suppress(Exception, SystemExit):     # settings that can't be used: the answer says so
        L.use_deploy()                                   # plug-ins from hayfind's copies, not from the person's folder
    from hayfind import __version__
    if req.get("ask") and may_ask(req["tool"], req["args"], req["app"]):
        out.write(json.dumps({"version": __version__, "ask": True}).encode("ascii"))
        out.close()
        return
    text, ok = answer(req["tool"], req["args"], req["app"])
    out.write(json.dumps({"version": __version__, "text": text, "ok": ok}).encode("ascii"))
    out.close()
    if req["tool"] == "setup_facts" and ok:
        with contextlib.suppress(OSError):               # a session of its own: the server ends this process's group
            subprocess.Popen(child_command("count"), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)


def count():
    """The life of the process that starts the counting job. Nobody waits for it, and nothing ends it halfway: launchctl
    can take seconds, and a plist it had written and not taken away again would run at the next login."""
    _no_writer()
    with contextlib.suppress(Exception, SystemExit):
        L.use_deploy()
        from hayfind import estimate
        estimate.start_count(estimate.APP)               # at most one an hour; what it counts is estimate's to say


def _watch(parent):
    """Ends this process when its server is gone, however that ended, or its time is up twice over."""
    end = time.monotonic() + 2 * LIMIT_S
    while os.getppid() == parent and time.monotonic() < end:
        time.sleep(0.25)
    os._exit(1)


def _no_writer():
    """Nothing in this process can write the settings from here on, whatever a call leads to."""
    from hayfind import profile_store as S

    def no(*_args, **_more):
        raise RuntimeError("the setup server never writes the settings")
    put = S._put

    def _put(path, blob):
        if os.path.realpath(path) == os.path.realpath(config.place()[0]):
            no()
        return put(path, blob)
    S.mutate = S.create = S._commit = no
    S._put = _put


class Refuse(Exception):
    """The request can't be: the name of a sentence in facts.SAYS, and its arguments."""

    def __init__(self, say, **more):
        Exception.__init__(self, say)
        self.data = dict(more, say=say)


def answer(tool, args, app):
    """(the text the app gets, whether it is an answer and no refusal). Every text goes through facts.hand_out."""
    from hayfind import facts
    ok = [True]

    def out(kind, make):
        def made():
            try:
                return make()
            except (Exception, SystemExit):
                ok[0] = False
                raise
        return facts.hand_out(app, kind, made), ok[0]
    try:
        fields = _input(tool)
        if not isinstance(args, dict) or set(args) - set(fields["properties"]) or set(fields["required"]) - set(args):
            raise Refuse("bad_request")
        kind, make = _HANDLERS[tool](args, app)
        return out(kind, make)
    except Refuse as e:
        return out("say", lambda: e.data)[0], False
    except (Exception, SystemExit) as e:                 # noqa: BLE001  (its words can hold a name: hand_out has others)
        def again(exc=e):
            raise exc
        return out("error", again)


def may_ask(tool, args, app):
    """Whether setup_apply takes this request: then the server goes on, and nothing is handed out here. Any other gets its
    refusal as always."""
    try:
        if tool != "setup_apply" or not isinstance(args, dict) or set(args) != set(_input(tool)["properties"]):
            return False
        _apply(args, app)
        return True
    except (Refuse, Exception, SystemExit):              # noqa: BLE001
        return False


def _describe(_args, _app):
    return "describe", offered


def _overview(_args, _app):
    from hayfind import facts
    return "overview", facts.overview_data


def _facts(_args, _app):
    from hayfind import facts
    return "facts", facts.facts_data


def _suggest(_args, _app):
    from hayfind import suggest
    return "suggest", suggest.data


def _models(_args, _app):
    from hayfind import fit, tiers
    return "models", lambda: fit.report(config.load(), tiers.memsize_bytes(), tiers.free_gib())


def _why(args, _app):
    from hayfind import facts
    said = _text(args["path"])
    return "why", lambda: facts.why_data(said)


def _text(x, most=1024):
    """A text of the request: nothing an app writes may be longer than a path, or hold what no path can."""
    if not isinstance(x, str) or not x.strip() or len(x) > most or "\0" in x or any(0xD800 <= ord(c) < 0xE000 for c in x):
        raise Refuse("bad_folder")
    return x


def _folder(said):
    """(the path to write into the plan, whether the app was shown this folder). An app's word that is no folder it was
    shown and no whole path is refused in the same words whatever it is: F99, a name, ~someone."""
    from hayfind import facts
    real = facts.path_of(_text(said))
    if real is None:
        if said != "~" and not said.startswith(("/", "~/")) or _above_home(said):
            raise Refuse("bad_folder")
        return said, False
    home = config.expand("~").rstrip("/")
    return "~" + real[len(home):] if (real + "/").startswith(home + "/") else real, True


def _above_home(said):
    """Whether this whole path is the disk itself, a folder the home folder is in, or a place in the system's own hidden
    folders that stands for any other. By its words alone, so the answer says nothing about this Mac."""
    def plain(p):
        p, data = unicodedata.normalize("NFC", os.path.normpath(p)).casefold(), "/system/volumes/data"
        return (p[len(data):] or "/") if (p + "/").startswith(data + "/") else p
    p, home = plain(config.expand(said)), plain(config.expand("~"))
    return p in ("/", "/users", "/system", "/system/volumes") or p.startswith("/.") or home.startswith(p + "/")


def _list(args, name):
    got = args.get(name, [])
    if not isinstance(got, list):
        raise Refuse("bad_request")
    return got


def _steps(args):
    """(the steps for plan.prepare(), whether one of them is about something the app can't know, whether one names a
    folder it wasn't shown). What may read something again comes first, so that a plan told step by step begins with it
    too."""
    from hayfind import order, plan, profile_store as S
    settings = args.get("settings", {})
    if not isinstance(settings, dict):
        raise Refuse("bad_request")
    folders, off = _list(args, "folders"), _list(args, "off_list")
    keys = offered()
    wrong = [k for k in settings if k not in keys]
    if wrong:                                            # first of all, and the request with it as a whole
        k = wrong[0]
        if config.schema_entry(k)[1] is None or S.listed(k):
            raise Refuse("no_setting")
        raise Refuse("plan_changes" if len(settings) > 1 or folders or off else "cant_change", key=k)
    if not folders and not off and not settings:
        raise Refuse("bad_request")
    seen, guess, unshown, opens, drops, names, closes = set(), False, False, [], [], [], []

    def once(said):
        if said in seen:                                 # by the word alone: that two words mean one folder is a fact
            raise Refuse("folder_twice")
        seen.add(said)
    for row in folders:
        if not isinstance(row, dict) or "path" not in row or set(row) - {"path", "index", "skip"}:
            raise Refuse("bad_request")
        index, skip = row.get("index"), row.get("skip")
        if index is None and skip is None or index is not None and not isinstance(index, bool) or (
                skip is not None and not (isinstance(skip, list) and all(isinstance(g, str) for g in skip))):
            raise Refuse("bad_request")
        path, known = _folder(row["path"])
        once(row["path"])
        guess, unshown = guess or not known or skip is not None, unshown or not known
        (opens if index else names if index is None else closes).append(
            dict(plan.put_row(path, index, skip), said=row["path"]))
    for said in off:
        path, known = _folder(said)
        once(said)
        guess, unshown = guess or not known, unshown or not known
        drops.append(dict(plan.drop_row(path), said=said))
    sets = []
    for k in sorted(settings, key=lambda k: (not plan.switches_on(k, settings[k]), keys.index(k))):
        v = settings[k]
        if k == "schedule.idle_min_s" and isinstance(v, (int, float)) and not v <= IDLE_MOST:
            raise Refuse("bad_value", key=k)
        if k == "order.first":
            if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
                raise Refuse("bad_value", key=k)
            entries = [(x, True) if x in order.WORDS else _folder(x) for x in v]
            sets.append(dict(plan.set_key(k, [x for x, _known in entries]), said=v))
            guess, unshown = True, unshown or not all(known for _x, known in entries)
        else:
            sets.append(plan.set_key(k, v))
    return opens + drops + names + closes + sets, guess, unshown


def _not_kept(e):
    """The refusal for a plan.Sorry about too much at once or too many plans, None for any other."""
    from hayfind import plan
    say = {"many": ("too_many", plan.OPENS_MOST), "full": ("too_many_plans", plan.PLANS_ALL)}.get(e.why)
    return Refuse(say[0], most=say[1]) if say else None


def _plan(args, app):
    from hayfind import plan, profile_store as S
    seen = S.read()
    if seen.error is not None:
        raise seen.error
    ops, guess, unshown = _steps(args)
    model = next((o for o in ops if o.get("key") == "models.embedder"), {"value": None})
    if model["value"] is not None:
        from hayfind import tiers                        # setup_check_models has the names for people
        model["value"] = next((k for k in tiers.models() if tiers.display_name(k) == model["value"]), model["value"])
        try:
            plan._fits(seen, model["value"])
        except plan.Sorry:
            raise Refuse("no_model")
    if not guess:                                        # what is so already, by a default too, is no step. The schedule's
        ops = [o for o in ops if o["op"] != "set" or o["key"].startswith("schedule.") or (      # defaults hang together
            seen.profile.get(o["key"]) != o["value"])]
        if not ops:
            raise Refuse("no_change")
    try:
        i, p = plan.prepare(ops, _who(app), unshown=unshown)
    except plan.Sorry as e:
        raise _not_kept(e) or Refuse("bad_request")
    except (S.Refused, config.ProfileError) as e:        # the settings themselves are fine: it's a value of this request
        if str(e) == S.TEXT_BOTH:
            raise Refuse("both")
        raise Refuse("bad_value", key=e.key) if e.key in offered() else Refuse("bad_row")
    if p.nothing and not guess:                          # for a guess this would say that it's right
        plan._drop(i, os.environ)
        raise Refuse("no_change")
    return "plan", lambda: plan.told(p, i)


def _undo(_args, app):
    from hayfind import plan
    try:
        i, p = plan.prepare_undo(_who(app))
    except plan.Sorry as e:
        raise {"key": lambda: Refuse("undo_touches", key=e.key), "moved": lambda: Refuse("undo_moved")}.get(
            e.why, lambda: _not_kept(e) or Refuse("no_undo"))()
    return "plan", lambda: plan.told(p, i)


def _apply(args, app):
    """Which plans it takes: those this server prepared for an app of this name. For any other ID, and for a plan that no
    longer fits, the words are the same."""
    from hayfind import plan
    try:
        i = args["id"]
        if not isinstance(i, str) or plan.load(i)["who"] != _who(app):
            raise Refuse("no_plan")
    except plan.Sorry:
        raise Refuse("no_plan")
    return "say", lambda: {"say": "apply", "id": i}


def _who(app):
    from hayfind import facts, plan
    return plan.BY_APP + facts.app_name(app)


_HANDLERS = {"setup_describe": _describe, "setup_overview": _overview, "setup_why": _why, "setup_check_models": _models,
             "setup_facts": _facts, "setup_suggest": _suggest, "setup_plan": _plan, "setup_apply": _apply, "setup_undo": _undo}
