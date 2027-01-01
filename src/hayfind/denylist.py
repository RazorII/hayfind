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
CREDENTIAL_PATHS entry or one in a spelling of macOS's own, a "/" in a name) raises DenyListError: with no guard
there is no collector.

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
    # No logins: Apple Mail's own store and its other places, all of a person's live mail.
    "~/Library/Mail", "~/Library/Mail Downloads", "~/Library/Containers/com.apple.mail",
    "~/Library/Group Containers/group.com.apple.mail",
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
                         "storage_state", "id_rsa", "id_ed25519", "id_dsa", "id_ecdsa", ".pem", ".p12",
                         ".binarycookies"]
# Names that hold logins and keys wherever they sit, in any letter case and Unicode form: these whole names, and every
# name ending in one of these. The first two lists count for a folder, with all that is in it, and for a file; the other
# two for a file alone, since a folder of such a name (research.env, server.key as a Keynote package) is one like any
# other, with documents in it. They count before the document extensions below, so the file server.key is out though
# .key is Keynote's; any other .key file stays a document, and so does a name with a document's extension after one of
# these (server.key.pdf, notes.gpg.md). The core's own: a plug-in adds to the six deny lists, not to these.
SECRET_NAMES = {".ssh", ".aws", ".gnupg"}
SECRET_ENDINGS = (".opvault",)
SECRET_FILES = {"id_dsa", "id_ecdsa", "server.key", "private.key", "wallet.dat"}
SECRET_FILE_ENDINGS = (".kdbx", ".p8", ".pfx", ".ppk", ".jks", ".keystore", ".gpg", ".ovpn", ".mobileconfig", ".env")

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

# A table, a presentation, a Pages, Numbers or Keynote file or an archive called just this isn't opened, whatever is in
# it: only its name is kept (just_passwords; which files it's asked of: readers.files). One word or phrase each, which is
# "passwords", "logins", "secrets" or "credentials", one or many, in languages the check for password tables knows.
# The core's own. tables_guard has the Thai ones (FILE_NAMES, FILE_COPIES), which readers.files hands over.
JUST_PASSWORDS = {
    "en": "password, passwords, login, logins, login data, login details, secret, secrets, credential, credentials",
    "de": "Passwort, Passwörter, Passwoerter, Kennwort, Kennwörter, Kennwoerter, Zugangsdaten, Anmeldedaten, Logindaten, "
          "Login-Daten, Geheimnis, Geheimnisse",
    "hu": "jelszó, jelszavak, jelszavaim, belépési adatok, bejelentkezési adatok, hozzáférési adatok, bejelentkezés, "
          "bejelentkezések, titok, titkok",
    "es": "contraseña, contraseñas, clave, claves, datos de acceso, inicio de sesión, inicios de sesión, secreto, "
          "secretos, credencial, credenciales",
    "fr": "mot de passe, mots de passe, données de connexion, identifiant, identifiants, secret, secrets",
    "no": "passord, passordet, passordene, innlogging, innlogginger, hemmelighet, hemmeligheter",
}
# What doesn't count beside them, with numbers, dates and brackets.
COPY_WORDS = ("copy, copies, copy of, Kopie, Kopien, Kopie von, copia, copias, copia de, copie, copies, copie de, "
              "másolat, másolata, kopi, kopi av")

# The sixteen lists guard.py reads, and the ones a plug-in may add to.
NAMES = ("CREDENTIAL_PATHS", "CREDENTIAL_NAME_PARTS", "BROWSER_STORE_DIRS", "BROWSER_PROFILE_MARKERS",
         "CREDENTIAL_FILES", "CREDENTIAL_FILE_PARTS", "DOC_EXT", "IMAGE_EXT", "AV_EXT", "CODE_EXT",
         "SAFARI_DIR", "SAFARI_ALLOWED", "SECRET_NAMES", "SECRET_ENDINGS", "SECRET_FILES", "SECRET_FILE_ENDINGS")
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


# macOS's own spellings of a path: /.nofollow/Users/me and /.resolve/<number>/Users/me are /Users/me, and
# /.vol/<device>/<inode> is the folder with that inode. The system knows them at the very start of a path only, in
# these letters.
SYSTEM_PREFIXES = ("/.nofollow", "/.resolve", "/.vol")


def folded(name):
    """The key every case-insensitive name compare in the guard and the readers uses: Unicode's canonical caseless
    match (NFD, casefold, NFD), written NFC. Two names get one key when they differ only in letter case or Unicode
    form, as a case-insensitive volume (APFS's default) opens them as one: 'x' with a sharp s and an acute, 'xs' with
    an s-acute, and either written in NFD. Folding a key again gives the same key, so a name folded once and a name
    folded twice never part (every code point alone and before each of eight combining marks is swept by the
    tests). A key holds a "/" where the name does and nowhere else, so a path folds part by part. Python's Unicode
    tables differ from one interpreter to another, so a key is made and compared in one process and never stored."""
    if name.isascii():
        return name.lower()                             # what the four steps give an ASCII name, without them
    return unicodedata.normalize("NFC", unicodedata.normalize("NFD", unicodedata.normalize("NFD", name).casefold()))


_UNSEEN = frozenset([0x34F, 0x115F, 0x1160, 0x17B4, 0x17B5, 0x180B, 0x180C, 0x180D, 0x180F, 0x3164, 0xFFA0]
                    + list(range(0xFE00, 0xFE10)) + list(range(0xE0100, 0xE01F0)))


def _shown(text):
    """`text` without what nobody sees in it (a zero-width space, a soft hyphen, a variation selector), and with the
    letters of another width or shape as the usual ones."""
    for form in ("NFC", "NFKC"):                         # what is unseen can come out of the second
        text = unicodedata.normalize(form, "".join(
            c for c in text if ord(c) not in _UNSEEN and unicodedata.category(c) != "Cf"))
    return text


def _spoken(text):
    """The words of a name as a tuple: runs of letters with the marks on them, folded, as they are seen."""
    text = text if text.isascii() else _shown(text)
    return tuple("".join(c if unicodedata.category(c)[0] in "LM" else " " for c in folded(text)).split())


def phrases(lists):
    """{phrase} of comma-separated lists, each as _spoken() has it, also with its Latin letters bare."""
    out = set()
    for w in ",".join(lists).split(","):
        out.add(_spoken(w))
        out.add(_spoken("".join(c for c in unicodedata.normalize("NFD", w) if not 0x300 <= ord(c) < 0x370)))
    return frozenset(out - {()})


_JUST, _COPY = phrases(JUST_PASSWORDS.values()), phrases((COPY_WORDS,))


def _apart(word, glued):
    """`word` as two when it begins with one of `glued`: Thai has no blanks."""
    for w in glued:
        if len(w) == 1 and word.startswith(w[0]) and word != w[0]:
            return w[0], word[len(w[0]):]
    return (word,)


def just_passwords(stem, more=frozenset(), glued=frozenset()):
    """Whether a file's name, handed over without its ending, says "passwords" and nothing else: only phrases of
    JUST_PASSWORDS or `more` (phrases()), one at least, beside COPY_WORDS and what isn't a letter. `glued` are more
    words like COPY_WORDS, which may be written together with the next one. Compared as folded() compares names."""
    words = tuple(x for w in _spoken(stem) for x in _apart(w, glued))
    just, copy = _JUST | more, _COPY | glued
    held, longest = {0: False}, max(len(p) for p in just | copy)     # words taken so far: whether one was of `just`
    for i in range(len(words)):
        if i in held:
            for j in range(i + 1, min(i + longest, len(words)) + 1):
                if words[i:j] in just:
                    held[j] = True
                elif words[i:j] in copy:
                    held[j] = held.get(j, False) or held[i]
    return held.get(len(words), False)


def is_normal(p):
    """True when the path `p` is plainly what os.path.normpath gives for it, and what os.path.abspath does: it starts
    at "/" and has no empty, "." or ".." part. Nearly every path the guard and the folder rules are handed is, and both
    of those take a path apart and put it together again."""
    return (p.startswith("/") and "//" not in p and "/./" not in p and "/../" not in p
            and not p.endswith(("/", "/.", "/..")))


def system_prefix(p):
    """The one of SYSTEM_PREFIXES the path `p` (normalised) begins with, else None. By such a path a place can't be
    told from its text: os.path.realpath leaves it as it is, and no compare with a usual path finds it. Of two leading
    slashes, which os.path.normpath keeps, one doesn't count."""
    if not p.startswith(("/.", "//.")):
        return None
    p = p[1:] if p.startswith("//") else p
    return next((x for x in SYSTEM_PREFIXES if p.startswith(x + "/")), None)


def _entry(path, name, e):
    """One extras entry as the guard matches it, or DenyListError for one that could never match: a
    CREDENTIAL_PATHS entry is absolute or starts with ~/ (a relative one names no place) and is no spelling of
    macOS's own (system_prefix: it isn't found under the place's usual path); the other lists match one folder or
    file name, so their entries hold no "/"."""
    if name == "CREDENTIAL_PATHS":
        if not (e == "~" or e.startswith(("~/", "/"))):
            raise DenyListError("%s: %s[%r] entry %r must start with / or ~/ (a relative path names no place)"
                                % (path, EXTRA_NAME, name, e))
        if system_prefix(os.path.normpath(e)):
            raise DenyListError("%s: %s[%r] entry %r begins with a prefix of macOS's own: write the place's usual path"
                                % (path, EXTRA_NAME, name, e))
        return e
    if "/" in e:
        raise DenyListError("%s: %s[%r] entry %r is matched against one name, so it can't hold a /"
                            % (path, EXTRA_NAME, name, e))
    return e.lower() if name in LOWER_CASE_LISTS else e


def load(plugin_paths=()):
    """The sixteen lists: the core's copies, each deny list extended with the extras every plug-in folder in
    `plugin_paths` declares (folders in order, files sorted, each folder once). A namespace with one attribute
    per name in NAMES, of the core's type (list or set; SAFARI_DIR a string, the two lists of endings
    tuples), plus `origins`:
    {list name: [plug-in file, ...]} for the lists a plug-in extended."""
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
