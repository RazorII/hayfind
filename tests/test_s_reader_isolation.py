"""test_s_reader_isolation.py: the reader registry in a process that keeps running, and plug-in readers that
misbehave. The registry follows the profile without a restart (an uninstalled reader drops out, a new one
comes in, a broken profile keeps the readers there were, a collect run keeps one registry throughout); a
plug-in's probe is called the way the contract writes it; a plug-in whose probe, scan or loading fails fails
its own source only; a scan that names no module still runs; a reader that walks its folder with guard.walk
and stores absolute paths keeps what sits under a folder it couldn't list; ctx.db and ctx.stores; the roots
are worked out once per registry; status lists the installed readers; a search says, without a traceback,
when the readers can't be loaded.

    scripts/run-tests.sh test_s_reader_isolation
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import unittest
from unittest import mock

import test_s_reader_specs as RS            # noqa: E402  (its Profile, Home and plug-in world; sets the env up)
from test_s_reader_specs import C, L, R, S  # noqa: E402
from hayfind import cmd_search             # noqa: E402
from hayfind import cmd_status             # noqa: E402
from hayfind import guard as G             # noqa: E402
import _reader_plugin as PL                # noqa: E402


def _doc(name, key, body="body"):
    """Plug-in source text for one Doc of source `name` (the plug-ins below share it)."""
    return ('C.Doc(doc_id="%s:%s", source="%s", title="%s", date="2026-11-01", date_last="2026-11-01", path="", '
            'content_hash=C.sha256_text("%s"), source_key="k", chunks=[C.ChunkIn(0, "X: %s\\n%s", "2026-11-01")], '
            'born="2026-11-01T09:00:00+00:00")' % (name, key, name, key, body, key, body))


HEAD = "import functools, json, os, sys\nfrom hayfind import common as C\nfrom hayfind.registry import ReaderSpec\n\n\n"

KWPROBE = HEAD + '''def scan(ctx):
    yield %s


def probe(source, *, fresh=False, stats=None):
    stats["kwprobe_calls"] += 1
    return "ok" if fresh is False else "denied"


READER = ReaderSpec(name="kwprobe", scan=scan, probe=probe)
''' % _doc("kwprobe", "1")

KWARGS = HEAD + '''def scan(ctx):
    yield %s


def probe(source, **kw):
    return "ok" if sorted(kw) == ["fresh", "stats"] else "denied"


READER = ReaderSpec(name="kwargs", scan=scan, probe=probe)
''' % _doc("kwargs", "1")

BADPROBE = HEAD + '''def scan(ctx):
    yield %s


def probe(source, fresh=False, stats=None):
    raise RuntimeError("the probe broke")


READER = ReaderSpec(name="badprobe", scan=scan, probe=probe, order=5)
''' % _doc("badprobe", "1")

ODDPROBE = HEAD + '''def scan(ctx):
    yield %s


def probe(source, fresh=False, stats=None):
    return "fine"


READER = ReaderSpec(name="oddprobe", scan=scan, probe=probe, order=6)
''' % _doc("oddprobe", "1")

BADSCAN = HEAD + '''def scan(ctx):
    step = os.environ["BADSCAN_PASS"]
    if step == "1":
        yield %s
        yield %s
        return
    yield C.Seen("badscan:1")
    if step == "exit":
        sys.exit(3)
    raise RuntimeError("the scan broke")


READER = ReaderSpec(name="badscan", scan=scan, order=5)
''' % (_doc("badscan", "1"), _doc("badscan", "2"))

GOOD = HEAD + '''def scan(ctx):
    yield %s


READER = ReaderSpec(name="good", scan=scan, order=90)
''' % _doc("good", "1")

PARTIAL = HEAD + '''def _scan(ctx, tag):
    yield %s


READER = ReaderSpec(name="partial", scan=functools.partial(_scan, tag="p"))
''' % _doc("partial", "1")

# A reader that lists its folder with guard.walk and stores absolute paths, as a plug-in author may.
WALKER = HEAD + '''from hayfind import guard as G

ROOT = os.environ["WALKER_ROOT"]


def scan(ctx):
    for p, st in G.walk(ROOT, ctx, want=lambda n: n.endswith(".txt")):
        doc_id = "walker:" + C.nfc(os.path.relpath(p, ROOT))
        key = "%d:%d" % (st.st_mtime_ns, st.st_size)
        if not ctx.full and ctx.known.get(doc_id) == key:
            yield C.Seen(doc_id)
            continue
        with open(p, encoding="utf-8") as f:
            text = f.read()
        yield C.Doc(doc_id=doc_id, source="walker", title=os.path.basename(p), date="2026-11-01",
                    date_last="2026-11-01", path=p, content_hash=C.sha256_text(text), source_key=key,
                    chunks=[C.ChunkIn(0, "Walk: x\\n" + text, "2026-11-01")], born="2026-11-01T09:00:00+00:00")


READER = ReaderSpec(name="walker", scan=scan, header_prefix="Walk: ", named_places=(ROOT,))
'''

# A reader that uses ctx.db and ctx.stores, and asks the guard whether it may open its own copy.
CTXUSER = HEAD + '''from hayfind import guard as G


def scan(ctx):
    out = {"db": None if ctx.db is None else ctx.db.execute("SELECT count(*) FROM documents").fetchone()[0],
           "stores": str(ctx.stores), "stores_is_dir": os.path.isdir(str(ctx.stores))}
    copy = os.path.join(str(ctx.stores), "copy.txt")
    with open(copy, "w") as f:
        f.write("kept between runs\\n")
    out["guard"] = G.refuse_deep(copy)
    with open(os.environ["CTXUSER_OUT"], "w") as f:
        json.dump(out, f)
    yield %s


READER = ReaderSpec(name="ctxuser", scan=scan)
''' % _doc("ctxuser", "1")


class Base(unittest.TestCase):
    def setUp(self):
        self.base = RS.tmpdir("hf-ri-")
        self.addCleanup(shutil.rmtree, str(self.base), True)
        self.addCleanup(S.registry, True)                 # the defaults again for the next test

    def plug(self, name, text):
        return PL.write_plugin(self.base / name, name + ".py", text)

    def ids(self, h, source):
        return sorted(r[0] for r in h.q("SELECT doc_id FROM documents WHERE source=?", source))

# ====================================================================== the registry follows the profile


class TestTheRegistryFollowsTheProfile(Base):
    def test_uninstall_and_install_without_a_refresh(self):
        plugins, root = RS.textdir_world(self.base)
        prof = self.base / "profile.json"
        PL.write_profile(prof, [plugins], root)
        six = S.names()                         # the given profile's readers (the owner's with the private folder)
        with mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(prof)}):
            self.assertIn("textdir", S.names())                       # the variable changed: built again
            reg = S.registry()
            self.assertIs(S.registry(), reg)                          # nothing changed: the same registry
            self.assertFalse(S.covers_all(six))
            PL.write_profile(prof, [], None)                          # uninstalled, nothing restarted
            self.assertNotIn("textdir", S.names())
            self.assertTrue(S.covers_all(six))                        # the six cover every reader again
            self.assertNotIn("textdir", C.ROOTS)
            PL.write_profile(prof, [plugins], root)
            self.assertIn("textdir", S.names())
            self.assertEqual(C.ROOTS["textdir"], [root])

    def test_a_reader_file_added_to_a_named_folder(self):
        folder = self.base / "later"
        folder.mkdir()
        prof = PL.write_profile(self.base / "profile.json", [folder], self.base / "texts")
        with mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(prof)}):
            self.assertNotIn("textdir", S.names())
            PL.write_plugin(folder)
            self.assertIn("textdir", S.names())

    def test_held_keeps_one_registry(self):
        plugins, root = RS.textdir_world(self.base)
        prof = PL.write_profile(self.base / "profile.json", [plugins], root)
        with mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(prof)}):
            with S.held() as reg:
                PL.write_profile(prof, [], None)
                self.assertIs(S.registry(), reg)
                self.assertIn("textdir", S.names())
            self.assertNotIn("textdir", S.names())

    def test_a_profile_that_breaks_keeps_the_readers_there_were(self):
        plugins, root = RS.textdir_world(self.base)
        prof = PL.write_profile(self.base / "profile.json", [plugins], root)
        with mock.patch.dict(os.environ, {"HAYFIND_PROFILE": str(prof)}):
            reg = S.registry()
            prof.write_text("{ half written", encoding="utf-8")
            self.assertIs(S.registry(), reg)
            self.assertIn("textdir", S.names())
            with self.assertRaises(ValueError):                       # config.ProfileError
                S.registry(refresh=True)
            PL.write_profile(prof, [], None)
            self.assertNotIn("textdir", S.names())

    def test_the_roots_are_worked_out_once_per_registry(self):
        self.assertIs(C.ROOTS["file"], C.ROOTS["file"])
        self.assertIs(C.ROOTS.get("page"), C.ROOTS["page"])
        self.assertEqual(list(C.ROOTS.values()), [C.ROOTS[k] for k in C.ROOTS])
        self.assertEqual(dict(C.ROOTS.items()), dict(C.ROOTS))
        self.assertIn("note", C.ROOTS)
        self.assertIsNone(C.ROOTS.get("nosuch"))
        before = C.ROOTS["file"]
        S.registry(refresh=True)
        self.assertIsNot(C.ROOTS["file"], before)                     # a new registry, worked out again
        self.assertEqual(C.ROOTS["file"], before)

# ====================================================================== plug-ins that misbehave


class TestPluginFailuresStayTheirOwn(Base):
    def test_a_probe_is_called_with_keywords(self):
        with RS.Profile([self.plug("kwprobe", KWPROBE), self.plug("kwargs", KWARGS)]) as p, RS.Home() as h:
            self.assertEqual(p.reg.refused, [])
            out = L.run(["kwprobe", "kwargs"])
            self.assertTrue(out["ok"], out)
            self.assertEqual((out["access.kwprobe"], out["access.kwargs"]), ("ok", "ok"))
            self.assertEqual(out["kwprobe_calls"], 1)
            self.assertEqual(self.ids(h, "kwprobe") + self.ids(h, "kwargs"), ["kwprobe:1", "kwargs:1"])

    def test_a_probe_that_fails_denies_its_own_source_only(self):
        folders = [self.plug("badprobe", BADPROBE), self.plug("oddprobe", ODDPROBE), self.plug("good", GOOD)]
        with RS.Profile(folders), RS.Home() as h:
            out = L.run(["badprobe", "oddprobe", "good"])
            self.assertFalse(out["ok"])
            self.assertEqual((out["access.badprobe"], out["access.oddprobe"]), ("denied", "denied"))
            self.assertEqual(self.ids(h, "badprobe") + self.ids(h, "oddprobe"), [])
            self.assertEqual(self.ids(h, "good"), ["good:1"])
            self.assertIn("permission", h.alerts)

    def test_a_scan_that_fails_fails_its_own_source_only(self):
        with RS.Profile([self.plug("badscan", BADSCAN), self.plug("good", GOOD)]), RS.Home() as h:
            with mock.patch.dict(os.environ, {"BADSCAN_PASS": "1"}):
                self.assertTrue(L.run(["badscan"])["ok"])
            self.assertEqual(self.ids(h, "badscan"), ["badscan:1", "badscan:2"])
            for step in ("raise", "exit"):
                with mock.patch.dict(os.environ, {"BADSCAN_PASS": step}):
                    out = L.run(["badscan", "good"])
                self.assertFalse(out["ok"], step)
                self.assertEqual(out["errors"], 1, step)
                self.assertEqual(out["incomplete"], ["badscan"], step)
                self.assertEqual(out.get("docs_deleted", 0), 0, step)
                self.assertEqual(self.ids(h, "badscan"), ["badscan:1", "badscan:2"], step)   # nothing deleted
                self.assertEqual(self.ids(h, "good"), ["good:1"], step)                       # the next one ran

    def test_a_scan_that_names_no_module(self):
        with RS.Profile([self.plug("partial", PARTIAL)]) as p, RS.Home() as h:
            self.assertEqual(p.reg.refused, [])
            self.assertIsNone(S.module_of("partial"))
            self.assertEqual(L._modules(["partial"]), [(None, None, ["partial"])])
            out = L.run(["partial"])
            self.assertTrue(out["ok"], out)
            self.assertEqual(self.ids(h, "partial"), ["partial:1"])

    def test_a_plugin_whose_module_is_gone_fails_its_own_source_only(self):
        with RS.Profile([self.plug("good", GOOD), self.plug("kwprobe", KWPROBE)]), RS.Home() as h:
            real = L._load_reader

            def gone(name, attr, srcs):
                if srcs == ["kwprobe"]:
                    raise RuntimeError("module state lost")
                return real(name, attr, srcs)
            with mock.patch.object(L, "_load_reader", gone):
                out = L.run(["kwprobe", "good"])
            self.assertFalse(out["ok"])
            self.assertEqual((out["errors"], out["incomplete"]), (1, ["kwprobe"]))
            self.assertEqual(self.ids(h, "good"), ["good:1"])

    def test_builtin_failures_still_stop_the_run(self):
        with RS.Home():
            with mock.patch.object(L, "_scan_module", side_effect=RuntimeError("a bug in the core")):
                with self.assertRaises(RuntimeError):
                    L.run(["page"])

# ====================================================================== what a plug-in reader is given


class TestPluginReaderPlaces(Base):
    def test_absolute_paths_under_an_unlisted_folder_are_kept(self):
        root = self.base / "walkroot"
        (root / "sub").mkdir(parents=True)
        for rel in ("a.txt", "b.txt", "sub/c.txt", "sub/d.txt"):
            (root / rel).write_text("words " + rel + "\n", encoding="utf-8")
        with mock.patch.dict(os.environ, {"WALKER_ROOT": str(root)}), RS.Profile([self.plug("walker", WALKER)]), \
                RS.Home() as h:
            self.assertEqual(L.run(["walker"])["docs_changed"], 4)
            self.assertEqual(L._rel_for_prefixes("walker", str(root / "sub" / "c.txt")), "sub/c.txt")
            self.assertEqual(L._rel_for_prefixes("walker", str(root)), "")
            self.assertEqual(L._rel_for_prefixes("file", "notes/plan.md"), "notes/plan.md")   # relative: as it is
            self.assertEqual(L._rel_for_prefixes("page", "https://example.com/a"), "https://example.com/a")
            self.assertIsNone(L._rel_for_prefixes("note", ""))
            os.chmod(str(root / "sub"), 0)
            try:
                out = L.run(["walker"])
            finally:
                os.chmod(str(root / "sub"), 0o755)
            self.assertEqual((out.get("unlisted_dirs"), out.get("docs_kept_unlisted"), out.get("docs_deleted", 0)),
                             (1, 2, 0), out)
            self.assertEqual(len(self.ids(h, "walker")), 4)
            (root / "b.txt").unlink()                                 # really gone: still deleted
            out = L.run(["walker"])
            self.assertEqual(out.get("docs_deleted"), 1, out)
            self.assertEqual(self.ids(h, "walker"), ["walker:a.txt", "walker:sub/c.txt", "walker:sub/d.txt"])

    def test_ctx_db_and_stores(self):
        report = self.base / "ctx.json"
        with mock.patch.dict(os.environ, {"CTXUSER_OUT": str(report)}), \
                RS.Profile([self.plug("ctxuser", CTXUSER)]), RS.Home() as h:
            self.assertTrue(L.run(["ctxuser"])["ok"])
            first = json.loads(report.read_text())
            self.assertTrue(L.run(["ctxuser"], full=True)["ok"])
            second = json.loads(report.read_text())
            stores = C.P.stores / "readers" / "ctxuser"
            self.assertEqual((first["db"], second["db"]), (0, 1))     # a real read-only connection to the index
            self.assertEqual((second["stores"], second["stores_is_dir"]), (str(stores), True))
            self.assertIsNone(second["guard"])                        # its own module may open its copy
            self.assertIn("store copy", G.refuse_deep(str(stores / "copy.txt")) or "")   # no one else may
            self.assertEqual(oct(stores.stat().st_mode & 0o777), oct(0o700))
            self.assertEqual(self.ids(h, "ctxuser"), ["ctxuser:1"])

# ====================================================================== what status and search say


class TestStatusAndSearch(Base):
    def test_status_lists_the_installed_readers(self):
        plugins, root = RS.textdir_world(self.base)
        with RS.Profile([plugins], root), RS.Home():
            text = cmd_status.render_status(cmd_status.gather_status(scan=False))
        lines = text.splitlines()
        self.assertIn("readers:", lines)
        self.assertIn("  textdir   plug-in", lines)
        self.assertIn("  file      built-in · needs full_disk_access", lines)
        self.assertIn("  convo     built-in", lines)

    def test_a_search_says_when_the_readers_cant_load(self):
        a = argparse.Namespace(source=None, ws=None, exclude_session=None, include_self=False, since=None, until=None)
        err = R.RegistryError("import_failed", "built-in reader hayfind.readers.x failed to import: ImportError: x")
        with mock.patch.object(S, "registry", side_effect=err):
            with self.assertRaises(ValueError) as cm:
                cmd_search.build_scope(a)
        self.assertIn("the readers can't be loaded: import_failed: built-in reader", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
