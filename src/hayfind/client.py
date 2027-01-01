"""client.py: how the stdlib command line reaches the search server, and how it prints the answers.

Normal path: launchd starts the server. When this state home's server agent is loaded (the profile's label
prefix plus ".server": its plist in ~/Library/LaunchAgents names a listener socket that resolves to this
home's run/server.sock, and `launchctl print gui/<uid>/<label>` exits 0), the client connects to
run/server.sock. launchd owns that socket, so the connect succeeds at once and launchd starts the server
(ProcessType Interactive), which answers once its embedder is loaded. The home can be any folder
(HAYFIND_HOME, a link to it, the default): the check compares resolved socket paths.

Fallback: direct spawn (the agent isn't installed yet, a scratch or test home). The client spawns
`hayfind-run server serve --bind run/server-direct.sock` on the venv Python in its own session, with a clean
environment, and polls the socket every 250 ms. Such a server runs at the caller's priority, and its
answers say so.

A server answers `restarting` (with "retry": true) when it leaves rather than answer from settings that moved
since it started (the profile, the space searches use) or, started on /usr/bin/python3, when a venv exists now.
request() then waits for it to let go of run/server.lock and asks once more, of a server started afresh (or,
under launchd, the job launchd starts again). It asks once more, too, when the connection ends without an answer, as
one does that reaches a server right after `hayfind server stop`: only what changes nothing (ASKED_AGAIN).

One JSON object per line each way; protocol version 1. stdlib only; runs on /usr/bin/python3 3.9.6.

Environment read here (besides common's):
  HAYFIND_VENV_PYTHON  the venv interpreter (default ~/.hayfind/venv/bin/python); tests point it
                       at another venv
  HAYFIND_NO_LAUNCHD   1 = never use the launchd socket (selftest sets it)
"""
from __future__ import annotations

import errno
import fcntl
import json
import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

from hayfind import common as C
from hayfind import file_links as FL
from hayfind import found_names, mentions, places, reopen
from hayfind import statefolder as SF

HERE = Path(__file__).resolve().parent
PROTOCOL = 1
POLL_S = 0.25
RETRY_WAIT_S = 30                    # how long a retry waits for the server that answered `restarting` to leave
CLOSED_WAIT_S = 10                   # the same for one that closed the connection, which may be staying
# The requests that change nothing in what hayfind keeps of the user's things (a search or a read is logged): asked once
# more when the server closed the connection before it answered. Whether it did a `mark` or a `forget` can't be told.
ASKED_AGAIN = ("ping", "status", "search", "show", "link", "history")
NOTE_DIRECT = "server not under launchd: running at the caller's priority"
OFFLINE_ENV = {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1", "TOKENIZERS_PARALLELISM": "false",
               "HF_HUB_DISABLE_TELEMETRY": "1", "DO_NOT_TRACK": "1", "ORT_DISABLE_TELEMETRY": "1"}

LAST_PATH = None          # "launchd" or "direct": how the last ensure_server() reached the server


def _server_label():
    """The server job's label: the profile's launchd.label_prefix plus ".server" (labels.py)."""
    from hayfind import labels
    try:
        return labels.label("server", C.SETTINGS.get("launchd.label_prefix"))
    except ValueError:
        return labels.label("server")


LABEL_SERVER = _server_label()


class ServerError(RuntimeError):
    """The server can't be reached, didn't answer, or answered something unreadable."""


class ClosedError(ServerError):
    """The server ended the connection before it answered: it was leaving, or it failed."""


class ProtocolError(ServerError):
    """The server speaks another protocol version: the deployed code and this client differ."""


class AnswerError(ServerError):
    """What came back isn't an answer of hayfind's: no JSON, or no object."""


def venv_python():
    return Path(os.environ.get("HAYFIND_VENV_PYTHON") or C.P.venv_python)


def script(name):
    """A libexec program to run on the venv: the deployed copy when there is one, else the one beside this
    file (the first build, before deploy, and tests)."""
    p = C.P.code / "hayfind" / "libexec" / name
    return p if p.is_file() else HERE / "libexec" / name


def server_plist(label=None):
    """Where the server job's plist is installed: ~/Library/LaunchAgents/<label>.plist."""
    return Path.home() / "Library" / "LaunchAgents" / ((label or LABEL_SERVER) + ".plist")


def _listener_paths(d):
    """The SockPathName of every socket a job's plist asks launchd for."""
    out = []
    socks = d.get("Sockets") if isinstance(d, dict) else None
    for v in (socks.values() if isinstance(socks, dict) else ()):
        for x in (v if isinstance(v, list) else [v]):
            if isinstance(x, dict) and isinstance(x.get("SockPathName"), str):
                out.append(x["SockPathName"])
    return out


def serves_this_home(label=None):
    """True when the server agent serves this state home: its installed plist names a listener socket whose
    resolved path is this home's run/server.sock, resolved (realpath: a home reached through a link, or named
    by HAYFIND_HOME, counts as itself). A scratch or test home, or one another install's agent serves, is not
    served. Reads the plist only; asks launchd nothing."""
    import plistlib
    try:
        with open(str(server_plist(label)), "rb") as f:
            d = plistlib.load(f)
    except Exception:                                # noqa: BLE001  (missing, unreadable or not a plist)
        return False
    try:
        mine = os.path.realpath(str(C.P.sock))
        return any(os.path.realpath(p) == mine for p in _listener_paths(d))
    except (OSError, ValueError):
        return False


def is_real_home():
    """The old name of serves_this_home(), kept for its callers."""
    return serves_this_home()


def _launchctl_standin():
    """Under fake models: the stand-in by the absolute path it resolves to (a bare name through PATH, as
    subprocess would look it up), or /usr/bin/false when it is unnamed, resolves to nothing absolute, or is the
    real launchctl (by path, a link or a hard link)."""
    exe = os.environ.get("_HAYFIND_LAUNCHCTL") or "/usr/bin/false"
    if not os.path.isabs(exe):
        exe = shutil.which(exe) if os.sep not in exe else None
        if not exe or not os.path.isabs(exe):
            return "/usr/bin/false"
    try:
        if os.path.realpath(exe) == "/bin/launchctl" or os.path.samefile(exe, "/bin/launchctl"):
            return "/usr/bin/false"
    except OSError:
        pass
    return exe


def launchctl(*args, timeout=10):
    exe = "/bin/launchctl"
    if C.FAKE_MODELS:              # under fake models only the stand-in, never the real launchctl
        exe = _launchctl_standin()
    try:
        r = subprocess.run([exe] + list(args), capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout
    except (OSError, subprocess.SubprocessError):
        return 1, ""


def agent_info(label=None):
    """None when the agent isn't loaded; else {"state": "running"|…, "pid": int|None}."""
    code, out = launchctl("print", "gui/%d/%s" % (os.getuid(), label or LABEL_SERVER))
    if code != 0:
        return None
    info = {"state": None, "pid": None}
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("state = ") and info["state"] is None:
            info["state"] = s.split("=", 1)[1].strip()
        elif s.startswith("pid = ") and info["pid"] is None:
            try:
                info["pid"] = int(s.split("=", 1)[1].strip())
            except ValueError:
                pass
    return info


_LAUNCHD = None


def use_launchd():
    """The launchd agent serves only the state home whose socket it owns (serves_this_home): any other home,
    a scratch or test one included, spawns its own server."""
    global _LAUNCHD
    if _LAUNCHD is None:
        if os.environ.get("HAYFIND_NO_LAUNCHD") == "1" or not serves_this_home():
            _LAUNCHD = False
        else:
            _LAUNCHD = agent_info() is not None
    return _LAUNCHD


def _connect(path):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.connect(str(path))
    except OSError:
        s.close()
        raise
    return s


def server_lock_free():
    """True if no server holds run/server.lock (so one should be spawned). A held lock means a server is
    starting or running; the kernel drops it if that server died."""
    try:
        fd = os.open(str(C.P.server_lock), os.O_RDWR | os.O_CREAT, 0o600)
    except OSError:
        return True
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as e:
        if e.errno in (errno.EWOULDBLOCK, errno.EAGAIN):
            return False
        return True
    finally:
        os.close(fd)                                     # closing releases our momentary lock
    return True


def spawn_env():
    env = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "HOME": str(Path.home()), "LANG": "en_US.UTF-8",
           "PYTHONDONTWRITEBYTECODE": "1"}
    env.update(OFFLINE_ENV)
    for k, v in os.environ.items():
        if k.startswith("HAYFIND_"):
            env[k] = v
    for k in ("HF_HOME", "HF_HUB_CACHE"):      # the model cache's overrides (contract 4.2), as the jobs carry them
        if os.environ.get(k):
            env[k] = os.environ[k]
    return env


# ------------------------------------------------------------------ the direct server's Python

SYSTEM_PYTHON = "/usr/bin/python3"
STDLIB_SERVER = "_HAYFIND_SERVER_STDLIB"    # "1" in the environment of a server spawn_direct starts on SYSTEM_PYTHON


def _exact_only_profile():
    """True when the profile in force runs no embedder (tiers.current()); False when the tier data can't say or
    isn't there."""
    try:
        import importlib
        return bool(importlib.import_module("hayfind.tiers").current()["exact_only"])
    except Exception:                                    # noqa: BLE001
        return False


def server_python():
    """(interpreter, stdlib) for a server the client starts itself: the venv's Python; or /usr/bin/python3
    (stdlib True) when there is no venv or the profile runs no embedder. Exact searches, show, mark, forget,
    status and ping need nothing but the standard library, so they work on every install. That server answers
    a search by meaning in exact mode on a profile that runs no embedder, and no-vectors on a tier with one
    (server.no_vectors_why), loading nothing and never taking the GPU lock."""
    py = venv_python()
    if py.exists() and not _exact_only_profile():
        return py, False
    return Path(SYSTEM_PYTHON), True


def spawn_direct():
    """Start `hayfind-run server serve --bind run/server-direct.sock` and return its pid: on the venv, or on
    /usr/bin/python3 marked STDLIB_SERVER when there is no venv or the profile runs no embedder (server_python),
    either one in isolated mode (-I -B: no PYTHON* variable, user site-packages or script folder reaches it, and it
    writes no bytecode). A /bin/sh in a new session backgrounds it and exits at once, so the server is
    nobody's child: it outlives the command or agent turn that started it, and never lingers as a zombie of the
    client. stdin is /dev/null; stdout and stderr are appended to logs/server.log. The state folder must be there:
    only `hayfind setup` makes it (0700, with its Time Machine exclusion), so without it this refuses and makes
    nothing; its run/ and logs/ are made 0700 when missing."""
    if not C.HOME.is_dir():
        raise ServerError(SF.missing_text(C.HOME))
    py, stdlib = server_python()
    if not py.exists():
        raise ServerError("no venv at %s and no %s: `hayfind setup --venv` makes the venv" % (venv_python(), py))
    C.P.run.mkdir(mode=0o700, exist_ok=True)
    C.P.logs.mkdir(mode=0o700, exist_ok=True)
    log = C.P.logs / "server.log"
    os.close(os.open(str(log), os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600))
    env = spawn_env()
    env["_HAYFIND_SERVER_LOG"] = str(log)
    if stdlib:
        env[STDLIB_SERVER] = "1"
    cmd = [str(py), "-I", "-B"]                           # -I ignores the env's PYTHONDONTWRITEBYTECODE: -B instead
    cmd += [str(script("hayfind-run")), "server", "serve", "--bind", str(C.P.sock_direct)]
    try:
        r = subprocess.run(["/bin/sh", "-c", '"$@" </dev/null >>"$_HAYFIND_SERVER_LOG" 2>&1 & echo $!', "sh"] + cmd,
                           capture_output=True, text=True, cwd=str(Path.home()), env=env, start_new_session=True,
                           timeout=30)
        return int(r.stdout.strip())
    except (OSError, ValueError, subprocess.SubprocessError) as e:
        raise ServerError("couldn't start the server: %s" % e)


def _alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def ensure_server(timeout_s=150, spawn=True):
    """A connected socket to the server. Through launchd when its agent is loaded; else the direct socket,
    spawning a server if none holds server.lock (unless spawn is False). spawn False keeps this process from starting
    a server itself, no more: with the agent loaded the connection makes launchd start its server when none runs,
    which `hayfind mcp` and `status` count on. Who must start none at all looks for a running one right before it
    asks (doctor._server_running)."""
    global LAST_PATH
    if use_launchd():
        LAST_PATH = "launchd"
        try:
            return _connect(C.P.sock)
        except OSError as e:
            raise ServerError("launchd's socket %s refused the connection (%s): is the agent loaded?" % (C.P.sock, e))
    LAST_PATH = "direct"
    try:
        return _connect(C.P.sock_direct)
    except OSError as e:
        if e.errno not in (errno.ENOENT, errno.ECONNREFUSED):
            raise ServerError("can't connect to %s: %s" % (C.P.sock_direct, e))
        if not spawn:
            raise ServerError("no server is running")
    pid = spawn_direct() if server_lock_free() else None
    t0 = time.time()
    said = False
    while time.time() - t0 < timeout_s:
        try:
            return _connect(C.P.sock_direct)
        except OSError:
            pass
        if pid is not None and not _alive(pid):
            raise ServerError("the server (pid %d) exited before listening; see %s" % (pid, C.P.logs / "server.log"))
        if not said and time.time() - t0 > 1:
            print("starting the search server…", file=sys.stderr, flush=True)
            said = True
        time.sleep(POLL_S)
    raise ServerError("the server didn't open %s within %d s; see %s" % (C.P.sock_direct, timeout_s,
                                                                         C.P.logs / "server.log"))


def _read_line(s, timeout_s):
    buf = b""
    t0 = time.time()
    said = False
    while b"\n" not in buf:
        left = timeout_s - (time.time() - t0)
        if left <= 0:
            raise ServerError("no answer from the server within %d s" % timeout_s)
        s.settimeout(min(1.0, left) if not said else left)
        try:
            part = s.recv(65536)
        except socket.timeout:
            if not said:
                # A warm full search takes a while too when the profile reranks, so say both.
                print("searching (a full search with a reranker takes a while; a cold start loads the models first)…",
                      file=sys.stderr, flush=True)
                said = True
            continue
        if not part:
            raise ClosedError("the server closed the connection without answering")
        buf += part
    return buf.split(b"\n", 1)[0]


def wait_server_gone(timeout_s=RETRY_WAIT_S):
    """Waits until no server holds run/server.lock (the one that answered `restarting` has left), at most
    `timeout_s` seconds; True when it is free."""
    t0 = time.time()
    while True:
        if server_lock_free():
            return True
        if time.time() - t0 >= timeout_s:
            return False
        time.sleep(POLL_S / 2)


def request(op, timeout_s=150, spawn=True, **fields):
    """Send one request (protocol version 1, docs/contracts.md 3) and return the server's answer as a dict (ok,
    error, results …), with `via` saying how it was reached. A search answered by a direct server gets its
    note saying so, unless it was answered in exact mode, which loads no model. An answer with "retry" (the
    server left without answering: `restarting`) is asked once more, of a server started afresh, once the old
    one has let go of run/server.lock; with spawn False it is returned as it is. So is a request of ASKED_AGAIN when
    the server closed the connection without an answer; any other, or one with spawn False, raises ClosedError."""
    try:
        resp = _request_once(op, timeout_s, spawn, fields)
    except ClosedError:
        if not spawn or op not in ASKED_AGAIN:
            raise
        wait_server_gone(CLOSED_WAIT_S)
        return _request_once(op, timeout_s, spawn, fields)
    if spawn and not resp.get("ok") and resp.get("retry") is True:
        wait_server_gone()
        resp = _request_once(op, timeout_s, spawn, fields)
    return resp


def _request_once(op, timeout_s, spawn, fields):
    """One connection, one request, one answer (request() without its retry)."""
    s = ensure_server(timeout_s=timeout_s, spawn=spawn)
    try:
        msg = {"v": PROTOCOL, "op": op}
        msg.update(fields)
        s.settimeout(30)
        s.sendall(json.dumps(msg, ensure_ascii=False).encode("utf-8") + b"\n")
        line = _read_line(s, timeout_s)
    except OSError as e:
        raise (ClosedError if isinstance(e, ConnectionError) else ServerError)("talking to the server failed: %s" % e)
    finally:
        s.close()
    try:
        resp = json.loads(line.decode("utf-8"))
    except (ValueError, RecursionError):
        raise AnswerError("the server's answer isn't JSON")
    if not isinstance(resp, dict):
        raise AnswerError("the server's answer isn't a JSON object")
    if not resp.get("ok") and resp.get("error") == "protocol":
        raise ProtocolError("the server speaks another protocol version: run `hayfind deploy`")
    resp["via"] = LAST_PATH
    if LAST_PATH == "direct" and op == "search" and resp.get("mode_used") != "exact":
        notes = resp.setdefault("notes", [])
        if not any("not under launchd" in str(n) for n in notes):
            notes.append(NOTE_DIRECT)
    return resp

# ------------------------------------------------------------------ text output

STATE_NOTE = {"evicted": "evicted from iCloud", "missing": "transcript expired; text kept"}


def _short(path, keep_head=2):
    parts = [p for p in path.split("/") if p]
    if len(parts) <= keep_head + 2:
        return "/".join(parts)
    return "/".join(parts[:keep_head]) + "/…/" + parts[-1]


def _one_line(s, width=200):
    s = " ".join((s or "").split())
    return s if len(s) <= width else s[:width - 1].rstrip() + "…"


def _spec_describe(r):
    """The installed reader's own describe(r) for this result's source, else None: no such reader, a reader
    whose spec has none, or one that raises (a SystemExit too, never ^C) or answers something other than a
    string (the generic line is used then; docs/contracts.md 2.1). A line break in what it answers becomes a
    space, so a result stays one line of the text output."""
    src = r.get("source")
    if not isinstance(src, str) or not src:
        return None
    try:
        from hayfind import sources
        spec = sources.spec(src)
        fn = spec.describe if spec is not None else None
        if fn is None:
            return None
        out = fn(r)
    except (Exception, SystemExit):                      # noqa: BLE001  (a plug-in's bug never stops the output)
        return None
    return " ".join(out.splitlines()) if isinstance(out, str) else None


def describe(r):
    """The middle of a result line, per source. Any other reader's result: what its spec's describe(r) gives,
    else its title (else the document id), then the values of its own source object (the one dict a result
    carries beside the keys every result has)."""
    src, title = r.get("source"), _one_line(r.get("title") or "", 90)
    path = r["path"] if isinstance(r.get("path"), str) else ""
    if src == "convo":
        sess = (r.get("session") or {}).get("id") or r["doc_id"].split(":", 1)[-1]
        return "%s          session %s" % (title or "(untitled)", sess)
    if src == "file":
        n = len(r.get("locations") or [])
        extra = "   (+%d cop%s)" % (n - 1, "y" if n == 2 else "ies") if n > 1 else ""
        head = FL.plain(_short(path))
        if title and title not in path and title != os.path.basename(path):
            head += " › " + title
        return head + extra
    if src == "page":
        p = r.get("page") or {}
        snap = (p.get("fetched_at") or "")[:10]
        ns = len(p.get("sessions") or [])
        bits = []
        if snap:
            bits.append("snapshot %s" % snap)
        if ns:
            bits.append("from %d session%s" % (ns, "" if ns == 1 else "s"))
        return '"%s" %s%s' % (title, p.get("url") or path, " (%s)" % ", ".join(bits) if bits else "")
    if src == "reminder":
        m = r.get("reminder") or {}
        bits = [title]
        if m.get("list"):
            bits.append("list %s" % m["list"])
        if m.get("done"):
            bits.append("done %s" % m["done"])
        elif m.get("open") not in (None, False, 0, "0"):
            bits.append("open")
        if m.get("due"):
            bits.append("due %s" % m["due"])
        return " · ".join(bits)
    if src == "note":
        folder = (r.get("note") or {}).get("folder")
        return title + (" · %s" % folder if folder else "")
    own_line = _spec_describe(r)
    if own_line is not None:
        return own_line
    from hayfind.registry import RESERVED_RESULT_KEYS
    own = [_one_line("%s" % x, 90) for k, v in r.items() if isinstance(v, dict) and k not in RESERVED_RESULT_KEYS
           for x in v.values() if isinstance(x, (str, int, float)) and not isinstance(x, bool) and "%s" % x]
    return " · ".join([title or r.get("doc_id", "")] + own) if own else (title or r.get("doc_id", ""))


def format_results(resp, as_json=False):
    """The answer as the command line prints it, already filtered for a terminal, whoever prints it: the text
    through cli.term_text, the JSON through cli.json_text (every character kept, DEL and C1 as escapes). What a
    document says is on the title's line or behind `snippet:`, so nothing in it reads as a line of hayfind's own."""
    from hayfind.cli import json_text, term_text
    if as_json:
        return json_text(json.dumps(resp, ensure_ascii=False, indent=1))
    res = resp.get("results") or []
    t = (resp.get("timings") or {}).get("total_ms")
    head = ["hayfind", '"%s"' % _one_line(resp.get("query") or "", 120), resp.get("mode_used") or "?",
            "%d hit%s" % (len(res), "" if len(res) == 1 else "s")]
    if t is not None:
        head.append("%.1f s" % (float(t) / 1000))
    if resp.get("search_id") is not None:
        head.append("search %s" % resp["search_id"])
    lines = [" · ".join(head)]
    for n in resp.get("notes") or []:
        lines.append("   note: %s" % n)
    for r in res:
        state = STATE_NOTE.get(r.get("state"))
        line = "%d. %-8s  %-10s  %s" % (r.get("rank") or 0, r.get("source") or "", r.get("date") or "", describe(r))
        if state:
            line += "   (%s)" % state
        lines.append(line)
        where = FL.checked(r)["where"]                   # not the links: `hayfind show` has them
        if where:
            lines.append("   where: " + where)
        lines += ["   " + x for x in reopen.lines(r)]
        place = places.line(r)
        if place:
            lines.append("   " + place)
        if r.get("source") != "reminder" and r.get("snippet"):
            lines.append("   snippet: " + _one_line(r["snippet"]))
        lines += ["   " + x for x in mentions.lines(r, link=False)]
        if r.get("flags"):
            lines.append("   flags: %s" % ", ".join("%s" % f for f in r["flags"]))
    names = found_names.lines(resp, link=False)
    if not res and not names:
        lines.append("no results")
    lines += names
    if resp.get("search_id") is not None and (res or not names):       # a name can't be marked, only a text
        lines.append("mark: hayfind mark %s used <n>   · or: reworded | kept-prompting | not-it [--found <doc>]"
                     % resp["search_id"])
    return term_text("\n".join(" ".join(x.splitlines()) for x in lines))
