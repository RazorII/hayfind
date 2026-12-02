"""_folder_lookup_checks.py: a folder is judged as a folder and a skipped folder's name
matches in any letter case; test_s_folder_lookups (/usr/bin/python3) and test_v_folder_lookups (the venv) both run
them, each on its own interpreter.

What they hold the code to:
  * listing a folder to learn how the volume spells a name in it is not a decision to read that folder, and a
    folder is never judged by the file rules: under a parent whose name holds a credential file's word ('Secrets',
    'Trade secrets', 'Credentials') or is a credential file's name ('cookies'), and under a home folder whose
    account name holds such a word, a user's own folder named like a browser store in another letter case
    ('Databases', 'webkit', 'cookies', 'partitions') is walked, read, made again by rederive and accepted as a root,
    as before; a root that is such a parent is refused, as before; a store's own folder under such a parent, or a
    spelling that reaches one, is still refused;
  * an exclude.paths entry naming a folder whose name holds a credential file's word matches the folder in another
    letter case too, as any other folder's entry does.
Every document and path here is invented.

stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import atexit
import collections
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest import mock

from _harness import SWEEP_DIR, require_temp_home  # noqa: E402
if SWEEP_DIR.is_dir() and str(SWEEP_DIR) not in sys.path:
    sys.path.insert(1, str(SWEEP_DIR))

if not os.environ.get("HAYFIND_HOME"):
    _T = os.path.realpath(tempfile.mkdtemp(prefix="hf-fl-", dir="/tmp"))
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
require_temp_home("_folder_lookup_checks")
os.makedirs(os.environ["HAYFIND_HOME"], mode=0o700, exist_ok=True)

from hayfind import common as C            # noqa: E402
from hayfind import guard as G             # noqa: E402
from hayfind.readers import files as F     # noqa: E402

TEXT = "an invented line\n"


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


def write(base, rel, text=TEXT):
    p = os.path.join(base, rel)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as fh:
        fh.write(text)
    return p


def walk(root, **kw):
    ctx = C.ScanCtx(full=True, known={}, stats=collections.Counter(), staging=Path(root))
    with mock.patch.object(C, "log_event", lambda kind, **f: None):
        return sorted(os.path.relpath(p, root) for p, _ in G.walk(root, ctx, **kw))


class _Rederive(object):
    """F.rederive with `root` as the files root, in a `with`."""

    def __init__(self, test, root, skip=None):
        self.staging = mkdtemp("hf-fl-staging-")
        test.addCleanup(shutil.rmtree, self.staging, True)
        self.patches = [mock.patch.object(C, "FIRST_ROOT", Path(root)),
                        mock.patch.object(C, "ROOT_PATHS", (Path(root),)),
                        mock.patch.object(C, "ROOTS", dict(C.ROOTS, file=[Path(root)])),
                        mock.patch.object(C, "log_event", lambda kind, **f: None)]
        if skip is not None:
            self.patches.append(mock.patch.object(F, "SKIP_DIRS", skip))

    def __enter__(self):
        for p in self.patches:
            p.start()
        return self

    def __exit__(self, *exc):
        for p in reversed(self.patches):
            p.stop()
        return False

    def __call__(self, rel):
        return F.rederive("file:" + rel, self.staging)

# ====================================================================== a folder is judged as a folder

class FolderKindChecks(object):
    """A user's own folder named like a store in another letter case, under a parent named with a credential file's
    word, reads as it did before: the walk, safe_read_bytes, rederive and check_root all take it."""
    READ = ["Credentials/partitions/c.md", "Secrets/Databases/notes.md", "Trade secrets/webkit/a.md",
            "cookies/cookies/b.md"]
    CONTROLS = ["Secrets/plain/e.md", "cookies/f.md", "plain/Databases/d.md"]

    def tree(self):
        root = mkdtemp("hf-fl-kind-")
        self.addCleanup(shutil.rmtree, root, True)
        for rel in self.READ + self.CONTROLS:
            write(root, rel)
        return root

    def test_the_walk_reads_them(self):
        root = self.tree()
        self.assertEqual(walk(root), sorted(self.READ + self.CONTROLS))

    def test_safe_read_bytes_reads_them(self):
        root = self.tree()
        with mock.patch.object(C, "ROOTS", {"file": [Path(root)]}):
            for rel in self.READ + self.CONTROLS:
                with self.subTest(rel=rel):
                    self.assertEqual(G.safe_read_bytes(os.path.join(root, rel)), TEXT.encode())

    def test_rederive_makes_them_again(self):
        root = self.tree()
        with _Rederive(self, root) as rederive:
            for rel in self.READ + self.CONTROLS:
                with self.subTest(rel=rel):
                    self.assertIsNotNone(rederive(rel))

    def test_check_root_takes_them_and_still_refuses_such_a_parent(self):
        root = self.tree()
        for rel in ("Secrets/Databases", "Trade secrets/webkit", "Credentials/partitions", "plain/Databases",
                    "Secrets/plain"):
            with self.subTest(accepted=rel):
                G.check_root(os.path.join(root, rel))
        self.assertEqual(walk(os.path.join(root, "Secrets", "Databases")), ["notes.md"])
        self.assertEqual(walk(os.path.join(root, "Trade secrets", "webkit")), ["a.md"])
        # A root is judged by either reading, folder or file, as it always was: these names meet a file rule.
        for rel in ("Secrets", "Trade secrets", "Credentials", "cookies", "cookies/cookies"):
            with self.subTest(refused=rel):
                with self.assertRaises(G.Refused):
                    G.check_root(os.path.join(root, rel))

    def home(self):
        base = mkdtemp("hf-fl-users-")
        self.addCleanup(shutil.rmtree, base, True)
        h = os.path.join(base, "secretary")      # an account name holding a credential file's word
        for rel in ("Databases/notes.md", "webkit/a.md", "cookies/b.md", "docs/plain.md"):
            write(h, rel)
        return base, h

    def test_a_store_like_child_of_such_a_home_folder_reads_as_before(self):
        base, h = self.home()
        read = ["secretary/Databases/notes.md", "secretary/cookies/b.md", "secretary/docs/plain.md",
                "secretary/webkit/a.md"]
        with mock.patch.object(G, "HOME_DIR", h):
            self.assertEqual(walk(base), read)
            for rel in ("Databases", "webkit"):
                with self.subTest(root=rel):
                    G.check_root(os.path.join(h, rel))
            self.assertEqual(walk(os.path.join(h, "Databases")), ["notes.md"])
            with mock.patch.object(C, "ROOTS", {"file": [Path(base)]}):
                for rel in read:
                    with self.subTest(read=rel):
                        self.assertEqual(G.safe_read_bytes(os.path.join(base, rel)), TEXT.encode())
            with _Rederive(self, base) as rederive:
                for rel in read:
                    with self.subTest(rederive=rel):
                        self.assertIsNotNone(rederive(rel))


class StoreUnderSuchParentChecks(object):
    """Under the same parents, a browser store's own folder, and a spelling that reaches one, are still refused."""

    def tree(self):
        root = mkdtemp("hf-fl-store-")
        self.addCleanup(shutil.rmtree, root, True)
        if not case_insensitive(root):
            self.skipTest("the temp volume is case-sensitive")
        for rel in ("Secrets/App/WebKit/s.md", "Credentials/Partitions/p.md", "cookies/Cookies/c.md",
                    "Trade secrets/docs/plain.md"):
            write(root, rel)
        for name, target in (("to_store.md", "../../Secrets/App/webkit/s.md"),
                             ("to_parts.md", "../../Credentials/PARTITIONS/p.md")):
            os.symlink(target, os.path.join(root, "Trade secrets", "docs", name))
            self.assertTrue(os.path.exists(os.path.join(root, "Trade secrets", "docs", name)), name)
        return root

    REFUSED = ("Secrets/App/WebKit/s.md", "Credentials/Partitions/p.md", "cookies/Cookies/c.md",
               "Trade secrets/docs/to_store.md", "Trade secrets/docs/to_parts.md", "Secrets/App/webkit/s.md")

    def test_the_walk_safe_open_and_rederive_refuse_them(self):
        root = self.tree()
        self.assertEqual(walk(root), ["Trade secrets/docs/plain.md"])
        with mock.patch.object(C, "ROOTS", {"file": [Path(root)]}):
            for rel in self.REFUSED:
                with self.subTest(read=rel):
                    with self.assertRaises(G.Refused):
                        G.safe_read_bytes(os.path.join(root, rel))
        with _Rederive(self, root) as rederive:
            for rel in self.REFUSED:
                with self.subTest(rederive=rel):
                    self.assertIsNone(rederive(rel))
            self.assertIsNotNone(rederive("Trade secrets/docs/plain.md"))

    def test_check_root_refuses_them(self):
        root = self.tree()
        for rel in ("Secrets/App/WebKit", "Secrets/App/webkit", "Credentials/partitions", "cookies/COOKIES/later"):
            with self.subTest(refused=rel):
                with self.assertRaises(G.Refused):
                    G.check_root(os.path.join(root, rel))

# ====================================================================== an exclusion of such a folder

class ExclusionKindChecks(object):
    def test_an_entry_for_such_a_folder_matches_it_in_another_case(self):
        root = mkdtemp("hf-fl-excl-")
        self.addCleanup(shutil.rmtree, root, True)
        if not case_insensitive(root):
            self.skipTest("the temp volume is case-sensitive")
        write(root, "Secrets/x.md")
        write(root, "docs/plain.md")
        entry = os.path.join(root, "secrets")    # the folder 'Secrets', written in another letter case
        with mock.patch.dict(C.SETTINGS, {"exclude.paths": [entry], "exclude.marker_file": None}):
            self.assertEqual(walk(root), ["docs/plain.md"])
            self.assertTrue(G.excluded(os.path.join(root, "Secrets", "x.md")))
            self.assertFalse(G.excluded(os.path.join(root, "docs", "plain.md")))
