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
              right now), and the loader goes on. A caller that finds the thread held past LOAD_WAIT_S by an
              earlier call doesn't wait at all.
  for_answer  the links of one answer: one daemon worker builds each result's LinkHit (its source object
              looked up through the loader) and asks the hooks in order, LINK_BUDGET_S in all and never past the
              call's deadline less a second. A hook that raises (any exception but KeyboardInterrupt), or answers
              anything but None or an OpenLink check() accepts, gives that result no link, and the next hook is
              asked; a hook the worker is still inside when the time is up is never asked again in this process
              (its thread is left to end on its own); results the worker didn't reach get none. Whatever goes
              wrong, the answer goes out without links. What it reports for the call log is a count and one word
              (PROBLEMS), never a url, a place, a path, an id or an exception's text.
  use_deploy  where `hayfind mcp` reads the plug-ins from: the deploy's copies when the state folder's deploy copied
              the profile's plug-in folders (its code link resolved once, config.use_state_deploy), else the
              profile's folders; while it reads a deploy's copies it marks that code folder in use, as the server
              and the jobs do (run/code-inuse/<folder>.<pid>), so a deploy meanwhile doesn't prune it, and the
              marker goes at exit (unmark).
  check       an OpenLink as a front end may show it, or None: the url at most 2,048 characters in all, a
              lowercase ASCII scheme other than file, javascript, data and vbscript, and only ASCII letters, digits
              and -._~:/?#@!$&*+,;= and %; the place in one line (white space folded to one space), without
              file:// in any case, without other control characters or half of a UTF-16 pair, NFC, cut to 2,048
              characters with an ellipsis.

stdlib only; runs on /usr/bin/python3 3.9. Importing it does no I/O.
"""
from __future__ import annotations

import atexit
import copy
import os
import re
import threading
import time
import unicodedata

from hayfind import common as C
from hayfind.hooks import LinkHit, OpenLink

LOAD_WAIT_S = 12            # how long a call waits for the plug-ins, counted from when their load began
LINK_BUDGET_S = 1.0         # the hooks' time for one answer, in all
URL_MOST = 2048
WHERE_MOST = 2048
PROBLEMS = ("slow", "failed", "refused", "budget", "loading")    # the call log's word, the first that arose here
_URL = re.compile(r"[a-z][a-z0-9+.-]{0,31}:[A-Za-z0-9\-._~:/?#@!$&*+,;=%]+\Z")
_NO_SCHEMES = ("file", "javascript", "data", "vbscript")
_SURROGATE = re.compile("[%s-%s]" % (chr(0xD800), chr(0xDFFF)))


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

    def sources(self, words):
        """cmd_search.parse_sources(words) for a search's source words (each word no installed reader answers to
        goes to the server as given, which checks it): the readers' names in the order given, each once, or every
        installed source when none is given; None when not in time. Its RegistryError and ValueError are raised
        here as it raises them."""
        from hayfind import cmd_search as CS
        given = list(words)
        try:
            return self.ask(("sources",) + tuple(given), lambda: CS.parse_sources(given, known=lambda: given))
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
        """"failed" once, on the first answer after a load that had problems; None after that and otherwise."""
        with self._cv:
            if self.loaded.is_set() and self.problems and not self._told:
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
    The marker's path while it reads a deploy's copies, else None (the profile's own folders are read)."""
    from hayfind import config
    switch = getattr(config, "use_state_deploy", None)
    if switch is None:
        return None
    try:
        code = switch(str(C.HOME))
        if not code or not config.deployed_plugins():
            return None
        marker = os.path.join(str(C.P.run), "code-inuse", "%s.%d" % (os.path.basename(code), os.getpid()))
        os.makedirs(os.path.dirname(marker), mode=0o700, exist_ok=True)
        os.close(os.open(marker, os.O_WRONLY | os.O_CREAT, 0o600))
    except Exception:                                   # noqa: BLE001  (the profile's folders, as before)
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


def _url_ok(url):
    if url == "":
        return True
    if not isinstance(url, str) or len(url) > URL_MOST or not _URL.match(url):
        return False
    return url.split(":", 1)[0] not in _NO_SCHEMES


def _where(where):
    """The place as a front end shows it, or None when it is refused."""
    if where == "":
        return ""
    if not isinstance(where, str) or _SURROGATE.search(where) or "file://" in where.lower():
        return None
    if any(unicodedata.category(ch) == "Cc" and not ch.isspace() for ch in where):
        return None
    text = unicodedata.normalize("NFC", " ".join(where.split()))
    if "file://" in text.lower():
        return None
    return text if len(text) <= WHERE_MOST else text[:WHERE_MOST - 1].rstrip() + "…"


def check(answer):
    """The OpenLink a front end shows for a hook's answer (its place folded, NFC and cut), or None when the answer
    is refused: anything but an OpenLink, or a field the module doc's rules refuse. An answer with neither field
    comes back as it is (the caller takes it as None)."""
    if not isinstance(answer, OpenLink):
        return None
    if not _url_ok(answer.url):
        return None
    where = _where(answer.where)
    if where is None:
        return None
    return OpenLink(url=answer.url, where=where)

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
    return LinkHit(source=_text(r.get("source")), doc_id=_text(r.get("doc_id")), path=_text(r.get("path")),
                   root=root, info=copy.deepcopy(info) if isinstance(info, dict) else None)


class _Answer(object):
    """What the worker of one answer and the thread waiting on it share."""

    def __init__(self, results):
        self.results = results
        self.lock = threading.Lock()
        self.over = False                   # the time is up: the worker asks no more hooks
        self.inside = None                  # the hook the worker is inside
        self.loading = False                # the worker is waiting for the load
        self.links = {}
        self.problems = set()
        self.done = threading.Event()


def _work(plugins, st, end):
    try:
        st.loading = True
        if not plugins.loaded.wait(max(0.0, end - _now())):
            st.problems.add("loading")
            return
        st.loading = False
        hooks = list(plugins.hooks)
        if not hooks:
            return
        names = sorted({r.get("source") for r in st.results if isinstance(r.get("source"), str)})
        try:
            fields = plugins.result_fields(names, max(0.0, end - _now()))
        except KeyboardInterrupt:
            raise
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
                except KeyboardInterrupt:
                    raise
                except BaseException:                   # noqa: BLE001  (a SystemExit too; never its text)
                    got, failed = None, True
                with st.lock:
                    st.inside = None
                    if st.over:
                        return
                if failed:
                    st.problems.add("failed")
                    continue
                if got is None:
                    continue
                ok = check(got)
                if ok is None:
                    st.problems.add("refused")
                    continue
                if not ok.url and not ok.where:
                    continue
                st.links[i] = ok
                break
    except KeyboardInterrupt:
        raise
    except BaseException:                               # noqa: BLE001
        st.problems.add("failed")
    finally:
        st.done.set()


def for_answer(results, deadline, plugins=None):
    """({index in results: OpenLink}, links, problem) for one answer's results (search results, or a read's one
    document): `links` the number that got a link or a place, None when no link hook is installed (or none is
    known yet); `problem` one of PROBLEMS, or None. Never raises (KeyboardInterrupt aside)."""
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
    told = plugins.tell_problems()
    installed = plugins.loaded.is_set() and bool(plugins.hooks)
    if not results or (plugins.loaded.is_set() and not plugins.hooks):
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
            st.problems.add("loading" if st.loading else "budget")
        got = dict(st.links)
        problems = set(st.problems)
    problems.add(told if told is not None else plugins.tell_problems())
    installed = plugins.loaded.is_set() and bool(plugins.hooks)
    return got, (len(got) if installed else None), _pick(problems)
