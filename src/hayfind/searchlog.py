"""searchlog.py: the real-use log.

Every search is a row in ~/.hayfind/log.db: the question, who asked and why, the scope, the vector
order, the reranked order, what was shown. Outcomes come from `mark`; reads come from record_open: a show or
an app's read, by the same asker and session within 15 minutes, of a document a full or fast search showed,
kept in the opens table as the document's id and the time.
A re-ask from the same session within
15 minutes that means nearly the same thing is marked `reworded` automatically, as a count only: an
inferred mark never carries an answer, so only explicit marks enter the scored set replay and report use.

stdlib only (the server, the client and replay all call it); runs on /usr/bin/python3 3.9.6 and the venv.
The log is private: nothing here prints a query except to the person who asked, and only the owner reads it
back (`history`, through the server).
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import random
import re
import sqlite3
import struct
import urllib.parse
from datetime import timedelta
from pathlib import Path

from hayfind import common as C
from hayfind import statefolder as SF

SCHEMA_VERSION = "2"

# Who asked for a search: the owner, a session on its own, or nobody said. The owner's name is the profile's
# log.owner_initiator, "owner" when it names none (or names one of the other two). A log.db this code makes has
# no CHECK on the column: record_search checks the initiator against INITIATORS. A log made before keeps the CHECK
# it was made with, the owner's name of that time among its initiators, and still takes every insert whose
# initiator it lists; record_search names the profile key when the two disagree.
DEFAULT_OWNER_INITIATOR = "owner"
RESERVED_INITIATORS = ("claude", "unknown")


def _owner_initiator(settings=None):
    """The owner's initiator: the profile's log.owner_initiator (config checks its shape), else the default."""
    v = (C.SETTINGS if settings is None else settings).get("log.owner_initiator")
    if not isinstance(v, str) or not v or v in RESERVED_INITIATORS:
        return DEFAULT_OWNER_INITIATOR
    return v


OWNER_INITIATOR = _owner_initiator()
INITIATORS = (OWNER_INITIATOR,) + RESERVED_INITIATORS

# Whose search it is when the search names no initiator: the owner's when one of the profile's log.owner_askers
# asked (["cli"] when it names none: typing `hayfind search` is the owner asking; an owner whose own agent searches
# for them lists that agent's asker too), else "unknown".
DEFAULT_OWNER_ASKERS = ("cli",)


def _owner_askers(settings=None):
    """The owner's askers: the profile's log.owner_askers (a list of names), else the default."""
    v = (C.SETTINGS if settings is None else settings).get("log.owner_askers")
    if not isinstance(v, (list, tuple)) or not all(isinstance(x, str) and x for x in v):
        return DEFAULT_OWNER_ASKERS
    return tuple(v)


OWNER_ASKERS = _owner_askers()

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);

CREATE TABLE IF NOT EXISTS searches(
  search_id   INTEGER PRIMARY KEY,
  ts          TEXT NOT NULL,
  asker       TEXT NOT NULL,
  initiator   TEXT NOT NULL,
  session_id  TEXT,
  query       TEXT NOT NULL,
  mode        TEXT NOT NULL CHECK(mode IN ('full','fast','exact')),
  mode_used   TEXT NOT NULL,
  scope       TEXT NOT NULL,
  k           INTEGER NOT NULL,
  index_gen   TEXT, vec_gen TEXT, embed_model TEXT, rerank_model TEXT,
  qvec        BLOB,
  vec_top     TEXT NOT NULL,
  rr_top      TEXT,
  shown       TEXT NOT NULL,
  timings     TEXT,
  notes       TEXT,
  prev_search_id INTEGER,
  prev_sim    REAL);
CREATE INDEX IF NOT EXISTS searches_session ON searches(session_id, ts);
CREATE INDEX IF NOT EXISTS searches_asker ON searches(asker, ts);

CREATE TABLE IF NOT EXISTS outcomes(
  id        INTEGER PRIMARY KEY,
  search_id INTEGER NOT NULL REFERENCES searches(search_id),
  ts        TEXT NOT NULL,
  outcome   TEXT NOT NULL CHECK(outcome IN ('used','reworded','kept_prompting','not_it')),
  doc_ids   TEXT,
  ranks     TEXT,
  inferred  INTEGER NOT NULL DEFAULT 0,
  by        TEXT, note TEXT);
CREATE INDEX IF NOT EXISTS outcomes_search ON outcomes(search_id);

CREATE TABLE IF NOT EXISTS opens(
  search_id INTEGER NOT NULL REFERENCES searches(search_id),
  doc_id    TEXT NOT NULL,
  ts        TEXT NOT NULL,
  PRIMARY KEY(search_id, doc_id));

CREATE TABLE IF NOT EXISTS replays(
  search_id INTEGER NOT NULL, method TEXT NOT NULL,
  answer    TEXT NOT NULL,
  rank      INTEGER,
  rr        REAL NOT NULL,
  n_cand    INTEGER NOT NULL,
  run_at    TEXT NOT NULL, index_gen TEXT, models TEXT,
  PRIMARY KEY(search_id, method));

CREATE TABLE IF NOT EXISTS reports(report_id INTEGER PRIMARY KEY, at TEXT NOT NULL, n_found INTEGER NOT NULL,
                                   body TEXT NOT NULL, mailed INTEGER NOT NULL DEFAULT 0);
"""

# What `mark` accepts on the command line → what the outcomes table stores.
OUTCOMES = {"used": "used", "reworded": "reworded", "kept-prompting": "kept_prompting",
            "kept_prompting": "kept_prompting", "not-it": "not_it", "not_it": "not_it"}
JACCARD_MIN = 0.3                   # exact searches have no query vector: token overlap stands in
COLUMNS = ("search_id", "ts", "asker", "initiator", "session_id", "query", "mode", "mode_used", "scope", "k",
           "index_gen", "vec_gen", "embed_model", "rerank_model", "qvec", "vec_top", "rr_top", "shown",
           "timings", "notes", "prev_search_id", "prev_sim")


def open_log(readonly=False, busy_ms=30000):
    """log.db with WAL, busy_timeout 30000 and foreign keys on; creates the log schema. Like index.db, it
    never creates HOME (`hayfind setup` does, with the Time Machine exclusion, before private text lands)."""
    path = C.P.log_db
    if readonly:
        if not path.exists():
            raise FileNotFoundError("no search log at %s yet" % path)
        db = sqlite3.connect("file:%s?mode=ro" % urllib.parse.quote(str(path)), uri=True, timeout=busy_ms / 1000.0)
        try:
            db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchall()
        except sqlite3.OperationalError:
            # Apple's SQLite (/usr/bin/python3) can't open a WAL database read-only while its -shm is missing,
            # and that is log.db's normal state: the venv's SQLite deletes -wal and -shm on its last close
            # (the server after every search), and a `.backup` copy put back by restore or cutover arrives
            # without them. A plain open recreates the -shm; nothing is migrated or written by a reader.
            db.close()
            db = sqlite3.connect(str(path), timeout=busy_ms / 1000.0)
    else:
        if not C.HOME.is_dir():
            raise FileNotFoundError(SF.missing_text(C.HOME))
        if not path.exists():
            os.close(os.open(str(path), os.O_CREAT | os.O_WRONLY, 0o600))
        db = sqlite3.connect(str(path), timeout=busy_ms / 1000.0)
        db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA busy_timeout=%d" % int(busy_ms))
    db.execute("PRAGMA foreign_keys=ON")
    if not readonly:
        have = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='meta'").fetchone()
        v = db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone() if have else None
        if not v or v[0] != SCHEMA_VERSION:
            if v and (int(v[0]) > int(SCHEMA_VERSION) if str(v[0]).isdecimal() else v[0] > SCHEMA_VERSION):
                raise RuntimeError("log.db schema %s is newer than this code (%s): run deploy" % (v[0], SCHEMA_VERSION))
            db.commit()
            db.executescript("BEGIN IMMEDIATE;" + SCHEMA +
                             "INSERT OR REPLACE INTO meta(key, value) VALUES ('schema_version', '%s');COMMIT;"
                             % SCHEMA_VERSION)
    return db

# ------------------------------------------------------------------ vectors without numpy

def qvec_bytes(v):
    """A query vector as float32 bytes: bytes pass through, a numpy array is cast, a list is packed."""
    if v is None:
        return None
    if isinstance(v, (bytes, bytearray, memoryview)):
        return bytes(v)
    if hasattr(v, "astype") and hasattr(v, "tobytes"):          # numpy, without importing it here
        return v.astype("float32").tobytes()
    v = [float(x) for x in v]
    return struct.pack("<%df" % len(v), *v)


def qvec_floats(b):
    if b is None:
        return None
    b = bytes(b)
    return list(struct.unpack("<%df" % (len(b) // 4), b))


def cosine(a, b):
    if not a or not b or len(a) != len(b):
        return None
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else None


def _tokens(q):
    return set(re.findall(r"\w+", C.thai_bigrams(C.nfc(q or "")).casefold()))


def jaccard(a, b):
    ta, tb = _tokens(a), _tokens(b)
    return len(ta & tb) / len(ta | tb) if ta and tb else 0.0

# ------------------------------------------------------------------ the reword threshold

CALIBRATION = "reword-calibration.json"


def reword_sim():
    """state/reword-calibration.json's threshold, else REWORD_SIM_DEFAULT (0.60, measured 2026-11-02)."""
    try:
        t = float(json.loads((C.P.state / CALIBRATION).read_text())["threshold"])
        if 0.0 < t < 1.0:
            return t
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return C.REWORD_SIM_DEFAULT


def calibrate(queries_json, reword_json, q_prompt="query: ", target=0.80, random_max=0.005, n_random=3000,
              seed=64):
    """Re-measure the reword threshold from the model benchmark's cached files, no model: the main model's query
    vectors (keyed like bench.query_vectors: sha1(q_prompt + NUL + text)) and the Haiku rewrites. The
    threshold is the cosine, rounded down to 0.01, that `target` of question↔rewrite pairs reach, raised
    until random question pairs pass at most `random_max`. Returns the numbers; writes nothing."""
    vecs = json.loads(Path(queries_json).read_text())
    reword = json.loads(Path(reword_json).read_text())

    def vec(t):
        return vecs.get(hashlib.sha1((q_prompt + "\x00" + t).encode()).hexdigest())

    pairs, questions = [], []
    for q, r in reword.items():
        a = vec(q)
        if a is not None:
            questions.append(a)
        if not isinstance(r, dict) or "rewrite" not in r or a is None:
            continue
        b = vec(r["rewrite"])
        if b is not None:
            pairs.append(cosine(a, b))
    pairs = sorted((s for s in pairs if s is not None), reverse=True)
    if len(pairs) < 20 or len(questions) < 20:
        raise ValueError("too few cached vectors to calibrate (%d pairs, %d questions)" % (len(pairs), len(questions)))
    s_at = pairs[max(0, math.ceil(target * len(pairs)) - 1)]
    t = math.floor(s_at * 100 + 1e-6) / 100              # 0.56 computed as 0.559999… is still 0.56
    rnd = random.Random(seed)
    rand = []
    while len(rand) < n_random:
        i, j = rnd.randrange(len(questions)), rnd.randrange(len(questions))
        if i != j:
            rand.append(cosine(questions[i], questions[j]))

    def rate(xs, th):
        return sum(1 for x in xs if x is not None and x >= th - 1e-12) / len(xs)

    while rate(rand, t) > random_max and t < 0.99:
        t = round(t + 0.01, 2)
    return {"threshold": round(t, 2), "rewrite_pass": round(rate(pairs, t), 4), "random_pass": round(rate(rand, t), 4),
            "n_pairs": len(pairs), "n_random": len(rand), "q_prompt": q_prompt, "measured": C.now_iso(),
            "source": [str(queries_json), str(reword_json)]}


def write_calibration(result):
    C.P.state.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = C.P.state / (CALIBRATION + ".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(result, f, indent=1)
    os.replace(str(tmp), str(C.P.state / CALIBRATION))

# ------------------------------------------------------------------ searches

class InitiatorError(ValueError):
    """An initiator the log can't take: not one of INITIATORS, or not one the log's own CHECK lists."""


_CHECK = re.compile(r"CHECK\s*\(\s*initiator\s+IN\s*\(([^)]*)\)\s*\)", re.I)


def log_initiators(db):
    """The initiators a log.db's own CHECK takes (a log made before this code has one), else None."""
    row = db.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='searches'").fetchone()
    m = _CHECK.search((row[0] or "") if row else "")
    if not m:
        return None
    return tuple(x.strip().strip("'\"") for x in m.group(1).split(",") if x.strip())


def check_initiator(db, initiator):
    """The check the CHECK used to make, in code: `initiator` must be one of INITIATORS, and one the log's own
    CHECK lists when it has one (InitiatorError otherwise, naming what to change)."""
    if initiator not in INITIATORS:
        raise InitiatorError("initiator %r is none of %s" % (initiator, ", ".join(INITIATORS)))
    have = log_initiators(db)
    if have is not None and initiator not in have:
        raise InitiatorError("this log.db was made taking only the initiators %s, so it can't record %r: set the "
                             "profile's log.owner_initiator to the owner's name among them"
                             % (", ".join(have), initiator))


def _js(x):
    if x is None or isinstance(x, str):
        return x
    if hasattr(x, "to_json"):
        return x.to_json()
    return json.dumps(x, ensure_ascii=False)


def _row(db, search_id):
    r = db.execute("SELECT %s FROM searches WHERE search_id=?" % ",".join(COLUMNS), (search_id,)).fetchone()
    return dict(zip(COLUMNS, r)) if r else None


def _has_outcome(db, search_id, explicit_only=False):
    q = "SELECT 1 FROM outcomes WHERE search_id=?" + (" AND inferred=0" if explicit_only else "") + " LIMIT 1"
    return db.execute(q, (search_id,)).fetchone() is not None


def record_search(row, db=None):
    """Insert one searches row (the log's columns; JSON columns may be given as Python values) and return its
    search_id. The initiator is checked first (check_initiator: InitiatorError, nothing written). Then the reword
    inference: the newest earlier search from the same session (or, without a session, the same asker)
    within REWORD_WINDOW_S that has no outcome at all gets an inferred `reworded` when the two queries are close
    enough. The inference never carries an answer."""
    own = db is None
    db = db or open_log()
    try:
        r = dict(row)
        r.setdefault("ts", C.now_iso())
        r.setdefault("initiator", "unknown")
        check_initiator(db, r["initiator"])
        r.setdefault("mode_used", r.get("mode"))
        r.setdefault("k", 8)
        r["query"] = C.nfc(r.get("query") or "")
        r["qvec"] = qvec_bytes(r.get("qvec"))
        for col in ("scope", "vec_top", "rr_top", "shown", "timings", "notes"):
            r[col] = _js(r.get(col))
        r["scope"] = r["scope"] or C.Scope().to_json()
        r["vec_top"] = r["vec_top"] or "[]"
        r["shown"] = r["shown"] or "[]"
        cols = [c for c in COLUMNS if c not in ("search_id", "prev_search_id", "prev_sim")]
        with db:
            cur = db.execute("INSERT INTO searches(%s) VALUES (%s)" % (",".join(cols), ",".join("?" * len(cols))),
                             [r.get(c) for c in cols])
            sid = cur.lastrowid
            _infer_reword(db, sid, r)
        return sid
    finally:
        if own:
            db.close()


def _infer_reword(db, sid, r):
    t = C.parse_ts(r["ts"])
    if t is None:
        return
    since = (t - timedelta(seconds=C.REWORD_WINDOW_S)).isoformat(timespec="seconds")
    if r.get("session_id"):
        cand = db.execute("SELECT search_id, ts, query, qvec FROM searches WHERE session_id=? AND search_id<? "
                          "ORDER BY search_id DESC LIMIT 20", (r["session_id"], sid)).fetchall()
    else:
        cand = db.execute("SELECT search_id, ts, query, qvec FROM searches WHERE session_id IS NULL AND asker=? "
                          "AND search_id<? ORDER BY search_id DESC LIMIT 20", (r.get("asker"), sid)).fetchall()
    for psid, pts, pq, pvec in cand:
        pt = C.parse_ts(pts)
        if pt is None or pt < C.parse_ts(since):
            break                                              # newest first: everything further is older
        if _has_outcome(db, psid):
            continue
        a, b = qvec_floats(r.get("qvec")), qvec_floats(pvec)
        if a is not None and b is not None and len(a) == len(b):
            sim, bar = cosine(a, b), reword_sim()
        else:
            sim, bar = jaccard(r["query"], pq), JACCARD_MIN
        if sim is not None and sim >= bar:
            db.execute("INSERT INTO outcomes(search_id, ts, outcome, doc_ids, ranks, inferred, by, note) "
                       "VALUES (?, ?, 'reworded', NULL, NULL, 1, 'inferred', ?)",
                       (psid, C.now_iso(), "re-asked as search %d" % sid))
            db.execute("UPDATE searches SET prev_search_id=?, prev_sim=? WHERE search_id=?",
                       (psid, round(float(sim), 4), sid))
        return                                                 # only the newest unmarked search is a candidate


def last_search(session_id=None, asker=None, db=None):
    """`mark last`: the newest search from this session, else the newest from the same asker."""
    own = db is None
    db = db or open_log(readonly=True)
    try:
        r = None
        if session_id:
            r = db.execute("SELECT search_id FROM searches WHERE session_id=? ORDER BY search_id DESC LIMIT 1",
                           (session_id,)).fetchone()
        if r is None and asker:
            r = db.execute("SELECT search_id FROM searches WHERE asker=? ORDER BY search_id DESC LIMIT 1",
                           (asker,)).fetchone()
        return _row(db, r[0]) if r else None
    finally:
        if own:
            db.close()


def record_open(doc_id, asker, session_id, db=None):
    """A read of `doc_id` (a show: the command line's, or an app's read) kept with the search that showed it: the
    newest search with the same asker and session (both may be None), asked full or fast, at most REWORD_WINDOW_S
    before now, whose shown holds the document gets one opens row (the document's id and the time; a second read
    adds nothing). Returns that search's id, or None when no search matches, and then writes nothing. Makes no
    log.db where there is none, and waits at most a second for a busy log (then sqlite3.OperationalError). The
    server keeps a failure here from the read."""
    own = db is None
    if own and not C.P.log_db.exists():
        return None
    ts = C.now_iso()
    db = db or open_log(busy_ms=1000)          # a busy log, even one to migrate, drops the read: never hold the server
    try:
        hit = None
        for sid, shown in db.execute(                          # seconds between the two times, offsets read
                "SELECT search_id, shown FROM searches WHERE asker=? AND session_id IS ? AND mode IN ('full','fast') "
                "AND CAST(strftime('%s', ?) AS INTEGER) - CAST(strftime('%s', ts) AS INTEGER) BETWEEN 0 AND ? "
                "ORDER BY search_id DESC", (asker, session_id, ts, C.REWORD_WINDOW_S)).fetchall():
            if doc_id in _loads(shown, []):
                hit = sid
                break
        if hit is not None:
            with db:
                db.execute("INSERT OR IGNORE INTO opens(search_id, doc_id, ts) VALUES (?, ?, ?)", (hit, doc_id, ts))
        return hit
    finally:
        if own:
            db.close()

# ------------------------------------------------------------------ history

HISTORY_DEFAULT = 20
HISTORY_MAX = 1000
HISTORY_KEYS = ("search_id", "ts", "asker", "initiator", "session_id", "query", "mode", "mode_used", "k")


def _loads(s, default):
    try:
        v = json.loads(s) if s else default
    except ValueError:
        return default
    return v if isinstance(v, type(default)) else default


def recent(limit=HISTORY_DEFAULT, db=None):
    """`history`: the newest `limit` searches (1 to HISTORY_MAX), newest first, each with what it showed and its
    outcomes, oldest first: [{search_id, ts, asker, initiator, session_id, query, mode, mode_used, k,
    scope: {paths: [the --in folders it was asked with, as logged: the entries that are strings]}, shown: [doc_id], notes: [...], outcomes: [{ts, outcome, doc_ids, ranks, inferred, by, note}]}]. No query
    vector and no rankings. [] before anyone has searched. The owner's alone: the server answers it to nobody
    else."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= HISTORY_MAX:
        raise ValueError("limit is a whole number from 1 to %d" % HISTORY_MAX)
    own = db is None
    if own and not C.P.log_db.exists():
        return []
    db = db or open_log(readonly=True)
    try:
        out = []
        for r in db.execute("SELECT %s, scope, shown, notes FROM searches ORDER BY search_id DESC LIMIT ?"
                            % ",".join(HISTORY_KEYS), (limit,)).fetchall():
            s = dict(zip(HISTORY_KEYS, r[:len(HISTORY_KEYS)]))
            logged = _loads(r[-3], {})
            paths = logged.get("paths") if isinstance(logged, dict) else None
            s["scope"] = {"paths": [p for p in paths if isinstance(p, str)] if isinstance(paths, list) else []}
            s["shown"] = _loads(r[-2], [])
            s["notes"] = _loads(r[-1], [])
            s["outcomes"] = []
            out.append(s)
        by_id = {s["search_id"]: s for s in out}
        ids = sorted(by_id)
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            for sid, ts, outcome, doc_ids, ranks, inferred, by, note in db.execute(
                    "SELECT search_id, ts, outcome, doc_ids, ranks, inferred, by, note FROM outcomes "
                    "WHERE search_id IN (%s) ORDER BY id" % ",".join("?" * len(part)), part):
                by_id[sid]["outcomes"].append({"ts": ts, "outcome": outcome, "doc_ids": _loads(doc_ids, []),
                                               "ranks": _loads(ranks, []), "inferred": bool(inferred), "by": by,
                                               "note": note})
        return out
    finally:
        if own:
            db.close()

# ------------------------------------------------------------------ marking

class MarkError(ValueError):
    """A mark that can't be recorded as given (an unknown position, an unresolvable --found)."""


def _index_db():
    try:
        return C.open_index(readonly=True)
    except (FileNotFoundError, sqlite3.Error):
        return None


def _resolve(idx, ref):
    """A document reference → doc_id, through common.resolve_doc; a bare doc id passes even without an
    index (the log may outlive a rebuild). A document that is hidden because its app is off resolves to nothing.
    MarkError when a drive that doesn't answer would have to tell."""
    from hayfind import sources as S
    ref = C.nfc(str(ref).strip())
    if idx is not None:
        try:
            d = C.resolve_doc(idx, ref)
        except C.NoAnswer:
            raise MarkError(NO_ANSWER % repr(ref)) from None
        if d:
            return None if S.hidden(idx, d) else d
    if idx is None and re.match(r"(convo|file|page|note|rem|row):.", ref):
        return ref
    return None


NO_ANSWER = "%s can't be looked up now, because a drive isn't answering: give the document's id"
TRIED = "a doc id, a files-root path (absolute, ~ or relative), a transcript path, a URL, a session uuid or its 8-character prefix"


def mark(ref, outcome, docs_or_ranks=(), found=None, by=None, note=None, db=None, session_id=None, asker=None):
    """Record an explicit outcome. `ref` is a search_id or "last". `used` takes positions in what
    was shown (1-based) or document references; `--found` takes anything resolve_doc understands. An
    unresolvable reference is refused with what was tried, and so is a place whose document is hidden because its app
    is off (while one is, also one the index no longer holds: whose it was can't be told). Returns {search_id, outcome,
    doc_ids, ranks}."""
    from hayfind import sources as S
    out = OUTCOMES.get(str(outcome).strip().lower())
    if out is None:
        raise MarkError("unknown outcome %r: used, reworded, kept-prompting or not-it" % (outcome,))
    items = [C.nfc(str(x).strip()) for x in (docs_or_ranks or []) if str(x).strip()]
    if out == "used" and not items and not found:
        raise MarkError("`used` needs the result number(s) or document(s) that answered")
    if out != "used" and items:
        raise MarkError("only `used` takes result numbers or documents; use --found for the answer")
    own = db is None
    db = db or open_log()
    try:
        if str(ref).strip().lower() == "last":
            s = last_search(session_id if session_id is not None else os.environ.get("CLAUDE_CODE_SESSION_ID"),
                            asker, db=db)
            if s is None:
                raise MarkError("no earlier search from this session or asker to mark")
        else:
            try:
                s = _row(db, int(str(ref).strip()))
            except ValueError:
                raise MarkError("a search id is a number or `last`, got %r" % (ref,))
            if s is None:
                raise MarkError("no search %s in the log" % ref)
        shown = json.loads(s["shown"] or "[]")
        idx = None
        doc_ids = []
        try:
            for it in items:
                if re.fullmatch(r"\d{1,3}", it):
                    n = int(it)
                    if not 1 <= n <= len(shown):
                        raise MarkError("search %d showed %d result(s); there is no #%d" % (s["search_id"], len(shown), n))
                    d = shown[n - 1]
                    if idx is None:
                        idx = _index_db()
                    if idx is not None and S.hidden(idx, d):
                        raise MarkError("result %d of search %d isn't shown any more"
                                        % (n, s["search_id"]))
                else:
                    if idx is None:
                        idx = _index_db()
                    d = _resolve(idx, it)
                    if d is None:
                        raise MarkError("%r resolves to no document (tried %s)" % (it, TRIED))
                if d not in doc_ids:
                    doc_ids.append(d)
            if found:
                if idx is None:
                    idx = _index_db()
                d = _resolve(idx, found)
                if d is None:
                    raise MarkError("--found %r resolves to no document (tried %s)" % (found, TRIED))
                if d not in doc_ids:
                    doc_ids.append(d)
        finally:
            if idx is not None:
                idx.close()
        ranks = [shown.index(d) + 1 if d in shown else None for d in doc_ids]
        with db:
            db.execute("INSERT INTO outcomes(search_id, ts, outcome, doc_ids, ranks, inferred, by, note) "
                       "VALUES (?, ?, ?, ?, ?, 0, ?, ?)",
                       (s["search_id"], C.now_iso(), out, json.dumps(doc_ids, ensure_ascii=False) if doc_ids else None,
                        json.dumps(ranks) if doc_ids else None, by, note))
        return {"search_id": s["search_id"], "outcome": out, "doc_ids": doc_ids, "ranks": ranks}
    finally:
        if own:
            db.close()

# ------------------------------------------------------------------ the scored set

def found_searches(modes=("full", "fast"), db=None):
    """Searches whose explicit marks name an answer (a `used` document or a --found one), oldest first:
    [{search_id, ts, query, scope, mode, mode_used, initiator, asker, session_id, qvec, embed_model,
      answers: [doc_id]}]. Inferred marks never count. `scope` comes back as a dict."""
    own = db is None
    if own and not C.P.log_db.exists():
        return []                       # nobody has searched yet: nothing is scored (replay runs before report makes it)
    db = db or open_log(readonly=True)
    try:
        answers = {}
        for sid, ids in db.execute("SELECT search_id, doc_ids FROM outcomes WHERE inferred=0 AND doc_ids IS NOT NULL "
                                   "ORDER BY id"):
            try:
                for d in json.loads(ids) or []:
                    answers.setdefault(sid, set()).add(d)
            except ValueError:
                continue
        out = []
        modes = list(modes)
        for sid in sorted(answers):
            s = _row(db, sid)
            if s is None or s["mode"] not in modes:
                continue
            try:
                scope = json.loads(s["scope"] or "{}")
            except ValueError:
                scope = {}
            if not isinstance(scope, dict):
                scope = {}                       # a row holding null or a list
            out.append({"search_id": sid, "ts": s["ts"], "query": s["query"], "scope": scope, "mode": s["mode"],
                        "mode_used": s["mode_used"], "initiator": s["initiator"], "asker": s["asker"],
                        "session_id": s["session_id"], "qvec": s["qvec"], "embed_model": s["embed_model"],
                        "answers": sorted(answers[sid])})
        return out
    finally:
        if own:
            db.close()
