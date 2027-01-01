"""results.py: ranked chunks folded into documents and groups, and the result dict (split from
common.py). stdlib only.
"""
from __future__ import annotations

import json

from hayfind import file_links as FL
from hayfind import members
from hayfind import places
from hayfind import sources as S


def _is_archive(path):
    return any(part.lower().startswith("_archive") for part in (path or "").split("/"))


def fold_and_group(db, ranked_chunk_ids, scores, k):
    """Ranked chunks → documents (best chunk each) → groups. Only documents of a grouped source (file, page;
    sources.grouped()) group, by content_hash and only with documents of the same source that are themselves in the ranked
    list (so a scope that excluded a copy never brings it back). Every document of any other source (a
    convo, a note, a reminder, a plug-in reader's document) stays its own hit, so two recurring reminders or two
    notes with the same text are two results.
    A group's representative: a file on the disk before one in an archive, then a path outside _archive*/_archived, then
    the newest date_last, then the shortest path. Returns [{"rep", "docs", "best_chunk", "score"}] in rank order, at
    most k."""
    ids = [int(c) for c in ranked_chunk_ids]
    doc_of = {}
    for part in _batched(set(ids)):
        q = "SELECT chunk_id, doc_id FROM chunks WHERE chunk_id IN (%s)" % ",".join("?" * len(part))
        doc_of.update(db.execute(q, part).fetchall())
    order, best = [], {}
    for cid in ids:
        d = doc_of.get(cid)
        if d is None or d in best:
            continue
        best[d] = cid
        order.append(d)
    info = {}
    for part in _batched(order):
        q = ("SELECT doc_id, source, content_hash, path, date_last FROM documents WHERE doc_id IN (%s)"
             % ",".join("?" * len(part)))
        for d, src, h, path, last in db.execute(q, part):
            info[d] = (src, h, path or "", last or "")
    groups, by_hash = [], {}
    grouped = S.grouped()
    for d in order:
        if d not in info:
            continue
        src, h, path, last = info[d]
        if src in grouped:
            g = by_hash.get((src, h))
            if g is not None:
                g["docs"].append(d)
                continue
        g = {"docs": [d], "best_chunk": best[d], "score": _f(scores.get(best[d]))}
        if src in grouped:
            by_hash[(src, h)] = g
        groups.append(g)
    out = []
    for g in groups[:k]:
        docs = sorted(g["docs"], key=lambda d: (len(info[d][2]), info[d][2], d))
        docs.sort(key=lambda d: info[d][3], reverse=True)          # newest date_last first (stable)
        docs.sort(key=lambda d: _is_archive(info[d][2]))           # outside _archive* first (stable)
        docs.sort(key=members.is_member)                           # whatever the dates: a link opens it itself (stable)
        out.append({"rep": docs[0], "docs": docs, "best_chunk": g["best_chunk"], "score": g["score"]})
    return out


def _f(x):
    try:
        return None if x is None else float(x)
    except (TypeError, ValueError):
        return None


def _snippet(text, needle=None, width=300):
    lines = (text or "").split("\n")
    body_lines = lines[1:] if len(lines) > 1 and lines[0].startswith(S.header_prefixes()) else lines
    if needle:
        n = nfc(needle).casefold()
        for ln in body_lines:
            i = nfc(ln).casefold().find(n)
            if i >= 0:
                start = max(0, i - width // 3)
                piece = ln[start:start + width].strip()
                return ("…" if start else "") + piece + ("…" if start + width < len(ln) else "")
    flat = " ".join(" ".join(body_lines).split()) or " ".join(" ".join(lines).split())
    if len(flat) <= width:
        return flat
    cut = flat[:width].rsplit(" ", 1)[0] or flat[:width]
    return cut + " …"


def places_for(db, groups):
    """Where the best chunks of these groups are: one look for a whole list of results (result_for's `where`)."""
    return places.of(db, [g.get("best_chunk") for g in groups])


def result_for(db, group, rank, snippet_from=None, where=None):
    """The result dict for one group. score_vec is group["score_vec"] or group["score"], score_rr
    is group["score_rr"] (the server adds it in full mode). snippet_from (exact mode) picks the line that
    holds that string instead of the chunk's opening. `flags` are the document's quality flags (doc_flags); where the
    file is and the links to it are file_links.fields', for the document `path` names; `mentions` holds the first files
    it mentions (mentions.of); `place` says where in the file the chunk is (places.field), for an exact search the page
    the string stands on; `inside` is the name of a file in an archive there, whose path is the archive's. `where`:
    places.of() for all the results of a search, looked up here when there is none.
    Every installed reader's result_field is a key (None but for the document's own reader, whose object its
    spec builds: source_object); a document whose reader is no longer installed carries no source object."""
    rep = group["rep"]
    row = db.execute("SELECT doc_id, source, title, date, path, state, extra FROM documents WHERE doc_id=?",
                     (rep,)).fetchone()
    if row is None:
        raise KeyError("no document %s" % rep)
    doc_id, source, title, date, path, state, extra_s = row
    try:
        extra = json.loads(extra_s or "{}")
    except ValueError:
        extra = {}
    ch = db.execute("SELECT seq, date, text FROM chunks WHERE chunk_id=?", (group.get("best_chunk"),)).fetchone()
    docs = group.get("docs") or [rep]
    paths = dict(db.execute("SELECT doc_id, path FROM documents WHERE doc_id IN (%s)" % ",".join("?" * len(docs)),
                            docs).fetchall())
    res = {
        "rank": rank, "doc_id": doc_id, "source": source, "title": title, "date": date, "path": path,
        "locations": [members.shown(d, paths[d]) for d in docs if paths.get(d)],
        "snippet": _snippet(ch[2], snippet_from) if ch else "",
        "chunk_seq": ch[0] if ch else None, "chunk_date": ch[1] if ch else None,
        "score_vec": _round(group.get("score_vec", group.get("score"))),
        "score_rr": _round(group.get("score_rr")),
        "state": state, "flags": doc_flags(extra),
    }
    res.update(FL.fields(db, doc_id, source, path, state))
    from hayfind import mentions                         # late: it loads common, which loads a reader that needs this
    res["mentions"] = mentions.of(db, doc_id, source, path)
    where = places_for(db, [group]) if where is None else where
    place = where.get(group.get("best_chunk")) if ch else None
    res["place"] = places.field(places.on_page(place, ch[2], snippet_from) if place else None)
    res["inside"] = members.inner(doc_id) or None
    for f in S.result_fields():
        res[f] = None
    field, obj = source_object(db, doc_id, source, extra)
    if field:
        res[field] = obj
    return res


def source_object(db, doc_id, source, extra):
    """(result_field, source object) for one document: its reader's spec builds the object from the extra keys
    the spec declares, with its `result` when it has one, else as a copy of its result_from_extra keys.
    (None, None) when no installed reader serves the source or its reader has no result_field."""
    spec = S.spec(source)
    if spec is None or not spec.result_field:
        return None, None
    extra = {k: v for k, v in extra.items() if k in spec.extra_keys} if isinstance(extra, dict) else {}
    if spec.result is not None:
        return spec.result_field, spec.result(doc_id, extra, db)
    return spec.result_field, {k: extra.get(k) for k in spec.result_from_extra}


def doc_flags(extra):
    """A document's quality flags: the text record's quality.flags (docs/contracts.md 1.1), as its reader keeps
    them in the document's extra, each once and in their order. [] until a producer fills them."""
    q = extra.get("quality") if isinstance(extra, dict) else None
    flags = q.get("flags") if isinstance(q, dict) else None
    out = []
    for f in flags if isinstance(flags, list) else ():
        if isinstance(f, str) and f and f not in out:
            out.append(f)
    return out


def _round(x):
    x = _f(x)
    return None if x is None else round(x, 4)

# Names this module reads from common.py. Here, not at the top: common re-exports this module's
# names at its end, so both import orders work.
from hayfind.common import nfc, _batched  # noqa: E402
