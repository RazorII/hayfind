"""The question the setup server (cmd_mcp_setup.py) puts to the person in the app itself: "apply this change to your
settings?", as MCP's elicitation/create, a window of the app's with Yes and No.

This is the only place where something an app sends changes the person's settings. So:

- Only an app of TESTED is asked anything. That list is empty: until an app has been tried by hand, setup_apply gives the
  line for Terminal, and nothing in the settings, a variable or a request can put an app on it.
- The question is hayfind's own words about the plan, worked out anew here, never something the call said. Where it can't
  hold everything the plan does, or something about the plan isn't sure, or it names a folder this app wasn't shown, there
  is none (for_terminal, why_not): the app then gets one sentence, the same for each such reason, since which it was can
  say something about the person's disk.
- One yes is for one question, and one question for one plan (_Question, plan.ask_once).
- Two questions in a row without a yes are the last on a connection (WITHOUT_YES), and five in a day the last in the app
  until the day is over or a yes came (DAY_MOST). When nobody can say how many there were, there is none.
- After the yes the plan is worked out once more, and anything that isn't as it was leaves the settings as they are.
- The settings are written by this process alone. No option, no variable and no file says "the person said yes".

What a question can be, and what each message does to it:

    state       what comes                                                  state after    what is done
    open        its own answer: accept, with exactly the Yes                answered       "yes": the plan is applied
    open        its own answer: decline, or accept with exactly the No      answered       "no": nothing changes
    open        its own answer: anything else, an error, a cancel           answered       "unclear": nothing changes
    open        an answer with another ID, or none                          open           nothing
    open        the call is cancelled, the app's input ends, it is gone     withdrawn      nothing changes; the app is told
    open        its time is up, by this Mac's clock or by the wall's        ended          nothing changes; the app is told
    answered    anything                                                    answered       nothing
    withdrawn   anything                                                    withdrawn      nothing
    ended       anything                                                    ended          nothing

The first event wins, under one lock. There is no way back to `open`: the next question is another one, with another ID.
"""
from __future__ import annotations

import collections
import contextlib
import importlib
import os
import re
import threading
import time
import types
from datetime import datetime, timedelta

from hayfind import config

# An app that was tried by hand: from which version on, how many seconds it can wait for the answer (ten less than what it
# gives a call), and whether its AI reads the question.
App = collections.namedtuple("App", "since seconds reads")
TESTED = types.MappingProxyType({})        # {the name it gives at initialize: App}

SECONDS_MOST = 100                         # a question's time, whatever an app allows
SECONDS_LEAST = 30                         # with less a person can't read it: no question
AFTER_S = 8                                # from the end of a question's time until the call is answered
BUILD_S = 20.0                             # working the plan out before the question
REMOVE_S = 600                             # how long what goes may wait for an index run to stop
WITHOUT_YES = 2                            # so many questions in a row without a yes, and there are no more here
DAY_MOST, DAY_S = 5, 24 * 3600             # the same for the app on all its connections, and for how long
TEXT_MOST = 3000                           # characters of a question
LINES_MOST = 24                            # and lines: a list as long as that isn't read
PATTERNS_MOST = 3                          # name patterns in one question
PATTERN_MOST, SPACES_MOST = 40, 2          # characters and spaces in one of them: with more it could read as a sentence
FIELD, YES, NO = "choice", "Yes", "No"

ASK = "hayfind asks: apply this change to your settings?"
IF_NOT = "If you didn't expect this question, choose No."
TITLE = "Apply this change?"

# What a plan is worked out and carried out with. All of it is loaded before the question, so that nothing of a version
# installed meanwhile runs after the yes.
MODULES = ("plan", "facts", "estimate", "removal", "models", "infolder", "overview", "when", "setup", "settled",
           "syncs", "moving", "readers.names", "sources", "order", "tiers", "fit", "guard", "locations", "file_links",
           "scheduler", "suggest", "collect", "labels", "denylist", "mentions", "made", "searchlog", "derived", "gpu",
           "redact", "statefolder")


def tested(app):
    """The App `app` (Asker) is, None for any other: the name as it stands in TESTED, a version that is numbers alone and
    old enough, forms, and a protocol that has the question."""
    x = TESTED.get(app.name) if isinstance(app.name, str) else None
    if x is None or not app.form or (app.protocol or "") < "2025-06-18" or x.seconds < SECONDS_LEAST:
        return None
    have, need = _version(app.version), _version(x.since)
    return x._replace(seconds=min(x.seconds, SECONDS_MOST)) if have and need and have >= need else None


def _version(v):
    if not isinstance(v, str) or not re.match(r"\d{1,6}(\.\d{1,6}){0,3}\Z", v, re.ASCII):
        return None
    got = [int(x) for x in v.split(".")]
    return tuple(got + [0] * (4 - len(got)))


Asker = collections.namedtuple("Asker", "name version form protocol")


def can_form(capabilities):
    """Whether an app that says this at initialize shows a form: `elicitation` is {} or names `form`."""
    e = capabilities.get("elicitation") if isinstance(capabilities, dict) else None
    return isinstance(e, dict) and (not e or isinstance(e.get("form"), dict))

# ------------------------------------------------------------------ one question


class _Question(object):
    """One question and what became of it: the table at the top."""

    def __init__(self, seconds):
        self.id = "hayfind-" + os.urandom(16).hex()      # nobody can answer a question they haven't seen
        self.lock = threading.Condition()
        self.state, self.said = "open", None
        self.began = time.monotonic()
        self.until = self.began + seconds
        self.wall = time.time() + seconds + 2            # a Mac that sleeps stops the other clock

    def _late(self):
        return time.monotonic() >= self.until or time.time() >= self.wall

    def _end(self, state, said=None):                    # with the lock held
        if self.state == "open":
            self.state, self.said = state, said
            self.lock.notify_all()

    def answer(self, msg):
        """A message that answers a request came in. Whether it is about this question is the first thing asked."""
        if type(msg.get("id")) is not str or msg["id"] != self.id:
            return
        with self.lock:
            self._end(*("ended",) if self._late() else ("answered", said(msg)))

    def withdraw(self):
        with self.lock:
            self._end("withdrawn")

    def wait(self, gone):
        """Until the question isn't open any more. `gone()`: whether nobody is there to answer it."""
        with self.lock:
            while self.state == "open":
                if gone():
                    self._end("withdrawn")
                elif self._late():
                    self._end("ended")
                else:
                    self.lock.wait(min(0.25, max(0.01, self.until - time.monotonic())))
            return self.state

    def seconds(self):
        return max(1, int(round(self.until - self.began)))


def said(msg):
    """"yes", "no" or "unclear", of the message that answers a question. Only what is exactly the yes is one."""
    got = msg.get("result")
    if msg.get("jsonrpc") != "2.0" or set(msg) != {"jsonrpc", "id", "result"} or not isinstance(got, dict):
        return "unclear"
    action, content = got.get("action"), got.get("content")
    if action == "decline":
        return "no"
    if action != "accept" or not isinstance(content, dict) or set(content) != {FIELD}:
        return "unclear"
    v = content[FIELD]
    return "unclear" if type(v) is not str else "yes" if v == YES else "no" if v == NO else "unclear"


def request(q, text, protocol):
    """The elicitation/create for the question `q`. Nothing is chosen beforehand."""
    params = {"message": text, "requestedSchema": {
        "type": "object", "properties": {FIELD: {"type": "string", "title": TITLE, "enum": [YES, NO]}},
        "required": [FIELD]}}
    if protocol >= "2025-11-25":
        params["mode"] = "form"
    return {"jsonrpc": "2.0", "id": q.id, "method": "elicitation/create", "params": params}

# ------------------------------------------------------------------ what is asked


class NoQuestion(Exception):
    """There is none, or its yes counts for nothing any more. The reason is a word of this file, for the local log."""


class NotApplied(NoQuestion):
    """The answer was yes, and the settings are as they were all the same. With the reason, as above."""


class StillWriting(Exception):
    """The settings are being written, and the call's time is up: nobody can say yet that nothing has changed."""


Asked = collections.namedtuple("Asked", "body plan text")


def words(p, plan_id, env):
    """(the question about the plan `p`, whether it says everything). What is read from now on comes first, in the
    sentence Terminal has above its question, then the lines of the plan as Terminal shows them."""
    from hayfind import facts, plan
    lines, full = facts.for_question(plan.told(p, plan_id, env))
    lines = [x.strip() for s in lines for x in s.split("\n") if x.strip()]
    first = plan.reads_now(p)
    lines = ([first] if first else []) + lines
    return "\n".join([ASK, ""] + lines + ["", IF_NOT]), full and bool(lines) and len(lines) <= LINES_MOST


def prepare(plan_id, app, env):
    """What would be asked about the plan now: Asked. NoQuestion where why_not() has a reason. It looks at the disk (lstat
    and readlink) and at the index, and walks through no folder."""
    from hayfind import estimate, plan
    from hayfind import profile_store as store
    body = plan.load(plan_id, env)
    why = for_terminal(body)                             # before anything asks the disk about a folder of the plan
    if why:
        raise NoQuestion(why)
    counts = estimate.read_counts(env)
    if counts is None or not 0 <= time.time() - _number(counts.get("at")) < plan.DAY:
        counts = {}
    seen = store.read(env=env)
    model = any(op.get("key") == "models.embedder" for op in body["ops"])
    if seen.error is not None or not same_ground(seen.profile.data, model):
        raise NoQuestion("other-settings")
    p = plan.for_apply(body, env, counts)
    if p.nothing:
        raise NoQuestion("nothing")
    text, full = words(p, plan_id, env)
    why = why_not(body, p, text, full, counts, app, env)
    if why:
        raise NoQuestion(why)
    return Asked(body, p, text)


def for_terminal(body):
    """What the plan's file alone says against a question: a word for the reason, or None."""
    from hayfind import facts, plan
    if body["ops"] == plan.TAKE_BACK:                    # an undo can bring back whatever the settings had
        return "takes-back"
    if body.get("unshown") is not False:                 # also a plan of a version that didn't write this down
        return "no-token"
    patterns = [g for op in body["ops"] for g in op.get("skip") or ()]
    if len(patterns) > PATTERNS_MOST or any(
            len(facts.clean(g)) > PATTERN_MOST or sum(c.isspace() for c in g) > SPACES_MOST for g in patterns):
        return "patterns"                                # the only words of an app's that a question would show
    return None


def _number(v):
    return v if type(v) in (int, float) else float("nan")


def same_ground(data, model):
    """Whether the settings differ from those this process began with only in what this server changes itself: from the
    rest hayfind.common made its paths when it was loaded. With `model` the model has to be the same one, too."""
    from hayfind import common, profile_store as store
    free = [k for k in store.SETUP_KEYS if not (model and k == "models.embedder")] + ["suggest.share"]

    def rest(d):
        return {k: v for k, v in _flat(d).items() if not any(k == x or k.startswith(x + ".") for x in free)}
    was = common.PROFILE.data
    return (was.get("locations") is None) == (data.get("locations") is None) and rest(was) == rest(data)


def _flat(d, at=""):
    out = {}
    for k, v in d.items():
        out.update(_flat(v, at + k + ".") if isinstance(v, dict) and v else {at + k: v})
    return out


def why_not(body, p, text, full, counts, app, env):
    """What for_terminal() can't see: a word for the reason why the plan is for Terminal alone, None when the question may
    be asked. `app` is the App."""
    from hayfind import common, estimate, facts, plan
    opens = [i for i in p.items if i.get("opens")]
    if p.first or p.rules and p.new.get("locations") is None:
        return "old-list"
    if p.back or p.broken or p.move or any(i["what"] in ("old_form", "moved", "stays_out") for i in p.items):
        return "takes-back"
    if "unknown" in p.asks or p.count is not None and p.count.unsure or (
            p.rules and p.count is None and common.P.index_db.exists()):
        return "not-counted"
    if p.only_here:
        return "only-here"
    for path in [op["path"] for op in body["ops"] if op.get("path")]:
        if estimate.folder_in(counts, path, env).get("link") is not False or estimate.way(path, env).link is not False:
            return "link"
    if any(i["what"] == "leads_to" for i in p.items):
        return "link"
    if any(i.get("path") is not None and i.get("n") is None or i.get("access") is False or i.get("only_person")
           or i["what"] in ("names_in", "folders_in", "marker_in") for i in opens):
        return "no-count"
    if any(i["what"] in ("cannot_tell_after", "later") for i in p.items):
        return "not-sure"
    if app.reads and (facts.level() != facts.NAMES or any(     # what it may not be told in the chat isn't asked either
            op.get("skip") is not None or op.get("key") == "order.first" for op in body["ops"])
            or not facts.all_by_name(plan.told(p, None, env), env)):
        return "ai-reads"
    if not full:
        return "not-everything"
    if len(text) > TEXT_MOST:
        return "too-long"
    if any(0xD800 <= ord(c) < 0xE000 for c in text):
        return "no-text"
    return None


def same(a, b):
    """Whether the yes to `a` is one to `b`, worked out after it."""
    return (a.body, a.text, a.plan.count) == (b.body, b.text, b.plan.count) and a.plan.same_as(b.plan)

# ------------------------------------------------------------------ the call


# The reasons that say nothing about the plan: the app gets the line that a plan is applied in Terminal, not that
# there is more in it than the chat shows.
ONLY_TERMINAL = ("asked", "many", "no-record")


class Asking(object):
    """What a SetupServer has of this file: the question that is open, what is still being taken out, how many questions
    in a row had no yes."""

    def __init__(self, srv):
        self.srv = srv
        self.lock = threading.Lock()                     # for the fields below; nothing else is waited for under it
        self.open = None                                 # (the _Question, its call)
        self.over = False                                # the app's input ended: nobody can answer any more
        self.without = 0
        self.taking_out = None                           # the thread that carries a plan out

    def busy(self):
        t = self.taking_out
        return self.open is not None or t is not None and t.is_alive()

    def response(self, msg):
        """Server.response(): every message that answers a request ends here, and goes to nobody but the open question."""
        if not isinstance(msg, dict) or "method" in msg or not ("result" in msg or "error" in msg):
            return False
        with self.lock:
            now = self.open
        if now is not None:
            now[0].answer(msg)
        return True

    def cancelled(self, key=None):
        """The app cancelled the call `key`, or (None) nothing more can come from it."""
        with self.lock:
            now = self.open
        if now is not None and (key is None or now[1].key == key):
            now[0].withdraw()

    def ended(self):
        with self.lock:
            self.over = True
        self.cancelled()

    def may(self, app):
        """The App to ask in, None when this connection gets no question, whatever the plan is."""
        if self.without >= WITHOUT_YES or self.over or self.busy():
            return None
        return tested(app)

    def gone(self, call):
        return call.cancel.is_set() or self.srv.closed or self.over

    def run(self, plan_id, asker, app, call):
        """Asks and, after a yes, applies: the name of the sentence in facts.SAYS and its arguments. NoQuestion, or
        whatever else went wrong, leaves the settings as they are; so does everything up to _carry()'s gate, which is
        NotApplied when the answer was yes."""
        for name in MODULES:
            importlib.import_module("hayfind." + name)
        from hayfind import facts, infolder, plan
        env, began = dict(os.environ), time.monotonic()
        try:
            many = facts.unanswered(asker.name, DAY_S, env) >= DAY_MOST
        except (Exception, SystemExit) as e:             # noqa: BLE001  (then nobody can say how many there were)
            raise NoQuestion("no-record") from e
        if many:
            raise NoQuestion("many")

        def look():
            return prepare(plan_id, app, env)
        first = infolder.in_time("the question's plan", look, BUILD_S)
        took = time.monotonic() - began
        end = call.came + app.seconds                    # the app counts from the call, not from the question
        left = end - took - time.monotonic()             # what the second look needs comes off
        if left < SECONDS_LEAST:
            raise NoQuestion("no-time")
        if self.gone(call) or not plan.ask_once(plan_id, env):
            raise NoQuestion("asked")
        noted = facts.ask(asker.name, DAY_MOST, DAY_S, env)
        if noted is None:                                # another connection's question came between
            raise NoQuestion("many")
        facts.note_handed_out(asker.name, first.text, "the question", env=env)
        q = self._ask(first.text, left, asker, call)
        said_ = q.said if q.state == "answered" else "none"
        self.without = 0 if said_ == "yes" else self.without + 1
        self.srv.note_state()
        with contextlib.suppress(Exception):             # it stays noted without an answer, which counts as no yes
            facts.answered(noted, said_ if said_ in ("yes", "no") else "none", env)
        kept = {"id": plan_id, "until": _kept_until(first.body, plan)}
        if q.state == "withdrawn":                       # the call gets no answer, or nobody is there to read one
            return dict(kept, say="answer_unclear")
        if q.state == "ended":
            return dict(kept, say="answer_none", seconds=q.seconds())
        if said_ != "yes":
            return dict(kept, say="answer_no" if said_ == "no" else "answer_unclear")
        limit = min(call.came + app.seconds + AFTER_S, call.deadline)
        try:
            second = infolder.in_time("the question's plan", look, max(0.1, limit - time.monotonic()))
            if not same(first, second):
                raise NoQuestion("changed")
            whole = self._carry(second.plan, asker, call, limit, env)
        except StillWriting:
            raise
        except (Exception, SystemExit) as e:             # noqa: BLE001  (each of them leaves the settings as they are)
            raise NotApplied(why_word(e)) from e
        with contextlib.suppress(OSError):               # it can't be applied again anyway: the settings are others now
            plan._drop(plan_id, env)
        return {"say": "applied" if whole else "applied_goes_later"}

    def _ask(self, text, seconds, asker, call):
        q = _Question(seconds)
        with self.lock:
            if self.open is not None or self.over:
                raise NoQuestion("asked")
            self.open = (q, call)
        try:
            self.srv.write(request(q, text, asker.protocol))
            if q.wait(lambda: self.gone(call)) != "answered":
                self.srv.write({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {
                    "requestId": q.id, "reason": "hayfind doesn't wait for the answer any more"}})
        finally:
            with self.lock:
                self.open = None
        return q

    def _carry(self, p, asker, call, limit, env):
        """Writes the settings and takes out what goes. True when both are done; False when the settings are written and
        the rest is still going on in a thread of its own, or stays for the next index run. It raises only when the settings
        stay as they were."""
        from hayfind import facts, plan
        box, wrote, done = {}, threading.Event(), threading.Event()

        def gate():
            """The last moment at which nothing has changed: right before the write, with the settings' lock held."""
            with call.lock:
                if call.given_up or self.gone(call) or time.monotonic() >= limit:
                    raise NoQuestion("too-late")
                call.writing = True

        def work():
            try:
                box["out"] = plan.carry_out(p, plan.BY_APP + facts.app_name(asker.name), "", say=_quiet, env=env,
                                            gate=gate, wrote=wrote.set, wait=REMOVE_S)
            except BaseException as e:                   # noqa: BLE001  (it goes on in the thread that waits)
                box["err"] = e
            finally:
                done.set()
        t = threading.Thread(target=work, name="hayfind-setup-apply")
        t.daemon = True
        self.taking_out = t
        t.start()
        while not done.wait(0.05):
            if time.monotonic() >= limit and (wrote.is_set() or not call.writing):
                break
        if not done.is_set() and not wrote.is_set():     # it waits for another program that has the settings
            with call.lock:
                if not call.writing:
                    call.given_up = True                 # and gate() stops it when its turn comes
                    raise NoQuestion("too-late")
            wrote.wait(max(0.0, call.deadline - time.monotonic()))
            if not done.is_set() and not wrote.is_set():
                raise StillWriting()
        e = box.get("err")
        if not (wrote.is_set() or call.writing and plan.written(p, env)):
            raise e if isinstance(e, Exception) else NoQuestion("not-written")
        out = box.get("out")
        return done.is_set() and e is None and (out is None or out.done and not sum(out.held.values()))

    def finish(self, seconds=5.0):
        """When the server ends: what is being taken out gets a little time. The next index run does the rest."""
        t = self.taking_out
        if t is not None:
            t.join(seconds)


def _quiet(_line):
    """What plan.carry_out() says to a person at a terminal: nobody is there, and the words hold a folder's name."""


def _kept_until(body, plan):
    return (datetime.fromtimestamp(body["at"]).astimezone() + timedelta(seconds=plan.DAY)).isoformat(timespec="seconds")


def why_word(e):
    """What went wrong, for the local log: a word of this file, or the class of the exception."""
    return e.args[0] if isinstance(e, NoQuestion) and e.args else type(e).__name__
