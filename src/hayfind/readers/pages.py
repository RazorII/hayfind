"""pages.py: the reader for linked pages.

Where: the `pages` rows with status 'ok' and their snapshots in ~/.hayfind/pages/snap/ (fetch
fetched them; this reader never touches the network).

Chunks: heading sections of the whole page (the model benchmark capped pages at 4 sections; this indexes them all),
in 3,000/300 windows, YAML front matter stripped, `## Structured data` kept, each starting with the header
`Page: <title> · <url> › <heading>` (the benchmark's page reader's shape).

Doc: page:<url_norm>; path = the URL; date = the day it was first linked (the index's zone); born = the timestamp of the
first exchange that linked it; date_last = the snapshot's fetch day; extra = {url, fetched_at, origin,
wayback_ts, snapshot}. Tags: `session` = every session that linked it, `ws` = the union of those sessions'
folder tags.

Incremental key: "<snapshot>:<mtime_ns>:<hash of the sorted sessions and ws tags>", so a new session that
links an old page, or a new snapshot from `refetch`, updates the document; unchanged text keeps its vectors.

stdlib only; runs on /usr/bin/python3 3.9. Opens snapshots only through guard.
"""
from __future__ import annotations

import json
import os
import re

from hayfind import common as C
from hayfind import cuts
from hayfind import guard as G
from hayfind.readers.files import heading_gaps

MAX_BYTES = 8 * 1024 * 1024                 # a page fetcher's longest pages (RFC 9110) are ~0.5 MB
_SNAP_NAME = re.compile(r"[A-Za-z0-9._-]+\.md")
_FM = re.compile(r"\A---\n(.*?)\n---\n", re.S)


def front_matter(text):
    """(fields, body): a page fetcher writes `key: <JSON scalar>` lines between --- markers."""
    m = _FM.match(text)
    if not m:
        return {}, text
    meta = {}
    for line in m.group(1).split("\n"):
        k, sep, v = line.partition(": ")
        if not sep:
            continue
        v = v.strip()
        if v[:1] in ('"', "["):
            try:
                v = json.loads(v)
            except (ValueError, RecursionError):
                pass
        meta[k.strip()] = v
    return meta, text[m.end():]


def page_chunks(title, url, body, date):
    """Every heading section of the page in windows, each with the page header."""
    header = "Page: %s · %s" % (title, url)
    out = []
    for section, block in C.heading_chunks(body):
        h = header + (" › " + section if section else "")
        for piece in C.windows(block):
            out.append(C.ChunkIn(len(out), h + "\n" + piece, date))
    if not out:                                  # nothing over 40 characters: still findable by its title
        out.append(C.ChunkIn(0, header, date))
    return out


def _links(db):
    """url_norm → {session_id: earliest first_ts}."""
    out = {}
    for u, sid, ts in db.execute("SELECT url_norm, session_id, MIN(first_ts) FROM links GROUP BY url_norm, session_id"):
        out.setdefault(C.nfc(u), {})[sid] = ts
    return out


def _session_ws(db):
    out = {}
    for doc_id, value in db.execute("SELECT doc_id, value FROM doc_tags WHERE kind='ws' AND doc_id LIKE 'convo:%'"):
        out.setdefault(doc_id[len("convo:"):], set()).add(C.nfc(value))
    return out


def _earliest(*stamps):
    best = None
    for s in stamps:
        d = C.parse_ts(s)
        if d and (best is None or d < best):
            best = d
    return best.isoformat(timespec="seconds") if best else None


def scan(ctx):
    """Doc | Seen | EvictedDoc for every ok page. Uses ctx.db when the collector passes
    one, else its own read-only connection."""
    db = getattr(ctx, "db", None)
    own = db is None
    if own:
        try:
            db = C.open_index(readonly=True)
        except FileNotFoundError:
            return
    try:
        for item in _scan(db, ctx):
            yield item
    finally:
        if own:
            db.close()


def _scan(db, ctx):
    rows = db.execute("SELECT url_norm, url, snapshot, fetched_at, origin, wayback_ts, first_linked FROM pages"
                      " WHERE status='ok' AND snapshot IS NOT NULL ORDER BY url_norm").fetchall()
    if not rows:
        return
    links, ws_of = _links(db), _session_ws(db)
    made = 0
    for row in rows:
        if C.deadline_passed(ctx.deadline):
            return
        if ctx.limit and made >= ctx.limit:
            return
        try:
            item = _one(ctx, row, links, ws_of)
        except Exception as e:                   # noqa: BLE001: a site wrote the text; the other pages are read
            ctx.stats["errors"] += 1
            C.log_event("read-error", source="page", path=str(row[2]), error=type(e).__name__)
            doc_id = "page:" + C.nfc(row[0])
            item = C.Seen(doc_id) if doc_id in ctx.known else None
        if item is None:
            continue
        if isinstance(item, C.Doc):
            made += 1
        yield item


def _one(ctx, row, links, ws_of):
    url_norm, url, snap, fetched_at, origin, wayback_ts, first_linked = row
    url_norm, url = C.nfc(url_norm), C.nfc(url or url_norm)
    doc_id = "page:" + url_norm
    if not _SNAP_NAME.fullmatch(snap or ""):
        ctx.stats["errors"] += 1
        C.log_event("read-error", source="page", path=str(snap), error="not a snapshot name")
        return C.Seen(doc_id) if doc_id in ctx.known else None
    by_session = links.get(url_norm, {})
    sessions = sorted(by_session)
    ws = sorted(set().union(*[ws_of.get(s, set()) for s in sessions])) if sessions else []
    born = _earliest(first_linked, *by_session.values())
    tags = C.sha256_text(json.dumps({"sessions": sessions, "ws": ws}, ensure_ascii=False, sort_keys=True))[:16]
    path = C.P.snap / snap
    try:
        with G.safe_open(path, "rb") as fh:
            st = os.fstat(fh.fileno())
            key = "%s:%d:%s" % (snap, st.st_mtime_ns, tags)
            if not ctx.full and ctx.known.get(doc_id) == key:
                return C.Seen(doc_id)
            data = fh.read(MAX_BYTES)
    except G.Evicted:
        ctx.stats["evicted_skipped"] += 1
        return C.EvictedDoc(doc_id, url)
    except G.Refused as e:
        ctx.stats["refused"] += 1
        C.log_event("refused", path=str(path), reason=e.reason)
        return None
    except OSError as e:                         # a snapshot gone missing: keep what the index holds
        ctx.stats["errors"] += 1
        C.log_event("read-error", source="page", path=snap, errno=e.errno, error=C.file_error(e))
        return C.Seen(doc_id) if doc_id in ctx.known else None
    text = C.nfc(data.decode("utf-8", "replace").replace("\r\n", "\n"))
    meta, body = front_matter(text)
    body = body.strip()
    title = cuts.text(" ".join(str(meta.get("title") or "").split()), 150) or url
    date = C.zone_date(born)
    fetched = C.parse_ts(fetched_at)
    extra = {k: v for k, v in (("url", url), ("fetched_at", fetched.isoformat(timespec="seconds") if fetched
                                                              else fetched_at),
                               ("origin", origin), ("wayback_ts", wayback_ts), ("snapshot", snap)) if v}
    return C.Doc(doc_id=doc_id, source="page", title=C.nfc(title), date=date,
                 date_last=C.zone_date(fetched_at) or date, path=url, content_hash=C.sha256_text(body),
                 source_key=key, chunks=page_chunks(C.nfc(title), url, body, date), ws=ws, sessions=sessions,
                 extra=extra, born=born or (fetched.isoformat(timespec="seconds") if fetched else C.now_iso()),
                 gaps=heading_gaps(body))


# ------------------------------------------------------------------ the reader's spec

def result(doc_id, extra, db):
    """A result's page object: the URL (else the document's path) and the sessions that linked the page: none
    while conversations are off."""
    from hayfind import sources as S
    row = db.execute("SELECT path FROM documents WHERE doc_id=?", (doc_id,)).fetchone()
    sessions = [r[0] for r in db.execute(
        "SELECT value FROM doc_tags WHERE doc_id=? AND kind='session' ORDER BY value", (doc_id,))]
    if sessions and "convo" in S.off_sources():
        sessions = []
    return {"url": extra.get("url") or (row[0] if row else None), "snapshot": extra.get("snapshot"),
            "fetched_at": extra.get("fetched_at"), "origin": extra.get("origin"), "sessions": sessions}


from hayfind.registry import ReaderSpec  # noqa: E402

READER = ReaderSpec(
    name="page", scan=scan, aliases=("pages",), label="Page", header_prefix="Page: ",
    extra_keys=("url", "fetched_at", "origin", "wayback_ts", "snapshot"), result_field="page", grouped=True,
    order=90, after=("convo",), named_places=(str(C.P.pages),), result=result)
