"""cmd_forget.py: `forget`, which removes one document from the index for good, through the server.

    forget DOC [--json]

DOC is a doc id, or anything `show` takes (a path, a URL, a session or its prefix). The server removes the
document (its chunks with their full-text rows, its tags) and records it in the index's `forgotten` table, so
collect skips it from then on: by its path for a file, a page or a conversation, else by its doc id (a document
that shares its path with others, whose other documents are still collected; a note; a reminder; a plug-in
reader's document). A forgotten page is never fetched
again, and its snapshots are removed. Only the index's owner may forget; anyone else is refused. Nothing is
forgotten while a collect runs, or a page while a page fetch runs (either would store it again): try again once
it has ended.

Exit codes: 0 forgotten · 1 no document matches · 3 no index · 4 server failed · 5 refused (not the owner, or a
collect or page fetch is running).
stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import json
import sys

from hayfind import common as C
from hayfind.cli import EXIT_OK, EXIT_NONE, EXIT_NO_INDEX, EXIT_SERVER, EXIT_REFUSED, EXIT_USAGE, die, json_text
from hayfind.cli import term_text


def cmd_forget(a):
    if not C.P.index_db.exists():
        return die(EXIT_NO_INDEX, "no index at %s (run collect first)" % C.P.index_db)
    from hayfind import client
    try:
        resp = client.request("forget", doc_id=a.doc)
    except client.ServerError as e:
        return die(EXIT_SERVER, str(e))
    for text in resp.get("said") or ():                  # of a folder's move that this has ended (moving.py)
        print(term_text(text), file=sys.stderr)
    if not resp.get("ok"):
        why = resp.get("error") or "the server refused"
        code = {"forbidden": EXIT_REFUSED, "busy": EXIT_REFUSED, "bad-request": EXIT_USAGE}.get(why, EXIT_SERVER)
        detail = resp.get("detail")
        return die(code, "%s: %s" % (why, detail) if detail else why)
    if resp.get("doc_id") is None:
        return die(EXIT_NONE, "no document matches %r" % a.doc)
    out = {k: resp.get(k) for k in ("doc_id", "source", "path", "skipped_by", "chunks_deleted")}
    if "snapshots_deleted" in resp:                      # a page
        out["snapshots_deleted"] = resp["snapshots_deleted"]
    if a.json:
        print(json_text(json.dumps(out, ensure_ascii=False)))
    else:
        snaps = out.get("snapshots_deleted")
        print(term_text("forgot %s (%d chunk%s%s); collect skips it by its %s from now on"
                        % (out["doc_id"], out["chunks_deleted"] or 0, "" if out["chunks_deleted"] == 1 else "s",
                           "" if snaps is None else ", %d snapshot%s" % (snaps, "" if snaps == 1 else "s"),
                           "path" if out["skipped_by"] == "path" else "doc id")))
    return EXIT_OK


def register(sub):
    s = sub.add_parser("forget", description="Remove one document from the index for good; collect skips it "
                                             "from then on.")
    s.add_argument("doc", help="a doc id, or anything show takes")
    s.add_argument("--json", action="store_true")
    return {"forget": cmd_forget}
