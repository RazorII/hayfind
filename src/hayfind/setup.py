"""setup.py: set hayfind up on this Mac (docs/contracts.md, parts 4.2 and 4.3).

    hayfind setup [--plan] [--prefix P] [--root PATH …] [--venv] [--models] [--no-deploy]
                  [--load server|all | --unload]
    exit 0 done · 1 a step failed · 2 usage (a root that is no folder), or a test hook refused · 3 refused: this
    state folder can't be used, or the drive of a --root folder or of one in the profile doesn't answer

Every step is safe to repeat, in this order:
  1. The state folder (HAYFIND_HOME, else ~/.hayfind). Refused when it sits in a cloud-synced folder (iCloud
     Drive; ~/Documents and ~/Desktop, which iCloud may sync and macOS protects; a Dropbox, Google Drive,
     OneDrive or Box folder), in ~/Downloads (macOS protects it, so the jobs couldn't reach it), when it is the
     home folder, the root or a folder holding the home folder, and when its socket path would be longer than
     SOCKET_MAX bytes. Folders are compared as the volume compares names: on a case-insensitive volume (APFS's
     default) ~/documents is ~/Documents. It is made 0700 and excluded from Time Machine (tmutil addexclusion,
     confirmed with isexcluded) before anything lands in it; then its folders, each 0700.
  2. The log folder, ~/Library/Logs/hayfind (launchd can't write a log inside ~/Documents).
  3. The profile, ~/.config/hayfind/profile.json, written only when there is none, never over one: the tier
     this Mac's memory picks (tiers.memsize_bytes and tiers.pick; tier 0, exact search with no model, with a
     note when the tier table can't be read) and its models. memory.reranker_min_free_gib is left out, so the
     contract's null rule applies (the larger of the tier's floor and 3/8 of the Mac's memory). A profile
     HAYFIND_PROFILE names must exist already (a named profile that is missing is an error everywhere, so a
     typo can't drop the roots): setup reads it and never makes it.
     --root PATH (repeatable) names a folder to index: each must be a folder that exists, outside the state
     folder. A new profile gets them as its roots; an existing one (named or not) gets those it doesn't hold
     yet, after its own, every other key kept as written (one rename, the file's mode kept). Setup says which of
     them sit where macOS protects (~/Documents, ~/Desktop, ~/Downloads, iCloud Drive, a cloud storage folder,
     another volume), which the index job reads only once /bin/bash has Full Disk Access (8.).
     The GPU lock folder the profile's gpu.lock_dir names (unset: the state folder's run/, made in 1.), made
     0700 with every missing folder its path goes through when it isn't there, at the very path the lock uses
     (a `..` included); one that is there is only checked, never changed. Refused (exit 3, before anything is
     made when the profile is already there) when it is a home folder or holds one, lies in another account's
     home folder or in a system folder (/System, /Library, /usr but /usr/local, /bin, /sbin, /etc, /var but its
     temp folders, /Applications, /cores, /dev), or, under the test hooks, in the account's own home outside
     HOME. One that can't be made or written, or one that is there but another account owns or other accounts
     may write in, is a problem (exit 1): every search by meaning and the index job's embed step take the lock
     there.
  4. The deploy (unless --no-deploy): deploy.sh copies the package and the plug-in folders the profile names
     out of any synced folder into the state folder's code-<stamp>/.
  5. With --venv: the venv, through uv, for the tiers that run a model, on CPython VENV_PYTHON_VERSION exactly,
     with the models extra's pins (VENV_PINS) installed under the constraints file shipped beside this module
     (venv-constraints.txt: every package the venv ends up with, transitive ones included, at an exact
     version), so a fresh venv holds the set this release was tested with, and its packages compiled to
     bytecode (what uv installs, with --compile-bytecode; a kept venv's packages by its own interpreter), offline,
     so the first search or embed doesn't write thousands of .pyc files first; then the models step. A venv that
     is there is kept only when its own interpreter says it is that Python; one on any other is made again in
     place. A constraints file that is missing, or holds a line that isn't an exact name==version, stops setup
     (exit 1) before anything is made, and so does a uv setup can't find (uv_problem): uv is the profile's
     tools.uv, else the first on PATH, else the first of UV_PLACES that is a program, so a run with a bare PATH
     (ssh, cron, launchd) still finds Homebrew's; and so does a uv that lists no CPython VENV_PYTHON_VERSION,
     installed or to download (uv_python_problem: one older than UV_MIN_VERSION, or one whose python-downloads
     setting, UV_PYTHON_DOWNLOADS, is manual or never), which --plan says too.
  6. With --models (or --venv): the pinned revisions of the models the profile runs (tiers.current(): the space
     searches use, one being built beside it, the challenger and the reranker; none on tier 0) are downloaded
     on the venv when their files aren't there yet, then each is proved to resolve offline: its files, as
     models.weights_present reads them, and its config.json through huggingface_hub with HF_HUB_OFFLINE=1.
     Only the files the model's loader reads are downloaded (HUB_CODE's loader_files, from the revision's own
     listing and its modules.json: the root's configs, tokenizer files, chat templates, model card and weights in one
     format, and every module folder modules.json names), never the repository's exports in
     other formats (an onnx/ folder) or its images. The one step that downloads models; nothing else ever
     does. The weights go to the Hugging Face cache models.hub_cache names (HF_HUB_CACHE, else HF_HOME/hub,
     else ~/.cache/huggingface/hub), the hub pointed at it, and the jobs carry the same variables (7.).
  7. The three launchd jobs, rendered from launchd/*.plist.in into the state folder's launchd/ folder. Nothing
     is loaded: --load installs the server job, or all three, into ~/Library/LaunchAgents and bootstraps them;
     --unload boots all three out and removes them. A non-default HAYFIND_HOME or HAYFIND_PROFILE, and an
     HF_HOME or HF_HUB_CACHE this process has (else the installed jobs': jobs_env), is written into every job, so launchd's runs read the same state,
     profile and model weights as this one. The server job runs on the venv's Python whenever there is a venv,
     whatever the tier: launchd starts it again as it was rendered after a change of tier (the server leaves for
     moved settings), and a venv server on a profile that runs no embedder answers in exact mode and loads
     nothing. With no venv yet it runs on /usr/bin/python3 -I -B marked _HAYFIND_SERVER_STDLIB: exact searches,
     show, mark, forget and status. (client.server_python picks /usr/bin/python3 on tier 0 too, for a direct
     server it starts itself, since it picks again at every start.) An installed job that differs from this
     render is named, with the --load that installs the new one.
     A job loaded already is booted out, and bootstrapped again only once launchd no longer lists it (a bootout
     returns while the old job is still exiting, and a bootstrap meanwhile fails); a bootstrap that fails as one
     does while launchd still lets go of the job is tried again, and a direct server of this state folder (one a
     search started while the server job wasn't loaded, which holds run/server.lock and so keeps launchd's server
     out) is asked to leave before the server job is bootstrapped and once more after it, one still starting
     waited for until it has recorded itself (load_agents). --unload returns once launchd no longer lists the jobs.
  8. What Full Disk Access means here (fda_text): nothing is needed by default.

--plan writes nothing and says what setup would do, the models step's models by name, pinned revision and download
size among it (plan_models: the sizes tiers.json records for each model's pinned revision).

The setup hooks the profile's plug-in folders declare (hayfind.hooks.SetupHook): each one's job() is handed a copy
of every rendered job before it is written (apply_job_hooks) and may answer a changed one with the same Label;
its before_load() is asked before --load installs anything. A hook that says no, fails or can't be read refuses
the load (exit 3).

Under the test hooks (HAYFIND_FAKE_MODELS=1) tmutil, launchctl and uv are reached only through stand-ins the
test names (_HAYFIND_TMUTIL, _HAYFIND_LAUNCHCTL, _HAYFIND_UV), each by the absolute path it resolves to; one the
test doesn't name is /usr/bin/false, and one that is the real tool is refused, as is a HOME at the account's
own home folder. The models step's download and offline proof go only through the stand-in _HAYFIND_HUB
(called as `<it> download|resolve REPO REVISION`, never the network). hw.memsize is tiers.memsize_bytes's:
HAYFIND_FAKE_MEMSIZE_GB stands in for it, the one memory hook every command shares.

Standard library only; runs on /usr/bin/python3 3.9. Importing it does no I/O.
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import errno
import fcntl
import json
import os
import plistlib
import pwd
import re
import select
import shutil
import signal
import subprocess
import sys
import time
import unicodedata
from pathlib import Path

from hayfind import config
from hayfind import denylist
from hayfind import labels
from hayfind import profile_store

PKG = Path(__file__).resolve().parent
TEMPLATES = PKG / "launchd"
LIBEXEC = PKG / "libexec"

EXIT_OK, EXIT_FAILED, EXIT_USAGE, EXIT_REFUSED = 0, 1, 2, 3
SOCKET_MAX = 103                     # a unix socket path's bytes; the kernel's sun_path holds 104 with its NUL
STATE_DIRS = ("run", "logs", "state", "stores", "staging", "pages", "pages/snap", "vec", "launchd")
LOG_NAMES = {"index": "launchd", "server": "server", "freshness": "freshness"}
JOB_SCRIPTS = {"index": "run_job.sh", "freshness": "freshness_check.sh"}
TIER_NAMES = config.TIERS            # tier 0..3 by index: exact, small, medium, large
REAL = {"tmutil": "/usr/bin/tmutil", "launchctl": "/bin/launchctl"}
UV_PLACES = ("/opt/homebrew/bin/uv", "/usr/local/bin/uv", "~/.local/bin/uv", "~/.cargo/bin/uv")  # uv's file paths
NOT_FOUND = "/nonexistent/not-on-path/"      # resolve_tool's answer for a tool it finds nowhere, never a program
VENV_PYTHON_VERSION = "3.14.8"               # exact: the interpreter the constraints were resolved and tested on
UV_MIN_VERSION = "0.12.22"                   # the first uv whose embedded downloads hold VENV_PYTHON_VERSION
VENV_PYTHON = "cpython " + VENV_PYTHON_VERSION  # what VENV_PYTHON_PROBE prints on that interpreter
VENV_PYTHON_PROBE = "import sys; print(sys.implementation.name, '%d.%d.%d' % sys.version_info[:3])"
VENV_CONSTRAINTS = PKG / "venv-constraints.txt"
SYSTEM_PYTHON = "/usr/bin/python3"
STDLIB_SERVER = "_HAYFIND_SERVER_STDLIB"     # client.STDLIB_SERVER: a server on SYSTEM_PYTHON, with no model
DOWNLOAD_TIMEOUT_S = 6 * 3600                # one model's download
# The models step's two programs. HUB_CODE runs on the venv (huggingface_hub): `download REPO REVISION` fetches,
# of that revision's snapshot, the files the model's loader reads (loader_files, from the revision's listing and
# its modules.json); `resolve REPO REVISION` finds its config.json in the cache with the hub offline. Run as a
# program (`python -I -B -c HUB_CODE ...`) it does one of the two; run with any other __name__ it only defines its
# functions, which the tests call against a stand-in hub. With a fourth argument the download notes in that file what
# it makes (Notes). Standard library and huggingface_hub only, Python 3.9 and
# up; it never imports hayfind (models sets the hub offline at import). PLAN_CODE runs on this interpreter in a
# child, so it reads the profile as it is on disk now: the models the profile runs, as JSON (models_wanted).
HUB_CODE = r"""import glob, json, logging, os, posixpath, sys, threading

# What a model's loader reads, by sentence-transformers' and transformers' own layout. In the repository's root
# (the root module's folder): every config (*.json: the model's, sentence-transformers' own, the tokenizer's, the
# processor's, the weights' index), the tokenizer's vocabularies (*.txt, *.model, *.tiktoken; a licence or notice
# file named *.txt comes with them), the chat templates (*.jinja, and additional_chat_templates/), the model card
# sentence-transformers reads (README.md), and the weights in one format: every *.safetensors, else
# pytorch_model*.bin (models.WEIGHT_RE's two kinds). Every file of each module folder modules.json names, which
# sentence-transformers may read as a whole. Nothing else: the repository's own code (*.py in the root, which no
# loader runs: voyage-4-nano's model class is hayfind's own copy), exports in other formats (an onnx/ or openvino/
# folder, *.h5, *.msgpack, *.gguf), images and the rest stay on the hub.
ROOT_SUFFIXES = (".json", ".txt", ".model", ".tiktoken", ".jinja")
ROOT_NAMES = ("README.md",)
TEMPLATES = "additional_chat_templates/"


class Refused(Exception):
    pass


def module_folders(modules):
    # The folders modules.json names (its modules' paths, the root's empty one left out), each once. Refused for
    # a modules.json that isn't a list of modules, or a path that leads out of the repository.
    if modules is None:
        return []
    if not isinstance(modules, list):
        raise Refused("modules.json isn't a list of modules")
    out = []
    for m in modules:
        if not isinstance(m, dict):
            raise Refused("modules.json holds an entry that isn't a module")
        p = m.get("path") or ""
        if not isinstance(p, str):
            raise Refused("modules.json holds a module whose path isn't text")
        norm = posixpath.normpath(p) if p else "."
        if p.startswith("/") or "\\" in p or norm == ".." or norm.startswith("../"):
            raise Refused("modules.json names a folder outside the repository")
        if norm != "." and norm not in out:
            out.append(norm)
    return out


def is_weights(path):
    name = path.rsplit("/", 1)[-1]
    return name.endswith(".safetensors") or (name.startswith("pytorch_model") and name.endswith(".bin"))


def loader_files(listing, modules=None):
    # The paths of `listing` (the revision's files: path -> size) its loader reads, sorted; `modules` is its
    # modules.json as parsed, None when it has none.
    folders = module_folders(modules)
    safetensors = any("/" not in p and p.endswith(".safetensors") for p in listing)
    out = set()
    for p in listing:
        name = p.rsplit("/", 1)[-1]
        if any(p.startswith(d + "/") for d in folders):
            out.add(p)
        elif "/" not in p:
            if name.startswith("pytorch_model") and (name.endswith(".bin") or name.endswith(".bin.index.json")):
                if not safetensors:
                    out.add(p)
            elif name.endswith(".safetensors") or name.endswith(ROOT_SUFFIXES) or name in ROOT_NAMES:
                out.add(p)
        elif p.startswith(TEMPLATES) and p.count("/") == 1 and name.endswith(".jinja"):
            out.add(p)
    return sorted(out)


class NoTokenNotice(logging.Filter):
    # Drops one record: the hub server's notice (its X-HF-Warning header) asking for an HF_TOKEN. The download
    # needs no token; every other warning the hub logs, its retries and its other notices, still shows.
    def filter(self, record):
        return not (record.funcName == "_warn_on_warning_headers" and "HF_TOKEN" in record.getMessage())


class Notes(object):
    # What this download makes in the cache, one JSON line each in the file `path`: {"what", "path", "id": [device,
    # inode, time of birth]}. The guided setup takes out exactly that when the person says no (made.py). A path is
    # noted when it wasn't there before the hub's own function made it (which holds the file's lock meanwhile) and is
    # there after it. A version of the hub without one of these functions notes less, so more stays.
    def __init__(self, path):
        from huggingface_hub import _snapshot_download, file_download as fd
        self.fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        self.part = threading.local()
        self.around(fd, "_create_cachedir_tag", "tag", lambda folder: os.path.join(folder, "CACHEDIR.TAG"))
        self.around(fd, "try_link_from_shared_store", "blob", lambda **k: k["blob_path"])
        self.around(fd, "_create_symlink", "link", lambda src, dst, **k: dst)
        self.around(_snapshot_download, "write_tree_cache", "tree",
                    lambda folder, commit, entries: os.path.join(folder, "trees", commit + ".json"))
        self.around(fd, "_download_to_tmp_and_move", "blob", self.starts)
        real, fd.uuid = fd.uuid, self
        self.uuid = real
        publish = getattr(fd, "publish_blob_to_shared_store", None)
        if publish is not None:
            fd.publish_blob_to_shared_store = lambda **k: self.published(publish, k)

    @staticmethod
    def of(path):
        st = os.lstat(path)
        return [st.st_dev, st.st_ino, st.st_birthtime]

    def put(self, what, path, there=True):
        try:
            line = {"what": what, "path": path, "id": self.of(path) if there else None}
            os.write(self.fd, (json.dumps(line) + "\n").encode())
        except OSError:
            pass

    def around(self, module, name, what, where):
        real = getattr(module, name, None)
        if real is None:
            return

        def noted(*a, **k):
            path = os.path.abspath(str(where(*a, **k)))
            was = os.path.lexists(path)
            try:
                return real(*a, **k)
            finally:
                self.part.of = None
                if not was:
                    self.put(what, path)
        setattr(module, name, noted)

    def starts(self, **k):
        self.part.of = str(k["incomplete_path"])
        return k["destination_path"]

    def uuid4(self):
        # The hub names the unfinished file after a random number of its own, so its name alone says whose it is.
        n, of = self.uuid.uuid4(), getattr(self.part, "of", None)
        if of:
            self.put("part", "%s.%s.incomplete" % (os.path.splitext(os.path.abspath(of))[0], n.hex[:8]), False)
        return n

    def published(self, real, k):
        # The file moves into the store all models share, and a link takes its place.
        blob = os.path.abspath(str(k["blob_path"]))
        try:
            was = self.of(blob)
        except OSError:
            was = None
        got = real(**k)
        if was and os.path.islink(blob):
            self.put("blob", blob)
            to = os.path.realpath(blob)
            if os.path.exists(to) and self.of(to) == was:
                self.put("store", to)
        return got


def download(repo, rev, notes=None):
    logging.getLogger("huggingface_hub.utils._http").addFilter(NoTokenNotice())
    from huggingface_hub import HfApi, hf_hub_download, snapshot_download
    if notes:
        Notes(notes)
    listing = {}
    for f in HfApi().list_repo_tree(repo, recursive=True, revision=rev):
        size = getattr(f, "size", None)
        if isinstance(size, int) and not isinstance(size, bool):
            listing[f.path] = size
    if "config.json" not in listing:
        raise Refused("%s@%s holds no config.json" % (repo, rev[:8]))
    modules = None
    if "modules.json" in listing:
        with open(hf_hub_download(repo, "modules.json", revision=rev), encoding="utf-8") as fh:
            try:
                modules = json.load(fh)
            except ValueError:
                raise Refused("%s@%s: its modules.json doesn't parse" % (repo, rev[:8]))
    files = loader_files(listing, modules)
    if not any(is_weights(p) for p in files):
        raise Refused("%s@%s: no weights file among the files its loader reads" % (repo, rev[:8]))
    sys.stderr.write("%s@%s: %d of the revision's %d files, %.1f GB: the ones its loader reads\n"
                     % (repo, rev[:8], len(files), len(listing), sum(listing[p] for p in files) / 1e9))
    sys.stderr.flush()
    print(snapshot_download(repo, revision=rev, allow_patterns=[glob.escape(p) for p in files]))


def resolve(repo, rev):
    from huggingface_hub import try_to_load_from_cache
    hit = try_to_load_from_cache(repo, "config.json", revision=rev)
    if not isinstance(hit, str):
        sys.exit("%s@%s: config.json doesn't resolve offline" % (repo, rev[:8]))
    print(hit)


def main(argv):
    if len(argv) not in (3, 4) or argv[0] not in ("download", "resolve") or len(argv) == 4 and argv[0] != "download":
        sys.exit("usage: download REPO REVISION [NOTES] | resolve REPO REVISION")
    try:
        (download if argv[0] == "download" else resolve)(*argv[1:])
    except Refused as e:
        sys.exit(str(e))


if __name__ == "__main__":
    main(sys.argv[1:])
"""
PLAN_CODE = r"""import json, sys
sys.path.insert(0, sys.argv[1])
from hayfind import setup
print(json.dumps(setup.models_wanted()))
"""
# The venv's pins, exact (pyproject.toml's `models` extra holds the same). huggingface-hub is pinned too because
# the models step calls it directly (HUB_CODE: snapshot_download, try_to_load_from_cache); 1.33.0 is the version
# the parity freeze holds beside transformers 5.19.0, so the pin moves nothing. They are installed under
# VENV_CONSTRAINTS, which holds each of them at the same version and every package they pull in, exactly.
VENV_PINS = ("numpy==2.4.6", "sqlite-vec==0.1.9", "torch==2.13.0", "transformers==5.19.0",
             "sentence-transformers[image]==6.1.0", "peft==0.21.2", "einops==0.8.2", "huggingface-hub==1.33.0")
HF_CACHE_VARS = ("HF_HOME", "HF_HUB_CACHE")  # the Hugging Face cache's overrides (contract 4.2), carried into jobs
# A constraints line: a lower-case name (PEP 503 normalised) and one exact version, nothing else.
EXACT_PIN = re.compile(r"[a-z0-9][a-z0-9.-]*==[0-9][0-9A-Za-z.]*\Z")
# Folders a GPU lock folder is never made in: (folder, the folders below it that stay allowed). Compared resolved
# (/etc, /var and /tmp are links into /private), as the volume compares names.
SYSTEM_FOLDERS = (
    ("/System", ()), ("/Library", ()), ("/bin", ()), ("/sbin", ()), ("/usr", ("/usr/local",)),
    ("/private/etc", ()), ("/private/var", ("/private/var/folders", "/private/var/tmp")), ("/Applications", ()),
    ("/cores", ()), ("/dev", ()),
)
USERS = "/Users"                             # where macOS keeps the accounts' home folders
SHARED_USERS = ("Shared",)                   # in USERS, the folder every account shares: no one's home

# Folders a state folder must never sit in: (path relative to the home folder, what it is). A home folder's
# own OneDrive... and Dropbox... folders count too (synced_place).
SYNCED = (
    ("Library/Mobile Documents", "iCloud Drive"),
    ("Library/CloudStorage", "a cloud storage folder (Dropbox, Google Drive, OneDrive, Box)"),
    ("Documents", "~/Documents, which iCloud Drive may sync and macOS protects"),
    ("Desktop", "~/Desktop, which iCloud Drive may sync and macOS protects"),
    ("iCloud Drive", "iCloud Drive"),
    ("Google Drive", "Google Drive"),
    ("My Drive", "Google Drive"),
    ("Box", "Box"),
    ("Box Sync", "Box"),
)
SYNCED_PREFIXES = (("Dropbox", "Dropbox"), ("OneDrive", "OneDrive"))
# Folders macOS protects (a launchd job reads them only with Full Disk Access): the jobs never run a script
# from one, they run the deployed copy instead, and a state folder is never put in one.
PROTECTED = ("Documents", "Desktop", "Downloads", "Library/Mobile Documents", "Library/CloudStorage")
_PC_CASE_SENSITIVE = 11              # Darwin's pathconf name, which Python's os.pathconf_names doesn't list


class SetupError(Exception):
    """A step that can't go on: `code` is the exit code (EXIT_USAGE, EXIT_REFUSED or EXIT_FAILED)."""

    def __init__(self, message, code=EXIT_FAILED):
        Exception.__init__(self, message)
        self.code = code

# ------------------------------------------------------------------ where things are


def _nfc(s):
    return unicodedata.normalize("NFC", s) if s else s


def _env(env):
    return os.environ if env is None else env


def is_fake(env=None):
    return _env(env).get("HAYFIND_FAKE_MODELS") == "1"


def home_dir(env=None):
    """The home folder the jobs run in: $HOME, else the account's."""
    env = _env(env)
    return config.expand(env.get("HOME") or pwd.getpwuid(os.getuid()).pw_dir, env)


def account_home():
    return pwd.getpwuid(os.getuid()).pw_dir


def real(p):
    """`p` with every symlink resolved, NFC-normalised (a path that doesn't exist yet keeps its tail)."""
    return _nfc(os.path.realpath(str(p)))


def _libc_pathconf():
    """libSystem's pathconf through ctypes.CDLL, whose calls release the GIL."""
    import ctypes
    fn = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True).pathconf
    fn.argtypes = [ctypes.c_char_p, ctypes.c_int]
    fn.restype = ctypes.c_long
    return fn


def _pathconf(path, name):
    """os.pathconf(path, name), with its values and errors, for a numeric `name`: os.pathconf keeps the GIL, so
    one that blocks on a network volume that stopped answering would stop every thread of the process."""
    import ctypes
    raw = os.fsencode(path)
    if b"\0" in raw:                                    # c_char_p would cut the path there
        raise ValueError("embedded null byte")
    fn = _libc_pathconf()
    ctypes.set_errno(0)
    value = fn(raw, name)
    if value == -1 and ctypes.get_errno():               # -1 with no error: no limit
        raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()), path)
    return value


def ignores_case(path):
    """True when the volume holding `path` (its deepest folder that exists) compares names without letter case,
    as APFS and HFS+ do by default; True too when that can't be told, so a refusal errs on the safe side."""
    p = os.path.abspath(str(path))
    while not os.path.exists(p) and os.path.dirname(p) != p:
        p = os.path.dirname(p)
    try:
        return _pathconf(p, _PC_CASE_SENSITIVE) == 0
    except (OSError, ValueError):
        return True


def _fold(s, fold):
    return s.casefold() if fold else s


def _within(path, folder):
    """True when `path` is `folder` or lies below it, both already resolved, compared as the volume holding
    `folder` compares names (~/documents is ~/Documents on a case-insensitive one)."""
    fold = ignores_case(folder)
    path, folder = _fold(path, fold), _fold(folder, fold)
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def synced_place(path, env=None):
    """What cloud-synced folder `path` sits in (resolved), or None."""
    p = real(path)
    home = real(home_dir(env))
    for rel, what in SYNCED:
        if _within(p, real(os.path.join(home, rel))):
            return what
    if _within(p, home) and not _within(home, p):
        first = p[len(home.rstrip("/")) + 1:].split("/", 1)[0]
        fold = ignores_case(home)
        for prefix, what in SYNCED_PREFIXES:
            if _fold(first, fold).startswith(_fold(prefix, fold)):
                return what
    return None


def protected_where(path, env=None):
    """The folder macOS protects that `path` (resolved) sits in, as ~/<name>, or None."""
    p = real(path)
    home = real(home_dir(env))
    for r in PROTECTED:
        if _within(p, real(os.path.join(home, r))):
            return "~/" + r
    return None


def protected_place(path, env=None):
    """True when `path` (resolved) is in a folder macOS protects or a synced one."""
    return synced_place(path, env) is not None or protected_where(path, env) is not None


def holds_home(path, env=None):
    """The home folder `path` (resolved) is, or holds ($HOME, or the account's own), else None. The root holds
    every one."""
    p = real(path)
    for h in (home_dir(env), account_home()):
        if h and _within(real(h), p):
            return h
    return None


def state_place_problem(state, env=None):
    """(check id, what is wrong) for a state folder that can't be used where it is, else None: in a synced folder
    ("state_synced"), in one macOS protects or at or above a home folder, or spelled so that neither can be told
    ("state_place")."""
    prefix = denylist.system_prefix(real(state))
    if prefix:
        return "state_place", ("the state folder %s goes through %s, a prefix of macOS's own, so hayfind can't tell "
                               "where it is" % (state, prefix))
    where = synced_place(state, env)
    if where:
        return "state_synced", "the state folder %s is in %s" % (state, where)
    where = protected_where(state, env)
    if where:
        return "state_place", ("the state folder %s is in %s, which macOS protects: the launchd jobs couldn't "
                               "reach it without Full Disk Access" % (state, where))
    h = holds_home(state, env)
    if h:
        return "state_place", ("the state folder %s is the home folder %s or holds it: setup would make it 0700 "
                               "and exclude it from Time Machine" % (state, h))
    return None


def socket_paths(state):
    """The two socket paths a state folder holds: launchd's and the direct server's."""
    return (os.path.join(state, "run", "server.sock"), os.path.join(state, "run", "server-direct.sock"))


def socket_too_long(state):
    """The longest socket path of `state` in bytes when it is over SOCKET_MAX, else None."""
    n = max(len(os.fsencode(p)) for p in socket_paths(state))
    return n if n > SOCKET_MAX else None


def profile_path(env=None):
    """(the profile file this setup reads, whether a variable named it): HAYFIND_PROFILE, else the default."""
    env = _env(env)
    raw = env.get(config.ENV_PROFILE)
    if raw is not None:
        return config.expand(raw, env), True
    return config.expand(config.DEFAULT_PATH, env), False


def non_default_env(env=None):
    """{HAYFIND_HOME, HAYFIND_PROFILE, HF_HOME, HF_HUB_CACHE}: each of the first two this process has that isn't
    the default, and each of the last two it has at all (HF_CACHE_VARS), as an absolute path, so a launchd job
    reads the same state, profile and model weights (the models step fills the cache these name, hub_cache)."""
    env = _env(env)
    out = {}
    state = config.state_home(env)
    if os.path.normpath(state) != os.path.normpath(config.expand(config.DEFAULT_HOME, env)):
        out[config.ENV_HOME] = os.path.abspath(state)
    raw = env.get(config.ENV_PROFILE)
    if raw and raw.strip():
        prof = config.expand(raw, env)
        if os.path.normpath(prof) != os.path.normpath(config.expand(config.DEFAULT_PATH, env)):
            out[config.ENV_PROFILE] = os.path.abspath(prof)
    for k in HF_CACHE_VARS:
        raw = env.get(k)
        if raw and raw.strip():
            out[k] = os.path.abspath(config.expand(raw, env))
    return out


def jobs_env(env, prefix=None):
    """`env`, with the model folder the installed jobs of this state folder have (HF_CACHE_VARS) when `env` names none:
    the shell setup runs in may be another one than last time."""
    env = _env(env)
    if any((env.get(k) or "").strip() for k in HF_CACHE_VARS):
        return env
    for kind in labels.KINDS:
        try:
            with open(os.path.join(agents_dir(env), labels.label(kind, prefix) + ".plist"), "rb") as f:
                has = dict(plistlib.load(f)["EnvironmentVariables"])
        except Exception:                            # noqa: BLE001 (none installed, or one that can't be read)
            continue
        kept = {k: has[k] for k in HF_CACHE_VARS if isinstance(has.get(k), str) and has[k].strip()}
        if kept and has.get(config.ENV_HOME) == non_default_env(env).get(config.ENV_HOME):
            return dict({k: v for k, v in env.items() if k not in HF_CACHE_VARS}, **kept)
    return env


KEPT_CACHE = "  model folder %s: kept as it was set up before"


def hub_cache(env=None):
    """The Hugging Face hub cache for `env`, by models.hub_cache's rule (HF_HUB_CACHE, else HF_HOME/hub, else
    ~/.cache/huggingface/hub), absolute: where the models step downloads and the jobs and servers look."""
    env = _env(env)
    if env.get("HF_HUB_CACHE"):
        return os.path.abspath(config.expand(env["HF_HUB_CACHE"], env))
    if env.get("HF_HOME"):
        return os.path.join(os.path.abspath(config.expand(env["HF_HOME"], env)), "hub")
    return os.path.join(home_dir(env), ".cache", "huggingface", "hub")

# ------------------------------------------------------------------ the tools (stand-ins under the test hooks)


def resolve_tool(name, env=None):
    """The program setup runs for `name` (tmutil, launchctl, uv). Outside the test hooks: the real one (uv: the
    profile's tools.uv, else the first on PATH, else the first of UV_PLACES that is a program, so a bare PATH, as
    ssh, cron and launchd give, still finds Homebrew's; NOT_FOUND + name when there is none, which uv_problem
    explains). Under them: only the stand-in the test names in _HAYFIND_<NAME>, by the absolute path it resolves to
    (a bare name through PATH), /usr/bin/false when it names none; SetupError (usage) for one that is the real tool
    or resolves to nothing absolute."""
    env = _env(env)
    if not is_fake(env):
        if name in REAL:
            return REAL[name]
        v = profile_tool(name, env)
        if v:
            return v
        dirs = [d for d in (env.get("PATH") or "").split(os.pathsep) if d.startswith("/")]
        found = shutil.which(name, path=os.pathsep.join(dirs)) if dirs else None
        if found:
            return found
        for p in (UV_PLACES if name == "uv" else ()):
            p = config.expand(p, env)
            if os.path.isfile(p) and os.access(p, os.X_OK):
                return p
        return NOT_FOUND + name
    v = env.get("_HAYFIND_" + name.upper()) or "/usr/bin/false"
    if "\n" in v or v.startswith("-"):
        raise SetupError("refused: the %s stand-in is no program" % name, EXIT_USAGE)
    if not os.path.isabs(v):
        found = shutil.which(v, path=env.get("PATH") or "/usr/bin:/bin") if os.sep not in v else None
        if not found or not os.path.isabs(found):
            raise SetupError("refused: the %s stand-in is neither an absolute path nor a command on PATH" % name,
                             EXIT_USAGE)
        v = found
    if name in REAL:
        reals = [REAL[name]]
    elif name == "uv":
        reals = [config.expand(p, {"HOME": account_home()}) for p in UV_PLACES]
    else:
        reals = []
    for r in reals:
        try:
            if os.path.realpath(v) == os.path.realpath(r) or (os.path.exists(r) and os.path.samefile(v, r)):
                raise SetupError("refused: the %s stand-in is the real %s" % (name, name), EXIT_USAGE)
        except OSError:
            pass
    return v


def profile_tool(name, env=None):
    """The profile's tools.<name>, None when it names none or the profile can't be read (step 3 says why)."""
    try:
        return config.effective(config.load(env=_env(env)), _env(env)).get("tools." + name) or None
    except config.ProfileError:
        return None


def uv_problem(uv, env=None):
    """Why setup can't run `uv` (resolve_tool's answer), in words a new user can act on, or None when it is a
    program: --venv stops on it before anything is made (exit 1)."""
    if uv and os.path.isfile(uv) and os.access(uv, os.X_OK):
        return None
    env = _env(env)
    if is_fake(env):
        return "the uv stand-in %s isn't a program" % uv
    named = profile_tool("uv", env)
    if named:
        return ("the profile's tools.uv names %s, which isn't a program on this Mac: correct it, or take it out so "
                "setup looks for uv on PATH and in %s" % (named, _uv_places_text()))
    return ("uv isn't installed, or setup can't find it: it looked on PATH (%s) and in %s. Install it (`brew install "
            "uv`, or the installer on https://docs.astral.sh/uv/), or name it in the profile's tools.uv, then run "
            "setup again" % (env.get("PATH") or "empty", _uv_places_text()))


def uv_python_list_argv(uv):
    """The question uv_python_problem asks: which uv-managed CPython VENV_PYTHON_VERSION uv has or could download.
    --offline, so uv reads only its embedded download list and its own installs, and --no-cache, so it doesn't make
    its cache folder either: it writes nothing, in HOME or TMPDIR (uv 0.11.16 and 0.13.10, checked)."""
    return [uv, "python", "list", VENV_PYTHON_VERSION, "--managed-python", "--output-format", "json", "--offline",
            "--no-cache"]


def uv_python_problem(uv):
    """Why uv can't get the venv's Python, or None: a uv that answers the question with an empty JSON list has no
    CPython VENV_PYTHON_VERSION installed and won't download one, because it is older than UV_MIN_VERSION or its
    python-downloads setting (UV_PYTHON_DOWNLOADS) is manual or never (uv 0.13.10, checked), so its `uv venv` would
    fail after setup had made the state folder and deployed. Any other answer (an error, output that isn't a JSON
    list, a list that names one) is None, left to the venv step as before, so this never stops a uv that would
    have worked. A uv that isn't a program is asked nothing (uv_problem says why)."""
    if not (uv and os.path.isfile(uv) and os.access(uv, os.X_OK)):
        return None
    rc, out, _ = _run(uv_python_list_argv(uv), timeout=60)
    if rc != 0:
        return None
    try:
        listed = json.loads(out)
    except ValueError:
        return None
    if not isinstance(listed, list) or listed:
        return None
    return ("uv (%s) can't get CPython %s, the Python the venv runs on: it has none installed and won't download "
            "one. A uv older than %s doesn't know that version: update uv (`uv self update`, or `brew upgrade uv` "
            "when Homebrew installed it). A uv whose python-downloads setting (UV_PYTHON_DOWNLOADS) is manual or "
            "never doesn't download it on its own: install it with `uv python install %s` (a uv set to `never` "
            "refuses that too: set it to `manual` first). Then run setup again"
            % (uv, VENV_PYTHON_VERSION, UV_MIN_VERSION, VENV_PYTHON_VERSION))


def _uv_places_text():
    places = [os.path.dirname(p) for p in UV_PLACES]
    return ", ".join(places[:-1]) + " and " + places[-1]


def check_test_home(env=None):
    """Under the test hooks a HOME at the account's own home folder is refused (its LaunchAgents are real)."""
    env = _env(env)
    if is_fake(env):
        home = env.get("HOME")
        if not home or _within(real(home), real(account_home())) and _within(real(account_home()), real(home)):
            raise SetupError("refused: the test hooks (HAYFIND_FAKE_MODELS=1) never run against the account's own "
                             "home; give HOME a temp folder", EXIT_USAGE)


def _run(argv, timeout=120, env=None, cwd=None, stderr=subprocess.PIPE):
    try:
        r = subprocess.run([str(a) for a in argv], stdout=subprocess.PIPE, stderr=stderr, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL, env=env, cwd=cwd)
        return r.returncode, r.stdout, r.stderr or ""
    except (OSError, subprocess.SubprocessError) as e:
        return 127, "", str(e)


def _what_is_there(pipe):
    """What lies in `pipe` now. A program that left the group may still hold its other end: nobody waits for that."""
    os.set_blocking(pipe.fileno(), False)
    out = []
    while True:
        try:
            b = os.read(pipe.fileno(), 65536)
        except OSError:
            b = b""
        if not b:
            return b"".join(out)
        out.append(b)


def _one_line(path):
    """A path as setup prints it: no control character and no line break in a name reaches Terminal."""
    from hayfind import cli
    return cli.term_text(" ".join(str(path).splitlines())).replace("\t", " ").encode(
        "utf-8", "backslashreplace").decode("utf-8")


def _wait_unreaped(pid, seconds):
    """Wait until the child `pid` has ended, `seconds` at most, and leave it unreaped: until someone waits for it, its
    number and its group's belong to nobody else."""
    end = time.monotonic() + seconds
    with contextlib.closing(select.kqueue()) as q:
        exits = select.kevent(pid, filter=select.KQ_FILTER_PROC, flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                              fflags=select.KQ_NOTE_EXIT)
        while True:
            left = end - time.monotonic()
            try:
                if left <= 0 or any(e.fflags & select.KQ_NOTE_EXIT for e in q.control([exits], 1, min(left, 1.0))):
                    return
            except ProcessLookupError:                   # gone already, and not reaped: nobody else waits for it
                return


def start_beside(argv, env, log):
    """Start `argv` in a session of its own while setup goes on, its output in the file `log`. It gets a pipe as its
    input, which closes when this process ends."""
    with open(log, "wb") as f:
        return subprocess.Popen([str(a) for a in argv], stdin=subprocess.PIPE, stdout=f, stderr=f, env=env,
                                start_new_session=True)


def run_held(argv, env, timeout):
    """The output of `argv` (text), or None when it fails or takes longer than `timeout` seconds. The program runs in a
    session of its own, so a Ctrl-C here doesn't reach it, and with a pipe as its stdin that this process holds and
    never writes to: it reads the end of it when this process is gone. Before this returns or raises, the program and
    all that is still in its group get SIGKILL. What it says on stderr is dropped: it may name files."""
    try:
        p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env,
                             start_new_session=True)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    try:
        _wait_unreaped(p.pid, timeout)                   # its answer fits a pipe
    finally:
        try:
            os.killpg(p.pid, signal.SIGKILL)             # before p.wait(): from then on the number may be another's
        except OSError:                                  # nobody left in it but the ended program
            pass
        done = p.wait()
        out = _what_is_there(p.stdout) if done == 0 else b""
        for f in (p.stdin, p.stdout):
            f.close()
    return out.decode("utf-8", "replace") if done == 0 else None


class NotStarted(Exception):
    """A program that couldn't be started, and why (strerror)."""


STOP_WAIT_S = 5                          # from SIGTERM to SIGKILL


def _stop(p):
    """Ends the program `p`, and nothing it has started: SIGTERM, then SIGKILL when it is still there STOP_WAIT_S later
    or when this is interrupted."""
    if p.poll() is not None:
        return
    try:
        p.terminate()
        p.wait(STOP_WAIT_S)
    except subprocess.TimeoutExpired:
        pass
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()


def run_through_files(argv, folder, timeout, together=False, most=1 << 20, starting=contextlib.nullcontext,
                      errors=None):
    """(exit code, stdout, stderr) of `argv`: the code is None when it took longer than `timeout` seconds and was
    stopped, and negative when a signal ended it. NotStarted when it couldn't be started. Its output goes through files
    in `folder`, not a pipe: an app that it starts keeps them open and goes on, and nobody waits for that. Of each file
    the first `most` bytes are read. `together`: both in stdout, in order. `errors`: a file descriptor that gets its
    stderr instead, unread. The program is started inside `starting()`,
    where a caller whose signal handlers raise has them wait until the program is known here and can be stopped."""
    out, err = (os.path.join(folder, x) for x in ("out", "err"))
    with open(out, "wb") as o, open(err, "wb") as e:
        p, code = None, None
        try:
            with starting():
                try:
                    p = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=o,
                                         stderr=o if together else e if errors is None else errors)
                except OSError as x:
                    raise NotStarted(x.strerror or str(x))
            code = p.wait(timeout)
        except subprocess.TimeoutExpired:
            pass
        finally:                                         # Ctrl-C and SIGTERM too
            if p is not None:
                _stop(p)
    said = []
    for path in (out, err):
        with open(path, "rb") as f:
            said.append(f.read(most).decode("utf-8", "replace"))
    return code, said[0], said[1]

# ------------------------------------------------------------------ the tier


def memsize():
    """This Mac's memory in bytes (hw.memsize), None when it can't be read: tiers.memsize_bytes, the one reading
    setup, `models show` and `profile set-tier auto` share (with fake models HAYFIND_FAKE_MEMSIZE_GB, in GiB,
    stands in for it, read from this process's environment). None too when the tier module can't be imported."""
    try:
        from hayfind import tiers
    except ImportError:
        return None
    return tiers.memsize_bytes()


_NO_MODULE = object()


def _tier0(note):
    return {"tier": 0, "name": TIER_NAMES[0], "embedder": None, "reranker": None, "dtype": None,
            "reranker_min_free_gib": None, "note": note}


def choose_tier(mem_bytes, tiers=_NO_MODULE):
    """{tier, name, embedder, reranker, dtype, reranker_min_free_gib, note}: tiers.pick(mem_bytes), from the
    package's tier table (imported here, lazily). Tier 0 (exact search, no model) with a note when the table
    isn't installed, the memory can't be read, or pick() fails or answers outside tiers 0-3."""
    if tiers is _NO_MODULE:
        try:
            from hayfind import tiers                                        # noqa: F811
        except ImportError as e:
            return _tier0("the tier table can't be read (%s): tier 0, exact search with no model; run setup again "
                          "once it can, or set the profile's tier" % e)
    if tiers is None:
        return _tier0("the tier table isn't installed: tier 0, exact search with no model")
    if mem_bytes is None:
        return _tier0("this Mac's memory couldn't be read: tier 0, exact search with no model")
    try:
        d = dict(tiers.pick(mem_bytes))
        n = d.get("tier")
        if isinstance(n, bool) or not isinstance(n, int) or not 0 <= n < len(TIER_NAMES):
            raise ValueError("pick() answered tier %r" % (n,))
    except Exception as e:                                      # noqa: BLE001  (any failure: the safe tier)
        return _tier0("the tier table failed (%s: %s): tier 0, exact search with no model" % (type(e).__name__, e))
    name = d.get("name") if d.get("name") in TIER_NAMES else TIER_NAMES[n]
    return {"tier": n, "name": name, "embedder": d.get("embedder"), "reranker": d.get("reranker"),
            "dtype": d.get("dtype"), "reranker_min_free_gib": d.get("reranker_min_free_gib"), "note": None}


NAMES_ON = ("Files by name", "on: also finds photos, videos and other files hayfind can't read, by their name")


def initial_profile(choice, prefix=None, roots=()):
    """The profile a first setup writes: the tier and its models, the folders (`locations`: a row for each
    --root, none without; the first one names the documents, `id_roots`), files found by their name, and a label prefix
    when one is given.
    memory.reranker_min_free_gib is left out: the contract's null rule (the larger of the tier's floor and 3/8 of
    the Mac's memory) gives the floor."""
    d = {"contract": config.CONTRACT, "contract_version": config.NEWEST_VERSION, "tier": choice["name"],
         "models": {"embedder": choice.get("embedder"), "reranker": choice.get("reranker")},
         "locations": [{"path": r, "index": True} for r in roots], "names": {"search": True}}
    if roots:
        d["id_roots"] = [roots[0]]
    if prefix:
        d["launchd"] = {"label_prefix": labels.check_prefix(prefix)}
    config.loads(json.dumps(d))                                   # a ProfileError here is a bug in this module
    return d


def check_roots(paths, state, env=None):
    """The --root folders as the profile will hold them: each expanded (~ and a relative path against the
    working folder) and normalised, in the order given, without repeats. SetupError (usage) for one that isn't a
    folder that exists, or that is the state folder or lies in it."""
    out, seen = [], set()
    st = real(state)
    for raw in paths or ():
        p = os.path.normpath(os.path.abspath(config.expand(raw, _env(env))))
        if not os.path.isdir(p):
            raise SetupError("--root %s: no folder there" % raw, EXIT_USAGE)
        if _within(real(p), st):
            raise SetupError("--root %s: that is the state folder, or inside it" % raw, EXIT_USAGE)
        key = _fold(real(p), ignores_case(p))
        if key not in seen:
            seen.add(key)
            out.append(_nfc(p))
    return out


def refuse_silent(paths, env=None):
    """SetupError (refused) when the drive of a --root folder doesn't answer, or that of a folder in the profile:
    setup would wait for it. Nothing is asked beside a profile that can't be used, which step 3 says."""
    from hayfind import plan
    env = _env(env)
    seen = profile_store.read(env=env)                   # without a path: no profile yet is no error then
    if seen.error is not None:
        return
    try:
        plan.answering(env, seen.data or {}, paths=[os.path.abspath(config.expand(p, env)) for p in paths])
    except plan.Sorry as e:
        raise SetupError(str(e), EXIT_REFUSED)


def refuse_unread(roots, env=None):
    """SetupError (refused) for a --root that a new profile's row wouldn't make hayfind read: one it never reads, or one
    with a marker file."""
    from hayfind import locations as L
    if not roots:
        return
    prof = config.loads(json.dumps({"contract": config.CONTRACT, "contract_version": config.NEWEST_VERSION,
                                    "locations": [{"path": r, "index": True} for r in roots], "id_roots": [roots[0]]}),
                        env=_env(env))
    rules = L.Rules(L.settings(prof.get, _env(env)))
    for r in roots:
        a = rules.read(rules.follow(r).stored, is_dir=True)
        if a.known and not a.yes:
            raise SetupError(_still_out(r, a, prof_marker({})), EXIT_REFUSED)


def root_access(path, env=None):
    """Where macOS protects a root (what is there is read under launchd only once /bin/bash has Full Disk Access),
    as a phrase, or None: "in ~/<name>" for one inside a protected folder, "on another volume" for one under
    /Volumes; else "holds …" naming the protected folders that exist below it (the home folder holds ~/Documents)
    and "other volumes" for one that holds /Volumes (the root)."""
    p = real(path)
    where = protected_where(path, env)
    if where:
        return "in " + where
    if _within(p, "/Volumes"):
        return "on another volume"
    home = home_dir(env)
    held = ["~/" + r for r in PROTECTED
            if os.path.lexists(os.path.join(home, r)) and _within(real(os.path.join(home, r)), p)]
    if _within("/Volumes", p):
        held.append("other volumes")
    if not held:
        return None
    return "holds " + (held[0] if len(held) == 1 else "%s and %s" % (", ".join(held[:-1]), held[-1]))


def roots_text(roots, env=None):
    """One line per root: whether the index job needs Full Disk Access to read it."""
    lines = []
    for r in roots:
        where, r = root_access(r, env), _one_line(r)
        if where:
            lines.append("  root %s: %s, which macOS protects: the index job reads %s only once /bin/bash has Full "
                         "Disk Access (8.)" % (r, where, "them" if where.startswith("holds") else "it"))
        else:
            lines.append("  root %s: no Full Disk Access needed" % r)
    return lines


def prof_marker(raw):
    """The marker file's name in a profile's own object."""
    v = config.at(raw, "exclude.marker_file")
    return v if isinstance(v, str) else config.defaults()["exclude"]["marker_file"]


def _still_out(path, a, marker):
    """Why a folder isn't read although it has a row of its own now: `a` is the rules' answer (locations.Answer)."""
    if a.rule == "marker":
        return "There's a file named %s in %s, so %s stays left out. Remove that file first, then run this again." % (
            marker, a.folder, path)
    if a.rule == "left_out":
        return "%s stays left out: `exclude.paths` in the profile still holds it" % path
    return "hayfind never reads %s, and no setting changes that." % path


def add_roots(path, roots, env=None):
    """Adds the roots an existing profile at `path` doesn't hold yet, after its own, through profile_store's one write:
    every other key kept as written, the file's mode kept, a link to the file followed, and checked to load before
    anything changes. A profile that keeps its folders in `locations` gets an indexed row for each folder it doesn't
    read whole yet; a left-out row for the same folder goes, and nothing is written to `roots`. Returns the folders
    added. SetupError (refused) when the profile can't be read, isn't an object or wouldn't load."""
    env = _env(env)
    seen = profile_store.read(path, env)
    if seen.data is None:
        if seen.error.code == "not_object":
            raise SetupError("the profile %s isn't a JSON object" % path, EXIT_REFUSED)
        raise SetupError("the profile %s can't be read to add roots: %s" % (path, seen.error), EXIT_REFUSED)
    added = []

    def rows(raw):
        from hayfind import locations as L
        have = list(raw["locations"])

        def judge(r):
            """(the rules with the rows as they are now, the folder's Place, whether it's read)"""
            prof = config.loads(json.dumps(dict(raw, locations=have)), env=env)
            now = L.Rules(L.settings(prof.get, env))
            here = now.follow(r)
            return now, here, now.read(here.stored, is_dir=True)
        for r in roots:
            now, here, a = judge(r)
            if a.known and a.yes:
                continue
            have = [h for h in have if not (isinstance(h, dict) and h.get("index") is False and here.stored
                                            == now.follow(config.expand(str(h.get("path")), env)).stored)]
            have.append({"path": r, "index": True})
            if not raw.get("id_roots"):                              # the first folder names the documents
                raw["id_roots"] = [r]
            _now, _here, a = judge(r)
            if a.known and not a.yes:
                raise SetupError(_still_out(r, a, prof_marker(raw)), EXIT_REFUSED)
            added.append(r)
        if added:
            raw["locations"] = have
        return raw

    def change(raw):
        added[:] = []
        if raw.get("locations") is not None:                         # `roots` beside it would be read by nobody
            return rows(raw)
        have = raw.get("roots") if isinstance(raw.get("roots"), list) else []
        held = set()
        for h in have:
            if isinstance(h, str):
                x = os.path.normpath(config.expand(h, env))
                held.add(_fold(real(x), ignores_case(x)))
        added[:] = [r for r in roots if _fold(real(r), ignores_case(r)) not in held]
        if added:
            raw["roots"] = list(have) + added
        return raw
    try:
        profile_store.mutate(change, "hayfind setup", path=path, env=env)
    except config.ProfileError as e:
        raise SetupError("the profile %s wouldn't load with these roots: %s" % (path, e), EXIT_REFUSED)
    except profile_store.Refused as e:
        raise SetupError(str(e), EXIT_REFUSED)
    except (OSError, profile_store.Changed) as e:
        raise SetupError("the profile %s can't be written to add roots: %s" % (path, e), EXIT_REFUSED)
    return added


def write_profile(path, data, env=None):
    """Write the profile at `path` only when nothing is there (never over a file, a link or a folder): True when
    written. Its folder is made 0700 when missing; the file is 0600. SetupError (refused) with profile_store's sentence
    for settings that don't go together."""
    try:
        return profile_store.create(data, "hayfind setup", path=path, env=_env(env)) is not None
    except profile_store.Refused as e:
        raise SetupError(str(e), EXIT_REFUSED)

# ------------------------------------------------------------------ the launchd jobs


def jobs_package(state, env=None):
    """The package folder the index and freshness jobs run their scripts from: this package where it is, unless
    it is a deploy of this state folder (then through the `code` link, which survives pruning) or sits in a
    folder macOS protects or syncs (then the deployed copy too, which deploy.sh refreshes from here)."""
    pkg = real(PKG)
    if _within(pkg, real(state)) or protected_place(pkg, env):
        return os.path.join(state, "code", "hayfind")
    return str(PKG)


def job_values(kind, state, env=None, prefix=None):
    """The @NAME@ values of one job's template."""
    env = _env(env)
    home = home_dir(env)
    logs = config.log_dir(env)
    v = {"LABEL": labels.label(kind, prefix), "HOME": home,
         "LOG_OUT": os.path.join(logs, "%s.out.log" % LOG_NAMES[kind]),
         "LOG_ERR": os.path.join(logs, "%s.err.log" % LOG_NAMES[kind])}
    if kind in JOB_SCRIPTS:
        v["SCRIPT"] = os.path.join(jobs_package(state, env), "libexec", JOB_SCRIPTS[kind])
        try:
            v["PATH"] = config.effective(config.load(env=env), env)["path"]
        except config.ProfileError:
            v["PATH"] = ":".join(config.BASE_PATH)
    else:
        v["VENV_PYTHON"] = os.path.join(state, "venv", "bin", "python")
        v["HAYFIND_RUN"] = os.path.join(state, "code", "hayfind", "libexec", "hayfind-run")
        v["SOCKET"] = socket_paths(state)[0]
    return v


def _fill(node, values):
    if isinstance(node, dict):
        return {k: _fill(x, values) for k, x in node.items()}
    if isinstance(node, list):
        return [_fill(x, values) for x in node]
    if isinstance(node, str) and len(node) > 2 and node[0] == "@" and node[-1] == "@":
        name = node[1:-1]
        if name not in values:
            raise SetupError("the %s template names @%s@, which setup doesn't fill" % ("launchd", name))
        return values[name]
    return node


def exact_only(env=None):
    """True when the profile in force runs no embedder (tiers.select's exact_only: tier 0, or no usable
    embedder); False when it can't be read or the tier data can't say (as client.server_python takes it)."""
    try:
        from hayfind import tiers
        return bool(tiers.select(config.load(env=_env(env)))["exact_only"])
    except Exception:                                           # noqa: BLE001
        return False


def server_on_system_python(state, env=None):
    """Why the server job runs on /usr/bin/python3 rather than the venv, or None: there is no venv in the state
    folder yet. With a venv it runs the venv whatever the tier, unlike client.server_python's choice for a direct
    server on a profile that runs no embedder: launchd starts the job again as it was rendered after a change of
    tier, while a direct server is started afresh and picks again; a venv server on such a profile answers in exact
    mode and loads nothing."""
    venv = os.path.join(state, "venv", "bin", "python")
    if not os.path.exists(venv):
        return "there is no venv yet (`hayfind setup --venv` makes it)"
    return None


def server_program(args):
    """The program a server job's ProgramArguments run (its hayfind-run): the first argument after the
    interpreter that isn't one of its flags, or None."""
    for a in list(args)[1:]:
        if not str(a).startswith("-"):
            return str(a)
    return None


def render(kind, state, env=None, prefix=None):
    """(label, the job's plist as bytes): launchd/<kind>.plist.in with each whole @NAME@ string filled, and
    non_default_env's variables in EnvironmentVariables. The server job runs its interpreter with -I -B (the
    template's): the venv's Python, or /usr/bin/python3 marked STDLIB_SERVER when server_on_system_python says
    why."""
    if kind not in labels.KINDS:
        raise ValueError("unknown job kind %r" % kind)
    with open(str(TEMPLATES / ("%s.plist.in" % kind)), "rb") as f:
        tpl = plistlib.load(f)
    values = job_values(kind, state, env, prefix)
    d = _fill(tpl, values)
    d.setdefault("EnvironmentVariables", {}).update(non_default_env(env))
    if kind == "server" and server_on_system_python(state, env):
        args = d["ProgramArguments"]
        d["ProgramArguments"] = [SYSTEM_PYTHON] + list(args[1:])         # the template's -I -B stay
        d["EnvironmentVariables"][STDLIB_SERVER] = "1"
    return d["Label"], plistlib.dumps(d, fmt=plistlib.FMT_XML, sort_keys=False)


def render_all(state, env=None, prefix=None):
    """{kind: (label, bytes)} for the three jobs, in labels.KINDS order."""
    return {k: render(k, state, env, prefix) for k in labels.KINDS}


def apply_job_hooks(rendered, hooks, state, env=None):
    """`rendered` ({kind: (label, bytes)}, as render_all gives it) after each setup hook's job() in turn
    (hayfind.hooks.SetupHook), the jobs no hook changed byte for byte as they were. A hook is handed a copy of the
    job, so one that changes what it was given in place and answers None changes nothing; one that answers a dict
    replaces the job. SetupError when a hook fails, answers something other than a dict or None, or the job it
    leaves has another Label."""
    out = {}
    for kind, (label, data) in rendered.items():
        d, changed = None, False
        for h in hooks:
            if h.job is None:
                continue
            if d is None:
                d = plistlib.loads(data)
            try:
                got = h.job(kind, copy.deepcopy(d), state, _env(env))
            except Exception as e:                   # noqa: BLE001 — a plug-in's own failure
                raise SetupError("the setup hook %s failed on the %s job: %s: %s"
                                 % (h.name, kind, type(e).__name__, e))
            if got is None:
                continue
            if not isinstance(got, dict):
                raise SetupError("the setup hook %s answered a %s job that isn't one (%s)"
                                 % (h.name, kind, type(got).__name__))
            if got.get("Label") != label:
                raise SetupError("the setup hook %s changed the %s job's Label (%r, not %r)"
                                 % (h.name, kind, got.get("Label"), label))
            d, changed = got, True
        if not changed:
            out[kind] = (label, data)
            continue
        try:
            out[kind] = (label, plistlib.dumps(d, fmt=plistlib.FMT_XML, sort_keys=False))
        except (TypeError, ValueError, OverflowError) as e:
            raise SetupError("a setup hook left a %s job that isn't a plist: %s" % (kind, e))
    return out


def setup_hooks(prof, env=None):
    """(the setup hooks the profile's plug-in folders declare, problems): hooks.collect("setup", …)."""
    from hayfind import hooks
    return hooks.collect("setup", prof.path_list("plugin_paths", _env(env)))


def check_before_load(found, problems, kinds, state, env=None):
    """SetupError (refused) unless every setup hook lets `kinds` be loaded: a hook that says why not, fails, or
    couldn't be read (problems) refuses the load."""
    if problems:
        raise SetupError("refused: the plug-in folders' setup hooks can't all be read, so nothing is loaded (%s)"
                         % "; ".join(problems), EXIT_REFUSED)
    for h in found:
        if h.before_load is None:
            continue
        try:
            why = h.before_load(list(kinds), state, _env(env))
        except Exception as e:                       # noqa: BLE001 — fail closed: the hook may be the guard
            raise SetupError("refused: the setup hook %s failed (%s: %s), so nothing is loaded"
                             % (h.name, type(e).__name__, e), EXIT_REFUSED)
        if why is not None:
            raise SetupError("refused by the setup hook %s: %s" % (h.name, why), EXIT_REFUSED)


def _write_file(path, data, mode):
    tmp = "%s.tmp.%d" % (path, os.getpid())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_rendered(state, rendered):
    """The rendered jobs in <state>/launchd/<label>.plist (0600), and no other plist there. Never
    ~/Library/LaunchAgents: a plist there loads at the next login, and setup loads nothing it isn't asked to."""
    out = os.path.join(state, "launchd")
    os.makedirs(out, mode=0o700, exist_ok=True)
    os.chmod(out, 0o700)
    paths = {}
    for kind, (label, data) in rendered.items():
        paths[kind] = os.path.join(out, label + ".plist")
        _write_file(paths[kind], data, 0o600)
    for n in os.listdir(out):                         # an earlier render under another prefix
        p = os.path.join(out, n)
        if n.endswith(".plist") and p not in paths.values() and os.path.isfile(p) and not os.path.islink(p):
            os.unlink(p)
    return paths


def agents_dir(env=None):
    return os.path.join(home_dir(env), "Library", "LaunchAgents")


def installed_differs(rendered, env=None):
    """The kinds whose job is installed in ~/Library/LaunchAgents but differs from this render (an older
    interpreter or path), in labels.KINDS order."""
    out = []
    for kind, (label, data) in rendered.items():
        p = os.path.join(agents_dir(env), label + ".plist")
        try:
            with open(p, "rb") as f:
                if f.read() != data:
                    out.append(kind)
        except OSError:
            pass
    return out


# How setup waits for launchd when it loads a job that is loaded already (load_agents, unload_agents). A bootout
# returns while launchd still lists the old job (as SIGTERMed, with its pid) until its process has exited: a server
# with a model loaded takes about 2 s, and launchd kills a job still there once its ExitTimeOut has passed (no job of
# hayfind's sets one; launchd.plist(5) leaves the default system-defined, long 20 s). A bootstrap of the label
# meanwhile fails. Each wait looks at once, then every RELOAD_POLL_S seconds. All the waits for one job (the
# bootout's, the bootstrap's tries, a direct server's leaving) share one deadline, RELOAD_BUDGET_S after the job's
# first look (both values are arguments of the functions, for tests).
RELOAD_BUDGET_S = 30.0
RELOAD_POLL_S = 0.2
NOT_LISTED = 113                     # launchctl print's exit code for a job the domain doesn't list
BOOTSTRAP_TRIES = 4                  # bootstraps of one job, the first included, while it fails as a transient one
# The bootstrap exit codes taken as launchd still letting go of the old job, so tried again within the budget: 5
# only (EIO, "Bootstrap failed: 5: Input/output error", what a bootstrap answered while the old job was listed as
# SIGTERMed after a bootout; no other code has been seen there). A try that fails while launchd lists the job as
# running or not running isn't repeated, since the job isn't going away. Any other code, or a 5 that lasts, is
# reported as it is.
BOOTSTRAP_TRANSIENT = (5,)
STEADY_STATES = ("running", "not running")    # what launchd lists a loaded job as when no change is under way
LOAD_RECORD = ("state", "launchd-load.json")  # in the state folder: what setup's last --load couldn't load, by label
DIRECT_ROUNDS = 3                    # direct servers stop_direct_server asks to leave, one after another, at most


def _job_look(launchctl, label):
    """(rc, state, pid) of `launchctl print gui/<uid>/<label>`: its exit code (0 listed, NOT_LISTED not listed,
    anything else a failure that says neither, 127 included when launchctl couldn't run or took too long), and the
    job's own state and pid when listed, its first `state = ` and `pid = ` lines (the later ones are its sockets'
    and endpoints'); each None when it isn't there."""
    rc, out, _ = _run([launchctl, "print", "gui/%d/%s" % (os.getuid(), label)], timeout=30)
    state = pid = None
    if rc != 0:
        return rc, None, None
    for line in (out or "").splitlines():
        s = line.strip()
        if state is None and s.startswith("state = "):
            state = s.split("=", 1)[1].strip() or None
        elif pid is None and s.startswith("pid = "):
            try:
                pid = int(s.split("=", 1)[1].strip())
            except ValueError:
                pass
    return rc, state, pid


def job_listing(launchctl, label):
    """(listed, state, pid) for the job `label` in this user's gui domain: listed True when `launchctl print` finds
    it (exit 0), False when launchd says it doesn't list it (NOT_LISTED), None when launchctl failed otherwise, so
    it isn't known; state and pid as _job_look reads them."""
    rc, state, pid = _job_look(launchctl, label)
    return (True if rc == 0 else False if rc == NOT_LISTED else None), state, pid


def _steady(state):
    """True for a listed job's state that isn't changing: STEADY_STATES, or no state line at all."""
    return state is None or state in STEADY_STATES


def wait_unlisted(launchctl, label, deadline, poll=RELOAD_POLL_S, steady=False):
    """None once launchd says it no longer lists the job `label` (looked at at once, then every `poll` seconds);
    else (state, pid, rc) as the last look found them, when time.monotonic() reaches `deadline` first, or at once
    when `steady` is set and launchd lists the job in a state that isn't changing (_steady). Only launchd's own
    answer (exit NOT_LISTED) counts as gone: a look that fails otherwise (rc then neither 0 nor NOT_LISTED) is
    looked at again. It never sleeps once the job isn't listed, so a job launchd let go of at once costs one
    `launchctl print`."""
    while True:
        rc, state, pid = _job_look(launchctl, label)
        if rc == NOT_LISTED:
            return None
        if steady and rc == 0 and _steady(state):
            return state, pid, rc
        left = deadline - time.monotonic()
        if left <= 0:
            return state, pid, rc
        time.sleep(min(poll, left))


def _listed_as(state, pid):
    return "%s%s" % (state or "loaded", " (pid %d)" % pid if pid else "")


def _same_path(a, b):
    """True when `a` is an absolute path that resolves to where `b` does."""
    return isinstance(a, str) and a.startswith("/") and os.path.realpath(a) == os.path.realpath(b)


def direct_socket(state):
    return socket_paths(state)[1]


_PIDINFO_BSD, _BSDINFO_SIZE, _ZOMBIE = 3, 136, 5    # libproc's PROC_PIDTBSDINFO, sizeof(proc_bsdinfo), SZOMB
_COMM_AT, _COMM_LEN = 48, 16                         # proc_bsdinfo's pbi_comm: the file name a process runs, cut
_CTL_KERN, _KERN_ARGMAX, _KERN_PROCARGS2 = 1, 8, 49
SHELLS = ("sh", "bash", "dash", "zsh")               # what /bin/sh runs as (its pbi_comm): client.spawn_direct's shell


def process_args(pid):
    """(uid, argv) of the live process `pid`, as the kernel has them: its owner from libproc's proc_pidinfo
    (PROC_PIDTBSDINFO) and its arguments, each one whole, from sysctl's KERN_PROCARGS2. None when the process is
    gone or a zombie (proc_pidinfo then fails, or its status is SZOMB), belongs to another user (whose arguments the
    kernel doesn't hand over), or can't be read at all. Neither signals nor runs anything: /bin/ps is setuid, so a
    sandboxed process couldn't run it, and it joins the arguments with spaces."""
    import ctypes
    import struct
    try:
        libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
        info = libc.proc_pidinfo
        info.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
        info.restype = ctypes.c_int
        ctl = libc.sysctl
        ctl.argtypes = [ctypes.POINTER(ctypes.c_int), ctypes.c_uint, ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t),
                        ctypes.c_void_p, ctypes.c_size_t]
        ctl.restype = ctypes.c_int
        buf = ctypes.create_string_buffer(_BSDINFO_SIZE)
        if info(pid, _PIDINFO_BSD, 0, buf, _BSDINFO_SIZE) != _BSDINFO_SIZE:
            return None
        status, _, got, _, uid = struct.unpack_from("=5I", buf.raw, 4)   # pbi_status, xstatus, pid, ppid, uid
        if got != pid or status == _ZOMBIE:
            return None
        argmax = ctypes.c_int(0)
        size = ctypes.c_size_t(ctypes.sizeof(argmax))
        if ctl((ctypes.c_int * 2)(_CTL_KERN, _KERN_ARGMAX), 2, ctypes.byref(argmax), ctypes.byref(size), None, 0):
            return None
        args = ctypes.create_string_buffer(max(argmax.value, 4096))
        size = ctypes.c_size_t(len(args))
        if ctl((ctypes.c_int * 3)(_CTL_KERN, _KERN_PROCARGS2, pid), 3, args, ctypes.byref(size), None, 0):
            return None
    except (OSError, AttributeError, ValueError, TypeError, struct.error):
        return None
    raw = args.raw[:size.value]
    if len(raw) < 4:
        return None
    argc = struct.unpack_from("=i", raw, 0)[0]
    rest = raw[4:]
    i = rest.find(b"\0")                                 # the executable's path, then NUL padding, then argv
    if i < 0:
        return None
    while i < len(rest) and rest[i:i + 1] == b"\0":
        i += 1
    argv = rest[i:].split(b"\0")
    if argc < 1 or len(argv) < argc:
        return None
    return uid, [os.fsdecode(a) for a in argv[:argc]]


def _only_flags(args):
    """True when each of `args`, what stands between the interpreter and the program, is an option of the
    interpreter's that neither runs code nor names what to run in the program's place: never "-" (a program read
    from stdin), -c or -m, whether alone or joined to other one-letter options or to their own argument (-c<code>,
    -Ic<code>, -IBm<module>); never anything that isn't an option. In a run of one-letter options, what follows -W
    or -X is that option's own argument (-Wignore::DeprecationWarning), and "--" may come only last."""
    for i, a in enumerate(args):
        if a == "--":
            if i != len(args) - 1:
                return False
            continue
        if a.startswith("--"):
            continue
        if not a.startswith("-") or a == "-":
            return False
        for ch in a[1:]:
            if ch in "cm":
                return False
            if ch in "WX":
                break
    return True


def _direct_argv(argv, sock):
    """True when `argv` is the command line client.spawn_direct starts a direct server of the socket `sock` with:
    `<python> [its flags] <...>/hayfind-run server serve --bind <sock>`, with only options that run nothing else
    before the program (_only_flags), the last argument resolving to `sock`."""
    if len(argv) < 6 or argv[-4:-1] != ["server", "serve", "--bind"]:
        return False
    if not os.path.basename(argv[0]).lower().startswith("python") or os.path.basename(argv[-5]) != "hayfind-run":
        return False
    return _only_flags(argv[1:-5]) and _same_path(argv[-1], sock)


def _spawn_shell(argv, sock):
    """True when `argv` is the /bin/sh client.spawn_direct starts such a server with, before it has become the
    server: `/bin/sh -c <its script> sh <the server's command line>` (_direct_argv)."""
    return len(argv) > 4 and os.path.basename(argv[0]) == "sh" and argv[1] == "-c" and _direct_argv(argv[4:], sock)


def direct_server_process(pid, sock):
    """True when process `pid` is a direct server of the state folder whose direct socket is `sock`: alive (not a
    zombie), this user's, and started as client.spawn_direct starts one, `<python> [its flags] <...>/hayfind-run
    server serve --bind <sock>`, that last argument resolving to `sock` (process_args: the arguments as the kernel
    has them; _direct_argv). Only options that run nothing else may stand before the program: with -c or -m (or
    either joined to its flag or code, as in -c<code> or -Ic<code>), or "-", the interpreter runs other code and
    never the program, so such a process isn't one. Never signals it; this process itself never counts."""
    if type(pid) is not int or pid <= 1 or pid == os.getpid():
        return False
    got = process_args(pid)
    if got is None or got[0] != os.getuid():
        return False
    return _direct_argv(got[1], sock)


def _user_processes():
    """[(pid, name)] of this user's live processes but this one, as libproc lists them: proc_listallpids, then each
    one's proc_pidinfo (PROC_PIDTBSDINFO) for its owner, its status (a zombie is left out) and its name (pbi_comm,
    the file name it runs, cut to 16 bytes). [] when the list can't be read. Reads; signals and runs nothing."""
    import ctypes
    import struct
    out = []
    try:
        libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
        listall = libc.proc_listallpids
        listall.argtypes = [ctypes.c_void_p, ctypes.c_int]
        listall.restype = ctypes.c_int
        info = libc.proc_pidinfo
        info.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
        info.restype = ctypes.c_int
        n = listall(None, 0)
        if n <= 0:
            return []
        pids = (ctypes.c_int * (n + 256))()            # room for the processes started since
        n = listall(pids, ctypes.sizeof(pids))
        buf = ctypes.create_string_buffer(_BSDINFO_SIZE)
        me, uid = os.getpid(), os.getuid()
        for pid in pids[:max(0, n)]:
            if pid <= 1 or pid == me or info(pid, _PIDINFO_BSD, 0, buf, _BSDINFO_SIZE) != _BSDINFO_SIZE:
                continue
            status, _, got, _, owner = struct.unpack_from("=5I", buf.raw, 4)
            if got == pid and status != _ZOMBIE and owner == uid:
                out.append((pid, os.fsdecode(buf.raw[_COMM_AT:_COMM_AT + _COMM_LEN].split(b"\0", 1)[0])))
    except (OSError, AttributeError, ValueError, TypeError, struct.error):
        return []
    return out


def starting_direct_servers(state, env=None):
    """(servers, shells): the pids of this user's processes that run this state folder's direct server's command
    line (direct_server_process: one still starting, before it has taken run/server.lock and written its record,
    or one that never writes it), and of the shells client.spawn_direct starts one with that haven't become it yet
    (_spawn_shell). Only Python and shell processes (by name) have their arguments read. Reads; signals nothing.
    Under the test hooks a process whose socket argument lies, by its text alone, in the account's own state
    folder (~/.hayfind, or where it leads) is passed over before anything of that path is looked at."""
    sock = direct_socket(state)
    live = ()
    if is_fake(env):
        own = os.path.join(account_home(), ".hayfind")
        live = tuple(sorted({os.path.normpath(p).lower() for p in (own, real(own))}))
    uid = os.getuid()
    servers, shells = [], []
    for pid, name in _user_processes():
        name = name.lower()
        shell = name in SHELLS
        if not (shell or name.startswith("python")):
            continue
        got = process_args(pid)
        if got is None or got[0] != uid or not got[1]:
            continue
        argv = got[1]
        last = os.path.normpath(argv[-1]).lower()
        if any(last == f or last.startswith(f + "/") for f in live):
            continue
        if shell and _spawn_shell(argv, sock):
            shells.append(pid)
        elif not shell and _direct_argv(argv, sock):
            servers.append(pid)
    return servers, shells


def _server_record(state):
    """The state folder's run/server.json as a dict (what a running server wrote once it held run/server.lock:
    pid, mode, sock, started, tree_hash; it removes the file before it lets go), else None."""
    try:
        with open(os.path.join(state, "run", "server.json"), encoding="utf-8") as f:
            d = json.loads(f.read(65536))
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def direct_server(state):
    """This state folder's direct server, as its run/server.json names it ({"pid", "mode", "sock", ...}), when that
    record is a bind-mode one for this folder's run/server-direct.sock and its pid is still that server
    (direct_server_process); else None. The server writes the record only once it holds run/server.lock and removes
    it before it lets go, so the server it names holds the lock. Reads; changes nothing."""
    d = _server_record(state)
    sock = direct_socket(state)
    if not d or d.get("mode") != "bind" or not _same_path(d.get("sock"), sock):
        return None
    return d if direct_server_process(d.get("pid"), sock) else None


def server_lock_free(state):
    """True when no process holds the state folder's run/server.lock: taken and let go at once, as the client tells
    it (client.server_lock_free); a lock file that isn't there is free. Never makes the file."""
    try:
        fd = os.open(os.path.join(state, "run", "server.lock"), os.O_RDONLY)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as e:
        return e.errno not in (errno.EWOULDBLOCK, errno.EAGAIN)
    finally:
        os.close(fd)                                     # closing lets go of the moment's lock
    return True


def _lock_holder(state):
    """Who holds run/server.lock now: None (no one), "launchd" (a launchd server, as run/server.json says), "direct"
    (a direct server of this folder, direct_server) or "unknown" (a holder that hasn't written its record yet, or
    one that doesn't)."""
    if server_lock_free(state):
        return None
    d = _server_record(state)
    if d and d.get("mode") == "launchd":
        return "launchd"
    return "direct" if direct_server(state) else "unknown"


def stop_direct_server(state, deadline=None, poll=RELOAD_POLL_S, env=None, say=print, unnamed=True):
    """Asks this state folder's direct server to leave and waits until it has, first waiting for one a search is
    still starting. None when there is none (or it has gone and run/server.lock is free, or held by launchd's
    server); else what stands in the way. A direct server is one a search started itself (client.spawn_direct)
    while the server job wasn't loaded, a bootout's gap included; it holds run/server.lock, and every server launchd
    starts meanwhile finds the lock held and leaves at once ("already running"), so a search through launchd fails
    until the direct one goes. It is asked with SIGTERM, on which a server answers the search it is on, lets go of
    the lock and exits; one a search started meanwhile is asked too (DIRECT_ROUNDS).

    One a search has only just started takes the lock and writes run/server.json a moment later (a real one about
    0.14 s after its start, its imports first), so a look right after the bootstrap finds no record. So while a
    process runs this folder's direct server's command line without a record naming it, or the shell
    client.spawn_direct starts one with hasn't become it yet (starting_direct_servers), or run/server.lock is held
    by a process neither launchd's record nor a direct server's names (_lock_holder "unknown"), this waits, and
    asks the server once its record is there: a server sets up its answer to SIGTERM only after writing its record,
    so one signalled before would die at once and fail the search that started it. Every wait here ends at
    `deadline` (a time.monotonic() value; by default RELOAD_BUDGET_S from now), which load_agents makes the job's
    own, so the rounds and both of its calls for one job share the budget the bootout's wait and the bootstrap's
    tries use; it looks every `poll` seconds. What is still starting, or still holds the lock unnamed, at the
    deadline is a problem naming it and what to run. With `unnamed` False (load_agents' look before the bootstrap)
    a lock holder nothing names, with nothing starting, isn't waited for: it would hold the bootstrap back for the
    whole budget, and the look after the bootstrap waits for it and names it. Nothing waits when nothing is there
    or starting: a look reads run/server.json, tries the lock and reads the command lines of this user's Python and
    shell processes. A search that has found the job not loaded but hasn't started its server yet when this looks
    (the client's own few milliseconds) isn't seen; doctor fails the server job's row once such a server holds the
    lock.

    Only a process direct_server names is ever signalled: the pid this folder's run/server.json records for a
    bind-mode server of its own run/server-direct.sock, looked at again just before, alive, this user's and running
    `hayfind-run server serve --bind` on that socket, with no code run before the program (direct_server_process).
    So another state folder's server (another install, a test home) is never stopped, it serves other searches; a
    pid the record still names after its server died and the system gave to another program is never signalled,
    since its command line differs; and launchd's own server (`serve --launchd`, recorded as mode launchd) is never
    signalled, it is launchd's to start and stop. A process still starting, one that never writes its record, a
    shell that starts one and a lock holder nothing names are only waited for. Under the test hooks the account's
    own state folder (~/.hayfind of the account) is never looked at at all."""
    if is_fake(env) and _within(real(state), real(os.path.join(account_home(), ".hayfind"))):
        return None
    if deadline is None:
        deadline = time.monotonic() + RELOAD_BUDGET_S
    sock = direct_socket(state)
    asked = 0
    told = False
    while True:
        found = direct_server(state)
        if found is not None:
            pid = found["pid"]
            if asked >= DIRECT_ROUNDS:
                return ("searches keep starting direct servers of this state folder (%d asked to leave, pid %d now): "
                        "run `hayfind setup --load server` again once no search is running" % (asked, pid))
            try:
                os.kill(pid, signal.SIGTERM)
            except ProcessLookupError:
                continue
            except OSError as e:
                return ("a direct server (pid %d) of this state folder holds run/server.lock and can't be asked to "
                        "leave (%s): launchd's server can't start until it has gone; stop it with `kill %d`"
                        % (pid, e, pid))
            asked += 1
            say("  asked the direct server (pid %d) to leave: it held run/server.lock, which launchd's server needs"
                % pid)
            why = _wait_direct_gone(state, pid, sock, deadline, poll)
            if why:
                return why
            continue
        servers, shells = starting_direct_servers(state, env)
        holder = _lock_holder(state)
        if not servers and not shells and (holder in (None, "launchd") or holder == "unknown" and not unnamed):
            return None
        now = time.monotonic()
        if now >= deadline:
            return _starting_problem(state, servers, shells)
        if (servers or shells) and not told:
            say("  waiting for %s to take run/server.lock, so as to ask it to leave"
                % ("the direct server a search is starting (pid %d)" % servers[0] if servers else
                   "the direct server a search is starting (its shell, pid %d)" % shells[0]))
            told = True
        time.sleep(max(0.0, min(poll, deadline - now)))


def _wait_direct_gone(state, pid, sock, deadline, poll):
    """None once the direct server `pid`, asked to leave, has gone and run/server.lock is free or held by a server
    that recorded itself; else, at `deadline`, what still stands in the way."""
    asked = time.monotonic()
    while True:
        there = direct_server_process(pid, sock)
        holder = None if there else _lock_holder(state)
        if not there and holder != "unknown":
            return None                                  # gone; the lock free, launchd's, or a new direct server's
        now = time.monotonic()
        if now >= deadline:
            if there:
                return ("the direct server (pid %d) of this state folder still holds run/server.lock %.1f s after "
                        "it was asked to leave, when setup's wait for this job ran out (it answers the search it is "
                        "on first): until it has gone, launchd's server leaves at once and searches through it fail; "
                        "once `hayfind doctor` no longer names it, all is well (or stop it with `kill %d`)"
                        % (pid, now - asked, pid))
            return ("run/server.lock is still held %.1f s after the direct server (pid %d) was asked to leave, by a "
                    "process run/server.json doesn't name: %s" % (now - asked, pid, _lock_hint(state)))
        time.sleep(max(0.0, min(poll, deadline - now)))


def _lock_hint(state):
    import shlex
    return ("`lsof %s` names it; once it has let go, run `hayfind setup --load server` again"
            % shlex.quote(os.path.join(state, "run", "server.lock")))


def _starting_problem(state, servers, shells):
    """What stood in the way when the deadline came with nothing a direct server's record names (stop_direct_server):
    a direct server still starting, the shell starting one, or a lock holder nothing names."""
    if servers:
        pid = servers[0]
        return ("a direct server (pid %d) of this state folder, which a search started while the server job wasn't "
                "loaded, hadn't recorded itself in run/server.json when setup's wait for this job ran out, so it "
                "wasn't asked to leave: while it holds run/server.lock, launchd's server leaves at once and searches "
                "through it fail; stop it with `kill %d`, or run `hayfind setup --load server` again once `hayfind "
                "doctor` names it" % (pid, pid))
    if shells:
        return ("a search was still starting a direct server of this state folder (pid %d, the shell that starts it) "
                "when setup's wait for this job ran out: once it holds run/server.lock, launchd's server leaves at "
                "once and searches through it fail; when `hayfind doctor` names it, run `hayfind setup --load server` "
                "again" % shells[0])
    return ("run/server.lock is held by a process that is neither launchd's server nor a direct server of this state "
            "folder (run/server.json names none of those) when setup's wait for this job ran out: launchd's server "
            "leaves at once while it is held, so searches through it fail; %s" % _lock_hint(state))


def boot_time():
    """When this Mac last started, as a Unix time (sysctl kern.boottime), or None when it can't be read."""
    import ctypes
    import struct
    try:
        libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
        byname = libc.sysctlbyname
        byname.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p,
                           ctypes.c_size_t]
        byname.restype = ctypes.c_int
        buf = ctypes.create_string_buffer(16)                   # struct timeval: tv_sec, tv_usec
        size = ctypes.c_size_t(len(buf))
        if byname(b"kern.boottime", buf, ctypes.byref(size), None, 0) or size.value < 8:
            return None
        sec = struct.unpack_from("=q", buf.raw, 0)[0]
    except (OSError, AttributeError, ValueError, TypeError, struct.error):
        return None
    return float(sec) if sec > 0 else None


def _recorded_at(entry):
    """An entry's "at" (note_loads' UTC stamp) as a Unix time, None when it has none that reads."""
    import calendar
    try:
        return float(calendar.timegm(time.strptime(entry.get("at"), "%Y-%m-%dT%H:%M:%SZ")))
    except (TypeError, ValueError):
        return None


def load_record(state):
    """{label: the problem setup's last --load had with that job} from the state folder's LOAD_RECORD; {} when
    there is none or it can't be read. setup writes a job's entry when its load fails and drops it once a load of
    it succeeds or --unload has taken the job out; doctor reads it, so a job launchd lists after a failed bootstrap
    isn't taken as loaded anew. An entry written before this Mac last started is left out: launchd has loaded
    every installed plist at the login since, so what it holds is the plist setup wrote, not the old job."""
    try:
        with open(os.path.join(state, *LOAD_RECORD), encoding="utf-8") as f:
            d = json.loads(f.read(1 << 20))
    except (OSError, ValueError):
        return {}
    if not isinstance(d, dict):
        return {}
    boot = boot_time()
    out = {}
    for k, v in d.items():
        if not (isinstance(k, str) and isinstance(v, dict) and isinstance(v.get("problem"), str)):
            continue
        at = _recorded_at(v)
        if boot is not None and at is not None and at < boot:
            continue
        out[k] = v["problem"]
    return out


def note_loads(state, outcome):
    """Writes each job's outcome ({label: problem or None}) into LOAD_RECORD: a failed one's problem and time, a
    loaded one's entry dropped; the file goes when no entry is left. Nothing is written when nothing changes, so a
    load that succeeds where none failed before leaves the state folder as it was. Best effort: a record that
    can't be written changes nothing else."""
    path = os.path.join(state, *LOAD_RECORD)
    try:
        with open(path, encoding="utf-8") as f:
            d = json.loads(f.read(1 << 20))
        d = d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        d = {}
    before = json.dumps(d, sort_keys=True)
    for label, problem in outcome.items():
        if problem is None:
            d.pop(label, None)
        else:
            if problem.startswith(label + ": "):
                problem = problem[len(label) + 2:]
            d[label] = {"problem": problem, "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    if json.dumps(d, sort_keys=True) == before:
        return
    try:
        if not d:
            os.unlink(path)
            return
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        _write_file(path, (json.dumps(d, indent=1, sort_keys=True) + "\n").encode("utf-8"), 0o600)
    except OSError:
        pass


def bootstrap_job(launchctl, label, dest, deadline, poll=RELOAD_POLL_S):
    """(rc, what launchctl said) of `launchctl bootstrap gui/<uid> <dest>`, tried again while it fails with a
    BOOTSTRAP_TRANSIENT code, up to BOOTSTRAP_TRIES times in all and until time.monotonic() reaches `deadline`:
    before each new try, until launchd says it no longer lists the job (wait_unlisted), then a pause of `poll`
    seconds times the tries so far. A failure while launchd lists the job as running or not running (loaded, by
    another load that came first, and not going away) is answered at once, with no wait; a lasting failure comes
    back as the last try's answer."""
    domain = "gui/%d" % os.getuid()
    tries = 0
    while True:
        tries += 1
        rc, out, err = _run([launchctl, "bootstrap", domain, dest], timeout=60)
        said = (err or out or "").strip()[-200:]
        if rc == 0 or rc not in BOOTSTRAP_TRANSIENT or tries >= BOOTSTRAP_TRIES or time.monotonic() >= deadline:
            return rc, said
        if wait_unlisted(launchctl, label, deadline, poll, steady=True) is not None:
            return rc, said
        time.sleep(max(0.0, min(poll * tries, deadline - time.monotonic())))


def load_agents(kinds, rendered, state, launchctl, env=None, say=print, budget=None, poll=None):
    """Install each job of `kinds` into ~/Library/LaunchAgents and bootstrap it. The server's socket folder exists
    before it is bootstrapped. Returns the problems.

    A job launchd lists already is booted out first, and bootstrapped only once launchd says it no longer lists it
    (wait_unlisted; a `launchctl print` that fails otherwise doesn't count as gone): a bootout returns while the old
    job's process is still exiting (a server with a model loaded takes about 2 s), and a bootstrap in that gap
    fails (exit 5) and leaves the job unloaded. A job still listed after `budget` seconds (RELOAD_BUDGET_S) is a
    problem naming its state and what to run. The bootstrap itself is tried again on an exit code launchd gives
    while it still lets go of a job (bootstrap_job); any other failure is reported as launchctl said it. For the
    server job, a direct server of this state folder is asked to leave (stop_direct_server) just before the
    bootstrap and once more after it, since one a search started in the gap would keep launchd's server out of
    run/server.lock; one still starting then (it takes the lock and writes its record a moment after its start) is
    waited for and asked once its record is there. Every wait for one job (the bootout's, the bootstrap's tries,
    the direct servers') ends at the same deadline, `budget` seconds after its first look. Nothing waits where
    nothing is going away: a job launchd doesn't list is bootstrapped at once, one it lets go of at once costs one
    `launchctl print`, and with no direct server there or starting, each look for one reads run/server.json, tries
    run/server.lock and reads this user's Python and shell processes' command lines, with no pause. Each job's
    outcome goes into the state folder's LOAD_RECORD (note_loads), which doctor reads. `poll` defaults to
    RELOAD_POLL_S."""
    budget = RELOAD_BUDGET_S if budget is None else budget
    poll = RELOAD_POLL_S if poll is None else poll
    problems = []
    outcome = {}
    la = agents_dir(env)
    os.makedirs(la, exist_ok=True)
    run = os.path.join(state, "run")
    os.makedirs(run, mode=0o700, exist_ok=True)
    os.chmod(run, 0o700)
    domain = "gui/%d" % os.getuid()
    again = "hayfind setup --load %s" % ("server" if list(kinds) == ["server"] else "all")
    for kind in kinds:
        label, data = rendered[kind]
        dest = os.path.join(la, label + ".plist")
        _write_file(dest, data, 0o644)
        t0 = time.monotonic()
        deadline = t0 + budget
        why = None
        if job_listing(launchctl, label)[0]:
            rc, _, _ = _run([launchctl, "bootout", "%s/%s" % (domain, label)], timeout=60)
            left = wait_unlisted(launchctl, label, deadline, poll)
            out_rc = " (launchctl bootout exited %d)" % rc if rc != 0 else ""
            if left is not None and left[2] == 0:
                why = ("%s: launchd still lists the old job as %s %g s after the bootout%s, so it isn't loaded "
                       "again: once `launchctl print %s/%s` no longer finds it (or its process has ended), run `%s`"
                       % (label, _listed_as(left[0], left[1]), budget, out_rc, domain, label, again))
            elif left is not None:
                why = ("%s: `launchctl print %s/%s` exited %d, not saying whether launchd still lists the old job, "
                       "for %g s after the bootout%s, so it isn't loaded again: once it no longer finds the job, run "
                       "`%s`" % (label, domain, label, left[2], budget, out_rc, again))
            elif time.monotonic() - t0 >= poll:
                say("  waited %.1f s for launchd to let go of the old %s" % (time.monotonic() - t0, label))
        in_way = None
        if why is None and kind == "server":
            in_way = stop_direct_server(state, deadline, poll, env, say, unnamed=False)
            if in_way:
                problems.append("%s: %s" % (label, in_way))
        if why is None:
            rc, said = bootstrap_job(launchctl, label, dest, deadline, poll)
            if rc == 0:
                say("  loaded %s" % label)
                if kind == "server" and not in_way:            # one already named isn't asked twice
                    in_way = stop_direct_server(state, deadline, poll, env, say)
                    if in_way:
                        problems.append("%s: %s" % (label, in_way))
            else:
                why = "%s: launchctl bootstrap exited %d %s" % (label, rc, said)
        if why:
            problems.append(why)
        outcome[label] = why
    note_loads(state, outcome)
    return problems


def unload_agents(state, launchctl, env=None, prefix=None, say=print, budget=None, poll=None):
    """Boot out the three jobs, and a one-shot one that is still there (labels.ONE_SHOT), and remove their plists from
    ~/Library/LaunchAgents; the state folder stays. Each bootout is followed until launchd says it no longer lists the
    job (wait_unlisted, `budget` seconds at most, as load_agents does), so a job said to be booted out is gone, and one
    launchd let go of though its bootout exited non-zero counts as booted out. One still listed (or one `launchctl
    print` can't tell about) is a problem, and its plist stays. A job taken out has its entry in LOAD_RECORD dropped
    (note_loads): no load of it is pending."""
    budget = RELOAD_BUDGET_S if budget is None else budget
    poll = RELOAD_POLL_S if poll is None else poll
    problems = []
    outcome = {}
    domain = "gui/%d" % os.getuid()
    for label in labels.all_labels(prefix) + labels.one_shot_labels(prefix):
        if job_listing(launchctl, label)[0]:
            rc, out, err = _run([launchctl, "bootout", "%s/%s" % (domain, label)], timeout=60)
            left = wait_unlisted(launchctl, label, time.monotonic() + budget, poll)
            if left is not None:
                problems.append("%s: launchctl bootout exited %d" % (label, rc) if rc != 0 else
                                "%s: launchd still lists it as %s %g s after the bootout"
                                % (label, _listed_as(left[0], left[1]), budget) if left[2] == 0 else
                                "%s: `launchctl print %s/%s` exited %d, not saying whether launchd still lists it, "
                                "for %g s after the bootout" % (label, domain, label, left[2], budget))
                continue
            say("  booted out %s" % label)
        p = os.path.join(agents_dir(env), label + ".plist")
        if os.path.lexists(p):
            os.unlink(p)
            say("  removed %s" % p)
        outcome[label] = None
    note_loads(state, outcome)
    return problems

# ------------------------------------------------------------------ Full Disk Access


def fda_text(state, index_label):
    """What Full Disk Access means for hayfind, how to grant it, and how to prove it from launchd."""
    return "\n".join((
        "Full Disk Access: none is needed by default.",
        "  Conversations in ~/.claude and folders outside the places macOS protects are read without it. A",
        "  protected source (~/Documents, ~/Desktop, ~/Downloads, iCloud Drive, Notes, Reminders) reads as",
        "  denied in `hayfind status` and `hayfind doctor` until it is granted, and nothing of it is deleted.",
        "  To index those places, grant it to /bin/bash, the program launchd starts the index job with:",
        "    1. Open System Settings > Privacy & Security > Full Disk Access.",
        "    2. Click +, press Command-Shift-G, type /bin/bash, click Open, and make sure its switch is on.",
        "  Know what that grants: every bash script launchd starts, or an app runs through bash, can then read",
        "  every file on this Mac. A narrower helper app is planned.",
        "  Prove it from launchd, never from a terminal (a terminal run uses the terminal's own permission):",
        "    echo verify > %s" % os.path.join(state, "run", "manual-run"),
        "    launchctl kickstart -k gui/%d/%s" % (os.getuid(), index_label),
        "  When that run has ended, `hayfind status` shows access ok for every protected source you chose, and",
        "  ~/Library/Logs/hayfind/launchd.err.log holds no 'Operation not permitted' and no EX_CONFIG. A",
        "  source still denied: switch /bin/bash off and on again in that list, then prove it again.",
    ))

# ------------------------------------------------------------------ the steps


def make_state(state, tmutil, say=print):
    """The state folder, 0700, excluded from Time Machine before anything lands in it (refused when the
    exclusion doesn't take), then its folders, each 0700."""
    if not os.path.isdir(state):
        os.makedirs(os.path.dirname(state) or "/", exist_ok=True)
        os.mkdir(state, 0o700)
    os.chmod(state, 0o700)
    rc, _, err = _run([tmutil, "addexclusion", state], timeout=60)
    if rc != 0:
        raise SetupError("tmutil addexclusion failed (exit %d): refusing to put private text in %s" % (rc, state),
                         EXIT_REFUSED)
    rc, out, _ = _run([tmutil, "isexcluded", state], timeout=60)
    if "[Excluded]" not in out:
        raise SetupError("tmutil says %s is not excluded from Time Machine: refusing to continue" % state,
                         EXIT_REFUSED)
    say("  excluded from Time Machine")
    for d in STATE_DIRS:
        p = os.path.join(state, d)
        os.makedirs(p, mode=0o700, exist_ok=True)
        os.chmod(p, 0o700)


def check_state_place(state, env=None):
    """SetupError (refused) for a state folder that can't be used where it is (state_place_problem), or with a
    socket path that is too long."""
    bad = state_place_problem(state, env)
    if bad and bad[0] == "state_synced":
        raise SetupError("refused: %s; put it outside any synced folder (HAYFIND_HOME)" % bad[1], EXIT_REFUSED)
    if bad:
        raise SetupError("refused: %s; give it a folder of its own, such as ~/.hayfind (HAYFIND_HOME)" % bad[1],
                         EXIT_REFUSED)
    n = socket_too_long(state)
    if n:
        raise SetupError("refused: the state folder's socket path would be %d bytes, over %d; choose a shorter "
                         "HAYFIND_HOME" % (n, SOCKET_MAX), EXIT_REFUSED)

# ------------------------------------------------------------------ the GPU lock folder


def lock_dir(prof, env=None):
    """The GPU lock folder the profile `prof` names, spelled as common.GPU_DIR spells it (gpu.lock_dir expanded, as
    a Path writes it: a `..` stays, so setup makes the folders the lock's own path goes through), or None when it
    names none: the lock is then in the state folder's run/, which make_state makes."""
    v = config.effective(prof, _env(env)).get("gpu.lock_dir")
    return str(Path(v)) if v else None


def other_homes(env=None):
    """The other accounts' home folders, resolved: each account's from uid 500 up, and each folder in /Users but
    Shared, less this one's ($HOME and the account's own) and any holding them."""
    own = [real(h) for h in (home_dir(env), account_home()) if h]
    found = set()
    try:
        for pw in pwd.getpwall():
            if 500 <= pw.pw_uid < 0x7FFFFFFF and pw.pw_dir and pw.pw_dir != "/":
                found.add(real(pw.pw_dir))
    except (KeyError, OSError):
        pass
    try:
        for n in os.listdir(USERS):
            if not n.startswith(".") and n not in SHARED_USERS and os.path.isdir(os.path.join(USERS, n)):
                found.add(real(os.path.join(USERS, n)))
    except OSError:
        pass
    return sorted(h for h in found if not any(_within(o, h) for o in own))


def lock_dir_problem(path, env=None):
    """Why the GPU lock folder `path` may not be made or used where it is, or None: it is a home folder or holds
    one (setup would make it 0700), it lies in another account's home folder or in a system folder
    (SYSTEM_FOLDERS), or, under the test hooks, in the account's own home outside HOME. Compared resolved (links,
    then each `..`, as the kernel walks the path once its missing folders are made), as the volume compares
    names."""
    p = real(path)
    h = holds_home(p, env)
    if h:
        return "it is the home folder %s or holds it" % h
    for o in other_homes(env):
        if _within(p, o):
            return "it is in %s, another account's home folder" % o
    for top, allowed in SYSTEM_FOLDERS:
        if _within(p, top) and not any(_within(p, a) for a in allowed):
            return "it is in %s, a system folder" % top
    if is_fake(env) and _within(p, real(account_home())) and not _within(p, real(home_dir(env))):
        return "the test hooks (HAYFIND_FAKE_MODELS=1) never make a folder in the account's own home outside HOME"
    return None


def check_lock_dir(path, env=None):
    """SetupError (refused) when lock_dir_problem refuses the GPU lock folder `path`."""
    why = lock_dir_problem(path, env)
    if why:
        raise SetupError("refused: the profile's gpu.lock_dir %s can't hold the GPU lock: %s; name a folder of your "
                         "own, or leave gpu.lock_dir out (the lock is then in the state folder's run/)" % (path, why),
                         EXIT_REFUSED)


def shared_lock_dir(path):
    """Why the existing GPU lock folder `path` is shared with other accounts, or None: another account owns it, or
    its group or everyone may write in it (a sticky folder such as /tmp too), so another account could take the
    lock or plant the files gpu.py writes there (gpu.lock, gpu.owner.json, yield.request). Read only (stat)."""
    try:
        st = os.stat(path)
    except OSError:
        return None
    if st.st_uid != os.getuid():
        return "is owned by another account (uid %d)" % st.st_uid
    if st.st_mode & 0o022:
        return "is writable by other accounts (mode %04o)" % (st.st_mode & 0o7777)
    return None


def _check_lock_dir_there(path, what):
    """The problem with the GPU lock folder `path` that is there, or None: checked, never changed."""
    if not os.access(path, os.W_OK | os.X_OK):
        return "%s isn't writable by this account, so every search by meaning fails" % what
    lock = os.path.join(path, "gpu.lock")
    if os.path.lexists(lock) and not os.access(lock, os.R_OK | os.W_OK):
        return "%s holds a gpu.lock this account can't open, so every search by meaning fails" % what
    shared = shared_lock_dir(path)
    if shared:
        return ("%s %s: another account could take the GPU lock or plant its files; `chmod 700` it, or name a "
                "folder of your own in gpu.lock_dir" % (what, shared))
    return None


def make_lock_dir(path, say=print):
    """The GPU lock folder `path` made 0700, with each missing folder its path goes through (each 0700); one that
    is there is checked, never changed. Returns None, or the problem: something there that isn't a folder, a
    folder or lock file this account can't write, a folder other accounts own or may write in (shared_lock_dir),
    or a folder that can't be made. Every search by meaning and the index job's embed step take the lock there
    (gpu.py), through this same path."""
    what = "the GPU lock folder %s (the profile's gpu.lock_dir)" % path
    made = []
    if not os.path.isdir(path):
        missing, p = [], path
        while not os.path.lexists(p) and os.path.dirname(p) != p:
            missing.append(p)
            p = os.path.dirname(p)
        if not os.path.isdir(p):
            return "%s can't be made: %s is there and isn't a folder" % (what, p)
        try:
            for d in reversed(missing):         # a `..` in the path is a folder that is there by then: left alone
                try:
                    os.mkdir(d, 0o700)
                except FileExistsError:
                    if not os.path.isdir(d):
                        raise
                    continue
                os.chmod(d, 0o700)
                made.append(d)
        except OSError as e:
            return "%s can't be made (%s), so every search by meaning fails" % (what, e.strerror or e)
        if not os.path.isdir(path):
            return "%s can't be made: it still isn't a folder after making %s" % (what, ", ".join(made) or "nothing")
    if path not in made:
        why = _check_lock_dir_there(path, what)
        if why:
            return why
        say("  GPU lock folder %s: there%s" % (path, ", after making %d missing folder(s) its path goes through"
                                                 % len(made) if made else ""))
        return None
    above = len(made) - 1
    say("  GPU lock folder %s: made (0700%s)" % (path, ", with %d missing folder(s) above it" % above
                                                  if above else ""))
    return None


def deploy(env=None):
    """deploy.sh from this package: (exit code, its output). It records the package's git commit when the
    package sits in a git work tree (_HAYFIND_DEPLOY_GIT: setup runs from a terminal, never from a job)."""
    env = dict(_env(env))
    env["_HAYFIND_DEPLOY_GIT"] = "1"
    try:
        r = subprocess.run(["/bin/bash", str(LIBEXEC / "deploy.sh")], capture_output=True, text=True, env=env,
                           timeout=600, stdin=subprocess.DEVNULL)
        return r.returncode, (r.stdout + r.stderr).strip()
    except (OSError, subprocess.SubprocessError) as e:
        return 127, str(e)


def _pin_name(pin):
    """A pin's package name as a constraints file holds it: lower case, extras dropped, runs of . _ - as one -."""
    return re.sub(r"[-_.]+", "-", re.sub(r"\[[^\]]*\]", "", pin.split("==", 1)[0])).strip().lower()


def venv_constraints(path=None):
    """(the constraints file `setup --venv` installs under, its pins): VENV_CONSTRAINTS unless `path` names
    another, checked. SetupError (exit 1) when it can't be read, holds a line that is neither a comment nor an
    exact name==version, holds no pin, or doesn't hold each of VENV_PINS at its version: the venv is never made
    without an exact version for every package."""
    path = str(path or VENV_CONSTRAINTS)
    try:
        with open(path, encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError as e:
        raise SetupError("the venv's constraints file %s can't be read (%s): this copy of hayfind is incomplete, and "
                         "no venv is made without an exact version for every package; reinstall hayfind"
                         % (path, e.strerror or e), EXIT_FAILED)
    except ValueError as e:
        raise SetupError("the venv's constraints file %s isn't UTF-8 text (%s): reinstall hayfind" % (path, e),
                         EXIT_FAILED)
    pins, bad = [], []
    for n, line in enumerate(lines, 1):
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if EXACT_PIN.match(s):
            pins.append(s)
        else:
            bad.append("line %d" % n)
    if bad or not pins:
        raise SetupError("the venv's constraints file %s %s: no venv is made without an exact version for every "
                         "package; reinstall hayfind" % (path, "has lines that aren't an exact name==version (%s)"
                                                         % ", ".join(bad[:5]) if bad else "holds no pin"),
                         EXIT_FAILED)
    held = dict(p.split("==", 1) for p in pins)
    off = [p for p in VENV_PINS if held.get(_pin_name(p)) != p.split("==", 1)[1]]
    if off:
        raise SetupError("the venv's constraints file %s doesn't hold %s at the pinned version: reinstall hayfind"
                         % (path, ", ".join(off)), EXIT_FAILED)
    return path, pins


def venv_python(py):
    """What the venv interpreter `py` is, as "<implementation> <x.y.z>" (VENV_PYTHON's form), asked of the
    interpreter itself, or None when there is none or it can't be run."""
    if not os.path.exists(py):
        return None
    rc, out, _ = _run([py, "-I", "-B", "-c", VENV_PYTHON_PROBE], timeout=120)
    out = (out or "").strip()
    return out if rc == 0 and out else None


def make_venv(state, uv, say=print, constraints=None, env=None, notes=None):
    """The venv at <state>/venv (the one step that downloads packages): CPython VENV_PYTHON_VERSION exactly, and
    the pinned model libraries installed with uv under the constraints file (venv_constraints), so every package
    in it, transitive ones included, is at an exact version, and compiled to bytecode, so the venv's first import
    doesn't write thousands of .pyc files then: uv compiles what it installs (--compile-bytecode), and a kept venv,
    where uv installs nothing new and so compiles nothing (uv 0.13.9, checked), is compiled by its own interpreter
    (compile_venv), offline both. A venv that is there is kept only when its own interpreter says it is that
    Python; any other (another version, or one that can't be run) is made again in place (uv venv --clear, which
    refuses a folder that isn't a venv). Returns None, or the problem: a uv that isn't a program (uv_problem)
    before uv is asked anything; a uv venv or uv pip install that fails, with uv's own words from their end in whole
    lines (said: as many as fit in 1,000 characters, and always the last line, however long), so no word is cut.

    `notes`: a file, as HUB_CODE's Notes writes it, that gets the venv made here; what uv venv says goes into the file
    UV_WORDS beside it while it runs, so that it can be read after a kill too."""

    def said(err, out):
        lines = (err or out or "").strip().splitlines()
        kept = lines[-1:]
        size = sum(len(line) for line in kept)
        for line in reversed(lines[:-1]):
            size += 1 + len(line)
            if size > 1000:
                break
            kept.insert(0, line)
        return "\n".join(kept)

    why = uv_problem(uv, env)
    if why:
        return why
    try:
        path, _ = venv_constraints(constraints)
    except SetupError as e:
        return str(e)
    venv = os.path.join(state, "venv")
    py = os.path.join(venv, "bin", "python")
    found = venv_python(py) if os.path.lexists(venv) else None
    if found == VENV_PYTHON:
        how = "kept: its Python is %s" % VENV_PYTHON_VERSION
    else:
        clear = os.path.lexists(venv)
        argv = [uv, "venv"] + (["--clear"] if clear else []) + ["--managed-python", "--python", VENV_PYTHON_VERSION,
                                                                venv]
        if notes is None:
            rc, out, err = _run(argv, timeout=1800)
        else:
            if not clear:
                note(notes, "venv", venv)
            rc, out, err = _run_into(argv, os.path.join(os.path.dirname(notes), UV_WORDS), 1800)
            if not clear:
                note(notes, "venv", venv)
        if rc != 0:
            return "uv venv exited %d %s" % (rc, said(err, out))
        how = ("made again on Python %s: it was %s" % (VENV_PYTHON_VERSION, found or "one whose Python can't be run")
               if clear else "made on Python %s" % VENV_PYTHON_VERSION)
    rc, out, err = _run([uv, "pip", "install", "--python", py, "--constraints", path, "--compile-bytecode"]
                        + list(VENV_PINS), timeout=3600)
    if rc != 0:
        return "uv pip install exited %d %s" % (rc, said(err, out))
    compiled = "compiled to bytecode"
    if found == VENV_PYTHON:
        compiled = compile_venv(venv)
    say("  venv %s (%s; every package exact: %s; %s)" % (venv, how, path, compiled))
    return None


UV_WORDS = "uv.txt"


def _run_into(argv, words, timeout):
    """_run, with what the program says on its error output in the file `words` from the first word on."""
    with open(words, "ab") as f:
        rc, out, err = _run(argv, timeout, stderr=f)
    with open(words, encoding="utf-8", errors="replace") as f:
        return rc, out, err or f.read()


def note(notes, what, path):
    """A line of `notes` about `path`, as HUB_CODE's Notes writes it; "id" is null when nothing is there yet."""
    try:
        st = os.lstat(path)
        who = [st.st_dev, st.st_ino, st.st_birthtime]
    except FileNotFoundError:
        who = None
    with open(notes, "a", encoding="utf-8") as f:
        f.write(json.dumps({"what": what, "path": path, "id": who}) + "\n")


def compile_venv(venv):
    """Compiles a kept venv's packages to bytecode with its own interpreter (python -I -B -m compileall, which
    writes .pyc whatever -B says and skips a file whose .pyc is current), offline. What to say about it: a file
    compileall can't compile (one written for another Python, say) is read from its source, as before, so a
    failure here is said, never a problem."""
    rc, out, err = _run([os.path.join(venv, "bin", "python"), "-I", "-B", "-m", "compileall", "-q", "-j", "0",
                         os.path.join(venv, "lib")], timeout=1800)
    if rc == 0:
        return "compiled to bytecode"
    return ("compiled to bytecode, but compileall exited %d: what it couldn't compile is read from its source"
            % rc)


def models_wanted():
    """[{role, key, repo, revision, present, why}]: the models the profile in force runs (tiers.current(), as
    models.MAIN, NEXT, CHALLENGER and RERANK hold it), each once, by the repository and revision its weights come
    from (a recorded space's own, else the row's), with whether its files are there (models.weights_present).
    [] on a profile that runs no embedder. Imports models: run it in a child (models_plan)."""
    from hayfind import models as M
    from hayfind import tiers
    if tiers.current()["exact_only"]:
        return []
    out, seen = [], set()
    for role, key in (("main", M.MAIN), ("next", M.NEXT), ("challenger", M.CHALLENGER), ("reranker", M.RERANK)):
        if key is None:
            continue
        if isinstance(key, M.Space):
            repo, rev = key.lock["model"], key.lock["revision"]
            repo = repo[len("fake/"):] if repo.startswith("fake/") else repo
        else:
            row = M.MODELS.get(key) or M.RERANKERS.get(key)
            repo, rev = row["id"], row["rev"]
        if (repo, rev) in seen:
            continue
        seen.add((repo, rev))
        present, why = M.weights_present(key)
        out.append({"role": role, "key": str(key), "repo": repo, "revision": rev, "present": bool(present),
                    "why": why})
    return out


def models_plan(env=None):
    """(models_wanted() in a child on this interpreter, None) or (None, why it failed). The child reads the
    profile as it is on disk now (this process loaded it before setup wrote it), and the cache hub_cache names.
    """
    env = dict(_env(env))
    env["HF_HUB_CACHE"] = hub_cache(env)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    rc, out, err = _run([sys.executable, "-I", "-B", "-c", PLAN_CODE, str(PKG.parent)], timeout=300, env=env,
                        cwd=home_dir(env))
    if rc != 0:
        return None, "the models the profile runs couldn't be read (exit %d): %s" % (rc, (err or out).strip()[-300:])
    try:
        plan = json.loads(out.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return None, "the models the profile runs couldn't be read: no answer"
    return plan, None


def hub_command(state, env=None):
    """(argv prefix, None) for the program that downloads a model and proves it resolves offline, or (None, why):
    under the test hooks only the _HAYFIND_HUB stand-in; otherwise the venv's Python running HUB_CODE, which
    needs the venv."""
    env = _env(env)
    if is_fake(env):
        return [resolve_tool("hub", env)], None
    py = os.path.join(state, "venv", "bin", "python")
    if not os.path.exists(py):
        return None, "no venv at %s: `hayfind setup --venv` makes it and downloads the models" % py
    return [py, "-I", "-B", "-c", HUB_CODE], None


def hub_env(env, online):
    """The environment of a hub run: the hub offline (HF_HUB_OFFLINE, TRANSFORMERS_OFFLINE) unless `online`; telemetry off
    either way; no Hugging Face token of the person's sent along (HF_HUB_DISABLE_IMPLICIT_TOKEN), since the models are
    public and a token says who asks; HF_HUB_CACHE set to hub_cache, so the hub downloads to and resolves from the
    folder models.weights_present reads (and never follows XDG_CACHE_HOME, which models.hub_cache doesn't read)."""
    e = dict(_env(env))
    e["HF_HUB_CACHE"] = hub_cache(env)
    for k in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE"):
        e.pop(k, None)
    if not online:
        e.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
    e.update(HF_HUB_DISABLE_TELEMETRY="1", HF_HUB_DISABLE_IMPLICIT_TOKEN="1", DO_NOT_TRACK="1",
             TOKENIZERS_PARALLELISM="false", PYTHONDONTWRITEBYTECODE="1")
    return e


def _label(m):
    return "%s (%s@%s)" % (m["key"], m["repo"], m["revision"][:8])


def download_fact(key, repo=None, revision=None):
    """{repo, revision, files, bytes} tiers.json records for `key`'s pinned revision (the files the models step
    downloads: what the loader reads), or None: none recorded, the tier table can't be read, or the fact is for
    another repository or revision than `repo` and `revision` (a recorded space may predate today's row)."""
    try:
        from hayfind import tiers
        fact = (tiers.model_info(key) or {}).get("download")
    except (ImportError, ValueError):
        return None
    if not isinstance(fact, dict) or not isinstance(fact.get("bytes"), int) or isinstance(fact.get("bytes"), bool) \
            or fact["bytes"] <= 0 or not fact.get("repo") or not fact.get("revision"):
        return None
    if (repo is not None and fact["repo"] != repo) or (revision is not None and fact["revision"] != revision):
        return None
    return fact


def _gb(n):
    return "%.1f GB" % (n / 1e9)


def plan_models(state, choice, env=None):
    """The models a setup's models step would get, as [{key, fact}] (fact: download_fact, or None), in the order
    it gets them: a new profile's tier's embedder and reranker (`choice`); else the existing profile's selection
    (tiers.select over the state folder's record, without loading the models module: the space searches use, one
    being built beside it, the challenger and the reranker). [] when it runs none; None when the profile can't be
    read."""
    if choice is not None:
        keys = [choice.get("embedder"), choice.get("reranker")]
    else:
        try:
            from hayfind import tiers
            sel = tiers.select(config.load(env=_env(env)), os.path.join(state, "vec"))
        except (ImportError, ValueError, config.ProfileError):
            return None
        keys = [] if sel["exact_only"] else [sel["main"], sel["next"], sel["challenger"], sel["reranker"]]
    out = []
    for k in keys:
        if k is not None and k not in [m["key"] for m in out]:
            out.append({"key": k, "fact": download_fact(k)})
    return out


def plan_models_text(models):
    """plan_models' answer in words: each model with its repository, pinned revision and download size."""
    if models is None:
        return "the profile's (it can't be read now; step 3 of a run says why)"
    if not models:
        return "none: the profile runs no model (tier 0, exact search)"
    parts, total = [], 0
    for m in models:
        f = m["fact"]
        if f:
            parts.append("%s (%s@%s, %s)" % (m["key"], f["repo"], f["revision"][:8], _gb(f["bytes"])))
            total += f["bytes"]
        else:
            parts.append("%s (no download size recorded)" % m["key"])
    text = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    if len(parts) > 1 and all(m["fact"] for m in models):
        text += ", %s in all" % _gb(total)
    return text


def models_step(state, env=None, say=print, notes=None, stdout=None):
    """--models: downloads, of the pinned revision of each model the profile runs whose files aren't there, the
    files its loader reads (HUB_CODE's loader_files), saying the size tiers.json records for it, then proves each
    resolves offline (its files, and its config.json with the hub offline). Returns the problems. `notes`: the file
    HUB_CODE's Notes writes to; `stdout`: where the hub's own answer goes (standard error)."""
    env = _env(env)
    plan, why = models_plan(env)
    if why:
        return [why]
    if not plan:
        say("  the profile runs no model (tier 0): nothing to download")
        return []
    given = [k for k in HF_CACHE_VARS if env.get(k)]
    say("  model weights in %s%s" % (hub_cache(env), " (%s; written into the jobs)" % " and ".join(given)
                                      if given else ""))
    hub, why = hub_command(state, env)
    if why:
        return [why]
    problems = []
    for m in plan:
        if m["present"]:
            say("  %s: there already" % _label(m))
            continue
        fact = download_fact(m["key"], m["repo"], m["revision"])
        say("  %s: downloading%s" % (_label(m), " %s" % _gb(fact["bytes"]) if fact else ""))
        try:
            argv = hub + ["download", m["repo"], m["revision"]] + ([notes] if notes else [])
            r = subprocess.run([str(x) for x in argv], env=hub_env(env, True), cwd=home_dir(env),
                               stdin=subprocess.DEVNULL, timeout=DOWNLOAD_TIMEOUT_S,
                               stdout=sys.stderr if stdout is None else stdout)
            rc = r.returncode
        except (OSError, subprocess.SubprocessError) as e:
            rc = "%s: %s" % (type(e).__name__, e)
        if rc != 0:
            problems.append("%s: the download failed (%s)" % (_label(m), rc))
    after, why = models_plan(env)
    if why:
        return problems + [why]
    for m in after:
        if not m["present"]:
            problems.append("%s: %s" % (_label(m), m["why"]))
            continue
        rc, out, err = _run(hub + ["resolve", m["repo"], m["revision"]], timeout=300, env=hub_env(env, False),
                            cwd=home_dir(env))
        if rc != 0:
            problems.append("%s: doesn't resolve offline (exit %d) %s" % (_label(m), rc, (err or out).strip()[-200:]))
        else:
            say("  %s: %s; resolves offline" % (_label(m), m["why"]))
    return problems


def run(a, env=None, say=print):
    """The setup the parsed arguments `a` ask for (see the module doc). Returns the exit code."""
    env = _env(env)
    check_test_home(env)
    state = config.state_home(env)
    tmutil = resolve_tool("tmutil", env)
    launchctl = resolve_tool("launchctl", env) if (a.load or a.unload) else None
    uv = resolve_tool("uv", env) if a.venv else None
    constraints = venv_constraints()[0] if a.venv else None  # missing or loose: stopped before anything is made
    uv_why = (uv_problem(uv, env) or uv_python_problem(uv)) if a.venv else None
    if uv_why and not a.plan:
        raise SetupError(uv_why, EXIT_FAILED)  # no uv, or one too old: stopped before anything is made (--plan says it)
    models = bool(getattr(a, "models", False) or a.venv)
    if models and is_fake(env):
        resolve_tool("hub", env)                     # a stand-in it refuses is refused before anything is made
    prof_path, named = profile_path(env)
    check_state_place(state, env)
    have_profile = os.path.lexists(prof_path)
    if named and not have_profile:
        raise SetupError("the profile %s names (%s) doesn't exist: create it, or unset %s for the default %s"
                         % (config.ENV_PROFILE, prof_path, config.ENV_PROFILE, config.DEFAULT_PATH), EXIT_USAGE)
    if getattr(a, "root", None):
        refuse_silent(a.root, env)
    roots = check_roots(getattr(a, "root", None), state, env)
    lock, kept = None, False
    if have_profile:                                 # a GPU lock folder it refuses: refused before anything is made
        try:
            prof = config.load(env=env)
            lock = lock_dir(prof, env)
            its = jobs_env(env, prof.get("launchd.label_prefix"))
            env, kept = its, its != env
        except config.ProfileError:
            lock = None                              # step 3 says why the profile can't be used
        if lock:
            check_lock_dir(lock, env)
    if not have_profile:
        refuse_unread(roots, env)
    choice = None if have_profile else choose_tier(memsize())
    if a.plan:
        say("hayfind setup --plan (nothing is written)")
        say("  state folder %s (0700, excluded from Time Machine)" % state)
        say("  logs %s" % config.log_dir(env))
        if have_profile:
            say("  profile %s is there: kept%s" % (prof_path, "; roots added if it lacks them" if roots else ""))
        else:
            say("  profile %s: tier %d (%s)%s" % (prof_path, choice["tier"], choice["name"],
                                                   "; " + choice["note"] if choice["note"] else ""))
        if lock:
            say("  GPU lock folder %s (the profile's gpu.lock_dir): %s" % (
                lock, "there, checked" if os.path.isdir(lock) else "made 0700, with any missing folder above it"))
        for line in roots_text(roots, env):
            say(line)
        say("  deploy: %s" % ("no" if a.no_deploy else "the package and its plug-in folders into %s"
                              % os.path.join(state, "code")))
        if not a.venv:
            say("  venv: no (--venv)")
        elif uv_why:
            say("  venv: can't be made: %s" % uv_why)
        else:
            say("  venv: yes, through uv (%s): Python %s, every package at the exact version %s holds, compiled to "
                "bytecode" % (uv, VENV_PYTHON_VERSION, constraints))
        planned = plan_models(state, choice, env)
        wanted = plan_models_text(planned)
        if not planned:                              # none to get, or a profile that can't be read now
            say("  models: %s" % wanted)
        elif models:
            say("  models: %s: the files a model's loader reads, downloaded where missing, then proved to resolve "
                "offline" % wanted)
        else:
            say("  models: no (--models, or --venv, gets %s)" % wanted)
        if kept:
            say(KEPT_CACHE % hub_cache(env))
        say("  jobs rendered into %s; %s" % (os.path.join(state, "launchd"),
                                            "loaded: %s" % a.load if a.load else "unloaded" if a.unload
                                            else "nothing loaded (--load)"))
        return EXIT_OK
    problems = []
    say("1. state folder %s" % state)
    new_here = not os.path.isdir(state)              # also with settings brought along from another Mac
    make_state(state, tmutil, say)
    from hayfind import made
    made.sweep_quietly(state, env, prof_path)        # what a guided setup that was killed left
    say("2. logs %s" % config.log_dir(env))
    os.makedirs(config.log_dir(env), exist_ok=True)
    say("3. profile %s" % prof_path)
    if have_profile:
        added = add_roots(prof_path, roots, env) if roots else []
        if new_here:
            from hayfind import whats_new
            whats_new.note_new_mac(env)
        say("  there already: %s" % ("roots added: %s" % ", ".join(added) if added else "kept as it is"))
    elif not write_profile(prof_path, initial_profile(choice, a.prefix, roots), env):
        say("  there already: kept as it is")                  # written meanwhile by somebody else
    else:
        from hayfind import whats_new
        whats_new.note_new_mac(env)
        say("  written: tier %d (%s)" % (choice["tier"], choice["name"]))
        if choice["note"]:
            say("  note: %s" % choice["note"])
        say("  %s: %s" % NAMES_ON)
    for line in roots_text(roots, env):
        say(line)
    try:
        prof = config.load(env=env)
    except config.ProfileError as e:
        raise SetupError("the profile can't be used: %s" % e, EXIT_REFUSED)
    lock = lock_dir(prof, env)
    if lock:
        check_lock_dir(lock, env)
        why = make_lock_dir(lock, say)
        if why:
            problems.append(why)
    prefix = prof.get("launchd.label_prefix")
    if a.prefix and a.prefix != prefix:
        raise SetupError("the profile names the label prefix %s; change it there, not with --prefix" % prefix,
                         EXIT_USAGE)
    hooks, hook_problems = setup_hooks(prof, env)
    problems += ["setup hook: %s" % p for p in hook_problems]
    from hayfind import whats_new                        # not at the top: every command's parser imports this file
    whats_new.note(env)                                  # before a deploy takes out the copy that says what was here
    if not a.no_deploy:
        say("4. deploy")
        rc, out = deploy(env)
        for line in out.splitlines()[-5:]:
            say("  " + line)
        if rc != 0:
            problems.append("deploy.sh exited %d" % rc)
    venv_failed = False
    if a.venv:
        say("5. venv")
        why = make_venv(state, uv, say, constraints, env)
        if why:
            problems.append(why)
            venv_failed = True
    if models and not venv_failed:
        say("6. models")
        problems += models_step(state, env, say)
        from hayfind import estimate
        estimate.sweep_leftovers()                       # what a timing in a terminal left when it was killed
    say("7. launchd jobs")
    if kept:
        say(KEPT_CACHE % hub_cache(env))
    rendered = render_all(state, env, prefix)
    rendered = apply_job_hooks(rendered, hooks, state, env)
    for kind, p in write_rendered(state, rendered).items():
        say("  %s: %s" % (kind, p))
    why = server_on_system_python(state, env)
    if why:
        say("  the server job runs on %s (exact searches, show, mark, forget and status): %s" % (SYSTEM_PYTHON, why))
    prog = server_program(plistlib.loads(rendered["server"][1])["ProgramArguments"])
    if not (prog and os.path.isfile(prog)):
        say("  the server job's program %s isn't there yet: a setup without --no-deploy deploys it" % prog)
    if not a.load and not a.unload:
        for kind in installed_differs(rendered, env):
            say("  the installed %s job differs from this render: `hayfind setup --load %s` installs this one"
                % (kind, "server" if kind == "server" else "all"))
    if a.load:
        kinds = ["server"] if a.load == "server" else list(labels.KINDS)
        check_before_load(hooks, hook_problems, kinds, state, env)
        problems += load_agents(kinds, rendered, state, launchctl, env, say)
    elif a.unload:
        problems += unload_agents(state, launchctl, env, prefix, say)
    else:
        say("  nothing loaded: `hayfind setup --load all` installs and loads them")
    say("8. " + fda_text(state, labels.label("index", prefix)))
    if problems:
        say("setup: %d problem(s)" % len(problems))
        for p in problems:
            say("  - " + p)
        return EXIT_FAILED
    say("setup: done")
    return EXIT_OK


def add_arguments(p):
    p.add_argument("--plan", action="store_true", help="say what setup would do; write nothing")
    p.add_argument("--prefix", help="the launchd label prefix a new profile gets (reverse DNS)")
    p.add_argument("--root", action="append", metavar="PATH",
                   help="a folder to index (repeatable): added to your folders; says which need Full Disk Access")
    p.add_argument("--venv", action="store_true",
                   help="make the venv the model tiers need (downloads packages), then the models step")
    p.add_argument("--models", action="store_true",
                   help="download the pinned models the profile runs and prove they resolve offline")
    p.add_argument("--no-deploy", action="store_true", help="don't deploy the package")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--load", choices=("server", "all"), help="install and load the server job, or all three")
    g.add_argument("--unload", action="store_true", help="boot out and remove the three jobs")


def main(argv=None, env=None):
    ap = argparse.ArgumentParser(prog="hayfind setup", description="Set hayfind up on this Mac.")
    add_arguments(ap)
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return EXIT_OK if e.code in (0, None) else EXIT_USAGE
    return run_main(a, env)


def run_main(a, env=None):
    """run() with its errors turned into a message and an exit code."""
    if a.prefix:
        try:
            labels.check_prefix(a.prefix)
        except ValueError as e:
            sys.stderr.write("hayfind setup: %s\n" % e)
            return EXIT_USAGE
    try:
        return run(a, env)
    except SetupError as e:
        sys.stderr.write("hayfind setup: %s\n" % e)
        return e.code
    except OSError as e:
        sys.stderr.write("hayfind setup: %s\n" % e)
        return EXIT_FAILED


if __name__ == "__main__":
    sys.exit(main())
