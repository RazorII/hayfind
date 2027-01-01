"""convo.py: the Claude Code conversations reader.

Every folder under PROJECTS except SKIP_PROJECTS, top-level <uuid>.jsonl only (subagent transcripts live
deeper and stay out, as in corpus.py). One chunk per exchange: the owner's message (capped at 6,000
characters, labelled with the profile's readers.convo.owner_label) plus Claude's written replies up to the
next message, parsed with corpus.py's prose() verbatim, cut into 3,000/300 windows that each repeat the
`Session: <title> · <date>` header. SKIP_PROJECTS comes from readers.convo.skip_projects.

The same pass records, for the links and pages steps:
  links          pasted  = URLs in the owner's typed text (after prose() filtering)
                 cited   = URLs in Claude's written text
                 fetched = a WebFetch tool_use's `url`, and URLs in Bash tool_use commands that run a
                           fetch tool the profile names (readers.convo.fetch_tools; none by default)
                 URLs that appear only in tool output, other tools' inputs, harness blocks or sidechains
                 are never recorded: nobody read those pages.
  session_files  file_path of Read (read), Edit/MultiEdit/NotebookEdit (edit) and Write (write) tool_use
                 blocks, NFC, root-relative when inside the files root. Refused paths are not recorded.

stdlib only; runs on /usr/bin/python3 3.9. Opens files only through guard.
"""
from __future__ import annotations

import json
import os
import re

from hayfind import common as C
from hayfind import cuts
from hayfind import guard as G


# A URL runs to whitespace, a quote or an angle bracket; normalize_url strips trailing markdown
# punctuation and unbalanced brackets. CJK punctuation right after a URL isn't part of it.
URL_RE = re.compile(r"https?://[^\s<>\"'`「」『』（）【】，。、]+", re.I)


def _fetch_tools(v):
    """readers.convo.fetch_tools: a Bash command a session ran with one of these (a regular expression, or a list
    of them) fetched every URL on its command line. Unset: no command counts, only WebFetch."""
    if v is None or v == "" or v == []:
        return re.compile(r"(?!)")                       # matches nothing
    if isinstance(v, str):
        v = [v]
    if not isinstance(v, list) or not all(isinstance(x, str) and x for x in v):
        raise SystemExit("hayfind: the profile can't be used: readers.convo.fetch_tools must be a regular "
                         "expression or a list of them")
    try:
        return re.compile("|".join(v) if len(v) == 1 else "|".join("(?:%s)" % x for x in v))
    except re.error as e:
        raise SystemExit("hayfind: the profile can't be used: readers.convo.fetch_tools: %s" % e)


def _owner_label(v):
    """readers.convo.owner_label: how a chunk names the person at the keyboard (`<label>: …`). Default User."""
    if v is None:
        return "User"
    if not isinstance(v, str) or not v.strip() or v != v.strip() or any(c in v for c in ":\n\r") \
            or v == "Claude":
        raise SystemExit("hayfind: the profile can't be used: readers.convo.owner_label must be a one-line name "
                         "without a colon, and not Claude")
    return v


FETCH_TOOLS = _fetch_tools(C.reader_setting("convo", "fetch_tools"))
OWNER_LABEL = _owner_label(C.reader_setting("convo", "owner_label"))

FILE_OPS = {"Read": "read", "Edit": "edit", "MultiEdit": "edit", "NotebookEdit": "edit", "Write": "write"}
# Only these records are ever parsed; everything else (api-request blobs, attachments, snapshots) is skipped
# on a byte test, as corpus.py does.
_MARKERS = (b'"type":"user"', b'"type":"assistant"', b'"type":"custom-title"', b'"type":"ai-title"',
            b'"type": "user"', b'"type": "assistant"', b'"type": "custom-title"', b'"type": "ai-title"')


def prose(rec):
    """corpus.prose, verbatim: (role, text) pairs, what the owner (OWNER_LABEL) typed and what Claude wrote,
    nothing else."""
    t = rec.get("type")
    if t not in ("user", "assistant") or rec.get("isSidechain"):
        return []
    content = (rec.get("message") or {}).get("content")
    parts = [content] if isinstance(content, str) else [
        b.get("text", "") for b in (content or []) if isinstance(b, dict) and b.get("type") == "text"]
    out = []
    for p in parts:
        s = p.strip()
        if not s:
            continue
        if t == "user" and s.startswith("<") and re.match(r"<[a-z][\w-]*[ >]", s):
            m = re.match(r'<scheduled-task name="([^"]+)"', s)
            if m:                                       # a scheduled run: its report is content too
                out.append((OWNER_LABEL, f"[scheduled task: {m.group(1)}]"))
            continue                                    # <system-reminder>, <task-notification>, …
        out.append((OWNER_LABEL if t == "user" else "Claude", s))
    return out


def urls_in(text):
    return URL_RE.findall(text or "")


def _iso(ts):
    d = C.parse_ts(ts)
    return d.isoformat(timespec="seconds") if d else None


class _Session:
    """What one pass over a transcript collects."""

    def __init__(self):
        self.custom = self.ai = self.cwd = None
        self.exchanges, self.cur = [], None
        self.links = {}                              # (url_norm, kind) → earliest ts
        self.files = {}                              # (path, op) → [earliest ts, n]

    def link(self, url, kind, ts):
        u = C.normalize_url(url)
        if not u:
            return
        k = (u, kind)
        if k not in self.links or (ts and (self.links[k] is None or ts < self.links[k])):
            self.links[k] = ts or self.links.get(k)

    def file(self, path, op, ts):
        p = _file_path(path, self.cwd)
        if p is None:
            return
        k = (p, op)
        if k in self.files:
            self.files[k][1] += 1
            if ts and (self.files[k][0] is None or ts < self.files[k][0]):
                self.files[k][0] = ts
        else:
            self.files[k] = [ts, 1]


def _file_path(path, cwd):
    """NFC, absolute, relative to the files root when inside it; None when refused. The refusal is by name
    only (guard.refuse with is_dir given): a transcript's path is never stat'ed, so recording it can't
    touch another app's container or raise a privacy prompt."""
    if not isinstance(path, str) or not path.strip():
        return None
    p = C.nfc(path.strip())
    if p.startswith("~"):
        p = C.nfc(os.path.expanduser(p))
    if not p.startswith("/"):
        if not cwd:
            return None
        p = os.path.join(C.nfc(cwd), p)
    p = os.path.normpath(p)
    if G.refuse(p, is_dir=False):
        return None
    base = C.nfc(str(C.FIRST_ROOT)).rstrip("/")
    if p.startswith(base + "/"):
        return p[len(base) + 1:]
    return p


def parse(fh):
    """One pass over a transcript's lines → _Session."""
    s = _Session()
    for line in fh:
        if not any(m in line for m in _MARKERS):
            continue
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if not isinstance(rec, dict):
            continue
        t = rec.get("type")
        if t == "custom-title":
            s.custom = rec.get("customTitle") or s.custom
            continue
        if t == "ai-title":
            s.ai = rec.get("aiTitle") or s.ai
            continue
        if t not in ("user", "assistant") or rec.get("isSidechain"):
            continue
        ts = rec.get("timestamp") or ""
        if s.cwd is None and isinstance(rec.get("cwd"), str) and rec.get("cwd"):
            s.cwd = rec["cwd"]
        try:
            pairs = prose(rec)
        except (AttributeError, TypeError):             # a malformed record: skipped, never fatal
            pairs = []
        for role, text in pairs:
            if role == OWNER_LABEL:
                s.cur = {"ts": ts, "owner": cuts.text(text, C.MSG_CAP), "claude": []}
                s.exchanges.append(s.cur)
                kind = "pasted"
            else:
                if s.cur is not None:
                    s.cur["claude"].append(text)
                kind = "cited"
            for u in urls_in(text):
                s.link(u, kind, _iso(ts))
        if t == "assistant":
            _tool_uses(rec, _iso(ts), s)
    return s


def _tool_uses(rec, ts, s):
    msg = rec.get("message")
    content = msg.get("content") if isinstance(msg, dict) else None
    if not isinstance(content, list):
        return
    for b in content:
        if not isinstance(b, dict) or b.get("type") != "tool_use":
            continue
        name, inp = b.get("name"), b.get("input")
        if not isinstance(inp, dict):
            continue
        if name == "WebFetch":
            if isinstance(inp.get("url"), str):
                s.link(inp["url"], "fetched", ts)
        elif name == "Bash":
            cmd = inp.get("command")
            if isinstance(cmd, str) and FETCH_TOOLS.search(cmd):
                for u in urls_in(cmd):
                    s.link(u, "fetched", ts)
        elif name in FILE_OPS:
            s.file(inp.get("file_path") or inp.get("notebook_path"), FILE_OPS[name], ts)


def build_doc(rel, s, st):
    """A Doc from a parsed session, or None when it holds no exchange (corpus.py drops those too)."""
    if not s.exchanges:
        return None
    sid = C.nfc(os.path.splitext(os.path.basename(rel))[0])
    if s.custom:
        title, title_source = C.nfc(s.custom), "customTitle"
    elif s.ai:
        title, title_source = C.nfc(s.ai), "aiTitle"
    else:
        title, title_source = "", "none"
    chunks, bodies, seq = [], [], 0
    for ex in s.exchanges:
        date = C.zone_date(ex["ts"]) or ""
        header = f"Session: {title or '(untitled)'} · {date}"
        body = f"{OWNER_LABEL}: {ex['owner']}\nClaude: " + "\n".join(ex["claude"])
        bodies.append(body)
        ts = _iso(ex["ts"])
        for piece in C.windows(body):
            chunks.append(C.ChunkIn(seq, f"{header}\n{piece}", date or None, ts))
            seq += 1
    first, last = s.exchanges[0]["ts"], s.exchanges[-1]["ts"]
    born = _iso(first) or _iso(min(getattr(st, "st_birthtime", st.st_mtime), st.st_mtime))
    files = []
    for (p, op), (ts, n) in sorted(s.files.items()):
        files.append(C.FileRef(p, op, ts, n))         # n → session_files.n
    links = [C.Link(u, kind, ts) for (u, kind), ts in sorted(s.links.items())]
    ws = set()
    for f in files:
        if not f.path.startswith("/"):
            ws.update(C.ws_tags_for(f.path))
    extra = {"project": C.nfc(rel.split("/", 1)[0]), "title_source": title_source}
    if s.cwd:
        cwd = C.nfc(os.path.normpath(s.cwd))
        extra["cwd"] = cwd
        base = C.nfc(str(C.FIRST_ROOT)).rstrip("/")
        if cwd.startswith(base + "/"):
            ws.update(C.ws_tags_for(cwd[len(base) + 1:]))
    return C.Doc(doc_id="convo:" + sid, source="convo", title=title, date=C.zone_date(first),
                 date_last=C.zone_date(last), path=rel, content_hash=C.sha256_text("\n\n".join(bodies)),
                 source_key="%d:%d" % (st.st_mtime_ns, st.st_size), chunks=chunks,
                 ws=sorted(ws), extra=extra, links=links, files=files, born=born)


def _sessions(ctx):
    """(rel, path, stat) for every top-level transcript, through guard.walk."""
    root = str(C.PROJECTS)
    for p, st in G.walk(root, ctx, skip_dirs=C.SKIP_PROJECTS, max_depth=2,
                        want=lambda n: n.endswith(".jsonl")):
        rel = C.nfc(os.path.relpath(p, root))
        if rel.count("/") != 1:                          # a transcript sits in a project folder, nowhere else
            continue
        yield rel, p, st


def scan(ctx):
    items = list(_sessions(ctx))
    if ctx.limit:
        items.sort(key=lambda x: x[2].st_mtime_ns, reverse=True)   # a sample: the newest sessions
    made, ids = 0, set()
    for rel, p, st in items:
        if C.deadline_passed(ctx.deadline):
            return
        if ctx.limit and made >= ctx.limit:
            return
        sid = C.nfc(os.path.splitext(os.path.basename(rel))[0])
        doc_id = "convo:" + sid
        if doc_id in ids:                                # the same uuid in two project folders: first wins
            C.log_event("duplicate-session", path=rel)
            continue
        ids.add(doc_id)
        key = "%d:%d" % (st.st_mtime_ns, st.st_size)
        if C.is_dataless(st):
            yield C.EvictedDoc(doc_id, rel)
            continue
        if not ctx.full and ctx.known.get(doc_id) == key:
            yield C.Seen(doc_id)
            continue
        try:
            with G.safe_open(p, "rb", out=G.rules_of(ctx)) as fh:
                s = parse(fh)
        except G.Evicted:
            yield C.EvictedDoc(doc_id, rel)
            continue
        except G.Refused as e:
            ctx.stats["refused"] += 1
            C.log_event("refused", path=rel, reason=e.reason)
            continue
        except OSError as e:                             # an unreadable transcript is kept, never dropped
            ctx.stats["errors"] += 1
            C.log_event("read-error", source="convo", path=rel, errno=e.errno, error=C.file_error(e))
            if doc_id in ctx.known:
                yield C.Seen(doc_id)
            continue
        doc = build_doc(rel, s, st)
        if doc is None:
            continue
        made += 1
        yield doc


# ------------------------------------------------------------------ the reader's spec

def probe(source, fresh=False, stats=None):
    """The access check's one real read: the newest top-level transcript."""
    from hayfind import collect
    return collect._probe_convo()


def result(doc_id, extra, db):
    """A result's session object: the session id comes from the document id."""
    sid = doc_id.split(":", 1)[1]
    return {"id": sid, "short": sid[:8], "project": extra.get("project")}


from hayfind.registry import ReaderSpec  # noqa: E402

READER = ReaderSpec(
    name="convo", scan=scan, aliases=("conversation", "conversations", "chat", "chats"), label="Session",
    header_prefix="Session: ", extra_keys=("project", "cwd", "title_source"), result_field="session", order=0,
    probe=probe, named_places=(str(C.PROJECTS),), result=result, on_gone="missing")
