"""test_s_golden_tables.py - the package's source tables equal tests/golden/source_tables.json, but for the
sources whose readers left the package, and docs/schema-v2.sql is the package's index schema with exactly the
version 2 changes.

    scripts/run-tests.sh test_s_golden_tables

The golden was generated from the flat engine the package was made from (its generator is kept with the
build, outside this tree). The tables are read from the package at run time (import), so re-exports are checked as well as definitions;
the run needs the test environment every other test_s_* file runs in (a temp state folder). A source whose
reader module the golden names but the package doesn't ship (the purchase rows, a plug-in since the private
split) is left out of every table the package is compared with: the package names no source it doesn't ship,
and such a reader declares its listing, display and redaction in its own spec (docs/contracts.md 2.1).
"""
from __future__ import annotations

import ast
import importlib
import importlib.util
import json
import re
import sqlite3
import sys
import unittest
from pathlib import Path

# _harness puts the package on sys.path (work tree or deploy) and refuses a state home outside the temp folders.
from _harness import DOCS, PKG, SWEEP_DIR  # noqa: E402
if SWEEP_DIR.is_dir() and str(SWEEP_DIR) not in sys.path:
    sys.path.insert(1, str(SWEEP_DIR))         # the guard's lists: hayfind.collect imports the guard, as in test_s_collect

GOLDEN = Path(__file__).resolve().parent / "golden" / "source_tables.json"
SCHEMA_V2 = DOCS / "schema-v2.sql"
NEW_IN_V2 = {"sources", "doc_producer", "forgotten"}


def canon(v):
    """The golden's encoding: tuples and sets tagged (sets sorted), dict keys as strings."""
    if isinstance(v, tuple):
        return {"__tuple__": [canon(x) for x in v]}
    if isinstance(v, (set, frozenset)):
        return {"__set__": sorted(canon(x) for x in v)}
    if isinstance(v, list):
        return [canon(x) for x in v]
    if isinstance(v, dict):
        return {str(k): canon(x) for k, x in v.items()}
    return v


def plain(v):
    """A golden value decoded to plain lists and dicts (tuples and sets become lists)."""
    if isinstance(v, dict):
        if set(v) == {"__tuple__"}:
            return [plain(x) for x in v["__tuple__"]]
        if set(v) == {"__set__"}:
            return [plain(x) for x in v["__set__"]]
        return {k: plain(x) for k, x in v.items()}
    if isinstance(v, list):
        return [plain(x) for x in v]
    return v


# The keys the idle-aware scheduler added to the job's runs row after the golden was made: the tick's mode, why,
# and the heavy steps the user's return ended. They follow the golden's own keys, which keep their order.
SCHEDULER_JOB_KEYS = ("mode", "reason", "deferred_user", "stopped")
# The collect counters added since: what a reader yielded that the owner forgot, the roots it couldn't reach,
# with those macOS denies and those hayfind never reads, the files the disk doesn't say it of, the documents that
# are left out now and wait to be removed, what the removal step did, and what the list of
# names gained, lost and couldn't store.
COLLECT_KEYS_ADDED = ("forgotten_skipped", "roots_unreachable", "roots_denied", "roots_refused", "cant_tell",
                      "docs_kept_left_out", "docs_removed", "pages_removed", "docs_refused", "chats_kept_left_out",
                      "clean_up_due", "names_added", "names_removed", "names_withheld",
                      "truncated", "put_aside", "left", "not_looked")
TAILS = {"job": SCHEDULER_JOB_KEYS, "collect": COLLECT_KEYS_ADDED}


def _without_scheduler_keys(test, value, golden):
    """STAT_KEYS with each row TAILS names cut back to the golden's keys, once the cut-off tail is checked to be
    exactly the keys TAILS adds there."""
    out = dict(value)
    for kind, tail in TAILS.items():
        old = golden[kind]["__tuple__"]
        row = tuple(value[kind])
        test.assertEqual(list(row[:len(old)]), old)
        test.assertEqual(row[len(old):], tail)
        out[kind] = row[:len(old)]
    return out


def load_golden():
    with open(str(GOLDEN), encoding="utf-8") as f:
        return json.load(f)


def moved_out(doc):
    """The golden's sources whose reader module the package doesn't ship (find_spec finds none)."""
    readers = plain(doc["tables"]["READERS"]["value"])
    return sorted(s for s, m in readers.items() if importlib.util.find_spec(m) is None)


def without(name, value, moved, labels):
    """A golden table's value, as the golden encodes it, without the moved sources: their entries, the aliases
    that name them, and the header prefixes that start with their labels. Containers and order are kept."""
    if name in ("SOURCES", "GROUPED_SOURCES", "ORDER", "PROTECTED"):
        return {"__tuple__": [s for s in value["__tuple__"] if s not in moved]}
    if name in ("SOURCE_LABELS", "EXTRA_KEYS", "READERS"):
        return {s: v for s, v in value.items() if s not in moved}
    if name in ("ALIASES", "SOURCE_ALIASES"):
        return {w: s for w, s in value.items() if s not in moved}
    if name == "HEADER_PREFIXES":
        return {"__tuple__": [h for h in value["__tuple__"] if not any(h.startswith(labels[s]) for s in moved)]}
    return value


class TestGoldenFile(unittest.TestCase):
    """The golden is self-consistent: every source has its label, header, extra keys and reader."""

    @classmethod
    def setUpClass(cls):
        cls.doc = load_golden()
        cls.t = {k: plain(v["value"]) for k, v in cls.doc["tables"].items()}

    def test_format_and_tables(self):
        self.assertEqual(self.doc["format"], 1)
        self.assertEqual(set(self.doc["tables"]), {
            "SOURCES", "GROUPED_SOURCES", "SOURCE_LABELS", "HEADER_PREFIXES", "STAT_KEYS", "STAT_PREFIXES",
            "EXTRA_KEYS", "READERS", "ORDER", "PROTECTED", "ALIASES", "SOURCE_ALIASES"})
        for name, entry in self.doc["tables"].items():
            self.assertTrue(entry["modules"] and all(m.startswith("hayfind.") for m in entry["modules"]), name)

    def test_every_source_is_described(self):
        sources = self.t["SOURCES"]
        self.assertEqual(len(set(sources)), len(sources))
        self.assertEqual(sorted(self.t["SOURCE_LABELS"]), sorted(sources))
        self.assertEqual(sorted(self.t["EXTRA_KEYS"]), sorted(sources))
        self.assertEqual(sorted(self.t["READERS"]), sorted(sources))
        self.assertEqual(sorted(self.t["ORDER"]), sorted(sources))
        self.assertEqual(len(self.t["HEADER_PREFIXES"]), len(sources))
        self.assertTrue(set(self.t["GROUPED_SOURCES"]) <= set(sources))
        self.assertTrue(set(self.t["PROTECTED"]) <= set(sources))
        for table in ("ALIASES", "SOURCE_ALIASES"):
            self.assertTrue(set(self.t[table].values()) <= set(sources), table)
            for s in sources:
                self.assertEqual(self.t[table][s], s, table)

    def test_readers_name_package_modules(self):
        for src, mod in self.t["READERS"].items():
            self.assertRegex(mod, r"\Ahayfind\.readers\.[a-z_]+\Z", src)

    def test_no_raw_values_from_one_machine(self):
        text = GOLDEN.read_text(encoding="utf-8")
        self.assertNotIn("/Users/", text)
        self.assertNotIn("SKIP_PROJECTS", text)


class TestPackageTables(unittest.TestCase):
    """The package holds exactly the golden's tables, where the golden says they live."""

    @classmethod
    def setUpClass(cls):
        cls.doc = load_golden()

    def _lookup(self, name, modules):
        found = []
        for modname in modules:
            try:
                mod = importlib.import_module(modname)
            except ModuleNotFoundError as e:
                if e.name != modname:                   # a module that exists but fails to import: an error
                    raise
                continue
            if hasattr(mod, name):
                found.append((modname, getattr(mod, name)))
        self.assertTrue(found, "%s is in none of %s" % (name, ", ".join(modules)))
        return found

    def test_tables_equal_the_golden(self):
        """Each table equals the golden's, containers and order included, without the moved sources."""
        moved = moved_out(self.doc)
        labels = plain(self.doc["tables"]["SOURCE_LABELS"]["value"])
        for name, entry in sorted(self.doc["tables"].items()):
            with self.subTest(table=name):
                want = without(name, entry["value"], moved, labels) if name in TRIMMED else entry["value"]
                for modname, value in self._lookup(name, entry["modules"]):
                    if name == "STAT_KEYS":
                        value = _without_scheduler_keys(self, value, entry["value"])
                    self.assertEqual(json.loads(json.dumps(canon(value))), want,
                                     "%s.%s differs from the golden" % (modname, name))

    def test_only_the_purchase_rows_moved_out(self):
        self.assertEqual(moved_out(self.doc), ["purchase"])

    def test_reader_modules_exist(self):
        """Every reader module the golden names is the package's, but the purchase reader's: it left the package
        with the owner's own pieces, and its source is served by a plug-in now (test_s_plugin_points)."""
        entry = self.doc["tables"]["READERS"]
        moved = {m for s, m in plain(entry["value"]).items() if s == "purchase"}
        self.assertEqual(len(moved), 1)
        for modname in sorted(set(plain(entry["value"]).values())):
            with self.subTest(module=modname):
                found = importlib.util.find_spec(modname) is not None
                self.assertEqual(found, modname not in moved, modname)


# The tables a moved source is taken out of (STAT_KEYS and STAT_PREFIXES name no source).
TRIMMED = ("SOURCES", "GROUPED_SOURCES", "ORDER", "PROTECTED", "SOURCE_LABELS", "EXTRA_KEYS", "READERS", "ALIASES",
           "SOURCE_ALIASES", "HEADER_PREFIXES")


def _schema_literal():
    """The package's version 1 index DDL: the SCHEMA_V1 string in hayfind/schema.py (or common.py); SCHEMA is
    version 2 since `migrate` landed."""
    for rel in ("schema.py", "common.py"):
        p = PKG / rel
        if not p.is_file():
            continue
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name) \
                    and node.targets[0].id == "SCHEMA_V1":
                return ast.literal_eval(node.value)
    raise AssertionError("no SCHEMA_V1 string in hayfind/schema.py or common.py")


def _shape(sql):
    db = sqlite3.connect(":memory:")
    try:
        db.executescript(sql)
        rows = db.execute("SELECT type, name, tbl_name, sql FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' "
                          "AND name NOT LIKE 'fts_%'").fetchall()
        cols = {}
        for typ, name, _tbl, _sql in rows:
            if typ == "table":
                cols[name] = db.execute("PRAGMA table_info(%s)" % name).fetchall()
        return {(t, n): s for t, n, _x, s in rows}, cols
    finally:
        db.close()


@unittest.skipUnless(SCHEMA_V2.is_file(), "docs/ is not deployed: the schema file is checked in a work tree")
class TestSchemaV2(unittest.TestCase):
    def test_v2_is_v1_plus_the_listed_changes(self):
        v1_objs, v1_cols = _shape(_schema_literal())
        v2_objs, v2_cols = _shape(SCHEMA_V2.read_text(encoding="utf-8"))
        self.assertEqual(set(v2_cols) - set(v1_cols), NEW_IN_V2)
        self.assertEqual(set(v1_cols) - set(v2_cols), set())
        for table in v1_cols:
            self.assertEqual(v2_cols[table], v1_cols[table], table)       # same columns, types, defaults, keys
        for (typ, name), sql in v1_objs.items():
            self.assertIn((typ, name), v2_objs)
            if (typ, name) != ("table", "documents"):
                self.assertEqual(v2_objs[(typ, name)], sql, name)
        self.assertRegex(v1_objs[("table", "documents")], r"source\s+TEXT NOT NULL CHECK\(source IN")
        self.assertNotIn("CHECK(source", v2_objs[("table", "documents")])
        self.assertEqual(re.sub(r"\s+CHECK\(source IN \([^)]*\)\)", "", v1_objs[("table", "documents")]),
                         v2_objs[("table", "documents")])

    def test_new_tables(self):
        _objs, cols = _shape(SCHEMA_V2.read_text(encoding="utf-8"))
        names = {t: [c[1] for c in cols[t]] for t in NEW_IN_V2}
        self.assertEqual(names["sources"], ["name", "first_seen", "spec_hash"])
        self.assertEqual(names["doc_producer"], ["doc_id", "producer_key"])
        self.assertEqual(names["forgotten"], ["path", "doc_id", "at"])

    def test_doc_producer_cascades(self):
        db = sqlite3.connect(":memory:")
        try:
            db.executescript(SCHEMA_V2.read_text(encoding="utf-8"))
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("INSERT INTO documents(doc_id, source, born, content_hash, source_key, first_seen, last_seen) "
                       "VALUES ('d1', 'anything_new', 'b', 'h', 'k', 'f', 'l')")
            db.execute("INSERT INTO doc_producer VALUES ('d1', 'p1')")
            db.execute("DELETE FROM documents WHERE doc_id='d1'")
            self.assertEqual(db.execute("SELECT count(*) FROM doc_producer").fetchone()[0], 0)
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
