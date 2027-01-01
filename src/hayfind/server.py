"""server.py: the search server. Runs on the venv Python.

    hayfind-run server serve --launchd        the server's launchd job (<label prefix>.server)
    hayfind-run server serve --bind PATH      fallback (direct spawn by the client) and tests
        [--idle 600] [--read-timeout 30] [--gpu-wait 90] [--grace 15]

Protocol: one JSON object per line each way, ONE request per connection (the server closes it after the
answer), one connection at a time: the GPU is serial, so a second client simply waits in accept. Each
connection has --read-timeout seconds to send its request line, so a stuck client can't hold the server.

    {"v":1,"op":"ping"} · {"v":1,"op":"status"} · {"v":1,"op":"shutdown"}
    {"v":1,"op":"search","query":"…","mode":"full|fast|exact","scope":{…Scope…},"k":8,
     "asker":"claude-session","initiator":"owner","session_id":"…","log":true,"fallback_exact":false}
    {"v":1,"op":"show","doc_id":"…","chunk":null} · {"v":1,"op":"forget","doc_id":"…"}
    {"v":1,"op":"link","path":"/…","asker":"mcp"}
    {"v":1,"op":"mark","search_id":12|"last","outcome":"used","docs":["1"],"found":null,"note":null,
     "asker":"cli","session_id":"…"} · {"v":1,"op":"history","limit":20}

The query API of docs/contracts.md 3. Every request carries "v": 1; a missing or other `v` answers
{"ok": false, "error": "protocol"} (the client then says "run deploy"). The exact mode runs here too, so a
front end never reads the index itself. Who asks is the peer's uid, read from the socket (getpeereid): the
server's own user is the owner. forget, shutdown, replay, report and history are the owner's alone, and anyone else
gets `forbidden` for them (and only for them); anyone else gets ping and status without detail ({ok, pong,
v} and {ok, v, up}), searches without timings or the index block, a refusal for every link, and a mark answered as
one for a search the log doesn't hold. The owner's status carries what `status --json` shows under "status". replay and
report still run from the command line, not over the socket. A document someone may not see reads as
missing, never as forbidden.
On a profile that runs no embedder (tier 0, or no usable embedder) a search by meaning is answered in exact
mode, which is all such a profile runs. The client starts the server on /usr/bin/python3 when there is no
venv or the profile runs no embedder; without a venv it answers every op but a search by meaning on a model
tier, which it answers no-vectors without taking the GPU lock (no_vectors_why). On the venv, a search by meaning
before the main space holds any vector (before the first embed) is answered no-vectors the same way, before the
GPU lock or any model (Server.vectors_missing), so an embed started then runs at once.
Errors: protocol · bad-request · unknown-op · empty-query · busy (GPU held past --gpu-wait; the server
exits after answering) · no-vectors · lock-mismatch · sanity · already-running · forbidden · internal ·
restarting (with "retry": true: the server leaves without answering from settings that moved, and the client
asks once more, of a server it starts afresh).

Loading is lazy. launchd starts a socket job once when it is bootstrapped, which includes every login,
with no search waiting (proven with a throwaway agent on 2026-11-02), so the server loads nothing
at start: the GPU lock and the embedder are taken on the first search by meaning once the main space holds a
vector, the reranker on the first full
search after the memory check, the matrix whenever index_gen or vec_gen moved. Under launchd, a server
that gets no connection within --grace seconds of starting leaves at once.

It exits after --idle seconds without a request, after the current request once code/DEPLOYED.json's
tree_hash differs from the one it started with, on SIGTERM, and on a shutdown op. Under launchd the socket
stays open, and the next search starts it again.

It answers only from the settings it started with: the profile file and the record of the space searches use
(<state>/vec/main.json), each stamped at start (its path, inode, size and mtime_ns; settings_stamps). After every
accept, before the request is read, the stamps are taken again; when either moved (a `profile set-tier`, a
promotion, a profile edited by hand), the request is answered `restarting` (a shutdown is answered as usual) and
the server leaves, so the next one loads the new tier and space. A server whose profile or selection already
differed from the files when it started (a change between its import and its first request) leaves the same
way on its first request.
"""
from __future__ import annotations

import argparse
import contextlib
import ctypes
import dataclasses
import errno
import fcntl
import json
import math
import os
import select
import signal
import socket
import sqlite3
import struct
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from hayfind import common as C  # noqa: E402
from hayfind import gpu as gpu_lock  # noqa: E402
from hayfind import members  # noqa: E402
from hayfind import models as M  # noqa: E402
from hayfind import profile_store  # noqa: E402
from hayfind import removal  # noqa: E402
from hayfind import statefolder as SF  # noqa: E402
from hayfind.readers import names  # noqa: E402

PROTO = 1
GPU_WAIT_S = 90
READ_TIMEOUT_S = 30
LAUNCHD_GRACE_S = 15
RERANKER_MIN_FREE_GIB = C.reranker_floor_gib()   # GiB available (free_gib); profile memory.reranker_min_free_gib
COVERAGE_NOTE_BELOW = 0.95          # "index building: NN%" while fewer chunks than this have a vector
MAX_LINE = 1 << 20
MAX_K = 50
MAX_PATHS = 64                # scope.paths: folders in one search
SOCK_MAX = 103                      # sun_path is 104 bytes with its NUL
OWNER_ONLY = ("forget", "shutdown", "replay", "report", "history")   # the only ops `forbidden` ever answers
FALLBACK_ERRORS = ("busy", "no-vectors", "lock-mismatch", "sanity", "internal")   # fallback_exact answers these
RESTARTING = "restarting"           # the server leaves for settings that moved; the client asks once more
SHOW_KEYS = ("doc_id", "source", "title", "date", "date_last", "path", "state", "extra", "n_chunks")
# The built-in readers that make one document per path: forget records these by path. Any other reader's
# documents (notes and reminders, which have none; a plug-in's, which may share one path, as the rows of one
# file do) are recorded by doc id, however many documents share the path at the time.
FORGET_BY_PATH = ("file", "page", "convo")
NO_ANSWER = "a drive isn't answering, so hayfind can't tell which document that path is"
FORGET_NO_ANSWER = "a drive isn't answering. Nothing was forgotten: try again later"
LIST_DAMAGED = ("The list of file names is damaged and couldn't be changed. A search doesn't show what you've forgotten, "
                "but the file name may still be in the index.")
FORGET_WAIT_S = 5.0       # how long forget waits for a run it asked to stop; searches wait meanwhile

EXIT_OK, EXIT_USAGE, EXIT_NO_HOME, EXIT_SOCKET, EXIT_BUSY = 0, 2, 3, 4, 5

# ------------------------------------------------------------------ sockets


def launchd_socket(name="Listener"):
    """The listening socket launchd holds for this job (its Sockets key), via launch_activate_socket(3)."""
    libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    fn = libc.launch_activate_socket
    fn.argtypes = [ctypes.c_char_p, ctypes.POINTER(ctypes.POINTER(ctypes.c_int)), ctypes.POINTER(ctypes.c_size_t)]
    fn.restype = ctypes.c_int
    fds = ctypes.POINTER(ctypes.c_int)()
    cnt = ctypes.c_size_t(0)
    rc = fn(name.encode(), ctypes.byref(fds), ctypes.byref(cnt))
    if rc != 0:
        raise OSError(rc, "launch_activate_socket(%s): %s" % (name, os.strerror(rc)))
    try:
        socks = [socket.socket(fileno=fds[i]) for i in range(cnt.value)]
    finally:
        libc.free(fds)
    if not socks:
        raise OSError(errno.ENOENT, "launchd handed over no socket named %s" % name)
    for s in socks[1:]:
        s.close()
    return socks[0]


def bind_socket(path):
    """A listening unix socket at path, 0600. A leftover socket file is replaced (the caller holds
    server.lock, so no other server is using it); anything else at the path is refused."""
    path = str(path)
    if len(path.encode()) > SOCK_MAX:
        raise OSError(errno.ENAMETOOLONG, "socket path is %d bytes; the limit is %d" % (len(path.encode()), SOCK_MAX))
    try:
        st = os.lstat(path)
        import stat as _stat
        if not _stat.S_ISSOCK(st.st_mode):
            raise OSError(errno.EEXIST, "%s exists and isn't a socket" % path)
        os.unlink(path)
    except FileNotFoundError:
        pass
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old = os.umask(0o177)
    try:
        s.bind(path)
    finally:
        os.umask(old)
    os.chmod(path, 0o600)
    s.listen(16)
    return s


def read_line(conn, limit=MAX_LINE):
    buf = b""
    while b"\n" not in buf:
        part = conn.recv(65536)
        if not part:
            break
        buf += part
        if len(buf) > limit:
            raise ValueError("request too long")
    return buf.split(b"\n", 1)[0]


_LIBC = []


def peer_uid(conn):
    """The effective uid of the process at the other end of a unix socket connection: getpeereid(3), which
    macOS answers from the socket's LOCAL_PEERCRED (SO_PEERCRED where there is no getpeereid). None when it
    can't be read; the caller then treats the peer as not the owner. Under fake models HAYFIND_FAKE_PEER_UID
    stands in for it (tests); anywhere else that variable is ignored."""
    if M.fake_models() and os.environ.get("HAYFIND_FAKE_PEER_UID"):
        try:
            return int(os.environ["HAYFIND_FAKE_PEER_UID"])
        except ValueError:
            return None
    try:
        fd = conn.fileno()
    except (OSError, ValueError):
        return None
    try:
        if not _LIBC:
            _LIBC.append(ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True))
        fn = _LIBC[0].getpeereid
        fn.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_uint32), ctypes.POINTER(ctypes.c_uint32)]
        fn.restype = ctypes.c_int
        uid, gid = ctypes.c_uint32(), ctypes.c_uint32()
        if fn(fd, ctypes.byref(uid), ctypes.byref(gid)) == 0:
            return int(uid.value)
        return None
    except (OSError, AttributeError):
        pass
    so = getattr(socket, "SO_PEERCRED", None)
    if so is not None:
        try:
            return struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, so, struct.calcsize("3i")))[1]
        except (OSError, struct.error):
            pass
    return None


def is_owner(uid):
    """The owner is the server's own user: a peer whose uid can't be read never is."""
    return uid is not None and uid == os.geteuid()


# What a peer who isn't the owner gets of a search result, of `show`'s document and of the source object in either.
# Only what is named here: a key a reader adds later stays with the owner until it is named.
RESULT_FOR_OTHERS = ("rank", "doc_id", "source", "title", "date", "path", "locations", "snippet", "chunk_seq",
                     "chunk_date", "score_vec", "score_rr", "score_bm25", "matched", "state", "flags", "place", "inside")
DOC_FOR_OTHERS = ("doc_id", "source", "title", "date", "date_last", "path", "state", "n_chunks", "chunks", "flags", "inside")
SOURCE_FOR_OTHERS = {"session": ("id", "short"), "page": ("url", "fetched_at", "sessions"), "note": ("folder",),
                     "reminder": ("list", "open", "due", "done")}


def _for_others(op, resp):
    """What a peer who isn't the owner gets back: ping and status without detail, a search without its
    timings and index block, an internal error without its detail, no GPU owner record, the named keys of each result
    and document (_named), and no file by its name."""
    if not resp.get("ok"):
        drop = ("owner", "detail") if resp.get("error") == "internal" else ("owner",)
        return {k: v for k, v in resp.items() if k not in drop}
    if op == "ping":
        return {"ok": True, "pong": True, "v": PROTO}
    if op == "status":
        return {"ok": True, "v": PROTO, "up": True}
    if op == "search":
        resp = {k: v for k, v in resp.items() if k not in ("timings", "index", "names")}
        return dict(resp, results=[_named(r, RESULT_FOR_OTHERS) for r in resp.get("results") or []])
    if isinstance(resp.get("doc"), dict):               # `extra` and `tags` stay, empty: a client reads them
        return dict(resp, doc=dict(_named(resp["doc"], DOC_FOR_OTHERS), extra={}, tags=[]))
    return resp


def _named(r, keys):
    """The keys of a result or document that `keys` names, and of its source object those SOURCE_FOR_OTHERS names. A
    conversation has no path and no locations: Claude Code names its folder after the one the owner worked in."""
    out = {k: r[k] for k in keys if k in r}
    for field, names in SOURCE_FOR_OTHERS.items():
        if field in r:
            obj = r[field]
            out[field] = {k: obj[k] for k in names if k in obj} if isinstance(obj, dict) else None
    if r.get("source") == "convo":
        out.update({k: v for k, v in (("path", None), ("locations", [])) if k in out})
    return out


def restarting(why):
    """The answer of a server that leaves rather than answer from settings that moved: `retry` tells the client
    to ask once more, of a server started afresh (client.request)."""
    return {"ok": False, "error": RESTARTING, "retry": True, "detail": why}


def _stamp(path):
    """(path, inode, size, mtime_ns) of the file at `path` as stat sees it (a link followed); the three are None
    when there is no file."""
    try:
        st = os.stat(str(path))
    except OSError:
        return (str(path), None, None, None)
    return (str(path), st.st_ino, st.st_size, st.st_mtime_ns)


def profile_file():
    """The profile file this process reads, as config.load finds it: HAYFIND_PROFILE, else the default place."""
    from hayfind import config
    raw = os.environ.get(config.ENV_PROFILE)
    return config.expand(raw if raw and raw.strip() else config.DEFAULT_PATH)


def settings_stamps():
    """{"profile": stamp, "space": stamp}: the profile file and the record of the space searches use
    (<state>/vec/main.json), each as _stamp gives it."""
    from hayfind import tiers
    return {"profile": _stamp(profile_file()), "space": _stamp(C.P.vec_dir / tiers.RECORD_NAME)}


def loaded_settings_current(models=None):
    """True when the profile and the selection this process loaded at import are what the files give now: the
    profile read again equals C.PROFILE, and the selection made again (models._select) equals models.SELECTION.
    False when either differs or can't be read. `models` is the models module (tests pass a stand-in)."""
    from hayfind import config
    m = M if models is None else models
    try:
        if config.load().data != C.PROFILE.data:
            return False
        return m._select() == m.SELECTION
    except Exception:                                             # noqa: BLE001
        return False


def exact_only_profile(models=None):
    """True when the profile runs no embedder: models.exact_only(), which the tiers bring (tier 0, or no usable
    embedder). False where models has none, or the tier data can't be read. `models` is the models module (tests
    pass a stand-in)."""
    fn = getattr(M if models is None else models, "exact_only", None)
    try:
        return bool(fn()) if fn is not None else False
    except Exception:                                             # noqa: BLE001
        return False


def _copies(db, gone):
    """(the files in archives, the loose ones) that stay and are the same as one of `gone`, as they're shown. The loose
    copies of a loose file aren't named."""
    stay = {}
    for doc_id in gone:
        stay.update(db.execute("SELECT doc_id, path FROM documents WHERE source='file' AND content_hash="
                               "(SELECT content_hash FROM documents WHERE doc_id=?)", (doc_id,)))
    for doc_id in gone:
        stay.pop(doc_id, None)
    return (sorted(members.shown(d, p) for d, p in stay.items() if members.is_member(d)),
            sorted(p for d, p in stay.items() if not members.is_member(d)) if members.is_member(gone[0]) else [])


def _index_keeper():
    """A read-only connection to index.db, opened before this process writes it and closed after the writer.
    The venv's SQLite deletes -wal and -shm when its last connection to a WAL database closes, and Apple's
    (/usr/bin/python3, which every other reader of the index runs on) then can't open the index read-only until
    a writer makes them again; with this connection still open, the writer's close isn't the last, and the
    read-only one leaves them. None when it can't be opened (they are gone already)."""
    import sqlite3
    import urllib.parse
    try:
        keep = sqlite3.connect("file:%s?mode=ro" % urllib.parse.quote(str(C.P.index_db)), uri=True, timeout=30)
    except sqlite3.Error:
        return None
    try:
        keep.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
    except sqlite3.Error:
        keep.close()
        return None
    return keep


# ------------------------------------------------------------------ small helpers


def free_gib():
    """Memory the kernel counts as available, in GiB: kern.memorystatus_level (the percentage behind Activity
    Monitor's memory pressure, and memory_pressure's "free percentage") × hw.memsize. It includes the file cache
    the kernel reclaims at once, which free + inactive + speculative + purgeable (vm_stat) leaves out: measured
    2026-11-02 on a 64 GiB Mac at 82 % available, that vm_stat sum was 39 GiB, and only ~23 GiB once the
    embedder was loaded, so the 24 GiB bar skipped the reranker on every full search (the smoke test caught it).
    The vm_stat sum stays as the fallback when the sysctl can't be read. With fake models,
    HAYFIND_FAKE_FREE_GB stands in (tests). The probes are tiers.free_gib's, which the stdlib side shares."""
    if M.fake_models() and os.environ.get("HAYFIND_FAKE_FREE_GB"):
        return float(os.environ["HAYFIND_FAKE_FREE_GB"])
    from hayfind import tiers
    return tiers.free_gib()


def vm_stat_gib():
    """free + inactive + speculative + purgeable memory in GiB, from /usr/bin/vm_stat (free_gib's fallback;
    tiers.vm_stat_gib)."""
    from hayfind import tiers
    return tiers.vm_stat_gib()


def reranker_floor_gib():
    """The memory a search needs available before it loads the reranker, in GiB: the profile's
    memory.reranker_min_free_gib, else the larger of the tier data's floor for the profile's reranker and 3/8
    of the Mac's memory (tiers.select), else RERANKER_MIN_FREE_GIB (3/8 of the Mac's memory)."""
    floor = (getattr(M, "SELECTION", None) or {}).get("reranker_min_free_gib")
    return float(floor) if floor is not None else RERANKER_MIN_FREE_GIB


def priority():
    try:
        out = subprocess.run(["/bin/ps", "-o", "pri=", "-p", str(os.getpid())], capture_output=True, text=True,
                             timeout=10).stdout
        return int(out.strip())
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _tree_hash_in(folder):
    try:
        with open(str(folder / "DEPLOYED.json"), encoding="utf-8") as f:
            return json.load(f).get("tree_hash")
    except (OSError, ValueError, AttributeError):
        return None


def deployed_tree_hash():
    """The tree hash of the code the `code` link points at now (what a new search would start)."""
    return _tree_hash_in(C.P.code)


def own_code_folder():
    """The folder this process's package was imported from: code-<stamp>/ in a deploy, src/ in a work tree."""
    return Path(__file__).resolve().parent.parent


def own_tree_hash():
    """The tree hash of the code this process runs: the DEPLOYED.json of the code-<stamp>/ folder its package
    was imported from (the shims pin one resolved folder, which the link may have left since). None when it
    runs from a work tree."""
    return _tree_hash_in(own_code_folder())


def code_folder_in_home(folder=None):
    """True when this process runs from one of this state home's deploys: the `code` link exists and its
    target sits in the same folder as ours. A deployed copy run against another home (install's selftest
    gives every test file a temp home with no link) is not one of them."""
    folder = own_code_folder() if folder is None else folder
    link = str(C.P.code)
    if not os.path.lexists(link):
        return False
    try:
        return Path(os.path.realpath(link)).parent == folder.parent
    except OSError:
        return False


def start_tree_hash():
    """The hash a server compares the link with after each request. Pinned to its own folder's hash when that
    folder is one of this home's deploys (a deploy between spawn and start moved the link, not this code);
    otherwise the link's hash at start, so it restarts only when the link moves."""
    own = own_tree_hash() if code_folder_in_home() else None
    return own if own is not None else deployed_tree_hash()


def _say(msg):
    print("%s server[%d] %s" % (C.now_iso(), os.getpid(), msg), file=sys.stderr, flush=True)


def _ms(t0):
    return int(round((time.perf_counter() - t0) * 1000))


def record_search(row):
    """The search log's record_search; imported late, so a logging problem never stops the server starting."""
    from hayfind import searchlog
    return searchlog.record_search(row)

# ------------------------------------------------------------------ the server


def app_off_words(source):
    """What a search that names an app that's off is told (MSG-17)."""
    from hayfind import overview as O
    words = O.APP_WORDS.get(source)
    return ("%s is switched off in hayfind, so this search leaves it out. "
            "`hayfind apps on %s --apply` brings it back." % (words[0] if words else source, O.app_name(source)))


class Server(object):
    def __init__(self, mode, listener, sock_path, idle_s, read_timeout, gpu_wait, grace):
        self.mode, self.listener, self.sock_path = mode, listener, sock_path
        self.idle_s, self.read_timeout, self.gpu_wait, self.grace = idle_s, read_timeout, gpu_wait, grace
        self.emb = self.rr = self.mx = self.gpu = None
        self.started = time.time()
        self.last = time.monotonic()
        self.served = 0
        self.stop = None                 # why the loop ends after the current request
        self.exit_code = EXIT_OK
        self.tree_hash = start_tree_hash()
        self.sock_ino = os.lstat(sock_path).st_ino if (mode == "bind" and sock_path) else None
        self.stamps = settings_stamps()                  # the profile and the space record, as they are now
        if not loaded_settings_current():                # either moved between import and now: leave at once
            self.stamps = dict(self.stamps, profile=None)

    # -------------------------------------------------- loop

    def loop(self):
        while self.stop is None:
            limit = self.grace if (self.mode == "launchd" and self.served == 0) else self.idle_s
            left = limit - (time.monotonic() - self.last)
            if left <= 0:
                self.stop = "no search waiting after launch" if (self.mode == "launchd" and self.served == 0) else "idle"
                break
            try:
                ready, _, _ = select.select([self.listener], [], [], min(left, 1.0))
            except InterruptedError:
                continue
            if not ready:
                continue
            try:
                conn, _ = self.listener.accept()
            except (BlockingIOError, InterruptedError):
                continue
            moved = self.settings_moved() if self.stop is None else None
            if moved:
                self.stop = moved                        # answer nothing from the old settings, then leave
            try:
                self.handle(conn, moved)
            finally:
                try:
                    conn.close()
                except OSError:
                    pass
            self.served += 1
            self.last = time.monotonic()
            if self.stop is None and deployed_tree_hash() != self.tree_hash:
                self.stop = "new code deployed"
        _say("exiting: %s" % self.stop)

    def settings_moved(self):
        """Why this server must leave before it answers again (the profile, or the record of the space searches
        use, moved since it started: settings_stamps), or None."""
        now = settings_stamps()
        if now["profile"] != self.stamps.get("profile"):
            return "the profile changed since this server started"
        if now["space"] != self.stamps.get("space"):
            return "the space searches use changed since this server started"
        return None

    def handle(self, conn, moved=None):
        """Reads one request and answers it. With `moved` (why the settings moved, settings_moved) a request in
        this protocol version is answered `restarting`, unless it is a shutdown, which dispatch answers as always;
        so is anything malformed or in another version."""
        conn.settimeout(self.read_timeout)
        try:
            line = read_line(conn)
        except socket.timeout:
            _say("dropped a connection that sent nothing within %g s" % self.read_timeout)
            return
        except (OSError, ValueError) as e:
            _say("dropped a connection: %s" % e)
            return
        if not line.strip():
            return
        try:
            req = json.loads(line.decode("utf-8"))
            if not isinstance(req, dict):
                raise ValueError("not an object")
            json.dumps(req, ensure_ascii=False).encode("utf-8")      # half a surrogate pair is no text
        except (ValueError, UnicodeDecodeError, RecursionError):
            resp = {"ok": False, "error": "bad-request"}
        else:
            if moved and req.get("op") != "shutdown" and type(req.get("v")) is int and req.get("v") == PROTO:
                resp = restarting("%s; ask again" % moved)
            else:
                resp = self.dispatch(req, peer_uid(conn))
        try:
            conn.sendall((json.dumps(resp, ensure_ascii=False) + "\n").encode("utf-8"))
        except OSError as e:
            _say("couldn't answer: %s" % e)

    def dispatch(self, req, peer=None):
        """One request -> its answer. `peer` is the asking process's uid (peer_uid); only the server's own user
        is the owner, so None (unknown) never is. The version comes first: a missing or other `v` is
        `protocol`, whoever asks. `forbidden` answers only the owner-only ops, and only for someone else."""
        v = req.get("v")
        if type(v) is not int or v != PROTO:               # 1.0 and true are not 1 either
            return {"ok": False, "error": "protocol", "v": PROTO}
        op = req.get("op")
        owner = is_owner(peer)
        if op in OWNER_ONLY and not owner:
            C.log_event("server_forbidden", op=op, peer=peer)
            return {"ok": False, "error": "forbidden", "op": op}
        try:
            resp = self._answer(op, req, owner)
        except Exception as e:                                    # noqa: BLE001
            resp = self._internal(op, e)
        return resp if owner else _for_others(op, resp)

    def _answer(self, op, req, owner):
        if op == "ping":
            return {"ok": True, "pong": True, "pid": os.getpid(), "mode": self.mode, "v": PROTO}
        if op == "status":
            resp = self.op_status()
            if owner:                                     # anyone else gets {ok, v, up} (_for_others)
                resp.update(self.owner_status())
            return resp
        if op == "shutdown":
            self.stop = "shutdown requested"
            return {"ok": True, "bye": True}
        if op == "search":
            return self._search(req, owner)
        if op == "show":
            return self.op_show(req, owner)
        if op == "link":
            return self.op_link(req, owner)
        if op == "mark":
            return self.op_mark(req, owner)
        if op == "forget":
            return self.op_forget(req)
        if op == "history":                               # the owner's (dispatch refuses anyone else)
            return self.op_history(req)
        if op in ("replay", "report"):                    # the owner's (dispatch refuses anyone else)
            return {"ok": False, "error": "unknown-op", "op": op,
                    "detail": "%s runs from the command line, not over the socket" % op}
        return {"ok": False, "error": "unknown-op", "op": op}

    @staticmethod
    def _internal(op, e):
        """The answer to a request that failed, and its lines in server.log and the event log: none repeats a value
        sqlite put in its error (error_text)."""
        C.print_error(e)
        C.log_event("server_error", op=op, error=C.error_text(e))
        return {"ok": False, "error": "internal", "detail": C.error_text(e)}

    def _search(self, req, owner=True):
        """A search in any mode. Its scope is checked first, so a source nothing answers to is refused rather
        than dropped (which would widen the search). The owner's answer gets `names` here, whichever way the texts
        were found."""
        err = self._check_scope(req)
        if err:
            return err
        missing = []                                  # infolder.ROOT_NOTE for each root the folders may lack
        forms, err = self._resolve_folders(req, missing, owner)
        if err:
            return err
        if not owner and missing:                     # which folder it is, is the owner's to know
            from hayfind import infolder
            missing = [infolder.ROOT_NOTE_OTHERS]
        resp = self._search_texts(req, owner, forms, missing)
        return dict(resp, names=self._names(req, forms)) if owner and resp.get("ok") else resp

    def _names(self, req, forms):
        """The files whose name fits the search (found_names.find). None of them when the list can't be read, or when
        the profile moved meanwhile: the texts are the answer, and what may be named is decided by the profile now."""
        from hayfind import found_names
        from hayfind import sources as S
        try:
            if not C.P.index_db.exists():
                return []
            off = S.off_sources()
            db = C.open_index(readonly=True)
            try:
                got = found_names.find(db, C.nfc(str(req.get("query") or "")), C.Scope.from_json(req.get("scope")),
                                       forms, off)
            finally:
                db.close()
            return [] if got and self.settings_moved() else got
        except Exception as e:                                    # noqa: BLE001
            C.log_event("names-search", error=type(e).__name__)
            return []

    def _search_texts(self, req, owner, forms, missing):
        """The search of what hayfind has read, `forms` being its folders and `missing` the notes about them
        (_resolve_folders). exact is answered from the index here, and so is a full or fast search on a profile
        that runs no embedder (exact_only_profile: tier 0, or no usable embedder), which is logged as exact; a
        note says why only to the owner, and only when the profile is exact only by mistake (the selection's
        exact_why), since tier 0 is a choice. Otherwise full and fast go to op_search, unless this server can't
        search by meaning at all (no_vectors_why: no-vectors, before any GPU lock), and with fallback_exact a
        search that can't run by meaning (busy, no vectors, a lock mismatch, a failed sanity check, an internal
        error) is answered in exact mode, with a note saying why; the log keeps the mode asked for. The note
        names who holds the GPU, or why there are no vectors, only to the owner."""
        if req.get("mode") == "exact":
            return self.op_search_exact(req, notes=missing, forms=forms)
        unable = None
        query = C.nfc(str(req.get("query") or "")).strip()
        by_meaning = req.get("mode") in (None, "", "full", "fast") and bool(query)
        if by_meaning and exact_only_profile():           # exact is all this profile runs
            why = (getattr(M, "SELECTION", None) or {}).get("exact_why")
            return self.op_search_exact(req, notes=([why] if why and owner else []) + missing, forms=forms)
        if by_meaning:
            leaving = self.venv_handover()
            if leaving:
                return restarting(leaving)
            unable = self.no_vectors_why()                # op_search answers a bad mode or an empty query itself
        if unable:
            resp = {"ok": False, "error": "no-vectors"}
            if owner:                                     # it names the venv or the interpreter
                resp["detail"] = unable
        else:
            try:
                resp = self.op_search(req, notes=missing, forms=forms)
            except Exception as e:                                # noqa: BLE001
                resp = self._internal("search", e)
        if resp.get("ok") or not req.get("fallback_exact") or resp.get("error") not in FALLBACK_ERRORS:
            return resp
        why = resp.get("error")
        if why == "busy":
            if owner:                                     # the command line's own words for it
                from hayfind.cmd_search import gpu_busy_why
                why = gpu_busy_why(resp.get("owner"))
            else:
                why = "GPU busy"
        elif unable and owner:
            why = unable
        return self.op_search_exact(req, logged_mode=req.get("mode") or "full",
                                    notes=["%s; answered in exact mode" % why] + missing, forms=forms)

    def _resolve_folders(self, req, notes=None, owner=True):
        """(forms, None) for the scope's folders as documents.path spells them (infolder.resolve, against the paths
        the index and the list of names hold), ([], None) when there are none, or (None, a `refused` answer) for a
        folder this server won't search. The detail says nothing the disk told the server, and names
        a root to the owner only (infolder.Refused).
        `notes` gets infolder.resolve's."""
        scope = req.get("scope")
        paths = scope.get("paths") if isinstance(scope, dict) else None
        if not paths:
            return [], None
        from hayfind import infolder
        from hayfind.readers import names
        known, leads = [], None
        if C.P.index_db.exists():
            from hayfind import file_links
            db = C.open_index(readonly=True)
            try:
                leads = file_links.leads(db)
                known = [r[0] for r in db.execute("SELECT DISTINCT path FROM documents WHERE source = 'file' "
                                                  "AND path IS NOT NULL AND path <> ''")]
                known += [f for f in names.folders(db) if f]        # a folder that holds nothing but films
                known += names.called(db, map(str, paths))          # and the film itself
            except sqlite3.OperationalError as e:         # an index with no tables yet holds no paths; a lock
                if "no such table" not in str(e):         # or an I/O error is an error, never the typed spelling
                    raise
                known = []
            finally:
                db.close()
        try:
            return infolder.resolve([infolder.normalise(p) for p in paths], known, notes=notes,
                                    leads=leads), None
        except infolder.Refused as e:
            return None, {"ok": False, "error": "refused", "detail": str(e) if owner else e.others}
        except ValueError as e:                           # _check_scope read them first: a backstop, said as there
            return None, {"ok": False, "error": "bad-request", "detail": str(e)}

    @staticmethod
    def _unresolved(scope, forms):
        """A `refused` answer when the scope names folders and `forms` (what _resolve_folders made of them) is
        missing or empty: a mask is never made from the folders as asked, and never widened to every folder."""
        if scope.paths and not forms:
            return {"ok": False, "error": "refused", "detail": "scope.paths was not resolved by the server"}
        return None

    def venv_handover(self):
        """Why this server leaves instead of answering a search by meaning, or None: the client started it on
        /usr/bin/python3 (client.STDLIB_SERVER, mode bind) when there was no venv, and one exists now. It sets
        stop, and the search is answered `restarting`, so the client asks again of a server it starts on the
        venv. Under launchd the job's own interpreter starts again, so no_vectors_why answers instead."""
        from hayfind import client
        if os.environ.get(client.STDLIB_SERVER) != "1" or self.mode != "bind":
            return None
        if not client.venv_python().exists():
            return None
        self.stop = "a venv exists now"
        return ("this server runs on %s, not the venv; it leaves now, and the next one starts on the venv"
                % sys.executable)

    def no_vectors_why(self):
        """Why this server can't search by meaning at all, or None: it runs on /usr/bin/python3
        (client.STDLIB_SERVER) because there was no venv when it was started or its job was rendered. (A profile
        that runs no embedder never gets here: _search answers its searches in exact mode; a direct server that
        finds a venv now leaves first, venv_handover.) Such a server stays up for exact searches, show, mark,
        forget and status. Under launchd, once a venv exists, the job itself must move to it."""
        from hayfind import client
        if os.environ.get(client.STDLIB_SERVER) != "1":
            return None
        venv = client.venv_python()
        if venv.exists():
            return ("the server job runs on %s, not the venv: `hayfind setup --load server` moves it to the venv"
                    % sys.executable)
        return "no venv at %s: `hayfind setup --venv` makes it" % venv

    def _check_scope(self, req):
        """None when the scope is one the search can run as asked; else a bad-request saying why. `sources`, `ws`,
        `exclude_sessions`, `tags` and `paths` are each null or a list of strings. `tags`, the contract's name for
        what Scope calls `ws`, is taken as `ws`; both, differing, is refused. Every source
        the scope names must be an installed reader's name or alias, or a source the index holds whose reader
        is gone (its documents stay searchable); an alias is given as its reader's name. A scope whose sources are
        all switched off is refused as well, saying so."""
        scope = req.get("scope")
        if isinstance(scope, (str, bytes)):            # Scope.from_json takes a JSON string too: check what it holds
            try:
                scope = json.loads(scope)
            except ValueError:
                scope = None
            if not isinstance(scope, dict):
                return {"ok": False, "error": "bad-request", "detail": "scope is a JSON object"}
            req["scope"] = scope
        elif scope is not None and not isinstance(scope, dict):    # [1], 5, true, []: no object, never read as {}
            return {"ok": False, "error": "bad-request", "detail": "scope is a JSON object"}
        if isinstance(scope, dict):
            for name, what in (("sources", "names"), ("ws", "tags"), ("tags", "tags"),
                               ("exclude_sessions", "sessions")):
                v = scope.get(name)
                if v is not None and (not isinstance(v, list) or not all(isinstance(x, str) for x in v)):
                    return {"ok": False, "error": "bad-request", "detail": "scope.%s is a list of %s" % (name, what)}
        if isinstance(scope, dict) and "tags" in scope:
            tags, ws = scope.get("tags"), scope.get("ws")
            if tags and ws and set(tags) != set(ws):
                return {"ok": False, "error": "bad-request", "detail": "scope.tags and scope.ws differ: give one"}
            scope = {k: v for k, v in scope.items() if k != "tags"}
            if tags and not ws:
                scope["ws"] = list(tags)
            req["scope"] = scope
        paths = scope.get("paths") if isinstance(scope, dict) else None
        if paths is not None:
            if not isinstance(paths, list) or not all(isinstance(p, str) and p != "" for p in paths):
                return {"ok": False, "error": "bad-request",
                        "detail": "scope.paths is a list of folders, none empty"}
            if len(paths) > MAX_PATHS:
                return {"ok": False, "error": "bad-request",
                        "detail": "scope.paths takes at most %d folders" % MAX_PATHS}
            from hayfind import infolder
            for p in paths:
                try:
                    infolder.normalise(p)
                except ValueError as e:
                    return {"ok": False, "error": "bad-request", "detail": str(e)}
            if sum(len(C.nfc(p)) for p in paths) > infolder.MAX_FOLDERS_ALL:
                return {"ok": False, "error": "bad-request",
                        "detail": "scope.paths holds at most %d characters in all" % infolder.MAX_FOLDERS_ALL}
            if paths != [C.nfc(p) for p in paths]:          # as sent, NFC: the answer echoes it, never the normalised form
                req["scope"] = dict(scope, paths=[C.nfc(p) for p in paths])
        return self._check_sources(req)

    def _check_sources(self, req):
        """The source half of _check_scope."""
        scope = req.get("scope")
        asked = scope.get("sources") if isinstance(scope, dict) else None
        if not asked:                                  # null or []: _check_scope has refused what is no list
            return None
        from hayfind import sources as S
        out, held = [], None
        for s in asked:
            w = s.strip().lower()
            try:
                name = S.resolve(w)
            except KeyError:
                if held is None:
                    held = set(self._index_sources())
                if w not in held:
                    return {"ok": False, "error": "bad-request",
                            "detail": "unknown source %r (%s)" % (w, ", ".join(S.names()))}
                name = w
            if name not in out:
                out.append(name)
        if out != asked:
            req["scope"] = dict(scope, sources=out)
        off = self._off_named(out)
        if off and len(off) == len(out):                  # every app it names is off: never a bare empty answer
            return {"ok": False, "error": "bad-request", "detail": " ".join(app_off_words(s) for s in off)}
        return None

    # -------------------------------------------------- an app that's off (sources.off_sources)

    @staticmethod
    def _off_named(asked):
        """The sources in `asked` (reader names) that are off, in its order. [] for a scope that names every installed
        source, which is how a front end sends a search that names none."""
        from hayfind import sources as S
        if not asked or S.covers_all(asked):
            return []
        off = S.off_sources()
        return [s for s in asked if s in off]

    def _off_notes(self, req):
        """The notes of a search that names an app that's off beside one that isn't."""
        from hayfind import sources as S
        scope = req.get("scope")
        asked = scope.get("sources") if isinstance(scope, dict) else None
        named = self._off_named(asked)
        if asked and "page" in asked and "convo" not in asked and "page" not in named and "convo" in S.off_sources():
            named.append("convo")                         # the pages only its documents link to are hidden with it
        return [app_off_words(s) for s in named]

    def _off_since(self, off):
        """The answer instead of one made with `off` (sources.off_sources as it was then) when an app has been switched
        off since, else None. Each op that returns a document's text asks it last, before it logs or answers, since a
        model that loads or a disk that is slow takes seconds. The server leaves, as for any profile that moved, so
        the client asks one started afresh."""
        from hayfind import sources as S
        if S.off_sources() <= off:
            return None
        self.stop = self.stop or "the profile changed since this server started"
        return restarting("the profile changed since this server started; ask again")

    @staticmethod
    def _shown_mask(mx, mask, off):
        """The matrix's mask without what is hidden while the apps in `off` are off, before anything is ranked, so
        hidden documents take no place in the pool. `mask` itself when nothing is off."""
        from hayfind import sources as S
        if not off:
            return mask
        ix = C.open_index(readonly=True)
        try:
            return mx.without(mask, off, S.hidden_pages(ix, off))
        finally:
            ix.close()

    @staticmethod
    def _index_sources():
        from hayfind import sources as S
        if not C.P.index_db.exists():
            return []
        db = C.open_index(readonly=True)
        try:
            return S.known(db)
        finally:
            db.close()

    @staticmethod
    def visible(row, owner):
        """Whether the asker may see this document (a documents row in SHOW_KEYS order), for `show`: a document
        someone may not see is answered exactly as one that doesn't exist. Every document, for now. It covers
        show only: when the pools of docs/contracts.md 3.4 come, they narrow a search's scope before ranking, in
        the vector and the exact path alike (so counts and snippets never reflect a hidden document), and this
        hook with the same rule; a filter on finished results would come too late for that."""
        return True

    # -------------------------------------------------- loading

    def ensure_embedder(self):
        """None once the embedder is loaded, else the answer to give. Before the GPU lock is taken, a main space
        that holds no vector yet is answered no-vectors at once (vectors_missing), so a search before the first
        embed neither takes the lock nor loads a model, and an embed started then runs at once."""
        if self.emb is not None:
            return None
        if self.gpu is None:
            missing = self.vectors_missing()
            if missing:
                return missing
            gpu = gpu_lock.GpuLock("server", [M.model_tag(M.MAIN)])
            if not gpu.acquire(self.gpu_wait, ask_yield=True):
                o = gpu_lock.owner()
                self.stop, self.exit_code = "GPU busy", EXIT_BUSY
                return {"ok": False, "error": "busy", "owner": o,
                        "detail": "GPU held by %s" % ((o or {}).get("role") or "another process")}
            self.gpu = gpu
        emb = M.load_embedder(M.MAIN)
        ok, sc = M.sanity(emb)
        if not ok:
            emb.unload()
            self.stop = "embedder failed sanity"
            return {"ok": False, "error": "sanity", "detail": "the embedder failed its sanity check %s" % sc}
        self.emb = emb
        _say("embedder %s loaded in %.1f s" % (M.model_tag(M.MAIN), emb.load_s))
        C.log_event("server_load", model=M.model_tag(M.MAIN), load_s=round(emb.load_s, 1))
        return None

    @staticmethod
    def vectors_missing():
        """The no-vectors answer ensure_matrix gives, read before the GPU lock and any model, or None. The main
        space has no folder, no vec.db, or a vec.db whose vid table holds no row yet (embed writes a vid row and
        its vector in one transaction, so no row means no vector): a read-only count with the stdlib's sqlite3,
        no sqlite-vec, no numpy, no model. A folder whose model.json doesn't match its row, or a vec.db that
        can't be read, is left to the lock and ensure_matrix as before (None)."""
        import sqlite3
        import urllib.parse
        from hayfind import embed
        folder, why = embed.folder_state(M.MAIN)
        path = folder / "vec.db"
        none_yet = {"ok": False, "error": "no-vectors", "detail": "no vectors for %s yet" % M.MAIN}
        if why == "missing" or not path.exists():
            return none_yet
        if why:
            return None
        try:
            db = sqlite3.connect("file:%s?mode=ro" % urllib.parse.quote(str(path)), uri=True, timeout=5)
            try:
                held = db.execute("SELECT EXISTS (SELECT 1 FROM vid)").fetchone()[0]
            finally:
                db.close()
        except sqlite3.Error:
            return None
        return None if held else none_yet

    def ensure_matrix(self):
        from hayfind import embed
        folder, why = embed.folder_state(M.MAIN)
        if why == "missing" or not (folder / "vec.db").exists():
            return {"ok": False, "error": "no-vectors", "detail": "no vectors for %s yet" % M.MAIN}
        if why:
            return {"ok": False, "error": "lock-mismatch", "detail": "%s: %s" % (folder.name, why)}
        gens = (embed.index_gen_now(), embed.vec_gen_now(M.MAIN))
        if self.mx is None or (self.mx.index_gen, self.mx.vec_gen) != gens:
            t0 = time.perf_counter()
            try:
                self.mx = embed.load_matrix(M.MAIN)
            except embed.LockMismatch as e:
                return {"ok": False, "error": "lock-mismatch", "detail": str(e)}
            _say("matrix %s: %d chunks, %d vectors in %d ms" % (self.mx.tag, len(self.mx.chunk_ids),
                                                              len(self.mx.V), _ms(t0)))
        return None

    def ensure_reranker(self, notes):
        """True when the reranker is loaded; False when the profile names none (no note: that tier has none,
        and models show and status say so), or, with a note, when memory is short of reranker_floor_gib()."""
        if self.rr is not None:
            return True
        if not M.RERANK:
            return False
        free = free_gib()
        if free is not None and free < reranker_floor_gib():
            notes.append("reranker skipped: memory")
            C.log_event("server_rerank_skipped", free_gib=round(free, 1))
            return False
        self.rr = M.load_reranker(M.RERANK)
        if self.gpu is not None:
            self.gpu.set_models([M.model_tag(M.MAIN), M.model_tag(M.RERANK)])
        _say("reranker %s loaded in %.1f s" % (M.model_tag(M.RERANK), self.rr.load_s))
        C.log_event("server_load", model=M.model_tag(M.RERANK), load_s=round(self.rr.load_s, 1))
        return True

    # -------------------------------------------------- ops

    def op_status(self):
        mx = self.mx
        return {"ok": True, "pid": os.getpid(), "mode": self.mode, "v": PROTO,
                "started": datetime.fromtimestamp(self.started, C.ZONE).isoformat(timespec="seconds"),
                "uptime_s": int(time.time() - self.started), "idle_s": int(time.monotonic() - self.last),
                "idle_exit_s": self.idle_s, "served": self.served, "priority": priority(),
                "loaded": {"embedder": M.model_tag(M.MAIN) if self.emb else None,
                           "reranker": M.model_tag(M.RERANK) if self.rr else None},
                "matrix": None if mx is None else {"chunks": int(len(mx.chunk_ids)), "total": mx.total_chunks,
                                                   "coverage": round(mx.coverage, 4), "index_gen": mx.index_gen,
                                                   "vec_gen": mx.vec_gen},
                "gpu_owner": gpu_lock.owner(), "tree_hash": self.tree_hash, "fake_models": M.fake_models()}

    def owner_status(self):
        """What the owner's status adds to op_status: {"status": what `status --json` shows}, the counts,
        coverage, models, generations, readers and runs cmd_status.gather_status reads (without its scan, which
        a plug-in's status hook may run), but not its server block (gather_status(server=False)), which would
        ask this server for its own status (the answer this is part of): its "server" stays {}. {"status": None,
        "status_error": why} when it can't be read, so status itself never fails."""
        from hayfind import cmd_status as CS
        try:
            st = CS.gather_status(scan=False, server=False)
        except Exception as e:                                    # noqa: BLE001
            C.log_event("server_status_failed", error=C.error_text(e))
            return {"status": None, "status_error": C.error_text(e)}
        st["server"] = {}
        return {"status": st}

    def op_search(self, req, notes=(), forms=None):
        from hayfind import reopen, sources as S
        t_all = time.perf_counter()
        query = C.nfc(str(req.get("query") or "")).strip()
        if not query:
            return {"ok": False, "error": "empty-query"}
        mode = req.get("mode") or "full"
        if mode not in ("full", "fast"):
            return {"ok": False, "error": "bad-request", "detail": "mode is full or fast"}
        try:
            scope = C.Scope.from_json(req.get("scope") or {})
            k = max(1, min(MAX_K, int(req.get("k") or 8)))
        except (TypeError, ValueError) as e:
            return {"ok": False, "error": "bad-request", "detail": str(e)}
        err = self._unresolved(scope, forms)
        if err:
            return err
        mask_scope = dataclasses.replace(scope, paths=list(forms or []) if scope.paths else [])
        notes, timings = self._off_notes(req) + list(notes), {"load_ms": 0}
        t0 = time.perf_counter()
        err = self.ensure_embedder() or self.ensure_matrix()
        if err:
            return err
        timings["load_ms"] = _ms(t0)
        mx = self.mx
        t0 = time.perf_counter()
        qv = self.emb.encode_queries([query])[0]
        timings["embed_ms"] = _ms(t0)
        t0 = time.perf_counter()
        off = S.off_sources()
        ids, scores = mx.top(qv, self._shown_mask(mx, mx.mask(mask_scope), off), C.POOL)
        timings["knn_ms"] = _ms(t0)
        ix = C.open_index(readonly=True)
        try:
            groups = C.fold_and_group(ix, ids, scores, C.TOP_LOGGED)
            for g in groups:
                g["score_vec"] = g["score"]
            vec_top = [[g["rep"], g["best_chunk"], round(g["score"], 6) if g["score"] is not None else None]
                       for g in groups]
            mode_used, rr_top, rr_used = mode, None, False
            if mode == "full" and groups:
                t0 = time.perf_counter()
                loaded_now = self.rr is None
                if self.ensure_reranker(notes):
                    if loaded_now:
                        timings["load_ms"] += _ms(t0)
                    t0 = time.perf_counter()
                    head = groups[:C.DEPTH]
                    texts = dict(ix.execute("SELECT chunk_id, text FROM chunks WHERE chunk_id IN (%s)"
                                            % ",".join("?" * len(head)), [g["best_chunk"] for g in head]))
                    s = self.rr.score(query, [(texts.get(g["best_chunk"]) or "")[:C.RR_CHARS] for g in head])
                    for g, x in zip(head, s):
                        g["score_rr"] = x
                    order = sorted(range(len(head)), key=lambda i: -s[i])
                    groups = [head[i] for i in order] + groups[C.DEPTH:]
                    rr_top = [[g["rep"], round(g["score_rr"], 6)] for g in groups[:len(head)]]
                    timings["rerank_ms"] = _ms(t0)
                    rr_used = True
                else:
                    mode_used = "fast"
            shown_groups = groups[:k]
            where = C.places_for(ix, shown_groups)
            results = [C.result_for(ix, g, i + 1, where=where) for i, g in enumerate(shown_groups)]
            reopen.add(ix, results)
        finally:
            ix.close()
        moved = self._off_since(off)
        if moved:
            return moved
        shown = [g["rep"] for g in shown_groups]
        if mx.coverage < COVERAGE_NOTE_BELOW:
            notes.append("index building: %d%% of chunks have vectors" % int(math.floor(mx.coverage * 100)))
        if self.mode == "bind":
            notes.append("server not under launchd: running at the caller's priority")
        timings["total_ms"] = _ms(t_all)
        search_id = None
        if req.get("log", True):
            try:                                                  # late, as record_search imports it
                from hayfind import searchlog
                known, unlogged = tuple(searchlog.INITIATORS), None
            except Exception as e:                                # noqa: BLE001: a search still answers
                known, unlogged = (), e
            initiator = req.get("initiator") if req.get("initiator") in known else "unknown"
            row = {"ts": C.now_iso(), "asker": str(req.get("asker") or "cli"), "initiator": initiator,
                   "session_id": req.get("session_id") or None, "query": query, "mode": mode,
                   "mode_used": mode_used, "scope": scope.to_json(), "k": k,
                   "index_gen": str(mx.index_gen), "vec_gen": str(mx.vec_gen),
                   "embed_model": M.model_tag(M.MAIN), "rerank_model": M.model_tag(M.RERANK) if rr_used else None,
                   "qvec": qv.astype("float32").tobytes(),
                   "vec_top": json.dumps(vec_top, ensure_ascii=False),
                   "rr_top": json.dumps(rr_top, ensure_ascii=False) if rr_top is not None else None,
                   "shown": json.dumps(shown, ensure_ascii=False),
                   "timings": json.dumps(timings), "notes": json.dumps(notes, ensure_ascii=False)}
            try:
                if unlogged is not None:
                    raise unlogged
                search_id = record_search(row)
            except Exception as e:                                # noqa: BLE001: a search still answers
                C.print_error(e)
                notes.append("not logged: %s" % type(e).__name__)
                C.log_event("server_log_failed", error=C.error_text(e))
        return {"ok": True, "search_id": search_id, "mode_used": mode_used, "notes": notes, "timings": timings,
                "paths": list(scope.paths),
                "index": {"coverage": round(mx.coverage, 4), "index_gen": mx.index_gen, "vec_gen": mx.vec_gen},
                "results": results}

    def op_search_exact(self, req, logged_mode="exact", notes=(), forms=None):
        """The exact mode (exact.py: FTS5 phrases, no model, no GPU lock), answered and logged as the command
        line answered it before it moved here: the same notes, the index block holds index_gen only, and the log
        row has no query vector. `logged_mode` is the mode asked for when this answers a fallback."""
        t0 = time.time()
        query = C.nfc(str(req.get("query") or "")).strip()
        if not query:
            return {"ok": False, "error": "empty-query"}
        try:
            scope = C.Scope.from_json(req.get("scope") or {})
            k = max(1, min(MAX_K, int(req.get("k") or 8)))
        except (TypeError, ValueError) as e:
            return {"ok": False, "error": "bad-request", "detail": str(e)}
        err = self._unresolved(scope, forms)
        if err:
            return err
        mask_scope = dataclasses.replace(scope, paths=list(forms or []) if scope.paths else [])
        if not C.P.index_db.exists():
            return {"ok": False, "error": "no-vectors", "detail": "no index yet: run collect"}
        from hayfind import exact, reopen, sources as S
        off = S.off_sources()
        db = C.open_index(readonly=True)
        try:
            groups, strings, how = exact.exact_groups(db, query, mask_scope, n=max(k, C.TOP_LOGGED))
            results = exact.results(db, groups, strings, k)
            reopen.add(db, results)
            try:
                index_gen = C.meta_get(db, "index_gen")
            except sqlite3.Error:                         # a damaged table costs the number, not the answer
                index_gen = None
        finally:
            db.close()
        moved = self._off_since(off)
        if moved:
            return moved
        notes = list(notes) + self._off_notes(req)
        if how == "terms":
            notes.append("exact: no phrase matched; ranked by the query's words (bm25)")
        total_ms = int((time.time() - t0) * 1000)
        resp = {"ok": True, "search_id": None, "mode_used": "exact", "notes": notes, "timings": {"total_ms": total_ms},
                "index": {"index_gen": index_gen}, "paths": list(scope.paths), "results": results}
        if req.get("log", True):
            try:                                                  # a log failure never hides the answer
                from hayfind import searchlog
                initiator = req.get("initiator") if req.get("initiator") in searchlog.INITIATORS else "unknown"
                resp["search_id"] = searchlog.record_search({
                    "asker": str(req.get("asker") or "cli"), "initiator": initiator,
                    "session_id": req.get("session_id") or None, "query": query, "mode": logged_mode,
                    "mode_used": "exact", "scope": scope.to_json(), "k": k, "index_gen": index_gen, "qvec": None,
                    "vec_top": [[g["rep"], g["best_chunk"], g.get("bm25")] for g in groups[:C.TOP_LOGGED]],
                    "rr_top": None, "shown": [r["doc_id"] for r in results], "timings": {"total_ms": total_ms},
                    "notes": notes})
            except Exception as e:                                # noqa: BLE001
                C.log_event("server_log_failed", error=C.error_text(e))
                notes.append("not logged: %s" % type(e).__name__)
        return resp

    def op_show(self, req, owner=True):
        """One document: the documents row (extra parsed), its tags, its chunks (one, with `chunk`), each with
        its place in the file, its quality flags and its reader's source object. `doc_id` takes anything resolve_doc
        does (a doc id, a path, a URL, a session or its prefix). A document that doesn't match, or that the asker may not
        see, is {"ok": true,
        "doc": null} alike. For the owner, unless `log` is false, the read is kept with the search of the same
        `asker` and `session_id` that showed the document (searchlog.record_open); a show that names no asker keeps
        none, and a log that can't take it never fails the read. A document of an app that's off, and a page only
        such documents link to, is answered as one that isn't there. When only the disk could tell which document a
        path means and a drive doesn't answer, the owner gets `busy`, and anyone else what they get for no document."""
        ref = req.get("doc_id")
        if not isinstance(ref, str) or not ref.strip():
            return {"ok": False, "error": "bad-request", "detail": "show takes a doc_id"}
        chunk = req.get("chunk")
        if chunk is not None and (isinstance(chunk, bool) or not isinstance(chunk, int)):
            return {"ok": False, "error": "bad-request", "detail": "chunk is a number"}
        if not C.P.index_db.exists():
            return {"ok": True, "doc": None}
        from hayfind import file_links as FL, mentions, places, reopen, results as RS, sources as S
        off = S.off_sources()
        db = C.open_index(readonly=True)
        try:
            try:
                doc = C.resolve_doc(db, ref)
            except C.NoAnswer:
                return {"ok": False, "error": "busy", "detail": NO_ANSWER} if owner else {"ok": True, "doc": None}
            row = db.execute("SELECT %s FROM documents WHERE doc_id=?" % ", ".join(SHOW_KEYS),
                             (doc,)).fetchone() if doc else None
            if row is None or not self.visible(row, owner) or S.hidden(db, row[0], off):
                return {"ok": True, "doc": None}
            doc = row[0]
            q = "SELECT seq, date, text, redactions, chunk_id FROM chunks WHERE doc_id=?" + (
                " AND seq=?" if chunk is not None else "")
            chunks = db.execute(q + " ORDER BY seq", (doc, chunk) if chunk is not None else (doc,)).fetchall()
            tags = db.execute("SELECT kind, value FROM doc_tags WHERE doc_id=? ORDER BY kind, value", (doc,)).fetchall()
            d = dict(zip(SHOW_KEYS, row))
            try:
                d["extra"] = json.loads(d["extra"] or "{}")
            except ValueError:
                d["extra"] = {}
            d["tags"] = [list(t) for t in tags if t[0] != "session" or "convo" not in off]    # who linked a page
            where = places.of(db, [c[4] for c in chunks])
            d["chunks"] = [{"seq": s, "date": dt_, "text": t, "redactions": n, "place": places.field(where.get(i))}
                           for s, dt_, t, n, i in chunks]
            d["flags"] = RS.doc_flags(d["extra"])
            d.update(FL.fields(db, doc, d["source"], d["path"], d["state"]))
            d["mentions"] = mentions.of(db, doc, d["source"], d["path"], mentions.SHOWN_WHOLE)
            d["inside"] = members.inner(doc) or None
            field, obj = RS.source_object(db, doc, d["source"], d["extra"])
            if field and field not in d:
                d[field] = obj
                if d["source"] == "convo" and S.is_builtin("convo"):
                    obj.update(reopen.of(doc, d["path"], d["state"], d["extra"]))
        finally:
            db.close()
        moved = self._off_since(off)
        if moved:
            return moved
        if owner and "asker" in req and req.get("log", True):
            try:                                                  # a log failure never fails the read
                from hayfind import searchlog
                searchlog.record_open(doc, str(req.get("asker") or "cli"), req.get("session_id") or None)
            except Exception as e:                                # noqa: BLE001
                C.print_error(e)
                C.log_event("server_log_failed", error=C.error_text(e))
        return {"ok": True, "doc": d}

    def op_link(self, req, owner=True):
        """The links to the file or folder whose full path is `path`, or to the one file of that name, and where it is
        in words (hayfind.asked_link):
        {"ok", "link", "mac_link", "where", "note", "file"}, or one refusal that says nothing of why. The disk isn't
        asked about the path. Not a search and not a read: nothing is logged. Anyone but the owner is refused every
        path, as they get no link and no place from a search either."""
        from hayfind import asked_link, sources as S
        if not asked_link.well_formed(req.get("path")):
            return dict(asked_link.BAD)
        if not owner or not C.P.index_db.exists():
            return asked_link.refused()
        off = S.off_sources()
        db = C.open_index(readonly=True)
        try:
            resp = asked_link.look(db, req["path"], off)
        finally:
            db.close()
        return self._off_since(off) or resp

    def op_mark(self, req, owner=True):
        """An explicit outcome for a logged search (searchlog.mark): `search_id` (a number or "last"),
        `outcome`, `docs` (result numbers or document references), `found`, `note`; `asker` and `session_id`
        say whose `last` it is, and the asker is recorded as who marked. A mark that can't be recorded as
        given is a bad-request saying why. Only the asker who ran a search may mark it, and until keys exist
        (docs/contracts.md 3.4) only the owner can be told apart: anyone else's mark is answered as one for a
        search the log doesn't hold (the same checks, against an empty log), and nothing is recorded."""
        import sqlite3
        from hayfind import searchlog
        ref = req.get("search_id")
        if ref is None or isinstance(ref, bool) or not isinstance(ref, (int, str)):
            return {"ok": False, "error": "bad-request", "detail": "mark takes a search_id or \"last\""}
        docs = req.get("docs") or []
        if not isinstance(docs, list):
            return {"ok": False, "error": "bad-request", "detail": "docs is a list"}
        asker = str(req.get("asker") or "cli")
        empty = None
        if not owner:
            empty = sqlite3.connect(":memory:")
            empty.executescript(searchlog.SCHEMA)
        try:
            r = searchlog.mark(ref, req.get("outcome"), [str(x) for x in docs], found=req.get("found") or None,
                            by=asker, note=req.get("note") or None, session_id=str(req.get("session_id") or ""),
                            asker=asker, db=empty)
        except searchlog.MarkError as e:
            return {"ok": False, "error": "bad-request", "detail": str(e)}
        finally:
            if empty is not None:
                empty.close()
        return dict({"ok": True}, **r)

    @staticmethod
    def op_history(req):
        """The newest searches in the log, newest first (searchlog.recent): `limit`, 1 to searchlog.HISTORY_MAX
        (default HISTORY_DEFAULT). {"ok": true, "owner_initiator": …, "searches": [...]}: the searches are [] before
        anyone has searched, and owner_initiator is the name a front end passes as `initiator` when the owner asked."""
        from hayfind import searchlog
        limit = req.get("limit", searchlog.HISTORY_DEFAULT)
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= searchlog.HISTORY_MAX:
            return {"ok": False, "error": "bad-request",
                    "detail": "limit is a whole number from 1 to %d" % searchlog.HISTORY_MAX}
        return {"ok": True, "owner_initiator": searchlog.OWNER_INITIATOR, "searches": searchlog.recent(limit)}

    def op_forget(self, req):
        """The owner removes one document for good (dispatch lets only the owner here). Its chunks (and their
        full-text rows), tags, producer rows and the document go in one transaction, index_gen moves, and the
        `forgotten` table records it so collect skips it from then on: by its path for the readers that make one
        document per path (FORGET_BY_PATH: a file, a page, a conversation), else by its doc id alone, with path
        NULL (a document that shares its path with others, which must still be collected, a note, a reminder, a
        plug-in's document), whatever else shares the path today. A conversation's links and file list go with
        it. A page is never fetched again: its pages row is set skipped (reason "forgotten") with no snapshot,
        and its snapshots (the row's and every one the fetch manifest lists for its URL, unless another page
        names it) are removed once the transaction is in, with the manifest's lines. A collect, a re-read or, for a
        page, a page fetch that is running is asked to stop, since it would store the document again; refused (busy)
        when it hasn't within FORGET_WAIT_S. {"ok": true, "doc_id":
        null} when nothing matches, with the ids (several) when more than one file in an archive does. An entry of the list of names goes the same way (_forget_name). When a drive that
        doesn't answer would have to say which document is meant, nothing is forgotten: `busy`."""
        from hayfind import moving
        moving.said()
        try:
            resp = self._forget(req)
        except C.NoAnswer:
            resp = {"ok": False, "error": "busy", "detail": FORGET_NO_ANSWER}
        if resp.get("doc_id"):
            self._renew_old_form()
        said = moving.said() + resp.get("said", [])       # it may have ended a folder's move that was cut off
        if said:
            resp["said"] = said
        return resp

    @staticmethod
    def _renew_old_form():
        """0.1.6 has to know of a `forget` too, should somebody go back. When a drive doesn't answer, the next collect
        makes the file (profile_store.after_hand_edit); the settings aren't held meanwhile."""
        from hayfind import infolder
        try:
            infolder.in_time("the settings for 0.1.6", profile_store.renew_old_form)
        except C.NoAnswer as e:
            C.log_event("old_form_waits", what=str(e))
        except (OSError, ValueError) as e:                # the document is forgotten all the same
            C.log_event("old_form_waits", what=type(e).__name__)

    def _forget(self, req):
        ref = req.get("doc_id")
        if not isinstance(ref, str) or not ref.strip():
            return {"ok": False, "error": "bad-request", "detail": "forget takes a doc_id"}
        if not C.P.index_db.exists():
            return {"ok": True, "doc_id": None}
        from hayfind import infolder
        pages = self._is_page(ref)                        # raises NoAnswer before a lock is taken or anybody stopped
        waits = self._waiting_move(ref)                   # the locks finish a folder's move that was cut off
        with removal.make_way(FORGET_WAIT_S, pages=pages) as left:      # what holds a lock is asked to stop
            if left:
                what = "a collect" if C.P.collect_lock in left else "a page fetch"
                return {"ok": False, "error": "busy", "detail": "%s is running: forget once it has ended" % what}
            keep = _index_keeper()                        # opened before the writer, closed after it
            try:
                db = C.open_index()
                try:
                    if db.in_transaction:
                        db.commit()
                    came = infolder.in_time("what 0.1.6 forgot", profile_store.forgotten_in_016, FORGET_WAIT_S)
                    if came is not None:
                        removal.rename_forgotten(db, came)
                    try:
                        resp, listless = self._forget_all_of(db, ref, pages, waits), False
                    except sqlite3.Error as e:           # a damaged list of names keeps nothing of it from going
                        listed = self._listed(ref)
                        if not names.mended(db, e):
                            raise
                        resp, listless = self._forget_all_of(db, ref, pages, waits, listed), names.given_up(db)
                    if resp.get("source") == "page":
                        resp["snapshots_deleted"] = self._clean_pages(db)
                except profile_store.Busy:
                    return {"ok": False, "error": "busy", "detail": "another program is changing the settings: forget "
                                                                    "again in a moment"}
                except BaseException:
                    if db.in_transaction:
                        db.rollback()
                    raise
                finally:
                    db.close()
            finally:
                if keep is not None:
                    keep.close()
        if resp.get("doc_id"):
            source = "name" if resp["doc_id"].startswith("name:") else resp["source"]
            at = "page" if source == "page" else members.archive_of(resp["doc_id"])      # no web address in a log, and
            C.log_event("forget", doc_id=at,                                              # no name inside an archive
                        source=source, by=resp["skipped_by"], chunks=resp["chunks_deleted"],
                        snapshots=resp.get("snapshots_deleted"))
            if listless:
                resp["said"] = [LIST_DAMAGED]
        return resp

    def _forget_all_of(self, db, ref, pages, waits, listed=None):
        """What goes from the index, in one transaction: the answer, without what follows it. `listed`: _listed(ref),
        for a `db` that has given the list up."""
        db.execute("BEGIN IMMEDIATE")
        doc = C.resolve_doc(db, ref)
        row = db.execute("SELECT doc_id, source, path FROM documents WHERE doc_id=?",
                         (doc,)).fetchone() if doc else None
        several = C.called_inside(db, ref) if row is None else []
        if len(several) > 1:
            db.rollback()
            return {"ok": True, "doc_id": None, "several": several}
        if several:                                      # an archive in one, which has no document
            row = (several[0], "file", members.archive_of(several[0])[len("file:"):])
        resp = self._forget_name(db, ref) if row is None else None
        if row is None and resp is None and waits is not None:
            row, resp = self._forget_moved(db, ref, *waits)
        if row is None and resp is None and listed is not None:
            resp = self._forget_entry(db, *listed)
        if row is None:
            if resp is None:
                db.rollback()
                return {"ok": True, "doc_id": None}
            db.commit()
            return resp
        doc_id, source, path = row
        if source == "page" and not pages:               # it came meanwhile, and the page lock isn't held
            db.rollback()
            return {"ok": False, "error": "busy", "detail": "a page fetch is running: forget once it has ended"}
        inside = members.is_member(doc_id)               # its path is its archive's, and that one stays
        key = path if path and source in FORGET_BY_PATH and not inside else None
        now = C.now_iso()
        if key is not None:
            db.execute("INSERT INTO forgotten(path, doc_id, at) VALUES (?, ?, ?) ON CONFLICT(path) DO "
                       "UPDATE SET doc_id=excluded.doc_id, at=excluded.at", (key, doc_id, now))
        else:
            db.execute("INSERT INTO forgotten(path, doc_id, at) VALUES (NULL, ?, ?)",
                       (members.forgotten_id(doc_id) if inside else doc_id, now))
        gone = members.namesakes(db, doc_id) if inside else [doc_id]
        copies, loose = _copies(db, gone) if source == "file" else ([], [])
        if source == "file" and key:                     # a package that holds it isn't listed any more
            names.forget(db, path)
        if source == "page":
            removal.forget_page(db, doc_id.split(":", 1)[-1])
        n = removal.remove(db, gone, vectors=True).chunks
        C.bump(db, "index_gen")
        db.commit()
        resp = {"ok": True, "doc_id": doc_id, "source": source, "path": path,
                "skipped_by": "path" if key is not None else "doc_id", "chunks_deleted": n}
        if len(gone) > 1:
            resp["also"] = [d for d in gone if d != doc_id]
        if copies:
            resp["copies"] = copies
        if loose:
            resp["loose"] = loose
        return resp

    @staticmethod
    def _listed(ref):
        """(key, path) of the entry `ref` of the list of names, or None; by a connection of its own, since an error on a
        damaged page would end the caller's."""
        with contextlib.suppress(OSError, sqlite3.Error), contextlib.closing(C.open_index(readonly=True)) as db:
            r = Server._entry(db, ref)
            return None if r is None else (r.key, None if r.withheld else os.path.join(r.folder, r.name))
        return None

    @staticmethod
    def _waiting_move(ref):
        """(The journal, what the list of names tells `ref` by) while a folder's move that was cut off waits for its
        end, else None. The locks are taken next, and with them the move is finished: from then on nothing has the name
        the person knows the document by."""
        from hayfind import moving
        try:
            j = moving.pending()
        except moving.Unfinished:                        # make_way says so, or puts it aside
            return None
        if j is None:
            return None
        return j, Server._listed(ref)

    @staticmethod
    def _forget_moved(db, ref, j, listed):
        """(the document's row, None) or (None, the answer) for a name of before the move `j`, which was just finished;
        (None, None) when there's nothing."""
        from hayfind import moving
        for name in moving.now_called(j, ref):
            row = db.execute("SELECT doc_id, source, path FROM documents WHERE doc_id=?", ("file:" + name,)).fetchone()
            if row is not None:
                return row, None
            resp = Server._forget_name(db, name)
            if resp is not None:
                return None, resp
        if listed is None:                               # the move took the entry out: the next run lists the new name
            return None, None
        key, path = listed
        if path is None:                                 # a hash of the old path, and the move leads to it
            moving.remember(db, j)
        else:
            path = next(iter(moving.now_called(j, path)), path)
        return None, Server._forget_entry(db, key, path)

    @staticmethod
    def _forget_name(db, ref):
        """`ref` when it's no document but an entry of the list of names: by its id, or by its path. Recorded by its
        path, as the document it may become; one that keeps no path (a secret was found in it) by its id. What the
        index has read inside a package goes with it. The answer, in the caller's transaction, or None."""
        r = Server._entry(db, ref)
        return None if r is None else Server._forget_entry(db, r.key, None if r.withheld else os.path.join(
            r.folder, r.name))

    @staticmethod
    def _entry(db, ref):
        r = names.by_id(db, ref.strip())
        if r is None:
            p = C.nfc(os.path.expanduser(ref.strip()))
            e = names.by_path(db, p[len("file:"):] if p.startswith("file:") else p)
            r = names.by_id(db, e.id) if e is not None else None
            if r is None:                                 # in a package that keeps no path: it can only go whole
                over = next((x for x in (names.by_path(db, q) for q in names.packages_above(p)) if x is not None), None)
                r = names.by_id(db, over.id) if over is not None and over.path is None else None
        return r

    @staticmethod
    def _forget_entry(db, key, path):
        now, n = C.now_iso(), 0
        if path is None:
            db.execute("INSERT INTO forgotten(path, doc_id, at) VALUES (NULL, ?, ?)", ("name:" + key, now))
            names.forget(db, key=key)
        else:
            inside = [d for (d,) in db.execute("SELECT doc_id FROM documents WHERE source='file' AND "
                                               "substr(path, 1, ?) = ?", (len(path) + 1, path + "/"))
                      if not members.is_member(d)]       # those go with their archive
            db.executemany("INSERT INTO forgotten(path, doc_id, at) VALUES (?, ?, ?) ON CONFLICT(path) DO UPDATE SET "
                           "doc_id=excluded.doc_id, at=excluded.at",
                           [(path, "file:" + path, now)] + [(d[len("file:"):], d, now) for d in inside])
            n = removal.remove(db, inside, vectors=True).chunks
            names.forget(db, path)
        C.bump(db, "index_gen")
        return {"ok": True, "doc_id": "name:" + key, "source": "file", "path": path,
                "skipped_by": "path" if path else "doc_id", "chunks_deleted": n}

    @staticmethod
    def _is_page(ref):
        """Whether `ref` names a web page's document, whose lock is needed as well; True when nobody can tell now.
        op_forget looks again under the locks, and says busy when a page came meanwhile."""
        try:
            db = C.open_index(readonly=True)
        except (OSError, sqlite3.Error):
            return True
        try:
            return str(C.resolve_doc(db, ref) or "").startswith("page:")
        except sqlite3.Error:
            return True
        finally:
            db.close()

    @staticmethod
    def _clean_pages(db):
        """The forgotten page's lines in the manifest and its snapshots go at once, while the page lock is held: how
        many snapshots. What fails stays noted, and the next collect does it."""
        try:
            return removal.clean_pages(db)
        except (OSError, sqlite3.Error) as e:
            C.log_event("forget_snapshot_failed", error=C.error_text(e)[:120])
            return 0

    # -------------------------------------------------- shutdown

    def close(self):
        for m in (self.rr, self.emb):
            if m is not None:
                try:
                    m.unload()
                except Exception:                                 # noqa: BLE001
                    pass
        self.rr = self.emb = self.mx = None
        import gc
        gc.collect()
        M.mps_flush()
        if self.gpu is not None:
            self.gpu.release()
            self.gpu = None
        try:
            self.listener.close()
        except OSError:
            pass
        if self.mode == "bind" and self.sock_path:          # never launchd's socket, never another server's
            try:
                if os.lstat(self.sock_path).st_ino == self.sock_ino:
                    os.unlink(self.sock_path)
            except OSError:
                pass

# ------------------------------------------------------------------ serve


def _server_info_path():
    return C.P.run / "server.json"


def _code_inuse_mark():
    """run/code-inuse/<code-folder>.<pid>, while this server runs from a deployed code-<stamp>/ folder: the
    shims pin that folder and the server imports some modules late, so a deploy meanwhile must not prune it
    (deploy.sh's in_use() keeps a folder whose marker's pid lives). None for code outside the state folder."""
    folder = Path(__file__).resolve().parent.parent
    try:
        home = Path(os.path.realpath(str(C.HOME)))
    except OSError:
        return None
    if folder.parent != home or not folder.name.startswith("code-"):
        return None
    marker = C.P.run / "code-inuse" / ("%s.%d" % (folder.name, os.getpid()))
    try:
        marker.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.close(os.open(str(marker), os.O_WRONLY | os.O_CREAT, 0o600))
    except OSError as e:
        _say("couldn't mark %s in use: %s" % (folder.name, e))
        return None
    return marker


def _code_inuse_clear(marker):
    if marker is not None:
        try:
            os.unlink(str(marker))
        except OSError:
            pass


def _take_server_lock():
    """(fd, None) with run/server.lock held, or (None, the other server's info)."""
    fd = os.open(str(C.P.server_lock), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as e:
        os.close(fd)
        if e.errno in (errno.EWOULDBLOCK, errno.EAGAIN):
            try:
                with open(str(_server_info_path())) as f:
                    return None, json.load(f)
            except (OSError, ValueError):
                return None, {}
        raise
    return fd, None


def _turn_away(listener, other, grace):
    """Under launchd with another server already running: answer the waiting search(es), then leave."""
    t_end = time.monotonic() + grace
    while time.monotonic() < t_end:
        ready, _, _ = select.select([listener], [], [], max(0.0, min(1.0, t_end - time.monotonic())))
        if not ready:
            break
        try:
            conn, _ = listener.accept()
        except OSError:
            continue
        try:
            conn.settimeout(5)
            try:
                read_line(conn)
            except (OSError, ValueError):
                pass
            conn.sendall((json.dumps({"ok": False, "error": "already-running", "other": other}) + "\n").encode())
        except OSError:
            pass
        finally:
            conn.close()


def serve(mode, bind_path=None, idle_s=C.IDLE_EXIT_S, read_timeout=READ_TIMEOUT_S, gpu_wait=GPU_WAIT_S,
          grace=LAUNCHD_GRACE_S):
    if not C.HOME.is_dir():
        _say(SF.missing_text(C.HOME))
        return EXIT_NO_HOME
    C.P.run.mkdir(mode=0o700, exist_ok=True)
    listener = None
    if mode == "launchd":
        try:
            listener = launchd_socket("Listener")       # take it at once, so launchd sees it checked in
        except OSError as e:
            _say("not started by launchd with a Listener socket: %s" % e)
            return EXIT_SOCKET
    lock_fd, other = _take_server_lock()
    if lock_fd is None:
        _say("already running (pid %s, %s)" % ((other or {}).get("pid"), (other or {}).get("mode")))
        if listener is not None:
            _turn_away(listener, other, grace)
            listener.close()
        return EXIT_OK
    srv = None
    marker = None
    try:
        marker = _code_inuse_mark()
        if mode == "bind":
            try:
                listener = bind_socket(bind_path)
            except OSError as e:
                _say("can't listen on %s: %s" % (bind_path, e))
                return EXIT_SOCKET
        sock_path = str(bind_path) if mode == "bind" else str(C.P.sock)
        srv = Server(mode, listener, sock_path, idle_s, read_timeout, gpu_wait, grace)
        info = {"pid": os.getpid(), "mode": mode, "sock": sock_path, "started": C.now_iso(),
                "tree_hash": srv.tree_hash}
        gpu_lock._write_json(_server_info_path(), info)

        def on_term(signum, frame):
            srv.stop = srv.stop or "signal %d" % signum
        signal.signal(signal.SIGTERM, on_term)
        signal.signal(signal.SIGINT, on_term)
        _say("listening (%s) on %s, priority %s" % (mode, sock_path, priority()))
        C.log_event("server_start", mode=mode, priority=priority())
        srv.loop()
        C.log_event("server_exit", reason=srv.stop, served=srv.served)
        return srv.exit_code
    finally:
        if srv is not None:
            srv.close()
        elif listener is not None and mode == "bind":
            listener.close()
        info = gpu_lock._read_json(_server_info_path())
        if isinstance(info, dict) and info.get("pid") == os.getpid():
            try:
                os.unlink(str(_server_info_path()))
            except OSError:
                pass
        _code_inuse_clear(marker)
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        os.close(lock_fd)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hayfind-run server", description="hayfind's search server")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("serve")
    g = p.add_mutually_exclusive_group(required=True)
    g.add_argument("--launchd", action="store_true", help="take the Listener socket from launchd")
    g.add_argument("--bind", metavar="PATH", help="listen on a socket of our own (fallback, tests)")
    p.add_argument("--idle", type=float, default=C.IDLE_EXIT_S, help="seconds without a request before exiting")
    p.add_argument("--read-timeout", type=float, default=READ_TIMEOUT_S)
    p.add_argument("--gpu-wait", type=float, default=GPU_WAIT_S, help="seconds to wait for the GPU lock")
    p.add_argument("--grace", type=float, default=LAUNCHD_GRACE_S,
                   help="under launchd: seconds to wait for the first connection before leaving")
    a = ap.parse_args(argv)
    return serve("launchd" if a.launchd else "bind", a.bind, a.idle, a.read_timeout, a.gpu_wait, a.grace)


if __name__ == "__main__":
    os.chdir(os.path.expanduser("~"))
    sys.exit(main())
