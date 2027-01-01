"""in_archive.py: reads an archive for the files reader: its entry in the index, and each file in it as a document of its
own, read as a loose file is (files.make_doc). Which ids those have, and what the collector does with them, is in
hayfind/members.py; what the archive's reader hands over, and how, in readers/archive.py and runner.Archive.

The order of a run: the copy and its hash, the list, the archive's entry under a key that says it isn't finished (so no
file is ever there without its archive), the files, and once the collector says that all of them are stored, the entry
with their names and the archive's own key. A run that ends before that leaves what it stored, and the next one goes on
while the archive has the same content: behind all files that had no turn yet (files._Waits). It begins with the archives
inside of which the index has nothing, so that slow lists come forward too. Three runs that gave it half their time or
more and got nothing out of it are enough: what is there stays, and the rest is counted. A run in which this Mac had no
process, no room or no open file left for it is none of those, and takes nothing away.

What a file is left out for is counted and never named: a name that isn't one (members.judged), the rules (locations.
Inside: as if the archive were a folder), a marker file or a browser's profile in one of its folders (_marked), a file the
person forgot, a kind that isn't read, a size over that kind's, what the archive's reader says can't be read, and what is
over a limit of the whole archive. The log has the archive's name and a file's number.

The archive's key ends in a mark of the rules (rules_mark), so it's listed again when they change. The files that are read
already and that the rules leave out now stay until the removal step takes them, which knows the cap and the person's yes;
what a marker file inside leaves out goes at once, as what isn't in the archive any more.

Limits, over the archive and those in it: archive.MAX_READ files, MAX_ROWS rows with a piece of their own, MAX_TEXT
characters and unpack.MAX_UNPACKED bytes unpacked. They go by the list's order and not by the clock, and what is there
counts first, so a run never takes away what an earlier one read.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import dataclasses
import contextlib
import hashlib
import json
import os
import time

from hayfind import common as C
from hayfind import cuts
from hayfind import guard as G
from hayfind import members as MB
from hayfind.readers import archive as A
from hayfind.readers import child
from hayfind.readers import formats as F
from hayfind.readers import kinds as K
from hayfind.readers import runner as RUN
from hayfind.records import KeyOnly, Written

RULES = 1                                                # one more when other files of an archive are read than before
MAX_ROWS, MAX_TEXT = 5_000, 64_000_000
OPENED_AGAIN = 20                                        # readers started anew over one archive and those in it, a run
NEVER_IN = frozenset(("__MACOSX",))                      # what the Mac's own zips keep beside the files


def clock_time(date):
    """The time a clock on this Mac says `date`, which readers/archive.py gives of a zip's file as if the clock had stood
    in Greenwich. -1: whether it was summer time isn't known, and gmtime() would say that it wasn't."""
    return time.mktime(time.gmtime(date)[:8] + (-1,))


def rules_mark(inside):
    """What an archive's key ends in: the same as long as the same files of it are read."""
    said = "%d %s %s %s" % (RULES, inside.mark, " ".join(sorted(F.on())),
                            json.dumps((F.producer(K.ARCHIVE) or {}).get("engines"), sort_keys=True))
    return hashlib.sha256(said.encode()).hexdigest()[:12]


class _Enough(Exception):
    """No more of this archive in this run."""


def _files():
    from hayfind.readers import files                    # it imports this module
    return files


class _Open(object):
    """runner.Archive over one staged copy, started anew when it ended or is asked for an earlier file: each reader is
    asked in rising order only. The copy is this process's alone; one that isn't as it was when it was listed isn't read
    on."""

    def __init__(self, kind, copy, name, starts):
        self._args, self._starts, self._mark, self._last = (kind, copy, name), starts, self._now(copy), -1
        self._archive = RUN.members(*self._args)
        self.list = self._archive.list

    @staticmethod
    def _now(copy):
        s = os.lstat(copy)
        return s.st_dev, s.st_ino, s.st_mode, s.st_nlink, s.st_size, s.st_mtime_ns, s.st_ctime_ns

    def _same(self):
        if self._now(self._args[1]) != self._mark:
            raise RUN.NotLooked("the copy of the archive changed; the next run tries again")

    def take(self, no, ext):
        self._same()
        if self._archive.ended or no <= self._last:
            if self._starts[0] >= OPENED_AGAIN:
                raise RUN.about_reader("the archive's reader was started too often; the next run goes on")
            self._starts[0] += 1
            self._archive.close()
            self._archive = RUN.members(*self._args)
            if self._archive.list != self.list:
                raise RUN.about_reader("the archive's reader gave another list")
        self._last = no
        copy, sha = self._archive.take(no, ext)
        try:
            self._same()
        except BaseException:
            _files()._unlink(copy)
            raise
        return copy, sha

    def close(self):
        self._archive.close()


class Archive(object):
    """One archive in one run. `own`: files.Own of it; `inside`: what the rules say to a name in it (locations.Inside).
    From the scan: `clock(kind)` is around every piece of reading, `over(kind)` says when no more of a kind is to be read
    now, `no_answer(kind, began)` counts what gave none, `long()` says whether this archive had much of the run's time."""

    def __init__(self, ctx, book, waits, own, inside, clock, over, no_answer, long=None):
        self.ctx, self.book, self.waits, self.own, self.inside = ctx, book, waits, own, inside
        self.clock, self.over, self.no_answer, self.long = clock, over, no_answer, long
        self.state, self.old, self.held = "", {}, {}     # what the index has of its files: all, and those read from
        self.kept, self.below = set(), None              # those the rules leave out now, until the removal step
        self.names = {}                                  # this very content; the documents there are to be, by id
        self.left_out, self.count, self.unpacked, self.chars, self.room = 0, 0, 0, 0, F.Room(MAX_ROWS)
        self.waiting = 0                                 # files of the plan that aren't read yet, or gave no answer
        self.unlisted = set()                            # archives inside of the plan whose list isn't there yet
        self.over_limit = False                          # a limit of the whole archive left some of them out
        self.stopped = False                             # the run had no time for one of them
        self.lacked = False                              # this Mac had no process, room or the like for one of them
        self._copies, self._opened, self._starts = [], [], [0]

    def close(self):
        for a in self._opened:
            a.close()
        for c in self._copies:
            _files()._unlink(c)
        for d in self.names:
            self.book.rows.pop(d, None)
            self.book.wrote.discard(d)
            self.book.out.discard(d)

    def given_up(self):
        """Its list took too long in as many runs as are tried: what was read of an earlier content goes."""
        self.book.done[self.own.doc_id] = frozenset(d for d, h in self.old.items() if h.key == self.state)

    def items(self, stage, known_hash):
        ctx, own, files = self.ctx, self.own, _files()
        was, part = ctx.known.get(own.doc_id), MB.PART + own.key
        with self.clock(K.ARCHIVE):
            copy, chash = stage()
        self._copies.append(copy)
        if known_hash and chash == known_hash and not was.startswith(MB.PART) and was[-12:] == own.key[-12:]:
            self.waits.read(own.doc_id)
            yield KeyOnly(own.doc_id, own.key, own.date, own.date)
            return
        self.state, self.old = MB.IN + chash, self.book.held(own.doc_id)
        if not ctx.full:
            self.held = {d: h for d, h in self.old.items() if h.key == self.state}
        self.room.left -= sum(h.rows for h in self.held.values())
        self.chars += sum(h.chars for h in self.held.values())
        self.count = len(self.held)
        kind = F.kind_of(own.name)
        with self.clock(K.ARCHIVE):
            top = self._open(kind, copy, own.name)
        shut = next((f for f in ("locked", "unreadable") if f in top.list.flags), None)
        if shut:
            if shut != "locked":                         # one with a password isn't an error
                ctx.stats["errors"] += 1
            C.log_event("convert-failed", **own.said(), error="not read: %s" % shut)
            self.book.done[own.doc_id] = frozenset()
            self.waits.read(own.doc_id)
            yield self._entry(chash, own.key, shut=shut)
            return
        if was is None:
            yield files.name_doc(dataclasses.replace(own, key=part), K.ARCHIVE, ctx)
        elif was != part:
            yield KeyOnly(own.doc_id, part, None, None)
        try:
            yield from self._level(top, kind, own.doc_id, own.name, own.log)
        except _Enough:
            pass
        yield Written()
        yield self._finished(top.list, chash, part)

    def _finished(self, listed, chash, part):
        ctx, own = self.ctx, self.own
        there = {d for d in self.names if d in self.held or d in self.book.wrote}
        settled = there | (self.book.out & set(self.names))
        done = whole = not self.waiting and settled == set(self.names)
        short = self.stopped or C.must_stop() or ctx.no_more
        if not done:
            if settled <= set(self.held) and not self.lacked and RUN.PYTHON not in RUN.troubles() and (
                    not short or self.long()):
                done = self.waits.tried(own.doc_id, own.key, K.ARCHIVE)      # nothing came of this run
            if (short or self.lacked) and not done:
                self.waits.leave(own.doc_id, True)
                self.waits.tell("again", own.doc_id)     # its entry is in the index already
                ctx.stats["left"] += 1
            for a in self.unlisted:
                self.waiting -= self._stay(a)
            there.update(d for d in self.names if d in self.held)
            settled |= there
        if done:
            self.left_out += len(self.names) - len(there) + self.waiting       # those refused for their names, too
            self.book.done[own.doc_id] = frozenset(there | self.kept)
        if whole:
            self.waits.read(own.doc_id)
        return self._entry(chash if done else C.sha256_text(MB.PART + chash), own.key if done else part,
                           [self.names[d] for d in self.names if d in there], bool(listed.more))

    def _stay(self, mid):
        """What earlier runs read of an archive inside whose list this one didn't come to. Whether there is any."""
        some = [d for d in self.held if d.rpartition(MB.SEP)[0] == mid and self._allowed(MB.name(d), d, ())]
        self.names.update((d, MB.inner(d)) for d in some)
        return bool(some)

    def _entry(self, chash, key, names=(), more=False, shut=None):
        """The archive's own document: its name, those of the files in it that have one, and how many others it has.
        `shut`: why none of them can be read."""
        ctx, own, files = self.ctx, self.own, _files()
        extra = files._extra_of(own)
        if shut:
            extra["unread"] = "locked" if shut == "locked" else "damaged"                       # file_counts.py
        if names:
            extra["members"] = len(names)
        if self.left_out or more:
            extra["members_left"] = self.left_out
        if more or self.over_limit:
            extra["truncated"] = True
            ctx.stats["truncated"] += 1
        return C.Doc(doc_id=own.doc_id, source="file", title=os.path.basename(own.name), date=own.date,
                     date_last=own.date, path=own.path, content_hash=chash, source_key=key, ws=own.ws, extra=extra,
                     chunks=files.chunks_for(own.name, K.ARCHIVE, cuts.text("\n".join(names), files.MAX_CHARS), "",
                                             own.date),
                     born=own.born, gaps=[])

    # -------------------------------------------------------------- the files

    def _open(self, kind, copy, name):
        a = _Open(kind, copy, os.path.basename(name), self._starts)
        self._opened.append(a)
        return a

    def _shut(self, inner, copy):
        """Ends an archive inside as soon as its files are read: only it and those around it are ever open."""
        self._opened.remove(inner)
        inner.close()
        _files()._unlink(copy)

    def _marked(self, listed):
        """The folders of one archive, folded, of which nothing is read, "" for all of it: those with the marker file or
        a browser profile's, whether it can be read or not, and be it a folder. When there may be one that isn't seen, or
        its name doesn't say where it lies, it is all of it."""
        marks = {G.folded(self.inside.marker)} if self.inside.marker else set()
        profile = list(G.S.BROWSER_PROFILE_MARKERS)
        marks.update(map(G.folded, profile))
        if listed.marks is None or listed.more and not all(map(child.tells, profile + [self.inside.marker or "."])):
            return {""}
        out, seen = set(), {}
        for name in [m.name for m in listed.members] + list(listed.marks):
            up = ""
            for part in name.split("/"):
                if part not in seen:
                    seen[part] = G.folded(part)
                if seen[part] in marks:
                    if MB.judged(name) is None:
                        return {""}
                    out.add(up)
                    break
                up = up + "/" + seen[part] if up else seen[part]
        return out

    def _allowed(self, name, mid, marked):
        """Whether the rules let a file of this name (members.judged) be read."""
        if marked:
            up = G.folded(name).rpartition("/")[0]
            while up and up not in marked:
                up = up.rpartition("/")[0]
            if up in marked:
                return False
        if any(p in NEVER_IN for p in name.split("/")):
            return False
        if self.inside(MB.ways(mid)[-1]) is None:        # those of the archives around it are read
            return not self.book.forgot(mid, None)
        if not self.inside.old:
            self._keep(mid)
        return False

    def _keep(self, mid):
        """What the index has of a file inside stays, and of the files in it when it's an archive."""
        if self.below is None:
            self.below = {}
            for d in self.old:
                if d.count(MB.SEP) > 1:
                    self.below.setdefault(d.rpartition(MB.SEP)[0], []).append(d)
        self.kept.update([mid] if mid in self.old else self.below.get(mid, ()))

    def _wanted(self, listed, kind, before, deep):
        """[(number, Member, name, id, kind)] of the files of one archive that are to be there, in its order."""
        files, out, marked = _files(), [], self._marked(listed)
        names = [MB.judged(m.name) for m in listed.members]
        paid = K.PACKED in kind.container                # unpacked as a whole, whatever is taken out of it
        if paid:
            self.unpacked += A.MAX_UNPACKED if listed.more else sum(m.size for m in listed.members)
        for no, (m, name, mid) in enumerate(zip(listed.members, names, MB.ids_of(before, names))):
            may = name and (files._takes(name) or mid in self.old) and self._allowed(name, mid, marked)
            of = files.kind_of(name) if may else None
            if may and of is None:                       # its reader isn't there now: its text stays
                self._keep(mid)
            shut = of is not None and files._shut_by_name(name, of)
            cost, held = 0 if paid else m.size, mid in self.held
            if of is None or not held and not shut and (
                    m.why or of == K.ARCHIVE and (deep or m.size > A.MAX_INNER) or files._too_big(of, m.size)
                    or of != K.ARCHIVE and m.size > A.MAX_MEMBER):
                self.left_out += 1
                continue
            if not held and (self.count >= A.MAX_READ or not shut and self.unpacked + cost > A.MAX_UNPACKED):
                self.left_out, self.over_limit = self.left_out + 1, True
                continue
            self.count += not held
            if not shut:
                self.unpacked += cost
            out.append((no, m, name, mid, None if shut else of))
        return out

    def _level(self, opened, kind, before, label, log, deep=False):
        """The files of one archive: its own, or those of an archive in it (`deep`). Those that gave no answer before
        come behind the others. Archives inside come behind the files, those of which something is there last of all: they
        are listed again in each run, so a run that follows one to which nothing came begins at another of them."""
        again, clocked, jobs = [], K.ZIP in kind.container, self._wanted(opened.list, kind, before, deep)
        self.waiting += len(jobs)
        self.unlisted.discard(before)
        self.unlisted.update(job[3] for job in jobs if job[4] == K.ARCHIVE)
        some = {d.rpartition(MB.SEP)[0] for d in self.held} & self.unlisted
        own, some = self.own, [job[3] for job in jobs if job[3] in some]
        first = len(some) * max(0, self.waits.tries(own.doc_id, own.key, K.ARCHIVE)) // self.waits.TRIES
        place = {d: i + 2 for i, d in enumerate(some[first:] + some[:first])}
        # three parts, the last in two pieces, each in rising order: a packed one is opened anew for each piece
        jobs.sort(key=lambda job: place.get(job[3], int(job[4] == K.ARCHIVE)))
        for job in jobs:
            if self.waits.unread and job[4] and self.waits.tries(job[3], self.state, job[4]) > 0:
                again.append(job)
            else:
                yield from self._one(opened, clocked, label, log, *job)
        for job in again:
            yield from self._one(opened, clocked, label, log, *job)

    def _one(self, opened, clocked, label, log, no, m, name, mid, kind):
        ctx, waits, files = self.ctx, self.waits, _files()
        me = self._own(m, mid, "%s/%s" % (label, name), ("%s/%d" % (log, no + 1)).lstrip("/"), clocked)
        if mid in self.held:
            self.waiting -= 1
            self.names[mid] = MB.inner(mid)
            return
        if kind and self.over(kind):                     # no time for this kind, or for any
            self.stopped = True
            return
        if kind and self.chars >= MAX_TEXT:
            self.over_limit = True
            self._leave_out()
            return
        item, copy, inner, began, cut = None, None, None, None, self.room.cut
        rows, self.room.cut = self.room.left, False
        try:
            if kind is None:                             # one that is never opened for its name
                item = files.name_doc(me, files.kind_of(name), ctx)
            else:
                with self.clock(kind) as began:
                    ext = files._ending(name)
                    copy, sha = opened.take(no, ext if ext in RUN.ENDINGS else "")
                    if ext == ".key" and not self._keynote(copy):            # a private key or the like
                        self._leave_out()
                        return
                    if kind == K.ARCHIVE:
                        inner = self._open(F.kind_of(name), copy, name)
                    else:
                        item = self._same_as_before(me, sha) or self._read(me, kind, sha, copy)
        except RUN.NotRead as e:
            self._failed(me, e)
            item = files.name_doc(me, kind, ctx)
        except RUN.Stopped:
            self.stopped = True
            raise _Enough() from None
        except Exception as e:                           # noqa: BLE001: whatever one file does, the next are read
            if files._not_the_file(e):
                raise
            self._failed(me, e)
            about = getattr(e, "about_file", False)
            if about:
                self.no_answer(kind, began)
            elif isinstance(e, (OSError, MemoryError)):  # the archive's reader, or this Mac: the next file fares no better
                self.lacked = not getattr(e, "about_reader", False)
                raise _Enough() from None
            if not about or not waits.tried(mid, self.state, kind):
                return
            if kind == K.ARCHIVE:                        # it can't be read
                self.unlisted.discard(mid)
                if self._stay(mid):
                    self.waiting -= 1
                else:
                    self._leave_out()
                return
            item = files.name_doc(me, kind, ctx)
        finally:
            if copy is not None and inner is None:
                files._unlink(copy)
            rows, was_cut, self.room.cut = rows - self.room.left, self.room.cut, cut
        if inner is not None:
            try:
                if inner.list.flags:                     # locked, or not to be read
                    self._leave_out()
                else:
                    self.waiting -= 1
                    yield from self._level(inner, F.kind_of(name), mid, me.name, me.log, True)
            finally:
                self._shut(inner, copy)
            waits.read(mid)                              # its files are waited for by themselves
            return
        waits.read(mid)
        self.waiting -= 1
        self.names[mid] = MB.inner(mid)
        if isinstance(item, KeyOnly):
            h = self.old[mid]
            rows, chars = h.rows, h.chars
            self.room.left -= rows
        else:
            chars = sum(len(c.text) for c in item.chunks)
        self.chars += chars
        self.book.rows[mid] = MB.Row(self.own.doc_id, MB.inner(mid), rows, chars, int(was_cut))
        yield item
        if getattr(ctx, "mentions", None) is not None and not isinstance(item, KeyOnly):
            yield from ctx.mentions.give()

    def _leave_out(self):
        self.left_out, self.waiting = self.left_out + 1, self.waiting - 1

    def _failed(self, me, e):
        self.ctx.stats["errors"] += 1
        C.log_event("read-error", source="file", **me.said(), error=C.file_error(e))

    @staticmethod
    def _keynote(copy):
        """As files._is_key asks it of a loose file."""
        with open(copy, "rb") as f:
            if f.read(4) != b"PK\x03\x04":
                return False
            from hayfind.readers import iwork
            return iwork.is_document(f.fileno())

    def _same_as_before(self, me, sha):
        """KeyOnly for a file whose bytes the index has from the archive's earlier content, while the limits leave it as
        it is."""
        h = self.old.get(me.doc_id)
        if self.ctx.full or h is None or h.hash != sha or not h.key.startswith(MB.IN) or h.cut or h.rows > self.room.left:
            return None
        return KeyOnly(me.doc_id, me.key, me.date, me.date)

    def _read(self, me, kind, sha, copy):
        files = _files()
        if F.kind_of(me.name) or kind in ("pdf", "office") or kind in files.WALLED:
            return files.make_doc(me, kind, self.ctx, sha, copy=copy, room=self.room)
        with open(copy, "rb") as f:
            return files.make_doc(me, kind, self.ctx, sha, raw=f.read())

    def _own(self, m, mid, name, log, clocked):
        """With the date it has in the archive, else the archive's."""
        date, born = self.own.date, self.own.born
        try:
            if m.date is not None:
                at = clock_time(m.date) if clocked else m.date
                date, born = C.zone_date(at), C.parse_ts(at).isoformat(timespec="seconds")
        except (ValueError, OverflowError, OSError, AttributeError):
            date, born = self.own.date, self.own.born
        return dataclasses.replace(self.own, doc_id=mid, name=name, log=log, key=self.state, date=date, born=born,
                                   kind="member")


# ------------------------------------------------------------------ one file again

_LAST = []                                               # [(archive's id, key, staging), Archive, {id: how it's taken}]


def let_go():
    """Ends what again() keeps open."""
    for a in _LAST[1:2]:
        a.close()
    del _LAST[:]


def again(doc_id, path, rel, st, ctx, rules):
    """files.rederive() for a file in the archive `rel`, at `path`: its Doc, made with the converters installed now.
    derived.Unavailable while the archive isn't as the last run listed it, by the rules of then: the next run reads it.
    None when it isn't in it. The archive stays open for the next file of it; let_go() closes it."""
    from hayfind import derived as D
    files = _files()
    if rules.left_inside(path, doc_id) is not None:
        return None
    inside = rules.within(path)
    key, me = files._key(st) + "/" + rules_mark(inside), MB.archive_of(doc_id)
    with contextlib.closing(C.open_index(readonly=True)) as db:
        had = dict(db.execute("SELECT doc_id, source_key FROM documents WHERE doc_id IN (?, ?)", (me, doc_id)))
        rows = {d: n for d, n in db.execute("SELECT doc_id, rows FROM members WHERE doc_id >= ? AND doc_id < ?",
                                            MB.span(me))}
    if doc_id not in had:
        return None
    if had.get(me) not in (key, MB.PART + key):
        raise D.Unavailable("the archive wasn't listed yet as it is now")
    which = me, key, str(ctx.staging)
    if not _LAST or _LAST[0] != which:
        let_go()
        a = Archive(ctx, MB.Book(), None, files._own(rel, st, key), inside, None, None, None)
        _LAST.extend((which, a))
        try:
            copy, sha = files._stage(path, st, ctx, files._ending(rel), rules)
            a._copies.append(copy)
            a.state = MB.IN + sha
            _LAST.append(_ways(a._open(F.kind_of(rel), copy, rel), F.kind_of(rel), me, rel, ""))
        except BaseException:
            let_go()
            raise
    a, ways = _LAST[1:]
    if had[doc_id] != a.state:
        raise D.Unavailable("the archive's files weren't read yet as they are now")
    a.ctx, a._starts[0] = ctx, 0
    up = doc_id.rpartition(MB.SEP)[0]
    if up in ways and doc_id not in ways:                # in an archive in it: one of those is open at a time
        opened, _clocked, label, log, no, m, name = ways[up]
        for x in a._opened[1:]:
            x.close()
        for c in a._copies[1:]:
            files._unlink(c)
        del a._opened[1:], a._copies[1:]
        ext, kind = files._ending(name), F.kind_of(name)
        copy = opened.take(no, ext if ext in RUN.ENDINGS else "")[0]
        a._copies.append(copy)
        ways = dict(ways, **_ways(a._open(kind, copy, name), kind, up, "%s/%s" % (label, name),
                                  ("%s/%d" % (log, no + 1)).lstrip("/")))
        _LAST[2] = {d: w for d, w in ways.items() if w[0] in a._opened}
    if doc_id not in ways:
        return None
    opened, clocked, label, log, no, m, name = ways[doc_id]
    own, kind = a._own(m, doc_id, "%s/%s" % (label, name), ("%s/%d" % (log, no + 1)).lstrip("/"), clocked), files.kind_of(name)
    if kind is None or kind == K.ARCHIVE:
        return None
    if files._shut_by_name(name, kind):
        return files.name_doc(own, kind, ctx)
    a.room = F.Room(MAX_ROWS - sum(n for d, n in rows.items() if d != doc_id))
    ext, left = files._ending(name), a.room.left
    try:
        copy, sha = opened.take(no, ext if ext in RUN.ENDINGS else "")
        try:
            if ext == ".key" and not a._keynote(copy):
                return None
            doc = a._read(own, kind, sha, copy)
        finally:
            files._unlink(copy)
    except (RUN.NotRead, RUN.NotLooked) as e:
        if isinstance(e, RUN.Stopped) or isinstance(e, RUN.NotLooked) and not e.about_file:
            raise
        return files.name_doc(own, kind, ctx)
    MB.AGAIN[doc_id] = left - a.room.left, sum(len(c.text) for c in doc.chunks), int(a.room.cut)
    return doc


def _ways(opened, kind, before, label, log):
    """How each file of an archive is taken out: {id: (the archive's _Open, whether its times are a clock's, its label and
    its name for the log, number, Member, name)}."""
    names = [MB.judged(m.name) for m in opened.list.members]
    return {mid: (opened, K.ZIP in kind.container, label, log, no, m, name) for no, (m, name, mid) in enumerate(
        zip(opened.list.members, names, MB.ids_of(before, names))) if name is not None and not m.why}
