"""denylist.py - what hayfind never lists, stats or opens, whatever the profile says (docs/contracts.md 4.5).

The core lists name the places every Mac keeps secrets in: credential stores (the keychains, SSH, cloud and
developer tool logins, shell history), browser profiles and their storage, password managers, and token
caches. Locked notes are the Notes reader's own refusal. guard.py applies the lists (refuse, refuse_deep);
this module only holds them.

A plug-in folder named in the profile's plugin_paths may add entries with a module-level literal

    DENYLIST_EXTRA = {"CREDENTIAL_PATHS": ["~/.my-secrets"], "CREDENTIAL_FILE_PARTS": ["private-key"]}

Extras only ever add to the deny lists (DENY_LISTS): a plug-in can't remove an entry, and can't widen the
lists that exempt a file (the document, picture, sound and code extensions) or allow something (Safari's
three items). The extras are read with `ast` from each plug-in file as text, never run, so a plug-in can't
change the guard by running code, and reading them imports nothing. Entries of the lists matched against a
lower-cased name (LOWER_CASE_LISTS) are lower-cased. A plug-in folder that can't be listed, a file that can't
be read or parsed, an extras value of the wrong shape, or an entry that could never match (a relative
CREDENTIAL_PATHS entry, a "/" in a name) raises DenyListError: with no guard there is no collector.

stdlib only; runs on /usr/bin/python3 3.9. Importing it does no I/O.
"""
from __future__ import annotations

import ast
import os
import unicodedata
from types import SimpleNamespace

# ------------------------------------------------------------------ the core lists

# Paths; anything at or below them is out ("~" is the home folder the guard expands it against).
CREDENTIAL_PATHS = [
    "~/Library/Keychains", "~/Library/Cookies", "~/Library/HTTPStorages", "~/Library/WebKit",
    "~/Library/Accounts", "~/Library/IdentityServices", "~/Library/com.apple.appleaccountd",
    "~/Library/AppleMediaServices", "~/Library/com.apple.AppleMediaServices",
    "~/Library/SafariSafeBrowsing", "~/Library/Containers/com.apple.Safari",
    "~/Library/Application Support/1Password", "~/Library/Application Support/Google/Chrome",
    "~/Library/Application Support/Google/Chrome Beta", "~/Library/Application Support/Google/Chrome Canary",
    "~/Library/Application Support/Chromium", "~/Library/Application Support/BraveSoftware",
    "~/Library/Application Support/Microsoft Edge", "~/Library/Application Support/Arc",
    "~/Library/Application Support/Firefox", "~/Library/Application Support/Vivaldi",
    "~/Library/Application Support/com.operasoftware.Opera", "~/Library/Application Support/Orion",
    "~/.ssh", "~/.gnupg", "~/.aws", "~/.kube", "~/.docker", "~/.password-store",
    "~/.config/rclone", "~/.config/gh", "~/.config/op",
    "~/.claude/.credentials.json", "~/.claude/shell-snapshots", "~/.claude/session-env",
    "~/.claude.json", "~/.claude.json.backup", "~/.zsh_history", "~/.zsh_sessions",
    "~/.netrc", "~/.npmrc", "~/.pypirc", "~/.git-credentials",
]
# A folder whose name contains one of these (case-insensitive) is a password manager's store.
CREDENTIAL_NAME_PARTS = ["1password", "agilebits", "bitwarden", "keepass", "lastpass", "dashlane",
                         "enpass", "com.apple.passwords", "keychain"]
# Browser storage: a folder with one of these names is a browser profile's store, wherever it sits (every
# Electron app carries one, and every sandboxed app keeps its cookies, website data and URL cache, whose
# stored requests can carry auth headers). Never descended into.
BROWSER_STORE_DIRS = {"Local Storage", "Session Storage", "IndexedDB", "Service Worker", "WebStorage",
                      "Partitions", "Shared Dictionary", "blob_storage", "databases", "File System",
                      "Local Extension Settings", "Sync Extension Settings", "Extension State",
                      "GCM Store", "Trust Tokens", "Cookies",
                      "HTTPStorages", "WebKit", "WebsiteData", "fsCachedData", "NSURLCache"}
# A folder holding one of these files IS a browser user-data folder or profile: excluded whole.
BROWSER_PROFILE_MARKERS = {"Local State", "profiles.ini", "Login Data", "key4.db", "logins.json"}
# Files never opened, wherever they sit (a lower-case match on the whole name or a part of it).
CREDENTIAL_FILES = {"cookies", "cookies-journal", "login data", "login data-journal", "login data for account",
                    "web data", "web data-journal", "key3.db", "key4.db", "logins.json", "cert9.db",
                    "signons.sqlite", "credentials.json", "auth.json", ".env", ".netrc",
                    "cache.db", "cache.db-wal", "cache.db-shm", "httpstorages.sqlite"}
CREDENTIAL_FILE_PARTS = ["cookie", "credential", "secret", "token.json", "tokens.json", ".keychain",
                         "storage_state", "id_rsa", "id_ed25519", ".pem", ".p12", ".binarycookies"]

# Safari's folder is a browser profile; only these three items in it may be opened.
SAFARI_DIR = "~/Library/Safari"
SAFARI_ALLOWED = {"Bookmarks.plist", "ReadingListArchives", "History.db"}

# A file with one of these extensions is a document, picture, sound or script: a credential-like word in its
# name ("Secrets of the Universe.pdf", "keychain-notes.sh") never excludes it.
DOC_EXT = {"pdf", "doc", "docx", "pages", "numbers", "key", "xls", "xlsx", "ppt", "pptx", "rtf", "rtfd",
           "txt", "md", "markdown", "html", "htm", "eml", "emlx", "textbundle", "epub", "odt", "ods",
           "csv", "tsv", "webarchive", "mbox", "vcf", "ics", "opml", "org", "tex", "mobi", "azw3"}
IMAGE_EXT = {"jpg", "jpeg", "png", "heic", "heif", "gif", "tif", "tiff", "webp", "bmp", "dng", "raw", "cr2",
             "nef", "arw", "jxl", "svg", "psd", "avif"}
AV_EXT = {"mov", "mp4", "m4v", "mkv", "avi", "m4a", "mp3", "wav", "aac", "flac", "aiff", "aif", "caf",
          "opus", "ogg", "qta", "webm"}
CODE_EXT = {"py", "pyc", "js", "mjs", "cjs", "ts", "tsx", "map", "go", "rs", "php", "rb", "java", "swift",
            "c", "h", "cc", "cpp", "m", "sh", "zsh", "lua", "kt", "cs", "css", "scss", "vue"}

# The twelve lists guard.py reads, and the ones a plug-in may add to.
NAMES = ("CREDENTIAL_PATHS", "CREDENTIAL_NAME_PARTS", "BROWSER_STORE_DIRS", "BROWSER_PROFILE_MARKERS",
         "CREDENTIAL_FILES", "CREDENTIAL_FILE_PARTS", "DOC_EXT", "IMAGE_EXT", "AV_EXT", "CODE_EXT",
         "SAFARI_DIR", "SAFARI_ALLOWED")
DENY_LISTS = ("CREDENTIAL_PATHS", "CREDENTIAL_NAME_PARTS", "BROWSER_STORE_DIRS", "BROWSER_PROFILE_MARKERS",
              "CREDENTIAL_FILES", "CREDENTIAL_FILE_PARTS")
EXTRA_NAME = "DENYLIST_EXTRA"


class DenyListError(ImportError):
    """The deny-list can't be put together: the guard refuses to run (an ImportError, as a missing list was)."""

# ------------------------------------------------------------------ core + plug-in extras


def _nfc(s):
    return unicodedata.normalize("NFC", s) if s else s


def _plugin_files(folder):
    """The plug-in files of one folder, as the registry loads them: *.py, sorted, without _* and test_*."""
    try:
        names = sorted(os.listdir(folder))
    except OSError as e:
        raise DenyListError("the plug-in folder %s can't be listed (%s): refusing to run without its deny-list "
                            "extras" % (folder, e.strerror or e))
    return [os.path.join(folder, n) for n in names if n.endswith(".py") and not n.startswith(("_", "test_"))
            and os.path.isfile(os.path.join(folder, n))]


def extras_in(path):
    """{list name: [entries]} from one plug-in file's DENYLIST_EXTRA literal ({} when it has none)."""
    try:
        with open(path, "rb") as f:
            tree = ast.parse(f.read(), filename=path)
    except (OSError, SyntaxError, ValueError) as e:
        raise DenyListError("the plug-in %s can't be read for deny-list extras: %s" % (path, e))
    found = None
    for node in tree.body:
        targets = node.targets if isinstance(node, ast.Assign) else \
            [node.target] if isinstance(node, (ast.AnnAssign, ast.AugAssign)) else []
        if any(isinstance(t, ast.Name) and t.id == EXTRA_NAME for t in targets):
            if found is not None or not isinstance(node, ast.Assign) or len(node.targets) != 1:
                raise DenyListError("%s: %s must be assigned once, as a plain literal" % (path, EXTRA_NAME))
            found = node.value
    if found is None:
        return {}
    try:
        value = ast.literal_eval(found)
    except ValueError:
        raise DenyListError("%s: %s must be a literal (a dict of lists of strings), not code" % (path, EXTRA_NAME))
    if not isinstance(value, dict):
        raise DenyListError("%s: %s must be a dict" % (path, EXTRA_NAME))
    out = {}
    for name, entries in value.items():
        if name not in DENY_LISTS:
            raise DenyListError("%s: %s may add only to %s, not %r" % (path, EXTRA_NAME, ", ".join(DENY_LISTS), name))
        if isinstance(entries, str) or not isinstance(entries, (list, tuple, set, frozenset)) \
                or not all(isinstance(e, str) and e.strip() for e in entries):
            raise DenyListError("%s: %s[%r] must be a list of non-empty strings" % (path, EXTRA_NAME, name))
        out[name] = sorted(_entry(path, name, _nfc(e)) for e in entries)
    return out


# The lists guard.refuse() matches against a lower-cased name: an entry is lower-cased the same way, so a
# plug-in's "VaultApp" refuses a "vaultapp" folder as the core's "keepass" does.
LOWER_CASE_LISTS = ("CREDENTIAL_NAME_PARTS", "CREDENTIAL_FILES", "CREDENTIAL_FILE_PARTS")


def _entry(path, name, e):
    """One extras entry as the guard matches it, or DenyListError for one that could never match: a
    CREDENTIAL_PATHS entry is absolute or starts with ~/ (a relative one names no place); the other lists
    match one folder or file name, so their entries hold no "/"."""
    if name == "CREDENTIAL_PATHS":
        if not (e == "~" or e.startswith(("~/", "/"))):
            raise DenyListError("%s: %s[%r] entry %r must start with / or ~/ (a relative path names no place)"
                                % (path, EXTRA_NAME, name, e))
        return e
    if "/" in e:
        raise DenyListError("%s: %s[%r] entry %r is matched against one name, so it can't hold a /"
                            % (path, EXTRA_NAME, name, e))
    return e.lower() if name in LOWER_CASE_LISTS else e


def load(plugin_paths=()):
    """The twelve lists: the core's copies, each deny list extended with the extras every plug-in folder in
    `plugin_paths` declares (folders in order, files sorted, each folder once). A namespace with one attribute
    per name in NAMES, of the core's type (list or set; SAFARI_DIR a string), plus `origins`: {list name:
    [plug-in file, ...]} for the lists a plug-in extended."""
    if isinstance(plugin_paths, (str, bytes, os.PathLike)):
        raise TypeError("plugin_paths must be a list of folders, not one %s" % type(plugin_paths).__name__)
    core = globals()
    lists = {n: (list(core[n]) if isinstance(core[n], list) else set(core[n]) if isinstance(core[n], set)
                 else core[n]) for n in NAMES}
    origins = {}
    seen = set()
    for raw in plugin_paths or ():
        folder = os.path.realpath(os.path.expanduser(_nfc(str(raw))))
        if folder in seen:
            continue
        seen.add(folder)
        for path in _plugin_files(folder):
            for name, entries in sorted(extras_in(path).items()):
                target = lists[name]
                for e in entries:
                    if isinstance(target, list):
                        if e not in target:
                            target.append(e)
                    else:
                        target.add(e)
                origins.setdefault(name, []).append(path)
    return SimpleNamespace(origins=origins, **lists)
