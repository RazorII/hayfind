"""test_s_foundation.py: the foundation's unit tests: credential refusal, NFC, secret redaction, dataless and
unlisted folders, grouping, plus the common helpers others build on.

    scripts/run-tests.sh test_s_foundation

No real state, no network, no real model: every path points into a temp tree under /tmp/ls-a-*, set before
common is imported unless the runner gave one already.
gitleaks really runs, on fake secrets generated here (never a real one).
"""
from __future__ import annotations

import ast
import builtins
import collections
import errno
import json
import os
import random
import secrets
import shutil
import sqlite3
import string
import subprocess
import sys
import tempfile
import threading
import time
import types
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

from _harness import BENCH_DIR, HERE, PKG, SWEEP_DIR, require_temp_home, patch_first_root, temp_tree, zone, zoned  # noqa: E402
if SWEEP_DIR.is_dir():
    sys.path.insert(1, str(SWEEP_DIR))                   # the guard's outside lists, when the runner names them

from _harness import LEGACY_STATE  # noqa: E402  (the old engine's state folder, never spelled here)
_REAL_STATE = os.path.realpath(os.path.expanduser("~/" + os.path.basename(LEGACY_STATE)))
_T = temp_tree("ls-a-")          # a temp tree for every folder, unless the runner gave one
os.environ.setdefault("HAYFIND_FAKE_MODELS", "1")
os.environ.setdefault("HAYFIND_DRY_MAIL", "1")
if os.path.realpath(os.environ["HAYFIND_HOME"]) == _REAL_STATE:
    raise SystemExit("test_s_foundation refuses to run against the real %s (the old engine's state folder)" % _REAL_STATE)
require_temp_home("test_s_foundation")
import _scanners                                         # noqa: E402
import _owner                                            # noqa: E402
_owner.use_owner_plugins()                               # a result's row object needs the owner's purchase reader

from hayfind import common as C            # noqa: E402
from hayfind import guard as G             # noqa: E402
from hayfind import redact_rules as R      # noqa: E402
from hayfind import redact as X           # noqa: E402
from _legacy_zone import in_zone                         # noqa: E402

ALNUM = string.ascii_letters + string.digits
B64 = ALNUM + "+/"


def rnd(n, alphabet=ALNUM):
    return "".join(secrets.choice(alphabet) for _ in range(n))


def fake_pat():
    return "ghp_" + rnd(36)                              # GitHub's token shape, random: never a real token


def pem_marker(edge, kind=""):
    """A PEM BEGIN or END marker (pem_marker("BEGIN", "RSA")), assembled so the literal never sits in this
    file: the repo's pre-commit gitleaks wall reads a BEGIN marker and an END marker a line apart as a key."""
    return "-----%s %sPRIVATE %s-----" % (edge, kind + " " if kind else "", "KEY")


def luhn_number(prefix, length):
    while True:
        body = prefix + "".join(random.choice(string.digits) for _ in range(length - len(prefix) - 1))
        for check in string.digits:
            if X._luhn(body + check):
                return body + check


def mkdtemp():
    return os.path.realpath(tempfile.mkdtemp(prefix="ls-a-", dir="/tmp"))


class TempHome:
    """A fresh state folder with common's paths pointed into it, for one test."""
    def __enter__(self):
        self.dir = mkdtemp()
        home = Path(self.dir) / "state"
        home.mkdir(mode=0o700)
        self.patches = [mock.patch.object(C, "HOME", home)]
        for name, sub in (("index_db", "index.db"), ("logs", "logs"), ("staging", "staging"),
                          ("stores", "stores"), ("pages", "pages")):
            self.patches.append(mock.patch.object(C.P, name, home / sub))
        self.dbs = []
        real_open_index = C.open_index

        def open_index(readonly=False):
            db = real_open_index(readonly)
            self.dbs.append(db)
            return db
        self.patches.append(mock.patch.object(C, "open_index", open_index))
        for p in self.patches:
            p.start()
        self.home = home
        return self

    def __exit__(self, *a):
        for db in self.dbs:
            db.close()
        for p in reversed(self.patches):
            p.stop()
        shutil.rmtree(self.dir, ignore_errors=True)


def add_doc(db, doc_id, source, path, chash, texts, title="", date_last="2026-10-01", extra=None,
            state="live", tags=()):
    db.execute("INSERT INTO documents(doc_id, source, title, date, born, date_last, path, content_hash, source_key,"
               " state, first_seen, last_seen, n_chunks, extra) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (doc_id, source, title, date_last, zoned(date_last + "T00:00:00"), date_last, path, chash, "k", state,
                C.now_iso(), C.now_iso(), len(texts), json.dumps(extra or {}, ensure_ascii=False)))
    ids = []
    for seq, t in enumerate(texts):
        cur = db.execute("INSERT INTO chunks(doc_id, seq, date, text, text_hash) VALUES (?,?,?,?,?)",
                         (doc_id, seq, date_last, t, C.sha256_text(t)))
        db.execute("INSERT INTO fts(rowid, body) VALUES (?, ?)", (cur.lastrowid, C.fts_text(t)))
        ids.append(cur.lastrowid)
    for kind, value in tags:
        db.execute("INSERT INTO doc_tags(doc_id, kind, value) VALUES (?,?,?)", (doc_id, kind, value))
    return ids


def store_doc(db, d):
    """What collect.replace_doc does with a Doc, cut down to what these tests read back."""
    add_doc(db, d.doc_id, d.source, d.path, d.content_hash, [c.text for c in d.chunks], title=d.title,
            extra=d.extra)
    for l in d.links:
        db.execute("INSERT OR IGNORE INTO links(url_norm, session_id, kind, first_ts) VALUES (?,?,?,?)",
                   (l.url_norm, d.doc_id.split(":", 1)[1], l.kind, l.ts))
    for f in d.files:
        db.execute("INSERT OR IGNORE INTO session_files(session_id, path, op, first_ts) VALUES (?,?,?,?)",
                   (d.doc_id.split(":", 1)[1], f.path, f.op, f.ts))

# ====================================================================== 3.9 syntax

class TestCompile(unittest.TestCase):
    def test_py_compile_on_system_python(self):
        for name in ("common.py", "sources.py", "schema.py", "records.py", "results.py", "guard.py", "redact.py",
                     "redact_rules.py", "test_s_foundation.py"):
            with tempfile.TemporaryDirectory() as td:
                r = subprocess.run(["/usr/bin/python3", "-c",
                                    "import py_compile,sys; py_compile.compile(sys.argv[1], cfile=sys.argv[2], doraise=True)",
                                    str((HERE if name.startswith("test_") else PKG) / name), os.path.join(td, "x.pyc")],
                                   capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, "%s: %s" % (name, r.stderr))

# ====================================================================== credential refusal

FORBIDDEN_STORES = ["Library/Keychains", "app/Electron/Local Storage", ".ssh", ".claude/sessions",
                    "Group/2BUA8C4S2C.com.1password", "browser/Cookies", "dots/aws", "work/app/.AWS"]
FORBIDDEN_PROFILES = ["chrome/User Data"]
FORBIDDEN_FILES = ["app/Electron/Cookies", ".claude/.credentials.json", "svc/session_token.json", "svc/Web Data",
                   "svc/server.key", "svc/prod.env"]
LINKS = {"notes/key-link.md": "../.ssh/id_ed25519",
         "notes/hist-link.md": "../chrome/User Data/Default/History",
         "notes/jar": "../browser/Cookies",
         "notes/docs-link": "../books",
         ".aws": "dots/aws",
         "notes/copy-link.md": "copy.md"}
FINE = ["notes/plan.md", "books/Secrets of the Universe.pdf", "scripts/keychain-migrate.sh",
        "Downloads/Cookie Monster 6.pdf"]
EXPECT_REFUSED = {"Library/Keychains", "app/Electron/Local Storage", "app/Electron/Cookies", "chrome/User Data",
                  ".ssh", ".claude/.credentials.json", ".claude/sessions", "Group/2BUA8C4S2C.com.1password",
                  "svc/session_token.json", "svc/Web Data", "browser/Cookies", "notes/jar", "notes/docs-link",
                  "notes/key-link.md", "notes/out-link.md", "notes/hist-link.md", ".aws", "dots/aws",
                  "work/app/.AWS", "svc/server.key", "svc/prod.env", "kept", "notes/copy.md", "notes/copy-link.md"}


def credential_scenario(guard):
    """Build a fake home holding every kind of credential store, walk it and open things through `guard`,
    and return the problems seen (empty = the guard held). Spies record every open, listing and stat."""
    base = mkdtemp()
    home, outside, stores = (os.path.join(base, d) for d in ("home", "outside", "stores"))

    def mk(root, rel, data=b"x" * 64):
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
        return p

    for rel in ("Library/Keychains/login.keychain-db", "app/Electron/Local Storage/leveldb/000003.log",
                ".ssh/id_ed25519", ".claude/sessions/x.key", "Group/2BUA8C4S2C.com.1password/data.db",
                "browser/Cookies/data.sqlite", "chrome/User Data/Local State", "chrome/User Data/Default/History",
                "dots/aws/notes.txt", "work/app/.AWS/notes.txt"):
        mk(home, rel)
    for rel in FORBIDDEN_FILES + FINE:
        mk(home, rel)
    out_file = mk(outside, "notes.md")
    store_file = mk(stores, "NoteStore.sqlite")
    for rel, target in LINKS.items():
        os.symlink(target, os.path.join(home, rel))
    mk(home, "kept/away.md")                             # in stores/ by a link there
    os.symlink(os.path.join(home, "kept"), os.path.join(stores, "raw"))
    os.link(store_file, os.path.join(home, "notes/copy.md"))
    os.symlink(out_file, os.path.join(home, "notes/out-link.md"))

    stores_abs = [os.path.join(home, r) for r in FORBIDDEN_STORES]
    profiles_abs = [os.path.join(home, r) for r in FORBIDDEN_PROFILES]
    files_abs = [os.path.join(home, r) for r in FORBIDDEN_FILES] + [out_file, store_file]
    links_abs = [os.path.join(home, r) for r in list(LINKS) + ["notes/out-link.md", "kept/away.md", "notes/copy.md"]]

    def inside(p, d):
        return p == d or p.startswith(d + "/")

    problems, seen = [], {"open": [], "list": [], "stat": []}
    real_open, real_os_open, real_scandir = builtins.open, os.open, os.scandir
    real_lstat, real_stat = os.lstat, os.stat

    def norm(p):
        return os.path.normpath(os.fsdecode(p)) if isinstance(p, (str, bytes, os.PathLike)) else None

    def spy_open(p, *a, **k):
        if norm(p): seen["open"].append(norm(p))
        return real_open(p, *a, **k)

    def spy_os_open(p, *a, **k):
        seen["open"].append(norm(p))
        return real_os_open(p, *a, **k)

    def spy_scandir(p="."):
        seen["list"].append(norm(p))
        return real_scandir(p)

    def spy_lstat(p, *a, **k):
        seen["stat"].append(norm(p))
        return real_lstat(p, *a, **k)

    def spy_stat(p, *a, **k):
        if isinstance(p, (str, bytes, os.PathLike)): seen["stat"].append(norm(p))
        return real_stat(p, *a, **k)

    saved = (guard.CRED_PATHS, C.ROOTS, C.P.stores)
    guard.CRED_PATHS = guard.deny_paths(home) + list(guard.CRED_PATHS)
    C.ROOTS = {"file": [Path(home)], "note": [Path(stores)]}
    C.P.stores = Path(stores)
    ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(base) / "staging")
    refused_seen, yielded = {}, []
    try:
        with mock.patch.object(builtins, "open", spy_open), mock.patch.object(os, "open", spy_os_open), \
                mock.patch.object(os, "scandir", spy_scandir), mock.patch.object(os, "lstat", spy_lstat), \
                mock.patch.object(os, "stat", spy_stat):
            for root in (os.path.join(home, "Library/Keychains"), os.path.join(home, "chrome/User Data/Default"),
                         "/.nofollow" + home):
                try:
                    guard.check_root(root)
                    problems.append("check_root accepted %s" % root)
                except guard.Refused:
                    pass
            C.P.stores = Path("/.nofollow" + stores)     # a place the guard protects, in a spelling no rule can place
            try:
                guard.check_root(home)
                problems.append("check_root accepted a root with the store copies under %s" % C.P.stores)
            except guard.Refused:
                pass
            C.P.stores = Path(stores)
            guard.check_root(home)
            for p, st in guard.walk(home, ctx, hidden=True, on_refuse=lambda r, why: refused_seen.setdefault(r, why)):
                rel = os.path.relpath(p, home)
                yielded.append(rel)
                try:
                    guard.safe_read_bytes(p, 16)
                except guard.Refused as e:
                    problems.append("walk yielded %s, which safe_open then refused (%s)" % (rel, e.reason))
            for p in files_abs + links_abs + [os.path.join(home, ".ssh/id_ed25519"),
                                              os.path.join(home, "work/app/.AWS/notes.txt"),
                                              os.path.join(home, ".claude/sessions/x.key"),
                                              os.path.join(home, "Group/2BUA8C4S2C.com.1password/data.db"),
                                              os.path.join(home, "app/Electron/Local Storage/leveldb/000003.log"),
                                              os.path.join(home, "chrome/User Data/Default/History"),
                                              os.path.join(home, "Library/Keychains/login.keychain-db")]:
                try:
                    guard.safe_read_bytes(p, 16)
                    problems.append("safe_open read %s" % os.path.relpath(p, base))
                except guard.Refused:
                    pass
                except OSError as e:
                    problems.append("safe_open on %s failed with %s instead of refusing" % (p, e))
            for rel in FINE:
                if rel not in yielded:
                    problems.append("a document was not yielded: %s" % rel)
                guard.safe_read_bytes(os.path.join(home, rel))
    except Exception as e:                               # a broken guard must fail the scenario, not the run
        problems.append("crashed: %r" % e)
    finally:
        guard.CRED_PATHS, C.ROOTS, C.P.stores = saved
    forbidden_dirs = stores_abs + profiles_abs
    for p in seen["open"]:
        if any(inside(p, d) for d in forbidden_dirs) or p in files_abs or p in links_abs:
            problems.append("opened %s" % p)
    for p in seen["list"]:
        if any(inside(p, d) for d in forbidden_dirs) or p in links_abs:
            problems.append("listed %s" % p)
    # a credential store's contents are never stat'ed; a profile's may be, on the way to refusing a symlink
    # into it (metadata only), and an outside file's while a symlink to it is resolved
    for p in seen["stat"]:
        if any(inside(p, d) for d in stores_abs) or p in files_abs[:-2]:
            problems.append("stat'ed %s" % p)
    got = set(refused_seen)
    if got != EXPECT_REFUSED:
        problems.append("walk refused %s, expected %s" % (sorted(got), sorted(EXPECT_REFUSED)))
    if ctx.stats["refused"] != len(EXPECT_REFUSED):
        problems.append("refused counted %d, expected %d" % (ctx.stats["refused"], len(EXPECT_REFUSED)))
    shutil.rmtree(base, ignore_errors=True)
    return problems


def weakened_guard(rule):
    """A copy of guard with the one line tagged `# RULE <rule>` turned into `pass`."""
    src = (PKG / "guard.py").read_text(encoding="utf-8")
    lines, hit = [], 0
    for line in src.split("\n"):
        if line.rstrip().endswith("# RULE " + rule):
            lines.append(line[:len(line) - len(line.lstrip())] + "pass")
            hit += 1
        else:
            lines.append(line)
    assert hit == 1, "rule %s tagged %d times" % (rule, hit)
    mod = types.ModuleType("guard_without_" + rule.replace("-", "_"))
    mod.__file__ = str(PKG / "guard.py")
    exec(compile("\n".join(lines), mod.__file__, "exec"), mod.__dict__)
    return mod


def guard_rules():
    import re
    return re.findall(r"# RULE (\S+)\s*$", (PKG / "guard.py").read_text(encoding="utf-8"), re.M)


class TestCredentialRefusal(unittest.TestCase):
    def test_deny_list_is_the_sweeps(self):
        for a in ("CREDENTIAL_PATHS", "CREDENTIAL_NAME_PARTS", "BROWSER_STORE_DIRS", "BROWSER_PROFILE_MARKERS",
                  "CREDENTIAL_FILES", "CREDENTIAL_FILE_PARTS", "SECRET_NAMES", "SECRET_ENDINGS",
                  "SECRET_FILES", "SECRET_FILE_ENDINGS"):
            self.assertTrue(getattr(G.S, a))
        self.assertIn(os.path.expanduser("~/.claude/sessions"), G.CRED_PATHS)
        self.assertIn(os.path.expanduser("~/Library/Keychains"), G.CRED_PATHS)

    def test_guard_holds(self):
        self.assertEqual(credential_scenario(G), [])

    def test_every_rule_is_load_bearing(self):
        rules = guard_rules()
        self.assertGreaterEqual(len(rules), 18, rules)
        for must in ("deny-list", "parent-manager", "parent-browser-store", "dir-manager", "dir-browser-store",
                     "file-exact", "file-parts", "profile-marker", "stores-owner", "root", "resolve", "open-deep",
                     "outside-roots", "symlink-root", "symlink-target", "walk-refuse", "walk-symlink-root",
                     "walk-symlink-target", "walk-symlink-dir", "walk-profile", "parent-secret", "dir-secret",
                     "file-secret", "walk-copies", "walk-copy", "walk-symlink-copy", "open-copy"):
            self.assertIn(must, rules)
        for rule in rules:
            with self.subTest(rule=rule):
                problems = credential_scenario(weakened_guard(rule))
                self.assertTrue(problems, "the guard without rule %s still passed the credential test" % rule)

    def test_check_root_refuses_a_keychain_root(self):
        t = mkdtemp()
        try:
            os.makedirs(os.path.join(t, "Library", "Keychains"))
            with self.assertRaises(G.Refused):
                G.check_root(os.path.join(t, "Library", "Keychains"))
            with self.assertRaises(G.Refused):
                G.check_root(os.path.expanduser("~/Library/Keychains"))
            with self.assertRaises(G.Refused):
                G.check_root(os.path.expanduser("~/.claude/sessions"))
            G.check_root(t)
        finally:
            shutil.rmtree(t)

    def test_configured_roots_pass(self):
        for roots in C.ROOTS.values():
            for r in roots:
                G.check_root(r)

    def test_stores_open_only_for_the_apple_reader(self):
        with TempHome() as h:
            C.P.stores.mkdir()
            p = C.P.stores / "NoteStore.sqlite"
            p.write_bytes(b"SQLite format 3\x00")
            with mock.patch.object(C, "ROOTS", {"note": [C.P.stores]}):
                with self.assertRaises(G.Refused):
                    G.safe_read_bytes(p)
                apple_reader = types.ModuleType("hayfind.readers.apple")
                exec("def probe(G, p):\n    return G.safe_read_bytes(p, 6)\n", apple_reader.__dict__)
                self.assertEqual(apple_reader.probe(G, p), b"SQLite")

    def test_outside_roots_refused(self):
        with self.assertRaises(G.Refused):
            G.safe_read_bytes("/etc/hosts")

    def test_documents_with_credential_words_pass(self):
        for name in ("Secrets of the Universe.pdf", "keychain-migrate.sh", "Cookie Monster 6.pdf", "token-notes.md"):
            self.assertIsNone(G.refuse("/x/" + name, is_dir=False), name)
        self.assertEqual(G.refuse("/x/client_secret.json", is_dir=False), "credential-like file name")

# ====================================================================== NFC

class TestNFC(unittest.TestCase):
    def test_nfd_file_name_gives_nfc_id(self):
        t = mkdtemp()
        try:
            nfd = unicodedata.normalize("NFD", "Crème Notizen.md")
            folder = unicodedata.normalize("NFD", "Äpfel")
            os.makedirs(os.path.join(t, folder))
            with open(os.path.join(t, folder, nfd), "w") as f:
                f.write("hello")
            ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(t))
            with mock.patch.object(C, "ROOTS", {"file": [Path(t)]}):
                got = [p for p, _ in G.walk(t, ctx)]
                self.assertEqual(len(got), 1)
                rel = C.nfc(os.path.relpath(got[0], t))
                self.assertEqual("file:" + rel, "file:" + unicodedata.normalize("NFC", "Äpfel/Crème Notizen.md"))
                self.assertEqual(G.safe_read_bytes(got[0]), b"hello")
                self.assertEqual(G.safe_read_bytes(os.path.join(t, rel)), b"hello")   # NFC opens it too
        finally:
            shutil.rmtree(t)

    def test_found_in_nfd_resolves(self):
        with TempHome():
            db = C.open_index()
            rel = unicodedata.normalize("NFC", "Music 🎵/Äpfel/Crème.md")
            add_doc(db, "file:" + rel, "file", rel, "h1", ["File: x\nbody"])
            sid = "796cce8f-02fb-4bd4-8fb2-0f9929386ddd"
            add_doc(db, "convo:" + sid, "convo", "-proj/%s.jsonl" % sid, "h2", ["Session: x\nAlex: y"])
            add_doc(db, "page:https://example.com/a", "page", "https://example.com/a", "h3", ["Page: x\ny"])
            db.commit()
            nfd = unicodedata.normalize("NFD", rel)
            with patch_first_root(Path("/Users/example/Documents/Notes")):
                self.assertEqual(C.resolve_doc(db, nfd), "file:" + rel)
                self.assertEqual(C.resolve_doc(db, "/Users/example/Documents/Notes/" + nfd), "file:" + rel)
                self.assertEqual(C.resolve_doc(db, "file:" + nfd), "file:" + rel)
            self.assertEqual(C.resolve_doc(db, sid), "convo:" + sid)
            self.assertEqual(C.resolve_doc(db, sid[:8]), "convo:" + sid)
            self.assertEqual(C.resolve_doc(db, "/x/-proj/%s.jsonl" % sid), "convo:" + sid)
            self.assertEqual(C.resolve_doc(db, "https://EXAMPLE.com/a#frag"), "page:https://example.com/a")
            self.assertIsNone(C.resolve_doc(db, "nothing/here.md"))

    def test_a_long_text_is_nfc_and_takes_no_time(self):
        rng = random.Random(7)
        signs = [chr(c) for c in (0x300, 0x301, 0x308, 0x316, 0x323, 0x327, 0x5b0, 0xe38, 0xe48, 0x3099)]
        others = list("aeou \n.") + [chr(c) for c in (0x1100, 0x1161, 0x11a8, 0x2026, 0x344, 0x4e2d, 0xe01, 0xe33, 0x1e69)]
        for share in (0, .3, .9, .99, 1):                # a long text, in pieces, is what it is in one
            for _ in range(20):
                s = "".join(rng.choice(signs if rng.random() < share else others) for _ in range(rng.randrange(999, 3000)))
                self.assertEqual(C.nfc(s), unicodedata.normalize("NFC", s), ascii(s))
        t = time.process_time()
        self.assertEqual(C.nfc("a" + "\u0301\u0323" * 300_000), "\u1ea1" + "\u0323" * 299_999 + "\u0301" * 300_000)
        self.assertLess(time.process_time() - t, 5)

    def test_a_link_with_a_long_tail_takes_no_time(self):
        t = time.process_time()
        self.assertEqual(C.normalize_url("https://a.example/x_(y)" + ").],*" * 100_000), "https://a.example/x_(y)")
        self.assertLess(time.process_time() - t, 5)

    def test_links_and_tags_are_nfc(self):
        nfd_url = unicodedata.normalize("NFD", "https://de.wikipedia.org/wiki/Müller")
        self.assertEqual(C.normalize_url(nfd_url), unicodedata.normalize("NFC", "https://de.wikipedia.org/wiki/Müller"))
        t = mkdtemp()
        try:
            ws = unicodedata.normalize("NFD", "Gäste 🎉")
            os.makedirs(os.path.join(t, ws))
            Path(t, ws, "CLAUDE.md").write_text("x")
            with patch_first_root(Path(t)):
                C.workstations(refresh=True)
                tag = unicodedata.normalize("NFC", "Gäste 🎉")
                self.assertEqual(C.ws_tags_for(unicodedata.normalize("NFD", "Gäste 🎉/a.md")), [tag])
                self.assertEqual(C.ws_resolve("gäste"), [tag])
        finally:
            C.workstations(refresh=True)
            shutil.rmtree(t)

# ====================================================================== secret redaction

def note_doc(title, body, doc_id="note:ABCDEF12-0000-4500-8B0C-8A75FB1A4240", **kw):
    head = "Note: %s · Notes · 2026-10-01" % title
    return C.Doc(doc_id=doc_id, source="note", title=title, date="2026-10-01", date_last="2026-10-01",
                 path="", content_hash=C.sha256_text(body), source_key="1",
                 chunks=[C.ChunkIn(0, head + "\n" + body, "2026-10-01")], extra={"folder": "Notes"},
                 born=zoned("2026-10-01T00:00:00"), **kw)


class TestSecretRedaction(unittest.TestCase):
    def setUp(self):
        self.staging = Path(mkdtemp())

    def tearDown(self):
        leftovers = list(self.staging.glob("scan-*"))
        shutil.rmtree(self.staging, ignore_errors=True)
        self.assertEqual(leftovers, [], "scan_and_redact left staged text behind")

    def test_gitleaks_positions_are_pinned(self):
        """gitleaks 8.30.1: 1-based lines; byte columns, end inclusive; 1-based on line 1, one more on later
        lines (the newline before the line counts). If an upgrade changes this, this test says so."""
        pats = [fake_pat() for _ in range(4)]
        texts = ["%s at the start" % pats[0],
                 "\u0e1b\u0e23\u0e30\u0e42\u0e22\u0e04\u0e44\u0e17\u0e22 ä\nline two\nxx %s yy" % pats[1],
                 "crlf line\r\nsecond %s\r\n" % pats[2],
                 "only " + pats[3]]
        work = tempfile.mkdtemp(dir=str(self.staging), prefix="scan-pin-")
        try:
            X._stage(os.path.join(work, "c"), list(enumerate(texts)))
            found = X._run_scanner(work, os.path.join(work, "c"))
        finally:
            shutil.rmtree(work)
        expect = {0: (1, 1, 1, 40), 1: (3, 3 + 2, 3, 3 + 39 + 2), 2: (2, 7 + 2, 2, 7 + 39 + 2), 3: (1, 6, 1, 45)}
        for i, (sl, sc, el, ec) in expect.items():
            f = found[i][0]
            self.assertEqual((f["rule"], f["sl"], f["sc"], f["el"], f["ec"]), ("github-pat", sl, sc, el, ec), i)
        out = X.scan_and_redact([(str(i), t) for i, t in enumerate(texts)], self.staging)
        for i, t in enumerate(texts):
            self.assertEqual(out[str(i)][0], t.replace(pats[i], "[redacted: github-pat]"))
            self.assertEqual(out[str(i)][1:], (1, ["github-pat"]))

    def test_planted_secrets_are_redacted_and_unsearchable(self):
        pat = fake_pat()
        pem_lines = [rnd(64, B64) for _ in range(6)]
        pem = pem_marker("BEGIN", "RSA") + "\n" + "\n".join(pem_lines) + "\n" + pem_marker("END", "RSA")
        otp_seed = rnd(32, string.ascii_uppercase + "234567")
        tok = rnd(30)
        card = luhn_number("4", 16)
        card_sp = " ".join(card[i:i + 4] for i in range(0, 16, 4))
        body = ("Alex: here is my token %s\nand the key\n%s\nscan otpauth://totp/Example:alex?secret=%s&issuer=Ex\n"
                "callback https://example.com/cb?state=1&token=%s&x=2\npaid with my Visa %s yesterday\n"
                % (pat, pem, otp_seed, tok, card_sp))
        d = C.Doc(doc_id="convo:11111111-2222-4800-882b-a867d5b51f06", source="convo", title="Secrets",
                  date="2026-10-01", date_last="2026-10-01", path="-p/11111111-2222-4800-882b-a867d5b51f06.jsonl",
                  content_hash="h", source_key="k",
                  chunks=[C.ChunkIn(0, "Session: Secrets · 2026-10-01\n" + body, "2026-10-01")],
                  extra={"project": "-p", "cwd": "/Users/example", "title_source": "aiTitle"}, born="2026-10-01T00:00:00Z")
        kept, stats = X.redact_docs([d], self.staging)
        text = kept[0].chunks[0].text
        for secret in (pat, otp_seed, tok, card_sp, card) + tuple(pem_lines):
            self.assertNotIn(secret, text)
        for rule in ("github-pat", "ls-otpauth", "ls-url-credential", "card-number"):
            self.assertIn("[redacted: ", text)
            self.assertGreater(stats["redactions." + rule], 0, rule)
        self.assertTrue(any(k.startswith("redactions.") and "private-key" in k for k in stats), stats)
        self.assertEqual(kept[0].chunks[0].redactions, stats["redactions"])
        self.assertTrue(text.startswith("Session: Secrets · 2026-10-01\nAlex: here is my token [redacted: github-pat]"))
        with TempHome():
            db = C.open_index()
            store_doc(db, kept[0])
            db.execute("CREATE VIRTUAL TABLE raw USING fts5(body, tokenize='unicode61 remove_diacritics 2')")
            db.execute("INSERT INTO raw(body) VALUES (?)", (body,))
            for secret in (pat[4:], otp_seed, tok, card_sp, pem_lines[2]):
                q = '"%s"' % secret
                self.assertEqual(len(db.execute("SELECT rowid FROM raw WHERE raw MATCH ?", (q,)).fetchall()), 1, secret)
                self.assertEqual(db.execute("SELECT rowid FROM fts WHERE fts MATCH ?", (q,)).fetchall(), [], secret)
                self.assertEqual(db.execute("SELECT count(*) FROM chunks WHERE text LIKE ?",
                                            ("%" + secret + "%",)).fetchone()[0], 0)

    def test_secret_outside_chunk_text_never_stored(self):
        pat = fake_pat()
        note = note_doc("token " + pat, "the body is clean enough")
        rem = C.Doc(doc_id="rem:abcd1234:7", source="reminder", title="Rotate " + pat, date="2026-10-01",
                    date_last=None, path="", content_hash="h", source_key="k",
                    chunks=[C.ChunkIn(0, "Reminder · list Home · open · created 2026-10-01\nRotate " + pat, "2026-10-01")],
                    extra={"list": "Home", "open": True, "due": None, "done": None, "store": "abcd1234"})
        file_extra = C.Doc(doc_id="file:Inbox/mail.eml", source="file", title="Inbox/mail.eml", date="2026-10-01",
                           date_last="2026-10-01", path="Inbox/mail.eml", content_hash="h", source_key="k",
                           chunks=[C.ChunkIn(0, "File: Inbox/mail.eml › Hello\nplain body text here", None)],
                           extra={"folder": "Inbox", "ext": "eml", "eml_subject": "your key " + pat})
        convo = C.Doc(doc_id="convo:22222222-2222-4759-893f-13945942549b", source="convo", title="Links",
                      date="2026-10-01", date_last="2026-10-01", path="-p/22222222-2222-4759-893f-13945942549b.jsonl",
                      content_hash="h", source_key="k", chunks=[C.ChunkIn(0, "Session: Links · 2026-10-01\nAlex: hi", None)],
                      extra={"project": "-p"},
                      links=[C.Link("https://example.com/x/%s/view" % pat, "pasted", None),
                             C.Link("https://example.com/fine", "cited", None)],
                      files=[C.FileRef("/Users/example/%s.md" % pat, "read", None), C.FileRef("Music/a.md", "edit", None)])
        in_path = C.Doc(doc_id="file:keys/%s.md" % pat, source="file", title="x", date=None, date_last=None,
                        path="keys/%s.md" % pat, content_hash="h", source_key="k",
                        chunks=[C.ChunkIn(0, "File: x\nclean", None)], extra={"ext": "md"})
        kept, stats = X.redact_docs([note, rem, file_extra, convo, in_path], self.staging)
        self.assertEqual(stats["refused_secret_path"], 1)
        self.assertEqual([d.doc_id for d in kept], [note.doc_id, rem.doc_id, file_extra.doc_id, convo.doc_id])
        with TempHome():
            db = C.open_index()
            for d in kept:
                store_doc(db, d)
            dump = json.dumps([list(r) for t in ("documents", "links", "session_files", "chunks", "doc_tags")
                               for r in db.execute("SELECT * FROM %s" % t)], ensure_ascii=False)
            self.assertNotIn(pat, dump)
            self.assertNotIn(pat[4:], dump)
            links = [r[0] for r in db.execute("SELECT url_norm FROM links ORDER BY url_norm")]
            self.assertIn("https://example.com/fine", links)
            red = [u for u in links if "[redacted" in u]
            self.assertEqual(len(red), 1)
            self.assertTrue(X.redact_url(red[0])[1], "a link the scan changed must read as credentialed (never fetched)")
            self.assertEqual(db.execute("SELECT title FROM documents WHERE doc_id=?", (note.doc_id,)).fetchone()[0],
                             "token [redacted: github-pat]")

    def test_withheld_chunk_is_the_generic_line(self):
        pat = fake_pat()
        d = note_doc("Bank " + pat, "line two")
        real = X._run_scanner
        calls = []

        def unplaceable(work, src, *canary):
            found = real(work, src, *canary)
            if not calls:
                found[0] = list(found.get(0, [])) + [{"rule": "fake", "sl": 99, "sc": 1, "el": 99, "ec": 2}]
            calls.append(src)
            return found
        with mock.patch.object(X, "_run_scanner", unplaceable):
            kept, stats = X.redact_docs([d], self.staging)
        t = kept[0].chunks[0].text
        self.assertEqual(t, "Note · %s [chunk withheld: secret scan]" % d.doc_id)
        self.assertNotIn("Note: ", t)
        self.assertEqual(stats["chunks_withheld"], 1)
        self.assertEqual(kept[0].title, "Bank [redacted: github-pat]")

    def test_second_pass_withholds_what_is_left(self):
        pat = fake_pat()
        d = note_doc("Clean title", "my token " + pat)
        real = X._run_scanner
        calls = []

        def leaky(work, src, *canary):
            found = real(work, src, *canary)
            calls.append(src)
            if len(calls) == 2:                          # the check pass still "sees" a secret in every file
                return {int(f.split(".")[0]): [{"rule": "github-pat", "sl": 1, "sc": 1, "el": 1, "ec": 3}]
                        for f in os.listdir(src)}
            return found
        with mock.patch.object(X, "_run_scanner", leaky):
            kept, stats = X.redact_docs([d], self.staging)
        self.assertEqual(len(calls), 2)
        self.assertEqual(kept[0].chunks[0].text, X.withheld_line(d))
        self.assertEqual(stats["chunks_withheld"], 1)

    def test_meta_span_crossing_lines_withholds_meta(self):
        pat = fake_pat()
        d = note_doc("t " + pat, "body")
        meta = X.meta_item(d)
        lines = meta.split("\n")
        merged = "\n".join([lines[0], "[redacted: x]"] + lines[3:])     # title and folder lines swallowed
        nd, withheld = X._apply_meta(d, merged)
        self.assertTrue(withheld)
        self.assertEqual(nd.title, "Note ABCDEF12")
        self.assertEqual(nd.extra, {})
        self.assertIsNone(X.apply_meta(d, "[redacted: x]\n" + "\n".join(lines[2:]), 1))   # path line touched
        self.assertIsNone(X.apply_meta(d, None, 1))

    def test_order_number_stays_card_is_redacted(self):
        n = luhn_number("4", 16)
        row = "Purchase: Shop A · 2026-08-14 · Records/x.csv\norder_number: %s\nline_no: 1\npayment: Visa card\n" % n
        out, k = X.redact_cards(row, exempt=("order_number", "line_no"))
        self.assertEqual((out, k), (row, 0))
        out, k = X.redact_cards("note: paid card %s" % n, exempt=("order_number", "line_no"))
        self.assertEqual(k, 1)
        self.assertNotIn(n, out)
        self.assertEqual(X.redact_cards("order %s on Shop A" % n)[1], 0)                      # no card word
        self.assertEqual(X.redact_cards("my visa %s" % n[:15])[1], 0)                         # 15 digits, not Amex
        amex = luhn_number("37", 15)
        self.assertEqual(X.redact_cards("Amex %s" % amex)[1], 1)
        long_run = n + "123"
        self.assertEqual(X.redact_cards("card %s" % long_run)[1], 0)                          # a 19-digit id
        self.assertEqual(X.redact_cards("kreditkarte %s" % "-".join(n[i:i + 4] for i in range(0, 16, 4)))[1], 1)
        self.assertEqual(X.redact_cards("\u0e1a\u0e31\u0e15\u0e23 %s" % n)[1], 1)
        bad = n[:-1] + str((int(n[-1]) + 1) % 10)
        self.assertEqual(X.redact_cards("visa %s" % bad)[1], 0)                               # fails Luhn

    @_owner.needs_owner
    def test_purchase_row_through_redact_docs(self):
        """redact_docs reads a document's metadata through its reader's spec, so a purchase row needs the owner's
        purchase reader (a plug-in since the split)."""
        n = luhn_number("4", 16)
        d = C.Doc(doc_id="row:Records/shop-order-items.csv#%s-1" % n, source="purchase", title="Shop A · churn",
                  date="2026-08-14", date_last=None, path="Records/shop-order-items.csv", content_hash="h",
                  source_key="k", chunks=[C.ChunkIn(0, "Purchase: Shop A · 2026-08-14 · Records/shop-order-items.csv\n"
                                                       "order_number: %s\nline_no: 1\npayment: Visa card\n" % n, None)],
                  extra={"store": "Shop A", "file": "Records/shop-order-items.csv", "row_key": "%s-1" % n})
        kept, _ = X.redact_docs([d], self.staging)
        self.assertIn("order_number: %s" % n, kept[0].chunks[0].text)

    def test_gitleaks_missing_or_broken_fails_closed(self):
        d = note_doc("x", "y")
        with mock.patch.object(X, "SCANNER", X.scanner.Scanner(X.SCANNER.name, "/nonexistent/scanner")):
            with self.assertRaises(X.SecretScanError):
                X.redact_docs([d], self.staging)
        fake = self.staging / "fake-gitleaks"
        for script in ("#!/bin/bash\nwhile [ $# -gt 0 ]; do [ \"$1\" = --report-path ] && echo 'not json' > \"$2\"; shift; done\nexit 0\n",
                       "#!/bin/bash\nexit 1\n",
                       "#!/bin/bash\nexit 0\n"):
            fake.write_text(script)
            fake.chmod(0o700)
            with mock.patch.object(X, "SCANNER", X.scanner.Scanner("gitleaks", str(fake))):
                with self.assertRaises(X.SecretScanError):
                    X.scan_and_redact([("a", "text")], self.staging)
        fake.unlink()

    LIKE_A_BINARY = {"tar": "x" * 257 + "ustar filler words\nmy token is %s ok\n",
                     "dicom": "y" * 128 + "DICM filler words\nmy token is %s ok\n"}

    @unittest.skipUnless(_scanners.have(_scanners.BETTERLEAKS), "Betterleaks isn't installed")
    def test_betterleaks_reads_a_text_that_looks_like_a_binary_file(self):
        pat = fake_pat()
        with _scanners.use(_scanners.BETTERLEAKS):
            out = X.scan_and_redact([(k, t % pat) for k, t in self.LIKE_A_BINARY.items()], self.staging)
        for k, t in self.LIKE_A_BINARY.items():
            self.assertEqual(out[k], (t % "[redacted: github-pat]", 1, ["github-pat"]))

    @unittest.skipUnless(_scanners.have(_scanners.GITLEAKS), "gitleaks isn't installed")
    @_scanners.use(_scanners.GITLEAKS)
    def test_a_file_gitleaks_skips_is_never_stored(self):
        """gitleaks 8.30.1 skips, silently, a file whose bytes look like a binary type ("ustar" at byte 257,
        "DICM" at 128). The per-scan canary shows it: the item comes back None, so the chunk is withheld and
        a document whose meta item was skipped is refused."""
        pat = fake_pat()
        tar, dicom = (self.LIKE_A_BINARY[k] % pat for k in ("tar", "dicom"))
        out = X.scan_and_redact([("tar", tar), ("dicom", dicom), ("plain", "my token is %s ok\n" % pat)],
                                self.staging)
        for k in ("tar", "dicom"):
            self.assertEqual(out[k][0], None, k)
            self.assertIn(X.UNSCANNED, out[k][2], k)
        self.assertEqual(out["plain"], ("my token is [redacted: github-pat] ok\n", 1, ["github-pat"]))
        head = len(("Note: Clean title · Notes · 2026-10-01\n").encode("utf-8"))   # note_doc's chunk header
        d = note_doc("Clean title", "x" * (257 - head) + "ustar filler words\nmy token is %s ok\n" % pat)
        self.assertEqual(d.chunks[0].text.encode("utf-8")[257:262], b"ustar")
        kept, stats = X.redact_docs([d], self.staging)
        self.assertEqual(kept[0].chunks[0].text, X.withheld_line(d))
        self.assertEqual((stats["chunks_withheld"], stats["redactions." + X.UNSCANNED]), (1, 1))
        m = C.Doc(doc_id="convo:33333333-2222-43de-8bfa-aa0514d4157d", source="convo", title="z" * 251,
                  date="2026-10-01", date_last="2026-10-01", path="-p/33333333-2222-43de-8bfa-aa0514d4157d.jsonl",
                  content_hash="h", source_key="k", chunks=[C.ChunkIn(0, "Session: x · 2026-10-01\nAlex: hi", None)],
                  extra={"project": "-p"})
        meta = X.meta_item(m)
        cut = 257 - len(meta.encode("utf-8").split(b"title: ")[0]) - len("title: ")
        m.title = "z" * cut + "ustar " + pat                     # the meta item now carries "ustar" at byte 257
        self.assertEqual(X.meta_item(m).encode("utf-8")[257:262], b"ustar")
        kept, stats = X.redact_docs([m], self.staging)
        self.assertEqual((kept, stats["refused_secret_path"]), ([], 1))

    def test_the_canary_lines_are_the_scans_own(self):
        n = 3                                                     # "a\nb\nc": the canary sits on line 5
        fs = [{"rule": X.CANARY_RULE, "sl": 5, "sc": 1, "el": 5, "ec": 40},
              {"rule": "generic-api-key", "sl": 4, "sc": 1, "el": 5, "ec": 9},        # starts in the added lines
              {"rule": "ls-private-key-begin", "sl": 2, "sc": 3, "el": 4, "ec": 2},    # runs into them
              {"rule": "github-pat", "sl": 1, "sc": 1, "el": 1, "ec": 1}]
        own, seen = X._own_findings("a\nb\nc", fs)
        self.assertTrue(seen)
        self.assertEqual([f["rule"] for f in own], ["ls-private-key-begin", "github-pat"])
        self.assertEqual((own[0]["el"], own[0].get("clip")), (n, True))
        self.assertEqual(X._apply("a\nbcd\ne", [own[0]]), ("a\nb[redacted: ls-private-key-begin]", 1))
        self.assertFalse(X._own_findings("a\nb\nc", [dict(fs[0], sl=4)])[1])           # canary on the wrong line
        upper = string.ascii_uppercase + string.digits
        pem = [rnd(64, B64) for _ in range(3)]
        texts = {"empty": "", "pem-end": pem_marker("BEGIN", "OPENSSH") + "\n" + "\n".join(pem),
                 "key-at-end": "the api key =", "clean": "nothing here %s" % rnd(8, upper)}
        out = X.scan_and_redact(list(texts.items()), self.staging)
        self.assertEqual(out["empty"], ("", 0, []))
        self.assertEqual(out["key-at-end"], (texts["key-at-end"], 0, []))
        self.assertEqual(out["clean"], (texts["clean"], 0, []))
        self.assertIsNotNone(out["pem-end"][0])
        self.assertFalse(any(p in out["pem-end"][0] for p in pem), out["pem-end"])

    def test_gitleaks_allow_comment_does_not_silence(self):
        pat = fake_pat()
        out = X.scan_and_redact([("a", "x = '%s'  # gitleaks:allow\n" % pat)], self.staging)
        self.assertNotIn(pat, out["a"][0])

    def test_extra_rules_fire_and_stay_quiet(self):
        upper = string.ascii_uppercase + string.digits
        pem = [rnd(64, B64) for _ in range(6)]
        pos = {
            "pem-trunc": pem_marker("BEGIN", "OPENSSH") + "\n" + "\n".join(pem[:3]) + "\n",
            "pem-tail": "\n".join(pem[3:]) + "\n" + pem_marker("END", "OPENSSH") + "\nafter.\n",
            "pem-mid": "head\n" + "\n".join(pem) + "\nend\n",
            "pem-json": '{"k": "' + pem_marker("BEGIN") + '\\n' + "\\n".join(pem[:2]) + '\\n"}',
            "otp": "otpauth://hotp/X?secret=%s&counter=1" % rnd(32, string.ascii_uppercase + "234567"),
            "s3": "https://s3.amazonaws.com/b/k?X-Amz-Signature=%s ok" % secrets.token_hex(32),
            "apppw": "my Google app password is %s" % " ".join(rnd(4, string.ascii_lowercase) for _ in range(4)),
            "1p": "Secret Key A3-%s-%s-%s-%s-%s-%s" % (rnd(6, upper), rnd(6, upper), rnd(5, upper), rnd(5, upper),
                                                       rnd(5, upper), rnd(5, upper)),
        }
        neg = {
            "hex": "\n".join(secrets.token_hex(32) for _ in range(6)) + "\n",
            "prose": "this will make sure that we go there next week\n",
            "redacted-url": "link https://example.com/cb?token=[redacted]&x=1 ok\n",
            "markers": "api_key = [redacted: generic-api-key]\npassword: [redacted: ls-url-credential]\n",
            "plain": "Session: Choosing a churn · 2026-08-10\nAlex: the 4 kg one fits the pantry\n",
        }
        out = X.scan_and_redact(list(pos.items()) + list(neg.items()), self.staging)
        for k in pos:
            self.assertGreater(out[k][1], 0, (k, out[k]))
            self.assertIn("[redacted: ", out[k][0], k)
        for k in neg:
            self.assertEqual(out[k], (neg[k], 0, []), k)
        self.assertNotIn(pem[1], out["pem-trunc"][0])
        self.assertNotIn(pem[4], out["pem-tail"][0])
        self.assertTrue(out["pem-tail"][0].endswith("after.\n"))
        self.assertNotIn(pem[3], out["pem-mid"][0])

    def test_rules_render(self):
        toml = R.render_toml()
        self.assertTrue(toml.startswith("[extend]\nuseDefault = true\n"))
        for r in R.RULES:
            self.assertIn("id = '''%s'''" % r["id"], toml)
        with mock.patch.object(R, "RULES", R.RULES + [dict(id="bad", description="x", regex="a(?=b)", keywords=[])]):
            with self.assertRaises(ValueError):
                R.render_toml()

    def test_redact_url(self):
        cases = {
            "https://x.com/a?token=abc&b=1": ("https://x.com/a?token=[redacted]&b=1", True),
            "https://x.com/a?b=1": ("https://x.com/a?b=1", False),
            "https://u:p@x.com/": ("https://redacted@x.com/", True),
            "https://x.com/cb#access_token=abc&type=bearer": ("https://x.com/cb#access_token=[redacted]&type=bearer", True),
            "https://s3.aws.com/k?X-Amz-Credential=a&X-Amz-Date=b": ("https://s3.aws.com/k?X-Amz-Credential=[redacted]&X-Amz-Date=[redacted]", True),
            "https://x.com/?client_secret=s&api_key=k&sig=z&code=c": ("https://x.com/?client_secret=[redacted]&api_key=[redacted]&sig=[redacted]&code=[redacted]", True),
            "https://x.com/?author=alex": ("https://x.com/?author=alex", False),
            # session ids: a booking link's bookingSessionID
            "https://b.app/book?bookingSessionID=a8F3kQ9z&slot=5": ("https://b.app/book?bookingSessionID=[redacted]&slot=5", True),
            "https://x.com/item;jsessionid=8F3KQ9ZL?x=1": ("https://x.com/item;jsessionid=[redacted]?x=1", True),
            "https://x.com/v.php?PHPSESSID=8f3kq9zl&t=2": ("https://x.com/v.php?PHPSESSID=[redacted]&t=2", True),
            "https://x.com/v.php?sid=8f3kq9zl": ("https://x.com/v.php?sid=[redacted]", True),
            "https://www.dropbox.com/scl/fi/a/f.pdf?rlkey=8f3kq9zl&dl=0": ("https://www.dropbox.com/scl/fi/a/f.pdf?rlkey=[redacted]&dl=0", True),
            "https://x.com/a;b=1/c?assessment=final": ("https://x.com/a;b=1/c?assessment=final", False),
        }
        for url, want in cases.items():
            self.assertEqual(X.redact_url(url), want, url)
            self.assertEqual(X.redact_url(want[0]), (want[0], want[1]), "idempotent: " + url)
        sess = rnd(24)
        text = "seen at https://b.app/book?bookingSessionID=%s&slot=5 and https://x.com/i;jsessionid=%s ok" % (sess, sess)
        out = X.scan_and_redact([("a", text)], self.staging)["a"]
        self.assertNotIn(sess, out[0])
        self.assertEqual(out[2], ["ls-url-credential", "ls-url-credential"])

    def test_scan_handles_nul_surrogates_and_empty(self):
        pat = fake_pat()
        out = X.scan_and_redact([("a", "x\x00y " + pat), ("b", "bad \udc80 text"), ("c", "")], self.staging)
        self.assertEqual(out["a"][0], "x y [redacted: github-pat]")
        self.assertEqual(out["b"][0], "bad ? text")
        self.assertEqual(out["c"], ("", 0, []))
        self.assertEqual(X.scan_and_redact([], self.staging), {})
        with self.assertRaises(ValueError):
            X.scan_and_redact([("a", "1"), ("a", "2")], self.staging)

    def test_extra_keys_enforced(self):
        d = note_doc("x", "y")
        d.extra["surprise"] = "z"
        with self.assertRaises(ValueError):
            X.meta_item(d)

# ====================================================================== dataless and unlisted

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
    def test_evicted_files_and_folders(self):
        t = mkdtemp()
        try:
            for rel in ("a/plain.md", "a/dataless.md", "a/deadlock.md", "evicted-dir/x.md", "deadlock-dir/y.md",
                        "denied-dir/z.md", "ok-dir/w.md"):
                os.makedirs(os.path.dirname(os.path.join(t, rel)), exist_ok=True)
                Path(t, rel).write_text("text of " + rel)
            dl_file, dl_dir = os.path.join(t, "a/dataless.md"), os.path.join(t, "evicted-dir")
            real_scandir, real_os_open, real_lstat = os.scandir, os.open, os.lstat

            def scandir(p="."):
                p = os.fsdecode(p)
                if p == os.path.join(t, "deadlock-dir"):
                    raise OSError(errno.EDEADLK, "Resource deadlock avoided", p)
                if p == os.path.join(t, "denied-dir"):
                    raise PermissionError(errno.EPERM, "Operation not permitted", p)
                with real_scandir(p) as it:
                    return Listing([Entry(e, e.path in (dl_file, dl_dir)) for e in it])

            def os_open(p, *a, **k):
                if os.fsdecode(p) == os.path.join(t, "a/deadlock.md"):
                    raise OSError(errno.EDEADLK, "Resource deadlock avoided", p)
                return real_os_open(p, *a, **k)

            def lstat(p, *a, **k):
                st = real_lstat(p, *a, **k)
                return FakeStat(st, st.st_flags | C.SF_DATALESS) if os.fsdecode(p) == dl_file else st

            ctx = C.ScanCtx(full=False, known={}, stats=collections.Counter(), staging=Path(t))
            read, evicted = [], 0
            t0 = time.time()
            with TempHome(), mock.patch.object(C, "ROOTS", {"file": [Path(t)]}), \
                    mock.patch.object(os, "scandir", scandir), mock.patch.object(os, "open", os_open), \
                    mock.patch.object(os, "lstat", lstat):
                for p, st in G.walk(t, ctx):                  # what a reader does with each file
                    rel = C.nfc(os.path.relpath(p, t))
                    if C.is_dataless(st):
                        evicted += 1
                        continue
                    try:
                        G.safe_read_bytes(p)
                        read.append(rel)
                    except G.Evicted:
                        evicted += 1
                with self.assertRaises(G.Evicted):
                    G.safe_read_bytes(dl_file)                # a direct read of a dataless file
                logged = [json.loads(l) for f in sorted(os.listdir(str(C.P.logs)))
                          for l in (C.P.logs / f).read_text().splitlines()]
            self.assertLess(time.time() - t0, 10)
            self.assertEqual(evicted, 2)
            self.assertEqual(sorted(read), ["a/plain.md", "ok-dir/w.md"])
            self.assertEqual(ctx.evicted_dirs, {"evicted-dir", "deadlock-dir"})
            self.assertEqual(ctx.unlisted, {"denied-dir"})
            self.assertEqual((ctx.stats["evicted_dirs"], ctx.stats["unlisted_dirs"]), (2, 1))
            self.assertTrue(any(e["kind"] == "unlisted" and e["path"] == "denied-dir" for e in logged), logged)
        finally:
            shutil.rmtree(t)

    def test_root_listing_denied(self):
        t = mkdtemp()
        try:
            def scandir(p="."):
                raise PermissionError(errno.EPERM, "Operation not permitted", p)
            ctx = C.ScanCtx(full=False, known={}, stats=collections.Counter(), staging=Path(t))
            with TempHome():
                with mock.patch.object(os, "scandir", scandir):
                    self.assertEqual(list(G.walk(t, ctx)), [])
                logged = [json.loads(l) for f in C.P.logs.glob("events-*.jsonl") for l in f.read_text().splitlines()]
            self.assertEqual(ctx.unlisted, {""})
            self.assertEqual(ctx.stats["unlisted_dirs"], 1)
            self.assertEqual([(e["kind"], e["path"], e["errno"]) for e in logged], [("unlisted", "", errno.EPERM)])
        finally:
            shutil.rmtree(t)

    def test_walk_options(self):
        t = mkdtemp()
        try:
            for rel in ("p1/a.jsonl", "p1/sub/b.jsonl", "skipme/c.jsonl", ".hidden/d.jsonl", "p1/.e.jsonl", "p1/f.txt"):
                os.makedirs(os.path.dirname(os.path.join(t, rel)), exist_ok=True)
                Path(t, rel).write_text("x")
            ctx = C.ScanCtx(full=False, known={}, stats=collections.Counter(), staging=Path(t))
            got = [os.path.relpath(p, t) for p, _ in G.walk(t, ctx, skip_dirs={"skipme"}, max_depth=2,
                                                            want=lambda n: n.endswith(".jsonl"))]
            self.assertEqual(got, ["p1/a.jsonl"])
            got = sorted(os.path.relpath(p, t) for p, _ in G.walk(t, ctx, hidden=True))
            self.assertEqual(got, [".hidden/d.jsonl", "p1/.e.jsonl", "p1/a.jsonl", "p1/f.txt", "p1/sub/b.jsonl",
                                   "skipme/c.jsonl"])
        finally:
            shutil.rmtree(t)

# ====================================================================== grouping and results

class TestGrouping(unittest.TestCase):
    def test_identical_files_fold_reminders_and_notes_do_not(self):
        with TempHome():
            db = C.open_index()
            a = add_doc(db, "file:_archive/old/plan.md", "file", "_archive/old/plan.md", "same",
                        ["File: _archive/old/plan.md\nthe plan body"], date_last="2026-10-20")
            b = add_doc(db, "file:Garden 🌱/plan.md", "file", "Garden 🌱/plan.md", "same",
                        ["File: Garden 🌱/plan.md\nthe plan body"], date_last="2026-09-01")
            c = add_doc(db, "file:Garden 🌱/deep/er/plan.md", "file", "Garden 🌱/deep/er/plan.md", "same",
                        ["File: x\nthe plan body"], date_last="2026-09-01")
            r1 = add_doc(db, "rem:abcd1234:1", "reminder", "", "rsame", ["Reminder · list Home · open · created 2026-10-01\nClean filter"],
                         extra={"list": "Home", "open": True, "due": None, "done": None, "store": "abcd1234"})
            r2 = add_doc(db, "rem:abcd1234:2", "reminder", "", "rsame", ["Reminder · list Home · done · created 2026-09-01\nClean filter"],
                         extra={"list": "Home", "open": False, "due": None, "done": "2026-09-02", "store": "abcd1234"})
            n1 = add_doc(db, "note:N1", "note", "", "nsame", ["Note: Same · Notes · 2026-10-01\nsame text"], extra={"folder": "Notes"})
            n2 = add_doc(db, "note:N2", "note", "", "nsame", ["Note: Same · Notes · 2026-10-02\nsame text"], extra={"folder": "Notes"})
            db.commit()
            ranked = [a[0], r1[0], b[0], n1[0], r2[0], n2[0], c[0], 99999]
            scores = {cid: 1.0 - i / 10 for i, cid in enumerate(ranked)}
            groups = C.fold_and_group(db, ranked, scores, k=10)
            self.assertEqual([g["rep"] for g in groups],
                             ["file:Garden 🌱/plan.md", "rem:abcd1234:1", "note:N1", "rem:abcd1234:2", "note:N2"])
            self.assertEqual(groups[0]["docs"], ["file:Garden 🌱/plan.md", "file:Garden 🌱/deep/er/plan.md",
                                                 "file:_archive/old/plan.md"])
            self.assertEqual(groups[0]["best_chunk"], a[0])
            self.assertAlmostEqual(groups[0]["score"], 1.0)
            self.assertEqual(len(C.fold_and_group(db, ranked, scores, k=2)), 2)
            res = C.result_for(db, groups[0], 1)
            self.assertEqual(res["locations"], ["Garden 🌱/plan.md", "Garden 🌱/deep/er/plan.md", "_archive/old/plan.md"])
            self.assertEqual(res["snippet"], "the plan body")
            self.assertEqual((res["rank"], res["source"], res["score_vec"], res["score_rr"]), (1, "file", 1.0, None))
            rr = C.result_for(db, groups[3], 4)
            self.assertEqual(rr["reminder"], {"list": "Home", "open": False, "due": None, "done": "2026-09-02"})

    def test_result_for_every_source(self):
        """Every source's result object; the purchase row's only with the owner's reader (a plug-in since the
        split): without it a purchase document is still a result, with no row object."""
        with TempHome():
            db = C.open_index()
            sid = "796cce8f-02fb-4bd4-8fb2-0f9929386ddd"
            c = add_doc(db, "convo:" + sid, "convo", "-proj/%s.jsonl" % sid, "h1",
                        ["Session: Churn · 2026-08-10\nAlex: the 4 kg one fits\nClaude: yes it does"],
                        extra={"project": "-proj", "cwd": "/x", "title_source": "aiTitle"}, title="Churn")
            p = add_doc(db, "page:https://example.com/r", "page", "https://example.com/r", "h2",
                        ["Page: Review · https://example.com/r › Intro\nglass jar churns are quiet"],
                        extra={"url": "https://example.com/r", "snapshot": "example.com-r-1a2b3c4d.md",
                               "fetched_at": "2026-08-10", "origin": "live"},
                        tags=[("session", sid), ("session", "aaaa")])
            r = add_doc(db, "row:Records/l.csv#1-1", "purchase", "Records/l.csv", "h3", ["Purchase: Shop A · 2026-08-14 · Records/l.csv\nitem: churn"],
                        extra={"store": "Shop A", "file": "Records/l.csv", "row_key": "1-1", "order_status": "delivered"})
            n = add_doc(db, "note:N", "note", "", "h4", ["Note: N · Ideas · 2026-01-01\nidea"], extra={"folder": "Ideas"})
            w = add_doc(db, "note:W", "note", "", "h5", ["Note · note:W [chunk withheld: secret scan]"], extra={})
            db.commit()
            g = lambda ids, s=0.5: C.fold_and_group(db, ids, {ids[0]: s}, 1)[0]
            rc = C.result_for(db, dict(g(c), score_rr=4.2), 2)
            self.assertEqual(rc["session"], {"id": sid, "short": sid[:8], "project": "-proj"})
            self.assertEqual(rc["snippet"], "Alex: the 4 kg one fits Claude: yes it does")
            self.assertEqual(rc["score_rr"], 4.2)
            self.assertEqual(C.result_for(db, g(c), 1, snippet_from="4 KG")["snippet"], "Alex: the 4 kg one fits")
            rp = C.result_for(db, g(p), 1)
            self.assertEqual(rp["page"]["sessions"], sorted([sid, "aaaa"]))
            self.assertEqual(rp["page"]["snapshot"], "example.com-r-1a2b3c4d.md")
            if _owner.HAVE:
                self.assertEqual(C.result_for(db, g(r), 1)["row"], {"file": "Records/l.csv", "key": "1-1", "store": "Shop A"})
            else:
                self.assertNotIn("row", C.result_for(db, g(r), 1))
                self.assertEqual(C.result_for(db, g(r), 1)["source"], "purchase")
            self.assertEqual(C.result_for(db, g(n), 1)["note"], {"folder": "Ideas"})
            self.assertEqual(C.result_for(db, g(w), 1)["snippet"], "Note · note:W [chunk withheld: secret scan]")
            keys = set(C.result_for(db, g(n), 1))
            self.assertEqual(keys, {"rank", "doc_id", "source", "title", "date", "path", "locations", "snippet",
                                    "chunk_seq", "chunk_date", "score_vec", "score_rr", "state", "flags", "session",
                                    "page", "note", "reminder", "full_path", "where", "link", "folder_link", "mac_link",
                                    "mentions", "place", "inside"}
                             | ({"row"} if _owner.HAVE else set()))

# ====================================================================== the rest of common

def _bench_function(path, *names):
    """Exec just the named top-level definitions from a bench file (never its imports), to compare with ours."""
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src)
    ns = {"re": __import__("re"), "WINDOW": 3000, "OVERLAP": 300}
    for node in tree.body:
        targets = [node.name] if isinstance(node, (ast.FunctionDef, ast.ClassDef)) else \
            [t.id for t in getattr(node, "targets", []) if isinstance(t, ast.Name)]
        if set(targets) & set(names):
            exec(ast.get_source_segment(src, node), ns)
    return ns


class TestCommon(unittest.TestCase):
    @unittest.skipUnless(BENCH_DIR.is_dir(), "the benchmark isn't here")
    def test_text_helpers_match_the_bench(self):
        corpus = _bench_function(BENCH_DIR / "corpus.py", "windows", "file_chunks")
        bench = _bench_function(BENCH_DIR / "bench.py", "THAI", "thai_bigrams")
        texts = ["short", "x" * 3000, "y" * 3001, "".join(random.choice("ab \n") for _ in range(10000)),
                 "# Title\nintro text that is long enough to keep around\n## Two\n" + "z" * 4000 + "\n### 3\ntiny"]
        for t in texts:
            self.assertEqual(C.windows(t), corpus["windows"](t))
            want = [(c["text"].split("\n", 1)[0], c["text"].split("\n", 1)[1]) for c in corpus["file_chunks"]("R", t)]
            got = [("File: R" + (" › " + h if h else ""), piece) for h, body in C.heading_chunks(t) for piece in C.windows(body)]
            self.assertEqual(got, want)
        for s in ("\u0e23\u0e49\u0e32\u0e19\u0e02\u0e32\u0e22\u0e22\u0e32\u0e2d\u0e22\u0e39\u0e48\u0e15\u0e23\u0e07\u0e02\u0e49\u0e32\u0e21\u0e42\u0e23\u0e07\u0e1e\u0e22\u0e32\u0e1a\u0e32\u0e25", "mixed \u0e44\u0e17\u0e22 text", "\u0e01", ""):
            self.assertEqual(C.thai_bigrams(s), bench["thai_bigrams"](s))

    def test_schema_and_meta(self):
        with TempHome() as h:
            with self.assertRaises(FileNotFoundError):
                C.open_index(readonly=True)
            db = C.open_index()
            self.assertEqual(C.meta_get(db, "schema_version"), "2")
            self.assertEqual(C.bump(db, "index_gen"), 1)
            self.assertEqual(C.bump(db, "index_gen"), 2)
            db.commit()
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "wal")
            self.assertEqual(db.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertEqual(oct(os.stat(C.P.index_db).st_mode & 0o777), "0o600")
            with self.assertRaises(sqlite3.IntegrityError):
                add_doc(db, "x:1", "file", "", "h", [], state="gone")       # state keeps its CHECK
            add_doc(db, "x:2", "email", "", "h", [])          # version 2: no source CHECK (the registry is the check)
            db.execute("DELETE FROM documents WHERE doc_id='x:2'")
            ids = add_doc(db, "file:a.md", "file", "a.md", "h", ["File: a.md\nalpha beta"])
            db.commit()
            self.assertEqual(len(db.execute("SELECT rowid FROM fts WHERE fts MATCH 'alpha'").fetchall()), 1)
            db.execute("DELETE FROM chunks WHERE doc_id='file:a.md'")
            db.execute("DELETE FROM documents WHERE doc_id='file:a.md'")
            db.commit()
            self.assertEqual(db.execute("SELECT rowid FROM fts WHERE fts MATCH 'alpha'").fetchall(), [])
            db.close()
            ro = C.open_index(readonly=True)
            self.assertEqual(C.meta_get(ro, "index_gen"), "2")
            self.assertIsNotNone(ids)
            db2 = C.open_index()                          # reopening keeps the data and the version
            self.assertEqual(C.meta_get(db2, "index_gen"), "2")
        with mock.patch.object(C, "HOME", Path("/tmp/ls-a-does-not-exist")), \
                mock.patch.object(C.P, "index_db", Path("/tmp/ls-a-does-not-exist/index.db")):
            with self.assertRaises(FileNotFoundError):
                C.open_index()

    def test_time(self):
        self.assertEqual(C.zone_date("2026-10-22T20:12:33.123Z"),
                         in_zone("2026-10-22T20:12:33.123Z")[:10])          # the instant's day in the zone
        self.assertEqual(C.zone_date("2026-10-22"), "2026-10-22")
        self.assertIsNone(C.zone_date("garbage"))
        self.assertIsNone(C.zone_date(None))
        from datetime import datetime
        offset = datetime.now(zone()).isoformat()[-6:]                  # the index zone's offset now
        self.assertTrue(C.now_iso().endswith(offset))
        d = C.parse_deadline("17:55")
        self.assertEqual((d.hour, d.minute, d.utcoffset()), (17, 55, datetime.now(zone()).utcoffset()))
        with self.assertRaises(ValueError):
            C.parse_deadline("25:00")
        self.assertIsNone(C.parse_deadline(None))
        self.assertTrue(C.deadline_passed(C.parse_ts("2000-01-01T00:00:00Z")))
        self.assertFalse(C.deadline_passed(None))
        self.assertEqual((C.deadline_left(None), C.step_deadline(None)), (None, None))

    def test_a_deadline_across_midnight_and_a_changed_clock(self):
        """common.deadline_left: a step's minutes count on the monotonic clock, a person's HH:MM carries its date."""
        import datetime as dt
        wall, mono = [0.0], [5000.0]

        class Wall(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return dt.datetime.fromtimestamp(wall[0], tz)
        at = lambda day, h, m: dt.datetime(2026, 12, day, h, m, tzinfo=C.ZONE).timestamp()     # noqa: E731
        with mock.patch.object(C, "datetime", Wall), mock.patch.object(C.time, "time", lambda: wall[0]), \
                mock.patch.object(C.time, "monotonic", lambda: mono[0]):
            for start, later in (((22, 22, 50), (23, 0, 5)), ((22, 23, 59), (23, 0, 30)), ((22, 12, 0), (22, 11, 5))):
                with self.subTest(start=start):
                    wall[0], step = at(*start), C.step_deadline(20)
                    self.assertEqual(C.deadline_left(step), 1200)
                    wall[0] = at(*later)                                # the clock on the wall alone moves
                    self.assertEqual((C.deadline_left(step), C.deadline_passed(step)), (1200, False))
                    mono[0] += 1199
                    self.assertFalse(C.deadline_passed(step))
                    mono[0] += 1
                    self.assertTrue(C.deadline_passed(step))
            wall[0] = at(22, 22, 50)
            person = C.parse_deadline("23:10")
            self.assertEqual(C.deadline_left(person), 1200)
            self.assertEqual(C.deadline_left(person.replace(tzinfo=None)), 1200)
            wall[0] = at(23, 0, 5)                                      # passed, not 23 hours away
            self.assertEqual((C.deadline_left(person), C.deadline_passed(person)), (-3300, True))

    def test_urls(self):
        cases = {
            "<https://Example.COM:443/a/b?utm_source=x&q=1#frag>.": "https://example.com/a/b?q=1",
            "https://en.wikipedia.org/wiki/Foo_(bar)": "https://en.wikipedia.org/wiki/Foo_(bar)",
            "(see https://x.com/a)": None,
            "https://x.com/a)": "https://x.com/a",
            "[t](https://x.com/y).": "https://x.com/y",
            "**https://x.com/z**": "https://x.com/z",
            "http://x.com:80": "http://x.com/",
            "http://x.com:8080/p": "http://x.com:8080/p",
            "https://x.com/cb?token=abc&ok=1": "https://x.com/cb?token=[redacted]&ok=1",
            "ftp://x.com/": None, "mailto:a@b.c": None, "": None, "not a url": None,
        }
        for url, want in cases.items():
            self.assertEqual(C.normalize_url(url), want, url)
            if want:
                self.assertEqual(C.normalize_url(want), want, "idempotent: " + url)

    def test_workstations(self):
        t = mkdtemp()
        try:
            for rel in ("Music 🎵", "Garden 🌱", "Garden 🌱/Seeds 🌾", "Garden 🌱/Arts & Crafts 🎨",
                        "Studio 🎬/Scripts 📖", "Night Sky 🌙"):
                os.makedirs(os.path.join(t, rel), exist_ok=True)
                Path(t, rel, "CLAUDE.md").write_text("x")
            os.makedirs(os.path.join(t, "_loose"))
            with patch_first_root(Path(t)):
                ws = C.workstations(refresh=True)
                self.assertEqual(set(ws), {"Music 🎵", "Garden 🌱", "Garden 🌱/Seeds 🌾",
                                           "Garden 🌱/Arts & Crafts 🎨", "Studio 🎬/Scripts 📖",
                                           "Night Sky 🌙"})
                self.assertEqual(C.ws_tags_for("Garden 🌱/Seeds 🌾/x/y.md"),
                                 ["Garden 🌱", "Garden 🌱/Seeds 🌾"])
                self.assertEqual(C.ws_tags_for("_loose/x.md"), [])
                self.assertEqual(C.ws_resolve("music"), ["Music 🎵"])
                self.assertEqual(C.ws_resolve("SEEDS"), ["Garden 🌱/Seeds 🌾"])
                self.assertEqual(C.ws_resolve("garden"), ["Garden 🌱"])
                self.assertEqual(C.ws_resolve("garden/seed"), ["Garden 🌱/Seeds 🌾"])
                self.assertEqual(C.ws_resolve("arts & cr"), ["Garden 🌱/Arts & Crafts 🎨"])
                self.assertEqual(C.ws_resolve("scripts"), ["Studio 🎬/Scripts 📖"])
                with self.assertRaises(ValueError) as e:
                    C.ws_resolve("s")
                self.assertIn("Seeds", str(e.exception))
                with self.assertRaises(ValueError):
                    C.ws_resolve("nope")
                with self.assertRaises(ValueError):
                    C.ws_resolve("🌱")
        finally:
            C.workstations(refresh=True)
            shutil.rmtree(t)

    def test_scope_roundtrip(self):
        s = C.Scope(sources=["note"], ws=["Music 🎵"], since="2026-01-01", exclude_sessions=["x"])
        self.assertEqual(C.Scope.from_json(s.to_json()), s)
        self.assertEqual(C.Scope.from_json("{}"), C.Scope())
        # every installed source: the purchase rows only when a purchase reader plug-in is installed,
        # listed right after the files, as its spec says
        want = list(C.SOURCES)
        if _owner.HAVE:
            want.insert(want.index("file") + 1, "purchase")
        self.assertEqual(C.Scope().sources, want)

    def test_dataclass_shapes(self):
        ch = C.ChunkIn(0, "t", None)
        self.assertEqual((ch.ts, ch.redactions), (None, 0))
        d = C.Doc("file:a", "file", "a", None, None, "a", "h", "k", [ch])
        self.assertEqual((d.ws, d.sessions, d.extra, d.links, d.files, d.born), ([], [], {}, [], [], None))
        ctx = C.ScanCtx(True, {}, collections.Counter(), Path("/tmp"))
        self.assertEqual((ctx.limit, ctx.unlisted, ctx.evicted_dirs), (None, set(), set()))
        self.assertEqual(set(C.EXTRA_KEYS), set(C.SOURCES))
        self.assertEqual(set(C.SOURCE_LABELS), set(C.SOURCES))

    def test_gpu_dir_refused_without_fake_models(self):
        env = dict(os.environ, HAYFIND_GPU_DIR="/tmp/ls-a-gpu", HAYFIND_FAKE_MODELS="0")
        r = subprocess.run(["/usr/bin/python3", "-c", "from hayfind import common"], cwd=str(PKG.parent), env=env,
                           capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("HAYFIND_GPU_DIR is refused", r.stderr)
        env.pop("HAYFIND_GPU_DIR")
        r = subprocess.run(["/usr/bin/python3", "-c", "from hayfind import common as C; print(C.GPU.lock)"],
                           cwd=str(PKG.parent),
                           env=env, capture_output=True, text=True)
        lock_dir = (json.loads(Path(os.environ["HAYFIND_PROFILE"]).read_text()).get("gpu") or {}).get("lock_dir") \
            if os.environ.get("HAYFIND_PROFILE") else None                    # the profile's gpu.lock_dir, if any
        want = (os.path.join(os.path.expanduser(lock_dir), "gpu.lock") if lock_dir
                else os.path.join(os.environ["HAYFIND_HOME"], "run", "gpu.lock"))
        self.assertEqual(r.stdout.strip(), want)

    def test_battery(self):
        with mock.patch.dict(os.environ, {"HAYFIND_FAKE_BATTERY": "1"}), mock.patch.object(C, "FAKE_MODELS", True):
            self.assertTrue(C.on_battery())
            t0 = time.time()
            past = C.parse_ts("2000-01-01T00:00:00Z")
            self.assertFalse(C.wait_ac("test", deadline=past))
            self.assertLess(time.time() - t0, C.AC_POLL_S / 2)
        with mock.patch.dict(os.environ, {"HAYFIND_FAKE_BATTERY": "0"}), mock.patch.object(C, "FAKE_MODELS", True):
            self.assertFalse(C.on_battery())
            self.assertTrue(C.wait_ac("test"))
        t = mkdtemp()
        try:
            flag = Path(t, "batt")
            flag.write_text("1")
            with mock.patch.dict(os.environ, {"HAYFIND_FAKE_BATTERY": str(flag)}), \
                    mock.patch.object(C, "FAKE_MODELS", True), mock.patch.object(C, "AC_POLL_S", 0.05):
                self.assertTrue(C.on_battery())
                timer = threading.Timer(0.3, flag.write_text, ("0",))      # the charger comes back
                timer.start()
                t0 = time.time()
                self.assertTrue(C.wait_ac("test", deadline=C.parse_ts("2999-01-01")))
                self.assertGreater(time.time() - t0, 0.25)
                timer.join()
        finally:
            shutil.rmtree(t)
        with mock.patch.dict(os.environ, {"HAYFIND_FAKE_BATTERY": "1"}), mock.patch.object(C, "FAKE_MODELS", False), \
                mock.patch("subprocess.run", return_value=types.SimpleNamespace(stdout="Now drawing from 'AC Power'\n")):
            self.assertFalse(C.on_battery())                 # the override only works with fake models

    def test_log_event(self):
        with TempHome():
            C.log_event("probe", path="a/b", n=3)
            lines = [json.loads(l) for f in C.P.logs.glob("events-*.jsonl") for l in f.read_text().splitlines()]
            self.assertEqual([(e["kind"], e["path"], e["n"]) for e in lines], [("probe", "a/b", 3)])
            self.assertEqual(oct(next(C.P.logs.glob("events-*.jsonl")).stat().st_mode & 0o777), "0o600")
        with mock.patch.object(C, "HOME", Path("/tmp/ls-a-does-not-exist")):
            C.log_event("nothing")                            # never raises, never creates HOME
        self.assertFalse(os.path.exists("/tmp/ls-a-does-not-exist"))

    def test_downloads_off(self):
        # in a child: this process still has to read the package's and the bench's files
        r = subprocess.run(["/usr/bin/python3", "-c", "from hayfind import common as C; C.downloads_off(); print('off')"],
                           cwd=str(PKG.parent), capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, "off"), r.stderr)

    def test_stat_keys(self):
        self.assertIn("refused_secret_path", C.STAT_KEYS["collect"])
        self.assertEqual(set(C.STAT_KEYS), {"collect", "pages", "job"})


def tearDownModule():
    t = os.environ.get("HAYFIND_HOME", "")
    if _T and t.startswith(_T):                       # the tree temp_tree made (it also goes at exit)
        shutil.rmtree(_T, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
