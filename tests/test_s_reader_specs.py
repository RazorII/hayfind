"""test_s_reader_specs.py: the reader registry wired in. The built-in readers' specs and the tables they
reproduce, a plug-in reader found through the profile's plugin_paths in a folder outside this tree, refusals
that name both readers, the sources table, result_for unchanged for the built-in sources, and the documents
of a reader that is no longer installed.

    scripts/run-tests.sh test_s_reader_specs

The vector side of an uninstalled reader (the server's matrix, replay) is in test_v_reader_plugin.
"""
from __future__ import annotations

import collections
import contextlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import _harness
from _harness import PKG, SWEEP_DIR, require_temp_home  # noqa: E402
if SWEEP_DIR.is_dir() and str(SWEEP_DIR) not in sys.path:
    sys.path.insert(1, str(SWEEP_DIR))                   # the guard's lists, as test_s_collect has them

if not os.environ.get("HAYFIND_HOME"):
    raise SystemExit("test_s_reader_specs needs the temp tree the test runner (or selftest) gives every file")
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
import _owner                                            # noqa: E402
_owner.use_owner_plugins()            # the owner's purchase reader is a plug-in since the private split
GIVEN_PROFILE = os.environ.get("HAYFIND_PROFILE")       # the runner's test profile: kept, and copied, never replaced
require_temp_home("test_s_reader_specs")

from hayfind import common as C            # noqa: E402
from hayfind import collect as L           # noqa: E402
from hayfind import registry as R          # noqa: E402
from hayfind import sources as S           # noqa: E402
from hayfind import records                # noqa: E402
from hayfind import results                # noqa: E402
from hayfind import exact      # noqa: E402
from hayfind.file_links import FIELDS      # noqa: E402
from hayfind import cmd_search             # noqa: E402
from hayfind import cmd_status             # noqa: E402
from hayfind import client                 # noqa: E402
from hayfind import report    # noqa: E402
from hayfind import report_pdf             # noqa: E402
from hayfind import redact as X            # noqa: E402
from hayfind import guard as G             # noqa: E402
from hayfind.readers import apple, convo, files, pages         # noqa: E402
import _reader_plugin as PL                # noqa: E402

rows = _owner.plugin("purchase_rows") if _owner.HAVE else None    # the owner's purchase reader
OWNER_PATHS = [str(_owner.PLUGINS)] if _owner.HAVE else []

GOLDEN = Path(__file__).resolve().parent / "golden" / "source_tables.json"
BUILTIN_RUN_ORDER = ["convo", "file", "purchase", "note", "reminder", "page"]


def installed(names):
    """`names` as this process's readers have them: the purchase rows are the owner's reader, a plug-in since the
    private split, so they are there only with the private folder (_owner)."""
    return [n for n in names if _owner.HAVE or n != "purchase"]


RUN_ORDER = installed(BUILTIN_RUN_ORDER)


def _golden_tables():
    with open(str(GOLDEN), encoding="utf-8") as f:
        return {k: plain(v["value"]) for k, v in json.load(f)["tables"].items()}


def plain(v):
    if isinstance(v, dict):
        if set(v) == {"__tuple__"}:
            return [plain(x) for x in v["__tuple__"]]
        return {k: plain(x) for k, x in v.items()}
    if isinstance(v, list):
        return [plain(x) for x in v]
    return v


GOLDEN_T = _golden_tables()                 # the six readers' tables before the registry (and the private split)
SOURCES = installed(GOLDEN_T["SOURCES"])   # the golden SOURCES as the readers installed here list them
# The report's panels: the package's five as it has always titled and ordered them, and the owner's purchase rows, a
# plug-in now, right after the files (its spec's listed_after), titled by its spec's plural.
PANELS = installed(["convo", "file", "purchase", "page", "note", "reminder"])
PANEL_TITLES = {"convo": "Conversations", "file": "Files", "page": "Web pages", "note": "Notes",
                "reminder": "Reminders", "purchase": "Purchases"}


def golden_installed(t):
    """The golden tables (the six readers before the split) as the readers installed here reproduce them: without
    the owner's folder, every purchase entry left out (the reader, its aliases and its header prefix)."""
    if _owner.HAVE:
        return t
    t = dict(t)
    for k in ("SOURCES", "GROUPED_SOURCES", "ORDER", "PROTECTED"):
        t[k] = type(t[k])(installed(t[k]))
    for k in ("SOURCE_LABELS", "EXTRA_KEYS", "READERS"):
        t[k] = {n: v for n, v in t[k].items() if n != "purchase"}
    for k in ("SOURCE_ALIASES", "ALIASES"):
        t[k] = {w: n for w, n in t[k].items() if n != "purchase"}
    t["HEADER_PREFIXES"] = type(t["HEADER_PREFIXES"])(h for h in t["HEADER_PREFIXES"] if not h.startswith("Purchase"))
    return t


QUOKKA = "The quokka lantern festival glows violet beside the marmalade lighthouse."


def tmpdir(prefix):
    return Path(os.path.realpath(tempfile.mkdtemp(prefix=prefix, dir="/tmp")))


class Profile(object):
    """HAYFIND_PROFILE pointed at a copy of the given profile naming these plug-in folders, and the process's
    registry built again from it; on the way out, the given profile again."""

    def __init__(self, plugin_paths=(), textdir_root=None):
        self.plugin_paths, self.textdir_root = list(plugin_paths), textdir_root

    def __enter__(self):
        self.dir = tmpdir("hf-pr-")
        self.path = PL.write_profile(self.dir / "profile.json", self.plugin_paths, self.textdir_root)
        os.environ["HAYFIND_PROFILE"] = str(self.path)
        self.reg = S.registry(refresh=True)
        return self

    def __exit__(self, *a):
        if GIVEN_PROFILE is None:
            os.environ.pop("HAYFIND_PROFILE", None)
        else:
            os.environ["HAYFIND_PROFILE"] = GIVEN_PROFILE
        S.registry(refresh=True)
        shutil.rmtree(str(self.dir), ignore_errors=True)


class Home(object):
    """A fresh state folder with common's paths pointed into it (the readers' own named places are left as
    they are), an index that can hold a plug-in reader's documents, and the collector's alerts caught."""

    def __enter__(self):
        self.dir = tmpdir("hf-rh-")
        h = self.dir / "home"
        h.mkdir(mode=0o700)
        run = h / "run"
        self.patches = [mock.patch.object(C, "HOME", h)]
        for name, p in {"index_db": h / "index.db", "log_db": h / "log.db", "vec_dir": h / "vec",
                        "pages": h / "pages", "snap": h / "pages" / "snap", "staging": h / "staging",
                        "stores": h / "stores", "run": run, "collect_lock": run / "collect.lock",
                        "logs": h / "logs", "state": h / "state"}.items():
            self.patches.append(mock.patch.object(C.P, name, p))
        self.alerts = []
        self.patches.append(mock.patch.object(L, "_alert", lambda kind, subject, body: self.alerts.append(kind)))
        for p in self.patches:
            p.start()
        PL.prepare_index(C.P.index_db, C.now_iso())
        self.dbs = []
        return self

    def __exit__(self, *a):
        for db in self.dbs:
            db.close()
        for p in reversed(self.patches):
            p.stop()
        shutil.rmtree(str(self.dir), ignore_errors=True)

    def db(self, readonly=False):
        db = C.open_index(readonly=readonly)
        self.dbs.append(db)
        return db

    def q(self, sql, *args):
        return self.db().execute(sql, args).fetchall()

    def has_sources_table(self):
        return bool(self.q("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sources'"))


def textdir_world(base):
    """A plug-in folder outside this tree holding the example reader, and the folder of .txt files it reads."""
    plugins = PL.write_plugin(base / "plugins")
    root = base / "texts"
    (root / "garden").mkdir(parents=True)
    (root / "garden" / "festival.txt").write_text(QUOKKA + "\n", encoding="utf-8")
    (root / "shopping.txt").write_text("Buy a cast iron kettle and seven saffron candles.\n", encoding="utf-8")
    return plugins, root

# ====================================================================== the built-in readers


class TestBuiltinSpecs(unittest.TestCase):
    """The package's readers, and the owner's purchase reader from the private plug-in folder: the six the golden tables
    hold. Without that folder, the package's five and the golden tables without the purchase entries."""

    @classmethod
    def setUpClass(cls):
        cls.reg = R.discover(plugin_paths=OWNER_PATHS, entry_points=False)
        cls.specs = {s.name: s for s in cls.reg.specs()}
        cls.t = golden_installed(dict(GOLDEN_T))

    def test_every_builtin_module_declares_valid_specs(self):
        for mod in (apple, convo, files, pages) + ((rows,) if rows else ()):
            specs = R.specs_from_module(mod)
            self.assertTrue(specs, mod.__name__)
            for spec in specs:
                self.assertEqual(R.validate(spec), [], spec.name)
        self.assertEqual(self.reg.refused, [])
        self.assertEqual(self.reg.names(), RUN_ORDER)

    def test_the_specs_reproduce_the_golden_tables(self):
        t, sp, reg = self.t, self.specs, self.reg
        self.assertEqual(sorted(sp), sorted(t["SOURCES"]))
        self.assertEqual(S.names(), t["SOURCES"])                                # the listing order
        self.assertEqual([n for n in reg.names() if sp[n].grouped], t["GROUPED_SOURCES"])
        self.assertEqual({n: s.label for n, s in sp.items()}, t["SOURCE_LABELS"])
        self.assertEqual(sorted(s.header_prefix for s in sp.values()), sorted(t["HEADER_PREFIXES"]))
        since = ("kind", "truncated", "unread", "members", "members_left")       # the files reader's, from 0.2.0 on
        self.assertEqual({n: [k for k in s.extra_keys if n != "file" or k not in since] for n, s in sp.items()},
                         t["EXTRA_KEYS"])
        self.assertLessEqual(set(since), set(sp["file"].extra_keys))
        self.assertEqual({n: reg.origin(n)[len("builtin:"):] for n in sp if n != "purchase"},
                         {n: m for n, m in t["READERS"].items() if n != "purchase"})
        if _owner.HAVE:
            self.assertEqual(reg.origin("purchase"), "plugin:" + str(_owner.PLUGINS / "purchase_rows.py"))
        self.assertEqual(reg.names(), t["ORDER"])
        self.assertEqual([n for n in reg.names() if sp[n].probe is not None], t["PROTECTED"])
        self.assertEqual(reg.alias_map(), t["SOURCE_ALIASES"])
        # The collector took every alias but "chat", which only the command line knew; one map serves both now.
        self.assertEqual({w: n for w, n in reg.alias_map().items() if w != "chat"}, t["ALIASES"])
        self.assertEqual(reg.alias_map()["chat"], "convo")
        for s in sp.values():
            self.assertTrue(set(s.stat_keys) <= set(S.STAT_KEYS["collect"]), s.name)

    def test_the_amendment_fields(self):
        sp = self.specs
        own = _owner.HAVE                                 # the purchase reader's fields, only with the owner's folder
        self.assertEqual({n: s.on_gone for n, s in sp.items() if s.on_gone != "delete"}, {"convo": "missing"})
        self.assertEqual({n: s.meta_prefix for n, s in sp.items() if s.meta_prefix},
                         dict({"file": "file:"}, **({"purchase": "rows_key:"} if own else {})))
        self.assertEqual([n for n, s in sp.items() if s.claims], ["purchase"] if own else [])
        self.assertEqual(sp["page"].after, ("convo",))
        self.assertEqual(sorted(n for n, s in sp.items() if s.permissions == ("full_disk_access",)),
                         installed(["file", "note", "purchase", "reminder"]))
        self.assertEqual(sorted(n for n, s in sp.items() if s.result is not None), installed(["convo", "page", "purchase"]))
        self.assertEqual(S.result_fields(), ["session", "page", "note", "reminder"] + (["row"] if own else []))
        # How each source is listed, shown and redacted: the package's readers set only the files' withheld title;
        # the owner's purchase reader sets all six, which keep its listing, panel, answers, text line, withheld
        # titles and card exemptions as the package's own tables had them before the split.
        display = {n: (s.listed_after, s.plural, s.id_prefix, s.describe is not None, s.withheld_title,
                       s.card_exempt_keys) for n, s in sp.items()}
        want = {n: ("", "", "", False, "path" if n == "file" else "id", ()) for n in sp if n != "purchase"}
        if own:
            want["purchase"] = ("file", "Purchases", "row", True, "path", rows.ID_COLUMNS)
            self.assertTrue(rows.ID_COLUMNS)
        self.assertEqual(display, want)
        for s in sp.values():
            self.assertRegex(R.spec_hash(s), r"\A[0-9a-f]{64}\Z")
            self.assertTrue(s.named_places, s.name)

    def test_the_roots_come_from_the_named_places(self):
        roots = dict(C.ROOTS)
        self.assertEqual(list(roots), RUN_ORDER)
        self.assertEqual(roots["note"], [Path(os.environ["HAYFIND_NOTES_DB"]), C.P.stores])
        if _owner.HAVE:
            self.assertEqual(roots["file"], roots["purchase"])
        self.assertEqual(roots["page"], [C.P.pages])

    def test_collect_help_and_unknown_source(self):
        with self.assertRaises(ValueError) as cm:
            L._order(["mail"])
        self.assertIn(", ".join(RUN_ORDER), str(cm.exception))
        self.assertEqual(L._order(["pages", "chat", "Notes"]), ["convo", "note", "page"])
        self.assertEqual(L._parse_sources([]), RUN_ORDER)
        mods = L._modules(RUN_ORDER)
        self.assertEqual([(m, a, s) for m, a, s in mods if len(s) > 1],
                         [("hayfind.readers.apple", "scan", ["note", "reminder"])])

    def test_keyonly_is_one_shared_type(self):
        self.assertIs(files.KeyOnly, records.KeyOnly)
        k = records.KeyOnly("file:a.md", "1:2")
        self.assertEqual((k.date, k.date_last), (None, None))

# ====================================================================== result_for, as it was


def _snippet_before(text, needle=None, width=300):
    lines = (text or "").split("\n")
    body_lines = lines[1:] if len(lines) > 1 and lines[0].startswith(tuple(GOLDEN_T["HEADER_PREFIXES"])) else lines
    if needle:
        n = C.nfc(needle).casefold()
        for ln in body_lines:
            i = C.nfc(ln).casefold().find(n)
            if i >= 0:
                start = max(0, i - width // 3)
                piece = ln[start:start + width].strip()
                return ("…" if start else "") + piece + ("…" if start + width < len(ln) else "")
    flat = " ".join(" ".join(body_lines).split()) or " ".join(" ".join(lines).split())
    if len(flat) <= width:
        return flat
    cut = flat[:width].rsplit(" ", 1)[0] or flat[:width]
    return cut + " …"


def result_for_before(db, group, rank, snippet_from=None):
    """result_for as it was before the reader registry, with the tables it read then."""
    rep = group["rep"]
    doc_id, source, title, date, path, state, extra_s = db.execute(
        "SELECT doc_id, source, title, date, path, state, extra FROM documents WHERE doc_id=?", (rep,)).fetchone()
    extra = json.loads(extra_s or "{}")
    keys = GOLDEN_T["EXTRA_KEYS"].get(source, ())
    extra = {k: v for k, v in extra.items() if k in keys}
    ch = db.execute("SELECT seq, date, text FROM chunks WHERE chunk_id=?", (group.get("best_chunk"),)).fetchone()
    docs = group.get("docs") or [rep]
    paths = dict(db.execute("SELECT doc_id, path FROM documents WHERE doc_id IN (%s)" % ",".join("?" * len(docs)),
                            docs).fetchall())
    res = {
        "rank": rank, "doc_id": doc_id, "source": source, "title": title, "date": date, "path": path,
        "locations": [paths.get(d) for d in docs if paths.get(d)],
        "snippet": _snippet_before(ch[2], snippet_from) if ch else "",
        "chunk_seq": ch[0] if ch else None, "chunk_date": ch[1] if ch else None,
        "score_vec": results._round(group.get("score_vec", group.get("score"))),
        "score_rr": results._round(group.get("score_rr")),
        "state": state,
        "session": None, "page": None, "note": None, "reminder": None, "row": None,
    }
    if source == "convo":
        sid = doc_id.split(":", 1)[1]
        res["session"] = {"id": sid, "short": sid[:8], "project": extra.get("project")}
    elif source == "page":
        sessions = [r[0] for r in db.execute(
            "SELECT value FROM doc_tags WHERE doc_id=? AND kind='session' ORDER BY value", (doc_id,))]
        res["page"] = {"url": extra.get("url") or path, "snapshot": extra.get("snapshot"),
                       "fetched_at": extra.get("fetched_at"), "origin": extra.get("origin"), "sessions": sessions}
    elif source == "note":
        res["note"] = {"folder": extra.get("folder")}
    elif source == "reminder":
        res["reminder"] = {k: extra.get(k) for k in ("list", "open", "due", "done")}
    elif source == "purchase":
        res["row"] = {"file": extra.get("file"), "key": extra.get("row_key"), "store": extra.get("store")}
    return res


def doc(doc_id, source, path, text, extra=None, title="", sessions=(), date="2026-10-01"):
    return C.Doc(doc_id=doc_id, source=source, title=title, date=date, date_last=date, path=path,
                 content_hash=C.sha256_text(text), source_key="k", chunks=[C.ChunkIn(0, text, date)],
                 extra=extra or {}, sessions=list(sessions), born=date + "T09:00:00+00:00")


SID = "796cce8f-02fb-4bd4-8fb2-0f9929386ddd"
SIX = [
    doc("convo:" + SID, "convo", "-proj/%s.jsonl" % SID, "Session: Churn · 2026-08-10\nOwner: the 4 kg one fits",
        {"project": "-proj", "cwd": "/x", "title_source": "aiTitle"}, title="Churn"),
    doc("page:https://example.com/r", "page", "https://example.com/r", "Page: Review · https://example.com/r\nquiet",
        {"url": "https://example.com/r", "snapshot": "example.com-r.md", "fetched_at": "2026-08-10", "origin": "live"},
        sessions=(SID, "aaaa")),
    doc("page:https://example.com/s", "page", "https://example.com/s", "Page: Bare\nno url in extra", {}),
    doc("file:notes/plan.md", "file", "notes/plan.md", "File: notes/plan.md\nthe plan body",
        {"folder": "notes", "ext": ".md"}, title="Plan"),
    doc("row:shop/l.csv#1-1", "purchase", "shop/l.csv", "Purchase: Shop · 2026-08-14\nitem: churn",
        {"store": "Shop", "file": "shop/l.csv", "row_key": "1-1", "order_status": "delivered"}),
    doc("note:N", "note", "", "Note: N · Ideas · 2026-01-01\nidea", {"folder": "Ideas"}),
    doc("rem:abcd1234:1", "reminder", "", "Reminder · Home · open\nwater the plants",
        {"list": "Home", "open": True, "due": "2026-10-02", "done": None, "store": "s1"}),
    doc("note:W", "note", "", "Note · note:W [chunk withheld: secret scan]", {}),
]


class TestResultForUnchanged(unittest.TestCase):
    def test_byte_identical_for_the_six_sources(self):
        """Every source's result as result_for gave it before the registry: the purchase row's with the owner's
        reader (a plug-in since the split), the other five's always."""
        six = [d for d in SIX if _owner.HAVE or d.source != "purchase"]
        with Home() as h:
            db = h.db()
            for d in six:
                L.replace_doc(db, d)
            db.commit()
            ids = {d.doc_id: db.execute("SELECT chunk_id FROM chunks WHERE doc_id=?", (d.doc_id,)).fetchone()[0]
                   for d in six}
            seen_sources = set()
            for d in six:
                cid = ids[d.doc_id]
                g = C.fold_and_group(db, [cid], {cid: 0.5}, 1)[0]
                for group, kw in ((g, {}), (dict(g, score_rr=4.2), {}), (g, {"snippet_from": "THE"})):
                    new, old = C.result_for(db, group, 3, **kw), result_for_before(db, group, 3, **kw)
                    if not _owner.HAVE:          # no purchase reader installed: no row field in any result
                        self.assertIsNone(old.pop("row"), d.doc_id)
                    keys = list(new)                     # the result's flags (docs/contracts.md 3.3) follow state
                    self.assertEqual(keys[keys.index("state") + 1], "flags", d.doc_id)
                    self.assertEqual(new.pop("flags"), [], d.doc_id)
                    for k in FIELDS:                     # its place and links: a file's only (test_s_file_links)
                        has = d.source == "file" and k in ("full_path", "where", "mac_link")
                        self.assertEqual(new.pop(k) is not None, has, (d.doc_id, k))
                    self.assertEqual(new.pop("mentions"), [], d.doc_id)          # (test_s_mentions)
                    self.assertIsNone(new.pop("place"), d.doc_id)                # 0.2.0's (test_s_places)
                    self.assertIsNone(new.pop("inside"), d.doc_id)               # 0.2.0's (test_s_archive_results)
                    for ensure_ascii in (True, False):
                        self.assertEqual(json.dumps(new, ensure_ascii=ensure_ascii),
                                         json.dumps(old, ensure_ascii=ensure_ascii), d.doc_id)
                seen_sources.add(d.source)
            self.assertEqual(seen_sources, set(SOURCES))

    def test_grouping_unchanged(self):
        with Home() as h:
            db = h.db()
            twins = [doc("file:a/x.md", "file", "a/x.md", "File: a/x.md\nsame"),
                     doc("file:b/x.md", "file", "b/x.md", "File: b/x.md\nsame"),
                     doc("note:1", "note", "", "Note: 1\nsame"), doc("note:2", "note", "", "Note: 2\nsame")]
            for d in twins:
                d.content_hash = "same"
                L.replace_doc(db, d)
            db.commit()
            cids = [r[0] for r in db.execute("SELECT chunk_id FROM chunks ORDER BY chunk_id")]
            groups = C.fold_and_group(db, cids, {c: 1.0 for c in cids}, 10)
            self.assertEqual([g["docs"] for g in groups], [["file:a/x.md", "file:b/x.md"], ["note:1"], ["note:2"]])

# ====================================================================== plug-in readers


class TestPluginReaders(unittest.TestCase):
    def setUp(self):
        self.base = tmpdir("hf-rp-")
        self.addCleanup(shutil.rmtree, str(self.base), True)
        self.plugins, self.root = textdir_world(self.base)

    def test_a_folder_outside_this_tree_is_found(self):
        tree = os.path.realpath(str(_harness.ROOT))
        self.assertFalse(str(self.plugins).startswith(tree + os.sep))
        with Profile([self.plugins], self.root) as p:
            reg = p.reg
            self.assertEqual(reg.refused, [])
            self.assertEqual(reg.origin("textdir"), "plugin:%s" % (self.plugins / "textdir.py"))
            self.assertEqual(S.names(), SOURCES + ["textdir"])
            self.assertEqual(S.run_order(), installed(["convo", "file", "purchase", "note", "reminder", "textdir", "page"]))
            self.assertEqual((S.resolve("TXT"), S.label("textdir"), S.extra_keys("textdir")),
                             ("textdir", "Text", ("folder",)))
            self.assertIn("Text: ", S.header_prefixes())
            self.assertEqual(S.result_fields()[-1], "text")
            self.assertEqual(C.ROOTS["textdir"], [self.root])
            self.assertEqual(cmd_search.parse_sources(["txt,notes"]), ["textdir", "note"])
            self.assertEqual(cmd_search.parse_sources(None), SOURCES + ["textdir"])
            self.assertEqual(C.Scope().sources, SOURCES + ["textdir"])
            st = cmd_status._readers()
            self.assertIn({"name": "textdir", "origin": reg.origin("textdir"), "permissions": []}, st["installed"])
        self.assertNotIn("textdir", S.registry())

    def test_b_collisions_are_refused_naming_both(self):
        twin = PL.write_plugin(self.base / "twin", "twin.py", PL.TWIN)
        thief = PL.write_plugin(self.base / "thief", "thief.py", PL.ALIAS_THIEF)
        with Profile([self.plugins, twin, thief], self.root) as p:
            errs = {e.reader: e for e in p.reg.refused}
            self.assertEqual(sorted(errs), ["jotter", "textdir"])
            e = errs["textdir"]
            self.assertEqual((e.code, e.other), ("collision", "textdir"))
            self.assertEqual((e.origin, e.other_origin), ("plugin:%s" % (twin / "twin.py"),
                                                          "plugin:%s" % (self.plugins / "textdir.py")))
            for part in ("'textdir'", e.origin, e.other_origin):
                self.assertIn(part, str(e))
            e = errs["jotter"]
            self.assertEqual((e.code, e.other, e.other_origin), ("collision", "note", "builtin:hayfind.readers.apple"))
            for part in ("'jotter'", "'notes'", "'note'", e.origin, "builtin:hayfind.readers.apple"):
                self.assertIn(part, str(e))
            self.assertEqual(S.resolve("notes"), "note")                      # the first reader keeps its words
            with Home() as h:
                out = L.run(["textdir"])
                self.assertTrue(out["ok"], out)
                self.assertEqual(len(out["readers_refused"]), 2)
                self.assertIn("reader-refused", h.alerts)
                st = cmd_status.gather_status(scan=False)
                self.assertEqual(len(st["readers"]["refused"]), 2)
                self.assertIn("reader refused: collision", cmd_status.render_status(st))
            with self.assertRaises(R.RegistryError) as cm:
                R.discover(plugin_paths=[self.plugins, twin], strict=True)
            self.assertEqual(cm.exception.code, "collision")

    def test_c_a_plugin_is_collected_and_found(self):
        with Profile([self.plugins], self.root) as p, Home() as h:
            out = L.run(["txt"])
            self.assertTrue(out["ok"], out)
            self.assertEqual(out["docs_changed"], 2)
            self.assertNotIn("readers_refused", out)
            self.assertEqual(sorted(r[0] for r in h.q("SELECT doc_id FROM documents WHERE source='textdir'")),
                             ["textdir:garden/festival.txt", "textdir:shopping.txt"])
            if h.has_sources_table():
                self.assertEqual(h.q("SELECT name, spec_hash FROM sources WHERE name='textdir'"),
                                 [("textdir", R.spec_hash(p.reg.get("textdir")))])
            db = h.db(readonly=True)
            groups, strings, how = exact.exact_groups(db, "quokka lantern festival", C.Scope())
            res = exact.results(db, groups, strings, 5)
            self.assertEqual(res[0]["doc_id"], "textdir:garden/festival.txt")
            self.assertEqual(res[0]["text"], {"folder": "garden"})
            self.assertEqual(res[0]["snippet"], QUOKKA)
            self.assertEqual(client.describe(res[0]), "festival.txt · garden")
            out = L.run(["textdir"])                                         # unchanged: seen, nothing new
            self.assertEqual((out.get("docs_changed", 0), out.get("docs_unchanged")), (0, 2))

    def test_d_an_uninstalled_reader_keeps_its_documents(self):
        with Home() as h:
            with Profile([self.plugins], self.root):
                self.assertTrue(L.run(["textdir"])["ok"])
            with Profile():
                self.assertNotIn("textdir", S.names())
                with self.assertRaises(ValueError):
                    L.run(["textdir"])                                       # nothing to scan it with
                out = L.run(["page"])
                self.assertTrue(out["ok"], out)
                self.assertEqual(h.q("SELECT count(*) FROM documents WHERE source='textdir'"), [(2,)])
                db = h.db(readonly=True)
                self.assertIn("textdir", S.known(db))
                self.assertEqual(S.code_order(S.known(db)), SOURCES + ["textdir"])
                self.assertEqual(S.not_installed(S.known(db)), ["textdir"])
                groups, strings, _ = exact.exact_groups(db, "quokka lantern festival", C.Scope())
                res = exact.results(db, groups, strings, 5)
                self.assertEqual(res[0]["doc_id"], "textdir:garden/festival.txt")
                self.assertNotIn("text", res[0])
                self.assertEqual(client.describe(res[0]), "festival.txt")
                only = C.Scope(sources=cmd_search.parse_sources(["textdir"], known=lambda: S.known(db)))
                self.assertEqual(only.sources, ["textdir"])
                groups, _, _ = exact.exact_groups(db, "saffron candles", only)
                self.assertEqual([g["rep"] for g in groups], ["textdir:shopping.txt"])
                groups, _, _ = exact.exact_groups(db, "saffron candles", C.Scope(sources=["file"]))
                self.assertEqual(groups, [])
                with self.assertRaises(ValueError):
                    cmd_search.parse_sources(["nosuch"], known=lambda: S.known(db))
                st = cmd_status.gather_status(scan=False)
                self.assertEqual(st["index"]["not_installed"], ["textdir"])
                self.assertEqual(st["index"]["documents"]["textdir"], {"live": 2})
                text = cmd_status.render_status(st)
                self.assertIn("textdir   live 2   (reader not installed: still searchable)", text)

    def test_e_meta_prefix_and_on_gone(self):
        ledger = PL.write_plugin(self.base / "ledger", "ledger.py", LEDGER)
        state = self.base / "ledger-state.json"
        state.write_text(json.dumps(["a", "b"]))
        with Profile([ledger]), Home() as h:
            os.environ["LEDGER_STATE"] = str(state)
            self.addCleanup(os.environ.pop, "LEDGER_STATE", None)
            self.assertTrue(L.run(["ledger"])["ok"])
            self.assertEqual(h.q("SELECT key, value FROM meta WHERE key LIKE 'ledger:%' OR key LIKE 'other:%'"),
                             [("ledger:seen", "a,b")])
            state.write_text(json.dumps(["a"]))
            out = L.run(["ledger"])
            self.assertEqual(out["docs_missing"], 1)
            self.assertEqual(h.q("SELECT doc_id, state FROM documents ORDER BY doc_id"),
                             [("ledger:a", "live"), ("ledger:b", "missing")])
            self.assertEqual(json.loads(state.with_suffix(".meta").read_text()), {"ledger:seen": "a,b"})

    def test_f_claims_keep_a_file_from_the_files_reader(self):
        clip = PL.write_plugin(self.base / "clip", "clip.py", CLIPPER)
        tree = self.base / "tree"
        (tree / "keep").mkdir(parents=True)
        for rel in ("keep/claimed.md", "keep/other.md"):
            (tree / rel).write_text("# A note\n\nsome words\n")
        ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=self.base / "staging")
        with Profile([clip]), mock.patch.object(C, "FIRST_ROOT", tree), mock.patch.object(C, "ROOT_PATHS", (tree,)):
            self.assertTrue(files.claimed("keep/claimed.md"))
            self.assertEqual(sorted(rel for rel, _, _, _ in files._candidates(ctx)), ["keep/other.md"])
        with mock.patch.object(C, "FIRST_ROOT", tree), mock.patch.object(C, "ROOT_PATHS", (tree,)):
            self.assertEqual(sorted(rel for rel, _, _, _ in files._candidates(ctx)),
                             ["keep/claimed.md", "keep/other.md"])

    def test_g_keyonly_and_unknown_items(self):
        keyed = PL.write_plugin(self.base / "keyed", "keyed.py", KEYED)
        with Profile([keyed]), Home() as h:
            os.environ["KEYED_PASS"] = "1"
            self.addCleanup(os.environ.pop, "KEYED_PASS", None)
            self.assertTrue(L.run(["keyed"])["ok"])
            os.environ["KEYED_PASS"] = "2"
            out = L.run(["keyed"])
            self.assertEqual(out.get("docs_unchanged"), 1)
            self.assertEqual(h.q("SELECT source_key, date FROM documents"), [("k2", "2026-11-02")])

    def test_h_the_other_places_that_name_sources(self):
        with Profile([self.plugins], self.root):
            rows_ = [{"src": "textdir"}, {"src": "gone"}, {"src": None}]
            self.assertEqual(report._sources_of(rows_), SOURCES + ["textdir", "gone"])
            self.assertEqual(report_pdf.source_panels(rows_),
                             [(s, PANEL_TITLES[s]) for s in PANELS] + [("textdir", "Text"), ("gone", "gone")])
            d = doc("textdir:x.txt", "textdir", "/x.txt", "Text: x.txt\nbody", {"folder": "x"})
            self.assertEqual(X.withheld_line(d), "Text · textdir:x.txt [chunk withheld: secret scan]")
            self.assertEqual(X._meta_lines(d)[2], ("extra", "folder", "extra.folder: x"))
            with self.assertRaises(ValueError):
                X._meta_lines(doc("gone:1", "gone", "", "x"))
        self.assertEqual(report_pdf.source_panels(), [(s, PANEL_TITLES[s]) for s in PANELS])

    def test_i_a_profile_that_cant_be_read(self):
        """A named profile that isn't there stops collect with a usage error, and the guard's stores rule,
        which asks the registry for the readers that own a copy, then finds no owner (it fails closed)."""
        with mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(self.base / "no-such-profile.json")}), \
                mock.patch.dict(S._STATE, {"registry": None, "views": None}):
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(L.main(["--source", "page"]), 2)
            self.assertIn("collect: unreadable: no profile at", err.getvalue())
            self.assertEqual(G._store_owners(os.path.join(str(C.P.stores), "copy.sqlite")), set())  # ROOTS can't answer
            with mock.patch.object(C, "ROOTS", {"note": [C.P.stores]}):
                self.assertEqual(G._store_owners(os.path.join(str(C.P.stores), "copy.sqlite")), set())
                why = G.refuse_deep(os.path.join(str(C.P.stores), "copy.sqlite"))
            self.assertTrue(why and "the apple reader only" in why, why)
            with self.assertRaises(ValueError):
                cmd_search.parse_sources(None)
        with mock.patch.object(C, "ROOTS", {"note": [C.P.stores]}):
            self.assertEqual(G._store_owners(os.path.join(str(C.P.stores), "copy.sqlite")), {"hayfind.readers.apple"})

# ====================================================================== a process whose guard can't load


CHILD = r'''
import importlib.abc, json, sys
sys.path[0:0] = [sys.argv[1]]


class NoGuard(importlib.abc.MetaPathFinder):
    """The guard can't load its lists in this process, whatever the tree ships: its import fails."""

    def find_spec(self, name, path=None, target=None):
        if name == "hayfind.guard":
            raise ImportError("the guard's deny lists can't be loaded here")
        return None


sys.meta_path.insert(0, NoGuard())
from hayfind import sources
out = {"names": sources.names(), "roots": sorted(sources.build_roots(None))}
from hayfind.readers import files
try:
    files.G.walk
    out["guard"] = "usable"
except ImportError:
    out["guard"] = "unavailable"
try:
    import hayfind.guard
    out["import"] = "ok"
except ImportError:
    out["import"] = "ImportError"
print(json.dumps(out))
'''


class TestWithoutTheGuardsLists(unittest.TestCase):
    """A process whose guard fails to import (made to fail here, so this runs on every tree) still reads the
    readers' specs, and no reader in it can scan."""

    def test_the_specs_load_and_no_scan_can_run(self):
        env = {k: v for k, v in os.environ.items() if k.startswith("HAYFIND_")}
        env.update({"PATH": "/usr/bin:/bin", "HOME": os.environ.get("HOME", "/nonexistent"),
                    "PYTHONDONTWRITEBYTECODE": "1"})
        r = subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", CHILD, str(PKG.parent)], env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        got = json.loads(r.stdout.strip().splitlines()[-1])
        self.assertEqual(got, {"names": SOURCES, "roots": sorted(RUN_ORDER),
                               "guard": "unavailable", "import": "ImportError"})

# ====================================================================== plug-ins the tests above load


LEDGER = '''import json, os
from hayfind import common as C
from hayfind.registry import ReaderSpec


def scan(ctx):
    path = os.environ["LEDGER_STATE"]
    with open(path[:-5] + ".meta", "w") as f:
        json.dump(ctx.meta, f)
    for k in json.load(open(path)):
        if ctx.known.get("ledger:" + k) == "k":
            yield C.Seen("ledger:" + k)
            continue
        yield C.Doc(doc_id="ledger:" + k, source="ledger", title=k, date="2026-11-01", date_last="2026-11-01",
                    path="", content_hash=C.sha256_text(k), source_key="k",
                    chunks=[C.ChunkIn(0, "Ledger: " + k + "\\nentry " + k, "2026-11-01")], born="2026-11-01T09:00:00+00:00")
    ctx.meta_out["ledger:seen"] = "a,b"
    ctx.meta_out["other:key"] = "x"


READER = ReaderSpec(name="ledger", scan=scan, header_prefix="Ledger: ", meta_prefix="ledger:", on_gone="missing")
'''

CLIPPER = '''from hayfind.registry import ReaderSpec


def scan(ctx):
    return iter(())


READER = ReaderSpec(name="clipper", scan=scan, claims=lambda rel: rel == "keep/claimed.md")
'''

KEYED = '''import os
from hayfind import common as C
from hayfind.records import KeyOnly
from hayfind.registry import ReaderSpec


class Odd(object):
    doc_id = "keyed:1"


def scan(ctx):
    if os.environ["KEYED_PASS"] == "1":
        yield C.Doc(doc_id="keyed:1", source="keyed", title="one", date="2026-11-01", date_last="2026-11-01",
                    path="", content_hash=C.sha256_text("one"), source_key="k1",
                    chunks=[C.ChunkIn(0, "Keyed: one\\nbody", "2026-11-01")], born="2026-11-01T09:00:00+00:00")
    else:
        yield Odd()
        yield KeyOnly("keyed:1", "k2", "2026-11-02", "2026-11-02")


READER = ReaderSpec(name="keyed", scan=scan)
'''


if __name__ == "__main__":
    unittest.main()
