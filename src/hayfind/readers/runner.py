"""runner.py: runs what takes a file apart (a reader's child process, textutil, pdftotext, pdfinfo) behind a wall.

Any file can be made to break the program that reads it, so each file gets a process of its own that can reach nothing:

  the wall    sandbox-exec with everything refused but this: reading hayfind's code (a reader's child only), the staged
              copy, the system's own parts and the program's; the size and date of these and of the folders above them;
              starting the one program it is for. No network, no other process, no writing, but for the one file an
              archive's member is handed over in. It may ask the system about this Mac's hardware and macOS, and
              nothing about another process, the network or the Mac's name
  the watch   its memory is looked at every LOOK_S seconds, between an archive's answers too: over MAX_MEMORY, over its
              time or over MAX_OUTPUT of output it is killed, and so it is within a second when this step has to end
              (common.must_stop). textutil may have WEB_MEMORY for a web page: it lays the page out as a browser does,
              and a table of 50,000 cells, a file of 1.2 MB, takes 1.3 GB for two seconds

What the main process calls

  begin()                           at the start of a run: whether each program works is found out anew
  read(kind, copy, name)            a child.Record from the reader of a kinds.Kind, after the sniff. A file that can't be
                                    read gives one with the flag "unreadable" or "locked", and nothing else
  text(module, copy, name="")       a child.Text from the module of a web page ("page"), a mail ("mail") or a page
                                    fetched from the web ("fetched", its Content-Type as `name`). No sniff: such a file
                                    is read as what it is said to be, whatever its bytes are
  members(kind, copy, name)         an Archive, in a with statement: its list, and take() for one member at a time
  convert(tool, cmd, copy, seconds, bare)
                                    the output of one of the three programs, as bytes. `tool` is its name, `cmd` how it is
                                    started, `copy` stands in it. `bare`: whether this file may be read without the wall
  troubles()                        {name: why} for each program this run couldn't use, or only without the wall

  copy    the absolute path of a staged copy, whose own name says nothing: it is all a process's arguments show
  name    the file's own name. It goes to the child through a pipe
Two kinds of error, both an OSError:
  NotRead     the file was opened and can't be read, or went over a limit of memory or output: it is marked, and read
              again when it changes. Only text(), convert() and take() raise it
  NotLooked   nothing is known about the file: it isn't marked, what is indexed of it stays, and the next run reads it.
              The program can't be used or started, its time was up, something else ended it, or this step has to end
              (Stopped)
A time limit never marks a file, since the same file is read on a faster Mac.

When a program fails. Each has a small known file (Python, textutil, pdftotext, pdfinfo). It is tried before the first file
of a run and again before a file is marked for anything but a limit, so that a broken program never looks like a hundred
broken files. If the known file fails, a reader's files wait for the next run. The three converters are then tried without
the wall, under the same watch, and work so for files that may be read bare; if that fails too, theirs wait as well. What
says nothing about the program, a signal from outside, its time or a process that can't be started, gets the known file one
more try, and then the program's files wait: that never takes the wall away. A program that failed is tried again after
TRY_AGAIN_S, for a process that lives longer than a run. A converter that isn't installed is no failure of this kind: its
files are kept by name, as ever.

One rule of the wall (UNIX_IPC) is a name an older macOS may not know, and it would then load none of the rules. So the
known file is tried with it first, and if it is read only without it, this run's wall goes without that one rule.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import contextlib
import ctypes
import errno
import hashlib
import io
import json
import os
import resource
import select
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

from hayfind import common as C
from hayfind.readers import child, sniff
from hayfind.readers import kinds as K

SANDBOX_EXEC = "/usr/bin/sandbox-exec"
PACKAGE = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), os.pardir))
LOOK_S = 0.005                      # between two looks at a process's memory: a fast program takes 60 MB in that time
STOP_S = 0.05                       # between two looks at the clock and at common.must_stop
MAX_MEMORY = 500_000_000            # bytes the system counts as the process's own (its physical footprint)
WEB_MEMORY = 2_000_000_000          # the same for textutil on a web page
MAX_OUTPUT = 64_000_000
MAX_MEMBER = 300_000_000            # bytes of one member of an archive: files.MAX_BINARY_BYTES
SECONDS = 120                       # a reader's child, and each answer of an archive's
NEW_CHILDREN = 5                    # for one archive, each in the place of one that ended or was over a limit
HANDOVER = "1"                      # the name of the one file a child may write
TRY_AGAIN_S = 600                   # after so long a program that failed is tried again
# What a member's copy may be called: the endings hayfind reads, those with a reader module and files.EXTS.
ENDINGS = frozenset(K.KINDS) | frozenset((".md", ".markdown", ".txt", ".html", ".htm", ".docx", ".doc", ".rtf", ".odt",
                                          ".pdf", ".eml"))
# The same small environment for every program. The third is the text encoding macOS gives each process for the user's
# language: textutil reads a text without a mark of its own by it.
ENV = {"PATH": "/usr/bin:/bin", "LC_ALL": "en_US.UTF-8", "HOME": "/var/empty", "TMPDIR": "/var/empty"}
ENV.update((k, os.environ[k]) for k in ("__CF_USER_TEXT_ENCODING",) if k in os.environ)

SYSTEM = ("/System/Library", "/usr/lib", "/usr/share", "/private/var/db/timezone", "/dev/null", "/dev/urandom",
          "/System/Cryptexes", "/System/Volumes/Preboot/Cryptexes")     # these two: WebKit, which reads web pages
# What a program may ask the system besides the hardware ("hw."): which macOS this is. The names are those WebKit's own
# processes ask for (com.apple.WebProcess.sb), without the Mac's name, the network and the other processes.
ASKS = ("kern.maxfilesperproc", "kern.osproductversion", "kern.osrelease", "kern.ostype", "kern.osvariant_status",
        "kern.osversion", "kern.version", "machdep.cpu.brand_string", "security.mac.lockdown_mode_state",
        "sysctl.name2oid", "sysctl.proc_translated", "vm.malloc_ranges")
# Memory, semaphores and queues of the old Unix kind. No other rule covers them, and they stay when their process ends.
UNIX_IPC = ("SYS_shmget", "SYS_shmsys", "SYS_shmat", "SYS_semget", "SYS_semsys", "SYS_msgget", "SYS_msgsys")
WORD = "hayfind"                    # what each known file says
WALL, BARE, DOWN = "wall", "bare", "down"
PYTHON = "python"
_LACKS = frozenset((errno.EMFILE, errno.ENFILE, errno.ENOSPC, errno.EDQUOT, errno.EIO, errno.ENOMEM, errno.EAGAIN,
                    errno.EROFS))


class NotRead(OSError):
    """The file can't be read; .why is "unreadable", "locked", "memory" or "output"."""

    def __init__(self, text, why="unreadable"):
        super().__init__(text)
        self.why = why


class NotLooked(OSError):
    """Nothing is known about the file. `about_file`: its own reading was what took too long or was ended from outside, so
    whoever reads it may stop trying some day. `about_reader`: the reader of an archive ended or changed its mind, over a
    file in it that isn't known. Else it was the program, the disk, or this step."""

    about_file = about_reader = False


def _about_file(text):
    e = NotLooked(text)
    e.about_file = True
    return e


def about_reader(text):
    e = NotLooked(text)
    e.about_reader = True
    return e


def lack(e):
    """Whether an error says that this Mac has no room, memory or open files left, and so nothing about a file."""
    return isinstance(e, OSError) and e.errno in _LACKS


class Stopped(NotLooked):
    """This step has to end (common.must_stop)."""


class _Over(Exception):
    """Stopped by the watch: "memory", "output" or "time"."""

    def __init__(self, why):
        super().__init__(why)
        self.why = why


class _Died(Exception):
    """It ended by itself, not as it should: `code` its exit code, None for an answer that is none."""

    def __init__(self, code=None):
        super().__init__(code)
        self.code = code

# ------------------------------------------------------------------ the wall


def _quoted(p):
    return '"%s"' % p.replace("\\", "\\\\").replace('"', '\\"')


def profile(programs, read, write=(), libs=(), ipc=True):
    """The rules for sandbox-exec: `programs` may be started, `read` be read with all below them, `write` be made and
    written, and in the folders `libs` nothing be read but libraries. `ipc`: whether UNIX_IPC is refused by name."""
    seen = dict.fromkeys(libs)
    for p in [*programs, *read, *write, *libs]:
        while p != "/":
            p = os.path.dirname(p)
            seen[p] = None
    lines = ["(version 1)", "(deny default (with no-log))",      # what it was refused could name what it read
             '(allow sysctl-read (sysctl-name-prefix "hw.") (sysctl-name %s))' % " ".join(map(_quoted, ASKS)),
             "(deny process-info*)", "(allow process-info* (target self))",
             "(allow process-exec* %s)" % " ".join("(literal %s)" % _quoted(p) for p in programs),
             '(allow file-read* (literal "/") %s)' % " ".join("(subpath %s)" % _quoted(p) for p in [*programs, *read]),
             "(allow file-read-metadata %s)" % " ".join("(literal %s)" % _quoted(p) for p in seen)]
    if ipc:
        lines.append("(deny syscall-unix (syscall-number %s))" % " ".join(UNIX_IPC))
    for p in libs:
        lines.append('(allow file-read* (require-all (subpath %s) (regex #"[.]dylib$")))' % _quoted(p))
    for p in write:                                      # a plain file: no folder, no flags, no rights of its own
        lines.append("(allow file-read* file-write-data (literal %s))" % _quoted(p))
        lines.append("(allow file-write-create (require-all (literal %s) (vnode-type REGULAR-FILE)))" % _quoted(p))
    return "\n".join(lines)


def _own_parts(program):
    """(the folders a program outside the system needs, the folders with nothing for it but libraries). Homebrew's and
    MacPorts' are known. Anywhere else the folder it lies in may be the home folder: no more is opened there than the
    libraries in it and in the lib/ beside it, and poppler's tables."""
    if program.startswith(("/usr/bin/", "/bin/", "/System/")):
        return [], []
    top, sep, _rest = program.partition("/Cellar/")
    if sep:
        return [top + "/" + d for d in ("Cellar", "opt", "lib", "share")], []
    if program.startswith("/opt/local/"):
        return ["/opt/local/lib", "/opt/local/libexec", "/opt/local/share"], []
    if program.startswith("/usr/local/bin/"):
        return ["/usr/local/lib", "/usr/local/share"], []
    folder = os.path.dirname(program)
    top = os.path.dirname(folder)
    return [os.path.join(top, "share", "poppler")], [folder, os.path.join(top, "lib")]


def _python():
    """(the real Python behind sys.executable, the programs it may start, the folders it needs, those with libraries). A
    framework's Python starts a second program, the one inside its Python.app. One built into the home folder itself
    needs its modules there, and no more is opened."""
    real, base = os.path.realpath(sys.executable or "/nonexistent"), os.path.realpath(sys.base_prefix)
    app = os.path.join(base, "Resources", "Python.app", "Contents", "MacOS", "Python")
    programs = [real] + ([app] if os.path.exists(app) else [])
    if (os.path.realpath(os.path.expanduser("~")) + "/").startswith(base.rstrip("/") + "/"):
        return real, programs, [os.path.dirname(os.path.realpath(os.__file__))], [os.path.join(base, "lib")]
    return real, programs, [base] + (_own_parts(real)[0] if "/Cellar/" in real else []), []


def _walled(argv, programs, read, write=(), libs=()):
    return [SANDBOX_EXEC, "-p", profile(programs, list(read) + list(SYSTEM), write, libs, _RULES["ipc"])] + argv

# ------------------------------------------------------------------ the watch


_LIB = None


def footprint(pid):
    """Bytes of memory the system counts as a process's own, None when it doesn't say (it is gone)."""
    global _LIB
    if _LIB is None:
        _LIB = ctypes.CDLL("/usr/lib/libproc.dylib", use_errno=True)
    b = (ctypes.c_uint64 * 64)()
    if _LIB.proc_pid_rusage(ctypes.c_int(pid), ctypes.c_int(4), ctypes.byref(b)) != 0:
        return None
    return b[9]                                          # after the UUID's two words: ri_phys_footprint


def _heed():
    if C.must_stop():
        raise Stopped("this step has to end")


sniff.heed = _heed                  # the sniff runs in this process, and asks where a file can make it long


def _allowed(what, n):
    """`n`, or less where this process may not have as much itself."""
    most = resource.getrlimit(what)[1]
    return n if most == resource.RLIM_INFINITY else min(n, most)


class _Child(object):
    """One process under the watch. Its errors go nowhere: they could quote the file."""

    def __init__(self, argv, seconds, most=None, memory=None):
        """`most`: how many bytes it may write to a file, None for a program that has files of its own."""
        held = [(resource.RLIMIT_CPU, seconds * 2 + 30), (resource.RLIMIT_CORE, 0)]     # when hayfind is gone, too
        if most is not None:
            held.append((resource.RLIMIT_FSIZE, most))
        held = [(what, _allowed(what, n)) for what, n in held]

        def limits():
            for what, n in held:
                resource.setrlimit(what, (n, n))
        self.seconds, self.total, self._held, self._next, self._ask = seconds, 0, b"", 0.0, 0.0
        self.memory, self._idle, self._over = memory or MAX_MEMORY, None, False
        try:
            self.p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                      cwd="/", env=ENV, start_new_session=True, preexec_fn=limits)
        except (OSError, subprocess.SubprocessError) as e:
            raise NotLooked("no process can be started: %s" % type(e).__name__) from None
        self._out = self.p.stdout.fileno()
        self._poll = select.poll()
        self._poll.register(self._out, select.POLLIN)
        self.again()

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        self.end()

    def again(self):
        """The clock and the count of output start anew: for the next answer."""
        self._back()
        self.ends, self.total = time.monotonic() + self.seconds, 0
        if self._over:
            raise _Over("memory")

    def there(self):
        """again(), and whether it is still there to be asked."""
        try:
            self.again()
        except _Over:
            return False
        return self.p.poll() is None

    def rest_now(self):
        """Nothing is asked of it until again(). It may go on all the same, so a thread keeps looking at its memory. It
        isn't stopped by a signal: one that is would stay for good when hayfind's own process is killed. NotLooked when
        there is no thread for it: nothing would watch it."""
        done = threading.Event()

        def look():
            while not done.wait(LOOK_S):
                if self._grown():
                    self._over = True
                    self._kill()
                    return
        thread = threading.Thread(target=look, daemon=True)
        try:
            thread.start()
        except RuntimeError:
            raise NotLooked("no thread can be started") from None
        self._idle = (done, thread)

    def _back(self):
        if self._idle is not None:
            done, thread = self._idle
            self._idle = None
            done.set()
            thread.join()

    def _grown(self):
        return (footprint(self.p.pid) or 0) > self.memory

    def _kill(self):
        with contextlib.suppress(ProcessLookupError, PermissionError):   # none left; or only ended ones
            os.killpg(self.p.pid, signal.SIGKILL)

    def end(self):
        """Kills it with all it started, and collects it."""
        self._back()
        self._kill()
        for f in (self.p.stdin, self.p.stdout):
            with contextlib.suppress(OSError):
                f.close()
        self.p.wait()

    def _look(self):
        t = time.monotonic()
        if t < self._next:
            return
        self._next = t + LOOK_S
        if self._grown():
            raise _Over("memory")
        if t < self._ask:
            return
        self._ask = t + STOP_S
        _heed()
        if t > self.ends:
            raise _Over("time")

    def send(self, line):
        with contextlib.suppress(BrokenPipeError):       # it has ended: what it says next shows it
            self.p.stdin.write(line)
            self.p.stdin.flush()

    def _more(self):
        """The next piece of its output, b"" at the end."""
        while True:
            self._look()
            if self._poll.poll(LOOK_S * 1000):
                piece = os.read(self._out, 1 << 16)
                self.total += len(piece)
                if self.total > MAX_OUTPUT:
                    raise _Over("output")
                return piece

    def line(self, most):
        """Its next line. _Died when it ends before one, or sends more than one."""
        parts, n = [self._held], len(self._held)
        while b"\n" not in parts[-1]:
            piece = self._more()
            if not piece:
                raise _Died(self._code())
            parts.append(piece)
            n += len(piece)
            if n > most:
                raise _Died()
        out = b"".join(parts)
        if out.index(b"\n") != len(out) - 1:
            raise _Died()
        return out

    def rest(self):
        """All its output to the end. _Died when it didn't end with 0."""
        parts = []
        with contextlib.suppress(OSError):
            self.p.stdin.close()
        while True:
            piece = self._more()
            if not piece:
                break
            parts.append(piece)
        code = self._code()
        if code:
            raise _Died(code)
        return b"".join(parts)

    def _code(self):
        while self.p.poll() is None:                     # it closed its output and may still run
            self._look()
            time.sleep(0.001)
        return self.p.returncode

# ------------------------------------------------------------------ whether a program works: its known file

_STATE, _WHY, _SINCE = {}, {}, {}
_RULES = {"ipc": True}              # whether this macOS takes the rule for UNIX_IPC


def begin():
    _STATE.clear()
    _WHY.clear()
    _SINCE.clear()
    _RULES["ipc"] = True


def _state(tool):
    """How a program is started, None when that has to be found out (again)."""
    state = _STATE.get(tool)
    return None if state != WALL and time.monotonic() - _SINCE.get(tool, 0) > TRY_AGAIN_S else state


def states():
    """How each program that was used ran: {program: WALL, BARE or DOWN}."""
    return dict(_STATE)


def troubles():
    return dict(_WHY)


def _known_zip():
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("known.xml", "<known>%s</known>" % WORD)
    return out.getvalue()


def _known_pdf():
    """A PDF of one page, made here: the text and the title are WORD."""
    text = "BT /F1 12 Tf 20 50 Td (%s) Tj ET" % WORD
    parts = ["<</Type/Catalog/Pages 2 0 R>>", "<</Type/Pages/Kids[3 0 R]/Count 1>>",
             "<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 100]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
             "<</Length %d>>\nstream\n%s\nendstream" % (len(text), text),
             "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>", "<</Title(%s)>>" % WORD]
    out, at = "%PDF-1.4\n", []
    for i, p in enumerate(parts):
        at.append(len(out))
        out += "%d 0 obj\n%s\nendobj\n" % (i + 1, p)
    where = len(out)
    out += "xref\n0 %d\n0000000000 65535 f \n" % (len(parts) + 1) + "".join("%010d 00000 n \n" % a for a in at)
    out += "trailer\n<</Size %d/Root 1 0 R/Info 6 0 R>>\nstartxref\n%d\n%%%%EOF\n" % (len(parts) + 1, where)
    return out.encode("ascii")


_KNOWN = {"textutil": (".rtf", lambda: ("{\\rtf1\\ansi %s}" % WORD).encode("ascii")), "pdftotext": (".pdf", _known_pdf),
          "pdfinfo": (".pdf", _known_pdf), PYTHON: (".zip", _known_zip)}


# These come from outside: from a person, the system short of memory, a Mac that shuts down, or the limit on processor
# time, which is a time limit too. A program that breaks over a file gets another one.
_OUTSIDE = frozenset(-s for s in (signal.SIGHUP, signal.SIGINT, signal.SIGKILL, signal.SIGTERM, signal.SIGXCPU))


def _not_by_itself(tool, code):
    if code in _OUTSIDE:
        raise _about_file("%s was ended by signal %d; the next run tries again" % (tool, -code)) from None


def _try(tool, folder, run):
    """Whether `run(path)` gives the known file's word: (None, False), or (why not, whether that may be over soon and so
    says nothing about the program)."""
    ext, make = _KNOWN[tool]
    path = None
    try:
        fd, path = tempfile.mkstemp(suffix=ext, dir=folder)
        with os.fdopen(fd, "wb") as f:
            f.write(make())
        return (None if WORD in run(os.path.realpath(path)) else "its known file gave another text"), False
    except _Over as e:
        return "its known file went over the limit of %s" % e.why, e.why == "time"
    except _Died as e:
        return "its known file wasn't read" + ("" if e.code is None else " (%d)" % e.code), e.code in _OUTSIDE
    except (OSError, ValueError) as e:                   # no process could be started, or no file be written
        if isinstance(e, Stopped):
            raise
        return (str(e) if isinstance(e, NotLooked) else "it can't be started: %s" % type(e).__name__,
                os.path.exists(SANDBOX_EXEC))            # without that one it never will
    finally:
        if path:
            with contextlib.suppress(OSError):
                os.unlink(path)


def _tried(tool, folder, run):
    why, soon = _try(tool, folder, run)
    return _try(tool, folder, run) if soon else (why, soon)


def _find_out(tool, folder, ways):
    """Tries the known file each way in turn, [(state, run)], and keeps the first that works, else DOWN. The first way
    is behind the wall, and the next one is tried only when the program itself doesn't work there."""
    state, first = DOWN, None
    for name, run in ways:
        why, soon = _tried(tool, folder, run)
        if why and not soon and name == WALL and _RULES["ipc"]:
            _RULES["ipc"] = False
            why, soon = _tried(tool, folder, run)
            _RULES["ipc"] = why is not None              # that wasn't it
        first = first or why
        if why is None:
            state = name
        if why is None or soon:
            break
    _SINCE[tool] = time.monotonic()
    if state == WALL:
        _WHY.pop(tool, None)
    elif _STATE.get(tool) != state:
        _WHY[tool] = "%s: %s" % ("read without the wall" if state == BARE else "nothing read", first)
        C.log_event("reader-program-failed", tool=tool, state=state, why=first)
    _STATE[tool] = state
    return state


def _waits(tool, why="its known file can't be read now"):
    return NotLooked("%s: %s; the next run tries again" % (tool, why))

# ------------------------------------------------------------------ the converters


def _run_tool(state, cmd, copy, seconds, memory=None):
    real = os.path.realpath(cmd[0])
    argv = [real] + cmd[1:]
    if state == WALL:
        own, libs = _own_parts(real)
        argv = _walled(argv, [real], [copy] + own, libs=libs)
    with _Child(argv, seconds, memory=memory) as c:
        return c.rest()


CHECK_S = 20


def _ways(cmd, copy, seconds):
    def known(state):
        return lambda path: _run_tool(state, [path if a == copy else a for a in cmd], path, seconds).decode(
            "utf-8", "replace")
    return [(WALL, known(WALL)), (BARE, known(BARE))]


def check(commands, copy, folder):
    """{tool: (whether it runs without the wall, why)} for each program that doesn't work as it should, after a try on its
    known file: the readers' Python, and those of `commands` ({tool: its command line for the file `copy`}) that are
    there."""
    begin()
    for tool, cmd in commands.items():
        if os.path.exists(cmd[0]):
            _find_out(tool, folder, _ways(cmd, copy, CHECK_S))
    _python_works(folder)
    return {tool: (_STATE.get(tool) == BARE, why.partition(": ")[2]) for tool, why in troubles().items()}


def walled_already():
    """Whether this process runs in a sandbox itself: it can put up no wall of its own then, and that says nothing about
    the programs. None when macOS doesn't say."""
    try:
        return ctypes.CDLL(None).sandbox_check(os.getpid(), None, 0) != 0
    except (OSError, AttributeError):
        return None


def convert(tool, cmd, copy, seconds, bare=True):
    if not os.path.exists(cmd[0]):
        raise NotRead("%s isn't there" % tool)
    folder = os.path.dirname(copy)
    memory = WEB_MEMORY if tool == "textutil" and sniff.look(copy) in (sniff.HTML, sniff.XML) else MAX_MEMORY
    ways = _ways(cmd, copy, seconds)
    state, real = _state(tool), os.path.realpath(copy)
    for _again in range(3):
        if state is None:
            state = _find_out(tool, folder, ways)
        if state == DOWN:
            raise _waits(tool)
        if state == BARE and not bare:
            raise _waits(tool, "this file is read behind the wall only")
        try:
            return _run_tool(state, [real if a == copy else a for a in cmd], real, seconds, memory)
        except _Over as e:
            if e.why == "time":
                raise _about_file("%s took over %d s; the next run tries again" % (tool, seconds)) from None
            raise NotRead("%s went over the limit of %s" % (tool, e.why), e.why) from None
        except _Died as e:
            _not_by_itself(tool, e.code)
            was, state = state, _find_out(tool, folder, ways)
            if state == was:
                raise NotRead("%s exited %s" % (tool, e.code)) from None
    raise _waits(tool)                                   # it works now one way, now the other

# ------------------------------------------------------------------ the readers


def _start(module, copy, name, work=None):
    """A reader's child, with its file named to it."""
    real, programs, own, libs = _python()
    argv = [real, "-I", "-S", "-B", os.path.join(PACKAGE, "readers", "start.py"), module]
    written = os.path.join(work, HANDOVER) if work else None
    c = _Child(_walled(argv, programs, [PACKAGE, copy] + own, [written] if written else [], libs), SECONDS,
               MAX_MEMBER if written else 0)
    c.send(json.dumps({"path": copy, "name": name, "write": written}).encode("ascii") + b"\n")
    return c


def _record(module, copy, name, check=child.read_record):
    with _start(module, copy, name) as c:
        line = c.rest()
    try:
        return check(line)
    except child.Broken:
        raise _Died() from None


def _known_record(path):
    return " ".join(x for p in _record("known", path, "known.zip").parts for x in p.lines or ())


def _python_works(folder):
    return _find_out(PYTHON, folder, [(WALL, _known_record)]) == WALL


def _ready(copy):
    if _state(PYTHON) is None:
        _python_works(os.path.dirname(copy))
    if _STATE[PYTHON] != WALL:
        raise _waits(PYTHON)


def _loads(module, folder):
    """Whether a reader can be loaded, asked over the known file: what a child says of that itself may be a file's
    doing."""
    ext, make = _KNOWN[PYTHON]
    path = None
    try:
        fd, path = tempfile.mkstemp(suffix=ext, dir=folder)
        with os.fdopen(fd, "wb") as f:
            f.write(make())
        _record(module, os.path.realpath(path), "known.zip")
    except _Over:
        pass
    except _Died as e:                                   # the known file is of no kind it reads
        return e.code != child.NO_READER and e.code not in _OUTSIDE
    except OSError as e:
        if isinstance(e, Stopped):
            raise
        return False
    finally:
        if path:
            with contextlib.suppress(OSError):
                os.unlink(path)
    return True


def _ours(code, module, copy):
    """Whether a child that ended with NO_READER or NO_FILE was right. A file that took it over could say the same, so
    this process looks itself: the copy is read to its end, and the program and the reader still work."""
    if code not in (child.NO_READER, child.NO_FILE):
        return False
    folder = os.path.dirname(copy)
    try:
        with open(copy, "rb") as f:
            while f.read(1 << 20):
                _heed()
    except OSError as e:
        if isinstance(e, Stopped):
            raise
        return True
    return not (_python_works(folder) and _loads(module, folder))


@contextlib.contextmanager
def _judged(module, copy):
    """What a child's end means: NotRead or NotLooked."""
    try:
        yield
    except _Over as e:
        if e.why == "time":
            raise _about_file("the reader took over %d s; the next run tries again" % SECONDS) from None
        C.log_event("reader-limit", reader=module, limit=e.why)
        raise NotRead("the reader went over the limit of %s" % e.why, e.why) from None
    except _Died as e:
        if _ours(e.code, module, copy):
            raise (_waits(module, "the reader can't be loaded") if e.code == child.NO_READER else
                   NotLooked("the staged copy couldn't be read")) from None
        if e.code in (child.NO_READER, child.NO_FILE):
            raise _about_file("the reader ended over the file as if it were the disk; the next run tries again") from None
        _not_by_itself("the reader", e.code)
        if not _python_works(os.path.dirname(copy)):
            raise _waits(PYTHON) from None
        raise NotRead("the reader ended without a record") from None


def read(kind, copy, name):
    why = sniff.takes(kind, copy)
    if why:
        return child.Record(flags=(why,))
    _ready(copy)
    copy = os.path.realpath(copy)
    try:
        with _judged(kind.module, copy):
            return _record(kind.module, copy, name)
    except NotRead:
        return child.Record(flags=("unreadable",))


def text(module, copy, name=""):
    _ready(copy)
    copy = os.path.realpath(copy)
    with _judged(module, copy):
        return _record(module, copy, name, child.read_text)

# ------------------------------------------------------------------ an archive, one member at a time


class Archive(object):
    """An archive's list, made by its reader's child, and its members one by one, each asked for by its number here.
      list      child.Members: the members, (name, size) each, and what is wrong with the file (flags)
      take(no, ext)
                the path of a copy of member `no` in `folder`, mode 0600, that no child can reach, and its SHA-256. The
                caller deletes it. `ext`: the copy's ending, "" or one of ENDINGS. NotRead when the member can't be
                read. The archive can then be asked for others, unless the reader itself came to its end over it (a
                limit, an answer that is none): `ended` says so, and each further take() raises NotLooked, as after a
                NotLooked

    What a child does for one member it may still do when the next one is asked for. So a member is marked only when a
    child that was asked for no other fails over it: one that has ended or fails later is started anew, once for a
    member and NEW_CHILDREN times for an archive."""

    def __init__(self, kind, copy, name):
        self.module, self.copy = kind.module, os.path.realpath(copy)
        self.folder = os.path.dirname(self.copy)
        self._child = self._dir = None
        self._name, self._asked, self._new = name, False, NEW_CHILDREN
        why = sniff.takes(kind, copy)
        if why:
            self.list = child.Members(flags=(why,))
            return
        _ready(copy)
        self._work = os.path.realpath(tempfile.mkdtemp(prefix="w-", dir=self.folder))
        try:
            self._dir = os.open(self._work, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            with _judged(self.module, self.copy):
                self._child = _start(self.module, self.copy, name, self._work)
                self.list = self._answer(child.read_members)
            self._child.rest_now()
        except NotRead:
            self.close()
            self.list = child.Members(flags=("unreadable",))
        except BaseException:
            self.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_a):
        self.close()

    @property
    def ended(self):
        return self._child is None

    def close(self):
        if self._child is not None:
            self._child.end()
            self._child = None
        if self._dir is not None:
            with contextlib.suppress(OSError):
                self._clear()
            os.close(self._dir)
            self._dir = None
            shutil.rmtree(self._work, ignore_errors=True)

    def _clear(self):
        """Takes away what the child made in the place of its file, whatever that is."""
        try:
            os.unlink(HANDOVER, dir_fd=self._dir)
        except FileNotFoundError:
            pass
        except OSError:                                  # a folder, or one that is marked as not to be changed
            path = os.path.join(self._work, HANDOVER)
            os.chflags(path, 0, follow_symlinks=False)
            (os.rmdir if stat.S_ISDIR(os.lstat(path).st_mode) else os.unlink)(path)

    def _answer(self, check):
        try:
            return check(self._child.line(child.MAX_RECORD))
        except child.Broken:
            raise _Died() from None

    def _anew(self):
        """Another child in the place of this one, with the same list. It is about no member: only NotLooked comes out."""
        if not self._new:
            raise about_reader("the archive's reader ends again and again; the next run tries again")
        self._new, self._asked = self._new - 1, False
        self._child.end()
        self._child = None
        try:
            self._clear()
            self._child = _start(self.module, self.copy, self._name, self._work)
            if self._answer(child.read_members) != self.list:
                raise about_reader("the archive's reader gave another list")
        except (_Over, _Died) as e:
            ours = isinstance(e, _Died) and _ours(e.code, self.module, self.copy)
            raise (NotLooked if ours else about_reader)("the archive's reader can't be started again") from None
        except OSError as e:
            if isinstance(e, NotLooked):
                raise
            raise NotLooked("the archive's reader can't be started again") from None

    def _ask(self, no):
        """What the child says about member `no`; _Over and _Died are the member's own."""
        again = False
        while True:
            if self._child.there():
                asked, self._asked = self._asked, True
                try:
                    self._child.send(b"%d\n" % no)
                    return self._answer(lambda line: child.read_answer(line, no))
                except (_Over, _Died) as e:
                    if not asked or isinstance(e, _Over) and e.why == "time":
                        raise
            elif again:
                raise about_reader("the archive's reader ended before it was asked")
            self._anew()
            again = True

    def take(self, no, ext=""):
        if self._child is None:
            raise about_reader("the archive's reader has ended")
        if not 0 <= no < len(self.list.members):
            raise ValueError("no such member")
        if ext and ext not in ENDINGS:
            raise ValueError("not the ending of a file hayfind reads")
        try:
            with _judged(self.module, self.copy):
                why = self._ask(no)
            self._child.rest_now()
        except OSError:
            self.close()
            raise
        got = None
        try:
            if why:
                raise NotRead("a member of the archive: %s" % why)
            got = self._fetched(ext, min(MAX_MEMBER, self.list.members[no][1]))
        finally:
            try:
                self._clear()
            except OSError as e:                         # it goes on making it: the child ends, and close() takes it away
                self.close()
                if got:
                    os.unlink(got[0])
                if lack(e):
                    raise NotLooked("a member's copy can't be taken away now") from None
                raise NotRead("a member of the archive wasn't handed over as a file") from None
        return got

    def _fetched(self, ext, most):
        """Takes only a plain file with no second name, opened without following a link, and no more than `most` bytes:
        what the list says of its size is what the caller counted."""
        try:
            fd = os.open(HANDOVER, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, dir_fd=self._dir)
        except OSError as e:
            if lack(e):
                raise NotLooked("a member's copy can't be opened now") from None
            raise NotRead("a member of the archive wasn't handed over") from None
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
            os.close(fd)
            raise NotRead("a member of the archive is no plain file")
        with os.fdopen(fd, "rb") as src:
            out, dst = tempfile.mkstemp(suffix=ext, dir=self.folder)
            try:
                h, left = hashlib.sha256(), most
                with os.fdopen(out, "wb") as f:
                    while True:
                        b = src.read(1 << 20)
                        if not b:
                            return dst, h.hexdigest()
                        left -= len(b)
                        if left < 0:
                            raise NotRead("a member of the archive is bigger than listed", "output")
                        h.update(b)
                        f.write(b)
            except BaseException:
                with contextlib.suppress(OSError):
                    os.unlink(dst)
                raise


def members(kind, copy, name):
    return Archive(kind, copy, name)
