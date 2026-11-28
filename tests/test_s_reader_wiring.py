"""test_s_reader_wiring.py: the reader registry with the index schema and the profile.

- The sources table: a new index starts with none; a reader that writes gets a row (first seen when it first
  wrote, the hash of its spec as it last wrote); a reader that writes nothing gets none; on a migrated index,
  the rows migrate seeded (no hash) get their reader's hash once it writes, first_seen kept.
- schema.seed_names() (the sources a version 1 index allowed, which migrate seeds) are the built-in readers
  the registry installs, in their listing order, every one of them built in.
- The files and purchase readers' first folder (_root()) is the profile's first root: common's environment
  override when set, else roots[0], else no folder at all. The purchase reader's named places stop there; the
  files reader's go on with the profile's other roots (it reads every one).

    scripts/run-tests.sh test_s_reader_wiring
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import unittest
from datetime import datetime, timezone
from pathlib import Path

import test_s_reader_specs as RS            # noqa: E402  (its Profile, Home and plug-in world; sets the env up)
from test_s_reader_specs import C, L, R, S  # noqa: E402
from _harness import FIRST_ROOT_VAR, PKG, zone as zone_now                   # noqa: E402
import _owner                              # noqa: E402
from hayfind import schema                 # noqa: E402

GOLDEN = Path(__file__).resolve().parent / "golden" / "source_tables.json"
ROOT_VAR = FIRST_ROOT_VAR              # common's override of the profile's first root
PL = RS.PL
# The example reader with another label: the same reader, another spec (and so another hash).
PL_TEXTDIR_RELABELLED = PL.TEXTDIR.replace('label="Text"', 'label="Plain text"')
assert PL_TEXTDIR_RELABELLED != PL.TEXTDIR


class TestTheSourcesTable(unittest.TestCase):
    def setUp(self):
        self.base = RS.tmpdir("hf-rw-")
        self.addCleanup(shutil.rmtree, str(self.base), True)
        self.plugins, self.root = RS.textdir_world(self.base)

    def rows(self, h):
        return {n: (f, s) for n, f, s in h.q("SELECT name, first_seen, spec_hash FROM sources")}

    def test_a_reader_that_writes_is_recorded_with_its_spec(self):
        with RS.Profile([self.plugins], self.root) as p, RS.Home() as h:
            self.assertFalse(C.P.index_db.exists())
            h.db()                                                       # the code makes the index itself
            self.assertEqual(h.q("SELECT value FROM meta WHERE key='schema_version'"), [(schema.SCHEMA_VERSION,)])
            self.assertEqual(self.rows(h), {})
            out = L.run(["textdir", "page"])
            self.assertTrue(out["ok"], out)
            self.assertEqual(out["docs_changed"], 2)
            got = self.rows(h)
            self.assertEqual(sorted(got), ["textdir"])                   # page wrote nothing: no row
            first, sh = got["textdir"]
            self.assertEqual(sh, R.spec_hash(p.reg.get("textdir")))
            self.assertRegex(first, r"\A\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d\Z")
            self.assertEqual(L.run(["textdir"]).get("docs_changed", 0), 0)
            self.assertEqual(self.rows(h), got)                          # nothing written: unchanged
        relabelled = PL.write_plugin(self.base / "plugins-relabelled", text=PL_TEXTDIR_RELABELLED)
        with RS.Profile([relabelled], self.root) as p, RS.Home() as h:
            db = h.db()
            db.execute("INSERT INTO sources(name, first_seen, spec_hash) VALUES ('textdir', ?, 'old')", (first,))
            db.commit()
            self.assertTrue(L.run(["textdir"])["ok"])
            new = R.spec_hash(p.reg.get("textdir"))
            self.assertEqual(p.reg.get("textdir").label, "Plain text")
            self.assertNotEqual(new, sh)
            self.assertEqual(self.rows(h), {"textdir": (first, new)})    # first_seen kept, the hash its spec's now

    def test_a_migrated_index_gets_the_hashes_as_its_readers_write(self):
        top = Path(RS.files._root())
        note = top / "wiring-check.md"
        made = []
        for p, text in ((top / "CLAUDE.md", "# Root\n"), (note, "# Plan\n\nlantern quokka\n")):
            if not p.exists():
                p.write_text(text, encoding="utf-8")
                made.append(p)
        for p in made:
            self.addCleanup(p.unlink)
        with RS.Home() as h:
            created = C.now_iso()
            zone = schema.zone_name(zone_now(), datetime.now(timezone.utc))
            db = sqlite3.connect(str(C.P.index_db))
            try:
                db.executescript("BEGIN;" + schema.SCHEMA_V1 + "COMMIT;")
                db.executemany("INSERT INTO meta(key, value) VALUES (?, ?)",
                               [("schema_version", "1"), ("index_gen", "0"), ("created", created)])
                db.commit()
                out = schema.migrate_v1(db, zone)
            finally:
                db.close()
            self.assertEqual(out["sources"], 6)
            seeded = self.rows(h)
            self.assertEqual(seeded, {n: (created, None) for n in schema.seed_names()})
            run = L.run(["file"])
            self.assertTrue(run["ok"], run)
            self.assertGreaterEqual(run["docs_changed"], 1)
            got = self.rows(h)
            self.assertEqual(got.pop("file"), (created, R.spec_hash(S.spec("file"))))
            seeded.pop("file")
            self.assertEqual(got, seeded)                                # the others: still as migrate left them

    def test_seed_names_are_the_builtin_readers(self):
        """A version 1 index's sources: the package's readers, and the purchase reader, which is the owner's plug-in
        since the private split (the owner's version 1 index holds its documents)."""
        moved = ["purchase"]
        reg = S.registry()
        builtin = [n for n in reg.names() if reg.origin(n).startswith("builtin:")]
        self.assertEqual(sorted(builtin + moved), sorted(schema.seed_names()))
        # the code's order of the installed readers: the purchase reader is in it only with the owner's folder
        here = builtin + (moved if _owner.HAVE else [])
        self.assertEqual([n for n in schema.seed_names() if n in here], [n for n in S.code_order(moved) if n in here])
        golden = json.loads(GOLDEN.read_text(encoding="utf-8"))["tables"]["SOURCES"]["value"]["__tuple__"]
        self.assertEqual(list(schema.seed_names()), golden)
        fresh = R.discover(entry_points=False)
        self.assertEqual(sorted(fresh.names() + moved), sorted(schema.seed_names()))
        for n in schema.seed_names():
            self.assertEqual(S.is_builtin(n), n not in moved, n)


class TestTheGivenProfileIsKept(unittest.TestCase):
    """The plug-in tests' profiles are copies of the one the runner gave, with the plug-in settings changed:
    a replacement would drop the tags, tools, zone and reader values the other tests assume."""

    def test_a_written_profile_is_the_given_one_plus_the_plugin(self):
        base = RS.tmpdir("hf-gp-")
        self.addCleanup(shutil.rmtree, str(base), True)
        given = os.environ.get("HAYFIND_PROFILE")
        if given:
            with open(given, encoding="utf-8") as f:
                self.assertEqual(PL.GIVEN, json.load(f))
        out = json.loads(Path(PL.write_profile(base / "p.json", [base / "plugins"], base / "texts")).read_text())
        want = json.loads(json.dumps(PL.GIVEN))
        want["plugin_paths"] = PL.KEPT + [str(base / "plugins")]
        want.setdefault("readers", {})["textdir"] = {"root": str(base / "texts")}
        self.assertEqual(out, want)
        out = json.loads(Path(PL.write_profile(base / "p.json", [], None)).read_text())
        want["plugin_paths"] = list(PL.KEPT)
        del want["readers"]["textdir"]
        if not want["readers"]:
            del want["readers"]
        self.assertEqual(out, want)


CHILD = r'''
import json, sys
sys.path[0:0] = [sys.argv[1]]
from hayfind import common as C
from hayfind import collect as L
from hayfind import sources as S
from hayfind.readers import files
out = {"files_root": files._root(), "files_places": list(files.READER.named_places),
       "roots_file": [str(p) for p in C.ROOTS["file"]], "root_paths": [str(p) for p in C.ROOT_PATHS],
       "probe": L._probe_files()}
if "purchase" in S.names():                                     # the owner's purchase reader, a plug-in
    rows = sys.modules[S.module_of("purchase")]
    out.update({"rows_root": rows._root(), "rows_places": list(rows.READER.named_places),
                "roots_purchase": [str(p) for p in C.ROOTS["purchase"]]})
print(json.dumps(out))
'''


def rows_part(d):
    """The rows reader's keys of an expected answer, kept only with the owner's folder (its plug-in reads them)."""
    return d if _owner.HAVE else {k: v for k, v in d.items() if not k.startswith(("rows_", "roots_purchase"))}


class TestTheRootsComeFromTheProfile(unittest.TestCase):
    """The files reader's roots, and the owner's purchase reader's (a plug-in since the split) with the private folder."""

    def setUp(self):
        self.base = RS.tmpdir("hf-rr-")
        self.addCleanup(shutil.rmtree, str(self.base), True)
        self.first, self.second = self.base / "first root", self.base / "second"
        for d in (self.first, self.second):
            d.mkdir()
            (d / "CLAUDE.md").write_text("# Root\n", encoding="utf-8")

    def child(self, roots, override=None):
        prof = self.base / "profile.json"
        prof.write_text(json.dumps({"contract": "profile", "contract_version": 1, "roots": [str(r) for r in roots],
                                    "plugin_paths": [str(_owner.PLUGINS)] if _owner.HAVE else []}), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if k.startswith(("HAYFIND_", "_HAYFIND_"))}
        env.pop(ROOT_VAR, None)
        env["HAYFIND_PROFILE"] = str(prof)
        if override is not None:
            env[ROOT_VAR] = str(override)
        env.update({"PATH": "/usr/bin:/bin", "HOME": os.environ.get("HOME", "/nonexistent"),
                    "PYTHONDONTWRITEBYTECODE": "1"})
        r = subprocess.run(["/usr/bin/python3", "-I", "-B", "-c", CHILD, str(PKG.parent)], env=env,
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])
        return json.loads(r.stdout.strip().splitlines()[-1])

    def test_the_first_root_of_the_profile(self):
        got = self.child([self.first, self.second])
        one, two = str(self.first), str(self.second)
        self.assertEqual(got, rows_part({"files_root": one, "rows_root": one, "files_places": [one, two],
                                         "rows_places": [one], "roots_file": [one, two], "roots_purchase": [one],
                                         "root_paths": [one, two], "probe": "ok"}))
        # the files reader walks every root, the rows one only the first

    def test_the_variable_wins(self):
        got = self.child([self.first], override=self.second)
        two = str(self.second)
        self.assertEqual((got["files_root"], got["files_places"], got["roots_file"]), (two, [two], [two]))
        if _owner.HAVE:
            self.assertEqual(got["rows_root"], two)

    def test_no_root_reads_nothing(self):
        got = self.child([])
        none = str(C.NO_ROOT)
        self.assertEqual((got["files_root"], got["files_places"], got["root_paths"], got["probe"]),
                         (none, [none], [], "missing"))
        if _owner.HAVE:
            self.assertEqual(got["rows_root"], none)


if __name__ == "__main__":
    unittest.main()
