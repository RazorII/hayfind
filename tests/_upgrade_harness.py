"""_upgrade_harness.py: from an installed 0.1.6 to this version, back to 0.1.6 and forward again, step by step.

test_v_upgrade_and_back runs the STEPS about the index, test_v_upgrade_settings those about the profile and
test_v_upgrade_folders those that follow docs/upgrading.md's part about going back with folders of every kind (three
files, so that each stays well under the runner's time limit). Each step is one thing a person does (or 0.1.6 does after
them) with a check of its own, on a throwaway home folder that starts from the same saved state, so a step that fails
says what broke and doesn't take the others with it.

- The old side is the real 0.1.6 wheel. OLD_WHEEL_VAR names the file; a file whose SHA-256 isn't the published one
  is refused. Nothing here downloads it: take it from the release page, or build it from the tag (`uv build
  --wheel` in a clean checkout of v0.1.6 gives the same bytes). Without it the steps skip and say so.
- The new side is a copy of this tree's package.
- Both run as an installed package does: their own libexec/hayfind on /usr/bin/python3, the embed and the server on
  the venv's Python, with only HOME pointing at the throwaway home, so the profile, the state folder and
  ~/Library/LaunchAgents are where setup puts them. Fake models, no mail, no network; tmutil and launchctl are
  stand-ins, so no job is ever loaded: a step that needs the index job starts the program its plist names, by hand.
- Whose answer it is, is checked for every command, search and job, in one place (World.answered_by): the program
  that ran, the server that is up and the code a job ran each have to be the asking version's own, told by their
  files. The server and the jobs run the deployed copy in the state folder, so a version that asks is deployed first.
- Everything indexed is invented and written here: two folders, two folders of conversations, and files no reader
  takes (a photo, a mind map). A folder, a folder of conversations, a folder's name and a folder that holds a marker
  file are left out from the start, in 0.1.6's own settings; what lies there may never be indexed or found, by either
  version.
- Going back follows docs/upgrading.md's commands. While it has none and nothing writes a file for going back yet, the
  harness uses its own; from then on a missing or renamed part fails.
- KEEP_VAR=1 keeps the home every step left, under <world>/kept/, and the step's message names it.

A step can wait for a unit that isn't built yet (Step.waits names keys of UNITS). It is written already, from the
plan; it skips, naming the unit, until every unit it waits for shows its sign in this tree (UNITS), and runs from then
on without anybody switching it on. A sign is the file or the line only that unit brings; if a unit comes under
another name its sign stays absent, the step stays on the list, and the list has to be empty before a release:

    /usr/bin/python3 -I -B tests/_upgrade_harness.py --waiting

prints the steps still waiting, one a line, and exits 1 while there is one (0: none). test_v_upgrade_and_back prints
the same list on every run. Under HAYFIND_RELEASE_STRICT=1 a missing wheel and a waiting step fail instead of skipping.

The files print the seconds each step took and their sum, since the suite's runner ends a file after its limit.

stdlib only; runs on /usr/bin/python3 3.9 and the venv's Python.
"""
from __future__ import annotations

import ast
import collections
import contextlib
import gzip
import hashlib
import io
import json
import os
import plistlib
import pwd
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PKG = (ROOT / "src" if (ROOT / "src" / "hayfind").is_dir() else ROOT) / "hayfind"
UPGRADING = ROOT / "docs" / "upgrading.md"

OLD = "0.1.6"
OLD_WHEEL_VAR = "HAYFIND_TEST_OLD_WHEEL"
KEEP_VAR = "HAYFIND_TEST_KEEP_HOME"
STRICT_VAR = "HAYFIND_RELEASE_STRICT"
OLD_WHEEL_SHA256 = "1bf23508c352d35ad7fed5fa6a515b06513c620146038202b659f2082a7c9059"
SYSTEM_PY = "/usr/bin/python3"
TEMP = ("/tmp/", "/private/tmp/", "/private/var/folders/")

# ---------------------------------------------------------------- the units a step can wait for


def _has(tree, rel):
    return (tree / rel).is_file()


def _says(tree, rel, pattern):
    try:
        return re.search(pattern, (tree / rel).read_text(encoding="utf-8")) is not None
    except OSError:
        return False


def _any_says(tree, pattern):
    return any(_says(tree, f.relative_to(tree), pattern) for f in sorted(Path(tree).rglob("*.py")))


def _built(tree, *lines):
    """True when every command line of `lines` is in newcommands.BODIES and none is in its list of unfinished ones."""
    lists = {"BODIES": {}, "UNFINISHED": {}}
    try:
        for node in ast.parse((tree / "newcommands.py").read_text(encoding="utf-8")).body:
            if isinstance(node, ast.Assign) and getattr(node.targets[0], "id", None) in lists:
                lists[node.targets[0].id] = ast.literal_eval(node.value)
    except (OSError, ValueError, SyntaxError):
        return False
    return all(n in lists["BODIES"] and n not in lists["UNFINISHED"] for n in lines)


Unit = collections.namedtuple("Unit", "what sign present")      # present(package folder) -> bool
UNITS = {
    "RU": Unit("the rules about folders", "locations.py", lambda p: _has(p, "locations.py")),
    "RC": Unit("reading by those rules", "readers/files.py imports `locations`",
               lambda p: _has(p, "readers/files.py")
               and _says(p, "readers/files.py", r"(?m)^\s*(from|import)\b.*\blocations\b")),
    "RW": Unit("the profile's writer and the file for going back", "profile_store.py",
               lambda p: _has(p, "profile_store.py")),
    "RP": Unit("the commands that change folders", "`exclude`, `locations include` and `config set` finished in "
               "newcommands.py", lambda p: _built(p, "exclude", "locations include", "config set")),
    "RR": Unit("the removal of what the settings leave out", "the search table's 'rebuild' in some module, a part of "
               "its clean-up", lambda p: _any_says(p, r"""['"]rebuild['"]""")),
    "RM": Unit("`hayfind apps`", "`apps off` finished in newcommands.py", lambda p: _built(p, "apps off")),
    "A1": Unit("an app that's off is hidden", "collect.py no longer says that its documents stay searchable",
               lambda p: _has(p, "collect.py")
               and not _says(p, "collect.py", r"sources \(its documents stay searchable\)")),
    "E1": Unit("the night hours", "`schedule set` finished in newcommands.py", lambda p: _built(p, "schedule set")),
    "N1a": Unit("the list of names", "readers/names.py", lambda p: _has(p, "readers/names.py")),
}


def missing_units(step, package=PKG):
    """The units `step` waits for that `package` doesn't have yet."""
    return [u for u in step.waits if not UNITS[u].present(Path(package))]


# ---------------------------------------------------------------- saying what failed


class StepFailed(AssertionError):
    """What a step found, in plain words."""


def need(ok, message):
    if not ok:
        raise StepFailed(message)


def names(ids, limit=8):
    ids = sorted(ids)
    return ", ".join(ids[:limit]) + (" and %d more" % (len(ids) - limit) if len(ids) > limit else "")


# ---------------------------------------------------------------- the invented files

KITCHEN, TRAVEL = "Documents/Kitchen", "Documents/Travel"
CHATS = ".claude/projects"
GARDEN, BAKERY = CHATS + "/-Users-example-garden", CHATS + "/-Users-example-bakery"
LEFT_OUT = KITCHEN + "/Old"
BROUGHT_BACK = LEFT_OUT + "/Pantry"
BY_NAME = "draft-*"

TEXTS = {
    KITCHEN + "/kettle.md": "# Kettle\n\nDescale the copper kettle with citric acid every second month.\n",
    KITCHEN + "/crock.txt": "The sauerkraut crock needs its water seal topped up on Fridays.\n",
    KITCHEN + "/burrs.html": "<html><head><title>Burrs</title></head><body><h1>Burrs</h1><p>Conical burrs hum "
                             "quieter than flat ones.</p></body></html>",
    KITCHEN + "/party.md": "# Party\n\nThe seating chart for the lantern party is in seating.smmx, the garland in "
                           "garland.jpg.\n",
    KITCHEN + "/draft-soup.txt": "Pumpkin soup draft: roast the hokkaido before blending it.\n",
    LEFT_OUT + "/attic.md": "# Attic\n\nThe fondue forks lie in the attic behind the skis.\n",
    BROUGHT_BACK + "/shelf.md": "# Shelf\n\nLentils and buckwheat stand on the pantry's lowest shelf.\n",
    TRAVEL + "/ferry.md": "# Ferry\n\nThe island ferry leaves pier seven at dawn.\n",
    TRAVEL + "/kettle.md": "# Camping stove\n\nThe camping stove burns spirit, never petrol.\n",
}
# a question for each document, of words only that one has
DOCX, PDF, EML = KITCHEN + "/tap.docx", KITCHEN + "/invoice.pdf", KITCHEN + "/order.eml"
CHAT_GARDEN, CHAT_BAKERY = GARDEN + "/tulips-0001.jsonl", BAKERY + "/sourdough-0001.jsonl"
FORGOTTEN = KITCHEN + "/crock.txt"
ASK = {
    KITCHEN + "/kettle.md": "descale copper kettle citric",
    KITCHEN + "/burrs.html": "conical burrs hum quieter",
    KITCHEN + "/party.md": "seating chart lantern party",
    KITCHEN + "/draft-soup.txt": "pumpkin hokkaido roast blending",
    LEFT_OUT + "/attic.md": "fondue forks attic skis",
    BROUGHT_BACK + "/shelf.md": "lentils buckwheat lowest shelf",
    TRAVEL + "/ferry.md": "island ferry pier dawn",
    TRAVEL + "/kettle.md": "camping stove spirit petrol",
    DOCX: "landlord tap drips monday",
    PDF: "invoice espresso grinder cash",
    EML: "parcel warehouse conical shipped",
    CHAT_GARDEN: "plant tulips centimetres deep",
    CHAT_BAKERY: "sourdough hydration percent dough",
}
FORGOTTEN_ASK = "sauerkraut crock seal fridays"

# left out in 0.1.6's settings from the start: a folder and a folder of conversations by path, a folder by its name, and
# one by a marker file in it, under a name of the person's own
CELLAR, LEDGER, SCRAP = KITCHEN + "/Cellar", CHATS + "/-Users-example-ledger", "scrap"
CLOSED, MARKER = KITCHEN + "/Closed", ".private"
NEVER = {       # file: (a word only it has, a question for it)
    CELLAR + "/bottles.md": ("riesling", "riesling bottles dusty rack"),
    LEDGER + "/ledger-0001.jsonl": ("piggybank", "piggybank coins counted"),
    TRAVEL + "/Notes/Scrap/visa.md": ("passport", "passport stamp blurry"),
    CLOSED + "/letter.md": ("quokka", "quokka sleeps garden"),
}
PLAIN = tuple(p for p in TEXTS if p.endswith((".md", ".txt")) and p != FORGOTTEN)


def docx_bytes(text):
    ns = "http://schemas.openxmlformats.org/"
    head = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", head + '<Types xmlns="%spackage/2006/content-types"><Default Extension='
                   '"rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Override PartName='
                   '"/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.'
                   'document.main+xml"/></Types>' % ns)
        z.writestr("_rels/.rels", head + '<Relationships xmlns="%spackage/2006/relationships"><Relationship Id="rId1" '
                   'Type="%sofficeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
                   '</Relationships>' % (ns, ns))
        z.writestr("word/document.xml", head + '<w:document xmlns:w="%swordprocessingml/2006/main"><w:body><w:p><w:r>'
                   '<w:t>%s</w:t></w:r></w:p></w:body></w:document>' % (ns, text))
    return buf.getvalue()


def pdf_bytes(text):
    content = "BT /F1 12 Tf 72 720 Td (%s) Tj ET" % text
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            "/Resources << /Font << /F1 5 0 R >> >> >>",
            "<< /Length %d >>\nstream\n%s\nendstream" % (len(content), content),
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offs = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += ("%d 0 obj\n%s\nendobj\n" % (i, o)).encode("ascii")
    xref = len(out)
    out += ("xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)).encode()
    out += b"".join(("%010d 00000 n \n" % o).encode() for o in offs)
    return out + ("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)).encode()


def chat_text(session, cwd, question, answer):
    rows = [{"type": kind, "message": {"role": kind, "content": content}, "timestamp": "2026-10-01T20:3%d:00.000Z" % n,
             "sessionId": session, "cwd": cwd, "isSidechain": False}
            for n, (kind, content) in enumerate((("user", question), ("assistant", [{"type": "text",
                                                                                     "text": answer}])))]
    return "".join(json.dumps(r) + "\n" for r in rows)


BINARY = {
    DOCX: docx_bytes("Dear landlord, the tap drips since Monday."),
    PDF: pdf_bytes("Invoice for the espresso grinder, paid in cash"),
    EML: b"From: Shop <orders@shop.example>\r\nTo: Tester <tester@example.org>\r\nDate: Thu, 01 Oct 2026 10:00:00 "
         b"+0100\r\nSubject: Your parcel has shipped\r\nMIME-Version: 1.0\r\nContent-Type: text/plain; "
         b"charset=utf-8\r\n\r\nThe conical parcel left our warehouse today.\r\n",
    CHAT_GARDEN: chat_text("tulips-0001", "/Users/example/garden", "How deep do I plant the tulips?",
                           "Fifteen centimetres.").encode(),
    CHAT_BAKERY: chat_text("sourdough-0001", "/Users/example/bakery", "Which hydration for the sourdough?",
                           "Seventy percent keeps the dough easy.").encode(),
    # no reader takes these two
    KITCHEN + "/garland.jpg": b"\xff\xd8\xff\xe0 not really a photo",
    KITCHEN + "/seating.smmx": b"PK not really a mind map",
}

BINARY.update({
    CELLAR + "/bottles.md": b"# Bottles\n\nThe riesling bottles stand in the dusty rack.\n",
    LEDGER + "/ledger-0001.jsonl": chat_text("ledger-0001", "/Users/example/ledger", "How many piggybank coins are "
                                             "left?", "Forty, counted twice.").encode(),
    TRAVEL + "/Notes/Scrap/visa.md": b"# Visa\n\nThe passport stamp came out blurry.\n",
    CLOSED + "/letter.md": b"# Animals\n\nThe quokka sleeps in the garden all day.\n",
    CLOSED + "/" + MARKER: b"",
})

# invented Notes and Reminders stores, where macOS keeps them; few entries, since the limit on deletes spares many
NOTE_WORDS = ("cinnamon", "marzipan", "nougat", "praline", "meringue", "strudel", "brioche", "fennel", "quince",
              "rhubarb")
REMINDER_WORDS = ("lavender", "oregano", "hyssop", "chervil", "lovage")
NOTES_STORE = "Library/Group Containers/group.com.apple.notes/NoteStore.sqlite"
REMINDERS_STORE = ("Library/Group Containers/group.com.apple.reminders/Container_v1/Stores/"
                   "Data-11111111-2222-3333-4444-555555555555.sqlite")
ICLOUD = "Library/Mobile Documents/com~apple~CloudDocs"
CHALET = ICLOUD + "/Trips/chalet.md"


def _field(number, payload):
    """One length-delimited protobuf field; `payload` is under 128 bytes."""
    return bytes([number << 3 | 2, len(payload)]) + payload


def note_blob(text):
    """A note's body as Notes stores it: gzipped protobuf, the text three messages deep."""
    return gzip.compress(b"\x08\x00" + _field(2, b"\x08\x01" + _field(3, _field(2, text.encode()) + b"\x18\x05")))


def write_stores(w):
    for rel in (NOTES_STORE, REMINDERS_STORE):
        (w.home / rel).parent.mkdir(parents=True, exist_ok=True)
    with contextlib.closing(sqlite3.connect(str(w.home / NOTES_STORE))) as db:
        db.execute("CREATE TABLE ZICCLOUDSYNCINGOBJECT (Z_PK INTEGER PRIMARY KEY, ZIDENTIFIER TEXT, ZTITLE1 TEXT, "
                   "ZTITLE2 TEXT, ZFOLDER INTEGER, ZMODIFICATIONDATE1 REAL, ZCREATIONDATE3 REAL, ZCREATIONDATE1 REAL, "
                   "ZISPASSWORDPROTECTED INTEGER, ZMARKEDFORDELETION INTEGER, ZNOTEDATA INTEGER)")
        db.execute("CREATE TABLE ZICNOTEDATA (Z_PK INTEGER PRIMARY KEY, ZDATA BLOB)")
        db.execute("INSERT INTO ZICCLOUDSYNCINGOBJECT (Z_PK, ZTITLE2) VALUES (1, 'Notes')")
        for n, word in enumerate(NOTE_WORDS):
            db.execute("INSERT INTO ZICNOTEDATA VALUES (?, ?)",
                       (1000 + n, note_blob("Baking %d\nThe %s goes in last." % (n, word))))
            db.execute("INSERT INTO ZICCLOUDSYNCINGOBJECT (Z_PK, ZIDENTIFIER, ZTITLE1, ZFOLDER, ZMODIFICATIONDATE1, "
                       "ZCREATIONDATE3, ZISPASSWORDPROTECTED, ZMARKEDFORDELETION, ZNOTEDATA) "
                       "VALUES (?, ?, ?, 1, 8e8, 8e8, 0, 0, ?)", (10 + n, "NOTE-%04d" % n, "Baking %d" % n, 1000 + n))
        db.commit()
    with contextlib.closing(sqlite3.connect(str(w.home / REMINDERS_STORE))) as db:
        db.execute("CREATE TABLE ZREMCDREMINDER (Z_PK INTEGER PRIMARY KEY, ZCKIDENTIFIER TEXT, ZTITLE TEXT, ZNOTES "
                   "TEXT, ZCOMPLETED INTEGER, ZCREATIONDATE REAL, ZLASTMODIFIEDDATE REAL, ZDUEDATE REAL, "
                   "ZCOMPLETIONDATE REAL, ZLIST INTEGER, ZMARKEDFORDELETION INTEGER)")
        db.execute("CREATE TABLE ZREMCDBASELIST (Z_PK INTEGER PRIMARY KEY, ZNAME TEXT)")
        db.execute("INSERT INTO ZREMCDBASELIST VALUES (1, 'Garden')")
        db.executemany("INSERT INTO ZREMCDREMINDER VALUES (?, ?, ?, NULL, 0, 8e8, 8e8, NULL, NULL, 1, 0)",
                       [(n + 1, "REM-%d" % n, "Water the %s" % word) for n, word in enumerate(REMINDER_WORDS)])
        db.commit()


TMUTIL = '#!/bin/bash\n[ "$1" = isexcluded ] && echo "[Excluded]    $2"\nexit 0\n'
LAUNCHCTL = '#!/bin/bash\n[ "$1" = print ] && exit 113\nexit 0\n'        # nothing is loaded, every load succeeds


# ---------------------------------------------------------------- the two versions


class Result(object):
    def __init__(self, side, what, r):
        self.side, self.what, self.rc, self.out, self.err = side, what, r.returncode, r.stdout, r.stderr

    def tail(self):
        lines = (self.err.strip() or self.out.strip() or "(no output)").splitlines()
        telling = [x for x in lines if re.search(r"refused|error|fail|can't|newer", x, re.I)]
        return " | ".join((telling or lines)[-4:])[-900:]

    def ok(self, *also):
        """The result; StepFailed when the command failed (`also`: exit codes that are fine here too)."""
        need(self.rc in (0,) + also, "%s's `hayfind %s` failed (exit %d): %s" % (self.side.name, self.what, self.rc,
                                                                                  self.tail()))
        return self

    def json(self):
        try:
            return json.loads(self.out)
        except ValueError:
            raise StepFailed("%s's `hayfind %s` printed no JSON (exit %d): %s" % (self.side.name, self.what, self.rc,
                                                                                   self.tail()))


class Side(object):
    """One version of hayfind, as installed, on the world's home."""

    def __init__(self, world, name, package):
        self.world, self.name, self.package = world, name, Path(package)

    def _run(self, argv, what, **env):
        """Run one of this version's programs. The only way the harness runs any, so the only place that has to ask
        whose answer it got."""
        if self.world.server_owner() not in (None, self):
            self.world.end_server()
        jobs = self.world.job_starts()
        # a session of its own: no /dev/tty, so a command that asks there refuses instead of waiting for an answer
        r = Result(self, what, self.world.start(argv, **env))
        for part, owner in self.world.answered_by(argv, r, jobs):
            need(owner is self, "a mix-up of versions, so the answer proves nothing: %s's `hayfind %s` was answered by "
                                "%s of %s" % (self.name, what, part, owner.name if owner else "no version known here"))
        return r

    def cli(self, *args, **env):
        return self._run([SYSTEM_PY, "-I", "-B", self.package / "libexec" / "hayfind"] + list(args),
                         " ".join(str(a) for a in args), **env)

    def asks(self, *args):
        """A command the server answers. The server runs the deployed code, so this version is deployed first."""
        if self.world.owner(self.world.state / "code") is not self:
            self.world.end_server()
            self.cli("deploy").ok()
        return self.cli(*args)

    def schema(self):
        """{key: {type, enum, default}} of every setting this version knows."""
        code = ("import json, os, sys; sys.path.insert(0, os.path.dirname(os.path.dirname(sys.argv[1])))\n"
                "from hayfind import config\n"
                "print(json.dumps({k: {'type': '|'.join(f.types), 'enum': f.enum and list(f.enum),\n"
                "                      'default': f.default} for k, f in config.SCHEMA.items()}, default=str))")
        return self._run([SYSTEM_PY, "-I", "-B", "-c", code, self.package / "config.py"], "(its settings)").ok().json()

    def setup(self, *args):
        return self.cli("setup", *args).ok()

    def collect(self, how="--incremental"):
        return self.cli("collect", how, "--json").ok().json()

    def embed(self):
        """Embed what has no vector yet; how many texts that was. The server goes first: it holds the GPU."""
        self.world.end_server()
        r = self._run([sys.executable, "-I", "-B", self.package / "libexec" / "hayfind-run", "embed", "run", "--model",
                       "main", "--incremental", "--wait-gpu", "1"], "embed run").ok()
        m = re.search(r"(\d+) texts? to embed", r.out + r.err)
        need(m or "nothing to embed" in r.out + r.err,
             "%s's embed doesn't say how many texts it embedded: %s" % (self.name, r.tail()))
        return int(m.group(1)) if m else 0

    def ask(self, question, *flags):
        r = self.asks("search", question, "--json", "--asker", "test", "--initiator", "claude", *flags).ok(1)
        d = r.json()
        need(d.get("ok"), "%s couldn't search for %r: %s" % (self.name, question, r.tail()))
        need(d.get("search_id"), "%s doesn't log its searches: %s" % (self.name, "; ".join(d.get("notes") or [])))
        return d

    def finds(self, question, *flags):
        return [hit["doc_id"] for hit in self.ask(question, *flags).get("results") or []]

    def stop(self):
        self.cli("server", "stop")
        self.world.server_gone()

    def tick(self, plist=None, **env):
        """The index job once, as launchd would start it from the installed plist, on an idle Mac on power."""
        with open(str(plist or self.world.plist("index")), "rb") as f:
            job = plistlib.load(f)
        argv = job["ProgramArguments"]
        need(argv and os.path.realpath(argv[-1]).startswith(self.world.root + os.sep),
             "the installed index job runs %s, outside the throwaway folder" % argv)
        fakes = dict(job.get("EnvironmentVariables") or {})
        fakes.update({"HAYFIND_FAKE_IDLE": "3600", "HAYFIND_FAKE_THERMAL": "nominal", "HAYFIND_FAKE_PRESSURE": "normal",
                      "HAYFIND_FAKE_FREE_GIB": "40", "HAYFIND_FAKE_PEAK_GIB": "4", "HAYFIND_FAKE_SEARCH": "0",
                      "HAYFIND_FAKE_NOW": "14:00"})
        fakes.update(env)
        self.world.end_server()                                  # it holds the GPU
        r = self._run(argv, "(the index job)", **fakes)
        if r.rc:                                                 # what went wrong is in the job's own log
            for log in sorted((self.world.state / "logs").glob("job-*.log"))[-1:]:
                r.err += "\n" + "\n".join(log.read_text(encoding="utf-8", errors="replace").splitlines()[-40:])
        self.world.server_gone()
        return r


# ---------------------------------------------------------------- the throwaway home


class World(object):
    def __init__(self, wheel, version=OLD):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="hf-up-", dir="/tmp"))      # short: socket paths
        need(self.root.startswith(TEMP), "the throwaway folder isn't in a temp folder: %s" % self.root)
        self.keep = os.environ.get(KEEP_VAR) == "1"
        self.home = Path(self.root) / "home"
        self.state = self.home / ".hayfind"
        self.profile = self.home / ".config" / "hayfind" / "profile.json"
        for d in ("home", "bin", "gpu", "saved", "kept"):
            os.mkdir(os.path.join(self.root, d), 0o700)
        for name, text in (("tmutil", TMUTIL), ("launchctl", LAUNCHCTL)):
            p = Path(self.root) / "bin" / name
            p.write_text(text)
            p.chmod(0o755)
        old, new = Path(self.root) / version, Path(self.root) / "new"
        with zipfile.ZipFile(str(wheel)) as z:
            z.extractall(str(old))
        shutil.copytree(str(PKG), str(new / "hayfind"), ignore=shutil.ignore_patterns("__pycache__", "*.pyc",
                                                                                     ".DS_Store"))
        self._open_wall(new / "hayfind" / "readers" / "runner.py")
        self.old = Side(self, version, old / "hayfind")
        self.new = Side(self, "this version", new / "hayfind")
        self.files = {side: self._hashes(side.package) for side in (self.old, self.new)}
        need(self.files[self.old] != self.files[self.new], "the wheel and this tree hold the same package")

    def _open_wall(self, runner):
        """No sandbox starts in another: where the suite runs in one, this version's copy starts its readers' processes
        without theirs, each with its own reader as ever. Elsewhere it is left as it is."""
        wall = "/usr/bin/sandbox-exec"
        if subprocess.run([wall, "-p", "(version 1)(allow default)", "/usr/bin/true"],
                          stderr=subprocess.DEVNULL).returncode == 0:
            return
        p, line = Path(self.root) / "bin" / "open-wall", 'SANDBOX_EXEC = "%s"\n'
        p.write_text('#!/bin/sh\nshift 2\nexec "$@"\n')
        p.chmod(0o755)
        text = runner.read_text(encoding="utf-8")
        need(text.count(line % wall) == 1, "readers/runner.py names sandbox-exec another way")
        runner.write_text(text.replace(line % wall, line % p), encoding="utf-8")

    def env(self, **more):
        root = Path(self.root)
        need(os.path.realpath(str(self.home)) != os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir),
             "refused: the home of this run is the account's own")
        e = {"HOME": str(self.home), "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8",
             "PYTHONDONTWRITEBYTECODE": "1", "HAYFIND_FAKE_MODELS": "1", "HAYFIND_DRY_MAIL": "1",
             "HAYFIND_NO_AUTODEPLOY": "1", "HAYFIND_NO_LAUNCHD": "1", "HAYFIND_FAKE_MEMSIZE_GB": "64",
             "HAYFIND_FAKE_FREE_GB": "40", "HAYFIND_FAKE_BATTERY": "0", "HAYFIND_GPU_DIR": str(root / "gpu"),
             "HAYFIND_VENV_PYTHON": sys.executable, "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
             "_HAYFIND_TMUTIL": str(root / "bin" / "tmutil"), "_HAYFIND_LAUNCHCTL": str(root / "bin" / "launchctl")}
        e.update(more)
        return e

    def start(self, argv, **env):
        return subprocess.run([str(a) for a in argv], env=self.env(**env), cwd=str(self.home), stdin=subprocess.DEVNULL,
                              start_new_session=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=240)

    # ------------------------------------------------------------ whose answer it is

    @staticmethod
    def _hashes(package):
        return {"hayfind/" + f.relative_to(package).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest()
                for f in package.rglob("*") if f.is_file() and "__pycache__" not in f.parts}

    def owner(self, code):
        """The side whose package the deployed folder `code` copies, by the hashes in its record; None: neither."""
        try:
            sources = json.loads((Path(code) / "DEPLOYED.json").read_text(encoding="utf-8"))["sources"]
        except (OSError, ValueError, KeyError, TypeError):
            return None
        mine = {k: v for k, v in sources.items() if k.startswith("hayfind/")}
        if mine != self._hashes(Path(os.path.realpath(str(code))) / "hayfind"):
            return None
        return next((side for side, files in self.files.items() if files == mine), None)

    def installed(self, side):
        """The side whose files are in the folder `side` runs from; None: neither's."""
        now = self._hashes(side.package)
        return next((s for s, files in self.files.items() if files == now), None)

    def server_owner(self):
        """The side whose code the running server holds; None without a server, False for one nobody here deployed."""
        try:
            info = json.loads((self.state / "run" / "server.json").read_text(encoding="utf-8"))
            os.kill(int(info["pid"]), 0)
        except (OSError, ValueError, KeyError, TypeError):
            return None
        for code in self.state.glob("code-*"):
            with contextlib.suppress(OSError, ValueError):
                made = json.loads((code / "DEPLOYED.json").read_text(encoding="utf-8"))
                if made.get("tree_hash") == info.get("tree_hash"):
                    return self.owner(code) or False
        return False

    def job_starts(self):
        """The code folders the index job's log says it ran, one an entry."""
        return [m for log in sorted((self.state / "logs").glob("job-*.log"))
                for m in re.findall(r" start \(code (code-[\w-]+)", log.read_text(encoding="utf-8", errors="replace"))]

    def answered_by(self, argv, r, jobs):
        """[(what answered, its side)] for a program that has just ended: every version with a hand in the answer."""
        argv = [os.path.realpath(str(a)) for a in argv if os.path.isabs(str(a))]
        ran = [self.installed(side) for side in (self.old, self.new) for a in argv
               if a.startswith(str(side.package) + os.sep)]
        ran += [self.owner(os.path.join(str(self.state), a[len(str(self.state)) + 1:].split(os.sep)[0])) for a in argv
                if a.startswith(str(self.state / "code"))]
        out = [("the program", side) for side in ran or [None]]
        server = self.server_owner()
        via = re.search(r'"via": "(direct|launchd)"', r.out)
        if server is not None or via:
            out.append(("the server", server or None))
        if any(a.endswith("/run_job.sh") for a in argv):
            out.append(("the deployed code", self.owner(self.state / "code")))
            out += [("the code its log names", self.owner(self.state / c)) for c in self.job_starts()[len(jobs):]]
        return out

    # ------------------------------------------------------------ files

    def write(self, rel, data):
        p = self.home / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data.encode("utf-8") if isinstance(data, str) else data)
        return p

    def write_documents(self):
        for rel, data in list(TEXTS.items()) + list(BINARY.items()):
            self.write(rel, data)

    def settings(self):
        return json.loads(self.profile.read_text(encoding="utf-8"))

    def edit_settings(self, change):
        """The profile changed by hand, as in an editor: change(settings) edits the dict."""
        d = self.settings()
        change(d)
        self.profile.write_text(json.dumps(d, indent=2) + "\n", encoding="utf-8")

    def plist(self, kind):
        found = sorted((self.home / "Library" / "LaunchAgents").glob("*.%s.plist" % kind))
        need(len(found) == 1, "%d LaunchAgents end in .%s.plist, not one" % (len(found), kind))
        return found[0]

    # ------------------------------------------------------------ the index, read as a file

    def rows(self, sql, args=(), db="index.db"):
        c = sqlite3.connect("file:%s?mode=ro" % (self.state / db), uri=True)
        try:
            return c.execute(sql, args).fetchall()
        finally:
            c.close()

    def ids(self):
        return {r[0] for r in self.rows("SELECT doc_id FROM documents")}

    def chunks(self, doc_id):
        return [r[0] for r in self.rows("SELECT text FROM chunks WHERE doc_id=? ORDER BY seq", (doc_id,))]

    def marks(self):
        return sorted(self.rows("SELECT search_id, outcome, doc_ids FROM outcomes WHERE outcome='used'", db="log.db"))

    # ------------------------------------------------------------ the server, saved states

    def server_gone(self):
        """Wait until the server this home's searches started has ended; end it when it doesn't."""
        try:
            pid = int(json.loads((self.state / "run" / "server.json").read_text()).get("pid"))
        except (OSError, ValueError, TypeError, AttributeError):
            return
        for n in range(150):
            try:
                os.kill(pid, 0 if n < 100 else signal.SIGTERM if n < 140 else signal.SIGKILL)
            except OSError:
                return
            time.sleep(0.05)

    def end_server(self):
        """The server ended, whichever version started it: a home is only copied or replaced without one."""
        if (self.state / "run" / "server.json").exists():
            self.start([SYSTEM_PY, "-I", "-B", self.new.package / "libexec" / "hayfind", "server", "stop"])
            self.server_gone()

    def save(self, name):
        shutil.copytree(str(self.home), os.path.join(self.root, "saved", name), symlinks=True)

    def restore(self, name):
        """The home as it was saved, at the same path (the index holds full paths), its files' dates too."""
        shutil.rmtree(str(self.home))
        shutil.copytree(os.path.join(self.root, "saved", name), str(self.home), symlinks=True)

    def empty(self):
        shutil.rmtree(str(self.home))
        self.home.mkdir(0o700)
        self.write_documents()

    def close(self):
        with contextlib.suppress(Exception):
            self.end_server()
        if not self.keep:
            shutil.rmtree(self.root, ignore_errors=True)


def check_wheel(path, var=OLD_WHEEL_VAR, version=OLD, sha256=OLD_WHEEL_SHA256):
    """The wheel of `version` at `path`, which `var` names, after its SHA-256 matched the published one."""
    try:
        got = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    except OSError as e:
        raise StepFailed("%s names %s, which can't be read: %s" % (var, path, e.strerror))
    need(got == sha256, "%s names %s, which isn't the published %s wheel: its SHA-256 is %s, not %s"
         % (var, path, version, got, sha256))
    return path


# ---------------------------------------------------------------- what the steps share


def leave_out(d):
    """What the person leaves out from the start, typed into the profile: NEVER's folders."""
    if "locations" in d:                                         # a version whose setup writes the new list
        d["locations"] += [{"path": "~/" + p, "index": False} for p in (CELLAR, LEDGER)]
    else:
        d.setdefault("exclude", {})["paths"] = ["~/" + p for p in (CELLAR, LEDGER)]
    d.setdefault("exclude", {})["dir_names"] = [SCRAP]
    d["exclude"]["marker_file"] = MARKER


def first_install(w, side):
    """A Mac where `side` is the first hayfind: setup, everything collected and embedded. {file: its id}."""
    w.empty()
    home = str(w.home)
    side.setup("--root", os.path.join(home, KITCHEN), "--root", os.path.join(home, TRAVEL))
    w.edit_settings(leave_out)
    side.collect("--all")
    side.embed()
    ids = {}
    for rel, question in ASK.items():
        found = side.finds(question)
        need(found, "%s finds nothing for %r right after its own first index" % (side.name, question))
        ids[rel] = found[0]
        w.order[rel] = found
    never_found(w, side)
    need(len(set(ids.values())) == len(ASK), "two documents share an id in %s's first index: %s" % (side.name, ids))
    return ids


def build(w):
    """The two states most steps start from: `old`, an index 0.1.6 made, with a document marked as used and one
    forgotten; `new`, the same after the upgrade (setup, the collects, the embed). Sets w.doc ({file: id}),
    w.old_facts and w.new_facts."""
    w.order = {}
    w.doc = first_install(w, w.old)
    w.old_order = dict(w.order)
    crock = w.old.finds(FORGOTTEN_ASK)[0]
    w.forgotten = crock
    w.old.asks("forget", crock, "--json").ok()
    hit = w.old.ask(ASK[KITCHEN + "/kettle.md"])
    w.old.asks("mark", str(hit["search_id"]), "used", "1", "--json").ok()
    w.old.stop()
    w.old_facts = facts(w)
    w.save("old")


def upgraded(w):
    """The home after the upgrade, made once: `new`."""
    if not os.path.isdir(os.path.join(w.root, "saved", "new")):
        w.restore("old")
        w.new.setup("--load", "all")
        w.new.collect()
        w.upgrade_embedded = w.new.embed()
        w.new.stop()
        w.save("new")
    w.restore("new")


def facts(w):
    return {"ids": w.ids(), "plain": {rel: w.chunks(w.doc[rel]) for rel in PLAIN}, "marks": w.marks(),
            "chunks": w.rows("SELECT count(*) FROM chunks")[0][0]}


def same_documents(w, side, before, less=(), more=()):
    """The index holds the documents of `before`, under the same ids: none gone but `less`, none new but `more`."""
    never_indexed(w, side)
    now, want = w.ids(), (set(before["ids"]) - set(less)) | set(more)
    gone, new = want - now, now - want
    need(not (gone and new), "after %s's collect documents have other ids than before: %s are gone, %s are new"
         % (side.name, names(gone), names(new)))
    need(not gone, "after %s's collect documents are gone from the index: %s" % (side.name, names(gone)))
    need(not new, "after %s's collect the index holds documents it shouldn't: %s" % (side.name, names(new)))


def never_indexed(w, side):
    for rel, (word, _) in NEVER.items():
        rows = w.rows("SELECT DISTINCT doc_id FROM chunks WHERE text LIKE ?", ("%" + word + "%",))
        need(not rows, "%s indexed %s (%s), which 0.1.6's settings leave out"
             % (side.name, rel, names(r[0] for r in rows)))


def never_found(w, side):
    for rel, (word, question) in NEVER.items():
        for f in ((), ("--exact",)):
            hits = [h["doc_id"] for h in side.ask(question, *f).get("results") or []
                    if Path(rel).stem in h["doc_id"] or word in json.dumps(h)]
            need(not hits, "%s finds %s (%s), which 0.1.6's settings leave out" % (side.name, rel, names(hits)))


def finds_all(side, w, but=(), full="full"):
    """Every document but `but` answers its question; a note and a conversation in every kind of search. What the
    settings left out from the start is found by none. `full`: how a full one is answered (fast without a reranker)."""
    never_found(w, side)
    for rel, question in ASK.items():
        if rel in but:
            continue
        for f in ((), ("--fast",), ("--exact",)) if rel in (KITCHEN + "/kettle.md", CHAT_BAKERY) else ((),):
            d = side.ask(question, *f)
            got, want = [h["doc_id"] for h in d.get("results") or []], w.doc[rel]
            mode = f[0][2:] if f else full
            need(want in got, "%s's %s search for %r doesn't find %s; it finds %s" % (side.name, mode, question, want,
                                                                                     names(got) or "nothing"))
            need(d.get("mode_used") == mode, "%s answers a %s search as a %s one: %s"
                 % (side.name, mode, d.get("mode_used"), "; ".join(d.get("notes") or [])))


def finds_not(side, w, rels, why):
    for rel in rels:
        need(w.doc[rel] not in side.finds(ASK[rel]) + side.finds(ASK[rel], "--exact"),
             "%s finds %s, %s" % (side.name, w.doc[rel], why))


def add_note(w, name, word):
    """A new note in the first folder; (its id, a question only it answers)."""
    w.write("%s/%s.md" % (KITCHEN, name), "# %s\n\nThe %s recipe wants cardamom and patience.\n" % (name.title(), word))
    return "file:%s.md" % name, "%s cardamom patience" % word


def indexes(w, side, note):
    """`side` collects, embeds and then finds `note` (add_note's answer)."""
    side.collect()
    side.embed()
    need(note[0] in side.finds(note[1]), "%s collected and embedded, and doesn't find the new note %s" % (side.name,
                                                                                                          note[0]))


GOING_BACK = "### Going back to 0.1.6"
UV_LINE = "uv tool install --force --python 3.14 hayfind==0.1.6"
SETUP_LINE = "hayfind setup --load all"
DELETES_LINE = "hayfind collect --source file --allow-deletes"


def going_back_lines(package=PKG, guide=UPGRADING):
    """The commands docs/upgrading.md gives for going back; None while it has no such part and doesn't need one, since
    nothing writes the file for going back yet."""
    try:
        text = guide.read_text(encoding="utf-8")
    except OSError:
        text = ""
    if "\n%s\n" % GOING_BACK not in text:
        need(not UNITS["RW"].present(Path(package)),
             "docs/upgrading.md has no part %r, so nobody learns how to go back" % GOING_BACK)
        return None
    m = re.search(r"\n```[a-z]*\n(.*?)\n```", re.split(r"\n#+ ", text.split("\n%s\n" % GOING_BACK, 1)[1])[0], re.S)
    lines = [line for line in m.group(1).splitlines() if line.strip()] if m else []
    need(len(lines) == 4 and lines[1:] == [UV_LINE, SETUP_LINE, DELETES_LINE]
         and re.match(r"cp ~/\.hayfind/\S+ ~/\.config/hayfind/profile\.json$", lines[0]),
         "docs/upgrading.md's commands for going back aren't the four this harness follows: %s" % lines)
    return lines


def go_back(w):
    """Back to 0.1.6 as docs/upgrading.md's text says, its commands run as printed; before the text is there, the last
    two of them, but for the one that takes out what the old version can't read: no step here has such a file, and
    test_v_upgrade_kinds runs it. The uv line stands for the switch to the unzipped wheel. The file to
    copy is the one the text names, whatever else the state folder keeps. The first line is left out only when that
    file isn't there, as the text allows, and it has to be there once the folder list was moved."""
    w.new.stop()
    lines = going_back_lines()
    kept = lines and Path(str(w.home) + lines[0].split()[1][1:])
    if kept and kept.is_file():
        r = w.start(["/bin/sh", "-c", lines[0]])
        need(r.returncode == 0, "the text's `%s` failed: %s" % (lines[0], r.stderr.strip()))
    else:
        need(w.settings().get("contract_version") == 1,
             "the folder list was moved, 0.1.6 can't read the profile, and the file for going back isn't there")
    w.old.setup("--load", "all")


def this_writes(w):
    """A command of this version that writes the profile, whatever it holds now: a value that is there already isn't
    written again."""
    w.new.cli("profile", "set-reranker", "on").ok()
    w.new.cli("profile", "set-reranker", "off").ok()


def go_forward(w):
    w.old.stop()
    w.new.setup("--load", "all")


def value(settings, key, default=None):
    for part in key.split("."):
        if not isinstance(settings, dict) or part not in settings:
            return default
        settings = settings[part]
    return settings


def known_to_old(w):
    """{key: value} of the profile as it is, for every setting 0.1.6 knows; its default where the profile has none."""
    d, out = w.settings(), {}
    for key, f in w.old.schema().items():
        if "<" not in key and "object" not in f["type"].split("|"):
            out[key] = value(d, key, f["default"])
    for part in ("sources", "tools", "readers", "pools"):        # these hold names of the person's own
        out[part] = d.get(part) or {}
    return out


# about folders: 0.1.6 gets them in its own form (roots, exclude.paths), or not at all, as the text says
FOLDER_KEYS = {"locations", "id_roots", "exclude.patterns"}
OTHER_VALUES = {"schedule.night": "23:00-07:00", "order.first": ["~/Work", "notes"]}


def other_values(w):
    """{key: a value that isn't its default} for every setting this version knows and 0.1.6 doesn't, but FOLDER_KEYS."""
    had, now = w.old.schema(), w.new.schema()
    need(FOLDER_KEYS <= set(now), "this version has no setting %s: name the settings about folders in FOLDER_KEYS"
         % names(FOLDER_KEYS - set(now)))
    out = {}
    for key, f in now.items():
        if key in had or key in FOLDER_KEYS or "object" in f["type"].split("|"):
            continue
        others = [v for v in f["enum"] or () if v not in (None, f["default"])]
        if key in OTHER_VALUES:
            out[key] = OTHER_VALUES[key]
        elif f["type"] == "bool":
            out[key] = not f["default"]
        else:
            need(others, "the setting %s is new, and this step has no value to try: add one to OTHER_VALUES" % key)
            out[key] = others[0]
    need(out, "this version has no setting 0.1.6 doesn't know, so this step checks nothing")
    return out


# ---------------------------------------------------------------- the steps

INDEX, SETTINGS, FOLDERS = "the index", "the profile", "the folders"           # a test file for each
Step = collections.namedtuple("Step", "name text waits run part")
STEPS = []


def step(part, text, *waits):
    def add(f):
        STEPS.append(Step(f.__name__, text, waits, f, part))
        return f
    return add


@step(INDEX,
      "this version's server searches an index 0.1.6 made, before any collect")
def old_index_before_any_collect(w):
    w.restore("old")
    finds_all(w.new, w)
    for rel, question in ASK.items():
        got, was = w.new.finds(question), [i for i in w.old_order[rel] if i != w.forgotten]
        need(got[:len(was)] == was, "for %r this version's answers stand in another order: %s; 0.1.6's: %s"
             % (question, got, was))
    finds_not_forgotten(w, w.new)
    shown = w.new.asks("show", w.doc[KITCHEN + "/kettle.md"], "--json").ok()
    need("citric" in shown.out, "this version's `show` doesn't give the text of a document 0.1.6 indexed")
    w.new.cli("status", "--json", "--no-scan").ok()
    same_documents(w, w.new, w.old_facts)


def finds_not_forgotten(w, side):
    need(w.forgotten not in w.ids() and w.forgotten not in side.finds(FORGOTTEN_ASK, "--exact"),
         "%s, forgotten under %s, is back in %s" % (w.forgotten, OLD, side.name))


@step(INDEX,
      "the upgrade keeps every document, its id, its vectors, the marks and what was forgotten")
def upgrade_keeps_everything(w):
    upgraded(w)
    same_documents(w, w.new, w.old_facts)
    now = facts(w)
    for rel in PLAIN:
        need(now["plain"][rel] == w.old_facts["plain"][rel],
             "the upgrade changed the indexed text of %s, whose file is the same" % w.doc[rel])
    need(now["marks"] == w.old_facts["marks"] and now["marks"],
         "the mark set under %s is gone after the upgrade" % OLD)
    need(w.upgrade_embedded == 0, "the upgrade embeds texts again that didn't change: %d of %d"
         % (w.upgrade_embedded, w.old_facts["chunks"]))
    finds_not_forgotten(w, w.new)
    finds_all(w.new, w)
    w.new.collect("--all")                                       # every file read again, not only the changed ones
    same_documents(w, w.new, w.old_facts)
    finds_not_forgotten(w, w.new)


@step(INDEX,
      "0.1.6 collects, embeds and searches on an index this version has written")
def old_works_on_new_index(w):
    upgraded(w)
    first = add_note(w, "saffron", "saffron")
    indexes(w, w.new, first)
    w.new.stop()
    before = facts(w)
    finds_all(w.old, w)                                          # 0.1.6's server before its own collect
    need(first[0] in w.old.finds(first[1]), "0.1.6 doesn't find %s, which this version indexed" % first[0])
    second = add_note(w, "tamarind", "tamarind")
    w.old.collect()
    texts = w.old.embed()
    need(texts == len(w.chunks(second[0])), "0.1.6 embeds %d texts after this version's embed (there are %d), not only "
         "the new note's %d" % (texts, before["chunks"], len(w.chunks(second[0]))))
    same_documents(w, w.old, before, more=[second[0]])
    need(second[0] in w.old.finds(second[1]), "0.1.6 doesn't find %s, which it just indexed" % second[0])
    w.old.collect("--all")
    same_documents(w, w.old, before, more=[second[0]])
    finds_not_forgotten(w, w.old)
    w.old.cli("status", "--json", "--no-scan").ok()


@step(INDEX,
      "0.1.6 forgets one document this version wrote and drops another whose file is gone, and both stay gone")
def old_removes_what_this_wrote(w):
    upgraded(w)
    notes = [add_note(w, n, n) for n in ("saffron", "sesame", "tamarind")]
    w.new.collect()
    w.new.embed()
    ferry = w.doc[TRAVEL + "/ferry.md"]
    hit = w.new.ask(ASK[KITCHEN + "/burrs.html"])
    w.new.asks("mark", str(hit["search_id"]), "used", "1", "--json").ok()
    w.new.asks("forget", ferry, "--json").ok()
    go_back(w)
    need(len(w.marks()) == 2, "0.1.6 has %d of 2 marks, one of them set by this version" % len(w.marks()))
    w.old.collect("--all")
    need(ferry not in w.ids(), "%s, forgotten under this version, is back in 0.1.6" % ferry)
    w.old.asks("forget", notes[0][0], "--json").ok()
    (w.home / KITCHEN / "sesame.md").unlink()
    w.old.collect()
    w.old.embed()
    same_documents(w, w.old, w.old_facts, less=[ferry], more=[notes[2][0]])
    go_forward(w)
    for how in ("--incremental", "--all"):                       # the forgotten one's file is still there
        w.new.collect(how)
        same_documents(w, w.new, w.old_facts, less=[ferry], more=[notes[2][0]])
    for note, there in zip(notes, (False, False, True)):
        need((note[0] in w.new.finds(note[1])) == there, "this version %s %s after going back and forward again"
             % (("doesn't find", note[0]) if there else ("still finds", note[0])))


@step(INDEX,
      "the index job that setup installs runs and indexes a new file: upgraded, gone back and come forward")
def installed_jobs_run(w):
    upgraded(w)
    more = []
    for side, change, name in ((w.new, None, "saffron"), (w.old, go_back, "sesame"), (w.new, go_forward, "tamarind")):
        if change:
            change(w)
        for p in sorted((w.home / "Library" / "LaunchAgents").glob("*.plist")):
            other = {w.new: w.old, w.old: w.new}[side]
            need(str(other.package) not in p.read_text(encoding="utf-8"), "%s still starts %s after %s's setup"
                 % (p.name, other.name, side.name))
        note = add_note(w, name, name)
        more.append(note[0])
        r = side.tick()
        need(r.rc == 0, "the index job %s's setup installed fails (exit %d): %s" % (side.name, r.rc, r.tail()))
        same_documents(w, side, w.old_facts, more=more)
        need(note[0] in side.finds(note[1]), "%s doesn't find %s, which its index job indexed" % (side.name, note[0]))


@step(INDEX,
      "without `hayfind setup --load all` the jobs or their code are the other version's, upgraded and gone back; that "
      "line puts them right")
def setup_line_is_needed(w):
    def code_is(side, when):
        now = w.owner(w.state / "code")
        need(now is side, "%s the code in the state folder is %s's, not %s's" % (when, now.name if now else "nobody",
                                                                                  side.name))
    # each version in a place of its own: the LaunchAgent names the other one, whose job puts its own code back
    for was, now in ((w.old, w.new), (w.new, w.old)):
        w.restore("old")
        was.setup("--load", "all")
        was.stop()
        now.cli("deploy").ok()                                   # the first command of the version installed since
        was.tick().ok()                                          # what launchd starts
        code_is(was, "without the line, after the index job,")
        now.setup("--load", "all")
        code_is(now, "after the line")
        now.tick().ok()
        code_is(now, "after the line and the index job")
    # one installed over the other, as uv does: the server and the jobs' steps stay the other version's until the line
    own, place = {side: side.package for side in (w.old, w.new)}, Path(w.root) / "tool" / "hayfind"
    try:
        for was, now in ((w.old, w.new), (w.new, w.old)):
            w.restore("old")
            for side in (was, now):
                shutil.rmtree(str(place), ignore_errors=True)
                shutil.copytree(str(own[side]), str(place))
                side.package = place
                if side is was:
                    side.setup("--load", "all")
                    side.stop()
            code_is(was, "one version installed over the other, without the line,")
            now.setup("--load", "all")
            code_is(now, "one version installed over the other, after the line")
            now.tick().ok()
            code_is(now, "one version installed over the other, after the line and the index job")
    finally:
        for side, package in own.items():
            side.package = package


@step(SETTINGS,
      "a profile whose folder list was never moved stays one 0.1.6 reads, whatever this version writes into it")
def profile_never_moved(w):
    upgraded(w)
    saved = Path(w.root) / "saved" / "old" / ".config" / "hayfind" / "profile.json"
    was = json.loads(saved.read_text(encoding="utf-8"))
    need(w.settings() == was, "the upgrade changed the profile: it was %s, it is %s" % (was, w.settings()))
    first = known_to_old(w)
    w.old.collect()                                              # what fails here isn't about the profile
    for args in (("mcp", "connect", "claude-desktop"), ("profile", "set-reranker", "off"),
                 ("profile", "set-reranker", "on"), ("profile", "set-tier", "small"), ("setup",)):
        text = w.profile.read_bytes()
        w.new.cli(*args).ok()
        d, what = w.settings(), "`hayfind %s`" % " ".join(args)
        need(args == ("setup",) or w.profile.read_bytes() != text, "%s wrote nothing, so it checks nothing" % what)
        need(d.get("contract_version") == 1 and "locations" not in d,
             "%s moved a folder list nobody changed (profile version %s)" % (what, d.get("contract_version")))
        need(d.get("roots") == was["roots"], "%s changed the folders: %s" % (what, d.get("roots")))
        r = w.old.cli("collect", "--incremental", "--json")
        need(r.rc == 0, "0.1.6 refuses the profile after this version's %s: %s" % (what, r.tail()))
        same_documents(w, w.old, w.old_facts)
    before = known_to_old(w)                                     # the file for going back has to be as new as this
    for key in ("tier", "models.reranker", "log.owner_askers"):
        need(before[key] != first[key], "this version's commands left 0.1.6's `%s` as it was, %r, so this step checks "
             "nothing" % (key, first[key]))
    go_back(w)
    now = known_to_old(w)
    need(now == before, "going back brings older settings: %s" % "; ".join(
        "%s is %r, it was %r" % (k, now.get(k), before[k]) for k in before if now.get(k) != before[k]))
    w.old.collect()
    same_documents(w, w.old, w.old_facts)
    finds_all(w.old, w, full="fast")                             # the small tier has no reranker


@step(SETTINGS,
      "0.1.6 refuses a profile whose folder list was moved, says so and changes nothing")
def moved_profile_is_refused(w):
    upgraded(w)

    def move(d):
        d["contract_version"] = 2
        d["locations"] = [{"path": p, "index": True} for p in d.pop("roots")]
    w.edit_settings(move)
    before = w.profile.read_bytes()
    for args in (("collect", "--incremental", "--json"), ("search", ASK[KITCHEN + "/kettle.md"], "--json"),
                 ("setup",)):
        r = w.old.cli(*args)
        need(r.rc != 0 and "profile version 2" in r.err + r.out,
             "0.1.6's `hayfind %s` doesn't say that it can't read the moved profile (exit %d): %s"
             % (" ".join(args), r.rc, r.tail()))
    need(w.profile.read_bytes() == before, "0.1.6 changed a profile it can't read")
    same_documents(w, w.old, w.old_facts)


@step(SETTINGS,
      "a Mac first set up on this version goes back to 0.1.6")
def new_mac_goes_back(w):
    ids, w.doc = w.doc, None
    try:
        w.doc = first_install(w, w.new)
        need(w.doc == ids, "a first index of this version gives other ids than 0.1.6's: %s"
             % names("%s for %s" % (w.doc[r], ids[r]) for r in ids if ids[r] != w.doc[r]))
        before = {"ids": w.ids()}
        go_back(w)
        note = add_note(w, "tamarind", "tamarind")
        indexes(w, w.old, note)
        same_documents(w, w.old, before, more=[note[0]])
        finds_all(w.old, w)
    finally:
        w.doc = ids


@step(INDEX,
      "back to 0.1.6 and forward again: every document, id and mark is there, and what was forgotten stays so")
def back_and_forward(w):
    upgraded(w)
    go_back(w)
    note = add_note(w, "tamarind", "tamarind")
    indexes(w, w.old, note)
    go_forward(w)
    w.new.collect()
    again = w.new.embed()
    need(again == 0, "after going back and forward again this version embeds %d texts that have a vector" % again)
    same_documents(w, w.new, w.old_facts, more=[note[0]])
    need(w.marks() == w.old_facts["marks"], "a mark is gone after going back and forward again")
    need(note[0] in w.new.finds(note[1]), "this version doesn't find %s, which 0.1.6 indexed in between" % note[0])
    finds_all(w.new, w)
    finds_not_forgotten(w, w.new)


@step(INDEX,
      "a LaunchAgent that still names an older package runs 0.1.6's index job on this version's index")
def agent_names_older_package(w):
    w.restore("old")
    w.old.setup("--load", "all")
    w.new.cli("deploy").ok()                                     # upgraded, and setup not run again since
    w.new.collect()
    w.new.embed()
    w.new.stop()
    with open(str(w.plist("index")), "rb") as f:
        need(str(w.old.package) in " ".join(plistlib.load(f)["ProgramArguments"]),
             "the installed index job doesn't name the older package, so this step checks nothing")
    note = add_note(w, "tamarind", "tamarind")
    r = w.old.tick()
    need(r.rc == 0, "the index job of the older package fails on this version's index (exit %d): %s" % (r.rc, r.tail()))
    same_documents(w, w.old, w.old_facts, more=[note[0]])
    for side in (w.new, w.old):
        need(note[0] in side.finds(note[1]), "%s doesn't find what the older index job indexed" % side.name)
        finds_all(side, w)


# ---- written ahead of their units, from the plan


@step(SETTINGS,
      "the file for going back brings 0.1.6 today's folders: one folder left out by command, a folder of "
      "conversations by hand", "RW", "RP", "RR")
def left_out_stays_out(w):
    upgraded(w)
    out = [LEFT_OUT + "/attic.md", BROUGHT_BACK + "/shelf.md", CHAT_GARDEN]
    w.new.cli("exclude", str(w.home / LEFT_OUT), "--apply").ok()
    need(w.settings().get("locations"), "`hayfind exclude` left no `locations` in the profile")
    w.edit_settings(lambda d: d["locations"].append({"path": "~/" + GARDEN, "index": False}))
    w.new.tick().ok()                                            # "let the index job run once before you copy"
    gone = [w.doc[r] for r in out]
    same_documents(w, w.new, w.old_facts, less=gone)
    go_back(w)
    w.old.collect()
    w.old.embed()
    same_documents(w, w.old, w.old_facts, less=gone)
    w.old.collect("--all")
    same_documents(w, w.old, w.old_facts, less=gone)
    finds_not(w.old, w, out, "which was left out before going back")
    finds_all(w.old, w, but=out)


@step(SETTINGS,
      "after going back 0.1.6 indexes again what was left out by name, and nothing else changes; forward again "
      "it's left out as before", "RW", "RP", "RR")
def left_out_by_name(w):
    upgraded(w)
    soup = KITCHEN + "/draft-soup.txt"
    w.new.cli("exclude", "--name", BY_NAME, "--apply").ok()
    w.new.collect()
    same_documents(w, w.new, w.old_facts, less=[w.doc[soup]])
    was = value(w.settings(), "exclude.patterns")
    need(was, "`hayfind exclude --name` left no `exclude.patterns` in the profile")
    go_back(w)
    w.old.collect()
    w.old.embed()
    same_documents(w, w.old, w.old_facts)
    finds_all(w.old, w)
    go_forward(w)
    w.new.collect()
    finds_not(w.new, w, [soup], "which was left out by name before going back")
    finds_all(w.new, w, but=[soup])
    this_writes(w)
    now = value(w.settings(), "exclude.patterns")
    need(now == was, "after going back and forward again `exclude.patterns` is %s; it was %s" % (now, was))


@step(SETTINGS,
      "after going back 0.1.6 leaves out a folder that was brought back inside one left out; forward again it's read "
      "again", "RW", "RP", "RR")
def brought_back_inside(w):
    upgraded(w)
    attic, shelf = LEFT_OUT + "/attic.md", BROUGHT_BACK + "/shelf.md"
    w.new.cli("exclude", str(w.home / LEFT_OUT), "--apply").ok()
    w.new.cli("locations", "include", str(w.home / BROUGHT_BACK), "--apply").ok()
    w.new.collect()
    w.new.embed()
    same_documents(w, w.new, w.old_facts, less=[w.doc[attic]])
    go_back(w)
    w.old.collect()
    same_documents(w, w.old, w.old_facts, less=[w.doc[attic], w.doc[shelf]])
    finds_all(w.old, w, but=(attic, shelf))
    go_forward(w)
    w.new.collect()
    w.new.embed()
    same_documents(w, w.new, w.old_facts, less=[w.doc[attic]])
    finds_all(w.new, w, but=[attic])


@step(SETTINGS,
      "an app that's off is hidden here; 0.1.6 finds its entries again and reads nothing new of it", "RW", "RM", "A1")
def app_that_is_off(w):
    upgraded(w)
    chats = (CHAT_GARDEN, CHAT_BAKERY)
    w.new.cli("apps", "off", "chats", "--apply").ok()
    finds_not(w.new, w, chats, "though conversations are switched off")
    go_back(w)
    w.write(BAKERY + "/rye-0002.jsonl", chat_text("rye-0002", "/Users/example/bakery", "And the rye loaf?",
                                                  "Eighty percent."))
    w.old.collect()
    same_documents(w, w.old, w.old_facts)
    finds_all(w.old, w)


@step(SETTINGS,
      "back and forward again: the night hours are as before, and 0.1.6 took them as `idle`", "RW", "E1")
def night_hours_come_back(w):
    upgraded(w)
    w.new.cli("schedule", "set", "big=night", "--apply").ok()
    w.new.cli("schedule", "set", "night=23:00-07:00", "--apply").ok()
    was = w.settings()["schedule"]
    need(was.get("big") == "night" and was.get("night") == "23:00-07:00" and "policy" not in was,
         "`hayfind schedule set` wrote another schedule: %s" % was)
    go_back(w)
    need(w.settings().get("schedule", {}).get("policy") == "idle",
         "0.1.6 gets %s for big jobs at night, not idle" % w.settings().get("schedule"))
    w.old.cli("profile", "set-tier", "small").ok()               # 0.1.6 writes the profile too
    w.old.collect()
    go_forward(w)
    w.new.collect()
    now = w.settings()["schedule"]
    lost = {k: v for k, v in was.items() if now.get(k) != v}
    need(not lost, "after going back and forward again these settings are gone: %s; the schedule is %s" % (lost, now))


@step(SETTINGS,
      "back and forward again: every setting 0.1.6 doesn't know is as before", "RW")
def new_settings_come_back(w):
    upgraded(w)
    want = other_values(w)

    def change(d):
        d.setdefault("schedule", {}).pop("policy", None)
        for key, v in want.items():
            at = d
            for part in key.split(".")[:-1]:
                at = at.setdefault(part, {})
            at[key.split(".")[-1]] = v
    w.edit_settings(change)
    this_writes(w)                                               # a write of this version's own renews the file

    def as_wanted(when):
        d = w.settings()
        lost = {k: value(d, k) for k, v in want.items() if value(d, k) != v}
        need(not lost, "%s these settings are other than before: %s; they were %s"
             % (when, lost, {k: want[k] for k in lost}))
    as_wanted("after `hayfind profile set-reranker`")
    go_back(w)
    w.old.cli("profile", "set-tier", "small").ok()
    w.old.collect()
    go_forward(w)
    w.new.collect()
    as_wanted("after going back and forward again")


WHOLE_HOME = [{"path": "~", "index": True}, {"path": "~/" + ICLOUD, "index": True},
              {"path": "~/" + CELLAR, "index": False}, {"path": "~/" + LEDGER, "index": False}]


@step(SETTINGS,
      "the whole home folder indexed, back and forward again: Notes, Reminders and iCloud Drive are as before",
      "RU", "RC", "RW")
def whole_home_comes_back(w):
    w.empty()
    w.write(CHALET, "# Chalet\n\nThe chalet is booked for January, with snow.\n")
    write_stores(w)
    w.new.setup("--root", str(w.home))

    def whole(d):
        d.pop("roots", None)
        d.update(contract_version=2, locations=[dict(r) for r in WHOLE_HOME], id_roots=["~"])
        d["exclude"] = {"dir_names": [SCRAP], "marker_file": MARKER}
        d["sources"] = {"claude_transcripts": True, "apple_notes": True, "apple_reminders": True}
    w.edit_settings(whole)
    w.new.collect("--all")
    w.edit_settings(lambda d: d["sources"].update(claude_transcripts=False))       # off before going back, and kept
    this_writes(w)                                               # a write of this version's own renews the file
    w.new.collect()
    w.new.embed()
    was, before = w.settings(), {"ids": w.ids()}
    chalet = [i for i in before["ids"] if i.endswith("chalet.md")]
    kinds = kept_apps(w)
    need(len(chalet) == 1 and [len(k) for k in kinds] == [len(NOTE_WORDS), len(REMINDER_WORDS)],
         "with the whole home indexed this version has %d of %d notes, %d of %d reminders and %d documents of iCloud "
         "Drive, not 1" % (len(kinds[0]), len(NOTE_WORDS), len(kinds[1]), len(REMINDER_WORDS), len(chalet)))
    apps_found(w, w.new)

    def as_before(when, less=(), more=()):
        same_documents(w, w.new, before, less=less, more=more)
        apps_found(w, w.new)
        need(chalet[0] in w.new.finds("chalet", "--exact"), "%s this version doesn't find %s in iCloud Drive"
             % (when, chalet[0]))

    # back: 0.1.6 leaves iCloud Drive out, as the text says, and keeps everything else
    go_back(w)
    w.old.collect()
    same_documents(w, w.old, before, less=chalet)
    apps_found(w, w.old)

    # forward, with nothing changed meanwhile. A note changed since then shows that Notes is read again, not only kept
    go_forward(w)
    changed_note(w, "cardamom")
    w.new.collect()
    as_before("after going back and forward again")
    need("NOTE-0000" in "".join(w.new.finds("cardamom", "--exact")), "after going back and forward again this version "
                                                                     "doesn't read Notes any more")
    this_writes(w)                                               # reading a profile writes nothing: this does
    now = w.settings()
    for key in ("contract_version", "locations", "id_roots", "sources"):
        need(now.get(key) == was[key], "after going back and forward again `%s` is %s; it was %s"
             % (key, now.get(key), was[key]))

    # back once more, a folder added there and another left out: both count, and what this version wrote for 0.1.6
    # (~/Library left out, both apps off) still hides and deletes nothing
    go_back(w)
    shelf = Path(w.root) / "disk" / "Shelf"
    shelf.mkdir(parents=True)
    (shelf / "sesame.md").write_text("# Sesame\n\nThe sesame recipe wants cardamom and patience.\n")
    w.old.setup("--root", str(shelf), "--load", "all")
    w.edit_settings(lambda d: d["exclude"]["paths"].append("~/" + TRAVEL))
    w.old.collect()
    travel = [i for i in before["ids"] if "/Travel/" in i]
    sesame = [i for i in w.ids() if i.endswith("sesame.md")]
    need(len(sesame) == 1 and len(travel) == 2 and not w.ids() & set(travel),
         "0.1.6 didn't take the folder added to it and the one left out: it has %s, and of %s %s"
         % (names(sesame) or "no sesame.md", TRAVEL, names(w.ids() & set(travel)) or "nothing"))
    go_forward(w)
    when = "after a folder was added and another left out in 0.1.6"
    for how in ("--incremental", "--all"):
        w.new.collect(how)
        as_before(when, less=travel, more=sesame)
    need(sesame[0] in w.new.finds("sesame", "--exact"), "this version doesn't find %s, in the folder that was "
                                                        "added in 0.1.6" % sesame[0])
    for rel in (TRAVEL + "/ferry.md", TRAVEL + "/kettle.md"):
        need(not set(travel) & set(w.new.finds(ASK[rel]) + w.new.finds(ASK[rel], "--exact")),
             "this version finds %s, whose folder was left out in 0.1.6" % rel)
    this_writes(w)
    now = w.settings()
    for key in ("contract_version", "id_roots", "sources"):
        need(now.get(key) == was[key], "%s `%s` is %s; it was %s" % (when, key, now.get(key), was[key]))
    rows = places(w, was["locations"] + [{"path": str(shelf), "index": True}, {"path": "~/" + TRAVEL, "index": False}])
    need(places(w, now.get("locations") or []) == rows, "%s `locations` is %s; it should be the rows from before, %s, "
         "and those two" % (when, now.get("locations"), was["locations"]))

    # back a last time, with the switches hayfind wrote there itself: Reminders switched on again, and the key of
    # Notes taken out. Both are changes made in 0.1.6, and Notes was on before going back
    go_back(w)
    there = w.settings().get("sources")
    need(there == {"claude_transcripts": False, "apple_notes": False, "apple_reminders": False},
         "in 0.1.6 the apps should all be switched off, and `sources` is %s" % there)

    def switched(d):
        d["sources"]["apple_reminders"] = True
        del d["sources"]["apple_notes"]
    w.edit_settings(switched)
    go_forward(w)
    this_writes(w)
    now = w.settings().get("sources")
    need(now == {"claude_transcripts": False, "apple_reminders": True},
         "after Reminders was switched on in 0.1.6 and the switch for Notes taken out, `sources` is %s" % now)


def places(w, rows):
    """A folder list's rows as [(the folder, the rest of its row)], in one order, however a path is written."""
    return sorted((os.path.realpath(re.sub("^~", str(w.home), r["path"])),
                   json.dumps({k: v for k, v in r.items() if k != "path"}, sort_keys=True)) for r in rows)


def kept_apps(w):
    """[the ids of the notes, those of the reminders] in the index."""
    return [{r[0] for r in w.rows("SELECT DISTINCT doc_id FROM documents WHERE source=?", (kind,))}
            for kind in ("note", "reminder")]


def apps_found(w, side):
    """Every note and every reminder is found by its own word, those of the smallest stores too."""
    for ids, words, what in zip(kept_apps(w), (NOTE_WORDS[1:], REMINDER_WORDS), ("note", "reminder")):
        lost = [word for word in words if not ids & set(side.finds(word, "--exact"))]
        need(not lost, "%s doesn't find the %s about %s" % (side.name, what, names(lost)))


def changed_note(w, word):
    """The first note says `word` from now on."""
    with contextlib.closing(sqlite3.connect(str(w.home / NOTES_STORE))) as db:
        db.execute("UPDATE ZICNOTEDATA SET ZDATA=? WHERE Z_PK=1000",
                   (note_blob("Baking 0\nThe %s goes in last." % word),))
        db.execute("UPDATE ZICCLOUDSYNCINGOBJECT SET ZMODIFICATIONDATE1=8.1e8 WHERE Z_PK=10")
        db.commit()


@step(SETTINGS,
      "after going back 0.1.6 keeps a conversation whose transcript is gone, also when no folder holding it is read or "
      "a folder skipped by default does", "RU", "RW")
def gone_transcript_stays(w):
    disk = Path(w.root) / "disk" / "Cupboard"
    disk.mkdir(parents=True)
    (disk / "sesame.md").write_text("# Sesame\n\nThe sesame recipe wants cardamom and patience.\n")
    home, there = {"path": "~", "index": True}, {"path": str(disk), "index": True}
    for what, kept_in, rows in (("the home folder only names files", None, [there]), ("no folder is read", None, []),
                                ("the conversations are kept in ~/Library", "Library/Claude", [home])):
        w.empty()
        if kept_in:
            (w.home / kept_in).parent.mkdir(parents=True, exist_ok=True)
            os.rename(str(w.home / ".claude"), str(w.home / kept_in))
            os.symlink(str(w.home / kept_in), str(w.home / ".claude"))
        w.old.setup("--root", str(w.home), "--load", "all")
        w.edit_settings(leave_out)
        w.old.collect("--all")
        w.old.embed()
        chat = w.old.finds(ASK[CHAT_BAKERY])[0]
        w.old.stop()
        (w.home / CHAT_BAKERY).unlink()                          # Claude Code deletes old ones
        w.old.collect()
        chats = {i for i in w.ids() if i.startswith("convo:")}
        need(chat in chats and len(chats) == 2, "0.1.6 itself doesn't keep the conversations: %s" % names(chats))
        older_form(w, rows + [{"path": "~/" + LEDGER, "index": False}])
        w.old.setup("--load", "all")
        for how in ("--incremental", "--all"):
            w.old.collect(how)
            left = {i for i in w.ids() if i.startswith("convo:")}
            need(left == chats, "%s: after going back and 0.1.6's collect %s conversations are gone: %s"
                 % (what, how, names(chats - left)))
        for flags in ((), ("--exact",)):
            need(chat in w.old.finds(ASK[CHAT_BAKERY], *flags), "%s: after going back 0.1.6 doesn't find %s, whose "
                 "transcript is gone" % (what, chat))
        w.old.stop()


def older_form(w, rows):
    """This version makes `rows` its folders, with the home folder naming the files, and the file it writes for 0.1.6
    (profile_store) takes the profile's place."""
    code = ("import json, os, sys; sys.path.insert(0, os.path.dirname(os.path.dirname(sys.argv[1])))\n"
            "from hayfind import profile_store as S\n"
            "def change(d):\n"
            "    d.pop('roots', None)\n"
            "    d.get('exclude', {}).pop('paths', None)\n"
            "    return dict(d, locations=json.loads(sys.argv[2]), id_roots=['~'])\n"
            "assert S.mutate(change, 'test', seen=S.read(), yes=True).old_form\n")
    w.new._run([SYSTEM_PY, "-I", "-B", "-c", code, w.new.package / "config.py", json.dumps(rows)],
               "(its folders, and the file for 0.1.6)").ok()
    w.profile.write_bytes((w.state / "profile-for-0.1.6.json").read_bytes())


@step(SETTINGS,
      "big jobs set to never stay so under 0.1.6 (as `light`)", "RW", "E1")
def never_becomes_light(w):
    upgraded(w)
    w.new.cli("schedule", "set", "big=never", "--apply").ok()
    go_back(w)
    need(w.settings().get("schedule", {}).get("policy") == "light",
         "0.1.6 gets %s for big jobs never, not light" % w.settings().get("schedule"))
    w.old.collect()


@step(SETTINGS,
      "an `off` set under 0.1.6 meanwhile counts after the upgrade, over the night hours from before", "RW", "E1")
def off_set_in_between_counts(w):
    upgraded(w)
    w.new.cli("schedule", "set", "big=night", "--apply").ok()
    go_back(w)
    w.edit_settings(lambda d: d.setdefault("schedule", {}).update(policy="off"))
    w.old.collect()
    go_forward(w)
    note = add_note(w, "tamarind", "tamarind")
    w.new.tick().ok()
    need(note[0] not in w.ids(), "the index job indexed %s, though `off` was set under 0.1.6" % note[0])
    w.edit_settings(lambda d: d.pop("schedule"))                 # and that was the reason: without it the job reads it
    w.new.tick().ok()
    need(note[0] in w.ids(), "the index job doesn't index %s without `off` either, so this checks nothing" % note[0])


@step(SETTINGS,
      "the first change to the folders is refused while the LaunchAgent names an older package", "RW", "RP")
def refused_while_agent_is_older(w):
    w.restore("old")
    w.old.setup("--load", "all")
    before = w.profile.read_bytes()
    r = w.new.cli("exclude", str(w.home / LEFT_OUT), "--apply")
    need(r.rc != 0, "`hayfind exclude` went ahead though the installed index job runs 0.1.6, which couldn't read the "
                    "profile any more")
    need(w.profile.read_bytes() == before, "`hayfind exclude` was refused and changed the profile all the same")
    w.old.tick().ok()
    same_documents(w, w.old, w.old_facts)
    w.new.setup("--load", "all")                                 # and that was the reason: with a job of this version
    w.new.cli("exclude", str(w.home / LEFT_OUT), "--apply").ok()


@step(INDEX,
      "0.1.6 collects, embeds, forgets and searches on an index that holds the list of names", "N1a", "RW", "RP")
def old_works_beside_the_names(w):
    upgraded(w)
    keys = names_keys(w)
    need(len(keys) == 1, "the setting that turns the list of names on isn't clear from the profile's keys (%s): name "
                         "it in _upgrade_harness.names_keys" % (names(keys) or "none fits"))
    w.new.cli("config", "set", keys[0] + "=on", "--apply").ok()
    w.new.collect()
    need("garland" in "".join(str(r) for r in list_rows(w)), "the list of names is on and doesn't hold garland.jpg")
    w.new.stop()
    go_back(w)
    note = add_note(w, "tamarind", "tamarind")
    indexes(w, w.old, note)
    w.old.asks("forget", w.doc[TRAVEL + "/ferry.md"], "--json").ok()
    w.old.stop()
    same_documents(w, w.old, w.old_facts, less=[w.doc[TRAVEL + "/ferry.md"]], more=[note[0]])
    finds_all(w.old, w, but=(TRAVEL + "/ferry.md",))


def names_keys(w):
    """The on/off keys of this version's profile whose name says `names`."""
    return [k for k, f in w.new.schema().items() if f["type"] == "bool" and "names" in re.split(r"[._]", k)]


def list_rows(w):
    """Every row of the tables 0.1.6's index doesn't have."""
    c = sqlite3.connect("file:%s?mode=ro" % os.path.join(w.root, "saved", "old", ".hayfind", "index.db"), uri=True)
    try:
        had = {r[0] for r in c.execute("SELECT name FROM sqlite_master")}
    finally:
        c.close()
    tables = [r[0] for r in w.rows("SELECT name FROM sqlite_master WHERE type='table'") if r[0] not in had]
    return [r for t in tables for r in w.rows('SELECT * FROM "%s"' % t.replace('"', '""'))]


# ---- docs/upgrading.md's part about going back, with folders of every kind

APPS_INSIDE = {         # what 0.1.6 reads there: a text file of an app, of a photo library and of a music library
    TRAVEL + "/Planner.app/Contents/readme.txt": ("gondola", "gondola timetable planner"),
    TRAVEL + "/Pictures.photoslibrary/album.md": ("monsoon", "monsoon album captions"),
    TRAVEL + "/Tunes.musiclibrary/liner.txt": ("bassoon", "bassoon liner notes"),
}


def moves_the_list(w, *more):
    """The first folder command, which moves the folder list into `locations`: `more`, or one that changes nothing."""
    w.new.cli(*(more or ("exclude", str(w.home / CELLAR))), "--apply").ok()
    need(w.settings().get("locations"), "`hayfind exclude` left no `locations` in the profile")


@step(FOLDERS,
      "after going back 0.1.6 reads the text files in apps and in photo and music libraries inside a folder; forward "
      "again they're out", "RU", "RC", "RW", "RP")
def apps_and_libraries_inside(w):
    upgraded(w)
    for rel, (word, question) in APPS_INSIDE.items():
        w.write(rel, "# %s\n\nWritten down here: the %s, for the next trip.\n" % (word.title(), question))
    moves_the_list(w)
    for how in ("--incremental", "--all"):
        w.new.collect(how)
        same_documents(w, w.new, w.old_facts)
    go_back(w)
    w.old.collect()
    w.old.embed()
    more = set()
    for rel, (word, question) in APPS_INSIDE.items():
        got = {r[0] for r in w.rows("SELECT DISTINCT doc_id FROM chunks WHERE text LIKE ?", ("%" + word + "%",))}
        need(len(got) == 1 and got <= set(w.old.finds(question)), "0.1.6 doesn't read %s after going back (it has %s); "
             "docs/upgrading.md says it does" % (rel, names(got) or "nothing"))
        more |= got
    same_documents(w, w.old, w.old_facts, more=more)
    go_forward(w)
    w.new.collect()
    same_documents(w, w.new, w.old_facts)
    for word, question in APPS_INSIDE.values():
        found = more & set(w.new.finds(question) + w.new.finds(word, "--exact"))
        need(not found, "forward again this version finds %s" % names(found))


def marked(w, rel):
    """This version marks `rel` as used; its id."""
    hit = w.new.ask(ASK[rel])
    at = [h["doc_id"] for h in hit["results"]].index(w.doc[rel]) + 1
    w.new.asks("mark", str(hit["search_id"]), "used", str(at), "--json").ok()
    return w.doc[rel]


def narrow(w, folder, to):
    """The row of `folder` names `to`, a folder inside it, from now on: typed by hand."""
    def change(d):
        rows = [r for r in d["locations"] if places(w, [r])[0][0] == os.path.realpath(str(w.home / folder))]
        need(len(rows) == 1, "%d rows name %s: %s" % (len(rows), folder, d["locations"]))
        rows[0]["path"] = "~/" + to
    w.edit_settings(change)


def used_ids(w):
    return {i for _search, _outcome, ids in w.marks() for i in json.loads(ids)}


@step(FOLDERS,
      "the first folder narrowed: 0.1.6 reads the files in it under new names, where a mark doesn't count and what was "
      "forgotten stays so; forward again the old names and the mark are back", "RU", "RC", "RW", "RP")
def first_folder_narrowed(w):
    attic, shelf = LEFT_OUT + "/attic.md", BROUGHT_BACK + "/shelf.md"
    for forget in ("before", "after"):                           # the file for 0.1.6 was written, or is written again
        upgraded(w)
        mark = marked(w, attic)
        moves_the_list(w)
        if forget == "before":
            w.new.asks("forget", w.doc[shelf], "--json").ok()
        narrow(w, KITCHEN, LEFT_OUT)
        w.new.tick().ok()
        if forget == "after":
            w.new.asks("forget", w.doc[shelf], "--json").ok()
        kept = [rel for rel in ASK if not rel.startswith(KITCHEN)] + [attic]
        here = {"ids": {w.doc[rel] for rel in kept}}
        same_documents(w, w.new, here)
        go_back(w)
        for how in ("--incremental", "--all"):
            w.old.collect(how)
            now = w.ids()
            new = now - here["ids"]
            need(not [i for i in now if i.endswith("shelf.md")], "%s, forgotten %s the folder was narrowed, is back in "
                 "0.1.6: %s" % (w.doc[shelf], forget, names(now)))
            # the files of the folder that stands first now are named anew as well: 0.1.6 names those by it
            need(len(now) == len(here["ids"]) and {i.rsplit("/", 1)[-1].split(":")[-1] for i in new}
                 == {"attic.md", "ferry.md", "kettle.md"}, "0.1.6 has %s after the first folder was narrowed; it was %s"
                 % (names(now), names(here["ids"])))
            need(mark in used_ids(w) and mark not in now, "the mark on %s counts in 0.1.6 after all, or is gone; "
                 "docs/upgrading.md says it doesn't count there" % mark)
        go_forward(w)
        w.new.collect()
        same_documents(w, w.new, here)
        need(mark in used_ids(w), "the mark on %s is gone after going back and forward again" % mark)


@step(FOLDERS,
      "another folder than the first narrowed: 0.1.6 reads what is left of it under the same names, and a mark counts",
      "RU", "RC", "RW", "RP")
def other_folder_narrowed(w):
    upgraded(w)
    w.write(TRAVEL + "/Boats/tug.md", "# Tug\n\nThe tug pulls barges upstream at dusk.\n")
    w.new.collect()
    w.new.embed()
    tug = w.new.finds("tug barges upstream dusk")[0]
    moves_the_list(w)
    narrow(w, TRAVEL, TRAVEL + "/Boats")
    w.new.tick().ok()
    out = [w.doc[TRAVEL + "/ferry.md"], w.doc[TRAVEL + "/kettle.md"]]
    same_documents(w, w.new, w.old_facts, less=out, more=[tug])
    for change, side in ((go_back, w.old), (go_forward, w.new)):
        change(w)
        side.collect()
        same_documents(w, side, w.old_facts, less=out, more=[tug])


@step(FOLDERS,
      "a file forgotten before its folder was renamed, or after: it stays forgotten in 0.1.6, and forward again",
      "RU", "RC", "RW", "RP")
def forgotten_in_a_renamed_folder(w):
    renamed = "Documents/Journeys"
    for forget in ("before", "after"):                           # the file for 0.1.6 was written, or is written again
        upgraded(w)
        moves_the_list(w)
        if forget == "before":
            w.new.asks("forget", w.doc[TRAVEL + "/ferry.md"], "--json").ok()
        os.rename(str(w.home / TRAVEL), str(w.home / renamed))
        w.new.cli("locations", "move", str(w.home / TRAVEL), str(w.home / renamed), "--apply").ok()
        w.new.collect()
        if forget == "after":
            w.new.asks("forget", [i for i in w.ids() if i.endswith("ferry.md")][0], "--json").ok()
        here = {"ids": w.ids()}
        need(len(here["ids"]) == len(w.old_facts["ids"]) - 1, "with one file forgotten and its folder renamed this "
             "version has %s; it was %s" % (names(here["ids"]), names(w.old_facts["ids"])))
        for change, side in ((go_back, w.old), (go_forward, w.new)):
            change(w)
            for how in ("--incremental", "--all"):
                side.collect(how)
                need(not [i for i in w.ids() if i.endswith("ferry.md")], "ferry.md, forgotten %s its folder was "
                     "renamed, is back in %s" % (forget, side.name))
                need(len(w.ids()) == len(here["ids"]), "%s has %s after the folder was renamed; it was %s"
                     % (side.name, names(w.ids()), names(here["ids"])))
        same_documents(w, w.new, here)


def to_be_removed(w):
    """What `hayfind status` says is waiting to be removed."""
    r = w.new.cli("status").ok()
    said = re.findall(r"(?m)^\s*to be removed: (.*)$", r.out)
    need(len(said) == 1, "`hayfind status` has %d lines about what is to be removed: %s" % (len(said), r.out[-1500:]))
    return said[0]


@step(FOLDERS,
      "docs/upgrading.md's text followed word for word: a folder left out by command, one of conversations by hand, "
      "files by name, an app off and hours at night; what it says of 0.1.6 is so, and forward again all of it is as "
      "before",
      "RU", "RC", "RW", "RP", "RR", "RM", "A1", "E1")
def text_word_for_word(w):
    upgraded(w)
    soup, folder = KITCHEN + "/draft-soup.txt", [LEFT_OUT + "/attic.md", BROUGHT_BACK + "/shelf.md"]
    moves_the_list(w, "exclude", str(w.home / LEFT_OUT))
    w.new.cli("exclude", "--name", BY_NAME, "--apply").ok()
    w.new.cli("apps", "off", "chats", "--apply").ok()
    w.new.cli("schedule", "set", "big=night", "--apply").ok()
    w.edit_settings(lambda d: d["locations"].append({"path": "~/" + GARDEN, "index": False}))
    # "wait until `hayfind status` says that nothing is waiting to be removed"
    said = to_be_removed(w)
    need(said.startswith("files you've left out"), "a folder was left out by hand and is still in the index; `hayfind "
         "status` says %r" % said)
    # "If you changed the profile by hand, let the index job run once before you copy the file"
    w.new.tick().ok()
    need(to_be_removed(w) == "nothing", "the index job ran, and `hayfind status` still says %r" % to_be_removed(w))
    gone = [w.doc[r] for r in folder + [CHAT_GARDEN]]
    same_documents(w, w.new, w.old_facts, less=gone + [w.doc[soup]])
    was = w.settings()

    go_back(w)
    finds_not(w.old, w, folder + [CHAT_GARDEN], "which was left out before going back, before its own first collect")
    w.old.tick().ok()                                            # its job, not a collect by hand: the app stays off
    same_documents(w, w.old, w.old_facts, less=gone)
    finds_not(w.old, w, folder + [CHAT_GARDEN], "which was left out before going back")
    finds_all(w.old, w, but=folder + [CHAT_GARDEN])              # by name and the app: found again, as the text says
    w.write(BAKERY + "/rye-0002.jsonl", chat_text("rye-0002", "/Users/example/bakery", "And the rye loaf?",
                                                  "Eighty percent."))
    w.old.collect()
    same_documents(w, w.old, w.old_facts, less=gone)

    go_forward(w)
    w.new.collect()
    same_documents(w, w.new, w.old_facts, less=gone + [w.doc[soup]])
    finds_not(w.new, w, folder + [soup, CHAT_GARDEN, CHAT_BAKERY], "which was left out before going back")
    this_writes(w)                                               # reading a profile writes nothing: this does
    now = w.settings()
    for key in ("contract_version", "locations", "id_roots", "exclude", "sources", "schedule"):
        need(was.get(key) and now.get(key) == was[key], "after going back and forward again `%s` is %s; it was %s"
             % (key, now.get(key), was.get(key)))


@step(FOLDERS,
      "what was changed by hand before going back, and what in 0.1.6 meanwhile, counts entry by entry: folders, "
      "patterns, an app, the hours", "RU", "RC", "RW", "RP", "RM", "A1", "E1")
def each_change_counts(w):
    upgraded(w)
    soup, burrs, party = (KITCHEN + "/" + n for n in ("draft-soup.txt", "burrs.html", "party.md"))
    moves_the_list(w, "exclude", str(w.home / LEFT_OUT))
    for name in (BY_NAME, "burrs*"):
        w.new.cli("exclude", "--name", name, "--apply").ok()
    w.new.cli("apps", "off", "chats", "--apply").ok()
    w.new.cli("schedule", "set", "big=night", "--apply").ok()

    def by_hand(d):                                              # one pattern changed, one taken out
        need(sorted(d["exclude"]["patterns"]) == sorted([BY_NAME, "burrs*"]), "`hayfind exclude --name` twice left %s"
             % d["exclude"]["patterns"])
        d["exclude"]["patterns"] = ["party*"]
    w.edit_settings(by_hand)
    w.new.tick().ok()
    w.new.embed()
    folder = [w.doc[LEFT_OUT + "/attic.md"], w.doc[BROUGHT_BACK + "/shelf.md"]]
    same_documents(w, w.new, w.old_facts, less=folder + [w.doc[party]])

    go_back(w)
    travel = [w.doc[TRAVEL + "/ferry.md"], w.doc[TRAVEL + "/kettle.md"]]

    def in_016(d):
        d["exclude"]["paths"] = [p for p in d["exclude"]["paths"] if not p.endswith("/Old")]     # read it again
        d["roots"] = [p for p in d["roots"] if not p.endswith("/Travel")]                        # and this no longer
        d["sources"]["claude_transcripts"] = True
        d["schedule"]["policy"] = "off"
    w.edit_settings(in_016)
    w.old.collect()
    same_documents(w, w.old, w.old_facts, less=travel)

    go_forward(w)
    w.new.collect()
    w.new.embed()
    same_documents(w, w.new, w.old_facts, less=travel + [w.doc[party]])
    but = [party, TRAVEL + "/ferry.md", TRAVEL + "/kettle.md"]
    finds_all(w.new, w, but=but)                                 # what was left out before by a pattern, and the app
    finds_not(w.new, w, but, "which was left out by hand or in 0.1.6")
    this_writes(w)
    now = w.settings()
    need(value(now, "exclude.patterns") == ["party*"], "`exclude.patterns` is %s; by hand it was made party* alone"
         % value(now, "exclude.patterns"))
    need(value(now, "sources.claude_transcripts") is True, "conversations were switched on in 0.1.6, and `sources` is "
         "%s" % now.get("sources"))
    need(value(now, "schedule.policy") == "off", "`off` was set in 0.1.6, and the schedule is %s" % now.get("schedule"))
    read = [p for p, rest in places(w, now["locations"]) if json.loads(rest).get("index")]
    need(os.path.realpath(str(w.home / TRAVEL)) not in read, "%s was taken out in 0.1.6 and is back in `locations`: %s"
         % (TRAVEL, now["locations"]))


@step(FOLDERS,
      "a folder on a disk that isn't connected: back, forward and connected again, nothing of it is removed",
      "RU", "RC", "RW", "RP")
def disk_not_connected(w):
    upgraded(w)
    disk, away = Path(w.root) / "disk", Path(w.root) / "disk-away"
    for p in (disk, away):
        shutil.rmtree(str(p), ignore_errors=True)
    (disk / "Shelf").mkdir(parents=True)
    (disk / "Shelf" / "sesame.md").write_text("# Sesame\n\nThe sesame recipe wants cardamom and patience.\n")
    moves_the_list(w, "locations", "add", str(disk / "Shelf"))
    w.edit_settings(lambda d: d["locations"].append({"path": "/Volumes/hf-not-connected/Papers", "index": True}))
    w.new.tick().ok()
    sesame = w.new.finds("sesame", "--exact")
    need(len(sesame) == 1, "this version doesn't read the disk's folder, so this checks nothing: %s" % sesame)
    same_documents(w, w.new, w.old_facts, more=sesame)
    was = w.settings()["locations"]
    os.rename(str(disk), str(away))
    for change, side in ((None, w.new), (go_back, w.old), (go_forward, w.new)):
        if change:
            change(w)
        for how in ("--incremental", "--all"):
            side.collect(how)
            same_documents(w, side, w.old_facts, more=sesame)
        need(sesame[0] in side.finds("sesame", "--exact"), "%s doesn't find %s, whose disk isn't connected"
             % (side.name, sesame[0]))
    os.rename(str(away), str(disk))
    w.new.collect()
    same_documents(w, w.new, w.old_facts, more=sesame)
    this_writes(w)
    need(places(w, w.settings()["locations"]) == places(w, was), "after going back and forward again with the disk "
         "away `locations` is %s; it was %s" % (w.settings()["locations"], was))
    shutil.rmtree(str(disk))


SILENT = """
import builtins, os, sys, threading, traceback
sys.path.insert(0, os.path.dirname(os.path.dirname(sys.argv[1])))
from hayfind import cli, setup
dead, asked, plain = sys.argv[2], [], (os.open, os.close, os.write)


def reached(p):
    p = os.fsdecode(p) if isinstance(p, bytes) else p
    if isinstance(p, (str, os.PathLike)) and (os.fspath(p) + "/").startswith(dead + "/"):
        asked.append(os.fspath(p))
        plain[1](plain[0](dead + ".pipe", os.O_RDONLY))          # waits in the kernel, for good


def wrapped(f):
    def call(p=".", *a, **k):
        reached(p)
        return f(p, *a, **k)
    return call


def end(rc, said):
    sys.stdout.flush()
    plain[2](2, ("%s; it asked about %s\\n" % (said, asked)).encode())
    os._exit(rc)


def late():
    end(97, "it waits for the drive: " + "".join(traceback.format_stack(sys._current_frames()[main])[-4:]))


for name in ("open", "stat", "lstat", "readlink", "listdir", "scandir", "access"):
    setattr(os, name, wrapped(getattr(os, name)))
builtins.open, setup._pathconf = wrapped(builtins.open), wrapped(setup._pathconf)
main = threading.main_thread().ident
clock = threading.Timer(45, late)
clock.daemon = True
clock.start()
sys.argv[:] = ["hayfind"] + sys.argv[3:]
try:
    rc = cli.main(sys.argv[1:])
except SystemExit as e:
    rc = e.code
end(rc or 0, "it ended")
"""
# Runs its arguments in a terminal of their own and presses Enter at every question. Says what the terminal showed.
ENTER = """
import os, pty, select, sys
pid, fd = pty.fork()
if not pid:
    os.execv(sys.argv[2], sys.argv[2:])
said, got = b"", b"-"
while got:
    if select.select([fd], [], [], 0.7)[0]:
        try:
            got = os.read(fd, 65536)
        except OSError:
            got = b""
        said += got
    elif said and not said.endswith(b"\\n"):
        os.write(fd, sys.argv[1].encode() + b"\\n")
os.write(1, said.replace(b"\\r\\n", b"\\n"))
status = os.waitpid(pid, 0)[1]
os._exit(os.WEXITSTATUS(status) if os.WIFEXITED(status) else 98)
"""


def beside_a_silent_drive(w, dead, *args, **how):
    """This version's `hayfind ARGS` while every look at the folder `dead` waits for good, as on a network drive that
    doesn't answer. What the command starts itself isn't held up: the only things there that could ask are deploy.sh and
    the stand-ins. With `terminal`, in one, with Enter at every question, and `answer` typed before it."""
    pipe = str(dead) + ".pipe"
    if not os.path.exists(pipe):
        os.mkfifo(pipe)
    argv = [SYSTEM_PY, "-I", "-B", "-c", SILENT, w.new.package / "config.py", dead] + list(args)
    if how.get("terminal"):
        argv = [SYSTEM_PY, "-I", "-B", "-c", ENTER, how.get("answer", "")] + argv
    r = w.new._run(argv, " ".join(args))
    need(r.rc != 97, "`hayfind %s` waits for a drive that doesn't answer: %s"
         % (" ".join(args), (r.err or r.out)[-1500:]))
    return r


@step(FOLDERS,
      "`hayfind setup` on a Mac that is set up, with a folder on a drive that doesn't answer: it ends, and nothing is "
      "removed; upgraded, moved to the new list, and come forward", "RU", "RC", "RW", "RP")
def setup_beside_a_silent_drive(w):
    upgraded(w)
    dead = Path(w.root) / "silent" / "Shelf"
    shutil.rmtree(str(dead.parent), ignore_errors=True)
    dead.mkdir(parents=True)
    (dead / "sesame.md").write_text("# Sesame\n\nThe sesame recipe wants cardamom and patience.\n")
    w.edit_settings(lambda d: d["roots"].append(str(dead)))
    w.new.collect()
    w.new.embed()
    sesame = w.new.finds("sesame", "--exact")
    need(len(sesame) == 1, "this version doesn't read the drive's folder, so this checks nothing: %s" % sesame)
    w.new.stop()
    news = []

    def set_up(when):
        text = w.profile.read_bytes()
        plain = w.new.cli("setup", "--yes")                      # it fails here with or without the drive: no uv
        for args in (("setup",), ("setup", "--yes"), ("setup", "--load", "all")):
            r = beside_a_silent_drive(w, str(dead), *args)
            need(r.rc == (plain.rc if "--yes" in args else 0), "%s `hayfind %s` ends with %d beside the drive: %s"
                 % (when, " ".join(args), r.rc, r.tail()))
            need(w.profile.read_bytes() == text, "%s `hayfind %s` changed the profile" % (when, " ".join(args)))
            same_documents(w, w.new, w.old_facts, more=sesame)
        for first in (True, False):                              # once, the news comes instead of the screens
            r = beside_a_silent_drive(w, str(dead), "setup", terminal=True)
            need(r.rc == 0 and "Nothing changed." in r.out and w.profile.read_bytes() == text,
                 "%s `hayfind setup` in a terminal, with Enter at every question, didn't leave the settings as they "
                 "are: %s" % (when, r.out[-1500:]))
            if not (first and "Go through all settings as well? [y/N]" in r.out):
                break
            news.append(when)
        need(re.search(r"(?m)^ +[0-9]+ \[x\] \S*/silent/Shelf +not counted: ", r.out),
             "%s `hayfind setup` in a terminal doesn't show the drive's folder ticked and uncounted: %s"
             % (when, r.out[-1500:]))
        same_documents(w, w.new, w.old_facts, more=sesame)
    set_up("upgraded,")
    need(news == ["upgraded,"], "`hayfind setup` in a terminal didn't begin with what's new after the upgrade")
    moves_the_list(w)
    set_up("with the new folder list,")
    go_back(w)
    w.old.stop()
    set_up("come forward,")
    w.new.collect()                                              # the drive answers again
    same_documents(w, w.new, w.old_facts, more=sesame)
    shutil.rmtree(str(dead.parent))


@step(SETTINGS,
      "an app switched off, or big jobs set to never, while a drive doesn't answer: 0.1.6 goes by it", "RW", "RM", "RU")
def changed_beside_a_silent_drive(w):
    upgraded(w)
    dead = Path(w.root) / "silent" / "Shelf"
    shutil.rmtree(str(dead.parent), ignore_errors=True)
    dead.mkdir(parents=True)
    (dead / "sesame.md").write_text("# Sesame\n\nThe sesame recipe wants cardamom and patience.\n")
    moves_the_list(w, "locations", "add", dead)
    w.new.collect()
    w.new.embed()
    before = w.profile.read_bytes()
    chat = 2
    for args, key, there in ((("apps", "off", "chats", "--apply"), "sources.claude_transcripts", False),
                             (("schedule", "set", "big=never", "--apply"), "schedule.policy", "light")):
        r = beside_a_silent_drive(w, str(dead), *args)
        need(r.rc == 0, "`hayfind %s` ends with %d beside the drive: %s" % (" ".join(args), r.rc, r.tail()))
        go_back(w)                                               # at once: no index run in between
        now = value(w.settings(), key)
        need(now == there, "%s is %r for 0.1.6 after `hayfind %s` beside a silent drive" % (key, now, " ".join(args)))
        need(str(dead) in w.settings()["roots"], "0.1.6 doesn't get the drive's folder: %s" % w.settings()["roots"])
        ids, sid = w.ids(), "rye-%04d" % chat
        w.write(BAKERY + "/%s.jsonl" % sid, chat_text(sid, "/Users/example/bakery", "And the rye loaf?", "Eighty."))
        w.old.collect()
        new = set(w.ids()) - set(ids)
        need(not set(ids) - set(w.ids()), "0.1.6 took out %s" % names(set(ids) - set(w.ids())))
        need(bool(new) == (there is not False), "0.1.6 read %s with %s %r" % (names(new) or "nothing", key, there))
        chat += 1
        go_forward(w)
        w.profile.write_bytes(before)
        w.new.collect()                                          # the drive answers again, and the file is made whole
    shutil.rmtree(str(dead.parent))


@step(SETTINGS,
      "the conversations' folder moved into ~/Library while a drive doesn't answer, with the whole home folder "
      "indexed: 0.1.6 keeps the conversations", "RW", "RM", "RU")
def conversations_moved_beside_a_silent_drive(w):
    upgraded(w)
    dead = Path(w.root) / "silent" / "Shelf"
    shutil.rmtree(str(dead.parent), ignore_errors=True)
    dead.mkdir(parents=True)

    def whole(d):
        d.pop("roots", None)
        d.update(contract_version=2, locations=[dict(r) for r in WHOLE_HOME] + [{"path": str(dead), "index": True}],
                 id_roots=["~"])
        d["exclude"] = {"dir_names": [SCRAP], "marker_file": MARKER}
    w.edit_settings(whole)
    w.new.collect("--all")

    def chats():
        return {i for i in w.ids() if i.startswith("convo:")}
    before = chats()
    need(len(before) == 2, "this version has %s, not two conversations" % names(before))
    os.rename(str(w.home / CHATS), str(w.home / "Library" / "Chats"))
    beside_a_silent_drive(w, str(dead), "config", "set", 'readers.convo={"projects": "~/Library/Chats"}', "--apply",
                          terminal=True, answer="y").ok()
    need(value(w.settings(), "readers.convo.projects") == "~/Library/Chats", "the setting wasn't changed")
    go_back(w)                                                   # at once: no index run in between
    for side, how in ((w.old, "--incremental"), (w.old, "--all"), (w.new, "--all")):
        if side is w.new:
            go_forward(w)
        r = side.cli("collect", how, "--json")                   # 6: it looks in the old place, and says it's missing
        need(r.rc in (0, 6), "%s's collect %s ends with %d: %s" % (side.name, how, r.rc, r.tail()))
        need(chats() == before, "%s has %s" % (side.name, names(chats()) or "no conversation"))
    shutil.rmtree(str(dead.parent))


# ---------------------------------------------------------------- running them


class Run(object):
    """One world for all steps of a process: built when the first step runs, taken down by close()."""

    def __init__(self):
        self.world = self.broken = None
        self.took = 0.0

    def why_not(self, s):
        """Why `s` can't run in this tree now, or None."""
        gone = missing_units(s)
        if gone:
            return "waits for " + ", ".join("unit %s (%s)" % (u, UNITS[u].what) for u in gone)
        if not os.environ.get(OLD_WHEEL_VAR):
            return "%s isn't set: it names the published 0.1.6 wheel, which this step needs" % OLD_WHEEL_VAR
        return None

    def start(self):
        if self.broken:
            raise StepFailed(self.broken)
        if self.world is None:
            try:
                self.world = World(check_wheel(os.environ[OLD_WHEEL_VAR]))
                build(self.world)
            except Exception as e:                               # noqa: BLE001  (every step says it, not one)
                self.broken = "the start, an index made by 0.1.6, couldn't be built: %s" % e
                raise StepFailed(self.broken)
        return self.world

    def run(self, s):
        """Run one step; StepFailed says which one and what it found."""
        with self.timed("the start, an index made by 0.1.6"):
            w = self.start()
        with self.timed(s.name):
            self._run(w, s)

    @contextlib.contextmanager
    def timed(self, what):
        since = time.monotonic()
        try:
            yield
        finally:
            took = time.monotonic() - since
            self.took += took
            if took >= 0.1:                                      # the start is made once
                sys.stderr.write("%6.0f s  %s\n" % (took, what))

    def _run(self, w, s):
        where = ""
        try:
            try:
                s.run(w)
            except subprocess.TimeoutExpired as e:
                raise StepFailed("a command didn't end within %d s: %s" % (e.timeout, " ".join(e.cmd[-4:])))
            finally:
                w.end_server()
                if w.keep:
                    dest = os.path.join(w.root, "kept", s.name)
                    shutil.copytree(str(w.home), dest, symlinks=True)
                    where = "\n  its home: %s" % dest
                    sys.stderr.write("%s: %s\n" % (s.name, dest))
        except AssertionError as e:
            raise StepFailed("the step \"%s\" (%s) failed:\n  %s%s" % (s.text, s.name, e, where)) from None

    def close(self):
        if self.world is not None:
            self.world.close()
            sys.stderr.write("%6.0f s  all steps of this file\n" % self.took)


def waiting(package=PKG):
    return [(s, missing_units(s, package)) for s in STEPS if missing_units(s, package)]


def main(argv):
    if argv != ["--waiting"]:
        sys.stderr.write("usage: _upgrade_harness.py --waiting\n")
        return 2
    left = waiting()
    for s, units in left:
        print("%s: %s\n    waits for %s" % (s.name, s.text, "; ".join("%s, %s (its sign: %s)" % (
            u, UNITS[u].what, UNITS[u].sign) for u in units)))
    print("%d of %d steps wait" % (len(left), len(STEPS)))
    own = going_back_lines() is None
    if own:
        print("docs/upgrading.md has no part %r yet: the steps that go back use the harness's own commands"
              % GOING_BACK)
    return 1 if left or own else 0


def test_case(part, name, module):
    """The test class of `part`, for `module` to hold as `name`: one test a step, in STEPS' order."""
    strict = os.environ.get(STRICT_VAR) == "1"

    class Case(unittest.TestCase):
        @classmethod
        def setUpClass(cls):
            cls.steps = Run()
            cls.addClassCleanup(cls.steps.close)

        def one(self, s):
            why = self.steps.why_not(s)
            if why and strict:
                self.fail("the step \"%s\" (%s) didn't run: %s" % (s.text, s.name, why))
            if why:
                self.skipTest(why)
            self.steps.run(s)

    def make(s):
        def test(self):
            self.one(s)
        test.__doc__ = s.text
        return test
    for n, s in enumerate((s for s in STEPS if s.part == part), 1):
        setattr(Case, "test_%02d_%s" % (n, s.name), make(s))
    Case.__name__ = Case.__qualname__ = name
    Case.__module__ = module
    return Case


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
