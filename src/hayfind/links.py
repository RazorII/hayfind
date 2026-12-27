"""links.py: the open link and the place a plug-in's link hook gives a result in `hayfind mcp` (docs/contracts.md,
part 2: plug-ins), and that command's one plug-in loader.

  Plugins     the one loader of a process: a daemon thread that makes every call `hayfind mcp` makes into
              hayfind.sources (the reader names, the sources a search names, a reader's spec, and so the
              registry's rebuild after a profile or plug-in folder changed) and collects the link hooks. So no
              thread that answers a call imports a plug-in or waits on the registry's lock, and no two threads
              import one: registry.load_plugin_modules puts a module into sys.modules before it has run, and a
              second loader beside it would take that half-run module and miss its hooks for good. A caller waits
              for an answer until LOAD_WAIT_S after the first load began, or LOAD_WAIT_S after it asked once that
              load is done; past that it goes on without one (the tool list then says the sources can't be listed
              right now), and the loader goes on; a search waits no later than SPARE_S before its call's deadline,
              and then sends the words it was given. A caller that finds the thread held past LOAD_WAIT_S by an
              earlier call doesn't wait at all.
  for_answer  the links of one answer: none while the loader hasn't collected the link hooks yet, so no answer
              waits for the load and, with no link hook installed, the call log's line is the one before link
              hooks; once it has, one daemon worker builds each result's LinkHit (its source object looked up
              through the loader) and asks the hooks in order, LINK_BUDGET_S in all and never past the call's
              deadline less a second. A hook that raises (any exception, SystemExit and KeyboardInterrupt
              included: no real interrupt comes to that thread), or answers anything but None or an OpenLink
              check() accepts, gives that result no link, and the next hook is asked; a hook the worker is still
              inside, or whose answer it is still checking, when the time is up is never asked again in this
              process (its thread is left to end on its own); results the worker didn't reach get none.
              Whatever goes wrong, the answer goes out without links. What it reports for the call log is a count
              and one word (PROBLEMS), never a url, a place, a path, an id or an exception's text.
  use_deploy  where `hayfind mcp` reads the plug-ins from: the deploy's copies when the state folder's deploy copied
              the profile's plug-in folders (its code link resolved once, config.use_state_deploy), else the
              profile's folders; while it reads a deploy's copies it marks that code folder in use, as the server
              and the jobs do (run/code-inuse/<folder>.<pid>), so a deploy meanwhile doesn't prune it, and the
              marker goes at exit (unmark). When the marker can't be written the copies are read all the same.
  check       an OpenLink as a front end may show it, or None: an OpenLink itself (no subclass) whose two fields
              are str (no subclass either), each read once; the url at most 2,048 characters in all, a lowercase
              ASCII scheme other than file, javascript, data and vbscript, and only ASCII letters, digits and
              -._~:/?#@!$&*+,;= and %, so never a format character; the place in one line (white space folded
              to one space), without other control characters, without format characters (a direction mark or
              override, a zero-width space, a tag) but the two joiners an emoji's parts and some scripts' letters
              need (_JOINERS), without half of a UTF-16 pair, NFC, cut to 2,048 characters with an ellipsis and
              checked again as cut; a
              url past its 2,048 characters, or a place past READ_MOST times its 2,048, is refused before
              anything reads it; and in neither field a file: link (_FILE_LINK: file: and two slashes, or file:
              starting a word and then a slash, a backslash or a drive letter; in the place also file: starting a
              word and then anything but white space, _FILE_WORD; in the place looked for once percent escapes and
              character references are decoded, format characters taken out, compatibility forms and look-alike
              slashes and colons folded, and case ignored, so no spelling hides one).

stdlib only; runs on /usr/bin/python3 3.9. Importing it does no I/O.
"""
from __future__ import annotations

import atexit
import copy
import html
import os
import re
import threading
import time
import unicodedata
from urllib.parse import unquote

from hayfind import common as C
from hayfind.file_links import URL_MOST
from hayfind.hooks import LinkHit, OpenLink

LOAD_WAIT_S = 12            # how long a call waits for the plug-ins, counted from when their load began
LINK_BUDGET_S = 1.0         # the hooks' time for one answer, in all
SPARE_S = 2.0               # what a search keeps of its call's time for the server when it waits for the names
WHERE_MOST = 2048
READ_MOST = 4               # a place longer than this many times WHERE_MOST is refused unread (a url past URL_MOST is)
PROBLEMS = ("slow", "failed", "refused", "budget")    # the call log's word, the first that arose here
_URL = re.compile(r"[a-z][a-z0-9+.-]{0,31}:[A-Za-z0-9\-._~:/?#@!$&*+,;=%]+\Z")
_NO_SCHEMES = ("file", "javascript", "data", "vbscript")
_SURROGATE = re.compile("[%s-%s]" % (chr(0xD800), chr(0xDFFF)))
_JOINERS = frozenset((chr(0x200C), chr(0x200D)))      # the format characters a place may hold
# A file: link in a field's _view: file: and two slashes anywhere, or file: starting a word and then a slash, a
# backslash, one of them percent-encoded, or a drive letter and its colon (white space between counts for nothing).
_FILE_LINK = re.compile(r"file:\s*[/\\]{2}|(?<![a-z0-9])file:\s*(?:[/\\]|%2f|%5c|[a-z]:)")
# In a place also file: starting a word and then anything but white space (file:x, file:~/x, file:..): a URL parser
# reads each as a file link. A place has no other use for it; "file: x" stays words.
_FILE_WORD = re.compile(r"(?<![a-z0-9])file:\S")
# Slashes and colons that NFKC leaves as they are, as the character they look like.
_LOOK_ALIKES = {0x2215: "/", 0x2044: "/", 0x29F8: "/", 0x2571: "/", 0x2216: "\\", 0x29F5: "\\", 0x29F9: "\\",
                0x2572: "\\", 0x2236: ":", 0xA789: ":"}


def _now():
    return time.monotonic()


class NotNow(Exception):
    """The loader has no answer within the wait."""


class _Job(object):
    """One call the loader's thread makes: `fn` and its value or error, `done` once it has run, and `until`, how
    long a caller waits for it."""

    def __init__(self, key, fn, until):
        self.key = key
        self.fn = fn
        self.until = until
        self.done = threading.Event()
        self.value = None
        self.error = None


class Plugins(object):
    """The loader (the module doc). start() begins the load: the reader names (which builds the registry and
    imports the plug-in readers) and then the link hooks; `loaded` is set once both are done. `hooks` are the link
    hooks it found, `problems` what it couldn't load (never shown)."""

    def __init__(self):
        self._cv = threading.Condition()
        self._queue = []
        self._pending = {}
        self._running = None                 # (job, when it started)
        self._thread = None
        self.began = None
        self.loaded = threading.Event()
        self.hooks = []
        self.problems = []
        self._told = False                   # the load's problems are in a call log line
        self._benched = set()                # id() of each hook that ran out of time

    def start(self):
        """Starts the loader's thread and the load, once; later calls do nothing."""
        with self._cv:
            if self._thread is not None:
                return
            self.began = _now()
            job = _Job("load", self._load, self.began + LOAD_WAIT_S)
            self._queue.append(job)
            self._pending[job.key] = job
            th = threading.Thread(target=self._serve, name="hayfind-mcp-plugins")
            th.daemon = True
            self._thread = th
        th.start()

    def _serve(self):
        while True:
            with self._cv:
                while not self._queue:
                    self._cv.wait()
                job = self._queue.pop(0)
                self._running = (job, _now())
            try:
                job.value = job.fn()
            except BaseException as e:                  # noqa: BLE001  (handed to whoever asked)
                job.error = e
            with self._cv:
                self._running = None
                if self._pending.get(job.key) is job:
                    del self._pending[job.key]
            job.done.set()

    def _load(self):
        from hayfind import hooks
        from hayfind import sources as S
        try:
            S.names()
        except BaseException:                           # noqa: BLE001  (the tool list says so when it asks)
            pass
        try:
            found, problems = hooks.collect("link", S.plugin_paths())
        except BaseException:                           # noqa: BLE001
            found, problems = [], ["the link hooks can't be collected"]
        self.hooks = list(found)
        self.problems = list(problems)
        self.loaded.set()

    def ask(self, key, fn, wait=None):
        """fn()'s value, run in the loader's thread; its exception raised here. A call with the same key that is
        still waiting to run or running is shared. NotNow when it has no value in time: by LOAD_WAIT_S after the
        load began while that load runs, else LOAD_WAIT_S after the call was asked, and within `wait` seconds when
        that is given; at once when an earlier call has held the thread for LOAD_WAIT_S already."""
        self.start()
        now = _now()
        with self._cv:
            running = self._running
            if running is not None and running[0].key != key and now - running[1] >= LOAD_WAIT_S:
                raise NotNow()
            job = self._pending.get(key)
            if job is None:
                until = self.began + LOAD_WAIT_S if not self.loaded.is_set() else now + LOAD_WAIT_S
                job = _Job(key, fn, until)
                self._queue.append(job)
                self._pending[key] = job
                self._cv.notify_all()
        limit = job.until if wait is None else min(job.until, now + wait)
        if not job.done.wait(max(0.0, limit - _now())):
            raise NotNow()
        if job.error is not None:
            if isinstance(job.error, KeyboardInterrupt):    # a plug-in's own: a real one comes to the main thread
                raise NotNow()
            raise job.error
        return job.value

    def names(self):
        """The installed sources (sources.names()), or None when the readers can't be loaded, or not in time."""
        from hayfind import sources as S
        try:
            return list(self.ask("names", lambda: list(S.names())))
        except KeyboardInterrupt:
            raise
        except BaseException:                           # noqa: BLE001  (NotNow, a broken plug-in, a bad profile)
            return None

    def sources(self, words, deadline=None):
        """cmd_search.parse_sources(words) for a search's source words (each word no installed reader answers to
        goes to the server as given, which checks it): the readers' names in the order given, each once, or every
        installed source when none is given; None when not in time, and with the call's `deadline` given, never
        later than SPARE_S before it, so the search still has its time with the server. Its RegistryError and
        ValueError are raised here as it raises them."""
        from hayfind import cmd_search as CS
        given = list(words)
        wait = None if deadline is None else max(0.0, deadline - SPARE_S - _now())
        try:
            return self.ask(("sources",) + tuple(given), lambda: CS.parse_sources(given, known=lambda: given), wait)
        except NotNow:
            return None

    def result_fields(self, names, wait):
        """{source: its reader's result_field, or None} for these source names, through the loader."""
        from hayfind import sources as S

        def look():
            out = {}
            for n in names:
                sp = S.spec(n)
                f = getattr(sp, "result_field", None) if sp is not None else None
                out[n] = f if isinstance(f, str) and f else None
            return out
        return self.ask(("fields",) + tuple(names), look, wait)

    def bench(self, hook):
        with self._cv:
            self._benched.add(id(hook))

    def benched(self, hook):
        with self._cv:
            return id(hook) in self._benched

    def tell_problems(self):
        """"failed" once, on the first answer after a load that had problems and found a link hook; None after
        that and otherwise, so with no link hook installed the call log's line stays as it was."""
        with self._cv:
            if self.loaded.is_set() and self.problems and self.hooks and not self._told:
                self._told = True
                return "failed"
        return None


_SHARED = []
_SHARED_LOCK = threading.Lock()


def shared():
    """This process's one loader, made on first use (`hayfind mcp` starts it when it starts serving)."""
    with _SHARED_LOCK:
        if not _SHARED:
            _SHARED.append(Plugins())
        return _SHARED[0]

# ------------------------------------------------------------------ the deploy's copies


def use_deploy():
    """Points this process's plug-in folders at the deploy's copies (the module doc), before anything loads one.
    The marker's path while it reads a deploy's copies, else None: the state folder's deploy copied none of the
    profile's plug-in folders (they are read where they are then), or the marker couldn't be written. In that case
    the copies are read all the same, since the profile's folders are what this switch keeps the app from reading;
    a deploy may then prune that code folder once three newer ones exist, which costs only the plug-in readers of
    a later rebuild (the link hooks, and the readers already loaded, keep working)."""
    from hayfind import config
    switch = getattr(config, "use_state_deploy", None)
    if switch is None:
        return None
    try:
        code = switch(str(C.HOME))
        if not code or not config.deployed_plugins():
            return None
        marker = os.path.join(str(C.P.run), "code-inuse", "%s.%d" % (os.path.basename(code), os.getpid()))
        from hayfind import statefolder as SF
        SF.make(os.path.dirname(marker), C.HOME)          # run/ and run/code-inuse/, each 0700
        os.close(os.open(marker, os.O_WRONLY | os.O_CREAT, 0o600))
    except Exception:                                   # noqa: BLE001  (no marker; the switch stays as it is)
        return None
    atexit.register(unmark, marker)
    return marker


def unmark(marker):
    """Takes the in-use marker away (again is harmless)."""
    if marker:
        try:
            os.unlink(marker)
        except OSError:
            pass

# ------------------------------------------------------------------ the checks


def _view(text):
    """`text` as _FILE_LINK is looked for in it: percent escapes and character references decoded (up to three
    layers deep), without format characters (a zero-width space, a joiner, a direction mark), compatibility forms
    folded (NFKC: a full-width letter, a ligature), look-alike slashes and colons as theirs, in lower case."""
    for _ in range(3):
        plain = html.unescape(unquote(text))
        if plain == text:
            break
        text = plain
    text = "".join(ch for ch in text if unicodedata.category(ch) != "Cf")
    return unicodedata.normalize("NFKC", text).lower().translate(_LOOK_ALIKES)


def _url_ok(url):
    if url == "":
        return True
    if len(url) > URL_MOST or not _URL.match(url):
        return False
    return url.split(":", 1)[0] not in _NO_SCHEMES and not _FILE_LINK.search(url.lower())


def _where(where):
    """The place as a front end shows it, or None when it is refused: checked whole and, when it is cut, as cut,
    since the ellipsis follows what stands at the cut."""
    if where == "":
        return ""
    if len(where) > READ_MOST * WHERE_MOST:            # far too much: nothing of it is read
        return None
    if _SURROGATE.search(where):
        return None
    for ch in where:
        cat = unicodedata.category(ch)
        if (cat == "Cc" and not ch.isspace()) or (cat == "Cf" and ch not in _JOINERS):
            return None
    text = unicodedata.normalize("NFC", " ".join(where.split()))
    shown = [text]
    if len(text) > WHERE_MOST:
        shown.append(text[:WHERE_MOST - 1].rstrip() + "…")
    for each in shown:
        view = _view(each)
        if _FILE_LINK.search(view) or _FILE_WORD.search(view):
            return None
    return shown[-1]


def check(answer):
    """The OpenLink a front end shows for a hook's answer (its place folded, NFC and cut), or None when the answer
    is refused: anything but an OpenLink itself, a field that isn't a str itself, or a field the module doc's rules
    refuse. Each field is read once, so what is checked is what prints. An answer with neither field comes back as
    it is (the caller takes it as None)."""
    if type(answer) is not OpenLink:
        return None
    url, where = answer.url, answer.where
    if type(url) is not str or type(where) is not str:
        return None
    if not _url_ok(url):
        return None
    where = _where(where)
    if where is None:
        return None
    return OpenLink(url=url, where=where)

# ------------------------------------------------------------------ one answer's links


def _text(v):
    return "" if v is None else C.nfc(v if isinstance(v, str) else "%s" % (v,))


def _root():
    """The first root as the files reader reads it, "" when the profile names none."""
    r = C.FIRST_ROOT
    return "" if str(r) == str(C.NO_ROOT) else C.nfc(str(r))


def hit_for(r, field, root):
    """The LinkHit for result (or document) `r`, with a copy of its source object under `field`."""
    info = r.get(field) if field else None
    full, path = r.get("full_path"), _text(r.get("path"))
    if path and not path.startswith("/") and isinstance(full, str) and full.endswith("/" + path):
        root = full[:-len(path) - 1] or "/"              # as the server has it now: this process may be older
    return LinkHit(source=_text(r.get("source")), doc_id=_text(r.get("doc_id")), path=path,
                   root=root, info=copy.deepcopy(info) if isinstance(info, dict) else None)


class _Answer(object):
    """What the worker of one answer and the thread waiting on it share."""

    def __init__(self, results):
        self.results = results
        self.lock = threading.Lock()
        self.over = False                   # the time is up: the worker asks no more hooks
        self.inside = None                  # the hook the worker is inside
        self.links = {}
        self.problems = set()
        self.done = threading.Event()


def _work(plugins, st, end):
    try:
        hooks = list(plugins.hooks)
        if not hooks:
            return
        names = sorted({r.get("source") for r in st.results if isinstance(r.get("source"), str)})
        try:
            fields = plugins.result_fields(names, max(0.0, end - _now()))
        except BaseException:                           # noqa: BLE001  (no source object then)
            fields = {}
        root = _root()
        for i, r in enumerate(st.results):
            for h in hooks:
                with st.lock:
                    if st.over:
                        return
                    if plugins.benched(h):
                        continue
                    st.inside = h
                failed = False
                try:
                    got = h.link(hit_for(r, fields.get(r.get("source")), root))
                    ok = None if got is None else check(got)    # checking its answer is the hook's time too
                except BaseException:                   # noqa: BLE001  (SystemExit and KeyboardInterrupt too: no
                    got, ok, failed = None, None, True  # real interrupt comes to this thread; never its text)
                with st.lock:
                    st.inside = None
                    if st.over:
                        return
                if failed:
                    st.problems.add("failed")
                    continue
                if got is None:
                    continue
                if ok is None:
                    st.problems.add("refused")
                    continue
                if not ok.url and not ok.where:
                    continue
                st.links[i] = ok
                break
    except BaseException:                               # noqa: BLE001  (nothing of it reaches stderr)
        st.problems.add("failed")
    finally:
        st.done.set()


def for_answer(results, deadline, plugins=None):
    """({index in results: OpenLink}, links, problem) for one answer's results (search results, or a read's one
    document): `links` the number that got a link or a place, None when no link hook is installed (or none is
    known yet: an answer never waits for the load); `problem` one of PROBLEMS, or None. Never raises
    (KeyboardInterrupt aside)."""
    try:
        return _for_answer(list(results or []), deadline, plugins if plugins is not None else shared())
    except KeyboardInterrupt:
        raise
    except BaseException:                               # noqa: BLE001  (the answer goes out without links)
        return {}, None, "failed"


def _pick(problems):
    for w in PROBLEMS:
        if w in problems:
            return w
    return None


def _for_answer(results, deadline, plugins):
    plugins.start()
    if not plugins.loaded.is_set():                     # the hooks aren't known yet: no links, and no wait
        return {}, None, None
    told = plugins.tell_problems()
    installed = bool(plugins.hooks)
    if not results or not installed:
        return {}, (0 if installed else None), told
    now = _now()
    left = deadline - 1.0 - now                         # never past the call's deadline less a second
    if left < LINK_BUDGET_S:
        return {}, (0 if installed else None), _pick({"budget", told} - {None})
    end = now + LINK_BUDGET_S
    st = _Answer(results)
    th = threading.Thread(target=_work, args=(plugins, st, end), name="hayfind-mcp-links")
    th.daemon = True
    th.start()
    st.done.wait(max(0.0, end - _now()))
    with st.lock:
        st.over = True
        if st.inside is not None:
            plugins.bench(st.inside)
            st.problems.add("slow")
        elif not st.done.is_set():
            st.problems.add("budget")
        got = dict(st.links)
        problems = set(st.problems)
    problems.add(told)
    return got, len(got), _pick(problems)
