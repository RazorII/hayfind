"""replay.py: every found search re-ranked four fixed ways over the same candidates.

    hayfind replay run [--since D] [--deadline HH:MM] [--all] [--wait-gpu MIN] [--limit N]

Which searches: full or fast searches with an explicit answer (a `used` document or a --found one) whose
logged query vector came from the current MAIN model. Exact searches are counted by the report, never
replayed. An answer document that no longer exists drops that search, with a note.

Same candidates, same cutoff, for every method: today's index, masked by the search's own scope, and a
conversation chunk only if its exchange's `ts` is at or before the search (else its document's `born`), any
other chunk only if its document was born by then. The asking session stays excluded (it is in the scope).
A chunk is a candidate only if every vector space used has its vector, so all four methods rank one set.

  vec:<main>             the logged query vector against the main matrix (no model)
  rr20:<main>+<rerank>   that list's top 20 reranked (best chunk cut to RR_CHARS), the rest in vector order
  vec:<challenger>       the query embedded with the challenger's query prompt, against its own matrix
  rr20:<challenger>+…    that list's top 20 reranked the same way

One model at a time: the challenger embeds every pending query, is unloaded and flushed, then the reranker
scores both lists. Role `replay` under the GPU lock; it yields to a search (exit 75) and exits 76 on battery,
committing every finished row first. Exit 0 done or stopped at the deadline · 5 GPU busy past --wait-gpu.

Runs on the venv (numpy, sqlite-vec). Vectors are read straight from vec/<key>-<lock8>/vec.db.
"""
from __future__ import annotations

import argparse
import dataclasses
import gc
import json
import sqlite3
import sys
import time
import urllib.parse
from pathlib import Path

HERE = Path(__file__).resolve().parent

from hayfind import common as C          # noqa: E402
from hayfind import order                # noqa: E402
from hayfind import searchlog                  # noqa: E402
from hayfind import report               # noqa: E402
from hayfind.cli import term_text        # noqa: E402  (what history prints its folders through)

EXIT_BUSY = 5


def _models():
    from hayfind import models
    return models


def _gpu():
    from hayfind import gpu as gpu_lock
    return gpu_lock


def lock_tag(key):
    """"key@lock8" for an embedder, as the search log records it (models.model_tag)."""
    M = _models()
    if hasattr(M, "model_tag"):
        return M.model_tag(key)
    name = Path(M.vec_folder(key)).name
    return "%s@%s" % (key, name[len(key) + 1:] if name.startswith(key + "-") else name)


def rerank_tag(key):
    M = _models()
    if hasattr(M, "model_tag"):
        return M.model_tag(key)
    row = getattr(M, "RERANKERS", {}).get(key, {})
    return "%s@%s" % (key, (row.get("rev") or "")[:8])

# ------------------------------------------------------------------ vectors and the chunk table

class Space:
    """One model's distinct vectors (float32, L2-normalised) and text_hash → row."""

    def __init__(self, key, V, row_of):
        self.key, self.V, self.row_of = key, V, row_of
        self.dim = V.shape[1] if V.ndim == 2 else 0


def load_space(key):
    """vec/<key>-<lock8>/vec.db read-only through sqlite-vec; None if that index doesn't exist yet."""
    import numpy as np
    import sqlite_vec
    path = Path(_models().vec_folder(key)) / "vec.db"
    if not path.is_file():
        return None
    con = sqlite3.connect("file:%s?mode=ro" % urllib.parse.quote(str(path)), uri=True, timeout=30)
    try:
        con.enable_load_extension(True)
        sqlite_vec.load(con)
        con.enable_load_extension(False)
        hash_of = dict(con.execute("SELECT vid, text_hash FROM vid"))
        vids, blobs = [], []
        for vid, emb in con.execute("SELECT vid, embedding FROM v"):
            if vid in hash_of:
                vids.append(vid)
                blobs.append(emb)
    finally:
        con.close()
    if not blobs:
        return Space(key, np.zeros((0, 0), dtype=np.float32), {})
    V = np.frombuffer(b"".join(blobs), dtype=np.float32).reshape(len(blobs), -1).copy()
    n = np.linalg.norm(V, axis=1, keepdims=True)
    V /= np.where(n > 0, n, 1)
    return Space(key, V, {hash_of[v]: i for i, v in enumerate(vids)})


class Table:
    """Every chunk of the index with what the scope mask and the cutoff need, as numpy arrays. A chunk's
    source is a code: its index in `sources` (sources.code_order(): the installed sources, then any the index
    holds whose reader is gone, so their documents are still replayed)."""

    def __init__(self, idx):
        import numpy as np
        from hayfind import sources as S
        rows = idx.execute("SELECT c.chunk_id, c.text_hash, c.doc_id, d.source, c.ts, d.born, "
                           "COALESCE(c.date, d.date), d.path, d.extra FROM chunks c JOIN documents d "
                           "ON d.doc_id = c.doc_id").fetchall()
        self.chunk_id = np.array([r[0] for r in rows], dtype=np.int64)
        self.text_hash = [r[1] for r in rows]
        docs = sorted({r[2] for r in rows})
        self.doc_index = {d: i for i, d in enumerate(docs)}
        self.docs = docs
        self.doc = np.array([self.doc_index[r[2]] for r in rows], dtype=np.int64)
        first = {}
        for r in rows:
            first.setdefault(r[2], (r[3], r[7], r[8]))
        self.doc_paths = [first[d][1] if first[d][0] == "file" and first[d][1] else None for d in docs]   # for --in
        self.doc_table = np.array([order.mark(first[d][0], first[d][2]) == order.TABLE for d in docs], dtype=bool)
        self.sources = tuple(S.code_order(set(r[3] for r in rows)))
        self.source_code = {s: i for i, s in enumerate(self.sources)}
        self.source = np.array([self.source_code[r[3]] for r in rows], dtype=np.int64)

        def epoch(r):
            t = C.parse_ts(r[4]) if r[3] == "convo" and r[4] else None
            t = t or C.parse_ts(r[5])
            return t.timestamp() if t else float("inf")          # no known birth: never a candidate
        self.cutoff = np.array([epoch(r) for r in rows], dtype=np.float64)
        self.date = np.array([int(r[6].replace("-", "")[:8]) if r[6] and r[6][:4].isdigit() else 0 for r in rows],
                             dtype=np.int64)
        self.tags = {}
        for d, v in idx.execute("SELECT doc_id, value FROM doc_tags WHERE kind='ws'"):
            if d in self.doc_index:
                self.tags.setdefault(v, set()).add(self.doc_index[d])

    def rows_in(self, space):
        import numpy as np
        return np.array([space.row_of.get(h, -1) for h in self.text_hash], dtype=np.int64)

    def mask(self, scope, at_epoch):
        """The candidate rows for one search: its scope, and nothing born after it. A scope that names every
        installed source filters no source."""
        import numpy as np
        from hayfind import sources as S
        m = self.cutoff <= at_epoch
        asked = list(scope.sources or [])
        srcs = [self.source_code[s] for s in asked if s in self.source_code]
        if srcs and not S.covers_all(asked):
            m &= np.isin(self.source, srcs)
        if scope.ws:
            keep = set()
            for t in scope.ws:
                keep |= self.tags.get(C.nfc(t), set())
            m &= np.isin(self.doc, sorted(keep))
        if scope.paths:
            folders = tuple(scope.paths)
            ok = np.array([C.in_folder_hit(p, folders) for p in self.doc_paths], dtype=bool)
            m &= ok[self.doc]
        # The same semantics as the server's mask (embed.Matrix.mask): an undated chunk never passes
        # --until, and an excluded session may be given by its 8-character prefix.
        if scope.since:
            m &= self.date >= int(scope.since.replace("-", ""))
        if scope.until:
            m &= (self.date <= int(scope.until.replace("-", ""))) & (self.date > 0)
        prefixes = tuple("convo:" + str(s).lower() for s in (scope.exclude_sessions or []) if s)
        if prefixes:
            ex = [i for i, d in enumerate(self.docs) if d.startswith(prefixes)]
            if ex:
                m &= ~np.isin(self.doc, ex)
        return m

# ------------------------------------------------------------------ ranking

class Unresolved(Exception):
    """A logged --in folder that can't be resolved today: args are (the folders as logged, why)."""


def scope_today(raw, table, cache):
    """(the folders as logged, the scope row's Scope with `paths` as today's documents.path forms). The folders are
    resolved against today's roots (infolder.resolve over the files documents' paths in `table`), once per distinct
    list (`cache`). A scope row that is no object, or has no `paths`, has no folders. Raises Unresolved for a `paths`
    that is no list of strings, a folder that is not absolute or doesn't normalise, one resolve refuses, or one whose
    forms resolve says may be missing a root: a search is never replayed in more folders than it named, or knowingly
    in fewer, nor with the folders as asked used as forms. In the row's other lists what is no string is dropped
    (Scope.from_json, row=True)."""
    from hayfind import infolder
    scope = C.Scope.from_json(raw, row=True)
    paths = raw.get("paths") if isinstance(raw, dict) else None
    if paths is None or paths == []:
        return [], scope
    if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
        raise Unresolved(json.dumps(paths, ensure_ascii=False), "scope.paths is not a list of folders")
    key = tuple(paths)
    if key not in cache:
        shown = ", ".join(paths)
        try:
            clean = [infolder.normalise(p) for p in paths]
        except ValueError as e:
            cache[key] = Unresolved(shown, str(e))
        else:
            try:
                known = [p for p in table.doc_paths if p is not None]
                missing = []
                forms = infolder.resolve(clean, known, notes=missing)
                if missing:
                    cache[key] = Unresolved(shown, "; ".join(missing))
                else:
                    cache[key] = forms if forms else Unresolved(shown, "no form of it leads into an indexed root")
            except infolder.Refused as e:
                cache[key] = Unresolved(shown, str(e))
    got = cache[key]
    if isinstance(got, Unresolved):
        raise got
    return list(paths), dataclasses.replace(scope, paths=list(got))


def vec_rank(idx, table, cand, rows, space, q):
    """Top POOL candidate chunks by cosine, tables held to their places as in the server's search → fold_and_group →
    the top TOP_LOGGED groups."""
    import numpy as np
    from hayfind import embed
    ci = np.nonzero(cand)[0]
    if ci.size == 0:
        return []
    q = np.asarray(q, dtype=np.float32).reshape(-1)
    nq = np.linalg.norm(q)
    q = q / nq if nq > 0 else q
    s = space.V[rows[ci]] @ q
    take = np.argsort(-s, kind="stable")[:C.POOL]
    take = embed.with_room(s, table.doc[ci], table.doc_table, take, C.POOL)
    ranked = [int(table.chunk_id[ci[i]]) for i in take]
    scores = {int(table.chunk_id[ci[i]]): float(s[i]) for i in take}
    return C.fold_and_group(idx, ranked, scores, C.TOP_LOGGED)


def rerank(idx, rr, query, groups):
    """The top DEPTH groups by reranker score (each by its best chunk, cut to RR_CHARS), the rest after them
    in vector order (the server's order)."""
    head, tail = groups[:C.DEPTH], groups[C.DEPTH:]
    if not head:
        return []
    texts = []
    for g in head:
        r = idx.execute("SELECT text FROM chunks WHERE chunk_id=?", (g["best_chunk"],)).fetchone()
        texts.append((r[0] if r else "")[:C.RR_CHARS])
    sc = [float(x) for x in rr.score(query, texts)]
    order = sorted(range(len(head)), key=lambda i: -sc[i])          # stable: ties keep vector order
    return [dict(head[i], score_rr=sc[i]) for i in order] + tail


def best_rank(groups, answers):
    ans = set(answers)
    for i, g in enumerate(groups, 1):
        if ans & set(g["docs"]):
            return i
    return None

# ------------------------------------------------------------------ re-derive samples (derived.py's gate)
#
# The gate compares a sample of documents' indexed text with the same documents made again by a new producer:
# quality flags and the share of garbled characters (stdlib), and the rank of every document the search log found
# among them, with the old text and with the new (the venv: the main model's vectors and embedder).

SAMPLE_GARBLED_FLAG = 0.05      # a text whose garbled share reaches it is flagged garbled_text
SAMPLE_MIN_TEXT = 40            # fewer non-space characters: no_text_layer (the files reader's MIN_PDF_TEXT)
SAMPLE_UNDERREAD = 0.5          # a text under half the other's length is flagged underread


def garbled_chars(text):
    """How many characters of `text` are what a broken conversion leaves: the replacement character, private-use
    and unassigned code points, surrogates, and control characters other than whitespace."""
    import unicodedata
    replacement, space = chr(0xFFFD), {chr(c) for c in (9, 10, 11, 12, 13)}
    n = 0
    for ch in text:
        if ch == replacement:
            n += 1
            continue
        cat = unicodedata.category(ch)
        if cat in ("Co", "Cn", "Cs") or (cat == "Cc" and ch not in space):
            n += 1
    return n


def text_quality(text):
    """{"chars", "garbled", "flags"} for one document's text: chars counts its non-space characters, garbled those
    of them garbled_chars counts; flags holds no_text_layer (under SAMPLE_MIN_TEXT characters) or garbled_text (a
    garbled share at SAMPLE_GARBLED_FLAG or above)."""
    chars = sum(1 for ch in text if not ch.isspace())
    garbled = garbled_chars(text)
    flags = []
    if chars < SAMPLE_MIN_TEXT:
        flags.append("no_text_layer")
    elif garbled / float(chars) >= SAMPLE_GARBLED_FLAG:
        flags.append("garbled_text")
    return {"chars": chars, "garbled": garbled, "flags": flags}


def compare_texts(old, new):
    """(quality of old, quality of new) for one document's two texts, each also flagged underread when it has under
    SAMPLE_UNDERREAD of the other's characters (a conversion that lost pages)."""
    qo, qn = text_quality(old), text_quality(new)
    if qn["chars"] < SAMPLE_UNDERREAD * qo["chars"]:
        qn["flags"].append("underread")
    if qo["chars"] < SAMPLE_UNDERREAD * qn["chars"]:
        qo["flags"].append("underread")
    return qo, qn


def sample_ranks(idx, found, new_chunks, encode_docs, space, table=None):
    """[(search_id, doc_id, rank with the old text, rank with the new)] for every logged found search (a
    searchlog.found_searches row with its query vector) whose answers include a sampled document that was among
    its candidates. Candidates and cutoff are replay's own (Table.mask: the search's scope, nothing born after it,
    a vector in `space`); each candidate document scores its best chunk against the logged query vector, and the
    sampled document's new score is its best new chunk (its new chunk texts encoded with encode_docs). A rank is 1
    plus the documents that score higher; a document with no new text ranks last."""
    import numpy as np
    table = table or Table(idx)
    rows = table.rows_in(space)
    have = rows >= 0
    out, new_best, cache = [], {}, {}
    for f in found:
        docs = [d for d in f["answers"] if d in new_chunks and d in table.doc_index]
        if not docs or not f.get("qvec"):
            continue
        q = np.frombuffer(bytes(f["qvec"]), dtype=np.float32)
        if q.size != space.dim:
            continue
        nq = float(np.linalg.norm(q))
        q = q / nq if nq > 0 else q
        at = C.parse_ts(f["ts"])
        try:
            _, scope = scope_today(f["scope"], table, cache)
        except Unresolved:
            continue                                       # a folder it can't resolve today: never replayed wider
        cand = table.mask(scope, at.timestamp() if at else float("inf")) & have
        ci = np.nonzero(cand)[0]
        if ci.size == 0:
            continue
        best = np.full(len(table.docs), -np.inf, dtype=np.float64)
        np.maximum.at(best, table.doc[ci], (space.V[rows[ci]] @ q).astype(np.float64))
        for d in docs:
            di = table.doc_index[d]
            if not np.isfinite(best[di]):
                continue                                   # not a candidate of this search
            if d not in new_best:
                texts = list(new_chunks[d] or [])
                V = np.asarray(encode_docs(texts), dtype=np.float32).reshape(len(texts), -1) if texts else None
                if V is not None and V.size:
                    n = np.linalg.norm(V, axis=1, keepdims=True)
                    V = V / np.where(n > 0, n, 1)
                new_best[d] = V
            V = new_best[d]
            new_score = float((V @ q).max()) if V is not None and V.size else -np.inf
            others = np.delete(best, di)
            others = others[np.isfinite(others)]
            out.append((f["search_id"], d, 1 + int((others > best[di]).sum()), 1 + int((others > new_score).sum())))
    return out


def rank_summary(rows):
    """{"n", "better", "same", "worse", "mrr_old", "mrr_new"} over sample_ranks rows (better: ranked higher with
    the new text)."""
    n = len(rows)
    better = sum(1 for r in rows if r[3] < r[2])
    worse = sum(1 for r in rows if r[3] > r[2])
    return {"n": n, "better": better, "same": n - better - worse, "worse": worse,
            "mrr_old": round(sum(1.0 / r[2] for r in rows) / n, 6) if n else 0.0,
            "mrr_new": round(sum(1.0 / r[3] for r in rows) / n, 6) if n else 0.0}


def sample_ranker(wait_gpu=20):
    """The gate's ranker (derived.decide(ranker=...)): ranker(idx, new_chunks) loads the main model's vectors and,
    under the GPU lock (role replay), its embedder for the new text, and returns sample_ranks' rows for the found
    searches whose query vector came from the main model; [] when there is none, the main model has no vectors or
    the profile runs no embedder (the exact tier).
    It raises Stop (exit 76 on battery, 5 when the GPU stays busy past wait_gpu minutes), so the decision waits."""
    M, G = _models(), _gpu()

    def ranker(idx, new_chunks):
        if not M.MAIN:                              # the exact tier runs no embedder: no rank to compare
            return []
        tag = lock_tag(M.MAIN)
        found = [f for f in searchlog.found_searches(modes=("full", "fast"))
                 if f["qvec"] and f["embed_model"] == tag and set(f["answers"]) & set(new_chunks)]
        if not found:
            return []
        space = load_space(M.MAIN)
        if space is None or not space.row_of:
            return []
        if C.on_battery():
            raise Stop(G.EXIT_ON_BATTERY, "on battery")
        lock = G.GpuLock("replay", [tag])
        if not lock.acquire(wait_s=wait_gpu * 60 if wait_gpu else None, ask_yield=False):
            raise Stop(EXIT_BUSY, "GPU busy for %d min" % wait_gpu)
        try:
            emb = M.load_embedder(M.MAIN)
            try:
                return sample_ranks(idx, found, new_chunks, emb.encode_docs, space)
            finally:
                del emb
                gc.collect()
                M.mps_flush()
        finally:
            lock.release()
    return ranker

# ------------------------------------------------------------------ run

def pending(log, found, methods, all_=False):
    """Searches to (re)compute: any method missing, or the answer set changed since the last replay."""
    if all_:
        return list(found)
    have = {}
    for sid, method, answer in log.execute("SELECT search_id, method, answer FROM replays"):
        have.setdefault(sid, {})[method] = answer
    out = []
    for f in found:
        h = have.get(f["search_id"], {})
        ans = json.dumps(sorted(f["answers"]))
        if any(m not in h or h[m] != ans for m in methods):
            out.append(f)
    return out


def write_rows(log, rows):
    with log:
        log.executemany("INSERT OR REPLACE INTO replays(search_id, method, answer, rank, rr, n_cand, run_at, index_gen, "
                        "models) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)


class Stop(Exception):
    def __init__(self, code, why):
        Exception.__init__(self, why)
        self.code, self.why = code, why


def run(since=None, deadline=None, all_=False, wait_gpu=20, limit=None, out=print):
    import numpy as np
    M, G = _models(), _gpu()
    if C.on_battery():
        out("replay: on battery, nothing loaded")
        return G.EXIT_ON_BATTERY
    if not C.P.log_db.exists():
        # Before anyone has searched, the daily step must pass, not fail the hourly job (report makes log.db).
        out("replay: no searches logged yet")
        return 0
    main_key = getattr(M, "MAIN", None)
    ch_key, rr_key = getattr(M, "CHALLENGER", None), getattr(M, "RERANK", None)
    if not main_key:
        out("replay: no embedder (exact search only): nothing to replay")
        return 0
    names = report.method_names(main_key, ch_key, rr_key)
    main_tag, rr_tag = lock_tag(main_key), (rerank_tag(rr_key) if rr_key else None)
    found_all = searchlog.found_searches(modes=("full", "fast"))
    found, skipped = [], {"no_qvec": 0, "other_model": 0, "before_since": 0}
    for f in found_all:
        if since and (C.zone_date(f["ts"]) or "") < since:
            skipped["before_since"] += 1
        elif not f["qvec"]:
            skipped["no_qvec"] += 1
        elif f["embed_model"] != main_tag:
            skipped["other_model"] += 1
        else:
            found.append(f)
    try:
        idx = C.open_index(readonly=True)
    except FileNotFoundError:
        out("replay: no index yet")
        return 0
    log = searchlog.open_log()
    try:
        main = load_space(main_key)
        if main is None or not main.row_of:
            out("replay: the main model has no vectors yet")
            return 0
        ch = load_space(ch_key) if ch_key else None
        if ch is not None and not ch.row_of:
            ch = None
        methods = [names["vec_main"]] + ([names["rr_main"]] if rr_key else [])
        if ch:
            methods += [names["vec_ch"]] + ([names["rr_ch"]] if rr_key else [])
        todo = pending(log, found, methods, all_)
        if limit:
            todo = todo[:limit]
        out("replay: %d found searches, %d to replay (%s)%s" % (
            len(found), len(todo), ", ".join(methods),
            "" if ch else "; no challenger index yet, so only the main methods"))
        if not todo:
            return 0
        table = Table(idx)
        rows_main = table.rows_in(main)
        rows_ch = table.rows_in(ch) if ch else None
        have_vec = rows_main >= 0
        if rows_ch is not None:
            have_vec &= rows_ch >= 0
        index_gen = C.meta_get(idx, "index_gen")
        models_main = json.dumps([main_tag])
        models_mrr = json.dumps([main_tag, rr_tag])
        ch_tag = lock_tag(ch_key) if ch else None

        folder_cache = {}
        work = []                                   # [{f, cand, n_cand, lists}]
        for f in todo:
            missing = [d for d in f["answers"] if d not in table.doc_index]
            if missing:
                out("replay: search %d dropped: its answer %s is no longer indexed"
                    % (f["search_id"], term_text(", ".join(missing))))
                continue
            at = C.parse_ts(f["ts"])
            try:
                asked, scope = scope_today(f["scope"], table, folder_cache)
            except Unresolved as e:
                out("replay: search %d dropped: its --in folder %s can't be resolved today: %s"
                    % (f["search_id"], term_text(e.args[0]), term_text(e.args[1])))
                continue
            cand = table.mask(scope, at.timestamp()) & have_vec
            q = np.frombuffer(bytes(f["qvec"]), dtype=np.float32)
            if q.size != main.dim:
                out("replay: search %d dropped: its query vector has %d dims, the main space %d"
                    % (f["search_id"], q.size, main.dim))
                continue
            if asked:                                # said as history says it: the folders as logged
                out("replay: search %d keeps to %s" % (f["search_id"], term_text(" ".join(
                    "--in " + C.in_folder_text(p) for p in asked))))
            work.append({"f": f, "cand": cand, "n_cand": int(cand.sum()),
                         "vec_main": vec_rank(idx, table, cand, rows_main, main, q)})
        if not work:
            return 0

        lock = G.GpuLock("replay", [main_tag] + ([ch_tag] if ch else []) + ([rr_tag] if rr_tag else []))
        dl = C.parse_deadline(deadline) if isinstance(deadline, str) else deadline
        if not lock.acquire(wait_s=wait_gpu * 60 if wait_gpu else None, ask_yield=False, deadline=dl):
            if C.deadline_passed(dl):
                out("replay: deadline passed while waiting for the GPU")
                return 0
            out("replay: GPU busy for %d min; deferred" % wait_gpu)
            return EXIT_BUSY
        done = 0
        try:
            def check():
                if lock.should_yield():
                    raise Stop(G.EXIT_YIELDED, "yielded to a search")
                if C.on_battery():
                    raise Stop(G.EXIT_ON_BATTERY, "on battery")
                if C.deadline_passed(dl):
                    raise Stop(0, "deadline")

            now = C.now_iso()

            def row(w, method, groups, models):
                r = best_rank(groups, w["f"]["answers"])
                return (w["f"]["search_id"], method, json.dumps(sorted(w["f"]["answers"])), r, 1.0 / r if r else 0.0,
                        w["n_cand"], now, index_gen, models)

            # Vector-only rows first: they need no model, so a stop later keeps them.
            write_rows(log, [row(w, names["vec_main"], w["vec_main"], models_main) for w in work])
            if ch:
                check()
                emb = M.load_embedder(ch_key)
                try:
                    qs = emb.encode_queries([w["f"]["query"] for w in work])
                finally:
                    del emb
                    gc.collect()
                    M.mps_flush()
                for w, qv in zip(work, qs):
                    w["vec_ch"] = vec_rank(idx, table, w["cand"], rows_ch, ch, qv)
                write_rows(log, [row(w, names["vec_ch"], w["vec_ch"], json.dumps([ch_tag])) for w in work])
            if not rr_key:                          # no reranker selected: the vector rows are the whole replay
                done = len(work)
            else:
                check()
                rr = M.load_reranker(rr_key)
                try:
                    for w in work:
                        check()
                        q = w["f"]["query"]
                        rows = [row(w, names["rr_main"], rerank(idx, rr, q, w["vec_main"]), models_mrr)]
                        if ch:
                            rows.append(row(w, names["rr_ch"], rerank(idx, rr, q, w["vec_ch"]),
                                            json.dumps([ch_tag, rr_tag])))
                        write_rows(log, rows)
                        done += 1
                finally:
                    del rr
                    gc.collect()
                    M.mps_flush()
        except Stop as s:
            out("replay: stopped (%s) after %d of %d searches; finished rows are committed" % (s.why, done, len(work)))
            return s.code
        finally:
            lock.release()
        out("replay: %d searches replayed (%s skipped: %s)" % (
            done, sum(skipped.values()), ", ".join("%s %d" % kv for kv in skipped.items() if kv[1]) or "none"))
        return 0
    finally:
        log.close()
        idx.close()


def main(argv=None):
    ap = argparse.ArgumentParser(prog="hayfind replay")
    sub = ap.add_subparsers(dest="cmd")
    r = sub.add_parser("run")
    r.add_argument("--since", help="only searches on or after YYYY-MM-DD")
    r.add_argument("--deadline", help="HH:MM in the index's zone: stop cleanly then")
    r.add_argument("--all", action="store_true", help="recompute every found search, not only new or changed ones")
    r.add_argument("--wait-gpu", type=float, default=20, help="minutes to wait for the GPU lock (0 = forever)")
    r.add_argument("--limit", type=int)
    a = ap.parse_args(argv)
    if a.cmd != "run":
        ap.print_help()
        return 2
    try:
        dl = C.parse_deadline(a.deadline)
    except ValueError as e:
        print("replay: %s" % e, file=sys.stderr)
        return 2
    t0 = time.time()
    try:
        rc = run(since=a.since, deadline=dl, all_=a.all, wait_gpu=a.wait_gpu, limit=a.limit)
    except Exception as e:                                # noqa: BLE001
        C.print_error(e)                                  # without a chunk that sqlite repeats
        rc = 1
    C.log_event("replay", exit=rc, seconds=round(time.time() - t0, 1))
    return rc


if __name__ == "__main__":
    sys.exit(main())
