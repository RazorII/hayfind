"""_name_and_output_checks.py: how a name is spelled never decides what the guard and the walk let through, and
what the command line prints never carries a terminal control character; test_s_name_and_output
(/usr/bin/python3) and test_v_name_and_output (the venv) both run them, each on its own interpreter.

What they hold the code to:
  * every name rule of the guard matches a name however it is spelled, as a case-insensitive volume (APFS's
    default) finds it: the browser-store folders, the password-manager and keychain names, the credential file
    names and parts ('LOCAL STORAGE', 'webkit', a long s for 's' and a sharp s for 'ss' are the folders and files
    they name there), and so is the store copies' folder; a link inside a root that spells such a place another
    way reaches nothing in it, through the walk or safe_open; checked by name only, such a spelling is refused;
  * a spelling is settled by the name the volume holds: a user's own folder whose name differs from a store's only
    in letter case ('Databases', 'webkit', 'cookies') is read through the walk, a root, a link and rederive, and a
    spelling whose folder can't be listed to tell is refused, without a browser profile ever being listed;
  * a folder name the walk skips (skip_dirs, the profile's exclude.dir_names) matches the folder in either Unicode
    form, NFC or NFD, directly, through a link and when rederive makes a document again;
  * an engine error of `pages` (which can name a page's URL) reaches stderr without control characters;
  * --json output keeps every character of the answer (json.loads gives it back exactly) and writes DEL and the C1
    controls as JSON escapes, as json.dumps does for C0, so none of them reaches a terminal raw.
Every document, path, page and query here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import atexit
import collections
import contextlib
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from _harness import SWEEP_DIR, require_temp_home  # noqa: E402
if SWEEP_DIR.is_dir() and str(SWEEP_DIR) not in sys.path:
    sys.path.insert(1, str(SWEEP_DIR))

if not os.environ.get("HAYFIND_HOME"):
    _T = os.path.realpath(tempfile.mkdtemp(prefix="hf-no-", dir="/tmp"))
    atexit.register(shutil.rmtree, _T, True)
    for _var, _sub in (("HAYFIND_HOME", "home"), ("HAYFIND_PROJECTS", "projects"), ("HAYFIND_REM_DIR", "rem"),
                       ("HAYFIND_GPU_DIR", "gpu")):
        os.makedirs(os.path.join(_T, _sub), mode=0o700)
        os.environ[_var] = os.path.join(_T, _sub)
    os.environ["HAYFIND_NOTES_DB"] = os.path.join(_T, "notes", "NoteStore.sqlite")
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
os.environ["HAYFIND_NO_AUTODEPLOY"] = "1"
os.environ["HAYFIND_NO_LAUNCHD"] = "1"
require_temp_home("_name_and_output_checks")
os.makedirs(os.environ["HAYFIND_HOME"], mode=0o700, exist_ok=True)

from hayfind import cli                    # noqa: E402
from hayfind import client                 # noqa: E402
from hayfind import common as C            # noqa: E402
from hayfind import fetch as L             # noqa: E402
from hayfind import guard as G             # noqa: E402
from hayfind.readers import files as F     # noqa: E402

ESC, BEL = chr(27), chr(7)
LONG_S, SHARP_S, KELVIN = chr(0x17f), chr(0xdf), chr(0x212a)
UMLAUT = chr(0x308)                          # a combining diaeresis: NFD spells a-umlaut as "a" + this
OSC_TITLE = ESC + "]0;window title" + BEL
# Every character text output must not pass on: C0 but tab and newline, DEL, C1.
CONTROLS = [chr(c) for c in list(range(0, 9)) + list(range(11, 32)) + list(range(127, 160))]
# What --json must never print raw: every C0 but the newline between its lines, DEL and every C1.
JSON_RAW_NEVER = [chr(c) for c in list(range(0, 10)) + list(range(11, 32)) + list(range(127, 160))]
DEL_AND_C1 = chr(127) + chr(0x85) + chr(0x9b) + chr(0x9d) + chr(0x9f)


def mkdtemp(prefix):
    return os.path.realpath(tempfile.mkdtemp(prefix=prefix, dir="/tmp"))


def case_insensitive(folder):
    probe = os.path.join(folder, "CaseProbe")
    with open(probe, "w") as fh:
        fh.write("x")
    try:
        return os.path.exists(os.path.join(folder, "caseprobe"))
    finally:
        os.unlink(probe)


def write(base, rel, text="an invented line\n"):
    p = os.path.join(base, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(text)
    return p


def walk(root, **kw):
    ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(root))
    with mock.patch.object(C, "log_event", lambda kind, **f: None):
        return sorted(os.path.relpath(p, root) for p, _ in G.walk(root, ctx, **kw))


def no_controls(test, text, controls=CONTROLS):
    bad = sorted({"%02x" % ord(ch) for ch in text if ch in controls})
    test.assertEqual(bad, [], "control characters reached the output")

# ====================================================================== the guard's name rules in any spelling

class NameRuleSpellingChecks(object):
    def test_browser_store_folders_match_in_any_spelling(self):
        for path in ("/x/App/LOCAL STORAGE/leveldb/000003.log", "/x/App/local storage/leveldb/000003.log",
                     "/x/App/indexeddb/a.sqlite3", "/x/Data/Library/webkit/websitedata/a.localstorage",
                     "/x/Data/Library/WEBKIT/a.plist", "/x/App/Databases/a.db", "/x/App/partitions/p/a.log",
                     "/x/App/SERVICE WORKER/CacheStorage/a.bin", "/x/App/Blob_Storage/a.bin"):
            with self.subTest(path=path):
                why = G.refuse(path, is_dir=False)
                self.assertIsNotNone(why)
                self.assertTrue(why.startswith("browser storage ("), why)
        for path in ("/x/App/LOCAL STORAGE", "/x/Data/Library/webkit", "/x/App/HttpStorages"):
            with self.subTest(folder=path):
                self.assertTrue((G.refuse(path, is_dir=True) or "").startswith("browser storage ("))

    def test_manager_and_keychain_names_match_in_any_spelling(self):
        for path, is_dir in (("/x/Group/ABCDE.com.1pa" + LONG_S * 2 + "word/vault.txt", False),
                             ("/x/Group/ABCDE.com.1pa" + LONG_S * 2 + "word", True),
                             ("/x/Group/ABCDE.com.1pa" + SHARP_S + "word/vault.txt", False),
                             ("/x/apps/Kee" + "pa" + SHARP_S + "/db.txt", False),
                             ("/x/Library/" + KELVIN + "eychains/login.db", False),
                             ("/x/apps/BITWARDEN/data.txt", False)):
            with self.subTest(path=path):
                self.assertEqual(G.refuse(path, is_dir), "credential store (password manager / keychain name)")

    def test_credential_file_names_match_in_any_spelling(self):
        for path in ("/x/svc/id_r" + LONG_S + "a", "/x/svc/ID_ED25519", "/x/svc/login" + LONG_S + ".json",
                     "/x/svc/LOGINS.JSON", "/x/app/Cookie" + LONG_S, "/x/svc/" + LONG_S + "torage_state.json"):
            with self.subTest(path=path):
                self.assertEqual(G.refuse(path, is_dir=False), "credential-like file name")

    def test_names_that_only_resemble_a_store_pass(self):
        for path, is_dir in (("/x/notes/Local Storage notes/a.md", False), ("/x/notes/webkitten/a.md", False),
                             ("/x/notes/databases-course", True), ("/x/notes/storage notes.md", False),
                             ("/x/books/Secrets of the Universe.pdf", False),
                             ("/x/notes/Stra" + SHARP_S + "e/a.md", False),
                             ("/x/scripts/keychain-migrate.sh", False), ("/x/notes/password ideas.md", False)):
            with self.subTest(path=path):
                self.assertIsNone(G.refuse(path, is_dir))

    def test_the_store_copies_folder_matches_in_any_spelling(self):
        base = mkdtemp("hf-no-stores-")
        self.addCleanup(shutil.rmtree, base, True)
        stores = os.path.join(base, "state", "stores")
        with mock.patch.object(C.P, "stores", Path(stores)), mock.patch.object(C, "ROOTS", {}):
            for path in (os.path.join(base, "state", "stores", "NoteStore.sqlite"),
                         os.path.join(base, "STATE", "Stores", "NoteStore.sqlite"),
                         "/System/Volumes/Data" + os.path.join(base, "state", "stores", "a.db")):
                with self.subTest(path=path):
                    self.assertEqual(G.refuse_deep(path), "a store copy of hayfind's (the apple reader only)")
            self.assertIsNone(G.refuse_deep(os.path.join(base, "state", "stores-notes", "a.md")))

    def invented_home(self):
        h = mkdtemp("hf-no-home-")
        self.addCleanup(shutil.rmtree, h, True)
        if not case_insensitive(h):
            self.skipTest("the temp volume is case-sensitive")
        app = "Library/Containers/com.example.app/Data/Library"
        write(h, app + "/WebKit/WebsiteData/LocalStorage/site.localstorage", "an invented session value\n")
        write(h, app + "/Local Storage/leveldb/000003.log", "an invented storage value\n")
        write(h, "Library/Group Containers/ABCDE.com.1password/vault.txt", "an invented vault note\n")
        write(h, "svc/id_rsa", "an invented key line\n")
        write(h, "docs/plain.md", "an invented document\n")
        links = {"webkit_case.md": "../" + app + "/webkit/websitedata/LocalStorage/site.localstorage",
                 "store_case.md": "../" + app + "/LOCAL STORAGE/leveldb/000003.log",
                 "pm_long_s.md": "../Library/Group Containers/ABCDE.com.1pa" + LONG_S * 2 + "word/vault.txt",
                 "pm_sharp_s.md": "../Library/Group Containers/ABCDE.com.1pa" + SHARP_S + "word/vault.txt",
                 "key_case.md": "../svc/ID_RSA", "key_long_s.md": "../svc/id_r" + LONG_S + "a",
                 "webkit_exact.md": "../" + app + "/WebKit/WebsiteData/LocalStorage/site.localstorage",
                 "pm_exact.md": "../Library/Group Containers/ABCDE.com.1password/vault.txt"}
        for name, target in links.items():
            os.symlink(target, os.path.join(h, "docs", name))
            self.assertTrue(os.path.exists(os.path.join(h, "docs", name)), name)   # the volume finds each
        return h, sorted(links)

    def test_a_link_spelling_a_store_another_way_reaches_nothing_in_it(self):
        h, links = self.invented_home()
        self.assertEqual(walk(h), ["docs/plain.md"])
        with mock.patch.object(C, "ROOTS", {"file": [Path(h)]}):
            for name in links:
                with self.subTest(link=name):
                    with self.assertRaises(G.Refused):
                        G.safe_read_bytes(os.path.join(h, "docs", name))
            self.assertEqual(G.safe_read_bytes(os.path.join(h, "docs", "plain.md")), b"an invented document\n")

# ====================================================================== folder names in either Unicode form

class FolderNameFormChecks(object):
    NFC = "Pl" + chr(0xe4) + "ne"                # the folder name composed
    NFD = "Pla" + UMLAUT + "ne"                  # and decomposed

    def tree(self, on_disk):
        root = mkdtemp("hf-no-form-")
        self.addCleanup(shutil.rmtree, root, True)
        write(root, on_disk + "/x.md")
        write(root, "docs/plain.md")
        os.symlink("../" + on_disk + "/x.md", os.path.join(root, "docs", "linked.md"))
        names = os.listdir(root)
        if on_disk not in names:
            self.skipTest("this volume doesn't keep a name's Unicode form")
        return root

    def test_a_skip_name_matches_the_folder_in_the_other_form(self):
        for on_disk, entry in ((self.NFD, self.NFC), (self.NFC, self.NFD), (self.NFD, self.NFD)):
            with self.subTest(on_disk=ascii(on_disk), entry=ascii(entry)):
                root = self.tree(on_disk)
                self.assertEqual(walk(root, skip_dirs={entry}), ["docs/plain.md"])
                self.assertEqual(walk(root, skip_dirs=set()), sorted(["docs/linked.md", "docs/plain.md",
                                                                       os.path.join(on_disk, "x.md")]))

    def test_rederive_skips_the_folder_in_the_other_form(self):
        for on_disk, entry in ((self.NFD, self.NFC), (self.NFC, self.NFD)):
            with self.subTest(on_disk=ascii(on_disk), entry=ascii(entry)):
                root = self.tree(on_disk)
                staging = mkdtemp("hf-no-staging-")
                self.addCleanup(shutil.rmtree, staging, True)
                with mock.patch.object(C, "FIRST_ROOT", Path(root)), \
                        mock.patch.object(C, "ROOT_PATHS", (Path(root),)), \
                        mock.patch.object(C, "ROOTS", dict(C.ROOTS, file=[Path(root)])), \
                        mock.patch.object(F, "SKIP_DIRS", set(F.BUILTIN_SKIP_DIRS) | {entry}), \
                        mock.patch.object(C, "log_event", lambda kind, **f: None):
                    self.assertIsNone(F.rederive("file:" + C.nfc(on_disk) + "/x.md", staging))
                    self.assertIsNone(F.rederive("file:docs/linked.md", staging))
                    self.assertIsNotNone(F.rederive("file:docs/plain.md", staging))

# ====================================================================== the name the volume holds

class HeldNameChecks(object):
    """A user's own folder whose name differs from a browser store's only in letter case ('Databases', 'webkit',
    'cookies') is read like any folder, through the walk, a root, a link and rederive; a spelling that reaches a
    store's own folder is refused, and so is one whose folder can't be listed to tell."""
    READ = ["Courses/Databases/notes.md", "cookies/recipes.md", "plain/a.md", "webkit/README.md"]

    def tree(self):
        root = mkdtemp("hf-no-held-")
        self.addCleanup(shutil.rmtree, root, True)
        if not case_insensitive(root):
            self.skipTest("the temp volume is case-sensitive")
        for rel in self.READ + ["Partitions/disk-notes.md", "App/WebKit/site.md", "docs/plain.md"]:
            write(root, rel)
        return root

    def test_a_folder_named_like_a_store_in_another_case_is_walked_and_read(self):
        root = self.tree()
        self.assertEqual(walk(root), sorted(self.READ + ["docs/plain.md"]))
        with mock.patch.object(C, "ROOTS", {"file": [Path(root)]}):
            for rel in self.READ:
                with self.subTest(read=rel):
                    self.assertEqual(G.safe_read_bytes(os.path.join(root, rel)), b"an invented line\n")
            for rel in ("Partitions/disk-notes.md", "App/WebKit/site.md"):
                with self.subTest(refused=rel):
                    with self.assertRaises(G.Refused):
                        G.safe_read_bytes(os.path.join(root, rel))

    def test_a_root_at_or_under_such_a_folder_is_accepted(self):
        root = self.tree()
        for rel in ("Courses/Databases", "Courses/Databases/later", "courses/databases", "webkit", "plain"):
            with self.subTest(accepted=rel):
                G.check_root(os.path.join(root, rel))
        self.assertEqual(walk(os.path.join(root, "Courses", "Databases")), ["notes.md"])
        self.assertEqual(walk(os.path.join(root, "courses", "databases")), ["notes.md"])
        for rel in ("App/WebKit", "App/webkit", "App/WEBKIT/later", "Partitions"):
            with self.subTest(refused=rel):
                with self.assertRaises(G.Refused):
                    G.check_root(os.path.join(root, rel))

    def test_rederive_makes_a_document_under_such_a_folder_again(self):
        root = self.tree()
        staging = mkdtemp("hf-no-staging-")
        self.addCleanup(shutil.rmtree, staging, True)
        with mock.patch.object(C, "FIRST_ROOT", Path(root)), mock.patch.object(C, "ROOT_PATHS", (Path(root),)), \
                mock.patch.object(C, "ROOTS", dict(C.ROOTS, file=[Path(root)])), \
                mock.patch.object(C, "log_event", lambda kind, **f: None):
            for rel in self.READ:
                with self.subTest(rel=rel):
                    self.assertIsNotNone(F.rederive("file:" + rel, staging))
            self.assertIsNone(F.rederive("file:App/WebKit/site.md", staging))

    def test_a_link_reaches_a_folder_by_the_name_the_volume_holds(self):
        root = self.tree()
        links = {"to_users.md": "../courses/databases/notes.md", "to_cookies.md": "../COOKIES/recipes.md",
                 "to_store.md": "../App/webkit/site.md", "to_store_exact.md": "../App/WebKit/site.md"}
        for name, target in links.items():
            os.symlink(target, os.path.join(root, "docs", name))
        got = walk(root)
        self.assertEqual([x for x in got if x.startswith("docs/")],
                         ["docs/plain.md", "docs/to_cookies.md", "docs/to_users.md"])
        with mock.patch.object(C, "ROOTS", {"file": [Path(root)]}):
            for name in ("to_users.md", "to_cookies.md"):
                self.assertEqual(G.safe_read_bytes(os.path.join(root, "docs", name)), b"an invented line\n")
            for name in ("to_store.md", "to_store_exact.md"):
                with self.subTest(link=name):
                    with self.assertRaises(G.Refused):
                        G.safe_read_bytes(os.path.join(root, "docs", name))

    def test_a_spelling_that_cant_be_told_is_refused_and_no_profile_is_listed(self):
        root = self.tree()
        write(root, "pass/WebKit/x.md")
        write(root, "pass/plain/y.md")
        write(root, "prof/WebKit/z.md")
        write(root, "prof/Local State", "{}\n")
        for name, target in (("a.md", "../pass/WEBKIT/x.md"), ("b.md", "../pass/plain/y.md"),
                             ("c.md", "../prof/WEBKIT/z.md")):
            os.symlink(target, os.path.join(root, "docs", name))
        passthru = os.path.join(root, "pass")
        os.chmod(passthru, 0o100)                    # passed through, never listed
        self.addCleanup(os.chmod, passthru, 0o700)
        listed = []
        real_scandir = os.scandir

        def spy(p="."):
            listed.append(os.path.normpath(os.fsdecode(p)))
            return real_scandir(p)
        refused = []
        with mock.patch.object(os, "scandir", spy):
            got = walk(root, on_refuse=lambda rel, why: refused.append(rel))
            with mock.patch.object(C, "ROOTS", {"file": [Path(root)]}):
                self.assertEqual(G.safe_read_bytes(os.path.join(root, "docs", "b.md")), b"an invented line\n")
                for name in ("a.md", "c.md"):
                    with self.subTest(link=name):
                        with self.assertRaises(G.Refused):
                            G.safe_read_bytes(os.path.join(root, "docs", name))
        self.assertNotIn("docs/b.md", got)          # its target is below a folder the walk may not list: kept, unread
        self.assertNotIn("docs/b.md", refused)      # and not refused: its name is plain
        self.assertNotIn("docs/a.md", got)
        self.assertNotIn("docs/c.md", got)
        self.assertIn("docs/a.md", refused)
        self.assertIn("docs/c.md", refused)
        prof = os.path.join(root, "prof")
        self.assertEqual([p for p in listed if p == prof or p.startswith(prof + "/")], [])

# ====================================================================== pages' engine errors

class EngineErrorTextChecks(object):
    def test_an_engine_error_reaches_stderr_without_control_characters(self):
        url = "https://example.org/a" + OSC_TITLE + DEL_AND_C1 + "?b=1"
        run = SimpleNamespace(engine_errors=0, stats=collections.Counter(), run_id="pages-test")
        logged = []
        err = io.StringIO()
        with mock.patch.object(C, "log_event", lambda kind, **f: logged.append((kind, f))), \
                contextlib.redirect_stderr(err):
            L.Run.engine_error(run, "wayback %s: %s" % (url, ValueError("an invented failure")))
        no_controls(self, err.getvalue())
        self.assertIn("pages: wayback https://example.org/a", err.getvalue())
        self.assertIn("an invented failure", err.getvalue())
        self.assertEqual((run.engine_errors, run.stats["errors"]), (1, 1))
        self.assertEqual([k for k, _ in logged], ["pages-engine-error"])

# ====================================================================== --json output

class JsonOutputChecks(object):
    def setUp(self):
        idx = C.P.index_db
        if not idx.exists():
            idx.parent.mkdir(parents=True, exist_ok=True)
            idx.write_bytes(b"")                     # the commands only check that an index exists
            self.addCleanup(lambda: idx.unlink() if idx.exists() else None)

    def cli(self, answer, *args):
        handlers = {}
        a = cli.parser(handlers).parse_args(list(args))
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(client, "request", lambda op, **kw: answer), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = handlers[args[0]](a)
        return rc, out.getvalue(), err.getvalue()

    def lossless(self, out, value):
        no_controls(self, out, JSON_RAW_NEVER)
        self.assertEqual(json.loads(out), value)

    TEXT = "a title " + OSC_TITLE + DEL_AND_C1 + " " + chr(0xe6) + chr(0x1f600) + chr(9) + "end"

    def test_json_text_escapes_del_and_c1_and_nothing_else(self):
        s = json.dumps({"t": self.TEXT, "n": [1, 2.5, None, True]}, ensure_ascii=False)
        got = cli.json_text(s)
        self.assertEqual(json.loads(got), json.loads(s))
        no_controls(self, got, JSON_RAW_NEVER)
        for c in (127, 0x85, 0x9b, 0x9d, 0x9f):
            self.assertIn(chr(92) + "u%04x" % c, got)
        self.assertEqual(got.replace(chr(92) + "u007f", chr(127)).replace(chr(92) + "u0085", chr(0x85))
                         .replace(chr(92) + "u009b", chr(0x9b)).replace(chr(92) + "u009d", chr(0x9d))
                         .replace(chr(92) + "u009f", chr(0x9f)), s)
        self.assertEqual(cli.json_text('{"a": "' + chr(0xe6) + chr(0x1f600) + '"}'),
                         '{"a": "' + chr(0xe6) + chr(0x1f600) + '"}')

    def test_search_json_keeps_every_character_and_prints_none_raw(self):
        answer = {"ok": True, "search_id": 7, "mode_used": "exact", "notes": [], "timings": {"total_ms": 12},
                  "results": [{"rank": 1, "source": "file", "date": "2026-11-02", "doc_id": "file:notes/a.md",
                               "path": "notes/a.md", "title": self.TEXT, "snippet": "s " + DEL_AND_C1}]}
        rc, out, _ = self.cli(answer, "search", "tea", "--exact", "--json")
        self.assertEqual(rc, 0)
        want = dict(answer, query="tea")
        self.lossless(out, want)

    def test_show_mark_history_and_forget_json_keep_every_character_and_print_none_raw(self):
        doc = {"source": "file", "date": "2026-11-02", "title": self.TEXT, "state": "live",
               "doc_id": "file:notes/a" + DEL_AND_C1 + ".md", "path": "notes/a.md", "extra": {}, "tags": [],
               "flags": [], "n_chunks": 1, "chunks": [{"seq": 0, "date": None, "text": self.TEXT, "redactions": 0}]}
        rc, out, _ = self.cli({"ok": True, "doc": doc}, "show", "file:notes/a.md", "--json")
        self.assertEqual(rc, 0)
        self.lossless(out, doc)
        mark = {"ok": True, "search_id": 4, "outcome": "used", "doc_ids": ["file:notes/a" + DEL_AND_C1 + ".md"],
                "ranks": [1]}
        rc, out, _ = self.cli(mark, "mark", "4", "used", "1", "--json")
        self.assertEqual(rc, 0)
        self.lossless(out, {k: v for k, v in mark.items() if k != "ok"})
        searches = [{"search_id": 4, "ts": "2026-11-02T09:00:00+00:00", "mode": "fast", "mode_used": "fast",
                     "initiator": "claude", "asker": "a tool", "outcomes": [], "query": "kettle " + self.TEXT}]
        rc, out, _ = self.cli({"ok": True, "owner_initiator": "owner", "searches": searches}, "history", "--json")
        self.assertEqual(rc, 0)
        self.lossless(out, {"owner_initiator": "owner", "searches": searches})
        forget = {"ok": True, "doc_id": "file:notes/a" + DEL_AND_C1 + ".md", "source": "file",
                  "path": "notes/a.md", "skipped_by": "path", "chunks_deleted": 2}
        rc, out, _ = self.cli(forget, "forget", "file:notes/a.md", "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(out)["doc_id"], forget["doc_id"])
        no_controls(self, out, JSON_RAW_NEVER)

    def test_pages_list_json_keeps_every_character_and_prints_none_raw(self):
        url = "https://example.org/a" + OSC_TITLE + DEL_AND_C1 + "?b=1"
        reason = "HTTP 500 " + DEL_AND_C1
        rows = [("https://example.org/a?b=1", url, "error", reason, None, None, "convo", None, 500, 1, None,
                 "2026-11-02T09:00:00+00:00")]

        def open_index(readonly=False):
            db = sqlite3.connect(":memory:")
            db.execute("CREATE TABLE pages(%s)" % ", ".join(L.COLS))
            db.executemany("INSERT INTO pages VALUES (%s)" % ",".join("?" * len(L.COLS)), rows)
            return db
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(C, "open_index", open_index), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            rc = L.main(["list", "--json"])
        self.assertEqual(rc, 0, err.getvalue())
        no_controls(self, out.getvalue(), JSON_RAW_NEVER)
        d = json.loads(out.getvalue())
        self.assertEqual((d["url"], d["reason"]), (url, reason))
