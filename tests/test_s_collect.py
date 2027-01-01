"""test_s_collect.py: the collector's unit tests: NFC, dataless and unlisted folders, the delete guards, the
joined-orders rule, plus every reader on small invented fixtures (two sessions, md/txt/html/docx/rtf/pdf/eml
files, purchase CSVs and ledger tables for a purchase reader plug-in, a NoteStore-shaped sqlite with a gzipped
protobuf body, a Reminders-shaped store).

    scripts/run-tests.sh test_s_collect

No real state, no network, no model: every path points into a temp tree under /tmp/ls-b-*, set before common is
imported unless the runner gave one already, and each test patches common's paths into its own tree. gitleaks,
textutil and pdftotext really run, on invented text. Every fixture here is made up, the people and places too.
"""
from __future__ import annotations

import collections
import contextlib
import errno
import gzip
import io
import json
import os
import random
import re
import shutil
import sqlite3
import string
import subprocess
import sys
import tempfile
import time
import types
import unicodedata
import unittest
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from _harness import (BENCH_DIR, HERE, PKG, SWEEP_DIR, patch_first_root, require_temp_home, stub_module,  # noqa: E402
                      temp_tree, zone, zoned)
if SWEEP_DIR.is_dir() and str(SWEEP_DIR) not in sys.path:
    sys.path.insert(1, str(SWEEP_DIR))                   # the guard's outside lists, when the runner names them

from _harness import LEGACY_STATE  # noqa: E402  (the old engine's state folder, never spelled here)
_REAL_STATE = os.path.realpath(os.path.expanduser("~/" + os.path.basename(LEGACY_STATE)))
_T = temp_tree("ls-b-")          # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
os.environ.pop("HAYFIND_APPLE_RAW", None)
if os.path.realpath(os.environ["HAYFIND_HOME"]) == _REAL_STATE:
    raise SystemExit("test_s_collect refuses to run against the real %s (the old engine's state folder)" % _REAL_STATE)
require_temp_home("test_s_collect")
import _owner                                            # noqa: E402
from _legacy_zone import in_zone                         # noqa: E402
_owner.use_owner_plugins()                               # the purchase rows reader is the owner's plug-in

from hayfind import common as C            # noqa: E402
from hayfind import guard as G             # noqa: E402
from hayfind import redact as X           # noqa: E402
from hayfind import collect as L           # noqa: E402
from hayfind.readers import apple as apple_reader                 # noqa: E402
from hayfind.readers import convo as convo_reader                 # noqa: E402
from hayfind.readers import files as files_reader                 # noqa: E402
import _reader_process as RP                                      # noqa: E402
rows_reader = _owner.plugin("purchase_rows") if _owner.HAVE else None   # the owner's purchase rows reader
OWNER = convo_reader.OWNER_LABEL                            # how a chunk names the person at the keyboard


def invented_token(n, seed=2026):
    """n characters from a fixed seed, the same on every run: a capital, a small letter and a digit in turn, never
    l or L, so the value can't hold a word gitleaks' global allowlist lets through."""
    rng = random.Random(seed)
    pools = ("ABCDEFGHIJKMNOPQRSTUVWXYZ", "abcdefghijkmnopqrstuvwxyz", string.digits)
    return "".join(rng.choice(pools[i % 3]) for i in range(n))


NFD = lambda s: unicodedata.normalize("NFD", s)          # noqa: E731
NFC = lambda s: unicodedata.normalize("NFC", s)          # noqa: E731
MUSIC = "Music 🎵"
HOME_WS = "Garden 🌱"
SHOP_WS = "Garden 🌱/Seeds 🌰"
PROJ = "-Users-tester-Documents-Files"
PROJ2 = "-Users-tester"
SID1 = "11111111-aaaa-48fd-8259-cff8cfb74f00"
# An invented URL credential, made at run time so that no literal in the file holds a token-shaped value.
FAKE_URL_TOKEN = invented_token(20)
SID2 = "22222222-aaaa-4a1c-868d-b10f2f2678dc"
APPLE_EPOCH = datetime(2001, 1, 1, tzinfo=timezone.utc)
STORE1 = "Data-ABCDEF12-3456-496B-A7E4-D5E91144D4CE.sqlite"
STORE2 = "Data-00000000-1111-4222-8333-444455556666.sqlite"
# A fetch tool the sessions run: the profile's readers.convo.fetch_tools decides what counts, so each Tree sets
# its own, and the fixtures don't depend on the profile the runner gave.
FETCH_TOOL = "fetchpage.py"
FETCH_TOOLS = re.compile(r"fetchpage\.py")


def apple(y, m, d, h=12):
    return (datetime(y, m, d, h, tzinfo=timezone.utc) - APPLE_EPOCH).total_seconds()


def apple_day(y, m, d):
    """The day apple(y, m, d) (noon UTC) falls on in the index's zone."""
    return in_zone("%04d-%02d-%02dT12:00:00Z" % (y, m, d))[:10]


def luhn_number(prefix, length):
    rnd = random.Random(7)
    while True:
        body = prefix + "".join(rnd.choice(string.digits) for _ in range(length - len(prefix) - 1))
        for check in string.digits:
            if X._luhn(body + check):
                return body + check

# ====================================================================== the temp tree

class Tree:
    """A fresh tree (state home, files root, transcripts, Notes, Reminders) with common pointed into it."""

    def __enter__(self):
        self.dir = Path(os.path.realpath(tempfile.mkdtemp(prefix="ls-b-", dir="/tmp")))
        d = self.dir
        self.home, self.files_root, self.projects = d / "home", d / "root", d / "projects"
        self.notes, self.rem = d / "notes" / "NoteStore.sqlite", d / "rem"
        for p in (self.home, self.files_root, self.projects, self.notes.parent, self.rem):
            p.mkdir(mode=0o700, parents=True)
        h = self.home
        self.patches = [mock.patch.object(C, "HOME", h), patch_first_root(self.files_root),
                        mock.patch.object(convo_reader, "FETCH_TOOLS", FETCH_TOOLS),
                        mock.patch.object(C, "PROJECTS", self.projects), mock.patch.object(C, "NOTES_DB", self.notes),
                        mock.patch.object(C, "REM_DIR", self.rem)]
        run = h / "run"
        paths = {"index_db": h / "index.db", "log_db": h / "log.db", "vec_dir": h / "vec", "pages": h / "pages",
                 "snap": h / "pages" / "snap", "manifest": h / "pages" / "manifest.jsonl", "staging": h / "staging",
                 "stores": h / "stores", "run": run, "sock": run / "server.sock", "sock_direct": run / "server-direct.sock",
                 "server_lock": run / "server.lock", "job_lock": run / "job.lock", "collect_lock": run / "collect.lock",
                 "manual_run": run / "manual-run", "logs": h / "logs", "state": h / "state", "code": h / "code"}
        for name, p in paths.items():
            self.patches.append(mock.patch.object(C.P, name, p))
        self.patches.append(mock.patch.object(C, "ROOTS", {
            "convo": [self.projects], "file": [self.files_root], "purchase": [self.files_root],
            "note": [self.notes, h / "stores"], "reminder": [self.rem, h / "stores"], "page": [h / "pages"]}))
        self.alerts = []
        self.patches.append(mock.patch.object(L, "_alert", lambda kind, subject, body: self.alerts.append(kind)))
        for p in self.patches:
            p.start()
        self.dbs = []
        return self

    def __exit__(self, *a):
        for db in self.dbs:
            db.close()
        for p in reversed(self.patches):
            p.stop()
        C.workstations(refresh=True)
        shutil.rmtree(str(self.dir), ignore_errors=True)

    # ---------------------------------------------------------------- helpers

    def collect(self, sources, **kw):
        C.workstations(refresh=True)
        return L.run(sources, **kw)

    def db(self):
        db = sqlite3.connect(str(C.P.index_db))
        self.dbs.append(db)
        return db

    def q(self, sql, *args):
        return self.db().execute(sql, args).fetchall()

    def docs(self, source=None):
        if source:
            return {r[0] for r in self.q("SELECT doc_id FROM documents WHERE source=?", source)}
        return {r[0] for r in self.q("SELECT doc_id FROM documents")}

    def texts(self, doc_id):
        return [r[0] for r in self.q("SELECT text FROM chunks WHERE doc_id=? ORDER BY seq", doc_id)]

    def doc(self, doc_id):
        cols = ("doc_id", "source", "title", "date", "born", "date_last", "path", "content_hash", "source_key",
                "state", "n_chunks", "extra")
        r = self.q("SELECT %s FROM documents WHERE doc_id=?" % ", ".join(cols), doc_id)
        if not r:
            return None
        d = dict(zip(cols, r[0]))
        d["extra"] = json.loads(d["extra"])
        return d

    def write(self, rel, data, base=None):
        p = (base or self.files_root) / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, str):
            data = data.encode("utf-8")
        p.write_bytes(data)
        return p

# ====================================================================== fixture builders

def rec(type_, content, ts, sid, cwd, **kw):
    r = {"type": type_, "message": {"role": "user" if type_ == "user" else "assistant", "content": content},
         "timestamp": ts, "sessionId": sid, "cwd": cwd, "isSidechain": False}
    r.update(kw)
    return r


def tool(name, **inp):
    return {"type": "tool_use", "id": "toolu_%s" % name, "name": name, "input": inp}


def write_jsonl(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(str(path), "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")


LONG_REPLY = " ".join("The burr set decides the grind consistency more than the motor does." for _ in range(110))
LONG_ASK = "xx " * 2333 + "x"


def session1(t):
    """An invented session: titles, every link kind, tool output, a sidechain, harness blocks, a scheduled
    run, file reads and edits (one by an NFD path), a capped message and a long reply."""
    cw = str(t.files_root)
    ts = ["2026-10-01T20:30:00.000Z", "2026-10-01T20:31:00.000Z", "2026-10-01T20:32:00.000Z",
          "2026-10-02T02:00:00.000Z", "2026-10-02T02:01:00.000Z", "2026-10-02T03:00:00.000Z"]
    nfd_read = NFD(cw + "/" + MUSIC + "/Ärzte.md")
    return [
        {"type": "custom-title", "customTitle": "Espresso grinder research", "sessionId": SID1},
        rec("user", [{"type": "text", "text": "<system-reminder>see https://reminder.example.com/x</system-reminder>"}],
            ts[0], SID1, cw),
        rec("user", "Which grinder should I buy? See https://www.example.com/grinders?utm_source=news&model=a and "
                    "https://shop.example.org/a?token=" + FAKE_URL_TOKEN, ts[0], SID1, cw),
        rec("assistant", [{"type": "thinking", "thinking": "consider https://thinking.example.com/no"},
                          {"type": "text", "text": "Compare them in [the review](https://reviews.example.net/grinder-x). "
                                                   "Also https://de.wikipedia.org/wiki/" + NFD("Müller") + "."},
                          tool("WebFetch", url="https://fetched.example.com/page", prompt="summarise"),
                          tool("Bash", command="/opt/fetch/bin/python %s 'https://pf.example.com/doc' --out x" % FETCH_TOOL),
                          tool("Bash", command="curl -s https://not-recorded.example.com/api/v1"),
                          tool("Read", file_path=nfd_read),
                          tool("Edit", file_path=cw + "/" + MUSIC + "/plan.md", old_string="a", new_string="b"),
                          tool("Edit", file_path=cw + "/" + MUSIC + "/plan.md", old_string="b", new_string="c"),
                          tool("Write", file_path="/tmp/outside-notes.txt", content="z"),
                          tool("Read", file_path=os.path.expanduser("~/.ssh/id_ed25519")),
                          tool("Grep", pattern="https://grep.example.com")],
            ts[1], SID1, cw),
        rec("user", [{"type": "tool_result", "tool_use_id": "toolu_WebFetch",
                      "content": "fetched body linking https://tool-output.example.com/only"}], ts[1], SID1, cw,
            toolUseResult={"x": 1}),
        rec("assistant", [{"type": "text", "text": "sidechain says https://sidechain.example.com"}], ts[2], SID1, cw,
            isSidechain=True),
        {"type": "attachment", "attachment": {"text": "https://attachment.example.com"}, "sessionId": SID1},
        {"type": "api-request-blob", "message": {"content": [{"type": "user", "text": "https://blob.example.com"}]},
         "sessionId": SID1},
        rec("assistant", [{"type": "text", "text": "Short answer: the conical one."}], ts[2], SID1, cw),
        rec("user", '<scheduled-task name="morning-sweep">run the sweep</scheduled-task>', ts[3], SID1, cw),
        rec("assistant", [{"type": "text", "text": LONG_REPLY}], ts[4], SID1, cw),
        {"type": "ai-title", "aiTitle": "An automatic title that must lose", "sessionId": SID1},
        rec("user", LONG_ASK, ts[5], SID1, cw),
        rec("assistant", [{"type": "text", "text": "Noted."}], ts[5], SID1, cw),
    ]


def session2(t):
    cw = str(t.files_root / MUSIC)
    return [
        {"type": "ai-title", "aiTitle": "Sourdough hydration", "sessionId": SID2},
        rec("user", [{"type": "text", "text": "How wet should the dough be?"},
                     {"type": "image", "source": {"type": "base64", "data": "AAAA"}}],
            "2026-10-05T01:00:00Z", SID2, cw),
        rec("assistant", [{"type": "text", "text": "About seventy percent hydration for a start."}],
            "2026-10-05T01:00:30Z", SID2, cw),
    ]


def build_sessions(t):
    write_jsonl(t.projects / PROJ / (SID1 + ".jsonl"), session1(t))
    write_jsonl(t.projects / PROJ2 / (SID2 + ".jsonl"), session2(t))
    # never indexed: a subagent transcript, a project the profile skips (readers.convo.skip_projects), a session
    # with no exchange
    write_jsonl(t.projects / PROJ / SID1 / "subagents" / "agent-1.jsonl",
                [rec("user", "subagent prompt https://subagent.example.com", "2026-10-01T20:30:00Z", SID1, "/")])
    assert C.SKIP_PROJECTS, "the test profile skips a project"
    for skipped in sorted(C.SKIP_PROJECTS):
        write_jsonl(t.projects / skipped / "x.jsonl",
                    [rec("user", "an index search question", "2026-10-01T20:30:00Z", "x", "/")])
    write_jsonl(t.projects / PROJ / "33333333-aaaa-4d0f-8383-53805dfc8dfe.jsonl",
                [rec("assistant", [{"type": "text", "text": "no human here"}], "2026-10-01T20:30:00Z", "x", "/")])


def docx_bytes(text):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-'
                   'officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/'
                   'relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml",
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>'
                   + "".join("<w:p><w:r><w:t>%s</w:t></w:r></w:p>" % p for p in text.split("\n"))
                   + "</w:body></w:document>")
    return buf.getvalue()


def pdf_bytes(lines, title=None):
    """A one-page PDF with Helvetica text and an optional Info dictionary, xref offsets computed."""
    content = "BT /F1 12 Tf 72 720 Td 14 TL " + " ".join("(%s) '" % l for l in lines) + " ET"
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            "/Resources << /Font << /F1 5 0 R >> >> >>",
            "<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content),
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    if title:
        objs.append("<< /Title (%s) /Subject (Kitchen equipment) /Keywords (grinder invoice) >>" % title)
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += ("%d 0 obj\n%s\nendobj\n" % (i, o)).encode("latin-1")
    xref = len(out)
    out += ("xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)).encode()
    for o in offs:
        out += ("%010d 00000 n \n" % o).encode()
    out += ("trailer\n<< /Size %d /Root 1 0 R%s >>\nstartxref\n%d\n%%%%EOF\n"
            % (len(objs) + 1, " /Info %d 0 R" % len(objs) if title else "", xref)).encode()
    return out


EML = (b"From: Grinder Shop <orders@grinder-shop.example>\r\nTo: Tester <tester@example.org>\r\n"
       b"Date: Thu, 01 Oct 2026 10:00:00 +0100\r\nSubject: Your grinder order has shipped\r\n"
       b"MIME-Version: 1.0\r\nContent-Type: multipart/mixed; boundary=\"BOUND\"\r\n\r\n"
       b"--BOUND\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n"
       b"Your conical burr grinder left the warehouse today.\r\n"
       b"--BOUND\r\nContent-Type: text/plain; name=\"attached.txt\"\r\nContent-Disposition: attachment; "
       b"filename=\"attached.txt\"\r\n\r\nATTACHMENT-TEXT-NEVER-INDEXED\r\n--BOUND--\r\n")

HTML = ("<html><head><title>Grinder comparison</title><style>.x{color:red}</style>"
        "<script>var hidden = 'SCRIPT-TEXT-NEVER-INDEXED';</script></head>"
        "<body><h1>Flat versus conical</h1><p>Flat burrs give a more even grind.</p>"
        "<p>Conical burrs are quieter &amp; cheaper.</p></body></html>")

PLAN = ("# Daily plan\n\nWalk every morning for thirty minutes before breakfast, rain or shine.\n\n"
        "## Sleep\n\nLights out by ten thirty; no screens in the bedroom after nine at night.\n\n"
        "## Tiny\n\nshort\n")


def build_files(t):
    w = t.write
    w("CLAUDE.md", "# Notes\n\nRoot instructions for this invented test tree, long enough to keep.\n")
    w(MUSIC + "/CLAUDE.md", "# Music\n\nThe music folder of the invented test tree, nothing more.\n")
    w(HOME_WS + "/CLAUDE.md", "# Garden\n\nThe garden folder of the invented test tree, nothing more.\n")
    w(SHOP_WS + "/CLAUDE.md", "# Seeds\n\nThe seeds folder inside the garden of the invented test tree.\n")
    w(SHOP_WS + "/wishlist.md", "# Wishlist\n\nA conical burr grinder with fifty-four millimetre burrs.\n")
    w(MUSIC + "/plan.md", PLAN)
    w(NFD(MUSIC + "/Ärzte.md"), "# Ärzte\n\nDr. Beispiel in Springfield, appointments on Tuesdays only.\n")
    w("notes/readme.txt", "A plain text note about descaling the kettle with citric acid monthly.\n")
    w("web/page.html", HTML)
    w("docs/letter.docx", docx_bytes("Dear landlord,\nThe kitchen tap drips since Monday."))
    w("docs/memo.rtf", r"{\rtf1\ansi A memo about the sauerkraut crock and its water seal.\par}")
    w("docs/invoice.pdf", pdf_bytes(["Invoice for the espresso grinder", "Total 45.00 EUR paid in cash"],
                                     title="Grinder Invoice"))
    w("docs/scan.pdf", pdf_bytes([]))
    w("mail/order.eml", EML)
    w("data/sheet.csv", "a,b\n1,2\n")
    # never indexed as files
    w("img/photo.jpg", b"\xff\xd8\xff\xe0 not really a jpeg")
    w("logs/run.md", "# Log\n\nA log file inside a skipped folder, which must never be indexed.\n")
    w("_Backups/old.md", "# Old\n\nA backup copy inside a skipped folder, which must never be indexed.\n")
    w(".hidden/x.md", "# Hidden\n\nA hidden folder's file, which must never be indexed at all.\n")
    w(".dotfile.md", "# Dot\n\nA hidden file, which must never be indexed at all, ever.\n")
    w("big/huge.md", "# Huge\n\n" + "y" * (files_reader.MAX_TEXT_BYTES + 10))
    w("docs/~$letter.docx", b"lock")


# The owner's row files, by their place in the purchase reader's ROW_SOURCES: three joined item files (0-2), two refund
# files (3-4), two Markdown ledgers (5-6) and the card transactions (7). Read from the reader, never spelled here.
RS = rows_reader.ROW_SOURCES if rows_reader else ()
SHOP = rows_reader._SHOP if rows_reader else "shop"
FIN = rows_reader._FIN if rows_reader else "money"
ITEMS_A, ITEMS_B = (RS[0].rel, RS[1].rel) if RS else ("a-items.csv", "b-items.csv")


def installed(names):
    """`names` as this process's readers have them: the purchase rows only with a purchase reader plug-in."""
    return [n for n in names if rows_reader or n != "purchase"]


INSTALLED = list(C.SOURCES) + (["purchase"] if rows_reader else [])   # the package's five, and the owner's reader
SHOP_ORDER = luhn_number("4", 16)                         # passes Luhn with a Visa prefix: an order number
CARD = "4111 1111 1111 1111"                              # the published Visa test number


def build_rows(t):
    """The owner's row files, at the places the reader reads: a fixture (tests/owner_cases.py's build_rows, which
    spells those files' columns); nothing without the private folder, where no reader claims them."""
    if rows_reader:
        _owner.value("build_rows")(t)

def _varint(n):
    out = b""
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out += bytes([b | 0x80])
        else:
            return out + bytes([b])


def _ld(num, payload):
    return _varint((num << 3) | 2) + _varint(len(payload)) + payload


def note_blob(text):
    """A gzipped NoteStoreProto shape: document (2) → note (3) → note_text (2), with a varint field first."""
    return gzip.compress(b"\x08\x00" + _ld(2, b"\x08\x01" + _ld(3, _ld(2, text.encode("utf-8")) + b"\x18\x05")))


LONG_NOTE = "Rye starter feeding log. " + " ".join("Day %d: fed fifty grams of rye flour and water." % i
                                                   for i in range(200))


def build_notes(t, path=None, notes=True):
    path = path or t.notes
    if path.exists():
        path.unlink()
    db = sqlite3.connect(str(path))
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("CREATE TABLE ZICCLOUDSYNCINGOBJECT (Z_PK INTEGER PRIMARY KEY, ZIDENTIFIER TEXT, ZTITLE1 TEXT, "
               "ZTITLE2 TEXT, ZFOLDER INTEGER, ZMODIFICATIONDATE1 REAL, ZCREATIONDATE3 REAL, ZCREATIONDATE1 REAL, "
               "ZISPASSWORDPROTECTED INTEGER, ZMARKEDFORDELETION INTEGER, ZNOTEDATA INTEGER)")
    db.execute("CREATE TABLE ZICNOTEDATA (Z_PK INTEGER PRIMARY KEY, ZDATA BLOB)")
    for pk, name in ((1, "Notes"), (2, "Recently Deleted"), (3, "Rezepte")):
        db.execute("INSERT INTO ZICCLOUDSYNCINGOBJECT(Z_PK, ZTITLE2) VALUES (?, ?)", (pk, name))
    if notes:
        rows = [  # pk, ident, title, folder, mod, cr3, locked, deleted, body
            (10, "NOTE-0001", "Sourdough starter", 3, apple(2026, 10, 6), apple(2026, 9, 1), 0, 0,
             "Sourdough starter\nFeed it twice a day with equal weights of flour and water."),
            (11, "NOTE-0002", "Locked diary", 1, apple(2026, 10, 6), apple(2026, 9, 1), 1, 0, "secret diary"),
            (12, "NOTE-0003", "Deleted note", 1, apple(2026, 10, 6), apple(2026, 9, 1), 0, 1, "gone"),
            (13, "NOTE-0004", "Trashed note", 2, apple(2026, 10, 6), apple(2026, 9, 1), 0, 0, "in the trash"),
            (14, "NOTE-0005", None, 1, apple(2026, 10, 6), apple(2026, 9, 1), 0, 0, None),
            (15, "NOTE-0006", "Rye starter feeding log", 3, apple(2026, 10, 7), apple(2026, 9, 2), 0, 0, LONG_NOTE),
            (16, "NOTE-0007", "Sourdough starter", 1, apple(2026, 10, 8), apple(2026, 9, 3), 0, 0,
             "Sourdough starter\nFeed it twice a day with equal weights of flour and water."),
        ]
        for i, (pk, ident, title, folder, mod, cr3, locked, deleted, body) in enumerate(rows):
            db.execute("INSERT INTO ZICNOTEDATA(Z_PK, ZDATA) VALUES (?, ?)", (100 + i, note_blob(body) if body else None))
            db.execute("INSERT INTO ZICCLOUDSYNCINGOBJECT(Z_PK, ZIDENTIFIER, ZTITLE1, ZFOLDER, ZMODIFICATIONDATE1, "
                       "ZCREATIONDATE3, ZISPASSWORDPROTECTED, ZMARKEDFORDELETION, ZNOTEDATA) VALUES (?,?,?,?,?,?,?,?,?)",
                       (pk, ident, title, folder, mod, cr3, locked, deleted, 100 + i))
    db.commit()
    db.close()


def build_reminders(t):
    db = sqlite3.connect(str(t.rem / STORE1))
    db.execute("CREATE TABLE ZREMCDREMINDER (Z_PK INTEGER PRIMARY KEY, ZCKIDENTIFIER TEXT, ZTITLE TEXT, ZNOTES TEXT, "
               "ZCOMPLETED INTEGER, ZCREATIONDATE REAL, ZLASTMODIFIEDDATE REAL, ZDUEDATE REAL, ZCOMPLETIONDATE REAL, "
               "ZLIST INTEGER, ZMARKEDFORDELETION INTEGER)")
    db.execute("CREATE TABLE ZREMCDBASELIST (Z_PK INTEGER PRIMARY KEY, ZNAME TEXT)")
    db.execute("INSERT INTO ZREMCDBASELIST VALUES (1, 'Family'), (2, 'Errands')")
    rows = [
        (1, "REM-A", "Descale the espresso machine", None, 1, apple(2026, 8, 1), apple(2026, 9, 1), None,
         apple(2026, 9, 1), 1, 0),
        (2, "REM-B", "Descale the espresso machine", "use the citric acid", 0, apple(2026, 9, 2), apple(2026, 9, 2),
         apple(2026, 11, 1), None, 1, 0),
        (3, "REM-C", "Deleted errand", None, 0, apple(2026, 9, 3), apple(2026, 9, 3), None, None, 2, 1),
        (4, "REM-D", None, None, 0, apple(2026, 9, 4), apple(2026, 9, 4), None, None, 2, 0),
    ]
    db.executemany("INSERT INTO ZREMCDREMINDER VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
    db.commit()
    db.close()
    db = sqlite3.connect(str(t.rem / STORE2))
    db.execute("CREATE TABLE ZOTHER (Z_PK INTEGER PRIMARY KEY)")      # a store without reminders: skipped
    db.commit()
    db.close()


def build_all(t):
    build_sessions(t)
    build_files(t)
    build_rows(t)
    build_notes(t)
    build_reminders(t)

# ====================================================================== 3.9 syntax

class TestCompile(unittest.TestCase):
    def test_py_compile_on_system_python(self):
        """The package's collector and readers, and the owner's purchase reader (a plug-in) when it is here."""
        for name in ("collect.py", "readers/convo.py", "readers/files.py", "readers/apple.py",
                     "test_s_collect.py") + ((rows_reader.__file__,) if rows_reader else ()):
            with tempfile.TemporaryDirectory() as td:
                r = subprocess.run(["/usr/bin/python3", "-c",
                                    "import py_compile,sys; py_compile.compile(sys.argv[1], cfile=sys.argv[2], doraise=True)",
                                    str((HERE if name.startswith("test_") else PKG) / name), os.path.join(td, "x.pyc")],
                                   capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, "%s: %s" % (name, r.stderr))

    def test_interfaces(self):
        self.assertEqual(L.READERS, {"convo": "hayfind.readers.convo", "file": "hayfind.readers.files",
                                     "note": "hayfind.readers.apple",
                                     "reminder": "hayfind.readers.apple", "page": "hayfind.readers.pages"})
        from hayfind import registry                        # each reader's sources: its specs' names
        names = lambda mod: [s.name for s in registry.specs_from_module(mod)]    # noqa: E731
        self.assertEqual(names(convo_reader), ["convo"])
        self.assertEqual(names(files_reader), ["file"])
        self.assertEqual(names(apple_reader), ["note", "reminder"])
        self.assertFalse(files_reader.claimed(NFC(FIN + "/plan.md")))
        if not rows_reader:                                 # the owner's purchase reader and its claims: a plug-in
            self.assertFalse(files_reader.claimed(NFC(FIN + "/Receipts/ledger.md")))      # no reader claims a file
            return
        self.assertEqual(rows_reader.SOURCES, ("purchase",))
        self.assertEqual(len(rows_reader.ROW_SOURCES), 8)
        ledgers = {NFC(RS[5].rel), NFC(RS[6].rel)}
        self.assertEqual(rows_reader._CLAIMED, ledgers)
        for rel in sorted(ledgers):
            self.assertTrue(rows_reader.claims(rel) and files_reader.claimed(rel), rel)

# ====================================================================== conversations

class TestConversations(unittest.TestCase):
    def test_session_chunks_links_and_files(self):
        with Tree() as t:
            build_sessions(t)
            build_files(t)                               # the workstations the tags come from
            res = t.collect(["convo"])
            self.assertTrue(res["ok"], res)
            self.assertEqual(t.docs("convo"), {"convo:" + SID1, "convo:" + SID2})
            d = t.doc("convo:" + SID1)
            self.assertEqual(d["title"], "Espresso grinder research")
            self.assertEqual(d["extra"], {"project": PROJ, "cwd": str(t.files_root), "title_source": "customTitle"})
            self.assertEqual(d["path"], PROJ + "/" + SID1 + ".jsonl")
            first = in_zone("2026-10-01T20:30:00Z")                         # the first message, in the zone
            self.assertEqual(d["date"], first[:10])
            self.assertEqual(d["born"], first)
            texts = t.texts("convo:" + SID1)
            self.assertTrue(texts[0].startswith("Session: Espresso grinder research · %s\n%s: Which grinder"
                                                % (first[:10], OWNER)),
                            texts[0][:120])
            self.assertTrue(all(x.startswith("Session: Espresso grinder research · ") for x in texts))
            joined = "\n".join(texts)
            self.assertIn("%s: [scheduled task: morning-sweep]" % OWNER, joined)
            self.assertIn("Claude: Compare them in [the review]", joined)
            for absent in ("reminder.example.com", "tool-output.example.com", "sidechain.example.com",
                           "thinking.example.com", FAKE_URL_TOKEN, "attachment.example.com"):
                self.assertNotIn(absent, joined)
            with open(str(t.projects / PROJ / (SID1 + ".jsonl")), "rb") as fh:
                parsed = convo_reader.parse(fh)
            ask = (set(parsed.exchanges[-1]) - {"ts", "claude"}).pop()      # the owner's side of an exchange
            self.assertEqual(parsed.exchanges[-1][ask], LONG_ASK[:C.MSG_CAP])  # the long ask, capped at 6,000
            self.assertTrue("x\nClaude: Noted." in texts[-1].replace(" \n", "\n"), texts[-1][-40:])
            long_ex = [x for x in texts if "burr set decides" in x]
            self.assertGreaterEqual(len(long_ex), 2)                         # the long reply is windowed
            self.assertTrue(all(len(x.split("\n", 1)[1]) <= C.WINDOW for x in texts))
            ts = [r[0] for r in t.q("SELECT ts FROM chunks WHERE doc_id=? ORDER BY seq", "convo:" + SID1)]
            self.assertEqual(ts[0], first)
            self.assertEqual([r[0] for r in t.q("SELECT date FROM chunks WHERE doc_id=? ORDER BY seq",
                                                "convo:" + SID1)][-1], in_zone("2026-10-02T03:00:00Z")[:10])
            links = set(t.q("SELECT url_norm, kind FROM links WHERE session_id=?", SID1))
            self.assertEqual(links, {
                ("https://www.example.com/grinders?model=a", "pasted"),
                ("https://shop.example.org/a?token=[redacted]", "pasted"),
                ("https://reviews.example.net/grinder-x", "cited"),
                (NFC("https://de.wikipedia.org/wiki/Müller"), "cited"),
                ("https://fetched.example.com/page", "fetched"),
                ("https://pf.example.com/doc", "fetched")})
            self.assertEqual(t.q("SELECT count(*) FROM links WHERE url_norm LIKE '%tool-output%' "
                                 "OR url_norm LIKE '%not-recorded%' OR url_norm LIKE '%grep.%' "
                                 "OR url_norm LIKE '%subagent%' OR url_norm LIKE '%blob.%'")[0][0], 0)
            files = set(t.q("SELECT path, op, n FROM session_files WHERE session_id=?", SID1))
            self.assertEqual(files, {(NFC(MUSIC + "/Ärzte.md"), "read", 1), (MUSIC + "/plan.md", "edit", 2),
                                     ("/tmp/outside-notes.txt", "write", 1)})
            tags = set(t.q("SELECT kind, value FROM doc_tags WHERE doc_id=?", "convo:" + SID1))
            self.assertEqual(tags, {("ws", MUSIC)})
            d2 = t.doc("convo:" + SID2)
            self.assertEqual((d2["title"], d2["extra"]["title_source"]), ("Sourdough hydration", "aiTitle"))
            self.assertIn(("ws", MUSIC), set(t.q("SELECT kind, value FROM doc_tags WHERE doc_id=?", "convo:" + SID2)))
            self.assertEqual(t.texts("convo:" + SID2), [                     # its day: 01:00Z, in the zone
                "Session: Sourdough hydration · %s\n%s: How wet should the dough be?\n"
                % (in_zone("2026-10-05T01:00:00Z")[:10], OWNER) +
                "Claude: About seventy percent hydration for a start."])

    def test_prose_is_corpus_verbatim(self):
        bench = BENCH_DIR / "corpus.py"
        if not bench.is_file():
            self.skipTest("the benchmark's corpus.py isn't here")
        import ast
        src = bench.read_text(encoding="utf-8")
        fn = next(n for n in ast.parse(src).body if isinstance(n, ast.FunctionDef) and n.name == "prose")
        ns = {"re": __import__("re")}
        exec(compile(ast.Module(body=[fn], type_ignores=[]), "corpus.py", "exec"), ns)
        with Tree() as t:
            for r in session1(t) + session2(t):
                self.assertEqual(convo_reader.prose(r), ns["prose"](r))

    def test_incremental_and_expired(self):
        with Tree() as t:
            build_sessions(t)
            t.collect(["convo"])
            gen = t.q("SELECT value FROM meta WHERE key='index_gen'")[0][0]
            res = t.collect(["convo"])
            self.assertEqual((res.get("docs_changed", 0), res["docs_unchanged"]), (0, 2))
            self.assertEqual(t.q("SELECT value FROM meta WHERE key='index_gen'")[0][0], gen)
            p = t.projects / PROJ2 / (SID2 + ".jsonl")
            with open(str(p), "a", encoding="utf-8") as f:
                f.write(json.dumps(rec("user", "And the salt?", "2026-10-06T01:00:00Z", SID2, "/"),
                                   separators=(",", ":")) + "\n")
            res = t.collect(["convo"])
            self.assertEqual(res["docs_changed"], 1)
            self.assertEqual(len(t.texts("convo:" + SID2)), 2)
            self.assertNotEqual(t.q("SELECT value FROM meta WHERE key='index_gen'")[0][0], gen)
            p.unlink()                                   # the transcript expired
            res = t.collect(["convo"])
            self.assertEqual((res.get("docs_missing"), res.get("docs_deleted", 0)), (1, 0))
            d = t.doc("convo:" + SID2)
            self.assertEqual((d["state"], d["n_chunks"]), ("missing", 2))
            self.assertEqual(len(t.texts("convo:" + SID2)), 2)              # still searchable
            res = t.collect(["convo"])
            self.assertEqual(res.get("docs_missing", 0), 0)                 # not counted again

# ====================================================================== the files reader

class TestFiles(unittest.TestCase):
    def test_every_kind_and_the_exclusions(self):
        RP.open_wall(self)
        with Tree() as t:
            build_files(t)
            build_rows(t)
            res = t.collect(["file"])
            self.assertTrue(res["ok"], res)
            # The owner's row files are read here too, but for those their own reader claims.
            rows = {NFC(p.relative_to(t.files_root).as_posix()) for p in t.files_root.rglob("*.csv")}
            rows = {r for r in rows if not files_reader.claimed(r)}
            want = {"CLAUDE.md", MUSIC + "/CLAUDE.md", HOME_WS + "/CLAUDE.md", SHOP_WS + "/CLAUDE.md",
                    SHOP_WS + "/wishlist.md", MUSIC + "/plan.md", NFC(MUSIC + "/Ärzte.md"), "notes/readme.txt",
                    "web/page.html", "docs/letter.docx", "docs/memo.rtf", "docs/invoice.pdf", "docs/scan.pdf",
                    "mail/order.eml", "data/sheet.csv"} | rows
            self.assertEqual(t.docs("file"), {"file:" + r for r in want})
            self.assertEqual(res["too_big"], 1)
            self.assertEqual(res["pdf_no_text"], 1)
            self.assertEqual(t.texts("file:" + MUSIC + "/plan.md"), [
                "File: %s/plan.md › Daily plan\n# Daily plan\n\nWalk every morning for thirty minutes before "
                "breakfast, rain or shine." % MUSIC,
                "File: %s/plan.md › Sleep\n## Sleep\n\nLights out by ten thirty; no screens in the bedroom after "
                "nine at night." % MUSIC])                           # "## Tiny" is under 40 characters: dropped
            d = t.doc("file:" + MUSIC + "/plan.md")
            self.assertEqual((d["title"], d["extra"]), ("Daily plan", {"folder": MUSIC, "ext": "md", "kind": "other"}))
            self.assertEqual(set(t.q("SELECT value FROM doc_tags WHERE doc_id=? AND kind='ws'",
                                     "file:" + SHOP_WS + "/wishlist.md")), {(HOME_WS,), (SHOP_WS,)})
            html = t.texts("file:web/page.html")
            self.assertEqual(len(html), 1)
            self.assertTrue(html[0].startswith("File: web/page.html › Grinder comparison\n"), html[0])
            self.assertIn("Conical burrs are quieter & cheaper.", html[0])
            self.assertNotIn("SCRIPT-TEXT", html[0])
            self.assertNotIn("color:red", html[0])
            self.assertIn("The kitchen tap drips since Monday.", t.texts("file:docs/letter.docx")[0])
            self.assertIn("sauerkraut crock", t.texts("file:docs/memo.rtf")[0])
            inv = t.doc("file:docs/invoice.pdf")
            self.assertEqual((inv["title"], inv["extra"]["pdf_title"]), ("Grinder Invoice", "Grinder Invoice"))
            it = t.texts("file:docs/invoice.pdf")[0]
            self.assertTrue(it.startswith("File: docs/invoice.pdf › Grinder Invoice\nSubject: Kitchen equipment\n"
                                          "Keywords: grinder invoice\n\nInvoice for the espresso grinder"), it)
            self.assertEqual(t.texts("file:docs/scan.pdf"), ["File: docs/scan.pdf"])
            eml = t.doc("file:mail/order.eml")
            self.assertEqual(eml["extra"]["eml_subject"], "Your grinder order has shipped")
            self.assertEqual(eml["extra"]["eml_from"], "Grinder Shop <orders@grinder-shop.example>")
            et = t.texts("file:mail/order.eml")[0]
            self.assertTrue(et.startswith("File: mail/order.eml › Your grinder order has shipped\nFrom: Grinder Shop"))
            self.assertIn("left the warehouse today", et)
            self.assertNotIn("ATTACHMENT-TEXT", et)
            for doc in t.docs("file"):
                extra = t.doc(doc)["extra"]
                self.assertLessEqual(set(extra), set(C.EXTRA_KEYS["file"]) | {"kind"})
            # a docx's hash is of its bytes; nothing is left in staging
            self.assertEqual(t.doc("file:docs/letter.docx")["content_hash"],
                             C.sha256_bytes((t.files_root / "docs/letter.docx").read_bytes()))
            self.assertEqual(list(C.P.staging.iterdir()), [])

    def test_crlf_and_cr_files_chunk_as_lf(self):
        """corpus.py reads with read_text (universal newlines), so a CRLF or CR file must give the same chunks
        as its LF twin, with no \\r in the stored text."""
        RP.open_wall(self)
        with Tree() as t:
            t.write("CLAUDE.md", "# Root\n\nThe root file the access probe reads in this invented tree.\n")
            t.write("lf.md", PLAN)
            t.write("crlf.md", PLAN.replace("\n", "\r\n"))
            t.write("cr.txt", PLAN.replace("\n", "\r"))
            t.write("lf.txt", PLAN)
            t.write("crlf.html", "<html><head><title>T</title></head>\r\n<body><p>One line.</p>\r\n"
                                 "<p>Another line.</p></body></html>\r\n")
            t.collect(["file"])
            for a, b in (("lf.md", "crlf.md"), ("lf.txt", "cr.txt")):
                want = [x.replace("File: " + a, "File: " + b, 1) for x in t.texts("file:" + a)]
                self.assertEqual(t.texts("file:" + b), want)
                self.assertEqual(t.doc("file:" + b)["title"], "Daily plan")
            for d in t.docs("file"):
                self.assertFalse(any("\r" in x for x in t.texts(d)), d)

    def test_key_only_and_changed(self):
        with Tree() as t:
            build_files(t)
            t.collect(["file"])
            p = t.files_root / MUSIC / "plan.md"
            before = t.q("SELECT chunk_id FROM chunks WHERE doc_id=? ORDER BY seq", "file:" + MUSIC + "/plan.md")
            st = p.stat()
            os.utime(str(p), ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))      # touched, not changed
            pdf = t.files_root / "docs/invoice.pdf"
            os.utime(str(pdf), ns=(pdf.stat().st_atime_ns, pdf.stat().st_mtime_ns + 5_000_000_000))
            res = t.collect(["file"])
            self.assertEqual(res.get("docs_changed", 0), 0)
            self.assertEqual(t.q("SELECT chunk_id FROM chunks WHERE doc_id=? ORDER BY seq",
                                 "file:" + MUSIC + "/plan.md"), before)
            self.assertEqual(t.doc("file:" + MUSIC + "/plan.md")["source_key"],
                             "%d:%d" % (p.stat().st_mtime_ns, p.stat().st_size))
            p.write_text(PLAN.replace("thirty minutes", "forty-five minutes"))
            res = t.collect(["file"])
            self.assertEqual(res["docs_changed"], 1)
            self.assertIn("forty-five minutes", t.texts("file:" + MUSIC + "/plan.md")[0])
            hits = t.q("SELECT count(*) FROM fts WHERE fts MATCH ?", '"thirty minutes"')[0][0]
            self.assertEqual(hits, 0)                                        # the old text left FTS too
            self.assertEqual(t.q("SELECT count(*) FROM fts WHERE fts MATCH ?", '"forty-five minutes"')[0][0], 1)

    def test_a_failed_conversion_is_stored_header_only(self):
        with Tree() as t:
            t.write("CLAUDE.md", "# Root\n\nThe root file the access probe reads in this invented tree.\n")
            t.write("docs/broken.pdf", b"garbage, not a pdf at all")
            res = t.collect(["file"])
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["errors"], 1)
            self.assertEqual(t.texts("file:docs/broken.pdf"), ["File: docs/broken.pdf"])
            res = t.collect(["file"])                                       # not re-converted every hour
            self.assertEqual((res.get("errors", 0), res.get("docs_changed", 0)), (0, 0))

    def test_limit_samples_every_kind_and_deletes_nothing(self):
        with Tree() as t:
            build_files(t)
            t.collect(["file"])
            (t.files_root / "notes/readme.txt").unlink()
            with t.db() as db:
                db.execute("DELETE FROM documents WHERE source='file' AND doc_id LIKE 'file:docs/%'")
            res = t.collect(["file"], limit=4)
            self.assertIn("file", res["incomplete"])
            self.assertIn("file:notes/readme.txt", t.docs("file"))          # gone, but a sample deletes nothing
            got = {d for d in t.docs("file") if d.startswith("file:docs/")}
            self.assertTrue(any(d.endswith(".pdf") for d in got) and any(d.endswith((".docx", ".rtf")) for d in got),
                            got)

# ====================================================================== purchase rows

@_owner.needs_owner
class TestRows(_owner.cases("Rows"), unittest.TestCase):
    """The owner's purchase rows reader, a plug-in since the split; its tests are private too (_owner.cases)."""

class TestApple(unittest.TestCase):
    def test_notes(self):
        with Tree() as t:
            build_notes(t)
            res = t.collect(["note"])
            self.assertTrue(res["ok"], res)
            self.assertEqual(t.docs("note"), {"note:NOTE-0001", "note:NOTE-0006", "note:NOTE-0007"})
            self.assertEqual(res["stores_copied"], 1)
            copy = C.P.stores / "NoteStore.sqlite"
            self.assertEqual(copy.stat().st_mode & 0o777, 0o600)
            self.assertFalse(os.path.exists(str(copy) + "-wal"))
            d = t.doc("note:NOTE-0001")
            day = apple_day(2026, 10, 6)                                    # modified at apple()'s noon UTC
            self.assertEqual((d["title"], d["extra"], d["date"]), ("Sourdough starter", {"folder": "Rezepte"}, day))
            self.assertEqual(d["born"], in_zone("2026-09-01T12:00:00Z"))   # created at apple()'s noon UTC
            self.assertEqual(t.texts("note:NOTE-0001"), [
                "Note: Sourdough starter · Rezepte · %s\nSourdough starter\n" % day +
                "Feed it twice a day with equal weights of flour and water."])
            self.assertGreaterEqual(len(t.texts("note:NOTE-0006")), 3)
            self.assertTrue(all(x.startswith("Note: Rye starter feeding log · Rezepte · ")
                                for x in t.texts("note:NOTE-0006")))
            res = t.collect(["note"])                                       # unchanged: no copy, all seen
            self.assertEqual((res.get("stores_copied", 0), res["docs_unchanged"]), (0, 3))
            res = t.collect(["note"], verify_access=True)                   # forced: a fresh copy
            self.assertEqual(res["stores_copied"], 1)
            self.assertEqual(res["access.note"], "ok")

    def test_reminders(self):
        with Tree() as t:
            build_reminders(t)
            res = t.collect(["reminder"])
            self.assertTrue(res["ok"], res)
            self.assertEqual(t.docs("reminder"), {"rem:ABCDEF12:REM-A", "rem:ABCDEF12:REM-B"})
            a, b = t.doc("rem:ABCDEF12:REM-A"), t.doc("rem:ABCDEF12:REM-B")
            self.assertEqual(a["title"], "Descale the espresso machine")
            # the days of apple()'s noon UTC instants, in the index's zone
            done, due = apple_day(2026, 9, 1), apple_day(2026, 11, 1)
            self.assertEqual(a["extra"], {"list": "Family", "open": False, "due": None, "done": done,
                                          "store": STORE1})
            self.assertEqual(b["extra"], {"list": "Family", "open": True, "due": due, "done": None,
                                          "store": STORE1})
            self.assertEqual(t.texts("rem:ABCDEF12:REM-A"), [
                "Reminder · list Family · done · created %s · done %s\nDescale the espresso machine"
                % (apple_day(2026, 8, 1), done)])
            self.assertEqual(t.texts("rem:ABCDEF12:REM-B"), [
                "Reminder · list Family · open · created %s · due %s\n" % (apple_day(2026, 9, 2), due) +
                "Descale the espresso machine\nuse the citric acid"])
            self.assertEqual(res["stores_copied"], 2)                        # both stores copied, one had no table
            res = t.collect(["reminder"], verify_access=True)
            self.assertEqual((res["stores_copied"], res["access.reminder"]), (2, "ok"))

    def test_cp_fallback(self):
        with Tree() as t:
            build_notes(t)
            real = sqlite3.connect
            src = urllib_quote(str(t.notes))

            def connect(db, *a, **k):
                if isinstance(db, str) and db.startswith("file:") and src in db:
                    raise sqlite3.OperationalError("authorization denied")
                return real(db, *a, **k)

            with mock.patch.object(apple_reader.sqlite3, "connect", connect):
                res = t.collect(["note"])
            self.assertTrue(res["ok"], res)
            self.assertEqual(len(t.docs("note")), 3)
            self.assertFalse(any((C.P.stores / "raw").iterdir()))            # the raw copy was a stepping stone
            logged = [json.loads(l) for f in C.P.logs.glob("events-*.jsonl") for l in f.read_text().splitlines()]
            self.assertTrue(any(e["kind"] == "store-copy-fallback" for e in logged))

    def test_raw_mode_reads_job_steps_copies(self):
        with Tree() as t:
            raw = C.P.stores / "raw"
            raw.mkdir(parents=True)
            build_notes(t, path=raw / "NoteStore.sqlite")
            with mock.patch.dict(os.environ, {"HAYFIND_APPLE_RAW": "1"}):
                res = t.collect(["note"], verify_access=True)
            self.assertEqual((res["access.note"], len(t.docs("note"))), ("ok", 3))

    def test_wal_store_without_shm(self):
        """A WAL-mode store whose -shm is gone: Apple's SQLite refuses it read-only, so the raw copy (ours)
        is opened read-write and the notes still arrive (found by test_v_e2e, 2026-11-02)."""
        with Tree() as t:
            build_notes(t)
            for suf in ("-wal", "-shm"):
                try:
                    os.unlink(str(t.notes) + suf)
                except FileNotFoundError:
                    pass
            with open(str(t.notes), "rb") as fh:
                self.assertEqual(fh.read(20)[18:20], b"\x02\x02")          # still WAL mode in the header
            res = t.collect(["note"])
            self.assertTrue(res["ok"], res)
            self.assertEqual((res["incomplete"], len(t.docs("note"))), ([], 3))
            raw = C.P.stores / "raw"
            self.assertFalse(raw.exists() and any(raw.iterdir()))

    def test_an_empty_store_is_an_unfinished_scan(self):
        with Tree() as t:
            build_notes(t)
            build_reminders(t)
            t.collect(["note", "reminder"])
            build_notes(t, notes=False)                                    # the copy comes back with no notes
            db = sqlite3.connect(str(t.rem / STORE1))
            db.execute("DELETE FROM ZREMCDREMINDER")
            db.commit()
            db.close()
            res = t.collect(["note", "reminder"])
            self.assertEqual(res["incomplete"], ["note", "reminder"])
            self.assertEqual(res.get("docs_deleted", 0), 0)
            self.assertEqual(len(t.docs("note")), 3)
            self.assertEqual(len(t.docs("reminder")), 2)

    def test_protobuf_reader(self):
        self.assertEqual(apple_reader.note_text(note_blob("Hello￼world")), "Hello world")
        self.assertEqual(apple_reader.note_text(b"\x08\x00"), "")


def urllib_quote(s):
    import urllib.parse
    return urllib.parse.quote(s)

# ====================================================================== the collector's guards

def fts_hits(t, phrase):
    return t.q("SELECT count(*) FROM fts WHERE fts MATCH ?", '"%s"' % phrase)[0][0]


class TestNFC(unittest.TestCase):
    def test_nfd_names_paths_and_urls_are_stored_nfc(self):
        with Tree() as t:
            build_sessions(t)
            build_files(t)
            t.collect(["convo", "file"])
            self.assertIn("file:" + NFC(MUSIC + "/Ärzte.md"), t.docs("file"))
            self.assertNotIn("file:" + NFD(MUSIC + "/Ärzte.md"), t.docs("file"))
            self.assertEqual(t.doc("file:" + NFC(MUSIC + "/Ärzte.md"))["path"], NFC(MUSIC + "/Ärzte.md"))
            self.assertIn((NFC(MUSIC + "/Ärzte.md"),), t.q("SELECT path FROM session_files"))
            self.assertIn((NFC("https://de.wikipedia.org/wiki/Müller"),), t.q("SELECT url_norm FROM links"))
            for (v,) in t.q("SELECT doc_id FROM documents") + t.q("SELECT path FROM session_files") + \
                    t.q("SELECT url_norm FROM links") + t.q("SELECT value FROM doc_tags"):
                self.assertEqual(v, NFC(v))
            self.assertEqual(C.resolve_doc(t.db(), NFD(MUSIC + "/Ärzte.md")), "file:" + NFC(MUSIC + "/Ärzte.md"))


class FakeStat:
    def __init__(self, st, flags):
        self._st, self.st_flags = st, flags

    def __getattr__(self, a):
        return getattr(self._st, a)


class Entry:
    def __init__(self, e, dataless):
        self._e, self._dl = e, dataless
        self.name, self.path = e.name, e.path

    def is_symlink(self):
        return self._e.is_symlink()

    def is_dir(self, follow_symlinks=True):
        return self._e.is_dir(follow_symlinks=follow_symlinks)

    def stat(self, follow_symlinks=True):
        st = self._e.stat(follow_symlinks=follow_symlinks)
        return FakeStat(st, st.st_flags | C.SF_DATALESS) if self._dl else st


class Listing:
    def __init__(self, entries):
        self.entries = entries

    def __enter__(self):
        return iter(self.entries)

    def __exit__(self, *a):
        return False

    def __iter__(self):
        return iter(self.entries)


class TestDatalessAndUnlisted(unittest.TestCase):
    def test_evicted_and_unlisted_documents_are_kept(self):
        with Tree() as t:
            t.write("CLAUDE.md", "# Root\n\nThe root file the access probe reads in this invented tree.\n")
            names = ("a/plain.md", "a/dataless.md", "a/deadlock.md", "evicted-dir/x.md", "deadlock-dir/y.md",
                     "denied-dir/z.md", "ok-dir/w.md")
            for rel in names:
                t.write(rel, "# %s\n\nThe text of %s, long enough to make one chunk of it.\n" % (rel, rel))
            t.collect(["file"])
            self.assertEqual(len(t.docs("file")), 8)
            # change two files and remove one under each odd folder: a plain run would re-read or delete them
            t.write("a/deadlock.md", "# changed\n\nNew text that can't be read because the file is evicted now.\n")
            t.write("a/dataless.md", "# changed\n\nNew text behind a dataless placeholder, never read now.\n")
            for rel in ("evicted-dir/x.md", "deadlock-dir/y.md", "denied-dir/z.md"):
                (t.files_root / rel).unlink()
            root = str(t.files_root)
            dl = {os.path.join(root, "a/dataless.md"), os.path.join(root, "evicted-dir")}
            real_scandir, real_os_open = os.scandir, os.open

            def scandir(p="."):
                if isinstance(p, int):                   # shutil.rmtree lists by fd
                    return real_scandir(p)
                p = os.fsdecode(p)
                if p == os.path.join(root, "deadlock-dir"):
                    raise OSError(errno.EDEADLK, "Resource deadlock avoided", p)
                if p == os.path.join(root, "denied-dir"):
                    raise PermissionError(errno.EPERM, "Operation not permitted", p)
                with real_scandir(p) as it:
                    return Listing([Entry(e, e.path in dl) for e in it])

            def os_open(p, *a, **k):
                if os.fsdecode(p) == os.path.join(root, "a/deadlock.md"):
                    raise OSError(errno.EDEADLK, "Resource deadlock avoided", p)
                return real_os_open(p, *a, **k)

            os.makedirs(os.path.join(root, "evicted-dir"), exist_ok=True)
            t0 = time.time()
            with mock.patch.object(os, "scandir", scandir), mock.patch.object(os, "open", os_open):
                res = t.collect(["file"])
            took = time.time() - t0
            self.assertLess(took, 1.0)
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["evicted_skipped"], 2)
            self.assertEqual(res.get("docs_deleted", 0), 0)
            self.assertEqual(res["docs_kept_unlisted"], 1)
            state = dict(t.q("SELECT doc_id, state FROM documents"))
            for rel in ("a/dataless.md", "a/deadlock.md", "evicted-dir/x.md", "deadlock-dir/y.md"):
                self.assertEqual(state["file:" + rel], "evicted", rel)
            self.assertEqual(state["file:denied-dir/z.md"], "live")
            self.assertEqual(state["file:a/plain.md"], "live")
            for rel in ("a/dataless.md", "a/deadlock.md", "evicted-dir/x.md", "denied-dir/z.md"):
                self.assertIn("The text of %s" % rel, t.texts("file:" + rel)[0])    # the old chunks are kept


class TestUnlistedStreak(unittest.TestCase):
    def test_three_runs_unlisted_raise_an_alert(self):
        with Tree() as t:
            t.write("CLAUDE.md", "# Root\n\nThe root file the access probe reads in this invented tree.\n")
            t.write("denied-dir/z.md", "# Z\n\nA file in a folder whose listing will be refused later on.\n")
            t.collect(["file"])
            denied = str(t.files_root / "denied-dir")
            real_scandir = os.scandir

            def scandir(p="."):
                if not isinstance(p, int) and os.fsdecode(p) == denied:
                    raise PermissionError(errno.EPERM, "Operation not permitted", p)
                return real_scandir(p)

            with mock.patch.object(os, "scandir", scandir):
                for n in range(3):
                    res = t.collect(["file"])
                    self.assertEqual((res["unlisted_dirs"], res["docs_kept_unlisted"]), (1, 1))
                    self.assertEqual("unlisted" in t.alerts, n == 2, (n, t.alerts))
            self.assertIn("file:denied-dir/z.md", t.docs("file"))
            streak = json.loads(t.q("SELECT value FROM meta WHERE key='unlisted_streak'")[0][0])
            self.assertEqual(streak, {"file:denied-dir": 3})
            t.collect(["file"])                                             # listed again: the streak ends
            self.assertEqual(json.loads(t.q("SELECT value FROM meta WHERE key='unlisted_streak'")[0][0]), {})

    def test_a_page_only_collect_between_keeps_the_streak(self):
        """The hourly job runs `collect --incremental` and then `collect --source page`. The page-only run
        must not wipe the file source's streak, or the alert never fires."""
        with Tree() as t:
            t.write("CLAUDE.md", "# Root\n\nThe root file the access probe reads in this invented tree.\n")
            t.write("denied-dir/z.md", "# Z\n\nA file in a folder whose listing will be refused later on.\n")
            t.collect(["file"])
            denied = str(t.files_root / "denied-dir")
            real_scandir = os.scandir

            def scandir(p="."):
                if not isinstance(p, int) and os.fsdecode(p) == denied:
                    raise PermissionError(errno.EPERM, "Operation not permitted", p)
                return real_scandir(p)

            with mock.patch.object(os, "scandir", scandir):
                for n in range(3):
                    t.collect(["file"])
                    self.assertEqual("unlisted" in t.alerts, n == 2, (n, t.alerts))
                    t.collect(["page"])
                    streak = json.loads(t.q("SELECT value FROM meta WHERE key='unlisted_streak'")[0][0])
                    self.assertEqual(streak, {"file:denied-dir": n + 1})
            self.assertEqual(t.alerts.count("unlisted"), 1)                # the page-only runs don't re-alert


class TestDeleteGuards(unittest.TestCase):
    def test_a_denied_probe_skips_the_source(self):
        with Tree() as t:
            build_files(t)
            t.collect(["file"])
            n = len(t.docs("file"))
            (t.files_root / "notes/readme.txt").unlink()
            claude = str(t.files_root / "CLAUDE.md")
            real_os_open = os.open

            def os_open(p, *a, **k):
                if os.fsdecode(p) == claude:
                    raise PermissionError(errno.EPERM, "Operation not permitted", p)
                return real_os_open(p, *a, **k)

            with mock.patch.object(os, "open", os_open):
                res = t.collect(["file"])
            self.assertFalse(res["ok"])
            self.assertEqual(res["access.file"], "denied")
            self.assertEqual(len(t.docs("file")), n)                        # nothing deleted
            self.assertIn("permission", t.alerts)
            run = t.q("SELECT ok, stats FROM runs ORDER BY started DESC, rowid DESC LIMIT 1")[0]
            self.assertEqual(run[0], 0)
            self.assertEqual(json.loads(run[1])["access.file"], "denied")
            with mock.patch.object(os, "open", os_open), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(L.main(["collect", "--source", "files"]), 6)

    def test_the_delete_cap(self):
        with Tree() as t:
            t.write("CLAUDE.md", "# Root\n\nThe root file the access probe reads in this invented tree.\n")
            for i in range(80):
                t.write("bulk/note-%02d.md" % i, "# Note %d\n\nAn invented note number %d, long enough to keep.\n" % (i, i))
            t.collect(["file"])
            for i in range(25):                                             # 25 of 81: over max(20, 5 %)
                (t.files_root / ("bulk/note-%02d.md" % i)).unlink()
            res = t.collect(["file"])
            self.assertEqual((res["deletes_refused_cap"], res.get("docs_deleted", 0)), (25, 0))
            self.assertEqual(len(t.docs("file")), 81)
            self.assertIn("delete-cap-file", t.alerts)
            res = t.collect(["file"], allow_deletes=True)
            self.assertEqual((res.get("deletes_refused_cap", 0), res["docs_deleted"]), (0, 25))
            self.assertEqual(len(t.docs("file")), 56)
            self.assertEqual(fts_hits(t, "invented note number 3"), 0)
            for i in range(25, 30):                                         # 5 more: under the cap, just deleted
                (t.files_root / ("bulk/note-%02d.md" % i)).unlink()
            res = t.collect(["file"])
            self.assertEqual(res["docs_deleted"], 5)

    def test_a_deadline_stop_deletes_nothing(self):
        with Tree() as t:
            build_files(t)
            t.collect(["file"])
            n = len(t.docs("file"))
            (t.files_root / "notes/readme.txt").unlink()
            (t.files_root / "web/page.html").unlink()
            t.write(MUSIC + "/plan.md", PLAN + "\n## New\n\nA new section that only a finished run would index.\n")
            calls = {"n": 0}

            def passed(deadline):
                if deadline is None:
                    return False
                calls["n"] += 1
                return calls["n"] > 3                    # passes partway through the walk

            with mock.patch.object(C, "deadline_passed", passed):
                res = t.collect(["file"], deadline=datetime.now(zone()) + timedelta(hours=1))
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["incomplete"], ["file"])
            self.assertEqual(res.get("docs_deleted", 0), 0)
            self.assertEqual(len(t.docs("file")), n)
            res = t.collect(["file"], deadline=datetime.now(zone()) - timedelta(minutes=1))
            self.assertEqual((res["incomplete"], res.get("docs_deleted", 0)), (["file"], 0))
            self.assertEqual(L.main(["--source", "file", "--deadline", "25:00"]), 2)

    def test_gitleaks_missing_stores_nothing(self):
        with Tree() as t:
            build_files(t)
            with mock.patch.object(X, "SCANNER", X.scanner.Scanner(X.SCANNER.name, str(t.dir / "none"))):
                with self.assertRaises(X.SecretScanError):
                    t.collect(["file"])
                self.assertEqual(L.main(["--source", "file"]), 1)
            self.assertEqual(t.q("SELECT count(*) FROM documents")[0][0], 0)
            self.assertEqual(t.q("SELECT count(*) FROM chunks")[0][0], 0)
            self.assertEqual(t.q("SELECT ok FROM runs")[0][0], 0)
            self.assertEqual(list(C.P.staging.iterdir()), [])

    def test_a_planted_secret_is_redacted(self):
        with Tree() as t:
            t.write("CLAUDE.md", "# Root\n\nThe root file the access probe reads in this invented tree.\n")
            rnd = random.Random(3)
            pat = "ghp_" + "".join(rnd.choice(string.ascii_letters + string.digits) for _ in range(36))
            t.write("notes/setup.md", "# Setup\n\nThe invented token for the test is %s and nothing else.\n" % pat)
            res = t.collect(["file"])
            self.assertGreaterEqual(res["redactions"], 1)
            text = t.texts("file:notes/setup.md")[0]
            self.assertNotIn(pat, text)
            self.assertIn("[redacted: ", text)
            self.assertEqual(t.q("SELECT redactions FROM chunks WHERE doc_id='file:notes/setup.md'")[0][0], 1)


class TestCollector(unittest.TestCase):
    def test_everything_together_and_the_runs_row(self):
        RP.open_wall(self)
        with Tree() as t:
            build_all(t)
            page = types.ModuleType("hayfind.readers.pages")   # C's reader, stubbed: imported lazily through READERS
            page.SOURCES = ("page",)

            def scan(ctx):
                yield C.Doc(doc_id="page:https://reviews.example.net/grinder-x", source="page", title="Review",
                            date="2026-10-02", date_last="2026-10-02", path="https://reviews.example.net/grinder-x",
                            content_hash="h", source_key="k",
                            chunks=[C.ChunkIn(0, "Page: Review · https://reviews.example.net/grinder-x\nA review.",
                                              "2026-10-02")],
                            sessions=[SID1], extra={"url": "https://reviews.example.net/grinder-x"},
                            born=zoned("2026-10-02T03:31:00"))
            page.scan = scan
            with stub_module("hayfind.readers.pages", page):
                res = t.collect(None, verify_access=True)
            self.assertTrue(res["ok"], res)
            self.assertEqual(res["incomplete"], [])
            for s in installed(L.PROTECTED):
                self.assertEqual(res["access." + s], "ok", s)
            self.assertEqual(res["stores_copied"], 3)                        # forced: 1 Notes + 2 Reminders stores
            self.assertEqual({r[0] for r in t.q("SELECT DISTINCT source FROM documents")}, set(INSTALLED))
            run_id, kind, ok, stats = t.q("SELECT run_id, kind, ok, stats FROM runs")[0]
            self.assertEqual((kind, ok), ("collect", 1))
            stats = json.loads(stats)
            allowed = set(C.STAT_KEYS["collect"]) | {"incomplete", "docs_missing", "scan_readings", "scanned_by"}
            for k in stats:
                # "reader.": a converter without its wall, as when the suite runs in a sandbox of its own
                self.assertTrue(k in allowed or k.startswith(C.STAT_PREFIXES + ("reader.",)), k)
            self.assertEqual(t.q("SELECT value FROM meta WHERE key='index_gen'")[0][0], "1")
            self.assertTrue(t.q("SELECT value FROM meta WHERE key='last_collect_ok'"))
            self.assertEqual(fts_hits(t, "conical burr grinder"), 2)        # the wishlist and the eml
            # every extra holds only its source's keys, every document has a born time
            for src, extra, born in t.q("SELECT source, extra, born FROM documents"):
                keys = C.EXTRA_KEYS[src] if src in C.EXTRA_KEYS else rows_reader.READER.extra_keys   # the owner's
                self.assertLessEqual(set(json.loads(extra)) - {"kind"}, set(keys), src)
                self.assertTrue(born)

    def test_a_missing_reader_fails_the_run(self):
        with Tree() as t:
            with stub_module("hayfind.readers.pages", None):
                res = t.collect(["page"])
            self.assertFalse(res["ok"])
            self.assertEqual(res["incomplete"], ["page"])

    def test_already_running_and_main(self):
        with Tree() as t:
            build_notes(t)
            lock = L._lock()
            try:
                with self.assertRaises(L.AlreadyRunning):
                    t.collect(["note"])
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    self.assertEqual(L.main(["--source", "note"]), 0)
                self.assertEqual(err.getvalue(), "collect: already running, so this read nothing. Run it again when the "
                                                 "other run is done.\n")
            finally:
                os.close(lock)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(L.main(["collect", "--source", "notes", "--json"]), 0)
            self.assertEqual(json.loads(out.getvalue())["access.note"], "ok")
            self.assertEqual(L.main(["--source", "nonsense"]), 2)
            self.assertEqual(L.main(["--all", "--incremental"]), 2)
            self.assertEqual(L.main(["--limit", "0"]), 2)
            with mock.patch.object(C, "HOME", t.dir / "no-such-home"):
                self.assertEqual(L.main(["--source", "note"]), 3)

    def test_replace_doc(self):
        with Tree() as t:
            db = C.open_index()
            t.dbs.append(db)
            doc = C.Doc(doc_id="note:X", source="note", title="T", date="2026-10-01", date_last="2026-10-01", path="",
                        content_hash="h1", source_key="k1",
                        chunks=[C.ChunkIn(0, "Note: T · Notes · 2026-10-01\nfirst version text", "2026-10-01"),
                                C.ChunkIn(1, "Note: T · Notes · 2026-10-01\nsecond window text", "2026-10-01")],
                        extra={"folder": "Notes"}, born=zoned("2026-10-01T00:00:00"))
            self.assertEqual(L.replace_doc(db, doc), (2, 0))
            db.commit()
            first_seen = db.execute("SELECT first_seen FROM documents WHERE doc_id='note:X'").fetchone()[0]
            doc2 = C.Doc(doc_id="note:X", source="note", title="T2", date="2026-10-02", date_last="2026-10-02", path="",
                         content_hash="h2", source_key="k2",
                         chunks=[C.ChunkIn(0, "Note: T2 · Notes · 2026-10-02\nreplacement text", "2026-10-02")],
                         extra={"folder": "Notes"}, born=zoned("2026-10-01T00:00:00"))
            self.assertEqual(L.replace_doc(db, doc2), (1, 2))
            db.commit()
            self.assertEqual(db.execute("SELECT title, n_chunks, first_seen FROM documents").fetchall(),
                             [("T2", 1, first_seen)])
            self.assertEqual(db.execute("SELECT count(*) FROM fts").fetchone()[0], 1)
            self.assertEqual(db.execute("SELECT count(*) FROM fts WHERE fts MATCH 'first'").fetchone()[0], 0)
            bad = C.Doc(doc_id="note:Y", source="note", title="", date=None, date_last=None, path="",
                        content_hash="h", source_key="k", chunks=[C.ChunkIn(0, "x", None), C.ChunkIn(0, "y", None)],
                        born="2026")
            with self.assertRaises(sqlite3.IntegrityError):
                L.replace_doc(db, bad)                   # the second chunk breaks UNIQUE(doc_id, seq): the savepoint
            db.commit()                                  # rolls back the document and the first chunk too
            self.assertEqual(db.execute("SELECT count(*) FROM chunks WHERE doc_id='note:Y'").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM documents WHERE doc_id='note:Y'").fetchone()[0], 0)

    def test_access_probe_statuses(self):
        with Tree() as t:
            want = {"file": "ok", "convo": "missing", "purchase": "missing", "note": "missing", "reminder": "missing"}
            self.assertEqual(L.access_probe(installed(["file", "convo", "purchase", "note", "reminder", "page"])),
                             {k: v for k, v in want.items() if k in INSTALLED})   # a root that lists, nothing in it: ok
            build_all(t)
            t.write("NOTES.md", "# Notes\n\nA second root-level file of the invented tree.\n")
            self.assertEqual(set(L.access_probe(installed(["file", "convo", "purchase", "note", "reminder"])).values()),
                             {"ok"})
            real_lstat = os.lstat
            claude = str(t.files_root / "CLAUDE.md")

            def lstat(p, *a, **k):
                st = real_lstat(p, *a, **k)
                return FakeStat(st, st.st_flags | C.SF_DATALESS) if os.fsdecode(p) == claude else st

            with mock.patch.object(os, "lstat", lstat):                     # CLAUDE.md evicted: another file proves it
                self.assertEqual(L.access_probe(["file"]), {"file": "ok"})
            real_stat = os.stat
            refused = {str(t.files_root), str(t.rem)}

            def stat(p, *a, **k):                                           # TCC refuses even a stat of the root
                if isinstance(p, (str, bytes, os.PathLike)) and os.fsdecode(p) in refused:
                    raise PermissionError(errno.EPERM, "Operation not permitted", p)
                return real_stat(p, *a, **k)

            with mock.patch.object(os, "stat", stat):
                self.assertEqual(L.access_probe(["file", "reminder"]), {"file": "denied", "reminder": "denied"})


if __name__ == "__main__":
    unittest.main()
