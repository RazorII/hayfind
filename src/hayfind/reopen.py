"""reopen.py: the command that opens a Claude Code conversation again, for a person to run in Terminal.

`cd <folder> && claude --resume <id>`: Claude Code keeps a conversation in a folder of its projects folder named after
the folder it ran in, and `--resume` looks for the id from the folder it is started in. A search gives the command for
its first conversation alone (a command is about as long as a whole result's other lines), `show` for its document.
It's made and checked here, in the server, and only ever printed: nothing in hayfind runs it.

`session.reopen` holds the command, or `session.reopen_note` a sentence why there is none. Neither is there for what
can't be opened again: a conversation Claude Code has deleted, or an id that isn't a session's.

stdlib only; runs on /usr/bin/python3 3.9.
"""
from __future__ import annotations

import errno
import json
import os
import re
import shlex
import stat
import unicodedata

from hayfind import file_links as FL

KEYS = ("reopen", "reopen_note")
SESSION_ID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\Z")
LOOK_S = 0.25                 # how long a search waits for the disk to say whether the folder is there
CUT_NAME = 200                # Claude Code cuts a longer folder's name here and adds a hash

LABEL = "reopen in Terminal: "
NOTE_LABEL = "reopen: "
GONE = "no command, because its folder isn't there now: %s"
SILENT = "no command, because the drive of its folder doesn't answer now: %s"
ELSEWHERE = "no command, because the conversation wasn't started in %s, and hayfind can't tell where"


def quoted(path):
    """`path` as one word for zsh and bash, on one line. A character that can't be seen or that breaks or turns the
    line (file_links.plain's) is written as its bytes' escapes in $'…'; anything else is shlex.quote's."""
    if FL.plain(path) == path:
        return shlex.quote(path)
    out = []
    for c in path:
        if FL.plain(c) != c or c in "'\\!":
            out.extend("\\x%02x" % b for b in c.encode("utf-8"))
        else:
            out.append(c)
    return "$'%s'" % "".join(out)


def command(folder, sid):
    return "cd %s && claude --resume %s" % (quoted(folder), sid)


def _named_after(project, folder):
    """Whether Claude Code's folder `project` is the one it names after `folder`: every character but a letter or a
    digit is a hyphen there. Runs of hyphens count as one, since an emoji becomes two and an accent, by how the disk
    spells it, none or one."""
    for form in ("NFC", "NFD"):
        name = re.sub(r"[^A-Za-z0-9]", "-", unicodedata.normalize(form, folder))
        want, got = re.sub("-+", "-", name), re.sub("-+", "-", project)
        if want == got or len(project) > CUT_NAME and want.startswith(re.sub("-+", "-", project[:CUT_NAME])):
            return True
    return False


def _there(path, folder=False):
    """False when nothing (for `folder`: no folder) is at `path`; True when it is, or when the disk won't say."""
    try:
        st = os.stat(path)
    except OSError as e:
        return e.errno not in (errno.ENOENT, errno.ENOTDIR)
    return stat.S_ISDIR(st.st_mode) or not folder


def _refused(folder):
    """Whether the guard keeps hayfind from looking at `folder`; it tells by the name alone."""
    try:
        from hayfind import guard
        return bool(guard.refuse(folder, is_dir=True))
    except Exception:                                    # noqa: BLE001: no guard, no look
        return True


def _drive(path):
    """What a look at `path` waits on: one drive that doesn't answer holds up no look at another."""
    parts = path.split("/")
    return "/".join(parts[:3]) if parts[1] == "Volumes" else "/"


def of(doc_id, path, state, extra):
    """{"reopen": …}, {"reopen_note": …} or {} for the conversation `doc_id`, whose transcript is `path` below Claude
    Code's projects folder. A folder the guard refuses isn't looked at: its command says itself when it's gone."""
    from hayfind import common as C
    from hayfind import infolder
    sid = doc_id.split(":", 1)[-1]
    folder = extra.get("cwd") if isinstance(extra, dict) else None
    if state != "live" or not SESSION_ID.match(sid) or not isinstance(path, str) or path.count("/") != 1 \
            or not isinstance(folder, str) or not folder.startswith("/") or "\x00" in folder:
        return {}
    try:
        folder.encode("utf-8")
    except UnicodeEncodeError:                           # half a character: no folder's name
        return {}
    look = not _refused(folder)

    def on_disk():
        return _there(os.path.join(str(C.PROJECTS), path)), not look or _there(folder, folder=True)
    try:
        kept, there = infolder.in_time("a conversation's folder on " + _drive(folder), on_disk, LOOK_S)
    except C.NoAnswer:
        return {"reopen_note": SILENT % FL.plain(folder)}
    if not kept:
        return {}
    if not there:
        return {"reopen_note": GONE % FL.plain(folder)}
    if not _named_after(path.split("/")[0], folder):
        return {"reopen_note": ELSEWHERE % FL.plain(folder)}
    return {"reopen": command(folder, sid)}


def add(db, results):
    """Gives the first conversation of a search's `results` its command, in its `session`."""
    from hayfind import sources as S
    for r in results:
        if r.get("source") == "convo" and isinstance(r.get("session"), dict) and S.is_builtin("convo"):
            row = db.execute("SELECT path, state, extra FROM documents WHERE doc_id=?", (r["doc_id"],)).fetchone()
            try:
                extra = json.loads(row[2] or "{}") if row else {}
            except ValueError:
                extra = {}
            if row:
                r["session"].update(of(r["doc_id"], row[0], row[1], extra))
            return


def lines(r):
    """What a front end prints for result or document `r`: one line, or none."""
    s = r.get("session")
    if r.get("source") != "convo" or not isinstance(s, dict):
        return []
    for key, label in zip(KEYS, (LABEL, NOTE_LABEL)):
        if isinstance(s.get(key), str) and s[key]:
            return [label + FL.plain(s[key])]
    return []
