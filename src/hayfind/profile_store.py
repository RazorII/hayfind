"""profile_store.py: the one writer of the profile, and what it keeps beside it (docs/contracts.md 4.1).

    seen = read()                              the profile as it is now, to work a change out from
    done = mutate(change, who="…")             change(object) -> the new object; written, kept and noted -> Written
    mutate(change, who="…", seen=seen)         the same after a question: Changed when the file isn't `seen` any more
    mutate(change, who="…", seen=seen, yes=True)   and the person was shown what goes and said yes
    create(data, who="…", path=p)              the first profile, only where nothing is; None when something is
    accepted(), rules_now()                    the rules the person said yes to; the rules in force. Equal: a yes
    after_hand_edit()                          what a collect calls: keeps a profile somebody else changed
    history(), kept(), last_good(), before_locations()   what `config history` and `config undo` show
    folder("plans")                            where prepared plans lie
    renew_old_form()                           what a `forget` calls: the file for going back to 0.1.6, made again
    waiting()                                  is something left out still in the index, so going back is too early
    forgotten_in_016()                         files forgotten in 0.1.6: their names there and here
    going_back(data, profile)                  the settings in the form 0.1.6 reads
    opened(raw)                                a profile's object; one in that form with its rows and switches back
    with_schedule(data, big=…, new=…)          the object with both schedule keys, and without schedule.policy

Every change of the profile goes through here, under one lock, so none is lost:

1. The lock is on the folder the profile lies in (a link followed), taken for the write alone. Never ask a question
   while it's held: read() before the question, and give what it returned as `seen` afterwards.
2. `change` works on the file's own JSON object, unknown keys and all, never on config.Profile's data, which has none.
3. The new profile must load, and pass the checks of CHECKS whose keys change, before anything is written.
4. The profile as it was is kept, the history gets its line and the yes is recorded, then the new file takes the old
   one's place in one rename. At every moment the profile is the old one or the new one, whole. A line of the history
   whose write was cut off is told apart by the file's hash.

A yes is a hash of the rules (rules_now()) that lies beside the history, never in the profile, so no copied or
edited profile carries one. Only a caller that showed the person what goes passes yes=True. Every other write leaves
the yes alone when the rules stay. When they change, or were changed by hand, the yes is over: rules set back later are
no yes to take out what came in meanwhile.

In the state folder, all 0600 in folders of 0700 (folder names stand in them: none of it goes into a log):

    settings/history.jsonl          who changed what and when, a line for each write
    settings/accepted.json          the yes
    settings/kept/…                 the profile in force and the last ten before it, each with its number and hash
    settings/before-locations.json  the profile from before the folders became one list; kept for good
    settings/plans/                 prepared plans
    settings/apps-to-delete.json    the apps that are off whose entries the person said may go, each with the profile's
                                    file as it was then (removal.app_delete)
    settings/from-0.1.6.json        forgotten_in_016()'s answer, once somebody came back from 0.1.6

And in the state folder itself, for the person to copy over the profile when they go back to 0.1.6:

    profile-for-0.1.6.json          today's settings as 0.1.6 reads them, new with every write

Without a state folder (no setup yet) the profile is written and nothing is kept; a yes is refused there.

Standard library only; runs on /usr/bin/python3 3.9. Imports neither common nor guard at import: `config undo` and
`config history` run when the profile can't be used, and common stops on such a profile.
"""
from __future__ import annotations

import collections
import contextlib
import copy
import errno
import fcntl
import fnmatch
import functools
import hashlib
import importlib
import json
import os
import re
import stat
import threading
import time
import unicodedata

from hayfind import config
from hayfind import statefolder

SETTINGS = "settings"
HISTORY, ACCEPTED, KEPT, BEFORE, PLANS = ("history.jsonl", "accepted.json", "kept", "before-locations.json", "plans")
OLD_FORM = "profile-for-0.1.6.json"        # in the state folder: README names it
OLD_FORM_OF = "for-0.1.6.json"             # what it was made from: the profile, and the files forgotten by then
FROM_016 = "from-0.1.6.json"
APPS_FILE = "apps-to-delete.json"          # the yeses to deleting an app's entries (removal.app_delete)
KEEP = 10                                  # old profiles, beside the one in force
LOCK_WAIT = 10.0                           # seconds
DISK_WAIT = 2.0                            # seconds one look at a folder is waited for (_in_time)
FORM_WAIT = 3.0                            # seconds a write that has the lock waits for the form of 0.1.6
DISK_GRACE = 0.2                           # and once that is used up in one reading: enough for a disk that answers
_KEPT_NAME = re.compile(r"(\d{6,})-(\d{8}T\d{6}Z)-([0-9a-f]{64})\.json\Z")
_NEW = ".hayfind-new"                      # the end of a file that isn't in its place yet

# The settings an app may change through the setup server. An allowlist: whatever isn't here is refused.
# So the schedule's are named one by one, and a new one has to be decided on.
SETUP_KEYS = ("locations", "sources.claude_transcripts", "sources.apple_notes", "sources.apple_reminders",
              "schedule.policy", "schedule.big", "schedule.new", "schedule.night", "schedule.idle_min_s",
              "schedule.heavy_needs_ac", "schedule.light_on_battery", "schedule.thermal_max", "schedule.pressure_max",
              "schedule.quiet_hours", "models.embedder", "names.search", "order.first")

# Checks of keys against each other, for writes only, so that a profile that has both still loads: each is
# (the dotted keys, "module:function"), called with the new config.Profile when one of the keys changes; it returns
# None or the sentence the person reads.
CHECKS = (
    (("schedule.night",), "hayfind.when:check_length"),
    (("schedule.night", "schedule"), "hayfind.when:check_used_night"),
    (("schedule.quiet_hours", "schedule.night", "schedule.big", "schedule.new", "schedule.policy"),
     "hayfind.when:check_clash"),
    (("order.first", "order"), "hayfind.order:check"),
)

MARK = config.MARK                         # in a profile in 0.1.6's form: what was written there for 0.1.6
SWITCHES = "sources."
# What locations.old_keys() makes the keys for 0.1.6 from is everywhere else: the folder keys, and where the readers
# find an app's or a plug-in's documents. A key that isn't here is compared before old ones are used again (_by_last).
NO_PLACES = ("contract", "contract_version", "tier", "models", "sources", "tags", "schedule", "memory", "timezone",
             "notify", "launchd", "tools", "pools", "gpu", "pages", "scans", "names", "order", "suggest", "bench",
             "log")

TEXT_CHANGED = "Your settings changed while this question was open, so nothing was applied. Run it again: %s"
TEXT_BUSY = "another program is changing the profile"
TEXT_NOT_LISTED = "%s can't be changed through the setup server"
TEXT_BOTH = "the schedule is off, so say both: schedule.big and schedule.new"


class Changed(Exception):
    """The profile isn't the one the person was asked about. Nothing was written. text(command) is what they read."""

    def __init__(self):
        Exception.__init__(self, "the profile changed meanwhile")

    @staticmethod
    def text(command):
        return TEXT_CHANGED % command


class Refused(ValueError):
    """A change that isn't allowed; str(e) is the sentence, `key` the setting."""

    def __init__(self, text, key=None):
        ValueError.__init__(self, text)
        self.key = key


class Busy(OSError):
    """Another program held the lock for LOCK_WAIT seconds."""

    def __init__(self):
        OSError.__init__(self, errno.EAGAIN, TEXT_BUSY)


# `data` is the file's own object, opened() ({} when there is no file, None when it can't be read); `profile` the loaded
# one, None with `error` (a config.ProfileError) when it can't be used; `digest` the SHA-256 of its bytes, None
# without a file.
Seen = collections.namedtuple("Seen", "path digest data profile error")
# `changed` says whether the file was written; `changes` {dotted key: {"was", "now"}}; `id` the line in the history,
# `old_form` whether the file for 0.1.6 is up to date, forgotten files too (False: the next collect makes it).
Written = collections.namedtuple("Written", "path changed changes data profile id old_form")
Kept = collections.namedtuple("Kept", "number at digest path")
# `written` whether the file for 0.1.6 is there and new, `forgotten` whether it holds what was forgotten: False when the
# index can't be read now. `waiting`: waiting(), when it was asked for.
OldForm = collections.namedtuple("OldForm", "written forgotten waiting")
# `mark` names one time of going back; `names` {documents.path there: documents.path here}, only where they differ.
From016 = collections.namedtuple("From016", "mark names")

# ------------------------------------------------------------------ a disk that doesn't answer


class _NoAnswer(Exception):
    """The disk didn't say in time."""


_OUT = {}                                  # what was asked -> Event, set when the look comes back


def _in_time(what, step, wait):
    """step()'s result, or what it raised, within `wait` seconds, else _NoAnswer: a drive that is gone holds a look at
    it for minutes. While the look of the name `what` is out, the next is answered so at once and starts no thread.
    infolder.in_time does the same, but it needs hayfind.common, which reads the profile through this module."""
    before = _OUT.get(what)
    if before is not None and not before.is_set():
        raise _NoAnswer(what)
    done, got = threading.Event(), []

    def run():
        try:
            got.append((step(), None))
        except BaseException as e:                       # noqa: B036: raised again in the caller
            got.append((None, e))
        finally:
            done.set()
            if _OUT.get(what) is done:
                del _OUT[what]
    _OUT[what] = done
    try:
        threading.Thread(target=run, name="hayfind-disk", daemon=True).start()
    except RuntimeError:                                 # the system gives no more threads
        _OUT.pop(what, None)
        raise _NoAnswer(what) from None
    if not done.wait(wait):
        raise _NoAnswer(what)
    value, error = got[0]
    if error is not None:
        raise error
    return value


class _Patient(object):
    """Looks at the folders of one profile, one after the other: those that a drive doesn't answer have DISK_WAIT
    seconds together, then DISK_GRACE each."""

    def __init__(self):
        self.left = DISK_WAIT

    def ask(self, what, step, instead):
        """step()'s result, `instead` when it doesn't come in time."""
        start = time.monotonic()
        try:
            return _in_time(what, step, max(self.left, DISK_GRACE))
        except _NoAnswer:
            return instead
        finally:
            self.left -= time.monotonic() - start


# A folder on a drive that doesn't answer, in setup and in status.
NO_ANSWER = "%s can't be looked at now, because a drive isn't answering. It stays as it is."


def _plainly(path):
    return unicodedata.normalize("NFC", os.path.normpath(path))


def _below(path, folder):
    """Is `path` the folder `folder` or in it, by the text alone? Letters don't count: what can't be told is taken for
    the same."""
    path, folder = path.casefold(), folder.casefold()
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def _there(path):
    try:
        os.lstat(os.path.realpath(path))
    except (FileNotFoundError, NotADirectoryError):
        return False
    except (OSError, ValueError):                        # it's there, and macOS won't show it; or nobody can tell
        return True
    return True


class Looks(object):
    """Looks at the folders of a list, each with a limit: the first one a drive doesn't answer is waited for DISK_WAIT
    seconds, any after it DISK_GRACE. A folder that gave no answer is `silent` from then on: it isn't asked about again,
    nor is what lies in it."""

    def __init__(self):
        self.silent = set()

    def far(self, path):
        """Is this a silent folder, or in one?"""
        return any(_below(_plainly(path), s) for s in self.silent)

    def ask(self, path, step, instead=None):
        """step()'s result, `instead` when the drive that holds `path` doesn't answer."""
        if self.far(path):
            return instead
        try:
            return _in_time(path, step, DISK_GRACE if self.silent else DISK_WAIT)
        except _NoAnswer:
            self.silent.add(_plainly(path))
            return instead

    def there(self, path):
        """Is there something where `path` leads? None when the drive doesn't say. A place the guard refuses by its name
        isn't looked at: the folder it's in is asked, and says no more than that its drive answers."""
        from hayfind import guard
        at = path
        while at != "/" and guard.refuse(at, is_dir=True):
            at = os.path.dirname(at)
        got = self.ask(path, functools.partial(_there, at))
        return got if at == path or got is None else True

    def folders(self, s):
        """{folder: there()} of every folder that rules for the locations.Settings `s` look at, listed, left out or one
        that names documents. With none of them silent the rules can be made without waiting for a drive."""
        return {p: self.there(p) for p in ([r.path for r in s.rows] if s.rows is not None else
                                           list(s.roots) + list(s.exclude)) + list(s.id_roots)}


# ------------------------------------------------------------------ reading


def read(path=None, env=None):
    """The profile as it is now, as Seen. Never raises for a profile that can't be used: `error` says why."""
    try:
        blob, p = config.read_bytes(path, env)
    except config.ProfileError as e:
        return Seen(e.path, None, None, None, e)
    if blob is None:
        return Seen(p, None, {}, config.Profile(config.defaults(), None, (), env=env, given={}), None)
    data = prof = error = None
    try:
        data = opened(config.parse(blob, p), env)[0]
        prof = config.loads(blob, source=p, env=env)
    except config.ProfileError as e:
        error = e
    return Seen(p, _digest(blob), data, prof, error)


def _digest(blob):
    return None if blob is None else hashlib.sha256(blob).hexdigest()


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _utf8(text):
    """A JSON text's bytes. Half a surrogate pair, which JSON can hold as an escape and UTF-8 can't, stays an escape."""
    return re.sub(r"[\ud800-\udfff]", lambda m: "\\u%04x" % ord(m.group()), text).encode("utf-8")


def _text(obj):
    return _utf8(json.dumps(obj, indent=2, ensure_ascii=False) + "\n")


def _same(a, b):
    """Equal as JSON: 1 isn't true, as it is for Python."""
    return json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)


_NOT_THERE = object()


def _touched(old, new, at=()):
    """(the keys that lead there, before, after) of everything that differs, _NOT_THERE for a key that isn't there: a
    null isn't that, and an object without keys counts too."""
    for k in list(old) + [k for k in new if k not in old]:
        a, b = old.get(k, _NOT_THERE), new.get(k, _NOT_THERE)
        x, y = [v if isinstance(v, dict) else {} if v is _NOT_THERE else None for v in (a, b)]
        if x is not None and y is not None and (x or y or a is not _NOT_THERE and b is not _NOT_THERE):
            for t in _touched(x, y, at + (str(k),)):
                yield t
        elif a is _NOT_THERE or b is _NOT_THERE or not _same(a, b):
            yield at + (str(k),), a, b


def difference(old, new):
    """{dotted key: {"was", "now"}} of what differs between two profile objects; None stands for a key that isn't
    there."""
    return {".".join(at): {"was": None if a is _NOT_THERE else a, "now": None if b is _NOT_THERE else b}
            for at, a, b in _touched(old, new)}

# ------------------------------------------------------------------ the state folder's part


def folder(name=None, env=None, make=True):
    """The path of the settings folder, or of `name` in it, made when missing. statefolder.Missing without a state
    folder."""
    home = config.state_home(env)
    path = os.path.join(home, SETTINGS, *([name] if name else []))
    return str(statefolder.make(path, home)) if make else path


def _file(name, env):
    return os.path.join(folder(None, env, make=False), name)


def _bytes(path):
    """A state file's bytes, None when it isn't there. Any other failure is an error, never "nothing there"."""
    try:
        with open(path, "rb") as f:
            return f.read()
    except FileNotFoundError:
        return None


def _stage(path, blob, mode=0o600):
    """`blob` in a new file beside `path`, on the disk: its name, ready to be renamed to `path`."""
    head, tail = os.path.split(path)
    tmp = os.path.join(head, ".%s.%s%s" % (tail, os.urandom(4).hex(), _NEW))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
            f.flush()
            os.fchmod(f.fileno(), mode)
            os.fsync(f.fileno())
    except BaseException:
        _drop(tmp)
        raise
    return tmp


def _tidy(where, start="."):
    """Under the lock: takes away what a write that was cut off left in a folder."""
    with contextlib.suppress(OSError):
        for n in os.listdir(where):
            if n.startswith(start) and n.endswith(_NEW):
                _drop(os.path.join(where, n))


def _tidy_all(real, env):
    home = config.state_home(env)
    _tidy(os.path.dirname(real), ".%s." % os.path.basename(real))
    _tidy(home, ".%s." % OLD_FORM)
    _tidy(os.path.join(home, SETTINGS))
    _tidy(os.path.join(home, SETTINGS, KEPT))


def _put(path, blob):
    tmp = _stage(path, blob)
    try:
        os.replace(tmp, path)
    except BaseException:
        _drop(tmp)
        raise


def _drop(path):
    with contextlib.suppress(OSError):
        os.unlink(path)


def _append(line, env):
    """One line at the end of the history, on the disk; a line that was cut off before it stays by itself."""
    blob = _utf8(json.dumps(line, ensure_ascii=False, sort_keys=True) + "\n")
    fd = os.open(_file(HISTORY, env), os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+b", buffering=0) as f:
        size = f.seek(0, os.SEEK_END)
        if size and os.pread(f.fileno(), 1, size - 1) != b"\n":
            blob = b"\n" + blob
        if f.write(blob) != len(blob):
            raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC))
        os.fsync(f.fileno())


def _lines(env):
    """The history's entries, oldest first, each with `done` as history() says, and `open` while no line has said so."""
    out, by_id = [], {}
    for raw in (_bytes(_file(HISTORY, env)) or b"").split(b"\n"):
        try:
            d = json.loads(raw.decode("utf-8"))
        except (ValueError, RecursionError):
            continue                                     # a line cut off, or nothing
        if not isinstance(d, dict) or not isinstance(d.get("id"), str):
            continue
        if all(k in d for k in ("at", "who", "changes", "yes", "before", "after")):
            d["open"] = "done" not in d
            d.setdefault("done", None)
            by_id[d["id"]] = d
            out.append(d)
        elif d["id"] in by_id and "done" in d:
            by_id[d["id"]].update(done=d["done"], open=False)
    return out


def _judge(entry, digest):
    """Whether a write that was cut off happened, by the hash of what was there next: True, False, None (neither)."""
    if entry["after"] == entry["before"]:
        return None
    return True if digest == entry["after"] else False if digest == entry["before"] else None


def history(env=None):
    """What changed in the settings, oldest first: dicts with `id`, `at`, `who` (the program; None: not through
    hayfind, found at `at`), `changes` ({dotted key: {"was", "now"}}), `yes`, `before` and `after` (hashes of the file)
    and `done`: True, False for a write that didn't happen, None when nothing can tell."""
    out, seen = _lines(env), read(env=env)
    if out and out[-1]["open"] and (seen.digest is not None or seen.error is None):
        out[-1]["done"] = _judge(out[-1], seen.digest)
    for e in out:
        del e["open"]
    return out


def changed_since(env=None):
    """True when the profile isn't as hayfind last wrote or found it: somebody else changed it. False as well before
    the first write."""
    last = _last(history(env))
    return last is not None and last["after"] != read(env=env).digest


def _last(entries):
    return next((e for e in reversed(entries) if e["done"]), None)


def kept(env=None):
    """The profiles kept, newest first, the one in force included, as Kept(number, at, digest, path)."""
    try:
        names = os.listdir(_file(KEPT, env))
    except FileNotFoundError:
        return []
    found = [(m, os.path.join(_file(KEPT, env), n)) for n, m in ((n, _KEPT_NAME.match(n)) for n in names) if m]
    return sorted((Kept(int(m.group(1)), m.group(2), m.group(3), p) for m, p in found), reverse=True)


def open_kept(k, env=None):
    """A kept profile as Seen; `error` when it can't be used or isn't what was kept."""
    seen = read(k.path, env)
    if seen.error is None and seen.digest != k.digest:
        return seen._replace(profile=None, error=config.ProfileError("unreadable", "%s was changed" % k.path))
    return seen


def last_good(env=None):
    """(Kept, Seen) of the newest profile that can be used and isn't the one in force, or None."""
    now = read(env=env).digest
    for k in kept(env):
        if k.digest != now:
            seen = open_kept(k, env)
            if seen.error is None:
                return k, seen
    return None


def before_locations(env=None):
    """The profile from before its folders became one list, as Seen, or None when they never have."""
    p = _file(BEFORE, env)
    return read(p, env) if os.path.lexists(p) else None


def _keep(blob, env):
    """Keeps `blob` as the newest profile, unless it is that already."""
    have = kept(env)
    if have and have[0].digest == _digest(blob) and open_kept(have[0], env).digest == have[0].digest:
        return
    name = "%06d-%s-%s.json" % (have[0].number + 1 if have else 1, time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()),
                                _digest(blob))
    where = folder(KEPT, env)
    _put(os.path.join(where, name), blob)


def _prune(env):
    for k in kept(env)[KEEP + 1:]:
        _drop(k.path)

# ------------------------------------------------------------------ the yes


def rules_now(profile=None, env=None):
    """The hash of the rules in force (or of `profile`'s), to compare with accepted(): the rules, the naming list, whose
    change gives documents another name, and where each folder leads, which a link can change with no word in the
    profile. Whoever holds a profile it read earlier (a collect) asks with that one. A folder whose drive doesn't answer
    counts by its text, as one that isn't there: a yes to rules with a link there doesn't hold meanwhile."""
    from hayfind import locations
    prof = config.load(env=env) if profile is None else profile
    s = locations.settings(prof.get, env)
    folders = [r.path for r in s.rows] if s.rows is not None else list(s.roots) + list(s.exclude)
    disk = _Patient()
    leads = {p: disk.ask(("leads", p), functools.partial(os.path.realpath, p), os.path.abspath(p))
             for p in folders + list(s.id_roots)}
    return _digest(_text({"rules": locations.fingerprint(s), "naming": list(s.id_roots),
                          "leads": sorted(leads.items())}))


def accepted(env=None):
    """The hash of the rules the person last said yes to after seeing what goes, or None. It counts only while it
    equals rules_now()."""
    blob = _bytes(_file(ACCEPTED, env))
    try:
        d = json.loads(blob.decode("utf-8")) if blob else None
    except (ValueError, RecursionError):
        return None
    rules = d.get("rules") if isinstance(d, dict) else None
    return rules if isinstance(rules, str) else None


def yes_mark(env=None):
    """Something that is another one with each yes, also with a second one to the same rules."""
    return _digest(_bytes(_file(ACCEPTED, env)))


def _rules_of(blob, env):
    """rules_now() of a profile's bytes; None for one that can't be used."""
    try:
        return rules_now(config.loads(blob, env=env), env)
    except config.ProfileError:
        return None


def _set_yes(blob, env):
    """The yes file with these bytes; None takes it away."""
    path = _file(ACCEPTED, env)
    if blob is not None:
        _put(path, blob)
    elif os.path.lexists(path):
        os.unlink(path)


def stamp(path=None, env=None):
    """[inode, time of the last change, size] of the profile's file, None without one. Any write changes it, one that
    puts back what was there too, which a hash can't tell."""
    try:
        st = os.stat(config.place(env)[0] if path is None else path)
    except (OSError, ValueError):
        return None
    return [st.st_ino, st.st_mtime_ns, st.st_size]


def apps_said(env=None):
    """{source: {"at", "profile"}}: the apps whose entries the person said yes to deleting, with the profile's stamp()
    of then. removal.apps_to_delete() says which of them count."""
    blob = _bytes(_file(APPS_FILE, env))
    try:
        d = json.loads(blob.decode("utf-8")) if blob else {}
    except (ValueError, RecursionError):
        return {}
    return {s: v for s, v in d.items() if isinstance(v, dict) and isinstance(v.get("profile"), list)} \
        if isinstance(d, dict) else {}


def put_apps(new, env=None):
    """Under the state folder's lock."""
    if new != apps_said(env):
        _put(os.path.join(folder(None, env), APPS_FILE), _text(new))


def carry_apps(was, now, changes, env):
    """After hayfind's own write, under the locks: a yes that belonged to the profile's file as it `was` belongs to it
    as it is `now`, unless something was switched on. One for any other state of the file stays behind, and is over."""
    said = apps_said(env)
    on = any((k + ".").startswith(SWITCHES) and c.get("now") is not False for k, c in changes.items())
    if said and was is not None and now is not None and not on:
        put_apps({s: dict(v, profile=now) if v["profile"] == was else v for s, v in said.items()}, env)


# ------------------------------------------------------------------ the schedule's old key


def _profile(data, env):
    return config.Profile(config.merge(config.defaults(), data), None, (), env=env, given=data)


def with_schedule(data, big=None, new=None, env=None):
    """The profile object `data` with schedule.big and schedule.new both in it and schedule.policy taken out: what
    isn't given stays as config.schedule_in_force() says it is now. Refused from an old `off` when only one is given:
    the other would start something nobody asked for."""
    was_big, was_new, _why = config.schedule_in_force(_profile(data, env))
    if was_big == "off" and None in (big, new):
        raise Refused(TEXT_BOTH, "schedule.big" if big is None else "schedule.new")
    rest = {k: v for k, v in (data.get("schedule") or {}).items() if k != "policy"}
    return dict(data, schedule=dict(rest, big=big or was_big, new=new or was_new))


def _one_schedule(base, new, env):
    """`new` with one way of saying the schedule: a change of schedule.big or schedule.new writes both and takes the old
    key out, and an old key that says the same as the new ones goes with any write. One the change itself wrote stays,
    as in a profile `config undo` brings back."""
    said = {k: config.at(new, "schedule." + k) for k in ("big", "new")}
    old = config.at(new, "schedule.policy")
    if not any(said.values()) or old is not None and old != config.at(base, "schedule.policy"):
        return new
    changed = {k: v for k, v in said.items() if v is not None and v != config.at(base, "schedule." + k)}
    if changed and not (old is None and all(said.values())):
        pair = with_schedule(base, env=env, **changed)["schedule"]
        said = {k: pair[k] for k in said}
    elif old is None or config.schedule_in_force(_profile(new, env))[2] != "new":
        return new
    rest = {k: v for k, v in new["schedule"].items() if k != "policy"}
    return dict(new, schedule=dict(rest, **{k: v for k, v in said.items() if v is not None}))

# ------------------------------------------------------------------ going back to 0.1.6


def _put_in(data, dotted, value):
    *up, last = dotted.split(".")
    for part in up:
        data = data.setdefault(part, {})
    data[last] = value


def _take_out(data, dotted):
    """The value at a dotted key, taken out of `data`; None when it isn't there."""
    *up, last = dotted.split(".")
    for part in up:
        data = data.get(part)
        if not isinstance(data, dict):
            return None
    return data.pop(last, None)


def _ask_index(table, sql, env):
    """The rows `sql` finds, read from the index as it is and without a lock; [] without an index or `table`, None when
    it can't be read. hayfind.common isn't asked: it stops the program on a profile it can't use."""
    import sqlite3
    from urllib.parse import quote
    path = os.path.join(config.state_home(env), "index.db")
    try:
        os.stat(path)
    except FileNotFoundError:
        return []
    except OSError:
        return None
    for how in ("mode=ro", "immutable=1"):
        db = None
        try:
            db = sqlite3.connect("file:%s?%s" % (quote(path), how), uri=True, timeout=1)
            if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
                return []
            return db.execute(sql).fetchall()
        except sqlite3.Error:
            # the system's SQLite opens no database in WAL mode to read whose -wal and -shm are gone; without them the
            # file itself is all there is
            if os.path.lexists(path + "-wal"):
                return None
        finally:
            if db is not None:
                db.close()
    return None


def _forgotten(env):
    """The names (documents.path) of the files the person has forgotten, sorted, without those in archives, which 0.1.6
    doesn't read; None when the index can't be read."""
    rows = _ask_index("forgotten", "SELECT path, doc_id FROM forgotten WHERE doc_id LIKE 'file:%' "
                      "AND doc_id NOT LIKE '%//%'", env)
    return rows if rows is None else tuple(sorted({unicodedata.normalize("NFC", p or d[len("file:"):])
                                                   for p, d in rows}))


def waiting(env=None):
    """True while the index still holds a file that the folders leave out, False when it holds none, None when nobody
    can tell now. A folder that is only taken off the list is in neither of 0.1.6's keys, so 0.1.6 would keep and find
    what is there of it: going back is right once a collect has removed it. A collect that left nothing over notes it,
    and while the note holds (settled.holds) that is the answer. Else it asks the disk about each file up to the first
    such: some seconds for 30,000."""
    seen = read(env=env)
    if seen.error is not None:
        return None
    if seen.data.get("locations") is None:
        return False                                     # 0.1.6 goes by the same rules, and removes it itself
    from hayfind import locations, members, settled
    try:
        told = _ask_index("documents", settled.ASK, env)
        links = _ask_index("link_targets", settled.LINKS, env)
        rules, sure = locations.Rules(locations.settings(seen.profile.get, env)), True
        if told and links is not None and settled.holds(told, links, rules_now(seen.profile, env), rules.s, rules.where):
            return False
    except (SystemExit, ValueError, OSError):
        return None
    rows = _ask_index("documents", "SELECT path, doc_id FROM documents WHERE source='file'", env)
    if rows is None:
        return None
    try:
        archives = {}                                    # id -> the answer for the archive that files inside lie in
        for p, d in rows:
            place, whole = rules.where(p or d[len("file:"):]), members.archive_of(d)
            if whole not in archives or whole == d:
                a = None if place is None else rules.read(place)
                if whole != d:
                    archives[whole] = a
            else:
                a = archives[whole]
            if a is not None and a.known and a.yes:
                inner = rules.left_inside(place, d)
                a = a if inner is None else inner
            if a is None or not a.known:
                sure = False
            elif not a.yes:
                return True
    except (SystemExit, ValueError, OSError):
        return None
    return False if sure else None


def _names(data, env):
    """_forgotten() where it matters: without rows 0.1.6 names every file as this version does."""
    return _forgotten(env) if data.get("locations") is not None else ()


def _short(name):
    return hashlib.sha256(unicodedata.normalize("NFC", name).encode("utf-8", "surrogatepass")).hexdigest()[:16]


def going_back(data, profile, env=None, forgotten=(), old=None):
    """The settings `data` (`profile` when loaded) in the form 0.1.6 reads: its folder keys for the rows, its schedule
    key for the new two, and every other key as it stands, those 0.1.6 doesn't know too, so none is lost on the way.
    A profile with rows gets the mark as well, a key 0.1.6 leaves alone: what was written here for 0.1.6, and what
    opened() puts back. `forgotten` are the names (documents.path) of the forgotten files: one 0.1.6 would read under
    another name is an exclusion there. `old`: the locations.OldKeys, for whoever has them already; else the disk is
    asked."""
    out = copy.deepcopy(data)
    big, _new, why = config.schedule_in_force(profile)
    if why == "new":
        said = {"schedule.policy": config.old_policy(big)}
        _put_in(out, "schedule.policy", said["schedule.policy"])
        out[MARK] = {"wrote": dict(said), "only_old": {}, "back": {}}
    else:
        said = {}
    if out.get("locations") is not None:
        from hayfind import locations
        old = old or locations.old_keys(locations.settings(profile.get, env), forgotten)
        back = {k: _take_out(out, k) for k in config.FOLDER_KEYS + ("roots", "exclude.paths")}
        back.update((k, config.at(out, k)) for k in old.keys if k.startswith(SWITCHES))
        for k, v in old.keys.items():
            _put_in(out, k, v)
        out["contract_version"] = config.CONTRACT_VERSION
        out[MARK] = {"wrote": dict(old.keys, **said), "only_old": dict(old.only_old),
                     "back": {k: v for k, v in back.items() if v is not None}}
    return out


class _Spots(object):
    """The folders one profile names, each looked up once, so that a folder is the same in every compare whatever the
    disk says by then. One whose drive doesn't answer is told by its text."""

    def __init__(self, env):
        self.env, self.disk, self.held = env, _Patient(), {}

    def __call__(self, path):
        text = os.path.abspath(config.expand(path, self.env))
        if text not in self.held:
            self.held[text] = _Spot(*self.disk.ask(("a folder", text), lambda: _leads(text), (text, True)))
        return self.held[text]

    def is_file(self, spot):
        """True for a file, and when the disk doesn't say: then nothing comes back that 0.1.6 left out."""
        return self.disk.ask(("a file", spot.path), lambda: os.path.isfile(spot.path), True)


def _leads(path):
    """(where `path` leads, whether its volume knows no other letter case)."""
    from hayfind.setup import _pathconf                  # os.pathconf would hold every thread up on a dead drive
    real = at = os.path.realpath(path)
    while at != "/" and not os.path.lexists(at):
        at = os.path.dirname(at)
    try:
        return real, not _pathconf(at, _CASE_SENSITIVE)
    except (OSError, ValueError):
        return real, True


class _Spot(object):
    """A folder a key names, told by where it leads: links followed, without the name of macOS's data volume, in one
    Unicode form, and in one letter case where the volume knows no other. Both sides of every compare are made here."""

    def __init__(self, real, folds):
        p = unicodedata.normalize("NFC", real)
        self.path = p[len(_DATA_VOLUME):] if p.startswith(_DATA_VOLUME + "/") else p
        self.key = self.path.casefold() if folds else self.path

    def within(self, other):
        return self.key == other.key or self.key.startswith(other.key.rstrip("/") + "/")

    def in_any(self, others):
        return any(self.within(o) for o in others)


_DATA_VOLUME = "/System/Volumes/Data"
_CASE_SENSITIVE = 11                       # <unistd.h>: _PC_CASE_SENSITIVE


def _skipped(spot, top, at):
    """True when a default skip leaves `spot` out though the row at `top` is read. `at` is the _Spots."""
    from hayfind import locations
    places = [at(p) for p in locations.DEFAULT_PLACES]
    if any(spot.within(d) and d.within(top) and d.key != top.key for d in places):
        return True
    names = spot.key[len(top.key.rstrip("/")):].split("/")
    return any(fnmatch.fnmatchcase(n.casefold(), g.casefold()) for n in names for g in locations.DEFAULT_FOLDER_NAMES)


def _forward(raw, env):
    """`raw`, a profile in 0.1.6's form with its mark, as this version writes it: the rows, the naming list, the
    patterns and the switches from before going back, and then each difference between what stands in the old keys and
    what was written there. An entry that still stands as written says nothing, whatever changed beside it."""
    mark, out = raw[MARK], copy.deepcopy(raw)
    wrote, only_old, back = mark["wrote"], mark["only_old"], copy.deepcopy(mark["back"])
    if config.at(raw, "schedule.policy") == wrote.get("schedule.policy"):
        _take_out(out, "schedule.policy")                # as written: only a value 0.1.6 changed counts
    if set(wrote) == {"schedule.policy"}:                # folders that never moved: the schedule is all there was
        del out[MARK]
        return out

    at = _Spots(env)

    def spots(values):
        return {s.key: s for s in (at(v) for v in values or ())}
    was_in, was_out = spots(wrote["roots"]), spots(wrote["exclude.paths"])
    now_in, now_out = spots(config.at(raw, "roots")), spots(config.at(raw, "exclude.paths"))
    ours_in, ours_out = spots(only_old.get("roots")), spots(only_old.get("exclude.paths"))
    rows = [(at(r["path"]), r) for r in back["locations"]]
    stray = list(back.get("exclude.paths") or ())        # exclusions that stood beside the rows

    def without(gone):
        """The rows that gone(spot, row) names lose their `index`; what a row skips by name still counts below it."""
        rows[:] = [(s, {"path": r["path"], "skip": r["skip"]} if gone(s, r) else r) for s, r in rows
                   if r.get("skip") or not gone(s, r)]

    def drop(places, keep=()):
        without(lambda s, r: r.get("index") is True and s.in_any(places) and not s.in_any(keep))

    def say(spot, index):
        for i, (s, r) in enumerate(rows):
            if s.key == spot.key:
                rows[i] = (s, dict(r, index=index))
                return
        rows.append((spot, {"path": spot.path, "index": index}))
    # a root taken out: its rows go, but for what another root still reads
    drop([s for k, s in was_in.items() if k not in now_in and k not in ours_in],
         [s for k, s in now_in.items() if k not in ours_in])
    # an exclusion taken out: its place comes back where 0.1.6 reads it now. One hayfind wrote for a forgotten file
    # gives no row: what's forgotten is in the index, not here
    for k, s in was_out.items():
        if k in now_out or k in ours_out and at.is_file(s):
            continue
        without(lambda t, r: t.key == k and r.get("index") is False)
        stray = [p for p in stray if at(p).key != k]
        if s.in_any(now_in.values()) and not s.in_any(now_out.values()):
            above = max(((t, r) for t, r in rows if s.within(t) and isinstance(r.get("index"), bool)),
                        key=lambda x: len(x[0].key), default=None)
            if above is None or above[1]["index"] is False or _skipped(s, above[0], at):
                say(s, True)
    # an exclusion added: 0.1.6 reads nothing at or below it, whatever a root says
    new_out = [s for k, s in now_out.items() if k not in was_out]
    drop(new_out)
    for s in new_out:
        say(s, False)
    # a root added: a row, unless a place the person leaves out holds it, which 0.1.6 doesn't read either
    for k, s in now_in.items():
        if k not in was_in and not s.in_any([t for j, t in now_out.items() if j not in ours_out]):
            say(s, True)

    for k in (MARK, "roots"):
        out.pop(k, None)
    _take_out(out, "exclude.paths")
    out["contract_version"] = config.NEWEST_VERSION
    out["locations"] = [r for _s, r in rows]
    out["id_roots"] = back.get("id_roots") or [s.path for s in now_in.values()]
    for k, v in (("roots", back.get("roots")), ("exclude.paths", stray or None)):
        if v is not None:
            _put_in(out, k, v)
    patterns, late = list(back.get("exclude.patterns") or ()), config.at(raw, "exclude.patterns") or ()
    patterns = patterns + [p for p in late if p not in patterns] if isinstance(late, list) or not late else late
    if patterns:
        _put_in(out, "exclude.patterns", patterns)
    for k, v in wrote.items():
        if k.startswith(SWITCHES) and config.at(raw, k) is v:          # as written: what it was before counts
            _take_out(out, k)
            if k in back:
                _put_in(out, k, back[k])
    return out


def opened(raw, env=None):
    """(a profile's object as every reader and writer takes it, None or a warning). It is `raw`, but for one that
    hayfind wrote for 0.1.6 (going_back): that one comes back with its rows, and what was changed in 0.1.6 counts entry
    by entry. With a mark that can't be used the old keys count as they stand. A pattern the person added there, which
    0.1.6 never looks at, is no fault of the mark's: it comes along, and whoever checks the object says what is wrong
    with it. Writes nothing; the next write of the profile leaves the mark out."""
    if MARK not in raw:
        return raw, None
    if raw.get("contract_version") == config.CONTRACT_VERSION and raw.get("locations") is None:
        try:
            out = _forward(raw, env)
            try:
                config.loads(_text(out), env=env)
            except config.ProfileError as e:
                if e.key != "exclude.patterns" or config.at(raw, e.key) is None:
                    raise
            return out, None
        except (KeyError, TypeError, AttributeError, ValueError, OSError):     # config.ProfileError is a ValueError
            pass
    return {k: v for k, v in raw.items() if k != MARK}, "%s can't be used (ignored)" % MARK


def _old_form(data, profile, names, env):
    """The text of the file for 0.1.6, or None when it can't be worked out now: hayfind.common stops the program on a
    profile it can't use, and the one in place may still be that one. Its mark gets a number of its own, and what was
    forgotten by then, as hashes, for forgotten_in_016(). It asks the disk where each folder leads."""
    try:
        out = going_back(data, profile, env, names or ())
    except (SystemExit, Exception):                      # whatever it is, it's no reason to refuse the person's change
        return None
    if MARK in out:
        if "locations" in out[MARK]["back"]:             # without rows every file has the same name there
            out[MARK]["id"] = os.urandom(6).hex()
        if names is not None and "locations" in out[MARK]["back"]:
            out[MARK]["forgotten"] = [_short(n) for n in names]
    return _text(out)


def _soon(data, profile, names, env):
    """(the text of the file for 0.1.6 or None, whether it's _old_form()'s) for a write that has the lock. When a drive
    doesn't answer it's _by_last()'s, and the next collect makes it whole."""
    try:
        return _in_time("the settings for 0.1.6", lambda: _old_form(data, profile, names, env), FORM_WAIT), True
    except _NoAnswer:
        return _by_last(data, profile, env), False


def _by_last(data, profile, env):
    """_old_form() without a look at a folder: what is written for the folder list is taken from the file in place. None
    when that one can't be read as a whole or was made from another list, or from another key that isn't one of
    NO_PLACES; then it stays as it is. An app that is on now and off there stays off there: only the disk could say
    whether 0.1.6 would take out what is indexed of it."""
    from hayfind import locations
    p = os.path.join(config.state_home(env), OLD_FORM)
    lists = config.FOLDER_KEYS + ("roots", "exclude.paths")

    def others(d):
        return ({k: v for k, v in d.items() if k not in NO_PLACES + lists + ("exclude", MARK)},
                {k: v for k, v in (d.get("exclude") or {}).items() if "exclude." + k not in lists})

    def loaded(d):                                       # with its mark, loading it would ask for the folders
        return config.loads(_text({k: v for k, v in d.items() if k != MARK}), source=p, env=env)
    try:
        raw = config.parse(_bytes(p), p)
        was, mark = loaded(raw), raw[MARK]
        keys, only = dict(mark["wrote"]), dict(mark["only_old"])
        keys.pop("schedule.policy", None)
        if not (set(only) <= set(keys) and {"roots", "exclude.paths"} <= set(keys)
                and all(_same(config.at(raw, k), v) for k, v in keys.items())
                and all(_same(mark["back"].get(k), config.at(data, k)) for k in lists)
                and _same(others(raw), others(data))):
            return None
        on, there = (locations.settings(x.get, env).apps for x in (profile, was))
        for app in set(on) - set(there):
            keys[SWITCHES + app] = only[SWITCHES + app] = False
        out = going_back(data, profile, env, old=locations.OldKeys(keys, only))
        out[MARK]["id"] = os.urandom(6).hex()
        if "forgotten" in mark:                          # the exclusions speak of these
            out[MARK]["forgotten"] = mark["forgotten"]
        loaded(out)
        return _text(out)
    except (KeyError, TypeError, AttributeError, ValueError, OSError):     # config.ProfileError is a ValueError
        return None


def _stage_old_form(text, env):
    """_old_form()'s text in a file of its own, ready to be renamed; None for None."""
    return None if text is None else _stage(os.path.join(config.state_home(env), OLD_FORM), text)


def _made_of(digest, names):
    return _text({"profile": digest, "forgotten": None if names is None else _digest(_text({"names": list(names)}))})


def _place_old_form(tmp, digest, names, env):
    """Puts it in its place. True when it holds what was forgotten. `digest` is None for _by_last()'s: made from no
    profile, so the next collect makes it again."""
    try:
        os.replace(tmp, os.path.join(config.state_home(env), OLD_FORM))
    except BaseException:
        _drop(tmp)
        raise
    _put(_file(OLD_FORM_OF, env), _made_of(digest, names))
    return names is not None


def _has_old_form(digest, data, env):
    """True when the file for 0.1.6 is there and was made from the profile with this hash, whose object is `data`, and
    from what is forgotten now."""
    names = _names(data, env)
    return (names is not None and _bytes(_file(OLD_FORM_OF, env)) == _made_of(digest, names)
            and os.path.lexists(os.path.join(config.state_home(env), OLD_FORM)))


def renew_old_form(env=None, look=False):
    """Makes the file for going back to 0.1.6 again, for the profile as it is and what is forgotten by now: OldForm.
    Call it after every `forget`, once it's in the index. `look` asks waiting() too. Never raises for a file or a lock
    it can't have: the next collect makes what is missing. The disk is asked before the lock is taken, so a drive that
    doesn't answer keeps nobody else from the settings; under it, what was worked out is written when the profile and
    what is forgotten are still the same."""
    none = OldForm(False, False, None)
    for _turn in range(5):
        seen = read(env=env)
        if seen.error is not None or seen.digest is None or not os.path.isdir(config.state_home(env)):
            return none
        names = _names(seen.data, env)
        text = _old_form(seen.data, seen.profile, names, env)
        if text is None:
            return none
        try:
            with _locked(seen.path, env):
                if _digest(config.read_bytes(None, env)[0]) != seen.digest or _names(seen.data, env) != names:
                    continue
                folder(None, env)
                _tidy(config.state_home(env), ".%s." % OLD_FORM)
                told = _place_old_form(_stage_old_form(text, env), seen.digest, names, env)
        except (OSError, config.ProfileError):
            return none
        return OldForm(True, told, waiting(env) if look else None)       # without the lock: it can take a while
    return none


def forgotten_in_016(env=None):
    """For whoever changes the index: From016 of the last time somebody came back from 0.1.6, or None. A file forgotten
    there is in the table `forgotten` under the name it had there, so here it would come back, and another file with
    that name would stay out. Each such row gets its name of here (path and doc_id), all in one transaction, which also
    notes `mark` in the index: the same answer comes again and again, and is for one time only.

    Ask before a collect reads anything and before a `forget` is written: what was forgotten in 0.1.6 is told by what
    was already forgotten on going back. It's worked out once, without the lock (it asks the disk), and kept in
    settings/. Raises OSError when the index or the state folder can't be used now; then nothing may be forgotten or
    collected under the new names yet."""
    with _state_locked(env):
        have, raw = _came_back(env)
    for _turn in range(5):
        if raw is None:
            return have
        came = From016(raw[MARK]["id"], _translated(raw, env))
        with _state_locked(env):
            have, now = _came_back(env)
            if now == raw:
                return _keep_016(came, env)
        raw = now
    raise Busy()


def _came_back(env):
    """(the From016 kept last or None, the profile from 0.1.6 it doesn't speak of yet or None), under the lock."""
    d = _object(_bytes(_file(FROM_016, env)))
    told = isinstance(d.get("mark"), str) and isinstance(d.get("names"), dict)
    have = From016(d["mark"], d["names"]) if told else None
    with contextlib.suppress(config.ProfileError):
        for blob in [config.read_bytes(None, env)[0]] + [_bytes(k.path) for k in kept(env)]:
            raw = _object(blob)
            mark = raw.get(MARK)
            if isinstance(mark, dict) and isinstance(mark.get("id"), str):
                return have, raw if have is None or have.mark != mark["id"] else None
    return have, None


def _keep_016(came, env):
    folder(None, env)
    _put(_file(FROM_016, env), _text(came._asdict()))
    return came


def _from_016(env):
    """forgotten_in_016() for a write that has the lock and is about to replace the profile from 0.1.6."""
    _have, raw = _came_back(env)
    if raw is not None:
        try:
            names = _in_time("what 0.1.6 forgot", lambda: _translated(raw, env), FORM_WAIT)
        except _NoAnswer:                                # the profile from 0.1.6 is kept, and is asked again from there
            return
        _keep_016(From016(raw[MARK]["id"], names), env)


def _translated(raw, env):
    """{name in 0.1.6: name here} of the files forgotten while the profile `raw`, with its mark, was in force there."""
    from hayfind import locations
    names, had = _forgotten(env), raw[MARK].get("forgotten")
    if names is None:
        raise OSError(errno.EIO, "the index can't be read now")
    if not isinstance(had, list):                        # it couldn't be read on going back: nobody can tell any more
        return {}
    try:
        there, here = [locations.Rules(locations.settings(_profile(d, env).get, env))
                       for d in ({k: v for k, v in raw.items() if k != MARK}, opened(raw, env)[0])]
    except (SystemExit, ValueError) as e:
        raise OSError(errno.EIO, "the folders can't be worked out now: %s" % type(e).__name__) from None
    out = {}
    for n in names:
        path = there.where(n) if _short(n) not in had else None
        name = here.id(path) if path else n
        if name != n:
            out[n] = name
    return out


def _object(blob):
    """The JSON object in `blob`, {} for anything else."""
    try:
        d = json.loads(blob.decode("utf-8")) if blob else {}
    except (ValueError, RecursionError):
        return {}
    return d if isinstance(d, dict) else {}

# ------------------------------------------------------------------ what may be changed


def listed(dotted):
    """True for a setting an app may change through the setup server (SETUP_KEYS)."""
    known = config.schema_entry(dotted)[0] is not None
    return known and any(dotted == k or dotted.startswith(k + ".") for k in SETUP_KEYS)


def not_listed(old, new):
    """The keys that aren't on the list and aren't the same in the object `new` as in `old`, both whole: a key that
    comes, goes, becomes null or becomes an empty object counts, whatever it is called. The first move of the folders
    into one list takes the old folder keys out or empties them, and writes the naming list, the old roots or, without
    any, folders of the new list: only then, and only that."""
    moves = set()
    if old.get("locations") is None and new.get("locations") is not None:
        moves = {"contract_version", "roots", "exclude.paths"}
        had, names = old.get("roots") or [], new.get("id_roots")
        rows = new["locations"] if isinstance(new["locations"], list) else []
        rows = [r.get("path") for r in rows if isinstance(r, dict)]
        if _same(names, had) or not had and isinstance(names, list) and all(n in rows for n in names):
            moves.add("id_roots")

    def may(at, now):
        k = ".".join(at)
        if any("." in part for part in at):              # a name with a dot in it isn't a key inside another
            return False
        return listed(k) or k in moves and (k not in ("roots", "exclude.paths") or now is _NOT_THERE or now == [])
    return [".".join(at) for at, _a, b in _touched(old, new) if not may(at, b)]


def _usable(data, env):
    try:
        config.loads(_text(data), env=env)
        return True
    except config.ProfileError:
        return False


def _check(profile, changes):
    for keys, where in CHECKS:
        if any(k == c or c.startswith(k + ".") for k in keys for c in changes):
            module, function = where.split(":")
            text = getattr(importlib.import_module(module), function)(profile)
            if text:
                raise Refused(text, keys[0])

# ------------------------------------------------------------------ writing


def _wait(fd, end):
    while True:
        try:
            return fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if time.monotonic() > end:
                raise Busy() from None
            time.sleep(0.02)


@contextlib.contextmanager
def _state_locked(env, end=None, held=None):
    """The lock on the state folder, whose settings/ profiles in two folders share. Always taken after _locked()'s;
    `held` is the folder that one has, which may be the same."""
    try:
        fd = os.open(config.state_home(env), os.O_RDONLY | os.O_DIRECTORY)
    except (FileNotFoundError, NotADirectoryError):
        yield                                            # nothing is kept without one
        return
    try:
        if held is None or not os.path.sameopenfile(fd, held):
            _wait(fd, time.monotonic() + LOCK_WAIT if end is None else end)
        yield
    finally:
        os.close(fd)


@contextlib.contextmanager
def _locked(path, env=None):
    """The lock on the folder the profile lies in, and on the state folder; yields the profile's real path and the
    folder's descriptor."""
    end = time.monotonic() + LOCK_WAIT
    while True:
        real = os.path.realpath(path)
        os.makedirs(os.path.dirname(real), mode=0o700, exist_ok=True)
        fd = os.open(os.path.dirname(real), os.O_RDONLY | os.O_DIRECTORY)
        try:
            _wait(fd, end)
            # the link may lead elsewhere by now, and the folder may be another one
            if os.path.realpath(path) == real and os.path.samestat(os.fstat(fd), os.stat(os.path.dirname(real))):
                with _state_locked(env, end, fd):
                    yield real, fd
                return
        finally:
            os.close(fd)
        if time.monotonic() > end:                       # a link that never stands still
            raise Busy()


def mutate(change, who, seen=None, yes=False, path=None, env=None, only_listed=False, broken=False):
    """Changes the profile: `change` gets the file's own object and returns the new one, which must load. `who` is the
    program that asked, for the history. Returns Written; a change that changes nothing writes nothing.

    seen         what read() gave before a question was asked: Changed when the file is another by now
    yes          True only when the person was shown what this change takes out of the index and said yes (--apply
                 typed after the plan is one). Needs `seen`: a yes is for what was shown. With a change that changes
                 nothing it says yes to the rules in force, as after a hand edit
    only_listed  for the setup server: Refused when a key off SETUP_KEYS changes
    broken       for `config undo` alone: go on when the file can't be used; `change` gets {} when it isn't JSON, and
                 what it returns is written as it is, a schedule said by half or by the old key too

    Raises config.ProfileError (the profile can't be read, or the new one wouldn't load), Changed, Refused, Busy, and
    OSError when something can't be written; then the profile is as it was. Whatever `change` raises comes through, with
    nothing written. Without `seen`, `change` may be called again: an editor takes no lock."""
    if yes and seen is None:
        raise ValueError("a yes is for what was shown: give what read() returned")
    for turn in range(5):
        try:
            return _mutate(change, who, seen, yes, path, env, only_listed, broken)
        except Changed:
            if seen is not None or turn == 4:
                raise


def _mutate(change, who, seen, yes, path, env, only_listed, broken):
    p = config.read_bytes(path, env)[1]                  # a named profile that isn't there: nothing is made
    with _locked(p, env) as (real, fd):
        blob = config.read_bytes(path, env)[0]
        if seen is not None and seen.digest != _digest(blob):
            raise Changed()
        junk = False
        try:
            old = {} if blob is None else opened(config.parse(blob, p), env)[0]
        except config.ProfileError:
            if not broken:
                raise
            old, junk = {}, True
        base = copy.deepcopy(old)
        base.setdefault("contract", config.CONTRACT)
        base.setdefault("contract_version", config.CONTRACT_VERSION)
        new = config.parse(_text(change(copy.deepcopy(base))), p)        # as it will stand in the file, and compared so
        if base.get("locations") is None and new.get("locations") is not None:
            new["contract_version"] = config.NEWEST_VERSION
        if not _same(base, new):
            config.loads(_text(new), source=p, env=env)  # its values are ones a profile can have
            if not broken and _usable(base, env):        # what undo brings back is what was there, to the letter
                new = _one_schedule(base, new, env)
        changes = difference(old, new) if not _same(base, new) else {}
        prof = config.loads(_text(new), source=p, env=env)
        if only_listed:
            for k in not_listed(base, new):
                raise Refused(TEXT_NOT_LISTED % k, k)
        _check(prof, changes)
        new_blob = _text(new)
        if _same(base, new) and not junk:
            if not yes:
                return Written(p, False, {}, old, prof, None, _has_old_form(_digest(blob), old, env))
            new_blob = blob or new_blob
        return _commit(p, real, fd, blob, new_blob, changes, new, prof, who, yes, env)


def create(data, who, path=None, env=None):
    """Writes the first profile, 0600, only where nothing is, not even a link: Written, or None when something is.
    Refused when it doesn't pass CHECKS, as in mutate()."""
    p, _named = config.place(path, env)
    if os.path.lexists(p):
        return None
    prof = config.loads(_text(data), source=p, env=env)
    _check(prof, difference({}, data))
    with _locked(p, env) as (real, fd):
        try:
            return None if os.path.lexists(p) else _commit(p, real, fd, None, _text(data), difference({}, data), data,
                                                           prof, who, False, env)
        except Changed:
            return None


def _commit(p, real, fd, blob, new_blob, changes, new, prof, who, yes, env):
    """The write itself, under the lock (see the module doc). `blob` is what is there now, None for nothing."""
    home = config.state_home(env)
    noted = os.path.isdir(home)
    if yes:
        statefolder.require(home)
    tmp = entry = said = back = names = None
    old_form = whole = False
    _tidy_all(real, env)
    try:
        if noted:
            folder(None, env)
            _settle(blob, p, env)
            moves = new.get("locations") is not None and _unmoved(blob, env)
            if blob is not None:
                _keep(blob, env)
                if MARK in _object(blob):                # while the profile from 0.1.6 is still there to ask
                    with contextlib.suppress(OSError):
                        _from_016(env)
                if moves and not (os.path.lexists(_file(BEFORE, env)) and any(
                        e.get("moves") and e["done"] is not False for e in _lines(env))):
                    _put(_file(BEFORE, env), blob)
            said = _bytes(_file(ACCEPTED, env))
            entry = {"id": os.urandom(6).hex(), "at": _now(), "who": who, "changes": changes, "yes": bool(yes),
                     "moves": moves, "before": _digest(blob), "after": _digest(new_blob)}
            names = _names(new, env)
            text, whole = _soon(new, prof, names, env)
            back = _stage_old_form(text, env)
        if new_blob != blob:
            tmp = _stage(real, new_blob, 0o600 if blob is None else stat.S_IMODE(os.stat(real).st_mode) & 0o777)
        if noted:
            _append(entry, env)
            if yes:
                _set_yes(_text({"rules": rules_now(prof, env), "at": entry["at"], "who": who}), env)
            elif said is not None and not accepted(env) == rules_now(prof, env) == _rules_of(blob, env):
                _set_yes(None, env)
        if tmp is not None:
            was, now = stamp(real), stamp(tmp)           # the staged file takes the other's place as it is
            _swap(tmp, real, blob)
            tmp = None
            with contextlib.suppress(OSError):           # then the yes to an app is over: the safe way round
                carry_apps(was, now, changes, env)
    except BaseException:
        for t in (tmp, back):
            if t is not None:
                _drop(t)
        if entry is not None:
            with contextlib.suppress(OSError):           # it didn't happen, so its yes doesn't count either
                if new_blob == blob or _bytes(real) != new_blob:
                    _set_yes(said, env)
                    _append({"id": entry["id"], "done": False}, env)
        raise
    # The profile is written. What fails from here on is told later by the hashes, so it's no error of this change.
    with contextlib.suppress(OSError):
        os.fsync(fd)
    if noted:
        with contextlib.suppress(OSError):
            _append({"id": entry["id"], "done": True}, env)
            _keep(new_blob, env)
            _prune(env)
        with contextlib.suppress(OSError):
            if back is None:
                text, whole = _soon(new, prof, names, env)
                back = _stage_old_form(text, env)
            if back is not None:
                old_form = _place_old_form(back, *((_digest(new_blob), names) if whole else (None, None)), env)
    return Written(p, new_blob != blob, changes, new, prof, entry["id"] if entry else None, old_form)


def _swap(tmp, real, blob):
    """The new file in the old one's place, in one step, if what is there is still `blob`."""
    if blob is None:
        try:
            os.link(tmp, real)                           # never over a file that came meanwhile
        except FileExistsError:
            raise Changed() from None
        except OSError:                                  # a volume without hard links
            if os.path.lexists(real):
                raise Changed() from None
            os.replace(tmp, real)
        else:
            _drop(tmp)
        return
    if _bytes(real) != blob:                             # an editor takes no lock
        raise Changed()
    os.replace(tmp, real)


def _unmoved(blob, env):
    try:
        d = {} if blob is None else opened(config.parse(blob), env)[0]
        return d.get("locations") is None and d.get("contract_version", 1) == config.CONTRACT_VERSION
    except config.ProfileError:
        return False                                     # broken: it isn't the one from before


def _settle(blob, p, env):
    """Under the lock, before anything else: says of the last write whether it happened when it was cut off, takes its
    yes back when it didn't, and notes a change that didn't come through hayfind."""
    lines = _lines(env)
    if lines and lines[-1]["open"]:
        last = lines[-1]
        last["done"] = _judge(last, _digest(blob))
        if last["yes"] and not last["done"]:
            _set_yes(None, env)
        _append({"id": last["id"], "done": last["done"]}, env)
    last = _last(lines)
    if last is None or last["after"] == _digest(blob):
        return
    before = next((open_kept(k, env).data for k in kept(env) if k.digest == last["after"]), None)
    try:
        now = {} if blob is None else opened(config.parse(blob, p), env)[0]
    except config.ProfileError:
        now = None
    _append({"id": os.urandom(6).hex(), "at": _now(), "who": None, "yes": False, "before": last["after"],
             "after": _digest(blob), "done": True,
             "changes": {} if before is None or now is None else difference(before, now)}, env)


def after_hand_edit(env=None):
    """For a collect, before it asks accepted(): when the profile isn't the one kept last, keeps it, notes it in the
    history, ends a yes that was for other rules, and renews the file for going back to 0.1.6. Without a profile the
    defaults are in force, which nobody was shown, so it ends any yes. A profile that can't be used is left alone, so
    last_good() is the one from before. Changes nothing in the profile, and costs a look at five
    files, at where the folders of a yes lead and, with `locations`, at the index's table of forgotten documents, when
    nothing changed. True when the profile had changed. Raises Busy or OSError when it can't do this: then a yes for
    other rules is over all the same, and the caller, who couldn't note what changed, must not take anything out of the
    index in this run."""
    try:
        return _after_hand_edit(env)
    except BaseException:
        _end_yes(env)
        raise


def _end_yes(env):
    """Ends a yes that isn't for the rules in force, where nothing else could be noted: without the lock, and by
    emptying the file where the folder lets nobody take it away, but never one that a link leads to. Else it would
    count again once the old rules are back."""
    with contextlib.suppress(OSError):
        try:
            seen, yes = read(env=env), accepted(env)
            if yes is None or seen.digest is not None and yes == rules_now(seen.profile, env):
                return
        except (Exception, SystemExit):                  # nobody can tell the rules: then nobody can say yes to them
            pass
        try:
            _set_yes(None, env)
        except OSError:
            os.close(os.open(_file(ACCEPTED, env), os.O_WRONLY | os.O_NOFOLLOW | os.O_TRUNC))


def _after_hand_edit(env):
    seen = read(env=env)
    if seen.error is not None or not os.path.isdir(config.state_home(env)):
        return False
    if seen.digest is None:
        if accepted(env) is not None:
            with _state_locked(env):                     # not _locked(): that makes the profile's folder
                now = read(env=env)
                if now.digest is None and now.error is None:
                    _set_yes(None, env)
        return False

    def known():
        have, lines = kept(env), _lines(env)
        return bool(have) and have[0].digest == seen.digest and not (lines and lines[-1]["open"])

    def other_rules():                                   # a link may lead elsewhere though the profile is the same
        return accepted(env) not in (None, rules_now(seen.profile, env))
    if known() and not other_rules() and _has_old_form(seen.digest, seen.data, env):
        return False
    names = text = None                                  # the disk is asked before the lock is taken (renew_old_form)
    if not _has_old_form(seen.digest, seen.data, env):
        names = _names(seen.data, env)
        text = _old_form(seen.data, seen.profile, names, env)
    with _locked(seen.path, env) as (real, _fd):
        blob, p = config.read_bytes(None, env)
        if _digest(blob) != seen.digest:
            return False                                 # a write came first, and did all this
        was_known = known()
        _tidy_all(real, env)
        folder(None, env)
        _settle(blob, p, env)
        if other_rules():
            _set_yes(None, env)
        _keep(blob, env)
        _prune(env)
        if text is not None and _names(seen.data, env) == names:         # else the next one makes it
            _place_old_form(_stage_old_form(text, env), seen.digest, names, env)
    return not was_known
