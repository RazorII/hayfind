"""_reader_plugin.py: what the reader-registry tests share: the example plug-in reader of docs/contracts.md
(every .txt file under one folder is one document), a second one that sets every field of how a source is
listed, shown and redacted (TALLY), a profile that installs them, and an index that takes a source the schema
doesn't list.

    from _reader_plugin import TEXTDIR, TALLY, write_plugin, write_profile, prepare_index

At import it reads the profile the process was given (HAYFIND_PROFILE), once: a profile written here is a copy
of it with the plug-in settings changed, never a replacement. stdlib only; runs on /usr/bin/python3 3.9 and the
venv.
"""
from __future__ import annotations

import copy
import json
import os
import re
import sqlite3
from pathlib import Path

import _owner

# The example reader, as a plug-in author writes it. Its folder comes from the profile (readers.textdir.root).
TEXTDIR = '''"""textdir.py: a plug-in reader. Every .txt file under one folder is one document.

The folder is the profile's readers.textdir.root (default ~/Notes-txt). Install it by naming the folder this
file is in under the profile's plugin_paths.
"""
import os

from hayfind import common as C
from hayfind import config
from hayfind.registry import ReaderSpec

ROOT = os.path.realpath(config.expand(config.load().get("readers.textdir.root", "~/Notes-txt")))


def scan(ctx):
    for dirpath, dirs, names in os.walk(ROOT):
        dirs.sort()
        for n in sorted(names):
            if C.deadline_passed(ctx.deadline):
                return
            if not n.endswith(".txt"):
                continue
            p = os.path.join(dirpath, n)
            st = os.stat(p)
            doc_id = "textdir:" + C.nfc(os.path.relpath(p, ROOT))
            key = "%d:%d" % (st.st_mtime_ns, st.st_size)
            if not ctx.full and ctx.known.get(doc_id) == key:
                yield C.Seen(doc_id)
                continue
            with open(p, encoding="utf-8", errors="replace") as f:
                text = C.nfc(f.read())
            date = C.zone_date(st.st_mtime)
            head = "Text: %s · %s\\n" % (n, date)
            yield C.Doc(doc_id=doc_id, source="textdir", title=n, date=date, date_last=date, path=p,
                        content_hash=C.sha256_text(text), source_key=key,
                        chunks=[C.ChunkIn(i, head + w, date) for i, w in enumerate(C.windows(text))],
                        extra={"folder": os.path.basename(dirpath)},
                        born=C.parse_ts(st.st_mtime).isoformat(timespec="seconds"))


READER = ReaderSpec(name="textdir", scan=scan, aliases=("txt",), label="Text", header_prefix="Text: ",
                    extra_keys=("folder",), result_field="text", result_from_extra=("folder",),
                    named_places=(ROOT,))
'''

# A reader that sets the six optional fields of how its source is listed, shown and redacted (docs/contracts.md
# 2.1): every line of a .tally file under one folder is one document, so the documents of one file share its
# path. It runs before every other plug-in reader (order 15) and is listed right after the files; its report
# panel is "Tallies"; its doc ids start with "tl:"; its text line comes from describe, which raises for a result
# without its own object (the generic line is used then); a withheld document shows its file's name; and a
# line that starts with "ticket_no:" or "batch:" is left alone by the card-number rule, in its documents only.
TALLY = '''"""tally.py: a plug-in reader. Every line of a .tally file under one folder is one document."""
import os

from hayfind import common as C
from hayfind import config
from hayfind.registry import ReaderSpec

ROOT = os.path.realpath(config.expand(config.load().get("readers.tally.root", "~/Tallies")))


def scan(ctx):
    for dirpath, dirs, names in os.walk(ROOT):
        dirs.sort()
        for n in sorted(names):
            if not n.endswith(".tally"):
                continue
            p = os.path.join(dirpath, n)
            st = os.stat(p)
            date = C.zone_date(st.st_mtime)
            rel = C.nfc(os.path.relpath(p, ROOT))
            with open(p, encoding="utf-8", errors="replace") as f:
                lines = [ln.rstrip("\\n") for ln in f]
            for i, line in enumerate(lines, 1):
                if not line.strip():
                    continue
                text = "Tally: %s · %s\\n%s" % (n, date, C.nfc(line))
                yield C.Doc(doc_id="tl:%s#%d" % (rel, i), source="tally", title="%s line %d" % (n, i), date=date,
                            date_last=date, path=p, content_hash=C.sha256_text(text), source_key="%d:%d" % (st.st_mtime_ns, i),
                            chunks=[C.ChunkIn(0, text, date)], extra={"file": rel, "line": str(i)},
                            born=C.parse_ts(st.st_mtime).isoformat(timespec="seconds"))


def describe(r):
    t = r["tally"]
    return "%s · line %s" % (t["file"], t["line"])


READER = ReaderSpec(name="tally", scan=scan, label="Tally", header_prefix="Tally: ", extra_keys=("file", "line"),
                    result_field="tally", result_from_extra=("file", "line"), order=15, named_places=(ROOT,),
                    listed_after="file", plural="Tallies", id_prefix="tl", describe=describe,
                    withheld_title="path", card_exempt_keys=("ticket_no", "batch"))
'''

# A second reader that wants a name the first one has, and one that wants a built-in reader's alias.
TWIN = '''from hayfind.registry import ReaderSpec


def scan(ctx):
    return iter(())


READER = ReaderSpec(name="textdir", scan=scan, aliases=("twin",))
'''
ALIAS_THIEF = '''from hayfind.registry import ReaderSpec


def scan(ctx):
    return iter(())


READER = ReaderSpec(name="jotter", scan=scan, aliases=("notes",))
'''

SOURCES_DDL = "CREATE TABLE IF NOT EXISTS sources(name TEXT PRIMARY KEY, first_seen TEXT NOT NULL, spec_hash TEXT);"


def write_plugin(folder, name="textdir.py", text=TEXTDIR):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text(text, encoding="utf-8")
    return folder


def _given_profile():
    """The profile this process was given (the runner's test profile), read once: write_profile starts from a
    copy of it, so the tags, tools, zone and reader values the other tests assume stay as they were."""
    p = os.environ.get("HAYFIND_PROFILE")
    if not p:
        return {"contract": "profile", "contract_version": 1}
    with open(p, encoding="utf-8") as f:
        return json.load(f)


GIVEN = _given_profile()
# The owner's plug-in folder (_owner), when the given profile names it: a world keeps it beside its own plug-ins,
# so the owner's readers the other tests assume stay installed.
KEPT = [p for p in (GIVEN.get("plugin_paths") or []) if _owner.HAVE and p == str(_owner.PLUGINS)]


def write_profile(path, plugin_paths=(), textdir_root=None, readers=None):
    """The given profile with plugin_paths set (after KEPT) and the example reader's folder set (or taken out);
    `readers` ({name: settings}) adds other plug-in readers' settings (TALLY's root)."""
    data = copy.deepcopy(GIVEN)
    data["plugin_paths"] = KEPT + [str(p) for p in plugin_paths]
    given_readers, readers = readers, data.setdefault("readers", {})
    readers.pop("textdir", None)
    if textdir_root is not None:
        readers["textdir"] = {"root": str(textdir_root)}
    for name, settings in sorted((given_readers or {}).items()):
        readers[name] = copy.deepcopy(settings)
    if not readers:
        del data["readers"]
    Path(path).write_text(json.dumps(data, indent=1), encoding="utf-8")
    return path


def prepare_index(index_db, now):
    """While the package's index schema still lists the allowed sources in a CHECK, make the index without
    that CHECK and with the sources table, as a migrated index has them, so a plug-in reader's documents can
    be stored. Once the schema has neither the list nor the version 1 layout, the code makes the index itself
    and this does nothing. Returns True when it made the index."""
    from hayfind import schema
    if str(schema.SCHEMA_VERSION) != "1" or "CHECK(source IN" not in schema.SCHEMA or Path(index_db).exists():
        return False
    ddl = re.sub(r"\s+CHECK\(source IN \([^)]*\)\)", "", schema.SCHEMA)
    db = sqlite3.connect(str(index_db))
    try:
        db.executescript("BEGIN;" + ddl + SOURCES_DDL + """
            INSERT INTO meta(key, value) VALUES ('schema_version', '%s');
            INSERT INTO meta(key, value) VALUES ('index_gen', '0');
            INSERT INTO meta(key, value) VALUES ('created', '%s');
            COMMIT;""" % (schema.SCHEMA_VERSION, now))
    finally:
        db.close()
    Path(index_db).chmod(0o600)
    return True
