"""cmd_migrate.py: `migrate`, which moves the index to the schema version this code writes.

    migrate [--check]

Code that writes schema version 2 refuses to write a version 1 index (schema.on_open) until it is migrated:
  1. At the current version there is nothing to do (exit 0): a second run changes nothing.
  2. The index's zone is the profile's `timezone`, else the system's. Its UTC offset must equal the one the
     index's `created` time carries, then and now (offsets are compared, not names); a mismatch is refused.
  3. --check prints what would happen and stops there.
  4. It holds run/job.lock and run/collect.lock (refused while either is held), removes what a killed earlier
     run's backup left, checks free space, and backs the index up beside itself as index-v1-backup-<UTC
     stamp>.db (mode 0600, never over an existing file: -2, -3 … when the name is taken), through SQLite's
     backup API, under a temporary name until quick_check passes, so a backup's name is never an unfinished copy.
  5. schema.migrate_v1 migrates in one transaction; a failure rolls back and leaves version 1 as it was.
Document ids, chunks, the vectors (vec/) and the search log (log.db) are not touched; only index.db is opened.

Exit codes: 0 migrated or nothing to do · 2 usage · 3 no index · 5 refused or failed (the index is unchanged).
stdlib only; runs on /usr/bin/python3 3.9 and the venv.
"""
from __future__ import annotations

import errno
import fcntl
import os
import sqlite3
import time

from hayfind import common as C
from hayfind import schema
from hayfind import statefolder as SF
from hayfind.cli import EXIT_OK, EXIT_NO_INDEX, EXIT_REFUSED, die

BACKUP_PREFIX = "index-v1-backup-"
PARTIAL_PREFIX = ".index-v1-backup-partial-"   # a copy still being made; never a backup's name (no .db either)
SPACE_FACTOR = 2            # free space needed: the backup, plus room for the new documents table and its WAL


def index_zone(env=None):
    """The zone an index's rows are written in: the profile's `timezone`, else the system's. A profile that
    can't be read raises config.ProfileError (a ValueError)."""
    from hayfind import config                       # loaded only when a migration needs the profile
    prof = config.load(env=env)
    return prof.get("timezone") or config.system_zone(env)


def _exclusive(path):
    """Creates `path` empty, 0600; False when it exists already."""
    try:
        fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    os.close(fd)
    return True


def _fsync(path, directory=False):
    fd = os.open(str(path), os.O_RDONLY | (getattr(os, "O_DIRECTORY", 0) if directory else 0))
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def partial_backups(folder):
    """The unfinished copies a killed backup_index left in `folder` (its temporary names)."""
    return sorted(p for p in folder.iterdir() if p.name.startswith(PARTIAL_PREFIX))


def backup_index(db, index, stamp=None):
    """A copy of the index beside it, made through SQLite's backup API from `db` (so committed pages still in
    the WAL come along), as index-v1-backup-<stamp>.db: 0600 and never over an existing file (-2, -3 … when
    the name is taken). The copy is made under a temporary name (PARTIAL_PREFIX…), switched to a rollback
    journal so it is one self-contained file, checked with quick_check and fsynced, and only then given its
    name with a hard link, which fails rather than replace a file. So a file under a backup name is always a
    complete, checked copy: a run killed part way leaves at most a temporary file, which the next migrate
    removes. Returns the path; the temporary name is always removed again (only what this made)."""
    stamp = stamp or time.strftime("%Y%m%d-%H%M%SZ", time.gmtime())         # UTC, whatever TZ says
    tmp = next((p for p in (index.parent / ("%s%d-%d" % (PARTIAL_PREFIX, os.getpid(), n)) for n in range(1000))
                if _exclusive(p)), None)
    if tmp is None:
        raise OSError(errno.EEXIST, "no free temporary name beside %s" % index)
    try:
        dst = sqlite3.connect(str(tmp))
        try:
            db.backup(dst)
            mode = dst.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
            check = [r[0] for r in dst.execute("PRAGMA quick_check")]
        finally:
            dst.close()
        if mode != "delete":
            raise schema.SchemaError("failed", "the backup stayed in journal mode %s" % mode)
        if check != ["ok"]:
            raise schema.SchemaError("failed", "the backup failed quick_check: %s" % "; ".join(map(str, check[:3])))
        if _size(str(tmp) + "-wal"):
            raise schema.SchemaError("failed", "the backup left a write-ahead log behind")
        _fsync(tmp)
        for n in range(1, 1000):
            p = index.parent / ("%s%s%s.db" % (BACKUP_PREFIX, stamp, "" if n == 1 else "-%d" % n))
            try:
                os.link(str(tmp), str(p))
            except FileExistsError:
                continue
            try:
                _fsync(index.parent, directory=True)
            except OSError:
                pass                                # the copy is complete either way
            return p
        raise OSError(errno.EEXIST, "no free backup name beside %s" % index)
    finally:
        for suffix in ("", "-journal", "-wal", "-shm"):   # some SQLite builds leave an empty -shm after the switch
            try:
                os.unlink(str(tmp) + suffix)
            except OSError:
                pass


def _hold(path):
    """An exclusive flock on `path` (created 0600), or None when someone else holds it."""
    fd = os.open(str(path), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as e:
        os.close(fd)
        if e.errno in (errno.EWOULDBLOCK, errno.EAGAIN):
            return None
        raise
    return fd


def _free_bytes(folder):
    st = os.statvfs(str(folder))
    return st.f_bavail * st.f_frsize


def _size(path):
    try:
        return os.path.getsize(str(path))
    except OSError:
        return 0


def cmd_migrate(a):
    index = C.P.index_db
    if not index.is_file():
        return die(EXIT_NO_INDEX, "no index at %s: nothing to migrate" % index)
    db = sqlite3.connect(str(index), timeout=30)
    try:
        db.execute("PRAGMA busy_timeout=30000")
        try:
            v = schema.version(db)
            if v == schema.VERSION:
                print("%s is schema version %d already: nothing to do" % (index, v))
                return EXIT_OK
            try:
                zone = index_zone()
            except ValueError as e:
                return die(EXIT_REFUSED, "the profile can't be read: %s" % e)
            info = schema.plan(db, zone)
        except (schema.SchemaError, sqlite3.Error) as e:
            return die(EXIT_REFUSED, str(e))
        print("index: %s" % index)
        print("schema: version %d -> %d, %d documents" % (info["from"], info["to"], info["documents"]))
        print("timezone: %s (UTC%s, the offset of its created time %s)" % (zone, info["offset"], info["created"]))
        if a.check:
            print("check only: nothing changed")
            return EXIT_OK
        SF.make(C.P.run, C.HOME)
        held = []
        try:
            for lock in (C.P.job_lock, C.P.collect_lock):
                fd = _hold(lock)
                if fd is None:
                    return die(EXIT_REFUSED, "%s is held (the index job or a collect is running): migrate when it "
                                             "is done" % lock.name)
                held.append(fd)
            for p in partial_backups(index.parent):         # a killed run's; no other migrate runs while both
                os.unlink(str(p))                            # locks are held here
                print("removed an unfinished backup an earlier run left: %s" % p.name)
            need = SPACE_FACTOR * (_size(index) + _size(str(index) + "-wal"))
            if _free_bytes(index.parent) < need:
                return die(EXIT_REFUSED, "not enough free space beside %s for the backup and the migration "
                                         "(%d MB needed)" % (index, need // 2 ** 20 + 1))
            data_version = db.execute("PRAGMA data_version").fetchone()[0]
            try:
                backup = backup_index(db, index)
            except (OSError, sqlite3.Error, schema.SchemaError) as e:
                return die(EXIT_REFUSED, "the backup failed, so nothing was migrated: %s" % e)
            print("backup: %s" % backup)
            try:
                out = schema.migrate_v1(db, zone, data_version=data_version)
            except (schema.SchemaError, sqlite3.Error) as e:
                C.log_event("schema-migrate", ok=False, error=C.error_words(e)[:300], backup=backup.name)
                return die(EXIT_REFUSED, "the migration failed and was rolled back: the index is still version %d "
                                         "(backup kept at %s): %s" % (info["from"], backup, e))
            C.log_event("schema-migrate", ok=True, from_version=out["from"], to_version=out["to"],
                        documents=out["documents"], sources=out["sources"], timezone=zone, backup=backup.name)
            print("migrated: version %d -> %d; %d documents copied with their rowids, %d sources recorded, "
                  "timezone %s" % (out["from"], out["to"], out["documents"], out["sources"], zone))
            return EXIT_OK
        finally:
            for fd in held:
                os.close(fd)
    finally:
        db.close()


def register(sub):
    s = sub.add_parser("migrate", description="Move the index to the schema version this code writes; it backs "
                                              "the index up first.")
    s.add_argument("--check", action="store_true", help="print what would happen and change nothing")
    return {"migrate": cmd_migrate}
