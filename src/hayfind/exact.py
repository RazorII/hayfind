"""exact.py: exact mode, an FTS5 phrase search with Thai bigrams. No model, no server,
no GPU lock, so it works as soon as `collect` has run, before any vector exists, and on battery.

exact_strings() finds what the model benchmark's router regex finds: quoted runs («so» too), file names, IDs that mix
letters and digits, `#N`, numbers of 6+ digits. A file name may also end as any file in readers/kinds.py does. Each
string becomes an FTS5 phrase of fts_text(string): thai_bigrams with each Thai run space-padded, as the FTS body is.
All phrases with AND first, then OR; ordered by bm25; POOL chunks, tables held to their places among them
(order.places); then common.fold_and_group.

stdlib only; runs on /usr/bin/python3 3.9.6.
"""
from __future__ import annotations

import re
import sqlite3

from hayfind import common as C
from hayfind import order
from hayfind.readers import kinds

# eval_a2.py's router: what counts as an exact string, with the endings kinds.py adds and one more pair of quotes.
_ENDINGS = ("md pdf py sh json jsonl txt plist xlsx csv docx swift log mkv mp4 html zip 7z png jpg").split()
_ENDINGS = "|".join(re.escape(e) for e in sorted(set(_ENDINGS) | set(kinds.endings()), key=lambda e: (-len(e), e)))
_QUOTED = re.compile(r'"([^"]{3,})"|“([^”]{3,})”|`([^`]{3,})`|„([^“”]{3,})[“”]|«([^«»]{3,})»')
_CLOSES = (("“", "”", "”"), ("„", "“”", " "), ("«", "»", " "))       # opens, closes, instead: “ also closes „
# Group 1 is a file's name: from a letter or digit, or right behind another name. Any other run of letters and dashes
# matches without it, so none is looked at more than once.
_FILE = re.compile(r"(?:(?<=\w)|-*(?=\w))(?:([\w\-]+\.(?:%s)\b)|[\w\-]+)|-+" % _ENDINGS, re.I)
_ID = re.compile(r"(?<![\w-])(?=[\w-]*\d)(?=[\w-]*[A-Za-z])[A-Za-z0-9][\w-]{4,}(?![\w-])|#\d+|\b\d{6,}\b")


def _pairs(q):
    """`q` as _QUOTED reads it, each mark still in its place. Of « and », the one that comes first opens a quote, the
    other closes it (»so« is German and Danish). An opening mark that nothing closes becomes another
    character: _QUOTED would look for its other half up to the end of the text, for every such mark again."""
    if 0 <= q.find("»") < q.find("«"):
        q = q.translate({0xab: "»", 0xbb: "«"})
    for opens, closes, instead in _CLOSES:
        end = max(q.rfind(c) for c in closes) + 1
        if opens in q[end:]:
            q = q[:end] + q[end:].replace(opens, instead)
    return q


def _router_strings(q):
    """eval_a2.exact_strings, in a time that grows with the text's length and no faster."""
    pairs = _pairs(q)
    found = [q[slice(*m.span(m.lastindex))] for m in _QUOTED.finditer(pairs)]
    rest = _QUOTED.sub(" ", pairs)
    found += [m.group(1) for m in _FILE.finditer(rest) if m.group(1)]
    found += [m.group(0) for m in _ID.finditer(_FILE.sub(lambda m: " " if m.group(1) else m.group(0), rest))]
    return [s.strip() for s in found if s.strip()]


def exact_strings(q):
    """The router's strings; when it finds none, the whole query is the phrase."""
    q = C.nfc(q or "")
    found = _router_strings(q)
    return found if found else ([q.strip()] if q.strip() else [])


def _forms(s):
    """The string, and what common.pdf_clean makes of it when that differs: a word pasted from a PDF keeps the space
    or the ligature that the indexed text of a PDF has lost."""
    s = C.nfc(s)
    clean = C.pdf_clean(s)
    return [s] if clean == s else [s, clean]


def _phrase(s):
    phrases = ['"%s"' % C.fts_text(f).replace('"', " ") for f in _forms(s)]
    return phrases[0] if len(phrases) == 1 else "(%s)" % " OR ".join(phrases)


def _terms_query(q):
    """eval_a2.bm25's form: every word (and Thai bigram) of the query, OR-ed. Used only when the whole query
    was the phrase and it matched nothing, so a natural question asked in exact mode (the --fallback-exact
    path while the GPU is busy) still gets the chunks that share its words, ranked by bm25."""
    forms = [[t for t in re.findall(r"\w+", C.fts_text(f).lower()) if len(t) > 1] for f in _forms(q)]
    first = set(forms[0])
    terms = forms[0] + [t for t in forms[-1] if t not in first]          # and what the cleaned query adds
    return " OR ".join('"%s"' % t.replace('"', "") for t in terms) if terms else None


def scope_sql(scope, doc_alias="d", chunk_alias="c", known=()):
    """The WHERE clauses (and their parameters) that keep a chunk inside `scope`: its document's source,
    folder tags, date range (the chunk's own date, else its document's) and the excluded sessions.
    Every document state counts (live, evicted, missing). A scope that names every installed source filters
    no source, so a reader's documents stay searchable after it is uninstalled; `known` adds the sources the
    index holds whose reader is gone, so a scope may still name one."""
    from hayfind import sources as S
    d, c = doc_alias, chunk_alias
    where, args = [], []
    have = set(S.names()) | set(known)
    sources = [s for s in (scope.sources or []) if s in have]
    if sources and not S.covers_all(sources):
        where.append("%s.source IN (%s)" % (d, ",".join("?" * len(sources))))
        args += sources
    if scope.ws:
        where.append("%s.doc_id IN (SELECT doc_id FROM doc_tags WHERE kind='ws' AND value IN (%s))"
                     % (d, ",".join("?" * len(scope.ws))))
        args += [C.nfc(t) for t in scope.ws]
    if scope.paths:                                    # --in: a files document at or below a folder, whole parts only
        ors = []
        for f in scope.paths:
            if f == C.IN_FIRST_ROOT:
                ors.append("(substr(%s.path, 1, 1) NOT IN ('', '/'))" % d)
            else:                                      # substr, not LIKE: no wildcards to escape, case as stored
                ors.append("(%s.path = ? OR substr(%s.path, 1, ?) = ?)" % (d, d))
                pre = f.rstrip("/") + "/"              # "/" (a later root that is the filesystem root) gives "/"
                args += [f, len(pre), pre]
        where.append("%s.source = 'file' AND (%s)" % (d, " OR ".join(ors)))
    if scope.since:
        where.append("COALESCE(%s.date, %s.date) >= ?" % (c, d))
        args.append(scope.since)
    if scope.until:
        where.append("COALESCE(%s.date, %s.date) <= ?" % (c, d))
        args.append(scope.until)
    for s in (scope.exclude_sessions or []):           # a uuid or its prefix, as the server's mask takes it
        if s:
            p = "convo:" + str(s).lower()
            where.append("substr(%s.doc_id, 1, ?) != ?" % d)
            args += [len(p), p]
    return where, args


def _crowded(db, chunks):
    """Whether tables hold more of these places than order.places lets them."""
    held = {}
    for part in C._batched(chunks):
        for doc, source, extra in db.execute(
                "SELECT c.doc_id, d.source, d.extra FROM chunks c JOIN documents d ON d.doc_id = c.doc_id "
                "WHERE c.chunk_id IN (%s)" % ",".join("?" * len(part)), part):
            if order.mark(source, extra) == order.TABLE:
                held[doc] = held.get(doc, 0) + 1
    return sum(held.values()) > order.OF_ALL_TABLES or max(held.values(), default=0) > order.OF_ONE_TABLE


def _match(db, match, scope, pool, off=()):
    """[(chunk_id, bm25)]: the best `pool`, best first, tables held to their places. Only when they crowd the best ones
    is everything that matches ranked, and read as far as it takes to fill the places."""
    from hayfind import sources as S
    where, args = scope_sql(scope, known=S.known(db))
    shown, more = S.visible_sql(off)                  # an app that's off: left out before the ranking, never after it
    where, args = where + shown, args + more
    sql = (" FROM fts JOIN chunks c ON c.chunk_id = fts.rowid "
           "JOIN documents d ON d.doc_id = c.doc_id WHERE fts MATCH ?"
           + "".join(" AND " + w for w in where) + " ORDER BY bm25(fts)")
    try:
        rows = db.execute("SELECT fts.rowid, bm25(fts)" + sql + " LIMIT ?", [match] + args + [pool]).fetchall()
        if not _crowded(db, [r[0] for r in rows]):
            return rows
        known = {}

        def ranked():
            for cid, bm, doc in db.execute("SELECT fts.rowid, bm25(fts), c.doc_id" + sql, [match] + args):
                if doc not in known:
                    known[doc] = order.mark(*db.execute("SELECT source, extra FROM documents WHERE doc_id=?",
                                                        (doc,)).fetchone()) == order.TABLE
                yield (cid, bm), doc, known[doc]
        return order.places(ranked(), pool)
    except sqlite3.OperationalError:            # an FTS5 syntax error (a phrase of punctuation): no hits
        return []


def exact_groups(db, query, scope, n=C.TOP_LOGGED, pool=C.POOL):
    """(groups, strings, how): fold_and_group's groups for the top `n` documents, the strings searched
    for, and how they matched ("and", "or", "terms" or "none"). bm25 is lower-is-better; a group's
    "bm25" is its best chunk's value. Nothing of an app that's off is among them, whatever the scope says
    (sources.off_sources)."""
    from hayfind import sources as S
    strings = exact_strings(query)
    if not strings:
        return [], [], "none"
    phrases = [_phrase(s) for s in strings]
    tries = [("and", " AND ".join(phrases)), ("or", " OR ".join(phrases))]
    if strings == [C.nfc(query).strip()]:
        tq = _terms_query(query)
        if tq:
            tries.append(("terms", tq))
    off = S.off_sources()
    for how, match in tries:
        rows = _match(db, match, scope, pool, off)
        if rows:
            ranked = [r[0] for r in rows]
            bm = {r[0]: r[1] for r in rows}
            groups = C.fold_and_group(db, ranked, {cid: -v for cid, v in bm.items()}, n)
            for g in groups:
                g["bm25"] = bm.get(g["best_chunk"])
            return groups, strings, how
    return [], strings, "none"


def snippet_needle(db, group, strings):
    """The first searched string that occurs in the group's best chunk (case-insensitive, NFC): as it was
    typed, or as common.pdf_clean makes it when only that occurs."""
    r = db.execute("SELECT text FROM chunks WHERE chunk_id=?", (group["best_chunk"],)).fetchone()
    text = C.nfc(r[0]).casefold() if r else ""
    for s in strings:
        for form in _forms(s):
            if form.casefold() in text:
                return form
    return None


def results(db, groups, strings, k):
    out, where = [], C.places_for(db, groups[:k])
    for i, g in enumerate(groups[:k], 1):
        g = dict(g, score_vec=None)                       # exact mode has no vector score
        needle = snippet_needle(db, g, strings)
        res = C.result_for(db, g, i, snippet_from=needle, where=where)
        res["score_bm25"] = None if g.get("bm25") is None else round(float(g["bm25"]), 4)
        res["matched"] = needle
        out.append(res)
    return out


def exact_search(db, query, scope, k=8):
    """The result dicts for an exact search, best first, at most k."""
    groups, strings, _ = exact_groups(db, query, scope, n=max(k, 1))
    return results(db, groups, strings, k)
