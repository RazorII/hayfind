"""doctor.py: what stands between this Mac and a working hayfind, checked without changing anything.

    hayfind doctor [--json] [--share]
    exit 0 every run can start (warnings may remain) · 3 something stops a run (a line says `fail`)
    --json prints {"ok", "version", "checks"}: version is the package's own (hayfind.__version__, what
    `hayfind --version` prints), so a front end can tell an older install by number
    --share runs the same checks and prints them cleaned for a public issue (Sharer, below), then a summary of
    the alerts the event logs hold (alert_summary) and, when there are any, the names it kept as they are (a
    plug-in named like one of doctor's own words); with --json, {"ok", "version", "share", "checks", "alerts",
    "kept_names", "left_out_lines"}. With a profile that has `locations`, `hayfind config`'s page follows the
    alerts ("page" in the JSON) with its folders and patterns numbered, not named (share_page). The exit codes
    stay the same. Its checks run with stdout and stderr on a drain (_Drain): nothing a plug-in, a program it
    starts or Python about one writes while they import, parse and probe the plug-ins is shown, only how many lines
    were left out (a line after doctor's verdict when there were any, and left_out_lines); the report is printed
    from doctor's own cleaned values (share_report), and stdout and stderr stay closed off to the end of the
    process. A check that stops on an error (a plug-in's SystemExit) keeps the rows before it and adds a failing
    `doctor` row, so the exit is 3

It writes nothing and opens no network connection: the event lines a reader's probe would log are kept in
memory, and the index is read without writing its files (read_index, which names one race it leaves). Each
check is one line: its level (ok, info, warn or fail), an id, what it found and, where there is one, the fix:
  platform        macOS on Apple silicon, not under Rosetta
  python3         /usr/bin/python3 runs without asking to install the Command Line Tools (the jobs run on it;
                  without the tools macOS shows an install dialog nobody may be at): warn when they are missing
  state           the state folder exists (`hayfind setup` makes it); fail when it is missing
  state_synced    the state folder is in no cloud-synced folder; fail when it is
  state_place     the state folder is in no folder macOS protects (~/Downloads; the jobs couldn't reach it) and
                  is neither a home folder nor one holding it; fail otherwise. Both compare folders as the
                  volume does (letter case ignored on a case-insensitive one)
  socket_path     the server's socket paths are SOCKET_MAX bytes or less; fail when one is longer
  time_machine    the state folder is excluded from Time Machine (tmutil isexcluded); warn when not
  tool.<name>     the program collect scans for secrets with, Betterleaks or gitleaks (scanner.pick; fail when it's
                  missing), pdftotext and pdfinfo (warn, named: PDFs aren't read without them), each with how to
                  install it. A scanner that is there gets a tool.<name>.version row too: warn when its `version`
                  isn't the one in scanner.MEASURED, which the secret scan's slicing bounds and positions come from
                  (collect then withholds every item of redact.FRAGMENT_MIN_BYTES or more, redact._pinned, and
                  stores nothing when it can't read the report), naming both versions and that one's install. Where
                  gitleaks is the one, a tool.betterleaks row says so (info)
  helper_python   only when the profile sets pages.helper_python: ok when Python, started by that path, runs as a
                  venv's with only the venv's own site-packages (a pyvenv.cfg beside it or one folder up, links not
                  followed, include-system-site-packages read as site.py reads it: helper_venv); warn when it isn't
                  a venv's, or is one that also loads its base Python's site-packages (a route's helper runs there
                  with -s and the user site off, but every .pth file in the site-packages that Python loads still
                  runs), or isn't a program this account can run
  profile         the profile reads; its warnings
  reranker        whether a full search reranks (cmd_tier.reranker_check): on (ok, naming the reranker and the
                  memory it needs available), off (info: the tier has a reranker and the profile turns it off, so
                  a full search answers as a fast one does; the fix turns it back on) or none (ok: the tier runs
                  none, or the profile searches in exact mode only)
  gpu_lock        the GPU lock folder (the profile's gpu.lock_dir, else the state folder's run/) is a folder this
                  account can write, and its gpu.lock, when there, one it can open. Every search by meaning and
                  the index job's embed step take the lock there, so it fails when the folder is missing and no
                  model process could make it (its parent missing or not writable), isn't a folder or isn't
                  writable, or the lock can't be opened; it warns when the folder is missing but a model process
                  would make it, and when another account owns it or other accounts may write in it (another
                  account could take the lock or plant its files). `hayfind setup` makes it. Info only, on a
                  profile that runs no model
  zone            a profile that names a time zone whose UTC offset now differs from the zone the index
                  recorded (warn: the index's zone wins, so dates follow it, not the profile)
  log_initiator   the search log takes the owner's searches: a log made before this version keeps the initiator
                  CHECK it was made with, and one whose CHECK leaves out the profile's log.owner_initiator logs none
                  of them (warn: the searches are still answered, unlogged); the log is read without a lock or a
                  write
  deny_lists      the deny-lists collect's guard reads can be put together: the core's lists plus the DENYLIST_EXTRA
                  literals of the plug-in folders in the profile's plugin_paths (each folder listed, each plug-in
                  file read as text with ast, never run). A folder that can't be listed, or a plug-in whose extras
                  can't be read or could never match, stops every collect at its start (exit 5): fail, naming it
  reader.<name>   every installed reader: its probe (one real read, from this process: it proves nothing
                  about launchd's permission) and the permission it needs, or off when the profile switches it
                  off; a refused reader (warn); a source the profile switches on that no reader serves (warn).
                  It warns whenever collect's own rule (collect._alert_reason) says a run would alert about the
                  source. A probe that finds nothing there is info, unless that rule counts the source as
                  required (a root the profile names, or a source whose documents the index holds): then every
                  collect fails while it starts and reads the rest, so it warns, saying what is missing and the
                  fix, never a path; a Notes or Reminders copy the index job makes in raw mode
                  (HAYFIND_APPLE_RAW=1) that isn't there warns as collect's permission alert does, that Full
                  Disk Access may have dropped. A files root the probe left out while it read the others warns
                  too (collect leaves it out and alerts, at most once a day), naming each such root by its place
                  in roots (its first entry there, duplicates counted) and its last path part, never the path
                  (the reader rows name none, as collect's alerts don't). When the index job's last collect (the newest
                  runs row that names the job's run, job_run, and holds its sources' answers) got another answer for the
                  source than this process, the row adds it: denied there, or missing where collect's rule counts the
                  source as required, warns with the fix for that, and a source denied only here is ok when the job's
                  collect read it.
                  While deny_lists fails, no reader is probed: each one switched on warns "not probed". So does each of
                  hayfind's own while the drive of one of the profile's folders doesn't answer, since each one's probe
                  would wait for it
  folders         a folder the profile lists that hayfind never reads, can't judge or leaves out to no effect, those
                  left out that aren't there any more, and each one whose drive doesn't answer: warn (check_folders)
  index_read      info, only when the index has rows in its write-ahead log (index.db-wal) that doctor can't
                  read without writing the index's files: the zone and reader checks may miss the newest rows
  job.count       only when the one-shot job that counts files is still there an hour after it was started
  job.<kind>      the three launchd jobs: plist installed, its interpreter, script and logs as they must be,
                  HAYFIND_HOME, HAYFIND_PROFILE, HF_HOME and HF_HUB_CACHE as setup would write them now, loaded.
                  The server job fails when its interpreter or its program (hayfind-run) doesn't exist (launchd
                  couldn't start it, and every search through it would fail), and warns when it runs on
                  /usr/bin/python3 without the stdlib server's flags, or there though a venv exists (setup now
                  puts it on the venv). A job launchd lists in a state other than running or not running (SIGTERMed:
                  its process still going away, as the old job after a bootout; or one a starting job passes
                  through), or lists though setup's last --load recorded it as failed, warns; the server job listed
                  while a direct server of this state folder holds run/server.lock fails (launchd's server leaves
                  at once, so every search through it fails)
  search          one exact search, sent to the running search server as a person's is but unlogged, for a word doctor
                  takes from a document every search may show (search_check). ok when that document comes back; fail
                  when it doesn't though the index still finds it, when the index is damaged and when the disk is
                  full; warn when the index holds nothing a search may show, and when the server runs but gives no
                  usable answer, with the reason. The row never says which word or which document. Doctor starts no
                  server: when none is running, an info row says that the search wasn't checked, unless the job.server
                  row says already why none runs. No row when doctor finds no word it can ask for, when the index is
                  locked or its newest rows can't be read, and when the profile can't be read
  launchd_proof   how to prove the /bin/bash Full Disk Access grant from launchd (never from a terminal)
  telemetry       onnxruntime's telemetry folder in ~/Library/Application Support: ok when there is none; info when
                  another app made it (hayfind's venv holds no onnxruntime, or nothing in the folder is newer than
                  the venv); warn only when the venv holds onnxruntime and the folder changed after the venv was made

Under the test hooks (HAYFIND_FAKE_MODELS=1) tmutil and launchctl are only the stand-ins the test names
(_HAYFIND_TMUTIL, _HAYFIND_LAUNCHCTL); unnamed, each is /usr/bin/false.

Standard library only; runs on /usr/bin/python3 3.9. Importing it does no I/O.
"""
from __future__ import annotations

import argparse
import ast
import builtins
import collections
import contextlib
import dataclasses
import datetime as dt
import fcntl
import hashlib
import io
import json
import os
import platform
import plistlib
import re
import sqlite3
import sys
import tempfile
import threading
import time
import unicodedata
from pathlib import Path

from hayfind import config
from hayfind import labels
from hayfind import setup as S
from hayfind import statefolder as SF

EXIT_OK, EXIT_USAGE, EXIT_BLOCKED = 0, 2, 3
LEVELS = ("ok", "info", "warn", "fail")
# (tool, what it is for, its level when missing, how to install it)
TOOLS = (
    ("betterleaks", "collect scans every document for keys and passwords with it", "fail",
     "brew install betterleaks, or name it in the profile's tools.betterleaks"),
    ("gitleaks", "collect scans every document for keys and passwords with it", "fail",
     "brew install gitleaks, or name it in the profile's tools.gitleaks"),
    ("pdftotext", "PDFs are read with it", "warn", "brew install poppler, or name it in the profile's tools.pdftotext"),
    ("pdfinfo", "PDFs' page counts and dates are read with it", "warn",
     "brew install poppler, or name it in the profile's tools.pdfinfo"),
)
TELEMETRY = "Library/Application Support/Microsoft/DeveloperTools/.onnxruntime"


class Report(object):
    def __init__(self):
        self.rows = []

    def add(self, level, cid, message, hint=None):
        assert level in LEVELS, level
        row = {"level": level, "id": cid, "message": message}
        if hint:
            row["hint"] = hint
        self.rows.append(row)
        return row

    def blocked(self):
        return any(r["level"] == "fail" for r in self.rows)

# ------------------------------------------------------------------ the checks


def check_platform(rep, env):
    if sys.platform != "darwin":
        rep.add("fail", "platform", "hayfind runs on macOS; this is %s" % sys.platform)
        return
    machine = platform.machine()
    rc, out, _ = S._run(["/usr/sbin/sysctl", "-n", "sysctl.proc_translated"], timeout=10)
    if out.strip() == "1":
        rep.add("warn", "platform", "this Python runs under Rosetta", "run hayfind with an arm64 Python")
    elif machine != "arm64":
        rep.add("warn", "platform", "this Mac is %s; the model tiers are measured on Apple silicon" % machine)
    else:
        rep.add("ok", "platform", "macOS %s on Apple silicon" % (platform.mac_ver()[0] or "?"))


def check_python(rep):
    """The jobs' /usr/bin/python3 is a shim until the Command Line Tools (or Xcode) are installed; asking
    xcode-select where they are raises no dialog."""
    rc, out, _ = S._run(["/usr/bin/xcode-select", "-p"], timeout=10)
    if rc == 0 and out.strip():
        rep.add("ok", "python3", "/usr/bin/python3 has the developer tools at %s" % out.strip())
    else:
        rep.add("warn", "python3", "the Command Line Tools aren't installed, so /usr/bin/python3, which every job "
                "runs on, would ask to install them", "xcode-select --install")


def check_state(rep, state, env):
    """The state folder: there, in no synced or protected folder and no home folder, short enough socket paths,
    excluded from Time Machine."""
    bad, setup = S.state_place_problem(state, env), SF.setup_command(env)
    if bad and bad[0] == "state_synced":
        rep.add("fail", "state_synced", bad[1],
                "move it outside every synced folder and point HAYFIND_HOME at it, then run `%s`" % setup)
    else:
        rep.add("ok", "state_synced", "the state folder is in no synced folder")
    if bad and bad[0] == "state_place":
        rep.add("fail", "state_place", bad[1],
                "give it a folder of its own, such as ~/.hayfind, point HAYFIND_HOME at it, then run `%s`" % setup)
    elif not bad:
        rep.add("ok", "state_place", "the state folder is in no protected folder and holds no home folder")
    n = max(len(os.fsencode(p)) for p in S.socket_paths(state))
    if n > S.SOCKET_MAX:
        rep.add("fail", "socket_path", "the server's socket path is %d bytes, over %d" % (n, S.SOCKET_MAX),
                "choose a shorter HAYFIND_HOME")
    else:
        rep.add("ok", "socket_path", "the socket paths are %d bytes at most (limit %d)" % (n, S.SOCKET_MAX))
    if not os.path.isdir(state):
        rep.add("fail", "state", "the state folder %s doesn't exist" % state, "run `%s`" % setup)
        return False
    rep.add("ok", "state", "state folder %s" % state)
    try:
        tmutil = S.resolve_tool("tmutil", env)
    except S.SetupError as e:
        rep.add("warn", "time_machine", "not checked: %s" % e)
        return True
    rc, out, _ = S._run([tmutil, "isexcluded", state], timeout=30)
    if "[Excluded]" in out:
        rep.add("ok", "time_machine", "the state folder is excluded from Time Machine")
    else:
        rep.add("warn", "time_machine", "the state folder isn't excluded from Time Machine, and it holds the "
                "text of what it indexes", "run `%s` (it adds the exclusion)" % setup)
    return True


def check_tools(rep, C):
    from hayfind import scanner
    one = scanner.pick()
    if not one.there() and not C.SETTINGS.get("tools." + one.name):      # neither is there: name the one to install
        one = scanner.Scanner(scanner.BETTERLEAKS, C.tool(scanner.BETTERLEAKS))
    for name, why, level, hint in TOOLS:
        if name in scanner.MEASURED and name != one.name:
            if name == scanner.BETTERLEAKS and one.there():
                rep.add("info", "tool.betterleaks", ONLY_GITLEAKS, ONLY_GITLEAKS_NAMED
                        if C.SETTINGS.get("tools.gitleaks") else "brew install betterleaks")
            continue
        p = C.tool(name, job=name in READS)                # what reads files is the job's; `one` is this process's
        if os.path.isfile(p) and os.access(p, os.X_OK):
            rep.add("ok", "tool." + name, p)
            if name == one.name:
                check_scanner_version(rep, one)
        else:
            rep.add(level, "tool." + name, "%s is missing: %s" % (name, why), hint)


# the programs that read files behind the wall, and what to do when one doesn't work
READS_OK = "the programs that read your files work, each shut off from the rest of the Mac"
READS_NOT_CHECKED = ("not checked: whether the programs that read your files work. The app you run this in doesn't "
                     "let hayfind try them")
READS_NOT_CHECKED_FIX = "run `hayfind doctor` in Terminal"
READS_DOWN = "%s doesn't work, so %s aren't read until it does (%s)"
READS_BARE = ("%s doesn't work while it's shut off from the rest of the Mac, so hayfind runs it without that protection. "
              "%s are still read (%s)")
READS = {"python": ("the program that reads files for hayfind",
                    "Pages documents, spreadsheets, presentations, mail, web pages and archives",
                    "restart the Mac and run `hayfind doctor` again. If it still says so, `hayfind doctor --share` makes a "
                    "report for an issue"),
         "textutil": ("textutil, which comes with macOS,", "Word and RTF files",
                      "restart the Mac and run `hayfind doctor` again. If it still says so, `hayfind doctor --share` makes "
                      "a report for an issue"),
         "pdftotext": ("pdftotext", "PDFs", "brew reinstall poppler"),
         "pdfinfo": ("pdfinfo", "PDFs", "brew reinstall poppler")}
NOT_LOOKED = {True: "1 file wasn't looked at in the last run, since a program that reads it didn't work",
              False: "%s files weren't looked at in the last run, since a program that reads them didn't work"}
NOT_LOOKED_FIX = "each run tries them again. `hayfind status` counts them by kind"


def check_reading(rep, index_db=None):
    """Whether each program that reads files works behind the wall (readers/runner.py), tried now on files made here: the
    programs the index job uses, which may be others than those on this terminal's PATH.
    True when the index's rows may be missing."""
    from hayfind.denylist import DenyListError
    try:
        from hayfind import common as C
        from hayfind import file_counts
        from hayfind.estimate import _nothing_logged
        from hayfind.readers import files as F
        from hayfind.readers import runner as R
    except DenyListError:                                                  # no file is read then: deny_lists says why
        return False
    if R.walled_already():
        rep.add("info", "reading", READS_NOT_CHECKED, READS_NOT_CHECKED_FIX)
    else:
        with tempfile.TemporaryDirectory(prefix="hayfind-check-") as folder, _nothing_logged():
            folder = os.path.realpath(folder)
            copy = os.path.join(folder, "known")
            down = R.check(F.commands(copy, lambda name: C.tool(name, job=True)), copy, folder)
        for tool, (bare, why) in sorted(down.items()):
            name, files, fix = READS[tool]
            rep.add("warn", "reading." + tool, (READS_BARE if bare else READS_DOWN) % (name, files, why), fix)
        if not down:
            rep.add("ok", "reading", READS_OK)
    def left(db):
        try:
            return file_counts.noted(db) if db is not None else {}
        except sqlite3.Error:                                              # what's wrong with it is another check's
            return {}
    noted, lag = _with_index(index_db, left)
    n = sum(noted.get("not_looked", {}).values())
    if n:
        rep.add("warn", "reading.left", NOT_LOOKED[True] if n == 1 else NOT_LOOKED[False] % format(n, ","), NOT_LOOKED_FIX)
    return lag


VENV_CFG = "pyvenv.cfg"
HELPER_OK = "pages.helper_python %s is a venv's Python"
HELPER_PLAIN = ("pages.helper_python %s isn't a venv's Python: a route's helper runs on it with -s, but every .pth "
                "file in that Python's own site-packages still runs first, and a Python shared with other programs "
                "collects them from everything installed into it (Homebrew formulae, pip installs)")
HELPER_PLAIN_FIX = ("make a venv just for the helper (/usr/bin/python3 -m venv <folder>), install only what the helper "
                    "needs into it, and name the venv's bin/python3 in pages.helper_python: a link to it from another "
                    "folder isn't a venv's Python, since Python looks for pyvenv.cfg beside the path it is started by "
                    "and one folder up")
HELPER_SHARED = ("pages.helper_python %s is a venv's Python that also loads its base Python's site-packages (its "
                 "pyvenv.cfg doesn't set include-system-site-packages = false): a route's helper runs on it with -s, "
                 "but every .pth file there still runs first")
HELPER_SHARED_FIX = ("set include-system-site-packages = false in the venv's pyvenv.cfg, or make the venv again "
                     "without --system-site-packages, and install into it what the helper needs")
HELPER_MISSING = ("pages.helper_python %s isn't a program this account can run: a route whose helper runs on it "
                  "fails")
HELPER_MISSING_FIX = "name a venv's bin/python3 in pages.helper_python, or take the key out of the profile"


def helper_venv(python):
    """Whether Python, started by the path `python`, runs as a venv's: ("venv", the pyvenv.cfg it reads) when that
    venv loads only its own site-packages, ("shared", the pyvenv.cfg) when it loads its base Python's too, ("plain",
    None), or ("missing", None) when `python` isn't a file this account can run (none there, a broken link, a
    folder, no x) or Python would stop at start-up on its pyvenv.cfg (one it can't open, or not UTF-8 text). Python
    looks for pyvenv.cfg in the folder of the path it was started by, as given (made absolute and its `..` folded, as
    os.path.abspath does, but no link followed: a link from another folder to a venv's python3 isn't a venv's, a
    link to the venv's folder is), and in the folder above that one. Only a file counts: a folder named pyvenv.cfg
    is a venv to 3.14 and not to 3.9, so it is "plain" here, on the side that warns. The file is read as site.py
    reads it: the value of the last line whose key is include-system-site-packages (key and value stripped, in any
    letter case), "true" when no line sets it; only "true" loads the base's site-packages."""
    p = os.path.abspath(python)
    if not (os.path.isfile(p) and os.access(p, os.X_OK)):
        return "missing", None
    here = os.path.dirname(p)
    for folder in (here, os.path.dirname(here)):
        cfg = os.path.join(folder, VENV_CFG)
        if os.path.isfile(cfg):
            system_site = "true"
            try:
                with open(cfg, encoding="utf-8") as f:
                    for line in f:
                        if "=" in line:
                            key, _, value = line.partition("=")
                            if key.strip().lower() == "include-system-site-packages":
                                system_site = value.strip().lower()
            except (OSError, ValueError):
                return "missing", None
            return ("shared" if system_site == "true" else "venv"), cfg
    return "plain", None


def check_helper_python(rep, C):
    """The helper_python row, only when the profile sets pages.helper_python: a route's helper runs there with -s
    and the user site off (fetch.Runner), which leaves the site-packages that Python loads, so ok only for a venv's
    that loads only its own."""
    py = C.SETTINGS.get("pages.helper_python")
    if not isinstance(py, str) or not py:
        return
    state, _ = helper_venv(py)
    if state == "venv":
        rep.add("ok", "helper_python", HELPER_OK % py)
    elif state == "shared":
        rep.add("warn", "helper_python", HELPER_SHARED % py, HELPER_SHARED_FIX)
    elif state == "missing":
        rep.add("warn", "helper_python", HELPER_MISSING % py, HELPER_MISSING_FIX)
    else:
        rep.add("warn", "helper_python", HELPER_PLAIN % py, HELPER_PLAIN_FIX)


RELEASES = {"gitleaks": "https://github.com/gitleaks/gitleaks/releases/tag/v%s",
            "betterleaks": "https://github.com/betterleaks/betterleaks/releases/tag/v%s"}
ONLY_GITLEAKS = "gitleaks looks for keys and passwords on this Mac; Betterleaks knows more kinds of them"
ONLY_GITLEAKS_NAMED = "brew install betterleaks, and take tools.gitleaks out of the profile"


def check_scanner_version(rep, one):
    """The version row of the scanner in use (tool.gitleaks.version, tool.betterleaks.version): ok when it's the one
    hayfind was measured with, else a warning. On any other version, an older one, a newer one or one it won't say,
    collect withholds every item of redact.FRAGMENT_MIN_BYTES or more (redact._pinned), since the slicing bounds hold
    for that version's rules only, and it stores nothing from a report it can't read (scanner.run, the canaries). A
    warning changes no exit code."""
    name, row = one.name, "tool.%s.version" % one.name
    try:
        from hayfind import redact
    except Exception as e:                              # noqa: BLE001  (the scan's module can't load here)
        rep.add("warn", row, "not checked: the secret scan's module can't be imported (%s)" % type(e).__name__)
        return
    want, have = one.measured, one.version(redact._env())
    if have == want:
        rep.add("ok", row, "%s %s, the version hayfind is tested with" % (name, have))
        return
    what = "%s is %s" % (name, have) if have else "`%s version` doesn't say which %s this is" % (name, name)
    rep.add("warn", row,
            "%s, and hayfind is tested with %s. Until they match, hayfind leaves out very long pieces of text, and "
            "stores nothing if it can't read what %s reports." % (what, want, name),
            "install %s %s (its release archive from %s, or `brew install %s` while Homebrew's is %s) and name it in "
            "the profile's tools.%s" % (name, want, RELEASES[name] % want, name, want, name))


def check_profile(rep, prof):
    src = prof.source or "the defaults (no profile file)"
    rep.add("ok", "profile", "profile %s" % src)
    for w in prof.warnings:
        rep.add("warn", "profile", w)
    if prof.given("locations") is not None:
        for key in ("roots", "exclude.paths"):
            if prof.given(key):
                rep.add("warn", "profile", OLD_KEY % key)


# An old key of the profile's beside `locations`.
OLD_KEY = ("`%s` is still in your profile beside `locations`. It can only leave things out now. To index a folder, use "
           "`hayfind locations add`")
# What the rules say of a folder the profile asks for (locations.Rules.problems), and what to do; each names the folder.
# Sharer.row cleans them by FOLDER_FORMS.
FOLDER_TEXTS = {
    "denied": ("hayfind never reads {PATH}, and no setting changes that.", "take it out of your folders"),
    "own_folder": ("hayfind never reads {PATH}, and no setting changes that.", "take it out of your folders"),
    "file_row": ("{PATH} is a file, and hayfind indexes folders. To index this file, add the folder it's in: "
                 "{FOLDER}. A single file can only be left out.", None),
    "marker": ("There's a file named {NAME} in {FOLDER}, so {PATH} stays left out.",
               "remove that file to have the folder read"),
    # Every file no other row covers might lie in the folder that can't be looked at, so none of them is judged.
    "cant_tell": ("hayfind can't look at {PATH} now: {REASON}. Until it can, files that no other of your folders "
                  "covers are neither read nor removed", None),
}
# A left-out place written through one the guard never looks in: a link there can't be followed to what it leads to.
LEAVES_NOTHING_OUT = ("{PATH} leaves nothing out: hayfind never looks in there. Name the folder itself.", None)
# A folder of the list whose drive doesn't answer: its row says profile_store.NO_ANSWER, and both kinds of row have the
# step. Sharer.row cleans the first by FOLDER_FORMS, the second is in READER_HEADS.
SILENT_STEP = "run `hayfind doctor` again when the drive answers, or after you've ejected it"
NOT_PROBED_SILENT = "not probed: the drive of one of your folders isn't answering"


def _named_for_nothing(p, G):
    """True when the left-out place of the Problem `p` is one the guard doesn't look in, so that what a link there
    leads to isn't left out. Not a credential store itself, or a file or folder whose name alone is never read
    (.aws, safe.kdbx), which stays out whether it's named or not, nor an
    older profile's entry in one of macOS's own spellings, which leaves its place out while that is there."""
    from hayfind import denylist
    path = p.row.path
    return (p.rule == "denied" and not p.row.index and denylist.system_prefix(path) is None
            and not G._secret_name(os.path.basename(path), False)
            and G.folded(path) not in {G.folded(c) for c in G.CRED_PATHS})


class _FolderList(str):
    """A row's message that names several folders in one line, words(folders, how each is written), and the folders one
    by one, so that --share cleans each by itself (Sharer.row)."""
    def __new__(cls, words, folders):
        from hayfind import overview
        self = str.__new__(cls, words(folders, overview.shown))
        self.words, self.folders = words, tuple(folders)
        return self


def check_folders(rep, C):
    """A row for each folder the profile asks for that the rules don't read or can't judge, for each it leaves out to
    no effect, and one for those left out that aren't there any more (a renamed one is indexed again); none when all
    is well. A folder that is missing, or that macOS denies, is the files reader's row
    (check_readers). Every folder is asked about first, with a limit (profile_store.Looks): one whose drive doesn't
    answer has a row that says so, and the others are judged without it. Returns whether there is one."""
    from hayfind import overview, profile_store
    silent = []
    try:
        s = C.rules(disk=False).s
        silent = [p for p, there in profile_store.Looks().folders(s).items() if there is None]
        rules = overview.without(s, silent) if silent else C.rules()
        problems = rules.problems()
    except Exception as e:                              # noqa: BLE001 (the other checks still run)
        rep.add("warn", "folders", "the profile's folders couldn't be checked: %s" % type(e).__name__)
        return bool(silent)
    for path in silent:
        rep.add("warn", "folders", profile_store.NO_ANSWER % path, SILENT_STEP)
    for p in problems:
        if _named_for_nothing(p, rules.G):
            text, fix = LEAVES_NOTHING_OUT
        elif p.rule not in FOLDER_TEXTS or (rules.old if p.rule == "cant_tell" else not p.row.index):
            continue
        else:
            text, fix = FOLDER_TEXTS[p.rule]
        for k, v in (("NAME", C.SETTINGS.get("exclude.marker_file")), ("REASON", p.reason), ("FOLDER", p.folder),
                     ("PATH", p.row.path)):
            text = text.replace("{%s}" % k, str(v))
        rep.add("warn", "folders", text, fix)
    if not rules.old:
        gone = overview.left_out_gone(rules)
        if gone:
            rep.add("warn", "folders", _FolderList(overview.gone_words, gone))
    return bool(silent)


def _not_looked_words(paths, name):
    """The row about left-out folders whose links no run could follow yet."""
    return ("left out, but no index run could look there yet: %s. It may be a link to another folder, so until a run has "
            "looked, hayfind finds no files by name, shows none that a document mentions, and gives an app no link to a "
            "file it asks for" % ", ".join(name(p) for p in paths))


NOT_LOOKED_STEP = ("if it's on a drive, connect that, and if macOS doesn't let hayfind look there, allow it; then run "
                   "`hayfind collect`")


def check_looked(rep, C, index_db):
    """A row for the left-out folders that the last run of the index job couldn't look at, or that are newer than it:
    while there is one, no file is named beside the results (locations.Rules, NOT_LOOKED). Returns whether the index
    read may have missed rows, and then says nothing."""
    from hayfind import file_links, locations
    try:
        leads, lag = _with_index(index_db, lambda db: file_links.leads(db) if db is not None else None)
        s = C.rules(disk=False).s
    except Exception:                                   # noqa: BLE001 (the index's and the folders' own checks say so)
        return False
    out = s.exclude if s.rows is None else [r.path for r in s.rows if r.index is False]
    new = locations.unlooked(out, leads) if leads is not None and not lag else ()
    if new:
        rep.add("warn", "folders", _FolderList(_not_looked_words, new), NOT_LOOKED_STEP)
    return lag


def check_reranker(rep, prof):
    """The reranker row: on, off or none, as cmd_tier.reranker_check reads it from the profile and tiers.json."""
    try:
        from hayfind import cmd_tier
        level, message, hint = cmd_tier.reranker_check(prof)
    except Exception as e:                              # noqa: BLE001 — the other checks still run
        level, message, hint = "warn", "can't tell whether the reranker runs: %s: %s" % (type(e).__name__, e), None
    rep.add(level, "reranker", message, hint)


def gpu_lock_problem(folder):
    """(what is wrong with the GPU lock folder `folder`, whether it stops a model process taking the lock, the fix
    when it is its own), or (None, False, None). It stops one when the folder isn't there and gpu.py can't make it
    either (it makes a missing one only in a folder that is there and writable), is something other than a folder,
    isn't writable, or holds a gpu.lock this account can't open. A folder another account owns or other accounts
    may write in (setup.shared_lock_dir) doesn't stop one, but another account could take the lock or plant its
    files: that has its own fix. Read only (stat and access)."""
    if not os.path.isdir(folder):
        if os.path.lexists(folder):
            return "is there but isn't a folder", True, None
        parent = os.path.dirname(folder.rstrip("/")) or "/"
        if not os.path.isdir(parent):
            return "doesn't exist, nor does %s" % parent, True, None
        if not os.access(parent, os.W_OK | os.X_OK):
            return "doesn't exist, and %s isn't writable by this account" % parent, True, None
        return "doesn't exist yet (the first model process makes it, 0700)", False, None
    if not os.access(folder, os.W_OK | os.X_OK):
        return "isn't writable by this account", True, None
    lock = os.path.join(folder, "gpu.lock")
    if os.path.lexists(lock) and not os.access(lock, os.R_OK | os.W_OK):
        return "holds a gpu.lock this account can't open", True, None
    shared = S.shared_lock_dir(folder)
    if shared:
        return ("%s, so another account could take the GPU lock or plant its files" % shared, False,
                "`chmod 700 %s` if it is yours, or name a folder of your own in gpu.lock_dir" % folder)
    return None, False, None


def check_gpu_lock(rep, C, env):
    """The GPU lock folder (common.GPU_DIR): the profile's gpu.lock_dir, else the state folder's run/ (under the
    test hooks HAYFIND_GPU_DIR may move it). Every search by meaning and the index job's embed step take the lock
    there, so a problem that stops a model process fails and any other warns, except on a profile that runs no
    model."""
    folder = str(C.GPU_DIR)
    if C.FAKE_MODELS and env.get("HAYFIND_GPU_DIR"):
        where, fix = "HAYFIND_GPU_DIR, a test hook", "make it, or unset HAYFIND_GPU_DIR"
    elif C.SETTINGS.get("gpu.lock_dir"):
        where = "the profile's gpu.lock_dir"
        fix = ("run `%s`, which makes it (0700, with its parents) and checks it, or name a folder of your own in "
               "gpu.lock_dir" % SF.setup_command(env))
    else:
        where, fix = "the state folder's run/, as gpu.lock_dir is unset", "run `%s`" % SF.setup_command(env)
    why, stops, own_fix = gpu_lock_problem(folder)
    fix = own_fix or fix
    if why is None:
        rep.add("ok", "gpu_lock", "the GPU lock folder %s (%s)" % (folder, where))
    elif S.exact_only(env):
        rep.add("info", "gpu_lock", "the GPU lock folder %s (%s) %s; the profile runs no model, so nothing takes the "
                "lock" % (folder, where, why))
    elif stops:
        rep.add("fail", "gpu_lock", "the GPU lock folder %s (%s) %s, so every search by meaning fails and the index "
                "job can't embed" % (folder, where, why), fix)
    else:
        rep.add("warn", "gpu_lock", "the GPU lock folder %s (%s) %s" % (folder, where, why), fix)


def _offset(zone_name, when=None):
    """The zone's UTC offset at `when` (now when None), None when the zone is unknown here."""
    try:
        import zoneinfo
        z = zoneinfo.ZoneInfo(zone_name)
    except Exception:                                   # noqa: BLE001  (an unknown or unreadable zone)
        return None
    return (when or dt.datetime.now(dt.timezone.utc)).astimezone(z).utcoffset()


read_index, _Unopened = SF.read_index, SF.Unopened           # reads the index without writing any of its files


def _with_index(index_db, fn):
    """(fn(db), whether rows may be missing) over read_index's connection to the index at `index_db` (db None: there
    is no index), closed as soon as fn returns, so no reader of doctor's stays open while anything else runs."""
    db, lag = read_index(index_db) if index_db else (None, False)
    try:
        return fn(db), lag
    finally:
        if db is not None:
            db.close()


def index_zone(db):
    """The zone the index records in its meta (None: no index, or none recorded), through read_index's connection
    `db` (None: there is no index)."""
    if db is None:
        return None
    try:
        row = db.execute("SELECT value FROM meta WHERE key='timezone'").fetchone()
        return row[0] if row and row[0] else None
    except sqlite3.Error:
        return None


def check_zone(rep, prof, index_db):
    """The zone check; returns whether the index read may have missed rows (read_index)."""
    named = prof.get("timezone")
    rec, lag = _with_index(index_db, index_zone)
    if rec is None:
        if not os.path.isfile(index_db):
            rep.add("info", "zone", "no index zone to compare yet")
        elif lag:                                       # the zone may be among the rows only the WAL holds
            rep.add("info", "zone", "the index's main file records no zone, and its newest rows are in its "
                    "write-ahead log, which doctor can't read without writing the index's files (index_read)")
        else:
            rep.add("info", "zone", "the index records no zone (a version 1 index: `hayfind migrate`)")
        return lag
    if not named:
        rep.add("ok", "zone", "the index's zone %s (the profile names none)" % rec)
        return lag
    a, b = _offset(named), _offset(rec)
    if a is None or b is None:
        rep.add("warn", "zone", "the zone %s can't be read on this Mac" % (named if a is None else rec))
    elif a != b:
        rep.add("warn", "zone", "the profile names %s (UTC%s now) but the index records %s (UTC%s now): the index's "
                "zone wins, so its dates stay in %s" % (named, _fmt(a), rec, _fmt(b), rec),
                "drop timezone from the profile, or set it to the index's; changing an index's zone is a migration")
    else:
        rep.add("ok", "zone", "the profile's zone %s and the index's %s have the same offset" % (named, rec))
    return lag


def check_log(rep, log_db):
    if not os.path.isfile(log_db):
        rep.add("info", "log_initiator", "no search log yet")
        return
    try:
        from hayfind import searchlog
        db = sqlite3.connect(Path(os.path.abspath(log_db)).as_uri() + "?immutable=1", uri=True)
        try:
            have = searchlog.log_initiators(db)
        finally:
            db.close()
    except Exception as e:                              # noqa: BLE001 — a log that can't be read is said, not fatal
        rep.add("warn", "log_initiator", "the search log can't be read (%s: %s)" % (type(e).__name__, e))
        return
    owner = searchlog.OWNER_INITIATOR
    if have is None:
        rep.add("ok", "log_initiator", "the search log takes the owner's searches as %s" % owner)
    elif owner in have:
        rep.add("ok", "log_initiator", "the search log's own check takes the owner's searches as %s" % owner)
    else:
        rep.add("warn", "log_initiator", "the search log was made taking only the initiators %s, so the owner's "
                "searches (as %s) are answered but not logged" % (", ".join(have), owner),
                "set the profile's log.owner_initiator to the owner's name among them")


def _fmt(td):
    mins = int(td.total_seconds() // 60)
    return "%s%02d:%02d" % ("+" if mins >= 0 else "-", abs(mins) // 60, abs(mins) % 60)


def check_deny_lists(rep, C):
    """The deny-lists as collect's guard puts them together at its start (denylist.load over the profile's
    plugin_paths, which code run from a deploy reads as the deploy's copies): when that raises DenyListError, collect
    refuses to start, so this fails, naming the folder or the plug-in file and the fix. Read only: each folder is
    listed and each plug-in file read as text, never run. True when the lists load."""
    from hayfind import denylist
    paths = list(C.SETTINGS.get("plugin_paths") or ())
    try:
        got = denylist.load(paths)
    except denylist.DenyListError as e:
        fix = "fix that plug-in's DENYLIST_EXTRA, or take its folder out of plugin_paths"
        for raw in paths:                               # the first folder load stops at, as the guard does
            try:
                denylist.load([raw])
            except denylist.DenyListError as one:
                try:
                    os.listdir(os.path.realpath(os.path.expanduser(str(raw))))
                except OSError:
                    fix = "restore the folder or take it out of plugin_paths"
                else:
                    if isinstance(one.__context__, OSError):     # the folder lists, a plug-in file can't be read
                        fix = "make that plug-in file readable, or take its folder out of plugin_paths"
                break
        rep.add("fail", "deny_lists", "the deny-lists can't be put together, so collect refuses to start: %s"
                % " ".join(str(e).split()), fix)
        return False
    files = sorted({p for found in got.origins.values() for p in found})
    if not paths:
        rep.add("ok", "deny_lists", "the core's deny-lists (the profile names no plug-in folder)")
    elif not files:
        rep.add("ok", "deny_lists", "the core's deny-lists; the %d plug-in folder(s) add none" % len(paths))
    else:
        rep.add("ok", "deny_lists", "the core's deny-lists plus the extras of %d plug-in file(s) in the %d plug-in "
                "folder(s)" % (len(files), len(paths)))
    return True


FDA_FIX = "grant /bin/bash Full Disk Access, then prove it from launchd (launchd_proof)"
# The fix for a files root the probe left out, by what the probe found there.
ROOT_FIXES = {"missing": "make the folder (or mount its volume), or take it out of roots",
              "denied": "let this account list it (Full Disk Access for /bin/bash, or the folder's permissions), "
                        "or take it out of roots"}
# The same beside `locations`.
FOLDER_FIXES = {k: v.replace("take it out of roots", "take it out of your folders (`hayfind locations remove`)")
                for k, v in ROOT_FIXES.items()}
# The contract's answers to a probe (ReaderSpec.probe, docs/contracts.md): the only ones doctor takes from the index
# job's runs row.
JOB_ANSWERS = ("ok", "evicted", "denied", "missing")
# What a reader row adds before the permissions it needs when the index job's last collect got another answer than
# this process's probe. It names no place, so --share keeps it (Sharer._reader_text).
JOB_GOT = "; the index job's last collect got %s"


def job_access(db):
    """{source: answer} of the index job's last collect, through read_index's connection `db` (None: there is no
    index): the newest collect runs row, ordered as status orders them (by julianday(started), then rowid), whose
    stats name the job's run (job_run, which collect writes only for a run the index job started) and hold a
    source's answer (access.<source>), so the page collect the job starts after it, which probes nothing, is passed
    over. Only the contract's answers are kept (JOB_ANSWERS); {} when no row is the job's or the runs can't be
    read."""
    if db is None:
        return {}
    try:
        for (raw,) in db.execute("SELECT stats FROM runs WHERE kind='collect' AND instr(stats, ?) > 0 "
                                 "ORDER BY julianday(started) DESC, rowid DESC", ('"job_run"',)):
            try:
                stats = json.loads(raw)
            except (TypeError, ValueError):
                continue
            if not isinstance(stats, dict) or "job_run" not in stats:
                continue
            got = dict((k[len("access."):], v) for k, v in stats.items() if k.startswith("access."))
            if got:
                return dict((k, v) for k, v in got.items() if isinstance(v, str) and v in JOB_ANSWERS)
    except sqlite3.Error:
        pass
    return {}


def _job_row(row, got, job, perms, required, L):
    """A reader row (level, text before its permissions, fix) with what the index job's last collect got for the
    source (`job`, JOB_ANSWERS, else None) beside this process's probe (`got`), when the two differ: the job denied
    warns with the Full Disk Access fix when the reader needs it, else the row's own; the job missing warns with
    collect's missing-source fix where collect's rule counts the source as required (`required`,
    collect._required_reason's answer for it); the job ok or evicted while this process is denied is ok, with no
    fix, since the job is what reads it; any other answer keeps the row's level and fix. The row as it is when they
    are the same or the job's row holds no answer for the source."""
    level, text, fix = row
    if job not in JOB_ANSWERS or job == got:
        return row
    text += JOB_GOT % job
    if job == "denied":
        return "warn", text, FDA_FIX if "full_disk_access" in perms else fix
    if job == "missing" and required is not None:
        return "warn", text, L.MISSING_REQUIRED[required][1]
    if job in ("ok", "evicted") and got == "denied":
        return "ok", text, None
    return level, text, fix


class _Kept(object):
    """While a probe runs, the event lines it would write (common.log_event) are kept here instead, since doctor
    writes nothing; the files reader's probe names in them each root it left out ("root-unreachable")."""

    def __init__(self, common):
        self.common, self.events = common, []

    def __enter__(self):
        self.real = self.common.log_event
        self.common.log_event = lambda kind, **fields: self.events.append(dict(fields, kind=kind))
        return self

    def __exit__(self, *exc):
        self.common.log_event = self.real
        return False


def _profile_roots(C):
    """The profile's roots, one per entry and in its order (the first as the files reader reads it, its environment
    override included), each normalised as that reader normalises the folders it walks (readers/files.py _roots:
    absolute, normpath, NFC) but none dropped, so a root it left out is named by its entry's place in `roots`: the
    first entry that is that folder, out of every entry, a duplicate or another spelling counted. Beside `locations`
    the indexed rows."""
    if C.has_rows():
        return [r.path for r in C.rules(disk=False).s.rows if r.index]
    return [os.path.normpath(os.path.abspath(C.nfc(r)))
            for r in [str(C.FIRST_ROOT)] + [str(p) for p in C.ROOT_PATHS[1:]]]


def _left_out(events, places, n, rows=False):
    """(what the files probe left out, the fix, how many roots) for its warning: each root it logged as unreachable,
    named by its place in the profile's roots (`places`: _profile_roots) and its last path part, never the path,
    since the reader rows name no path (docs/contracts.md 4.2), as collect's alerts name none; `n` (its
    roots_unreachable) when it logged none. `rows`: the profile keeps its folders in `locations`."""
    # "folder N of M" and "the other folders" (check_readers)
    known, word = (FOLDER_FIXES, "folder") if rows else (ROOT_FIXES, "root")
    left = [(str(e.get("root") or ""), e.get("status")) for e in events if e.get("kind") == "root-unreachable"]
    if not left:
        return ("%d of the folders the profile lists%s %s missing or can't be listed"
                % (n, "" if rows else " under roots", "is" if n == 1 else "are"), known["missing"], n)
    parts, fixes = [], []
    for root, status in left:
        name = os.path.basename(root.rstrip("/")) or root
        where = ("%s %d of %d" % (word, places.index(root) + 1, len(places))) if root in places else "a " + word
        parts.append("%s (.../%s) %s" % (where, name, "isn't there" if status == "missing" else "can't be listed"))
        fix = known["missing" if status == "missing" else "denied"]
        if fix not in fixes:
            fixes.append(fix)
    return "; ".join(parts), "; ".join(fixes), len(left)


def check_readers(rep, C, probe=True, index_db=None, silent=False):
    """Each installed reader: its probe (a real read, from here, its event lines kept: _Kept) and the permission it
    needs, judged by collect's own rule (collect._alert_reason, over read_index's connection to `index_db`, opened
    once every probe has run and closed at once; None: no index), so a reader warns whenever a collect would alert
    about it: a probe that finds nothing there warns when the rule counts the source as required, since every
    collect then fails, or names it as a copy the index job couldn't make, as the permission alert does; a files
    probe that left roots out warns, naming them. Over the same connection it reads what the index job's last
    collect got for each probed source (job_access), and a row whose answer there differs from this process's says
    so and is judged by it too (_job_row), since a terminal can read a place the job can't, and the other way round.
    probe=False (the deny-lists can't be put together, so collect reads nothing): no probe runs, and each reader
    switched on warns that it wasn't probed, so no row reads as healthy while every collect refuses to start.
    `silent` (check_folders): the drive of one of the profile's folders doesn't answer, so none of hayfind's own
    readers is probed, since each asks the disk about every folder first; a plug-in's is.
    Returns whether the index read may have missed rows."""
    try:
        from hayfind import sources
        reg = sources.registry()
    except Exception as e:                              # noqa: BLE001  (a plug-in folder that stops the registry)
        rep.add("fail", "readers", "the readers couldn't be loaded: %s: %s" % (type(e).__name__, e))
        return False
    switch = {}
    fn = getattr(sources, "switch_state", None)
    if fn is not None:
        try:
            switch = dict(fn(C.PROFILE))
        except Exception:                               # noqa: BLE001
            switch = {}
    probed = {}                                         # name -> (its answer, its stats, its kept event lines)
    waits = {n for n in reg.names() if silent and str(reg.origin(n)).startswith("builtin:")}
    for name in reg.names():
        spec = reg.get(name)
        if switch.get(name) == "off" or not probe or name in waits or spec.probe is None:
            continue
        stats = collections.Counter()
        with _Kept(C) as kept:
            try:
                got = spec.probe(name, fresh=False, stats=stats)
            except Exception as e:                      # noqa: BLE001  (a probe that fails is a finding)
                got = "error: %s: %s" % (type(e).__name__, str(e)[:120])
        probed[name] = (got, stats, kept.events)
    judged = {n: v for n, v in probed.items() if v[0] in ("ok", "evicted", "denied", "missing")}
    L = None
    if probed:
        from hayfind import collect as L

    def read(db):
        """collect's rule for each judged probe, what the index job's last collect got (job_access) and, for each
        source the job found missing while this process didn't, whether collect's rule counts it as required."""
        job = dict((n, v) for n, v in job_access(db).items() if n in probed)
        return ({n: L._alert_reason(db, n, got, stats) for n, (got, stats, _) in judged.items()}, job,
                {n: L._required_reason(db, n, "missing") for n, v in job.items()
                 if v == "missing" and probed[n][0] != "missing"})

    (why, job, required), lag = _with_index(index_db, read) if probed else (({}, {}, {}), False)
    for name in reg.names():
        spec = reg.get(name)
        perms = tuple(spec.permissions or ())
        need = "needs %s" % ", ".join(perms) if perms else "needs no permission"
        if switch.get(name) == "off":
            rep.add("info", "reader." + name, "off in the profile (%s)" % need)
            continue
        if not probe:
            rep.add("warn", "reader." + name, "not probed: the deny-lists can't be put together, so collect reads "
                    "nothing (see deny_lists) (%s)" % need)
            continue
        if spec.probe is None:
            rep.add("info", "reader." + name, "no probe (%s)" % need)
            continue
        if name in waits:
            rep.add("warn", "reader." + name, "%s (%s)" % (NOT_PROBED_SILENT, need), SILENT_STEP)
            continue
        got, stats, events = probed[name]
        reason = why.get(name)
        if name == "file" and got == "denied" and L._all_refused(stats):
            row = "warn", L.ALL_REFUSED, None
        elif got == "denied" and "full_disk_access" in perms:
            row = "warn", "denied from this process", FDA_FIX
        elif got == "missing" and reason == "denied":   # a raw-mode copy that isn't there: the permission alert
            row = ("warn", "the copy the index job makes of it with /bin/cp isn't there (HAYFIND_APPLE_RAW=1): %s, so "
                   "every collect fails until it is fixed" % L.PERMISSION_DROPPED, FDA_FIX)
        elif got == "missing" and reason is None:
            row = "info", "nothing there to read", None
        elif got == "missing":
            what, fix = L.MISSING_REQUIRED[reason]
            row = "warn", "%s, so every collect fails until it is fixed" % what, fix
        elif reason == "roots":
            rows = C.has_rows()
            what, fix, n = _left_out(events, _profile_roots(C), stats["roots_unreachable"], rows)
            row = ("warn", "%s, so collect leaves %s out, keeping %s documents, and alerts (at most once a day) until "
                   "it is fixed; it reads the other %s%s" % (what, "it" if n == 1 else "them",
                                                             "its" if n == 1 else "their",
                                                             "folders" if rows else "roots",
                                                             "" if got == "ok" else ", which answer %s" % got), fix)
        elif got == "ok":
            row = "ok", "ok from this process", None
        else:
            row = "warn", "%s" % (got,), None           # a plug-in's probe may answer anything
        level, text, fix = _job_row(row, got, job.get(name), perms, required.get(name), L)
        rep.add(level, "reader." + name, "%s (%s)" % (text, need), fix)
    for name in sorted(n for n, v in switch.items() if v == "missing" and n not in reg.names()):
        rep.add("warn", "reader." + name, "switched on in the profile, but no installed reader serves it",
                "install the plug-in that reads it, or take its switch out of the profile's sources")
    for e in reg.refused:
        rep.add("warn", "readers", "a reader was refused: %s" % e)
    return lag


def check_jobs(rep, state, env, prefix):
    """The three jobs as installed in ~/Library/LaunchAgents, and whether launchd has them loaded: ok when launchd
    lists one as running or not running (setup.STEADY_STATES, or with no state line); warn when it lists one in
    another state (SIGTERMed or SIGKILLed: its process still going away, after a bootout the old job still
    exiting, which setup now waits for; any other state, such as one a starting server passes through, in neutral
    words), or lists one whose last --load setup recorded as failed (setup.load_record), or doesn't list one; fail
    when launchd lists the server job (in whatever state, named when it isn't a steady one) while a direct server
    of this state folder holds run/server.lock (setup.direct_server), since every search through launchd then
    fails. Each with the line to run. Returns whether the server job's row says why no server may be running: it isn't
    installed, can't be read or can't start, isn't loaded, or launchd's servers don't stay (listed in a state that
    isn't steady, or each one leaving at once)."""
    try:
        launchctl = S.resolve_tool("launchctl", env)
    except S.SetupError as e:
        launchctl = None
        rep.add("warn", "jobs", "launchd not asked: %s" % e)
    failed_loads, down = S.load_record(state), False
    logs = os.path.realpath(config.log_dir(env))
    documents = os.path.realpath(os.path.join(S.home_dir(env), "Documents"))
    for kind in labels.KINDS:
        label = labels.label(kind, prefix)
        path = os.path.join(S.agents_dir(env), label + ".plist")
        cid = "job." + kind
        if not os.path.isfile(path):
            rep.add("info", cid, "%s isn't installed" % label, "`hayfind setup --load all` installs and loads the jobs")
            down = down or kind == "server"
            continue
        try:
            with open(path, "rb") as f:
                d = plistlib.load(f)
        except Exception as e:                          # noqa: BLE001
            rep.add("fail", cid, "%s can't be read: %s" % (path, type(e).__name__), "run `hayfind setup --load all`")
            down = down or kind == "server"
            continue
        bad = []
        args = d.get("ProgramArguments") or []
        if kind in S.JOB_SCRIPTS and (not args or args[0] != "/bin/bash"):
            bad.append("its interpreter isn't /bin/bash, so it would lose a Full Disk Access grant")
        if kind in S.JOB_SCRIPTS and (len(args) < 2 or not os.path.isfile(str(args[1]))):
            bad.append("its script %s is gone" % (args[1] if len(args) > 1 else "(none)"))
        for key in ("StandardOutPath", "StandardErrorPath"):
            p = os.path.realpath(str(d.get(key) or ""))
            if not d.get(key) or S._within(p, documents) or not S._within(p, logs):
                bad.append("its %s isn't in %s (launchd can't log inside ~/Documents)" % (key, config.log_dir(env)))
        cannot_start = False
        if kind == "server":
            socks = [x.get("SockPathName") for x in _listeners(d)]
            if not any(s and os.path.realpath(s) == os.path.realpath(S.socket_paths(state)[0]) for s in socks):
                bad.append("its socket isn't this state folder's")
            bad += server_interpreter_problems(d, state, env)
            cannot_start = server_cannot_start(d) is not None
        want = S.non_default_env(S.jobs_env(env, prefix))
        have = d.get("EnvironmentVariables") or {}
        for k in (config.ENV_HOME, config.ENV_PROFILE) + S.HF_CACHE_VARS:
            if have.get(k) != want.get(k):
                bad.append("its %s isn't this one's" % k)
        if bad:
            broken = cannot_start or kind in S.JOB_SCRIPTS and (args[:1] != ["/bin/bash"] or len(args) < 2
                                                                or not os.path.isfile(str(args[1])))
            rep.add("fail" if broken else "warn", cid, "%s: %s" % (label, "; ".join(bad)),
                    "run `hayfind setup --load %s`" % ("server" if kind == "server" else "all"))
            down = down or cannot_start
            continue
        if launchctl is None:
            rep.add("ok", cid, "%s installed" % label)
            continue
        listed, st, pid = S.job_listing(launchctl, label)
        again = "hayfind setup --load %s" % ("server" if kind == "server" else "all")
        failed = " ".join(failed_loads[label].split()) if failed_loads.get(label) else None
        direct = S.direct_server(state) if kind == "server" and listed else None
        as_listed = "%s%s" % (st, " (pid %d)" % pid if pid else "")
        down = down or kind == "server" and bool(direct or not listed or not S._steady(st))
        if direct:
            rep.add("fail", cid, "%s, but a direct server (pid %d) a search started while it wasn't loaded holds "
                    "run/server.lock: every server launchd starts finds the lock held and leaves at once (already "
                    "running), so searches through it fail until that one has gone"
                    % ("%s is loaded" % label if S._steady(st)
                       else "%s is listed by launchd as %s" % (label, as_listed), direct["pid"]),
                    "run `hayfind setup --load server`, which asks it to leave (or stop it with `kill %d`)"
                    % direct["pid"])
        elif listed and not S._steady(st) and st.startswith("SIG"):
            rep.add("warn", cid, "%s is installed, but launchd lists it as %s: launchd has signalled its process, "
                    "which is still going away (after a bootout, it isn't loaded again until that has ended)"
                    % (label, as_listed),
                    "wait a few seconds and run `hayfind doctor` again; if it is still listed so, run `%s`" % again)
        elif listed and not S._steady(st):
            rep.add("warn", cid, "%s is installed, and launchd lists it as %s, neither running nor not running: a "
                    "state that usually passes in a moment" % (label, as_listed),
                    "run `hayfind doctor` again in a few seconds; if it is still listed so, run `%s`" % again)
        elif listed and failed:
            rep.add("warn", cid, "%s is listed by launchd, but setup's last --load couldn't load it (%s), so what "
                    "launchd holds may be the old job" % (label, failed), "run `%s`" % again)
        elif listed:
            rep.add("ok", cid, "%s installed and loaded" % label)
        else:
            rep.add("warn", cid, "%s is installed but not loaded%s" % (
                label, " (setup's last --load: %s)" % failed if failed else ""), "run `hayfind setup --load all`")
    check_one_shot(rep, launchctl, env, prefix)
    return down


def check_one_shot(rep, launchctl, env, prefix):
    """A job that runs once and takes itself away (labels.ONE_SHOT) is named only when it's still there an hour after it
    was started, or when nothing says it was."""
    from hayfind import estimate
    for kind in labels.ONE_SHOT:
        label = labels.label(kind, prefix)
        at = estimate.started_at(env)
        if not (os.path.lexists(os.path.join(S.agents_dir(env), label + ".plist"))
                or at is not None and launchctl is not None and S.job_listing(launchctl, label)[0]):
            continue                                     # one never started isn't asked about
        if at is None or abs(time.time() - at) > estimate.APP_EVERY_S:
            rep.add("warn", "job." + kind, "%s is still there. It counts the files in your folders once and should be "
                    "gone by now" % label, "run `hayfind setup --unload`, then `hayfind setup --load all`")


def server_cannot_start(d):
    """Why launchd can't start the server job at all, or None: its interpreter (ProgramArguments[0]) doesn't
    exist, or its program (the hayfind-run it runs, setup.server_program) isn't a file."""
    args = d.get("ProgramArguments") or []
    if not args or not os.path.exists(str(args[0])):
        return ("its interpreter %s doesn't exist, so launchd can't start the server and every search through it "
                "fails" % (args[0] if args else "(none)"))
    prog = S.server_program(args)
    if not (prog and os.path.isfile(prog)):
        return ("its program %s is gone, so launchd can't start the server and every search through it fails"
                % (prog or "(none)"))
    return None


def server_interpreter_problems(d, state, env):
    """What is wrong with the server job's interpreter (empty: nothing): launchd can't start it
    (server_cannot_start); it is /usr/bin/python3 without -I -B or the STDLIB_SERVER mark (it would try to load a
    model it can't); or it is /usr/bin/python3 though a venv exists, where setup now renders it: searches by
    meaning answer no-vectors until the job is loaded again (on a profile that runs no embedder, once the tier
    changes)."""
    why = server_cannot_start(d)
    if why:
        return [why]
    args = d.get("ProgramArguments") or []
    if str(args[0]) != S.SYSTEM_PYTHON:
        return []
    out = []
    if list(args[1:3]) != ["-I", "-B"] or (d.get("EnvironmentVariables") or {}).get(S.STDLIB_SERVER) != "1":
        out.append("it runs %s without -I -B and %s=1" % (S.SYSTEM_PYTHON, S.STDLIB_SERVER))
    if not S.server_on_system_python(state, env):
        if S.exact_only(env):
            out.append("it runs on %s though a venv exists: it answers now, since the profile runs no embedder, "
                       "but after a change of tier searches by meaning would answer no-vectors" % S.SYSTEM_PYTHON)
        else:
            out.append("it runs on %s though a venv exists and the profile runs a model, so searches by meaning "
                       "answer no-vectors" % S.SYSTEM_PYTHON)
    return out


SEARCH_FOUND = "a search for a word from your own index found it"
SEARCH_MISSED = ("the search server answers, but a word that is in the index wasn't found. "
                 "Run `hayfind setup --load server`")
SEARCH_EMPTY = "nothing is indexed yet, so there is nothing to search for"
SEARCH_IDLE = ("not checked: whether a search finds something. No search server is running now; run a search, then "
               "`hayfind doctor` again")
SEARCH_DAMAGED = "the index is damaged, so searches can fail"
SEARCH_FULL = "the disk is full, so searches fail. Free some space, then run `hayfind doctor` again"
SEARCH_UNSURE = "the search server is running, but doctor couldn't check a search: %s. %s"
# What _search_state gives, each with its row's level and text.
SEARCH_SAYS = {"found": ("ok", SEARCH_FOUND), "missed": ("fail", SEARCH_MISSED), "empty": ("warn", SEARCH_EMPTY),
               "idle": ("info", SEARCH_IDLE), "damaged": ("fail", SEARCH_DAMAGED), "full": ("fail", SEARCH_FULL)}
# And why a server gave no usable answer, each with its step. An error it names is one of the contract's codes; any
# other text of its answer goes nowhere, since it may hold the word.
_AGAIN = "Run `hayfind doctor` again"
_AGAIN_THEN_LOAD = _AGAIN + "; if it says the same, run `hayfind setup --load server`"
SEARCH_WHY = {"silent": ("it didn't answer", "Run `hayfind setup --load server`"),
              "version": ("it's from another version of hayfind", "Run `hayfind deploy`"),
              "unreadable": ("doctor can't read its answer", _AGAIN_THEN_LOAD),
              "error": ("it answered with an error", _AGAIN_THEN_LOAD),
              "in_use": ("the index is locked", _AGAIN),
              "unopened": ("doctor can't read the index", _AGAIN)}
SEARCH_CODES = ("busy", "restarting", "refused", "no-vectors", "lock-mismatch", "sanity")
SEARCH_WHY.update((c, ("it answered `%s`" % c, _AGAIN_THEN_LOAD)) for c in SEARCH_CODES)
SEARCH_TEXTS = frozenset([said for _, said in SEARCH_SAYS.values()] + [SEARCH_UNSURE % w for w in SEARCH_WHY.values()])
# States that may pass by themselves: doctor looks a second time before it says one.
_PASSING = frozenset(("damaged", "full", "error", "in_use", "unopened", "locked", "busy", "restarting"))
SEARCH_PAUSE_S = 1                      # seconds before that second look
SEARCH_WAIT_S = 20                      # seconds for the server's answer: one busy with a long search is no fault
SEARCH_K = 50                           # the documents asked for: the most the server gives
SEARCH_DOCS, SEARCH_LOOKUPS = 40, 12    # the documents doctor reads for a word, and the words it tries in the index
_MARK_RE = re.compile("\\[redacted[^\\]\\n]*\\]", re.I)      # what the secret scan put in place of a secret
_NOT_SEARCHED = frozenset(("and", "or", "not", "near", "redacted"))
_Pick = collections.namedtuple("_Pick", "word doc_id chunk_id docs hits")


def search_check(C, start=False):
    """Whether a search finds what is in the index: (level, message), or None when doctor can't tell. Prints nothing,
    and no answer holds the word, the document or an error's own text.

    Takes a word from a document every search may show and asks the server for it with client.request, as the command
    line does: exact mode (no model, no GPU lock) and log False (no row in the search log).
      ok     the document, or a copy of it with the same text, came back.
      fail   a miss: the index, read again after it, still finds the word there, and a second word (the same one when
             there is no other) was missed as well, since a run may be taking documents out meanwhile. Or the index is
             damaged (sqlite says so to doctor or to the server, or the full-text table lacks the text), or the disk
             is full: said only when a second look a second later finds the same.
      warn   the index holds nothing a search may show; or the server runs but gave no usable answer, with a reason
             from SEARCH_WHY.
      info   no server is running (SEARCH_IDLE): nothing was asked, and this says nothing about health.
      None   the index is locked or its newest rows are out of doctor's reach, the profile can't be read, or there is
             no word to ask for: only emoji, numbers, single letters or what the secret scan wrote in the first
             SEARCH_DOCS documents.

    start: False asks only a server that is running, so doctor starts none; it's looked for again right before each
    request, since a connection makes launchd start its server. True asks as a person's search does, which starts one
    when there is none: for setup, which has just installed it. Then no answer says that a server is or isn't running:
    in place of that warn row it is ("unanswered", the reason alone), and the caller has its own sentence; never
    info."""
    try:
        with contextlib.redirect_stderr(io.StringIO()):  # the client's "searching...", and a reader's own words
            state = _search_state(C, start)
    except (Exception, SystemExit):                     # noqa: BLE001 (its text may hold the word: it goes nowhere)
        return None
    if state in SEARCH_WHY:
        return ("unanswered", SEARCH_WHY[state][0]) if start else ("warn", SEARCH_UNSURE % SEARCH_WHY[state])
    return SEARCH_SAYS.get(state)


def _search_state(C, start):
    """A key of SEARCH_SAYS or SEARCH_WHY, or anything else when doctor can't tell."""
    if not start and not _server_running(C):
        return "idle"
    state = _search_once(C, start)
    if state in _PASSING:
        time.sleep(SEARCH_PAUSE_S)
        state = _search_once(C, start)
    return state


def _search_once(C, start):
    try:
        return _search_answer(C, start)
    except sqlite3.Error as e:                          # doctor's own look at the index
        return _cause(e) or "unopened"


def _cause(said):
    """What sqlite's error, or a server's text for one ("DatabaseError: ..."), says of the index: "locked", "full" or
    "damaged", or None for any other."""
    said = "%s: %s" % (type(said).__name__, said) if isinstance(said, Exception) else str(said)
    for rx, state in ((_LOCKED_RE, "locked"), (_FULL_RE, "full"), (_DAMAGED_RE, "damaged")):
        if rx.search(said):
            return state
    return None


_LOCKED_RE = re.compile("\\b(?:locked|busy|interrupted)\\b")
_FULL_RE = re.compile("disk is full")
_DAMAGED_RE = re.compile("disk image is malformed|malformed database schema|not a database|corrupt|"
                         "Could not decode to UTF-8|^DatabaseError: vtable constructor failed")
# The last: the full-text table can't be opened. Python gives sqlite's own code for damage a plain DatabaseError; the
# same words as an OperationalError can have another cause (a table that is gone).


def _server_running(C):
    """Whether the server a search would reach is running now. Asked of launchd, or of the direct server's record,
    never by connecting: launchd starts its server on a connection."""
    from hayfind import client
    if client.use_launchd():
        info = client.agent_info()
        return bool(info and info["pid"])
    return S.direct_server(str(C.HOME)) is not None


def _search_answer(C, start):
    path = str(C.P.index_db)
    if not os.path.isfile(path):
        return "empty"
    (picks, shown), lag = _with_index(path, _search_words)
    if not shown:
        return None if lag else "empty"
    if not picks:
        return None
    for i in range(2):
        pick = picks[i % len(picks)]
        state = _ask_server(C, pick, start)
        if state != "missed":
            return state
        still, behind = _with_index(path, lambda db: _still_there(db, pick))
        if behind or not still:                         # just taken out, or doctor reads an older index
            return None
    return "missed" if pick.hits else "damaged"         # no hits: doctor doesn't find it in the full-text table either


def _ask_server(C, pick, start):
    """"found" when the server's answer holds one of the pick's documents, "missed" when it doesn't, else the state
    that kept it from answering."""
    from hayfind import client
    if not start and not _server_running(C):            # it left since doctor looked: a connection would start one
        return "idle"
    try:
        resp = client.request("search", timeout_s=SEARCH_WAIT_S, spawn=start, query=pick.word, mode="exact",
                              scope=dataclasses.asdict(C.Scope()), k=SEARCH_K, asker="doctor", initiator="unknown",
                              session_id=None, log=False)
    except client.ProtocolError:
        return "version"
    except client.AnswerError:
        return "unreadable"
    except (client.ServerError, OSError):
        return "silent"
    if not isinstance(resp, dict):
        return "unreadable"
    if resp.get("ok") is not True:
        code = resp.get("error")
        if code == "internal":
            state = _cause(resp.get("detail"))
            return "in_use" if state == "locked" else state or "error"
        return code if isinstance(code, str) and code in SEARCH_CODES else "error"
    got = resp.get("results")
    if not isinstance(got, list):
        return "unreadable"
    return "found" if any(isinstance(r, dict) and isinstance(r.get("doc_id"), str) and r["doc_id"] in pick.docs
                          for r in got) else "missed"


def _search_words(db):
    """([_Pick], whether the index holds a document a search may show): at most two words, each with the documents
    the search's own code finds for it in the index, the rarest first. When the full-text table lacks the text of every
    word tried, or can't be searched, the first of them with no hits, so that a search is still asked and fails."""
    from hayfind import sources
    where, args = sources.visible_sql(sources.off_sources())
    docs = db.execute("SELECT d.doc_id FROM documents d WHERE EXISTS (SELECT 1 FROM chunks c WHERE c.doc_id = "
                      "d.doc_id)%s ORDER BY d.rowid LIMIT ?" % "".join(" AND " + w for w in where),
                      list(args) + [SEARCH_DOCS]).fetchall()
    found, lost, tried, seen = [], [], 0, set()
    for word, doc_id, chunk_id in _words_of(db, [r[0] for r in docs]):
        if word.casefold() in seen:
            continue
        seen.add(word.casefold())
        if tried == SEARCH_LOOKUPS or len(found) > 1 and found[1].hits <= SEARCH_K // 5:
            break
        tried += 1
        held, hits = _holders(db, word, doc_id)
        if held:
            found.append(_Pick(word, doc_id, chunk_id, held, hits))
            found.sort(key=lambda p: p.hits)
        elif hits is None or _no_text_row(db, chunk_id):
            lost.append(_Pick(word, doc_id, chunk_id, frozenset([doc_id]), 0))
    return found[:2] or (lost[:2] if len(lost) == tried else []), bool(docs)


def _words_of(db, doc_ids):
    """(word, doc_id, chunk_id) from the documents' first chunks: a word of each in turn, the longest first, then the
    next of each. A word is a run of letters with the combining marks on them (_letter_runs), as Hindi, Khmer, Burmese
    and Tibetan are written: no digit (a number may be read as an id), no single letter, nothing the secret scan wrote.
    Thai has no spaces, so of a long run the first eight letters; any other script's run stays whole."""
    from hayfind import common as C
    each = []
    for doc_id in doc_ids:
        row = db.execute("SELECT chunk_id, text FROM chunks WHERE doc_id=? ORDER BY seq LIMIT 1", (doc_id,)).fetchone()
        text = _MARK_RE.sub(" ", _nfc(row[1] or "")) if row else ""
        words = {r[:8] for r in C.THAI.findall(text)} | set(_letter_runs(C.THAI.sub(" ", text)))
        each.append([(w, doc_id, row[0]) for w in sorted(words, key=lambda w: (-min(len(w), 12), w))
                     if len(w) <= 64 and sum(map(str.isalpha, w)) > 1 and w.isprintable()
                     and not any(ch.isdigit() for ch in w)
                     and w.casefold() not in _NOT_SEARCHED])
    for i in range(max(map(len, each), default=0)):
        for words in each:
            if i < len(words):
                yield words[i]


def _letter_runs(text):
    """The words of `text`: letters and digits, and the combining marks after them, which are part of the word though
    the index takes most of them for a gap, in the text and in the query alike. A longer run than 64 characters (Khmer
    and Burmese write a sentence without a space) is cut after the last such mark within them, where the index has a
    gap too."""
    out, run = [], []
    for ch in text + " ":
        if ch.isalnum() or run and unicodedata.category(ch).startswith("M"):
            run.append(ch)
        elif run:
            at = len(run)
            if at > 64:
                at = next((i for i in range(64, 0, -1) if not run[i - 1].isalnum()
                           and not 0x300 <= ord(run[i - 1]) < 0x370), at)      # those the index drops: no gap
            out.append("".join(run[:at]))
            run = []
    return out


def _holders(db, word, doc_id):
    """(the documents of the hit that holds `doc_id`, since copies fold into one; how many hits there are), as the
    search's own code finds them in the index; (None, 0) when it isn't among them, (None, None) when the full-text table
    can't be searched."""
    from hayfind import common as C
    from hayfind import exact
    try:
        groups, _, _ = exact.exact_groups(db, word, C.Scope(), n=SEARCH_K)
    except sqlite3.Error as e:
        _broken(e)
        return None, None
    for g in groups:
        if doc_id in g["docs"]:
            return frozenset(g["docs"]), len(groups)
    return None, 0


def _no_text_row(db, chunk_id):
    """Whether the full-text table lacks the chunk's row, or can't be read at all: a run writes both at once."""
    try:
        return db.execute("SELECT 1 FROM fts WHERE rowid = ?", (chunk_id,)).fetchone() is None
    except sqlite3.Error as e:
        return _broken(e)


def _broken(e):
    """True for an error of the index itself. One of the moment (a lock) is raised again: doctor can't tell then."""
    if _cause(e) == "locked":
        raise e
    return True


def _still_there(db, pick):
    """Whether a search may still show the pick's document and its text still holds the word, and the full-text table
    still lacks a word that had no hits."""
    from hayfind import sources
    where, args = sources.visible_sql(sources.off_sources())
    row = db.execute("SELECT c.text FROM chunks c JOIN documents d ON d.doc_id = c.doc_id WHERE c.chunk_id=? AND "
                     "c.doc_id=?%s" % "".join(" AND " + w for w in where),
                     [pick.chunk_id, pick.doc_id] + list(args)).fetchone()
    return (row is not None and pick.word in _nfc(row[0] or "")
            and (bool(pick.hits) or _holders(db, pick.word, pick.doc_id)[0] is None))


def check_search(rep, C, down=False):
    """The search row, when there is something to say (search_check). down: the server job's row says already why no
    server may be running (check_jobs), so the row that only says that none is stays out."""
    got = search_check(C)
    if got is not None and not (down and got[1] == SEARCH_IDLE):
        rep.add(got[0], "search", got[1])


def _listeners(d):
    out = []
    for v in (d.get("Sockets") or {}).values():
        for x in (v if isinstance(v, list) else [v]):
            if isinstance(x, dict):
                out.append(x)
    return out


def venv_onnxruntime(state):
    """The onnxruntime package folders the state folder's venv holds (none: hayfind's model processes can't have
    run it), and the time the venv was made (its pyvenv.cfg's birth, None when there is no venv)."""
    venv = os.path.join(state, "venv")
    found = []
    lib = os.path.join(venv, "lib")
    for name in (sorted(os.listdir(lib)) if os.path.isdir(lib) else []):
        sp = os.path.join(lib, name, "site-packages", "onnxruntime")
        if name.startswith("python") and os.path.isdir(sp):
            found.append(sp)
    try:
        st = os.stat(os.path.join(venv, "pyvenv.cfg"))
        made = getattr(st, "st_birthtime", st.st_mtime)
    except OSError:
        made = None
    return found, made


def newest_change(path, limit=1000):
    """The newest modification time of `path` and what lies below it (up to `limit` entries, by lstat, nothing
    opened), None when it can't be read."""
    try:
        newest = os.lstat(path).st_mtime
    except OSError:
        return None
    n = 0
    for dirpath, dirnames, filenames in os.walk(path):
        for name in dirnames + filenames:
            n += 1
            if n > limit:
                return newest
            try:
                newest = max(newest, os.lstat(os.path.join(dirpath, name)).st_mtime)
            except OSError:
                pass
    return newest


def _day(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%d")


def check_telemetry(rep, env, state=None):
    """onnxruntime's telemetry folder, judged by what could have made it: hayfind's model processes run with
    ORT_DISABLE_TELEMETRY=1, and only from the venv, which holds no onnxruntime unless something else put it
    there. So the folder warns only when the venv holds onnxruntime and the folder changed after the venv was
    made; one another app made (no onnxruntime in the venv, or nothing in the folder newer than the venv) is
    info, naming why it isn't hayfind's."""
    p = os.path.join(S.home_dir(env), TELEMETRY)
    if not os.path.lexists(p):
        rep.add("ok", "telemetry", "no onnxruntime telemetry folder")
        return
    state = state or config.state_home(env)
    ort, made = venv_onnxruntime(state)
    newest = newest_change(p)
    when = " (last changed %s)" % _day(newest) if newest is not None else ""
    if not ort:
        rep.add("info", "telemetry", "an onnxruntime telemetry folder is at %s%s: another app on this Mac made it, "
                "since hayfind's venv holds no onnxruntime%s" % (p, when, "" if made is not None else
                                                                 " (there is no venv yet)"))
    elif made is not None and newest is not None and newest <= made:
        rep.add("info", "telemetry", "an onnxruntime telemetry folder is at %s%s, older than hayfind's venv (made "
                "%s): another app on this Mac made it" % (p, when, _day(made)))
    else:
        rep.add("warn", "telemetry", "onnxruntime wrote telemetry data at %s%s, after hayfind's venv was made%s, and "
                "the venv holds onnxruntime (%s), which hayfind doesn't install"
                % (p, when, " (%s)" % _day(made) if made is not None else "", ", ".join(ort)),
                "find what installed onnxruntime into the venv (setup keeps a venv that is there, extra packages "
                "and all: move the venv folder away and run `hayfind setup --venv` to make it again with only the "
                "pinned packages); if it was hayfind's own run, report it as a bug: the launchd jobs and the server "
                "the client starts run with ORT_DISABLE_TELEMETRY=1")


def checks(env=None, rep=None):
    """The report (see the module doc), in `rep` when one is given (--share's, which keeps the rows a check that
    stops on an error left)."""
    env = os.environ if env is None else env
    rep = Report() if rep is None else rep
    check_platform(rep, env)
    check_python(rep)
    state = config.state_home(env)
    exists = check_state(rep, state, env)
    try:
        from hayfind import common as C
    except SystemExit as e:                             # common stops on a profile it can't use
        rep.add("fail", "profile", str(e.code))
        return rep
    check_profile(rep, C.PROFILE)
    silent = check_folders(rep, C)
    check_reranker(rep, C.PROFILE)
    check_gpu_lock(rep, C, env)
    check_tools(rep, C)
    check_helper_python(rep, C)
    lag = check_reading(rep, str(C.P.index_db) if exists else None)
    if exists:
        lag = check_zone(rep, C.PROFILE, str(C.P.index_db)) or lag
        lag = check_looked(rep, C, str(C.P.index_db)) or lag
        check_log(rep, str(C.P.log_db))
    lists_ok = check_deny_lists(rep, C)
    lag = check_readers(rep, C, probe=lists_ok, index_db=str(C.P.index_db) if exists else None, silent=silent) or lag
    if lag:
        rep.add("info", "index_read", "the index has rows in its write-ahead log (index.db-wal) that doctor can't "
                "read without writing the index's files (its -shm is missing or can't be read), so the zone and "
                "reader checks may miss the newest rows", "the next collect reads them all; run doctor again after it")
    prefix = C.SETTINGS.get("launchd.label_prefix")
    down = check_jobs(rep, state, env, prefix)
    if exists:
        check_search(rep, C, down)
    rep.add("info", "launchd_proof", S.fda_text(state, labels.label("index", prefix)))
    check_telemetry(rep, env, state)
    return rep


# ------------------------------------------------------------------ --share: the report cleaned for a public issue

SHARE_PATH = "<path>"                   # any path that could be the owner's own
SHARE_FOLDER = "folder"                 # the name doctor gives a folder by its last part, (.../<name>)
SHARE_PLUGIN = "plugin-%d"              # a plug-in's name (a reader, a notify backend), numbered in first use
SHARE_OWNER = "owner"                   # the search log's owner name of the profile's own (log.owner_initiator)
SHARE_OTHER_OWNER = "owner-%d"          # another name of the owner's an old log's CHECK lists, from 2 on
SHARE_LABEL = "my.prefix"               # a launchd label prefix of the profile's own (launchd.label_prefix)
SHARE_UID = "$(id -u)"                  # this account's user id, so the launchctl line still runs as printed
SHARE_SUBJECT = "<prefix>"              # an alert subject's prefix of the owner's own (notify.subject_prefix)
SHARE_ZONE = "<zone>"                   # a zone this Mac can't read (one it can is shown as its UTC offset)
SHARE_ADDRESS = "<address>"             # a mail address, and the smtp backend's user
SHARE_HOST = "<host>"                   # the smtp backend's server
SHARE_SERVICE = "<service>"             # the smtp backend's Keychain service name
SHARE_URL = "<url>"                     # a URL, but for the pages doctor's own fixes give (OWN_URLS)
SHARE_VALUE = "<value>"                 # a quoted value of the owner's a profile or deny_lists row repeats
SHARE_KEY = "<key>"                     # a part of a profile key that is neither the schema's nor doctor's own words
SHARE_PERMISSION = "permission-%d"      # a plug-in's own permission name, numbered in first use
SHARE_TEXT = "<text>"                   # what a plug-in says in its own words, or Python's error about one
# Under the home folder, places whose every name is hayfind's, macOS's or a tool's own, the same on every Mac: a
# path in one keeps what follows ~/ (with names of the owner's in it replaced).
HOME_TREES = (".hayfind", ".config/hayfind", "Library/Logs/hayfind", "Library/LaunchAgents", ".local/bin",
              ".local/share/uv", ".cache/huggingface", TELEMETRY, "Library/Group Containers/group.com.apple.notes",
              "Library/Group Containers/group.com.apple.reminders")
# Under the home folder, folders the same on every Mac whose contents are the owner's: the folder keeps its name,
# a path inside it is ~/<path>.
HOME_PLACES = ("Applications", "Desktop", "Documents", "Downloads", "Movies", "Music", "Pictures", "Public",
               "Library", "Library/Application Support", "Library/CloudStorage", "Library/Group Containers",
               "Library/Logs", "Library/Mobile Documents", "Library/Mobile Documents/com~apple~CloudDocs", ".claude",
               ".claude/projects", ".config", ".local", ".local/share", ".cache", "Dropbox", "Google Drive", "OneDrive",
               "Box")
# Outside the home folder, the system's folders and the package managers': a path in one stays as it is, but in a
# package manager's (PACKAGE_TREES), where the owner may put files of his own, only its parts made of doctor's own
# words do (Sharer._kept), as in HOME_TREES.
SYSTEM_TREES = ("/bin", "/sbin", "/usr/bin", "/usr/sbin", "/usr/libexec", "/usr/lib", "/System",
                "/Library/Developer/CommandLineTools", "/Applications/Xcode.app", "/opt/homebrew", "/usr/local/bin",
                "/usr/local/Cellar", "/usr/local/opt", "/nonexistent", "/dev/null")
PACKAGE_TREES = ("/opt/homebrew", "/usr/local/bin", "/usr/local/Cellar", "/usr/local/opt")
# The data volume, under which every path on it has a second spelling (/System/Volumes/Data/Users/me is /Users/me):
# what follows it is cleaned as a path of its own.
DATA_VOLUME = "/System/Volumes/Data"
# The reader words that are the package's own: its built-in readers' names and aliases, the contract's switch keys.
BUILTIN_WORDS = ("note", "notes", "reminder", "reminders", "convo", "conversation", "conversations", "chat", "chats",
                 "file", "files", "page", "pages", "claude_transcripts", "apple_notes", "apple_reminders")
NOTIFY_BUILTINS = ("none", "log", "macos", "smtp")
BUILTIN_PERMISSIONS = ("full_disk_access",)     # the permissions the package's own readers name (ReaderSpec)
# The names in hayfind's own state folder (common.P's, setup's, gpu.py's, a deploy's): a kept path's rest is made of
# them, so a plug-in named like one keeps its name (Sharer.own_words).
STATE_WORDS = ("run", "manual-run", "server.sock", "server-direct.sock", "server.lock", "job.lock", "collect.lock",
               "gpu.lock", "gpu.owner.json", "yield.request", "code", "hayfind", "libexec", "hayfind-run", "venv", "venv-before",
               "bin", "lib", "python", "site-packages", "onnxruntime", "pyvenv.cfg", "launchd", "logs", "alerts.json",
               "alerts.jsonl", "alerts-dry.jsonl", "events", "jsonl", "index.db", "log.db", "derived.db", "vec",
               "pages", "snap", "manifest.jsonl", "staging", "stores", "reports", "state", "plugins", "DEPLOYED.json",
               "db", "wal", "shm", "plist", "launchd.err.log", "launchd.out.log", "profile.json")
# The names doctor uses whole, after which a gone path's words are never taken (Sharer._whole): hayfind's state
# names and the tools'.
WHOLE_NAMES = frozenset(STATE_WORDS + tuple(name for name, _, _, _ in TOOLS))
# doctor's own row ids and the words of its fixed lines (a row id other than reader.<name> is never changed).
CHECK_WORDS = ("platform", "python3", "state", "state_synced", "state_place", "socket_path", "time_machine", "profile",
               "gpu_lock", "zone", "log_initiator", "deny_lists", "reader", "readers", "index_read", "jobs", "job",
               "launchd_proof", "telemetry", "tool", "version", "doctor", "alerts", "Contents", "Developer", "usr",
               "helper_python", "search", "reading", "left", "textutil", "pdftotext",
               "pdfinfo")
# Besides doctor's own words (Sharer.own_words) and numbers, the words a part of a path may be made of in a place whose
# names are hayfind's own (HOME_TREES, the state folder) and still be kept: file name extensions, and the names of
# uv's, the Hugging Face cache's and the Apple readers' folders (Sharer._kept).
TREE_WORDS = ("py", "pyc", "json", "jsonl", "plist", "log", "sock", "lock", "db", "sqlite", "sh", "txt", "cfg", "toml",
              "tools", "python", "cpython", "macos", "aarch64", "hub", "models", "snapshots", "blobs", "refs", "main",
              "NoteStore", "Container", "v1", "Stores", "Data", "poppler", "Frameworks", "Python", "framework",
              "Versions")
# The rows that repeat the owner's own settings and plug-ins: a quoted value in one (what `%r` of a value of the
# profile's or of a plug-in's DENYLIST_EXTRA prints) is <value>, but for a cleaned path, doctor's own words and the
# deny-lists' names (Sharer._values).
VALUE_ROWS = ("profile", "deny_lists")
# The pages doctor's own fixes give, whole: a scanner version's release page and uv's install page. A URL is kept as
# it is only when it is one of them with nothing added; any other URL is <url> (a plug-in notify backend's webhook,
# say, which can hold a token, or one that goes on from one of these pages).
OWN_URLS = tuple(re.compile(re.escape(u.split("%")[0]) + "[0-9]+(?:\\.[0-9]+)*") for u in RELEASES.values()) + (
            re.compile(re.escape("https://docs.astral.sh/uv/")),)
# The subjects hayfind's own alerts have after their prefix (collect's, derived's, report's, freshness_check.sh's,
# run_job.sh's, job_steps.sh's, whats_new's): with an empty notify.subject_prefix only these are kept, since a subject
# sent under an earlier prefix can't be told apart from the rest of it.
HAYFIND_SUBJECTS = tuple(re.compile(p) for p in (
    r"collect held [0-9]+ deletes \([^)]*\)", r"collect can't list [0-9]+ folder\(s\)",
    r"collect couldn't (?:read|find) [^\[\](){}<>]+", r"collect couldn't reach [0-9]+ of its (?:folders|roots)",
    r"collect refused [0-9]+ reader\(s\)", r"[\w-]+ text from [^\[\](){}<>]+ is worse; not re-derived",
    r"which setup found your answers best \([0-9]+ searches\)", r"model weights missing", r"state folder gone",
    r"index agent not loaded", r"no index", r"index job never succeeded", r"index job stale",
    r"freshness agent not loaded", r"server agent not loaded", r"deploy\.sh is stuck in iCloud", r"deploy failed",
    r"index job failed", r"updated to [0-9][0-9a-z.]*"))
# While a text is cleaned, a path the known pass found is chr(0) N chr(1) and a cleaned one chr(2) N chr(3); no
# message holds either.
_FOUND = (chr(0), chr(1))
_HELD = (chr(2), chr(3))
_MARKS = "".join(_FOUND + _HELD)
# What ends a word in free text: ASCII whitespace and the characters Python counts as line breaks. Any other space (a
# no-break space, which \s would match) can be part of a file name, so it stays inside a path.
_BLANKS = " \t\n\r\f\v" + "".join(map(chr, (0x1c, 0x1d, 0x1e, 0x1f, 0x85, 0x2028, 0x2029)))
# One character of a path in free text: a blank, a quote, a < or > or a ` ends one (a fix's `command` holds a `), but
# an apostrophe a word goes on after (a name's 's) doesn't, nor one that ends a word before a / (Smiths'/x); one that
# ends a word before a space (Smiths' Files) is weighed in Sharer.text. Brackets, commas and semicolons stay inside
# (Finder's `Name (1).pdf`): what ends a path's text, a ) the path doesn't open among it, is left outside (_trim).
_PATH_CHAR = "(?:[^" + _BLANKS + "'\"`<>" + _MARKS + "]|'(?=\\w)|(?<=\\w)'(?=/))"
_FOUND_RE = re.compile(_FOUND[0] + "([0-9]+)" + _FOUND[1])
_HELD_RE = re.compile(_HELD[0] + "([0-9]+)" + _HELD[1])
# A path in free text: one the known pass found, or a run from a / (not inside a word, a URL or a relative path)
# or a ~ that starts one, another account's ~name/ among them.
_TOKEN_HEAD = ("(?:" + _FOUND[0] + "[0-9]+" + _FOUND[1] + "|(?<![\\w.~$)/-])/(?!/)|(?<![\\w.$)/-])~(?![\\w.-])"
               + "|(?<![\\w.$)/~-])~[^\\W_][\\w.-]*(?=/))")
_TOKEN_RE = re.compile(_TOKEN_HEAD + _PATH_CHAR + "*")
# What a quoted span holds besides any character but its quote: a quote a word goes on after (a name's 's), one that
# ends a word before a / (Smiths'/x), and one that ends a word before a space when the next quote of its kind on the
# line, but for one inside a word, closes a span (a character before it, no word after it): so '~/Smiths' Files/x'
# is one span and '/a' and '/b' are two.
_IN_QUOTES = ("(?!\\1)[^\\n" + _MARKS + "]|\\1(?=\\w)|(?<=\\w)\\1(?=/)|(?<=\\w)\\1(?=[ \\t](?:(?!\\1)[^\\n]"
              "|(?<=\\w)\\1(?=\\w))*?(?<=\\S)\\1(?!\\w))")
# A quoted path, whole: a quote like the opening one closes it only where no word goes on after it and it doesn't
# stay inside (_IN_QUOTES), so an apostrophe in a name stays inside (Python's error text puts a path holding one in
# double quotes; a message may quote one in single quotes).
_QUOTED_RE = re.compile("(['\"])((?:" + _FOUND[0] + "[0-9]+" + _FOUND[1] + "|/|~/|~[^\\W_][\\w.-]*/)(?:" + _IN_QUOTES
                        + ")*)\\1(?!\\w)")
# What follows a path in free text: words, each after one space or more (a name may hold two), and each of them.
_CHUNKS_RE = re.compile("(?: +" + _PATH_CHAR + "+)+")
_CHUNK_RE = re.compile("( +)(" + _PATH_CHAR + "+)")
# The same three for a text that isn't doctor's own (Sharer.text with own=False: a built-in backend's result), where no
# fix's `command` follows a path, so a double quote, a < or > or a ` goes on with one as any other character does.
_ANY_PATH_CHAR = "(?:[^" + _BLANKS + "'" + _MARKS + "]|'(?=\\w)|(?<=\\w)'(?=/))"
_ANY_TOKEN_RE = re.compile(_TOKEN_HEAD + _ANY_PATH_CHAR + "*")
_ANY_CHUNKS_RE = re.compile("(?: +" + _ANY_PATH_CHAR + "+)+")
_ANY_CHUNK_RE = re.compile("( +)(" + _ANY_PATH_CHAR + "+)")
# A left-out root, (.../<its last part>) followed by what doctor says of it (_left_out): the last part may hold a ),
# never a /; then any other (.../<name>).
_LEFT_OUT_RE = re.compile(r"\(\.\.\./[^/\n]*\)(?= (?:isn't there|can't be listed))")
_LEFT_OUT_ANY_RE = re.compile(r"\(\.\.\./[^)]*\)")
_URL_RE = re.compile("[A-Za-z][A-Za-z0-9+.-]*://[^" + _BLANKS + "'\"`<>]*")
_URL_TAIL = ".,:;!?)]}"                 # what may end a sentence after a URL, left outside it
# A web address with no scheme: a host (two or more dotted parts, the last starting with a letter, or four numbers),
# with a user part and a port or not, then a /; a webhook a plug-in or an error prints that way is <url> as a URL is.
_HOST_PATH_RE = re.compile("(?<![\\w.@/~-])(?:[\\w.+-]+@)?(?:(?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\\.)+[A-Za-z]"
                           "(?:[A-Za-z0-9-]*[A-Za-z0-9])?|(?:[0-9]{1,3}\\.){3}[0-9]{1,3})(?::[0-9]+)?/[^" + _BLANKS
                           + "'\"`<>" + _MARKS + "]*")
# A host= value an error prints (urllib3's and requests' connection pools), quoted or not: <host>.
_HOST_KEY_RE = re.compile("(?<![\\w.-])(host=)(?:(['\"])[^'\"\\n]*\\2|[^\\s,;)'\"]+)")
# A host anywhere else (quoted, before a port, or as a word: urllib3's "Failed to resolve 'h'", ssl's "not valid for
# 'h'", "can't reach h"): two or more dotted parts, the last two characters or more and starting with a letter; and
# four numbers. Sharer._hosts keeps a name made of doctor's own words (my.prefix.index, gpu.lock) and a file name of
# two parts (deploy.sh); the port stays.
_BARE_HOST_RE = re.compile("(?<![\\w.@/~:$-])((?:[A-Za-z0-9](?:[A-Za-z0-9-]*[A-Za-z0-9])?\\.)+[A-Za-z][A-Za-z0-9-]*"
                           "[A-Za-z0-9])(:[0-9]{1,5}(?![0-9]))?(?![\\w-]|\\.[A-Za-z0-9])")
_OCTET = "(?:25[0-5]|2[0-4][0-9]|1[0-9][0-9]|[1-9]?[0-9])"
_IPV4_RE = re.compile("(?<![\\w.:-])(?:%s\\.){3}%s(:[0-9]{1,5}(?![0-9]))?(?![\\w-]|\\.[A-Za-z0-9])" % (_OCTET, _OCTET))
# The file name extensions a name of two dotted parts may end in and stay a file's name, not a host's.
FILE_EXTENSIONS = frozenset(w.lower() for w in TREE_WORDS) | frozenset((
    "pdf", "md", "html", "csv", "xml", "yml", "yaml", "ini", "conf", "dylib", "so", "zip", "gz", "tar", "png", "jpg",
    "jpeg", "heic", "docx", "xlsx", "pptx", "rtf", "bak", "tmp", "pid", "whl", "dmg", "pkg", "js", "app", "command"))
# Those that are also top-level domains (IANA's root zone list, read 2026-11-30): in a text that isn't doctor's own, a
# name of two parts ending in one is as likely a host as a file, so it is a host there (Sharer._hosts).
DOMAIN_EXTENSIONS = frozenset(("app", "data", "md", "pid", "py", "sh", "so", "tools", "zip"))
_CLAUSE_END = ".:,!?;"                  # a word a path in free text ends at, or a run of words after it does
_ANY_CLAUSE_END = ".:!?"                # the same in a text that isn't doctor's own (a comma may be in a name there)
# A quoted value, as %r prints one: the same spans as _IN_QUOTES, but a backslash only ever starts an escape (\\.), so
# a run of backslashes is read one way, in linear time.
_IN_LITERAL = _IN_QUOTES.replace("(?!\\1)[^\\n" + _MARKS + "]", "(?!\\1)[^\\n\\\\" + _MARKS + "]", 1)
_LITERAL_RE = re.compile("(?<![\\w'\"])(['\"])((?:\\\\.|" + _IN_LITERAL + ")*)\\1(?!\\w)")
# One Python string as repr() prints it, or a value printed bare (a number, None): a name or a value in a registry's
# message.
_REPR = "'(?:[^'\\\\\\n]|\\\\.)*'|\"(?:[^\"\\\\\\n]|\\\\.)*\"|[^\\s'\"]\\S*"
_REPR_RE = re.compile("'(?:[^'\\\\\\n]|\\\\.)*'|\"(?:[^\"\\\\\\n]|\\\\.)*\"")
# An OS error as Python prints one: [Errno N], the OS's own words for N (os.strerror, compared by Sharer._os_error),
# then the names it gives as repr() prints each (a str's quoted, a number bare; two joined by " -> "). Only then does
# an error a plug-in or a reader raised keep its words, each name cleaned whole (Sharer._os_name); in free text, only
# a quoted name is read as one (_OS_NAMES_IN_RE).
_ERRNO_RE = re.compile("\\[Errno (-?[0-9]{1,9})\\] ")
_OS_NAMES_RE = re.compile("(%s|-?[0-9]+)(?: -> (%s|-?[0-9]+))?\\Z" % (_REPR_RE.pattern, _REPR_RE.pattern))
_OS_NAMES_IN_RE = re.compile(": (%s)(?: -> (%s))?" % (_REPR_RE.pattern, _REPR_RE.pattern))
# The exceptions Python defines and those of the standard library a plug-in or a backend may raise: their names say
# nothing of the owner's, so an error keeps its type when it is one of them; any other (a plug-in's own class) is
# <text> with the rest.
_BUILTIN_ERRORS = frozenset(n for n, v in vars(builtins).items()
                            if isinstance(v, type) and issubclass(v, BaseException))
STDLIB_ERRORS = frozenset((
    "HTTPError", "URLError", "ContentTooShortError", "HTTPException", "RemoteDisconnected", "IncompleteRead",
    "InvalidURL", "BadStatusLine", "LineTooLong", "SSLError", "SSLCertVerificationError", "SSLZeroReturnError",
    "SSLEOFError", "SSLWantReadError", "SSLWantWriteError", "SSLSyscallError", "CertificateError", "JSONDecodeError",
    "SMTPException", "SMTPAuthenticationError", "SMTPRecipientsRefused", "SMTPSenderRefused", "SMTPDataError",
    "SMTPConnectError", "SMTPHeloError", "SMTPNotSupportedError", "SMTPResponseException", "SMTPServerDisconnected",
    "gaierror", "herror", "timeout", "CalledProcessError", "TimeoutExpired", "SubprocessError", "OperationalError",
    "DatabaseError", "IntegrityError", "ProgrammingError", "InterfaceError", "NotSupportedError", "BadZipFile",
    "ParseError", "ExpatError", "UnpicklingError", "PicklingError", "ZoneInfoNotFoundError", "InvalidStateError",
    "CancelledError", "RegistryError", "DenyListError", "ProfileError", "SetupError"))
# The names of Python's own types that builtins doesn't hold (what type(x).__name__ gives for them).
PYTHON_TYPES = frozenset(("function", "module", "NoneType", "method", "generator", "builtin_function_or_method",
                          "ellipsis", "NotImplementedType", "coroutine", "mappingproxy", "SimpleNamespace"))
# The type errors hayfind's own code raises in the readers row (registry.discover, load_plugin_modules): kept whole.
_OWN_TYPE_ERROR = re.compile("plugin_paths must be a list of folders, not one [A-Za-z_][\\w]*")
# A built-in reader's module, and a module of hayfind's own (a built-in origin).
_BUILTIN_MODULE_RE = re.compile("\\Ahayfind\\.readers(?:\\.[A-Za-z0-9_]+)*\\Z")
_BUILTIN_ORIGIN_RE = re.compile("\\Ahayfind(?:\\.[A-Za-z0-9_]+)*\\Z")
# The search log's built-in initiators (searchlog.DEFAULT_OWNER_INITIATOR, RESERVED_INITIATORS), for a profile doctor
# reads by itself, when importing searchlog (which imports common) would stop on it.
LOG_INITIATORS = ("owner", "claude", "unknown")
_ADDRESS_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_SAME_OFFSET_RE = re.compile(r"(UTC[+-][0-9]{2}:[0-9]{2}) \(\1 now\)")
# Alert subjects that name sources (collect's): the reader names in them are numbered as the rows number them.
_SOURCE_SUBJECTS = (re.compile(r"\A(collect couldn't (?:read|find) )(.+)\Z"),
                    re.compile(r"\A(collect held [0-9]+ deletes \()([^)]*)(\))\Z"))
MAX_EXTEND = 8                          # how many words after a space a path in free text may go on for
# hayfind's own commands in a text of doctor's, whole: a name of the owner's that is a word of one (a pattern named
# setup) leaves it as it is, so the step still runs. A command that holds any other word is cleaned as the rest is.
_COMMAND_WORDS = ("setup", "--load", "--unload", "--venv", "--models", "all", "server", "stop", "doctor", "--share",
                  "--json", "config", "check", "undo", "locations", "add", "remove", "migrate", "collect", "--all",
                  "--allow-deletes", "deploy", "models", "profile", "set-tier", "set-reranker", "on", "off", "report",
                  "status", "--version", "run", "now", "pause", "schedule", "set", "embed", "--full", "mcp", "connect",
                  "search", "exclude", "apps", "gc")
_COMMAND_RE = re.compile("`hayfind(?: (?:%s))+`" % "|".join(map(re.escape, _COMMAND_WORDS)))
# The settings of the conversation reader, the one built-in reader that has any; it checks them itself, so
# config.SCHEMA has none of them.
READER_KEYS = tuple("readers.convo." + k for k in ("projects", "owner_label", "fetch_tools", "skip_projects"))
# The profile rows' key names, as config's and common's messages put them: an unknown key (and how to nest it), a
# key given twice, a bad value's key, a reader's setting; each part of one is cleaned (Sharer._key).
_UNKNOWN_KEY_RE = re.compile("\\Aunknown key (.+?) \\(ignored(?:; keys nest: write (.+) as an object)?\\)\\Z", re.S)
_LIST_AT_RE = re.compile("\\[[0-9]{1,3}\\]\\Z")
_KEY_RES = (re.compile("(gives the key )(.+)( twice in one object)", re.S),
            re.compile("(\\bbad_value: )([^\\s/]+)( )"),
            re.compile("(can't be used: )(readers\\.[^\\s/]+)( must be )"))
# The keys result_from_extra lists outside extra_keys (registry.validate): a key may hold "; ", so the list runs to the
# next problem validate words itself (those it can give after this one) or to the end.
_AFTER_EXTRA_KEYS = ("result_from_extra needs a result_field", "result is not callable", "result needs a result_field",
                     "probe is not callable", "probe must accept ", "claims is not callable", "on_gone must be one of ",
                     "listed_after names ", "a reader can't be listed after itself", "id_prefix ")
_EXTRA_KEYS_RE = re.compile("(result_from_extra names keys outside extra_keys: )(.*?)(?=; (?:%s)|\\Z)"
                            % "|".join(map(re.escape, _AFTER_EXTRA_KEYS)), re.S)
# A plug-in module as the registry names it (hayfind_plugin_<8 hex>_<the file's stem>): <path>.
_PLUGIN_MODULE_WORD_RE = re.compile("hayfind_plugin_[0-9a-f]{8}_[\\w-]*")
# The rows that print a plug-in's own words or Python's error about one, as check_readers and check_deny_lists make
# them; Sharer.row cleans each by its form (a form's groups are cleaned by the kind named for each: Sharer._rebuild).
REFUSED_HEAD = "a reader was refused: "                 # then the registry's error: <code>: <message>
UNLOADED_HEAD = "the readers couldn't be loaded: "      # then <type>: <what it says>
DENY_HEAD = "the deny-lists can't be put together, so collect refuses to start: "
# A reader row's own texts (check_readers), before the permissions it needs; collect's are added (_reader_heads). A
# probe's answer that is one of the contract's words (ok, evicted, denied, missing) is printed bare by its catch-all.
READER_HEADS = ("off in the profile", "no probe", "denied from this process", "nothing there to read",
                "ok from this process", "switched on in the profile, but no installed reader serves it",
                "not probed: the deny-lists can't be put together, so collect reads nothing (see deny_lists)",
                NOT_PROBED_SILENT, "ok", "evicted", "denied", "missing")
_ROOT_LEFT_OUT = ("(?:(?:root|folder) [0-9]+ of [0-9]+|a (?:root|folder)) \\(\\.\\.\\./[^/\\n]*\\) "
                  "(?:isn't there|can't be listed)")
_ROOTS_HEAD_RE = re.compile("\\A(?:[0-9]+ of the folders the profile lists(?: under roots)? (?:is|are) missing or "
                            "can't be listed|" + _ROOT_LEFT_OUT + "(?:; " + _ROOT_LEFT_OUT + ")*), so collect leaves "
                            "(?:it|them) out, keeping (?:its|their) documents, and alerts \\(at most once a day\\) "
                            "until it is fixed; it reads the other (?:roots|folders)(?:, which answer "
                            "(?:evicted|denied|missing))?\\Z")
# What check_readers adds to a reader row when the index job's last collect got another answer (JOB_GOT), as the
# last words before the permissions the row ends with.
_JOB_GOT_RE = re.compile(re.escape(JOB_GOT.split("%s")[0]) + "(?:" + "|".join(JOB_ANSWERS) + ")\\Z")


def _forms(*forms):
    return tuple((re.compile(rx, re.S), kinds) for rx, kinds in forms)


# The registry's errors by code (registry.RegistryError's messages).
FOLDER_FORMS = _forms(
    ("\\A(.*) can't be looked at now, because a drive isn't answering\\. It stays as it is\\.\\Z", ("folder",)),
    ("\\Ahayfind never reads (.*), and no setting changes that\\.\\Z", ("folder",)),
    ("\\A(.*) is a file, and hayfind indexes folders\\. To index this file, add the folder it's in: (.*)\\. A single "
     "file can only be left out\\.\\Z", ("folder", "folder")),
    ("\\AThere's a file named (.*) in (/.*), so (/.*) stays left out\\.\\Z", ("text", "folder", "folder")),
    ("\\Ahayfind can't look at (.*) now: (.*)\\. Until it can, files that no other of your folders covers are neither "
     "read nor removed\\Z", ("folder", "said")),
    ("\\A(.*) leaves nothing out: hayfind never looks in there\\. Name the folder itself\\.\\Z", ("folder",)),
    ("\\Aleft out, but not there any more: (.*)\\. If you renamed (?:it|one), leave out the new name\\Z", ("folder",)),
    ("\\Athe profile's folders couldn't be checked: (\\w+)\\Z", ("type",)))
_WILD_RE = re.compile("[*?\\[\\]]+")            # what parts a pattern
# What a profile's row says of the folder keys (locations._TEXTS), each with the owner's words it repeats, whatever they
# hold: a row's path as written, which may be no path at all, a key hayfind doesn't know, a pattern.
LOCATION_FORMS = tuple((re.compile(rx, re.S), said) for rx, said in (
    ("the row for .* in `locations` needs a path", "the row for <path> in `locations` needs a path"),
    ("`locations` has .*, and it begins with .*, a prefix",
     "`locations` has <path>, and it begins with <path>, a prefix"),
    ("the entry for .* in `locations` has a setting hayfind doesn't know, `.*`; it can have",
     "the entry for <path> in `locations` has a setting hayfind doesn't know, `<key>`; it can have"),
    ("`index` of the row for .* in `locations` must be", "`index` of the row for <path> in `locations` must be"),
    ("`skip` of the row for .* in `locations` must be", "`skip` of the row for <path> in `locations` must be"),
    ("`skip` of the row for .* in `locations` has .*\\. The range .* in it runs backwards",
     "`skip` of the row for <path> in `locations` has <value>. The range <value> in it runs backwards"),
    ("`exclude\\.patterns` has .*\\. The range .* in it runs backwards",
     "`exclude.patterns` has <value>. The range <value> in it runs backwards"),
    ("`skip` of the row for .* in `locations` has .*\\. It takes names only",
     "`skip` of the row for <path> in `locations` has <value>. It takes names only"),
    ("`exclude\\.patterns` has .*\\. It takes names only", "`exclude.patterns` has <value>. It takes names only")))
REFUSAL_FORMS = {
    "import_failed": _forms(
        ("\\A(.+?) failed to (?:import|load): ([A-Za-z_][\\w.]*: .*)\\Z", ("what", "error")),
        ("\\Aplug-in folder (.+?) can't be listed: (.*)\\Z", ("path", "said"))),
    "bad_spec": _forms(
        ("\\A(.+?)(?: declares both READER and READERS|\\.READERS must be a list or tuple)\\Z", ("module",)),
        ("\\Areader (" + _REPR + ") from (.+?) is in an `after` cycle among: (.*)\\Z", ("name", "origin", "names")),
        ("\\Areader (" + _REPR + ") from (.+?): (.*)\\Z", ("name", "origin", "problems")),
        ("\\A(?:built-in readers|readers)' `after` form a cycle among: (.*)\\Z", ("names",)),
        ("\\A(.+?): not a ReaderSpec \\(([^()]*)\\)\\Z", ("origin", "type"))),
    "unknown_api": _forms(
        ("\\Areader (" + _REPR + ") from (.+?) wants api -?[0-9]+; this core knows \\([0-9, ]*\\)\\Z",
         ("name", "origin"))),
    "collision": _forms(
        ("\\Areader (" + _REPR + ") from (.+?) uses (?:result_field )?(" + _REPR + "), which reader (" + _REPR
         + ") from (.+) already has\\Z", ("name", "origin", "name", "name", "origin")))}
# The deny-lists' errors (denylist.DenyListError's messages, after DENY_HEAD).
DENY_FORMS = _forms(
    ("\\Athe plug-in folder (.+?) can't be listed \\((.*)\\): refusing to run without its deny-list extras\\Z",
     ("path", "said")),
    ("\\Athe plug-in (.+?) can't be read for deny-list extras: (.*)\\Z", ("path", "said")),
    ("\\A(.+?): DENYLIST_EXTRA must be (?:assigned once, as a plain literal|a literal \\(a dict of lists of "
     "strings\\), not code|a dict)\\Z", ("path",)),
    ("\\A(.+?): DENYLIST_EXTRA may add only to [A-Z_, ]+, not (" + _REPR + ")\\Z", ("path", "deny_value")),
    ("\\A(.+?): DENYLIST_EXTRA\\[(" + _REPR + ")\\] must be a list of non-empty strings\\Z", ("path", "deny_value")),
    ("\\A(.+?): DENYLIST_EXTRA\\[(" + _REPR + ")\\] entry (" + _REPR + ") (?:must start with / or ~/ \\(a relative "
     "path names no place\\)|begins with a prefix of macOS's own: write the place's usual path|is matched against one "
     "name, so it can't hold a /)\\Z", ("path", "deny_value", "deny_value")))
# A plug-in notify backend's result after "not sent: " (notify.alert's own forms; anything else is the backend's).
RESULT_FORMS = _forms(
    ("\\Athe (.+?) backend answered (.*)\\Z", ("backend", "text")),
    ("\\A([A-Za-z_][\\w.]*: .*)\\Z", ("error",)))
# The problems notify.find_backend reports, one at a time.
NOTIFY_FORMS = _forms(
    ("\\Ano notify backend called (.+)\\Z", ("backend",)),
    ("\\A((?:import_failed|bad_spec|unknown_api|collision): .*)\\Z", ("refusal",)),
    ("\\Aplugin_paths must be a list of folders, not one [A-Za-z_]\\w*\\Z", ()),
    ("\\A(plugin:.+?): (?:a notify backend needs a lowercase name|NOTIFY_BACKENDS must be a list)\\Z", ("origin",)),
    ("\\A(plugin:.+?): notify backend (\\S+)(?: has no send\\(\\)|: subject_prefix must be a string)\\Z",
     ("origin", "backend")),
    ("\\A(plugin:.+?): notify backend (\\S+) wants api (" + _REPR + "); this core speaks [0-9, ]+\\Z",
     ("origin", "backend", "name")),
    ("\\A(plugin:.+?): refused: (?:(\\S+) is a built-in notify backend|a second notify backend called (.+))\\Z",
     ("origin", "backend", "backend")))


def _module_words():
    """The words of the package's own module names (hayfind.common, hayfind.readers), listed from its folder."""
    try:
        import pkgutil
        import hayfind
        return _tokens(["hayfind"] + [m.name for m in pkgutil.iter_modules(list(hayfind.__path__))])
    except Exception:                                   # noqa: BLE001
        return set()


def _trim(p):
    """The path text `p` without what may end the sentence it stands in: a . : , ! ? or ; at its end, and a closing
    bracket it doesn't open (the ) of "(see /a/b)")."""
    while True:
        q = p.rstrip(".:,!?;")
        for o, c in ("()", "[]", "{}"):
            if q.endswith(c) and q.count(c) > q.count(o):
                q = q[:-1]
        if q == p:
            return p
        p = q


def _opens(p, words):
    """Whether the words `words` a path in free text would take after its text `p` leave a bracket open: one they
    open that neither they nor `p` close (doctor's own "(the state folder's run/, as ...)" after a folder it names);
    Finder's `Name (1).pdf` and a folder's `(...)` are closed."""
    t = p + words
    return any(t.count(o) > t.count(c) and words.count(o) > words.count(c) for o, c in ("()", "[]", "{}"))


def _os_message(n):
    """The OS's own words for errno `n` (os.strerror), or None."""
    try:
        return os.strerror(n)
    except (ValueError, OverflowError):
        return None


_OS_MESSAGES = []


def _os_messages():
    """Every errno's own words (os.strerror), read once."""
    if not _OS_MESSAGES:
        _OS_MESSAGES.append(frozenset(m for m in (_os_message(n) for n in range(1, 256))
                                      if m and not m.startswith("Unknown error")))
    return _OS_MESSAGES[0]


def _words(names, before=None, after=None):
    """A pattern matching any of `names` (longest first), or None when there are none: where no letter or digit goes
    on before or after it (so a `_`, a `-` or a `.` bounds a name, as in <name>_reader.py), or where none of the
    characters in `before` and `after` does."""
    names = sorted({n for n in names if n}, key=lambda n: (-len(n), n))
    if not names:
        return None
    return re.compile("%s(?:%s)%s" % ("(?<![^\\W_])" if before is None else "(?<![%s])" % before,
                                      "|".join(re.escape(n) for n in names),
                                      "(?![^\\W_])" if after is None else "(?![%s])" % after))


def _tokens(texts):
    """The words (runs of letters and digits, as _words bounds a name) of `texts`."""
    out = set()
    for t in texts:
        if isinstance(t, str):
            out.update(re.findall("[^\\W_]+", t))
    return out


def _strings(v):
    """Every string a plist value holds (dict values and list items, nested)."""
    if isinstance(v, str):
        return [v]
    if isinstance(v, dict):
        return [s for x in v.values() for s in _strings(x)]
    if isinstance(v, (list, tuple)):
        return [s for x in v for s in _strings(x)]
    return []


def _object_keys(v):
    """Every key of every object `v` holds, nested."""
    if isinstance(v, dict):
        return [k for k in v if isinstance(k, str)] + [k for x in v.values() for k in _object_keys(x)]
    return [k for x in v for k in _object_keys(x)] if isinstance(v, (list, tuple)) else []


class Sharer(object):
    """doctor's rows cleaned for pasting into a public issue (--share): what the guide's cleaning section had the
    owner replace by hand, replaced here.

    - Paths: the home folder (HOME and the account's, and their real paths) is ~. A path in one of HOME_TREES, or in
      the state folder wherever that is, keeps the parts after it that are made of doctor's own words (own_words,
      TREE_WORDS, the built-in readers' words) and numbers once the owner's names in them are replaced, and is
      <path> from the first part that isn't (a profile or a plug-in file the owner named there: _kept); a folder of
      HOME_PLACES keeps its name; a path in SYSTEM_TREES stays as it is, but what follows the data volume
      (DATA_VOLUME) is cleaned as a path of its own; another account's ~name/ is <path>; any other path is <path>
      (~/<path> in the home folder). A path is found as doctor knows it (the home folder, the state folder and
      hayfind's own files in it, the profile, the roots, the plug-in folders, the tools, the GPU lock folder, the log
      and LaunchAgents folders, the readers' places, every path the jobs' plists hold, and every folder above each of
      these up to a home folder or the root, and every entry of the plug-in folders) or, in free text, as a run from
      a / or a ~ (an apostrophe a word goes on after stays in it, and one that ends a word does when what follows
      goes on with it; brackets, commas, semicolons and a no-break space stay in it, and what ends its sentence, a
      closing bracket it doesn't open among it, stays outside: _trim), a quoted one whole (an apostrophe inside a
      name too, one that ends a word included: _IN_QUOTES); one followed by a space (or two) goes on as far as a path
      that is there on disk does (lstat only), or as far as its last word holding a / that isn't a path of its own,
      and one that isn't there then, beyond what doctor knows of it, takes the words after it up to the end of their
      clause when it would be <path>, or when it is made of doctor's own words, the next word isn't and it doesn't
      end where a name doctor uses whole does (_whole), since a last part with spaces in it can't be told from them
      (_gone_tail). (.../<name>) is (.../folder), a ) in the name included.
    - URLs: <url>, but for the pages doctor's own fixes give (OWN_URLS), whole; a file:// URL's path takes the words
      after it as a path does; a host with no scheme followed by a / is <url> too, a host= value <host>, and so is a
      host anywhere else (quoted, before a port, a word of dotted parts, four numbers), but a name made of doctor's,
      the schema's or the package's own words, or a file's name of two parts (_hosts).
    - What a plug-in says in its own words, or Python's error about it (a file that can't import, a probe that
      raises, a notify backend's answer): <text>, in the forms doctor, the registry and notify print it (row,
      result), so only their own words, the names they number and the paths they clean stay; an error keeps its type
      when Python or its standard library defines it, and an OS error ([Errno N] and the OS's own words for N) its
      words. A built-in notify backend's result keeps its words (the OS's, the mail server's), cleaned; but when
      doctor can read no profile at all (blind), every result is read as a plug-in's.
    - Names: plug-in readers' and notify backends' names (any reader word the package doesn't own) are plugin-1,
      plugin-2, numbered the same in every row and in the alert summary; the profile's log.owner_initiator is
      owner, any other name of the owner's that an old search log's CHECK lists owner-2 on; the profile's own
      launchd.label_prefix is my.prefix; the user id in launchctl's gui/<uid> is $(id -u); every zone doctor
      names (the profile's, the index's, the system's) is its UTC offset now, or <zone>; mail addresses, and the
      smtp backend's server, user and Keychain service, are <address>, <host> and <service>. The profile's own
      notify.subject_prefix, and a plug-in backend's, is <prefix> in an alert subject. In a profile row, a part of a
      key name that isn't a key hayfind knows is <key>, a number or a word of doctor's own too (_keys); in a reader
      row, a permission a plug-in names, not a built-in one, is permission-1, permission-2 (_needs). A name of the
      owner's (a plug-in's, an owner name, a subject prefix, an smtp setting) that is one of doctor's own words (own_words: its
      row ids, the words of the places it keeps, hayfind's state names) names nothing of the owner's, so it stays as
      it is, and `kept` lists it.
    - The folder keys (`locations`, id_roots, exclude: _folder_keys): each path in them is one doctor knows, in any
      letter case, and a pattern or a name, and each part of one between its wildcards, is <value>. What a profile
      row says of a folder list hayfind can't use is cleaned by its form (LOCATION_FORMS).
    - A drive that doesn't answer: every look at the disk has a limit (profile_store.Looks). A folder of the profile's
      on one is known by its text and by where the last index run found that it leads, in any letter case. Where only
      the disk could say how far a path goes on, the whole text is <text> (_unsettled).
    A name of the owner's is replaced wherever no letter or digit goes on before or after it (_words), so beside a
    `_`, a `-` or a `.` too. Each row keeps its level and its id (only the <name> of reader.<name> is cleaned); its
    texts are cleaned. With a profile common can't use (C None), its JSON is read by itself for the same names
    (_gather_raw). Nothing is written: the index, the search log, the profile and the jobs' plists are read as the
    checks read them, and only metadata is read for a path's extent (the plug-in folders are listed)."""

    def __init__(self, env=None, C=None, ids=()):
        self.env = os.environ if env is None else env
        self.C = C
        from hayfind import profile_store
        self.looks = profile_store.Looks()              # every look at a path of the owner's, each with a limit
        self._unsettled = False                         # the disk didn't say how far a path in this text goes on
        self._own_text = True                           # text() is cleaning doctor's own words (its `own`)
        self.uid = os.getuid()
        self.kept = []                                 # plug-in and owner names left as they are (own_words)
        self.own_words = self._own_words(ids)
        home = S.home_dir(self.env)
        homes = []
        for h in (home, S.account_home()):
            for v in (h, os.path.realpath(h)):
                v = self._norm(v)
                if v and v != "/" and v not in homes:
                    homes.append(v)
        self.homes = sorted(homes, key=len, reverse=True)
        self.home = self._norm(home)
        states = []
        for st in [config.state_home(self.env)] + ([str(C.HOME)] if C is not None else []):
            for v in (st, os.path.realpath(st)):
                v = self._norm(v)
                if v and v != "/" and v not in states and not any(h == v or h.startswith(v + "/")
                                                                   for h in self.homes):
                    states.append(v)
        self.states = sorted(states, key=len, reverse=True)
        self.plugins = {}
        self.permissions = {}                          # a plug-in's own permission name -> permission-N
        self.builtin = set(BUILTIN_WORDS)
        self.owners = {}
        self.label = None
        self.subject_prefixes = []
        self.exact = {}                                # an exact text of the owner's -> what replaces it
        self.zones = {}
        self.bare_subjects = False                      # the profile's notify.subject_prefix is empty
        self.plugin_files = []                         # every entry of the plug-in folders: paths doctor knows
        self.modules = []                              # the registry's names of the plug-in modules (_plugin_files)
        self.folder_paths = set()                      # the folder keys' paths, found in any letter case
        self.folder_names = set()                      # their patterns and names, in `exact`, found likewise
        self.led = []                                  # where silent folders lead (_led)
        self.raw_paths = []                            # paths of a profile common can't use, read by itself (_raw)
        self.blind = False                              # common can't use the profile, and it can't be read either
        self._heads = None                              # the reader rows' own texts (_reader_heads)
        self._gather()
        self.tree_words = self.own_words | _tokens(TREE_WORDS + BUILTIN_WORDS + NOTIFY_BUILTINS) | _tokens(self.builtin)
        self.schema_words = _tokens(k.replace("<name>", " ") for k in config.SCHEMA)
        self.module_words = _module_words()
        self._known = self._known_re()
        self._zones = _words(self.zones, "\\w/+-", "\\w/+-")
        self._names = None

    # -- what this Mac's report may name

    @staticmethod
    def _norm(p):
        p = _nfc(str(p))
        return os.path.normpath(p) if p.startswith("/") else p

    def _own_words(self, ids):
        """doctor's own words: its row ids (but reader.<name>'s name) and fixed words, the words of the places it
        keeps (HOME_TREES, HOME_PLACES, SYSTEM_TREES), hayfind's state names, launchd labels and tools, and the
        words it puts in place of the owner's (<path>, plugin-1, my.prefix and the rest)."""
        texts = list(HOME_TREES + HOME_PLACES + SYSTEM_TREES + STATE_WORDS + CHECK_WORDS + labels.KINDS)
        texts += [SHARE_PATH, SHARE_FOLDER, SHARE_PLUGIN % 1, SHARE_OWNER, SHARE_OTHER_OWNER % 2, SHARE_LABEL,
                  SHARE_UID, SHARE_SUBJECT, SHARE_ZONE, SHARE_ADDRESS, SHARE_HOST, SHARE_SERVICE, SHARE_URL,
                  SHARE_VALUE, SHARE_KEY, SHARE_PERMISSION % 1, SHARE_TEXT]
        texts += [labels.DEFAULT_PREFIX] + [name for name, _, _, _ in TOOLS]
        texts += [i for i in ids if isinstance(i, str) and not i.startswith("reader.")]
        C = self.C
        if C is not None:
            home = str(C.HOME)
            for p in vars(C.P).values():
                p = str(p)
                if p.startswith(home + "/"):
                    texts.append(p[len(home) + 1:])
        return _tokens(texts)

    def own(self, name):
        """Whether `name` is one of doctor's own words, or made of nothing else (state_run): then it is kept (listed
        in `kept`), never replaced."""
        parts = _tokens([name])
        if name in self.own_words or (parts and parts <= self.own_words):
            if name not in self.kept:
                self.kept.append(name)
            return True
        return False

    def plugin(self, name):
        """plugin-N for a plug-in's name, numbered in first use; a name that is one of doctor's own words stays."""
        if self.own(name):
            return name
        if name not in self.plugins:
            self.plugins[name] = SHARE_PLUGIN % (len(self.plugins) + 1)
            self._names = None
        return self.plugins[name]

    def permission(self, name):
        """permission-N for a permission name a plug-in reader gives, numbered in first use; a built-in one, or one
        made of doctor's own words (own()), stays."""
        if name in BUILTIN_PERMISSIONS or self.own(name):
            return name
        if name not in self.permissions:
            self.permissions[name] = SHARE_PERMISSION % (len(self.permissions) + 1)
        return self.permissions[name]

    def _gather(self):
        C = self.C
        if C is None:
            raw = self._raw()
            if raw is None:
                self.blind = True
            else:
                self._gather_raw(raw)
            return
        self._folder_keys(C.PROFILE.given)
        self._plugin_folders(C.SETTINGS.get("plugin_paths") or ())
        try:
            from hayfind import sources
            reg = sources.registry()
            names = list(reg.names())
            for n in names:
                spec = reg.get(n)
                if str(reg.origin(n)).startswith("builtin:"):
                    self.builtin.add(n)
                    self.builtin.update(getattr(spec, "aliases", ()) or ())
            for n in names:
                if n not in self.builtin:
                    self._reader(n, getattr(reg.get(n), "aliases", ()) or (), reg.origin(n))
            for e in getattr(reg, "refused", ()):
                for n, origin in ((getattr(e, "reader", None), getattr(e, "origin", None)),
                                  (getattr(e, "other", None), getattr(e, "other_origin", None))):
                    if isinstance(n, str) and n and not str(origin or "").startswith("builtin:") \
                            and n not in self.builtin:
                        self.plugin(n)
                    self._entry_point(origin)
        except Exception:                               # noqa: BLE001  (readers that can't load: the row says so)
            pass
        for key in ("sources", "readers"):
            v = C.PROFILE.get(key) if hasattr(C.PROFILE, "get") else None
            for n in sorted(v) if isinstance(v, dict) else ():
                if isinstance(n, str) and n not in self.builtin:
                    self.plugin(n)
        backend = C.SETTINGS.get("notify.backend")
        if isinstance(backend, str) and backend and backend not in NOTIFY_BUILTINS:
            self.plugin(backend)
        try:
            from hayfind import searchlog
            own = searchlog.OWNER_INITIATOR
            if own != searchlog.DEFAULT_OWNER_INITIATOR and own not in self.builtin and not self.own(own):
                self.owners[own] = SHARE_OWNER
            reserved = (searchlog.DEFAULT_OWNER_INITIATOR,) + tuple(searchlog.RESERVED_INITIATORS)
            for n in self._log_initiators(str(C.P.log_db), searchlog):
                if n not in reserved and n not in self.owners and n not in self.builtin and not self.own(n):
                    self.owners[n] = SHARE_OTHER_OWNER % (len([v for v in self.owners.values()
                                                                if v != SHARE_OWNER]) + 2)
        except Exception:                               # noqa: BLE001
            pass
        prefix = C.SETTINGS.get("launchd.label_prefix")
        if isinstance(prefix, str) and prefix and prefix != labels.DEFAULT_PREFIX:
            self.label = prefix
        own = C.SETTINGS.get("notify.subject_prefix")
        if isinstance(own, str) and own.strip():
            self.subject_prefixes.append(own)
        elif isinstance(own, str):
            self.bare_subjects = True
        if isinstance(backend, str) and backend not in NOTIFY_BUILTINS:
            try:
                from hayfind import notify
                found, _ = notify.find_backend(backend, list(C.SETTINGS.get("plugin_paths") or ()))
                theirs = getattr(found, "subject_prefix", None)
                if isinstance(theirs, str) and theirs.strip() and theirs not in self.subject_prefixes:
                    self.subject_prefixes.append(theirs)
            except Exception:                           # noqa: BLE001
                pass
        self._smtp(C.PROFILE.get("notify.smtp", None) if hasattr(C.PROFILE, "get") else None)  # not in SETTINGS
        zones = [C.PROFILE.get("timezone") if hasattr(C.PROFILE, "get") else None, getattr(C, "ZONE_NAME", None)]
        try:
            zones.append(config.system_zone(self.env))
        except Exception:                               # noqa: BLE001
            pass
        if os.path.isfile(str(C.P.index_db)):
            zones.append(_with_index(str(C.P.index_db), index_zone)[0])
        for z in zones:
            if isinstance(z, str) and z:
                off = _offset(z)
                self.zones[z] = SHARE_ZONE if off is None else "UTC" + _fmt(off)

    def _reader(self, name, aliases, origin):
        """A plug-in reader's name numbered, each of its aliases under the same number (one made of doctor's own
        words, or the reader's when its name is, under its own), and an entry point's names."""
        num = self.plugin(name)
        for a in aliases:
            if isinstance(a, str) and a and a not in self.builtin and not self.own(a):
                if num == name:
                    self.plugin(a)
                elif a not in self.plugins:
                    self.plugins[a] = num
                    self._names = None
        self._entry_point(origin)

    def _entry_point(self, origin):
        """An entry point's origin (entry_point:<distribution>:<name>): both names are the owner's when they aren't
        the package's own words, so both are numbered."""
        origin = str(origin or "")
        if origin.startswith("entry_point:"):
            for n in origin[len("entry_point:"):].split(":", 1):
                if n and n != "?" and n not in self.builtin:
                    self.plugin(n)

    def _plugin_folders(self, paths):
        """Every entry of each plug-in folder (as the registry and the deny-lists read them: the real path, NFC), each
        a path doctor knows, so a file name with spaces, brackets or commas is found whole; and the registry's name for
        each module (hayfind_plugin_<8 hex>_<stem>), which is <path>. Listing only."""
        for raw in list(paths)[:100]:
            try:
                folder = os.path.realpath(os.path.expanduser(_nfc(str(raw))))
                entries = sorted(os.listdir(folder))[:1000]
            except (OSError, TypeError, ValueError):
                continue
            sha = hashlib.sha256(folder.encode("utf-8")).hexdigest()[:8]
            for n in entries:
                self.plugin_files.append(os.path.join(folder, n))
                if n.endswith(".py"):
                    self.modules.append("hayfind_plugin_%s_%s" % (sha, n[:-3]))

    def _raw(self):
        """The profile as JSON, read by itself (common couldn't use it): its keys as written, or None when it can't
        be read or isn't a JSON object. Its path is one doctor knows either way."""
        name = self.env.get(config.ENV_PROFILE)
        path = config.expand(name if isinstance(name, str) and name.strip() else config.DEFAULT_PATH, self.env)
        self.raw_paths.append(path)
        try:
            with open(path, "rb") as f:
                data = json.loads(f.read(8 << 20).decode("utf-8-sig"))
        except Exception:                               # noqa: BLE001  (not there, not JSON, too deep: none known)
            return None
        return data if isinstance(data, dict) else None

    @staticmethod
    def _dig(data, dotted):
        """`dotted`'s value in the profile's JSON as written: nested objects (notify.backend is notify's backend), or
        the dotted key itself, which config warns about but which may still hold a name of the owner's."""
        if dotted in data:
            return data[dotted]
        v = data
        for part in dotted.split("."):
            if not isinstance(v, dict) or part not in v:
                return None
            v = v[part]
        return v

    def _gather_raw(self, raw):
        """What a profile common can't use still says, read from its JSON: the plug-in and reader names its sources,
        readers and notify.backend give, its plug-in folders' files, its roots, tools and lock folder, its folder
        keys (_folder_keys), the owner and label names, the subject prefix, the smtp settings and the zone; so the
        rows before it and the alert summary are cleaned as with a usable one."""
        dig = self._dig
        paths = dig(raw, "plugin_paths")
        paths = [p for p in paths if isinstance(p, str)] if isinstance(paths, list) else []
        self._plugin_folders(paths)
        self.raw_paths += paths
        for key in ("roots",):
            v = dig(raw, key)
            self.raw_paths += [p for p in v if isinstance(p, str)] if isinstance(v, list) else []
        for key in ("gpu.lock_dir",) + tuple("tools." + name for name, _, _, _ in TOOLS):
            v = dig(raw, key)
            if isinstance(v, str):
                self.raw_paths.append(v)
        self._folder_keys(lambda key: dig(raw, key))
        for key in ("sources", "readers"):
            v = dig(raw, key)
            for n in sorted(k for k in v if isinstance(k, str)) if isinstance(v, dict) else ():
                if n and n not in self.builtin:
                    self.plugin(n)
        backend = dig(raw, "notify.backend")
        if isinstance(backend, str) and backend and backend not in NOTIFY_BUILTINS:
            self.plugin(backend)
        own = dig(raw, "log.owner_initiator")
        if isinstance(own, str) and own and own not in LOG_INITIATORS and own not in self.builtin \
                and not self.own(own):
            self.owners[own] = SHARE_OWNER
        prefix = dig(raw, "launchd.label_prefix")
        if isinstance(prefix, str) and prefix and prefix != labels.DEFAULT_PREFIX:
            self.label = prefix
        sub = dig(raw, "notify.subject_prefix")
        if isinstance(sub, str) and sub.strip():
            self.subject_prefixes.append(sub)
        elif isinstance(sub, str):
            self.bare_subjects = True
        self._smtp(dig(raw, "notify.smtp"))
        zone = dig(raw, "timezone")
        if isinstance(zone, str) and zone:
            off = _offset(zone)
            self.zones[zone] = SHARE_ZONE if off is None else "UTC" + _fmt(off)

    def _folder_keys(self, get):
        """The folders, patterns and names the profile's folder keys hold: every string and every key at any depth,
        whatever type the value has (a list or an object where a path belongs), so nothing in them goes unread. One
        that starts with / or ~ is a path; any other is <value> wherever it appears, and so is each part of a pattern
        between its wildcards. Both are found in any letter case. hayfind's own words stay (*.log). An older profile
        has no such list: its roots are gathered with the rest, and its report stays as it was."""
        from hayfind import locations, order
        for v in _strings([get("order.first")]):         # in a profile of any age; a word that is none is <value>
            if v.startswith(("/", "~")):
                self.raw_paths.append(_nfc(v))
                self.folder_paths.add(_nfc(v))
            elif v not in order.WORDS and _has_letter(v) and not self._is_own(v):
                self.exact.setdefault(_nfc(v), SHARE_VALUE)
        if get("locations") is None and get("contract_version") in (None, 1):
            return
        values = [get(key) for key in ("locations", "id_roots", "exclude.patterns", "exclude.paths",
                                       "exclude.dir_names", "exclude.marker_file")]
        usual = set(locations.DEFAULT_FOLDER_NAMES) | set(locations.ROW_KEYS)
        for v in _strings(values) + _object_keys(values):
            v = _nfc(v)
            if v.startswith(("/", "~")):
                self.raw_paths.append(v)
                self.folder_paths.add(v)
                continue
            for part in [v] + _WILD_RE.split(v):
                part = part.strip()
                if _has_letter(part) and (len(part) > 2 or not part.isascii()) and not self._is_own(part) \
                        and part not in usual:
                    self.exact.setdefault(part, SHARE_VALUE)
                    self.folder_names.add(part)

    def _smtp(self, smtp):
        """The smtp backend's settings, each <host>, <address> or <service> wherever it appears."""
        if isinstance(smtp, dict):
            for key, word in (("host", SHARE_HOST), ("from", SHARE_ADDRESS), ("user", SHARE_ADDRESS),
                              ("keychain_service", SHARE_SERVICE), ("to", SHARE_ADDRESS)):
                v = smtp.get(key)
                for x in (v if isinstance(v, list) else [v]):
                    if isinstance(x, str) and len(x.strip()) >= 3 and _has_letter(x):
                        self.exact[x] = word

    @staticmethod
    def _log_initiators(log_db, searchlog):
        """The initiators an old search log's CHECK lists (none for a log without one), read as check_log reads."""
        if not os.path.isfile(log_db):
            return ()
        db = sqlite3.connect(Path(os.path.abspath(log_db)).as_uri() + "?immutable=1", uri=True)
        try:
            return tuple(searchlog.log_initiators(db) or ())
        finally:
            db.close()

    def _known_paths(self):
        out = list(self.homes) + list(self.states)
        for h in self.homes:
            out += [h + "/" + rel for rel in HOME_TREES + HOME_PLACES]
        C = self.C
        extra = [config.log_dir(self.env), S.agents_dir(self.env)]
        try:
            extra.append(S.hub_cache(self.env))
        except Exception:                               # noqa: BLE001
            pass
        if C is not None:
            extra += [getattr(C.PROFILE, "source", None), str(C.FIRST_ROOT), str(C.GPU_DIR)]
            extra += [str(p) for p in C.ROOT_PATHS]
            extra += [str(p) for p in C.SETTINGS.get("plugin_paths") or ()]
            extra += [C.tool(name) for name, _, _, _ in TOOLS]
            extra.append(C.SETTINGS.get("pages.helper_python"))      # the helper_python row's, there or not
            for attr in ("PROJECTS", "NOTES_DB", "REM_DIR"):
                if getattr(C, attr, None) is not None:
                    extra.append(str(getattr(C, attr)))
            for ns in (getattr(C, "P", None), getattr(C, "GPU", None)):     # hayfind's own files, each found whole
                extra += [str(v) for v in (vars(ns).values() if ns is not None else ()) if isinstance(v, (str, Path))]
        extra += self.plugin_files + self.raw_paths + self._silent()
        jobs = self._job_paths()
        extra += jobs
        literal = {p for p in jobs if p.startswith("~/")}          # a ~ launchd never expanded, printed as it is
        for p in extra:
            if isinstance(p, str) and p:
                p = config.expand(p, self.env) if p.startswith("~") else p
                out += [p, self._real(p)]
        out += self._led()
        out = {self._norm(p) for p in out if isinstance(p, str) and p.startswith("/") and p != "/"}
        for p in list(out):
            out.update(self._ancestors(p))
        return sorted(out | literal, key=lambda p: (-len(p), p))

    def _silent(self):
        """The folders the profile lists, leaves out or names documents by whose drive doesn't answer."""
        try:
            return [p for p, there in self.looks.folders(self.C.rules(disk=False).s).items() if there is None]
        except Exception:                               # noqa: BLE001 (no profile, or one the rules can't use)
            return []

    def _real(self, p):
        """Where the path `p` leads, or `p` when its drive doesn't answer."""
        return self.looks.ask(p, lambda: os.path.realpath(p), p)

    def _led(self):
        """Where the last index run found that the profile's silent folders lead."""
        if not self.looks.silent or self.C is None:
            return []
        from hayfind import file_links
        try:
            led = _with_index(str(self.C.P.index_db), lambda db: file_links.leads(db) if db is not None else {})[0]
        except Exception:                               # noqa: BLE001 (the index's own checks say so)
            return []
        self.led = [to for p, to in led.items() if to and self.looks.far(p)]
        return self.led

    def _job_paths(self):
        """Every path the three jobs' plists hold, as check_jobs reads them (the strings that start with / or ~/:
        ProgramArguments, the server's program, StandardOutPath, StandardErrorPath, SockPathName, HAYFIND_HOME,
        HAYFIND_PROFILE, HF_HOME, HF_HUB_CACHE, any other): the checks print them, a script or interpreter that is
        gone among them. Read only."""
        prefix = self.C.SETTINGS.get("launchd.label_prefix") if self.C is not None else None
        out = []
        for kind in labels.KINDS:
            try:
                path = os.path.join(S.agents_dir(self.env), labels.label(kind, prefix) + ".plist")
                if not os.path.isfile(path):
                    continue
                with open(path, "rb") as f:
                    d = plistlib.load(f)
            except Exception:                           # noqa: BLE001  (a plist that can't be read: its row says so)
                continue
            out += _strings(d)
            args = d.get("ProgramArguments") if isinstance(d, dict) else None
            if isinstance(args, list):
                out.append(S.server_program(args))
        return [p for p in out if isinstance(p, str) and (p.startswith("/") or p.startswith("~/"))]

    def _ancestors(self, p):
        """The folders above the path `p`, up to (not counting) a home folder, a system tree or the root: a check
        may name one (a missing lock folder's parent, say) where `p` isn't."""
        out = []
        q = os.path.dirname(p)
        while q and q != "/" and q not in self.homes and not any(q == t or q.startswith(t + "/") for t in SYSTEM_TREES):
            out.append(q)
            q = os.path.dirname(q)
        return out

    def _known_re(self):
        paths = self._known_paths()
        if not paths:
            return None
        named = set()                                   # the folder keys' paths, and how else a check may write one
        for p in self.folder_paths.union(self.led, (p for p in paths if self.looks.far(p))):
            p = config.expand(p, self.env)
            for v in {self._norm(v) for v in (p, self._real(p)) if v.startswith("/") and p.startswith("/")}:
                named.update([v, DATA_VOLUME + v] + ["~" + v[len(h):] for h in self.homes if v.startswith(h + "/")])
        named.discard("/")
        return re.compile("(?<![\\w.~/-])(?:%s)(?=/|[^\\w.-]|\\.(?:\\s|$)|$)" % "|".join(
            ("(?i:%s)" if p in named else "%s") % re.escape(p)
            for p in sorted(named.union(paths), key=lambda p: (-len(p), p))))

    def _names_re(self):
        if self._names is None:
            words = dict(self.owners)
            words.update(self.plugins)
            if self.label:
                words[self.label] = SHARE_LABEL
            self._names = (words, _words(words))
        return self._names

    # -- one path, one text, one row

    def _abs(self, p):
        if p == "~" or p.startswith("~/"):
            return self.home + p[1:]
        return p

    def path(self, p):
        """`p` cleaned (see the class doc); a / that ends it stays."""
        slash = len(p) > 1 and p.endswith("/")
        out = self._path(self._norm(self._abs(p)))
        return out + "/" if slash and not out.endswith("/") else out

    def _path(self, p):
        if p.startswith("~"):                   # another account's ~name/ (this one's ~ and ~/ are expanded: _abs)
            return SHARE_PATH
        if not p.startswith("/") or p == "/":
            return self.names(p)
        if p.startswith(DATA_VOLUME + "/"):     # a path's other spelling: the rest cleaned as a path of its own
            rest = self._path(p[len(DATA_VOLUME):])
            return rest if rest.startswith("~") else DATA_VOLUME + ("" if rest.startswith("/") else "/") + rest
        for h in self.homes:
            if p == h:
                return "~"
            if p.startswith(h + "/"):
                return self._in_home(p[len(h) + 1:])
        for st in self.states:
            if p == st:
                return SHARE_PATH
            if p.startswith(st + "/"):
                return SHARE_PATH + "/" + self._kept(p[len(st) + 1:])
        for t in PACKAGE_TREES:
            if p.startswith(t + "/"):
                return t + "/" + self._kept(p[len(t) + 1:])
        for t in SYSTEM_TREES:
            if p == t or p.startswith(t + "/"):
                return self.names(p)
        return SHARE_PATH

    def _in_home(self, rest):
        for t in HOME_TREES:
            if rest == t:
                return "~/" + t
            if rest.startswith(t + "/"):
                return "~/" + t + "/" + self._kept(rest[len(t) + 1:])
        if rest in HOME_PLACES:
            return "~/" + rest
        for st in self.states_in_home():
            if rest == st:
                return "~/" + SHARE_PATH
            if rest.startswith(st + "/"):
                return "~/" + SHARE_PATH + "/" + self._kept(rest[len(st) + 1:])
        return "~/" + SHARE_PATH

    def _kept(self, rest):
        """The rest of a path in a place whose names are hayfind's own (one of HOME_TREES, the state folder), part by
        part with the owner's names replaced (names()): a part stays while it is made of doctor's own words
        (tree_words: own_words, TREE_WORDS, the built-in readers' words) and numbers, and the first one that isn't
        is <path>, with nothing after it. So a file name the owner chose there (a profile's, a plug-in's) shows only
        what doctor names itself."""
        out = []
        for part in rest.split("/"):
            part = self.names(part)
            if not all(t.isdigit() or t in self.tree_words for t in _tokens([part])):
                out.append(SHARE_PATH)
                break
            out.append(part)
        return "/".join(out)

    def states_in_home(self):
        """The state folder's places under the home folder (its path after ~/), longest first."""
        out = []
        for st in [config.state_home(self.env)] + ([str(self.C.HOME)] if self.C is not None else []):
            for v in (self._norm(st), self._norm(os.path.realpath(st))):
                for h in self.homes:
                    if v.startswith(h + "/") and v[len(h) + 1:] not in out:
                        out.append(v[len(h) + 1:])
        return sorted(out, key=len, reverse=True)

    def names(self, s):
        """`s` with the owner's names replaced (no paths are looked for)."""
        if not s:
            return s
        for p in sorted(self.subject_prefixes, key=len, reverse=True):
            if len(p.strip()) >= 3 and _has_letter(p) and not self.own(p.strip()):
                s = s.replace(p.strip(), SHARE_SUBJECT)
        s = _ADDRESS_RE.sub(SHARE_ADDRESS, s)
        for v in sorted(self.exact, key=len, reverse=True):
            if self.own(v):
                continue
            s = re.sub("(?<![^\\W_])%s(?![^\\W_])" % re.escape(v), self.exact[v].replace("\\", "\\\\"), s,
                       flags=re.I if v in self.folder_names else 0)
        for m in sorted(set(self.modules), key=len, reverse=True):    # a plug-in module as the registry names it,
            s = s.replace(m, SHARE_PATH)                               # its file's stem spaces and all
        s = _PLUGIN_MODULE_WORD_RE.sub(SHARE_PATH, s)
        s = re.sub("(?<![\\w/])gui/%d(?![0-9])" % self.uid, "gui/" + SHARE_UID.replace("\\", "\\\\"), s)
        if self._zones is not None:
            s = self._zones.sub(lambda m: self.zones[m.group(0)], s)
            s = _SAME_OFFSET_RE.sub(r"\1", s)
        words, wre = self._names_re()
        if wre is not None:
            s = wre.sub(lambda m: words[m.group(0)], s)
        return s

    def text(self, s, own=True):
        """A message or a fix cleaned: the names an OS error in it gives (_os_errors), its paths (path()), URLs, hosts
        and the owner's names (names()). own: the text is doctor's (a row, a fix, a subject), whose paths are ones
        doctor knows and whose words after a folder it names are its own; own=False (a built-in backend's result,
        written by the OS or a server): a double quote, a < or > or a ` doesn't end a path, and a path that isn't a
        file there on disk takes the words after it up to the end of their sentence (_gone_tail). <text> when a drive
        that doesn't answer leaves it open where a path in it ends."""
        if not isinstance(s, str) or not s:
            return s
        saved = self._own_text, self._unsettled
        self._own_text, self._unsettled = own, False
        try:
            out = self._text(_nfc(s))
            return SHARE_TEXT if self._unsettled else out
        finally:
            self._own_text, self._unsettled = saved

    def _text(self, s):
        found, held = [], []

        def find(m):
            found.append(m.group(0))
            return "%s%d%s" % (_FOUND[0], len(found) - 1, _FOUND[1])

        def hold(clean):
            held.append(clean)
            return "%s%d%s" % (_HELD[0], len(held) - 1, _HELD[1])

        def real(t):
            return _FOUND_RE.sub(lambda m: found[int(m.group(1))], t)

        if self._own_text:
            s = _COMMAND_RE.sub(lambda m: hold(m.group(0)), s)
        s = _LEFT_OUT_RE.sub("(.../%s)" % SHARE_FOLDER, s)
        s = _LEFT_OUT_ANY_RE.sub("(.../%s)" % SHARE_FOLDER, s)
        s = self._os_errors(s, hold)
        s = _HOST_KEY_RE.sub(lambda m: hold(m.group(1) + (m.group(2) or "") + SHARE_HOST + (m.group(2) or "")), s)
        s = self._urls(s, hold)
        if self._known is not None:
            s = self._known.sub(find, s)
        s = _QUOTED_RE.sub(lambda m: m.group(1) + hold(self.path(self._ends(m.group(2), real(m.group(2)))))
                           + m.group(1), s)
        out, pos = [], 0
        token_re = _TOKEN_RE if self._own_text else _ANY_TOKEN_RE
        while True:
            m = token_re.search(s, pos)
            if m is None:
                out.append(s[pos:])
                break
            out.append(s[pos:m.start()])
            p, end = real(m.group(0)), m.end()
            tail = self._extend(m.group(0), p, s, end)
            p, end = p + tail, end + len(tail)
            while s.startswith("'", end) and re.search("\\w\\Z", p):     # an apostrophe that ends a word (Smiths'
                tail = self._extend(None, p + "'", s, end + 1)          # Files): in the path when what follows
                if not tail and not self._there(p + "'"):              # it goes on with it, or it is there
                    break
                p, end = p + "'" + tail, end + 1 + len(tail)
            core = self._ends(m.group(0), _trim(p))
            out.append(hold(self.path(core)) + p[len(core):])
            pos = end
        s = _HOST_PATH_RE.sub(lambda m: self._url(m.group(0), hold), "".join(out))
        s = self._hosts(self.names(s))
        return _HELD_RE.sub(lambda m: held[int(m.group(1))], s)

    def _urls(self, s, hold):
        """`s` with each URL <url> (_url); a file:// URL's path takes the words after it as a path in free text does
        (_extend), since a space in it may not be percent-encoded."""
        out, pos = [], 0
        while True:
            m = _URL_RE.search(s, pos)
            if m is None:
                out.append(s[pos:])
                return "".join(out)
            out.append(s[pos:m.start()])
            u, end = m.group(0), m.end()
            i = u.find("/", 7)
            if u[:7].lower() == "file://" and i >= 0:
                tail = self._extend(None, u[i:], s, end)
                u, end = u + tail, end + len(tail)
            out.append(self._url(u, hold))
            pos = end

    def _hosts(self, s):
        """`s` with each host outside a URL <host> (_BARE_HOST_RE, _IPV4_RE), its port kept; but a name made only of
        doctor's own words, the schema's and the package's module names (my.prefix.index, gpu.lock, tools.gitleaks,
        hayfind.common), or a file's name of two parts (deploy.sh, index.db). In a text that isn't doctor's own (a
        built-in backend's result, text(own=False)), where a host it doesn't know can appear, a name of two parts
        whose extension is also a top-level domain (DOMAIN_EXTENSIONS: x.app, x.sh, x.zip) is a host unless it is made
        of doctor's own words; doctor's own texts name no host but the ones it knows (the smtp server: exact)."""
        def host(m):
            name, port = m.group(1), m.group(2) or ""
            if all(t.isdigit() or t in self.tree_words or t in self.schema_words or t in self.module_words
                   for t in _tokens([name])):
                return m.group(0)
            ext = name.rsplit(".", 1)[1].lower()
            if name.count(".") == 1 and not port and ext in FILE_EXTENSIONS and (self._own_text
                                                                             or ext not in DOMAIN_EXTENSIONS):
                return m.group(0)
            return SHARE_HOST + port
        s = _BARE_HOST_RE.sub(host, s)
        return _IPV4_RE.sub(lambda m: SHARE_HOST + (m.group(1) or ""), s)

    def _extend(self, token, p, s, at):
        """What the path `p` (its text `token` as the known pass left it; None: not one the known pass found) takes
        of the words that follow it in `s` from `at` (one space or more first, else nothing): as far as a path that
        is there on disk goes (lstat only), or as far as its last word holding a / that isn't a path of its own (no
        / or ~ first) and leaves no bracket open (_opens: doctor's own words in brackets after a folder it names), and
        then what _gone_tail adds. The words taken, with the spaces before each ("" for none)."""
        own = self._own_text
        more = (_CHUNKS_RE if own else _ANY_CHUNKS_RE).match(s, at)
        if not more:
            return ""
        parts = (_CHUNK_RE if own else _ANY_CHUNK_RE).findall(more.group(0))

        def joined(k):
            return "".join(sp + w for sp, w in parts[:k])
        best = 0
        for k in range(1, min(len(parts), MAX_EXTEND) + 1):
            if self._there(_trim(p + joined(k))):
                best = k
        for k, (_, w) in enumerate(parts[:MAX_EXTEND], 1):
            if w.startswith(("/", "~")):
                break
            if "/" in w and not _opens(p, joined(k)):
                best = max(best, k)
        return joined(self._gone_tail(token, p, parts, best))

    def _there(self, p):
        """Whether the path `p` (~ and ~/ this account's) is there on disk, by lstat; never for a relative path or
        another account's ~name/. None when its drive doesn't answer, and then the text it is in is left out
        (text())."""
        q = self._abs(p)
        if not q.startswith("/"):
            return False
        # The folder it's in is what may not answer, so that no other name in there is waited for.
        got = None if self.looks.far(q) else self.looks.ask(os.path.dirname(q), lambda: os.path.lexists(q))
        self._unsettled = self._unsettled or got is None
        return got

    def _is_folder(self, p):
        q = self._abs(p)
        got = self.looks.ask(q, lambda: os.path.isdir(q))
        self._unsettled = self._unsettled or got is None
        return got

    def _ends(self, token, p):
        """`p`, a path in free text whose text the known pass left as `token`. On a drive that doesn't answer nobody can
        say that it ends there, unless doctor knows it whole."""
        if self.looks.silent and not _FOUND_RE.fullmatch(_trim(token)):
            self._there(p)
        return p

    def _whole(self, p):
        """Whether the path `p` ends where a name doctor uses whole ends: a home folder, one of HOME_PLACES or
        HOME_TREES (all of it after the home folder), a name of hayfind's own state (STATE_WORDS), a tool's name,
        or a file name with an extension."""
        q = self._norm(self._abs(p))
        last = q.rsplit("/", 1)[-1]
        if last in WHOLE_NAMES or re.search("\\A[^.].*\\.[^\\W_]+\\Z", last):
            return True
        return any(q == h or (q.startswith(h + "/") and q[len(h) + 1:] in HOME_PLACES + HOME_TREES)
                   for h in self.homes)

    def _own_only(self, w):
        """Whether the word `w` is made of doctor's own words (tree_words) and numbers only."""
        parts = _tokens([w])
        return bool(parts) and all(t.isdigit() or t in self.tree_words for t in parts)

    def _gone_tail(self, token, p, parts, best):
        """How many of `parts` (the words after the path `p` in free text, each with the spaces before it, `best` of
        them taken so far) the path takes: when what is taken isn't there on disk, a last part with spaces in it
        can't be told from the words after it, so it takes them up to the end of their clause (a word ending in one
        of _CLAUSE_END, the end of the run, or before a word starting another path or holding no letter or digit).
        That is so when its cleaned form is <path> (or ends in one), and also when it is made of doctor's own words
        (~/.hayfind/plugins/notes) while the next word isn't. Not when the known pass found the path whole (`token`
        is its mark alone, but for what _trim leaves outside: doctor knows where it ends), nor when it already ends
        at a clause end; and one made of doctor's own words takes none when it ends where a name doctor uses whole
        ends (_whole: doctor's own texts name those followed by words, as in "Conversations in ~/.claude and
        folders ...")."""
        words = [w for _, w in parts]
        ends = tuple(_CLAUSE_END if self._own_text else _ANY_CLAUSE_END)
        taken = p + "".join(sp + w for sp, w in parts[:best])
        known = self._own_text and not best and token is not None and _FOUND_RE.fullmatch(_trim(token))
        if known or taken.endswith(ends) or best == len(words):
            return best
        core = _trim(taken)
        if not self._own_text:                          # nothing after it is doctor's: only a file there ends it
            if self._there(core) and not self._is_folder(core):
                return best
        elif self._there(core) or (not self.path(core).endswith(SHARE_PATH)
                                   and (self._own_only(words[best]) or self._whole(core))):
            return best
        for w in words[best:]:
            if w.startswith(("/", "~")) or not re.search("[^\\W_]", w):
                break
            best += 1
            if w.endswith(ends):
                break
        return best

    @staticmethod
    def _url(u, hold):
        """A URL in free text: <url>, or the URL as it is when it is one of OWN_URLS' pages; what may end a sentence
        after it (_URL_TAIL) stays outside. Held (`hold`), so nothing later reads into it."""
        core = u.rstrip(_URL_TAIL)
        if any(own.fullmatch(core) for own in OWN_URLS):
            return hold(core) + u[len(core):]
        return hold(SHARE_URL) + u[len(core):]

    def row(self, r):
        """One row cleaned: its level and id as they are (doctor's own), but the <name> of a reader.<name>. The rows
        that print a plug-in's own words or Python's error about one are cleaned by their form, doctor's own words
        kept and the rest <text> (_reader_text, _readers_text, _deny_text); the others by text()."""
        cid, msg = r["id"], r["message"]
        if cid.startswith("reader."):
            cid = "reader." + self.names(cid[len("reader."):])
            msg = self._reader_text(self._needs(msg))
        elif cid == "readers":
            msg = self._readers_text(msg)
        elif cid == "folders":
            if isinstance(msg, _FolderList):
                msg = msg.words(msg.folders, self._folder)
            else:
                msg = self._by_form(msg, FOLDER_FORMS)
        elif cid == "search":                           # doctor's fixed texts, none of which holds a word of the index
            msg = msg if msg in SEARCH_TEXTS else SHARE_TEXT
        elif cid == "deny_lists" and isinstance(msg, str) and msg.startswith(DENY_HEAD):
            msg = DENY_HEAD + self._deny_text(msg[len(DENY_HEAD):])
        else:
            msg = self.text(self._keys(self._folder_text(msg)) if cid == "profile" else msg)
        out = {"level": r["level"], "id": cid, "message": msg}
        if cid in VALUE_ROWS:
            out["message"] = self._values(out["message"])
        if r.get("hint"):
            out["hint"] = self.text(r["hint"])
        return out

    # -- the texts a plug-in, or Python's error about one, puts in a row or an alert's result

    def _is_own(self, n):
        """Whether the name `n` is one of doctor's own words or made of them (as own(), but listing nothing)."""
        parts = _tokens([n])
        return n in self.own_words or bool(parts) and parts <= self.own_words

    def _name_of(self, v):
        """What a name stands as in a cleaned text: its number (a plug-in's, an owner's), itself (a built-in reader's
        or one of doctor's own words), or None (a value of the owner's no setting names)."""
        if v in self.plugins:
            return self.plugins[v]
        if v in self.owners:
            return self.owners[v]
        if v in self.builtin or self._is_own(v):
            return v
        return None

    def _name(self, v):
        got = self._name_of(v) if v != "?" else v
        return SHARE_VALUE if got is None else got

    def _repr_name(self, r):
        """A name or a value as %r printed it in a registry's message: a name doctor knows as it stands (_name_of),
        in its quotes; any other <value>; a number, None, True or False as it is."""
        if len(r) >= 2 and r[0] in "'\"" and r[-1] == r[0]:
            v = r[1:-1]
            got = None if "\\" in v else self._name_of(v)
            return r[0] + (SHARE_VALUE if got is None else got) + r[0]
        if re.fullmatch("-?[0-9]+|None|True|False", r):
            return r
        return self._name(r)

    def _names_list(self, s):
        return ", ".join(self._name(n) for n in s.split(", "))

    def _backend(self, n):
        """A notify backend's name: a built-in one as it is, any other numbered as a plug-in's."""
        if not isinstance(n, str) or not n or n in NOTIFY_BUILTINS:
            return n
        return self.plugin(n)

    def _path_part(self, p):
        """A text known to be one path, whole: path(), or <path> when it isn't absolute."""
        return self.path(p) if p.startswith(("/", "~")) else SHARE_PATH

    def _folder(self, p):
        """A folder of the person's folder list, whole: <path> outside the home folder, a place of the system's or a
        package manager's too, where path() would keep its names; in it ~/<path>, but for the home folder itself and
        the places every Mac has (HOME_TREES, HOME_PLACES)."""
        out = self._path_part(p)
        if out == "~" or out.startswith("~/") and out[2:] in HOME_TREES + HOME_PLACES:
            return out
        return "~/" + SHARE_PATH if out.startswith("~") else SHARE_PATH

    def _origin(self, o):
        """Where a reader or a backend came from, as the registry names it: plugin:<its file> with the file cleaned,
        builtin:<hayfind's module> as it is, entry_point:<distribution>:<name> with both names numbered."""
        if o.startswith("plugin:"):
            return "plugin:" + self._path_part(o[len("plugin:"):])
        if o.startswith("builtin:"):
            return o if _BUILTIN_ORIGIN_RE.match(o[len("builtin:"):]) else "builtin:" + SHARE_VALUE
        if o.startswith("entry_point:"):
            return "entry_point:" + ":".join(self._name(n) for n in o[len("entry_point:"):].split(":", 1))
        return SHARE_VALUE

    def _module(self, m):
        """A module the registry names: a built-in reader's as it is, a plug-in's (hayfind_plugin_<hex>_<its file's
        stem>, or any other) <path>."""
        return m if _BUILTIN_MODULE_RE.match(m) else SHARE_PATH

    def _what(self, w):
        """What failed to import: a plug-in file (cleaned whole), an entry point (_origin), the built-in readers."""
        if w.startswith("entry point "):
            return "entry point " + self._origin(w[len("entry point "):])
        m = re.match("\\A(built-in readers? )(.*)\\Z", w, re.S)
        if m:
            return m.group(1) + self._module(m.group(2))
        return self._path_part(w)

    @staticmethod
    def _type_name(t):
        """A type's name as Python's (dict, function) or <text> (a class of the plug-in's own)."""
        return t if isinstance(getattr(builtins, t, None), type) or t in PYTHON_TYPES else SHARE_TEXT

    def _said(self, x):
        """What an error says, when a plug-in (or a reader's code over the owner's files) raised it: kept only when it
        is an OS error as Python prints it, rebuilt from its parts (the OS's own words for its errno, each name it
        gives cleaned whole: _os_error), or the OS's words alone; anything else may name what the plug-in works with,
        so it is <text>."""
        if not x:
            return x
        got = self._os_error(x)
        if got is not None:
            return got
        if x in _os_messages():
            return x
        return SHARE_TEXT

    def _os_name(self, r):
        """A name an OS error gives, as repr() printed it: a str's cleaned whole in its quotes (_path_part, so a name
        that isn't absolute, a bare program's or a relative file's, is <path>), a number as it is, any other (bytes,
        a path object) <path>."""
        if re.fullmatch("-?[0-9]+", r):
            return r
        if len(r) >= 2 and r[0] in "'\"" and r[-1] == r[0]:
            try:
                v = ast.literal_eval(r)
            except (ValueError, SyntaxError, MemoryError, RecursionError):
                v = None
            if isinstance(v, str):
                return r[0] + self._path_part(v) + r[0]
        return SHARE_PATH

    def _os_error(self, x):
        """`x` rebuilt from its parts when the whole of it is an OS error as Python prints one: [Errno N] and the OS's
        own words for N (os.strerror), then each name it gives (_os_name), or <path> in place of them when what
        follows the words isn't names alone; None when `x` isn't one."""
        m = _ERRNO_RE.match(x)
        words = _os_message(int(m.group(1))) if m else None
        if not words or not x.startswith(words, m.end()):
            return None
        head, rest = x[:m.end() + len(words)], x[m.end() + len(words):]
        if not rest:
            return x
        if not rest.startswith(": "):
            return None
        n = _OS_NAMES_RE.match(rest, 2)
        if n is None:
            return head + ": " + SHARE_PATH
        return head + ": " + " -> ".join(self._os_name(g) for g in n.groups() if g is not None)

    def _os_errors(self, s, hold):
        """`s` (free text) with each OS error in it, [Errno N] and the OS's own words for N, followed by a quoted name
        or two, its names cleaned whole (_os_name) and held (`hold`), so nothing later reads into them."""
        out, pos = [], 0
        for m in _ERRNO_RE.finditer(s):
            words = _os_message(int(m.group(1)))
            if m.start() < pos or not words or not s.startswith(words, m.end()):
                continue
            at = m.end() + len(words)
            n = _OS_NAMES_IN_RE.match(s, at)
            if n is None:
                continue
            out += [s[pos:at], ": ", hold(self._os_name(n.group(1)))]
            if n.group(2) is not None:
                out += [" -> ", hold(self._os_name(n.group(2)))]
            pos = n.end()
        out.append(s[pos:])
        return "".join(out)

    def _error(self, te):
        """`Type: what it says` (te) for an exception a plug-in or a reader raised: the type kept when Python or its
        standard library defines it (else the whole is <text>), what it says by _said."""
        t, sep, x = te.partition(": ")
        if not sep or not re.fullmatch("[A-Za-z_][\\w.]*", t):
            return SHARE_TEXT
        if t not in _BUILTIN_ERRORS and t not in STDLIB_ERRORS:
            return SHARE_TEXT
        return t + ": " + self._said(x)

    def _problems(self, s):
        """A spec's problems (registry.validate's, joined by "; "): each value it quotes <value> but for a name doctor
        knows, and the keys result_from_extra lists."""
        s = _REPR_RE.sub(lambda m: self._repr_name(m.group(0)), s)
        return _EXTRA_KEYS_RE.sub(lambda m: m.group(1) + ", ".join(
            k if self._is_own(k) else SHARE_VALUE for k in m.group(2).split(", ")), s)

    def _rebuild(self, m, kinds):
        """The text `m` matched, each of its groups cleaned by the kind named for it (the rest is doctor's, or the
        registry's or notify's, own words)."""
        how = {"keep": lambda v: v, "path": self._path_part, "folder": self._folder,
               "origin": self._origin, "name": self._repr_name, "names": self._names_list, "module": self._module,
               "what": self._what, "error": self._error,
               "said": self._said, "type": self._type_name, "problems": self._problems, "backend": self._backend,
               "deny_value": self._deny_value, "text": lambda v: SHARE_TEXT, "refusal": self._refusal}
        s, out, pos = m.string, [], 0
        for i, kind in enumerate(kinds, 1):
            a, b = m.span(i)
            if a < 0:
                continue
            out += [s[pos:a], how[kind](m.group(i))]
            pos = b
        out.append(s[pos:])
        return "".join(out)

    def _by_form(self, s, forms):
        """`s` rebuilt by the first of `forms` ((pattern, kinds)) it matches whole, or <text> when it matches none."""
        for rx, kinds in forms:
            m = rx.match(s)
            if m:
                return self._rebuild(m, kinds)
        return SHARE_TEXT

    def _reader_text(self, msg):
        """A reader row's message: doctor's own words (READER_HEADS, collect's and the left-out roots' forms) with
        their (.../<name>) cleaned, or what the reader's probe answered (<text>) or raised (error: _error), each
        followed by what the index job's last collect got when check_readers added it (JOB_GOT, kept: it names no
        place) and the permissions it needs, cleaned already (_needs)."""
        if not isinstance(msg, str):
            return msg
        head, need = msg, ""
        i = msg.rfind(" (needs ")
        if i >= 0 and msg.endswith(")"):
            head, need = msg[:i], msg[i:]
        m = _JOB_GOT_RE.search(head)
        if m:
            head, need = head[:m.start()], m.group(0) + need
        if head in self._reader_heads() or _ROOTS_HEAD_RE.match(head):
            return self.text(head) + need
        if head.startswith("error: "):
            return "error: " + self._error(head[len("error: "):]) + need
        return SHARE_TEXT + need

    def _reader_heads(self):
        """READER_HEADS, and the reader row's texts check_readers makes of collect's (MISSING_REQUIRED's, and the
        permission alert's for a raw-mode copy); collect is read once, when a reader row first needs it."""
        if self._heads is None:
            heads = set(READER_HEADS)
            try:
                from hayfind import collect as L
                heads.add(L.ALL_REFUSED)
                heads.update("%s, so every collect fails until it is fixed" % what
                             for what, _ in L.MISSING_REQUIRED.values())
                heads.add("the copy the index job makes of it with /bin/cp isn't there (HAYFIND_APPLE_RAW=1): %s, so "
                          "every collect fails until it is fixed" % L.PERMISSION_DROPPED)
            except (Exception, SystemExit):             # noqa: BLE001  (no collect: those texts are <text>)
                pass
            self._heads = frozenset(heads)
        return self._heads

    def _refusal(self, e):
        """A registry error as str() prints it (<code>: <message>), by its code's forms."""
        code, _, rest = e.partition(": ")
        return code + ": " + (self._by_form(rest, REFUSAL_FORMS[code]) if code in REFUSAL_FORMS else SHARE_TEXT)

    def _readers_text(self, msg):
        """The readers row: a refused reader (the registry's error, by its code's forms: REFUSAL_FORMS) or readers
        that couldn't be loaded at all (an exception, as _error, but for the registry's own type errors)."""
        if not isinstance(msg, str):
            return msg
        if msg.startswith(REFUSED_HEAD):
            code, sep, rest = msg[len(REFUSED_HEAD):].partition(": ")
            if sep and code in REFUSAL_FORMS:
                return REFUSED_HEAD + code + ": " + self._by_form(rest, REFUSAL_FORMS[code])
            return REFUSED_HEAD + SHARE_TEXT
        if msg.startswith(UNLOADED_HEAD):
            rest = msg[len(UNLOADED_HEAD):]
            if rest.startswith("TypeError: ") and _OWN_TYPE_ERROR.fullmatch(rest[len("TypeError: "):]):
                return msg
            return UNLOADED_HEAD + self._error(rest)
        return SHARE_TEXT

    def _deny_text(self, x):
        """A deny-lists error (denylist.DenyListError's text after DENY_HEAD) by its forms: the plug-in file or folder
        cleaned whole, an OS error kept (_said), Python's syntax error about the file <text>, a quoted value of the
        plug-in's <value> but for the deny-lists' own names; any other text <text>."""
        return self._by_form(x, DENY_FORMS)

    def _deny_value(self, r):
        """A value a plug-in's DENYLIST_EXTRA holds, as %r printed it: kept when it is one of the deny-lists' names or
        made of doctor's own words and numbers, else <value>."""
        from hayfind import denylist
        if len(r) >= 2 and r[0] in "'\"" and r[-1] == r[0]:
            v = r[1:-1]
            if v in denylist.NAMES or all(t.isdigit() or t in self.tree_words for t in _tokens([v])):
                return r
            return r[0] + SHARE_VALUE + r[0]
        return r if re.fullmatch("-?[0-9]+|None|True|False", r) else SHARE_VALUE

    def result(self, r, backend=None):
        """An alert's result cleaned, by the backend its event line names. A built-in backend's (log, macos, smtp,
        none) is hayfind's own words with the OS's and the mail server's: text(). A plug-in backend's (or one no line
        names, or any when doctor can read no profile at all: blind) keeps only notify's own forms, each part cleaned
        (the backend's name numbered, a problem loading it by its form, an OS error, a standard exception's type),
        and what the backend itself said or raised is <text>."""
        r = _nfc(str(r))
        if r in ("sent", "dry run", "debounced"):
            return r
        if isinstance(backend, str) and backend in NOTIFY_BUILTINS and not self.blind:
            return self.text(r, own=False)
        if not r.startswith(("not sent", "dry run")):
            return SHARE_TEXT
        if r == "not sent":
            return r
        head, sep, logged = r.rpartition(" (the alert is in ")
        if sep and head.startswith("not sent: ") and logged.endswith(")") and logged.startswith("/"):
            return "not sent: %s (the alert is in %s)" % (self._notify_problems(head[len("not sent: "):]),
                                                           self._path_part(logged[:-1]))
        head, sep, err = r.partition("; and the log failed: ")
        if sep and head.startswith("not sent: "):
            return "not sent: %s; and the log failed: %s" % (self._notify_problems(head[len("not sent: "):]),
                                                             self._said(err))
        if r.startswith("not sent: "):
            return "not sent: " + self._by_form(r[len("not sent: "):], RESULT_FORMS)
        return r[:len("dry run")] + ": " + SHARE_TEXT if r.startswith("dry run") else "not sent: " + SHARE_TEXT

    def _notify_problems(self, s):
        """The problems notify.find_backend joined by "; ": each by its form (NOTIFY_FORMS), a part that matches none
        (an error's own words that held a "; ") <text>."""
        return "; ".join(self._by_form(p, NOTIFY_FORMS) for p in s.split("; "))

    def _needs(self, s):
        """A reader row's message with the permission names it ends with, (needs <name>, ...), cleaned
        (permission())."""
        i = s.rfind("(needs ") if isinstance(s, str) else -1
        if i < 0 or not s.endswith(")") or s[i + 7:-1] == "no permission":
            return s
        return s[:i + 7] + ", ".join(self.permission(n) for n in s[i + 7:-1].split(", ")) + ")"

    @staticmethod
    def _folder_text(s):
        """A profile row's message with what the folder keys' errors put in it cleaned (LOCATION_FORMS)."""
        for rx, said in LOCATION_FORMS if isinstance(s, str) else ():
            s = rx.sub(lambda m: said, s)
        return s

    def _keys(self, s):
        """A profile row's message with the key names config and common put in it cleaned (_key): an unknown key's
        (and the nested form it gives), a key given twice, a bad value's key (one the schema has a place for), a
        reader's setting that must be some kind of value."""
        if not isinstance(s, str):
            return s
        m = _UNKNOWN_KEY_RE.match(s)
        if m:
            key, nest = self._key(m.group(1)), ""
            if m.group(2) is not None:                  # the key's own name again: its last parts
                nest = "; keys nest: write %s as an object" % ".".join(key.split(".")[-1 - m.group(2).count("."):])
            return "unknown key %s (ignored%s)" % (key, nest)
        for rx in _KEY_RES:
            s = rx.sub(lambda m: m.group(1) + (self._key(m.group(2)) if rx is not _KEY_RES[1]
                                               or config.schema_entry(m.group(2))[0] is not None
                                               else m.group(2)) + m.group(3), s)
        return s

    def _key(self, k):
        """A profile key cleaned part by part (its parts split at a .): a part stays only where hayfind knows a key of
        that name (config.SCHEMA, READER_KEYS, a folder row's keys), whatever it looks like elsewhere, so a key the
        owner made up is <key> though it is a number or a word of doctor's own. Where any name may stand
        (sources.<name>, tools.<name>), hayfind's own stay and a plug-in's is its number."""
        from hayfind import locations
        known = [p.split(".") for p in tuple(config.SCHEMA) + READER_KEYS]
        known += [["locations", key] for key in locations.ROW_KEYS]
        out = []
        for i, part in enumerate(k.split(".")):
            name = _LIST_AT_RE.sub("", part)            # locations[0].path: an object in a list
            here = [p for p in known if len(p) > i and p[i] == name]
            if here:
                out.append(part)
            else:
                here = [p for p in known if len(p) > i and p[i] == "<name>"]
                out.append(self._key_name(here[0][0], part) if here else SHARE_KEY)
            known = here
        return ".".join(out)

    def _key_name(self, parent, name):
        """The name in a key like sources.<name>."""
        own = {"tools": [n for n, _, _, _ in TOOLS], "notify": NOTIFY_BUILTINS, "sources": self.builtin,
               "readers": self.builtin}.get(parent, ())
        return name if name in own else self.plugins.get(name, SHARE_KEY)

    def _values(self, s):
        """A quoted value in a cleaned row that repeats the owner's settings (VALUE_ROWS): <value>, unless it holds
        nothing but doctor's own words and numbers (a path cleaned already, a contract's name) or is one of the
        deny-lists' names (a plug-in's DENYLIST_EXTRA naming a list it may not add to)."""
        from hayfind import denylist

        def one(m):
            v = m.group(2)
            if v in denylist.NAMES or all(t.isdigit() or t in self.tree_words for t in _tokens([v])):
                return m.group(0)
            return m.group(1) + SHARE_VALUE + m.group(1)
        return _LITERAL_RE.sub(one, s)

    def subject(self, s):
        """An alert's subject cleaned, its prefix of the owner's own <prefix>; None when it starts with a prefix the
        profile doesn't name (an earlier one, say), which can't be told apart from the rest of it. With an empty
        notify.subject_prefix a subject has no prefix to tell by, so only one of hayfind's own (HAYFIND_SUBJECTS)
        is kept."""
        s = _nfc(str(s))
        from hayfind import notify
        for p in sorted(self.subject_prefixes, key=len, reverse=True):
            if s.startswith(p):
                return SHARE_SUBJECT + " " + self._subject_body(s[len(p):].lstrip())
        if s.startswith(notify.DEFAULT_PREFIX):
            return notify.DEFAULT_PREFIX + self._subject_body(s[len(notify.DEFAULT_PREFIX):])
        if self.bare_subjects and any(pat.fullmatch(s) for pat in HAYFIND_SUBJECTS):
            return self._subject_body(s)
        return None

    def _subject_body(self, b):
        for pat in _SOURCE_SUBJECTS:
            m = pat.match(b)
            if m:
                for n in m.group(2).split(", "):
                    n = n.strip()
                    if n and n not in self.builtin and n not in self.plugins and n not in self.owners:
                        self.plugin(n)
        return self.text(b)


def alert_summary(sharer, logs=None):
    """The alerts hayfind sent or tried to send, from the event logs (<state>/logs/events-*.jsonl, the alert lines
    notify writes, each with its subject and result): {"subjects": [{"subject", "count", "results": [{"result",
    "count"}]}], "logs": event logs read, "unreadable": event logs that couldn't be, "left_out": alerts whose
    subject starts with a prefix the profile doesn't name, or, with an empty notify.subject_prefix, isn't one of
    hayfind's own (Sharer.subject)}. Subjects and results are cleaned by `sharer`, each result by the backend its
    line names (Sharer.result), and every plug-in backend a line names is numbered before any of them, so its name
    is replaced even when doctor knows no profile; an alert's body is never in an event line. Read only."""
    logs = logs or os.path.join(config.state_home(sharer.env), "logs")
    try:
        files = sorted(n for n in os.listdir(logs) if n.startswith("events-") and n.endswith(".jsonl"))
    except OSError:
        files = []
    seen, read, bad, left = collections.OrderedDict(), 0, 0, 0
    for n in files:
        try:
            with open(os.path.join(logs, n), encoding="utf-8", errors="replace") as f:
                lines = [ln for ln in f if '"alert"' in ln and '"result"' in ln]
        except OSError:
            bad += 1
            continue
        read += 1
        for ln in lines:
            try:
                d = json.loads(ln)
            except ValueError:
                continue
            if not isinstance(d, dict) or d.get("kind") != "alert" or "result" not in d:
                continue
            backend = d.get("backend")
            backend = backend if isinstance(backend, str) else ""
            sharer._backend(backend)
            key = (str(d.get("subject") or ""), str(d.get("result")), backend)
            seen[key] = seen.get(key, 0) + 1
    subjects = collections.OrderedDict()
    for (subject, result, backend), n in sorted(seen.items()):
        s = sharer.subject(subject)
        if s is None:
            left += n
            continue
        r = sharer.result(result, backend or None)
        row = subjects.setdefault(s, {"subject": s, "count": 0, "results": collections.OrderedDict()})
        row["count"] += n
        row["results"][r] = row["results"].get(r, 0) + n
    out = []
    for row in sorted(subjects.values(), key=lambda x: (-x["count"], x["subject"])):
        out.append({"subject": row["subject"], "count": row["count"],
                    "results": [{"result": r, "count": n} for r, n in sorted(row["results"].items(),
                                                                             key=lambda x: (-x[1], x[0]))]})
    return {"subjects": out, "logs": read, "unreadable": bad, "left_out": left}


def render_alerts(summary, bare=False):
    """The alert summary as text: one line per subject, with how often each result came. bare: the profile's
    notify.subject_prefix is empty (so a subject was left out for not being one of hayfind's own)."""
    subs = summary["subjects"]
    lines = []
    if not summary["logs"] and not summary["unreadable"]:
        lines.append("alerts: no event log yet")
    elif not subs:
        lines.append("alerts: none in %d event log(s)" % summary["logs"])
    else:
        lines.append("alerts: %d subject(s) in %d event log(s), with how often each went out or why not (their "
                     "bodies are never logged)" % (len(subs), summary["logs"]))
        for s in subs:
            lines.append("  %s -- %s" % (s["subject"], "; ".join("%d %s" % (r["count"], r["result"])
                                                                for r in s["results"])))
    if summary["left_out"] and bare:
        lines.append("  %d alert(s) left out: the profile's subject prefix is empty, and their subjects aren't ones "
                     "hayfind sends" % summary["left_out"])
    elif summary["left_out"]:
        lines.append("  %d alert(s) left out: their subjects start with a prefix the profile doesn't name"
                     % summary["left_out"])
    if summary["unreadable"]:
        lines.append("  %d event log(s) couldn't be read" % summary["unreadable"])
    return "\n".join(lines)


def render_kept(kept):
    """The line naming the plug-in and owner names left as they are (none: no line)."""
    if not kept:
        return ""
    return ("names kept as they are, since doctor uses each word itself: %s" % ", ".join(kept))


def shared(rep, env=None):
    """(the rows cleaned, the alert summary, the Sharer) for --share: the same checks, cleaned by one Sharer."""
    try:
        from hayfind import common as C
    except SystemExit:                                  # a profile common can't use: the rows say so
        C = None
    sh = Sharer(env, C, ids=[r["id"] for r in rep.rows])
    rows = [sh.row(r) for r in rep.rows]
    return rows, alert_summary(sh), sh


def _nfc(s):
    return unicodedata.normalize("NFC", s)


def _has_letter(s):
    """Whether `s` holds a letter: a text of the owner's is replaced anywhere only then, so it can't be digits that
    match inside the cleaner's own markers."""
    return any(ch.isalpha() for ch in s)


def render(rep):
    lines = []
    for r in rep.rows:
        text = r["message"].splitlines() or [""]
        lines.append("%-4s %s: %s" % (r["level"], r["id"], text[0]))
        lines.extend("       " + t for t in text[1:])
        if r.get("hint"):
            lines.append("       fix: %s" % r["hint"])
    n = collections.Counter(r["level"] for r in rep.rows)
    lines.append("doctor: %s (%d fail, %d warn)" % ("BLOCKED" if rep.blocked() else "OK", n["fail"], n["warn"]))
    return "\n".join(lines)


SHARE_HELP = ("print the checks cleaned for a report (paths, names and your user id replaced), then a summary of "
              "the alerts, cleaned the same way")


def add_arguments(ap):
    """doctor's options, on its own parser and on the command line's `doctor` subcommand."""
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--share", action="store_true", help=SHARE_HELP)


def main(argv=None, env=None):
    ap = argparse.ArgumentParser(prog="hayfind doctor", description="Check hayfind's setup; change nothing.")
    add_arguments(ap)
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return EXIT_OK if e.code in (0, None) else EXIT_USAGE
    return run_main(a, env)


# ------------------------------------------------------------------ --share: nothing a plug-in prints gets out

DRAIN_WAIT = 1.0                        # seconds the line count waits for a program a check left running
SHARE_LEFT_OUT = ("left out: %d line(s) printed while the checks ran (what a plug-in, a program it ran or Python "
                  "about one prints is never shared)")
SHARE_STOPPED = "the checks stopped on %s before they were done, so the rows above are all doctor found"
SHARE_STOPPED_FIX = "run `hayfind doctor` without --share to see where; read what it prints before you share any of it"
SHARE_UNCLEANED = "the report couldn't be cleaned (%s), so none of it is shared"


def _flush(*streams):
    """Flush each of `streams` and Python's own (sys.stdout, sys.stderr and the ones it started with), so what they
    hold goes to the file descriptor they write to now; a stream that can't be flushed is passed over."""
    for f in streams + (sys.stdout, sys.stderr, sys.__stdout__, sys.__stderr__):
        try:
            if f is not None:
                f.flush()
        except Exception:                               # noqa: BLE001  (a stream a plug-in put in place, or closed)
            pass


def _high(fd):
    """`fd` moved to a close-on-exec descriptor numbered 3 or more (never stdin, stdout or stderr, so a program a
    check starts doesn't get it, and a descriptor left free there can't be taken by it)."""
    new = fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, 3)
    os.close(fd)
    return new


class _Drain(object):
    """Where --share's checks write. From __enter__ on, file descriptors 1 and 2 are a pipe a thread reads, counting
    its lines and keeping none of its bytes: so whatever a plug-in, or Python about one, writes while the checks run
    goes there, whichever way it is written (print, sys.stderr, a warning, os.write, a C library's own writes, a
    thread, every program a check starts, which inherits both). stop() flushes Python's streams into the pipe, puts
    back the sys.stdout and sys.stderr doctor started with (a plug-in may have replaced them), points 1 and 2 at
    /dev/null and returns the lines counted (waiting at most DRAIN_WAIT for a program still holding the pipe).
    write() puts doctor's own output on the copy of stdout taken at __enter__, which nothing a check starts or opens
    gets. __exit__, a finally, stops the drain if it still runs and closes the copies; it puts the real stdout and
    stderr back on 1 and 2, but with seal (the command line's --share) it leaves both on /dev/null for the rest of
    the process, so nothing a plug-in left running (a thread, an atexit handler, an object's __del__ at exit) can
    follow doctor's output."""

    def __init__(self, seal=False):
        self.seal = seal
        self.lines = 0
        self._saved = {}                                # 1, 2 -> a copy of the descriptor (None: it was closed)
        self._streams = None
        self._null = self._r = self._thread = None
        self._stopped = False

    def __enter__(self):
        _flush()
        self._streams = (sys.stdout, sys.stderr)
        for fd in (1, 2):
            try:
                self._saved[fd] = fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, 3)
            except OSError:
                self._saved[fd] = None
        try:
            self._null = _high(os.open(os.devnull, os.O_WRONLY))
            r, w = os.pipe()
            self._r, w = _high(r), _high(w)
            for fd in (1, 2):
                os.dup2(w, fd)
            os.close(w)
            self._thread = threading.Thread(target=self._read, name="hayfind-doctor-drain", daemon=True)
            self._thread.start()
        except BaseException:
            self._close(restore=True)
            raise
        return self

    def _read(self):
        """The drain thread: count the pipe's lines (a last one with no line break too) until it closes."""
        n, last = 0, b"\n"
        while True:
            try:
                got = os.read(self._r, 65536)
            except OSError:
                break
            if not got:
                break
            n += got.count(b"\n")
            last = got[-1:]
            self.lines = n + (last != b"\n")

    def stop(self):
        """Points 1 and 2 at /dev/null, once: the number of lines the checks printed."""
        if self._stopped:
            return self.lines
        self._stopped = True
        _flush(*self._streams)
        sys.stdout, sys.stderr = self._streams
        _flush()
        for fd in (1, 2):
            os.dup2(self._null, fd)
        if self._thread is not None:
            self._thread.join(DRAIN_WAIT)
        return self.lines

    def write(self, text):
        """Doctor's own `text` on the real stdout, encoded as the sys.stdout doctor started with encodes."""
        fd = self._saved.get(1)
        if fd is None:
            return
        out = self._streams[0] if self._streams else None
        data = text.encode(getattr(out, "encoding", None) or "utf-8", getattr(out, "errors", None) or "strict")
        while data:
            data = data[os.write(fd, data):]

    def _close(self, restore):
        _flush()                                        # what Python's streams hold goes where 1 and 2 point now
        for fd in (1, 2):
            saved = self._saved.get(fd)
            if restore and saved is not None:
                os.dup2(saved, fd)
            elif restore:
                try:
                    os.close(fd)                        # it was closed when doctor started
                except OSError:
                    pass
            elif self._null is not None:
                os.dup2(self._null, fd)
        for fd in list(self._saved.values()) + [self._null]:
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
        self._saved, self._null = {}, None
        if self._streams is not None:
            sys.stdout, sys.stderr = self._streams

    def __exit__(self, *exc):
        try:
            if self._r is not None:
                self.stop()
        finally:
            self._close(restore=not self.seal)
        return False


def _plain(v):
    """`v` rebuilt of Python's own types only (dict, list, str, int, bool, None): what --share prints is made of
    doctor's values, never of an object a plug-in made (a str subclass's own __str__, say); anything else is <text>."""
    if v is None or type(v) is bool:
        return v
    if isinstance(v, str):
        return str.__str__(v)
    if isinstance(v, int):
        return int.__index__(v)
    if isinstance(v, dict):
        return {_plain(k) if isinstance(k, str) else SHARE_TEXT: _plain(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    return SHARE_TEXT


def share_page():
    """`hayfind config`'s page without a name of the owner's (overview.share), as lines: each folder is `folder 1`,
    each pattern `pattern 1`. None for a profile without `locations`, or when it can't be made: it never costs the
    report."""
    try:
        from hayfind import common as C, overview
        return overview.lines(overview.share(overview.gather())) if C.PROFILE.get("locations") is not None else None
    except (Exception, SystemExit):                     # noqa: BLE001  (a plug-in that exits, or raises)
        return None


def _stopped_on(e):
    """The name of what stopped the checks: Python's or its standard library's (SystemExit, KeyError), else <text>."""
    t = type(e).__name__
    return t if t in _BUILTIN_ERRORS or t in STDLIB_ERRORS else SHARE_TEXT


def share_report(env=None, version=None):
    """(the --share value, whether the profile's subject prefix is empty, the exit code): the checks and the alert
    summary, cleaned (shared), as {"ok", "version", "share", "checks", "alerts", "kept_names"}, with the settings
    page as "page" when the profile has `locations` (share_page), rebuilt of Python's own types (_plain), so what
    --share prints is made of doctor's values, never of text a check printed or an object a plug-in made. A check
    that stops on an error (a plug-in's SystemExit, say) keeps the rows before it and adds one that fails,
    naming only the error's type when Python or its standard library defines it; a report that can't be cleaned (a
    bug of doctor's) is only a row that says so. Run it inside a _Drain: it runs every plug-in doctor touches."""
    rep = Report()
    try:
        checks(env, rep)
    except (Exception, SystemExit) as e:                # noqa: BLE001  (a plug-in that exits, or raises past a check)
        rep.add("fail", "doctor", SHARE_STOPPED % _stopped_on(e), SHARE_STOPPED_FIX)
    try:
        rows, alerts, sh = shared(rep, env)
        rows, alerts, kept, bare = _plain(rows), _plain(alerts), _plain(list(sh.kept)), sh.bare_subjects is True
    except (Exception, SystemExit) as e:                # noqa: BLE001
        rows = [{"level": "fail", "id": "doctor", "message": SHARE_UNCLEANED % _stopped_on(e),
                 "hint": SHARE_STOPPED_FIX}]
        alerts, kept, bare = {"subjects": [], "logs": 0, "unreadable": 0, "left_out": 0}, [], False
    blocked = rep.blocked() or any(r["level"] == "fail" for r in rows)
    value = {"ok": not blocked, "version": version, "share": True, "checks": rows, "alerts": alerts,
             "kept_names": kept}
    page = _plain(share_page())
    if page:
        value["page"] = page
    return value, bare, EXIT_BLOCKED if blocked else EXIT_OK


def render_share(value, bare, left_out):
    """--share as text: the cleaned rows and doctor's verdict, the lines left out (SHARE_LEFT_OUT, when there were
    any), the alert summary, the settings page (share_page, when there is one), and the names kept as they are (the
    last line, when there are any)."""
    clean = Report()
    clean.rows = value["checks"]
    kept = render_kept(value["kept_names"])
    return (render(clean) + ("\n" + SHARE_LEFT_OUT % left_out if left_out else "") + "\n"
            + render_alerts(value["alerts"], bare)
            + ("\n\n" + "\n".join(value["page"]) + "\n" * bool(kept) if value.get("page") else "")
            + ("\n" + kept if kept else ""))


def run_share(a, env=None, version=None, seal=True):
    """doctor --share: share_report inside a _Drain, so nothing a plug-in (or a program it runs, or Python about
    one) writes reaches stdout or stderr; only the number of lines printed is told (SHARE_LEFT_OUT in the text,
    left_out_lines in the JSON). The text or the JSON is made from share_report's value once the drain has stopped,
    and written on the copy of stdout the drain keeps. seal (the command line): stdout and stderr stay on /dev/null
    after the report, to the end of the process."""
    with _Drain(seal=seal) as drain:
        value, bare, rc = share_report(env, version)
        n = drain.stop()
        if getattr(a, "json", False):
            value["left_out_lines"] = n
            out = json.dumps(value, ensure_ascii=False, indent=1)
        else:
            out = render_share(value, bare, n)
        drain.write(out + "\n")
    return rc


def run_main(a, env=None):
    from hayfind import __version__        # read when doctor runs (a test may patch it)
    if getattr(a, "share", False):
        return run_share(a, env, __version__)
    rep = checks(env)
    if a.json:
        print(json.dumps({"ok": not rep.blocked(), "version": __version__, "checks": rep.rows}, ensure_ascii=False,
                         indent=1))
    else:
        print(render(rep))
    return EXIT_BLOCKED if rep.blocked() else EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
