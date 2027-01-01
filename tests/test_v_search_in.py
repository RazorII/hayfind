"""test_v_search_in.py: `search --in` in the vector mask (embed.Matrix.mask, for fast and full) and in replay's
(replay.Table.mask), on the venv's Python. The scope, the SQL rule and the command line are in test_s_search_in.

    scripts/run-tests.sh test_v_search_in

Both masks are built from a small index made here (invented paths), so they run no model.
"""
from __future__ import annotations

import json
import os
import sqlite3
import unittest
from pathlib import Path

from _harness import require_temp_home   # noqa: E402

require_temp_home("test_v_search_in")

import numpy as np                       # noqa: E402

from hayfind import common as C          # noqa: E402
from hayfind import embed, replay        # noqa: E402

import test_v_server as V                # noqa: E402  (its temp tree, fake-model embed and server)
from _harness import zoned               # noqa: E402

# (doc_id, source, path)
DOCS = [("file:Shared/a.md", "file", "Shared/a.md"), ("file:Shared-private/b.md", "file", "Shared-private/b.md"),
        ("file:a_b/c.md", "file", "a_b/c.md"), ("file:axb/d.md", "file", "axb/d.md"),
        ("file:/x/Shared/i.md", "file", "/x/Shared/i.md"),
        ("file:/x/Shared-private/j.md", "file", "/x/Shared-private/j.md"),
        ("file:back\\slash/g.md", "file", "back\\slash/g.md"),
        ("file:Året/k.md", "file", "Året/k.md"), ("file:Møter/l.md", "file", "Møter/l.md"),
        ("note:1", "note", ""), ("convo:1", "convo", "Shared/a.md")]
ALL = ["file", "note", "convo"]


def names(chosen):
    return sorted(DOCS[i][0] for i in sorted(set(chosen)))


def matrix():
    mx = embed.Matrix()
    mx.doc_ids = [d[0] for d in DOCS]
    mx.doc_paths = [d[2] if d[1] == "file" and d[2] else None for d in DOCS]
    mx.chunk_ids = np.arange(len(DOCS) * 2, dtype=np.int64)
    mx.chunk_doc = np.repeat(np.arange(len(DOCS), dtype=np.int32), 2)      # two chunks a document
    mx.chunk_src = np.zeros(len(mx.chunk_ids), dtype=np.int8)
    mx.chunk_date = np.zeros(len(mx.chunk_ids), dtype=np.int32)
    mx.chunk_cut = np.zeros(len(mx.chunk_ids), dtype=np.float64)
    mx.source_code = {"file": 0}
    mx.ws_index, mx.doc_ws = {}, np.zeros((len(DOCS), 0), dtype=bool)
    return mx


def table():
    ix = sqlite3.connect(":memory:")
    ix.executescript("CREATE TABLE documents (doc_id TEXT, source TEXT, born TEXT, date TEXT, path TEXT, extra TEXT);"
                     "CREATE TABLE chunks (chunk_id INTEGER PRIMARY KEY, text_hash TEXT, doc_id TEXT, ts TEXT, "
                     "date TEXT);CREATE TABLE doc_tags (doc_id TEXT, kind TEXT, value TEXT);")
    n = 0
    for doc, src, path in DOCS:
        ix.execute("INSERT INTO documents VALUES (?,?,?,?,?,'{}')",
                   (doc, src, "2026-01-01T00:00:00+00:00", "2026-01-01", path))
        for _ in range(2):
            n += 1
            ix.execute("INSERT INTO chunks VALUES (?,?,?,?,?)", (n, "h%d" % n, doc, None, None))
    return replay.Table(ix)


def docs_of(mask, doc_of_chunk, doc_ids):
    return sorted({doc_ids[i] for i in doc_of_chunk[mask]})


class Masks(unittest.TestCase):
    def check(self, folders, want):
        scope = C.Scope(sources=ALL, paths=folders)
        mx = matrix()
        self.assertEqual(docs_of(mx.mask(scope), mx.chunk_doc, mx.doc_ids), want, "Matrix.mask %s" % folders)
        tb = table()
        got = docs_of(tb.mask(scope, float("inf")), tb.doc, tb.docs)
        self.assertEqual(got, want, "Table.mask %s" % folders)

    def test_no_folder_keeps_everything(self):
        self.check([], sorted(d[0] for d in DOCS))

    def test_a_first_root_folder(self):
        self.check(["Shared"], ["file:Shared/a.md"])

    def test_a_later_root_folder(self):
        self.check(["/x/Shared"], ["file:/x/Shared/i.md"])

    def test_siblings_are_not_below(self):
        self.check(["/x/Shared-private"], ["file:/x/Shared-private/j.md"])

    def test_percent_underscore_and_backslash_are_plain(self):
        self.check(["a_b"], ["file:a_b/c.md"])
        self.check(["back\\slash"], ["file:back\\slash/g.md"])

    def test_the_whole_first_root(self):
        self.check(["."], sorted(d[0] for d in DOCS if d[1] == "file" and not d[2].startswith("/")))

    def test_aring_and_oslash_folders_in_the_form_the_command_line_stores(self):
        import unicodedata as U
        from hayfind import infolder
        self.check(["Året"], ["file:Året/k.md"])
        self.check(["Møter"], ["file:Møter/l.md"])
        # --in typed decomposed (the folder on disk is what the volume holds, here made temporarily) is stored NFC
        import os, shutil, tempfile
        from pathlib import Path
        from unittest import mock
        base = Path(os.path.realpath(tempfile.mkdtemp(prefix="hf-in-nfd-", dir="/tmp")))
        self.addCleanup(shutil.rmtree, str(base), True)
        (base / "Året").mkdir()
        with mock.patch.object(C, "ROOT_PATHS", (base,)), mock.patch.object(C, "FIRST_ROOT", base):
            stored = infolder.resolve([infolder.normalise(str(base / U.normalize("NFD", "Året")))], [])
        self.assertEqual(stored, ["Året"])
        self.assertEqual(stored[0], U.normalize("NFC", stored[0]))
        self.check(stored, ["file:Året/k.md"])

    def test_the_filesystem_root_keeps_every_later_root_file_in_all_four_places(self):
        # infolder.resolve gives "/" for a later root that is the filesystem root: below it is every absolute path
        want = ["file:/x/Shared-private/j.md", "file:/x/Shared/i.md"]
        self.check(["/"], want)
        from hayfind import exact
        ix = sqlite3.connect(":memory:")
        ix.execute("CREATE TABLE documents (doc_id TEXT, source TEXT, path TEXT)")
        ix.executemany("INSERT INTO documents VALUES (?,?,?)", DOCS)
        where, args = exact.scope_sql(C.Scope(sources=ALL, paths=["/"]), known=("note",))
        sql = "SELECT d.doc_id FROM documents d WHERE " + " AND ".join(where)
        self.assertEqual(sorted(r[0] for r in ix.execute(sql, args)), want, "scope_sql")
        self.assertEqual([d[0] for d in DOCS if C.in_folder_hit(d[2], ("/",)) and d[1] == "file"], sorted(want, key=lambda w: [d[0] for d in DOCS].index(w)), "in_folder_hit")
        self.assertTrue(C.in_folder_hit("/", ("/",)))
        self.assertFalse(C.in_folder_hit("Shared/a.md", ("/",)))

    def test_two_folders_give_the_union(self):
        self.check(["Shared", "axb"], ["file:Shared/a.md", "file:axb/d.md"])

    def test_notes_and_conversations_are_left_out(self):
        self.check(["Shared", "/x/Shared"], ["file:/x/Shared/i.md", "file:Shared/a.md"])

    def test_a_folder_with_no_document_keeps_nothing(self):
        self.check(["nowhere"], [])

    def test_the_other_filters_still_apply(self):
        mx = matrix()
        self.assertFalse(mx.mask(C.Scope(sources=["note"], paths=["Shared"])).any())


class Replay(unittest.TestCase):
    def test_a_logged_scope_replays_with_its_folders(self):
        logged = C.Scope(sources=ALL, paths=["Shared", "/x/Shared"]).to_json()
        tb = table()
        got = docs_of(tb.mask(C.Scope.from_json(logged), float("inf")), tb.doc, tb.docs)
        self.assertEqual(got, ["file:/x/Shared/i.md", "file:Shared/a.md"])

    def test_a_scope_logged_before_paths_replays_unchanged(self):
        old = json.dumps({"sources": ALL, "ws": [], "since": None, "until": None, "exclude_sessions": []})
        tb = table()
        scope = C.Scope.from_json(old)
        self.assertEqual(scope.paths, [])
        self.assertTrue(tb.mask(scope, float("inf")).all())
        mx = matrix()
        self.assertTrue(mx.mask(scope).all())


QUERY = "quokka lantern beeswax cotton wick trimmed sunday"


def world(two):
    """(doc_id, path, text): the better matches sit outside the folders asked for; `two` is the later root."""
    return [("file:Notes/a.md", "Notes/a.md", "quokka lantern beeswax"),
            ("file:Other/b.md", "Other/b.md", QUERY),
            ("file:%s/Shared/c.md" % two, "%s/Shared/c.md" % two, "lantern wick sunday"),
            ("file:%s/Elsewhere/d.md" % two, "%s/Elsewhere/d.md" % two, QUERY)]


class ByMeaning(V.Base):
    """`--in` in a search by meaning, through a server on the fake models: fast (the vector mask) and full (the
    same mask, then the reranker). The request is the one the command line builds from --in: absolute folders."""

    def setUp(self):
        super().setUp()
        w = self.w
        self.one, self.two = w.t / "root", w.t / "two"
        profile = json.loads(Path(os.environ["HAYFIND_PROFILE"]).read_text(encoding="utf-8"))
        profile["roots"] = [str(self.one), str(self.two)]
        pf = w.t / "profile-two-roots.json"
        pf.write_text(json.dumps(profile), encoding="utf-8")
        self.world = world(self.two)
        w.index([(doc, "file", path.rsplit("/", 1)[1], "2026-08-20", zoned("2026-08-20T00:00:00"), path, "h-" + doc,
                  ["File: %s › \n%s" % (path, text)], [], {"ext": "md"}, None) for doc, path, text in self.world])
        self.assertEqual(w.embed("--model", "main")[0], 0)
        w.server(env_extra={"HAYFIND_PROFILE": str(pf)})

    def ids(self, mode, *folders, **extra):
        r = self.w.search(QUERY, mode=mode, k=10, log=False, scope={"sources": ["file"], "paths": list(folders)},
                          **extra)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["mode_used"], mode)
        self.assertEqual(r["paths"], list(folders))          # the folders as sent, for the command line
        return [x["doc_id"] for x in r["results"]]

    def test_only_documents_under_the_folders_come_back(self):
        notes, shared = str(self.one / "Notes"), str(self.two / "Shared")
        for mode in ("fast", "full"):
            everything = self.ids(mode)
            self.assertEqual(len(everything), len(self.world), mode)
            self.assertIn(everything[0], ("file:Other/b.md", "file:%s/Elsewhere/d.md" % self.two), mode)   # better, outside
            self.assertEqual(self.ids(mode, notes), ["file:Notes/a.md"], mode)
            self.assertEqual(self.ids(mode, shared), ["file:%s/Shared/c.md" % self.two], mode)
            self.assertEqual(sorted(self.ids(mode, notes, shared)),
                             ["file:%s/Shared/c.md" % self.two, "file:Notes/a.md"], mode)
            self.assertEqual(self.ids(mode, str(self.one / "nowhere")), [], mode)

    def test_the_answer_echoes_the_folders_as_sent(self):
        for mode in ("fast", "full"):
            sent = [str(self.one / "Notes") + "/", str(self.one / "x" / ".." / "Notes")]
            self.assertEqual(self.ids(mode, *sent), ["file:Notes/a.md"], mode)

    def test_a_relative_tilde_or_unroot_folder_is_refused_in_both_modes(self):
        for mode in ("fast", "full"):
            for bad, error in (("Notes", "bad-request"), ("~/Notes", "bad-request"),
                               (str(self.w.t / "elsewhere"), "refused")):
                r = self.w.search(QUERY, mode=mode, log=False, scope={"paths": [bad]})
                self.assertEqual((r["ok"], r["error"]), (False, error), (mode, bad, r))

    def test_a_client_cannot_hand_the_masks_forms(self):
        notes = str(self.one / "Notes")
        for mode in ("fast", "full"):
            for field in ("forms", "_forms"):
                self.assertEqual(self.ids(mode, notes, **{field: [".", str(self.two)]}), ["file:Notes/a.md"],
                                 (mode, field))

    def test_a_respelled_folder_finds_its_documents_in_both_modes(self):
        from hayfind import setup
        typed = str(self.one / "NOTES")
        if not setup.ignores_case(self.one):
            self.skipTest("a case-sensitive volume: a folder typed in another letter case is another folder")
        for mode in ("fast", "full"):
            self.assertEqual(self.ids(mode, typed), ["file:Notes/a.md"], mode)


POOL_DOCS = 330                    # more than C.POOL (300) chunks that match the question better than Notes/a.md


class BeforeRanking(V.Base):
    """The mask comes before ranking: more better-matching chunks than the pool holds sit outside the folder, so a
    filter applied to the pooled top would leave the folder's one document out."""

    def test_a_folder_document_outside_the_unmasked_pool_still_comes_back(self):
        w = self.w
        rows = [("file:Notes/a.md", "file", "a.md", "2026-08-20", zoned("2026-08-20T00:00:00"), "Notes/a.md", "h-a",
                 ["File: Notes/a.md › \nbeeswax"], [], {"ext": "md"}, None)]
        for i in range(POOL_DOCS):
            path = "Other/b%d.md" % i
            rows.append(("file:" + path, "file", "b%d.md" % i, "2026-08-20", zoned("2026-08-20T00:00:00"), path,
                         "h-%d" % i, ["File: %s › \n%s" % (path, QUERY)], [], {"ext": "md"}, None))
        w.index(rows)
        self.assertEqual(w.embed("--model", "main")[0], 0)
        w.server()
        self.assertGreater(POOL_DOCS, C.POOL)
        for mode in ("fast", "full"):
            r = w.search(QUERY, mode=mode, k=10, log=False, scope={"sources": ["file"], "paths": [str(w.t / "root" / "Notes")]})
            self.assertTrue(r["ok"], r)
            self.assertEqual([x["doc_id"] for x in r["results"]], ["file:Notes/a.md"], mode)
            r = w.search(QUERY, mode=mode, k=10, log=False, scope={"sources": ["file"]})
            self.assertNotIn("file:Notes/a.md", [x["doc_id"] for x in r["results"]], mode)


class OnlyFiles(V.Base):
    """The server's matrix keeps a path only for files documents: a conversation whose stored path lies under the
    folder stays out, in fast and full. The folder goes as the command line sends it: absolute."""

    def test_a_conversation_under_the_folder_stays_out(self):
        w = self.w
        w.index([("file:Notes/a.md", "file", "a.md", "2026-08-20", zoned("2026-08-20T00:00:00"), "Notes/a.md", "h-a",
                  ["File: Notes/a.md › \nbeeswax"], [], {"ext": "md"}, None),
                 ("convo:11111111", "convo", "A chat", "2026-08-20", zoned("2026-08-20T00:00:00"), "Notes/chat.jsonl",
                  "h-c", ["Session: A chat · 2026-08-20\n" + QUERY], [], {"project": "-p"},
                  [zoned("2026-08-20T00:00:00")])])
        self.assertEqual(w.embed("--model", "main")[0], 0)
        w.server()
        for mode in ("fast", "full"):
            r = w.search(QUERY, mode=mode, k=10, log=False, scope={"paths": [str(w.t / "root" / "Notes")]})
            self.assertTrue(r["ok"], r)
            self.assertEqual([x["doc_id"] for x in r["results"]], ["file:Notes/a.md"], mode)


if __name__ == "__main__":
    unittest.main()
