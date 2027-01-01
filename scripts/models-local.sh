#!/bin/bash
# The real-model gate: install a release's wheel into a sealed throwaway home on this Mac, set it up on one
# tier with that tier's pinned models, run the real-model tests (tests/models/) against the installed
# `hayfind`, and pass only when every one of them ran and passed, once as they are and once more with the
# network denied.
#
# CI never runs real models (weights, GPU memory), so this is the only place they are tested: scripts/release.sh
# runs it before it tags. It needs a Mac with Apple silicon, uv with its managed CPython (the version setup.py's
# VENV_PYTHON_VERSION names, read from the wheel), the tier's models at their pinned revisions in the Hugging Face
# cache, uv's cache holding the venv's pinned packages (an earlier `hayfind setup --venv` leaves both), and
# Betterleaks or gitleaks. Nothing is downloaded: uv and the hub run offline, and the install, the setup and the second test pass
# run under sandbox-exec with the network denied (unix sockets allowed).
#
# usage: scripts/models-local.sh --wheel FILE --tier small|medium [--home DIR] [--gpu-lock-dir DIR --share-gpu-lock]
#                                [--keep] [--no-sandbox] [--python-from DIR] [--uv-cache-from DIR] [--hub-from DIR]
#
#   --wheel FILE         the release's wheel, hayfind-X.Y.Z-py3-none-any.whl
#   --tier T             small or medium: the profile's tier, and the models the tests load
#   --home DIR           the test home: a folder that doesn't exist yet (in a folder that does) or is empty
#                        (default: a new one under /tmp, short so the server's socket path fits). Refused when it
#                        is the account's home folder or holds it, or lies inside hayfind's state folder
#                        (~/.hayfind), the account's ~/.config, ~/.cache, ~/.local or ~/Library, or a folder macOS
#                        protects or syncs, each as named and as its links resolve
#   --gpu-lock-dir DIR   another hayfind's GPU lock folder, shared with it (only with --share-gpu-lock): on a Mac
#                        where hayfind already runs, the tests then wait their turn by the lock's own rules and
#                        never hold a model at the same time as it. It must be there, a folder of this account's
#                        that only it may write in, not a link, holding that hayfind's gpu.lock; the gate never
#                        makes it. The gate's processes then take that hayfind's GPU lock and write the lock's
#                        files there (gpu.owner.json, yield.request), so while the gate runs its searches may
#                        wait and answer busy and its embed may pause; nothing else of it is written. Without
#                        --gpu-lock-dir the lock is the test home's own and nothing outside the home is written
#   --keep               leave the test home (and its reports) in place
#   --no-sandbox         the caller runs this under sandbox-exec already (sandboxes don't nest): no sandbox
#                        here, and so no second pass of its own
#   --python-from DIR    uv's managed Pythons (default ~/.local/share/uv/python)
#   --uv-cache-from DIR  uv's cache (default ~/.cache/uv)
#   --hub-from DIR       the Hugging Face hub cache (default ~/.cache/huggingface/hub)
#   (each ~ is the account's home folder from the password database, never $HOME)
#
# Environment: PYTHON (default python3), an interpreter with pytest; the tests drive the installed command by
# subprocess and import nothing of hayfind.
#
# What it does, in order:
#   1. Refuses off Apple silicon or under Rosetta, a missing --wheel or --tier, a test home it won't use,
#      --gpu-lock-dir without --share-gpu-lock, and a --gpu-lock-dir that isn't another hayfind's lock folder.
#   2. Records the account's own install: the link of every entry in ~/.local/share/uv/python, the sha256 of the
#      file ~/.local/bin/hayfind resolves to, and of the uv tool's hayfind RECORD. Compared again at the end:
#      any change fails the run.
#   3. Seals the test home. HOME, HAYFIND_HOME, HAYFIND_PROFILE, uv's tool, tool-bin, Python and cache folders,
#      the XDG folders and the Hugging Face cache all point inside it, and every command runs with only those
#      variables (env -i). Into it go APFS clones (clonefile: nothing read or written byte by byte, nothing
#      written to the originals) of the managed CPython folder alone (not uv's per-minor links), of uv's cache
#      (less the links in it that lead out of it: the interpreters of uv's cached build environments), and of
#      each pinned model's snapshot, its links recreated with the same text so none leads out. A model missing
#      from the cache stops here, named with its revision, before anything is cloned. A link in the home that
#      leads out of it refuses the run.
#   4. `uv tool install --offline` of the wheel (the binary it makes is HAYFIND_MODELS_BIN), a profile on the
#      tier (its own GPU lock folder unless --gpu-lock-dir, alerts to the built-in log, no job ever loaded),
#      then `hayfind setup --root <home>/corpus --venv` with HAYFIND_NO_LAUNCHD=1, UV_OFFLINE=1 and
#      HF_HUB_OFFLINE=1.
#   5. Counts the tests (`pytest --noconftest -c tests/models/pytest.ini --collect-only -m models tests/models`;
#      tests/conftest.py, which forces fake models and a scratch home, is never loaded), runs them with -rs and
#      a junit report, and again under /usr/bin/sandbox-exec with the network denied. Each pass fails on no
#      test collected, a test collected without the marker, any skip, any failure or error, and fewer run than
#      collected.
#   6. Stops the test home's server, checks no process of the test home is left (with pgrep, which runs inside
#      a sandbox; a listing that fails, or doesn't show this run's own processes, fails the run), stops any that
#      is, failing the run, and removes the home unless --keep.
#
# Exit: 0 the gate passed; 1 it failed (a test, a pass, a missing model, the account's install changed, not
# this Mac); 2 usage; 3 refused (a test home, or a link in it, this script won't use).
#
# Under the test hooks (HAYFIND_FAKE_MODELS=1) uname, sysctl, uv and sandbox-exec are reached only through the
# stand-ins the test names (_HAYFIND_UNAME, _HAYFIND_SYSCTL, _HAYFIND_UV, _HAYFIND_SANDBOX_EXEC; /usr/bin/false
# when unnamed; the real tool refused, for uv every place setup.py's UV_PLACES names and the uv on PATH), and the
# account's home is _HAYFIND_ACCOUNT_HOME, a stand-in that must not be the real one. pgrep, which only reads, is
# the real one unless _HAYFIND_PGREP names a stand-in, and the wait for the server's processes to go is 2 seconds
# instead of 30. tests/test_s_models_local_script.py runs it that way.
set -euo pipefail

OFFLINE_RULES='(version 1)
(allow default)
(deny network*)
(allow network* (local unix-socket))
(allow network* (remote unix-socket))
(deny network-outbound (remote unix-socket (path-literal "/private/var/run/mDNSResponder")))'

say() { echo "models-local: $*"; }
fail() { local code="$1"; shift; echo "models-local: $*" >&2; exit "$code"; }

helper_code() {
  cat <<'PY'
"""models-local.sh's helper: the checks, the clones and the verdicts. Standard library only, Python 3.9 and up.
It starts a dozen times a run, so each command imports what only it needs."""
import json
import os
import pwd
import re
import stat
import sys

SOCKET_MAX = 103          # a unix socket path's bytes; the server's sits at <home>/.hayfind/run/server-direct.sock
SOCKET_TAIL = "/.hayfind/run/server-direct.sock"
MARKER = ".models-gate.json"
LABEL_PREFIX = "io.github.razorii.hayfindgate"      # the jobs setup renders (never loaded) keep apart
PLACES = (".hayfind", ".config", ".cache", ".local", "Library", "Documents", "Desktop", "Downloads", "iCloud Drive",
          "Google Drive", "My Drive", "Dropbox", "OneDrive", "Box")
REV = re.compile(r"^[0-9a-f]{40}$")
_LIBC = []


def die(code, msg):
    print("models-local: " + msg, file=sys.stderr)
    sys.exit(code)


def inside(path, folder):
    path, folder = os.path.normpath(path), os.path.normpath(folder)
    return path == folder or path.startswith(folder.rstrip(os.sep) + os.sep)


def account_homes(acct):
    """The account homes a test home may never be or hold: the one named (a stand-in under the test hooks) and
    the real one, from the password database."""
    out = []
    for h in (acct, pwd.getpwuid(os.getuid()).pw_dir):
        if h and os.path.realpath(h) not in out:
            out.append(os.path.realpath(h))
    return out


def sha256_file(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def write_json(path, data, mode=0o600):
    tmp = "%s.%d.tmp" % (path, os.getpid())
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, sort_keys=True)
        f.write("\n")
    os.replace(tmp, path)


def cmd_pw_home():
    print(pwd.getpwuid(os.getuid()).pw_dir)


def cmd_wheel_info(wheel, tier):
    """What the gate needs from the wheel: its version, the venv's Python version and the tier's models with
    their pinned revisions: the Python version on one line, then the rest as JSON."""
    import ast
    import zipfile
    name = os.path.basename(wheel)
    m = re.match(r"^hayfind-([0-9][0-9A-Za-z.+!]*)-py3-none-any\.whl$", name)
    if not m:
        die(2, "%s isn't a hayfind wheel (hayfind-X.Y.Z-py3-none-any.whl)" % name)
    version = m.group(1)
    try:
        with zipfile.ZipFile(wheel) as z:
            meta = z.read("hayfind-%s.dist-info/METADATA" % version).decode("utf-8")
            tiers = json.loads(z.read("hayfind/tiers.json").decode("utf-8"))
            setup_src = z.read("hayfind/setup.py").decode("utf-8")
    except (OSError, KeyError, ValueError, zipfile.BadZipFile) as e:
        die(1, "can't read %s: %s" % (name, e))
    said = re.search(r"^Version: (\S+)\s*$", meta, re.M)
    if not said or said.group(1) != version:
        die(1, "%s's METADATA says version %s" % (name, said.group(1) if said else "nothing"))
    python = None
    for node in ast.parse(setup_src).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "VENV_PYTHON_VERSION" for t in node.targets):
            if isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
                python = node.value.value
    if not python or not re.match(r"^\d+\.\d+\.\d+$", python):
        die(1, "%s's setup.py names no VENV_PYTHON_VERSION" % name)
    rows = [t for t in tiers.get("tiers") or [] if t.get("name") == tier]
    if len(rows) != 1 or not rows[0].get("embedder"):
        die(1, "%s's tiers.json has no tier %s with an embedder" % (name, tier))
    t = rows[0]
    models = []
    for key in [t["embedder"]] + ([t["reranker"]] if t.get("reranker") else []):
        dl = ((tiers.get("models") or {}).get(key) or {}).get("download") or {}
        if not dl.get("repo") or not REV.match(str(dl.get("revision") or "")):
            die(1, "%s's tiers.json pins no repository and revision for %s" % (name, key))
        models.append({"key": key, "repo": dl["repo"], "revision": dl["revision"]})
    peak = (tiers["models"][t["embedder"]] or {}).get("index_peak_gib")
    print(python)
    print(json.dumps({"version": version, "python": python, "tier": tier, "embedder": t["embedder"],
                      "reranker": t.get("reranker"), "models": models, "index_peak_gib": peak}, sort_keys=True))


def cmd_prepare_home(given, acct):
    """Make (or take, when it is an empty folder) the test home, 0700, with this run's marker in it; print its
    resolved path, whether this run made it and the run's token."""
    homes = account_homes(acct)
    if given:
        if not os.path.isabs(given):
            die(3, "--home must be an absolute path")
        real = os.path.realpath(given)
        for h in homes:
            if inside(h, real):
                die(3, "%s is the account's home folder or holds it" % given)
            for p in PLACES:
                # as named and resolved: the account's ~/.hayfind (or any of them) may be a link to elsewhere
                for place in (os.path.join(h, p), os.path.realpath(os.path.join(h, p))):
                    if inside(real, place):
                        die(3, "%s lies inside %s, which a test home never may: hayfind's state folder, the folders "
                               "the account's own install uses, or one macOS protects or syncs"
                            % (given, os.path.join(h, p)))
        if os.path.lexists(given) and not os.path.isdir(given):
            die(3, "%s exists and isn't a folder" % given)
        made = not os.path.isdir(given)
        if not made and os.listdir(given):
            die(3, "%s isn't empty: give a new or an empty folder" % given)
        parent = os.path.dirname(os.path.normpath(given))
        if made and not os.path.isdir(parent):
            die(3, "%s's parent folder %s isn't there: the gate makes the test home itself, never the folders "
                   "above it" % (given, parent))
        if made:
            os.mkdir(given, 0o700)
        os.chmod(given, 0o700)
        home = os.path.realpath(given)
    else:
        import tempfile
        home, made = os.path.realpath(tempfile.mkdtemp(prefix="hfm-", dir="/tmp")), True
    if len((home + SOCKET_TAIL).encode("utf-8")) > SOCKET_MAX:
        if made:
            os.rmdir(home)
        die(3, "the test home's server socket would be %d bytes (at most %d): use a shorter --home"
            % (len((home + SOCKET_TAIL).encode("utf-8")), SOCKET_MAX))
    token = os.urandom(8).hex()
    write_json(os.path.join(home, MARKER), {"made_by": "scripts/models-local.sh", "made": made, "token": token})
    print("%s\t%d\t%s" % (home, int(made), token))


def cmd_lock_dir(given, home_arg):
    """--gpu-lock-dir: the GPU lock folder of a hayfind already on this Mac, taken as it is and never made. Print
    it resolved, or refuse (exit 3) one that isn't there, is a link, isn't this account's own, other accounts may
    write in, holds no gpu.lock (the other hayfind's lock) or lies in the test home. Only looked at (lstat, stat,
    access): a folder that isn't there would otherwise be made by setup, and the lock silently not shared."""
    given = os.path.normpath(given)
    what = "--gpu-lock-dir %s" % given
    if os.path.islink(given):
        die(3, "%s is a link: name the folder it leads to" % what)
    if not os.path.isdir(given):
        die(3, "%s isn't a folder that is there: name the GPU lock folder of the hayfind that runs on this Mac "
               "(its state folder's run/, holding its gpu.lock); the gate never makes it" % what)
    real = os.path.realpath(given)
    st = os.stat(real)
    if st.st_uid != os.getuid():
        die(3, "%s is owned by another account (uid %d)" % (what, st.st_uid))
    if st.st_mode & 0o022:
        die(3, "%s is writable by other accounts (mode %04o)" % (what, stat.S_IMODE(st.st_mode)))
    try:
        lock = os.lstat(os.path.join(real, "gpu.lock"))
    except OSError:
        lock = None
    if lock is None or not stat.S_ISREG(lock.st_mode):
        die(3, "%s holds no gpu.lock file, so it isn't the lock folder of a hayfind that has run here" % what)
    if not os.access(os.path.join(real, "gpu.lock"), os.R_OK | os.W_OK):
        die(3, "%s holds a gpu.lock this account can't open" % what)
    if home_arg and os.path.isabs(home_arg) and inside(real, os.path.realpath(home_arg)):
        die(3, "%s lies in the test home: it names another hayfind's lock folder" % what)
    print(real)


def cmd_fingerprint(acct, out):
    """The account's own install, recorded so the run can prove it never changed it."""
    import glob
    fp = {}
    store = os.path.join(acct, ".local", "share", "uv", "python")
    if os.path.isdir(store):
        entries = {}
        for n in sorted(os.listdir(store)):
            p = os.path.join(store, n)
            entries[n] = ("link " + os.readlink(p)) if os.path.islink(p) else ("folder" if os.path.isdir(p) else "file")
        fp["uv python store"] = entries
    else:
        fp["uv python store"] = "absent"
    exe = os.path.join(acct, ".local", "bin", "hayfind")
    if os.path.lexists(exe):
        target = os.path.realpath(exe)
        fp["hayfind command"] = {"link": os.readlink(exe) if os.path.islink(exe) else None,
                                 "sha256": sha256_file(target) if os.path.isfile(target) else "not a file"}
    else:
        fp["hayfind command"] = "absent"
    records = sorted(glob.glob(os.path.join(acct, ".local", "share", "uv", "tools", "hayfind", "lib", "python*",
                                            "site-packages", "hayfind-*.dist-info", "RECORD")))
    fp["uv tool RECORD"] = {os.path.relpath(r, acct): sha256_file(r) for r in records} or "absent"
    write_json(out, fp)


def cmd_recheck(before, acct, after):
    """Record the account's install again and compare: exit 1, naming what changed, on any difference."""
    cmd_fingerprint(acct, after)
    with open(before, encoding="utf-8") as f:
        a = json.load(f)
    with open(after, encoding="utf-8") as f:
        b = json.load(f)
    changed = []
    for k in sorted(set(a) | set(b)):
        x, y = a.get(k), b.get(k)
        if x == y:
            continue
        if isinstance(x, dict) and isinstance(y, dict):
            changed += ["%s: %s" % (k, n) for n in sorted(set(x) | set(y)) if x.get(n) != y.get(n)]
        else:
            changed.append(k)
    if changed:
        die(1, "the account's own install changed during the run: %s" % "; ".join(changed))


def clone(src, dst):
    """An APFS clone of src (a file or a whole folder) at dst: clonefile(2), never a byte copy."""
    import ctypes
    if not _LIBC:
        libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
        libc.clonefile.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint32]
        libc.clonefile.restype = ctypes.c_int
        _LIBC.append(libc)
    os.makedirs(os.path.dirname(dst), mode=0o700, exist_ok=True)
    if _LIBC[0].clonefile(os.fsencode(src), os.fsencode(dst), 1) != 0:       # CLONE_NOFOLLOW
        err = ctypes.get_errno()
        die(3, "can't clone %s (%s): the test home must be on the same APFS volume" % (src, os.strerror(err)))


def leaving(folder, absolute_ok=False):
    """The links under folder that resolve outside it, and, unless absolute_ok, every absolute one."""
    folder = os.path.realpath(folder)
    bad = []
    for dp, dns, fns in os.walk(folder):
        for n in dns + fns:
            p = os.path.join(dp, n)
            if os.path.islink(p):
                if (not absolute_ok and os.path.isabs(os.readlink(p))) or not inside(os.path.realpath(p), folder):
                    bad.append(os.path.relpath(p, folder))
    return sorted(bad)


def snapshot_problem(hub, repo, rev):
    """Why the hub cache can't load repo at rev offline, or None: the snapshot folder, its config.json, and its
    weights (every shard its index names, else model.safetensors), each a non-empty file through its links."""
    snap = os.path.join(hub, "models--" + repo.replace("/", "--"), "snapshots", rev)
    if not os.path.isdir(snap):
        return "not in the cache"

    def there(rel):
        p = os.path.join(snap, rel)
        return os.path.isfile(p) and os.path.getsize(p) > 0

    if not there("config.json"):
        return "its config.json is missing"
    index = os.path.join(snap, "model.safetensors.index.json")
    if os.path.exists(index):
        try:
            with open(index, encoding="utf-8") as f:
                shards = sorted(set((json.load(f).get("weight_map") or {}).values()))
        except (OSError, ValueError):
            return "its weights index can't be read"
        gone = [s for s in shards if not there(s)]
        if not shards or gone:
            return "weights missing: %s" % (", ".join(gone[:3]) or "the index names none")
        return None
    return None if there("model.safetensors") else "no weights (model.safetensors)"


def place(hub, dst_hub, rel):
    """Put the hub file at rel (relative to the hub) into dst_hub as the hub has it: each link hop recreated
    with the same text (each relative, inside the hub, no link on the way), the file it ends at cloned."""
    for _ in range(40):
        parts = rel.split(os.sep)
        if rel.startswith("..") or os.path.isabs(rel):
            die(3, "a link in the hub cache leads out of it (%s)" % rel)
        for i in range(1, len(parts)):
            if os.path.islink(os.path.join(hub, *parts[:i])):
                die(3, "the hub cache reaches %s through a link" % rel)
        src, dst = os.path.join(hub, rel), os.path.join(dst_hub, rel)
        st = os.lstat(src)
        if stat.S_ISLNK(st.st_mode):
            text = os.readlink(src)
            if os.path.isabs(text):
                die(3, "a link in the hub cache is absolute (%s)" % rel)
            if not os.path.lexists(dst):
                os.makedirs(os.path.dirname(dst), mode=0o700, exist_ok=True)
                os.symlink(text, dst)
            rel = os.path.normpath(os.path.join(os.path.dirname(rel), text))
            continue
        if not stat.S_ISREG(st.st_mode):
            die(1, "%s in the hub cache isn't a file" % rel)
        if not os.path.lexists(dst):
            clone(src, dst)
        return
    die(3, "too many links from %s in the hub cache" % rel)


def cmd_seal(home, info_json, py_from, uv_from, hub_from):
    import glob
    info = json.loads(info_json)
    hub = os.path.realpath(hub_from)
    missing = []
    for m in info["models"]:
        why = snapshot_problem(hub, m["repo"], m["revision"])
        if why:
            missing.append("%s (%s at revision %s): %s" % (m["key"], m["repo"], m["revision"], why))
    if missing:
        die(1, "the Hugging Face cache %s can't load the %s tier's models offline, and this gate never downloads: %s. "
               "Get them with `hayfind setup --models` on a profile of that tier, or name another cache with --hub-from"
            % (hub_from, info["tier"], "; ".join(missing)))
    pys = sorted(p for p in glob.glob(os.path.join(os.path.realpath(py_from), "cpython-%s-macos-*-none" % info["python"]))
                 if os.path.isdir(p) and not os.path.islink(p))
    if not pys:
        die(1, "no uv-managed CPython %s in %s (`uv python install %s` makes it)" % (info["python"], py_from,
                                                                                    info["python"]))
    if not os.path.isdir(uv_from):
        die(1, "no uv cache at %s" % uv_from)
    clone(pys[0], os.path.join(home, ".local", "share", "uv", "python", os.path.basename(pys[0])))
    uv_dst = os.path.join(home, ".cache", "uv")
    clone(os.path.realpath(uv_from), uv_dst)
    dropped = leaving(uv_dst)
    for rel in dropped:
        os.unlink(os.path.join(uv_dst, rel))
    dst_hub = os.path.join(home, ".cache", "huggingface", "hub")
    files = 0
    for m in info["models"]:
        snap_rel = os.path.join("models--" + m["repo"].replace("/", "--"), "snapshots", m["revision"])
        for dp, dns, fns in os.walk(os.path.join(hub, snap_rel)):
            for n in sorted(fns):
                place(hub, dst_hub, os.path.relpath(os.path.join(dp, n), hub))
                files += 1
    bad = leaving(home)
    if bad:
        die(3, "%d link(s) in the test home lead out of it (%s): refusing to run" % (len(bad), ", ".join(bad[:5])))
    print("cloned %s, uv's cache (%d link(s) leading out of it left out) and %d file(s) of %d pinned model(s)"
          % (os.path.basename(pys[0]), len(dropped), files, len(info["models"])))


def cmd_check_installed(home, exe):
    """After the install and the setup: the binary is the test home's own, and no link the tools made leads out."""
    if not (os.path.isfile(exe) and os.access(exe, os.X_OK)):
        die(1, "uv made no hayfind command at %s" % exe)
    if not inside(os.path.realpath(exe), os.path.realpath(home)):
        die(3, "the installed hayfind command resolves outside the test home")
    bad = leaving(home, absolute_ok=True)
    if bad:
        die(3, "%d link(s) the install made lead out of the test home (%s)" % (len(bad), ", ".join(bad[:5])))


def cmd_profile(home, info_json, lock_dir, scanner, uv):
    info = json.loads(info_json)
    d = os.path.join(home, ".config", "hayfind")
    os.makedirs(d, mode=0o700, exist_ok=True)
    path = os.path.join(d, "profile.json")
    if os.path.lexists(path):
        die(3, "the test home has a profile already")
    write_json(path, {
        "contract": "profile", "contract_version": 1, "tier": info["tier"],
        "models": {"embedder": info["embedder"], "reranker": info["reranker"]},
        "roots": [],
        "sources": {"claude_transcripts": False, "apple_notes": False, "apple_reminders": False},
        "notify": {"backend": "log"}, "launchd": {"label_prefix": LABEL_PREFIX},
        "schedule": {"policy": "off"}, "timezone": "UTC",
        "gpu": {"lock_dir": lock_dir}, "tools": {os.path.basename(scanner): scanner, "uv": uv}})


def cmd_count(path, rc):
    """The number of models tests an unfiltered collection found; exit 1 when it found none, found a test
    without the marker, or couldn't collect."""
    with open(path, encoding="utf-8", errors="replace") as f:
        text = f.read()
    m = re.search(r"(\d+)(?:/(\d+))? tests? collected(?: \((\d+) deselected\))?", text)
    n = int(m.group(1)) if m else 0
    deselected = int(m.group(3) or 0) if m else 0
    if re.search(r"\d+ errors? in |error(s)? during collection", text):
        die(1, "the models tests didn't collect cleanly (pytest exit %s):\n%s" % (rc, text[-2000:]))
    if n == 0:
        die(1, "no models test was collected (pytest exit %s)" % rc)
    if deselected:
        die(1, "%d test(s) in tests/models lack the models marker, so the gate would never run them" % deselected)
    if int(rc) != 0:
        die(1, "collecting the models tests failed (pytest exit %s)" % rc)
    print(n)


def cmd_verdict(path, rc, expected, label):
    import xml.etree.ElementTree as ET
    rc, expected = int(rc), int(expected)
    try:
        root = ET.parse(path).getroot()
    except (OSError, ET.ParseError):
        die(1, "%s failed: pytest wrote no report (exit %d)" % (label, rc))
    suites = [root] if root.tag == "testsuite" else root.findall("testsuite")
    count = {k: sum(int(s.get(k, 0)) for s in suites) for k in ("tests", "skipped", "failures", "errors")}
    ran = count["tests"] - count["skipped"]
    problems = []
    if count["tests"] == 0:
        problems.append("no test ran")
    if count["skipped"]:
        problems.append("%d skipped" % count["skipped"])
    if count["failures"] or count["errors"]:
        problems.append("%d failed, %d errors" % (count["failures"], count["errors"]))
    if ran < expected:
        problems.append("%d of the %d collected tests ran" % (ran, expected))
    elif count["tests"] != expected:
        problems.append("%d tests ran where %d were collected" % (count["tests"], expected))
    if rc != 0 and not problems:
        problems.append("pytest exited %d" % rc)
    if problems:
        die(1, "%s failed: %s" % (label, "; ".join(problems)))
    print("%s: %d of %d ran and passed, none skipped" % (label, ran, expected))


def _own_processes(pgrep, *flags):
    """{pid: command line} of this account's processes, by pgrep (which, unlike /bin/ps, isn't setuid and so runs
    inside a sandbox); without -a pgrep leaves out itself and its callers. Exit 1 when the listing fails."""
    import subprocess
    argv = [pgrep] + list(flags) + ["-U", str(os.getuid()), "-l", "-f", "--", "."]
    try:
        p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    except OSError as e:
        die(1, "can't list this account's processes with %s: %s" % (pgrep, e))
    if p.returncode not in (0, 1):                      # 1: none matched; 2 and 3: pgrep couldn't do it
        die(1, "listing this account's processes failed (%s exited %d): %s"
            % (pgrep, p.returncode, p.stderr.strip()[-300:]))
    rows = {}
    for ln in p.stdout.splitlines():
        pid, _, cmd = ln.strip().partition(" ")
        if pid.isdigit():
            rows[int(pid)] = cmd
    return rows


def cmd_procs(home, pgrep):
    """The processes still running from the test home's state folder (its server, an embed), but this one and its
    callers. Exit 1 when the listing can't be trusted (it failed, or it doesn't show this run's own processes),
    so a check that can't run never passes."""
    if not _own_processes(pgrep, "-a").get(os.getppid()):
        die(1, "the process listing (%s) doesn't show this run's own processes, so it can't show the test home's"
            % pgrep)
    mark = os.path.join(home, ".hayfind") + os.sep
    for pid, cmd in sorted(_own_processes(pgrep).items()):
        if pid != os.getpid() and mark in cmd:
            print(pid)


def cmd_cleanup(home, token, acct):
    """Remove the test home (or, when the caller gave an empty folder, what this run put in it), but only the
    one this run's marker names."""
    import shutil
    try:
        with open(os.path.join(home, MARKER), encoding="utf-8") as f:
            mk = json.load(f)
    except (OSError, ValueError):
        die(1, "%s holds no marker of this run: left in place" % home)
    real = os.path.realpath(home)
    if mk.get("token") != token or real == os.sep or any(inside(h, real) for h in account_homes(acct)):
        die(1, "%s isn't this run's test home: left in place" % home)

    def again(func, path, _exc):
        try:
            os.chmod(os.path.dirname(path), 0o700)
            os.chmod(path, 0o700)
            func(path)
        except OSError:
            pass

    if mk.get("made"):
        shutil.rmtree(real, onerror=again)
    else:
        for n in os.listdir(real):
            p = os.path.join(real, n)
            if os.path.isdir(p) and not os.path.islink(p):
                shutil.rmtree(p, onerror=again)
            else:
                os.unlink(p)
    if os.path.lexists(os.path.join(real, MARKER)):
        die(1, "%s couldn't be removed whole" % home)


COMMANDS = {"pw-home": cmd_pw_home, "wheel-info": cmd_wheel_info, "prepare-home": cmd_prepare_home,
            "lock-dir": cmd_lock_dir, "fingerprint": cmd_fingerprint, "recheck": cmd_recheck, "seal": cmd_seal,
            "check-installed": cmd_check_installed, "profile": cmd_profile, "count": cmd_count,
            "verdict": cmd_verdict, "procs": cmd_procs, "cleanup": cmd_cleanup}

if __name__ == "__main__":
    COMMANDS[sys.argv[1]](*sys.argv[2:])
PY
}

hp() { "$py" -I -B -c "$HELPER" "$@"; }

# Everything a command of the gate runs with: only these, each inside the test home but PATH's tool folders.
child() { /usr/bin/env -i "${ENVV[@]}" "$@"; }
offline() {
  if [ "$sandbox" = 1 ]; then
    /usr/bin/env -i "${ENVV[@]}" "$sandbox_bin" -p "$OFFLINE_RULES" "$@"
  else
    child "$@"
  fi
}

standin() {   # standin NAME REAL...: the stand-in _HAYFIND_<NAME> names, never one of the real tools
  local var="_HAYFIND_$1" v r
  shift
  v="${!var:-/usr/bin/false}"
  case "$v" in /*) ;; *) fail 2 "$var must name a program by its absolute path" ;; esac
  [ -f "$v" ] && [ -x "$v" ] || fail 2 "$var names $v, which isn't a program"
  for r in "$@"; do
    if [ -e "$r" ] && [ "$v" -ef "$r" ]; then fail 2 "$var is the real ${r##*/}: the test hooks take stand-ins only"; fi
  done
  printf '%s\n' "$v"
}

finish() {
  local rc=$? pids="" n=0 prc=0
  set +eu
  if [ "$home_ready" = 1 ]; then
    if [ -n "$bin" ] && [ -x "$bin" ]; then child "$bin" server stop > /dev/null 2>&1; fi
    while true; do       # the server's own stop takes a moment: wait up to $settle seconds for it
      pids="$(hp procs "$home" "$pgrep_bin")"
      prc=$?
      if [ "$prc" != 0 ] || [ -z "$pids" ] || [ "$n" -ge "$settle" ]; then break; fi
      sleep 1
      n=$((n + 1))
    done
    if [ "$prc" != 0 ]; then
      echo "models-local: couldn't check for processes of the test home left running, so the gate fails" >&2
      [ "$rc" = 0 ] && rc=1
    elif [ -n "$pids" ]; then
      echo "models-local: processes of the test home were still running after the server stopped: $(echo $pids); stopped them" >&2
      kill $pids 2> /dev/null
      for n in 1 2 3 4 5; do
        sleep 1
        pids="$(hp procs "$home" "$pgrep_bin")" || break
        [ -z "$pids" ] && break
      done
      if [ -n "$pids" ]; then kill -9 $pids 2> /dev/null; fi
      [ "$rc" = 0 ] && rc=1
    fi
  fi
  if [ -n "$fp_before" ] && [ -f "$fp_before" ]; then
    if ! hp recheck "$fp_before" "$acct" "$work/fingerprint-after.json"; then
      [ "$rc" = 0 ] && rc=1
    fi
  fi
  if [ "$home_ready" = 1 ]; then
    if [ "$keep" = 1 ]; then
      say "kept the test home: $home"
    elif ! hp cleanup "$home" "$token" "$acct"; then
      [ "$rc" = 0 ] && rc=1
    fi
  fi
  exit "$rc"
}

main() {
  wheel="" tier="" home_arg="" lock_dir="" share=0 keep=0 sandbox=1 py_from="" uv_from="" hub_from=""
  home_ready=0 home="" token="" bin="" fp_before="" work="" acct="" pgrep_bin=/usr/bin/pgrep settle=30
  while [ $# -gt 0 ]; do
    case "$1" in
      --wheel|--tier|--home|--gpu-lock-dir|--python-from|--uv-cache-from|--hub-from)
        [ $# -ge 2 ] && [ -n "$2" ] || fail 2 "$1 needs a value"
        case "$1" in
          --wheel) wheel="$2" ;;
          --tier) tier="$2" ;;
          --home) home_arg="$2" ;;
          --gpu-lock-dir) lock_dir="$2" ;;
          --python-from) py_from="$2" ;;
          --uv-cache-from) uv_from="$2" ;;
          --hub-from) hub_from="$2" ;;
        esac
        shift 2 ;;
      --share-gpu-lock) share=1; shift ;;
      --keep) keep=1; shift ;;
      --no-sandbox) sandbox=0; shift ;;
      -h|--help) sed -n '2,41p' "$0"; exit 0 ;;
      *) fail 2 "unknown argument $1 (scripts/models-local.sh --help)" ;;
    esac
  done
  [ -n "$wheel" ] || fail 2 "--wheel names the release's wheel to test"
  [ -n "$tier" ] || fail 2 "--tier names the tier to test: small or medium"
  case "$tier" in small|medium) ;; *) fail 2 "--tier is small or medium, not $tier" ;; esac
  if [ -n "$lock_dir" ] && [ "$share" = 0 ]; then
    fail 2 "--gpu-lock-dir names another hayfind's GPU lock folder: give --share-gpu-lock with it"
  fi
  if [ "$share" = 1 ] && [ -z "$lock_dir" ]; then fail 2 "--share-gpu-lock needs --gpu-lock-dir"; fi
  case "$lock_dir" in ""|/*) ;; *) fail 2 "--gpu-lock-dir must be an absolute path" ;; esac
  case "$wheel" in /*) ;; *) wheel="$PWD/$wheel" ;; esac
  [ -f "$wheel" ] || fail 2 "no wheel at $wheel"

  py="${PYTHON:-python3}"
  case "$py" in
    /*) ;;
    */*) py="$PWD/$py" ;;
    *) py="$(command -v "$py" || true)" ;;
  esac
  [ -n "$py" ] && [ -f "$py" ] && [ -x "$py" ] || fail 2 "PYTHON (${PYTHON:-python3}) isn't a program: name an interpreter with pytest"
  HELPER="$(helper_code)"

  root="$(git -C "$(dirname "$0")" rev-parse --show-toplevel)" || fail 2 "run this from a checkout of hayfind"
  cd "$root"

  pw="$(hp pw-home)"
  if [ "${HAYFIND_FAKE_MODELS:-}" = 1 ]; then
    uname_bin="$(standin UNAME /usr/bin/uname)"
    sysctl_bin="$(standin SYSCTL /usr/sbin/sysctl)"
    sandbox_bin="$(standin SANDBOX_EXEC /usr/bin/sandbox-exec)"
    # every place the package's own hooks refuse (setup.py's UV_PLACES), and the uv on the caller's PATH
    uv="$(standin UV /opt/homebrew/bin/uv /usr/local/bin/uv "$pw/.local/bin/uv" "$pw/.cargo/bin/uv" "$(command -v uv || true)")"
    pgrep_bin="${_HAYFIND_PGREP:-/usr/bin/pgrep}"      # it only reads, so the real one is the default here
    case "$pgrep_bin" in /*) ;; *) fail 2 "_HAYFIND_PGREP must name a program by its absolute path" ;; esac
    [ -f "$pgrep_bin" ] && [ -x "$pgrep_bin" ] || fail 2 "_HAYFIND_PGREP names $pgrep_bin, which isn't a program"
    settle=2
    acct="${_HAYFIND_ACCOUNT_HOME:-}"
    case "$acct" in /*) ;; *) fail 2 "the test hooks need _HAYFIND_ACCOUNT_HOME: a stand-in account home, by its absolute path" ;; esac
    [ -d "$acct" ] || fail 2 "_HAYFIND_ACCOUNT_HOME ($acct) isn't a folder"
    [ "$acct" -ef "$pw" ] && fail 2 "_HAYFIND_ACCOUNT_HOME is the account's real home: the test hooks take a stand-in"
  else
    uname_bin=/usr/bin/uname sysctl_bin=/usr/sbin/sysctl sandbox_bin=/usr/bin/sandbox-exec
    uv="$(command -v uv || true)"
    for p in /opt/homebrew/bin/uv /usr/local/bin/uv "$pw/.local/bin/uv" "$pw/.cargo/bin/uv"; do
      if [ -z "$uv" ] && [ -x "$p" ]; then uv="$p"; fi
    done
    acct="$pw"
  fi

  os="$("$uname_bin" -s 2> /dev/null || true)"
  arch="$("$uname_bin" -m 2> /dev/null || true)"
  if [ "$os" != Darwin ] || [ "$arch" != arm64 ]; then
    fail 1 "the real-model gate runs on a Mac with Apple silicon (this is ${os:-unknown} ${arch:-unknown})"
  fi
  if [ "$("$sysctl_bin" -n sysctl.proc_translated 2> /dev/null || echo 0)" = 1 ]; then
    fail 1 "the real-model gate can't run under Rosetta: run it from an arm64 shell"
  fi
  [ -n "$uv" ] && [ -x "$uv" ] || fail 1 "uv isn't installed, or isn't on PATH (brew install uv)"
  scanner=""
  for name in betterleaks gitleaks; do
    for p in "$(command -v "$name" || true)" "/opt/homebrew/bin/$name" "/usr/local/bin/$name"; do
      if [ -z "$scanner" ] && [ -n "$p" ] && [ -x "$p" ]; then scanner="$p"; fi
    done
  done
  [ -n "$scanner" ] || fail 1 "Betterleaks isn't installed (CONTRIBUTING.md): collect stores no text it can't scan"
  py_from="${py_from:-$acct/.local/share/uv/python}"
  uv_from="${uv_from:-$acct/.cache/uv}"
  hub_from="${hub_from:-$acct/.cache/huggingface/hub}"

  out="$(hp wheel-info "$wheel" "$tier")"
  { IFS= read -r python_version; IFS= read -r info; } <<< "$out"
  if [ -n "$lock_dir" ]; then lock_dir="$(hp lock-dir "$lock_dir" "$home_arg")"; fi

  trap finish EXIT
  trap 'exit 130' INT TERM
  line="$(hp prepare-home "$home_arg" "$acct")"
  IFS=$'\t' read -r home made token <<< "$line"
  home_ready=1
  say "test home: $home (made: $made)"
  work="$home/.gate"
  mkdir -m 700 "$work" "$home/tmp" "$home/corpus"
  fp_before="$work/fingerprint-before.json"
  hp fingerprint "$acct" "$fp_before"

  ENVV=(
    "HOME=$home" "HAYFIND_HOME=$home/.hayfind" "HAYFIND_PROFILE=$home/.config/hayfind/profile.json"
    "UV_TOOL_DIR=$home/.local/share/uv/tools" "UV_TOOL_BIN_DIR=$home/.local/bin"
    "UV_PYTHON_INSTALL_DIR=$home/.local/share/uv/python" "UV_PYTHON_BIN_DIR=$home/.local/bin"
    "UV_CACHE_DIR=$home/.cache/uv" "XDG_DATA_HOME=$home/.local/share" "XDG_CACHE_HOME=$home/.cache"
    "XDG_CONFIG_HOME=$home/.config" "XDG_BIN_HOME=$home/.local/bin"
    "HF_HOME=$home/.cache/huggingface" "HF_HUB_CACHE=$home/.cache/huggingface/hub"
    "TMPDIR=$home/tmp/" "PATH=$home/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin:${uv%/*}:${scanner%/*}:${py%/*}"
    "LANG=en_US.UTF-8" "USER=$(id -un)" "LOGNAME=$(id -un)"
    "UV_OFFLINE=1" "UV_NO_CONFIG=1" "UV_PYTHON_DOWNLOADS=never" "UV_NO_PROGRESS=1"
    "HF_HUB_OFFLINE=1" "TRANSFORMERS_OFFLINE=1" "HF_HUB_DISABLE_TELEMETRY=1" "DO_NOT_TRACK=1"
    "ORT_DISABLE_TELEMETRY=1" "TOKENIZERS_PARALLELISM=false" "PYTHONDONTWRITEBYTECODE=1"
    "HAYFIND_NO_LAUNCHD=1" "HAYFIND_NO_AUTODEPLOY=1"
    "HAYFIND_MODELS_HOME=$home" "HAYFIND_MODELS_CORPUS=$home/corpus" "HAYFIND_MODELS_TIER=$tier"
    "HAYFIND_MODELS_WHEEL=$wheel"
  )

  say "collect looks for secrets with $scanner"
  say "sealing the test home: clones of CPython $python_version, uv's cache and the $tier tier's pinned models"
  hp seal "$home" "$info" "$py_from" "$uv_from" "$hub_from"

  if [ "$sandbox" = 1 ]; then how="offline, the network denied"; else how="offline"; fi
  say "installing $(basename "$wheel") (uv tool install, $how)"
  rc=0
  offline "$uv" tool install --offline --python "${python_version%.*}" "$wheel" > "$work/uv-tool-install.log" 2>&1 || rc=$?
  if [ "$rc" != 0 ]; then tail -n 20 "$work/uv-tool-install.log" >&2; fail 1 "uv tool install exited $rc"; fi
  bin="$home/.local/bin/hayfind"
  hp check-installed "$home" "$bin"
  export HAYFIND_MODELS_BIN="$bin"
  ENVV+=("HAYFIND_MODELS_BIN=$bin")

  hp profile "$home" "$info" "${lock_dir:-$home/.hayfind/run}" "$scanner" "$uv"
  say "hayfind setup --venv on the $tier tier (offline)"
  rc=0
  offline "$bin" setup --root "$home/corpus" --venv > "$work/setup.log" 2>&1 || rc=$?
  if [ "$rc" != 0 ]; then tail -n 30 "$work/setup.log" >&2; fail 1 "hayfind setup exited $rc (its log: $work/setup.log)"; fi
  hp check-installed "$home" "$bin"

  rc=0
  child "$py" -B -m pytest --noconftest -c tests/models/pytest.ini --collect-only -q -m models tests/models \
    > "$work/collect.txt" 2>&1 || rc=$?
  expected="$(hp count "$work/collect.txt" "$rc")"
  say "running the $expected models tests on the $tier tier"
  rc=0
  child "$py" -B -m pytest --noconftest -c tests/models/pytest.ini -q -rs --junitxml "$work/models.xml" \
    -m models tests/models || rc=$?
  hp verdict "$work/models.xml" "$rc" "$expected" "the models tests"
  if [ "$sandbox" = 1 ]; then
    say "running them again with the network denied"
    rc=0
    /usr/bin/env -i "${ENVV[@]}" "$sandbox_bin" -p "$OFFLINE_RULES" "$py" -B -m pytest --noconftest \
      -c tests/models/pytest.ini -q -rs --junitxml "$work/models-offline.xml" -m models tests/models || rc=$?
    hp verdict "$work/models-offline.xml" "$rc" "$expected" "the network-denied pass"
  else
    say "no network-denied pass of its own (--no-sandbox: the caller's sandbox denies the network)"
  fi
  say "the real-model gate passed on the $tier tier"
}

main "$@"
