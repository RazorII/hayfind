"""_name_and_output_checks.py: how a name is spelled never decides what the guard and the walk let through;
test_s_name_and_output (/usr/bin/python3) and test_v_name_and_output (the venv) both run them, each on its own
interpreter.

What they hold the code to:
  * every name rule of the guard matches a name however it is spelled, as a case-insensitive volume (APFS's
    default) finds it: the browser-store folders, the password-manager and keychain names, the credential file
    names and parts, compared case-folded (so 'LOCAL STORAGE', 'webkit', a long s for 's' and a sharp s for 'ss'
    are the folders and files they name there), and so is the store copies' folder; a link inside a root that
    spells such a place another way reaches nothing in it, through the walk or safe_open;
  * a folder name the walk skips (skip_dirs, the profile's exclude.dir_names) matches the folder in either Unicode
    form, NFC or NFD, directly, through a link and when rederive makes a document again.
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
