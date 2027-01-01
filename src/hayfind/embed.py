"""embed.py: the vectors. Runs on the venv Python.

    hayfind embed run --model main|challenger|KEY [--full | --incremental] [--wait-gpu MIN]
                      [--max-minutes N] [--deadline HH:MM]
    hayfind embed gc
    hayfind embed check [--model KEY] [--json]

A vector belongs to a text, not to a chunk: vec/<key>-<lock8>/vec.db stores one vector per distinct
chunks.text_hash, so identical texts (a duplicated file, an unchanged window after an edit, an unchanged
exchange in a re-parsed session) are embedded once. The work list is "texts with no vid yet", which makes
every run resumable: a yield, the battery, the deadline or a crash loses at most the slice in flight.

Exit codes: 0 done, or stopped at the deadline or --max-minutes · 75 yielded to a search · 76 on battery
· 3 the folder's model.json doesn't match the row (a corrupted folder) · 4 the model failed sanity ·
5 the GPU stayed busy past --wait-gpu · 1 anything else.

Shared with the server and replay: open_vec(key) and load_matrix(key, index_db) -> Matrix (below).
Stdlib code never opens vec.db; it reads coverage.json, which every commit rewrites:
{key, lock8, index_gen, vec_gen, covered, missing, built} (covered/missing count chunks), resting (the chunks that got
no usable vector and wait for none any more: resting()), completed (when no chunk was missing first), last_chunk (the
index's newest chunk_id counted here), once a run is over missing_docs (the documents those missing chunks are in), and
while chunks are missing `order`, what is ready so far (order.Plan.facts).

Which texts go first is hayfind.order's: what is new or changed since this backlog began, what the profile's order.first
names, then by kind, the newest first. The day the backlog began is `backlog` in vec.db's state, from the run that finds
work and no such day to the one that leaves nothing missing. (Until 0.1.6 the shortest text of all went first.)
"""
from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import signal
import sqlite3
import sys
import time
import urllib.parse
from datetime import datetime, timedelta

from hayfind import common as C  # noqa: E402
from hayfind import gpu as gpu_lock  # noqa: E402
from hayfind import members  # noqa: E402
from hayfind import models as M  # noqa: E402
from hayfind import order  # noqa: E402
from hayfind import schema  # noqa: E402
from hayfind import statefolder as SF  # noqa: E402

EXIT_OK, EXIT_OTHER, EXIT_LOCK, EXIT_SANITY, EXIT_BUSY = 0, 1, 3, 4, 5
GC_VID_DAYS = 30            # a vid no live chunk referenced for this long is deleted
GC_FOLDER_DAYS = 7          # a folder no MODELS row names, untouched this long, is deleted
VACUUM_DAYS = 30
UNUSABLE_RUNS = 3           # after so many runs without a usable vector the model isn't loaded for a text any more
VEC_GEN_EVERY_S = 1800      # during a long run, bump vec_gen this often so the server reloads now and then


class LockMismatch(Exception):
    pass

# ------------------------------------------------------------------ vec.db


def _private_file(path):
    if not path.exists():
        os.close(os.open(str(path), os.O_CREAT | os.O_WRONLY, 0o600))


def _write_json(path, data):
    tmp = path.with_name(".%s.%d.tmp" % (path.name, os.getpid()))
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, json.dumps(data, indent=1, ensure_ascii=False, sort_keys=True).encode("utf-8"))
    finally:
        os.close(fd)
    os.replace(str(tmp), str(path))


def read_lock(folder):
    try:
        with open(str(folder / "model.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def folder_state(key):
    """(folder, why_not): why_not is None when the folder exists and its model.json matches the row."""
    folder = M.vec_folder(key)
    if not folder.is_dir():
        return folder, "missing"
    if not M.lock_matches(read_lock(folder), key):
        return folder, "model.json doesn't match the %s row" % key
    return folder, None


def _load_vec_ext(db):
    import sqlite_vec
    db.enable_load_extension(True)
    sqlite_vec.load(db)
    db.enable_load_extension(False)


def open_vec(key, create=False, readonly=False):
    """vec.db of the key's lock folder with sqlite-vec loaded. create makes the folder (0700) and writes its
    model.json first. A folder whose model.json doesn't match the row raises LockMismatch, as does a folder
    with a vec.db but no model.json."""
    folder = M.vec_folder(key)
    if create and not folder.is_dir():
        if not C.HOME.is_dir():
            raise FileNotFoundError(SF.missing_text(C.HOME))
        C.P.vec_dir.mkdir(mode=0o700, exist_ok=True)
        folder.mkdir(mode=0o700, exist_ok=True)
    if not folder.is_dir():
        raise FileNotFoundError("no vectors for %s yet (%s)" % (key, folder))
    lock = read_lock(folder)
    if lock is None and create and not (folder / "vec.db").exists():
        lock = dict(M.lock_row(key), key=key, built=datetime.now(C.ZONE).strftime("%Y-%m-%d %H:%M"))
        _write_json(folder / "model.json", lock)
    if not M.lock_matches(lock, key):
        raise LockMismatch("%s/model.json doesn't match the %s row: refusing to mix vector spaces"
                           % (folder, key))
    path = folder / "vec.db"
    if readonly:
        if not path.exists():
            raise FileNotFoundError("no vec.db in %s yet" % folder)
        db = sqlite3.connect("file:%s?mode=ro" % urllib.parse.quote(str(path)), uri=True, timeout=30)
    else:
        _private_file(path)
        db = sqlite3.connect(str(path), timeout=30)
        db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA busy_timeout=30000")
    _load_vec_ext(db)
    if not readonly:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS state(key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS vid(vid INTEGER PRIMARY KEY, text_hash TEXT UNIQUE NOT NULL,
                                           created TEXT NOT NULL, last_ref TEXT NOT NULL);
            CREATE VIRTUAL TABLE IF NOT EXISTS v USING vec0(vid INTEGER PRIMARY KEY,
                                                            embedding float[%d] distance_metric=cosine);
            CREATE TABLE IF NOT EXISTS unusable(text_hash TEXT PRIMARY KEY, runs INTEGER NOT NULL);
            """ % int(lock["dim"]))
    return db


def state_get(db, key, default=None):
    try:
        r = db.execute("SELECT value FROM state WHERE key=?", (key,)).fetchone()
    except sqlite3.OperationalError:
        return default
    return r[0] if r else default


def state_set(db, key, value):
    db.execute("INSERT INTO state(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (key, str(value)))


def vec_gen_now(key):
    """The folder's state.vec_gen without sqlite-vec (a plain read of a plain table); None if no vec.db."""
    path = M.vec_folder(key) / "vec.db"
    if not path.exists():
        return None
    db = sqlite3.connect("file:%s?mode=ro" % urllib.parse.quote(str(path)), uri=True, timeout=30)
    try:
        return state_get(db, "vec_gen", "0")
    finally:
        db.close()


def index_gen_now(ix=None):
    own = ix is None
    ix = ix or C.open_index(readonly=True)
    try:
        return C.meta_get(ix, "index_gen", "0")
    finally:
        if own:
            ix.close()


def last_chunk(ix):
    return ix.execute("SELECT COALESCE(MAX(chunk_id), 0) FROM chunks").fetchone()[0]

# ------------------------------------------------------------------ the work list


def referenced(ix):
    """text_hash → (chunks using it, shortest text length) over every document state (live, evicted,
    missing: a missing transcript's text stays searchable)."""
    out = {}
    q = ("SELECT c.text_hash, count(*), min(length(c.text)) FROM chunks c JOIN documents d ON d.doc_id = c.doc_id "
         "WHERE d.state IN ('live','evicted','missing') GROUP BY c.text_hash")
    for h, n, ln in ix.execute(q):
        out[h] = (int(n), int(ln or 0))
    return out


def have_hashes(vdb):
    return {r[0] for r in vdb.execute("SELECT text_hash FROM vid")}


def resting(vdb):
    """The texts the model gave no usable vector for in UNUSABLE_RUNS runs. They wait no more: no run loads the model for
    them, and a space is whole without them. A changed text has another hash and another model another vec.db, so both
    are tried anew; `--full` tries them all."""
    try:
        return {h for (h,) in vdb.execute("SELECT text_hash FROM unusable WHERE runs >= ?", (UNUSABLE_RUNS,))}
    except sqlite3.OperationalError:                  # hayfind 0.1.7 made this vec.db, and nothing has embedded since
        return set()


def work_list(ix, vdb, ref, have):
    """The order.Plan of the missing texts: its `hashes` in the order they get their vectors."""
    rest = resting(vdb)
    missing = {h: ln for h, (_n, ln) in ref.items() if h not in have and h not in rest}
    if not missing:
        return order.Plan([], [], {}, (order.digest([]), 0), 0)
    today = order.day(datetime.now(C.ZONE).strftime("%Y-%m-%d"))
    since = order.day(state_get(vdb, "backlog"))
    return order.arrange(ix, missing, C.PROFILE.get("order.first"), since if 0 < since <= today else today, today,
                         C.rules)


def _backlog(vdb, waits):
    """Keeps the day this backlog began in the space's state: written when texts wait and it holds none (or one still to
    come: the clock was wrong), taken out when none waits."""
    was, today = state_get(vdb, "backlog"), datetime.now(C.ZONE).strftime("%Y-%m-%d")
    with vdb:
        if not waits:
            if was is not None:
                vdb.execute("DELETE FROM state WHERE key='backlog'")
        elif not 0 < order.day(was) <= order.day(today):
            state_set(vdb, "backlog", today)


def fetch_texts(ix, hashes):
    out = {}
    for part in C._batched(hashes, 500):
        q = "SELECT text_hash, text FROM chunks WHERE text_hash IN (%s)" % ",".join("?" * len(part))
        for h, t in ix.execute(q, part):
            out.setdefault(h, t)
    return out


def touch_refs(vdb, ref, now):
    """last_ref = now for every vid a live chunk still uses (gc deletes what stays untouched for 30 days)."""
    vdb.execute("CREATE TEMP TABLE IF NOT EXISTS r(h TEXT PRIMARY KEY)")
    vdb.execute("DELETE FROM temp.r")
    vdb.executemany("INSERT OR IGNORE INTO temp.r(h) VALUES (?)", ((h,) for h in ref))
    vdb.execute("UPDATE vid SET last_ref=? WHERE text_hash IN (SELECT h FROM temp.r)", (now,))
    vdb.execute("DELETE FROM temp.r")


def commit_vectors(vdb, hashes, vecs, now, unusable=None):
    """One transaction: a vid row and its vector per text. Returns how many were stored. A vector with a value that is
    no finite number isn't: no search could rank it. Its hash goes into the set `unusable`, and the run is counted
    (resting)."""
    import numpy as np
    n = 0
    with vdb:
        for h, v in zip(hashes, vecs):
            v = v.astype("float32")
            if not np.isfinite(v).all():
                if unusable is not None:
                    unusable.add(h)
                vdb.execute("INSERT INTO unusable(text_hash, runs) VALUES (?, 1) "
                            "ON CONFLICT(text_hash) DO UPDATE SET runs=runs+1", (h,))
                continue
            vdb.execute("DELETE FROM unusable WHERE text_hash=?", (h,))
            try:
                cur = vdb.execute("INSERT INTO vid(text_hash, created, last_ref) VALUES (?, ?, ?)", (h, now, now))
            except sqlite3.IntegrityError:            # already there (another run got it): keep the first
                continue
            vdb.execute("INSERT INTO v(vid, embedding) VALUES (?, ?)", (cur.lastrowid, v.tobytes()))
            n += 1
    return n


def coverage(ref, have, rest=()):
    """(chunks with a vector, chunks that wait for one). Those of the texts in `rest` (resting) are neither."""
    covered = sum(n for h, (n, ln) in ref.items() if h in have)
    return covered, sum(n for h, (n, ln) in ref.items() if h not in have and h not in rest)


def _completed(path, covered, missing, now):
    """{"completed": when this space first held every chunk's vector, None while it never has}. {} for one that
    hayfind 0.1.6 wrote and that isn't whole now: whether it ever was isn't known (scheduler.waiting judges)."""
    try:
        with open(path, encoding="utf-8") as f:
            old = json.load(f)
    except (OSError, ValueError):
        old = {"completed": None}
    if not isinstance(old, dict):
        old = {"completed": None}
    if old.get("completed"):
        return {"completed": old["completed"]}
    if covered and not missing:
        return {"completed": now}
    return {"completed": None} if "completed" in old else {}


def _missing_docs(ix, have):
    """How many documents hold a chunk without a vector, an archive and the files in it as one."""
    return len({members.archive_of(d) for d, h in ix.execute("SELECT doc_id, text_hash FROM chunks") if h not in have})


def write_coverage(key, ix, vdb, ref, have=None, gen=None, last=None, docs=False, plan=None, done=0):
    """`gen` and `last`: the index gen and the newest chunk_id read before `ref` was counted (a collect may commit
    while embed runs, and a reader sees it); None reads the gen now. docs: count the documents that wait too, which
    reads every chunk's row: once at the end of a run. `plan` and `done`: the run's list and how much of it has its
    vector; with `docs` it's made anew, for what is missing now."""
    have = have_hashes(vdb) if have is None else have
    rest = resting(vdb)
    covered, missing = coverage(ref, have, rest)
    gen = index_gen_now(ix) if gen is None else gen
    data = {"key": key, "lock8": M.lock8(key), "index_gen": gen, "vec_gen": state_get(vdb, "vec_gen", "0"),
            "covered": covered, "missing": missing, "built": C.now_iso()}
    path = M.vec_folder(key) / "coverage.json"
    data.update(_completed(path, covered, missing, data["built"]))
    if rest:
        data["resting"] = sum(ref[h][0] for h in rest if h in ref and h not in have)
    if last is not None:
        data["last_chunk"] = last
    if docs or not missing:
        data["missing_docs"] = _missing_docs(ix, have | rest) if missing else 0
    if missing and docs:
        plan, done = work_list(ix, vdb, ref, have), 0
    if missing and plan is not None:
        data["order"] = plan.facts(done)
    _write_json(path, data)
    return data

# ------------------------------------------------------------------ run


class _Run(object):
    """What one run holds, so the cleanup sees it whichever way the run ends."""

    def __init__(self, key, role, full):
        self.key, self.role = key, role
        self.on_battery = False       # True: battery power doesn't end it
        self.reason = None            # why encoding stopped: yielded | battery | deadline | max-minutes | terminated
        self.emb = self.vdb = self.ix = None
        self.perf = {"key": key, "lock8": M.lock8(key), "role": role, "started": C.now_iso(), "chunks": 0,
                     "tokens": 0, "load_s": None, "batch": C.ENCODE_BATCH, "yields": 0, "full": bool(full)}


def _say(msg):
    print(msg, file=sys.stderr, flush=True)


def _waiting_for(key):
    """run's on_wait for GpuLock.acquire: while the run waits for the GPU, who holds it, by its role and pid from
    the owner label (nothing else of it: never a path), when the wait starts and then as acquire calls it (every
    gpu.WAIT_SAY_S seconds, or at once for another holder). A label that names no known role or no whole pid is
    "another process"; the server's line names the command that lets it go now."""
    heard = []

    def say(holder, waited_s):
        o = holder if isinstance(holder, dict) else {}
        role, pid = o.get("role"), o.get("pid")
        if role in gpu_lock.ROLES and isinstance(pid, int) and not isinstance(pid, bool):
            who = "the %s (pid %d)" % ("benchmark" if role == "bench" else role, pid)
        else:
            role, who = None, "another process"
        hint = "; `hayfind server stop` lets it go now" if role == "server" else ""
        if not heard:
            _say("%s: waiting for the GPU, held by %s%s" % (key, who, hint))
        else:
            spent = "%d min" % (waited_s // 60) if waited_s >= 60 else "%d s" % waited_s
            _say("%s: still waiting for the GPU after %s, held by %s%s" % (key, spent, who, hint))
        heard.append(waited_s)
    return say


def run(key, full=False, wait_gpu_min=20.0, max_minutes=None, deadline=None, on_battery=False):
    """One embed run. Returns the exit code. on_battery: go on without mains power (the person asked for it now)."""
    key = M.resolve_key(key)
    role = "embed" if key == M.MAIN else "challenger"
    if not on_battery and C.on_battery():
        _say("%s: on battery, not starting (exit 76)" % key)
        return gpu_lock.EXIT_ON_BATTERY
    if C.deadline_passed(deadline):
        _say("%s: deadline passed, nothing done" % key)
        return EXIT_OK
    if not C.P.index_db.exists():
        _say("%s: no index at %s (run collect first)" % (key, C.P.index_db))
        return EXIT_OTHER
    gpu = gpu_lock.GpuLock(role, [M.model_tag(key)])
    wait_s = None if not wait_gpu_min else float(wait_gpu_min) * 60
    if not gpu.acquire(wait_s, ask_yield=False, deadline=deadline, on_wait=_waiting_for(key)):
        if C.deadline_passed(deadline):
            _say("%s: deadline passed while waiting for the GPU" % key)
            return EXIT_OK
        _say("%s: GPU busy past --wait-gpu (held by %s)" % (key, json.dumps(gpu_lock.owner())))
        return EXIT_BUSY
    r = _Run(key, role, full)
    r.on_battery = on_battery
    prev_term = None
    try:                                              # SIGTERM: finish the encode call in flight, commit, leave
        prev_term = signal.signal(signal.SIGTERM, lambda signum, frame: setattr(r, "reason", r.reason or "terminated"))
    except ValueError:                                # not the main thread
        pass
    code = EXIT_OTHER
    try:
        code = _embed_locked(r, gpu, full, C.step_deadline(max_minutes), deadline)
    except Exception as e:                            # noqa: BLE001
        C.print_error(e)
        code = EXIT_OTHER
    finally:
        if prev_term is not None:
            signal.signal(signal.SIGTERM, prev_term)
        _cleanup(r, gpu, code)
    return code


def _embed_locked(r, gpu, full, time_cap, deadline):
    key = r.key
    if not r.on_battery and C.on_battery():
        _say("%s: on battery after the GPU wait (exit 76)" % key)
        return gpu_lock.EXIT_ON_BATTERY
    try:
        r.vdb = open_vec(key, create=True)
    except LockMismatch as e:
        _say("%s: %s" % (key, e))
        return EXIT_LOCK
    r.ix = C.open_index(readonly=True)
    gen, last = index_gen_now(r.ix), last_chunk(r.ix)             # before the count: what its counts are at
    ref = referenced(r.ix)
    with r.vdb:
        touch_refs(r.vdb, ref, C.now_iso())
        if full:                                                  # asked for by hand: resting texts are tried anew
            r.vdb.execute("DELETE FROM unusable")
    have = have_hashes(r.vdb)
    plan = work_list(r.ix, r.vdb, ref, have)
    todo = plan.hashes
    _backlog(r.vdb, bool(todo))
    if not todo:
        write_coverage(key, r.ix, r.vdb, ref, have, gen=gen, last=last)
        without = len(resting(r.vdb) & set(ref))
        _say("%s: nothing to embed; 1 text has no usable vector and is found by its words only" % key if without == 1 else
             "%s: nothing to embed; %d texts have no usable vector and are found by their words only" % (key, without)
             if without else "%s: every chunk has a vector; nothing to embed" % key)
        return EXIT_OK

    def check(n_done=None):
        """Between encode calls (every YIELD_EVERY texts): a search, the battery, the deadline, the time cap."""
        if r.reason:
            return False
        if gpu.should_yield():
            r.reason = "yielded"
        elif not r.on_battery and C.on_battery():
            r.reason = "battery"
        elif C.deadline_passed(deadline):
            r.reason = "deadline"
        elif C.deadline_passed(time_cap):
            r.reason = "max-minutes"
        return r.reason is None

    if not check():
        return _code_for(r.reason)
    r.emb = M.load_embedder(key)
    r.perf.update(load_s=round(r.emb.load_s, 1), device=getattr(r.emb, "device", None), pad=getattr(r.emb, "pad", 0))
    ok, sc = M.sanity(r.emb)
    if not ok:
        _say("%s: failed the sanity check %s; not indexing a broken model" % (key, sc))
        return EXIT_SANITY
    if not check():
        return _code_for(r.reason)
    _say("%s: %d texts to embed (%d chunks without a vector)" % (key, len(todo), coverage(ref, have, resting(r.vdb))[1]))
    t0, embed_s, last_gen, committed, unusable = time.time(), 0.0, time.time(), 0, set()
    while todo and r.reason is None:
        for s in range(0, len(todo), C.SLICE):
            hashes = todo[s:s + C.SLICE]
            texts_by = fetch_texts(r.ix, hashes)
            hashes = [h for h in hashes if h in texts_by]         # a chunk deleted since the list was made
            texts = [texts_by[h] for h in hashes]
            t1 = time.time()
            vecs = r.emb.encode_docs(texts, on_batch=check)
            embed_s += time.time() - t1
            M.mps_flush()                                         # after every slice (the 46.6 GB lesson)
            n = len(vecs)
            committed += commit_vectors(r.vdb, hashes[:n], vecs, C.now_iso(), unusable)
            r.perf["chunks"] += n
            r.perf["tokens"] += r.emb.count_tokens(texts[:n])
            have.update(h for h in hashes[:n] if h not in unusable)
            if time.time() - last_gen >= VEC_GEN_EVERY_S:
                with r.vdb:
                    state_set(r.vdb, "vec_gen", int(state_get(r.vdb, "vec_gen", "0")) + 1)
                last_gen = time.time()
            write_coverage(key, r.ix, r.vdb, ref, have, gen=gen, last=last, plan=plan,
                           done=s + (C.SLICE if n == len(hashes) else n))
            _say("%s: %d/%d texts · %.1f min" % (key, min(s + n, len(todo)), len(todo), (time.time() - t0) / 60))
            if r.reason:
                break
        if r.reason is None and full:                             # --full: cover what collect added meanwhile
            r.ix.close()
            r.ix = C.open_index(readonly=True)
            gen, last = index_gen_now(r.ix), last_chunk(r.ix)
            ref = referenced(r.ix)
            plan = work_list(r.ix, r.vdb, ref, have)
            todo = [h for h in plan.hashes if h not in unusable]  # those wait for the next run
        else:
            todo = []
    if unusable:
        C.log_event("vectors-not-finite", key=key, n=len(unusable))
        _say("%s: the model gave no usable vector for %d text%s; after %d such runs a text isn't tried again and is "
             "found by its words only" % (key, len(unusable), "" if len(unusable) == 1 else "s", UNUSABLE_RUNS))
    if committed:
        with r.vdb:
            state_set(r.vdb, "vec_gen", int(state_get(r.vdb, "vec_gen", "0")) + 1)
    r.perf["embed_s"] = round(embed_s, 1)
    r.perf["tok_s"] = round(r.perf["tokens"] / embed_s) if embed_s > 0 else None
    return _code_for(r.reason)


def _cleanup(r, gpu, code):
    """Commit-side bookkeeping, perf, unload, flush, release: in that order, whatever happened."""
    try:
        if r.vdb is not None:
            with r.vdb:
                state_set(r.vdb, "last_run", C.now_iso())
                state_set(r.vdb, "last_stop", r.reason or "done")
            if r.ix is not None and r.emb is not None:
                gen, last = index_gen_now(r.ix), last_chunk(r.ix)
                now = write_coverage(r.key, r.ix, r.vdb, referenced(r.ix), gen=gen, last=last, docs=True)
                _backlog(r.vdb, now["missing"])
    except Exception as e:                                        # noqa: BLE001
        C.print_error(e)
    if r.emb is not None:
        cur, peak = M.footprint_mb()
        r.perf.update(stop=r.reason or "done", yields=int(r.reason == "yielded"), ended=C.now_iso(), exit=code,
                      peak_footprint_mb=round(peak) if peak else None, end_footprint_mb=round(cur) if cur else None)
        try:
            stamp = datetime.now(C.ZONE).strftime("%Y%m%d-%H%M%S")
            _write_json(M.vec_folder(r.key) / ("perf-%s.json" % stamp), r.perf)
        except OSError:
            pass
        r.emb.unload()
        r.emb = None
    import gc as _gc
    _gc.collect()
    M.mps_flush()
    for c in (r.vdb, r.ix):
        if c is not None:
            try:
                c.close()
            except sqlite3.Error:
                pass
    gpu.release()
    C.log_event("embed", key=r.key, stop=r.reason or "done", exit=code, chunks=r.perf["chunks"])
    _say("%s: %s (exit %d)" % (r.key, r.reason or "done", code))


def _code_for(reason):
    return {None: EXIT_OK, "done": EXIT_OK, "deadline": EXIT_OK, "max-minutes": EXIT_OK,
            "yielded": gpu_lock.EXIT_YIELDED, "battery": gpu_lock.EXIT_ON_BATTERY}.get(reason, EXIT_OTHER)

# ------------------------------------------------------------------ gc and check


def _newest_mtime(folder):
    t = 0.0
    for dirpath, dirnames, filenames in os.walk(str(folder)):
        for f in filenames:
            try:
                t = max(t, os.lstat(os.path.join(dirpath, f)).st_mtime)
            except OSError:
                pass
    return t or os.lstat(str(folder)).st_mtime


def _forgotten_done(hashes):
    """Takes the note away that the vectors of these texts are to go (hayfind.removal); None: of all."""
    if not C.P.index_db.exists():
        return
    db = C.open_index()
    try:
        if hashes is None:
            db.execute("DELETE FROM to_clean WHERE what='vector'")
        else:
            db.executemany("DELETE FROM to_clean WHERE what='vector' AND value=?", [(h,) for h in hashes])
        db.commit()
    finally:
        db.close()


def gc_run(now=None):
    """Deletes vids no live chunk referenced for 30 days, those of text the person forgot at once, vector folders that
    neither a MODELS row nor a space in use (M.spaces_in_use: MAIN, NEXT, the challenger, the recorded one) names and
    nobody wrote for 7 days, and VACUUMs a folder's vec.db once a month. Returns a summary dict."""
    now = now or datetime.now(C.ZONE)
    out = {"vids_deleted": 0, "folders_deleted": [], "vacuumed": []}
    if not C.P.vec_dir.is_dir():                     # no vectors, so nothing of a forgotten text either
        _forgotten_done(None)
        return out
    current = {M.vec_folder(k).name: k for k in M.MODELS}
    in_use = M.spaces_in_use()                       # MAIN, NEXT, the challenger and the recorded space: never deleted
    current.update({name: k for name, k in in_use.items() if k is not None})
    for folder in sorted(C.P.vec_dir.iterdir()):
        if not folder.is_dir() or folder.name.startswith("."):
            continue
        if folder.name in current or folder.name in in_use:
            continue
        lock = read_lock(folder) or {}
        if M.fake_models() and not str(lock.get("model", "")).startswith("fake/"):
            continue                                  # a fake-model test never deletes a real folder
        if now.timestamp() - _newest_mtime(folder) >= GC_FOLDER_DAYS * 86400:
            shutil.rmtree(str(folder))
            out["folders_deleted"].append(folder.name)
    if not C.P.index_db.exists():
        return out
    ix = C.open_index(readonly=True)
    try:
        gen, newest = index_gen_now(ix), last_chunk(ix)
        ref = referenced(ix)
        asked = {h for w, h in schema.extra_rows(ix, "to_clean") if w == "vector"}      # of text the person forgot
        now_too = asked - set(ref)                    # one that another document has as well stays
        left = False
        for name, key in current.items():
            if not (C.P.vec_dir / name / "vec.db").exists():
                continue
            try:
                vdb = open_vec(key)
            except LockMismatch:
                left = True
                continue
            try:
                stamp = now.isoformat(timespec="seconds")
                cutoff = (now - timedelta(days=GC_VID_DAYS)).isoformat(timespec="seconds")
                with vdb:
                    touch_refs(vdb, ref, stamp)
                    old = [r[0] for r in vdb.execute("SELECT vid FROM vid WHERE last_ref < ?", (cutoff,))]
                    first = [vid for h in now_too for (vid,) in vdb.execute("SELECT vid FROM vid WHERE text_hash=?",
                                                                            (h,))]
                    old = sorted(set(old) | set(first))
                    gone = {h for (h,) in vdb.execute("SELECT text_hash FROM unusable")} - set(ref)
                    vdb.executemany("DELETE FROM unusable WHERE text_hash=?", [(h,) for h in gone])
                    if first or gone & now_too:
                        state_set(vdb, "vacuum_due", "1")
                    for part in C._batched(old, 500):
                        marks = ",".join("?" * len(part))
                        vdb.execute("DELETE FROM v WHERE vid IN (%s)" % marks, part)
                        vdb.execute("DELETE FROM vid WHERE vid IN (%s)" % marks, part)
                    if old:
                        state_set(vdb, "vec_gen", int(state_get(vdb, "vec_gen", "0")) + 1)
                out["vids_deleted"] += len(old)
                last = C.parse_ts(state_get(vdb, "last_vacuum"))
                wiped = state_get(vdb, "vacuum_due", "0") != "1"
                if not wiped or last is None or (now - last).total_seconds() >= VACUUM_DAYS * 86400:
                    try:
                        vdb.execute("VACUUM")
                        with vdb:
                            state_set(vdb, "last_vacuum", stamp)
                            state_set(vdb, "vacuum_due", "0")
                        out["vacuumed"].append(name)
                        wiped = vdb.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0] == 0
                        if not wiped:                 # a search reads: the old pages are in the file until the next gc
                            with vdb:
                                state_set(vdb, "vacuum_due", "1")
                    except sqlite3.OperationalError as e:     # busy: next month
                        out.setdefault("vacuum_skipped", []).append("%s: %s" % (name, e))
                left = left or not wiped
                write_coverage(key, ix, vdb, ref, gen=gen, last=newest, docs=True)
            finally:
                vdb.close()
        if asked and not left:
            _forgotten_done(asked)                    # closed before `ix`, so -wal and -shm stay (server._index_keeper)
    finally:
        ix.close()
    return out


def check(keys=None):
    """The lock, coverage (chunks with and without a vector, computed fresh) and the last perf, per model."""
    rows = []
    ix = C.open_index(readonly=True) if C.P.index_db.exists() else None
    try:
        ref = referenced(ix) if ix is not None else None
        for key in keys or [k for k in (M.MAIN, M.CHALLENGER) if k]:
            folder, why = folder_state(key)
            row = {"key": key, "folder": str(folder), "lock8": M.lock8(key), "lock": read_lock(folder),
                   "lock_ok": why is None, "problem": why, "covered": None, "missing": None, "complete": False,
                   "vec_gen": None, "last_perf": None}
            if why is None and (folder / "vec.db").exists():
                vdb = open_vec(key, readonly=True)
                try:
                    row["vec_gen"] = state_get(vdb, "vec_gen", "0")
                    if ref is not None:
                        row["covered"], row["missing"] = coverage(ref, have_hashes(vdb), resting(vdb))
                        row["complete"] = row["missing"] == 0 and row["covered"] > 0
                finally:
                    vdb.close()
            perfs = sorted(folder.glob("perf-*.json")) if folder.is_dir() else []
            if perfs:
                try:
                    row["last_perf"] = json.loads(perfs[-1].read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    pass
            rows.append(row)
    finally:
        if ix is not None:
            ix.close()
    return rows

# ------------------------------------------------------------------ the search matrix (server + replay)


def _date_int(s):
    if not s or len(s) < 10:
        return 0
    try:
        return int(s[:4]) * 10000 + int(s[5:7]) * 100 + int(s[8:10])
    except ValueError:
        return 0


class Matrix(object):
    """Everything a search needs from one vector space, in memory.

    V            float32 (n_vectors, dim), L2-normalised (distinct texts)
    chunk_ids    int64 (n): every chunk that has a vector, in index order
    chunk_row    int32 (n): its row in V
    chunk_doc    int32 (n): its document's index in doc_ids
    chunk_src    int8  (n): its source's code: its index in `sources` (sources.code_order() at load: the
                 installed sources, then any the index holds whose reader is gone, so they stay searchable)
    chunk_date   int32 (n): YYYYMMDD of the chunk's date (the exchange's for convo), else the doc's; 0 = none
    chunk_cut    float64 (n): epoch seconds before which the chunk didn't exist (convo: its ts; else the
                 doc's born), +inf when unknown. Replay's cutoff
    doc_paths    list[str|None]: a files document's path (documents.path), else None; for --in
    doc_ids      list[str]; doc_ws bool (n_docs, n_ws) over ws_tags
    doc_table    bool (n_docs): it's a table (order.mark), so it gets few of a search's places. None: no table at all
    total_chunks every chunk in the index (with or without a vector), for coverage
    index_gen, vec_gen, key, tag ("key@lock8")
    """
    doc_table = None

    def mask(self, scope=None, cutoff=None):
        """Boolean mask over the chunks for a Scope (or its dict/JSON); cutoff (datetime or epoch) keeps only
        chunks that existed then. Every document state (live, evicted, missing) is searchable. A scope that
        names every installed source (the default) filters no source, so a reader's documents stay searchable
        after it is uninstalled."""
        import numpy as np
        from hayfind import sources as S
        if scope is not None and not isinstance(scope, C.Scope):
            scope = C.Scope.from_json(scope)
        m = np.ones(len(self.chunk_ids), dtype=bool)
        if scope is not None:
            asked = list(scope.sources or [])
            if asked and not S.covers_all(asked):           # every installed source: no filter at all
                codes = [self.source_code[s] for s in asked if s in self.source_code]
                m &= np.isin(self.chunk_src, np.array(codes, dtype=np.int8))
            if scope.ws:
                cols = [self.ws_index[t] for t in (C.nfc(w) for w in scope.ws) if t in self.ws_index]
                doc_ok = self.doc_ws[:, cols].any(axis=1) if cols else np.zeros(len(self.doc_ids), dtype=bool)
                m &= doc_ok[self.chunk_doc]
            if scope.paths:                                 # --in: files documents at or below a folder
                folders = tuple(scope.paths)
                ok = np.array([C.in_folder_hit(p, folders) for p in self.doc_paths], dtype=bool)
                m &= ok[self.chunk_doc]
            if scope.since:
                m &= self.chunk_date >= _date_int(scope.since)
            if scope.until:
                m &= (self.chunk_date <= _date_int(scope.until)) & (self.chunk_date > 0)
            if scope.exclude_sessions:
                prefixes = tuple("convo:" + str(s).lower() for s in scope.exclude_sessions if s)
                bad = np.array([d.startswith(prefixes) for d in self.doc_ids], dtype=bool) if prefixes else None
                if bad is not None and bad.any():
                    m &= ~bad[self.chunk_doc]
        if cutoff is not None:
            t = cutoff.timestamp() if hasattr(cutoff, "timestamp") else float(cutoff)
            m &= self.chunk_cut <= t
        return m

    def without(self, m, sources, doc_ids=()):
        """The mask `m` without the chunks of these sources and of these documents: what an app that's off hides,
        taken out before the ranking."""
        import numpy as np
        codes = [self.source_code[s] for s in sources if s in self.source_code]
        if codes:
            m = m & ~np.isin(self.chunk_src, np.array(codes, dtype=np.int8))
        if doc_ids:
            m = m & ~np.fromiter((d in doc_ids for d in self.doc_ids), dtype=bool, count=len(self.doc_ids))[self.chunk_doc]
        return m

    def top(self, qvec, mask=None, pool=C.POOL):
        """The best `pool` chunks for a query vector under a mask, best first, tables held to their places
        (order.places): ([chunk_id …], {chunk_id: cosine})."""
        import numpy as np
        if not len(self.chunk_ids):
            return [], {}
        q = np.asarray(qvec, dtype="float32").reshape(-1)
        cs = (self.V @ q)[self.chunk_row]
        if mask is not None:
            cs = np.where(mask, cs, -np.inf)
            n_ok = int(mask.sum())
        else:
            n_ok = len(cs)
        k = min(pool, n_ok)
        if k <= 0:
            return [], {}
        idx = np.argpartition(-cs, k - 1)[:k] if k < len(cs) else np.arange(len(cs))
        idx = idx[np.argsort(-cs[idx], kind="stable")]
        idx = with_room(cs, self.chunk_doc, self.doc_table, idx, pool)
        idx = [i for i in idx if np.isfinite(cs[i])]
        ids = [int(self.chunk_ids[i]) for i in idx]
        return ids, {int(self.chunk_ids[i]): float(cs[i]) for i in idx}

    @property
    def coverage(self):
        return (len(self.chunk_ids) / float(self.total_chunks)) if self.total_chunks else 0.0


def with_room(cs, docs, tables, idx, pool):
    """`idx`, the best `pool` places in the scores `cs`, best first, as it is, or picked again when tables hold more of
    them than order.places lets them. `docs` is each place's document, `tables` says of each document whether it's a
    table. No loop in Python over all of them."""
    import numpy as np
    if tables is None:
        return idx
    held = docs[idx[np.isfinite(cs[idx])]]
    held = held[tables[held]]
    if len(held) <= order.OF_ALL_TABLES and (
            not len(held) or np.unique(held, return_counts=True)[1].max() <= order.OF_ONE_TABLE):
        return idx

    def best(of):
        return of if len(of) <= pool else of[np.argpartition(-cs[of], pool - 1)[:pool]]
    table = tables[docs]
    there = np.isfinite(cs)
    rows = np.flatnonzero(table & there)
    rows = rows[np.lexsort((-cs[rows], docs[rows]))]         # a table after the other, the best row of each first
    of = docs[rows]
    begins = np.flatnonzero(np.r_[True, of[1:] != of[:-1]])
    nth = np.arange(len(rows)) - np.repeat(begins, np.diff(np.r_[begins, len(rows)]))
    few = nth < order.OF_ONE_TABLE
    # the few that can be picked: the best of everything else, of each table's first rows, and of the tables' other rows
    some = np.concatenate([best(np.flatnonzero(~table & there)), best(rows[few]), best(rows[~few])])
    some = some[np.argsort(-cs[some], kind="stable")]
    return order.places(((i, docs[i], table[i]) for i in some), pool)


def _read_vectors_fast(vdb, dim):
    """(vids, V) read from vec0's shadow tables, or None when they aren't the layout this reads.

    sqlite-vec 0.1.x keeps a vec0 table's vectors in 1,024-slot chunk blobs (`v_vector_chunks00`, rowid =
    chunk_id), with `v_rowids` mapping each rowid (our vid) to (chunk_id, chunk_offset) and a validity bitmap per
    chunk in `v_chunks`. A scan of the virtual table re-reads the chunk for every row, ~0.8 ms a row: 65 s for the
    first build's 80k vectors on 2026-11-03, paid again at every reload. Reading each chunk once takes seconds.
    The caller checks a sample against the virtual table (`_fast_matches`) before trusting the result."""
    import numpy as np
    try:
        ver = str(dict(vdb.execute("SELECT key, value FROM v_info")).get("CREATE_VERSION", ""))
        if not ver.startswith("v0.1."):
            return None
        valid = dict(vdb.execute("SELECT chunk_id, validity FROM v_chunks"))
        by_chunk = {}
        for vid, cid, off in vdb.execute("SELECT rowid, chunk_id, chunk_offset FROM v_rowids ORDER BY rowid"):
            bits = valid.get(cid)
            if cid is None or off is None or bits is None or (off >> 3) >= len(bits):
                continue
            if (bits[off >> 3] >> (off & 7)) & 1:
                by_chunk.setdefault(cid, []).append((vid, off))
        V = np.empty((sum(len(p) for p in by_chunk.values()), dim), dtype="float32")
        vids, i = [], 0
        for cid in sorted(by_chunk):
            row = vdb.execute("SELECT vectors FROM v_vector_chunks00 WHERE rowid = ?", (cid,)).fetchone()
            if row is None or len(row[0]) % (4 * dim):
                return None
            block = np.frombuffer(row[0], dtype="float32").reshape(-1, dim)
            pairs = by_chunk[cid]
            offs = np.array([o for _, o in pairs], dtype=np.int64)
            if offs.max() >= len(block):
                return None
            V[i:i + len(pairs)] = block[offs]
            vids.extend(v for v, _ in pairs)
            i += len(pairs)
        return vids, V
    except (sqlite3.Error, ValueError):
        return None


def _fast_matches(vdb, vids, V, n=16):
    """True when n vids spread across the fast read carry byte-identical vectors in the virtual table."""
    if not vids:
        return vdb.execute("SELECT count(*) FROM v_rowids").fetchone()[0] == 0
    picks = sorted(set(list(range(0, len(vids), max(1, len(vids) // n)))[:n] + [len(vids) - 1]))
    for j in picks:
        row = vdb.execute("SELECT embedding FROM v WHERE vid = ?", (vids[j],)).fetchone()
        if row is None or bytes(row[0]) != V[j].tobytes():
            return False
    return True


def load_matrix(key, index_db=None):
    """One model's vectors plus the per-chunk arrays the scope mask needs. index_db: an open index
    connection, a path, or None for common's. Raises LockMismatch for a folder whose model.json doesn't
    match the row, FileNotFoundError when it has no vectors yet."""
    import numpy as np
    from hayfind import sources as S
    key = M.resolve_key(key)
    own = not isinstance(index_db, sqlite3.Connection)
    if own:
        if index_db is None:
            ix = C.open_index(readonly=True)
        else:
            ix = sqlite3.connect("file:%s?mode=ro" % urllib.parse.quote(str(index_db)), uri=True, timeout=30)
            ix.execute("PRAGMA busy_timeout=30000")
    else:
        ix = index_db
    vdb = open_vec(key, readonly=True)
    try:
        dim = int(read_lock(M.vec_folder(key))["dim"])
        vec_gen = state_get(vdb, "vec_gen", "0")
        index_gen = C.meta_get(ix, "index_gen", "0")
        hash_vid = dict(vdb.execute("SELECT text_hash, vid FROM vid"))
        fast = _read_vectors_fast(vdb, dim)
        if fast is not None and _fast_matches(vdb, *fast):
            V = fast[1]
            vid_row = {vid: j for j, vid in enumerate(fast[0])}
        else:
            C.log_event("matrix-slow-path", key=key, why="no shadow layout" if fast is None else "sample mismatch")
            # streamed into a preallocated array: a fetchall would hold every blob (~1.3 GB) beside V
            V = np.zeros((len(hash_vid), dim), dtype="float32")
            vid_row, extra, i = {}, [], 0
            for vid, blob in vdb.execute("SELECT vid, embedding FROM v"):
                if i < len(V):
                    V[i] = np.frombuffer(blob, dtype="float32")
                else:                                       # a vector without a vid row: shouldn't happen
                    extra.append(np.frombuffer(blob, dtype="float32"))
                vid_row[vid] = i
                i += 1
            V = np.vstack([V[:i]] + [x[None, :] for x in extra]) if (extra or i < len(V)) else V
        docs, doc_index, doc_paths, doc_table = [], {}, [], []
        ids, rws, dcs, srcs, dates, cuts = [], [], [], [], [], []
        total = 0
        q = ("SELECT c.chunk_id, c.text_hash, c.doc_id, c.date, c.ts, d.source, d.date, d.born, d.path, d.extra "
             "FROM chunks c JOIN documents d ON d.doc_id = c.doc_id "
             "WHERE d.state IN ('live','evicted','missing') ORDER BY c.chunk_id")
        codes = S.code_order(r[0] for r in ix.execute("SELECT DISTINCT source FROM documents"))
        if len(codes) > 127:
            raise RuntimeError("%d sources: more than an int8 source code holds" % len(codes))
        code_of = {s: i for i, s in enumerate(codes)}
        for cid, h, doc, cdate, ts, src, ddate, born, dpath, extra in ix.execute(q):
            total += 1
            vid = hash_vid.get(h)
            row = vid_row.get(vid) if vid is not None else None
            if row is None:
                continue
            di = doc_index.get(doc)
            if di is None:
                di = doc_index[doc] = len(docs)
                docs.append(doc)
                doc_paths.append(dpath if src == "file" and dpath else None)    # --in judges files documents only
                doc_table.append(order.mark(src, extra) == order.TABLE)
            ids.append(cid)
            rws.append(row)
            dcs.append(di)
            srcs.append(code_of.get(src, -1))
            dates.append(_date_int(cdate or ddate))
            t = C.parse_ts(ts if (src == "convo" and ts) else born)
            cuts.append(t.timestamp() if t else math.inf)
        ws_tags = sorted({r[0] for r in ix.execute("SELECT DISTINCT value FROM doc_tags WHERE kind='ws'")})
        ws_index = {t: i for i, t in enumerate(ws_tags)}
        doc_ws = np.zeros((len(docs), len(ws_tags)), dtype=bool)
        for doc, tag in ix.execute("SELECT doc_id, value FROM doc_tags WHERE kind='ws'"):
            di = doc_index.get(doc)
            if di is not None:
                doc_ws[di, ws_index[tag]] = True
    finally:
        vdb.close()
        if own:
            ix.close()
    mx = Matrix()
    mx.key, mx.tag, mx.dim = key, M.model_tag(key), dim
    mx.V = V
    mx.chunk_ids = np.array(ids, dtype=np.int64)
    mx.chunk_row = np.array(rws, dtype=np.int32)
    mx.chunk_doc = np.array(dcs, dtype=np.int32)
    mx.doc_table = np.array(doc_table, dtype=bool) if any(doc_table) else None
    mx.chunk_src = np.array(srcs, dtype=np.int8)
    mx.sources, mx.source_code = tuple(codes), code_of
    mx.chunk_date = np.array(dates, dtype=np.int32)
    mx.chunk_cut = np.array(cuts, dtype=np.float64)
    mx.doc_ids, mx.doc_index, mx.doc_paths = docs, doc_index, doc_paths
    mx.ws_tags, mx.ws_index, mx.doc_ws = ws_tags, ws_index, doc_ws
    mx.total_chunks, mx.index_gen, mx.vec_gen = total, index_gen, vec_gen
    return mx

# ------------------------------------------------------------------ CLI


def _run_keys(name):
    """The spaces one `run --model NAME` builds: main: the space searches use; next: the profile's new space
    while one is being built beside MAIN (M.NEXT); challenger: the profile's challenger; a MODELS key: that one.
    [] when there is nothing to build: the exact tier (main), nothing being built (next), no challenger named
    (challenger). KeyError for an unknown name. `main` never builds NEXT: a new space is heavy work, which the
    scheduler starts on its own (`--model next`)."""
    if name == "main" and M.exact_only():
        return []
    if (name == "next" and M.NEXT is None) or (name == "challenger" and M.CHALLENGER is None):
        return []
    return [M.resolve_key(name)]


_NOTHING = {"main": "exact search only: the profile runs no embedder",
            "next": "no new vector space is being built",
            "challenger": "no challenger: the profile names none"}


def _run_all(keys, full, wait_gpu_min, max_minutes, deadline, on_battery=False):
    """run() each key in turn, sharing --max-minutes: a later one starts only after the one before ended 0 with
    time left, and gets what is left. After each run that ended 0, M.settle records the space searches use: a
    MAIN not recorded yet as it stands, and NEXT once it covers every chunk (never before). Returns the last
    exit code."""
    cap = C.step_deadline(max_minutes)
    code = EXIT_OK
    for i, key in enumerate(keys):
        left = None if cap is None else C.deadline_left(cap) / 60.0
        if i and (code != EXIT_OK or (left is not None and left <= 0)):
            break
        code = run(key, full=full, wait_gpu_min=wait_gpu_min, max_minutes=left, deadline=deadline,
                   on_battery=on_battery)
        if code == EXIT_OK:
            folder = M.vec_folder(key).name
            how = M.settle(key)
            if how == "promoted":
                _say("%s: every chunk has a vector; promoted as the space searches use (%s)" % (key, folder))
            elif how == "pinned":
                _say("%s: recorded as the space searches use (%s)" % (key, folder))
    return code


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hayfind embed", description="hayfind's vectors")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("run")
    p.add_argument("--model", default="main", help="main | challenger | next | a MODELS key")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--full", action="store_true", help="loop until no chunk is missing a vector")
    g.add_argument("--incremental", action="store_true", help="one pass over what's missing (the default)")
    p.add_argument("--wait-gpu", type=float, default=20.0, metavar="MIN",
                   help="minutes to wait for the GPU lock (0 = as long as it takes; the deadline still applies)")
    p.add_argument("--max-minutes", type=float, default=None, metavar="MIN",
                   help="stop cleanly after this many minutes, counted from when the GPU lock is held (0 = at once; "
                        "no limit without it)")
    p.add_argument("--deadline", default=None, metavar="HH:MM", help="the index's zone; stop cleanly once it passes")
    p.add_argument("--on-battery", action="store_true", help="go on without mains power (`hayfind run now`)")
    sub.add_parser("gc")
    p = sub.add_parser("check")
    p.add_argument("--model", action="append", default=None)
    p.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    if a.cmd == "run":
        try:
            keys = _run_keys(a.model)
            deadline = C.parse_deadline(a.deadline)
        except (KeyError, ValueError) as e:
            _say(str(e))
            return 2
        if M.keep_main():                    # a space with vectors and no record yet: keep it before anything moves
            _say("%s: recorded as the space searches use (%s)" % (M.MAIN, M.vec_folder(M.MAIN).name))
        if not keys:
            _say("%s: nothing to embed (%s)" % (a.model, _NOTHING.get(a.model, "nothing to build")))
            return EXIT_OK
        return _run_all(keys, a.full, a.wait_gpu, a.max_minutes, deadline, a.on_battery)
    if a.cmd == "gc":
        print(json.dumps(gc_run(), ensure_ascii=False))
        return 0
    try:
        keys = [M.resolve_key(k) for k in a.model] if a.model else [k for k in (M.MAIN, M.NEXT, M.CHALLENGER) if k]
    except KeyError as e:
        _say(str(e))
        return 2
    rows = check(keys)
    if a.json:
        print(json.dumps(rows, ensure_ascii=False, indent=1))
    else:
        for r in rows:
            cov = ("%s of %s chunks" % (r["covered"], (r["covered"] or 0) + (r["missing"] or 0))
                   if r["covered"] is not None else "no vectors")
            print("%-14s %s  lock %s  %s%s" % (r["key"], os.path.basename(r["folder"]),
                                               "ok" if r["lock_ok"] else "PROBLEM: %s" % r["problem"], cov,
                                               "  complete" if r["complete"] else ""))
            if r["last_perf"]:
                lp = r["last_perf"]
                print("%-14s last run %s: %s chunks, %s tok/s, stop %s" % (
                    "", lp.get("ended"), lp.get("chunks"), lp.get("tok_s"), lp.get("stop")))
    return 0


if __name__ == "__main__":
    os.chdir(os.path.expanduser("~"))
    sys.exit(main())
